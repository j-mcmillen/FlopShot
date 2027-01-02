"""The target for the next picture of the calibration board, and if the board is in it and still
(issue #558, step 3; software/docs/calibration.md section 5.5). Pure functions and a small state, no
thread, no camera and no window: ``flopshot.core.board_capture`` uses them.

**The target** (``BoardTarget``) comes from what ``guidance`` does not have yet (``targets``), in
this sequence: the empty cells of the picture of a camera (the corner cells first), the tilts, the
distances (only an advice of the guidance), and then more pairs at other positions. There is no
second rule of "enough": a picture in the target gives a value that ``guidance`` counts, and only
``guidance`` ends the pictures.

**What decides "in the target"** (``changes``) is only what the live values can tell:

- The cells: the found corners are correct to approximately 1 px, and the guidance counts the same
  corners. The outline is not used for this (up to 124 px wrong with a board partly outside).
- The tilt: a class (which edge is farther away) with a lower limit and no upper limit. The guidance
  calculates its tilt with the same nominal lens from the picture of the burst, thus the two values
  agree to approximately 2 degrees (``TILT_MARGIN_DEG``), although each of them can be 17 degrees
  from the true tilt.
- The distance: a band of 9 % or more to each side (the error of the live value is 7 % at most).
- The place of the centre for the targets without cells: only a wide area, to help the user to show
  the board to the two cameras.

**The place of a target** (``_free``). The guidance does not keep a picture of a pose that it has
already (``same_pose``), and a tilt moves the corners only a little. Thus the targets without cells
have different places (``PLACES``): each number of tilted pictures has its own one, and a place is
not used if a board there, with the distance and the tilt of the target, is less than ``PLACE_PX``
from a kept picture. The test is that of the guidance, with this larger limit. It uses the nominal
lens and only the camera of the target: if the board moved in one camera, the pose is new.

**The mat** (issue #679). With the height of the cameras above the mat (``targets``), no target
asks for a cell that a board on the mat cannot get (``CameraState.required``), and no box is below
the mat (``_box``). For a low cell the board stands on the mat, and a nearer board has its corners
lower in the picture. Thus ``changes`` tells "nearer" and not "down" when the lowest corners of a
board on the mat at that distance are above the cell. A target with low cells permits distances from
``LOW_BAND_M``, also without a known height: the app does not tell the user to move away from them.

**The other camera.** A pose needs the two cameras. The boxes are at places that the other camera
sees too, with the expected distance between the cameras (issue #658) and the nominal place where
their axes cross (``CROSSING_M``). The boxes and the tilts to the side use that camera B sees the
scene from the right of camera A, with pictures that are upright (the core gives them in this way,
also with the rotation 180).

**Left and right** are those of the picture. A person who holds the board in front of the unit and
looks at the unit has them the other way round.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal

import numpy as np

from flopshot.calibration.board import BoardSpec
from flopshot.calibration.board_live import BoardSight
from flopshot.calibration.detect import Detection, from_points
from flopshot.calibration.guidance import (
    DEFAULT_GUIDANCE,
    NOMINAL_FOCAL_PX,
    NOMINAL_SIZE,
    CameraState,
    Guidance,
    check_picture,
    same_pose,
)
from flopshot.calibration.reach import (
    BOARD_MARGIN_M,
    MIN_DISTANCE_M,
    board_margin_m,
    corner_cells,
    reach_distance_m,
)
from flopshot.calibration.result import CAMERAS
from flopshot.calibration.solve import DEFAULT_BASELINE_M, DEFAULT_SETTINGS, Picture, empty_regions

TargetKind = Literal["coverage", "tilt", "distance", "more"]
#: The edge of the board, in the picture, that is farther away from the unit than the others.
TargetTilt = Literal["any", "top_away", "bottom_away", "left_away", "right_away"]
Size = tuple[int, int]

#: The nominal place where the axes of the cameras cross, in front of the unit.
CROSSING_M = 0.60
#: The size of a picture before the first one.
DEFAULT_SIZE: Size = NOMINAL_SIZE

#: The distance of a box for the coverage: the views of the two cameras are almost the same there.
COVER_M = 0.55
COVER_BAND_M = (0.40, 0.80)
#: The band for cells in the lower part of the picture: from the smallest permitted distance.
LOW_BAND_M = (0.30, 0.80)
LOW_PART = 0.55
#: The box can be this much away from its place in each direction, and its cells are still covered.
COVER_TOLERANCE_PX = 60.0
#: The distance of the box from the edge of the picture.
INSET_PX = 10.0
#: The corner area covers a cell if it has this much of it: more than the distance of two corners.
CELL_PART_PX = 60.0
#: A found corner counts for a cell if it is this much inside it: the movement of a still board.
CELL_MARGIN_PX = 12.0

#: The tilt that the user gets told, and the margin of the live value above the limit of the
#: guidance (20 degrees).
TILT_DEG = 28.0
TILT_MARGIN_DEG = 2.0
TILT_M = 0.55
TILT_BAND_M = (0.40, 0.80)
#: For a target without cells, the centre of the board can be this far from that of the box.
CENTRE_TOLERANCE_PX = (240.0, 160.0)

#: The places of a target without cells, from its usual one, in units of ``PLACE_STEP_PX``.
PLACES: tuple[tuple[int, int], ...] = (
    (0, 0),
    (-1, 0),
    (1, 0),
    (0, -1),
    (0, 1),
    (-1, -1),
    (1, 1),
    (1, -1),
    (-1, 1),
)
PLACE_STEP_PX = (120.0, 80.0)
#: A target without cells is this far from each kept picture (px, median of the corners): more than
#: two times the limit of the guidance for the same pose, because the user is not exact.
PLACE_PX = 60.0

#: The near and the far band for the distances. The guidance asks for 0.25 m between the smallest
#: and the largest one; the far band starts ``RANGE_M`` after the nearest picture.
NEAR_M, NEAR_BAND_M = 0.47, (0.42, 0.52)
FAR_MAX_M = 0.95
RANGE_M = 0.27
#: The band of a target of the kind "more".
MORE_PART = 0.15
#: The poses of "more": the tilt ("side": to the other camera), the distance, and the place of the
#: box from the middle, in units of ``MORE_STEP_PX``.
MORE_PLAN: tuple[tuple[str, float, int, int], ...] = (
    ("top_away", 0.50, -1, 0),
    ("side", 0.60, 1, 0),
    ("bottom_away", 0.70, 0, -1),
    ("any", 0.48, 0, 1),
    ("top_away", 0.80, 1, 1),
    ("side", 0.48, -1, 1),
    ("bottom_away", 0.55, 1, -1),
    ("any", 0.75, -1, -1),
)
MORE_STEP_PX = (150.0, 90.0)

#: The board is still if its corners stay inside this distance (px, median) of the first result of
#: the sequence. The board can still move slowly: three results are 0.4 s apart, thus with less
#: than approximately 30 px/s (12 mm/s at 0.55 m) it counts as still, also if it never stops. It
#: then moves 0.04 px in the 1.39 ms of a burst. Half of ``GuidanceSettings.duplicate_px``.
STILL_PX = 12.0
#: This number of results in sequence, in this time or more.
STILL_RESULTS = 3
STILL_NS = 350_000_000
#: A longer time between two results ends the sequence, and an older result does not count.
RESULT_AGE_NS = 1_000_000_000

_TILT_TEXT = {
    "top_away": "its top edge farther away",
    "bottom_away": "its bottom edge farther away",
    "left_away": "its edge at the left of the picture farther away",
    "right_away": "its edge at the right of the picture farther away",
}
#: The axis of ``RoughPose`` (0: up or down, 1: to the side) and the sign of each tilt.
_TILT_AXIS = {
    "top_away": (0, 1),
    "bottom_away": (0, -1),
    "left_away": (1, 1),
    "right_away": (1, -1),
}
#: What the user must change: the codes of ``BoardSight.change`` with their texts.
CHANGE_TEXT = {
    "show": "show the board to this camera",
    "whole": "show more of the board: a hand or a reflection possibly hides a part",
    "up": "up",
    "down": "down",
    "left": "to the left of the picture",
    "right": "to the right of the picture",
    "nearer": "nearer to the unit",
    "farther": "farther away from the unit",
    **{f"tilt_{k}": f"tilt it more, {v}" for k, v in _TILT_TEXT.items()},
}
_MOVES = ("up", "down", "left", "right", "nearer", "farther")


@dataclass(frozen=True, slots=True)
class BoardTarget:
    """Where the board must be for the next picture (module text). The positions are in pixels of
    the complete picture of ``camera``, as in ``BoardSight``."""

    #: A new number for each new target of the app.
    number: int
    #: The camera of the target. The other camera must only see the board (8 common corners).
    camera: str
    other: str
    kind: TargetKind
    width_px: int
    height_px: int
    #: The place of the board to draw (left, top, right, bottom): the pattern without a tilt, at
    #: ``distance_m``.
    box_px: tuple[float, float, float, float]
    #: The cells (row, column) of ``CameraState.cells`` that must each show a corner of the board.
    #: Empty: the centre of the board must be near that of the box (``tolerance_px``).
    cells: tuple[tuple[int, int], ...]
    #: How far the board can be from the box in x and in y. With ``cells``: approximately, the
    #: cells decide.
    tolerance_px: tuple[float, float]
    #: The distance to draw, and the smallest and the largest one that are in the target.
    distance_m: float
    distance_band_m: tuple[float, float]
    #: The tilt that the user gets told, and the smallest one that is in the target. 0 with "any".
    tilt: TargetTilt
    tilt_deg: float
    tilt_min_deg: float
    text: str
    #: The height of the cameras above the mat (m), or None: not known.
    camera_height_m: float | None = None
    #: The lowest corners of the board on the mat are this far above it (m).
    corner_above_mat_m: float = BOARD_MARGIN_M

    @property
    def key(self) -> tuple[object, ...]:
        """The same for a target that asks the user for the same thing. A tilt or a distance can
        have another place each time."""
        place: tuple[object, ...] = ()
        if self.kind in ("coverage", "more"):
            place = self.box_px, self.cells, self.width_px, self.height_px
        return self.camera, self.kind, self.tilt, self.distance_band_m, *place

    @property
    def centre_px(self) -> tuple[float, float]:
        x0, y0, x1, y1 = self.box_px
        return (x0 + x1) / 2, (y0 + y1) / 2


def _mat_row(size: Size, camera_height_m: float | None, above_m: float, distance_m: float) -> float:
    """The row of a point this far above the mat (nominal lens, level cameras)."""
    if camera_height_m is None:
        return math.inf
    return (size[1] - 1) / 2 + NOMINAL_FOCAL_PX * (camera_height_m - above_m) / distance_m


def _box(
    board: BoardSpec,
    size: Size,
    centre: tuple[float, float],
    distance_m: float,
    camera_height_m: float | None = None,
) -> tuple[float, float, float, float]:
    """The pattern at this distance, moved into the picture and above the mat."""
    mat = _mat_row(size, camera_height_m, board.margin_m, distance_m)
    half_m = board.size_m[1] / 2
    centre = centre[0], min(centre[1], mat - NOMINAL_FOCAL_PX * half_m / distance_m)
    out = []
    for at, length_m, picture in zip(centre, board.size_m, size, strict=True):
        half = min(NOMINAL_FOCAL_PX * length_m / distance_m, picture - 2 * INSET_PX) / 2
        at = min(max(at, INSET_PX - 0.5 + half), picture - 0.5 - INSET_PX - half)
        out.append((round(at - half, 1), round(at + half, 1)))
    (x0, x1), (y0, y1) = out
    return x0, y0, x1, y1


def _middle(camera: str, size: Size, distance_m: float, spacing_m: float) -> tuple[float, float]:
    """The place in the picture of a board in the middle between the cameras."""
    turn = math.atan(spacing_m / 2 / CROSSING_M)
    x = NOMINAL_FOCAL_PX * math.tan(math.atan(spacing_m / 2 / distance_m) - turn)
    return (size[0] - 1) / 2 + (x if camera == "a" else -x), (size[1] - 1) / 2


def _side(camera: str) -> TargetTilt:
    """The tilt to the side that turns the board to the other camera. The opposite one is 24
    degrees larger in the other camera, which then possibly does not find the board."""
    return "right_away" if camera == "a" else "left_away"


def _other(camera: str) -> str:
    return "b" if camera == "a" else "a"


def _cells_in(
    box: tuple[float, float, float, float], board: BoardSpec, size: Size, grid: tuple[int, int]
) -> set[tuple[int, int]]:
    """The cells that a board in the box covers, also ``COVER_TOLERANCE_PX`` from its place."""
    spans = []
    for k in (0, 1):
        square = (box[k + 2] - box[k]) / (board.cols, board.rows)[k]
        low, high = box[k] + square, box[k + 2] - square  # the inner corners
        if box[k] > INSET_PX:  # a board at the edge of the picture does not go farther out
            low += COVER_TOLERANCE_PX
        if box[k + 2] < size[k] - 1 - INSET_PX:
            high -= COVER_TOLERANCE_PX
        step = size[k] / grid[k]
        part = [min(high, (n + 1) * step) - max(low, n * step) for n in range(grid[k])]
        spans.append([n for n, p in enumerate(part) if p >= CELL_PART_PX])
    return {(row, col) for row in spans[1] for col in spans[0]}


def _coverage(
    camera: str,
    state: CameraState,
    board: BoardSpec,
    size: Size,
    camera_height_m: float | None = None,
) -> list[tuple[tuple[float, float, float, float], tuple[tuple[int, int], ...], float]]:
    """A box for each empty cell, with the empty cells that it covers and its distance. The best one
    is first. The distance is ``COVER_M``, or less if a board on the mat gets the cell only there
    (``reach.reach_distance_m``)."""
    counts = np.array(state.cells)
    rows, cols = counts.shape
    needed = np.array(state.required) if state.required else np.ones(counts.shape, dtype=bool)
    edge = set(corner_cells(needed))
    empty = {(int(r), int(c)) for r, c in np.argwhere((counts == 0) & needed)}
    found = {}
    for row, col in sorted(empty):
        centre = (col + 0.5) * size[0] / cols - 0.5, (row + 0.5) * size[1] / rows - 0.5
        reach_m = reach_distance_m(
            row * size[1] / rows, size, camera_height_m, board_margin_m(board)
        )
        distance_m = min(COVER_M, max(MIN_DISTANCE_M, reach_m))
        box = _box(board, size, centre, distance_m, camera_height_m)
        cells = (_cells_in(box, board, size, (cols, rows)) & empty) | {(row, col)}
        found.setdefault(tuple(sorted(cells)), (box, distance_m))
    order = sorted(found, key=lambda cells: (-len(edge & set(cells)), -len(cells), cells))
    return [(found[cells][0], cells, found[cells][1]) for cells in order]


def _region(box: tuple[float, float, float, float], size: Size) -> str:
    """The name of the part of the picture with the centre of the box (that of the guidance)."""
    marks = np.ones((3, 3), dtype=int)
    x, y = (box[0] + box[2] + 1) / 2, (box[1] + box[3] + 1) / 2
    col = 0 if x < 0.42 * size[0] else 2 if x > 0.58 * size[0] else 1
    row = 0 if y < 0.42 * size[1] else 2 if y > 0.58 * size[1] else 1
    marks[row, col] = 0
    return empty_regions(marks)[0]


def _expected(
    camera: str,
    size: Size,
    board: BoardSpec,
    centre: tuple[float, float],
    distance_m: float,
    tilt: TargetTilt,
) -> Detection:
    """The corners of a board in the target, with the nominal lens."""
    points = board.corner_points_m() - (board.size_m[0] / 2, board.size_m[1] / 2, 0.0)
    if tilt != "any":
        axis, sign = _TILT_AXIS[tilt]
        angle = math.radians(TILT_DEG) * sign
        along = points[:, 1 - axis].copy()
        points[:, 1 - axis] = along * math.cos(angle)
        points[:, 2] = -along * math.sin(angle)
    middle = (np.array(size) - 1) / 2
    ray = (np.array(centre) - middle) / NOMINAL_FOCAL_PX
    z = distance_m + points[:, 2]
    px = middle + NOMINAL_FOCAL_PX * (points[:, :2] + ray * distance_m) / z[:, None]
    inside = ((px >= -0.5) & (px <= np.array(size) - 0.5)).all(axis=1)
    return from_points("target", camera, size, np.flatnonzero(inside), px[inside], board)


def _free(now: Detection, pictures: Sequence[Picture], limit_px: float) -> bool:
    """If no kept picture shows this pose (module text)."""
    c = now.camera
    assert c is not None
    kept = (p.detections[c] for p in pictures if c in p.detections)
    return not any(same_pose({c: now}, {c: d}, limit_px) for d in kept if d.accepted)


def targets(
    guide: Guidance,
    board: BoardSpec,
    sizes: Mapping[str, Size] | None = None,
    pictures: Sequence[Picture] = (),
    spacing_m: float = DEFAULT_BASELINE_M,
    camera_height_m: float | None = None,
) -> list[BoardTarget]:
    """The targets that help the guidance now, the best one first (module text). Empty when the
    guidance is content. The numbers are all 0: ``next_target`` gives them. ``pictures``: the kept
    ones, those of ``guide``. A target at the place of one of them is not in the list.
    ``spacing_m``: the expected distance between the cameras. ``camera_height_m``: their height
    above the mat, the same value as for ``guide``."""
    if guide.enough:
        return []
    s = DEFAULT_SETTINGS
    limit = s.tilt_deg + TILT_MARGIN_DEG
    size_of = {c: (sizes or {}).get(c, DEFAULT_SIZE) for c in CAMERAS}
    out: list[BoardTarget] = []
    not_free: list[BoardTarget] = []

    def add(
        camera: str,
        kind: TargetKind,
        text: str,
        distance_m: float,
        band: tuple[float, float],
        tilt: TargetTilt = "any",
        *,
        offset: tuple[float, float] = (0.0, 0.0),
        first: int = 0,
        box: tuple[float, float, float, float] | None = None,
        cells: tuple[tuple[int, int], ...] = (),
    ) -> None:
        """``offset``: the usual place, from the middle. ``first``: the first one of ``PLACES``."""
        size = size_of[camera]

        def free(at: tuple[float, float, float, float], limit_px: float) -> bool:
            centre = (at[0] + at[2]) / 2, (at[1] + at[3]) / 2
            now = _expected(camera, size, board, centre, distance_m, tilt)
            return _free(now, pictures, limit_px)

        if box is not None:
            is_free = free(box, DEFAULT_GUIDANCE.duplicate_px)
        else:
            x, y = _middle(camera, size, distance_m, spacing_m)
            boxes = []
            for n in range(len(PLACES)):
                dx, dy = PLACES[(first + n) % len(PLACES)]
                at = x + offset[0] + dx * PLACE_STEP_PX[0], y + offset[1] + dy * PLACE_STEP_PX[1]
                boxes.append(_box(board, size, at, distance_m, camera_height_m))
            found = next((b for b in boxes if free(b, PLACE_PX)), None)
            box, is_free = found or boxes[0], found is not None
        tilted = tilt != "any"
        if tilted:
            text += f", and tilt it by approximately {TILT_DEG:.0f} degrees with {_TILT_TEXT[tilt]}"
        (out if is_free else not_free).append(
            BoardTarget(
                number=0,
                camera=camera,
                other=_other(camera),
                kind=kind,
                width_px=size[0],
                height_px=size[1],
                box_px=box,
                cells=cells,
                tolerance_px=(COVER_TOLERANCE_PX,) * 2 if cells else CENTRE_TOLERANCE_PX,
                distance_m=distance_m,
                distance_band_m=band,
                tilt=tilt,
                tilt_deg=TILT_DEG if tilted else 0.0,
                tilt_min_deg=limit if tilted else 0.0,
                text=f"Camera {camera.upper()}: {text}.",
                camera_height_m=camera_height_m,
                corner_above_mat_m=board_margin_m(board),
            )
        )

    states = guide.cameras
    # The camera with more to do is first: a pose for it frequently helps the other one too.
    order = sorted(CAMERAS, key=lambda c: (states[c].coverage_fraction, c))
    for c in order:
        if not states[c].coverage_done:
            size = size_of[c]
            rows = len(states[c].cells)
            for box, cells, distance_m in _coverage(c, states[c], board, size, camera_height_m):
                text = f"show the board in the {_region(box, size)} of the picture"
                low = max(r for r, _ in cells) + 0.5 > LOW_PART * rows
                mat = _mat_row(size, camera_height_m, board.margin_m, distance_m)
                if low and box[3] > mat - 1.0:
                    text += f", on the mat, {distance_m:.2f} m from the unit or nearer"
                band = LOW_BAND_M if low else COVER_BAND_M
                add(c, "coverage", text, distance_m, band, box=box, cells=cells)
    for c in order:
        state = states[c]
        tilts: list[TargetTilt] = []
        if not state.tilt_x_done:
            # Also when only the number of the tilted pictures is missing: the other direction.
            tilts = ["top_away", "bottom_away"]
            if state.tilted % 2:
                tilts.reverse()
        if not state.tilt_y_done:
            tilts.append(_side(c))
        for k, tilt in enumerate(tilts, state.tilted):
            add(c, "tilt", "show the board near the middle", TILT_M, TILT_BAND_M, tilt, first=k)
    for c in order:
        done, drange = states[c].distances_done, states[c].distance_range_m
        if done or drange is None:
            continue
        if drange[0] > NEAR_BAND_M[1]:
            text = f"show the board nearer, approximately {NEAR_M:.2f} m from the unit"
            add(c, "distance", text, NEAR_M, NEAR_BAND_M)
        else:
            low = max(0.70, drange[0] + RANGE_M)
            far = (low + FAR_MAX_M) / 2
            text = f"show the board farther away, approximately {far:.2f} m from the unit"
            add(c, "distance", text, far, (low, FAR_MAX_M))
    for k in range(len(MORE_PLAN)):
        n = guide.pairs + k
        tilt_name, distance, dx, dy = MORE_PLAN[n % len(MORE_PLAN)]
        c = CAMERAS[(n + n // len(MORE_PLAN)) % 2]
        add(
            c,
            "more",
            f"show the board at approximately {distance:.2f} m from the unit",
            distance,
            (distance * (1 - MORE_PART), distance * (1 + MORE_PART)),
            _side(c) if tilt_name == "side" else tilt_name,  # type: ignore[arg-type]
            offset=(dx * MORE_STEP_PX[0], dy * MORE_STEP_PX[1]),
        )
    return out or not_free


def next_target(
    found: Sequence[BoardTarget], number: int, last: Sequence[tuple[object, ...]] = ()
) -> BoardTarget | None:
    """The first one of ``targets``. ``last``: the keys that go to the end, the oldest first (a
    pose for them did not help). ``number``: that of the new target."""
    if not found:
        return None
    place = {key: k for k, key in enumerate(last, 1)}
    best = min(found, key=lambda t: place.get(t.key, 0))  # the first one of equals
    return replace(best, number=number)


def changes(target: BoardTarget, sight: BoardSight, grid: tuple[int, int]) -> tuple[str, ...]:
    """What the user must change (the codes of ``CHANGE_TEXT``). Empty: the board is in the target.
    ``sight``: that of the camera of the target. ``grid``: the columns and the rows."""
    if not sight.found or sight.outline_px is None:
        return ("show",)
    codes: list[str] = []
    if target.cells:
        low, high = sight.corners_px.min(axis=0), sight.corners_px.max(axis=0)
        step = np.array([sight.width_px / grid[0], sight.height_px / grid[1]])
        for row, col in target.cells:
            start = np.array([col, row]) * step - 0.5
            end = start + step
            # No margin at the edge of the picture: there is no other cell.
            first = np.where(np.array([col, row]) == 0, start, start + CELL_MARGIN_PX)
            is_last = np.array([col, row]) == np.array(grid) - 1
            last = np.where(is_last, end, end - CELL_MARGIN_PX)
            inside = (sight.corners_px >= first) & (sight.corners_px <= last)
            if inside.all(axis=1).any():
                continue
            # A board on the mat at this distance has its lowest corners above the cell.
            mat = _mat_row(
                (sight.width_px, sight.height_px),
                target.camera_height_m,
                target.corner_above_mat_m,
                sight.distance_m or target.distance_m,
            )
            lower = "nearer" if mat < first[1] else "down"
            missing = [
                code
                for k, (less, more) in enumerate((("left", "right"), ("up", lower)))
                for code, away in ((less, low[k] > last[k]), (more, high[k] < first[k]))
                if away
            ]
            codes += missing or ["whole"]
        for pair in (("left", "right"), ("up", "down")):
            if set(pair) <= set(codes):  # the board is too small in the picture
                codes = [c for c in codes if c not in pair] + ["nearer"]
        if set(codes) - {"whole"}:
            codes = [c for c in codes if c != "whole"]
    else:
        away = sight.outline_px.mean(axis=0) - np.array(target.centre_px)
        for k, (less, more) in enumerate((("left", "right"), ("up", "down"))):
            if abs(away[k]) > target.tolerance_px[k]:
                codes.append(less if away[k] > 0 else more)
    assert sight.distance_m is not None
    if sight.distance_m < target.distance_band_m[0]:
        codes = [c for c in codes if c != "nearer"] + ["farther"]
    elif sight.distance_m > target.distance_band_m[1]:
        codes.append("nearer")
    if target.tilt != "any":
        axis, sign = _TILT_AXIS[target.tilt]
        value = (sight.tilt_x_deg, sight.tilt_y_deg)[axis]
        if value is None or value * sign < target.tilt_min_deg:
            codes.append(f"tilt_{target.tilt}")
    return tuple(dict.fromkeys(codes))


def change_text(codes: Sequence[str]) -> str:
    """The codes as one instruction (empty without a code)."""
    moves = [CHANGE_TEXT[c] for c in _MOVES if c in codes]
    parts = [f"move the board {' and '.join(moves)}"] if moves else []
    parts += [CHANGE_TEXT[c] for c in codes if c not in _MOVES]
    text = ", and ".join(parts)
    return f"{text[0].upper()}{text[1:]}." if text else ""


@dataclass(slots=True)
class _Run:
    """The results in sequence of one camera with a board that is still."""

    first: BoardSight
    last_ns: int
    count: int = 1


class StillBoard:
    """If the board is still in the pictures of each camera."""

    def __init__(self) -> None:
        self._runs: dict[str, _Run] = {}

    def clear(self, camera: str | None = None) -> None:
        for c in list(self._runs) if camera is None else [camera]:
            self._runs.pop(c, None)

    def add(self, camera: str, sight: BoardSight) -> None:
        """The next result of a camera."""
        run = self._runs.get(camera)
        if not sight.found or sight.t_ns is None:
            self.clear(camera)
        elif (
            run is None
            or not 0 < sight.t_ns - run.last_ns <= RESULT_AGE_NS
            or not _near(run.first, sight)
        ):
            self._runs[camera] = _Run(sight, sight.t_ns)
        else:
            run.last_ns, run.count = sight.t_ns, run.count + 1

    def still_ns(self, camera: str) -> int:
        """The time that the board is still (0: it is not, or not known yet)."""
        run = self._runs.get(camera)
        if run is None or run.first.t_ns is None or run.count < STILL_RESULTS:
            return 0
        span = run.last_ns - run.first.t_ns
        return span if span >= STILL_NS else 0


def _near(a: BoardSight, b: BoardSight) -> bool:
    _, i, k = np.intersect1d(a.ids, b.ids, return_indices=True)
    if len(i) < 4:
        return False
    away = np.linalg.norm(a.corners_px[i] - b.corners_px[k], axis=1)
    return float(np.median(away)) <= STILL_PX


def common_corners(sights: Mapping[str, BoardSight]) -> int:
    """The corners that the two cameras see. The guidance needs ``min_pair_corners`` for a pair."""
    return int(np.intersect1d(sights["a"].ids, sights["b"].ids).size)


def live_picture(sights: Mapping[str, BoardSight], board: BoardSpec) -> Picture:
    """The found boards as a picture for the rules of the guidance."""
    dets = {
        c: from_points("live", c, (s.width_px, s.height_px), s.ids, s.corners_px, board)
        for c, s in sights.items()
        if s.found
    }
    return Picture("live", dets)


def is_new(live: Picture, pictures: Sequence[Picture], board: BoardSpec) -> bool:
    """If ``check_picture`` keeps a picture of this pose: it adds a pair to the guidance."""
    return check_picture(live, pictures, board).useful


def moved(before: Mapping[str, Detection], now: Picture, limit_px: float) -> bool:
    """If the board left the place ``before``."""
    return not same_pose(before, now.detections, limit_px)


__all__ = [
    "CHANGE_TEXT",
    "RESULT_AGE_NS",
    "STILL_PX",
    "STILL_RESULTS",
    "BoardTarget",
    "StillBoard",
    "change_text",
    "changes",
    "common_corners",
    "is_new",
    "live_picture",
    "moved",
    "next_target",
    "targets",
]
