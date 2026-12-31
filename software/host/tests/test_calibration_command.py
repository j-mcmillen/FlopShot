"""Tests of the guidance, the capture of pairs and the command ``flopshot-calibrate`` (task
V3-T1, issue #75). No real camera: the capture uses the test camera layer with pictures of the
fast board renderer (``flopshot.synth.camcal.FastBoardRenderer``)."""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
import time
from importlib.metadata import entry_points

import numpy as np
import pytest

from flopshot.calibration import cli
from flopshot.calibration.board import DEFAULT_BOARD, read_board
from flopshot.calibration.capture import (
    CaptureSession,
    PictureFolder,
    capture_info,
    motion_px,
    read_capture_info,
    read_folder,
)
from flopshot.calibration.detect import detect_board, from_points
from flopshot.calibration.guidance import check_picture, guidance, rough_pose, same_pose
from flopshot.calibration.result import Optics, read_calibration
from flopshot.calibration.solve import CalibrationSettings, Picture
from flopshot.cameras.interface import Frame
from flopshot.cameras.test_layer import TestCameraLayer
from flopshot.synth.camcal import (
    BoardPose,
    FastBoardRenderer,
    board_poses,
    calibration_rig,
    truth_pictures,
)


@pytest.fixture(scope="module")
def rig():
    return calibration_rig()


@pytest.fixture(scope="module")
def poses():
    return board_poses(20, seed=3)


@pytest.fixture(scope="module")
def rendered(rig, poses):
    """20 pairs of pictures (about 10 s)."""
    return FastBoardRenderer(rig).pictures(poses, seed=1)


# ---------------------------------------------------------------------------- guidance


def test_the_guidance_tells_what_is_missing_until_the_pictures_are_enough(rig) -> None:
    g = guidance([], DEFAULT_BOARD)
    assert not g.ready and not g.enough
    assert any("more pictures" in m for m in g.missing)
    assert any("both cameras" in m for m in g.missing)

    centre = [dataclasses.replace(p, u=0.5, v=0.5) for p in board_poses(24)]
    g = guidance(truth_pictures(rig, centre), DEFAULT_BOARD)
    assert not g.ready
    assert any("top left" in m for m in g.missing)

    flat = truth_pictures(rig, board_poses(24, tilt_deg=0.0))
    g = guidance(flat, DEFAULT_BOARD)
    assert any("tilt" in m for m in g.missing)

    good = truth_pictures(rig, board_poses(24))
    g = guidance(good[:12], DEFAULT_BOARD)
    assert g.ready and not g.enough
    assert g.missing == (
        "8 more pictures where both cameras see the board, at other positions "
        "and tilts (the calculation is possible now, but less certain)",
    )
    g = guidance(good[:20], DEFAULT_BOARD)
    assert g.enough and g.missing == ()
    assert g.pairs == 20
    assert "enough" in g.text()


@pytest.mark.parametrize(("unit_m", "wrong_m"), [(0.25, 0.35), (0.35, 0.25)])
def test_the_trial_calculation_uses_the_expected_camera_spacing(
    unit_m: float, wrong_m: float
) -> None:
    """Issue #658: with the value of another unit, the guidance never says "enough"."""
    pics = truth_pictures(calibration_rig(baseline_m=unit_m), board_poses(20))
    g = guidance(pics, DEFAULT_BOARD, settings=CalibrationSettings(mechanical_baseline_m=unit_m))
    assert g.enough and g.missing == () and not g.only_spacing
    g = guidance(pics, DEFAULT_BOARD, settings=CalibrationSettings(mechanical_baseline_m=wrong_m))
    assert g.ready and g.only_spacing and not g.enough and len(g.missing) == 1
    assert "more pictures do not correct it" in g.missing[0]
    assert "Add pictures" not in g.missing[0]


def test_pictures_of_one_camera_only_ask_for_pictures_of_both(rig) -> None:
    only_a = [
        Picture(p.name, {"a": p.detections["a"]}) for p in truth_pictures(rig, board_poses(24))
    ]
    g = guidance(only_a, DEFAULT_BOARD)
    assert g.cameras["b"].views == 0
    assert any("both cameras see the board" in m for m in g.missing)
    assert any("camera B" in m for m in g.missing)


def test_the_rough_pose_is_near_the_truth(rig) -> None:
    pose = BoardPose("p", "a", 0.5, 0.5, 0.55, 30.0, 0.0, 0.0)
    (pic,) = truth_pictures(rig, [pose], noise_px=0.0)
    rp = rough_pose(pic.detections["a"], DEFAULT_BOARD)
    assert rp is not None
    assert rp.tilt_deg == pytest.approx(30.0, abs=3.0)
    assert abs(rp.tilt_x_deg) == pytest.approx(30.0, abs=3.0)
    assert rp.distance_m == pytest.approx(0.55, rel=0.05)


def test_the_picture_check_finds_a_copy_and_a_rejected_picture(rig) -> None:
    pics = truth_pictures(rig, board_poses(3))
    first = check_picture(pics[0], [], DEFAULT_BOARD)
    assert first.useful and first.new_cells["a"] > 0
    again = Picture("again", pics[0].detections)
    copy = check_picture(again, pics[:1], DEFAULT_BOARD)
    assert not copy.useful and copy.duplicate_of == pics[0].name
    assert any("same view" in m for m in copy.messages)
    assert check_picture(pics[1], pics[:1], DEFAULT_BOARD).useful
    d = pics[1].detections["a"]
    few = from_points("x", "a", (1280, 800), d.ids[:4], d.corners_px[:4], DEFAULT_BOARD)
    bad = check_picture(Picture("x", {"a": few}), [], DEFAULT_BOARD)
    assert not bad.useful and "too few corners" in bad.messages[0]


def part(d, ids):
    """The detection ``d`` with only the corners at the positions ``ids``, and some noise."""
    noise = np.random.default_rng(7).normal(0.0, 0.05, (len(ids), 2))
    return dataclasses.replace(d, ids=d.ids[ids], corners_px=d.corners_px[ids] + noise)


def test_a_board_that_did_not_move_is_a_copy_also_with_fewer_corners(rig) -> None:
    """Finding 2 of the review of pull request 537: one camera finds fewer corners, or not the
    board. The pose is the same, thus the picture adds nothing."""
    pics = [p for p in truth_pictures(rig, board_poses(12)) if p.is_pair]
    for pic in pics[:4]:
        a, b = pic.detections["a"], pic.detections["b"]
        for count in (a.count, a.count - 5, a.count // 2, 14, 8):
            fewer = Picture("x", {"a": part(a, np.arange(count)), "b": b})
            assert check_picture(fewer, [pic], DEFAULT_BOARD).duplicate_of == pic.name
            assert check_picture(pic, [fewer], DEFAULT_BOARD).duplicate_of == "x"
            # The smaller count is the measure: also when this camera alone can tell it.
            assert same_pose(fewer.detections, {"a": a}, 25.0)
            assert same_pose({"a": a}, {"a": fewer.detections["a"]}, 25.0)
        for one in ({"a": a}, {"b": b}):  # the other camera does not find the board
            assert not check_picture(Picture("x", one), [pic], DEFAULT_BOARD).useful
    # The board moved in one camera: a new pose, also if the other camera sees no movement.
    a, b = pics[0].detections["a"], pics[0].detections["b"]
    moved = dataclasses.replace(b, corners_px=b.corners_px + [30.0, 0.0])
    assert check_picture(Picture("x", {"a": a, "b": moved}), pics[:1], DEFAULT_BOARD).useful
    assert not same_pose({"a": a}, {"b": b}, 25.0)  # no camera can compare them
    # Two different parts of the board: the camera cannot tell if the board moved.
    half = a.count // 2
    first, last = part(a, np.arange(half)), part(a, np.arange(half, a.count))
    assert not same_pose({"a": first}, {"a": last}, 25.0)


def test_real_poses_are_no_copies(rig) -> None:
    pics = truth_pictures(rig, board_poses(40, seed=5))
    for k, pic in enumerate(pics):
        assert check_picture(pic, pics[:k], DEFAULT_BOARD).useful, pic.name


# ---------------------------------------------------------------------------- capture


_NOISE = np.random.default_rng(11)


def noisy(image: np.ndarray) -> np.ndarray:
    """The image with the noise of a real sensor (+-1 grey level): two frames of a still board
    are not the same pixels. A frame with the same pixels is a repeated frame (not new)."""
    step = _NOISE.integers(-1, 2, image.shape)
    return np.clip(image.astype(np.int16) + step, 0, 255).astype(np.uint8)


def frame(cam: str, seq: int, t_s: float, image: np.ndarray, *, noise: bool = True) -> Frame:
    h, w = image.shape
    pixels = noisy(image) if noise else image.copy()
    return Frame(cam, seq, round(t_s * 1e9), pixels, "png-gray8", w, h)  # type: ignore[arg-type]


def test_the_capture_takes_still_pairs_only_and_no_copies(rendered, tmp_path) -> None:
    (_n1, im1), (_n2, im2) = rendered[0], rendered[1]
    folder = PictureFolder(
        tmp_path / "pics", capture_info(DEFAULT_BOARD, {"a": 0, "b": 0}, Optics())
    )
    s = CaptureSession(DEFAULT_BOARD, folder)
    seq = 0
    t = 0.0

    def offer(images, shift=0):
        nonlocal seq, t
        seq += 1
        t += 0.1
        moved = {c: np.roll(img, shift, axis=1) for c, img in images.items()}
        return s.offer({c: frame(c, seq, t + (0.02 if c == "b" else 0.0), moved[c]) for c in moved})

    # The first frame: no earlier frame, thus not known to be still.
    assert offer(im1).taken is None
    # The second frame at the same place: still in both cameras: a pair.
    step = offer(im1)
    assert step.taken is not None and step.taken.is_pair
    assert step.taken.name == "pair_0001"
    assert "still" in step.state["a"]
    # The same view again: not a new picture until the board moved.
    assert offer(im1).taken is None
    # Moving (6 px each frame): no picture.
    for k in range(1, 4):
        step = offer(im1, shift=6 * k)
        assert step.taken is None
        assert "moving" in step.state["a"]
    # Back at the first place and still: the board moved, but it is a copy of pair_0001.
    offer(im1)
    step = offer(im1)
    assert step.taken is None and step.check is not None
    assert step.check.duplicate_of == "pair_0001"
    assert s.rejected_copies == 1
    # A new pose: moving, then still.
    offer(im2, shift=30)
    offer(im2)
    step = offer(im2)
    assert step.taken is not None and step.taken.name == "pair_0002"
    assert step.guidance is not None and step.guidance.pairs == 2
    # The folder: two pairs, PNG files and capture.json.
    info = read_capture_info(tmp_path / "pics")
    assert [p["name"] for p in info["pictures"]] == ["pair_0001", "pair_0002"]
    assert info["rotation"] == {"a": 0, "b": 0}
    assert info["camera_mode"] == "stream"
    back = read_folder(tmp_path / "pics")
    assert [n for n, _ in back] == ["pair_0001", "pair_0002"]
    assert np.abs(back[1][1]["b"].astype(int) - im2["b"].astype(int)).max() <= 1


def test_frames_too_far_apart_in_time_give_no_pair(rendered) -> None:
    (_n, im) = rendered[0]
    s = CaptureSession(DEFAULT_BOARD)
    for k in range(1, 4):
        step = s.offer(
            {"a": frame("a", k, 0.1 * k, im["a"]), "b": frame("b", k, 0.1 * k + 0.3, im["b"])}
        )
        assert step.taken is None


def test_the_motion_of_two_detections(rendered) -> None:
    img = rendered[0][1]["a"]
    d1 = detect_board(img, DEFAULT_BOARD)
    d2 = detect_board(np.roll(img, 3, axis=0), DEFAULT_BOARD)
    assert motion_px(d1, d1) == 0.0
    assert motion_px(d1, d2) == pytest.approx(3.0, abs=0.2)


def test_a_folder_with_other_names_and_one_camera_pictures(tmp_path, rendered) -> None:
    import cv2

    (_n, im) = rendered[0]
    cv2.imwrite(str(tmp_path / "x1_a.png"), im["a"])
    cv2.imwrite(str(tmp_path / "x1_b.png"), im["b"])
    cv2.imwrite(str(tmp_path / "x2_a.png"), im["a"])
    (tmp_path / "notes.txt").write_text("not a picture", encoding="utf-8")
    back = read_folder(tmp_path)
    assert [(n, sorted(i)) for n, i in back] == [("x1", ["a", "b"]), ("x2", ["a"])]


# ---------------------------------------------------------------------------- command


def test_the_board_command_writes_the_board(tmp_path, capsys) -> None:
    code = cli.main(["board", "--out", str(tmp_path), "--px-per-mm", "4", "--square-mm", "17.9"])
    assert code == 0
    spec = read_board(tmp_path / "board.json")
    assert spec.square_m == pytest.approx(0.0179)
    assert spec.cols == DEFAULT_BOARD.cols
    assert (tmp_path / "board.svg").is_file() and (tmp_path / "board.png").is_file()
    assert "100 %" in capsys.readouterr().out


def write_pictures(folder, pictures, rotation=None):
    f = PictureFolder(folder, capture_info(DEFAULT_BOARD, rotation or {"a": 0, "b": 0}, Optics()))
    for name, images in pictures:
        f.write_picture(name, images, {c: 0 for c in images})
    return folder


def test_the_solve_command_on_rendered_pictures(rendered, rig, tmp_path, capsys) -> None:
    """End to end: pictures (fast renderer, with the distortion of the truth lens and noise),
    detection, calculation, file."""
    folder = write_pictures(tmp_path / "pics", rendered)
    code = cli.main(["solve", str(folder)])
    out = capsys.readouterr().out
    assert code == 0, out
    r = read_calibration(folder)
    assert r.status == "warning"
    # The pictures of this test have no identity of the cameras (issue #422).
    assert [x.code for x in r.reasons] == ["provisional_optics", "no_camera_identity"]
    assert r.optics.state == "provisional"
    assert r.capture["camera_mode"] == "stream"
    for cam in ("a", "b"):
        lens, m = r.cameras[cam], rig.model(cam)
        assert abs(lens.fx_px - m.fx_px) < 2.0
        assert abs(lens.cx_px - m.cx_px) < 2.5
        assert abs(lens.cy_px - m.cy_px) < 2.5
        assert lens.rms_px < 0.2
    assert abs(r.stereo.baseline_m - 0.25) < 0.0003
    assert "camera B: baseline" in out and r.calibration_id in out


def test_the_solve_command_refuses_and_tells_why(rendered, tmp_path, capsys) -> None:
    folder = write_pictures(tmp_path / "few", rendered[:5])
    code = cli.main(["solve", str(folder), "--no-uncertainty"])
    out = capsys.readouterr().out
    assert code == 3
    assert "REFUSED: camera A has 5 usable pictures" in out
    assert read_calibration(folder).refused


def test_the_solve_command_options(rendered, tmp_path, capsys) -> None:
    folder = write_pictures(tmp_path / "pics", rendered, {"a": 180, "b": 180})
    out_file = tmp_path / "cal.json"
    code = cli.main(
        [
            "solve",
            str(folder),
            "--optics",
            "final",
            "--filters-installed",
            "--focus-locked",
            "--optics-note",
            "850 nm filters",
            "--rotation-b",
            "0",
            "--exclude",
            "pair_0003",
            "--no-uncertainty",
            "--out",
            str(out_file),
        ]
    )
    capsys.readouterr()
    assert code == 0
    r = read_calibration(out_file)
    assert r.optics == Optics("final", "850 nm filters")
    assert "provisional_optics" not in {x.code for x in r.reasons}
    assert r.rotation == {"a": 180, "b": 0}
    assert [p.rejected for p in r.pictures if p.name == "pair_0003"] == ["excluded", "excluded"]


def test_a_final_calibration_needs_the_filters_and_the_locked_focus(tmp_path, capsys) -> None:
    for extra in ([], ["--filters-installed"], ["--focus-locked"]):
        with pytest.raises(SystemExit) as exc:
            cli.main(["solve", str(tmp_path), "--optics", "final", *extra])
        assert exc.value.code == 2
        assert "--filters-installed and --focus-locked" in capsys.readouterr().err


class BoardScene:
    """The pictures of a user that holds the board: each pose for ``hold_s``, then
    ``move_s`` of movement (the picture moves 20 px each frame), then the next pose. After the
    last pose: no board. The two test cameras share it (the same clock)."""

    def __init__(self, pictures, hold_s=0.7, move_s=0.3):
        self.pictures = pictures
        self.hold_s, self.move_s = hold_s, move_s
        self.t0 = None
        self.empty = np.full_like(pictures[0][1]["a"], 90)

    def source(self, cam):
        scene = self

        class Source:
            description = "board-scene"

            def image(self, index, t_ns=0):
                return scene.image(cam, index, t_ns)

        return Source()

    def image(self, cam, index, t_ns):
        if t_ns == 0:  # the settings of the layer, not a frame
            img = self.pictures[0][1][cam]
            return img, "png-gray8", img.shape[1], img.shape[0]
        if self.t0 is None:
            self.t0 = t_ns
        t = (t_ns - self.t0) / 1e9
        period = self.hold_s + self.move_s
        k = int(t // period)
        if k >= len(self.pictures):
            img = self.empty
        else:
            img = self.pictures[k][1][cam]
            phase = t - k * period
            if phase > self.hold_s:
                img = np.roll(img, 20 * (index % 7 + 1), axis=1)
        h, w = img.shape
        return noisy(img), "png-gray8", w, h


def test_the_capture_command_with_test_cameras(rendered, tmp_path, capsys) -> None:
    """Three poses, the second one two times (a copy): three pictures, then the calculation
    refuses them (too few). The rotation of the options is recorded."""
    poses = [rendered[0], rendered[1], rendered[1], rendered[2]]
    scene = BoardScene(poses)
    layers = {c: TestCameraLayer(scene.source(c), fps=20.0) for c in ("a", "b")}
    folder = tmp_path / "capture"
    start = time.monotonic()
    code = cli.main(
        [
            "capture",
            str(folder),
            "--rotation-a",
            "180",
            "--rotation-b",
            "0",
            "--max-pictures",
            "3",
            "--seconds",
            "20",
            "--no-uncertainty",
        ],
        layers=layers,
    )
    out = capsys.readouterr().out
    assert time.monotonic() - start < 25
    assert code == 3, out
    assert "capture ended (count): 3 pictures" in out
    assert "same view as pair_0002" in out
    info = json.loads((folder / "capture.json").read_text(encoding="utf-8"))
    assert info["rotation"] == {"a": 180, "b": 0}
    assert info["camera_settings"]["a"]["format"] == "test-board-scene"
    # The two test cameras have the same identity (issue #422).
    identity = {"kind": "usb-path", "value": "test://camera", "name": "FlopShot test camera"}
    assert info["devices"] == {"a": identity, "b": identity}
    assert [p["name"] for p in info["pictures"]] == ["pair_0001", "pair_0002", "pair_0003"]
    r = read_calibration(folder)
    assert r.rotation == {"a": 180, "b": 0}
    assert {c: d.json() for c, d in r.devices.items()} == info["devices"]
    assert "no_camera_identity" not in {x.code for x in r.reasons}
    assert "few_pictures" in {x.code for x in r.refusals()}
    for layer in layers.values():
        assert layer.closes == 1 and not layer.is_open


def test_a_capture_folder_must_be_new(tmp_path) -> None:
    (tmp_path / "x.txt").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit):
        cli.main(["capture", str(tmp_path)], layers={})


def test_the_command_module_imports_no_opencv() -> None:
    # Qt: tests/test_no_qt.py examines all the modules out of flopshot.ui (issue #250).
    code = (
        "import sys, flopshot.calibration.cli, flopshot.calibration; "
        "bad = [m for m in sys.modules if m.split('.')[0] == 'cv2']; "
        "sys.exit(1 if bad else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_the_command_is_installed() -> None:
    """Fails in a virtual environment that was installed before this command was added (run
    ``uv sync`` or ``pip install -e .`` again); passes in CI."""
    names = {e.name: e.value for e in entry_points(group="console_scripts")}
    assert names.get("flopshot-calibrate") == "flopshot.calibration.cli:main"
