"""The computing time of each step for a frame in stream mode (issue #532; not a test: run it by
hand). It does not open a camera.

    python tests/bench_stream_path.py [--repeat N]

Synthetic frames of 1280 x 800. In stream mode a frame comes each 8 ms from each camera, and one of
13 has the light of a watch flash. For each step the output gives the median and the 95th
percentile of the time, how often the step runs each second for the two cameras, and the part of
one processor thread that this needs. The time of the JPEG decoder is that of OpenCV: with the
real cameras, DirectShow decodes the frames in its own threads, with another decoder.
"""

from __future__ import annotations

import argparse
import statistics
import time
from collections.abc import Callable

import cv2
import numpy as np
from tee_scenes import IN_ZONE, ZONE, config, scene

from flopshot.calibration.presence import fixture_presence
from flopshot.cameras.interface import Frame, RawFrame
from flopshot.cameras.payload import from_opencv
from flopshot.cameras.ring import FrameRing
from flopshot.core.frame_pictures import mean_level
from flopshot.teewatch import TeeWatcher

FRAMES_HZ = 250.0  # two cameras, a frame each 8 ms
FLASHES_HZ = 19.0  # two cameras, a watch flash each 105 ms
PERIOD_NS = 8_000_000


def step(name: str, hz: float, fn: Callable[[int], object], repeat: int) -> None:
    times = []
    for i in range(repeat):
        start = time.perf_counter()
        fn(i)
        times.append((time.perf_counter() - start) * 1e3)
    median, p95 = statistics.median(times), sorted(times)[int(0.95 * len(times))]
    print(f"{name:44s} {median:8.2f} {p95:8.2f} {hz:6.0f} {median * hz / 10:7.0f} %", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--repeat", type=int, default=100)
    n = parser.parse_args().repeat
    two = [(ZONE.cx - 24.0, ZONE.cy), (ZONE.cx + 24.0, ZONE.cy)]
    dark = scene([IN_ZONE], lit=False)
    grey = [np.ascontiguousarray(np.roll(dark, i, 0)) for i in range(16)]
    bgr = [cv2.cvtColor(g, cv2.COLOR_GRAY2BGR) for g in grey[:8]]
    jpeg = cv2.imencode(".jpg", dark, [cv2.IMWRITE_JPEG_QUALITY, 90])[1]
    ring = FrameRing()

    def push(i: int) -> None:
        image = np.empty((800, 1280), np.uint8)
        raw = RawFrame(i * PERIOD_NS, image, "png-gray8", 1280, 800)
        ring.push(Frame.from_raw("a", i, raw), False)
        ring.expire(i * PERIOD_NS)

    for i in range(300):
        push(i)
    print(f"{'step':44s} {'median':>8s} {'p95':>8s} {'1/s':>6s} {'thread':>9s}   (ms)")
    step("JPEG decode to BGR (OpenCV)", FRAMES_HZ, lambda i: cv2.imdecode(jpeg, 1), n)
    for turn in (0, 180):
        step(
            f"camera layer: BGR to grey, rotation {turn}",
            FRAMES_HZ,
            lambda i, turn=turn: from_opencv(bgr[i % 8], 1280, 800, "MJPG", "DirectShow", turn),
            n,
        )
    step("camera service: frame into the ring", FRAMES_HZ, lambda i: push(300 + i), n)
    step("light measure of one frame", FRAMES_HZ, lambda i: mean_level(grey[i % 16]), n)
    for name, balls in (("no ball", []), ("one ball", [IN_ZONE]), ("two balls", two)):
        unlit, lit = scene(balls, lit=False), scene(balls, lit=True)
        watcher = TeeWatcher(config())

        def flash(i: int, w: TeeWatcher = watcher, u: np.ndarray = unlit, v: np.ndarray = lit):
            w.feed("a", i * 0.105, u, False)
            w.feed("a", i * 0.105 + 0.008, v, True)

        step(f"tee watcher: one watch flash, {name}", FLASHES_HZ, flash, n)
    lit = scene(two, lit=True)
    few = max(3, n // 20)
    step(
        "presence check (calibration state only)",
        2.0,
        lambda i: fixture_presence([lit] * 10, [lit] * 10, None),
        few,
    )
    step("PNG of one frame of a record", 0.0, lambda i: cv2.imencode(".png", dark), few)


if __name__ == "__main__":
    main()
