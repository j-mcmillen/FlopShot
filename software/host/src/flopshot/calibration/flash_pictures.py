"""The pictures of the calibration board with the flashes of the strobe (issue #528;
software/docs/calibration.md section 5). No thread, no camera and no window: the core
(``flopshot.core.board_capture``) gives the lit frames of each flash sequence.

**One pose is two short bursts** (issue #541): ``BURST_COUNT`` flashes, ``BURST_PERIOD_US`` apart,
thus 1.39 ms from the first flash to the end of the last one. The cameras run free in stream mode:
a burst is in one frame of a camera, or in two consecutive frames. ``burst_picture`` adds these
frames. All the light of the picture of camera A and of camera B is then inside the same 1.39 ms.
The two pictures of a pose are always from the same burst. A burst without a picture of the two
cameras (a lost frame) is not used; the pose is refused if no burst is complete.

**The watch flashes.** The tee watch gives its flashes 50 ms or more before and after a burst. If
the frame of the burst is lost, the brightest frame can be the frame of a watch flash. Two rules
refuse it: a frame of the burst arrives after its first flash and at most ``ARRIVAL_MAX_NS`` after
its last one, and the light of the two bursts of a pose must agree (``LIGHT_AGREES``).

**Still.** The app compares the board of the two bursts in each camera. The pose is refused if the
median movement is more than ``CaptureSettings.still_px``, or if no camera with the board can tell
the movement. The median of the vectors counts, not of the lengths: the noise does not look like
a movement. If only one of the two cameras can tell it, the pose is used and ``unchecked`` counts
it.

**Too bright.** The number of the flashes is the same for each pose. A picture that is too bright is
refused, and the text tells to hold the board farther away.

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
    "saturated": "too bright (too near): hold the board farther away, or tilt it",
    "blurred": "not sharp: hold the board still (or the focus is not correct)",
}
MOVED = "the board moved: hold it still"
NO_LIGHT = "no picture with the light of the flashes"
LOST = "a frame of the camera was lost: no picture with the light of the flashes"
NOT_CHECKED = "one of the two bursts did not show the board, thus the movement is not known"

#: The burst: the settings ``cal_flash_count`` and ``cal_flash_period_us`` of the controller, and
#: the bursts of one pose.
BURST_COUNT = 4
BURST_PERIOD_US = 450
BURSTS = 2
#: A frame arrives this long after the last flash of the burst, or earlier. The next watch flash is
#: 51 ms or more after that flash (controller link section 11.3, ``watch_hz`` 19), and its frame
#: arrives later than the flash.
ARRIVAL_MAX_NS = 50_000_000
#: The contrast of the two bursts of a pose in one camera: the smaller one is this part of the
#: larger one, or more. In the trial (issue #541) one flash gave 0.21 of the light of a burst.
LIGHT_AGREES = 0.5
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
    at each corner), or None without a picture. ``movement_known``: False if only one burst shows
    the board in this camera, thus no check of the movement."""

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


@dataclass(frozen=True, slots=True)
class Burst:
    """One burst. ``frames``: the lit frames of each camera (``Frame``), the brightest first.
    ``flash_ns``: the start of the first and of the last flash (the clock of the frames), None
    without a flash. ``problems``: why a camera has no lit frame."""

    frames: Mapping[str, Sequence[Any]] = field(default_factory=dict)
    flash_ns: tuple[int, int] | None = None
    problems: Mapping[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class BurstPicture:
    """The picture of one burst in one camera. ``t_ns``: the arrival of its brightest frame."""

    image: np.ndarray
    t_ns: int
    detection: Detection | None = None

    @property
    def contrast(self) -> float:
        """The light of the flashes. The constant light of the room does not change it."""
        return float(self.image.std())


def burst_picture(burst: Burst, camera: str) -> BurstPicture | None:
    """The sum of the frames of the burst (module text), at most 255. None: no frame has it."""
    if burst.flash_ns is None:
        return None
    first, last = burst.flash_ns
    frames = [f for f in burst.frames.get(camera, ()) if first <= f.t_ns <= last + ARRIVAL_MAX_NS]
    if not frames:
        return None
    main = frames[0]
    # The burst is shorter than an exposure: at most one more frame has its light.
    other = next((f for f in frames[1:] if abs(f.sequence - main.sequence) == 1), None)
    try:
        image = frame_image(main)
        if other is not None:
            image = cv2.add(image, frame_image(other))
    except ValueError:  # a JPEG frame that is not complete
        return None
    return BurstPicture(image, main.t_ns)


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

    def _pictures(self, bursts: Sequence[Burst]) -> list[dict[str, BurstPicture]]:
        """The pictures of each burst by camera, with their detections. A picture with much less
        light than the other one of its camera is not there: it is not the complete burst."""
        found: list[dict[str, BurstPicture]] = []
        for burst in bursts:
            pictures = {c: burst_picture(burst, c) for c in CAMERAS}
            found.append({c: p for c, p in pictures.items() if p is not None})
        for c in CAMERAS:
            light = [p[c].contrast if c in p else 0.0 for p in found]
            for pictures_of, value in zip(found, light, strict=True):
                if value < LIGHT_AGREES * max(light):
                    pictures_of.pop(c, None)
        for pictures_of in found:
            for c, p in pictures_of.items():
                p.detection = detect_board(p.image, self.board, camera=c, settings=self.detect)
        return found

    def _not_complete(
        self, bursts: Sequence[Burst], found: Sequence[Mapping[str, BurstPicture]]
    ) -> PoseResult:
        """No burst has a picture of the two cameras."""
        cameras: dict[str, CameraPose] = {}
        for c in CAMERAS:
            if all(c in p for p in found):
                shown = found[0][c]
                det = shown.detection
                assert det is not None
                view = board_view(shown.image, det)
                cameras[c] = CameraPose(det.accepted, det.count, f"{det.count} corners", view)
                continue
            texts = [b.problems.get(c) for b, p in zip(bursts, found, strict=True) if c not in p]
            lit = any(b.frames.get(c) for b in bursts)
            text = next((t for t in texts if t), LOST if lit else NO_LIGHT)
            cameras[c] = CameraPose(False, 0, text)
        names = " and ".join(c.upper() for c in CAMERAS if any(c not in p for p in found))
        text = f"NOT USED: no burst with a picture of the two cameras (camera {names})."
        return PoseResult(False, text, cameras)

    def offer(self, bursts: Sequence[Burst]) -> PoseResult:
        """One pose: its bursts (module text)."""
        found = self._pictures(bursts)
        complete = [p for p in found if len(p) == len(CAMERAS)]
        if not complete:
            return self._not_complete(bursts, found)

        def boards(pictures: Mapping[str, BurstPicture]) -> int:
            return sum(p.detection is not None and p.detection.accepted for p in pictures.values())

        chosen = max(complete, key=boards)  # the first one of equals
        cameras: dict[str, CameraPose] = {}
        movement: dict[str, float | None] = {}
        moved = False
        for c in CAMERAS:
            det = chosen[c].detection
            assert det is not None
            view = board_view(chosen[c].image, det)
            if not det.accepted:
                text = FLASH_REASONS.get(det.reason or "", det.reason_text)
                cameras[c] = CameraPose(False, det.count, text, view)
                continue
            moves = [
                movement_px(det, other)
                for p in found
                if p is not chosen and c in p and (other := p[c].detection) is not None
            ]
            move = max((m for m in moves if m is not None), default=None)
            movement[c] = move
            if move is not None and move > self.capture.still_px:
                moved = True
                text = f"the board moved {move:.1f} px between the two bursts: hold it still"
                cameras[c] = CameraPose(False, det.count, text, view)
                continue
            text = f"board found, {det.count} corners"
            if move is None:
                text += " (movement not known)"
            cameras[c] = CameraPose(True, det.count, text, view, move is not None)
        good = {c: chosen[c] for c, pose in cameras.items() if pose.ok}
        if moved:
            return PoseResult(False, f"NOT USED: {MOVED}.", cameras)
        if not good:
            return PoseResult(False, "NOT USED: no camera found the board.", cameras)
        if not any(cameras[c].movement_known for c in good):
            return PoseResult(False, f"NOT USED: {NOT_CHECKED}.", cameras)
        name = f"pair_{self._number + 1:04d}"
        picture = Picture(
            name,
            {c: dataclasses.replace(x.detection, name=name) for c, x in good.items()},  # type: ignore[type-var]
        )
        check = check_picture(
            picture, self.pictures, self.board, settings=self.settings, guide=self.guide
        )
        if not check.useful:
            return PoseResult(False, "NOT USED: the same pose as before. Move the board.", cameras)
        self.folder.write_picture(
            name,
            {c: x.image for c, x in good.items()},
            {c: x.t_ns for c, x in good.items()},
            {c: movement[c] for c in good},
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
    "BURSTS",
    "BURST_COUNT",
    "BURST_PERIOD_US",
    "OTHER_LAYOUT",
    "START_AGAIN",
    "Burst",
    "BurstPicture",
    "CameraPose",
    "FlashCapture",
    "PoseResult",
    "board_view",
    "burst_picture",
    "movement_px",
]
