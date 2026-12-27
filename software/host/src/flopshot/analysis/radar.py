"""The club speed and the ball speed from the side radar (vision-design.md section 8.10).
Task V6-T3 (issue #96).

The side radar (RFbeam K-LC2, 24 GHz, outputs I and Q) looks across the path of the club and the
ball. The record has its samples (shot record format, section 5.5): ``radar.npy``, column 0 = Q,
column 1 = I, 24-bit values, 48 kHz, row k at ``first_us + k x 1e6 / fs``.

The method (section 8.10):

1. ``z = (Q + jI) / 2^23``, minus one DC value for the record (the mean of the usable samples).
   The method uses ``|f|``: the sign convention of the module is not documented.
2. The samples near each flash are not used: from ``blank_before_flash_us`` before the start to
   ``blank_after_flash_us`` after the end (hardware interface, section 6). Samples that are 0 in
   the two channels (missing data, shot record format section 5.5) are not used either.
3. A short-time spectrum: Hann window, ``window_samples`` long, every ``hop_samples``, zero-padded
   to ``fft_size``. A window with one sample that is not used is dropped.
4. In each window: the peaks of the power spectrum ``peak_snr_min_db`` or more above the median
   (the noise floor), at ``|f| >= frequency_min_hz``, refined by a parabola on the log power. Of
   the peaks that are at most ``rival_level_db`` below the strongest peak, the point of the track
   is the one with the largest ``|f|``: the fastest strong reflector (after the impact the ball is
   faster than the club; before it the club head is faster than the hands).
5. The club track has the windows from ``T - club_track_us`` to the hint, with T the start of the
   blanked interval of the impact (if the hint is in one; else the hint). The ball track has the
   windows from the hint to ``hint + ball_track_us``. Without a hint, the split is the middle of
   the longest blanked interval inside the data (the flash sequence is around the impact), and T
   is the start of that interval; without such an interval, the split (and T) is the time of the
   smallest ``|f|`` near the strongest window. Of each track, the fit uses the longest run in
   which ``|f|`` changes by ``track_jump_hz`` or less from one point to the next (one isolated
   spike is removed first).
6. The "pass-by" model of a point that moves on a straight line at the speed ``V`` and passes the
   radar at the smallest distance ``d`` at the time ``t0``:
   ``|f(t)| = (2 / lambda) V^2 |t - t0| / sqrt(d^2 + V^2 (t - t0)^2)``.
   A grid gives the start; a Levenberg-Marquardt fit gives ``V``, ``t0`` and ``d``. One round
   removes the points with a residual of more than ``outlier_mad_factor`` x the robust spread.
   ``V`` is the full speed: this is the correction for the direction of the radar (issue #96).
   It needs no mounting position of the radar. The ball is then fitted again with the drag of the
   flight model (``drag_k_per_m``) from the hint on: its ``V`` is the speed at the launch.
   ``RadarTrack.time_us`` is the mean time of the data.
7. A track is rejected (the speed is ``None``, with a reason) for: fewer than ``track_points_min``
   points; a relative change of ``|f|`` (10th to 90th percentile) less than
   ``track_change_min``; a fit that is not finite; ``d`` outside the distance range; ``t0`` more
   than ``t0_window_us`` from the hint; a residual RMS more than ``residual_max_hz``. A ball
   speed less than ``ball_club_ratio_min`` x the club speed (``slower_than_club``), or a ball
   track on the pass-by line of the club (``club_line``), is the club after the impact (a
   practice swing, or the ball out of the beam).
8. ``sigma_V``: the fit covariance x the residual variance x ``window_samples / hop_samples``
   (the windows overlap, thus the residuals are correlated), combined in quadrature with
   ``speed_floor_fraction`` x ``V`` and, for the club, ``club_model_fraction`` x ``V`` (the
   arc of the club head is not a straight line: the radar club speed is a sanity check).

``radar_input(record)`` makes the ``RadarValues`` of a record (section 6.4). It never raises on
bad data. It is a pure function of the record: no file, no clock (section 12.1).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal

import numpy as np

from flopshot.analysis.associate import record_flashes
from flopshot.analysis.levenberg import Normal, Rules, Step, minimise
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import RadarValues

if TYPE_CHECKING:
    from flopshot.storage.model import ShotRecord

log = logging.getLogger(__name__)

RADAR_VERSION = "1.0.0"

#: Speed of light (m/s).
SPEED_OF_LIGHT_MPS = 299_792_458.0
#: Full scale of the 24-bit converter (shot record format, section 5.5).
FULL_SCALE = float(2**23)
#: The width (us) used for a flash time of the controller record that has no width in the
#: flashes of the frames: more than the hardware limit of one flash (47 us, hardware
#: specifications section 3.3). Thus the blanking is never too short.
FALLBACK_WIDTH_US = 50.0

RejectReason = Literal[
    "no_data",
    "few_points",
    "no_change",
    "distance",
    "residual",
    "t0",
    "non_finite",
    "slower_than_club",
    "club_line",
]

#: The drag constant of the analysis (``AnalysisSettings.drag_k_per_m``, the flight model of
#: ``flopshot.synth.flight``).
_DRAG_K_PER_M = AnalysisSettings().drag_k_per_m


@dataclass(frozen=True, slots=True)
class RadarSettings:
    """The thresholds of the radar method (section 8.10). First values. Not part of
    ``settings_version``: ``RADAR_VERSION`` changes with them."""

    #: c / 24.125 GHz, the middle of the 24.000 to 24.250 GHz band of the K-LC2. The VCO pin has
    #: no tuning voltage, so the real frequency is not known better than this band (+/- 0.5 %).
    wavelength_m: float = SPEED_OF_LIGHT_MPS / 24.125e9
    blank_before_flash_us: float = 20.0
    #: Hardware interface section 6: "Ignore the radar data from the start of each flash to
    #: approximately 1.5 milliseconds after the flash."
    blank_after_flash_us: float = 1500.0
    window_samples: int = 96  # 2 ms at 48 kHz, Hann
    hop_samples: int = 12
    fft_size: int = 1024
    peak_snr_min_db: float = 12.0
    track_points_min: int = 8
    track_change_min: float = 0.10  # relative change of |f| over the track
    residual_max_hz: float = 250.0
    distance_min_m: float = 0.25
    distance_max_m: float = 1.5
    #: t0 within this of the impact hint. In the documented placement the radar is 0.18 m to
    #: 0.23 m ahead of the ball along the target line (section 8.10): a ball at 30 m/s passes it
    #: 6 ms to 8 ms after the impact, a club track extrapolates to a similar time.
    t0_window_us: float = 12000.0
    #: 1.0 m / 343 m/s (core.config MIC_DISTANCE_M). The microphone on the board, also in the
    #: synthetic sets, is about 0.5 m to 0.7 m from the ball (1.5 ms to 2.0 ms): the hint is then
    #: up to 1.5 ms early. This is small against t0_window_us, and
    #: the club track counts back from the blanked flashes (section 8.10).
    sound_delay_hint_us: float = 2915.0
    club_track_us: float = 20000.0  # club track: hint - this .. hint
    ball_track_us: float = 40000.0  # ball track: hint .. hint + this
    speed_floor_fraction: float = 0.01
    #: Additions to the contract of task V6-T3 (section 8.10):
    #: Peaks below this |f| are not used: the static reflectors and the high-pass filter of the
    #: amplifier (16 Hz) are near 0 Hz. 300 Hz is 1.9 m/s.
    frequency_min_hz: float = 300.0
    #: A peak more than this below the strongest peak of its window is not a track point (the
    #: Hann side lobes are at -31 dB).
    rival_level_db: float = 25.0
    #: The outlier round of the fit: a point with a residual of more than this x 1.4826 x the
    #: median absolute residual is removed (one round).
    outlier_mad_factor: float = 4.0
    #: A change of |f| of more than this from one track point to the next starts a new run; the
    #: fit uses the longest run. The pass-by model changes by less than 450 Hz in one hop at
    #: 75 m/s and 0.5 m, even at t0.
    track_jump_hz: float = 1000.0
    #: The uncertainty of the straight-line model for the club head on its arc, as a fraction of
    #: the speed. Decision of the main session (review of pull request #212): the radar club
    #: speed is a sanity check. The bias of the straight-line model depends on the swing (-6.8 %
    #: to +2.5 % for the swing models of the review, section 8.10). Combined in quadrature with
    #: the fit and the floor.
    club_model_fraction: float = 0.05
    #: A ball track slower than this x the club speed of the radar is the club after the impact
    #: (a practice swing without a ball, or the ball out of the beam), not the ball.
    ball_club_ratio_min: float = 1.1
    #: A ball track on the pass-by line of the club is the club after the impact: t0 within
    #: ``club_line_t0_us``, d within ``club_line_distance_m`` and the speed within
    #: ``club_line_speed_fraction`` of the club track.
    club_line_t0_us: float = 1000.0
    club_line_distance_m: float = 0.05
    club_line_speed_fraction: float = 0.15
    #: The drag constant of the ball (``a = -k |v| v``, 1/m): the value of the flight model of
    #: the repo (``AnalysisSettings.drag_k_per_m``). The ball fit has this drag from the hint
    #: on, thus the ball speed is the speed at the launch. 0 removes the drag (the ball speed is
    #: then a mean speed over the track).
    drag_k_per_m: float = _DRAG_K_PER_M


@dataclass(frozen=True, slots=True)
class RadarTrack:
    """The result of one track (club or ball)."""

    kind: Literal["club", "ball"]
    speed_mps: float | None
    speed_sigma_mps: float | None
    t0_us: float | None
    distance_m: float | None
    points: int
    change: float | None
    residual_hz: float | None
    reason: RejectReason | None
    #: The mean time (controller us) of the track points of the fit: the data of the value. For
    #: the ball, ``speed_mps`` is the speed at the hint (the launch, from the drag model) and
    #: ``measured_speed_mps`` the speed at ``time_us``. For the club the two are equal (no drag).
    time_us: float | None = None
    measured_speed_mps: float | None = None


@dataclass(frozen=True, slots=True)
class RadarSpeeds:
    """The radar values and the details of the two tracks."""

    values: RadarValues
    club: RadarTrack
    ball: RadarTrack
    impact_hint_us: float | None


# ---------------------------------------------------------------- spectrum and track points


def _empty(kind: Literal["club", "ball"], reason: RejectReason, points: int = 0) -> RadarTrack:
    return RadarTrack(kind, None, None, None, None, points, None, None, reason)


def _no_result(reason: RejectReason, hint: float | None) -> RadarSpeeds:
    return RadarSpeeds(RadarValues(), _empty("club", reason), _empty("ball", reason), hint)


def _usable(samples: np.ndarray, fs: float, first_us: float, flashes, s: RadarSettings):
    """The mask of the samples that the method uses (method steps 2)."""
    n = samples.shape[0]
    ok = ~((samples[:, 0] == 0) & (samples[:, 1] == 0))
    step_us = 1e6 / fs
    for start, width in flashes:
        lo = (start - s.blank_before_flash_us - first_us) / step_us
        hi = (start + width + s.blank_after_flash_us - first_us) / step_us
        i0 = max(0, math.ceil(lo))
        i1 = min(n - 1, math.floor(hi))
        if i1 >= i0:
            ok[i0 : i1 + 1] = False
    return ok


def _taper(w: int) -> np.ndarray:
    """The window of the short-time spectrum (Hann)."""
    return np.hanning(w)


def _track_points(
    z: np.ndarray,
    ok: np.ndarray,
    fs: float,
    first_us: float,
    t_lo_us: float,
    t_hi_us: float,
    s: RadarSettings,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The time (us), ``|f|`` (Hz) and power (dB) of the track point of each usable window whose
    centre is in [t_lo_us, t_hi_us) (method steps 3 and 4)."""
    w, hop, nfft = s.window_samples, s.hop_samples, s.fft_size
    n = z.shape[0]
    empty = (np.zeros(0), np.zeros(0), np.zeros(0))
    if n < w or w < 4 or hop < 1 or nfft < w:
        return empty
    step_us = 1e6 / fs
    half = (w - 1) / 2.0
    k_lo = max(0, math.ceil((t_lo_us - first_us) / step_us - half))
    k_hi = min(n - w, math.floor((t_hi_us - first_us) / step_us - half))
    if k_hi < k_lo:
        return empty
    starts = np.arange(k_lo, k_hi + 1, hop)
    centres = first_us + (starts + half) * step_us
    starts = starts[centres < t_hi_us]
    centres = centres[centres < t_hi_us]
    bad = np.concatenate([[0], np.cumsum(~ok)])
    good = (bad[starts + w] - bad[starts]) == 0
    starts, centres = starts[good], centres[good]
    if starts.size == 0:
        return empty
    seg = z[starts[:, None] + np.arange(w)[None, :]]
    spec = np.fft.fft(seg * _taper(w)[None, :], n=nfft, axis=1)
    power = spec.real**2 + spec.imag**2
    freqs = np.fft.fftfreq(nfft, d=1.0 / fs)
    floor = np.partition(power, nfft // 2, axis=1)[:, nfft // 2]  # the median
    # Local maxima (the spectrum is circular: bin 0 follows bin nfft - 1).
    ext = np.concatenate([power[:, -1:], power, power[:, :1]], axis=1)
    peaks = (power > ext[:, :-2]) & (power >= ext[:, 2:])
    peaks &= power >= (floor * 10.0 ** (s.peak_snr_min_db / 10.0))[:, None]
    peaks &= (np.abs(freqs) >= s.frequency_min_hz)[None, :]
    rows = np.nonzero(peaks.any(axis=1))[0]
    if rows.size == 0:
        return empty
    peaks, power, ext = peaks[rows], power[rows], ext[rows]
    top = np.where(peaks, power, 0.0).max(axis=1)
    rival = peaks & (power >= (top * 10.0 ** (-s.rival_level_db / 10.0))[:, None])
    j = np.where(rival, np.abs(freqs)[None, :], -1.0).argmax(axis=1)
    pick = np.arange(rows.size)
    # Parabola on the log power: the offset of the true peak from the bin, in bins.
    a = np.log10(np.maximum(ext[pick, j], 1e-300))
    b = np.log10(np.maximum(power[pick, j], 1e-300))
    c = np.log10(np.maximum(ext[pick, j + 2], 1e-300))
    den = a - 2.0 * b + c
    with np.errstate(divide="ignore", invalid="ignore"):
        delta = np.where(den < 0.0, 0.5 * (a - c) / den, 0.0)
    f = freqs[j] + np.clip(delta, -0.5, 0.5) * fs / nfft
    return centres[rows], np.abs(f), 10.0 * b


def _longest_run(t_us: np.ndarray, f: np.ndarray, jump_hz: float) -> tuple[np.ndarray, np.ndarray]:
    """The longest run of points (in count) in which ``|f|`` changes by ``jump_hz`` or less from
    one point to the next. A jump is a change of the reflector (for example the ball becomes too
    weak and the club follow-through is the fastest strong peak)."""
    if t_us.size < 2:
        return t_us, f
    if t_us.size >= 3:
        # One point that jumps away and back is removed first (a spike, not a new reflector).
        d_prev = np.abs(f[1:-1] - f[:-2])
        d_next = np.abs(f[1:-1] - f[2:])
        d_over = np.abs(f[2:] - f[:-2])
        spike = (d_prev > jump_hz) & (d_next > jump_hz) & (d_over <= jump_hz)
        keep = np.concatenate([[True], ~spike, [True]])
        t_us, f = t_us[keep], f[keep]
    cut = np.nonzero(np.abs(np.diff(f)) > jump_hz)[0] + 1
    bounds = np.concatenate([[0], cut, [t_us.size]])
    i = int(np.argmax(np.diff(bounds)))
    return t_us[bounds[i] : bounds[i + 1]], f[bounds[i] : bounds[i + 1]]


# ---------------------------------------------------------------- the pass-by fit


def _model(
    params: np.ndarray, t_s: np.ndarray, k: float, drag: float = 0.0
) -> tuple[np.ndarray, np.ndarray]:
    """|f| of the pass-by model and its Jacobian against (V, t0, d). ``k`` = 2 / lambda.

    With ``drag`` (1/m) > 0, the point slows down by ``dv/dt = -drag v^2`` from the time 0 (the
    hint, at the launch): V is the speed at the time 0, the path length is
    ``ln(1 + drag V t) / drag`` and the speed ``V / (1 + drag V t)``. The Jacobian is then
    numeric (central differences)."""
    if drag > 0.0:
        g = _drag_model(params, t_s, k, drag)
        jac = np.empty((t_s.size, 3))
        for j, h in enumerate((1e-5 * max(abs(params[0]), 1.0), 1e-7, 1e-6)):
            dp = np.zeros(3)
            dp[j] = h
            jac[:, j] = (
                _drag_model(params + dp, t_s, k, drag) - _drag_model(params - dp, t_s, k, drag)
            ) / (2.0 * h)
        return g, jac
    v, t0, d = params
    tau = t_s - t0
    den = np.sqrt(d * d + v * v * tau * tau)
    den3 = den**3
    g = k * v * v * np.abs(tau) / den
    jac = np.empty((t_s.size, 3))
    jac[:, 0] = k * np.abs(tau) * v * (2.0 * d * d + v * v * tau * tau) / den3
    jac[:, 1] = -k * v * v * np.sign(tau) * d * d / den3
    jac[:, 2] = -k * v * v * np.abs(tau) * d / den3
    return g, jac


def _drag_model(params: np.ndarray, t_s: np.ndarray, k: float, drag: float) -> np.ndarray:
    """|f| of the pass-by model with drag (see ``_model``)."""
    v, t0, d = params

    def path(t: np.ndarray) -> np.ndarray:
        t = np.asarray(t, dtype=float)
        pos = np.maximum(t, 0.0)
        return np.log1p(drag * v * pos) / drag + v * np.minimum(t, 0.0)

    x = path(t_s) - path(np.array([t0]))[0]
    speed = v / (1.0 + drag * v * np.maximum(t_s, 0.0))
    return k * speed * np.abs(x) / np.sqrt(d * d + x * x)


def _start(t_s: np.ndarray, f: np.ndarray, k: float, s: RadarSettings) -> np.ndarray:
    """The grid start of the fit: the smallest sum of squares over V, t0 and d."""
    f_top = float(np.max(f))
    vs = (f_top / k) * np.array([1.0, 1.03, 1.08, 1.18, 1.35, 1.6, 2.0])
    span = s.t0_window_us * 1e-6
    t0s = np.linspace(-span, span, 25)
    ds = np.array([0.3, 0.45, 0.65, 0.9, 1.3])
    if t_s.size > 40:
        step = int(math.ceil(t_s.size / 40))
        t_s, f = t_s[::step], f[::step]
    vv, tt, dd = np.meshgrid(vs, t0s, ds, indexing="ij")
    vv, tt, dd = vv.ravel()[:, None], tt.ravel()[:, None], dd.ravel()[:, None]
    tau = t_s[None, :] - tt
    g = k * vv * vv * np.abs(tau) / np.sqrt(dd * dd + vv * vv * tau * tau)
    sse = ((g - f[None, :]) ** 2).sum(axis=1)
    i = int(np.argmin(sse))
    return np.array([vv[i, 0], tt[i, 0], dd[i, 0]])


_RULES = Rules(
    iterations=100,
    trials=12,
    lam_start=1e-3,
    lam_min=1e-12,
    accept="<",
    singular="damp",
)


def _levenberg(params: np.ndarray, t_s: np.ndarray, f: np.ndarray, k: float, drag: float = 0.0):
    """Levenberg-Marquardt with the Marquardt scaling (``analysis.levenberg``). Returns the
    parameters, the residuals and the Jacobian at the end."""

    # The state of the fit: the residuals, the Jacobian and the cost.
    def state_at(q: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
        g, jac = _model(q, t_s, k, drag)
        r = f - g
        return r, jac, float(r @ r)

    def linearise(_q: np.ndarray, state: tuple[np.ndarray, np.ndarray, float]) -> Normal:
        r, jac, cost = state
        jtj = jac.T @ jac
        return Normal(jtj, jac.T @ r, np.maximum(np.diag(jtj), 1e-12), cost)

    def trial(q: np.ndarray) -> tuple[float, tuple[np.ndarray, np.ndarray, float]] | None:
        q[0], q[2] = abs(q[0]), abs(q[2])
        if not (q[0] < 1000.0 and 1e-3 < q[2] < 10.0 and abs(q[1]) < 1.0):
            return None  # outside every physical case: a shorter step
        state = state_at(q)
        return state[2], state

    def finished(s: Step) -> str | None:
        small = s.cost_before - s.cost < 1e-12 * max(s.cost_before, 1e-30)
        return "converged" if small else None

    p = params.astype(float)
    fit = minimise(p, state_at(p), linearise, trial, finished, _RULES)
    r, jac, _ = fit.state
    return fit.p, r, jac


def _fit_track(
    kind: Literal["club", "ball"],
    t_us: np.ndarray,
    f: np.ndarray,
    hint_us: float,
    s: RadarSettings,
) -> RadarTrack:
    """The pass-by fit of one track and its gates (method steps 6 to 8)."""
    t_us, f = _longest_run(t_us, f, s.track_jump_hz)
    n = int(t_us.size)
    if n == 0:
        return _empty(kind, "no_data")
    if n < s.track_points_min:
        return _empty(kind, "few_points", n)
    p10, p90 = np.percentile(f, [10.0, 90.0])
    change = float((p90 - p10) / p90) if p90 > 0.0 else 0.0
    if change < s.track_change_min:
        return RadarTrack(kind, None, None, None, None, n, change, None, "no_change")
    k = 2.0 / s.wavelength_m
    t_s = (t_us - hint_us) * 1e-6
    drag = max(s.drag_k_per_m, 0.0) if kind == "ball" else 0.0
    try:
        p, r, jac = _levenberg(_start(t_s, f, k, s), t_s, f, k)
        mad = float(np.median(np.abs(r - np.median(r))))
        keep = np.abs(r) <= s.outlier_mad_factor * 1.4826 * max(mad, 1e-9)
        if not keep.all() and int(keep.sum()) >= s.track_points_min:
            t_s, f = t_s[keep], f[keep]
            p, r, jac = _levenberg(p, t_s, f, k)
        if drag > 0.0:
            # The ball: the same fit with the drag of the flight model; V is then the speed
            # at the hint (the launch), not a mean speed over the track.
            p, r, jac = _levenberg(p, t_s, f, k, drag)
        m = int(t_s.size)
        dof = max(m - 3, 1)
        res_var = float(r @ r) / dof
        cov = np.linalg.inv(jac.T @ jac) * res_var * (s.window_samples / s.hop_samples)
    except (np.linalg.LinAlgError, FloatingPointError, ValueError):
        return RadarTrack(kind, None, None, None, None, n, change, None, "non_finite")
    v, t0, d = (float(x) for x in p)
    residual = math.sqrt(float(r @ r) / m)
    sigma_fit = math.sqrt(cov[0, 0]) if cov[0, 0] >= 0.0 else math.nan
    values = (v, t0, d, residual, sigma_fit)
    t0_us = hint_us + t0 * 1e6
    if not all(math.isfinite(x) for x in values) or v <= 0.0:
        return RadarTrack(kind, None, None, None, None, m, change, None, "non_finite")
    t_mean = float(np.mean(t_s))
    time_us = hint_us + t_mean * 1e6
    # The speed at the mean time of the points (with drag: slower than V at the launch).
    measured = v / (1.0 + drag * v * max(t_mean, 0.0))
    model = s.club_model_fraction if kind == "club" else 0.0
    sigma = math.sqrt(sigma_fit**2 + (s.speed_floor_fraction * v) ** 2 + (model * v) ** 2)
    out = RadarTrack(kind, v, sigma, t0_us, d, m, change, residual, None, time_us, measured)
    if not s.distance_min_m <= d <= s.distance_max_m:
        return replace(out, speed_mps=None, speed_sigma_mps=None, reason="distance")
    if abs(t0_us - hint_us) > s.t0_window_us:
        return replace(out, speed_mps=None, speed_sigma_mps=None, reason="t0")
    if residual > s.residual_max_hz:
        return replace(out, speed_mps=None, speed_sigma_mps=None, reason="residual")
    return out


def _not_the_club(ball: RadarTrack, club: RadarTrack, s: RadarSettings) -> RadarTrack:
    """The ball track, or no ball value if the track is the club after the impact (a practice
    swing without a ball, or a ball out of the beam). The ratio test uses the ball speed at the
    launch; the line test uses the speeds of the data (``measured_speed_mps``)."""
    vb, vc = ball.measured_speed_mps, club.measured_speed_mps
    if ball.speed_mps is None or club.speed_mps is None or vb is None or vc is None:
        return ball
    if ball.speed_mps < s.ball_club_ratio_min * club.speed_mps:
        return replace(ball, speed_mps=None, speed_sigma_mps=None, reason="slower_than_club")
    same_line = (
        ball.t0_us is not None
        and club.t0_us is not None
        and ball.distance_m is not None
        and club.distance_m is not None
        and abs(ball.t0_us - club.t0_us) <= s.club_line_t0_us
        and abs(ball.distance_m - club.distance_m) <= s.club_line_distance_m
        and abs(vb / vc - 1.0) <= s.club_line_speed_fraction
    )
    if same_line:
        return replace(ball, speed_mps=None, speed_sigma_mps=None, reason="club_line")
    return ball


def _split(
    t_us: np.ndarray,
    f: np.ndarray,
    p_db: np.ndarray,
    gaps: Sequence[tuple[float, float]],
    s: RadarSettings,
    window_us: float,
) -> tuple[float, float] | None:
    """Without a hint (method step 5): the split and the time from which the club track counts
    back ``club_track_us``. With flashes, the impact is in the flash sequence: the split is the
    middle of the longest interval without a usable window inside the data, and the club track
    counts back from the start of that interval. Else the split is the time of the smallest
    |f| within the ball track time of the strongest window."""
    inner = [(lo, hi) for lo, hi in gaps if hi - lo >= window_us]
    if inner:
        lo, hi = max(inner, key=lambda g: g[1] - g[0])
        return 0.5 * (lo + hi), lo
    if t_us.size == 0:
        return None
    t_top = float(t_us[int(np.argmax(p_db))])
    near = (t_us >= t_top - s.ball_track_us) & (t_us <= t_top + s.ball_track_us)
    split = float(t_us[int(np.argmin(np.where(near, f, np.inf)))])
    return split, split


def _gaps(ok: np.ndarray, fs: float, first_us: float, window: int) -> list[tuple[float, float]]:
    """The intervals (us) inside the data (not at its start or end) in which no window is
    usable: the runs of unused samples, joined when the usable samples between two runs are
    fewer than one window."""
    bad = np.concatenate([[False], ~ok, [False]]).astype(np.int8)
    edges = np.diff(bad)
    runs = list(zip(np.nonzero(edges == 1)[0], np.nonzero(edges == -1)[0], strict=True))
    joined: list[list[int]] = []
    for a, b in runs:  # samples a .. b-1 are not used
        if joined and a - joined[-1][1] < window:
            joined[-1][1] = b
        else:
            joined.append([a, b])
    step = 1e6 / fs
    n = ok.size
    return [
        (first_us + a * step, first_us + (b - 1) * step)
        for a, b in joined
        if a >= window and b <= n - window
    ]


# ---------------------------------------------------------------- the public functions


def radar_speeds(
    samples: np.ndarray,
    fs: float,
    first_us: float,
    flashes: Sequence[tuple[float, float]],
    impact_hint_us: float | None,
    settings: RadarSettings | None = None,
) -> RadarSpeeds:
    """The club speed and the ball speed of one record (section 8.10).

    ``samples``: (n, 2), column 0 = Q, column 1 = I, the converter values. ``flashes``: (start_us,
    width_us) of each flash. ``impact_hint_us``: the impact time from the microphone, or
    ``None`` (then the split of method step 5). A failure is a result, not an exception.
    """
    s = settings or RadarSettings()
    hint = impact_hint_us
    try:
        arr = np.asarray(samples)
        fs = float(fs)
        first_us = float(first_us)
        if hint is not None:
            hint = float(hint)
            if not math.isfinite(hint):
                hint = None
        ok_shape = arr.ndim == 2 and arr.shape[1] == 2 and arr.shape[0] >= s.window_samples
        if not (ok_shape and math.isfinite(fs) and fs > 0.0 and math.isfinite(first_us)):
            return _no_result("no_data", hint)
        data = arr.astype(np.float64)
        if not np.isfinite(data).all():
            return _no_result("no_data", hint)
        blanks = [
            (float(a), float(b))
            for a, b in flashes
            if math.isfinite(float(a)) and math.isfinite(float(b))
        ]
    except (TypeError, ValueError):
        return _no_result("no_data", None if hint is None else hint)
    z = (data[:, 0] + 1j * data[:, 1]) / FULL_SCALE
    ok = _usable(data, fs, first_us, blanks, s)
    if ok.any():
        # One DC value for the record (the offsets of the converter and the static
        # reflectors). The mean of each 2 ms window would also remove part of a slow Doppler
        # tone: it moved the peaks below about 1.2 kHz (review of pull request #212).
        z = z - z[ok].mean()
    if hint is None:
        window_us = s.window_samples * 1e6 / fs
        gaps = _gaps(ok, fs, first_us, s.window_samples)
        if any(hi - lo >= window_us for lo, hi in gaps):
            t_all = f_all = p_all = np.zeros(0)  # the split is in a gap: no spectrum needed
        else:
            end_us = first_us + data.shape[0] * 1e6 / fs
            t_all, f_all, p_all = _track_points(z, ok, fs, first_us, first_us, end_us, s)
        found = _split(t_all, f_all, p_all, gaps, s, window_us)
        if found is None:
            return _no_result("no_data", None)
        hint, club_end = found
    else:
        # The club track counts back from the start of the blanked interval of the impact, if
        # the hint is in one: thus it has the same data with and without a hint.
        window_us = s.window_samples * 1e6 / fs
        club_end = hint
        for lo, hi in _gaps(ok, fs, first_us, s.window_samples):
            if hi - lo >= window_us and lo <= hint <= hi:
                club_end = lo
    tc, fc, _ = _track_points(z, ok, fs, first_us, club_end - s.club_track_us, hint, s)
    tb, fb, _ = _track_points(z, ok, fs, first_us, hint, hint + s.ball_track_us, s)
    club = _fit_track("club", tc, fc, hint, s)
    ball = _fit_track("ball", tb, fb, hint, s)
    ball = _not_the_club(ball, club, s)
    values = RadarValues(
        club_speed_mps=club.speed_mps,
        club_speed_sigma_mps=club.speed_sigma_mps,
        ball_speed_mps=ball.speed_mps,
        ball_speed_sigma_mps=ball.speed_sigma_mps,
    )
    return RadarSpeeds(values, club, ball, hint)


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    v = float(value)
    return v if math.isfinite(v) else None


def _record_blanks(record: ShotRecord) -> list[tuple[float, float]]:
    """The flashes of the record as (start_us, width_us): ``record_flashes`` (the frames), and
    also each time of ``flash_us``, ``frame_flash_us`` and ``club_flash_us`` of the controller
    record that the frames do not have (a missing frame must not remove a blank). The club flashes
    (controller link 13) come before the impact, where the club speed is measured. A window needs
    ``window_samples`` (2 ms) of free data: club flashes less than approximately 3.5 ms apart
    leave no window between them, and the club speed then comes only from the data around them."""
    out = [(float(f.start_us), float(f.width_us)) for f in record_flashes(record)]
    width = max((w for _, w in out), default=FALLBACK_WIDTH_US)
    known = {round(a) for a, _ in out}
    rec = record.controller_record if isinstance(record.controller_record, Mapping) else {}
    lists = [rec.get("flash_us"), rec.get("club_flash_us")]
    frame_lists = rec.get("frame_flash_us")
    if isinstance(frame_lists, list):
        lists.extend(frame_lists)
    for values in lists:
        if not isinstance(values, list):
            continue
        for v in values:
            t = _finite(v)
            if t is not None and round(t) not in known:
                out.append((t, width))
                known.add(round(t))
    return out


def radar_input(record: ShotRecord, settings: RadarSettings | None = None) -> RadarValues | None:
    """The ``RadarValues`` of a record (``AnalysisInput.radar``, section 6.4), or ``None``.

    ``None`` if the radar status of the record is not ``"ok"`` (``"incomplete"`` included: the
    lost rows are 0 and the times are possibly wrong), if ``missing`` is not 0, or if the
    samples, ``fs`` or ``first_us`` are missing. Else a ``RadarValues``; a rejected value is
    ``None``. The hint is ``mic_us - sound_delay_hint_us``. Without ``mic_us``, or if
    ``mic_blank_us`` is before ``mic_us`` (the time of the microphone is possibly late), the
    split of the data is the hint, and it must be after ``radar_us`` (the radar detection is
    before the impact). It never raises on bad data.
    """
    s = settings or RadarSettings()
    try:
        radar = record.radar
        if radar is None or radar.status != "ok":
            return None
        fs, first_us = _finite(radar.fs), _finite(radar.first_us)
        missing = _finite(radar.missing)
        samples = radar.samples
        if samples is None or fs is None or first_us is None:
            return None
        if missing is not None and missing != 0:
            return None
        rec = record.controller_record if isinstance(record.controller_record, Mapping) else {}
        mic_us = _finite(rec.get("mic_us"))
        radar_us = _finite(rec.get("radar_us"))
        blank_us = _finite(rec.get("mic_blank_us"))
        if blank_us is not None and mic_us is not None and blank_us < mic_us:
            # Firmware 0.6.0 ignored an edge near a flash before mic_us: the impact sound
            # possibly started in a blanked interval, and mic_us is possibly late (section 8.6).
            mic_us = None
        hint = None if mic_us is None else mic_us - s.sound_delay_hint_us
        result = radar_speeds(samples, fs, first_us, _record_blanks(record), hint, s)
        if hint is None and radar_us is not None:
            split = result.impact_hint_us
            if split is None or split < radar_us:
                return RadarValues()
        return result.values
    except Exception:  # noqa: BLE001 - the analysis runs live: bad data gives no radar values
        log.warning(
            "record %s: the radar values failed", getattr(record, "number", "?"), exc_info=True
        )
        return None


__all__ = [
    "RADAR_VERSION",
    "RadarSettings",
    "RadarSpeeds",
    "RadarTrack",
    "radar_input",
    "radar_speeds",
]
