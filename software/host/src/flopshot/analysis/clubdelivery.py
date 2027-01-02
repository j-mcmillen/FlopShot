"""The attack angle of the club, its height at the impact and the contact class (vision-design.md
section 8.6.3, issue #689). Input: the ``ClubResult`` of the club step (after
``club.club_differences``), the ball at rest and the session calibration. Output: ``ClubDelivery``.

1. **The track.** The club points before the impact (``ClubResult.positions``) and the impact time
   give the velocity of the club at the impact:

   - ``"curve"``: 3 points or more, and the impact is at most ``club_impact_gap_max_ms`` after the
     last point. Each axis is a quadratic in the time (a constant acceleration): through 3 points,
     or the least-squares fit of more points. The velocity is the one at the impact time.
   - ``"last_interval"``: the other cases, and a curve whose attack angle is too uncertain for a
     value. The velocity is ``ClubResult.v_unit_mps``, the mean of the last interval. The club turns
     up before the impact, thus this value is too low (too much down) by an amount that is not
     known: ``club_attack_curve_sigma_deg`` is in its uncertainty.
2. **The attack angle** in the target frame: the formula, the orientation and the uncertainty of the
   level are those of the vertical launch angle (``reference``). Negative: the club moves down.
3. **The height**: the club point at the impact time minus the centre of the ball at rest, along the
   vertical axis of the target frame. It needs the impact time at most ``club_impact_gap_max_ms``
   after the last point, and a place along the target line between ``club_impact_behind_max_mm``
   behind the centre of the ball and ``club_impact_ahead_max_mm`` in front of it.
4. **The contact class**: ``"topped"`` with a height of ``club_topped_height_mm`` or more, else
   ``"solid"``. Always an estimate.

The uncertainties come from the covariance of all the points together
(``ClubResult.positions_cov``): the points of one camera have the same error of the depth.

The club point is a bright edge near the toe and the sole of the club. It is not the centre of the
face. The club path, the face angle and the dynamic loft are not measured.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

from flopshot.analysis.calibration import SessionCalibration
from flopshot.analysis.quality import LIMITS, Limit, shot_value
from flopshot.analysis.reference import angles_of, orientation
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import BallAtRest, ClubResult, ShotValue, ValueStatus

ATTACK_KEY = "attack_angle_deg"
HEIGHT_KEY = "height_at_impact_mm"

Contact = Literal["solid", "topped"]
METHOD_CURVE = "curve"
METHOD_LAST_INTERVAL = "last_interval"

#: The limits of the uncertainty (section 10.2). The attack angle has those of the vertical launch
#: angle. A height that is less certain than the second number (mm) gives no contact class.
ATTACK_LIMIT = LIMITS["vla_deg"]
HEIGHT_LIMIT = Limit(2.0, 20.0, False)


@dataclass(frozen=True, slots=True)
class ClubDelivery:
    """How the club came to the ball (the object ``club`` of ``analysis.json``)."""

    attack_angle: ShotValue = ShotValue(ATTACK_KEY)
    height_at_impact: ShotValue = ShotValue(HEIGHT_KEY)
    contact: Contact | None = None
    #: The number of the club points before the impact.
    points: int = 0
    #: Why the height is missing, or the two values: a reason of ``ClubResult``, ``no_impact_time``,
    #: ``impact_too_late`` (too long after the last point), ``not_at_ball`` (the place along the
    #: target line), ``level_not_known`` or ``not_certain``. ``None`` with a height.
    reason: str | None = None


@dataclass(frozen=True, slots=True, eq=False)
class _Track:
    """The velocity of the club and its place at the impact time. Each is a sum of the points with
    the weights ``velocity_weights`` and ``place_weights``, which give the covariance."""

    method: str
    velocity_weights: np.ndarray
    place_weights: np.ndarray | None


def _weights(times_s: np.ndarray, degree: int) -> tuple[np.ndarray, np.ndarray]:
    """The weights of the points for the value and for the slope at the time 0 of the least-squares
    polynomial of ``degree``."""
    # The times in units of their range: the matrix has numbers of the same size.
    unit = float(np.ptp(times_s))
    inverse = np.linalg.pinv(np.vander(times_s / unit, degree + 1, increasing=True))
    return inverse[0], inverse[1] / unit


def _last_interval(times_s: np.ndarray, used: int, at_s: float | None) -> _Track:
    """The mean velocity of the last ``used`` points, and the place from the last point on."""
    _, slope = _weights(times_s[-used:], 1)
    velocity = np.zeros(times_s.size)
    velocity[-used:] = slope
    place = None
    if at_s is not None:
        place = velocity * (at_s - times_s[-1])
        place[-1] += 1.0
    return _Track(METHOD_LAST_INTERVAL, velocity, place)


def _curve(times_s: np.ndarray, at_s: float) -> _Track:
    place, velocity = _weights(times_s - at_s, 2)
    return _Track(METHOD_CURVE, velocity, place)


def _sum(points: np.ndarray, cov: np.ndarray, weights: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The weighted sum of the points and its covariance."""
    jac = np.kron(weights[None, :], np.eye(3))
    return weights @ points, jac @ cov @ jac.T


def _attack(
    v: np.ndarray, v_cov: np.ndarray, r: np.ndarray, extra_sigma_deg: Sequence[float]
) -> tuple[float, float] | None:
    """The attack angle (degrees) and its standard uncertainty."""

    def angle(v_unit: np.ndarray) -> float:
        return angles_of(r.T @ v_unit)[1]

    speed = float(np.linalg.norm(v))
    if not math.isfinite(speed) or speed <= 0.0:
        return None
    step = 1e-4 * speed
    jac = np.array([(angle(v + step * e) - angle(v - step * e)) / (2 * step) for e in np.eye(3)])
    sigma = math.hypot(math.sqrt(max(float(jac @ v_cov @ jac), 0.0)), *extra_sigma_deg)
    return angle(v), sigma


def _covariance(club: ClubResult) -> np.ndarray | None:
    """The covariance of all the points together; without it, of independent points."""
    n = 3 * len(club.positions)
    if club.positions_cov is not None:
        cov = np.asarray(club.positions_cov, dtype=np.float64)
    else:
        cov = np.zeros((n, n))
        for i, p in enumerate(club.positions):
            if p.p_unit_cov is None:
                return None
            cov[3 * i : 3 * i + 3, 3 * i : 3 * i + 3] = p.p_unit_cov
    return cov if cov.shape == (n, n) and np.all(np.isfinite(cov)) else None


def club_delivery(
    club: ClubResult | None,
    at_rest: BallAtRest | None,
    session_calibration: SessionCalibration | None,
    settings: AnalysisSettings,
    *,
    nominal: np.ndarray | None = None,
) -> ClubDelivery:
    """The attack angle, the height at the impact and the contact class. See the module text.
    ``nominal``: as for ``reference``. A failure is a result (``reason``), never an exception."""
    if club is None:
        return ClubDelivery(reason="no_club_track")
    if club.method == "none" or len(club.positions) < 2:
        return ClubDelivery(reason=club.reason or "no_club_track")
    count = len(club.positions)
    points = np.array([p.p_unit_m for p in club.positions], dtype=np.float64)
    cov = _covariance(club)
    # From the first point on: a controller time in seconds loses digits.
    start_us = club.positions[0].t_us
    times = np.array([(p.t_us - start_us) * 1e-6 for p in club.positions])
    if (
        cov is None
        or not np.all(np.isfinite(points))
        or not np.all(np.isfinite(times))
        or not np.all(np.diff(times) > 0.0)
    ):
        return ClubDelivery(points=count, reason="non_finite")
    frame = orientation(session_calibration, settings, nominal)
    r, level = frame.r_unit_fixture, frame.level_sigma_deg
    if level is None:
        return ClubDelivery(points=count, reason="level_not_known")

    impact: float | None = None
    reason: str | None = None
    if club.impact_us is None:
        reason = "no_impact_time"
    else:
        impact = (club.impact_us - start_us) * 1e-6
        if not 0.0 <= impact - times[-1] <= settings.club_impact_gap_max_ms * 1e-3:
            impact, reason = None, "impact_too_late"

    # A value of one camera, of the nominal orientation or with a warning is an estimate.
    sure = club.method == "stereo" and frame.source == "session_calibration" and not club.warnings
    used = min(max(club.velocity_points, 2), count)
    tracks = [_last_interval(times, used, impact)]
    if count >= 3 and impact is not None:
        tracks.insert(0, _curve(times, impact))
    for track in tracks:
        raw = track.method == METHOD_LAST_INTERVAL
        v, v_cov = _sum(points, cov, track.velocity_weights)
        extra = (level, settings.club_attack_curve_sigma_deg) if raw else (level,)
        angle = _attack(v, v_cov, r, extra)
        best: ValueStatus = "measured" if sure and not raw else "estimated"
        attack = ShotValue(ATTACK_KEY)
        if angle is not None:
            attack = shot_value(ATTACK_KEY, *angle, track.method, best, ATTACK_LIMIT)
        if attack.status != "none":
            break
    if track.place_weights is None or impact is None:
        return ClubDelivery(attack, points=count, reason=reason)
    if at_rest is None or at_rest.p_unit_m is None:
        return ClubDelivery(attack, points=count, reason="no_ball_at_rest")

    place, place_cov = _sum(points, cov, track.place_weights)
    along, across, up = r.T @ (place - np.asarray(at_rest.p_unit_m, dtype=np.float64))
    if not (
        -settings.club_impact_behind_max_mm <= 1e3 * along <= settings.club_impact_ahead_max_mm
    ):
        return ClubDelivery(attack, points=count, reason="not_at_ball")
    vertical = r[:, 2]
    terms = [
        math.sqrt(max(float(vertical @ place_cov @ vertical), 0.0)),
        math.radians(level) * math.hypot(along, across),
        (at_rest.uncertainty_m or 0.0),
        abs(float(vertical @ v)) * (club.impact_sigma_us or 0.0) * 1e-6,
    ]
    if track.method == METHOD_LAST_INTERVAL:
        turn = math.radians(settings.club_attack_curve_sigma_deg)
        terms.append(turn * float(np.linalg.norm(v)) * (impact - times[-1]))
    height = shot_value(
        HEIGHT_KEY,
        1e3 * float(up),
        1e3 * math.hypot(*terms),
        track.method,
        "estimated",
        HEIGHT_LIMIT,
    )
    if height.value is None:
        return ClubDelivery(attack, points=count, reason="not_certain")
    topped = height.value >= settings.club_topped_height_mm
    return ClubDelivery(attack, height, "topped" if topped else "solid", count)


__all__ = ["ClubDelivery", "club_delivery"]
