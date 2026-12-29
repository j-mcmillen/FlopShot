"""The focus measure of the setup preview (cameras/focus.py, issue #36)."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from flopshot.cameras import focus as focus_module
from flopshot.cameras.focus import BestFocus, centre_region, focus_value, to_gray


def scene(width: int = 640, height: int = 400, seed: int = 3, noise: bool = True) -> np.ndarray:
    """A sharp synthetic scene: a checker pattern, a ball and noise."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:height, 0:width]
    image = (((xx // 8) + (yy // 8)) % 2 * 160 + 40).astype(np.uint8)
    cv2.circle(image, (width // 2, height // 2), height // 10, 250, -1)
    if not noise:
        return image
    noise_values = rng.integers(-10, 10, size=image.shape)
    return np.clip(image.astype(np.int16) + noise_values, 0, 255).astype(np.uint8)


def test_sharper_image_gives_a_larger_value() -> None:
    sharp = scene()
    values = [focus_value(sharp)]
    for sigma in (1.0, 2.0, 4.0):
        values.append(focus_value(cv2.GaussianBlur(sharp, (0, 0), sigma)))
    assert values == sorted(values, reverse=True)
    assert values[0] > 5 * values[-1]


def test_only_the_centre_region_counts() -> None:
    image = np.full((400, 640), 100, np.uint8)
    edges = scene()
    image[:40, :] = edges[:40, :]  # sharp detail at the top edge only
    assert focus_value(image) == pytest.approx(0.0)
    assert focus_value(image, fraction=1.0) > 0.0


def test_centre_region_size_and_position() -> None:
    image = np.arange(100 * 200, dtype=np.uint32).reshape(100, 200)
    region = centre_region(image, 0.5)
    assert region.shape == (50, 100)
    assert region[0, 0] == image[25, 50]
    assert centre_region(np.zeros((2, 2), np.uint8)).shape == (2, 2)
    with pytest.raises(ValueError):
        centre_region(image, 0.0)


def test_colour_and_small_images() -> None:
    grey = scene()
    colour = cv2.cvtColor(grey, cv2.COLOR_GRAY2BGR)
    assert focus_value(colour) == pytest.approx(focus_value(grey), rel=1e-3)
    assert to_gray(grey[:, :, None]).shape == grey.shape
    assert focus_value(np.zeros((2, 2), np.uint8)) == 0.0
    with pytest.raises(ValueError):
        to_gray(np.zeros((4, 4), np.float32))


def test_best_focus_keeps_the_largest_median_until_reset() -> None:
    best = BestFocus(frames=5)
    assert best.best is None
    assert best.add(5.0) == 5.0
    assert best.add(3.0) == 5.0  # median of 5 and 3 is 4
    # One noisy frame does not set the best value: the median of 5 frames in a row does.
    assert best.add(50.0) == 5.0  # median(5, 3, 50) = 5
    for _ in range(3):
        best.add(8.0)
    assert best.best == 8.0  # median(3, 50, 8, 8, 8) = 8
    best.reset()
    assert best.best is None
    assert best.add(2.0) == 2.0


def test_noise_does_not_hide_a_small_focus_step() -> None:
    """Review of milestone 4 (focus_study.py): with camera noise and JPEG, the step from
    2 px to 3 px of blur must be larger than the spread from frame to frame."""
    rng = np.random.default_rng(1)
    sharp = scene(noise=False)

    def frame(sigma: float) -> np.ndarray:
        blurred = cv2.GaussianBlur(sharp, (0, 0), sigma).astype(np.float32)
        noisy = np.clip(blurred + rng.normal(0, 8, sharp.shape), 0, 255).astype(np.uint8)
        ok, data = cv2.imencode(".jpg", noisy, [cv2.IMWRITE_JPEG_QUALITY, 85])
        assert ok
        return cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)

    at2 = [focus_value(frame(2.0)) for _ in range(8)]
    at3 = [focus_value(frame(3.0)) for _ in range(8)]
    spread = max(float(np.std(at2)), float(np.std(at3)))
    assert float(np.mean(at2)) - float(np.mean(at3)) > 5 * spread


def test_focus_value_is_fast_for_a_1280x800_frame() -> None:
    """The mean time of 20 calls is less than 3 ms. The best of 5 rounds counts: other
    processes of a busy computer make single rounds slow, not the code."""
    image = cv2.resize(scene(), (1280, 800))
    focus_value(image)
    rounds = []
    for _ in range(5):
        start = time.perf_counter()
        for _ in range(20):
            focus_value(image)
        rounds.append((time.perf_counter() - start) / 20)
    assert min(rounds) < 0.003, rounds


def test_focus_module_does_not_import_qt() -> None:
    # Load focus.py alone: the package flopshot.ui itself imports Qt.
    path = Path(focus_module.__file__ or "")
    code = (
        "import importlib.util, sys; "
        f"spec = importlib.util.spec_from_file_location('focus_alone', {str(path)!r}); "
        "spec.loader.exec_module(importlib.util.module_from_spec(spec)); "
        "qt = ('PySide6', 'pyqtgraph', 'shiboken6'); "
        "sys.exit(1 if [m for m in sys.modules if m.split('.')[0] in qt] else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
