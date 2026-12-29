"""The tee watcher and the camera layer at the frame rate of the real cameras in stream mode: a
frame each 8 ms, one of 13 with the light of a watch flash (issue #532)."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from core_rig import tee_problems
from integration_rig import start_app
from tee_scenes import ZONE, config, scene
from test_camera_service_opencv import usb_device
from test_core_arm_sim import push_ready
from test_tee_integration import _wait
from test_tee_stream_flashes import StreamRig

from flopshot.cameras.opencv_layer import OpenCvCameraLayer, OpenCvConfig
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CameraSetup
from flopshot.runner.simulate import make_sim_setup
from flopshot.sim.stream import StreamShutters
from flopshot.teewatch import TeeWatcher
from flopshot.teewatch.watcher import LIT_GAP_MAX_S

TWO_BALLS = [(ZONE.cx - 24.0, ZONE.cy), (ZONE.cx + 24.0, ZONE.cy)]
#: The shutter is closed for 2 ms of 8 ms: 1 of 4 watch flashes is in no frame (as in the trial).
SHUTTERS = StreamShutters(period_us=8000, exposure_us=6000, delay_us=14_000)
FLASH_S = 0.105
FLASH_HINT = "Camera B did not see the last watch flashes"


# ====================================================================== the detector


def _watch(w: TeeWatcher, start: float, n: int, balls: Any, lit_b: bool = True) -> float:
    """``n`` watch flashes. ``lit_b`` False: camera B gives only the dark frames."""
    dark, lit = scene(balls, lit=False), scene(balls, lit=True)
    for k in range(n):
        t = start + k * FLASH_S
        for c in ("a", "b"):
            w.feed(c, t, dark, False)  # type: ignore[arg-type]
            if c == "a" or lit_b:
                w.feed(c, t + 0.008, lit, True)  # type: ignore[arg-type]
    return start + (n - 1) * FLASH_S + 0.008


def test_flashes_between_two_exposures_do_not_make_the_status_stale() -> None:
    w = TeeWatcher(config())
    t = _watch(w, 0.0, 12, TWO_BALLS)
    assert w.status(t).state == "several"
    last = t
    for _ in range(9):  # up to 0.95 s without a flash in the frames of camera B
        t = _watch(w, t + FLASH_S - 0.008, 1, TWO_BALLS, lit_b=False)
        assert t - last < LIT_GAP_MAX_S
        assert w.status(t).state == "several"
    t = _watch(w, t + FLASH_S, 1, TWO_BALLS, lit_b=False)
    status = w.status(t)
    assert (status.state, status.hint) == ("stale", FLASH_HINT)


def test_the_ball_gate_needs_a_lit_frame_of_the_last_half_second() -> None:
    """The exception is not for "placed": an old image of a ball does not open the gate."""
    w = TeeWatcher(config())
    ball = [(ZONE.cx, ZONE.cy)]
    t = _watch(w, 0.0, 16, ball)
    assert w.status(t).state == "placed"
    states = []
    for _ in range(6):
        t = _watch(w, t + FLASH_S - 0.008, 1, ball, lit_b=False)
        states.append(w.status(t))
    assert [s.state for s in states] == ["placed"] * 4 + ["stale"] * 2
    assert states[-1].hint == FLASH_HINT


def test_a_camera_without_frames_is_stale_after_half_a_second() -> None:
    w = TeeWatcher(config())
    t = _watch(w, 0.0, 12, TWO_BALLS)
    dark, lit = scene(TWO_BALLS, lit=False), scene(TWO_BALLS, lit=True)
    for _ in range(6):
        t += FLASH_S
        w.feed("a", t - 0.008, dark, False)
        w.feed("a", t, lit, True)
    status = w.status(t)
    assert (status.state, status.hint) == ("stale", "No frames from camera B")


def test_no_search_for_a_ball_in_an_unlit_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    from flopshot.teewatch import watcher

    calls: list[int] = []
    real = watcher.find_spots
    monkeypatch.setattr(watcher, "find_spots", lambda *a: calls.append(1) or real(*a))
    w = TeeWatcher(config())
    _watch(w, 0.0, 5, TWO_BALLS)
    assert len(calls) == 10  # the lit frames of the two cameras
    w = TeeWatcher(config(lit=False))
    w.feed("a", 0.0, scene(TWO_BALLS, lit=False), False)
    assert len(calls) == 11


# ====================================================================== the core


def test_the_flashes_of_the_real_cameras_keep_the_status(tmp_path: Path) -> None:
    """The frames of the two cameras each 8 ms in simulated time. Camera B loses the light of 5 and
    then of 7 flashes, one after the other."""
    t = StreamRig(tmp_path, real=True, shutters=SHUTTERS)
    t.scene.remove()
    t.watch_on()
    t.run(3.0)
    states = set()
    for seconds, dark in ((0.55, "b"), (1.0, ""), (0.75, "b"), (1.0, "")):
        t.dark = dark
        for _ in range(round(seconds / 0.05)):
            t.run(0.05)
            status = t.core.tee._shown_status()
            assert status is not None
            states.add(status.state)
    assert "stale" not in states, states
    assert not tee_problems(t.rig)


# ====================================================================== the complete app


class SceneCapture:
    """An OpenCV capture of the scene of a simulated camera: BGR frames of 1280 x 800, one each
    8 ms. It keeps only the newest frame, as DirectShow."""

    def __init__(self, layer: Any, lit: np.ndarray, dark: np.ndarray) -> None:
        self.source, self.due, self.clock = layer.source, layer._stream_due, layer.clock
        self.pictures = {
            v: cv2.cvtColor(p, cv2.COLOR_GRAY2BGR) for v, p in ((True, lit), (False, dark))
        }
        self.next_ns = 0
        self.lost = self.given = 0
        self.values: dict[int, float] = {}

    def isOpened(self) -> bool:  # noqa: N802 (OpenCV name)
        return True

    def release(self) -> None:
        return None

    def get(self, prop: int) -> float:
        return self.values.get(prop, 0.0)

    def set(self, prop: int, value: float) -> bool:
        self.values[prop] = value
        return True

    def read(self) -> tuple[bool, np.ndarray | None]:
        now = self.clock()
        if not self.next_ns:
            self.next_ns = self.due(now)
        following = self.due(self.next_ns)
        while following <= now:  # nobody read this frame in time
            self.lost += 1
            self.next_ns, following = following, self.due(following)
        t = self.next_ns
        time.sleep(max(0, t - self.clock()) / 1e9)
        self.next_ns, self.given = following, self.given + 1
        opens = t - self.source.shutters.delay_us * 1000
        closes = opens + self.source.shutters.exposure_us * 1000
        lit = any(opens <= f <= closes for f in list(self.source._watch_ns))
        return True, self.pictures[lit].copy()


def _other_work(stop: threading.Event) -> None:
    """A thread that computes in Python (as a solver or the user interface)."""
    while not stop.is_set():
        sum(i * i for i in range(2000))


def _computer_loss(captures: dict[str, SceneCapture], seconds: float = 1.0) -> float:
    """The part of the frames that two threads lose which only read: the load of the computer."""
    before = [(x.lost, x.given) for x in captures.values()]
    end = time.monotonic() + seconds

    def read(capture: SceneCapture) -> None:
        while time.monotonic() < end:
            capture.read()

    threads = [threading.Thread(target=read, args=(x,)) for x in captures.values()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    parts = []
    for x, (lost, given) in zip(captures.values(), before, strict=True):
        parts.append((x.lost - lost) / max(1, x.lost - lost + x.given - given))
    return max(parts)


def test_a_stream_session_at_125_frames_each_second(tmp_path: Path) -> None:
    """The test needs the time of a real computer. If it fails while the computer is so busy that
    two threads which only read also lose frames, it tells nothing about the app: skipped. But if
    the app lost much more than these threads, the fault is in the app: the test fails."""
    captures: dict[str, SceneCapture] = {}
    try:
        _stream_session(tmp_path, captures)
    except AssertionError:
        app_loss = max((x.lost / max(1, x.lost + x.given) for x in captures.values()), default=1.0)
        loss = _computer_loss(captures)
        if _too_busy(loss, app_loss):
            pytest.skip(
                f"the computer is too busy: it loses {loss:.0%} of the frames without the app, "
                f"and {app_loss:.0%} with it"
            )
        raise


def _too_busy(loss: float, app_loss: float) -> bool:
    """``loss``: the part of the frames that the computer loses without the app. Up to 30 %, a loss
    of more than half of the frames with the app is a fault of the app."""
    return loss > 0.3 or (loss > 0.1 and app_loss <= 0.5)


def test_a_large_loss_of_the_app_is_not_skipped() -> None:
    assert [_too_busy(*x) for x in ((0.05, 0.4), (0.17, 0.4), (0.17, 0.95), (0.3, 0.9))] == [
        False,
        True,
        False,
        False,
    ]
    assert _too_busy(0.6, 0.95)


def _stream_session(tmp_path: Path, captures: dict[str, SceneCapture]) -> None:
    """The real threads, the OpenCV layer and the real detector, while another thread computes.
    Before issue #532: more than 90 % of the frames were lost, "Watch flash not seen"."""
    setup = make_sim_setup(seed=5, stream=SHUTTERS)
    lit, dark = scene(TWO_BALLS, lit=True), scene(TWO_BALLS, lit=False)
    captures.update({c: SceneCapture(layer, lit, dark) for c, layer in setup.layers.items()})
    cameras = {}
    for n, c in enumerate(("a", "b")):
        device = usb_device(n, None, None, ("0C45", "636D"))
        layer = OpenCvCameraLayer(
            lambda d=device: d,  # type: ignore[misc]
            OpenCvConfig.for_mode("stream"),
            opener=lambda _i, _api, c=c: captures[c],  # type: ignore[misc]
            controls_for=lambda _d: None,
        )
        cameras[c] = CameraSetup(layer, "stream")
    stop = threading.Event()
    worker = threading.Thread(target=_other_work, args=(stop,), daemon=True)
    app, events = start_app(tmp_path, setup, cameras=cameras)
    try:
        app.command(cmd.SetTeeWatch(True, config()))
        events.wait(out.TeeEvent, pred=lambda e: e.enabled)
        worker.start()
        push_ready(app)
        core: Any = app.core
        _wait(lambda: core.tee.status is not None and core.tee.status.state == "several")
        before = {c: (x.lost, x.given) for c, x in captures.items()}
        states = []
        end = time.monotonic() + 5.0
        while time.monotonic() < end:
            states.append(core.tee._shown_status().state)
            time.sleep(0.02)
        for c, x in captures.items():
            lost, given = x.lost - before[c][0], x.given - before[c][1]
            assert lost < 0.3 * (lost + given), f"camera {c}: {lost} lost, {given} given"
    finally:
        stop.set()
        app.end()
        setup.close()
    assert set(states) == {"several"}, {s: states.count(s) for s in set(states)}
    assert not events.of(out.Message, pred=lambda e: "too slow" in e.text)
    assert not tee_problems(events)
