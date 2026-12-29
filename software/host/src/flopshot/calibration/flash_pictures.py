"""The pictures of the calibration board with the flashes of the strobe (issue #528;
software/docs/calibration.md section 5). No thread, no camera and no window: the core
(``flopshot.core.board_capture``) gives the lit frames of each flash sequence.

One flash sequence is one pose of the board. The cameras run free in stream mode, thus the
flashes of a sequence are in one to three frames of a camera. ``FlashCapture.offer`` takes for
each camera the brightest frame. If a frame is too bright (saturated), or if its board cannot be
used, it takes the next one: that frame has fewer flashes, thus less light.

**Still.** The two cameras do not take their pictures at the same time: up to one frame (8 ms)
apart. A person holds the board, thus it can move in this time. When two lit frames of a camera
show the board, their distance tells the movement: the pose is refused if the median movement
is more than ``CaptureSettings.still_px``. The median of the vectors counts, not of the lengths:
the noise of a dim frame does not look like a movement. With only one lit frame the movement
is not known, and the sharpness of the detection is the only check.

The other rules are those of the picture folder and of the guidance: a copy of an earlier pose
is not kept (``check_picture``), the pictures go into the folder with ``capture.json``
(``PictureFolder``), and ``guidance`` tells what is missing and when the pictures are enough.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from flopshot.calibration.board import BoardSpec
from flopshot.calibration.capture import (
    DEFAULT_CAPTURE,
    CaptureSettings,
    PictureFolder,
    frame_image,
)
from flopshot.calibration.detect import DEFAULT_DETECT, Detection, DetectSettings, detect_board
from flopshot.calibration.guidance import (
    DEFAULT_GUIDANCE,
    Guidance,
    GuidanceSettings,
    check_picture,
    guidance,
)
from flopshot.calibration.result import CAMERAS
from flopshot.calibration.solve import DEFAULT_SETTINGS, CalibrationSettings, Picture

#: The texts of a rejected detection for a person that holds the board in the flashes.
FLASH_REASONS = {
    "no_board": "board not found",
    "saturated": "too bright: hold the board farther away, or tilt it",
    "blurred": "not sharp: hold the board still (or the focus is not correct)",
}
MOVED = "the board moved: hold it still"
#: The width of the picture for the display (px).
VIEW_WIDTH = 640


@dataclass(frozen=True, slots=True, eq=False)
class CameraPose:
    """One pose in one camera. ``ok``: the calibration can use the picture. ``text``: the reason,
    or the number of the corners. ``view``: the picture for the display (BGR, smaller, with a mark
    at each corner), or None without a lit frame."""

    ok: bool
    corners: int
    text: str
    view: np.ndarray | None = None


@dataclass(frozen=True, slots=True)
class PoseResult:
    """One pose. ``taken``: the pictures are kept."""

    taken: bool
    text: str
    cameras: dict[str, CameraPose]


def board_view(image: np.ndarray, detection: Detection | None) -> np.ndarray:
    """The picture for the display (``CameraPose.view``)."""
    scale = VIEW_WIDTH / image.shape[1]
    small = cv2.resize(
        image, (VIEW_WIDTH, round(image.shape[0] * scale)), interpolation=cv2.INTER_AREA
    )
    view = cv2.cvtColor(small, cv2.COLOR_GRAY2BGR)
    if detection is not None:
        colour = (80, 220, 80) if detection.accepted else (60, 170, 255)
        for x, y in detection.corners_px * scale:
            cv2.circle(view, (round(x), round(y)), 3, colour, 1, cv2.LINE_AA)
    return view


def movement_px(a: Detection, b: Detection) -> float | None:
    """The length of the median movement vector of the common corners (module text), or None with
    fewer than 4 common corners."""
    common, ia, ib = np.intersect1d(a.ids, b.ids, return_indices=True)
    if common.size < 4:
        return None
    return float(np.linalg.norm(np.median(a.corners_px[ia] - b.corners_px[ib], axis=0)))


@dataclass(slots=True)
class _Choice:
    frame: Any
    image: np.ndarray
    detection: Detection
    moved_px: float | None


@dataclass
class FlashCapture:
    """The poses of one camera calibration (module text)."""

    board: BoardSpec
    folder: PictureFolder
    capture: CaptureSettings = DEFAULT_CAPTURE
    detect: DetectSettings = DEFAULT_DETECT
    settings: CalibrationSettings = DEFAULT_SETTINGS
    guide: GuidanceSettings = DEFAULT_GUIDANCE
    pictures: list[Picture] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.guidance: Guidance = guidance(
            self.pictures, self.board, settings=self.settings, guide=self.guide
        )

    def _choose(self, camera: str, frames: Sequence[Any]) -> _Choice | None:
        """The frame of a camera (``frames``: the brightest first)."""
        found: list[_Choice] = []
        for frame in frames:
            try:
                image = frame_image(frame)
            except ValueError:
                continue
            det = detect_board(image, self.board, camera=camera, settings=self.detect)
            found.append(_Choice(frame, image, det, None))
            if det.accepted:
                break
        if not found:
            return None
        best = next((c for c in found if c.detection.accepted), None)
        if best is None:  # show the reason of the frame that has the most of the board
            return max(found, key=lambda c: c.detection.count)
        seen = {id(c.frame): c.detection for c in found}
        others = sorted(
            (f for f in frames if f is not best.frame),
            key=lambda f: abs(f.t_ns - best.frame.t_ns),
        )
        for frame in others:
            det = seen.get(id(frame))
            if det is None:
                try:
                    image = frame_image(frame)
                except ValueError:
                    continue
                det = detect_board(image, self.board, camera=camera, settings=self.detect)
            best.moved_px = movement_px(best.detection, det)
            if best.moved_px is not None:
                break
        return best

    def offer(
        self, frames: Mapping[str, Sequence[Any]], problems: Mapping[str, str] | None = None
    ) -> PoseResult:
        """One pose: the lit frames of each camera (``Frame``), the brightest first.
        ``problems``: why a camera has none."""
        problems = problems or {}
        chosen = {c: self._choose(c, frames.get(c, ())) for c in CAMERAS}
        cameras: dict[str, CameraPose] = {}
        moved = False
        for c, choice in chosen.items():
            if choice is None:
                text = problems.get(c) or "no picture with the light of the flashes"
                cameras[c] = CameraPose(False, 0, text)
                continue
            det, view = choice.detection, board_view(choice.image, choice.detection)
            if not det.accepted:
                text = FLASH_REASONS.get(det.reason or "", det.reason_text)
                cameras[c] = CameraPose(False, det.count, text, view)
            elif choice.moved_px is not None and choice.moved_px > self.capture.still_px:
                moved = True
                cameras[c] = CameraPose(False, det.count, MOVED, view)
            else:
                cameras[c] = CameraPose(True, det.count, f"board found, {det.count} corners", view)
        good = {c: chosen[c] for c, pose in cameras.items() if pose.ok}
        if moved:
            return PoseResult(False, f"NOT USED: {MOVED}.", cameras)
        if not good:
            return PoseResult(False, "NOT USED: no camera found the board.", cameras)
        name = f"pair_{len(self.pictures) + 1:04d}"
        picture = Picture(
            name,
            {c: dataclasses.replace(x.detection, name=name) for c, x in good.items()},  # type: ignore[union-attr]
        )
        check = check_picture(
            picture, self.pictures, self.board, settings=self.settings, guide=self.guide
        )
        if not check.useful:
            return PoseResult(False, "NOT USED: the same pose as before. Move the board.", cameras)
        self.folder.write_picture(
            name,
            {c: x.image for c, x in good.items()},  # type: ignore[union-attr]
            {c: x.frame.t_ns for c, x in good.items()},  # type: ignore[union-attr]
        )
        self.pictures.append(picture)
        self.guidance = guidance(
            self.pictures, self.board, settings=self.settings, guide=self.guide
        )
        if len(good) == 2:
            return PoseResult(True, "GOOD: the two cameras found the board.", cameras)
        (camera,) = good
        return PoseResult(True, f"GOOD, but only camera {camera.upper()} found the board.", cameras)


__all__ = ["CameraPose", "FlashCapture", "PoseResult", "board_view", "movement_px"]
