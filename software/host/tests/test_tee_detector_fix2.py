"""The real tee watcher detector in the core: regression tests of the second app review
(re-check findings N1 and N4; the reviewers' scenes of app-recheck mytests/test_recheck_health.py
and test_recheck_club.py)."""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np
import pytest
from core_rig import Rig, S, reply, tee_problems
from test_tee_core import DELAY_S, PERIOD_US, TeeRig

from flopshot.core import commands as cmd
from flopshot.link.protocol import dumps_record
from flopshot.teewatch import TeeWatchConfig, TeeWatcher, TeeZone

W, H = 640, 400
ZONE = TeeZone(320, 200, 40)
R = 18
CONFIG = TeeWatchConfig(zones={"a": ZONE, "b": ZONE}, ball_r_ref_px={"a": 18.0, "b": 18.0})

# ---------------------------------------------------------------- N4: health check, flicker


def _watching(tmp_path: Path) -> TeeRig:
    t = TeeRig(tmp_path)
    t.w = TeeWatcher()  # type: ignore[assignment]
    t.core.handle(cmd.SetTeeWatch(True, CONFIG))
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


def _noise(img: np.ndarray, seed: int) -> np.ndarray:
    """``img`` with camera noise (sigma 2, seed ``seed``), as 8-bit grey. In place (fewer
    large temporary arrays); the result is the same as ``clip(rint(img + noise))``."""
    noisy = np.random.default_rng(seed).normal(0.0, 2.0, img.shape)
    noisy += img
    np.rint(noisy, out=noisy)
    np.clip(noisy, 0, 255, out=noisy)
    return noisy.astype(np.uint8)


def _scene(
    i: int, lit: bool, tt: float, *, room: float, depth: float, f: float, ball: bool, strobe: bool
) -> np.ndarray:
    k = 1.0 - depth * 0.5 * (1.0 + math.cos(2.0 * math.pi * f * tt))
    img = np.full((H, W), room * k + (15.0 if lit and strobe else 0.0))
    if ball:
        level = room * 1.5 * k + (150.0 if lit and strobe else 0.0)
        cv2.circle(img, (322 * 16, 198 * 16), R * 16, level, -1, cv2.LINE_AA, 4)
    return _noise(img, i)


CASES = [(0, 0.0, 100.0), (60, 0.1, 100.0), (60, 0.3, 120.0), (100, 0.1, 100.0)]


@pytest.mark.parametrize(("room", "depth", "f"), CASES)
def test_a_working_strobe_on_an_empty_tee_is_not_stopped(
    tmp_path: Path, room: float, depth: float, f: float
) -> None:
    """N4: room light that flickers (60 @ 30 %, 100 @ 10 %) made a working strobe on an
    empty tee look dark: the core stopped it ("Watch flash not seen")."""
    t = _watching(tmp_path)
    _frames(
        t,
        8.0,
        lambda i, lit, tt: _scene(i, lit, tt, room=room, depth=depth, f=f, ball=False, strobe=True),
    )
    assert not tee_problems(t.rig)
    assert "stop" not in t.sent()[3:]


@pytest.mark.parametrize(("room", "depth", "f"), CASES)
def test_a_dead_strobe_is_still_stopped(
    tmp_path: Path, room: float, depth: float, f: float
) -> None:
    t = _watching(tmp_path)
    _frames(
        t,
        8.0,
        lambda i, lit, tt: _scene(i, lit, tt, room=room, depth=depth, f=f, ball=True, strobe=False),
    )
    assert tee_problems(t.rig) and "ball present" not in t.sent()
    assert t.sent().count("stop") == 2  # the session start, and the problem


# ---------------------------------------------------------------- N1: the takeaway, stream


def _club_image(club_x: float | None, seed: int) -> np.ndarray:
    img = np.full((H, W), 30.0)  # the mat in room light (stream mode: no watch flash)
    ball = (322, 198)
    if club_x is not None:  # the club head behind the ball, 10 px gap, not in touch
        x0 = round(ball[0] - R - 10 - 60 - club_x)
        cv2.rectangle(img, (x0, ball[1] - 10), (x0 + 60, ball[1] + 28), 110.0, -1)
    cv2.circle(img, (ball[0] * 16, ball[1] * 16), R * 16, 160.0, -1, cv2.LINE_AA, 4)
    return _noise(img, seed)


def test_the_takeaway_does_not_close_the_gate_in_stream_mode(tmp_path: Path) -> None:
    """N1: in stream mode the scene rule ended "placed" when the club moved away beside the
    ball; the core sent "ball absent" in the backswing and the shot was gated."""
    rig = Rig(tmp_path, modes={"a": "stream", "b": "stream"}, tee_factory=TeeWatcher)
    rig.link.replies["ball present"] = reply("ball", text="Ball gate open for 120 s.")
    rig.link.replies["ball absent"] = reply("ball", text="The ball gate is closed.")
    rig.at(1.0)
    rig.ready(proto=3)
    rig.run_jobs()
    rig.core.handle(cmd.SetTeeWatch(True, dataclasses.replace(CONFIG, lit=False)))
    rig.run_jobs()
    rig.at(1.1)
    rig.run_jobs()
    rig.core.handle(cmd.Ready())
    rig.run_jobs()

    def state(gate: str) -> None:
        rec = {"t": "state", "state": "ready", "mode": "normal", "seconds": 300}
        rec.update({"gate": gate, "watch": False})
        rig.feed([dumps_record(rec)])
        rig.run_jobs()

    state("closed")
    log: list[tuple[float, str]] = []
    done = len(rig.link.commands)
    tt, i = 1.2, 0
    takeaway = 4.0  # the club is still beside the ball until 4.0 s, then the takeaway
    while tt < 6.0:
        x: float | None = 0.0
        if tt >= takeaway:
            x = 3000.0 * (tt - takeaway) ** 2
            x = None if x > 400 else x
        img = _club_image(x, i)
        for camera in ("a", "b"):
            rig.frame(camera, tt, image=img)  # type: ignore[arg-type]
        rig.at(tt)
        rig.run_jobs()
        for command in list(rig.link.commands)[done:]:
            if command.startswith("ball"):
                log.append((round(tt, 2), command))
                state("open" if command == "ball present" else "closed")
        done = len(rig.link.commands)
        tt += 0.05
        i += 1
    present = [t for t, c in log if c == "ball present"]
    assert present and present[0] < 4.0, log  # the gate opened while the club was still
    assert not [t for t, c in log if c == "ball absent"], log  # it stays open for the swing
