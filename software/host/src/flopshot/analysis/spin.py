"""Step 7 from a marked ball: the measured spin (vision-design.md section 8.7.1; Vision 8, tasks
V8-T2 and V8-T3, issues #103 and #104).

``measure_spin`` gives the spin rate and the spin axis (``SpinResult`` with ``method``
``"pattern"``) from the moving ball images of the two cameras, or no spin with a reason. The
pipeline calls it only for a ball of the type ``marked`` or ``radar-marked`` (``labels.ball``);
for a different ball the spin model of section 8.7.2 stays as it is.

1. **Usable images** (``ImageOrientation.reason``). A moving ball image gives no orientation
   when its saturated share is more than ``saturated_max`` (``saturated``), a club observation
   of ``club_confidence_min`` or more covers a part of its circle (``club``, the box made larger
   by ``margin_px``), the circle is not fully in the frame (``edge``), the detector merged it or
   another ball image of the same frame is nearer than the sum of the radii plus ``margin_px``
   (``touches``), the light fit fails (``no_light``, ``orientation.image_pixels``), fewer than
   ``marks_min`` marks cover ``mark_pixels_min`` used pixels or more (``few_marks``), its score
   is less than ``score_min`` (``low_score``), or it does not agree with the other images
   (``no_match``, ``outlier``).
2. **Orientation of each image** (``flopshot.analysis.orientation``, the pattern of
   ``flopshot.analysis.pattern``). A search of all orientations is slow (approximately 0.13 s
   for each image on the development PC), thus it is done for few images:
   - the anchor: the search of all orientations in the largest image of one flash; the image
     of the other camera at the same flash is refined from it (the orientation in the unit
     frame is the same in the two cameras). The anchor is accepted when the second camera
     agrees within ``agree_deg``, or (one camera only) when the margin of the score to the
     second-best orientation is ``margin_min`` or more. Else the next flash, up to
     ``anchor_tries`` flashes.
   - the second anchor: the same at the flash nearest in time to the anchor.
   - the other images: refined from a prediction (the spin of the anchors, its number of
     turns selected as in step 4), in the sequence of their time distance from the accepted
     images. The spin is fitted again after each flash. A result more than ``predict_deg``
     from the prediction is ``no_match``.
3. **Fit** (``fit_spin``). One rotation ``R0`` at the mean time of the images and one spin
   vector ``ω`` (unit frame) for all accepted images of both cameras, with the REAL time of each
   flash: ``R(t) = Exp(ω (t − t_ref)) R0``. The residual of an image is the rotation vector of
   ``R_i R(t_i)^T``, with the standard uncertainty ``orientation_sigma_deg`` for each axis.
   Gauss-Newton, then outliers: the image with the largest residual angle is removed while
   that angle is more than ``max(outlier_min_deg, outlier_ratio × s)`` (``s``: the robust
   scale of the residual angles, the median divided by 1.538, the median of the length of a
   3-D Gaussian vector of unit sigma; at least ``orientation_sigma_deg``), and the fit is done
   again. At least ``images_min`` images of 2 flashes or more stay, else no spin.
4. **Number of turns** (owner decision 3 of 17 December 2026). The rotation between two flashes
   gives an angle ``φ`` and an axis ``n``; the rotations ``(φ + 360° k) n`` (``k`` an integer;
   a negative ``k`` is the opposite sense) give the same images. Each candidate up to
   ``rate_max_rpm`` is fitted (step 3). The candidates whose ``chi2`` is less than the best
   ``chi2`` plus ``turns_chi2_margin`` fit the images (with equal times between the flashes all
   candidates fit equally; unequal times can exclude some). Of these, the candidate nearest to
   the spin of the spin model (section 8.7.2) is the result: the model spin is a back spin at
   the model rate, and the distance is the length of the difference of the two spin vectors
   without the spin about the direction of the ball (``_model_distance``). Thus the model also
   refuses a top spin of a similar rate (the opposite sense). The images give the value; the
   model only selects the number of turns. Without a model rate (no club label): when only one
   candidate fits the images, it is the result; when more than one fits, nothing can select,
   thus no spin (``turns_unknown``). No candidate up to ``rate_max_rpm`` (the rotation between
   the anchors needs a higher rate): no spin (``rate_too_high``).
   ``SpinMeasurement.turns_by_data`` is the candidate with the smallest
   ``chi2``; when it is not the selected candidate, the data prefer another number of turns
   (``turns_disagree``).
5. **Values.** ``omega_target = R_unit_fixture^T ω`` (as the velocity, section 8.5), then the
   spin rate and the spin axis of vision-frames.md sections 8.2 and 8.3 with the direction of
   the ball ``u`` of the fit. The spin axis needs the level of the session calibration (else
   the nominal level): its uncertainty contains the level uncertainty. Thus the flags of the
   session calibration (section 10.1) apply to it. A spin rate of less than
   ``axis_rate_min_rpm`` gives no spin axis.
6. **Uncertainty.** The covariance of ``ω`` from the fit, multiplied by ``max(1, chi2 / dof)``
   (the residuals give the real scatter when it is more than the assumed one), through the
   Jacobian of the spin rate and the spin axis. Each image of the fit gets the uncertainty of
   its orientation (``ImageOrientation.sigma_deg``, each axis): ``orientation_sigma_deg ×
   sqrt(max(1, chi2 / dof))`` (``image_sigma_deg``), the same value for each image of the
   shot. The mean orientation of one flash (``SpinResult.orientations``) gets the same value,
   not divided by the square root of the number of cameras: the errors of the two cameras at
   one flash are not independent (the same dots are in view). The value comes from the scatter
   of the images about the fit; an error common to all images (a turn of the ball frame, for
   example the part of the placement error of the marks that all images see, vision-design.md
   section 8.7.1) is not in it.

``measure_spin`` does not raise for bad input: an image that it cannot use gets a reason, and
too few images give no spin with a reason (``SpinMeasurement.reason``, ``SPIN_REASONS``). The
pipeline also catches an exception of the step (``pipeline.measured_spin``, reason ``error``).
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace

import numpy as np

from flopshot.analysis import orientation as ori
from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.geometry import sphere_from_circles
from flopshot.analysis.pattern import MarkPattern, load_pattern, mark_field
from flopshot.analysis.types import (
    Association,
    BallImage,
    BallObservation,
    Camera,
    FrameDetections,
    SpinResult,
)
from flopshot.storage.model import MARKED_BALL_TYPES

#: The version of the spin step and of its settings (``SpinSettings``). It is part of
#: ``ANALYSIS_VERSION``; it is not in ``settings_version`` (as ``RADAR_VERSION``).
#: 1.0.0: the first version (Vision 8, issues #103 and #104). 1.1.0: ``SpinResult.flashes_used``,
#: the number of flashes of the images of the fit, for the flag ``spin_few_flashes`` (issue
#: #307). The spin values do not change. 1.2.0: the coarse level and the middle levels of the
#: orientation search use approximately their target number of pixels (issue #324); before, the
#: step of a level did not see the step of the pixel grid, and most levels used each pixel. The
#: spin values change a little.
SPIN_VERSION = "1.2.0"

#: Two circles whose centres are nearer than this part of the radius are the same ball image.
SAME_IMAGE_RADII = 0.3

#: The reasons of an image without an orientation (step 1 of the module text).
IMAGE_REASONS = (
    "saturated",
    "club",
    "edge",
    "touches",
    "no_light",
    "few_marks",
    "low_score",
    "no_match",
    "outlier",
    "not_searched",
)
#: The reasons of a shot without a measured spin. ``no_images``: fewer than 2 flashes with a
#: usable image (step 1). ``no_anchor``: no flash of the first ``anchor_tries`` flashes gives
#: an accepted anchor (step 2). ``few_orientations``: no second anchor (step 2).
#: ``fit_failed``: the fit of step 3 gives no result (fewer than ``images_min`` images of 2
#: flashes after the outliers, or a singular fit). ``rate_too_high``: no number of turns gives
#: a spin of ``rate_max_rpm`` or less (step 4; for example a spin of more than
#: ``rate_max_rpm``, or a wrong anchor orientation). ``turns_unknown``: no model rate and more
#: than one number of turns fits the images (step 4). ``error``: the spin step raised an
#: exception; the pipeline gives it (``pipeline.measured_spin``), with the text of the
#: exception in ``SpinMeasurement.detail``.
SPIN_REASONS = (
    "no_images",
    "no_anchor",
    "few_orientations",
    "fit_failed",
    "rate_too_high",
    "turns_unknown",
    "error",
)


@dataclass(frozen=True, slots=True)
class SpinSettings:
    """The thresholds of the spin step (first values; ``SPIN_VERSION``)."""

    version: str = SPIN_VERSION
    saturated_max: float = 0.05
    margin_px: float = 2.0
    club_confidence_min: float = 0.3
    marks_min: int = 2
    mark_pixels_min: int = 15
    score_min: float = 0.6
    margin_min: float = 0.15
    agree_deg: float = 6.0
    region_deg: float = 45.0
    anchor_tries: int = 3
    predict_deg: float = 10.0
    orientation_sigma_deg: float = 1.0
    outlier_min_deg: float = 4.0
    outlier_ratio: float = 4.0
    images_min: int = 3
    rate_max_rpm: float = 16000.0
    turns_chi2_margin: float = 25.0
    axis_rate_min_rpm: float = 100.0
    workers: int = 4


@dataclass(frozen=True, slots=True)
class ImageOrientation:
    """The orientation of one moving ball image (step 2), or the reason why it has none."""

    camera: Camera
    frame: int
    flash: int
    t_us: float
    #: ``R_unit_ball`` (3 x 3), or ``None``.
    R_unit_ball: np.ndarray | None = None
    score: float | None = None
    #: ``"global"`` (search of all orientations), ``"region"`` (search near the prediction of
    #: the spin model) or ``"local"`` (refined from a start).
    search: str | None = None
    #: One of ``IMAGE_REASONS`` when the image is not used by the fit, else ``None``.
    reason: str | None = None
    #: The angle of the residual of the fit (degrees), for the images of the fit.
    residual_deg: float | None = None
    #: The standard uncertainty of the orientation for each axis (degrees), for the images of
    #: the fit: ``orientation_sigma_deg × sqrt(max(1, chi2 / dof))`` of the fit of the shot
    #: (step 6). The same value for each image of one shot. It does not contain an error that
    #: is common to all images (a turn of the ball frame, for example from the placement error
    #: of the dots seen in all images).
    sigma_deg: float | None = None


@dataclass(frozen=True, slots=True)
class SpinMeasurement:
    """The result of ``measure_spin``: the spin (``None`` with a ``reason`` of
    ``SPIN_REASONS``), the orientation of each image and the selection of the turns."""

    spin: SpinResult | None
    images: tuple[ImageOrientation, ...] = ()
    reason: str | None = None
    #: The spin rate of the candidate with the smallest chi2 (RPM), and of the selected one.
    turns_by_data_rpm: float | None = None
    turns_selected_rpm: float | None = None
    #: True when the selected candidate is not the candidate with the smallest chi2 and
    #: that candidate is better by ``turns_chi2_margin`` or less.
    turns_disagree: bool = False
    #: The number of candidates that fit the images (step 4).
    turns_candidates: int = 0
    #: The spin rate of the model that selected the turns (RPM), or ``None``.
    model_rate_rpm: float | None = None
    #: chi2 / dof of the selected fit.
    chi2_per_dof: float | None = None
    #: A text for a person with the reason ``error`` (the exception), else ``None``.
    detail: str | None = None


# ---------------------------------------------------------------- rotations


def _exp(v: np.ndarray) -> np.ndarray:
    return ori.rotvec_to_matrix(np.asarray(v, dtype=np.float64))


def _log(r: np.ndarray) -> np.ndarray:
    return ori.matrix_to_rotvec(r)


def mean_rotation(rs: Sequence[np.ndarray]) -> np.ndarray:
    """The chordal mean of rotations (the nearest rotation to the mean matrix)."""
    m = np.mean(np.asarray(rs, dtype=np.float64), axis=0)
    u, _, vt = np.linalg.svd(m)
    r = u @ vt
    if np.linalg.det(r) < 0:
        u[:, -1] = -u[:, -1]
        r = u @ vt
    return r


# ---------------------------------------------------------------- step 1: usable images


def _circle_in_box(obs: BallObservation, box: tuple[float, float, float, float]) -> bool:
    x0, y0, x1, y1 = box
    dx = max(x0 - obs.x, 0.0, obs.x - x1)
    dy = max(y0 - obs.y, 0.0, obs.y - y1)
    return dx * dx + dy * dy < obs.r * obs.r


def detector_circle(image: BallImage, frame: FrameDetections | None) -> BallImage:
    """The ball image with the circle of the detector for the same image, if there is one. The
    circle of the flight fit is on its path and its centre has an error of 1 px to 2 px on the
    shaded side of the ball (issue #627): the orientation needs a better one."""
    if frame is None or not frame.balls:
        return image
    obs = image.obs
    best = min(frame.balls, key=lambda b: math.hypot(b.x - obs.x, b.y - obs.y))
    if math.hypot(best.x - obs.x, best.y - obs.y) < SAME_IMAGE_RADII * obs.r:
        return replace(image, obs=best)
    return image


def image_check(
    obs: BallObservation,
    frame: FrameDetections | None,
    size: tuple[int, int] | None,
    settings: SpinSettings,
) -> str | None:
    """The reason (step 1) why the image cannot give an orientation before the search, or
    ``None``. ``size``: (width, height) of the frame."""
    if not all(math.isfinite(v) for v in (obs.x, obs.y, obs.r)) or obs.r <= 0.0:
        return "no_light"
    if obs.saturated_fraction > settings.saturated_max:
        return "saturated"
    if size is not None:
        w, h = size
        m = 0.5
        if obs.x - obs.r < -m or obs.y - obs.r < -m or obs.x + obs.r > w - 1 + m:
            return "edge"
        if obs.y + obs.r > h - 1 + m:
            return "edge"
    if obs.merged:
        return "touches"
    if frame is not None:
        mg = settings.margin_px
        for club in frame.clubs:
            if club.confidence < settings.club_confidence_min:
                continue
            box = (
                club.box_x_min - mg,
                club.box_y_min - mg,
                club.box_x_max + mg,
                club.box_y_max + mg,
            )
            if _circle_in_box(obs, box):
                return "club"
        for other in frame.balls:
            if other is obs:
                continue
            if math.hypot(other.x - obs.x, other.y - obs.y) < obs.r + other.r + mg:
                return "touches"
    return None


# ---------------------------------------------------------------- step 3: the fit


@dataclass(frozen=True, slots=True)
class SpinFit:
    """The result of ``fit_spin``: the rotation at ``t_ref_s``, the spin vector (unit frame,
    rad/s), its covariance (with the scale of the residuals), chi2, the residual angle of each
    used image (degrees) and the indices of the used images."""

    R0: np.ndarray
    omega: np.ndarray
    omega_cov: np.ndarray
    t_ref_s: float
    chi2: float
    dof: int
    residual_deg: np.ndarray
    used: tuple[int, ...]


def log_many(r: np.ndarray) -> np.ndarray:
    """The rotation vectors (K, 3) of rotation matrices (K, 3, 3) with angles of less than
    approximately 170 degrees (the residuals of the fit); a larger angle uses
    ``matrix_to_rotvec``."""
    c = np.clip((np.trace(r, axis1=1, axis2=2) - 1.0) / 2.0, -1.0, 1.0)
    th = np.arccos(c)
    w = np.stack([r[:, 2, 1] - r[:, 1, 2], r[:, 0, 2] - r[:, 2, 0], r[:, 1, 0] - r[:, 0, 1]], 1)
    s = np.sin(th)
    f = np.where(th < 1e-6, 0.5 + th * th / 12.0, th / (2.0 * np.where(s > 1e-12, s, 1.0)))
    out = w * f[:, None]
    big = th > math.radians(170.0)
    for i in np.nonzero(big)[0]:
        out[i] = ori.matrix_to_rotvec(r[i])
    return out


def _residuals(
    r0: np.ndarray, omega: np.ndarray, rs: np.ndarray, ts: np.ndarray, sigma: np.ndarray
) -> np.ndarray:
    pred = ori.rotvec_to_matrix(ts[:, None] * omega[None, :]) @ r0
    return (log_many(rs @ np.swapaxes(pred, 1, 2)) / sigma[:, None]).reshape(-1)


def _gauss_newton(
    r0: np.ndarray,
    omega: np.ndarray,
    rs: np.ndarray,
    ts: np.ndarray,
    sigma: np.ndarray,
    iterations: int = 8,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """The Gauss-Newton fit of ``r0`` and ``omega``; returns ``r0``, ``omega``, the residuals
    and the Jacobian at the result."""
    h = 1e-6
    res = _residuals(r0, omega, rs, ts, sigma)
    jac = np.zeros((res.size, 6))
    for _ in range(iterations):
        for k in range(3):
            d = np.zeros(3)
            d[k] = h
            jac[:, k] = (_residuals(_exp(d) @ r0, omega, rs, ts, sigma) - res) / h
            jac[:, 3 + k] = (_residuals(r0, omega + d, rs, ts, sigma) - res) / h
        step = np.linalg.lstsq(jac, -res, rcond=None)[0]
        r0 = _exp(step[:3]) @ r0
        omega = omega + step[3:]
        new = _residuals(r0, omega, rs, ts, sigma)
        done = float(np.max(np.abs(step))) < 1e-9 or float(new @ new) > float(res @ res) - 1e-12
        res = new
        if done:
            break
    for k in range(3):
        d = np.zeros(3)
        d[k] = h
        jac[:, k] = (_residuals(_exp(d) @ r0, omega, rs, ts, sigma) - res) / h
        jac[:, 3 + k] = (_residuals(r0, omega + d, rs, ts, sigma) - res) / h
    return r0, omega, res, jac


def fit_spin(
    rotations: Sequence[np.ndarray],
    times_s: Sequence[float],
    flashes: Sequence[int],
    omega0: np.ndarray,
    settings: SpinSettings,
    *,
    reject: bool = True,
) -> SpinFit | None:
    """Step 3 of the module text: the fit of one rotation and one spin vector to the
    orientations ``rotations`` (``R_unit_ball``) at the times ``times_s``, from the start
    ``omega0`` (rad/s). ``flashes``: the flash of each orientation (the fit needs 2 flashes or
    more). ``None`` if too few images stay."""
    rs_all = np.asarray(rotations, dtype=np.float64)
    ts_all = np.asarray(times_s, dtype=np.float64)
    fl_all = list(flashes)
    used = list(range(len(rs_all)))
    sig_rad = math.radians(settings.orientation_sigma_deg)
    while True:
        if len(used) < settings.images_min or len({fl_all[i] for i in used}) < 2:
            return None
        rs = rs_all[used]
        ts_abs = ts_all[used]
        t_ref = float(np.mean(ts_abs))
        ts = ts_abs - t_ref
        sigma = np.full(len(used), sig_rad)
        # The start of R0: the mean of the images turned back to t_ref by omega0.
        back = ori.rotvec_to_matrix(-ts[:, None] * omega0[None, :]) @ rs
        r0 = mean_rotation(list(back))
        r0, omega, res, jac = _gauss_newton(r0, np.asarray(omega0, dtype=np.float64), rs, ts, sigma)
        ang = np.degrees(np.linalg.norm(res.reshape(-1, 3), axis=1) * sig_rad)
        if reject and len(used) > settings.images_min:
            scale = max(float(np.median(ang)) / 1.538, settings.orientation_sigma_deg)
            limit = max(settings.outlier_min_deg, settings.outlier_ratio * scale)
            worst = int(np.argmax(ang))
            if ang[worst] > limit:
                used.pop(worst)
                omega0 = omega
                continue
        chi2 = float(res @ res)
        dof = max(1, res.size - 6)
        try:
            cov = np.linalg.inv(jac.T @ jac)
        except np.linalg.LinAlgError:
            return None
        cov = cov * max(1.0, chi2 / dof)
        return SpinFit(r0, omega, cov[3:, 3:], t_ref, chi2, dof, ang, tuple(used))


def turn_candidates(rotvec: np.ndarray, dt_s: float, rate_max_rpm: float) -> list[np.ndarray]:
    """The spin vectors (rad/s) of the rotation ``rotvec`` (rad, angle 0 to pi) in ``dt_s``,
    with more turns or the opposite sense (step 4), up to ``rate_max_rpm``."""
    phi = float(np.linalg.norm(rotvec))
    n = rotvec / phi if phi > 1e-12 else np.array([1.0, 0.0, 0.0])
    w_max = rate_max_rpm * 2.0 * math.pi / 60.0
    out = []
    k_max = int(math.ceil(w_max * dt_s / (2.0 * math.pi))) + 1
    for k in range(-k_max, k_max + 1):
        a = phi + 2.0 * math.pi * k
        if abs(a) / dt_s <= w_max and (abs(a) > 1e-12 or k == 0):
            out.append(n * a / dt_s)
    return out


def rate_rpm(omega: np.ndarray, u: np.ndarray | None) -> float:
    """The spin rate of vision-frames.md section 8.2 (RPM). ``u``: the unit direction of the
    ball in the same frame as ``omega``; ``None``: the full length."""
    w = np.asarray(omega, dtype=np.float64)
    if u is not None:
        w = w - (w @ u) * u
    return float(np.linalg.norm(w)) * 60.0 / (2.0 * math.pi)


def axis_deg(omega_target: np.ndarray, u: np.ndarray) -> float | None:
    """The spin axis of vision-frames.md section 8.3 (degrees). ``None`` for a vertical
    ``u``."""
    b = np.cross(u, np.array([0.0, 0.0, 1.0]))
    nb = float(np.linalg.norm(b))
    if nb < 1e-9:
        return None
    b /= nb
    lift = np.cross(b, u)
    return math.degrees(math.atan2(float(omega_target @ lift), float(omega_target @ b)))


# ---------------------------------------------------------------- the image work


@dataclass(eq=False)
class _Img:
    index: int
    image: BallImage
    camera: Camera
    frame: int
    flash: int
    t_s: float
    levels: ori.Levels | None = None
    pixels: ori.Pixels | None = None
    R: np.ndarray | None = None
    score: float | None = None
    search: str | None = None
    reason: str | None = None


def _accept(
    img: _Img, res: ori.SearchResult, how: str, pattern: MarkPattern, st: SpinSettings
) -> bool:
    """Sets the result of a search; False with a reason if it is not usable."""
    assert img.pixels is not None
    img.R, img.score, img.search = res.R_unit_ball, res.score, how
    if res.score < st.score_min:
        img.reason = "low_score"
        return False
    if ori.marks_in_view(img.pixels, pattern, res.R_unit_ball, st.mark_pixels_min) < st.marks_min:
        img.reason = "few_marks"
        return False
    img.reason = None
    return True


class _Tracker:
    def __init__(self, imgs: list[_Img], pattern: MarkPattern, st: SpinSettings) -> None:
        self.imgs = imgs
        self.pattern = pattern
        self.st = st
        self.done: list[_Img] = []

    def by_flash(self) -> dict[int, list[_Img]]:
        out: dict[int, list[_Img]] = {}
        for im in self.imgs:
            if im.levels is not None and im.reason is None:
                out.setdefault(im.flash, []).append(im)
        for v in out.values():
            v.sort(key=lambda i: -(i.pixels.n_unit.shape[0] if i.pixels is not None else 0))
        return out

    def anchor(self, group: list[_Img], around: np.ndarray | None = None) -> bool:
        """The anchor at one flash (step 2 of the module text). ``around``: first a search of
        the region near this orientation (the prediction of the spin model), accepted only
        when the other camera agrees."""
        st = self.st
        first = group[0]
        assert first.levels is not None
        if around is not None and len(group) > 1:
            g = ori.search_global(
                first.levels, around=around, within_deg=st.region_deg, keep=6, starts=3
            )
            o = group[1]
            assert o.levels is not None
            if _accept(first, g, "region", self.pattern, st):
                loc = ori.search_local(o.levels, g.R_unit_ball)
                if (
                    _accept(o, loc, "local", self.pattern, st)
                    and ori.angle_deg(loc.R_unit_ball, g.R_unit_ball) <= st.agree_deg
                ):
                    self.done += [first, o]
                    return True
            first.reason = o.reason = None
        g = ori.search_global(first.levels)
        ok = _accept(first, g, "global", self.pattern, st)
        others = group[1:]
        if ok and others:
            o = others[0]
            assert o.levels is not None
            loc = ori.search_local(o.levels, g.R_unit_ball)
            if (
                _accept(o, loc, "local", self.pattern, st)
                and ori.angle_deg(loc.R_unit_ball, g.R_unit_ball) <= st.agree_deg
            ):
                self.done += [first, o]
                return True
            # The second camera does not agree: a search of all orientations in it.
            g2 = ori.search_global(o.levels)
            if (
                _accept(o, g2, "global", self.pattern, st)
                and ori.angle_deg(g2.R_unit_ball, g.R_unit_ball) <= st.agree_deg
            ):
                self.done += [first, o]
                return True
            first.reason = first.reason or "no_match"
            o.reason = o.reason or "no_match"
            return False
        if ok and not others:
            second = g.second_score if math.isfinite(g.second_score) else 0.0
            if g.score - second >= st.margin_min:
                self.done.append(first)
                return True
            first.reason = "no_match"
        return False

    def times(self) -> list[float]:
        return sorted({im.t_s for im in self.done})


def _flash_rotations(done: list[_Img]) -> list[tuple[float, int, np.ndarray]]:
    """(time, flash, mean orientation) of each flash of the accepted images, in time order."""
    per: dict[int, list[_Img]] = {}
    for im in done:
        per.setdefault(im.flash, []).append(im)
    out = [(v[0].t_s, f, mean_rotation([im.R for im in v])) for f, v in per.items()]
    return sorted(out, key=lambda x: x[0])


def _model_distance(
    w: np.ndarray, model_rpm: float | None, u: np.ndarray | None, back: np.ndarray | None
) -> float:
    """The distance of the spin ``w`` from the spin of the model (rad/s). The spin of the model
    is a back spin at the model rate: its vector is ``back`` × the model rate. The part of ``w``
    along the direction of the ball ``u`` (the spin about the direction of flight) is not used.
    Without the direction of the back spin: the difference of the rates. Without a model rate:
    the size of ``w`` (the smallest candidate)."""
    if model_rpm is None:
        return float(np.linalg.norm(w))
    w_model = model_rpm * 2.0 * math.pi / 60.0
    if back is None or u is None:
        return abs(rate_rpm(w, u) - model_rpm) * 2.0 * math.pi / 60.0
    w_perp = w - float(w @ u) * u
    return float(np.linalg.norm(w_perp - back * w_model))


def _select(
    cands: list[np.ndarray],
    model_rpm: float | None,
    u: np.ndarray | None,
    back: np.ndarray | None,
) -> np.ndarray:
    """The candidate of step 4 nearest to the spin of the model (``_model_distance``).
    ``cands`` must not be empty."""
    return min(cands, key=lambda w: _model_distance(w, model_rpm, u, back))


def _refit(done: list[_Img], omega: np.ndarray, st: SpinSettings) -> np.ndarray:
    """The spin of the accepted images, from ``omega`` (no outlier rejection)."""
    if len(done) < 3:
        return omega
    f = fit_spin(
        [im.R for im in done],
        [im.t_s for im in done],
        [im.flash for im in done],
        omega,
        st,
        reject=False,
    )
    return omega if f is None else f.omega


def _track(
    tracker: _Tracker,
    groups: dict[int, list[_Img]],
    pending: list[int],
    cands: list[np.ndarray],
    omega: np.ndarray,
    st: SpinSettings,
    pool: ThreadPoolExecutor | None,
) -> np.ndarray:
    """Step 2, the other images: waves of the flashes next in time to the accepted flashes.
    Each image is refined from the prediction of ``omega``; if that fails, from the predictions
    of the other turn candidates that give a different orientation at its time. An image that
    agrees only with another candidate makes that candidate the spin."""
    order = sorted(groups, key=lambda f: groups[f][0].t_s)
    pending = list(pending)
    while pending:
        accepted = {im.flash for im in tracker.done}
        idx = {f: i for i, f in enumerate(order)}
        acc_idx = [idx[f] for f in accepted]
        wave = [f for f in pending if min(abs(idx[f] - i) for i in acc_idx) == 1]
        if not wave:
            best = min(min(abs(idx[f] - i) for i in acc_idx) for f in pending)
            wave = [f for f in pending if min(abs(idx[f] - i) for i in acc_idx) == best]
        rows = _flash_rotations(tracker.done)
        jobs: list[tuple[_Img, list[tuple[np.ndarray, int]]]] = []
        for f in wave:
            pending.remove(f)
            t_f = groups[f][0].t_s
            t_ref, _, r_ref = min(rows, key=lambda x: abs(x[0] - t_f))
            tries: list[tuple[np.ndarray, int]] = []
            ws = [omega] + [w for w in cands if np.linalg.norm(w - omega) > 1e-9]
            for k, w in enumerate(ws):
                pred = _exp(w * (t_f - t_ref)) @ r_ref
                if all(ori.angle_deg(pred, q) > 2.0 for q, _ in tries):
                    tries.append((pred, k))
            for im in groups[f]:
                jobs.append((im, tries[:3]))

        def work(job: tuple[_Img, list[tuple[np.ndarray, int]]]) -> int | None:
            im, tries = job
            assert im.levels is not None
            for pred, k in tries:
                loc = ori.search_local(im.levels, pred)
                if not _accept(im, loc, "local", tracker.pattern, st):
                    return None
                if ori.angle_deg(loc.R_unit_ball, pred) <= st.predict_deg:
                    return k
            im.reason = "no_match"
            return None

        found = list(pool.map(work, jobs)) if pool is not None else [work(j) for j in jobs]
        switch: int | None = None
        for (im, _tries), k in zip(jobs, found, strict=True):
            if k is None:
                continue
            tracker.done.append(im)
            if k != 0 and switch is None:
                switch = k
        if switch is not None:
            ws = [omega] + [w for w in cands if np.linalg.norm(w - omega) > 1e-9]
            omega = ws[switch]
        omega = _refit(tracker.done, omega, st)
    return omega


# ---------------------------------------------------------------- the main function


def measure_spin(
    association: Association,
    images: Mapping[tuple[Camera, int], np.ndarray],
    detections: Sequence[FrameDetections],
    lenses: Mapping[Camera, tuple[CameraModel, tuple[np.ndarray, np.ndarray]]],
    *,
    R_unit_fixture: np.ndarray,
    v_unit: np.ndarray | None,
    level_sigma_deg: float | None,
    model_rate_rpm: float | None,
    settings: SpinSettings | None = None,
    pattern: MarkPattern | None = None,
) -> SpinMeasurement:
    """Step 7 from a marked ball (see the module text).

    ``images``: the full frames (``uint8``) by camera and frame. ``lenses``: the lens and the
    pose of each camera (``position.camera_lenses``). ``R_unit_fixture``: the orientation of
    the reference step (section 8.5). ``v_unit``: the velocity of the fit (unit frame), for the
    direction of the ball; ``None``: no spin values. ``level_sigma_deg``: the level uncertainty
    (``None``: not known, the spin axis then has no uncertainty). ``model_rate_rpm``: the spin
    rate of the model, for the number of turns (``None``: when more than one number of turns
    fits the images, no spin with the reason ``turns_unknown``; step 4).
    """
    st = settings or SpinSettings()
    pat = pattern or load_pattern()
    warm_up(pat)  # almost nothing to do when the app made the data before (see ``warm_up``)
    frames = {(d.camera, d.frame): d for d in detections}
    flash_frame = {f.flash: f.frame for f in association.flashes}
    imgs: list[_Img] = []
    for cam, moving in association.moving.items():
        for bi in moving:
            if bi.flash is None or bi.t_us is None:
                continue
            # The frame that shows the image. With a stream window, the flashes of the shot are
            # in different frames of the camera (``flopshot.analysis.frames``).
            frame = bi.obs.real_frame
            if (cam, frame) not in images:
                frame = flash_frame.get(bi.flash, frame)
            own = detector_circle(bi, frames.get((cam, frame)))
            imgs.append(_Img(len(imgs), own, cam, frame, bi.flash, float(bi.t_us) * 1e-6))

    # The line of sight and the cone of each circle, for each camera in one call.
    spheres: dict[int, tuple[np.ndarray, float]] = {}
    for cam in {im.camera for im in imgs}:
        lens = lenses.get(cam)
        group = [im for im in imgs if im.camera == cam]
        if lens is None or not group:
            continue
        obs = [im.image.obs for im in group]
        d, alpha = sphere_from_circles(
            lens[0],
            np.array([o.x for o in obs], dtype=np.float64),
            np.array([o.y for o in obs], dtype=np.float64),
            np.array([o.r for o in obs], dtype=np.float64),
        )
        for k, im in enumerate(group):
            spheres[im.index] = (d[k], float(alpha[k]))

    def prepare(im: _Img) -> None:
        image = images.get((im.camera, im.frame))
        lens = lenses.get(im.camera)
        if image is None or lens is None:
            im.reason = "no_light"
            return
        size = (int(image.shape[1]), int(image.shape[0]))
        reason = image_check(im.image.obs, frames.get((im.camera, im.frame)), size, st)
        if reason is not None:
            im.reason = reason
            return
        model, (r_unit_cam, _) = lens
        o = im.image.obs
        try:
            im.pixels = ori.image_pixels(
                image,
                (o.x, o.y, o.r),
                model,
                r_unit_cam,
                saturated_max=st.saturated_max,
                sphere=spheres.get(im.index),
            )
        except ori.NoPixels as exc:
            im.reason = exc.reason
            return
        im.levels = ori.Levels(im.pixels, pat)

    workers = max(1, min(st.workers, len(imgs)))
    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(prepare, imgs))
    else:
        for im in imgs:
            prepare(im)

    def result(spin: SpinResult | None, reason: str | None, **kw: object) -> SpinMeasurement:
        out = tuple(
            ImageOrientation(
                im.camera,
                im.frame,
                im.flash,
                im.t_s * 1e6,
                im.R if im.reason is None else None,
                im.score,
                im.search,
                im.reason or ("not_searched" if im.R is None else None),
                kw.get("residuals", {}).get(im.index),  # type: ignore[union-attr]
                kw.get("sigma_deg") if im.reason is None and im.R is not None else None,
            )
            for im in imgs
        )
        kw.pop("residuals", None)
        kw.pop("sigma_deg", None)
        return SpinMeasurement(spin, out, reason, model_rate_rpm=model_rate_rpm, **kw)  # type: ignore[arg-type]

    tracker = _Tracker(imgs, pat, st)
    groups = tracker.by_flash()
    if len(groups) < 2:
        return result(None, "no_images")
    u = back_unit = None
    if v_unit is not None:
        v = np.asarray(v_unit, dtype=np.float64)
        if np.all(np.isfinite(v)) and np.linalg.norm(v) > 0:
            u = v / np.linalg.norm(v)
            # The back spin direction b = u x Z (vision-frames.md section 8.3) in the unit
            # frame: Z of the target frame is the third column of R_unit_fixture.
            b = np.cross(u, np.asarray(R_unit_fixture, dtype=np.float64)[:, 2])
            if np.linalg.norm(b) > 1e-6:
                back_unit = b / np.linalg.norm(b)

    def size(f: int) -> tuple[int, int]:
        px = groups[f][0].pixels
        return (-len(groups[f]), -(0 if px is None else px.n_unit.shape[0]))

    order = sorted(groups, key=size)
    anchor_flash = None
    for f in order[: st.anchor_tries]:
        if tracker.anchor(groups[f]):
            anchor_flash = f
            break
    if anchor_flash is None:
        return result(None, "no_anchor")
    t_a = groups[anchor_flash][0].t_s
    rest = sorted(
        (f for f in groups if f != anchor_flash), key=lambda f: abs(groups[f][0].t_s - t_a)
    )
    second = None
    first_rows = _flash_rotations(tracker.done)
    for f in rest[: st.anchor_tries]:
        around = None
        if back_unit is not None and model_rate_rpm is not None:
            # The prediction of the spin model: back spin at the model rate.
            w = back_unit * model_rate_rpm * 2.0 * math.pi / 60.0
            around = _exp(w * (groups[f][0].t_s - first_rows[0][0])) @ first_rows[0][2]
        if tracker.anchor(groups[f], around):
            second = f
            break
    if second is None:
        return result(None, "few_orientations")
    rows = _flash_rotations(tracker.done)
    (t0, _, r0), (t1, _, r1) = rows[0], rows[1]
    cands = turn_candidates(_log(r1 @ r0.T), t1 - t0, st.rate_max_rpm)
    if not cands:
        # The rotation between the anchors needs more than ``rate_max_rpm`` (step 4).
        return result(None, "rate_too_high")
    omega = _select(cands, model_rate_rpm, u, back_unit)
    pending = [f for f in groups if f not in (anchor_flash, second)]
    if pending:
        workers = max(1, min(st.workers, 2 * len(pending)))
        if workers > 1:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                omega = _track(tracker, groups, pending, cands, omega, st, pool)
        else:
            omega = _track(tracker, groups, pending, cands, omega, st, None)
    done = tracker.done
    rs = [im.R for im in done]
    ts = [im.t_s for im in done]
    fl = [im.flash for im in done]
    # Step 4: the candidates of the number of turns. The base fit (from the spin of the
    # tracking) gives the rotation between the first two flashes; its other turns are the
    # candidates.
    base = fit_spin(rs, ts, fl, omega, st)
    if base is None:
        return result(None, "fit_failed")
    rows = _flash_rotations([done[i] for i in base.used])
    dt = rows[1][0] - rows[0][0]
    wrapped = _log(_exp(base.omega * dt))
    starts = turn_candidates(wrapped, dt, st.rate_max_rpm)
    if not starts:
        return result(None, "rate_too_high")
    fits: list[SpinFit] = []
    for w0 in starts:
        f2 = fit_spin(rs, ts, fl, w0, st)
        if f2 is not None and rate_rpm(f2.omega, u) <= st.rate_max_rpm * 1.05:
            fits.append(f2)
    if not fits:
        return result(None, "fit_failed")
    best = min(fits, key=lambda f: f.chi2)
    ok = [f for f in fits if f.chi2 <= best.chi2 + st.turns_chi2_margin]
    # Two starts can end in the same fit: count the different spins (1 RPM or more apart).
    distinct: list[SpinFit] = []
    for f in sorted(ok, key=lambda f: f.chi2):
        if all(_rpm_apart(f.omega, g.omega) > 1.0 for g in distinct):
            distinct.append(f)
    by_data = rate_rpm(best.omega, u)
    if model_rate_rpm is None and len(distinct) > 1:
        # Step 4: without a model rate, nothing selects the number of turns.
        return result(
            None,
            "turns_unknown",
            turns_by_data_rpm=by_data,
            turns_candidates=len(distinct),
        )
    chosen = min(ok, key=lambda f: _model_distance(f.omega, model_rate_rpm, u, back_unit))
    sel = rate_rpm(chosen.omega, u)
    residuals = {}
    for k, i in enumerate(chosen.used):
        residuals[done[i].index] = float(chosen.residual_deg[k])
    used = set(chosen.used)
    for i, im in enumerate(done):
        if i not in used:
            im.reason = "outlier"
    sigma_img = image_sigma_deg(chosen, st)
    spin = _spin_values(chosen, done, R_unit_fixture, u, level_sigma_deg, st, sigma_img)
    return result(
        spin,
        None,
        residuals=residuals,
        sigma_deg=sigma_img,
        turns_by_data_rpm=by_data,
        turns_selected_rpm=sel,
        turns_disagree=chosen is not best and _rpm_apart(chosen.omega, best.omega) > 1.0,
        turns_candidates=len(distinct),
        chi2_per_dof=chosen.chi2 / chosen.dof,
    )


def _rpm_apart(w1: np.ndarray, w2: np.ndarray) -> float:
    """The length of the difference of two spin vectors (RPM)."""
    return float(np.linalg.norm(np.asarray(w1) - np.asarray(w2))) * 60.0 / (2.0 * math.pi)


def image_sigma_deg(fit: SpinFit, st: SpinSettings) -> float:
    """The uncertainty of the orientation of one image of the fit (degrees, each axis; step 6):
    the scatter of the residuals of the fit, ``orientation_sigma_deg × sqrt(chi2 / dof)``, with
    ``orientation_sigma_deg`` as the lowest value. The same scale as the covariance of the
    fit."""
    ratio = fit.chi2 / fit.dof if fit.dof > 0 and math.isfinite(fit.chi2) else 1.0
    return st.orientation_sigma_deg * math.sqrt(max(1.0, ratio))


def _spin_values(
    fit: SpinFit,
    done: list[_Img],
    r_fix: np.ndarray,
    u_unit: np.ndarray | None,
    level_sigma_deg: float | None,
    st: SpinSettings,
    sigma_img_deg: float,
) -> SpinResult:
    """Steps 5 and 6 of the module text. ``sigma_img_deg``: the uncertainty of the orientation
    of one image (``image_sigma_deg``); the mean orientation of one flash gets the same value
    (the errors of the two cameras at one flash are not independent: no division by the
    square root of the number of images)."""
    r = np.asarray(r_fix, dtype=np.float64)
    w_t = r.T @ fit.omega
    cov_t = r.T @ fit.omega_cov @ r
    per_flash: dict[int, list[_Img]] = {}
    for i in fit.used:
        per_flash.setdefault(done[i].flash, []).append(done[i])
    orients = tuple(
        (
            f,
            ori.matrix_to_quat(mean_rotation([im.R for im in v])),
            sigma_img_deg,
        )
        for f, v in sorted(per_flash.items())
    )
    if u_unit is None:
        return SpinResult(
            method="none",
            omega_target_radps=w_t,
            orientations=orients,
            flashes_used=len(per_flash),
        )
    u = r.T @ u_unit
    rate = rate_rpm(w_t, u)
    eps = 1e-4
    g_rate = np.array([(rate_rpm(w_t + eps * e, u) - rate) / eps for e in np.eye(3)])
    rate_sigma = math.sqrt(max(float(g_rate @ cov_t @ g_rate), 0.0))
    axis = axis_sigma = None
    if rate >= st.axis_rate_min_rpm:
        axis = axis_deg(w_t, u)
        if axis is not None:
            g = []
            for e in np.eye(3):
                a2 = axis_deg(w_t + eps * e, u)
                d = 0.0 if a2 is None else (a2 - axis + 180.0) % 360.0 - 180.0
                g.append(d / eps)
            ga = np.array(g)
            fit_sigma = math.sqrt(max(float(ga @ cov_t @ ga), 0.0))
            axis_sigma = None if level_sigma_deg is None else math.hypot(fit_sigma, level_sigma_deg)
    return SpinResult(
        spin_rate_rpm=rate,
        spin_rate_sigma_rpm=rate_sigma,
        spin_axis_deg=axis,
        spin_axis_sigma_deg=axis_sigma,
        omega_target_radps=w_t,
        method="pattern",
        orientations=orients,
        flashes_used=len(per_flash),
    )


#: The lock of ``warm_up``.
_warm_lock = threading.Lock()


def warm_up(pattern: MarkPattern | None = None) -> float:
    """Make the data of the spin step that is the same for each shot: the mark fields of the
    pattern at each level of the search (``orientation.SIGMAS_DEG``, ``pattern.mark_field``)
    and the grid of the search of all orientations (``orientation.so3_grid``). The caches are
    of the process (LRU caches). Returns the seconds of this call: almost 0 when the data is
    in the caches.

    It does not remember itself that the data was made: under the lock it calls the cached
    functions each time. A call for data that is in the cache costs almost nothing, and data
    that a cache removed (for example after many patterns) is made again.

    The capture app calls it in its own thread when the ball type of the session is marked
    (``flopshot.core.analysis.LiveAnalysis.ball_type``), thus the first marked shot does not
    make the data. ``measure_spin`` calls it too: a shot that comes while the warm-up runs waits
    for its end and does not make the same data a second time. Thread safe."""
    pat = pattern or load_pattern()
    with _warm_lock:
        t0 = time.perf_counter()
        for sigma in ori.SIGMAS_DEG:
            mark_field(pat, sigma)
        ori.so3_grid(ori.GRID_SIZE)
        return time.perf_counter() - t0


def is_marked(ball: object) -> bool:
    """True for a ball type with the marking pattern (``MARKED_BALL_TYPES``)."""
    return isinstance(ball, str) and ball in MARKED_BALL_TYPES


__all__ = [
    "IMAGE_REASONS",
    "MARKED_BALL_TYPES",
    "SPIN_REASONS",
    "SPIN_VERSION",
    "ImageOrientation",
    "SpinFit",
    "SpinMeasurement",
    "SpinSettings",
    "axis_deg",
    "fit_spin",
    "image_check",
    "is_marked",
    "mean_rotation",
    "measure_spin",
    "rate_rpm",
    "turn_candidates",
    "warm_up",
]
