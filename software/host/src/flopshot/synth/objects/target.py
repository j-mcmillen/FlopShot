"""The flat target of the camera calibration (task V2-T3, issue #71; Vision 3 task V3-T1,
issue #75).

Issue #75 tells the calibration tool to "select a flat target that the user can print". The
owner selected a ChArUco board on 11 December 2026 (``Charuco``, the target of the
calibration tool ``flopshot.calibration``). The two first types stay for other tests:

- ``Chessboard``: ``cols`` x ``rows`` squares; the target points are the inner corners,
  ``(cols - 1) x (rows - 1)``, as OpenCV ``findChessboardCorners`` gives them.
- ``CircleGrid``: ``cols`` x ``rows`` dark circles on a light board, in a symmetric grid or in
  the asymmetric grid of OpenCV (``asymmetric=True``: each second row moves by half the
  spacing). The target points are the circle centres.

Target frame: the origin is the first target point, +x along a row (the next column), +y to
the next row, +z out of the back of the board (the OpenCV object points ``(x, y, 0)``). The pose
is ``R_unit_target``, ``t_unit_target``: ``p_unit = R_unit_target @ p_target + t_unit_target``
(the direction of vision-frames.md section 3). The board is flat and has no thickness. Both
sides show the print. It gets the light of the strobe, as the other objects (issue #75 selects
the light of the real calibration later).

The truth of a target point is the image of the 3D point (with the lens distortion). For a
circle grid this is not exactly the centre of the ellipse in the image (vision-design.md
section 9.6): a calibration tool must use the same definition, or correct for it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from flopshot.calibration.board import DEFAULT_BOARD, BoardSpec, board_pattern
from flopshot.synth.camera import CAMERAS, Cam, StereoRig
from flopshot.synth.flash import Flash
from flopshot.synth.objects.common import image_point, in_image, mat, num, vec
from flopshot.synth.objects.frames import Exposure, render_frame
from flopshot.synth.objects.shapes import Rectangle, rotation
from flopshot.synth.render import Renderer, RenderSettings
from flopshot.synth.scene import Hit, Rect, Scene, SceneObject, Strobe, rect_of_points_3d


@dataclass(frozen=True, slots=True)
class Chessboard:
    cols: int = 9
    rows: int = 6
    square_m: float = 0.025
    margin_m: float = 0.020

    def __post_init__(self) -> None:
        if self.cols < 3 or self.rows < 3 or self.square_m <= 0 or self.margin_m < 0:
            raise ValueError("a chessboard needs 3 x 3 squares or more")

    @property
    def kind(self) -> str:
        return "chessboard"

    def points_target_m(self) -> np.ndarray:
        """The inner corners, row by row."""
        ys, xs = np.mgrid[0 : self.rows - 1, 0 : self.cols - 1]
        pts = np.stack([xs.ravel(), ys.ravel(), np.zeros(xs.size)], axis=1)
        return pts * self.square_m

    def board_m(self) -> tuple[float, float, float, float]:
        """x0, y0, x1, y1 of the board in the target frame."""
        s, m = self.square_m, self.margin_m
        return (-s - m, -s - m, (self.cols - 1) * s + m, (self.rows - 1) * s + m)

    def dark(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        s = self.square_m
        i = np.floor(x / s + 1.0)
        j = np.floor(y / s + 1.0)
        inside = (i >= 0) & (i < self.cols) & (j >= 0) & (j < self.rows)
        return inside & ((i + j) % 2 == 0)

    def json(self) -> dict[str, Any]:
        return {
            "kind": "chessboard",
            "cols": self.cols,
            "rows": self.rows,
            "square_m": self.square_m,
            "margin_m": self.margin_m,
        }


@dataclass(frozen=True, slots=True)
class CircleGrid:
    cols: int = 7
    rows: int = 5
    spacing_m: float = 0.030
    radius_m: float = 0.008
    asymmetric: bool = False
    margin_m: float = 0.020

    def __post_init__(self) -> None:
        if self.cols < 3 or self.rows < 3:
            raise ValueError("a circle grid needs 3 x 3 circles or more")
        if not 0 < 2 * self.radius_m < self.spacing_m:
            raise ValueError("the circles must not touch")

    @property
    def kind(self) -> str:
        return "circle_grid"

    def points_target_m(self) -> np.ndarray:
        """The circle centres, row by row. Asymmetric: OpenCV ``CALIB_CB_ASYMMETRIC_GRID``
        layout ``((2 j + i mod 2) s, i s)`` for row ``i`` and column ``j``, with s half the
        spacing between two circles of one row."""
        pts = []
        for i in range(self.rows):
            for j in range(self.cols):
                if self.asymmetric:
                    s = self.spacing_m / 2.0
                    pts.append(((2 * j + i % 2) * s, i * s, 0.0))
                else:
                    pts.append((j * self.spacing_m, i * self.spacing_m, 0.0))
        return np.array(pts)

    def board_m(self) -> tuple[float, float, float, float]:
        p = self.points_target_m()
        e = self.radius_m + self.margin_m
        return (
            float(p[:, 0].min()) - e,
            float(p[:, 1].min()) - e,
            float(p[:, 0].max()) + e,
            float(p[:, 1].max()) + e,
        )

    def dark(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        pts = self.points_target_m()
        out = np.zeros(x.shape, dtype=bool)
        r2 = self.radius_m**2
        for px, py, _ in pts:
            out |= (x - px) ** 2 + (y - py) ** 2 <= r2
        return out

    def json(self) -> dict[str, Any]:
        return {
            "kind": "circle_grid",
            "cols": self.cols,
            "rows": self.rows,
            "spacing_m": self.spacing_m,
            "radius_m": self.radius_m,
            "asymmetric": self.asymmetric,
            "margin_m": self.margin_m,
        }


@dataclass(frozen=True, slots=True)
class Charuco:
    """A ChArUco board (owner decision of 11 December 2026, issue #75): the board of
    ``flopshot.calibration.board.BoardSpec``, with the marker bits of OpenCV, so that
    ``cv2.aruco`` detects the rendered markers.

    The target frame is the board frame of OpenCV (``flopshot.calibration.board``): the origin
    is the outer corner of the squares at the top left, not the first target point. The target
    points are the inner corners in the order of their identifiers.
    """

    spec: BoardSpec = DEFAULT_BOARD

    @property
    def kind(self) -> str:
        return "charuco"

    def points_target_m(self) -> np.ndarray:
        return self.spec.corner_points_m()

    def board_m(self) -> tuple[float, float, float, float]:
        w, h = self.spec.size_m
        m = self.spec.margin_m
        return (-m, -m, w + m, h + m)

    def dark(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        return board_pattern(self.spec).dark(x, y)

    def json(self) -> dict[str, Any]:
        return self.spec.json()


TargetLayout = Chessboard | CircleGrid | Charuco


def target_pose(
    distance_m: float,
    *,
    offset_m: tuple[float, float] = (0.0, 0.0),
    tilt_x_deg: float = 0.0,
    tilt_y_deg: float = 0.0,
    roll_deg: float = 0.0,
    layout: TargetLayout | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """A pose in front of camera A: the centre of the board at ``(offset_x, offset_y,
    distance)`` of camera frame A (= unit frame), the board parallel to the image, then turned
    by ``roll_deg`` about the optical axis, ``tilt_x_deg`` about the board x axis and
    ``tilt_y_deg`` about the board y axis. Gives ``(R_unit_target, t_unit_target)``."""
    r = (
        rotation(np.array([0.0, 0.0, 1.0]), math.radians(roll_deg))
        @ rotation(np.array([1.0, 0.0, 0.0]), math.radians(tilt_x_deg))
        @ rotation(np.array([0.0, 1.0, 0.0]), math.radians(tilt_y_deg))
    )
    centre_t = np.zeros(3)
    if layout is not None:
        x0, y0, x1, y1 = layout.board_m()
        centre_t = np.array([(x0 + x1) / 2.0, (y0 + y1) / 2.0, 0.0])
    centre_u = np.array([offset_m[0], offset_m[1], distance_m])
    return r, centre_u - r @ centre_t


@dataclass(frozen=True, slots=True, eq=False)
class FlatTarget:
    """The printed target as a static ``SceneObject``."""

    layout: TargetLayout
    R_unit_target: np.ndarray
    t_unit_target: np.ndarray
    light_albedo: float = 0.85
    dark_albedo: float = 0.05
    name: str = "target"
    static: bool = True

    def _rect(self) -> Rectangle:
        x0, y0, x1, y1 = self.layout.board_m()
        c_t = np.array([(x0 + x1) / 2.0, (y0 + y1) / 2.0, 0.0])
        centre = self.R_unit_target @ c_t + self.t_unit_target

        def albedo(p: np.ndarray) -> np.ndarray:
            x = p[:, 0] + c_t[0]
            y = p[:, 1] + c_t[1]
            return np.where(self.layout.dark(x, y), self.dark_albedo, self.light_albedo)

        return Rectangle(
            centre,
            np.asarray(self.R_unit_target, dtype=np.float64),
            (x1 - x0) / 2.0,
            (y1 - y0) / 2.0,
            albedo,
        )

    def moves(self, t0_us: float, t1_us: float) -> bool:
        return False

    def bounds(self, rig: StereoRig, cam: Cam, t0_us: float, t1_us: float) -> Rect | None:
        return rect_of_points_3d(rig, cam, self._rect().corners(), pad_px=3)

    def intersect(self, origin: np.ndarray, dirs: np.ndarray, t_us: np.ndarray) -> Hit:
        h = self._rect().hit(origin, dirs)
        return Hit(h.dist, h.normal, h.albedo)

    def points_unit_m(self) -> np.ndarray:
        return self.layout.points_target_m() @ np.asarray(self.R_unit_target).T + self.t_unit_target


def make_target(
    layout: TargetLayout, R_unit_target: np.ndarray, t_unit_target: np.ndarray
) -> FlatTarget:
    r = np.asarray(R_unit_target, dtype=np.float64).reshape(3, 3)
    if not np.allclose(r.T @ r, np.eye(3), atol=1e-9) or np.linalg.det(r) < 0:
        raise ValueError("R_unit_target must be a rotation matrix")
    return FlatTarget(layout, r, np.asarray(t_unit_target, dtype=np.float64).reshape(3))


def target_truth(target: FlatTarget, rig: StereoRig) -> dict[str, Any]:
    """The truth: the layout, the pose, and for each target point (row by row) its position
    in the target frame and in the unit frame and its image in each camera (``x_px``,
    ``y_px``: null behind the camera; ``in_image``)."""
    p_t = target.layout.points_target_m()
    p_u = target.points_unit_m()
    points = []
    for k, (pt, pu) in enumerate(zip(p_t, p_u, strict=True)):
        cams: dict[Cam, Any] = {}
        for cam in CAMERAS:
            x, y, depth = image_point(rig, cam, pu)
            cams[cam] = {
                "x_px": num(x),
                "y_px": num(y),
                "depth_m": num(depth),
                "in_image": in_image(rig, cam, x, y),
            }
        points.append({"index": k, "p_target_m": vec(pt), "p_unit_m": vec(pu), "cameras": cams})
    return {
        "layout": target.layout.json(),
        "R_unit_target": mat(target.R_unit_target),
        "t_unit_target": vec(target.t_unit_target),
        "points": points,
    }


@dataclass(frozen=True, slots=True, eq=False)
class TargetFrame:
    images: dict[Cam, np.ndarray]
    electrons: dict[Cam, np.ndarray]
    flashes: tuple[Flash, ...]
    truth: dict[str, Any]


def render_target_frame(
    target: FlatTarget,
    rig: StereoRig,
    flashes: tuple[Flash, ...],
    *,
    exposure: Exposure | None = None,
    seed: int | None,
    extra: tuple[SceneObject, ...] = (),
    strobe: Strobe | None = None,
    settings: RenderSettings | None = None,
    renderer: Renderer | None = None,
) -> TargetFrame:
    """The two frames of the target at its pose (plus ``extra`` objects), with the truth."""
    scene = Scene((target, *extra), strobe or Strobe())
    fr = render_frame(
        scene, rig, flashes, exposure=exposure, seed=seed, settings=settings, renderer=renderer
    )
    return TargetFrame(fr.images, fr.electrons, fr.flashes, target_truth(target, rig))
