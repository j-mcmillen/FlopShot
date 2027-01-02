"""The light that a picture must have to be the burst of a pose (``burst_light``, issues #616 and
#679): far boards (dark pictures) and near boards (bright pictures). The pictures are made from a
number of flashes with the measured grey levels of the camera (``LEVELS``)."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pytest

from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.capture import PictureFolder, capture_info
from flopshot.calibration.flash_pictures import (
    BURST_MIN,
    LOST_FRAME,
    NO_BURST,
    TWO_BURSTS,
    Burst,
    FlashCapture,
    burst_light,
    burst_min,
    burst_picture,
    watch_flashes,
)
from flopshot.calibration.result import Optics
from flopshot.cameras.interface import Frame

MS = 1_000_000
FLASHES = (0, 1_350_000)
#: The grey level of a pixel for its light (1: the light that gives 10 grey levels), from the median
#: levels of the same pixels with one, two and four flashes (bench, 30 December 2026).
LIGHT = (0.0, 0.25, 0.5, 1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 64.0)
LEVELS = (0.0, 0.5, 2.5, 10.0, 24.0, 49.0, 84.0, 130.0, 181.0, 220.0)

#: The scenes: the light of one watch flash on the room behind the board and on the white squares,
#: and the part of the picture that the board has.
Scene = tuple[float, float, float]
FAR: list[Scene] = [(0.8, 3.0, 0.3), (1.0, 6.0, 0.4)]
MIDDLE: list[Scene] = [(1.0, 12.0, 0.4), (1.0, 14.0, 0.6)]
#: A complete burst has less than 2.2 times the mean level of the watch frame.
NEAR: list[Scene] = [(1.0, 32.0, 0.3), (1.0, 32.0, 0.35), (1.0, 32.0, 0.5), (1.3, 30.0, 0.9)]
SCENES = [*FAR, *MIDDLE, *NEAR]


@pytest.fixture
def capture(tmp_path: Path) -> FlashCapture:
    info = capture_info(DEFAULT_BOARD, {"a": 0, "b": 0}, Optics())
    return FlashCapture(DEFAULT_BOARD, PictureFolder(tmp_path / "pictures", info))


def picture(scene: Scene, flashes: float, shift: int = 0, zoom: float = 1.0) -> np.ndarray:
    """The scene with this number of flashes. ``shift``: the board moved to the right (px).
    ``zoom``: the board came nearer: it is larger by this factor, and it gets more light."""
    room, white, part = scene
    rng = np.random.default_rng(1)
    light = room * rng.uniform(0.4, 1.6, (160, 240))
    before = round(240 * part)
    width = min(240, round(before * zoom))
    board = white * zoom**2 * rng.uniform(0.8, 1.2, (160, width))
    row, col = np.mgrid[0:160, 0:width]
    row = (row - 80) / zoom + 80
    col = (col - width / 2) / zoom + before / 2
    board[(row // 20 + col // 20) % 2 == 0] /= 8  # the black squares
    light[:, shift : shift + width] = board[:, : 240 - shift]
    return np.round(np.interp(light * flashes, LIGHT, LEVELS)).astype(np.uint8)


def frame_of(image: np.ndarray, sequence: int, camera: str = "a") -> Frame:
    h, w = image.shape
    return Frame(camera, sequence, (20 + 8 * sequence) * MS, image, "png-gray8", w, h)  # type: ignore[arg-type]


def burst_of(scene: Scene, *lit: tuple[int, float], camera: str = "a", lost: int = 0) -> Burst:
    """A burst after a watch frame of the scene. ``lit``: the sequence number and the number of the
    flashes of each lit frame, the brightest one first."""
    frames = [frame_of(picture(scene, flashes), n, camera) for n, flashes in lit]
    watch = Frame(camera, 0, -90 * MS, picture(scene, 1), "png-gray8", 240, 160)  # type: ignore[arg-type]
    return Burst({camera: frames}, FLASHES, watch={camera: watch}, lost={camera: lost})


def used(scene: Scene, *lit: tuple[int, float]) -> bool:
    return burst_picture(burst_of(scene, *lit), "a") is not None


@pytest.mark.parametrize("scene", SCENES)
def test_a_complete_burst_is_used(scene: Scene) -> None:
    light = burst_light(picture(scene, 4), picture(scene, 1))
    assert light.limit == BURST_MIN and light.ratio > 1.1 * BURST_MIN
    assert used(scene, (1, 4)) and used(scene, (1, 4), (9, 1))
    # Three flashes: the two cameras have light of the same burst. Not with a board in 90 % of the
    # picture: 2.5 times the light only.
    assert used(scene, (1, 3)) == (scene != NEAR[-1])


@pytest.mark.parametrize("scene", NEAR)
def test_the_mean_level_does_not_tell_the_burst_of_a_near_board(scene: Scene) -> None:
    """The rule of before refused these bursts: its smallest limit was 2.2."""
    assert watch_flashes(picture(scene, 4), picture(scene, 1)) < 2.2


@pytest.mark.parametrize(
    ("part", "level", "ratio"),
    # The log of 1 January 2027, camera A: the refused bursts without a lost frame in their time.
    [(0.35, 45.6, 2.09), (0.35, 45.6, 2.04), (0.35, 45.6, 2.03), (0.5, 58.7, 1.90)],
)
def test_the_refused_bursts_of_the_bench_are_used(part: float, level: float, ratio: float) -> None:
    """A scene with the watch level and with the ratio of the mean levels of the log line."""
    scene = (1.0, 32.0, part)
    watch = picture(scene, 1)
    assert float(watch.mean()) == pytest.approx(level, rel=0.06)
    assert watch_flashes(picture(scene, 4), watch) == pytest.approx(ratio, rel=0.06)
    assert used(scene, (1, 4))


@pytest.mark.parametrize("scene", SCENES)
def test_watch_flashes_are_never_a_burst(scene: Scene) -> None:
    """Also the 6 lines of the log with the ratio 0.99: a watch flash has 0.99 times the light of
    the watch flash before it."""
    assert not used(scene, (1, 1)) and not used(scene, (1, 0.99))
    assert not used(scene, (1, 1), (2, 1))  # neighbours: the frames between them were lost
    assert not used(scene, (1, 1), (9, 1))


@pytest.mark.parametrize("scene", SCENES)
def test_a_half_of_a_burst_is_not_used(scene: Scene) -> None:
    """The other frame of the burst was lost."""
    assert not used(scene, (1, 2)) and not used(scene, (1, 2), (9, 1))


@pytest.mark.parametrize("scene", SCENES)
def test_a_burst_in_two_frames_is_used(scene: Scene) -> None:
    found = burst_picture(burst_of(scene, (1, 2), (2, 2)), "a")
    half = picture(scene, 2).astype(int)
    assert found is not None and np.array_equal(found.image, np.minimum(2 * half, 255))
    assert not used(scene, (1, 2), (3, 2))  # not neighbours


@pytest.mark.parametrize("scene", SCENES)
def test_a_board_that_moves_does_not_make_a_burst(scene: Scene) -> None:
    """White squares come to the places of the black ones: the places of the pixels do not count."""
    watch = picture(scene, 1)
    for shift in (7, 20, 24):
        one, four = (burst_light(picture(scene, n, shift), watch).ratio for n in (1, 4))
        assert one < 1.3 and four > BURST_MIN


@pytest.mark.parametrize(
    ("flashes", "nearer", "scene"),
    # The table of the review of pull request 682, the same at 10 % for each scene of it, and the
    # scenes of this file.
    [
        (2, 1.05, (1.0, 14.0, 0.6)),
        (2, 1.05, (0.3, 16.0, 0.35)),
        (2, 1.10, (1.0, 32.0, 0.5)),
        (1, 1.15, (0.3, 16.0, 0.35)),
        (2, 1.10, (1.0, 14.0, 0.6)),
        (2, 1.10, (0.3, 16.0, 0.35)),
        *((2, 1.10, scene) for scene in SCENES),
        *((1, 1.15, scene) for scene in SCENES),
    ],
)
def test_a_board_that_came_nearer_does_not_make_a_burst(
    flashes: int, nearer: float, scene: Scene
) -> None:
    """A half of a burst or a watch flash, after the board moved nearer: larger and brighter."""
    lit = frame_of(picture(scene, flashes, zoom=nearer), 1)
    watch = {"a": frame_of(picture(scene, 1), 0)}
    assert burst_picture(Burst({"a": [lit]}, FLASHES, watch=watch), "a") is None
    whole = frame_of(picture(scene, 4, zoom=nearer), 1)
    assert burst_picture(Burst({"a": [whole]}, FLASHES, watch=watch), "a") is not None


@pytest.mark.parametrize("scene", [(0.3, 16.0, 0.35), (1.0, 14.0, 0.6)])
def test_a_half_that_passed_does_not_agree_with_the_complete_burst(
    capture: FlashCapture, caplog: pytest.LogCaptureFixture, scene: Scene
) -> None:
    """The board 15 % nearer: the rule for one burst does not find the half."""
    caplog.set_level(logging.INFO, logger="flopshot.calibration.flash_pictures")
    watch = {"a": frame_of(picture(scene, 1), 0)}
    half, whole = (
        Burst({"a": [frame_of(picture(scene, n, zoom=1.15), 1)]}, FLASHES, watch=watch)
        for n in (2, 4)
    )
    assert burst_picture(half, "a") is not None
    found = capture._pictures([half, whole])
    assert "a" not in found[0] and "a" in found[1]
    assert "camera a, burst 1 refused: ratio " in caplog.messages[-1]
    three = burst_of(scene, (1, 3))
    assert all("a" in p for p in capture._pictures([three, burst_of(scene, (1, 4))]))


def test_a_frame_with_all_the_light_gets_no_neighbour() -> None:
    """The neighbour is the frame of a watch flash, when the frames between were lost without a
    sign."""
    watch, full, less = (np.full((160, 240), n, dtype=np.uint8) for n in (10, 45, 40))
    for image, light in ((full, 45), (less, 50)):
        frames = [frame_of(image, 1), frame_of(watch, 2)]
        found = burst_picture(Burst({"a": frames}, FLASHES, watch={"a": frame_of(watch, 0)}), "a")
        assert found is not None and found.light == light


def test_a_watch_frame_without_pixels_in_the_band() -> None:
    """The mean levels count, with the limit for the level of the watch frame."""
    assert [burst_min(level) for level in (0.0, 20.0, 25.0, 30.0, 255.0)] == pytest.approx(
        [2.6, 2.6, 2.4, 2.2, 2.2]
    )
    for level, limit in ((5, 2.6), (60, 2.2)):
        watch = np.full((160, 240), level, dtype=np.uint8)
        light = burst_light(np.full((160, 240), 3 * level, dtype=np.uint8), watch)
        assert (light.ratio, light.limit) == (pytest.approx(3.0), pytest.approx(limit))


def test_two_bright_bursts_are_not_used(capture: FlashCapture) -> None:
    result = capture.offer([burst_of(NEAR[0], (1, 4), (9, 4))])
    assert not result.complete and result.cameras["a"].text == TWO_BURSTS


def test_the_log_has_one_line_for_each_burst(
    capture: FlashCapture, caplog: pytest.LogCaptureFixture
) -> None:
    """The app examines a refused camera again for the text of the pose: no second line."""
    caplog.set_level(logging.INFO, logger="flopshot.calibration.flash_pictures")
    near, far = NEAR[0], FAR[0]
    first = burst_of(near, (1, 2), lost=1)
    other = burst_of(far, (1, 1), (2, 1), camera="b")
    both = Burst(
        {**first.frames, **other.frames},
        FLASHES,
        watch={**first.watch, **other.watch},
        lost=first.lost,
    )
    result = capture.offer([both, burst_of(near, (1, 4))])
    assert [p.text for p in result.cameras.values()] == [LOST_FRAME, NO_BURST]
    a, b, good = caplog.messages
    assert a.startswith("calibration: camera a, burst 1 refused: watch frame level ")
    assert "(one frame), ratio 2." in a
    assert a.endswith("limit 2.60, 1 frame(s) lost in the time of the burst")
    assert b.startswith("calibration: camera b, burst 1 refused: watch frame level ")
    assert b.endswith("(the sum of two frames), ratio 2.00, limit 2.60")
    assert good.startswith("calibration: camera a, burst 2 used: watch frame level ")
    caplog.clear()
    capture.offer([burst_of(near, (1, 4)), burst_of(near, (1, 4), (9, 4))])
    line = caplog.messages[-1]
    assert "camera a, burst 2 refused" in line and "and one more frame with ratio 4." in line
    caplog.clear()
    dark = Burst(
        {"a": [frame_of((picture(near, 4) * 0.4).astype(np.uint8), 1)]},
        FLASHES,
        watch={"a": frame_of((picture(near, 1) * 0.4).astype(np.uint8), 0)},
    )
    capture.offer([burst_of(near, (1, 4)), dark])
    assert ", and " in caplog.messages[-1]
    assert caplog.messages[-1].endswith("in the other burst of the pose")
