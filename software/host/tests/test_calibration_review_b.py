"""Tests of the corrections of group B of the review of pull request #201 (the command, the
capture, the guidance, the board files and the result file of the camera calibration, issue
#75). Each test names the finding (U2 to U13). No real camera: the capture uses the test camera
layer, and the pairs are frames that the test makes."""

from __future__ import annotations

import dataclasses
import json
import struct
import zlib
from pathlib import Path

import cv2
import numpy as np
import pytest

from flopshot.calibration import cli
from flopshot.calibration.board import (
    DEFAULT_BOARD,
    BoardSpec,
    board_problems,
    board_svg,
    marker_cell_m,
    read_board,
    write_board,
)
from flopshot.calibration.capture import (
    CaptureSession,
    PictureFolder,
    capture_info,
    motion_px,
    read_capture_info,
    read_folder,
)
from flopshot.calibration.detect import detect_board
from flopshot.calibration.guidance import guidance
from flopshot.calibration.result import (
    CalibrationFileError,
    CalibrationFileMissing,
    CalibrationResult,
    Optics,
    calibration_file_name,
    read_calibration,
    write_calibration,
)
from flopshot.calibration.solve import calibrate
from flopshot.cameras.interface import Frame
from flopshot.cameras.test_layer import TestCameraLayer
from flopshot.synth.camcal import (
    FastBoardRenderer,
    board_poses,
    calibration_rig,
    truth_pictures,
)

NOISE = np.random.default_rng(23)


@pytest.fixture(scope="module")
def rig():
    return calibration_rig()


@pytest.fixture(scope="module")
def two(rig):
    """Two rendered pairs (fast renderer, about 1 s)."""
    return FastBoardRenderer(rig).pictures(board_poses(2, seed=3), seed=1)


def noisy(image: np.ndarray) -> np.ndarray:
    step = NOISE.integers(-1, 2, image.shape)
    return np.clip(image.astype(np.int16) + step, 0, 255).astype(np.uint8)


def make_folder(folder: Path, pictures, rotation=None) -> Path:
    f = PictureFolder(folder, capture_info(DEFAULT_BOARD, rotation or {"a": 0, "b": 0}, Optics()))
    for name, images in pictures:
        f.write_picture(name, images, {c: 0 for c in images})
    return folder


# ---------------------------------------------------------------------------- U3 pairs


class PairScene:
    """Frames of the two cameras on one clock. The board is at P1 before ``jump_s`` and at P2
    (60 px to the right) after it. Each camera gives a frame at ``offset + k / fps``, except in
    its ``drop`` interval; ``freeze_s``: from this time, the camera repeats the same pixels."""

    def __init__(self, images: dict[str, np.ndarray], jump_s: float) -> None:
        self.p1 = images
        self.p2 = {c: np.roll(img, 60, axis=1) for c, img in images.items()}
        self.jump_s = jump_s
        self.ref = {
            c: (detect_board(self.p1[c], DEFAULT_BOARD), detect_board(self.p2[c], DEFAULT_BOARD))
            for c in ("a", "b")
        }

    def label(self, cam: str, det) -> str:
        d1, d2 = self.ref[cam]
        return "P1" if motion_px(d1, det) < motion_px(d2, det) else "P2"

    def run(self, cams: dict[str, dict], end_s: float) -> list[dict[str, str]]:
        """``cams``: for each camera ``fps``, ``offset`` and optionally ``drop`` (start, end)
        and ``freeze_s``. Returns the board position (P1, P2) of each camera of each pair."""
        events = []
        for cam, c in cams.items():
            k = 0
            while True:
                t = c["offset"] + k / c["fps"]
                k += 1
                if t > end_s:
                    break
                lo, hi = c.get("drop", (1e9, 1e9))
                if lo <= t < hi:
                    continue
                events.append((t, cam))
        events.sort()
        s = CaptureSession(DEFAULT_BOARD)
        latest: dict[str, Frame] = {}
        frozen: dict[str, np.ndarray] = {}
        seq = {"a": 0, "b": 0}
        pairs = []
        for t, cam in events:
            seq[cam] += 1
            c = cams[cam]
            if cam in frozen:
                pixels = frozen[cam]
            else:
                pixels = noisy((self.p1 if t < self.jump_s else self.p2)[cam])
                if t >= c.get("freeze_s", 1e9):
                    frozen[cam] = pixels
            h, w = pixels.shape
            latest[cam] = Frame(cam, seq[cam], round(t * 1e9), pixels, "png-gray8", w, h)  # type: ignore[arg-type]
            step = s.offer(dict(latest))
            if step.taken is not None:
                pairs.append({c2: self.label(c2, d) for c2, d in step.taken.detections.items()})
        return pairs


@pytest.fixture(scope="module")
def scene(two):
    return PairScene(two[0][1], jump_s=0.82)


def test_u3_a_camera_that_drops_frames_gives_no_pair_with_two_board_positions(scene) -> None:
    pairs = scene.run(
        {
            "a": {"fps": 10.0, "offset": 0.0, "drop": (0.85, 1.35)},
            "b": {"fps": 10.0, "offset": 0.05},
        },
        end_s=1.8,
    )
    assert pairs, "no pair at all"
    assert all(p["a"] == p["b"] for p in pairs), pairs
    assert {p["a"] for p in pairs} == {"P1", "P2"}


def test_u3_a_camera_at_5_fps_and_one_at_10_fps(scene) -> None:
    pairs = scene.run(
        {"a": {"fps": 5.0, "offset": 0.0}, "b": {"fps": 10.0, "offset": 0.04}}, end_s=1.8
    )
    assert pairs
    assert all(p["a"] == p["b"] for p in pairs), pairs


def test_u3_a_camera_that_repeats_the_same_pixels_gives_no_pair(scene) -> None:
    """Camera A repeats one picture of P1 (new sequence numbers, the same pixels) while the
    board moves to P2 in camera B: no pair with A at P1 and B at P2."""
    pairs = scene.run(
        {
            "a": {"fps": 10.0, "offset": 0.0, "freeze_s": 0.5},
            "b": {"fps": 10.0, "offset": 0.05},
        },
        end_s=1.8,
    )
    assert pairs == [{"a": "P1", "b": "P1"}]


def test_u3_the_normal_case_still_takes_pairs(scene) -> None:
    """The frame rates of the real cameras (10.7 and 8.7 frames each second): a pair at each
    position."""
    pairs = scene.run(
        {"a": {"fps": 10.7, "offset": 0.0}, "b": {"fps": 8.7, "offset": 0.03}}, end_s=1.8
    )
    assert pairs == [{"a": "P1", "b": "P1"}, {"a": "P2", "b": "P2"}]


# ---------------------------------------------------------------------------- U2 guidance


def test_u2_enough_comes_only_from_a_calculation_that_accepts(rig) -> None:
    """24 pictures with a large detection error (0.6 px) pass the count rules; the calculation
    refuses them. The guidance does not say enough. The same poses with the usual error: enough,
    and the calculation accepts them. (Before issue #679 the example was 24 poses at 0.78 m: the
    common solution accepts them, and its error against the truth is less than 0.05 %.)"""
    pics = truth_pictures(rig, board_poses(24, seed=1), noise_px=0.6, seed=11)
    g = guidance(pics, DEFAULT_BOARD)
    assert g.ready and not g.enough
    assert g.trial_result is not None and g.trial_result.refused
    assert "high_error" in {r.code for r in g.trial_result.refusals()}
    assert any("refuses these pictures" in m for m in g.missing)
    assert calibrate(pics, DEFAULT_BOARD).refused

    good = truth_pictures(rig, board_poses(24, seed=1), seed=11)
    g = guidance(good, DEFAULT_BOARD)
    assert g.enough and not g.trial_result.refused
    assert not calibrate(good, DEFAULT_BOARD).refused


def test_u13_one_more_picture_is_singular(rig) -> None:
    pics = [p for p in truth_pictures(rig, board_poses(24, seed=1)) if "a" in p.detections]
    g = guidance(pics[:11], DEFAULT_BOARD)
    assert g.cameras["a"].views == 11
    assert "camera A: 1 more picture" in g.missing, g.missing


# ---------------------------------------------------------------------------- U4, U6, U9


def test_u4_ctrl_c_during_the_solve_gives_130_and_no_file(two, tmp_path, monkeypatch, capsys):
    folder = make_folder(tmp_path / "pics", two)

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr("flopshot.calibration.solve.calibrate_images", interrupted)
    assert cli.main(["solve", str(folder)]) == cli.EXIT_INTERRUPTED == 130
    assert "Ctrl+C" in capsys.readouterr().err
    assert not list(folder.glob("camera_calibration*.json"))


def test_u9_an_unknown_exclude_name_is_refused(two, tmp_path, capsys) -> None:
    folder = make_folder(tmp_path / "pics", two)
    assert cli.main(["solve", str(folder), "--exclude", "pair_0099"]) == 2
    err = capsys.readouterr().err
    assert "pair_0099" in err and "pair_0001" in err
    assert not list(folder.glob("camera_calibration*.json"))


def test_u6_bad_numbers_of_the_arguments_are_refused(tmp_path, capsys) -> None:
    for argv in (
        ["board", "--out", str(tmp_path), "--px-per-mm", "0"],
        ["board", "--out", str(tmp_path), "--px-per-mm", "-2"],
        ["board", "--out", str(tmp_path), "--px-per-mm", "0.2"],
        ["board", "--out", str(tmp_path), "--px-per-mm", "50"],
        ["capture", str(tmp_path / "new"), "--max-pictures", "0"],
        ["capture", str(tmp_path / "new"), "--seconds", "-1"],
        ["capture", str(tmp_path / "new"), "--no-frame-seconds", "0"],
    ):
        with pytest.raises(SystemExit) as exc:
            cli.main(argv, layers={})
        assert exc.value.code == 2, argv
        err = capsys.readouterr().err
        assert "Traceback" not in err and "error:" in err, argv
    assert not (tmp_path / "board.png").exists()


def test_u6_capture_into_a_file_is_refused(tmp_path, capsys) -> None:
    path = tmp_path / "a_file"
    path.write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        cli.main(["capture", str(path)], layers={})
    assert exc.value.code == 2
    assert "is a file" in capsys.readouterr().err


def test_u6_an_empty_picture_and_pictures_of_two_sizes_give_a_clear_error(
    two, tmp_path, capsys
) -> None:
    folder = make_folder(tmp_path / "pics", two)
    (folder / "pair_0003_a.png").write_bytes(b"")
    assert cli.main(["solve", str(folder)]) == 1
    assert "pair_0003_a.png is empty (0 bytes)" in capsys.readouterr().err
    (folder / "pair_0003_a.png").unlink()
    cv2.imwrite(str(folder / "pair_0003_b.png"), two[0][1]["b"][:400, :640])
    assert cli.main(["solve", str(folder)]) == 1
    err = capsys.readouterr().err
    assert "pair_0003_b.png is 640 x 400 px" in err and "pair_0001_b.png" in err
    assert "Traceback" not in err


def test_u13_a_dark_16_bit_picture_gives_a_hint(two, tmp_path) -> None:
    img16 = two[0][1]["a"].astype(np.uint16) * 16  # 12 significant bits
    cv2.imwrite(str(tmp_path / "x_a.png"), img16)
    notes: list[str] = []
    ((_n, images),) = read_folder(tmp_path, notes=notes)
    assert images["a"].dtype == np.uint8 and images["a"].max() < 16
    assert len(notes) == 1 and "16-bit" in notes[0] and "x_a.png" in notes[0]


# ---------------------------------------------------------------------------- U5 capture.json


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"rotation": {"a": 90, "b": 0}}, "it must be 0 or 180"),
        ({"rotation": {"a": "x", "b": 0}}, "it must be 0 or 180"),
        ({"rotation": [0, 180]}, "rotation must be an object"),
        ({"board": {"cols": 11, "rows": 9}}, "the board has no square_m"),
        ({"board": {**DEFAULT_BOARD.json(), "cols": "many"}}, "cols must be a whole number"),
    ],
)
def test_u5_bad_values_of_capture_json_give_a_clear_error(
    two, tmp_path, capsys, change, text
) -> None:
    folder = make_folder(tmp_path / "pics", two[:1])
    path = folder / "capture.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(change)
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="capture.json"):
        read_capture_info(folder)
    assert cli.main(["solve", str(folder)]) == 1
    err = capsys.readouterr().err
    assert text in err and "Traceback" not in err


# ---------------------------------------------------------------------------- result file


@pytest.fixture(scope="module")
def quick_result(rig) -> CalibrationResult:
    pics = truth_pictures(rig, board_poses(24, seed=1), seed=11)
    return calibrate(pics, DEFAULT_BOARD, jackknife=False).with_identifier()


def test_u5_the_result_file_refuses_a_rotation_of_90(quick_result) -> None:
    data = quick_result.json()
    data["rotation"] = {"a": 90, "b": 0}
    with pytest.raises(CalibrationFileError, match="0 or 180"):
        CalibrationResult.from_json(data, verify=False)


def test_u6_read_calibration_gives_calibration_file_errors(quick_result, tmp_path) -> None:
    with pytest.raises(CalibrationFileMissing) as exc:
        read_calibration(tmp_path / "none.json")
    assert isinstance(exc.value, FileNotFoundError) and isinstance(exc.value, CalibrationFileError)
    with pytest.raises(CalibrationFileMissing):
        read_calibration(tmp_path)  # a folder without a result file
    latin = tmp_path / "latin.json"
    latin.write_bytes('{"note": "café"}'.encode("latin-1"))
    with pytest.raises(CalibrationFileError, match="UTF-8"):
        read_calibration(latin)
    data = quick_result.json()
    del data["cameras"]
    no_cams = tmp_path / "no_cameras.json"
    no_cams.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(CalibrationFileError, match="'cameras' is missing"):
        read_calibration(no_cams, verify=False)


def test_u8_the_file_name_contains_the_identifier(quick_result, tmp_path) -> None:
    other = dataclasses.replace(quick_result, optics=Optics("provisional", "other note"))
    first = write_calibration(quick_result, tmp_path, name_by_identifier=True)
    second = write_calibration(other, tmp_path, name_by_identifier=True)
    assert first.name == f"camera_calibration_{quick_result.calibration_id}.json"
    assert second.name == calibration_file_name(other) and second != first
    assert first.is_file() and second.is_file()
    assert read_calibration(first).calibration_id == quick_result.calibration_id
    with pytest.raises(CalibrationFileError, match="give the file"):
        read_calibration(tmp_path)
    # The old call: a folder gives camera_calibration.json (other modules use it).
    old = tmp_path / "old"
    old.mkdir()
    assert write_calibration(quick_result, old).name == "camera_calibration.json"
    assert read_calibration(old).calibration_id == quick_result.calibration_id


def test_the_report_shows_the_reasons_with_codes_and_unknown_quality_numbers(quick_result):
    text = cli.report_text(quick_result)
    for r in quick_result.reasons:
        assert f"[{r.code}" in text
    extra = cli._extra_lines("", {"board_bend": {"max_mm": 0.05, "rms_mm": 0.02}}, set())
    assert extra == ["board bend: max_mm 0.05, rms_mm 0.02"]


# ---------------------------------------------------------------------------- U7 no frames


def test_u7_a_camera_without_frames_stops_the_capture_with_the_causes(
    two, tmp_path, capsys
) -> None:
    from flopshot.cameras.test_layer import ImageFiles

    cv2.imwrite(str(tmp_path / "a.png"), two[0][1]["a"])
    layers = {c: TestCameraLayer(ImageFiles([tmp_path / "a.png"]), fps=10.0) for c in "ab"}
    layers["b"].unplug()
    code = cli.main(
        ["capture", str(tmp_path / "cap"), "--no-frame-seconds", "1", "--seconds", "20"],
        layers=layers,
    )
    out = capsys.readouterr()
    assert code == 1
    assert "capture ended (no_frames)" in out.out
    assert "camera B gave no frames for 1 s" in out.err
    assert "two USB host controllers" in out.err and "flopshot-camera-probe" in out.err
    assert "capture app" in out.err


# ---------------------------------------------------------------------------- U10 board


def test_u10_boards_that_the_tool_cannot_use_are_refused(tmp_path, capsys) -> None:
    errors, _ = board_problems(BoardSpec(cols=3, rows=3))
    assert errors and "4 inner corners" in errors[0]
    errors, _ = board_problems(dataclasses.replace(DEFAULT_BOARD, marker_m=0.0005))
    assert any("cannot be printed" in e for e in errors)
    errors, warnings = board_problems(dataclasses.replace(DEFAULT_BOARD, marker_m=0.008))
    assert not errors and any("far distances" in w for w in warnings)
    assert marker_cell_m(DEFAULT_BOARD) == pytest.approx(0.013 / 6)
    for argv in (["--cols", "3", "--rows", "3"], ["--marker-mm", "0.5"]):
        with pytest.raises(SystemExit) as exc:
            cli.main(["board", "--out", str(tmp_path), *argv])
        assert exc.value.code == 2
        assert "cannot use this board" in capsys.readouterr().err
    assert not (tmp_path / "board.svg").exists()


def test_u10_a_board_larger_than_the_print_bed_gives_a_warning(tmp_path, capsys) -> None:
    assert (
        cli.main(
            ["board", "--out", str(tmp_path), "--px-per-mm", "2", "--cols", "12", "--rows", "8"]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "warning: the sheet is 226 mm x 162 mm: larger than the print bed" in out
    assert "Only the SVG has an exact scale" in out
    assert (
        cli.main(["board", "--out", str(tmp_path), "--px-per-mm", "2", "--bed-mm", "250", "210"])
        == 0
    )
    assert "warning" not in capsys.readouterr().out


def _png_chunks(data: bytes) -> dict[bytes, bytes]:
    chunks = {}
    pos = 8
    while pos < len(data):
        (n,) = struct.unpack(">I", data[pos : pos + 4])
        kind = data[pos + 4 : pos + 8]
        body = data[pos + 8 : pos + 8 + n]
        (crc,) = struct.unpack(">I", data[pos + 8 + n : pos + 12 + n])
        assert crc == zlib.crc32(kind + body) & 0xFFFFFFFF
        chunks[kind] = body
        pos += 12 + n
    return chunks


def test_u10_the_sheet_has_the_resolution_the_label_and_the_grip(tmp_path) -> None:
    paths = write_board(DEFAULT_BOARD, tmp_path, px_per_mm=4.0, grip_mm=20.0)
    data = paths["png"].read_bytes()
    chunks = _png_chunks(data)
    assert struct.unpack(">IIB", chunks[b"pHYs"]) == (4000, 4000, 1)  # 4 px/mm, unit metre
    png = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    # 208 + 2 x 20 mm wide; 172 + 8 mm (the label strip) high.
    assert png.shape == ((172 + 8) * 4, (208 + 40) * 4)
    assert png[:, : 20 * 4].min() == 255 and png[:, -20 * 4 :].min() == 255  # the grip areas
    strip = png[172 * 4 :, :]
    assert strip.min() < 128  # the text of the label
    svg = paths["svg"].read_text(encoding="utf-8")
    assert 'width="248mm" height="180mm"' in svg
    assert "FlopShot ChArUco 11 x 9, square 18 mm, marker 13 mm, DICT_4X4_50" in svg
    info = json.loads(paths["json"].read_text(encoding="utf-8"))
    assert info["sheet_size_mm"] == [248.0, 180.0] and info["outer_size_mm"] == [208.0, 172.0]
    assert read_board(paths["json"]) == DEFAULT_BOARD
    # The pattern is unchanged: the default SVG of the board alone has no label.
    assert "<text" not in board_svg(DEFAULT_BOARD)
    # The board in the sheet is detected.
    shift = np.full((png.shape[0] + 80, png.shape[1] + 80), 255, np.uint8)
    shift[40:-40, 40:-40] = png
    assert detect_board(shift, DEFAULT_BOARD).count == DEFAULT_BOARD.corners_count
