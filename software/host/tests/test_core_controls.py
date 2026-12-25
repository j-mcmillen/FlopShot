"""Milestone 4 commands of the core that do not arm: controller settings, camera controls,
reconnect, and the session counts (design 7.2, 10.1, 10.2, 12) with the core rig."""

from __future__ import annotations

import dataclasses
import json
import math
from pathlib import Path
from typing import Any

import pytest
from core_rig import BOOT, Rig, make_hello, reply
from test_core_missed import ack_line, dump_lines, press

from flopshot.cameras.service import CameraEvent
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.core import camera_controls, setting_ranges, setting_text
from flopshot.link.client import ControllerRestart
from flopshot.sim import settings as sim_settings
from flopshot.storage.reader import read_session_info

CAM = 31 / 1e6


def shot(rig: Rig, shot_id: int, t: float, frames: bool = True) -> None:
    if frames:
        rig.frame("a", t + CAM + 0.03)
        rig.frame("b", t + CAM + 0.03)
    rig.feed(rig.lines(shot_id, t), at_s=t + 0.2)
    if not frames:
        rig.at(t + 3.0)  # the frame wait ends: the frames are missing
    rig.run_jobs()


def jsonl(rig: Rig, kind: str) -> list[dict[str, Any]]:
    return [e for e in rig.jsonl() if e["type"] == kind]


# ====================================================================== controller settings


def test_read_settings_gives_the_values_and_the_ranges(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.core.handle(cmd.ReadSettings())
    rig.run_jobs()
    (answer,) = rig.of(out.ControllerSettings)
    assert answer.values == sim_settings.default_settings()
    assert answer.ranges["flash_count"] == {"min": 1, "max": 16}
    assert answer.ranges["radar_threshold"] == {"min": 1.5, "max": 1000.0}
    assert answer.ranges["camera_sync"] == {"values": ["strobe", "delay"]}
    assert answer.text == ""
    assert rig.link.commands == ["get", "stop", "get"]  # the stop of the session start


def test_setting_ranges_shapes() -> None:
    assert setting_ranges(None) == {}
    assert setting_ranges({"a": [0, 1], "b": ["x"], "c": {"min": 2}, "d": 5, "e": [1, 2, 3]}) == {
        "a": {"min": 0, "max": 1},
        "b": {"values": ["x"]},
        "c": {"min": 2},
        "d": {"values": [5]},
        "e": {"values": [1, 2, 3]},
    }


def test_change_setting_set_then_get_and_restore_after_restart(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.core.handle(cmd.ChangeSetting("flash_count", 4))
    rig.run_jobs()
    assert rig.link.commands[-2:] == ["set flash_count 4", "get"]
    (answer,) = rig.of(out.ControllerSettings)
    assert answer.values["flash_count"] == 4
    assert rig.core.session_settings["flash_count"] == 4
    (event,) = jsonl(rig, "settings")
    assert (event["target"], event["name"], event["old"], event["new"]) == (
        "controller",
        "flash_count",
        8,  # the default of the simulated controller (firmware 0.6.1)
        4,
    )
    # Design 7.2 step 4: after a restart the app sends the session value again.
    rig.link.settings = sim_settings.default_settings()
    rig.core.handle(ControllerRestart(rig.clock.now_ns(), BOOT, 9, make_hello(9), 1))
    rig.run_jobs()
    assert "set flash_count 4" in rig.link.commands[-2:]
    assert rig.link.settings["flash_count"] == 4


def test_change_setting_refused_gives_the_firmware_text(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    text = "Refused: flash_count must be from 1 to 16."
    rig.link.replies["set flash_count 99"] = reply("set", ok=False, text=text)
    rig.core.handle(cmd.ChangeSetting("flash_count", 99))
    rig.run_jobs()
    assert any(text in m for m in rig.messages("error"))
    (answer,) = rig.of(out.ControllerSettings)
    assert answer.values["flash_count"] == 8 and answer.text == text  # the default (0.6.1)
    assert rig.core.session_settings["flash_count"] == 8
    assert jsonl(rig, "settings") == []


@pytest.mark.parametrize(
    "value",
    ["1 ready 300", "4\nready 300", "", True, math.nan, math.inf, None, [4], "x" * 41],
)
def test_change_setting_with_a_bad_value_sends_nothing(tmp_path: Path, value: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.core.handle(cmd.ChangeSetting("flash_count", value))
    rig.run_jobs()
    assert rig.link.commands == ["get", "stop"]  # the stop of the session start only
    assert rig.messages("error")


@pytest.mark.parametrize("name", ["Flash", "flash count", "flash_count\nready", "", "a;b"])
def test_change_setting_with_a_bad_name_sends_nothing(tmp_path: Path, name: str) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.core.handle(cmd.ChangeSetting(name, 4))
    rig.run_jobs()
    assert rig.link.commands == ["get", "stop"]  # the stop of the session start only


def test_setting_text() -> None:
    assert setting_text(4) == "4"
    assert setting_text(4.0) == "4"
    assert setting_text(7.5) == "7.5"
    assert setting_text(" delay ") == "delay"
    assert setting_text(-1) == "-1"
    assert setting_text(False) is None


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (0.1 + 0.2, "0.3"),
        (1e-05, "0.00001"),
        (6.300000000000001, "6.3"),
        (12.25, "12.25"),
        (1000.0, "1000"),
        (123456.123456, "123456.12346"),
        (1e-9, None),  # rounds to 0: not the value of the user
        (-1.5, None),  # the firmware parse_float has no sign
        (1e13, None),  # more than 12 characters
    ],
)
def test_float_setting_text_is_what_the_firmware_parses(value: float, text: str | None) -> None:
    """core-controls F7: firmware parse_float (settings_logic.c): digits and one '.', at
    most 12 characters. repr() gave '0.30000000000000004' and '1e-05'."""
    got = setting_text(value)
    assert got == text
    if got is not None:
        assert len(got) <= 12 and got.count(".") <= 1
        assert all(c.isdigit() or c == "." for c in got)


def test_refusal_message_has_one_refused(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.link.replies["set flash_count 99"] = reply("set", ok=False, text="Refused: too big.")
    rig.core.handle(cmd.ChangeSetting("flash_count", 99))
    rig.run_jobs()
    (message,) = [m for m in rig.messages("error") if "flash_count" in m]
    assert message.lower().count("refused") == 1


def test_set_ok_but_get_fails_keeps_the_sent_value_for_the_session(tmp_path: Path) -> None:
    """core-controls F1: the controller took the value; 'get' failed. The session value
    (restored after a restart) is the new value, and events.jsonl has the change."""
    from flopshot.link.client import RequestTimeout

    rig = Rig(tmp_path)
    rig.ready()
    rig.link.replies["get"] = RequestTimeout("no ack (test)")
    rig.core.handle(cmd.ChangeSetting("flash_count", 4))
    rig.run_jobs()
    assert rig.link.settings["flash_count"] == 4
    assert rig.core.session_settings["flash_count"] == 4
    (event,) = jsonl(rig, "settings")
    assert (event["name"], event["old"], event["new"]) == ("flash_count", 8, 4)
    assert any("not read after 'set'" in m for m in rig.messages("warning"))


def test_set_without_ack_reads_the_settings_again(tmp_path: Path) -> None:
    """core-controls F2: no answer to 'set': the app sends 'get' and shows what the
    controller has."""
    from flopshot.link.client import RequestTimeout

    rig = Rig(tmp_path)
    rig.ready()
    n = len(rig.link.commands)
    inner = rig.link.request

    def took_it_but_no_ack(command: str, timeout: float | None = None) -> Any:
        r = inner(command, timeout)
        if command.startswith("set"):
            raise RequestTimeout("no ack (test)")
        return r

    rig.link.request = took_it_but_no_ack  # type: ignore[method-assign]
    rig.core.handle(cmd.ChangeSetting("flash_count", 4))
    rig.run_jobs()
    assert rig.link.commands[n:] == ["set flash_count 4", "get"]
    (answer,) = rig.of(out.ControllerSettings)
    assert answer.values["flash_count"] == 4
    assert rig.core.session_settings["flash_count"] == 4
    assert any("no answer to 'set'" in m for m in rig.messages("error"))


def test_change_auto_limit_changes_the_auto_end(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.state_ready()  # not the app's arm: no auto end
    assert rig.of(out.ArmState)[-1].auto_end_ns is None
    rig.core.handle(cmd.ChangeSetting("auto_limit_s", 60))
    rig.run_jobs()
    assert rig.core.arm.auto_limit_s() == 60


# ====================================================================== camera controls


def test_camera_controls_of_a_connected_camera(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.frames.controls["a"]["exposure"] = -8.0
    rig.core.handle(cmd.SetCameraControls("a", {"exposure": -6, "gain": 2.5}))
    assert rig.frames.control_requests == [("a", {"exposure": -6.0, "gain": 2.5})]
    # The service sets them in its thread, then gives a "controls" event.
    rig.core.handle(CameraEvent("a", "controls", 5, "Camera A: controls set."))
    status = rig.of(out.CameraStatus)[-1]
    assert status.camera == "a" and status.text == "Camera A: controls set."
    rig.written()
    info = read_session_info(rig.session.folder)
    assert info.camera_settings["a"]["exposure"] == -6.0
    assert info.camera_settings["a"]["gain"] == 2.5
    events = {(e["target"], e["name"], e["old"], e["new"]) for e in jsonl(rig, "settings")}
    assert events == {("camera_a", "exposure", -8.0, -6.0), ("camera_a", "gain", 0.0, 2.5)}


def test_camera_controls_of_a_camera_that_is_not_connected(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.frames.is_connected["b"] = False
    rig.core.handle(cmd.SetCameraControls("b", {"exposure": -5.0}))
    status = rig.of(out.CameraStatus)[-1]
    assert status.camera == "b" and not status.connected and "not connected" in status.text
    rig.written()
    info = read_session_info(rig.session.folder)
    assert info.camera_settings["b"]["exposure"] == -5.0


@pytest.mark.parametrize(
    ("camera", "controls"),
    [("c", {"exposure": 1.0}), ("a", {}), ("a", {"exposure": "x"}), ("a", {"gain": math.nan})],
)
def test_camera_controls_not_valid(tmp_path: Path, camera: str, controls: Any) -> None:
    rig = Rig(tmp_path)
    rig.core.handle(cmd.SetCameraControls(camera, controls))  # type: ignore[arg-type]
    assert rig.frames.control_requests == [] and rig.messages("error")


def test_camera_controls_helper() -> None:
    assert camera_controls({"exposure": -6}) == {"exposure": -6.0}
    assert camera_controls({"exposure": True}) is None
    assert camera_controls([("exposure", 1.0)]) is None


# ====================================================================== reconnect


def test_reconnect(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.core.handle(cmd.Reconnect("controller"))  # the fake link cannot
    assert any("cannot connect again" in m for m in rig.messages("warning"))
    rig.frames.is_connected["b"] = False
    rig.core.handle(cmd.Reconnect("b"))
    assert rig.frames.reconnects == ["b"]
    calls: list[int] = []
    rig.core._reconnect_link = lambda: calls.append(1)
    rig.core.handle(cmd.Reconnect("controller"))
    assert calls == [1]
    assert any("tries to connect to the controller now" in m for m in rig.messages("info"))


def test_reconnect_when_already_connected(tmp_path: Path) -> None:
    """core-controls F7: no "tries to connect now" for a camera that is connected. A ready
    controller link that is not armed closes and opens again (issue #426)."""
    rig = Rig(tmp_path)
    rig.ready()
    calls: list[bool] = []
    rig.core._reconnect_link = lambda force=False: calls.append(force)
    rig.core.handle(cmd.Reconnect("controller"))
    rig.core.handle(cmd.Reconnect("a"))
    assert calls == [True] and rig.frames.reconnects == []
    info = rig.messages("info")
    assert any("closes the controller port and opens it again" in m for m in info)
    assert any("Camera A is connected" in m for m in info)
    assert not any("tries to" in m for m in info)


# ====================================================================== session counts


def _counter_records(tmp_path: Path) -> tuple[Any, Any]:
    """A real shot record (balls: is_real_shot) and a missed record from the rig."""
    from core_rig import ball_image

    rig = Rig(tmp_path)
    rig.ready()
    rig.frame("a", 5.0 + CAM + 0.03, image=ball_image())
    rig.frame("b", 5.0 + CAM + 0.03, image=ball_image())
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    rig.run_jobs()
    press(rig, 7.0)
    rig.run_jobs()
    rig.feed([ack_line(), *dump_lines()], at_s=7.5)
    shot_rec, missed_rec = rig.writer.records[:2]
    assert shot_rec.kind == "shot" and shot_rec.verdict == "pass" and shot_rec.trigger == "radar"
    assert missed_rec.kind == "missed"
    return shot_rec, missed_rec


def _counts(counter: Any) -> tuple[int, ...]:
    e = counter.event(0)
    return (
        e.ball_images_in_a_row,
        e.first_trigger_complete,
        e.attempts_in_window,
        e.false_trigger_count,
        e.attempts,
        e.missed,
    )


def test_session_counts_decision_2(tmp_path: Path) -> None:
    from flopshot.core.counts import SessionCounter
    from flopshot.storage.labels import toggle_report

    good, missed = _counter_records(tmp_path)
    fail = dataclasses.replace(good, checks={"verdict": "fail", "results": []})

    def shot(number: int, base: Any = good, **changes: Any) -> Any:
        return dataclasses.replace(base, number=number, **changes)

    c = SessionCounter()
    assert _counts(c) == (0, 0, 0, 0, 0, 0)
    c.add(shot(1))
    c.add(shot(2, trigger="mic"))  # an attempt; not a first-trigger complete set
    assert _counts(c) == (2, 1, 2, 0, 2, 0)
    c.add(shot(3, trigger="manual"))  # not an attempt: no count, no break
    c.add(shot(4, trigger=None, controller_record=None))  # no trigger source: the same
    assert _counts(c) == (2, 1, 2, 0, 2, 0)
    ft = toggle_report(good.labels, "false_trigger", "key", "2026-12-08T00:00:00Z")
    c.add(shot(5, fail, labels=ft))  # a false trigger: no attempt, no break, counted
    assert _counts(c) == (2, 1, 2, 1, 2, 0)
    c.add(dataclasses.replace(missed, number=6))  # a missed record breaks the row
    assert _counts(c) == (0, 1, 3, 1, 3, 1)
    c.add(shot(7))
    c.add(shot(8, fail))  # a shot that is not real breaks the row
    c.add(shot(9))
    assert _counts(c) == (1, 3, 6, 1, 6, 1)
    bad = toggle_report(good.labels, "bad_capture", "key", "2026-12-08T00:00:00Z")
    c.labels(9, bad)  # a bad-capture report breaks the row
    assert _counts(c)[0] == 0
    c.labels(9, good.labels)  # the user removes the report
    c.labels(5, good.labels)  # record 5 is now an attempt (radar, fail): it breaks the row
    assert _counts(c) == (1, 3, 7, 0, 7, 1)


def test_first_trigger_complete_uses_the_last_100_attempts(tmp_path: Path) -> None:
    from flopshot.core.counts import SessionCounter

    good, missed = _counter_records(tmp_path)
    c = SessionCounter()
    for n in range(1, 21):
        c.add(dataclasses.replace(missed, number=n))
    for n in range(21, 121):
        c.add(dataclasses.replace(good, number=n))
    e = c.event(0)
    assert (e.first_trigger_complete, e.attempts_in_window, e.attempts) == (100, 100, 120)
    assert (e.ball_images_in_a_row, e.missed) == (100, 20)


def test_session_counts_events_from_the_core(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    shot(rig, 1, 5.0)  # flat frames: a pass, but not a real shot (no ball seen)
    counts = rig.of(out.SessionCountsEvent)[-1]
    assert (counts.attempts, counts.ball_images_in_a_row, counts.first_trigger_complete) == (
        1,
        0,
        1,
    )
    rig.core.handle(cmd.ToggleReport("false_trigger"))
    counts = rig.of(out.SessionCountsEvent)[-1]
    assert (counts.false_trigger_count, counts.attempts) == (1, 0)
    rig.core.handle(cmd.UndoLabel())
    assert rig.of(out.SessionCountsEvent)[-1].false_trigger_count == 0
    press(rig, 16.0)
    rig.run_jobs()
    rig.feed([ack_line(), *dump_lines()], at_s=16.5)
    counts = rig.of(out.SessionCountsEvent)[-1]
    assert (counts.attempts, counts.missed) == (2, 1)


def test_session_counts_start_at_zero(tmp_path: Path) -> None:
    """The core sends the counts at the session start: the UI shows zero (a new session)."""
    rig = Rig(tmp_path)
    rig.core.start()
    try:
        first = rig.of(out.SessionCountsEvent)[0]
        assert (first.attempts, first.ball_images_in_a_row, first.missed) == (0, 0, 0)
    finally:
        rig.core.put(cmd.EndSession())
        assert rig.core.join(10.0)


def test_arm_time_in_session_json_at_the_start(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.core._write_arm_time()
    rig.written()
    data = json.loads((rig.session.folder / "session.json").read_text("utf-8"))
    assert data["settings"] == {"arm_time_s": 300}


def test_resumed_session_keeps_its_arm_time(tmp_path: Path) -> None:
    """core-controls F7: a session that the app opens again keeps settings.arm_time_s."""
    from flopshot.core.core import Core, _set_app_setting
    from flopshot.storage.session import Session

    rig = Rig(tmp_path)
    _set_app_setting(rig.session, 120)
    folder = rig.session.folder
    rig.session.close()
    session = Session.open(folder)
    try:
        core = Core(
            session=session,
            clock=rig.clock,
            link=None,
            frames=rig.frames,
            writer=rig.writer,
            link_jobs=rig.link_jobs,
            disk_jobs=rig.disk_jobs,
            arm_jobs=rig.arm_jobs,
        )
        assert core.arm.arm_time_s == 120
        core.start()
        core.put(cmd.EndSession())
        assert core.join(10.0)
        assert "session.json arm time" not in rig.writer.task_names
    finally:
        session.close()
    data = json.loads((folder / "session.json").read_text("utf-8"))
    assert data["settings"] == {"arm_time_s": 120}


# ====================================================================== preview and controls


def _shot_with_preview(tmp_path: Path, preview: str | None) -> tuple[Any, Any, Rig]:
    """``preview``: None, "frames" (after the frames, before the shot record: the review
    proof) or "record" (while the shot record is open)."""
    rig = Rig(tmp_path)
    rig.ready()
    t = 5.0
    rig.frame("a", t + CAM + 0.002)  # trigger-mode frames, 2 ms after the camera trigger
    rig.frame("b", t + CAM + 0.002)
    lines = rig.lines(1, t)
    if preview == "frames":
        rig.core.handle(cmd.SetPreview(True))
    rig.feed(lines[:1], at_s=t + 0.15)  # the shot record is open
    if preview == "record":
        rig.core.handle(cmd.SetPreview(True))
    rig.feed(lines[1:], at_s=t + 0.2)
    rig.at(t + 3.0)
    rig.run_jobs()
    rec = rig.writer.records[-1]
    return rec.verdict, {c: (r.status, r.error) for c, r in rec.cameras.items()}, rig


@pytest.mark.parametrize("when", ["frames", "record"])
def test_preview_opened_during_a_shot_waits_for_the_record(tmp_path: Path, when: str) -> None:
    """core-controls F3: the mode change waits for the end of the shot record."""
    base = _shot_with_preview(tmp_path / "x", None)
    verdict, cameras, rig = _shot_with_preview(tmp_path / "y", when)
    assert base[0] == "pass" and (verdict, cameras) == base[:2]
    assert rig.frames.mode_requests == [("a", "stream"), ("b", "stream")]
    assert rig.core.preview_open and rig.link.commands[-1] == "stop"


def test_preview_without_a_shot_changes_the_mode_at_once(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.core.handle(cmd.SetPreview(True))
    assert rig.frames.mode_requests == [("a", "stream"), ("b", "stream")]


def test_preview_closed_before_the_record_ends_changes_no_mode(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.feed(rig.lines(1, 5.0)[:1], at_s=5.15)
    rig.core.handle(cmd.SetPreview(True))
    rig.core.handle(cmd.SetPreview(False))
    rig.feed(rig.lines(1, 5.0)[1:], at_s=5.2)
    rig.at(8.0)
    assert rig.frames.mode_requests == []


def test_two_quick_camera_controls_give_both_settings_events(tmp_path: Path) -> None:
    """core-controls F4a: the second command arrives before the first 'controls' event."""
    rig = Rig(tmp_path)
    rig.frames.controls["a"]["exposure"] = -8.0
    pending: list[dict[str, float]] = []
    rig.frames.set_controls = lambda cam, c: pending.append(dict(c))  # type: ignore[method-assign]
    rig.core.handle(cmd.SetCameraControls("a", {"exposure": -6}))
    rig.core.handle(cmd.SetCameraControls("a", {"exposure": -5}))
    for c in pending:  # the camera thread applies them in order, one event each
        rig.frames.controls["a"].update(c)
        rig.core.handle(CameraEvent("a", "controls", 5, "Camera A: controls set."))
    events = [(e["name"], e["old"], e["new"]) for e in jsonl(rig, "settings")]
    assert events == [("exposure", -8.0, -6.0), ("exposure", -6.0, -5.0)]
    assert read_session_info(rig.session.folder).camera_settings["a"]["exposure"] == -5.0


def test_controls_that_the_camera_refuses_give_no_settings_event(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.frames.set_controls = lambda cam, c: None  # type: ignore[method-assign]
    rig.core.handle(cmd.SetCameraControls("a", {"exposure": -6}))
    rig.core.handle(cmd.SetCameraControls("a", {"exposure": -5}))
    rig.core.handle(
        CameraEvent("a", "error", 5, "controls not set", {"what": "controls", "error": "x"})
    )
    rig.frames.controls["a"]["exposure"] = -5.0
    rig.core.handle(CameraEvent("a", "controls", 6, "Camera A: controls set."))
    events = [(e["name"], e["old"], e["new"]) for e in jsonl(rig, "settings")]
    assert events == [("exposure", -6.0, -5.0)]


def test_controls_of_a_disconnected_camera_are_not_overwritten_by_old_settings(
    tmp_path: Path,
) -> None:
    """core-controls F4b: the service of a camera that is not connected has old settings."""
    rig = Rig(tmp_path)
    detail = {
        "device": {"name": "cam b", "path": "p", "serial": None},
        "settings": rig.frames.settings("b"),
        "mode": "trigger",
    }
    rig.core.handle(CameraEvent("b", "connected", 5, "Camera B is connected.", detail))
    rig.at(1.5)  # first-frame settings written
    rig.frames.is_connected["b"] = False
    rig.core.handle(CameraEvent("b", "disconnected", 6, "Camera B is disconnected."))
    rig.core.handle(cmd.SetCameraControls("b", {"exposure": -5.0}))
    rig.at(2.0)  # a core tick: the service still has its old settings
    rig.written()
    assert read_session_info(rig.session.folder).camera_settings["b"]["exposure"] == -5.0
    rig.frames.is_connected["b"] = True
    rig.frames.controls["b"]["exposure"] = -5.0  # the service set its kept controls
    rig.core.handle(CameraEvent("b", "connected", 7, "Camera B is connected.", detail))
    rig.at(3.0)
    rig.written()
    assert read_session_info(rig.session.folder).camera_settings["b"]["exposure"] == -5.0


def _rig_with_a_change_before_and_after_a_disconnect(tmp_path: Path) -> Rig:
    """The sequence of issue #338: a change that the camera did not apply (camera connected),
    a disconnect, a change while the camera is disconnected, a connect."""
    rig = Rig(tmp_path)
    rig.ready()
    rig.frames.controls["a"]["exposure"] = -5.0
    real_set_controls = rig.frames.set_controls
    rig.frames.set_controls = lambda cam, c: None  # type: ignore[method-assign]
    rig.core.handle(cmd.SetCameraControls("a", {"gain": 1.0}))  # no "controls" event comes
    rig.frames.is_connected["a"] = False
    rig.core.handle(CameraEvent("a", "disconnected", 6, "Camera A is disconnected."))
    rig.core.handle(cmd.SetCameraControls("a", {"exposure": -4.0}))
    rig.frames.is_connected["a"] = True
    rig.frames.controls["a"].update(exposure=-4.0, gain=1.0)  # the service set both changes
    rig.frames.set_controls = real_set_controls  # type: ignore[method-assign]
    detail = {"settings": rig.frames.settings("a"), "mode": "trigger"}
    rig.core.handle(CameraEvent("a", "connected", 7, "Camera A is connected.", detail))
    return rig


def test_a_change_while_disconnected_leaves_no_entry_after_the_connect(tmp_path: Path) -> None:
    """Issue #338: the queue is empty after the connect, so the next change is matched to its
    own "controls" event, and an event without a change writes nothing."""
    rig = _rig_with_a_change_before_and_after_a_disconnect(tmp_path)
    # The change of the disconnected camera is written at once, the lost one at the connect.
    events = [(e["name"], e["old"], e["new"]) for e in jsonl(rig, "settings")]
    assert events == [("exposure", -5.0, -4.0), ("gain", 0.0, 1.0)]
    before = len(events)
    rig.core.handle(cmd.SetCameraControls("a", {"gain": 3.0}))
    rig.core.handle(CameraEvent("a", "controls", 8, "Camera A: controls set."))
    events = [(e["name"], e["old"], e["new"]) for e in jsonl(rig, "settings")[before:]]
    assert events == [("gain", 1.0, 3.0)]
    rig.frames.controls["a"]["gain"] = 4.0
    rig.core.handle(CameraEvent("a", "controls", 9, "Camera A: controls set."))
    assert len(jsonl(rig, "settings")) == before + 1


def test_a_change_while_disconnected_does_not_stop_the_exposure_tune(tmp_path: Path) -> None:
    """Issue #338: an old entry with an exposure stopped the automatic exposure tune."""
    rig = _rig_with_a_change_before_and_after_a_disconnect(tmp_path)
    rig.frames.control_requests.clear()
    rig.frames.controls["a"]["exposure"] = -8.0  # too short for the flash sequence (-6)
    rig.core.handle(cmd.ReadSettings())  # the exposure check runs after the settings
    rig.run_jobs()
    assert rig.frames.control_requests == [("a", {"exposure": -6.0})]


def test_unknown_control_name_does_not_stop_the_camera_from_opening() -> None:
    """core-controls F5: the layer refuses an unknown name; the service does not keep it."""
    import queue
    import time

    from helpers import wait_item

    from flopshot.cameras.service import CameraService, ServiceConfig
    from flopshot.cameras.test_layer import SyntheticImages, TestCameraLayer

    class StrictLayer(TestCameraLayer):
        def set_controls(self, controls: Any) -> dict[str, Any]:
            unknown = sorted(set(controls) - {"exposure", "gain"})
            if unknown:
                raise ValueError(f"unknown camera controls: {', '.join(unknown)}")
            return super().set_controls(controls)

    layer = StrictLayer(SyntheticImages(64, 32))
    items: queue.Queue[Any] = queue.Queue()
    service = CameraService("a", layer, items.put, ServiceConfig(mode="stream", reconnect_s=0.2))
    service.start()
    try:
        wait_item(items, lambda it: isinstance(it, CameraEvent) and it.kind == "connected")
        service.set_controls({"Exposure": -6.0})
        error = wait_item(items, lambda it: isinstance(it, CameraEvent) and it.kind == "error")
        assert error.detail.get("what") == "controls"
        service.set_controls({"exposure": -6.0})  # a good one is kept
        wait_item(items, lambda it: isinstance(it, CameraEvent) and it.kind == "controls")
        layer.unplug()
        wait_item(items, lambda it: isinstance(it, CameraEvent) and it.kind == "disconnected")
        layer.plug()
        wait_item(items, lambda it: isinstance(it, CameraEvent) and it.kind == "connected")
        assert service.connected
        assert layer.settings()["exposure"] == -6.0
        time.sleep(0.05)
    finally:
        service.stop()


def test_controls_kept_while_closed_that_the_layer_refuses_are_forgotten() -> None:
    import queue

    from helpers import wait_item

    from flopshot.cameras.service import CameraService, ServiceConfig
    from flopshot.cameras.test_layer import SyntheticImages, TestCameraLayer

    class StrictLayer(TestCameraLayer):
        def set_controls(self, controls: Any) -> dict[str, Any]:
            if set(controls) - {"exposure", "gain"}:
                raise ValueError("unknown camera controls")
            return super().set_controls(controls)

    layer = StrictLayer(SyntheticImages(64, 32))
    items: queue.Queue[Any] = queue.Queue()
    config = ServiceConfig(mode="stream", reconnect_s=0.2, controls={"Exposure": -6.0})
    service = CameraService("a", layer, items.put, config)
    service.start()
    try:
        wait_item(items, lambda it: isinstance(it, CameraEvent) and it.kind == "connected")
        assert service.connected
    finally:
        service.stop()
