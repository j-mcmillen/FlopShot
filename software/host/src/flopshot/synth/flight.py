"""Shot data, launch vectors and the flight of the ball.

Definitions and signs: vision-frames.md section 8 exactly (the truth uses the definitions of
``analysis.json``). The launch is in the target frame (section 7). The flight is calculated in
the unit frame through the session geometry, so that the positions in the unit frame and the
values in the target frame agree exactly with the formulas of sections 7 to 9.

Model of the flight (vision-design.md sections 8.4 and 9.6):

- Before ``launch_us`` the ball is at rest at ``p0_unit``. At ``launch_us`` it leaves ``p0_unit``
  with the launch velocity. ``launch_us`` is the time of vision-design.md section 8.4, step 5
  (the fitted path passes the centre of the ball at rest).
- Gravity: ``g = -GRAVITY_MPS2 x`` (fixture +Z) by default, as the fit of section 8.4 assumes
  for a level mat. ``gravity_fixture_mps2`` can give another direction (a mat that is not level).
- Optional air drag (assumption A10): ``a = -k |v| v`` with ``k = rho Cd A / (2 m)``. The
  default values give a speed loss of approximately 0.1 % in 3 ms at 60 m/s.
- Spin is part of the truth. It does not change the flight (lift over a few milliseconds is of
  the size of gravity, 0.04 mm in 3 ms).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from flopshot.synth.constants import BALL_RADIUS_M, GRAVITY_MPS2
from flopshot.synth.geometry import SessionGeometry

_RPM_PER_RADPS = 60.0 / (2.0 * math.pi)
_SPIN_AXIS_MIN_RADPS = 1e-9


@dataclass(frozen=True, slots=True)
class ShotData:
    """The shot data of vision-frames.md section 8.2 (keys of ``analysis.json``)."""

    ball_speed_mps: float
    vla_deg: float
    hla_deg: float
    spin_rate_rpm: float
    spin_axis_deg: float | None


def launch_velocity_target(ball_speed_mps: float, vla_deg: float, hla_deg: float) -> np.ndarray:
    """The inverse of section 8.2: ``v = s (cos V cos H, -cos V sin H, sin V)``."""
    v, h = math.radians(vla_deg), math.radians(hla_deg)
    return ball_speed_mps * np.array(
        [math.cos(v) * math.cos(h), -math.cos(v) * math.sin(h), math.sin(v)]
    )


def _spin_basis(v_target: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """``u``, ``b`` (back spin direction) and ``l`` (lift direction), section 8.3."""
    speed = float(np.linalg.norm(v_target))
    if speed == 0.0:
        return None
    u = v_target / speed
    uz = np.cross(u, np.array([0.0, 0.0, 1.0]))
    n = float(np.linalg.norm(uz))
    if n < 1e-12:
        return None
    b = uz / n
    return u, b, np.cross(b, u)


def spin_vector_target(
    v_target: np.ndarray, spin_rate_rpm: float, spin_axis_deg: float
) -> np.ndarray:
    """The inverse of section 8.3: ``w = rate (cos a b + sin a l)``, no spin about ``u``."""
    basis = _spin_basis(np.asarray(v_target, dtype=np.float64))
    if basis is None:
        if spin_rate_rpm:
            raise ValueError("the spin axis is not defined for this velocity (section 8.3)")
        return np.zeros(3)
    _, b, lift = basis
    a = math.radians(spin_axis_deg)
    return (spin_rate_rpm / _RPM_PER_RADPS) * (math.cos(a) * b + math.sin(a) * lift)


def shot_data(v_target: np.ndarray, omega_target: np.ndarray) -> ShotData:
    """The formulas of vision-frames.md section 8.2 and 8.3."""
    v = np.asarray(v_target, dtype=np.float64)
    w = np.asarray(omega_target, dtype=np.float64)
    vx, vy, vz = (float(c) for c in v)
    speed = float(np.linalg.norm(v))
    vla = math.degrees(math.atan2(vz, math.hypot(vx, vy)))
    hla = math.degrees(math.atan2(-vy, vx))
    if speed > 0:
        u = v / speed
        w_perp2 = max(float(w @ w) - float(w @ u) ** 2, 0.0)
    else:
        w_perp2 = float(w @ w)
    rate = math.sqrt(w_perp2) * _RPM_PER_RADPS
    basis = _spin_basis(v)
    axis: float | None = None
    if basis is not None and math.sqrt(w_perp2) > _SPIN_AXIS_MIN_RADPS:
        _, b, lift = basis
        axis = math.degrees(math.atan2(float(w @ lift), float(w @ b)))
    return ShotData(speed, vla, hla, rate, axis)


@dataclass(frozen=True, slots=True)
class DragModel:
    """Quadratic air drag ``a = -k |v| v`` (assumption A10 of vision-design.md)."""

    air_density_kgpm3: float = 1.204
    drag_coefficient: float = 0.30
    ball_mass_kg: float = 0.04593
    ball_radius_m: float = BALL_RADIUS_M

    @property
    def k_per_m(self) -> float:
        area = math.pi * self.ball_radius_m**2
        return self.air_density_kgpm3 * self.drag_coefficient * area / (2.0 * self.ball_mass_kg)


@dataclass(frozen=True, slots=True)
class ShotSpec:
    """The known shot: what the synthetic images show (vision-plan.md section 4.8).

    ``ball_fixture_m``: the centre of the ball at rest in the fixture frame (the default is
    the reference point, 30 mm above the mat, as in vision-frames.md section 11.1).
    ``launch_us``: controller time of the launch (see the module text).
    ``club_speed_mps``: truth only; the club head object is task V2-T3.
    """

    ball_speed_mps: float
    vla_deg: float
    hla_deg: float
    launch_us: float
    spin_rate_rpm: float = 0.0
    spin_axis_deg: float = 0.0
    club_speed_mps: float | None = None
    ball_fixture_m: tuple[float, float, float] = (0.0, 0.0, 0.030)
    gravity: bool = True
    gravity_fixture_mps2: tuple[float, float, float] = (0.0, 0.0, -GRAVITY_MPS2)
    drag: DragModel | None = None
    ball_radius_m: float = BALL_RADIUS_M

    def v_target_mps(self) -> np.ndarray:
        return launch_velocity_target(self.ball_speed_mps, self.vla_deg, self.hla_deg)

    def omega_target_radps(self) -> np.ndarray:
        return spin_vector_target(self.v_target_mps(), self.spin_rate_rpm, self.spin_axis_deg)

    def p0_unit_m(self, geometry: SessionGeometry) -> np.ndarray:
        return geometry.fixture_to_unit(np.asarray(self.ball_fixture_m, dtype=np.float64))

    def flight(self, geometry: SessionGeometry) -> BallFlight:
        g = np.asarray(self.gravity_fixture_mps2, dtype=np.float64) if self.gravity else np.zeros(3)
        return BallFlight(
            p0_unit_m=self.p0_unit_m(geometry),
            v_unit_mps=geometry.dir_to_unit(self.v_target_mps()),
            g_unit_mps2=geometry.dir_to_unit(g),
            launch_us=float(self.launch_us),
            drag_k_per_m=self.drag.k_per_m if self.drag is not None else 0.0,
        )


@dataclass(frozen=True, slots=True, eq=False)
class BallFlight:
    """Position of the ball centre in the unit frame at controller times."""

    p0_unit_m: np.ndarray
    v_unit_mps: np.ndarray
    g_unit_mps2: np.ndarray
    launch_us: float
    drag_k_per_m: float = 0.0
    max_step_s: float = 20e-6

    def _state(self, tau_s: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Positions and velocities at ``tau_s`` >= 0 seconds after the launch."""
        p0, v0, g = self.p0_unit_m, self.v_unit_mps, self.g_unit_mps2
        tau = np.asarray(tau_s, dtype=np.float64)
        if self.drag_k_per_m == 0.0:
            t = tau[:, None]
            return p0 + v0 * t + 0.5 * g * t * t, v0 + g * t
        # RK4 to each time in order, with steps of max_step_s or less.
        k = self.drag_k_per_m
        order = np.argsort(tau)
        pos = np.empty((tau.size, 3))
        vel = np.empty((tau.size, 3))
        p, v, now = p0.astype(np.float64).copy(), v0.astype(np.float64).copy(), 0.0

        def acc(vv: np.ndarray) -> np.ndarray:
            return g - k * float(np.linalg.norm(vv)) * vv

        for idx in order:
            target = float(tau[idx])
            while now < target:
                h = min(self.max_step_s, target - now)
                k1v = acc(v)
                k1p = v
                k2v = acc(v + 0.5 * h * k1v)
                k2p = v + 0.5 * h * k1v
                k3v = acc(v + 0.5 * h * k2v)
                k3p = v + 0.5 * h * k2v
                k4v = acc(v + h * k3v)
                k4p = v + h * k3v
                p = p + h / 6.0 * (k1p + 2 * k2p + 2 * k3p + k4p)
                v = v + h / 6.0 * (k1v + 2 * k2v + 2 * k3v + k4v)
                now += h
            pos[idx], vel[idx] = p, v
        return pos, vel

    def state_unit(self, t_us: np.ndarray | float) -> tuple[np.ndarray, np.ndarray]:
        """Positions (N, 3) in metres and velocities (N, 3) in m/s at the times ``t_us``."""
        t = np.atleast_1d(np.asarray(t_us, dtype=np.float64))
        pos = np.repeat(self.p0_unit_m[None, :], t.size, axis=0)
        vel = np.zeros((t.size, 3))
        moving = t > self.launch_us
        if np.any(moving):
            tau = (t[moving] - self.launch_us) * 1e-6
            uniq, inv = np.unique(tau, return_inverse=True)
            p, v = self._state(uniq)
            pos[moving], vel[moving] = p[inv], v[inv]
        return pos, vel

    def position_unit(self, t_us: np.ndarray | float) -> np.ndarray:
        return self.state_unit(t_us)[0]
