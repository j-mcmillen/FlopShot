"""Labels, reports, current values, disk limits, link and camera states of the core
(design 8.2, 8.3, 9, 12) with a test clock and no threads."""

from __future__ import annotations

import json
from typing import Any

from core_rig import Rig, reply

from flopshot.cameras.service import CameraEvent
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.core import finish_session
from flopshot.link.client import LinkDisconnected
from flopshot.link.protocol import dumps_record
from flopshot.storage.reader import read_labels, read_session_info

CAM = 31 / 1e6


def shot(rig: Rig, shot_id: int, t: float) -> None:
    rig.frame("a", t + CAM + 0.03)
    rig.frame("b", t + CAM + 0.03)
    rig.feed(rig.lines(shot_id, t), at_s=t + 0.2)


def labels_on_disk(rig: Rig, number: int) -> Any:
    return read_labels(rig.session.records_dir / f"{number:04d}_shot")


def test_label_change_during_the_write_is_queued(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    shot(rig, 1, 5.0)
    assert (rig.session.records_dir / "0001_shot.partial").is_dir()
    rig.core.handle(cmd.ToggleReport("false_trigger"))
    (changed,) = rig.of(out.LabelsChanged)
    assert changed.queued and changed.number == 1 and changed.labels.false_trigger
    # The change waits in the writer queue after the record: never a change of a .partial.
    queue = rig.writer.queue
    task = next(
        i for i, item in enumerate(queue) if isinstance(item, tuple) and "labels" in item[0]
    )
    record = next(i for i, item in enumerate(queue) if getattr(item, "number", None) == 1)
    assert record < task and queue[task][0] == "labels.json of record 1"
    assert not (rig.session.records_dir / "0001_shot.partial" / "labels.json").exists()
    rig.written()  # the writer finishes the record, then the change
    labels = labels_on_disk(rig, 1)
    assert labels.false_trigger is True
    assert [h.field for h in labels.history if h.source == "key"] == ["reports.false_trigger"]
    reports = [e for e in rig.jsonl() if e["type"] == "report"]
    assert reports == [
        {"utc": reports[0]["utc"], "type": "report", "record": 1, "report": "false_trigger"}
    ]


def test_reports_undo_apply_and_note_on_the_last_record(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    shot(rig, 1, 5.0)
    shot(rig, 2, 7.0)
    rig.written()
    rig.core.handle(cmd.ToggleReport("bad_capture"))
    rig.written()
    assert labels_on_disk(rig, 2).bad_capture is True
    assert labels_on_disk(rig, 1).bad_capture is False  # the last record only
    rig.clock.advance(0.001)  # a new key press: undo sees one change at a time
    rig.core.handle(cmd.ToggleReport("bad_capture"))  # a toggle
    rig.written()
    assert labels_on_disk(rig, 2).bad_capture is False
    rig.clock.advance(0.001)
    rig.core.handle(cmd.UndoLabel())  # sets the old value again
    rig.written()
    assert labels_on_disk(rig, 2).bad_capture is True
    rig.core.handle(cmd.SetCurrent("club", "PW"))
    rig.core.handle(cmd.SetCurrent("ball", "radar"))
    rig.core.handle(cmd.SetCurrent("player", "Friend"))
    rig.core.handle(cmd.ApplyCurrent())
    rig.core.handle(cmd.SetNote("thin contact"))
    rig.written()
    lab = labels_on_disk(rig, 2)
    assert (lab.club, lab.ball, lab.player, lab.note) == ("PW", "radar", "Friend", "thin contact")
    capture = [h for h in lab.history if h.source == "capture"]
    assert [h.field for h in capture] == ["club", "ball", "player"]
    # The new current values go to the next record; session.json knows the ball and player.
    shot(rig, 3, 9.0)
    rig.written()
    lab3 = labels_on_disk(rig, 3)
    assert (lab3.club, lab3.ball, lab3.player) == ("PW", "radar", "Friend")
    info = read_session_info(rig.session.folder)
    assert info.notes.ball == "radar" and "Friend" in info.players
    assert rig.of(out.CurrentValues)[-1].club == "PW"


def test_label_command_with_no_record_or_failed_write(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.core.handle(cmd.ToggleReport("false_trigger"))
    assert any("no record yet" in m for m in rig.messages("warning"))
    shot(rig, 1, 5.0)
    from flopshot.storage.writer import WriteResult

    rig.core.handle(WriteResult("shot", 1, False, None, "disk full", 0.0, "pass"))
    rig.core.handle(cmd.ToggleReport("false_trigger"))
    assert any("was not written" in m for m in rig.messages("warning"))
    assert not [e for e in rig.jsonl() if e["type"] == "report"]


def test_queued_change_is_lost_with_a_failed_write_and_reported(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    shot(rig, 1, 5.0)
    rig.core.handle(cmd.ToggleReport("false_trigger"))
    from flopshot.storage.writer import WriteResult

    rig.core.handle(WriteResult("shot", 1, False, None, "disk full", 0.0, "pass"))
    assert any("label change is lost" in m for m in rig.messages("warning"))


def test_marked_ball_types_go_to_the_records_and_the_session(tmp_path: Any) -> None:
    """The ball types "marked" and "radar-marked" (issue #135) are current values like
    "normal" and "radar": in labels.json of the next record and in session.json."""
    rig = Rig(tmp_path)
    rig.ready()
    for number, ball in ((1, "marked"), (2, "radar-marked")):
        rig.clock.advance(0.001)
        rig.core.handle(cmd.SetCurrent("ball", ball))
        assert rig.core.current.ball == ball
        assert rig.of(out.CurrentValues)[-1].ball == ball
        shot(rig, number, 3.0 + 2.0 * number)
        rig.written()
        assert labels_on_disk(rig, number).ball == ball
        assert read_session_info(rig.session.folder).notes.ball == ball
    assert not rig.messages("warning")


def test_bad_ball_type_is_refused(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.core.handle(cmd.SetCurrent("ball", "golf"))
    assert rig.core.current.ball == "normal"
    assert rig.messages("warning")


def test_disk_limits(tmp_path: Any) -> None:
    rig = Rig(tmp_path, free_gb=50)
    rig.core.check_disk()
    rig.run_jobs()
    assert rig.core.disk_level.value == "ok" and not rig.core.no_arm
    rig.free_gb = 5.0  # below 10 GB: a warning
    rig.core.check_disk()
    rig.run_jobs()
    assert rig.core.disk_level.value == "low" and not rig.core.no_arm
    assert any("less than 10 GB" in m for m in rig.messages("warning"))
    rig.state_ready()  # the controller is armed
    rig.free_gb = 1.5  # below 2 GB: do not arm, and stop
    rig.core.check_disk()
    rig.run_jobs()
    assert rig.core.no_arm is True
    (crit,) = [e for e in rig.of(out.DiskStatusEvent) if e.level == "critical"]
    assert crit.can_arm is False
    assert rig.link.commands[-1] == "stop"
    assert any(e["type"] == "error" and e["source"] == "disk" for e in rig.jsonl())
    rig.free_gb = 20
    rig.core.check_disk()
    rig.run_jobs()
    assert rig.core.no_arm is False


def test_disk_is_checked_after_each_record(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    shot(rig, 1, 5.0)
    before = rig.disk_jobs.tags.count("disk")
    rig.written()
    assert rig.disk_jobs.tags.count("disk") == before + 1


def test_controller_events_state_fault_and_disconnect(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    ready = dumps_record({"t": "state", "state": "ready", "mode": "normal", "seconds": 300})
    rig.feed([ready])
    assert rig.core.armed is True
    fault = dumps_record({"t": "fault", "text": "FAULT: test"})
    rig.feed([fault])
    rig.run_jobs()
    assert rig.core.armed is False and rig.link.commands[-1] == "stop"
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "tcp", "gone"))
    types = [(e["type"], e.get("event")) for e in rig.jsonl()]
    assert ("controller", "connect") in types and ("controller", "disconnect") in types
    assert ("state", None) in types and ("fault", None) in types
    session = json.loads((rig.session.folder / "session.json").read_text("utf-8"))
    assert session["controller"]["boot"] == 1234567
    assert rig.of(out.LinkStatus)[-1].connected is False


def test_camera_events_and_session_cameras(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.frames.modes["a"] = "stream"  # the service of camera A is in stream mode
    detail = {
        "mode": "stream",
        "settings": {"mode": "stream", "exposure": -7.0},
        "device": {"name": "cam", "path": "usb://1", "serial": "S1"},
    }
    rig.core.handle(CameraEvent("a", "connected", 0, "Camera A is connected.", detail))
    rig.core.handle(CameraEvent("b", "disconnected", 0, "Camera B is disconnected."))
    rig.written()
    assert rig.core.camera_modes["a"] == "stream"
    info = read_session_info(rig.session.folder)
    assert info.cameras["a"].serial == "S1" and info.camera_settings["a"]["exposure"] == -7.0
    assert any(e["type"] == "error" and e["source"] == "camera_b" for e in rig.jsonl())
    assert [s.connected for s in rig.of(out.CameraStatus)] == [True, False]


def test_manual_trigger_refused_is_reported(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.link.replies["trig"] = reply("trig", ok=False, text="Refused: not READY")
    rig.core.handle(cmd.ManualTrigger())
    rig.run_jobs()
    assert any("not READY" in m for m in rig.messages("warning"))


def test_session_end(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    shot(rig, 1, 5.0)
    rig.written()
    lines = rig.lines(2, 7.0)
    rig.frame("a", 7.03)
    rig.feed(lines[:3], at_s=7.2)  # an open shot at the end
    rig.frames.leftovers = [rig.frame("b", 1.5)]  # a trigger-mode frame that nobody took
    rig.core.handle(cmd.ToggleReport("bad_capture"))  # record 2: the newest record (open)
    rig.core.handle(cmd.EndSession())
    assert rig.core.ended and rig.frames.stopped
    assert not rig.writer.closed  # the core never closes the writer nor ends the Session
    assert rig.session.ended is False
    assert rig.link.commands[-1] == "stop"
    numbers = [r.number for r in rig.writer.records]
    assert numbers == [1, 2]
    assert rig.writer.records[1].radar.status == "incomplete"
    assert len(rig.writer.orphans) == 1
    assert rig.disk_jobs.closed and rig.link_jobs.closed
    info, error = finish_session(rig.writer, rig.session)
    assert error is None and rig.writer.closed
    assert info.end_utc is not None
    assert (info.counts.shots, info.counts.bad_capture) == (2, 1)
    assert rig.writer.records[1].labels.bad_capture is True
    assert read_session_info(rig.session.folder).end_utc is not None


def test_core_thread_writes_no_files(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.written()
    events = rig.session.events_path
    size = events.stat().st_size
    rig.feed([dumps_record({"t": "state", "state": "idle", "reason": "x", "fault": False})])
    rig.core.handle(cmd.SetCurrent("player", "Other"))
    assert events.stat().st_size == size  # the lines wait in the writer queue
    assert "Other" not in read_session_info(rig.session.folder).players
    assert {"events.jsonl state", "session.json players"} <= set(rig.writer.task_names)
    rig.written()
    assert events.stat().st_size > size
    assert "Other" in read_session_info(rig.session.folder).players


def test_link_lines_have_no_empty_lines() -> None:
    from flopshot.core.shots import link_lines

    assert link_lines(["@{}", "", "  ", '@{"t":1}\r']) == ["@{}", '@{"t":1}']
