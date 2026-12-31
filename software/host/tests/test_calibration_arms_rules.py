"""Issue #614, the review of pull request 617 (finding 7): one test for each rule alone. Some rules
have a second one behind them: each test here fails if only its own rule goes."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import reply
from test_calibration_arms import (
    CAMERA,
    FOCUS,
    SESSION,
    SETS,
    STATE,
    StepRig,
    _session_rig,
    t,  # noqa: F401
)

from flopshot.core import commands as cmd
from flopshot.core import tee, watch_light
from flopshot.core.arm import ArmNotSent
from flopshot.core.jobs import JobDone
from flopshot.core.safety import SafeLink
from flopshot.core.tee_fw import TeePrep
from flopshot.link.client import RequestTimeout

NOT_THERE = "The focus step and the pictures of the board are not active."


def test_the_step_check_of_the_command(t: StepRig, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    """Without the second check in ``_refusal``."""
    monkeypatch.setattr(t.core.light, "_refusal", lambda user: "")
    t.do(CAMERA, SESSION)
    assert t.arms() == [] and NOT_THERE in t.refused[0] and not t.core.light.requested


def _requested(t: StepRig) -> TeePrep:  # noqa: F811
    """The step has its request, and the settings of its arm job are done; no arm."""
    t.do(FOCUS, cmd.SetWatchLight("calibration", True))
    prep_fn = t.core.tee.arm_prep_fn()
    assert prep_fn is not None
    prep = prep_fn(SafeLink(t.rig.link))
    assert isinstance(prep, TeePrep) and prep.on and prep.want.light
    return prep


def test_the_arm_job_stops_at_the_settings(t: StepRig) -> None:  # noqa: F811
    """``arm_prep_fn`` alone: the controller refuses the ball gate, thus no arm command."""
    _requested(t)
    t.rig.link.settings["ball_gate"] = 0
    t.rig.link.replies["set ball_gate 1"] = reply("set", ok=False, text="Refused: no.")
    prep_fn = t.core.tee.arm_prep_fn()
    assert prep_fn is not None
    with pytest.raises(ArmNotSent, match="Refused: no."):
        prep_fn(SafeLink(t.rig.link))


def test_the_last_check_before_the_arm_command(t: StepRig) -> None:  # noqa: F811
    """``arm_refusal`` alone, with the settings that the arm job sent."""
    prep = _requested(t)
    refusal = t.core.tee.arm_refusal
    assert refusal(prep) == ""
    assert "request for the light" in refusal(dataclasses.replace(prep, on=False))
    assert "request for the light" in refusal(None)
    want = dataclasses.replace(prep.want, boot_id=prep.want.boot_id + 1)
    assert "restarted" in refusal(dataclasses.replace(prep, want=want))
    t.do(cmd.SetWatchLight("calibration", False))
    assert "request for the light" in refusal(prep)


def test_one_second_after_the_stop_of_the_user(t: StepRig) -> None:  # noqa: F811
    """The controller confirmed the ``stop``. The refused command does not come back later."""
    t.do(FOCUS, CAMERA)
    t.on()
    t.do(cmd.Stop())
    t.idle()
    assert not t.core.arm.stop_pending
    t.wait(0.9)
    t.do(CAMERA)
    assert t.arms() == ["ready 300"] and "Stop" in t.refused[-1]
    for _ in range(20):
        t.wait(0.5)
    assert t.arms() == ["ready 300"] and not t.core.light.requested
    t.do(CAMERA)
    assert t.arms() == ["ready 300"] * 2


def test_the_light_alone_holds_the_gate(t: StepRig) -> None:  # noqa: F811
    """No step and no session calibration: only the request of the setup preview."""
    t.enable()
    t.do(cmd.SetPreview(True), cmd.SetWatchLight("preview", True), cmd.Ready())
    t.on()
    assert not t.core.board.holds_gate and not t.core.calibration.session_cal_active
    assert t.core.tee_may_open() == watch_light.GATE_HELD


def test_the_request_closes_an_open_gate(t: StepRig) -> None:  # noqa: F811
    """Not only the start of the step."""
    t.enable()
    t.arm()
    t.state(gate="open", watch=False)
    n = len(t.sent())
    t.core.light._take("calibration")
    t.rig.run_jobs()
    assert "ball absent" in t.since(n)


def test_an_error_in_the_session_frames_ends_the_arm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = _session_rig(tmp_path, monkeypatch)
    s.run()
    monkeypatch.setattr(s.cal, "_take_frames", lambda *a: 1 / 0)
    s.start()
    n = len(s.sent())
    s.wait(0.05)
    assert any("ZeroDivisionError" in m for m in s.rig.messages("error"))
    assert "stop" in s.sent()[n:] and not s.core.light.requested and not s.cal.light_step


def test_the_frames_of_the_command_end_the_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = _session_rig(tmp_path, monkeypatch)
    solves: list[Any] = []
    monkeypatch.setattr(s.cal, "_submit_solve", lambda *a: solves.append(a))
    image: Any = np.zeros((800, 1280), dtype=np.uint8)
    n = len(s.sent())
    s.core.handle(cmd.RunSessionCalibration(frames_a=(image,), frames_b=(image,)))
    s.rig.run_jobs()
    assert s.cal.session_cal_active and len(solves) == 1
    assert "stop" in s.sent()[n:] and not s.core.light.requested and not s.cal.light_step


def test_a_refusal_does_not_keep_an_arm_without_flashes(t: StepRig) -> None:  # noqa: F811
    """``_refuse_step`` alone, without the ``stop`` that the command sends before it."""
    t.enable(lit=False)
    t.arm()
    t.state(gate="closed", watch=True)
    t.do(FOCUS)
    n = len(t.sent())
    t.core.light._refuse_step("calibration", "A reason.")
    t.wait(0.1)
    assert t.since(n) == ["stop"]


def test_the_command_of_the_session_step(t: StepRig) -> None:  # noqa: F811
    t.do(STATE, SESSION)
    assert t.new() == [*SETS, "ready 300"]


def test_the_settings_job_for_idle_does_not_run_beside_an_arm_job(t: StepRig) -> None:  # noqa: F811
    """The job waits in its queue when the arm job comes: it sends nothing. The settings come after
    the arm; no reason "Cancelled" stays."""
    t.enable()
    t.tick(3.0)
    t.core.handle(cmd.SetTeeWatch(False, t.core.tee.config))
    t.core.tee._idle_retry_ns = None
    t.rig.at(5.0)
    assert [tag for tag, *_ in t.rig.link_jobs.queued if tag == "tee_settings"]
    n = len(t.sent())
    t.core.handle(cmd.Ready())
    assert t.core.arm.arm_jobs_out
    for done in t.rig.link_jobs.run():
        t.core.handle(done)
    assert not [c for c in t.sent()[n:] if c.startswith("set ")]
    assert "ancelled" not in getattr(t.core.tee.idle_prep, "reason", "")


# ====================================================================== the new try for IDLE

LOST = RequestTimeout("no ack")


def _links(t: StepRig) -> None:  # noqa: F811
    for done in t.rig.link_jobs.run():
        t.core.handle(done)


def _arms(t: StepRig) -> None:  # noqa: F811
    for done in t.rig.arm_jobs.run():
        t.core.handle(done)


def _ready_while_the_idle_job_runs(t: StepRig) -> None:  # noqa: F811
    """The job for IDLE is in the queue, and R comes: the job stops, and it plans a new try. The
    arm job did not run yet."""
    t.enable()
    t.tick(3.0)
    t.core.handle(cmd.SetTeeWatch(True, t.core.tee.config))
    t.rig.at(4.0)
    assert [tag for tag, *_ in t.rig.link_jobs.queued if tag == tee.TAG_SETTINGS]
    t.core.handle(cmd.Ready())
    _links(t)
    assert t.core.tee._idle_retry_ns is not None and t.core.arm.arm_jobs_out


def _stop_and_wait(t: StepRig) -> list[str]:  # noqa: F811
    """The lines from the ``stop`` until 12 s after it."""
    n = len(t.sent())
    t.do(cmd.Stop())
    t.idle()
    for _ in range(24):
        t.wait(0.5)
    lines = t.since(n)
    assert lines[0] == "stop"
    return [x for x in lines[1:] if x != "get"]


def test_a_complete_arm_job_cancels_the_new_try(t: StepRig) -> None:  # noqa: F811
    _ready_while_the_idle_job_runs(t)
    _arms(t)
    assert t.arms() == ["ready 300"] and t.core.tee.arm_prep.on
    assert _stop_and_wait(t) == []


def test_after_a_good_arm_idle_does_not_show_the_text_of_a_failed_one(t: StepRig) -> None:  # noqa: F811
    t.enable()
    t.tick(3.0)
    replies = t.rig.link.replies
    replies["set ball_hold_s 120"] = replies["get"] = LOST
    t.do(cmd.Ready())
    del replies["set ball_hold_s 120"], replies["get"]
    assert t.arms() == [] and "did not arm" in t.tee_events()[-1].reason
    # The next job for IDLE loses its answer, and R comes in that time.
    t.rig.at(9.0)
    assert [tag for tag, *_ in t.rig.link_jobs.queued if tag == tee.TAG_SETTINGS]
    t.core.handle(cmd.Ready())
    replies["get"] = LOST
    _links(t)
    del replies["get"]
    _arms(t)
    assert t.arms() == ["ready 300"] and t.core.tee.arm_prep.on
    assert _stop_and_wait(t) == []
    assert t.tee_events()[-1].reason == ""


def test_an_arm_job_with_the_settings_for_off_does_not_cancel_the_new_try(t: StepRig) -> None:  # noqa: F811
    """A ``set`` of the arm fails: the arm goes with the settings of the tee watcher off. IDLE needs
    the settings for "on": they go after the ``stop``."""
    _ready_while_the_idle_job_runs(t)
    replies = t.rig.link.replies
    replies["set ball_hold_s 120"] = LOST
    _arms(t)
    del replies["set ball_hold_s 120"]
    prep = t.core.tee.arm_prep
    assert t.arms() == ["ready 300"] and prep.want.on and not prep.on and not prep.unknown
    assert t.rig.link.settings["ball_gate"] == 0
    assert _stop_and_wait(t)[-2:] == ["set ball_gate 1", "set ball_hold_s 120"]
    assert t.rig.link.settings["ball_gate"] == 1 and t.core.tee.idle_prep.on


def test_an_arm_job_that_stopped_does_not_cancel_the_new_try(t: StepRig) -> None:  # noqa: F811
    """Stop comes before the settings of the arm: they are not complete."""
    _ready_while_the_idle_job_runs(t)
    t.rig.link.settings["ball_gate"] = 0
    assert _stop_and_wait(t)[-2:] == ["set ball_gate 1", "set ball_hold_s 120"]
    assert t.arms() == [] and t.rig.link.settings["ball_gate"] == 1


@pytest.mark.parametrize("sent", [False, True])
def test_a_job_for_idle_that_sent_a_part_comes_again(t: StepRig, sent: bool) -> None:  # noqa: F811
    """The result of the job for IDLE comes after that of a complete arm job. If the job sent a
    part of its settings, the core does not know if they went before those of the arm (the job
    possibly ran after that arm, and another arm job stopped it): the settings go again."""
    t.enable()
    t.tick(3.0)
    t.do(cmd.Ready())
    watcher = t.core.tee
    assert watcher.arm_prep.on and watcher._arm_sent_all
    lines = (("watch_hz", 0, True, "", 19),) if sent else ()
    late = TeePrep(watcher.want(), False, "Cancelled.", lines, cancelled=True)
    t.core.handle(JobDone(tee.TAG_SETTINGS, late))
    again = _stop_and_wait(t)
    assert again[-1:] == (["set ball_hold_s 120"] if sent else [])
