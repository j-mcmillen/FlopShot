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
    assert rig.link.commands == ["get", "get"]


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
        3,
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
    assert answer.values["flash_count"] == 3 and answer.text == text
    assert rig.core.session_settings["flash_count"] == 3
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
    assert rig.link.commands == ["get"]
    assert rig.messages("error")


@pytest.mark.parametrize("name", ["Flash", "flash count", "flash_count\nready", "", "a;b"])
def test_change_setting_with_a_bad_name_sends_nothing(tmp_path: Path, name: str) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.core.handle(cmd.ChangeSetting(name, 4))
    rig.run_jobs()
    assert rig.link.commands == ["get"]


def test_setting_text() -> None:
    assert setting_text(4) == "4"
    assert setting_text(4.0) == "4"
    assert setting_text(7.5) == "7.5"
    assert setting_text(" delay ") == "delay"
    assert setting_text(-1) == "-1"
    assert setting_text(False) is None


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
    rig.core.handle(cmd.Reconnect("b"))
    assert rig.frames.reconnects == ["b"]
    calls: list[int] = []
    rig.core._reconnect_link = lambda: calls.append(1)
    rig.core.handle(cmd.Reconnect("controller"))
    assert calls == [1]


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
