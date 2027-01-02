"""False ball images of synthetic objects that are round but not a ball (issue #694).

    python tools/false_ball_objects.py [--count 100] [--seed 99] [--flashes 2] [--jobs 4]

For each type of object it makes ``--count`` random pictures and counts the objects that give a ball
image, with and without the second search of step 14 (``dimball.find_hidden``; vision-design.md
section 7.3). It prints numbers only. The same seed gives the same pictures and the same numbers.

The pictures are synthetic: smooth light on a dark background, blur, noise and the compression of
the real frames. They have no mat, no club and no ball. The rates are not the rates of a real room:
use them only to compare two versions of the detector or two limits.
"""

from __future__ import annotations

import argparse
import math
import os
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import cv2
import numpy as np

from flopshot.analysis.detect import dimball
from flopshot.analysis.detect.classic import ClassicDetector
from flopshot.analysis.detect.interface import DetectContext

SHAPE = (800, 1280)
#: The radius range of a real camera pair (px).
R_MIN, R_MAX = 38.6, 66.9
#: The light that the black level hides (grey levels): not the value of the finder (7.0).
BLACK = 6.0

KINDS = (
    "ellipsoid",
    "shoe with a dark strap",
    "box with round corners",
    "leg with a round end",
    "cylinder",
    "short cut cylinder",
    "soft spot",
)


def picture(kind: str, rng: np.random.Generator) -> np.ndarray:
    """A random object: half width 36 px to 58 px, level 14 to 45, each direction."""
    turn = rng.uniform(0.0, 2.0 * math.pi)
    width = rng.uniform(36.0, 58.0)
    level = rng.uniform(14.0, 45.0)
    cx, cy = rng.uniform(400.0, 900.0), rng.uniform(250.0, 550.0)
    yy, xx = np.mgrid[: SHAPE[0], : SHAPE[1]].astype(float)
    a = (xx - cx) * math.cos(turn) + (yy - cy) * math.sin(turn)
    b = (yy - cy) * math.cos(turn) - (xx - cx) * math.sin(turn)
    if kind == "soft spot":
        side = rng.uniform(0.8, 1.2)
        light = level * np.exp(-(a**2 + (b / side) ** 2) / (2.0 * (0.5 * width) ** 2))
    else:
        # ``q`` is 1 on the outline.
        if kind == "ellipsoid":
            q = (a / (rng.uniform(1.15, 1.6) * width)) ** 2 + (b / width) ** 2
        elif kind == "shoe with a dark strap":
            q = (a / (rng.uniform(1.2, 1.7) * width)) ** 2 + (b / width) ** 2
        elif kind == "box with round corners":
            n = rng.uniform(3.0, 6.0)
            q = (np.abs(a) / width) ** n + (np.abs(b) / (width * rng.uniform(0.9, 1.3))) ** n
        elif kind == "leg with a round end":
            q = (np.minimum(a, 0.0) / width) ** 2 + (b / width) ** 2
        elif kind == "cylinder":
            q = (b / width) ** 2 + (a / (rng.uniform(1.5, 3.0) * width)) ** 8
        elif kind == "short cut cylinder":
            q = (b / width) ** 2 + (a / (rng.uniform(0.9, 1.3) * width)) ** 6
        else:
            raise ValueError(f"unknown object: {kind}")
        light = (level + BLACK) * np.where(q < 1.0, np.maximum(1.0 - q, 0.0), 0.0) ** rng.uniform(
            0.4, 0.8
        )
        if kind == "shoe with a dark strap":
            strap = np.abs(a - rng.uniform(-0.5, 0.5) * width) < 8.0
            light = np.where(strap, 0.3 * light, light)
    image = cv2.GaussianBlur(1.0 + light, (0, 0), 1.0) + rng.normal(0.0, 0.7, SHAPE)
    grey = np.clip(np.rint(image - BLACK), 0, 255).astype(np.uint8)
    good, blocks = cv2.imencode(".jpg", grey, [cv2.IMWRITE_JPEG_QUALITY, 92])
    assert good
    return cv2.imdecode(blocks, cv2.IMREAD_GRAYSCALE)


def count_kind(job: tuple[str, int, int, int]) -> tuple[int, int, int]:
    """Of the objects of one type: how many give a ball image without the second search, how many
    with it, and how many with it that gave none without it."""
    kind, count, seed, flashes = job
    cv2.setNumThreads(1)
    rng = np.random.default_rng(seed)
    context = DetectContext("a", 0, flashes, R_MIN, R_MAX, None, None, flashes)
    without = with_it = new = 0
    for _ in range(count):
        image = picture(kind, rng)
        after = bool(ClassicDetector().detect(image, context).balls)
        second = dimball.find_hidden
        dimball.find_hidden = lambda *args: list(args[-1])
        try:
            before = bool(ClassicDetector().detect(image, context).balls)
        finally:
            dimball.find_hidden = second
        without += before
        with_it += after
        new += after and not before
    return without, with_it, new


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--seed", type=int, default=99)
    parser.add_argument("--flashes", type=int, default=2)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    jobs = [(kind, args.count, args.seed, args.flashes) for kind in KINDS]
    if args.jobs <= 1:
        results = [count_kind(job) for job in jobs]
    else:
        with ProcessPoolExecutor(args.jobs) as pool:
            results = list(pool.map(count_kind, jobs))
    print(
        f"detector {ClassicDetector.version}, {args.count} objects of each type, seed {args.seed},"
        f" {args.flashes} flashes: objects with a ball image"
    )
    print(f"{'object':24s}{'first search only':>20s}{'with the second':>18s}{'new':>6s}")
    for kind, (without, with_it, new) in zip(KINDS, results, strict=True):
        print(f"{kind:24s}{without:20d}{with_it:18d}{new:6d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
