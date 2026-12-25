"""The movements of the club, the ball and the player, for the generator of the radar bench.

THESE MOVEMENTS ARE A MODEL. THEY ARE NOT MEASUREMENTS OF A PLAYER (issue #413).

Frame: the fixture frame of vision-frames.md: x along the target line, y to the left (to a
right-handed player), z up, the origin on the mat below the ball. The radar is at negative y and
looks to the player (vision-design.md section 8.10). All players are right-handed.

Each function gives a ``Motion``: the position (3, m) for the times (s). A motion is constant
before its start, thus the case has no movement before its first motion.

**The club** is a double pendulum in the swing plane: the arms turn around the hub (between the
shoulders) and the club turns around the hands. ``ClubPlane`` changes the two angles into
positions. The two angles are 0 at the address and at the impact: the arms and the club are then
on one line, and the club head is at the back of the ball. ``swing_angle`` gives one angle of a
swing: a slow backswing (minimum jerk), a stop at the top, a downswing in which the angle to go
is ``A (1 - u^p)`` (``u`` from 0 to 1), and a follow-through that becomes slower. The angular
speed at the impact is given, thus the speed of the club head at the impact is exact. The club
head is the fastest at the impact.

**The ball** leaves on a line with quadratic drag along the line and with gravity. It does not go
below the mat.

**The gait** of a walk: each foot stops and goes, ``2/3 (1 - cos)^2`` times the speed of the body
(its mean is the speed of the body, its maximum is 2.7 times that speed).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import BALL_RADIUS_M, GRAVITY_MPS2
from flopshot.radarbench.gen_signal import Motion

#: An angle (rad), shape (m,), for the times (s).
Angle = Callable[[np.ndarray], np.ndarray]

#: The largest speed of ``ease`` is this x the mean speed.
EASE_PEAK = 1.875
#: The largest speed of a foot in the model of the gait, as a factor of the body speed.
FOOT_PEAK = 8.0 / 3.0


def ease(t: np.ndarray, t0: float, t1: float) -> np.ndarray:
    """0 before t0, 1 after t1, and the minimum-jerk polynomial between them."""
    u = np.clip((t - t0) / (t1 - t0), 0.0, 1.0)
    return u * u * u * (10.0 + u * (6.0 * u - 15.0))


def still(p: Sequence[float]) -> Motion:
    p0 = np.asarray(p, float)[:, None]
    return lambda t: np.repeat(p0, t.size, axis=1)


def between(a: Motion, b: Motion, fraction: float) -> Motion:
    """A point on the line from ``a`` to ``b`` (for example a point of the shaft)."""
    return lambda t: (1.0 - fraction) * a(t) + fraction * b(t)


def stops(points: Sequence[Sequence[float]], times: Sequence[tuple[float, float]]) -> Motion:
    """Goes from each point to the next one in the interval of ``times`` for that step."""
    p = [np.asarray(q, float)[:, None] for q in points]

    def motion(t: np.ndarray) -> np.ndarray:
        out = np.repeat(p[0], t.size, axis=1)
        for a, b, (t0, t1) in zip(p[:-1], p[1:], times, strict=True):
            out += (b - a) * ease(t, t0, t1)
        return out

    return motion


def ease_time(distance_m: float, peak_mps: float) -> float:
    """The duration of an ``ease`` movement with this largest speed."""
    return EASE_PEAK * distance_m / peak_mps


@dataclass(frozen=True, slots=True)
class ClubPlane:
    """The swing plane, the length of the arms and of the club."""

    ball: tuple[float, float, float]
    arm_m: float
    club_m: float
    plane_deg: float
    attack_deg: float = 0.0
    path_deg: float = 0.0

    def axes(self) -> tuple[np.ndarray, np.ndarray]:
        """The direction of the club head at the impact, and the direction from it to the hub."""
        a, b = math.radians(self.attack_deg), math.radians(self.path_deg)
        e1 = np.array([math.cos(a) * math.cos(b), math.cos(a) * math.sin(b), math.sin(a)])
        ph = math.radians(self.plane_deg)
        e2 = np.array([0.0, math.cos(ph), math.sin(ph)])
        e2 = e2 - (e2 @ e1) * e1
        return e1, e2 / np.linalg.norm(e2)

    @property
    def contact(self) -> np.ndarray:
        """The club head at the address and at the impact: the back of the ball."""
        return np.asarray(self.ball, float) - BALL_RADIUS_M * self.axes()[0]

    @property
    def hub(self) -> np.ndarray:
        return self.contact + (self.arm_m + self.club_m) * self.axes()[1]

    @property
    def hands(self) -> np.ndarray:
        """The hands at the address."""
        return self.contact + self.club_m * self.axes()[1]

    def points(self, arm: Angle, club: Angle) -> tuple[Motion, Motion]:
        """The motions of the hands and of the club head from the two angles (radians, (m,)).
        A positive angle is on the side of the target."""
        e1, e2 = (e[:, None] for e in self.axes())
        hub = self.hub[:, None]

        def hands(t: np.ndarray) -> np.ndarray:
            a = arm(t)
            return hub + self.arm_m * (np.sin(a) * e1 - np.cos(a) * e2)

        def head(t: np.ndarray) -> np.ndarray:
            c = club(t)
            return hands(t) + self.club_m * (np.sin(c) * e1 - np.cos(c) * e2)

        return hands, head


@dataclass(frozen=True, slots=True)
class SwingTimes:
    """The times (s): start of the backswing, its end, start of the downswing, impact."""

    back: float
    top: float
    down: float
    impact: float


def swing_angle(
    times: SwingTimes, angle: float, rate: float, rate_after: float, follow: float
) -> Angle:
    """One angle of the double pendulum. ``angle``: the size of the backswing (rad). ``rate``:
    the angular speed at the impact (rad/s). ``rate_after``: immediately after it. ``follow``:
    the size of the follow-through (rad)."""
    down_s = times.impact - times.down
    power = rate * down_s / angle
    tau = follow / rate_after

    def motion(t: np.ndarray) -> np.ndarray:
        u = np.clip((t - times.down) / down_s, 0.0, 1.0)
        after = np.maximum(t - times.impact, 0.0)
        return (
            -angle * ease(t, times.back, times.top)
            + angle * u**power
            + follow * -np.expm1(-after / tau)
        )

    return motion


def waggle_angle(
    bursts: Sequence[tuple[float, float, float, float]],
) -> Angle:
    """The angle of the club for waggles. A burst is (start s, end s, frequency Hz, largest
    angular speed rad/s). The club goes away from the ball and comes back; it does not go through
    the ball. The largest angular speed of each burst is exact to approximately 0.1 %."""
    parts = []
    for t0, t1, hz, rate in bursts:

        def shape(t: np.ndarray, t0=t0, t1=t1, hz=hz) -> np.ndarray:
            s = np.clip(t, t0, t1) - t0
            window = np.sin(np.pi * s / (t1 - t0)) ** 2
            return window * np.sin(np.pi * hz * s) ** 2

        grid = np.arange(t0, t1, 5e-4)
        parts.append((shape, rate / np.abs(np.gradient(shape(grid), 5e-4)).max()))

    def motion(t: np.ndarray) -> np.ndarray:
        out = np.zeros(t.size)
        for shape, size in parts:
            out -= size * shape(t)
        return out

    return motion


def plus(a: Angle, b: Angle) -> Angle:
    return lambda t: a(t) + b(t)


def scaled(a: Angle, factor: float) -> Angle:
    return lambda t: factor * a(t)


def ball_flight(
    ball: Sequence[float], launch_s: float, speed_mps: float, vla_deg: float, hla_deg: float
) -> Motion:
    va, ha = math.radians(vla_deg), math.radians(hla_deg)
    e = np.array([math.cos(va) * math.cos(ha), math.cos(va) * math.sin(ha), math.sin(va)])
    p0 = np.asarray(ball, float)
    k = AnalysisSettings().drag_k_per_m

    def motion(t: np.ndarray) -> np.ndarray:
        s = np.maximum(t - launch_s, 0.0)
        p = p0[:, None] + e[:, None] * (np.log1p(k * speed_mps * s) / k)
        p[2] = np.maximum(p[2] - 0.5 * GRAVITY_MPS2 * s * s, min(p0[2], BALL_RADIUS_M))
        return p

    return motion


def flight_time(speed_mps: float, distance_m: float) -> float:
    """The time of the ball to a distance along its line (the inverse of ``ball_flight``)."""
    k = AnalysisSettings().drag_k_per_m
    return math.expm1(k * distance_m) / (k * speed_mps)


@dataclass(frozen=True, slots=True)
class Walk:
    """A walk on a straight line on the floor: the start and the end (x, y), the speed."""

    start: tuple[float, float]
    end: tuple[float, float]
    speed_mps: float
    from_s: float
    stride_m: float
    ramp_s: float = 0.6

    @property
    def length_m(self) -> float:
        return math.dist(self.start, self.end)

    @property
    def until_s(self) -> float:
        return self.from_s + self.length_m / self.speed_mps + self.ramp_s

    def way(self, t: np.ndarray) -> np.ndarray:
        """The distance walked (m). The speed goes up, and down at the end, in ``ramp_s``."""
        full = self.length_m / self.speed_mps
        s = np.clip(t - self.from_s, 0.0, full + self.ramp_s)

        def part(x: np.ndarray) -> np.ndarray:  # the integral of a raised-cosine step
            x = np.maximum(x, 0.0)
            w = np.pi / self.ramp_s
            slow = 0.5 * (x - np.sin(w * np.minimum(x, self.ramp_s)) / w)
            return np.where(x < self.ramp_s, slow, x - 0.5 * self.ramp_s)

        return self.speed_mps * (part(s) - part(s - full))

    def point(
        self,
        side_m: float,
        z_m: float,
        foot: float = 0.0,
        arm: float = 0.0,
        phase: float = 0.0,
    ) -> Motion:
        """A point of the body: ``side_m`` to the left of the line, at the height ``z_m``.
        ``foot``: 1 for a foot, 0.5 for a shin, 0 for the body. ``arm``: the size of the swing of
        an arm (m)."""
        d = np.subtract(self.end, self.start) / self.length_m
        w = 2.0 * math.pi / self.stride_m

        def gait(s: np.ndarray) -> np.ndarray:
            p = w * s + phase
            return (-4.0 / 3.0 * np.sin(p) + np.sin(2.0 * p) / 6.0) / w

        def motion(t: np.ndarray) -> np.ndarray:
            s = self.way(t)
            along = s + foot * gait(s) + arm * np.sin(w * s + phase)
            lift = 0.10 * foot * (0.5 - 0.5 * np.cos(w * s + phase)) ** 2
            return np.stack(
                [
                    self.start[0] + d[0] * along - d[1] * side_m,
                    self.start[1] + d[1] * along + d[0] * side_m,
                    z_m + lift,
                ]
            )

        return motion
