"""The ball gate of the tee watcher and the calibration frames (issue #79, correction 10): while
the state "session calibration" holds the gate, the tee watcher does not ask for ``ball present``.
A request in the queue would always be refused at its send, but until then it refuses
``calframes``. The detector of the ball does not run in that state (issue #675). The rig of
``test_calibration_calframes.py``: the fake detector sees a still ball after the state."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from test_calibration_calframes import ALL, RUN, CalRig
from test_tee_core import PERIOD_US

from flopshot.core import commands as cmd
from flopshot.core.arm import TAG_CAL_FRAMES, TAG_GATE_OPEN

#: The time between two stream frames: 8 in the time between two watch flashes.
STEP_S = 2 * PERIOD_US / 8 / 1e6


@pytest.fixture
def t(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CalRig:
    rig = CalRig(tmp_path, monkeypatch)
    # The presence check would end the state: here only the user ends it.
    monkeypatch.setattr(rig.cal, "_presence_in_flight", True)
    return rig


def still_ball(t: CalRig, seconds: float = 1.5) -> None:
    """The watch frames start, and the stream frames show a still ball in the light of each watch
    flash (issue #527)."""
    lit, *_ = t.scene.image_for(0, 0, "lit")
    dark, *_ = t.scene.image_for(0, 0, "unlit")
    t.state(gate="closed", watch=True)
    t.watch_start(t.now + 0.005)
    for k in range(round(seconds / STEP_S)):
        for camera in "ab":
            # One watch flash each 2 periods of 52.6 ms: in the 2nd frame of 8.
            t.push(camera, t.now, np.array(lit if k % 8 == 1 else dark))
        t.wait(STEP_S)
        t.rig.run_jobs()


def no_status(t: CalRig) -> None:
    """The state holds the gate: the detector does not run, also with a still ball."""
    still_ball(t)
    assert t.cal.session_cal_active and t.core.tee.gate == "closed"
    assert t.core.tee.status is None and not t.rig.core.tee.watcher.feeds()  # type: ignore[union-attr]


def asked(t: CalRig, monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Each call of ``ArmManager.ball_present``: the state "session calibration" at the call."""
    calls: list[bool] = []
    real = t.core.arm.ball_present

    def ball_present() -> bool:
        calls.append(t.cal.session_cal_active)
        return real()

    monkeypatch.setattr(t.core.arm, "ball_present", ball_present)
    return calls


def test_no_request_while_the_state_holds_the_gate(
    t: CalRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After the end of the state the request comes when the ball was still for the complete time,
    not after the time of a refusal."""
    calls = asked(t, monkeypatch)
    t.core.handle(cmd.SetSessionCalibrationState(True))
    no_status(t)
    t.core.tee._gate_decision()
    assert calls == [] and t.core.tee._present_refused_ns is None
    assert not t.core.arm.gate_open_out
    t.core.handle(cmd.SetSessionCalibrationState(False))
    assert calls == [] and not t.core.arm.gate_open_out
    still_ball(t)
    assert calls == [False]
    assert t.sent().count("ball present") == 1


def test_a_placed_ball_during_a_calibration_gives_no_request(
    t: CalRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """From the start of the run to the solve job, with a still ball from before the start."""
    calls = asked(t, monkeypatch)
    t.core.handle(cmd.SetSessionCalibrationState(True))
    no_status(t)
    t.run()
    assert t.number() == 1
    t.core.tee._gate_decision()
    t.frames(t.start())
    t.end()
    still_ball(t)
    assert t.solves == [ALL] and calls == [] and "ball present" not in t.sent()


def test_a_request_from_before_the_state_goes_first(
    t: CalRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``ball present`` is in the queue when the run starts: ``calframes`` is queued only after
    that job is done (it is refused at its send), and no new request comes."""
    jobs = t.rig.gate_jobs
    with monkeypatch.context() as patch:
        patch.setattr(t.core.arm, "ball_present", lambda: False)
        still_ball(t)
    assert t.core.tee.may_open() == "" and t.core.tee.gate == "closed"
    calls = asked(t, monkeypatch)
    t.core.tee._gate_decision()  # the request goes into the queue
    assert [tag for tag, *_ in jobs.queued] == [TAG_GATE_OPEN] and calls == [False]
    t.core.handle(RUN)
    for _ in range(3):
        t.core.tick()
        assert t.cal._run is not None and t.cal._run.phase == "gate"
        assert t.rig.arm_jobs.queued == []
    assert t.core.arm.gate_open_out
    t.rig.run_jobs()  # the gate jobs: ``ball present`` (refused at its send), ``ball absent``
    t.core.tick()
    assert t.cal._run is not None and t.cal._run.phase == "asked"
    assert "ball present" not in t.sent() and not t.core.arm.gate_open_out
    assert t.number() == 1 or [tag for tag, *_ in t.rig.arm_jobs.queued] == [TAG_CAL_FRAMES]
    t.core.tee._gate_decision()
    assert calls == [False]
    t.rig.run_jobs()
    assert t.number() == 1
