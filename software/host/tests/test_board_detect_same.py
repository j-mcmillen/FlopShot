"""The sharpness and the saturation of a picture of the board use only the part of the picture with
the corners (issue #675). The values are those of the complete picture, bit for bit."""

from __future__ import annotations

import math

import cv2
import numpy as np
import pytest

from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.detect import _saturated, _sharpness, detect_board
from flopshot.synth.camcal import FastBoardRenderer, board_poses, calibration_rig


def sharpness_of_all(gray: np.ndarray, pts: np.ndarray, half: int) -> float:
    """The reference: the slopes of the complete picture."""
    g = gray.astype(np.float32)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3) / 8.0
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3) / 8.0
    mag = np.hypot(gx, gy)
    h, w = gray.shape
    r = max(2, half)
    values = []
    for x, y in pts:
        xi, yi = round(x), round(y)
        x0, x1 = max(0, xi - r), min(w, xi + r + 1)
        y0, y1 = max(0, yi - r), min(h, yi + r + 1)
        if x1 - x0 < 3 or y1 - y0 < 3:
            continue
        patch = g[y0:y1, x0:x1]
        contrast = float(patch.max() - patch.min())
        if contrast >= 10.0:
            values.append(float(mag[y0:y1, x0:x1].max()) / contrast)
    return float(np.median(values)) if values else math.nan


def saturated_of_all(gray: np.ndarray, pts: np.ndarray) -> float:
    """The reference: the mask of the complete picture."""
    mask = np.zeros(gray.shape, dtype=np.uint8)
    hull = cv2.convexHull(pts.astype(np.float32))
    cv2.fillConvexPoly(mask, np.rint(hull).astype(np.int32), 1)
    area = int(mask.sum())
    return float(np.count_nonzero((gray >= 255) & (mask > 0))) / area if area else 0.0


@pytest.fixture(scope="module")
def pictures() -> list[np.ndarray]:
    renderer = FastBoardRenderer(calibration_rig())
    return [i for _, p in renderer.pictures(board_poses(6, seed=7), seed=2) for i in p.values()]


def test_the_pictures_of_the_board(pictures: list[np.ndarray]) -> None:
    found = 0
    for image in pictures:
        for gain in (1.0, 3.0):  # with a gain, a part of the board is white
            gray = cv2.convertScaleAbs(image, alpha=gain)
            pts = detect_board(gray, DEFAULT_BOARD).corners_px
            if not len(pts):
                continue
            found += 1
            for half in (1, 3, 5):
                assert _sharpness(gray, pts, half) == sharpness_of_all(gray, pts, half)
            assert _saturated(gray, pts) == saturated_of_all(gray, pts)
    assert found >= len(pictures)


def test_corners_at_the_edges() -> None:
    random = np.random.default_rng(3)
    for k in range(200):
        gray = random.integers(0, 256, (60, 80), dtype=np.uint8)
        gray[gray > 200] = 255
        pts = random.uniform((-0.5, -0.5), (79.5, 59.5), (8, 2))
        half = 1 + k % 5
        assert _sharpness(gray, pts, half) == sharpness_of_all(gray, pts, half)
        assert _saturated(gray, pts) == saturated_of_all(gray, pts)


def test_no_corner_with_contrast() -> None:
    flat = np.full((60, 80), 90, dtype=np.uint8)
    assert math.isnan(_sharpness(flat, np.array([[20.0, 20.0]]), 3))
    assert math.isnan(_sharpness(flat, np.zeros((0, 2)), 3))
