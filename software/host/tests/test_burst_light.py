"""The light that a picture must have to be the burst of a pose (``burst_min``, issue #616): dark
pictures, and bright pictures of a board near the cameras. The grey levels of the pictures are made
directly from the ratios that were measured at the bench."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pytest

from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.capture import PictureFolder, capture_info
from flopshot.calibration.flash_pictures import (
    BURST_MIN,
    BURST_MIN_BRIGHT,
    NO_BURST,
    TWO_BURSTS,
    Burst,
    FlashCapture,
    burst_min,
    burst_picture,
    watch_flashes,
)
from flopshot.calibration.result import Optics
from flopshot.cameras.interface import Frame

MS = 1_000_000
FLASHES = (0, 1_350_000)
#: Issue #616, one calibration at the bench, the bursts that are completely in one frame: the mean
#: levels of the watch frame, and the smallest and the largest ratio.
MEASURED = [
    ((5.0, 10.0), (3.73, 4.61)),
    ((10.0, 15.0), (3.12, 4.35)),
    ((15.0, 20.0), (3.40, 3.73)),
    ((20.0, 30.0), (2.99, 3.32)),
    ((30.0, 35.0, 45.0), (2.45, 2.66)),
]
ROWS = [(level, ratio) for levels, ratios in MEASURED for level in levels for ratio in ratios]
DARK = (5.0, 12.0, 20.0)
BRIGHT = (30.0, 35.0, 45.0)


@pytest.fixture
def capture(tmp_path: Path) -> FlashCapture:
    info = capture_info(DEFAULT_BOARD, {"a": 0, "b": 0}, Optics())
    return FlashCapture(DEFAULT_BOARD, PictureFolder(tmp_path / "pictures", info))


def of_level(level: float) -> np.ndarray:
    """A small picture with this mean level, also in each 8th pixel. No pixel is at its limit."""
    ramp = np.tile(np.repeat(np.linspace(0.5, 1.5, 30), 8), (160, 1)) * level
    image = np.floor(ramp + np.random.default_rng(1).random(ramp.shape))
    assert image.max() < 250
    return image.astype(np.uint8)


def frame_of(image: np.ndarray, sequence: int, camera: str = "a") -> Frame:
    h, w = image.shape
    return Frame(camera, sequence, (20 + 8 * sequence) * MS, image, "png-gray8", w, h)  # type: ignore[arg-type]


def burst_of(level: float, *lit: tuple[int, float], camera: str = "a") -> Burst:
    """A burst after a watch frame with this level. ``lit``: the sequence number and the ratio of
    each lit frame, the brightest one first."""
    frames = [frame_of(of_level(level * ratio), n, camera) for n, ratio in lit]
    watch = Frame(camera, 0, -90 * MS, of_level(level), "png-gray8", 240, 160)  # type: ignore[arg-type]
    return Burst({camera: frames}, FLASHES, watch={camera: watch})


def used(level: float, *lit: tuple[int, float]) -> bool:
    return burst_picture(burst_of(level, *lit), "a") is not None


def test_the_limit_depends_on_the_level_of_the_watch_frame() -> None:
    assert [burst_min(level) for level in (0.0, 20.0)] == [BURST_MIN] * 2 == [2.6] * 2
    assert burst_min(25.0) == pytest.approx(2.4)
    assert (
        [burst_min(level) for level in (30.0, 45.0, 255.0)] == [BURST_MIN_BRIGHT] * 3 == [2.2] * 3
    )


@pytest.mark.parametrize(("level", "ratio"), ROWS)
def test_each_measured_burst_is_used(level: float, ratio: float) -> None:
    """Before, the app refused the bursts of the last row."""
    assert watch_flashes(of_level(level * ratio), of_level(level)) == pytest.approx(ratio, rel=0.01)
    assert used(level, (1, ratio))


@pytest.mark.parametrize("level", [*DARK, 25.0, *BRIGHT])
def test_watch_flashes_are_never_a_burst(level: float) -> None:
    assert not used(level, (1, 1.0))
    assert not used(level, (1, 1.0), (2, 1.0))  # neighbours: the frames between them were lost
    assert not used(level, (1, 1.0), (9, 1.0))


@pytest.mark.parametrize(
    ("level", "ratio"),
    # Dark: two flashes of the largest measured burst (5.1). Bright: the two measured halves.
    [*((x, 2.55) for x in DARK), *((x, r) for x in BRIGHT for r in (1.61, 1.66))],
)
def test_a_half_of_a_burst_is_not_used(level: float, ratio: float) -> None:
    """The other frame of the burst was lost."""
    assert not used(level, (1, ratio))
    assert not used(level, (1, ratio), (9, 1.0))  # and a later watch flash


@pytest.mark.parametrize("level", BRIGHT)
def test_a_bright_burst_in_two_frames_is_used(level: float) -> None:
    found = burst_picture(burst_of(level, (1, 1.66), (2, 1.61)), "a")
    assert found is not None
    assert found.light == pytest.approx(level * 3.27, rel=0.02)
    assert not used(level, (1, 1.66), (3, 1.61))  # not neighbours


@pytest.mark.parametrize("level", BRIGHT)
def test_two_bright_bursts_are_not_used(capture: FlashCapture, level: float) -> None:
    result = capture.offer([burst_of(level, (1, 2.5), (9, 2.45))])
    assert not result.complete and result.cameras["a"].text == TWO_BURSTS
    assert used(level, (1, 2.45), (9, 1.0))  # a watch flash is not a second burst


def test_the_log_has_one_line_for_each_refused_burst(
    capture: FlashCapture, caplog: pytest.LogCaptureFixture
) -> None:
    """The app examines a refused camera again for the text of the pose: no second line."""
    caplog.set_level(logging.INFO, logger="flopshot.calibration.flash_pictures")
    first = burst_of(40.0, (1, 1.66))
    other = burst_of(12.0, (1, 1.0), (2, 1.0), camera="b")
    both = Burst({**first.frames, **other.frames}, FLASHES, watch={**first.watch, **other.watch})
    result = capture.offer([both, burst_of(40.0, (1, 2.5))])
    assert [p.text for p in result.cameras.values()] == [NO_BURST, NO_BURST]
    assert caplog.messages == [
        "calibration: camera a, burst 1 refused: watch frame level 40.0, picture level 66.4 "
        "(one frame), ratio 1.66, limit 2.20",
        "calibration: camera b, burst 1 refused: watch frame level 12.0, picture level 24.0 "
        "(the sum of two frames), ratio 2.00, limit 2.60",
    ]
    caplog.clear()
    capture.offer([burst_of(40.0, (1, 2.5)), burst_of(40.0, (1, 2.5), (9, 2.45))])
    (line,) = caplog.messages
    assert "camera a, burst 2 refused" in line and "one more frame with ratio 2.45" in line
    caplog.clear()
    capture.offer([burst_of(40.0, (1, 2.5)), burst_of(10.0, (1, 4.0))])
    (line,) = caplog.messages
    assert line.endswith(
        "burst 2 refused: picture level 40.0, and 100.0 in the other burst of the pose"
    )
    caplog.clear()
    capture.offer([burst_of(40.0, (1, 2.5))])
    assert not caplog.messages


def test_the_text_tells_the_causes_and_the_action() -> None:
    for part in ("lost camera frames", "moved nearer or away", "room light", "Hold the board"):
        assert part in NO_BURST
