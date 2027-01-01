"""Guidance during the pictures of the calibration (task V3-T1, issue #75;
software/docs/calibration.md section 4).

Pure functions, no camera and no window: the capture command (``flopshot.calibration.capture``)
and the calibration window of task V3-T2 (issue #76) both use them.

- ``guidance(pictures, board)`` tells what is missing and when the pictures are enough. The
  rules are those of the calculation (``CalibrationSettings``: number of pictures and pairs,
  coverage of the image, tilt), and the recommended number of pairs (``GuidanceSettings``).
  When these rules pass, a trial calculation with the uncertainty decides "enough": the rules
  are necessary, not sufficient (24 pairs all at 0.78 m pass them, and the calculation
  refuses the result as uncertain).
- ``check_picture(picture, previous, board)`` tells if a new picture is useful: accepted by the
  detection, not a copy of an earlier picture, what it adds.

**The mat** (issue #679). A board cannot go below the mat, thus it cannot get the lowest cells of
the image. With the height of the cameras above the mat (``GuidanceSettings.camera_height_m``,
entered by the user), the rule of the coverage counts only the cells of ``required_cells``, and its
corners are those of this part of the image. Without the height all the cells count.

The tilt and the distance of the board come from a rough pose (``rough_pose``): the nominal
focal length of the design, the principal point at the image centre and no distortion. The
values are approximate (some degrees, some percent); they are only for the guidance. The
calculation measures them again with the calibrated lens.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields, replace
from typing import Any

import cv2
import numpy as np

from flopshot.calibration.board import BoardSpec
from flopshot.calibration.detect import Detection
from flopshot.calibration.result import CAMERAS
from flopshot.calibration.solve import (
    DEFAULT_SETTINGS,
    CalibrationSettings,
    Picture,
    calibrate,
    coverage_grid,
    empty_regions,
)

try:
    from flopshot.calibration.reach import required_cells
except ImportError:  # the module is a part of the same package (issue #679)
    from flopshot.calibration._reach import required_cells

#: The nominal focal length of the design (4 mm lens, 3 micrometre pixels), for the rough pose.
NOMINAL_FOCAL_PX = 1333.3
#: The size of a picture before the first one.
NOMINAL_SIZE = (1280, 800)


@dataclass(frozen=True, slots=True)
class GuidanceSettings:
    """The options of the guidance (first values; software/docs/calibration.md section 4)."""

    #: The number of pairs that the guidance asks for. The synthetic sessions of 20 pairs gave
    #: 2 standard deviations of 0.03 % to 0.08 % of the speed and 0.02 to 0.05 degrees of the
    #: angles (limit 0.1 % and 0.1 degrees); 12 pairs gave up to 0.09 degrees.
    recommended_pairs: int = 20
    #: A picture is a copy of an earlier picture when the median distance of the common corners is
    #: less than this (px) in each camera that can tell it (``same_pose``).
    duplicate_px: float = 25.0
    nominal_focal_px: float = NOMINAL_FOCAL_PX
    #: Before "enough": a trial calculation with the uncertainty (``calibrate`` with the
    #: jackknife, about 2 s for 20 pairs). "enough" only when it does not refuse the pictures.
    trial_calculation: bool = True
    #: The height of the cameras above the mat (m), as the user entered it. None: not known.
    camera_height_m: float | None = None


DEFAULT_GUIDANCE = GuidanceSettings()


@dataclass(frozen=True, slots=True)
class RoughPose:
    distance_m: float
    tilt_deg: float
    tilt_x_deg: float
    tilt_y_deg: float


def rough_pose(
    det: Detection, board: BoardSpec, focal_px: float = NOMINAL_FOCAL_PX
) -> RoughPose | None:
    """The approximate distance and tilt of the board (module text), or None."""
    if det.count < 4:
        return None
    obj = board.corner_points_m()[det.ids]
    k = np.array(
        [
            [focal_px, 0.0, (det.width_px - 1) / 2.0],
            [0.0, focal_px, (det.height_px - 1) / 2.0],
            [0.0, 0.0, 1.0],
        ]
    )
    ok, rvec, tvec = cv2.solvePnP(obj, det.corners_px, k, None, flags=cv2.SOLVEPNP_IPPE)
    if not ok:
        return None
    r = cv2.Rodrigues(rvec)[0]
    w, h = board.size_m
    centre = r @ np.array([w / 2, h / 2, 0.0]) + tvec.reshape(3)
    n = r[:, 2] if r[2, 2] >= 0 else -r[:, 2]
    return RoughPose(
        float(np.linalg.norm(centre)),
        math.degrees(math.acos(min(1.0, abs(float(n[2]))))),
        math.degrees(math.atan2(float(n[1]), float(n[2]))),
        math.degrees(math.atan2(float(n[0]), float(n[2]))),
    )


@dataclass(frozen=True, slots=True)
class CameraState:
    """The state of the pictures of one camera. ``BoardCaptureEvent.coverage`` gives it to a window
    (issue #558)."""

    views: int
    coverage_fraction: float
    corners_covered: bool
    empty: tuple[str, ...]
    tilted: int
    max_tilt_x_deg: float
    max_tilt_y_deg: float
    distance_range_m: tuple[float, float] | None
    #: The number of the found corners in each cell of the image: rows from the top, in each row
    #: the cells from the left (``CalibrationSettings.grid``). 0: no good picture shows it.
    cells: tuple[tuple[int, ...], ...] = ()
    #: The conditions of ``guidance`` that this camera has: the number of the pictures, the coverage
    #: with the four corners of the image, the tilt up or down (with the number of the tilted
    #: pictures), and the tilt to the side. The distances are only an advice.
    views_done: bool = False
    coverage_done: bool = False
    tilt_x_done: bool = False
    tilt_y_done: bool = False
    distances_done: bool = False
    #: The cells that the coverage needs, in the form of ``cells`` (module text). Empty: all.
    required: tuple[tuple[bool, ...], ...] = ()


@dataclass(frozen=True, slots=True)
class Guidance:
    """What the pictures have and what is missing.

    ``ready``: the rules of the calculation for the number, the coverage and the tilt of the
    pictures do not refuse them. The result can still be refused (for example by its
    uncertainty or by its errors).
    ``enough``: ready, the recommended number of pairs is reached, and a trial calculation
    (``trial_result``) does not refuse the pictures: stop the pictures.
    ``missing``: the instructions for the user, the most important first (empty when enough).
    ``advice``: optional improvements (for example more distances).
    ``trial_result``: the ``CalibrationResult`` of the trial calculation, or None (not done).
    """

    ready: bool
    enough: bool
    pairs: int
    cameras: dict[str, CameraState]
    missing: tuple[str, ...]
    advice: tuple[str, ...] = ()
    trial_result: Any = None

    @property
    def only_spacing(self) -> bool:
        """The trial calculation refuses the pictures only because of the distance between the
        cameras: stop the pictures, more of them do not correct it (issue #658)."""
        return self.trial_result is not None and _only_spacing(self.trial_result)

    def text(self) -> str:
        lines = [
            f"pairs {self.pairs}; "
            + "; ".join(
                f"camera {c.upper()}: {s.views} pictures, coverage "
                f"{s.coverage_fraction * 100:.0f} %, {s.tilted} tilted"
                for c, s in sorted(self.cameras.items())
            )
        ]
        if self.enough:
            lines.append("the pictures are enough: stop and calculate")
        lines += [f"- {m}" for m in self.missing]
        lines += [f"  ({a})" for a in self.advice]
        return "\n".join(lines)


def _accepted(pictures: Sequence[Picture], cam: str) -> list[Detection]:
    return [
        p.detections[cam] for p in pictures if cam in p.detections and p.detections[cam].accepted
    ]


def _pairs(pictures: Sequence[Picture], min_common: int) -> int:
    n = 0
    for p in pictures:
        if not p.is_pair or not all(p.detections[c].accepted for c in CAMERAS):
            continue
        common = np.intersect1d(p.detections["a"].ids, p.detections["b"].ids)
        if common.size >= min_common:
            n += 1
    return n


def with_camera_height(
    settings: CalibrationSettings, camera_height_m: float | None
) -> CalibrationSettings:
    """``settings`` with the height of the cameras above the mat (m), if the calculation has this
    field already (issue #679)."""
    if "camera_height_m" not in {f.name for f in fields(settings)}:
        return settings
    change: dict[str, Any] = {"camera_height_m": camera_height_m}
    return replace(settings, **change)


def cells_needed(
    size: tuple[int, int], grid: tuple[int, int], guide: GuidanceSettings
) -> np.ndarray:
    """``required_cells`` with the nominal lens: the guidance is before the calculation."""
    return required_cells(
        size,
        grid,
        focal_px=guide.nominal_focal_px,
        principal_row=(size[1] - 1) / 2,
        camera_height_m=guide.camera_height_m,
    )


def corner_cells(needed: np.ndarray) -> set[tuple[int, int]]:
    """The corners of the part of the image that the coverage needs (row, column)."""
    rows, cols = np.flatnonzero(needed.any(axis=1)), np.flatnonzero(needed.any(axis=0))
    return {(int(r), int(c)) for r in (rows[0], rows[-1]) for c in (cols[0], cols[-1])}


def guidance(
    pictures: Sequence[Picture],
    board: BoardSpec,
    *,
    settings: CalibrationSettings = DEFAULT_SETTINGS,
    guide: GuidanceSettings = DEFAULT_GUIDANCE,
) -> Guidance:
    """What is missing and when the pictures are enough (module text)."""
    s = with_camera_height(settings, guide.camera_height_m)  # one height, also for the trial
    missing: list[str] = []
    advice: list[str] = []
    states: dict[str, CameraState] = {}
    for cam in CAMERAS:
        dets = _accepted(pictures, cam)
        c = cam.upper()
        size = (dets[0].width_px, dets[0].height_px) if dets else NOMINAL_SIZE
        needed = cells_needed(size, s.grid, guide)
        cover = coverage_grid(dets, size, s.grid)
        fraction = float(np.count_nonzero(cover[needed] > 0)) / np.count_nonzero(needed)
        corners = all(cover[cell] > 0 for cell in corner_cells(needed))
        empty = tuple(empty_regions(np.where(needed, cover, 1)))
        poses = [rough_pose(d, board, guide.nominal_focal_px) for d in dets]
        poses = [p for p in poses if p is not None]
        tilted = sum(1 for p in poses if p.tilt_deg >= s.tilt_deg)
        tx = max((abs(p.tilt_x_deg) for p in poses), default=0.0)
        ty = max((abs(p.tilt_y_deg) for p in poses), default=0.0)
        dists = [p.distance_m for p in poses]
        drange = (min(dists), max(dists)) if dists else None
        state = states[cam] = CameraState(
            len(dets),
            fraction,
            corners,
            empty,
            tilted,
            tx,
            ty,
            drange,
            cells=tuple(tuple(int(n) for n in row) for row in cover),
            required=tuple(tuple(bool(n) for n in row) for row in needed),
            views_done=len(dets) >= s.min_views,
            coverage_done=fraction >= s.min_coverage and corners,
            tilt_x_done=tilted >= s.min_tilted_views and tx >= s.min_axis_tilt_deg,
            tilt_y_done=ty >= s.min_axis_tilt_deg,
            distances_done=drange is not None and drange[1] - drange[0] >= s.min_distance_range_m,
        )
        if not state.coverage_done:
            where = ", ".join(empty[:3]) if empty else "corners"
            missing.append(f"camera {c}: show the board in the {where} of the image")
        if not state.tilt_x_done:
            missing.append(
                f"camera {c}: tilt the board up or down by {s.tilt_deg:.0f} degrees or more"
            )
        elif not state.tilt_y_done:
            missing.append(
                f"camera {c}: turn the board to the side by {s.tilt_deg:.0f} degrees or more"
            )
        if not state.views_done:
            missing.append(f"camera {c}: {_more(s.min_views - len(dets))}")
        if drange is not None and not state.distances_done:
            advice.append(
                f"camera {c}: the board is at {drange[0]:.2f} m to {drange[1]:.2f} m only: "
                "show it nearer and farther too"
            )
    pairs = _pairs(pictures, s.min_pair_corners)
    if pairs < s.min_pairs:
        missing.append(
            f"{_more(s.min_pairs - pairs)} where both cameras see the board "
            "(hold it between the cameras)"
        )
    ready = not missing
    if ready and pairs < guide.recommended_pairs:
        missing.append(
            f"{_more(guide.recommended_pairs - pairs)} where both cameras see the "
            "board, at other positions and tilts (the calculation is possible now, but less "
            "certain)"
        )
    trial = None
    if ready and not missing and guide.trial_calculation:
        # The rules above are necessary, not sufficient: for example 24 pairs all at 0.78 m
        # pass them, and the calculation refuses the result (uncertain). Thus "enough" comes
        # only from a calculation that accepts the pictures (review finding U2 of #201).
        trial = calibrate(pictures, board, settings=s, jackknife=True)
        if trial.refused:
            texts = []
            for r in trial.refusals():
                if r.text not in texts:
                    texts.append(r.text)
            # More pictures do not change the distance between the cameras.
            missing.append(
                "the calculation refuses these pictures now: "
                + "; ".join(texts)
                + (
                    ". Then calculate again: more pictures do not correct it"
                    if _only_spacing(trial)
                    else ". Add pictures at other distances (0.35 m to 0.8 m) and tilts"
                )
            )
    return Guidance(
        ready,
        not missing,
        pairs,
        states,
        tuple(missing),
        tuple(advice),
        trial_result=trial,
    )


def _only_spacing(result: Any) -> bool:
    return bool(result.refused) and all(r.code == "baseline" for r in result.refusals())


def _more(n: int) -> str:
    return "1 more picture" if n == 1 else f"{n} more pictures"


@dataclass(frozen=True, slots=True)
class PictureCheck:
    """The check of one new picture. ``useful``: accepted by the detection in a camera at
    least, and not a copy of an earlier picture."""

    name: str
    useful: bool
    duplicate_of: str | None
    messages: tuple[str, ...]
    new_cells: dict[str, int] = field(default_factory=dict)
    poses: dict[str, RoughPose] = field(default_factory=dict)


def _view_moved(a: Detection, b: Detection, limit_px: float) -> bool | None:
    """If the board moved between two pictures of one camera. None: the camera cannot tell it,
    because the pictures have less than 80 % of the corners of the smaller one in common. The
    smaller one counts: a dim picture of a board that did not move has fewer corners."""
    common, ia, ib = np.intersect1d(a.ids, b.ids, return_indices=True)
    if common.size < 0.8 * min(a.count, b.count) or common.size == 0:
        return None
    d = np.linalg.norm(a.corners_px[ia] - b.corners_px[ib], axis=1)
    return float(np.median(d)) >= limit_px


def same_pose(a: Mapping[str, Detection], b: Mapping[str, Detection], limit_px: float) -> bool:
    """If two pictures (the accepted detections of each camera) show the same pose of the board:
    one camera or more can compare them, and in none of these cameras the board moved. The board is
    rigid, thus a camera that sees it in only one of the two pictures does not make a new pose."""
    moved = [_view_moved(a[c], b[c], limit_px) for c in sorted(set(a) & set(b))]
    return False in moved and True not in moved


def check_picture(
    picture: Picture,
    previous: Sequence[Picture],
    board: BoardSpec,
    *,
    settings: CalibrationSettings = DEFAULT_SETTINGS,
    guide: GuidanceSettings = DEFAULT_GUIDANCE,
) -> PictureCheck:
    """Check a new picture against the earlier pictures (module text)."""
    messages: list[str] = []
    accepted = {c: d for c, d in picture.detections.items() if d.accepted}
    for cam, det in sorted(picture.detections.items()):
        if not det.accepted:
            messages.append(f"camera {cam.upper()}: {det.reason_text}")
    if not accepted:
        return PictureCheck(picture.name, False, None, tuple(messages) or ("no board",))
    duplicate = None
    for prev in reversed(previous):
        prev_ok = {c: d for c, d in prev.detections.items() if d.accepted}
        if same_pose(accepted, prev_ok, guide.duplicate_px):
            duplicate = prev.name
            break
    new_cells: dict[str, int] = {}
    poses: dict[str, RoughPose] = {}
    for cam, det in accepted.items():
        size = (det.width_px, det.height_px)
        before = coverage_grid(_accepted(previous, cam), size, settings.grid) > 0
        after = coverage_grid([det], size, settings.grid) > 0
        new_cells[cam] = int(np.count_nonzero(after & ~before))
        pose = rough_pose(det, board, guide.nominal_focal_px)
        if pose is not None:
            poses[cam] = pose
    if duplicate is not None:
        messages.append(f"the same view as {duplicate}: move or tilt the board")
    if len(accepted) == 1:
        (cam,) = accepted
        other = "B" if cam == "a" else "A"
        messages.append(f"only camera {cam.upper()} sees the board (camera {other} does not)")
    return PictureCheck(
        picture.name, duplicate is None, duplicate, tuple(messages), new_cells, poses
    )


__all__ = [
    "DEFAULT_GUIDANCE",
    "NOMINAL_FOCAL_PX",
    "NOMINAL_SIZE",
    "CameraState",
    "Guidance",
    "GuidanceSettings",
    "PictureCheck",
    "RoughPose",
    "cells_needed",
    "check_picture",
    "corner_cells",
    "guidance",
    "rough_pose",
    "same_pose",
    "with_camera_height",
]
