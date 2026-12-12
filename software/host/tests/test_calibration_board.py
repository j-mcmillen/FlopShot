"""Tests of the calibration board and its detection (task V3-T1, issue #75): the board of the
tool is the board of OpenCV, the files of ``write_board`` give it at the exact scale, the
synthetic board renders with the exact marker bits, and the detection finds the corners at
the truth with the rejection rules."""

from __future__ import annotations

import json
import re
import subprocess
import sys

import cv2
import numpy as np
import pytest

from flopshot.calibration.board import (
    DEFAULT_BOARD,
    BoardSpec,
    board_image,
    board_pattern,
    cv_board,
    read_board,
    write_board,
)
from flopshot.calibration.detect import DetectSettings, detect_board, from_points
from flopshot.synth.camcal import (
    BoardPose,
    calibration_rig,
    corner_truth,
    rendered_pictures,
)

#: The second board of the tests: an even number of rows (the legacy flag of OpenCV changes
#: it), another dictionary and another size.
SECOND_BOARD = BoardSpec(
    cols=8, rows=6, square_m=0.025, marker_m=0.018, dictionary="DICT_5X5_100", legacy=True
)


@pytest.mark.parametrize("spec", [DEFAULT_BOARD, SECOND_BOARD, BoardSpec(cols=8, rows=6)])
def test_the_board_pattern_is_the_board_of_opencv(spec: BoardSpec) -> None:
    px_per_mm = 10.0
    mine = board_image(spec, px_per_mm)
    m = round(spec.margin_m * 1000 * px_per_mm)
    side = round(spec.square_m * 1000 * px_per_mm)
    inner = mine[m : m + spec.rows * side, m : m + spec.cols * side]
    theirs = cv_board(spec).generateImage((spec.cols * side, spec.rows * side), marginSize=0)
    # The two images differ only at the anti-aliased edges of the cells (OpenCV resizes).
    differ = np.abs(inner.astype(int) - theirs.astype(int)) > 128
    assert differ.mean() < 0.005
    # The white border is white.
    assert mine[: m - 1].min() == 255 and mine[:, : m - 1].min() == 255


def test_the_legacy_flag_changes_a_board_with_an_even_number_of_rows_only() -> None:
    even_new = board_pattern(BoardSpec(cols=8, rows=6, legacy=False))
    even_old = board_pattern(BoardSpec(cols=8, rows=6, legacy=True))
    assert (even_new.square_marker >= 0).tolist() != (even_old.square_marker >= 0).tolist()
    odd_new = board_pattern(BoardSpec(cols=11, rows=9, legacy=False))
    odd_old = board_pattern(BoardSpec(cols=11, rows=9, legacy=True))
    assert (odd_new.square_marker >= 0).tolist() == (odd_old.square_marker >= 0).tolist()


def test_a_board_that_needs_more_markers_than_the_dictionary_has_is_refused() -> None:
    with pytest.raises(ValueError, match="markers"):
        BoardSpec(cols=12, rows=9, dictionary="DICT_4X4_50")
    with pytest.raises(ValueError):
        BoardSpec(marker_m=0.02, square_m=0.018)
    with pytest.raises(ValueError):
        BoardSpec(dictionary="DICT_NOT_THERE")


def test_the_board_files_give_the_exact_size_and_the_numbers(tmp_path) -> None:
    paths = write_board(DEFAULT_BOARD, tmp_path, px_per_mm=4.0, label=False)
    text = json.loads(paths["json"].read_text(encoding="utf-8"))
    assert text["board"] == DEFAULT_BOARD.json()
    assert text["outer_size_mm"] == [208.0, 172.0]
    assert text["corners"] == 80
    assert read_board(paths["json"]) == DEFAULT_BOARD
    png = cv2.imdecode(np.frombuffer(paths["png"].read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
    assert png.shape == (172 * 4, 208 * 4)
    svg = paths["svg"].read_text(encoding="utf-8")
    assert 'width="208mm" height="172mm" viewBox="0 0 208 172"' in svg
    # Each black square is one rectangle of 18 mm; each black marker cell one of 13/6 mm.
    squares = re.findall(r'width="18" height="18"', svg)
    assert len(squares) == 99 - 49
    # The SVG at its scale is the board: rasterise its rectangles and compare with the PNG.
    raster = np.full((172 * 4, 208 * 4), 255, np.uint8)
    for x, y, w, h in re.findall(
        r'<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)"/>', svg
    ):
        x0, y0 = round(float(x) * 4), round(float(y) * 4)
        raster[y0 : round((float(y) + float(h)) * 4), x0 : round((float(x) + float(w)) * 4)] = 0
    assert (np.abs(raster.astype(int) - png.astype(int)) > 128).mean() < 0.01


def test_a_rendered_board_is_detected_at_the_truth_in_both_cameras() -> None:
    """Full image size (1280 x 800): the accuracy of the detection is a full-size claim."""
    rig = calibration_rig()
    pose = BoardPose("p", "a", 0.45, 0.5, 0.6, 30.0, -20.0, 5.0)
    ((name, images),) = rendered_pictures(rig, [pose], supersample=4)
    truth = corner_truth(rig, pose)
    for cam in ("a", "b"):
        det = detect_board(images[cam], DEFAULT_BOARD, name=name, camera=cam)
        assert det.accepted, det.reason
        ids, xy = truth[cam]
        m = dict(zip(ids.tolist(), xy, strict=True))
        err = np.array([np.linalg.norm(p - m[int(i)]) for i, p in det.corner_map().items()])
        assert det.count >= 0.9 * ids.size
        assert np.sqrt(np.mean(err**2)) < 0.15, cam
        assert err.max() < 0.4, cam
        assert det.sharpness > 0.35


def test_a_partial_view_and_the_second_board_are_detected() -> None:
    rig = calibration_rig()
    # The board centre near the left edge of camera A: a part of it is out of the image.
    pose = BoardPose("p", "a", 0.04, 0.5, 0.5, 0.0, 25.0, 0.0)
    ((_n, images),) = rendered_pictures(rig, [pose], SECOND_BOARD, supersample=4)
    truth = corner_truth(rig, pose, SECOND_BOARD)
    det = detect_board(images["a"], SECOND_BOARD, camera="a")
    assert det.accepted
    assert 8 <= det.count < SECOND_BOARD.corners_count
    m = dict(zip(truth["a"][0].tolist(), truth["a"][1], strict=True))
    err = np.array([np.linalg.norm(p - m[int(i)]) for i, p in det.corner_map().items()])
    assert err.max() < 0.4
    # The default board numbers do not find this board.
    assert detect_board(images["a"], DEFAULT_BOARD).reason == "no_board"


def test_blur_and_saturation_are_refused_with_their_reason() -> None:
    rig = calibration_rig(0.5)
    pose = BoardPose("p", "a", 0.5, 0.5, 0.45, 20.0, 0.0, 0.0)
    ((_n, images),) = rendered_pictures(rig, [pose], supersample=4)
    img = images["a"]
    assert detect_board(img, DEFAULT_BOARD).accepted
    blurred = cv2.GaussianBlur(img, (0, 0), 2.5)
    det = detect_board(blurred, DEFAULT_BOARD)
    assert det.reason in ("blurred", "no_board", "few_corners")
    if det.count:
        assert det.reason == "blurred" and det.sharpness < 0.2
    bright = np.clip(img.astype(int) * 3, 0, 255).astype(np.uint8)
    det = detect_board(bright, DEFAULT_BOARD)
    assert det.reason == "saturated", (det.reason, det.saturated_fraction)
    assert "too bright" in det.reason_text


def test_too_few_corners_and_corners_on_one_line_are_refused() -> None:
    spec = DEFAULT_BOARD
    pts = spec.corner_points_m()[:, :2] * 1000.0
    det = from_points("x", "a", (1280, 800), np.arange(5), pts[:5], spec)
    assert det.reason == "few_corners"
    row = np.arange(10)  # the first row of corners: one line
    det = from_points("x", "a", (1280, 800), row, pts[row], spec)
    assert det.reason == "one_line"
    det = from_points("x", "a", (1280, 800), np.arange(12), pts[:12], spec)
    assert det.accepted
    det = from_points(
        "x", "a", (1280, 800), np.arange(12), pts[:12], spec, DetectSettings(min_corners=20)
    )
    assert det.reason == "few_corners"


def test_the_calibration_package_does_not_import_qt() -> None:
    code = (
        "import sys, flopshot.calibration, flopshot.calibration.board, "
        "flopshot.calibration.detect, flopshot.calibration.solve, flopshot.calibration.result, "
        "flopshot.calibration.budget, flopshot.synth.camcal; "
        "qt = ('PySide6', 'pyqtgraph', 'shiboken6'); "
        "sys.exit(1 if [m for m in sys.modules if m.split('.')[0] in qt] else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
