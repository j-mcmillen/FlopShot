"""The real tee watcher detector in the core: regression tests of the third app review
(final check findings F1, F2 and F5; the reviewer's scenes of final/mytests
test_fin_core_detect.py, test_fin_stream.py and test_fin_flicker_core.py)."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np
import pytest
from core_rig import Rig, S, reply
from test_tee_core import DELAY_S, PERIOD_US, TeeRig

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.tee import MOVING_ABSENT_S
from flopshot.link.protocol import dumps_record
from flopshot.teewatch import TeeWatchConfig, TeeWatcher, TeeZone

W, H = 640, 400
ZONE = TeeZone(320, 200, 40)
BALL = (322.0, 198.0)
R = 18
REF = {"a": 18.0, "b": 18.0}

#: The four scenes of F1: (name, reference radius, a second round object (x, y, r), ball r).
#: Each one peeled a bright region to nothing; the retry at half level then took a
#: percentile of no pixels: an exception for each frame, a dark view, "Watch flash not
#: seen" and a stop (trigger mode), or a stale status for ever (stream mode).
F1_SCENES = [
    ("no reference, a bright dot r 4.5 px", False, (422.0, 238.0, 4.5), R),
    ("no reference, the ball only", False, None, R),
    ("reference, a round object r 12 px", True, (392.0, 228.0, 12.0), R),
    ("reference, a ball image of 1.27 R", True, None, 22.9),
]
F1_IDS = [scene[0] for scene in F1_SCENES]

Dot = tuple[float, float, float] | None


def _f1_image(seed: int, lit: bool | None, dot: Dot, ball_r: float) -> np.ndarray:
    """Trigger mode: a black room, strobe light on the mat (+15) and the ball. Stream mode
    (``lit`` None): the mat and the ball in room light."""
    on = lit is None or lit
    img = np.full((H, W), 3.0 + (15.0 if on else 0.0))
    if on:
        centre = (round(BALL[0] * 16), round(BALL[1] * 16))
        cv2.circle(img, centre, round(ball_r * 16), 165.0, -1, cv2.LINE_AA, 4)
        if dot is not None:
            centre = (round(dot[0] * 16), round(dot[1] * 16))
            cv2.circle(img, centre, round(dot[2] * 16), 170.0, -1, cv2.LINE_AA, 4)
    return _noise(img, seed)


def _no_detector_errors(caplog: pytest.LogCaptureFixture) -> None:
    errors = [r for r in caplog.records if r.name.startswith("flopshot.teewatch")]
    assert not [r for r in errors if r.levelno >= logging.ERROR], errors[:1]


# ---------------------------------------------------------------- trigger mode (watch frames)


def _watching(tmp_path: Path, ref: bool) -> TeeRig:
    t = TeeRig(tmp_path)
    t.w = TeeWatcher()  # type: ignore[assignment]
    extra = {"ball_r_ref_px": REF} if ref else {}
    config = TeeWatchConfig(zones={"a": ZONE, "b": ZONE}, **extra)  # type: ignore[arg-type]
    t.core.handle(cmd.SetTeeWatch(True, config))
    t.rig.run_jobs()
    t.tick(1.1)
    t.arm()
    t.watch_start(2.0)
    t.state(gate="closed", watch=True)
    return t


def _frames(t: TeeRig, seconds: float, make: Callable[[int, bool, float], np.ndarray]) -> None:
    for _ in range(round(seconds * 1e6 / PERIOD_US)):
        i = t.frame_i
        t.frame_i += 1
        trig = (t.start_us + i * PERIOD_US) / 1e6
        img = make(i, i % 2 == 0, trig)
        ts = trig + DELAY_S
        t.rig.clock.set_ns(round(ts * S))
        for camera in ("a", "b"):
            t.rig.frame(camera, ts, image=img)  # type: ignore[arg-type]
        t.rig.run_jobs()
        if i % 4 == 0:
            t.tick(ts)


@pytest.mark.parametrize(("name", "ref", "dot", "ball_r"), F1_SCENES, ids=F1_IDS)
def test_f1_a_working_strobe_is_not_stopped_in_trigger_mode(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    name: str,
    ref: bool,
    dot: Dot,
    ball_r: float,
) -> None:
    t = _watching(tmp_path, ref)
    _frames(t, 8.0, lambda i, lit, tt: _f1_image(i, lit, dot, ball_r))
    assert not t.rig.of(out.FaultRaised), name
    assert "stop" not in t.sent()[3:], name
    event = t.tee_events()[-1]
    assert event.flash_ok is not False and event.status is not None
    assert event.status.state != "dark"
    if ball_r == R:  # the ball image of 1.27 R is at the edge of the range: not found
        assert "ball present" in t.sent() and event.status.state == "placed", name
    _no_detector_errors(caplog)


# ---------------------------------------------------------------- stream mode


class _Stream:
    """The core in stream mode with the real detector, the gate and its ``ball`` commands."""

    def __init__(self, tmp_path: Path, ref: bool = True) -> None:
        rig = Rig(tmp_path, modes={"a": "stream", "b": "stream"}, tee_factory=TeeWatcher)
        rig.link.replies["ball present"] = reply("ball", text="Ball gate open for 120 s.")
        rig.link.replies["ball absent"] = reply("ball", text="The ball gate is closed.")
        rig.at(1.0)
        rig.ready(proto=3)
        rig.run_jobs()
        extra = {"ball_r_ref_px": REF} if ref else {}
        config = TeeWatchConfig(zones={"a": ZONE, "b": ZONE}, **extra)  # type: ignore[arg-type]
        rig.core.handle(cmd.SetTeeWatch(True, config))
        rig.run_jobs()
        rig.at(1.1)
        rig.run_jobs()
        rig.core.handle(cmd.Ready())
        rig.run_jobs()
        self.rig = rig
        self.state("closed")

    def state(self, gate: str) -> None:
        rec = {"t": "state", "state": "ready", "mode": "normal", "seconds": 300}
        rec.update({"gate": gate, "watch": False})
        self.rig.feed([dumps_record(rec)])
        self.rig.run_jobs()

    def run(self, end: float, make: Callable[[int, float], np.ndarray]) -> list[tuple[float, str]]:
        """Stream frames at 20 Hz from 1.2 s to ``end``; the ``ball`` commands with their
        times. The controller answers with a ``state`` record."""
        rig = self.rig
        log: list[tuple[float, str]] = []
        done = len(rig.link.commands)
        tt, i = 1.2, 0
        while tt < end:
            frame = make(i, tt)
            for camera in ("a", "b"):
                rig.frame(camera, tt, image=frame)  # type: ignore[arg-type]
            rig.at(tt)
            rig.run_jobs()
            for command in list(rig.link.commands)[done:]:
                if command.startswith("ball"):
                    log.append((round(tt, 2), command))
                    self.state("open" if command == "ball present" else "closed")
            done = len(rig.link.commands)
            tt += 0.05
            i += 1
        return log

    def status(self) -> str:
        status = self.rig.core.tee.status
        return "-" if status is None else status.state


@pytest.mark.parametrize(("name", "ref", "dot", "ball_r"), F1_SCENES, ids=F1_IDS)
def test_f1_the_status_is_not_stale_in_stream_mode(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    name: str,
    ref: bool,
    dot: Dot,
    ball_r: float,
) -> None:
    s = _Stream(tmp_path, ref)
    log = s.run(5.0, lambda i, tt: _f1_image(i, None, dot, ball_r))
    assert s.status() not in ("stale", "dark", "-"), name
    if ball_r == R:
        assert s.status() == "placed" and ("ball present" in [c for _, c in log]), (name, log)
    _no_detector_errors(caplog)


def _float_scene() -> np.ndarray:
    return np.full((H, W), 20.0)


def _ball(img: np.ndarray, at: tuple[float, float] = BALL) -> None:
    cv2.circle(img, (round(at[0] * 16), round(at[1] * 16)), R * 16, 160.0, -1, cv2.LINE_AA, 4)


def _hand(img: np.ndarray, level: float) -> None:
    """A hand from above over the tee: a large ellipse and the forearm."""
    c = (round(BALL[0]) + 10, round(BALL[1]) - 25)
    cv2.ellipse(img, c, (70, 55), 0, 0, 360, level, -1)
    cv2.rectangle(img, (c[0] - 30, 0), (c[0] + 30, c[1]), level, -1)


def _noise(img: np.ndarray, seed: int) -> np.ndarray:
    """``img`` with camera noise (sigma 2, seed ``seed``), as 8-bit grey. In place (fewer
    large temporary arrays); the result is the same as ``clip(rint(img + noise))``."""
    noisy = np.random.default_rng(seed).normal(0.0, 2.0, img.shape)
    noisy += img
    np.rint(noisy, out=noisy)
    np.clip(noisy, 0, 255, out=noisy)
    return noisy.astype(np.uint8)


@pytest.mark.parametrize("fraction", [0.5, 0.65, 0.8, 1.0])
def test_f2_a_hand_that_takes_the_ball_and_stays_closes_the_gate(
    tmp_path: Path, fraction: float
) -> None:
    """F2: the ball is placed; at 5.0 s a hand covers it; at 5.5 s the ball is in the hand,
    and the hand stays over the tee until 11.5 s. The keep rule held "placed" (the hand kept
    the ball image bright) and the gate stayed open until the hand went away."""

    def make(i: int, tt: float) -> np.ndarray:
        img = _float_scene()
        if 5.0 <= tt < 11.5:
            _hand(img, 20.0 + 140.0 * fraction)
        if tt < 5.5:
            _ball(img)
        return _noise(img, i)

    s = _Stream(tmp_path)
    log = s.run(9.0, make)
    present = [t for t, c in log if c == "ball present"]
    absent = [t for t, c in log if c == "ball absent"]
    assert present and present[0] < 5.0, log
    assert absent and 5.0 < absent[0] <= 6.5, log


def test_f2_a_round_object_that_moves_in_the_zone_closes_the_gate(tmp_path: Path) -> None:
    """F2: the ball is placed; at 5.0 s it is taken away and a round object of the ball size
    moves in the zone (a ball in a hand that waves). The status was "moving" for 7 s, and
    "moving" never closed the gate. Now "moving" for more than 3 s sends 'ball absent'."""

    def make(i: int, tt: float) -> np.ndarray:
        img = _float_scene()
        if tt < 5.0:
            _ball(img)
        else:
            x = BALL[0] + 20.0 * math.sin(2 * math.pi * 0.8 * (tt - 5.0))
            y = BALL[1] + 12.0 * math.cos(2 * math.pi * 0.5 * (tt - 5.0))
            _ball(img, (x, y))
        return _noise(img, i)

    s = _Stream(tmp_path)
    log = s.run(10.0, make)
    present = [t for t, c in log if c == "ball present"]
    absent = [t for t, c in log if c == "ball absent"]
    assert present and present[0] < 5.0, log
    assert absent, log
    assert 5.0 + MOVING_ABSENT_S <= absent[0] <= 5.0 + MOVING_ABSENT_S + 0.5, log
    assert s.status() == "moving"


def test_f2_moving_for_a_short_time_does_not_close_the_gate(tmp_path: Path) -> None:
    """A ball that the user moves a little (for 1.5 s) and that is still again keeps the
    gate open (the 3 s are not complete)."""

    def make(i: int, tt: float) -> np.ndarray:
        img = _float_scene()
        if 5.0 <= tt < 6.5:
            _ball(img, (BALL[0] + 8.0 * math.sin(2 * math.pi * (tt - 5.0)), BALL[1]))
        else:
            _ball(img)
        return _noise(img, i)

    s = _Stream(tmp_path)
    log = s.run(9.0, make)
    assert [c for _, c in log] == ["ball present"], log


def test_f2_the_ball_taken_away_closes_the_gate_at_once(tmp_path: Path) -> None:
    def make(i: int, tt: float) -> np.ndarray:
        img = _float_scene()
        if tt < 5.0:
            _ball(img)
        return _noise(img, i)

    s = _Stream(tmp_path)
    log = s.run(7.0, make)
    absent = [t for t, c in log if c == "ball absent"]
    assert absent and 5.0 < absent[0] <= 5.7, log


# ---------------------------------------------------------------- F5: dead strobe, flicker


def _flicker(
    i: int, lit: bool, tt: float, *, room: float, depth: float, f: float, strobe: bool
) -> np.ndarray:
    k = 1.0 - depth * 0.5 * (1.0 + math.cos(2.0 * math.pi * f * tt))
    return _noise(np.full((H, W), room * k + (15.0 if lit and strobe else 0.0)), i)


#: The flicker frequencies of F5 (near odd multiples of half the watch rate, 9.5 Hz) for
#: which round 2 gave no fault with a dead strobe, and round 1 gave one.
F5_DEAD = [(120, 0.3, 123.75), (120, 0.3, 123.45), (120, 0.3, 104.55), (120, 0.3, 104.8)]


@pytest.mark.parametrize(("room", "depth", "f"), F5_DEAD)
def test_f5_a_dead_strobe_in_flickering_light_is_stopped(
    tmp_path: Path, room: float, depth: float, f: float
) -> None:
    t = _watching(tmp_path, True)
    _frames(
        t, 16.0, lambda i, lit, tt: _flicker(i, lit, tt, room=room, depth=depth, f=f, strobe=False)
    )
    assert t.rig.of(out.FaultRaised) and "ball present" not in t.sent()
    assert t.tee_events()[-1].flash_ok is False


#: N4: a working strobe on an empty tee in room light that flickers (must not stop).
N4_WORKING = [(0, 0.0, 100.0), (60, 0.1, 100.0), (60, 0.3, 120.0), (100, 0.1, 100.0)]


@pytest.mark.parametrize(("room", "depth", "f"), N4_WORKING)
def test_f5_a_working_strobe_in_flickering_light_is_not_stopped(
    tmp_path: Path, room: float, depth: float, f: float
) -> None:
    t = _watching(tmp_path, True)
    _frames(
        t, 8.0, lambda i, lit, tt: _flicker(i, lit, tt, room=room, depth=depth, f=f, strobe=True)
    )
    assert not t.rig.of(out.FaultRaised)
    assert "stop" not in t.sent()[3:]
