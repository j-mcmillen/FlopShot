"""The learning of the distance from the radar to the impact in the core (issue #546): which shots
count, and when the value goes to the controller."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from core_rig import Rig, reply
from test_core_controls import jsonl

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.analysis import LiveSummary, LiveWrite, summary_of, task_name
from flopshot.core.offset_learning import (
    FAR_SHOTS,
    FAR_TEXT,
    NOT_CURVE_TEXT,
    OFF_TEXT,
    OLD_FIRMWARE_TEXT,
    SETTING,
    _ArmSend,
)
from flopshot.core.settings_rules import controller_warning
from flopshot.link.client import LinkError
from flopshot.sim import settings as cfg
from flopshot.storage.writer import WriteResult


def make_rig(tmp_path: Path, *, proto: int = 10, **settings: Any) -> Rig:
    rig = Rig(tmp_path)
    rig.link.settings = cfg.default_settings(proto)
    rig.link.settings.update({"club_auto": 2, **settings} if proto >= 10 else settings)
    rig.ready(proto=proto)
    rig.at(2.0)
    rig.link.commands.clear()
    return rig


def shot(rig: Rig, number: int, mm: float = 90.0, **fields: Any) -> None:
    """A complete shot record, as ``shot_finished`` gives it. The core has no live analysis."""
    at = number * 1_000_000
    record = {
        "trigger": "radar",
        "flags": {"aborted": False},
        "club_speed_mps": 10.0,
        "club_pass_us": at,
        "impact_pred_us": at + 5000,
        "settings": {SETTING: 50},
        "mic_us": at + round(mm * 100),
        **fields,
    }
    item: Any = SimpleNamespace(number=number, controller_record=record)
    rig.core.offset.on_shot(item, analysis=rig.core.analysis is not None)


def shots(rig: Rig, count: int, mm: float = 90.0, first: int = 1) -> None:
    for number in range(first, first + count):
        shot(rig, number, mm)


def sent(rig: Rig) -> list[str]:
    return [c for c in rig.link.commands if c.startswith("set impact")]


def status(rig: Rig) -> out.ImpactOffsetStatus:
    return rig.of(out.ImpactOffsetStatus)[-1]


def test_the_value_goes_to_the_controller_after_three_shots(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    assert (status(rig).in_use, status(rig).start_mm, status(rig).shots) == (True, 50, 0)
    shots(rig, 2)
    rig.run_jobs()
    assert sent(rig) == [] and "1 more good shot " in status(rig).text
    shot(rig, 3)
    assert status(rig).waiting_mm == 65
    rig.run_jobs()
    assert sent(rig) == ["set impact_offset_mm 65"]
    s = status(rig)
    assert (s.present_mm, s.learned_mm, s.shots, s.start_mm, s.waiting_mm) == (65, 65, 3, 50, None)
    assert rig.of(out.ControllerSettings)[-1].values[SETTING] == 65
    assert not rig.of(out.SettingsApplied)  # it is not an answer to a command of the user
    assert [(e["old"], e["new"]) for e in jsonl(rig, "settings")] == [(50, 65)]
    rig.at(3.0)
    rig.run_jobs()
    assert len(sent(rig)) == 1  # one time


@pytest.mark.parametrize(
    ("fw", "values"), [("0.15.1", ["0"]), ("0.16.0", ["-15"]), ("0.16.0-sim", ["-15"])]
)
def test_only_firmware_0_16_0_gets_a_negative_distance(
    tmp_path: Path, fw: str, values: list[str]
) -> None:
    """The ball is before the radar: the impact comes before the pass (issue #690)."""
    rig = make_rig(tmp_path)
    rig.core.hello = dataclasses.replace(rig.core.hello, fw=fw)
    for number in range(1, 4):  # a start value of 50 mm
        shot(rig, number, mm=-123.0, impact_pred_us=number * 1_000_000 - 12_000)
    rig.run_jobs()
    assert sent(rig)[0].split()[-1] == values[0]


def test_a_value_waits_for_the_end_of_an_arm_and_no_stop_goes(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.state_ready(300)
    assert rig.core.arm.armed
    shots(rig, 3)
    for seconds in (10, 100, 200):
        rig.at(seconds)
        rig.state_ready(300)  # an extension
        rig.run_jobs()
    assert sent(rig) == [] and not [c for c in rig.link.commands if c in ("stop", "disarm")]
    assert status(rig).waiting_mm == 65
    assert status(rig).text == "A new value waits: 65 mm, used from the next arm."
    rig.feed(['@{"t":"state","state":"idle","reason":"timeout"}'], 210)
    rig.at(211)
    rig.run_jobs()
    assert sent(rig) == ["set impact_offset_mm 65"]
    assert status(rig).waiting_mm is None


def test_with_protocol_11_the_value_goes_while_the_strobe_is_armed(tmp_path: Path) -> None:
    """Issue #625: between two shots, with no ``stop`` and no arm command."""
    rig = make_rig(tmp_path, proto=11)
    rig.state_ready(300)
    shots(rig, 2)
    rig.run_jobs()
    assert sent(rig) == []
    shot(rig, 3)
    assert status(rig).text == "A new value waits: 65 mm, used from the next shot."
    rig.run_jobs()
    assert rig.core.arm.armed and sent(rig) == ["set impact_offset_mm 65"]
    assert (status(rig).present_mm, status(rig).waiting_mm) == (65, None)
    words = {c.split()[0] for c in rig.link.commands}
    assert words <= {"get", "set"} and not rig.messages("warning")


@pytest.mark.parametrize("name", ["shot", "stop", "arm", "unknown"])
def test_with_protocol_11_the_value_waits_for_a_shot_and_for_a_clear_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    rig = make_rig(tmp_path, proto=11)
    rig.state_ready(300)
    arm = rig.core.arm
    if name == "shot":
        monkeypatch.setattr(rig.core, "_shot_needs_its_mode", lambda: True)
    elif name == "stop":
        arm.stop_pending = True
    elif name == "arm":
        arm._arm_jobs_out = 1
    else:
        arm._start_unknown = True
    shots(rig, 3)
    rig.run_jobs()
    assert sent(rig) == [] and status(rig).waiting_mm == 65
    monkeypatch.undo()
    arm.stop_pending, arm._arm_jobs_out, arm._start_unknown = False, 0, False
    rig.at(3.0)
    rig.run_jobs()
    assert sent(rig) == ["set impact_offset_mm 65"]


def test_a_shot_that_starts_before_the_set_gives_no_warning(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, proto=11)
    rig.state_ready(300)
    rig.link.replies["set impact_offset_mm 65"] = reply("set", False, cfg.OFFSET_IN_SHOT)
    shots(rig, 3)
    rig.run_jobs()
    rig.at(3.0)
    rig.run_jobs()
    assert len(sent(rig)) == 1 and status(rig).present_mm == 50 and not rig.messages("warning")
    rig.link.replies.clear()
    rig.at(4.5)  # 2 s after the refusal
    rig.run_jobs()
    assert len(sent(rig)) == 2 and status(rig).present_mm == 65


def arm_with_a_waiting_value(rig: Rig) -> None:
    """R in the moment in which the value is learned: the tick did not send it."""
    rig.core.offset._retry_ns = rig.clock.now_ns() + 1
    shots(rig, 3)
    rig.core.offset._retry_ns = 0
    rig.core.handle(cmd.Ready())
    rig.run_jobs()


def test_a_value_goes_before_the_command_of_the_next_arm(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    arm_with_a_waiting_value(rig)
    commands = rig.link.commands
    arm = next(i for i, c in enumerate(commands) if c.startswith("ready"))
    assert commands.index("set impact_offset_mm 65") < arm
    assert len(sent(rig)) == 1 and status(rig).present_mm == 65
    assert [(e["old"], e["new"]) for e in jsonl(rig, "settings") if e["name"] == SETTING] == [
        (50, 65)
    ]


@pytest.mark.parametrize("answer", [reply("set", False, "Refused."), LinkError("no answer")])
def test_a_problem_with_the_value_does_not_prevent_the_arm(tmp_path: Path, answer: Any) -> None:
    rig = make_rig(tmp_path)
    rig.link.replies["set impact_offset_mm 65"] = answer
    arm_with_a_waiting_value(rig)
    assert any(c.startswith("ready") for c in rig.link.commands)
    assert status(rig).present_mm == 50 and status(rig).waiting_mm == 65
    assert any("did not take the learned distance" in m for m in rig.messages("warning"))


def test_a_refused_value_is_sent_again_later(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.link.replies["set impact_offset_mm 65"] = reply("set", False, "Refused.")
    shots(rig, 3)
    rig.run_jobs()
    rig.at(10.0)
    rig.run_jobs()
    assert len(sent(rig)) == 1
    rig.link.replies.clear()
    rig.at(40.0)
    rig.run_jobs()
    assert len(sent(rig)) == 2 and status(rig).present_mm == 65


def test_an_arm_between_the_decision_and_the_send_stops_the_send(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    shots(rig, 3)  # the job is in the queue
    rig.state_ready(300)
    rig.run_jobs()
    assert sent(rig) == [] and status(rig).waiting_mm == 65
    assert not rig.messages("warning")


@pytest.mark.parametrize(
    ("proto", "settings", "text"),
    [
        (9, {}, OLD_FIRMWARE_TEXT),
        (10, {"club_auto": 1}, NOT_CURVE_TEXT),
        (10, {"club_auto": 0}, NOT_CURVE_TEXT),
    ],
)
def test_nothing_goes_without_the_radar_curve(
    tmp_path: Path, proto: int, settings: dict[str, Any], text: str
) -> None:
    rig = make_rig(tmp_path, proto=proto, **settings)
    shots(rig, 5)
    rig.run_jobs()
    rig.at(40.0)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert sent(rig) == []
    assert (status(rig).in_use, status(rig).text) == (False, text)


def test_the_switch_stops_the_send_and_the_shots_still_count(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.core.handle(cmd.SetOffsetLearning(False))
    shots(rig, 3)
    rig.run_jobs()
    assert sent(rig) == [] and not status(rig).enabled
    assert (status(rig).shots, status(rig).text) == (3, OFF_TEXT)
    rig.core.handle(cmd.SetOffsetLearning(True))
    rig.run_jobs()
    assert sent(rig) == ["set impact_offset_mm 65"]


def test_a_rejected_shot_tells_its_reason(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    shot(rig, 1, mic_us=None)
    shot(rig, 2, club_pass_us=None)
    assert status(rig).shots == 0
    first, second = rig.messages("info")[-2:]
    assert "record 1 is not used" in first and "no microphone time" in first
    assert "record 2 is not used" in second and "no pass time" in second


def test_after_some_far_shots_the_page_tells_to_set_the_distance(tmp_path: Path) -> None:
    """The true distance is 125 mm and the value is 50 mm: the sound is 7.5 ms after each
    prediction."""
    rig = make_rig(tmp_path)
    shots(rig, FAR_SHOTS - 1, 125)
    assert "3 more good shots" in status(rig).text
    shot(rig, 20, mic_us=None)  # another reason: no effect on the count
    shot(rig, 21, 125)
    assert status(rig).text == FAR_TEXT.format(FAR_SHOTS) and "by hand" in status(rig).text
    shot(rig, 22, 125)
    assert "in the last 6 shots" in status(rig).text and status(rig).shots == 0
    rig.run_jobs()
    assert sent(rig) == []  # no automatic change
    shot(rig, 23)  # a good shot
    assert "2 more good shots" in status(rig).text
    shots(rig, FAR_SHOTS, 125, first=30)
    assert status(rig).text == FAR_TEXT.format(FAR_SHOTS)
    rig.core.handle(cmd.ChangeSetting(SETTING, 120))  # the user measured it
    rig.run_jobs()
    assert "3 more good shots" in status(rig).text


@pytest.mark.parametrize("arm", [False, True])
def test_a_set_in_the_queue_is_cancelled_with_the_switch(tmp_path: Path, arm: bool) -> None:
    rig = make_rig(tmp_path)
    if arm:
        rig.core.offset._retry_ns = rig.clock.now_ns() + 1
    shots(rig, 3)
    if arm:
        rig.core.offset._retry_ns = 0
        rig.core.handle(cmd.Ready())
    rig.core.handle(cmd.SetOffsetLearning(False))
    rig.run_jobs()
    assert sent(rig) == [] and not rig.messages("warning")
    assert arm is any(c.startswith("ready") for c in rig.link.commands)


def test_a_set_in_the_queue_is_cancelled_when_the_value_is_not_the_wanted_one(
    tmp_path: Path,
) -> None:
    rig = make_rig(tmp_path)
    shots(rig, 3)  # 65 mm is in the queue
    rig.core.offset.user_value(100)
    rig.run_jobs()
    assert "set impact_offset_mm 65" not in sent(rig)


def test_the_value_that_the_controller_has_is_also_a_value_of_the_user(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    shots(rig, 3)
    rig.run_jobs()
    rig.core.handle(cmd.ApplySettings({SETTING: 65}))
    rig.run_jobs()
    assert (status(rig).start_mm, status(rig).shots, status(rig).present_mm) == (65, 0, 65)


def test_no_text_of_a_new_learning_while_it_is_off(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    shots(rig, 2)
    rig.core.offset.new_session_calibration()
    assert any("learns the distance" in m for m in rig.messages("info"))
    rig = make_rig(tmp_path / "off")
    shots(rig, 2)
    rig.core.handle(cmd.SetOffsetLearning(False))
    rig.core.offset.new_session_calibration()
    assert not any("learns the distance" in m for m in rig.messages("info"))
    assert status(rig).shots == 0


def test_the_start_value_after_a_firmware_update_in_the_session(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, proto=9)
    assert status(rig).start_mm is None
    rig.core.controller_settings = {**cfg.default_settings(10), "club_auto": 2}
    rig.core.offset.poll()
    assert status(rig).start_mm == 50
    shots(rig, 3)
    assert status(rig).learned_mm == 65  # not the median alone


def test_with_the_analysis_a_shot_waits_for_its_launch_time_and_counts_once(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.core.analysis = object()  # type: ignore[assignment]
    shots(rig, 3)
    assert status(rig).shots == 0
    offset = rig.core.offset
    offset.on_analysis(1, 1_012_000.0)  # 120 mm, the microphone gives 90 mm
    offset.on_analysis(2, None)  # a failed analysis: the microphone
    offset.on_analysis(3, None)
    offset.on_analysis(3, 3_012_000.0)  # the analysis is repeated
    offset.on_analysis(3, 3_012_000.0)
    offset.on_analysis(99, 1.0)  # a record that the learning does not know
    assert offset.learning.shots == 3 and offset.learning.median_mm == 120
    rig.core.analysis = None


@pytest.mark.parametrize(("launch_us", "ok", "median"), [(1_012_000.0, True, 120), (None, True, 90),
                                                      (1_012_000.0, False, 90)])  # fmt: skip
def test_the_result_of_the_writer_gives_the_launch_time(
    tmp_path: Path, launch_us: float | None, ok: bool, median: int
) -> None:
    rig = make_rig(tmp_path)
    rig.core.analysis = object()  # type: ignore[assignment]
    shot(rig, 1)
    summary = LiveSummary("ok", {}, None, 1, None, launch_us=launch_us)
    value = LiveWrite(1, tmp_path, 1, tmp_path / "analysis.json", summary)
    error = None if ok else "the disk is full"
    rig.core._on_analysis_written(
        WriteResult("task", None, ok, None, error, 0.0, name=task_name(1), value=value)
    )
    assert rig.core.offset.learning.median_mm == median
    rig.core.analysis = None


def test_a_shot_with_a_bounce_does_not_count(tmp_path: Path) -> None:
    """Issue #627: after a bounce, the launch time of the images is an estimate from the path after
    the bounce. The distance must not learn from it, and also not from the microphone."""
    rig = make_rig(tmp_path)
    rig.core.analysis = object()  # type: ignore[assignment]
    shot(rig, 1)
    shape = {"result": "partial", "times": {"launch_us": 1_012_000.0}}
    summary = summary_of(shape | {"quality": {"flags": [{"name": "ball_bounced"}]}})
    assert summary.bounced and not summary_of(shape).bounced
    value = LiveWrite(1, tmp_path, 1, tmp_path / "analysis.json", summary)
    rig.core._on_analysis_written(
        WriteResult("task", None, True, None, None, 0.0, name=task_name(1), value=value)
    )
    assert rig.core.offset.learning.shots == 0
    rig.core.analysis = None


def test_a_record_that_was_not_written_uses_the_microphone(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    rig.core.analysis = object()  # type: ignore[assignment]
    shot(rig, 1)
    rig.core._on_written(WriteResult("shot", 1, False, None, "the disk is full", 0.0))
    assert rig.core.offset.learning.median_mm == 90
    rig.core.analysis = None


def test_a_new_session_calibration_starts_again_from_the_start_value(tmp_path: Path) -> None:
    rig = make_rig(tmp_path)
    shots(rig, 3)
    rig.run_jobs()
    rig.core.offset.new_session_calibration()
    rig.run_jobs()
    assert sent(rig) == ["set impact_offset_mm 65", "set impact_offset_mm 50"]
    rig.core.offset.on_analysis(3, 3_012_000.0)  # an analysis of a shot of before
    assert (status(rig).shots, status(rig).learned_mm) == (0, None)


@pytest.mark.parametrize(
    "command", [cmd.ChangeSetting(SETTING, 100), cmd.ApplySettings({SETTING: 100})]
)
def test_a_value_of_the_user_is_a_new_start_value(tmp_path: Path, command: Any) -> None:
    rig = make_rig(tmp_path)
    shots(rig, 3)
    rig.run_jobs()
    rig.core.handle(command)
    rig.run_jobs()
    rig.at(3.0)
    rig.run_jobs()
    assert sent(rig)[-1] == "set impact_offset_mm 100"
    assert (status(rig).start_mm, status(rig).shots, status(rig).present_mm) == (100, 0, 100)


def test_the_launch_time_comes_from_a_result_that_did_not_fail() -> None:
    assert summary_of({"result": "good", "times": {"launch_us": 12.5}}).launch_us == 12.5
    assert summary_of({"result": "failed", "times": {"launch_us": 12.5}}).launch_us is None
    for times in (None, {}, {"launch_us": None}, {"launch_us": "x"}):
        assert summary_of({"result": "good", "times": times}).launch_us is None


# ----- the warning of the controller with an accepted value (issue #625) -------------------------


def warned(rig: Rig) -> list[str]:
    return [t for t in rig.messages("warning") if "Warning:" in t]


def take(rig: Rig, mm: int, *, warning: bool, arm: bool = False) -> None:
    """The controller takes the value ``mm`` of the learning, with or without its warning."""
    text = f"impact_offset_mm {mm}" + (f"\n{cfg.CLUB_CURVE_WAIT}" if warning else "")
    if arm:
        rig.core.offset._arm_send = _ArmSend(mm, 50, rig.core.boot, True, True, text, True)
        rig.core.offset.on_arm_prepared()
    else:
        outcome = out.SettingOutcome(SETTING, mm, "set")
        rig.core.offset.on_done(outcome, "", controller_warning(text))


def test_the_warning_of_a_learned_value_comes_one_time(tmp_path: Path) -> None:
    rig = make_rig(tmp_path, proto=11)
    take(rig, 135, warning=True)
    take(rig, 142, warning=True)
    take(rig, 150, warning=True, arm=True)
    (text,) = warned(rig)
    assert text.endswith(cfg.CLUB_CURVE_WAIT)
    take(rig, 120, warning=False)
    take(rig, 135, warning=True, arm=True)  # it was solved: a new warning
    assert len(warned(rig)) == 2
    rig.core.offset.user_value(100)
    take(rig, 135, warning=True)
    assert len(warned(rig)) == 3
