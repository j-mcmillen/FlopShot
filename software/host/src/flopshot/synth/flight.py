"""Shot data, launch vectors and the flight of the ball.

Definitions and signs: vision-frames.md section 8 exactly (the truth uses the definitions of
``analysis.json``). The launch is in the target frame (section 7). The flight is calculated in
the unit frame through the session geometry, so that the positions in the unit frame and the
values in the target frame agree exactly with the formulas of sections 7 to 9.

Model of the flight (vision-design.md sections 8.4 and 9.6):

- Before ``launch_us`` the ball is at rest at ``p0_unit``. At ``launch_us`` it leaves ``p0_unit``
  with the launch velocity. ``launch_us`` is the time of vision-design.md section 8.4, step 5
  (the fitted path passes the centre of the ball at rest).
- Contact phase (optional, ``ShotSpec.contact_time_us`` = ``T`` more than 0; the club model of
  ``flopshot.synth.objects.club`` sets it, issue #166). The ball touches the club face from the
  impact ``impact_us`` to the separation ``separation_us = impact_us + T``. The force on the
  ball has the shape of a Beta(2, b) distribution over the contact time, ``b = 2 / e`` with
  ``e = ShotSpec.contact_restitution`` (the restitution along the face normal). With
  ``s = (t - impact_us) / T`` the speed is ``v F(s)``, ``F(s) = 1 - (1 - s)^b (1 + b s)``, and
  the distance along the launch direction is ``v T X(s)``, ``X`` the integral of ``F``
  (``contact_travel``). The time centre of the force is ``T e / (1 + e)`` after the impact: the
  free flight, extended back in time, passes the centre of the ball at rest at that time. That
  is ``launch_us`` of vision-design.md section 8.4 step 5. Thus ``impact_us = launch_us -
  T e / (1 + e)``. For ``e`` = 1 the force is symmetric and ``impact_us = launch_us - T/2``, as
  vision-design.md section 8.6 step 5 and assumption A9 (225 us for 450 us). For ``e`` less
  than 1 the force comes earlier: the ball and the face must separate with the compression 0
  (``flopshot.synth.objects.club``). The contact phase is fixed to the free flight at the
  separation (the same position and velocity, also with gravity and drag): before the
  separation the position is the flight position at the separation less
  ``v_sep T (X(1) - X(s))``. Thus the position and the velocity are continuous at the
  separation. At the impact the ball is less than ``g T^2`` (2 um for 450 us) from
  ``p0_unit``: not visible. ``T`` = 0 is the model without contact (the impact at
  ``launch_us``), as before.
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
#: The largest restitution of the contact phase (the force shape needs ``b = 2 / e`` of 1 or more).
CONTACT_RESTITUTION_MAX = 2.0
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
    ``contact_time_us``: the contact time of the club and the ball (0: no contact phase).
    ``contact_restitution``: ``e`` of the force shape. The club model sets the two (issue #166).
    See the module text.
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
    contact_time_us: float = 0.0
    contact_restitution: float = 1.0

    def __post_init__(self) -> None:
        if not (math.isfinite(self.contact_time_us) and self.contact_time_us >= 0.0):
            raise ValueError("contact_time_us must be 0 or more")
        if not 0.0 < self.contact_restitution <= CONTACT_RESTITUTION_MAX:
            raise ValueError(
                f"contact_restitution must be more than 0, {CONTACT_RESTITUTION_MAX} max"
            )

    @property
    def impact_us(self) -> float:
        """The start of the contact (``launch_us`` without a contact phase)."""
        return impact_time_us(self.launch_us, self.contact_time_us, self.contact_restitution)

    @property
    def separation_us(self) -> float:
        """The end of the contact: the ball leaves the face (``launch_us`` without contact)."""
        return self.impact_us + float(self.contact_time_us)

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
            contact_time_us=float(self.contact_time_us),
            contact_restitution=float(self.contact_restitution),
        )


def impact_time_us(launch_us: float, contact_time_us: float, restitution: float) -> float:
    """``launch_us - T e / (1 + e)``: the start of the contact (module text)."""
    if contact_time_us == 0.0:
        return float(launch_us)
    return float(launch_us) - float(contact_time_us) * restitution / (1.0 + restitution)


def contact_travel(s: np.ndarray | float, restitution: float) -> tuple[np.ndarray, np.ndarray]:
    """The contact phase for the part ``s`` (0 to 1) of the contact time ``T`` (module text):
    the distance ``X(s)`` in units of ``v T`` (``X(1) = 1 / (1 + e)``) and the speed ``F(s)`` in
    units of ``v`` (0 to 1). The force has the shape of a Beta(2, b) distribution,
    ``b = 2 / e``."""
    ss = np.clip(np.asarray(s, dtype=np.float64), 0.0, 1.0)
    b = 2.0 / restitution
    q = 1.0 - ss
    qb = q**b
    speed = 1.0 - qb * (1.0 + b * ss)
    dist = ss - (1.0 - qb * q) + b * (1.0 - qb * q * q) / (b + 2.0)
    return dist, speed


@dataclass(frozen=True, slots=True, eq=False)
class BallFlight:
    """Position of the ball centre in the unit frame at controller times."""

    p0_unit_m: np.ndarray
    v_unit_mps: np.ndarray
    g_unit_mps2: np.ndarray
    launch_us: float
    drag_k_per_m: float = 0.0
    max_step_s: float = 20e-6
    contact_time_us: float = 0.0
    contact_restitution: float = 1.0

    @property
    def impact_us(self) -> float:
        return impact_time_us(self.launch_us, self.contact_time_us, self.contact_restitution)

    @property
    def separation_us(self) -> float:
        return self.impact_us + self.contact_time_us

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
        if self.contact_time_us > 0.0:
            return self._with_contact(t, pos, vel)
        moving = t > self.launch_us
        if np.any(moving):
            tau = (t[moving] - self.launch_us) * 1e-6
            uniq, inv = np.unique(tau, return_inverse=True)
            p, v = self._state(uniq)
            pos[moving], vel[moving] = p[inv], v[inv]
        return pos, vel

    def _with_contact(
        self, t: np.ndarray, pos: np.ndarray, vel: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray]:
        """``state_unit`` with the contact phase (see the module text)."""
        big_t = self.contact_time_us * 1e-6
        e = self.contact_restitution
        free = t >= self.separation_us
        contact = (t > self.impact_us) & ~free
        taus = [(self.separation_us - self.launch_us) * 1e-6]
        if np.any(free):
            taus += list((t[free] - self.launch_us) * 1e-6)
        uniq, inv = np.unique(np.asarray(taus), return_inverse=True)
        inv = inv.reshape(-1)
        p, v = self._state(uniq)
        p_sep, v_sep = p[inv[0]], v[inv[0]]
        if np.any(free):
            pos[free], vel[free] = p[inv[1:]], v[inv[1:]]
        if np.any(contact):
            x, dx = contact_travel((t[contact] - self.impact_us) / self.contact_time_us, e)
            x_end = 1.0 / (1.0 + e)
            pos[contact] = p_sep - v_sep * (big_t * (x_end - x))[:, None]
            vel[contact] = v_sep * dx[:, None]
        return pos, vel

    def position_unit(self, t_us: np.ndarray | float) -> np.ndarray:
        return self.state_unit(t_us)[0]
