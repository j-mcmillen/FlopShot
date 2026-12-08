"""The focus measure of the setup preview (ui/focus.py, issue #36)."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from flopshot.ui import focus as focus_module
from flopshot.ui.focus import BestFocus, centre_region, focus_value, to_gray


def scene(width: int = 640, height: int = 400, seed: int = 3) -> np.ndarray:
    """A sharp synthetic scene: a checker pattern, a ball and noise."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:height, 0:width]
    image = (((xx // 8) + (yy // 8)) % 2 * 160 + 40).astype(np.uint8)
    cv2.circle(image, (width // 2, height // 2), height // 10, 250, -1)
    noise = rng.integers(-10, 10, size=image.shape)
    return np.clip(image.astype(np.int16) + noise, 0, 255).astype(np.uint8)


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


def test_best_focus_keeps_the_maximum_until_reset() -> None:
    best = BestFocus()
    assert best.best is None
    assert best.add(5.0) == 5.0
    assert best.add(3.0) == 5.0
    assert best.add(8.0) == 8.0
    best.reset()
    assert best.best is None
    assert best.add(2.0) == 2.0


def test_focus_value_is_fast_for_a_1280x800_frame() -> None:
    image = cv2.resize(scene(), (1280, 800))
    focus_value(image)
    start = time.perf_counter()
    for _ in range(20):
        focus_value(image)
    assert (time.perf_counter() - start) / 20 < 0.003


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
