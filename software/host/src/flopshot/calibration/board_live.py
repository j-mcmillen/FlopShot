"""The live view of the calibration board (issue #558; software/docs/calibration.md section 5.5):
the place of the board in one picture with the light of a watch flash. No thread, no camera and no
window: the core (``flopshot.core.board_capture``) gives the pictures and sends the results.

``board_sight`` examines a small picture (``VIEW_WIDTH`` wide, made brighter as in the focus step).

- One watch flash gives a dark picture: with the unit, 6 grey levels above the dark frames. The
  detector does not find the board in such a picture (OpenCV needs a contrast of some grey levels),
  but it finds it after the gain. Thus the gain comes before the detection.
- A bright place (a near hand, a shiny part, a reflection on the board) makes the gain of the
  display small, and the board stays dark. If the board is not found, there is one more try with
  the gain of the darker parts (``DARK_PERCENTILE``). The display keeps its own gain.
- The small picture needs a quarter of the time or less, and its corners are correct to
  approximately 1 px of the complete picture. The distance and the tilt are approximate
  (``rough_pose``: the nominal lens). They are for the display, not for the calculation.
- The markers of a far board (from approximately 0.8 m) are too small in the small picture. If it
  shows a marker but not the place of the board, the complete picture is examined too.
- With ``far_corners`` (the mode "still" of the pictures), the complete picture is also examined if
  the small one shows less than ``FAR_PART`` of the corners of a board that is farther away than
  ``FAR_M``. This takes two to three times as long, thus the mode "time" does not do it.

It does not tell if the calibration can use a picture of this pose: the light of the burst is 4.5 to
5.1 times that of a watch flash, and the small picture does not tell the sharpness. The result of
the pose (``CameraPose``) tells it.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field

import cv2
import numpy as np

from flopshot.calibration.board import BoardSpec
from flopshot.calibration.detect import (
    DEFAULT_DETECT,
    REASONS,
    Detection,
    DetectSettings,
    detect_board,
)
from flopshot.calibration.flash_pictures import FLASH_REASONS, NO_LIGHT, VIEW_WIDTH
from flopshot.calibration.guidance import NOMINAL_FOCAL_PX, rough_pose
from flopshot.calibration.lens_focus import VIEW_GAIN_MAX, VIEW_LEVEL, display_gain

#: The code (``BoardSight.reason``) of a camera that gave no lit picture for some time.
NO_PICTURE = "no_picture"
#: With one of these codes of the detection, the corners do not tell the place of the board.
_NO_PLACE = frozenset({"no_board", "no_corners", "few_corners", "one_line"})
#: The gain of the second try gives this percentile of the picture the level of the display. Thus a
#: bright place can have some percent of the picture, up to approximately 15 %.
DARK_PERCENTILE = 80.0
#: ``far_corners``: the complete picture is examined too if the small one shows less than this part
#: of the corners that are in the picture. The target of the next picture needs them (issue #558).
FAR_M = 0.65
FAR_PART = 0.7
#: No second try if its gain is less than this many times the gain of the first one.
DARK_GAIN_MIN = 1.3


@dataclass(frozen=True, slots=True, eq=False)
class BoardSight:
    """The board in one lit picture of one camera (module text). The positions are in pixels of the
    complete picture (``width_px``, ``height_px``; (0, 0) is the centre of its top left pixel)."""

    #: The time of the picture (the app clock). For ``NO_PICTURE``: of the last one, or None.
    t_ns: int | None
    #: The place of the board is known: ``outline_px``, ``distance_m`` and the tilts are there.
    found: bool
    #: None, or a code: those of ``calibration.detect.REASONS`` without ``blurred``, or
    #: ``NO_PICTURE``. ``saturated`` is also possible with ``found``.
    reason: str | None = None
    #: The reason in words (empty without a reason).
    text: str = ""
    width_px: int = 0
    height_px: int = 0
    #: The identifiers of the found inner corners, shape (N,), and their positions, shape (N, 2).
    #: Without ``found``, there can be some corners.
    ids: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.int64))
    corners_px: np.ndarray = field(default_factory=lambda: np.zeros((0, 2)))
    #: The four corners of the pattern of the board, shape (4, 2), in this order: the top left, top
    #: right, bottom right and bottom left corner of the printed board. A corner can be outside the
    #: picture. The lens distortion is not in it.
    outline_px: np.ndarray | None = None
    #: The approximate distance (m) and tilts (degrees) of ``guidance.RoughPose``.
    distance_m: float | None = None
    tilt_deg: float | None = None
    tilt_x_deg: float | None = None
    tilt_y_deg: float | None = None
    #: The picture for the display (BGR, ``VIEW_WIDTH`` wide, brighter, without marks), or None.
    view: np.ndarray | None = None
    #: The mode "still" of the pictures (``calibration/board_target.py``); None and empty in the
    #: mode "time". ``in_target``: only for the camera of the target, None for the other one.
    #: ``still``: the board moved less than ``STILL_PX`` in the last results. ``change``: what the
    #: user must change for this camera (codes of ``CHANGE_TEXT``), with ``change_text`` as one
    #: instruction.
    in_target: bool | None = None
    still: bool | None = None
    change: tuple[str, ...] = ()
    change_text: str = ""


def _dark_gain(image: np.ndarray) -> float:
    """The gain of the second try (``DARK_PERCENTILE``)."""
    level = float(np.percentile(image[::4, ::4], DARK_PERCENTILE))
    return min(VIEW_GAIN_MAX, max(1.0, VIEW_LEVEL / max(level, 1.0)))


def board_sight(
    image: np.ndarray, board: BoardSpec, t_ns: int, *, far_corners: bool = False
) -> BoardSight:
    """The board in a grey picture with the light of a watch flash (module text)."""
    height, width = image.shape
    scale = VIEW_WIDTH / width
    size = (VIEW_WIDTH, round(height * scale))

    def look(gain: float) -> tuple[np.ndarray, np.ndarray, DetectSettings, Detection]:
        bright = cv2.convertScaleAbs(image, alpha=gain)
        small = cv2.resize(bright, size, interpolation=cv2.INTER_AREA)
        # The sharpness of the small picture is not that of the picture. And a gain makes small
        # bright parts white, thus the light is too much only in a picture that is bright itself.
        settings = dataclasses.replace(
            DEFAULT_DETECT,
            min_sharpness=0.0,
            max_saturated=1.0 if gain > 1.0 else DEFAULT_DETECT.max_saturated,
        )
        return bright, small, settings, detect_board(small, board, settings=settings)

    gain = display_gain(image)
    bright, view, settings, det = look(gain)
    if det.reason in _NO_PLACE and (dark_gain := _dark_gain(image)) >= DARK_GAIN_MIN * gain:
        again = look(dark_gain)
        if again[3].reason not in _NO_PLACE or again[3].markers > det.markers:
            bright, _, settings, det = again
    if det.reason in _NO_PLACE and det.markers:  # a far board (module text)
        det, scale = detect_board(bright, board, settings=settings), 1.0
    elif far_corners and _far_with_few_corners(det, board, scale):
        full = detect_board(bright, board, settings=settings)
        if full.count > det.count and full.reason not in _NO_PLACE:
            det, scale = full, 1.0
    corners = (det.corners_px + 0.5) / scale - 0.5
    pose = outline = None
    if det.reason not in _NO_PLACE:
        pose = rough_pose(det, board, NOMINAL_FOCAL_PX * scale)
        outline = _outline(board, det.ids, corners)
    found = pose is not None and outline is not None
    reason = det.reason if found else det.reason or "no_board"
    return BoardSight(
        t_ns=t_ns,
        found=found,
        reason=reason,
        text="" if reason is None else FLASH_REASONS.get(reason, REASONS[reason]),
        width_px=width,
        height_px=height,
        ids=det.ids,
        corners_px=corners,
        outline_px=outline if found else None,
        distance_m=pose.distance_m if pose is not None and found else None,
        tilt_deg=pose.tilt_deg if pose is not None and found else None,
        tilt_x_deg=pose.tilt_x_deg if pose is not None and found else None,
        tilt_y_deg=pose.tilt_y_deg if pose is not None and found else None,
        view=cv2.cvtColor(view, cv2.COLOR_GRAY2BGR),
    )


def _far_with_few_corners(det: Detection, board: BoardSpec, scale: float) -> bool:
    """If a far board shows less than ``FAR_PART`` of its corners in the small picture."""
    if det.reason in _NO_PLACE:
        return False
    pose = rough_pose(det, board, NOMINAL_FOCAL_PX * scale)
    if pose is None or pose.distance_m < FAR_M:
        return False
    points = board.corner_points_m()[:, :2]
    h, _ = cv2.findHomography(points[det.ids], det.corners_px)
    if h is None:
        return False
    places = cv2.perspectiveTransform(points[None], h)[0]
    inside = ((places >= 0) & (places <= (det.width_px - 1, det.height_px - 1))).all(axis=1)
    return det.count < FAR_PART * int(np.count_nonzero(inside))


def _outline(board: BoardSpec, ids: np.ndarray, corners_px: np.ndarray) -> np.ndarray | None:
    """The corners of the pattern in the picture (``BoardSight.outline_px``)."""
    h, _ = cv2.findHomography(board.corner_points_m()[ids, :2], corners_px)
    if h is None:
        return None
    w_m, h_m = board.size_m
    pattern = np.array([[[0.0, 0.0], [w_m, 0.0], [w_m, h_m], [0.0, h_m]]])
    return cv2.perspectiveTransform(pattern, h)[0]


def no_picture(t_ns: int | None) -> BoardSight:
    """A camera that gave no lit picture for some time. ``t_ns``: the time of its last one."""
    return BoardSight(t_ns, False, NO_PICTURE, NO_LIGHT)


__all__ = ["NO_PICTURE", "BoardSight", "board_sight", "no_picture"]
