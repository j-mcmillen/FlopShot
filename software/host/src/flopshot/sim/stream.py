"""Two simulated cameras in stream mode (issue #512): the edges of their shutter signals, the
times of their frames, and their images. NOT THE FIRMWARE and not a real camera.

``StreamShutters`` is the model: each camera exposes all the time, with a constant period. The
default values are those of the first hits with the real cameras (27 December 2026): period
8.29 ms, exposure 7.83 ms, thus the shutter is closed for 0.46 ms. The two cameras are not
synchronized. The delay from the opening of the shutter to the frame on the computer is a first
value: nobody measured it.

``StreamScene`` makes the image of a frame: the scene is dark, and each flash in the exposure
adds light to it and one image of the ball or of the club.
"""

from __future__ import annotations

import math
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from flopshot.cameras.interface import Encoding, Payload

#: Firmware ``SHUTTER_EDGES_MAX``: the record has the times of the first edges only.
EDGES_MAX = 16
CAMERAS = ("a", "b")


@dataclass(frozen=True)
class StreamShutters:
    """The exposures of two cameras: number ``k`` of a camera opens at ``phase + k * period``
    (controller us)."""

    period_us: int = 8290
    exposure_us: int = 7831
    phase_us: Mapping[str, int] = field(default_factory=lambda: {"a": 1000, "b": 5200})
    #: From the opening of the shutter to the frame on the computer.
    delay_us: int = 14_000
    #: False: each edge has the level "open", as in the records of the real controller (#503).
    good_levels: bool = False

    def open_us(self, camera: str, k: int) -> int:
        return self.phase_us[camera] + k * self.period_us

    def exposure_at(self, camera: str, t_us: float) -> int | None:
        """The number of the exposure that contains ``t_us``, or None (the shutter is closed)."""
        k = math.floor((t_us - self.phase_us[camera]) / self.period_us)
        return k if t_us <= self.open_us(camera, k) + self.exposure_us else None

    def next_arrival_us(self, camera: str, after_us: int) -> int:
        """The time of the first frame that arrives after ``after_us``."""
        first = self.phase_us[camera] + self.delay_us
        return first + (math.floor((after_us - first) / self.period_us) + 1) * self.period_us

    def edges(self, camera: str, from_us: int, to_us: int, open_level: int) -> dict[str, Any]:
        """``shutter_a`` or ``shutter_b`` of the ``shot`` record: the edges in a time window."""
        found: list[tuple[int, bool]] = []
        k = math.floor((from_us - self.phase_us[camera]) / self.period_us)
        while self.open_us(camera, k) <= to_us:
            opens = self.open_us(camera, k)
            found += [(opens, True), (opens + self.exposure_us, False)]
            k += 1
        found = [(t, o) for t, o in found if from_us <= t <= to_us]
        opening = next((t for t, o in found if o), None)
        closing = next((t for t, o in found if not o and opening is not None and t > opening), None)
        first = found[:EDGES_MAX]
        return {
            "open_us": opening,
            "close_us": closing,
            "edges": len(found),
            "edge_us": [t for t, _ in first],
            "edge_level": [
                open_level if o or not self.good_levels else 1 - open_level for _, o in first
            ],
        }


class StreamScene:
    """The images of one camera in stream mode (an ``ImageSource`` of the test camera layer).

    ``add_flashes`` gives the flashes of a shot (the time of the frames, ns). The image of the
    frame that arrives at ``t_ns`` has the flashes of its exposure: each club flash gives a
    square, each ball flash a circle, at a different place for each flash number.

    ``add_calibration`` gives the calibration flashes of one frame of ``calframes``. A frame with
    ``n`` of them shows ``calibration`` (the picture of the fixture) with the light of ``n``
    flashes: ``n / CALIBRATION_FULL`` of its grey levels, at most the complete picture.

    ``add_watch`` gives a watch flash. Its frame shows ``watch`` (what the camera sees on the mat
    with one watch flash), or without it the light of one calibration flash. A test can change
    ``calibration`` and ``watch`` at each time: the fixture is taken away, a ball comes.
    """

    #: The grey level of the dark scene, and the light that one flash adds to the scene.
    DARK, LIGHT = 2, 6
    #: The picture ``calibration`` has the light of this many calibration flashes: the most that
    #: one exposure of the default shutters contains (1500 us apart).
    CALIBRATION_FULL = 5

    def __init__(
        self,
        shutters: StreamShutters,
        y: int = 400,
        *,
        width: int = 1280,
        height: int = 800,
        radius: int = 14,
        calibration: np.ndarray | None = None,
        wait_flashes: Callable[[int], object] | None = None,
    ) -> None:
        """``wait_flashes``: called before each image with the end of its exposure (ns). It
        returns when the scene has all the flashes up to that time. Without it, an image has no
        light if the simulated controller is later than the camera (issue #540)."""
        self.shutters = shutters
        self._wait_flashes = wait_flashes
        self.y, self.width, self.height, self.radius = y, width, height, radius
        self._lock = threading.Lock()
        self._ball: list[tuple[int, int]] = []  # (flash number, middle of the flash, ns)
        self._club: list[tuple[int, int]] = []
        self.calibration = calibration
        self._calibration_ns: list[int] = []
        self.watch: np.ndarray | None = None
        self._watch_ns: list[int] = []

    @property
    def description(self) -> str:
        return "stream-scene"

    def add_flashes(self, ball_ns: Sequence[int], club_ns: Sequence[int]) -> None:
        with self._lock:
            self._ball = [*self._ball, *enumerate(ball_ns)][-64:]
            self._club = [*self._club, *enumerate(club_ns)][-64:]

    def add_calibration(self, flash_ns: Sequence[int]) -> None:
        with self._lock:
            self._calibration_ns = [*self._calibration_ns, *flash_ns][-64:]

    def add_watch(self, flash_ns: int) -> None:
        with self._lock:
            self._watch_ns = [*self._watch_ns, flash_ns][-64:]

    def ball_xy(self, flash: int) -> tuple[int, int]:
        return round(self.width * (0.25 + 0.07 * flash)), self.y

    def club_xy(self, flash: int) -> tuple[int, int]:
        return round(self.width * (0.05 + 0.05 * flash)), self.y

    def image(self, index: int, t_ns: int = 0) -> tuple[Payload, Encoding, int, int]:
        import cv2  # not at the top: the runner sets the environment of OpenCV first

        opens = t_ns - self.shutters.delay_us * 1000
        closes = opens + self.shutters.exposure_us * 1000
        if self._wait_flashes is not None:
            self._wait_flashes(closes)
        with self._lock:
            ball = [n for n, t in self._ball if opens <= t <= closes]
            club = [n for n, t in self._club if opens <= t <= closes]
            cal = sum(opens <= t <= closes for t in self._calibration_ns)
            watch = sum(opens <= t <= closes for t in self._watch_ns)
        picture = self.watch
        if watch and not cal and picture is not None:
            return np.maximum(self.DARK, picture), "png-gray8", self.width, self.height
        cal += watch
        level = min(self.DARK + self.LIGHT * (len(ball) + len(club) + cal), 60)
        image = np.full((self.height, self.width), level, dtype=np.uint8)
        if cal and self.calibration is not None:
            light = min(1.0, cal / self.CALIBRATION_FULL)
            image = np.maximum(self.DARK, cv2.convertScaleAbs(self.calibration, alpha=light))
        r = self.radius
        for n in club:
            x, y = self.club_xy(n)
            cv2.rectangle(image, (x - r, y - r), (x + r, y + r), 150, thickness=-1)
        for n in ball:
            cv2.circle(image, self.ball_xy(n), r, 235, thickness=-1, lineType=cv2.LINE_AA)
        return image, "png-gray8", self.width, self.height
