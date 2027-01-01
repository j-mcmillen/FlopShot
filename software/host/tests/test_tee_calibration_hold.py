"""No detector of the ball while the pictures of a calibration run (issue #675, owner decision of
1 January 2027): the cycle of the pictures of the board, the focus step and the calibration frames.
The pictures with light and the health check go on. When the pictures stop, the detector operates
again, also while the calibration still holds the ball gate: at the release the gate can open at
once."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import tee_problems
from test_board_capture import HELD, BoardRig
from test_calibration_calframes import CalRig
from test_calibration_calframes_gate import placed, still_ball
from test_tee_core import TeeRig, _armed_and_watching
from test_tee_stream_flashes import StreamRig

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import tee as tee_module
from flopshot.core.frame_pictures import grey_picture
from flopshot.core.tee import FLASH_NOT_SEEN, NO_WATCH_FRAMES
from flopshot.teewatch import TeeWatcher
from flopshot.teewatch.types import TeeWatchConfig, TeeZone


def hold(t: TeeRig, on: bool) -> None:
    t.core.handle(cmd.SetFocusStep(on))
    t.rig.run_jobs()


def images_of(t: TeeRig, patch: pytest.MonkeyPatch) -> dict[str, list[tuple[int, float]]]:
    """The pictures that come to the live view of the board and to the focus step."""
    got: dict[str, list[tuple[int, float]]] = {"a": [], "b": []}

    def take(images: tuple[tuple[Any, int, Any], ...]) -> None:
        for camera, t_ns, image in images:
            got[camera].append((t_ns, float(np.asarray(image).mean())))

    patch.setattr(t.core.board, "on_lit_watch_images", take)
    return got


def test_stream_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    t = StreamRig(tmp_path)
    got = images_of(t, monkeypatch)
    decoded: list[float] = []

    def decode(payload: Any) -> Any:
        image = grey_picture(payload)
        decoded.append(float(np.asarray(image).mean()))
        return image

    monkeypatch.setattr(tee_module, "grey_picture", decode)
    hold(t, True)
    t.watch_on()
    t.run(3.0)
    # The ball is still for 3 s, but there is no detector, no status and no gate.
    assert not t.w.feeds() and t.core.tee.status is None and not t.present()
    assert t.core.tee.flash_ok is True and not tee_problems(t.rig)
    for values in got.values():
        assert len(values) >= 12 and min(mean for _, mean in values) > 20
    assert len(decoded) == len(got["a"]) + len(got["b"])  # no dark frame is decoded
    # Nothing changes, thus no event goes to the window.
    events = len(t.tee_events())
    t.run(2.0)
    assert len(t.tee_events()) == events
    # The end of the pictures: a reset, and the ball must be still for the complete time again.
    released = t.now_us / 1e6
    hold(t, False)
    assert ("reset",) in t.w.calls and t.core.tee.may_open() != "" and not t.present()
    t.run(0.8)
    assert t.w.feeds() and not t.present()
    t.run(1.2)
    assert t.present() and t.core.tee.status is not None and t.core.tee.status.t > released


def test_a_status_from_before_does_not_open_the_gate(tmp_path: Path) -> None:
    """A short hold: the status "placed" from before it does not count after it."""
    t = StreamRig(tmp_path)
    t.watch_on()
    t.run(0.9)
    assert t.core.tee.status is not None and not t.present()
    hold(t, True)
    t.run(0.3)
    hold(t, False)
    assert t.core.tee.status is None
    t.run(0.7)  # 1.9 s after the start, but less than 1 s after the release
    assert not t.present()
    t.run(1.0)
    assert t.present()


def test_stream_mode_without_light(tmp_path: Path) -> None:
    t = StreamRig(tmp_path)
    hold(t, True)
    t.watch_on()
    t.run(3.0)
    assert not tee_problems(t.rig)
    t.dark = "ab"
    t.run(2.5)
    assert any(FLASH_NOT_SEEN in f.text for f in tee_problems(t.rig))
    assert t.sent()[-1] == "stop" and not t.w.feeds()


def test_stream_mode_without_frames(tmp_path: Path) -> None:
    t = StreamRig(tmp_path)
    hold(t, True)
    t.watch_on()
    t.run(3.0)
    t.cameras = "a"
    t.run(2.5)
    assert any(f"{NO_WATCH_FRAMES} (camera B)" in f.text for f in tee_problems(t.rig))


def test_trigger_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    t = _armed_and_watching(tmp_path)
    got = images_of(t, monkeypatch)
    hold(t, True)
    fed = len(t.w.feeds())
    t.watch_frames(4.0)
    assert len(t.w.feeds()) == fed and not tee_problems(t.rig)
    assert t.core.tee.flash_ok is True and "ball present" not in t.sent()
    assert all(len(v) >= 30 and min(m for _, m in v[1:]) > 20 for v in got.values())
    t.watch_frames(3.0, lit_ok=False)
    assert any(FLASH_NOT_SEEN in f.text for f in tee_problems(t.rig))
    assert len(t.w.feeds()) == fed


def test_raw_stream(tmp_path: Path) -> None:
    """Without watch flashes the stream frames are only for the detector: none is used."""
    t = TeeRig(tmp_path, mode="stream")
    t.enable(lit=False)
    t.tick(1.1)
    for k in range(10):
        t.rig.frame("a", 1.2 + k * 0.1, image=t.scene.image_for(0, 0, "stream")[0])
        t.tick(1.2 + k * 0.1)
    fed = len(t.w.feeds())
    assert fed
    hold(t, True)
    for k in range(10):
        t.rig.frame("a", 2.3 + k * 0.1, image=t.scene.image_for(0, 0, "stream")[0])
        t.tick(2.3 + k * 0.1)
    assert len(t.w.feeds()) == fed
    hold(t, False)
    t.rig.frame("a", 3.4, image=t.scene.image_for(0, 0, "stream")[0])
    t.tick(3.4)
    assert len(t.w.feeds()) == fed + 1


def test_a_gone_check_that_waits_gets_its_frames(tmp_path: Path) -> None:
    t = StreamRig(tmp_path)
    t.watch_on()
    t.run(3.0)
    assert t.present()
    t.watch_off()
    t.shot()
    assert t.core.tee.gone is not None
    hold(t, True)
    t.scene.remove()
    t.watch_on()
    t.run(1.5)
    assert t.core.tee.gone is None
    info = t.core.tee.record_tee(1)
    assert info is not None and info.gone == "gone"
    fed = len(t.w.feeds())
    t.run(1.0)
    assert len(t.w.feeds()) == fed  # then the detector stops


# ================================================================== the detector operates again


def stopped(t: CalRig, seconds: float = 1.0) -> None:
    """The detector does not run: a still ball gives no frame for it, no status and no gate."""
    t.core.tick()
    fed = len(t.w.feeds())
    still_ball(t, seconds)
    assert len(t.w.feeds()) == fed and t.core.tee.status is None
    assert "ball present" not in t.sent()


def opens_at_once(t: CalRig, command: object) -> None:
    """``command`` releases the gate: 'ball present' goes at the same time, and the detector that
    runs gets no reset."""
    assert "ball present" not in t.sent() and t.core.tee_may_open()
    resets, now = t.w.calls.count(("reset",)), t.rig.clock.now_ns()
    t.core.handle(command)  # type: ignore[arg-type]
    assert t.w.calls.count(("reset",)) == resets and t.core.arm.gate_open_out
    t.rig.run_jobs()
    assert t.sent().count("ball present") == 1 and t.rig.clock.now_ns() == now
    status = t.core.tee._gate_before
    assert status is not None and status.state == "placed"


def go_to(t: BoardRig, phase: out.BoardPhase, patch: pytest.MonkeyPatch) -> None:
    """From the cycle to a phase after it, in the same arm."""
    if phase == "paused":
        t.board._pause("a test.")
        return
    patch.setattr(t.core._calibration_jobs, "submit", lambda *a, **k: None)  # it stays in work
    t.board._calculate()
    if phase != "calculating":
        t.board._set(phase, "The result.")


@pytest.mark.parametrize("phase", ["paused", "calculating", "done", "failed"])
def test_after_the_cycle_the_gate_opens_at_the_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, phase: out.BoardPhase
) -> None:
    t = BoardRig(tmp_path)
    t.begin(start_delay_s=30.0)
    stopped(t)
    go_to(t, phase, monkeypatch)
    placed(t)
    assert t.board.phase == phase and t.core.tee_may_open() == HELD
    opens_at_once(t, cmd.EndBoardCapture(calculate=False))


def test_cycle_pause_cycle_pause(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each stop of the pictures starts the detector from a reset: a status from before them does
    not count."""
    t = BoardRig(tmp_path)
    t.begin(start_delay_s=30.0)
    stopped(t)
    go_to(t, "paused", monkeypatch)
    placed(t)
    t.begin(start_delay_s=30.0, resume=True)
    assert t.board.phase == "start"
    stopped(t)
    go_to(t, "paused", monkeypatch)
    t.core.tick()
    assert t.core.tee.status is None
    still_ball(t, 0.7)  # not still for the complete time
    status = t.core.tee.status
    assert status is not None and status.state == "moving"
    placed(t)
    opens_at_once(t, cmd.EndBoardCapture(calculate=False))


def test_the_end_of_the_cycle_is_the_release(tmp_path: Path) -> None:
    """The user ends the pictures that run: the detector did not run, thus the ball must be still
    for the complete time."""
    t = BoardRig(tmp_path)
    t.begin(start_delay_s=30.0)
    stopped(t)
    t.core.handle(cmd.EndBoardCapture(calculate=False))
    assert not t.board.holds_gate and not t.core.arm.gate_open_out
    still_ball(t, 0.7)
    assert "ball present" not in t.sent()


def test_a_start_that_waits_for_the_light(tmp_path: Path) -> None:
    t = BoardRig(tmp_path)
    assert not t.board.pictures_run
    t.board._wait = cmd.StartBoardCapture()
    assert t.board.pictures_run and t.board.holds_gate


def test_the_frames_of_a_session_calibration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Off only while the frames are in work, not in the state without them."""
    t = CalRig(tmp_path, monkeypatch)
    t.core.handle(cmd.SetSessionCalibrationState(True))
    placed(t)
    t.run()
    assert t.cal.frames_in_work
    stopped(t)
    t.frames(t.start())
    assert t.cal.frames_in_work and t.core.tee.status is None
    t.end()
    assert not t.cal.frames_in_work and t.cal.session_cal_active and len(t.solves) == 1
    placed(t)
    assert t.core.tee_may_open().startswith("Session calibration is active")
    opens_at_once(t, cmd.SetSessionCalibrationState(False))


@pytest.mark.parametrize("by", ["cycle", "session"])
def test_stop_and_a_new_arm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, by: str) -> None:
    """``stop`` ends the pictures. A new arm while the calibration holds the gate: only a status of
    that arm counts, and the gate opens at the release."""
    t = BoardRig(tmp_path, monkeypatch=monkeypatch)
    if by == "cycle":
        t.begin(start_delay_s=30.0)
    else:
        t.run()
    stopped(t)
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.disarm()
    t.wait(0.1)
    assert not t.board.pictures_run and not t.cal.frames_in_work
    assert t.core.tee.status is None and t.core.tee_may_open()
    t.arm()
    assert t.core.tee.active and t.core.tee.status is None
    placed(t)
    end = cmd.EndBoardCapture(calculate=False)
    opens_at_once(t, end if by == "cycle" else cmd.SetSessionCalibrationState(False))


# ================================================================== the gate at the start


def test_ball_present_on_its_way_keeps_the_status(tmp_path: Path) -> None:
    """The pictures start between the send of 'ball present' and its ack: the record of a shot in
    that open gate has the place of the ball."""
    t = StreamRig(tmp_path)
    real = t.core.arm.ball_present
    t.core.arm.ball_present = lambda: False  # type: ignore[method-assign]
    t.watch_on()
    t.run(3.0)
    t.core.arm.ball_present = real  # type: ignore[method-assign]
    t.core.tee._present_refused_ns = None
    t.core.tee._gate_decision()
    answers = t.rig.gate_jobs.run()
    assert t.sent()[-1] == "ball present"
    t.core.handle(cmd.SetFocusStep(True))
    t.core.tick()
    assert t.core.tee.gate == "closed" and t.core.tee.status is not None
    for done in answers:
        t.core.handle(done)
    assert t.core.tee.gate == "open"
    t.watch_off()
    t.shot()
    info = t.core.tee.record_tee(1)
    assert info is not None and info.ready_dx_mm is not None and info.ready_dy_mm is not None
    assert info.still_s is not None and info.still_s >= 1.0


def test_an_open_gate_keeps_the_detector(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The gate is open when the pictures start, and it does not close at once: the detector goes on
    and closes it when the ball leaves."""
    t = TeeRig(tmp_path, mode="stream")
    t.enable(lit=False)
    t.tick(1.1)
    t.arm()
    now = 1.2

    def frames(seconds: float) -> None:
        nonlocal now
        image = t.scene.image_for(0, 0, None)[0]
        end = now + seconds
        while now < end:
            for camera in ("a", "b"):
                t.rig.frame(camera, now, image=np.array(image))  # type: ignore[arg-type]
            t.tick(now)
            now += 0.05

    frames(1.8)
    t.state(gate="open", watch=False)
    assert t.core.tee.gate == "open" and "ball present" in t.sent()
    asked: list[str] = []
    monkeypatch.setattr(t.core.arm, "ball_absent", lambda why: asked.append(why) or True)
    hold(t, True)
    assert asked == ["camera calibration"]
    fed = len(t.w.feeds())
    frames(0.5)
    assert len(t.w.feeds()) > fed and t.core.tee.status is not None
    t.scene.remove()
    frames(1.0)
    assert asked == ["camera calibration", "the ball left the tee (no_ball)"]
    t.state(gate="closed", watch=False)
    fed = len(t.w.feeds())
    frames(0.5)
    assert len(t.w.feeds()) == fed and t.core.tee.status is None  # closed: it stops


def test_a_late_result_of_before_the_change_is_dropped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The detector still has frames when the pictures start: their status does not count."""
    t = StreamRig(tmp_path)
    t.watch_on()
    t.run(0.8)
    with monkeypatch.context() as patch:
        patch.setattr(t.rig, "run_jobs", lambda: None)
        t.run(0.15)
    late = [d for d in t.rig.tee_jobs.run() if getattr(d.result, "status", None) is not None]
    assert late and t.core.tee.status is not None
    t.core.handle(cmd.SetFocusStep(True))
    t.core.tick()
    assert t.core.tee.status is None
    for done in late:
        t.core.handle(done)
    assert t.core.tee.status is None


@pytest.mark.parametrize("light", [0, 3, 40])
def test_the_light_is_the_same_as_in_the_view(light: int) -> None:
    """``TeeWatcher.light`` gives the same judgement as ``feed``, frame by frame."""
    config = TeeWatchConfig(zones={"a": TeeZone(160, 120, 50)}, lit=True)  # type: ignore[dict-item]
    one, two = TeeWatcher(config), TeeWatcher(config)
    random = np.random.default_rng(5)
    seen = []
    for k in range(60):
        lit = k % 2 == 0
        level = 12 + light * lit + 4 * np.sin(k)
        image = np.clip(random.normal(level, 2.0, (240, 320)), 0, 255).astype(np.uint8)
        got = one.light("a", k / 19, image, lit)
        assert got == two.feed("a", k / 19, image, lit).flash_seen
        seen.append(got)
    assert (True in seen) == (light == 40)
    assert one.status(60 / 19).views == {}
    assert one.light("b", 1.0, image, True) is None and one.light("a", 1.0, None, True) is None  # type: ignore[arg-type]
