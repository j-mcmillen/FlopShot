"""The pictures of the calibration board with the flashes of the strobe (issue #528;
software/docs/calibration.md section 5). No thread, no camera and no window: the core
(``flopshot.core.board_capture``) gives the lit frames of each flash sequence.

**One pose is two short bursts** (issue #541): ``BURST_COUNT`` flashes, ``BURST_PERIOD_US`` apart,
thus 1.39 ms from the first flash to the end of the last one. The cameras run free in stream mode:
a burst is in one frame of a camera, or in two consecutive frames. ``burst_picture`` adds these
frames. All the light of the picture of camera A and of camera B is then inside the same 1.39 ms.
The two pictures of a pose are always from the same burst. A burst without a picture of the two
cameras (a lost frame) is not used; the pose is refused if no burst is complete.

**The frame of the burst** (``burst_picture``). The tee watch gives a flash each 105 ms, 50 ms or
more before and after a burst, and its frames are also in the time window of the burst. The arrival
time does not tell which frame has the burst: on a computer with a high load a frame came 37 ms to
67 ms after the flash, the frame of the next watch flash 91 ms to 99 ms after it, and many frames
were lost. The light tells it. A watch flash is one flash and a burst is four. ``Burst.watch`` is a
frame with the light of a watch flash in the same scene: the core takes the brightest frame that
came in the half second before the first burst of the pose, when no burst was possible.

**The ratio** (``burst_light``, issues #616 and #679). The grey levels of the camera are not
proportional to the light: a bright pixel gets less for each flash. The mean of a complete frame
depends on the quantity of bright pixels, thus a complete burst of a near board had only 1.9 to 2.1
times the mean level of its watch frame, as much as half of a burst with the board far away. But the
same pixel with the same light always gets the same level. Thus only the pixels count that have
``BAND`` grey levels in the watch frame: dark enough to have room for four flashes, and bright
enough to be above the black limit of the camera. Measured with 315 frames of the bench
(30 December 2026, watch frames of 8 to 42 grey levels): a complete burst 3.2 to 4.1, three flashes
3.0 to 3.1, half of a burst 2.0 to 2.2, the sum of its two halves 4.1 to 4.3, and a watch flash 1.0
or less, each one at each level.

**A board that moves between the two frames** changes the pixels of the band, and the ratio with
them. Thus three ratios are made, and the smallest one counts (``_band_ratio``). Two compare the
pixels in the sequence of their level (the mean, and the median): a bright square at the place of a
dark one is not more light there. But a board that is nearer is larger in the picture, and its white
squares come into the sequence of the dark pixels: half of a burst with the board 5 % nearer had a
mean of 2.7. The third one is the median of the ratios of the same places: the white squares come to
less than half of them. With a board that does not move the three are almost equal. Calculated with
the levels of the camera: half of a burst stays below the limit up to 10 % nearer in all the scenes
of the tests. At 15 % nearer it can pass: the board then really gets 1.3 times the light of the
flash. With a board in 90 % of the picture, three flashes of four have only 2.5 now: not used.

The rules:

- The brightest lit frame of the window, with its brighter lit neighbour (the sequence numbers),
  is the burst if it has ``BURST_MIN`` times the light of the watch flash, or more. One watch flash
  has 1 time that light. Two frames with a watch flash, which are neighbours only when all the
  frames between them were lost, have 2 times if the board does not move.
- If almost no pixel is in the band (``BAND_PART``), the mean level of the complete frames counts,
  with a limit that depends on the level of the watch frame (``burst_min``).
- Two faults stay possible when frames were lost without a sign from the reader. Two frames with a
  watch flash pass if the board moved nearer and each one has 1.3 times the light of the watch frame
  or more. A part of a burst passes if its sum with the frame of a watch flash has the limit.
- The sequence number counts the frames that arrived, not the lost ones. Thus a frame of a watch
  flash can also be the neighbour of a burst. A frame that has the light of all the flashes
  (``BURST_FULL``) gets no neighbour.
- If one of the two frames of a divided burst was lost, the other one can have three flashes. That
  is a good picture if it has the necessary light.
- Without a frame of a watch flash the app cannot tell the difference, and there is no picture.
- The light of the two bursts of a pose must agree: the mean level (``LIGHT_AGREES``) and the ratio
  (``RATIO_AGREES``). The second rule finds a half that passed because the board moved nearer, if
  the other burst is complete.
- A lost frame is the usual cause of a refused burst. At the bench (1 January 2027) the app refused
  28 bursts, and the reader counted 22 lost frames in the same poses, none of them read too late by
  the app. ``Burst.lost`` tells it: it changes the text and the log line, not the rule.
- The log file has one line with the levels and the ratio for each burst that is refused because of
  its light, and for each burst that is used. Two kinds of line are different: that of two bursts
  that do not agree has only the levels or the ratios of the two pictures, and that of a camera with
  only frames from before the first flash has no number. The text of a pause tells the probable causes and
  what to do (``NO_BURST_HELP``, or ``LOST_FRAME_HELP``).

**The light of the room** is assumed to be much less than that of a watch flash (0.0 grey levels
with the filters of the unit). It makes the ratio smaller, and it counts two times in the sum of two
frames. It does not make a picture of a watch flash if the board does not move: the ratio of such
frames stays 2 or less. With a room light of 1.3 times a watch flash or more, a burst in one frame
does not have the necessary ratio any more, and the pose is refused.

**Movement.** The app compares the board of the two bursts in each camera. The median movement is
information in the text of the pose and in ``capture.json``. It does not refuse the pose: the light
of the pair is inside 1.39 ms, and the bursts are approximately 0.3 s apart. ``unchecked`` counts
the pictures without this information in one camera or more. The median of the vectors counts, not
of the lengths: the noise does not look like a movement. It does not see a turn of the board in its
plane. The second burst is a spare for a lost frame.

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
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from flopshot.calibration.board import BoardSpec
from flopshot.calibration.capture import PictureFolder, frame_image
from flopshot.calibration.detect import DEFAULT_DETECT, Detection, DetectSettings, detect_board
from flopshot.calibration.folder import FolderSolve, solve_picture_folder
from flopshot.calibration.guidance import (
    DEFAULT_GUIDANCE,
    Guidance,
    GuidanceSettings,
    check_picture,
    guidance,
    with_camera_height,
)
from flopshot.calibration.result import CAMERAS
from flopshot.calibration.solve import DEFAULT_SETTINGS, CalibrationSettings, Picture
from flopshot.cameras.frame_times import light_from

log = logging.getLogger(__name__)

#: The texts of a rejected detection for a person that holds the board in the flashes.
FLASH_REASONS = {
    "no_board": "board not found",
    "saturated": "too bright (too near): hold the board farther away, or tilt it",
    "blurred": "not sharp: hold the board still (or the focus is not correct)",
}
NO_LIGHT = "no picture with the light of the flashes"
#: Short: it is below the picture of a camera, and a long text makes the picture smaller.
NO_BURST = "no picture with the complete light of the burst"
#: The reader told a lost frame in the time of the burst (``Burst.lost``).
LOST_FRAME = "the camera lost the frame of the burst"
#: Only the text of a pause has it.
NO_BURST_HELP = (
    "Probable causes: lost camera frames (a board that is very near the cameras, or a busy "
    "computer), a board that moved away, or much room light. Hold the board still and a little "
    "farther away, close other programs, and use less room light, then push 'Continue with these "
    "pictures'."
)
#: The same when the reader told the lost frame.
LOST_FRAME_HELP = (
    "Cause: frames lost by the camera in the time of the burst. This occurs with a board that is "
    "very near the cameras, or with a busy computer. Hold the board a little farther away and "
    "close other programs, then push 'Continue with these pictures'."
)
NO_WATCH = (
    "no picture of a watch flash before the burst, thus the app cannot tell which picture has the "
    "burst"
)
TWO_BURSTS = "two pictures with the light of a burst in the time of one burst"
NOT_READ = "the picture of the camera cannot be read"

#: The burst: the settings ``cal_flash_count`` and ``cal_flash_period_us`` of the controller, and
#: the bursts of one pose.
BURST_COUNT = 4
BURST_PERIOD_US = 450
BURSTS = 2
#: The pixels that tell the light (module text): from this grey level of the watch frame, to less
#: than that one. They must be this part of the picture or more, else the complete frames count.
BAND = (8.0, 40.0)
BAND_PART = 0.02
#: The smallest light of a burst, in units of the light of a watch flash (module text): between half
#: of a burst (2.2 at most) and three flashes (3.0 or more).
BURST_MIN = 2.6
#: A frame with this light has all the flashes of its burst. Most complete frames have less (3.2 to
#: 4.1): they get a neighbour, if there is one. Its light is that of a part of the same burst, or of
#: one watch flash on the same scene.
BURST_FULL = 4.3
#: The limit for the mean levels of bright frames (``burst_min``). Two frames with a watch flash
#: have 2.0 at each level.
BURST_MIN_BRIGHT = 2.2
#: The mean grey level of the watch frame where the limit starts to go down, and where it has its
#: smallest value.
BRIGHT_FROM = 20.0
BRIGHT_FULL = 30.0
#: The light of the two bursts of a pose in one camera: the smaller one is this part of the larger
#: one, or more.
LIGHT_AGREES = 0.5
#: The same for the ratios (``BurstLight``) of the two bursts: between half of a burst (0.5; 0.61
#: with a board that moved nearer) and three of its four flashes (0.75).
RATIO_AGREES = 0.68
#: A pixel with this grey level or more does not tell its light: it is possibly at its limit.
CLIPPED = 250
#: The light uses each 8th pixel of each 8th row.
LIGHT_STEP = 8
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
    or the number of the corners with the movement. ``view``: the picture for the display (BGR,
    smaller, with a mark at each corner), or None without a picture. ``movement_known``: False if
    only one burst shows the board in this camera."""

    ok: bool
    corners: int
    text: str
    view: np.ndarray | None = None
    movement_known: bool = True


@dataclass(frozen=True, slots=True)
class PoseResult:
    """One pose. ``taken``: the pictures are kept. ``complete``: False if no burst has a picture of
    the two cameras."""

    taken: bool
    text: str
    cameras: dict[str, CameraPose]
    complete: bool = True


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
    """One burst. ``frames``: the lit frames of each camera in its time window (``Frame``), the
    brightest first. ``flash_ns``: the start of the first and of the last flash (the clock of the
    frames), None without a flash. ``problems``: why a camera has no lit frame. ``watch``: a frame
    of each camera with the light of a watch flash in the same scene (module text). ``lost``: the
    frames that a camera lost in the time of the burst, as its reader told it."""

    frames: Mapping[str, Sequence[Any]] = field(default_factory=dict)
    flash_ns: tuple[int, int] | None = None
    problems: Mapping[str, str] = field(default_factory=dict)
    watch: Mapping[str, Any] = field(default_factory=dict)
    lost: Mapping[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class BurstPicture:
    """The picture of one burst in one camera. ``t_ns``: the time of its brightest frame.
    ``ratio``: its light in units of the light of a watch flash (``BurstLight``)."""

    image: np.ndarray
    t_ns: int
    detection: Detection | None = None
    ratio: float = 0.0

    @property
    def light(self) -> float:
        """The mean grey level. The light of the room is in it, two times in a sum of two frames
        (module text)."""
        return _level(self.image)


@dataclass(frozen=True, slots=True)
class BurstLight:
    """The light of a picture in units of the light of a watch flash (module text). ``limit``: a
    burst has this ratio or more."""

    ratio: float
    limit: float


def burst_light(image: np.ndarray, watch: np.ndarray) -> BurstLight:
    """The light of ``image`` with the watch frame ``watch`` (module text)."""
    unit = np.sort(watch[::LIGHT_STEP, ::LIGHT_STEP], axis=None).astype(np.float64)
    band = (unit >= BAND[0]) & (unit < BAND[1])
    if band.mean() < BAND_PART:
        return BurstLight(watch_flashes(image, watch), burst_min(_level(watch)))
    return BurstLight(_band_ratio(image, watch, unit, band), BURST_MIN)


def _band_ratio(image: np.ndarray, watch: np.ndarray, unit: np.ndarray, band: np.ndarray) -> float:
    """The smallest of the three ratios (module text). ``unit``: the sorted pixels of the watch
    frame. ``band``: those that count."""
    light = np.sort(image[::LIGHT_STEP, ::LIGHT_STEP], axis=None)[band].astype(np.float64)
    unit = unit[band]
    at = watch[::LIGHT_STEP, ::LIGHT_STEP].astype(np.float64)
    here = (at >= BAND[0]) & (at < BAND[1])
    place = np.median(image[::LIGHT_STEP, ::LIGHT_STEP][here] / at[here])
    return float(min(light.mean() / unit.mean(), np.median(light / unit), place))


def watch_flashes(image: np.ndarray, watch: np.ndarray) -> float:
    """The mean level of ``image`` in units of that of ``watch``, for a watch frame without pixels
    in the band (``burst_light``). The pixels that are at their limit in ``image`` do not count,
    thus a picture that is too bright stays a burst."""
    light = image[::LIGHT_STEP, ::LIGHT_STEP].astype(np.float64)
    unit = watch[::LIGHT_STEP, ::LIGHT_STEP].astype(np.float64)
    open_ = light < CLIPPED
    if not open_.any():
        open_[:] = True
    return float(light[open_].mean() / max(unit[open_].mean(), 0.01))


def burst_min(watch_level: float) -> float:
    """The limit for ``watch_flashes`` with a watch frame of this mean grey level."""
    return float(np.interp(watch_level, (BRIGHT_FROM, BRIGHT_FULL), (BURST_MIN, BURST_MIN_BRIGHT)))


def _level(image: np.ndarray) -> float:
    """The mean grey level. The light of the room is in it."""
    return float(image[::LIGHT_STEP, ::LIGHT_STEP].mean())


def _neighbours(a: Any, b: Any) -> bool:
    """True if no exposure is between the two frames: the numbers do not show a lost frame."""
    first, second = sorted((a, b), key=lambda f: f.sequence)
    return second.sequence - first.sequence == 1 and not second.lost_before


@dataclass(frozen=True, slots=True)
class _Examined:
    """A burst in one camera: its picture, or why there is none (``why``, for the user). ``light``:
    the levels and the ratio for the log file ("" if no light was compared)."""

    picture: BurstPicture | None
    why: str = ""
    light: str = ""


def _examine(burst: Burst, camera: str) -> _Examined:
    if burst.flash_ns is None:
        return _Examined(None, burst.problems.get(camera) or NO_LIGHT)
    lost = burst.lost.get(camera, 0)
    lost_text = f", {lost} frame(s) lost in the time of the burst" if lost else ""
    no_burst = LOST_FRAME if lost else NO_BURST
    start = burst.flash_ns[0]
    frames = [f for f in burst.frames.get(camera, ()) if light_from(f, start)]
    if not frames:
        early = bool(burst.frames.get(camera))
        why = burst.problems.get(camera) or (no_burst if early else NO_LIGHT)
        text = f"each lit frame is from before its first flash{lost_text}" if early else ""
        return _Examined(None, why, text)
    if burst.watch.get(camera) is None:
        return _Examined(None, NO_WATCH)
    main = frames[0]
    try:
        watch, image = frame_image(burst.watch[camera]), frame_image(main)
        other, light = None, burst_light(image, watch)
        if light.ratio < BURST_FULL:
            # The burst is shorter than an exposure: at most one more frame has its light.
            other = next((f for f in frames[1:] if _neighbours(f, main)), None)
        if other is not None:
            image = cv2.add(image, frame_image(other))
            light = burst_light(image, watch)
        parts = "one frame" if other is None else "the sum of two frames"
        text = (
            f"watch frame level {_level(watch):.1f}, picture level {_level(image):.1f} ({parts}), "
            f"ratio {light.ratio:.2f}, limit {light.limit:.2f}{lost_text}"
        )
        if light.ratio < light.limit:
            return _Examined(None, no_burst, text)
        for frame in frames[1:]:  # for example a very late frame of the burst before this one
            if frame is other:
                continue
            second = burst_light(frame_image(frame), watch)
            if second.ratio >= second.limit:
                more = f", and one more frame with ratio {second.ratio:.2f}"
                return _Examined(None, TWO_BURSTS, text + more)
    except ValueError:  # a JPEG frame that is not complete
        return _Examined(None, NOT_READ)
    return _Examined(BurstPicture(image, main.t_ns, ratio=light.ratio), light=text)


def burst_picture(burst: Burst, camera: str) -> BurstPicture | None:
    """The sum of the frames of the burst (module text), at most 255. None: no frame has it."""
    return _examine(burst, camera).picture


@dataclass
class FlashCapture:
    """The poses of one camera calibration (module text)."""

    board: BoardSpec
    folder: PictureFolder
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
        """The pictures with a movement that is not known in one camera or more (module text)."""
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
        self._state()
        return True

    def use_spacing(self, spacing_m: float) -> bool:
        """The expected distance between the cameras (m) of now, for the guidance and the
        calculation of all the pictures. False: no change. Not during ``offer``."""
        if spacing_m == self.settings.mechanical_baseline_m:
            return False
        self.settings = dataclasses.replace(self.settings, mechanical_baseline_m=spacing_m)
        self._state()
        return True

    def use_camera_height(self, height_m: float | None) -> bool:
        """The height of the cameras above the mat (m, None: not known) of now, for the guidance and
        the calculation of all the pictures. False: no change. Not during ``offer``."""
        if height_m == self.guide.camera_height_m:
            return False
        self.guide = dataclasses.replace(self.guide, camera_height_m=height_m)
        self.settings = with_camera_height(self.settings, height_m)
        self._state()
        return True

    def _state(self) -> None:
        """The guidance again after a change of the pictures or of the sizes without a new pose. No
        trial calculation: ``enough`` comes only with the next pose."""
        guide = dataclasses.replace(self.guide, trial_calculation=False)
        state = guidance(self.pictures, self.board, settings=self.settings, guide=guide)
        self.guidance = dataclasses.replace(state, enough=False)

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
        """``solve_picture_folder`` of the pictures with ``settings``, without the bad pictures.
        ``guidance`` then has the state of the pictures that stay."""
        self.start_again = False
        while True:
            solved = solve_picture_folder(self.folder.path, settings=self.settings, **kwargs)
            if not solved.result.refused or not self._drop_worst(solved.result):
                return solved
            self._state()
            solved.file.unlink()  # one result in the folder: that of the pictures in it

    def _pictures(self, bursts: Sequence[Burst]) -> list[dict[str, BurstPicture]]:
        """The pictures of each burst by camera, with their detections. A picture with much less
        light than the other one of its camera is not there: it is not the complete burst."""
        found: list[dict[str, BurstPicture]] = []
        for n, burst in enumerate(bursts, 1):
            pictures: dict[str, BurstPicture] = {}
            for c in CAMERAS:
                found_one = _examine(burst, c)
                if found_one.picture is not None:
                    pictures[c] = found_one.picture
                if found_one.light:
                    what = "refused" if found_one.picture is None else "used"
                    log.info("calibration: camera %s, burst %d %s: %s", c, n, what, found_one.light)
            found.append(pictures)
        for c in CAMERAS:
            light = [p[c].light if c in p else 0.0 for p in found]
            for n, (pictures_of, value) in enumerate(zip(found, light, strict=True), 1):
                if value < LIGHT_AGREES * max(light) and pictures_of.pop(c, None):
                    log.info(
                        "calibration: camera %s, burst %d refused: picture level %.1f, and %.1f in "
                        "the other burst of the pose",
                        *(c, n, value, max(light)),
                    )
            ratios = [p[c].ratio if c in p else 0.0 for p in found]
            for n, (pictures_of, ratio) in enumerate(zip(found, ratios, strict=True), 1):
                if ratio < RATIO_AGREES * max(ratios) and pictures_of.pop(c, None):
                    log.info(
                        "calibration: camera %s, burst %d refused: ratio %.2f, and %.2f in the "
                        "other burst of the pose",
                        *(c, n, ratio, max(ratios)),
                    )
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
            burst = next(b for b, p in zip(bursts, found, strict=True) if c not in p)
            cameras[c] = CameraPose(False, 0, _examine(burst, c).why or NO_BURST)
        names = " and ".join(c.upper() for c in CAMERAS if any(c not in p for p in found))
        text = f"NOT USED: no burst with a picture of the two cameras (camera {names})."
        return PoseResult(False, text, cameras, complete=False)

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
            text = f"board found, {det.count} corners"
            if move is None:
                text += " (movement not known)"
            else:
                text += f", moved {move:.1f} px between the two bursts"
            cameras[c] = CameraPose(True, det.count, text, view, move is not None)
        good = {c: chosen[c] for c, pose in cameras.items() if pose.ok}
        if not good:
            return PoseResult(False, "NOT USED: no camera found the board.", cameras)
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
    "BurstLight",
    "BurstPicture",
    "CameraPose",
    "FlashCapture",
    "PoseResult",
    "board_view",
    "burst_light",
    "burst_min",
    "burst_picture",
    "movement_px",
    "watch_flashes",
]
