"""Smaller fixes of the m3-core review: report key during an open shot (item 13), restart
step 4 retry (item 15), lost dump header (item 16), one stop for a fault reported twice
(item 17)."""

from __future__ import annotations

from pathlib import Path

from core_rig import BOOT, Rig, make_hello, relation
from test_core_missed import ack_line, dump_lines, missed, press

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.dumping import LOST_HEADER_TEXT
from flopshot.link.client import ClockMeasured, ControllerRestart, LinkError
from flopshot.link.protocol import dumps_record
from flopshot.sim import settings as sim_settings
from flopshot.storage.model import ShotRecord
from flopshot.storage.reader import read_labels

CAM = 31e-6


def shots(rig: Rig) -> list[ShotRecord]:
    return [r for r in rig.writer.records if isinstance(r, ShotRecord)]


def test_report_during_an_open_shot_goes_to_the_newest_record(tmp_path: Path) -> None:
    """Reviewer test test_report_during_open_shot_goes_to_previous_record (L4): the key
    went to record 1 while shot 2 waited for its frame of camera B."""
    rig = Rig(tmp_path)
    rig.ready()
    rig.frame("a", 5.0 + CAM + 0.03)
    rig.frame("b", 5.0 + CAM + 0.03)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    rig.written()
    rig.frame("a", 20.0 + CAM + 0.03)  # shot 2: camera B is late
    rig.feed(rig.lines(2, 20.0), at_s=20.2)
    rig.at(20.6)
    assert len(shots(rig)) == 1  # shot 2 is still open (record 2 has its number)
    rig.core.handle(cmd.ToggleReport("false_trigger"))
    changed = rig.of(out.LabelsChanged)[-1]
    assert changed.number == 2 and changed.queued and changed.labels.false_trigger
    assert not any("labels.json" in n for n in rig.writer.task_names)  # nothing to write yet
    rig.frame("b", 20.0 + CAM + 0.5)
    r2 = shots(rig)[1]
    assert r2.number == 2 and r2.labels.false_trigger is True
    rig.written()
    assert read_labels(rig.session.records_dir / "0002_shot").false_trigger is True
    assert read_labels(rig.session.records_dir / "0001_shot").false_trigger is False
    reports = [e for e in rig.jsonl() if e["type"] == "report"]
    assert [e["record"] for e in reports] == [2]


def test_report_after_the_record_was_built_goes_to_the_writer(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.frame("a", 5.0 + CAM + 0.03)
    rig.frame("b", 5.0 + CAM + 0.03)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    rig.core.handle(cmd.ToggleReport("bad_capture"))
    assert "labels.json of record 1" in rig.writer.task_names


def restart_with_settings(rig: Rig) -> None:
    rig.link.settings["flash_count"] = 4  # the session settings differ from the defaults
    rig.ready()
    rig.link.settings = sim_settings.default_settings()  # the controller restarts
    rig.core.handle(ControllerRestart(rig.clock.now_ns(), BOOT, 999, make_hello(999), 1))


def test_restore_after_a_restart_is_tried_again_once(tmp_path: Path) -> None:
    """Review L7: design 7.2 step 4 had no second try."""
    rig = Rig(tmp_path)
    restart_with_settings(rig)
    rig.link.replies["get"] = LinkError("no ack")
    rig.run_jobs()
    assert any("tries again" in m for m in rig.messages("warning"))
    assert not [m for m in rig.messages("error") if "not sent again" in m]
    del rig.link.replies["get"]
    rig.core.handle(ClockMeasured(rig.clock.now_ns(), relation(999, 0, rig.clock.now_ns())))
    rig.run_jobs()
    assert "set flash_count 4" in rig.link.commands
    rig.core.handle(ClockMeasured(rig.clock.now_ns(), relation(999, 0, rig.clock.now_ns())))
    rig.run_jobs()
    assert rig.link.commands.count("set flash_count 4") == 1  # once only


def test_restore_fails_twice_gives_an_error(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    restart_with_settings(rig)
    rig.link.replies["get"] = LinkError("no ack")
    rig.run_jobs()
    rig.ready(boot=999)  # the handshake again: the second try
    assert any("not sent again" in m for m in rig.messages("error"))
    assert "set flash_count 4" not in rig.link.commands


def test_lost_dump_header_takes_the_number_from_dump_radar(tmp_path: Path) -> None:
    """Review L6: without the dump record the whole dump was "failed"."""
    rig = Rig(tmp_path)
    rig.ready()
    press(rig, 3.0)
    rig.run_jobs()
    lines = [ack_line(), *dump_lines()[1:]]  # the dump record is lost
    rig.feed(lines, at_s=3.5)
    (rec,) = missed(rig)
    assert rec.status == "incomplete"
    assert rec.radar.samples is not None and rec.radar.samples.shape[0] > 0
    assert any(LOST_HEADER_TEXT in m for m in rig.messages("error"))


def test_fault_reported_twice_gives_one_stop(tmp_path: Path) -> None:
    """Review L8: a fault record and a state record with fault true."""
    rig = Rig(tmp_path)
    rig.ready()
    rig.feed([dumps_record({"t": "state", "state": "ready", "mode": "normal", "seconds": 300})])
    rig.feed([dumps_record({"t": "fault", "text": "FAULT: test"})])
    rig.feed(
        [dumps_record({"t": "state", "state": "idle", "reason": "FAULT: test", "fault": True})]
    )
    assert rig.stop_jobs.tags.count("arm_stop") == 1 + 1  # the session start and the fault
    assert [m for m in rig.messages("error") if "FAULT" in m] == ["FAULT: test"]
    rig.run_jobs()  # the stop is done (a stop in the queue would cover the next arm too)
    # Ready again: a new fault gives a new stop.
    rig.feed([dumps_record({"t": "state", "state": "ready", "mode": "normal", "seconds": 300})])
    rig.feed([dumps_record({"t": "fault", "text": "FAULT: test"})])
    assert rig.stop_jobs.tags.count("arm_stop") == 1 + 2
