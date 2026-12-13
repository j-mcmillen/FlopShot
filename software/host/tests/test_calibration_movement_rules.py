"""Decision rules of the movement check (second review of pull request #202, R2-N1 and R2-N2;
vision-design.md section 6.8). Fast tests with generated images, no render.

- R2-N2: an axis with fewer than 2 patches with a unique shift cannot confirm "not_moved"; a
  movement along the other axis is still "moved". An empty region has a reason.
- R2-N1: an occluder that gives a group of wrong shifts gives "not_known", never "moved";
  the two cameras must agree.
"""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from flopshot.calibration.movement import check_movement

H, W = 800, 1280


def _noise(seed: int, shape: tuple[int, int], cell: int = 8) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = rng.normal(0, 1, (max(2, shape[0] // cell), max(2, shape[1] // cell))).astype(np.float32)
    return cv2.resize(t, (shape[1], shape[0]), interpolation=cv2.INTER_CUBIC)


def _u8(x: np.ndarray) -> np.ndarray:
    return np.clip(15.0 + 6.0 * x, 0, 30).astype(np.uint8)


def _horizontal_lines() -> np.ndarray:
    """Structure only along y: each row has one value (horizontal lines)."""
    return _u8(np.repeat(_noise(1, (H, 1))[:, :1], W, axis=1))


def _vertical_lines() -> np.ndarray:
    return _u8(np.repeat(_noise(2, (1, W))[:1, :], H, axis=0))


def _texture() -> np.ndarray:
    return _u8(_noise(3, (H, W)))


def _shift(img: np.ndarray, dx: float, dy: float) -> np.ndarray:
    m = np.float32([[1, 0, dx], [0, 1, dy]])
    return cv2.warpAffine(img, m, (W, H), borderMode=cv2.BORDER_REFLECT)


def _noisy(img: np.ndarray, seed: int) -> np.ndarray:
    r = np.random.default_rng(seed)
    return np.clip(img.astype(np.float32) + r.normal(0, 0.3, img.shape), 0, 255).astype(np.uint8)


def _check(ref: np.ndarray, cur: np.ndarray, cams: str = "a"):
    return check_movement({c: _noisy(ref, 1) for c in cams}, {c: _noisy(cur, 2) for c in cams})


@pytest.mark.parametrize("dx", [0, 6, 12, 25])
def test_horizontal_lines_cannot_confirm_no_movement_along_x(dx: int) -> None:
    img = _horizontal_lines()
    res = _check(img, _shift(img, dx, 0))
    assert res.status.movement == "not_known"
    assert "no_unique_shift_x_a" in res.reasons


def test_horizontal_lines_find_a_movement_along_y() -> None:
    img = _horizontal_lines()
    res = _check(img, _shift(img, 0, 12))
    assert res.status.movement == "moved"
    assert res.shift_px_by_cam["a"][1] == pytest.approx(12.0, abs=1.0)
    res = _check(img, _shift(img, 12, 12))
    assert res.status.movement == "moved"


@pytest.mark.parametrize("dy", [0, 12])
def test_vertical_lines_cannot_confirm_no_movement_along_y(dy: int) -> None:
    img = _vertical_lines()
    res = _check(img, _shift(img, 0, dy))
    assert res.status.movement == "not_known"
    assert "no_unique_shift_y_a" in res.reasons


def test_vertical_lines_find_a_movement_along_x() -> None:
    img = _vertical_lines()
    for dx in (6, 12, 25):
        assert _check(img, _shift(img, dx, 0)).status.movement == "moved", dx


def test_texture_in_both_directions_confirms_no_movement() -> None:
    img = _texture()
    res = _check(img, img, "ab")
    assert res.status.movement == "not_moved"
    assert res.reasons == ()
    assert _check(img, _shift(img, 6, 0), "ab").status.movement == "moved"


def test_an_empty_region_and_a_plain_scene_have_a_reason() -> None:
    plain = np.full((H, W), 15, np.uint8)
    res = check_movement({"a": plain}, {"a": plain})
    assert res.status.movement == "not_known"
    assert "no_texture_a" in res.reasons
    # Noise only: textured patches that match nowhere.
    res = _check(plain, plain)
    assert res.status.movement == "not_known"
    assert "few_matched_patches_a" in res.reasons
    # All the background is bright foreground: no complete patch in the region.
    bright = np.full((H, W), 200, np.uint8)
    res = check_movement({"a": bright}, {"a": bright})
    assert res.status.movement == "not_known"
    assert "no_background_region_a" in res.reasons


def test_an_occluder_with_a_wrong_group_of_shifts_is_never_moved() -> None:
    """A dark object (below the foreground threshold) covers part of the background and copies
    the texture of another place: its patches give one wrong shift. The other patches give no
    shift. The result is never "moved": "not_known" (inconsistent) when the wrong group is the
    larger one."""
    img = _texture()
    for fraction in (0.45, 0.6):
        cur = img.copy()
        x0 = int((1.0 - fraction) * W)
        cur[:, x0:] = _shift(img, 30, 0)[:, x0:]
        res = _check(img, cur)
        assert res.status.movement != "moved", fraction
        if fraction > 0.5:
            # The wrong shift is the median, but the other patches show no shift.
            assert res.status.movement == "not_known"
            assert "inconsistent_shift_a" in res.reasons


def test_the_cameras_must_agree() -> None:
    img = _texture()
    moved = _shift(img, 12, 0)
    res = check_movement(
        {"a": _noisy(img, 1), "b": _noisy(img, 3)}, {"a": _noisy(moved, 2), "b": _noisy(img, 4)}
    )
    assert res.status.movement == "not_known"
    assert "cameras_disagree" in res.reasons
    # One camera without texture does not block a movement of the other camera.
    plain = np.full((H, W), 15, np.uint8)
    res = check_movement({"a": _noisy(img, 1), "b": plain}, {"a": _noisy(moved, 2), "b": plain})
    assert res.status.movement == "moved"
