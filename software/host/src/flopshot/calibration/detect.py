"""The detection of the ChArUco board in one picture (task V3-T1, issue #75;
software/docs/calibration.md section 5).

``detect_board`` finds the markers and the inner corners with ``cv2.aruco.CharucoDetector``
(OpenCV), refines each corner to less than one pixel (``cv2.cornerSubPix``), and gives a
``Detection``: the identifier and the image position of each corner, the number of markers and
two quality numbers:

- ``sharpness``: the median, over the corners, of the largest grey-level slope near the corner
  divided by the local contrast (1/px). A sharp edge gives approximately 0.5 (the edge goes from
  dark to light in about 2 px); a blur of the edge with a standard deviation of ``s`` px gives
  approximately ``0.4 / s``. A moving board or a board out of focus gives a small value.
- ``saturated_fraction``: the part of the pixels in the area of the corners that is at the
  largest grey level (255). A saturated area (a reflection of the lamp) moves the corners.

Rejection rules (``reason`` is a code, ``reason_text`` says it in plain words): no board,
markers but no corner (a mirrored image or wrong board numbers), too few corners, corners on
one line only (also a diagonal), blur, saturation. A rejected detection keeps its
corners for the guidance (it can still tell where the board was).

The positions are in the image as the camera layer gives it: after the rotation of the layer
(shot-record-format.md section 5.4), with (0, 0) at the centre of the top-left pixel.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import cv2
import numpy as np

from flopshot.calibration.board import BoardSpec, cv_board

#: Rejection codes of a detection.
REASONS: dict[str, str] = {
    "no_board": "the board is not in the picture",
    "no_corners": "markers of the board are found, but no corner: the image is mirrored, or the "
    "board numbers (squares, dictionary) are wrong, or only a small part of the board is seen",
    "few_corners": "too few corners of the board are in the picture",
    "one_line": "the corners are on one line only: show more of the board",
    "blurred": "the picture is not sharp: hold the board still, or the board is out of focus",
    "saturated": "a part of the board is too bright (saturated): turn the board or the lamp",
}


@dataclass(frozen=True, slots=True)
class DetectSettings:
    """The limits of one detection (first values, software/docs/calibration.md section 6)."""

    #: The fewest corners for a picture that the calculation uses.
    min_corners: int = 8
    #: The smallest sharpness (1/px): approximately a blur of 1.6 px standard deviation.
    min_sharpness: float = 0.25
    #: The largest part of saturated pixels in the area of the corners.
    max_saturated: float = 0.02
    #: The window of ``cv2.cornerSubPix`` is ``(2 w + 1)`` px; w is limited by the distance
    #: of the corners in the image (half of it, minus 1 px).
    subpix_half_window_px: int = 4


DEFAULT_DETECT = DetectSettings()


@dataclass(frozen=True, slots=True, eq=False)
class Detection:
    """The board in one picture of one camera."""

    name: str
    camera: str | None
    width_px: int
    height_px: int
    #: The identifiers of the inner corners (``BoardSpec`` module text), shape (N,).
    ids: np.ndarray
    #: The image positions of the corners, shape (N, 2), px.
    corners_px: np.ndarray
    markers: int = 0
    sharpness: float = math.nan
    saturated_fraction: float = 0.0
    #: None: the calculation can use the picture. Else a code of ``REASONS``.
    reason: str | None = None
    extra: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        ids = np.asarray(self.ids, dtype=np.int64).reshape(-1)
        pts = np.asarray(self.corners_px, dtype=np.float64).reshape(-1, 2)
        if ids.shape[0] != pts.shape[0]:
            raise ValueError("ids and corners_px must have the same length")
        object.__setattr__(self, "ids", ids)
        object.__setattr__(self, "corners_px", pts)

    @property
    def accepted(self) -> bool:
        return self.reason is None

    @property
    def count(self) -> int:
        return int(self.ids.shape[0])

    @property
    def reason_text(self) -> str:
        return "" if self.reason is None else REASONS.get(self.reason, self.reason)

    def corner_map(self) -> dict[int, np.ndarray]:
        return {int(i): p for i, p in zip(self.ids, self.corners_px, strict=True)}


def from_points(
    name: str,
    camera: str | None,
    size: tuple[int, int],
    ids: np.ndarray,
    corners_px: np.ndarray,
    spec: BoardSpec,
    settings: DetectSettings = DEFAULT_DETECT,
) -> Detection:
    """A detection from given corner positions (for example the projections of a synthetic
    board, or the corners of another detector), with the rules on the count and the shape.
    The quality numbers that need the image are not known (sharpness NaN, saturation 0)."""
    det = Detection(name, camera, int(size[0]), int(size[1]), ids, corners_px)
    reason = _shape_reason(det, spec, settings)
    if reason is None:
        return det
    return Detection(
        name, camera, det.width_px, det.height_px, det.ids, det.corners_px, reason=reason
    )


def _shape_reason(det: Detection, spec: BoardSpec, settings: DetectSettings) -> str | None:
    if det.count == 0:
        return "no_board"
    if det.count < max(settings.min_corners, 4):
        return "few_corners"
    # The board coordinates of the corners must span a plane: corners on one line (a row, a
    # column or a diagonal) do not give the pose of the board, and OpenCV fails on them. Rule:
    # the RMS distance of the corners from their best line is a quarter of a square or more.
    xy = spec.corner_points_m()[det.ids, :2]
    centred = (xy - xy.mean(axis=0)) / spec.square_m
    second = np.linalg.svd(centred, compute_uv=False)[1]
    if second / math.sqrt(det.count) < 0.25:
        return "one_line"
    return None


def _subpix(gray: np.ndarray, pts: np.ndarray, half: int) -> np.ndarray:
    if pts.shape[0] == 0 or half < 1:
        return pts
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 1e-4)
    refined = cv2.cornerSubPix(
        gray, pts.reshape(-1, 1, 2).astype(np.float32).copy(), (half, half), (-1, -1), criteria
    )
    out = refined.reshape(-1, 2).astype(np.float64)
    # A corner that moved far is not a corner (an edge of the picture, glare): keep the
    # first value of OpenCV for it.
    moved = np.linalg.norm(out - pts, axis=1) > 0.75 * half
    out[moved] = pts[moved]
    return out


def _sharpness(gray: np.ndarray, pts: np.ndarray, half: int) -> float:
    """See the module text: median of (largest slope / contrast) in a window at each corner. The
    slopes are calculated only there, with one pixel more around the window: the same values as
    from the complete picture (issue #675)."""
    if pts.shape[0] == 0:
        return math.nan
    h, w = gray.shape
    r = max(2, half)
    values = []
    for x, y in pts:
        xi, yi = round(x), round(y)
        x0, x1 = max(0, xi - r), min(w, xi + r + 1)
        y0, y1 = max(0, yi - r), min(h, yi + r + 1)
        if x1 - x0 < 3 or y1 - y0 < 3:
            continue
        xa, ya = max(0, x0 - 1), max(0, y0 - 1)
        near = gray[ya : min(h, y1 + 1), xa : min(w, x1 + 1)].astype(np.float32)
        inner = (slice(y0 - ya, y1 - ya), slice(x0 - xa, x1 - xa))
        patch = near[inner]
        contrast = float(patch.max() - patch.min())
        if contrast < 10.0:
            continue
        gx = cv2.Sobel(near, cv2.CV_32F, 1, 0, ksize=3)[inner] / 8.0
        gy = cv2.Sobel(near, cv2.CV_32F, 0, 1, ksize=3)[inner] / 8.0
        values.append(float(np.hypot(gx, gy).max()) / contrast)
    return float(np.median(values)) if values else math.nan


def _saturated(gray: np.ndarray, pts: np.ndarray) -> float:
    if pts.shape[0] < 3:
        return 0.0
    hull = np.rint(cv2.convexHull(pts.astype(np.float32))).astype(np.int32)
    (x0, y0), (x1, y1) = hull.min(axis=(0, 1)), hull.max(axis=(0, 1))
    h, w = gray.shape
    if x0 >= 0 and y0 >= 0 and x1 < w and y1 < h:
        # Only the part of the picture with the corners (issue #675).
        gray, hull = gray[y0 : y1 + 1, x0 : x1 + 1], hull - np.array([x0, y0], dtype=np.int32)
    mask = np.zeros(gray.shape, dtype=np.uint8)
    cv2.fillConvexPoly(mask, hull, 1)
    area = int(mask.sum())
    if area == 0:
        return 0.0
    return float(np.count_nonzero((gray >= 255) & (mask > 0))) / area


def _corner_spacing_px(pts: np.ndarray, ids: np.ndarray, spec: BoardSpec) -> float:
    """The smallest image distance between two neighbour corners (for the window size)."""
    if pts.shape[0] < 2:
        return math.inf
    m = {int(i): p for i, p in zip(ids, pts, strict=True)}
    n = spec.cols - 1
    best = math.inf
    for i, p in m.items():
        for j in (i + 1, i + n):
            if j in m and (j != i + 1 or (i % n) != n - 1):
                best = min(best, float(np.linalg.norm(m[j] - p)))
    return best


def detect_board(
    image: np.ndarray,
    spec: BoardSpec,
    *,
    name: str = "",
    camera: str | None = None,
    settings: DetectSettings = DEFAULT_DETECT,
) -> Detection:
    """The board in one 8-bit grey picture (see the module text)."""
    gray = np.asarray(image)
    if gray.ndim == 3:
        gray = cv2.cvtColor(gray, cv2.COLOR_BGR2GRAY)
    if gray.dtype != np.uint8 or gray.ndim != 2:
        raise ValueError("the picture must be an 8-bit grey image")
    h, w = gray.shape
    detector = cv2.aruco.CharucoDetector(cv_board(spec))
    cc, ci, _mc, mi = detector.detectBoard(gray)
    markers = 0 if mi is None else len(mi)
    if ci is None or cc is None or len(ci) == 0:
        # Markers but no corner: a mirrored image (a mirrored marker is sometimes read as
        # another marker), wrong board numbers, or a small part of the board (finding M3 of the
        # review of pull request #201).
        reason = "no_corners" if markers >= 2 else "no_board"
        return Detection(name, camera, w, h, np.zeros(0), np.zeros((0, 2)), markers, reason=reason)
    ids = np.asarray(ci, dtype=np.int64).reshape(-1)
    pts = np.asarray(cc, dtype=np.float64).reshape(-1, 2)
    spacing = _corner_spacing_px(pts, ids, spec)
    half = settings.subpix_half_window_px
    if math.isfinite(spacing):
        # The window must not reach the markers: in a white square the marker begins
        # (square - marker) / 2 from the corner. A window over a marker edge moves the corner
        # (up to 1.7 px on a board tilted by 45 degrees at 0.5 m to 0.9 m: finding U12 of the
        # review of pull request #201).
        gap = spacing * (spec.square_m - spec.marker_m) / (2.0 * spec.square_m)
        half = max(1, min(half, int(spacing / 2) - 1, max(2, round(gap))))
    pts = _subpix(gray, pts, half)
    sharp = _sharpness(gray, pts, half)
    sat = _saturated(gray, pts)
    det = Detection(name, camera, w, h, ids, pts, markers, sharp, sat)
    reason = _shape_reason(det, spec, settings)
    if reason is None and math.isfinite(sharp) and sharp < settings.min_sharpness:
        reason = "blurred"
    if reason is None and sat > settings.max_saturated:
        reason = "saturated"
    if reason is None:
        return det
    return Detection(name, camera, w, h, ids, pts, markers, sharp, sat, reason)
