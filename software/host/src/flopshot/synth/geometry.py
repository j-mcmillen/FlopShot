"""Session geometry: the fixture frame and the target frame in the unit frame.

vision-frames.md sections 3, 6, 7 and 12:

- ``p_unit = R_unit_fixture @ p_fixture + t_unit_fixture`` (section 6.2).
- Aim = column 1 of ``R_unit_fixture``, level = column 3, distance = ``|t_unit_fixture|``
  (section 6.3).
- Target frame: origin ``p0_unit`` (the ball at rest), axes parallel to the fixture frame
  (section 7): ``p_target = R_unit_fixture^T (p_unit - p0_unit)``,
  ``v_target = R_unit_fixture^T v_unit``.

``place_unit`` makes a session geometry from simple values (distance, height, position along the
target line, turn and tilt). It takes the image directions from the hand of the player
(vision-frames.md sections 12 and 13), not from a fixed value.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np

from flopshot.synth.constants import DISTANCE_MAX_M, DISTANCE_MIN_M

Hand = Literal["right", "left"]


@dataclass(frozen=True, slots=True, eq=False)
class SessionGeometry:
    """``R_unit_fixture`` and ``t_unit_fixture`` (vision-design.md section 6.6 names)."""

    R_unit_fixture: np.ndarray
    t_unit_fixture: np.ndarray

    def __post_init__(self) -> None:
        r = np.asarray(self.R_unit_fixture, dtype=np.float64).reshape(3, 3)
        t = np.asarray(self.t_unit_fixture, dtype=np.float64).reshape(3)
        if not np.allclose(r.T @ r, np.eye(3), atol=1e-6) or np.linalg.det(r) < 0:
            raise ValueError("R_unit_fixture must be a rotation matrix (section 6.2)")
        object.__setattr__(self, "R_unit_fixture", r)
        object.__setattr__(self, "t_unit_fixture", t)

    @property
    def distance_m(self) -> float:
        """``|t_unit_fixture|`` (vision-frames.md section 6.3)."""
        return float(np.linalg.norm(self.t_unit_fixture))

    @property
    def aim_unit(self) -> np.ndarray:
        return self.R_unit_fixture[:, 0].copy()

    @property
    def level_unit(self) -> np.ndarray:
        return self.R_unit_fixture[:, 2].copy()

    def fixture_to_unit(self, p_fixture_m: np.ndarray) -> np.ndarray:
        p = np.asarray(p_fixture_m, dtype=np.float64)
        return p @ self.R_unit_fixture.T + self.t_unit_fixture

    def unit_to_fixture(self, p_unit_m: np.ndarray) -> np.ndarray:
        p = np.asarray(p_unit_m, dtype=np.float64)
        return (p - self.t_unit_fixture) @ self.R_unit_fixture

    def dir_to_unit(self, v_fixture: np.ndarray) -> np.ndarray:
        """A direction (velocity, spin vector, gravity) of the fixture or target frame."""
        return np.asarray(v_fixture, dtype=np.float64) @ self.R_unit_fixture.T

    def dir_to_fixture(self, v_unit: np.ndarray) -> np.ndarray:
        return np.asarray(v_unit, dtype=np.float64) @ self.R_unit_fixture

    def unit_to_target(self, p_unit_m: np.ndarray, p0_unit_m: np.ndarray) -> np.ndarray:
        """``p_target = R_unit_fixture^T (p_unit - p0_unit)`` (section 7)."""
        return (np.asarray(p_unit_m, dtype=np.float64) - p0_unit_m) @ self.R_unit_fixture

    def unit_origin_fixture(self) -> np.ndarray:
        """The unit origin in the fixture frame: ``-R_unit_fixture^T t_unit_fixture``."""
        return -(self.t_unit_fixture @ self.R_unit_fixture)


def nominal_R_unit_fixture(hand: Hand = "right") -> np.ndarray:
    """The nominal orientation (vision-frames.md section 12, section 13 for the left hand)."""
    if hand == "right":
        return np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]])
    return np.array([[-1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, -1.0, 0.0]])


def _rot(axis: np.ndarray, angle_rad: float) -> np.ndarray:
    a = axis / np.linalg.norm(axis)
    k = np.array([[0.0, -a[2], a[1]], [a[2], 0.0, -a[0]], [-a[1], a[0], 0.0]])
    return np.eye(3) + math.sin(angle_rad) * k + (1.0 - math.cos(angle_rad)) * (k @ k)


def place_unit(
    distance_m: float = 0.6,
    *,
    height_m: float = 0.10,
    along_m: float = 0.0,
    look_at_fixture_m: tuple[float, float, float] | None = None,
    roll_deg: float = 0.0,
    hand: Hand = "right",
    check_range: bool = True,
) -> SessionGeometry:
    """A session geometry from the position and the orientation of camera A.

    - ``distance_m``: ``|t_unit_fixture|``, from camera A to the reference point (0.5 m to
      0.7 m, vision-frames.md section 6.3; ``check_range=False`` permits other values for a
      study).
    - ``height_m``: the height of camera A above the mat (fixture Z).
    - ``along_m``: the position of camera A along the target line (fixture X).
    - The unit is on the side opposite the player: fixture -Y for a right-handed player, +Y for
      a left-handed player (sections 12 and 13).
    - ``look_at_fixture_m``: the point on the optical axis. Default: 0.10 m from the reference
      point toward the target, 0.03 m above the mat, so that the ball at rest is in the part of
      the image where the club comes from (section 12).
    - Each camera is upright (section 14): the image +X is horizontal; then ``roll_deg`` turns
      the camera about its optical axis.
    """
    if check_range and not (DISTANCE_MIN_M <= distance_m <= DISTANCE_MAX_M):
        raise ValueError(
            f"distance {distance_m} m is out of the range {DISTANCE_MIN_M} to {DISTANCE_MAX_M} m"
        )
    lateral2 = distance_m**2 - along_m**2 - height_m**2
    if lateral2 <= 0:
        raise ValueError("height_m and along_m are too large for distance_m")
    side = -1.0 if hand == "right" else 1.0
    toward_target = 1.0 if hand == "right" else -1.0
    c_f = np.array([along_m, side * math.sqrt(lateral2), height_m])
    if look_at_fixture_m is None:
        look = np.array([0.10, 0.0, 0.03])
    else:
        look = np.asarray(look_at_fixture_m, dtype=np.float64)
    z = look - c_f
    z /= np.linalg.norm(z)
    up = np.array([0.0, 0.0, 1.0])
    x = np.cross(z, up)
    if np.linalg.norm(x) < 1e-9:
        raise ValueError("the optical axis must not be vertical")
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    r_fixture_cam = np.stack([x, y, z], axis=1)
    if roll_deg:
        r_fixture_cam = _rot(z, math.radians(roll_deg)) @ r_fixture_cam
    if r_fixture_cam[0, 0] * toward_target < math.sqrt(0.5):
        # The aim check of vision-frames.md section 6.5 would fail (``fixture_direction``).
        raise ValueError("the image x axis must go toward the target for this hand")
    r_unit_fixture = r_fixture_cam.T
    t_unit_fixture = -r_unit_fixture @ c_f
    return SessionGeometry(r_unit_fixture, t_unit_fixture)
