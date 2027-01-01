"""The club speed from the side radar (vision-design.md section 8.10). Issues #96 and #627.

The side radar (RFbeam K-LC2, 24 GHz, outputs I and Q) looks across the path of the club. The
record has its samples (shot record format, section 5.5): ``radar.npy``, column 0 = Q, column 1 =
I, 24-bit values, 48 kHz, row k at ``first_us + k x 1e6 / fs``.

The method (section 8.10):

1. ``z = (Q + jI) / 2^23``, minus one DC value (the mean of the usable samples). A point that comes
   nearer has a negative frequency (measured on real shots, issue #516), or a positive one if the
   firmware setting ``radar_direction`` of the record is 1.
2. The samples near each flash are not used: from ``blank_before_flash_us`` before the start to
   ``blank_after_flash_us`` after the end. Samples that are 0 in the two channels (missing data)
   are not used. A window with one such sample is dropped.
3. A short-time spectrum with the sign of the frequency. The peaks of each window, with their
   power above the noise floor of the window.
4. The model: a club head on an arc (radius and plane are constants of ``RadarSettings``) that is
   at the ball at the time ``t0`` with the speed ``V``. The position of the ball relative to the
   radar is given (``RadarGeometry``), not fitted: the radar data alone does not separate the
   speed from the distance. Thus only ``V`` and ``t0`` are free.
5. The search: for each ``V`` and ``t0`` of a grid, the sum of the power (dB) of the peaks on the
   line that the model gives, on the two sides of the pass. The largest sum is the strongest
   continuous trace. A weaker trace at two times the speed (a second reflection) loses.
6. A least-squares fit of ``V`` and ``t0`` with the peaks on that line.
7. The checks: see ``RejectReason``. ``sigma``: the fit, and ``speed_sigma_fraction`` x ``V``. That
   fraction comes from the comparison with the club speed of the images on real shots. Without a
   position of the ball from the images, the uncertainty has one more part for the distance.

**There is no ball speed from the radar** (decision of the owner, issue #627): the ball values of
``RadarValues`` are always ``None``.

``radar_input`` never raises on bad data. It is a pure function of the record and the geometry: no
file, no clock (section 12.1).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal

import numpy as np

from flopshot.analysis.flashes import record_flashes
from flopshot.analysis.lenses import nominal_r_unit_fixture
from flopshot.analysis.types import RadarValues

if TYPE_CHECKING:
    from flopshot.analysis.calibration import CameraCalibration
    from flopshot.storage.model import ShotRecord

log = logging.getLogger(__name__)

RADAR_VERSION = "2.1.0"

#: Speed of light (m/s).
SPEED_OF_LIGHT_MPS = 299_792_458.0
#: Speed of sound (m/s), for the time from the impact to the microphone on the board.
SPEED_OF_SOUND_MPS = 343.0
#: Full scale of the 24-bit converter (shot record format, section 5.5).
FULL_SCALE = float(2**23)
#: The width (us) used for a flash time of the controller record that has no width in the
#: flashes of the frames: more than the hardware limit of one flash (47 us, hardware
#: specifications section 3.3). Thus the blanking is never too short.
FALLBACK_WIDTH_US = 50.0

#: Why there is no speed. ``no_data``: no samples, or no peak. ``no_hint``: no time of the impact.
#: ``hint_not_exact``: the time of the impact is only the prediction of the firmware, whose error is
#: larger than ``t0_window_us`` on many records.
#: ``few_points``: too few windows with a peak on the line, in total or before the pass.
#: ``weak``: the trace is weak or has too many holes. ``ambiguous``: a line with a different speed
#: is almost as strong. ``t0``: the pass is at the end of the searched times. ``speed_range``: the
#: speed is at the end of the searched speeds. ``non_finite``: the calculation failed.
RejectReason = Literal[
    "no_data",
    "no_hint",
    "hint_not_exact",
    "few_points",
    "weak",
    "ambiguous",
    "t0",
    "speed_range",
    "non_finite",
]


@dataclass(frozen=True, slots=True)
class RadarGeometry:
    """The place of the ball at rest relative to the radar (m): ``along`` the target line (positive:
    the ball is nearer to the target than the radar), ``across`` (from the unit to the player) and
    ``up``."""

    along_m: float
    across_m: float
    up_m: float
    #: ``False``: the place is an assumption and not a position from the images. The uncertainty of
    #: the speed then gets the part ``RadarSettings.default_distance_sigma_fraction``.
    measured: bool = True

    @property
    def distance_m(self) -> float:
        return math.sqrt(self.along_m**2 + self.across_m**2 + self.up_m**2)


@dataclass(frozen=True, slots=True)
class UnitLayout:
    """The place of the radar in a design of the unit."""

    #: The distance between the two cameras (m). It tells which design the unit has.
    baseline_m: float
    #: From the middle between the cameras toward camera A (m).
    toward_camera_a_m: float
    #: Below the line between the two cameras (m).
    below_cameras_m: float


#: The designs of the unit. The camera calibration gives the distance between the cameras, thus no
#: setting is necessary and an old record keeps its geometry. First: the unit of 2026. Second: the
#: enclosure version 2 (``hardware/enclosure/README-v2.md``), not built yet.
UNIT_LAYOUTS = (UnitLayout(0.25, 0.0358, 0.069), UnitLayout(0.35, 0.120, 0.0))

#: Without a position of the ball from the images: 0.65 m in front of the middle of the unit of
#: 2026, with the centre of the ball 0.021 m above the ground (the radar is at 0.061 m).
DEFAULT_GEOMETRY = RadarGeometry(0.0358, 0.65, -0.040, measured=False)


@dataclass(frozen=True, slots=True)
class RadarSettings:
    """The values of the radar method (section 8.10). Not part of ``settings_version``:
    ``RADAR_VERSION`` changes with them."""

    #: c / 24.125 GHz, the middle of the 24.000 to 24.250 GHz band of the K-LC2. The VCO pin has
    #: no tuning voltage, so the real frequency is not known better than this band (+/- 0.5 %).
    wavelength_m: float = SPEED_OF_LIGHT_MPS / 24.125e9
    blank_before_flash_us: float = 20.0
    #: The flashes disturb the radar for approximately 0.25 ms (measured, issue #516).
    blank_after_flash_us: float = 300.0
    window_samples: int = 96  # 2 ms at 48 kHz, Hann
    hop_samples: int = 12
    fft_size: int = 1024
    peak_snr_min_db: float = 12.0
    #: A peak more than this below the strongest peak of its window is not used: the side lobes of
    #: the Hann window are at -31 dB.
    side_lobe_db: float = 25.0
    #: Peaks below this |f| are not used: the body and the arms are strong and slow. 600 Hz is
    #: 3.7 m/s.
    frequency_min_hz: float = 600.0
    #: The data of the fit: from this time before the hint to this time after it.
    track_before_us: float = 30000.0
    track_after_us: float = 15000.0
    #: The arc of the club head near the ball: the radius, and the angle of the swing plane from
    #: the ground. Usual values of an iron, not adjusted to the records.
    arc_radius_m: float = 1.7
    arc_plane_deg: float = 57.0
    speed_min_mps: float = 6.0
    speed_max_mps: float = 65.0
    #: The time of the pass: within this of the hint, and its standard uncertainty (a weight).
    t0_window_us: float = 6000.0
    t0_sigma_us: float = 2500.0
    #: A peak is on the line of the model if its speed is within this. The weight goes down to 0.
    match_width_mps: float = 1.5
    points_min: int = 20
    points_before_min: int = 15
    #: The part of the windows that must have a peak on the line (only the windows in which the
    #: model is above ``frequency_min_hz``).
    support_min: float = 0.40
    #: The mean power above the noise floor of the peaks on the line (dB), holes included.
    score_min_db: float = 18.5
    #: The sum of a line with a speed that is different by ``rival_speed_fraction`` or more, divided
    #: by the largest sum: more than this is ambiguous.
    rival_max: float = 0.90
    rival_speed_fraction: float = 0.25
    #: The standard uncertainty of the method as a part of the speed: the scatter against the club
    #: speed of the images on real shots (section 8.10).
    speed_sigma_fraction: float = 0.06
    #: One more part, only without a position of the ball from the images (``DEFAULT_GEOMETRY``):
    #: the standard deviation (2.7 %, rounded up) of the speed with the default geometry divided by
    #: the speed with the geometry from the images, on 26 records of the three adjustment sessions
    #: of section 8.10. The ball was 0.66 m to 0.71 m from the radar there.
    default_distance_sigma_fraction: float = 0.03


@dataclass(frozen=True, slots=True)
class RadarTrack:
    """The result of the club track, with its details also if the value is rejected."""

    speed_mps: float | None = None
    speed_sigma_mps: float | None = None
    reason: RejectReason | None = None
    #: The speed of the line before the checks.
    raw_speed_mps: float | None = None
    #: The time (controller us) at which the model is at the ball.
    t0_us: float | None = None
    #: The peaks on the line, before and after the pass.
    points_before: int = 0
    points_after: int = 0
    support: float | None = None
    score_db: float | None = None
    rival: float | None = None
    residual_mps: float | None = None


# ---------------------------------------------------------------- spectrum and peaks


@dataclass(frozen=True, slots=True)
class _Peaks:
    """The peaks of all the windows, in the sequence of the windows."""

    window_s: np.ndarray  # the time of each usable window from the hint
    index: np.ndarray  # the window of each peak
    speed: np.ndarray  # the radial speed of each peak (m/s, negative: comes nearer)
    level: np.ndarray  # dB above the noise floor of the window


def _usable(samples: np.ndarray, fs: float, first_us: float, flashes, s: RadarSettings):
    """The mask of the samples that the method uses (method step 2)."""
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


def _peaks(
    z: np.ndarray, ok: np.ndarray, fs: float, first_us: float, hint_us: float, s: RadarSettings
) -> _Peaks | None:
    """Method step 3, in the time of the fit around the hint. ``None``: no usable window."""
    w, nfft = s.window_samples, s.fft_size
    step_us = 1e6 / fs
    half = (w - 1) / 2.0
    lo = max(0, math.ceil((hint_us - s.track_before_us - first_us) / step_us - half))
    hi = min(z.size - w, math.floor((hint_us + s.track_after_us - first_us) / step_us - half))
    if hi < lo:
        return None
    starts = np.arange(lo, hi + 1, s.hop_samples)
    bad = np.concatenate([[0], np.cumsum(~ok)])
    starts = starts[bad[starts + w] == bad[starts]]
    if starts.size == 0:
        return None
    seg = z[starts[:, None] + np.arange(w)[None, :]] * np.hanning(w)[None, :]
    spec = np.fft.fft(seg, n=nfft, axis=1)
    power = spec.real**2 + spec.imag**2
    freqs = np.fft.fftfreq(nfft, d=1.0 / fs)
    floor = np.maximum(np.median(power, axis=1), 1e-300)
    before, after = np.roll(power, 1, axis=1), np.roll(power, -1, axis=1)
    peak = (power > before) & (power >= after)
    peak &= power >= (floor * 10.0 ** (s.peak_snr_min_db / 10.0))[:, None]
    peak &= (np.abs(freqs) >= s.frequency_min_hz)[None, :]
    top = np.where(peak, power, 0.0).max(axis=1)
    peak &= power >= (top * 10.0 ** (-s.side_lobe_db / 10.0))[:, None]
    i, j = np.nonzero(peak)
    # Parabola on the log power: the offset of the true peak from the bin, in bins.
    a, b, c = (np.log10(np.maximum(p[i, j], 1e-300)) for p in (before, power, after))
    den = a - 2.0 * b + c
    with np.errstate(divide="ignore", invalid="ignore"):
        delta = np.where(den < 0.0, 0.5 * (a - c) / den, 0.0)
    f = freqs[j] + np.clip(delta, -0.5, 0.5) * fs / nfft
    centres = (first_us + (starts + half) * step_us - hint_us) * 1e-6
    return _Peaks(centres, i, f * s.wavelength_m / 2.0, 10.0 * (b - np.log10(floor[i])))


# ---------------------------------------------------------------- the model and the fit


def radial_speed(
    speed: np.ndarray | float, t_s: np.ndarray, g: RadarGeometry, s: RadarSettings
) -> np.ndarray:
    """The radial speed (m/s, negative: comes nearer) of the club head at the time ``t_s`` from the
    pass: a circle in the swing plane whose lowest point is at the ball (method step 4)."""
    c, k = math.cos(math.radians(s.arc_plane_deg)), math.sin(math.radians(s.arc_plane_deg))
    turn = np.asarray(speed) * t_s / s.arc_radius_m
    sin, cos = np.sin(turn), np.cos(turn)
    x = g.along_m + s.arc_radius_m * sin
    y = g.across_m + s.arc_radius_m * c * (1.0 - cos)
    z = g.up_m + s.arc_radius_m * k * (1.0 - cos)
    return speed * (x * cos + (y * c + z * k) * sin) / np.sqrt(x * x + y * y + z * z)


def _search(
    p: _Peaks, g: RadarGeometry, s: RadarSettings
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The speeds, the times of the pass and the mean sum of each pair (method step 5)."""
    n = math.ceil(math.log(s.speed_max_mps / s.speed_min_mps) / 0.02) + 1
    speeds = np.geomspace(s.speed_min_mps, s.speed_max_mps, n)
    times = np.linspace(-1.0, 1.0, 21) * s.t0_window_us * 1e-6
    first = np.concatenate([[0], np.nonzero(np.diff(p.index))[0] + 1])
    t = p.window_s[p.index]
    sums = np.empty((n, times.size))
    for j, t0 in enumerate(times):
        off = np.abs(p.speed - radial_speed(speeds[:, None], t[None, :] - t0, g, s))
        on = p.level * np.clip(1.5 - off / s.match_width_mps, 0.0, 1.0)
        sums[:, j] = np.maximum.reduceat(on, first, axis=1).sum(axis=1)
    sums /= p.window_s.size
    return speeds, times, sums


def _on_line(
    p: _Peaks, speed: float, t0: float, g: RadarGeometry, s: RadarSettings
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The strongest peak on the line in each window that has one: time, speed and level."""
    off = np.abs(p.speed - radial_speed(speed, p.window_s[p.index] - t0, g, s))
    near = np.nonzero(off <= s.match_width_mps)[0]
    order = near[np.lexsort((-p.level[near], p.index[near]))]
    keep = order[np.concatenate([[True], np.diff(p.index[order]) > 0])] if order.size else order
    return p.window_s[p.index[keep]], p.speed[keep], p.level[keep]


def _refine(
    p: _Peaks, speed: float, t0: float, g: RadarGeometry, s: RadarSettings
) -> tuple[float, float, float, float]:
    """Method step 6: ``V``, ``t0``, the standard uncertainty of ``V`` from the fit, and the RMS of
    the residuals."""
    sigma_t = s.t0_sigma_us * 1e-6
    var, cov, rms = math.nan, np.full((2, 2), math.nan), math.nan
    for _ in range(6):
        t, v, _level = _on_line(p, speed, t0, g, s)
        if t.size < 3:
            break
        r = v - radial_speed(speed, t - t0, g, s)
        dv, dt = 0.01, 1e-5
        up, down = (radial_speed(speed + d, t - t0, g, s) for d in (dv, -dv))
        late, soon = (radial_speed(speed, t - t0 - d, g, s) for d in (dt, -dt))
        jac = np.stack([(up - down) / (2 * dv), (late - soon) / (2 * dt)], axis=1)
        rms = math.sqrt(float(r @ r) / t.size)
        # The windows overlap: the residuals are correlated.
        var = max(rms, 0.05) ** 2 * s.window_samples / s.hop_samples
        normal = jac.T @ jac / var + np.diag([0.0, 1.0 / sigma_t**2])
        cov = np.linalg.inv(normal)
        step = cov @ (jac.T @ r / var - np.array([0.0, t0 / sigma_t**2]))
        speed, t0 = speed + float(step[0]), t0 + float(step[1])
        if abs(step[0]) < 1e-3 and abs(step[1]) < 1e-6:
            break
    return speed, t0, math.sqrt(cov[0, 0]) if cov[0, 0] >= 0 else math.nan, rms


def _club_track(p: _Peaks, hint_us: float, g: RadarGeometry, s: RadarSettings) -> RadarTrack:
    """Method steps 5 to 7."""
    speeds, times, sums = _search(p, g, s)
    prior = 0.5 * (times / (s.t0_sigma_us * 1e-6)) ** 2  # dB, small against the score
    i, j = np.unravel_index(int(np.argmax(sums - prior)), sums.shape)
    best = float(sums[i, j])
    far = np.abs(speeds / speeds[i] - 1.0) >= s.rival_speed_fraction
    rival = float((sums - prior)[far].max()) / best if best > 0.0 else 1.0
    v, t0, sigma_fit, rms = _refine(p, float(speeds[i]), float(times[j]), g, s)
    if not all(math.isfinite(x) for x in (v, t0, sigma_fit, rms)) or v <= 0.0:
        return RadarTrack(reason="few_points", raw_speed_mps=float(speeds[i]), rival=rival)
    t, _, level = _on_line(p, v, t0, g, s)
    limit = s.frequency_min_hz * s.wavelength_m / 2.0
    visible = int((np.abs(radial_speed(v, p.window_s - t0, g, s)) >= limit).sum())
    out = RadarTrack(
        raw_speed_mps=v,
        t0_us=hint_us + t0 * 1e6,
        points_before=int((t < t0).sum()),
        points_after=int((t >= t0).sum()),
        support=min(1.0, t.size / visible) if visible else 0.0,
        score_db=float(level.sum()) / visible if visible else 0.0,
        rival=rival,
        residual_mps=rms,
    )
    assert out.support is not None and out.score_db is not None
    if not s.speed_min_mps * 1.02 <= v <= s.speed_max_mps / 1.02:
        return replace(out, reason="speed_range")
    if t.size < s.points_min or out.points_before < s.points_before_min:
        return replace(out, reason="few_points")
    if out.support < s.support_min or out.score_db < s.score_min_db:
        return replace(out, reason="weak")
    if rival > s.rival_max:
        return replace(out, reason="ambiguous")
    if abs(t0) >= s.t0_window_us * 1e-6:
        return replace(out, reason="t0")
    distance = 0.0 if g.measured else s.default_distance_sigma_fraction
    sigma = math.hypot(sigma_fit, s.speed_sigma_fraction * v, distance * v)
    return replace(out, speed_mps=v, speed_sigma_mps=sigma)


# ---------------------------------------------------------------- the public functions


def radar_speed(
    samples: np.ndarray,
    fs: float,
    first_us: float,
    flashes: Sequence[tuple[float, float]],
    impact_hint_us: float | None,
    geometry: RadarGeometry = DEFAULT_GEOMETRY,
    settings: RadarSettings | None = None,
    *,
    approach_sign: int = -1,
) -> RadarTrack:
    """The club speed of one record (section 8.10).

    ``samples``: (n, 2), column 0 = Q, column 1 = I, the converter values. ``flashes``: (start_us,
    width_us) of each flash. ``impact_hint_us``: the approximate time of the impact.
    ``approach_sign``: the sign of the frequency of a point that comes nearer (-1: the boards of
    2026; the firmware setting ``radar_direction``). A failure is a result (``RadarTrack.reason``),
    not an exception.
    """
    s = settings or RadarSettings()
    try:
        arr = np.asarray(samples)
        fs, first_us = float(fs), float(first_us)
        hint = None if impact_hint_us is None else float(impact_hint_us)
        ok_shape = arr.ndim == 2 and arr.shape[1] == 2 and arr.shape[0] >= s.window_samples
        if not (ok_shape and math.isfinite(fs) and fs > 0.0 and math.isfinite(first_us)):
            return RadarTrack(reason="no_data")
        data = arr.astype(np.float64)
        if not np.isfinite(data).all():
            return RadarTrack(reason="no_data")
        blanks = [
            (float(a), float(b))
            for a, b in flashes
            if math.isfinite(float(a)) and math.isfinite(float(b))
        ]
    except (TypeError, ValueError):
        return RadarTrack(reason="no_data")
    if hint is None or not math.isfinite(hint):
        return RadarTrack(reason="no_hint")
    ok = _usable(data, fs, first_us, blanks, s)
    if not ok.any():
        return RadarTrack(reason="no_data")
    z = (data[:, 0] + (-1j if approach_sign > 0 else 1j) * data[:, 1]) / FULL_SCALE
    peaks = _peaks(z - z[ok].mean(), ok, fs, first_us, hint, s)
    if peaks is None or peaks.index.size == 0:
        return RadarTrack(reason="no_data")
    try:
        return _club_track(peaks, hint, geometry, s)
    except (np.linalg.LinAlgError, FloatingPointError):
        return RadarTrack(reason="non_finite")


def radar_geometry(
    ball_unit_m: Sequence[float] | np.ndarray | None, calibration: CameraCalibration | None
) -> RadarGeometry:
    """The place of the ball at rest (unit frame) relative to the radar. Without a position or
    without a camera calibration: ``DEFAULT_GEOMETRY``."""
    if ball_unit_m is None or calibration is None:
        return DEFAULT_GEOMETRY
    try:
        ball = np.asarray(ball_unit_m, dtype=np.float64).reshape(3)
        b = np.asarray(calibration.t_unit_cam_b, dtype=np.float64).reshape(3)
    except (TypeError, ValueError):
        return DEFAULT_GEOMETRY
    baseline = float(np.linalg.norm(b))
    layout = min(UNIT_LAYOUTS, key=lambda u: abs(u.baseline_m - baseline))
    # The designed mounting: X along the line of the cameras, Y to the player, Z up.
    x, y, z = nominal_r_unit_fixture(calibration.R_unit_cam_b, b).T @ (ball - 0.5 * b)
    g = RadarGeometry(
        float(x) + layout.toward_camera_a_m, float(y), float(z) + layout.below_cameras_m
    )
    return g if 0.2 <= g.distance_m <= 2.0 else DEFAULT_GEOMETRY


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    v = float(value)
    return v if math.isfinite(v) else None


def _record_blanks(record: ShotRecord) -> list[tuple[float, float]]:
    """The flashes of the record as (start_us, width_us): ``record_flashes`` (the frames), and
    also each time of ``flash_us``, ``frame_flash_us`` and ``club_flash_us`` of the controller
    record that the frames do not have (a missing frame must not remove a blank)."""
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


def impact_hint_us(rec: Mapping[str, object], geometry: RadarGeometry) -> tuple[float | None, bool]:
    """The approximate time of the impact, and ``True`` if it is exact enough for a speed.

    ``mic_us`` less the time of the sound from the ball to the unit: exact. Else ``impact_pred_us``
    of the firmware (a practice swing has no sound): not exact, its error is up to 28 ms (section
    8.10). ``mic_us`` is not used if ``mic_blank_us`` is before it (the time is possibly late,
    section 8.6)."""
    mic, blank = _finite(rec.get("mic_us")), _finite(rec.get("mic_blank_us"))
    if mic is not None and (blank is None or blank >= mic):
        return mic - geometry.distance_m / SPEED_OF_SOUND_MPS * 1e6, True
    return _finite(rec.get("impact_pred_us")), False


def record_track(
    record: ShotRecord,
    geometry: RadarGeometry = DEFAULT_GEOMETRY,
    settings: RadarSettings | None = None,
) -> RadarTrack | None:
    """The club track of a record. ``None`` if the radar status of the record is not ``"ok"``
    (``"incomplete"`` included: the lost rows are 0 and the times are possibly wrong), if
    ``missing`` is not 0, or if the samples, ``fs`` or ``first_us`` are missing.

    If the time of the impact is only the prediction of the firmware, the track has its details, but
    no speed (``hint_not_exact``)."""
    radar = record.radar
    if radar is None or radar.status != "ok" or radar.samples is None:
        return None
    fs, first_us, missing = (_finite(v) for v in (radar.fs, radar.first_us, radar.missing))
    if fs is None or first_us is None or missing not in (None, 0.0):
        return None
    rec = record.controller_record if isinstance(record.controller_record, Mapping) else {}
    given = rec.get("settings")
    direction = _finite(given.get("radar_direction")) if isinstance(given, Mapping) else None
    hint, exact = impact_hint_us(rec, geometry)
    track = radar_speed(
        radar.samples,
        fs,
        first_us,
        _record_blanks(record),
        hint,
        geometry,
        settings,
        approach_sign=1 if direction is not None and direction > 0.0 else -1,
    )
    if exact or track.reason in ("no_data", "no_hint"):
        return track
    return replace(track, speed_mps=None, speed_sigma_mps=None, reason="hint_not_exact")


def radar_input(
    record: ShotRecord,
    geometry: RadarGeometry = DEFAULT_GEOMETRY,
    settings: RadarSettings | None = None,
) -> RadarValues | None:
    """The ``RadarValues`` of a record (section 8.6), or ``None`` (see ``record_track``). A rejected
    club speed is ``None``, the ball speed is always ``None``. It never raises on bad data."""
    try:
        track = record_track(record, geometry, settings)
    except Exception:  # noqa: BLE001 - the analysis runs live: bad data gives no radar values
        log.warning(
            "record %s: the radar values failed", getattr(record, "number", "?"), exc_info=True
        )
        return None
    return None if track is None else RadarValues(track.speed_mps, track.speed_sigma_mps)


__all__ = [
    "DEFAULT_GEOMETRY",
    "RADAR_VERSION",
    "UNIT_LAYOUTS",
    "RadarGeometry",
    "RadarSettings",
    "RadarTrack",
    "UnitLayout",
    "impact_hint_us",
    "radar_geometry",
    "radar_input",
    "radar_speed",
    "radial_speed",
    "record_track",
]
