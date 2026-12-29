"""The pictures of the calibration board with the flashes of the strobe (issue #528;
software/docs/calibration.md section 5). No thread, no camera and no window: the core
(``flopshot.core.board_capture``) gives the lit frames of each flash sequence.

One flash sequence is one pose of the board. The cameras run free in stream mode, thus the
flashes of a sequence are in one to three frames of a camera. ``FlashCapture.offer`` takes for
each camera the brightest frame. If a frame is too bright (saturated), or if its board cannot be
used, it takes the next one: that frame has fewer flashes, thus less light.

**Still.** The two cameras do not take their pictures at the same time. With the brightest frame
of each camera the light of the two pictures is up to approximately 5 ms apart, and with another
lit frame up to the length of the flash sequence (10.5 ms with the default pattern). A person holds
the board, thus it can move in this time. When two lit frames of a camera
show the board, their distance tells the movement: the pose is refused if the median movement
is more than ``CaptureSettings.still_px``. The median of the vectors counts, not of the lengths:
the noise of a dim frame does not look like a movement. With only one lit frame the movement
is not known, and the sharpness of the detection is the only check: ``unchecked`` counts these
pictures.

**A bad picture.** One picture with a large error (the code ``outlier``: the board moved or bent)
refuses the complete calibration, and more pictures do not repair it. The person cannot find it at
the unit. Thus the app takes the worst one out and calculates again, at most ``DROP_MAX`` times.
Its files go into the folder ``not-used``, and the result tells it (``dropped``). After that, one
more bad picture refuses each calculation: ``start_again`` tells it.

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
from flopshot.calibration.folder import FolderSolve, solve_picture_folder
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
#: The most pictures that the app takes out because of their error. More of them show another fault.
DROP_MAX = 3
NOT_USED_DIR = "not-used"
START_AGAIN = (
    f"The app took {DROP_MAX} pictures out because of a large error, and one more picture has a "
    "large error. More pictures do not repair this. Push 'End without a result', then start again."
)
OTHER_LAYOUT = (
    "The board is not the board of the first pictures: its squares or its markers are different. "
    "Select the first board, or start the camera calibration again."
)


@dataclass(frozen=True, slots=True, eq=False)
class CameraPose:
    """One pose in one camera. ``ok``: the calibration can use the picture. ``text``: the reason,
    or the number of the corners. ``view``: the picture for the display (BGR, smaller, with a mark
    at each corner), or None without a lit frame. ``movement_known``: False if the camera has only
    one lit frame with the board, thus no check of the movement."""

    ok: bool
    corners: int
    text: str
    view: np.ndarray | None = None
    movement_known: bool = True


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
    dropped: list[str] = field(default_factory=list)
    #: The limit of ``DROP_MAX`` is reached, and a bad picture is still there.
    start_again: bool = False
    _number: int = 0
    _unchecked: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.guidance: Guidance = guidance(
            self.pictures, self.board, settings=self.settings, guide=self.guide
        )

    @property
    def unchecked(self) -> int:
        """The pictures without a movement check in one camera or more (module text)."""
        return sum(p.name in self._unchecked for p in self.pictures)

    def use_board(self, board: BoardSpec) -> bool:
        """The sizes of the board as measured now, also for the pictures until now: the corners in
        a picture do not depend on the sizes. False: no change. Raises ValueError for another
        layout, and OSError if ``capture.json`` cannot be written. Not during ``offer``."""
        if not self.board.same_layout(board):
            raise ValueError(OTHER_LAYOUT)
        if board == self.board:
            return False
        info, before = self.folder.info, self.folder.info.get("board")
        info["board"] = board.json()
        try:
            self.folder.save()
        except OSError:
            info["board"] = before
            raise
        self.board = board
        # The reasons of a trial calculation with the old sizes tell nothing now.
        self.guidance = dataclasses.replace(
            self.guidance, enough=False, missing=(), trial_result=None
        )
        return True

    def _drop_worst(self, result: Any) -> bool:
        """Take the picture with the largest error out (module text). False: the result is not
        refused because of a picture, or the limit is reached."""
        bad = {(r.picture, r.camera) for r in result.refusals() if r.code == "outlier"}
        errors: dict[str, float] = {}
        for q in result.pictures:
            if (q.name, q.camera) in bad:
                errors[q.name] = max(q.rms_px, errors.get(q.name, 0.0))
        if not errors:
            return False
        if len(self.dropped) >= DROP_MAX:
            self.start_again = True
            return False
        name = max(errors, key=lambda n: errors[n])
        info = self.folder.info
        (entry,) = [e for e in info["pictures"] if e["name"] == name]
        place = self.folder.path / NOT_USED_DIR
        place.mkdir(exist_ok=True)
        for file in entry["files"].values():
            (self.folder.path / file).replace(place / file)
        info["pictures"].remove(entry)
        info["not_used"] = [*info.get("not_used", []), {**entry, "rms_px": float(errors[name])}]
        self.folder.save()
        self.pictures = [p for p in self.pictures if p.name != name]
        self.dropped.append(name)
        return True

    def _guide(self) -> None:
        """The guidance again, without a bad picture that its trial calculation found."""
        self.start_again = False
        while True:
            self.guidance = guidance(
                self.pictures, self.board, settings=self.settings, guide=self.guide
            )
            trial = self.guidance.trial_result
            if trial is None or not trial.refused or not self._drop_worst(trial):
                return

    def solve(self, **kwargs: Any) -> FolderSolve:
        """``solve_picture_folder`` of the pictures, without the bad pictures."""
        self.start_again = False
        while True:
            solved = solve_picture_folder(self.folder.path, **kwargs)
            if not solved.result.refused or not self._drop_worst(solved.result):
                return solved
            solved.file.unlink()  # one result in the folder: that of the pictures in it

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
                known = choice.moved_px is not None
                text = f"board found, {det.count} corners"
                if not known:
                    text += " (movement not known)"
                cameras[c] = CameraPose(True, det.count, text, view, known)
        good = {c: chosen[c] for c, pose in cameras.items() if pose.ok}
        if moved:
            return PoseResult(False, f"NOT USED: {MOVED}.", cameras)
        if not good:
            return PoseResult(False, "NOT USED: no camera found the board.", cameras)
        name = f"pair_{self._number + 1:04d}"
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
            {c: x.moved_px for c, x in good.items()},  # type: ignore[union-attr]
        )
        self._number += 1
        if not all(cameras[c].movement_known for c in good):
            self._unchecked.add(name)
        self.pictures.append(picture)
        self._guide()
        if len(good) == 2:
            return PoseResult(True, "GOOD: the two cameras found the board.", cameras)
        (camera,) = good
        return PoseResult(True, f"GOOD, but only camera {camera.upper()} found the board.", cameras)


__all__ = [
    "OTHER_LAYOUT",
    "START_AGAIN",
    "CameraPose",
    "FlashCapture",
    "PoseResult",
    "board_view",
    "movement_px",
]
