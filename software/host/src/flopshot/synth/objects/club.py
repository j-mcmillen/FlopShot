"""The club head, the hosel and the shaft, before, during and after the impact (task V2-T3,
issue #71; the model of the impact: issue #166).

vision-plan.md section 4.8 and vision-design.md section 5 (fact 2): after the impact the club
head follows the ball and can cover ball images (quality flag ``club_overlap``, vision-design.md
section 10.1). The club comes to the ball from the left of the image for a right-handed player
(vision-frames.md section 12); the side of the player comes from the hand of the player
(section 13).

Physics of the impact (first values from the sources below; not measured with this system)
-----------------------------------------------------------------------------------------

- Contact time. Roberts, Jones and Rothberg (2001, "Measurement of contact time in short
  duration sports ball impacts", Loughborough University) measured 446 us for a titanium driver
  at 44.7 m/s with a ball of compression 100 (490 us with compression 80), and a contact time
  that decreases by approximately 65 us from 31 m/s to 54 m/s. The USGA ("What happens in the
  collision between club and ball", 2025) gives approximately 500 us. vision-design.md
  assumption A9 uses 450 us. Model: the Hertz contact law, ``T = 446 us x (44.7 m/s /
  v_n)^0.2``, with ``v_n`` the speed of the face toward the ball along the face normal
  (``V cos(loft)`` for a square face). This gives 449 us for a driver at 45 m/s and 480 us for
  a pitching wedge at 37 m/s (the Hertz law gives 49 us from 31 m/s to 54 m/s: near the
  measured 65 us).
- Force and ball travel. The force on the head is the force on the ball (Newton) and the ball
  is not compressed at the separation. With a coefficient of restitution ``e`` less than 1 the
  force must come earlier than the middle of the contact time: the model uses a Beta(2, 2/e)
  shape (``flopshot.synth.flight``). The ball moves ``v T / (1 + e)`` while it touches the
  face: 16 mm for a driver (66.6 m/s, 448 us, e = 0.85), 15 mm for a 7-iron, 13.5 mm for a
  pitching wedge. ``launch_us`` (vision-design.md section 8.4 step 5) is the impact plus
  ``T e / (1 + e)``: the free flight, extended back, passes the ball at rest at that time
  (206 us for the driver, 181 us to 185 us for the iron and the wedge). vision-design.md
  section 8.6 step 5 and assumption A9 use ``T / 2`` (225 us): this is correct for ``e`` = 1
  only.
- Loft and launch direction. The ball leaves between the club path and the face normal, near
  the face normal ("D-plane"). With an attack angle of 0 (the model), the vertical launch angle
  is ``k x dynamic loft``. TrackMan PGA Tour averages: driver launch 10.9 degrees with an
  attack angle of -1.3 degrees, 6-iron 14.1 degrees with -4.1 degrees (TrackMan Tour averages
  table); dynamic loft driver 12.8 degrees, 6-iron 20.2 degrees (TrackMan, "Dynamic loft").
  ``launch = k L + (1 - k) attack`` gives ``k`` = 0.86 (driver) and 0.75 (6-iron). The TrackMan
  optimizer values for a pitching wedge (launch 26.7 degrees, dynamic loft 36.7 degrees) give
  0.73. The model uses ``L = VLA / k`` and the face angle ``HLA / k`` (the same rule across
  the target line; the club path is along the target line).
- Head speed after the impact: momentum along the club path. ``m_head (V - V') = m_ball
  (v_ball . path)`` with ``m_ball`` = 45.93 g (the USGA maximum) and the head mass of each kind:
  198 g (1-wood), 265 g (6-iron), 300 g (wedge) (Clubmaker's Digest head weights, 2015: 1-wood
  198 g, 6-iron 265 g, pitching wedge 293 g to 305 g). The shaft and the hands are not in this
  sum: the head turns and bends the shaft during the contact. A driver at 45 m/s with a smash
  factor of 1.48 gives ``V'`` = 0.66 ``V``; then ``(v_ball - V') / V`` = 0.82, the coefficient of
  restitution limit of the USGA (0.822). A 7-iron gives 0.78 ``V``, a pitching wedge 0.82 ``V``.
- Head dimensions. The USGA limits for a wood head (Equipment Rules): 127 mm (5 in) or less heel
  to toe and more than front to back, 71 mm (2.8 in) or less high, 460 cm3. A 460 cm3 driver
  head is approximately 116 mm x 110 mm x 60 mm. An iron blade is approximately 76 mm to 80 mm
  heel to toe and 45 mm to 55 mm high at the toe (first values). The hosel of an iron is
  approximately 65 mm to 75 mm long.

The model
---------

- Head frame at the impact: the face normal ``n`` has the elevation ``L`` (dynamic loft) and the
  azimuth of the face angle. The reference point is the point of the face that touches the ball
  at the impact: ``p0 - R n`` (``p0`` the ball at rest, ``R`` its radius). The face is centred on
  the reference point from the heel to the toe (a centre strike). The bottom edge of the face is
  near the mat (the face moves up if the ball is too high for the face).
- Shapes (unions of simple solids, ``flopshot.synth.objects.shapes``):

  - ``driver`` (also the woods and the hybrids): a box for the front of the head (its front
    side is the face, ``face_width_m`` x ``face_height_m``), turned by the loft, and an
    ellipsoid for the body (level), behind the face.
  - ``iron`` and ``wedge``: a thin box for the blade (the face), turned by the loft, and a box
    for the back and the sole at the bottom of the blade, behind the face plane.
  - The hosel (a cylinder at the heel) and the shaft (a cylinder from the hosel to the hands).

  Each part is behind the face plane: only the face touches the ball.
- Swing arc: a circle in the swing plane. The swing plane contains the target line and the
  direction from the reference point to the hands (``plane_deg`` above the horizontal, to the
  side of the player). The lowest point of the arc is the reference point at the impact
  (attack angle 0, path along the target line). The radius is the shaft length plus ``ARM_M``.
  The full club turns about the axis of the arc.
- Speed along the arc: ``V`` before the impact. During the contact the head speed is
  ``V - (V - V') F(s)`` and the ball speed ``v F(s)`` (the same force shape, ``s`` the part of
  the contact time). The ball is compressed along the face normal by
  ``c = T V (path . n) (s - (1 + e_n) X(s))``, ``e_n = (v_n - V' (path . n)) / (V (path . n))``
  the restitution along the normal and ``v_n = v_ball . n``. ``c`` is 0 at the impact and at the
  separation: the ball is on the face during the contact (at the distance ``R - c`` from the
  face plane; the arc turns the face by approximately 0.5 degrees during the contact, which
  changes this by 0.03 mm at most). The largest ``c`` is 5.8 mm for a driver, 4.5 mm for a
  7-iron and 3.8 mm for a pitching wedge (the ball is a rigid sphere in the image: the face
  cuts it). After the separation the head moves with ``V'``.
- Without a contact phase (``ClubOptions.contact_time_us`` 0) the impact is at ``launch_us``:
  ``V`` before it and ``V'`` after it.

What the geometry gives (issue #166; the pull request has the hand calculation)
-------------------------------------------------------------------------------

The head covers a ball image only in a camera that is behind the face plane (the camera sees
the toe of the head between itself and the ball). With camera A 0.20 m behind the ball (the
limit of calibration-fixture-spec.md section 6.1), a driver covers approximately 50 % to 67 %
of the ball image at 0.5 m during the contact, 31 % to 48 % at 0.7 m; an iron and a wedge less
(28 % to 47 % at 0.5 m). After the separation the cover decreases to 0 in approximately 500 us
to 1000 us. The full ball image is never covered: that needs a toe of approximately 100 mm from
the impact point. A camera in front of the face plane (camera B of the decided arrangement, or
the cameras at the placement of the study) sees only the part that the face cuts from the
compressed ball (5 % or less).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from flopshot.storage.fields import FLASH_KEY
from flopshot.synth.camera import CAMERAS, Cam, StereoRig
from flopshot.synth.flight import CONTACT_RESTITUTION_MAX, ShotSpec, contact_travel
from flopshot.synth.geometry import Hand, SessionGeometry
from flopshot.synth.objects.common import covered_fraction, hand_of, image_point_json, vec
from flopshot.synth.objects.shapes import (
    Box,
    Cylinder,
    Ellipsoid,
    Shape,
    bounding_sphere,
    rotation,
)
from flopshot.synth.scene import Hit, Rect, rect_of_points_3d
from flopshot.synth.shot import ShotTruth

#: The length from the hands to the centre of the arc (the arm), added to the shaft length.
ARM_M = 0.60
#: The mass of the ball: the USGA maximum, 45.93 g (``flight.DragModel`` uses the same value).
BALL_MASS_KG = 0.04593
#: The contact time at the reference speed (Roberts et al. 2001: titanium driver, 44.7 m/s,
#: ball compression 100) and the exponent of the Hertz law.
CONTACT_REF_US = 446.0
CONTACT_REF_SPEED_MPS = 44.7
CONTACT_EXPONENT = -0.2
#: The height of the bottom edge of the face above the mat at the impact.
FACE_BOTTOM_M = 0.003
#: The number of pieces of the shaft for the rectangles of the renderer (``bounds_pieces``).
SHAFT_PIECES = 8
#: The reference point stays this far inside the face outline (a ball that is teed high moves
#: the face up).
FACE_MARGIN_M = 0.005


@dataclass(frozen=True, slots=True)
class ClubShape:
    """The shape and the mass of one kind of club head (first values, see the module text).

    ``length_m``: heel to toe; ``depth_m``: front to back; ``height_m``: the full height.
    ``face_*``: the face (the front side of the face box). ``face_depth_m``: the thickness of the
    face box (the blade of an iron). ``back_*``: the box behind the blade (iron, wedge; 0 for a
    driver). ``body``: an ellipsoid body (driver). ``launch_ratio``: ``k`` of the module text.
    """

    kind: str
    head_mass_kg: float
    launch_ratio: float
    length_m: float
    depth_m: float
    height_m: float
    face_width_m: float
    face_height_m: float
    face_depth_m: float
    back_depth_m: float
    back_height_m: float
    body: bool
    hosel_length_m: float
    hosel_radius_m: float
    shaft_length_m: float
    plane_deg: float
    shaft_radius_m: float = 0.0065
    head_albedo: float = 0.35
    shaft_albedo: float = 0.45

    @property
    def arc_radius_m(self) -> float:
        return self.shaft_length_m + ARM_M


CLUB_SHAPES: dict[str, ClubShape] = {
    "driver": ClubShape(
        "driver",
        head_mass_kg=0.198,
        launch_ratio=0.86,
        length_m=0.116,
        depth_m=0.110,
        height_m=0.060,
        face_width_m=0.100,
        face_height_m=0.055,
        face_depth_m=0.025,
        back_depth_m=0.0,
        back_height_m=0.0,
        body=True,
        hosel_length_m=0.045,
        hosel_radius_m=0.0075,
        shaft_length_m=1.14,
        plane_deg=45.0,
    ),
    "iron": ClubShape(
        "iron",
        head_mass_kg=0.265,
        launch_ratio=0.75,
        length_m=0.078,
        depth_m=0.024,
        height_m=0.048,
        face_width_m=0.076,
        face_height_m=0.046,
        face_depth_m=0.008,
        back_depth_m=0.016,
        back_height_m=0.016,
        body=False,
        hosel_length_m=0.068,
        hosel_radius_m=0.0065,
        shaft_length_m=0.95,
        plane_deg=55.0,
    ),
    "wedge": ClubShape(
        "wedge",
        head_mass_kg=0.300,
        launch_ratio=0.73,
        length_m=0.080,
        depth_m=0.030,
        height_m=0.056,
        face_width_m=0.078,
        face_height_m=0.054,
        face_depth_m=0.008,
        back_depth_m=0.022,
        back_height_m=0.014,
        body=False,
        hosel_length_m=0.072,
        hosel_radius_m=0.0065,
        shaft_length_m=0.90,
        plane_deg=58.0,
    ),
}

_WEDGES = ("PW", "GW", "SW", "LW")


def club_kind(club: str | None) -> str:
    """The club shape for a club name of shot record format section 7: ``DR`` and the woods
    (``3W``) and hybrids are ``"driver"``-like heads, the wedges ``"wedge"``, the rest
    ``"iron"``."""
    if club is None:
        return "iron"
    c = club.upper()
    if c == "DR" or (c.endswith("W") and c not in _WEDGES) or c.endswith("H"):
        return "driver"
    if c in _WEDGES:
        return "wedge"
    return "iron"


@dataclass(frozen=True, slots=True)
class ClubOptions:
    """The club head object of a session.

    ``kind``: a key of ``CLUB_SHAPES``, or None for the kind from the club label of the record
    (``club_kind``). ``shaft``: draw the shaft. ``head_mass_kg``: the head mass of the momentum
    (None: the value of the kind). ``contact_time_us``: None for the Hertz model of the module
    text, 0 for no contact phase (the impact at ``launch_us``), or a fixed time.
    """

    kind: str | None = None
    shaft: bool = True
    head_albedo: float | None = None
    head_mass_kg: float | None = None
    contact_time_us: float | None = None

    def __post_init__(self) -> None:
        if self.kind is not None and self.kind not in CLUB_SHAPES:
            raise ValueError(f"the club kind must be one of {', '.join(CLUB_SHAPES)}")
        if self.head_mass_kg is not None and not self.head_mass_kg > 0.0:
            raise ValueError("head_mass_kg must be more than 0")
        if self.contact_time_us is not None and not (
            math.isfinite(self.contact_time_us) and 0.0 <= self.contact_time_us <= 2000.0
        ):
            raise ValueError("contact_time_us must be 0 us to 2000 us")


# ---------------------------------------------------------------- the impact


@dataclass(frozen=True, slots=True, eq=False)
class Impact:
    """The face at the impact and the momentum (fixture frame; see the module text)."""

    loft_deg: float
    face_angle_deg: float
    normal: np.ndarray
    reference_m: np.ndarray
    speed_mps: float
    speed_after_mps: float
    head_mass_kg: float
    contact_time_us: float
    #: ``path . n`` and ``v_ball . n``.
    path_n: float
    ball_n_mps: float

    @property
    def restitution_n(self) -> float:
        """``e_n`` of the module text."""
        return (self.ball_n_mps - self.speed_after_mps * self.path_n) / (
            self.speed_mps * self.path_n
        )

    def compression_m(self, s: np.ndarray) -> np.ndarray:
        """``c`` at the parts ``s`` (0 to 1) of the contact time: ``T V (path . n) (s - (1 + e_n)
        X(s))`` (module text). 0 at the impact and at the separation."""
        ss = np.clip(np.asarray(s, dtype=np.float64), 0.0, 1.0)
        e = self.restitution_n
        x, _ = contact_travel(ss, e)
        t = self.contact_time_us * 1e-6
        return t * self.speed_mps * self.path_n * (ss - (1.0 + e) * x)

    def compression_max_m(self) -> float:
        return float(np.max(self.compression_m(np.linspace(0.0, 1.0, 2001))))


def contact_time_us(speed_mps: float, path_n: float) -> float:
    """The Hertz model of the contact time (module text) for the face speed ``speed_mps`` and
    ``path . n``."""
    v_n = speed_mps * path_n
    if not v_n > 0.0:
        raise ValueError("the face must move toward the ball")
    return CONTACT_REF_US * (CONTACT_REF_SPEED_MPS / v_n) ** (-CONTACT_EXPONENT)


def club_shape(options: ClubOptions, club_label: str | None) -> ClubShape:
    return CLUB_SHAPES[options.kind or club_kind(club_label)]


def impact(shot: ShotSpec, shape: ClubShape, options: ClubOptions) -> Impact:
    """The face, the momentum and the contact time of a shot (module text). The contact time
    comes from ``options`` (or the Hertz model), not from ``shot``."""
    if shot.club_speed_mps is None or not shot.club_speed_mps > 0.0:
        raise ValueError("the club head needs ShotSpec.club_speed_mps (more than 0)")
    k = shape.launch_ratio
    loft = shot.vla_deg / k
    face = shot.hla_deg / k
    if not 0.0 < loft < 80.0:
        raise ValueError(f"the dynamic loft {loft:.1f} degrees is not 0 to 80 degrees")
    lr, fr = math.radians(loft), math.radians(face)
    n = np.array([math.cos(lr) * math.cos(fr), -math.cos(lr) * math.sin(fr), math.sin(lr)])
    v_ball = shot.v_target_mps()
    mass = options.head_mass_kg if options.head_mass_kg is not None else shape.head_mass_kg
    v = float(shot.club_speed_mps)
    v_after = v - BALL_MASS_KG / mass * float(v_ball[0])
    path_n = float(n[0])
    ball_n = float(v_ball @ n)
    if not v_after > 0.0:
        raise ValueError("the momentum gives a head that stops: give a larger head mass")
    if not ball_n > v_after * path_n:
        raise ValueError("the shot data give a ball that does not leave the face")
    e_n = (ball_n - v_after * path_n) / (v * path_n)
    if e_n > CONTACT_RESTITUTION_MAX:
        raise ValueError(f"the shot data give a restitution of {e_n:.2f} (more than 2)")
    t = options.contact_time_us
    if t is None:
        t = contact_time_us(v, path_n)
    p0 = np.asarray(shot.ball_fixture_m, dtype=np.float64)
    return Impact(
        loft_deg=loft,
        face_angle_deg=face,
        normal=n,
        reference_m=p0 - shot.ball_radius_m * n,
        speed_mps=v,
        speed_after_mps=v_after,
        head_mass_kg=float(mass),
        contact_time_us=float(t),
        path_n=path_n,
        ball_n_mps=ball_n,
    )


def club_shot(shot: ShotSpec, options: ClubOptions, club_label: str | None = None) -> ShotSpec:
    """The shot with the contact time of the club model (``ShotSpec.contact_time_us``). Use it
    for the flight of the ball, the flash pattern and the controller records of a shot with the
    club head. ``launch_us`` does not change."""
    imp = impact(shot, club_shape(options, club_label), options)
    if imp.contact_time_us == 0.0:
        return replace(shot, contact_time_us=0.0, contact_restitution=1.0)
    return replace(shot, contact_time_us=imp.contact_time_us, contact_restitution=imp.restitution_n)


# ---------------------------------------------------------------- the swing arc


@dataclass(frozen=True, slots=True, eq=False)
class ClubPath:
    """The swing arc in the fixture frame and the distance along it (see the module text)."""

    face_impact_fixture_m: np.ndarray
    centre_fixture_m: np.ndarray
    axis_fixture: np.ndarray
    radius_m: float
    impact_us: float
    hit: Impact

    @property
    def speed_mps(self) -> float:
        return self.hit.speed_mps

    @property
    def speed_after_mps(self) -> float:
        return self.hit.speed_after_mps

    @property
    def contact_time_us(self) -> float:
        return self.hit.contact_time_us

    @property
    def separation_us(self) -> float:
        return self.impact_us + self.contact_time_us

    def _distance(self, t_us: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The distance of the reference point along the arc from the impact (m, positive to
        the target) and the speed (m/s) at the times."""
        h = self.hit
        tau = (np.asarray(t_us, dtype=np.float64) - self.impact_us) * 1e-6
        big_t = h.contact_time_us * 1e-6
        dist = np.where(tau < 0.0, tau * h.speed_mps, 0.0)
        speed = np.where(tau < 0.0, h.speed_mps, h.speed_after_mps)
        if big_t <= 0.0:
            after = tau >= 0.0
            dist = np.where(after, tau * h.speed_after_mps, dist)
            return dist, speed
        # Newton: the force on the head is the force on the ball (the same shape in time).
        s = tau / big_t
        x, f = contact_travel(s, h.restitution_n)
        loss = h.speed_mps - h.speed_after_mps
        inside = (tau >= 0.0) & (s < 1.0)
        dist = np.where(inside, h.speed_mps * tau - loss * big_t * x, dist)
        speed = np.where(inside, h.speed_mps - loss * f, speed)
        x_end = 1.0 / (1.0 + h.restitution_n)
        d_sep = (h.speed_mps - loss * x_end) * big_t
        after = s >= 1.0
        dist = np.where(after, d_sep + (tau - big_t) * h.speed_after_mps, dist)
        return dist, speed

    def angle_rad(self, t_us: np.ndarray) -> np.ndarray:
        """The turn of the club from its position at the impact (positive to the target)."""
        return self._distance(np.asarray(t_us, dtype=np.float64))[0] / self.radius_m

    def speed_at_mps(self, t_us: np.ndarray) -> np.ndarray:
        """The speed of the reference point along the arc."""
        return self._distance(np.asarray(t_us, dtype=np.float64))[1]

    def rotations(self, t_us: np.ndarray) -> np.ndarray:
        """(N, 3, 3): fixture frame of the impact to the fixture frame at the times."""
        return rotation(self.axis_fixture, self.angle_rad(np.atleast_1d(t_us)))

    def place(self, p_fixture_m: np.ndarray, t_us: np.ndarray) -> np.ndarray:
        """Points of the club at the impact (N, 3) or one point (3,) at the times (N,)."""
        r = self.rotations(t_us)
        c = self.centre_fixture_m
        p = np.broadcast_to(np.asarray(p_fixture_m, dtype=np.float64), (r.shape[0], 3))
        return c + np.einsum("nij,nj->ni", r, p - c)

    def face_fixture_m(self, t_us: np.ndarray) -> np.ndarray:
        """The reference point at the times."""
        return self.place(self.face_impact_fixture_m, np.atleast_1d(t_us))

    def normal_fixture(self, t_us: np.ndarray) -> np.ndarray:
        """The face normal at the times."""
        r = self.rotations(np.atleast_1d(t_us))
        return np.einsum("nij,j->ni", r, self.hit.normal)

    def face_velocity_fixture_mps(self, t_us: np.ndarray) -> np.ndarray:
        t = np.atleast_1d(np.asarray(t_us, dtype=np.float64))
        p = self.face_fixture_m(t) - self.centre_fixture_m
        w = self.speed_at_mps(t) / self.radius_m
        return np.cross(self.axis_fixture[None, :] * w[:, None], p)


def club_path(shot: ShotSpec, shape: ClubShape, hand: Hand, options: ClubOptions) -> ClubPath:
    """The arc of the club for the shot. The impact is at ``shot.impact_us``: the shot must
    have the contact time of the model (``club_shot``)."""
    imp = impact(shot, shape, options)
    same_e = imp.contact_time_us == 0.0 or math.isclose(
        imp.restitution_n, shot.contact_restitution, abs_tol=1e-12
    )
    if not math.isclose(imp.contact_time_us, shot.contact_time_us, abs_tol=1e-9) or not same_e:
        raise ValueError(
            "the contact phase of the shot is not the contact phase of the club: use club_shot"
        )
    side = 1.0 if hand == "right" else -1.0
    face = imp.reference_m
    a = math.radians(shape.plane_deg)
    toward_hands = np.array([0.0, side * math.cos(a), math.sin(a)])
    r = shape.arc_radius_m
    axis = np.cross(np.array([1.0, 0.0, 0.0]), toward_hands)
    return ClubPath(
        face_impact_fixture_m=face,
        centre_fixture_m=face + r * toward_hands,
        axis_fixture=axis / np.linalg.norm(axis),
        radius_m=r,
        impact_us=float(shot.impact_us),
        hit=imp,
    )


# ---------------------------------------------------------------- the head


@dataclass(frozen=True, slots=True, eq=False)
class HeadParts:
    """The solids of the club at the impact (fixture frame): the head (and the hosel), the
    shaft, and the face frame: ``toe`` (heel to toe) and ``up`` (along the face, up)."""

    head: tuple[Shape, ...]
    shaft: Cylinder | None
    toe: np.ndarray
    up: np.ndarray
    face_centre_m: np.ndarray
    face_bottom_u_m: float

    def all(self) -> tuple[Shape, ...]:
        return self.head if self.shaft is None else (*self.head, self.shaft)


def head_parts(
    path: ClubPath, shape: ClubShape, hand: Hand, *, shaft: bool, head_albedo: float | None
) -> HeadParts:
    """The parts of the module text at the impact."""
    s = shape
    imp = path.hit
    side = 1.0 if hand == "right" else -1.0
    n = imp.normal
    lr, fr = math.radians(imp.loft_deg), math.radians(imp.face_angle_deg)
    fwd = np.array([math.cos(fr), -math.sin(fr), 0.0])
    toe = -side * np.array([math.sin(fr), math.cos(fr), 0.0])
    zz = np.array([0.0, 0.0, 1.0])
    up = -math.sin(lr) * fwd + math.cos(lr) * zz
    ref = imp.reference_m
    albedo = s.head_albedo if head_albedo is None else head_albedo
    # The bottom edge of the face near the mat, with the reference point on the face.
    u_bottom = (FACE_BOTTOM_M - float(ref[2])) / math.cos(lr)
    u_bottom = min(max(u_bottom, FACE_MARGIN_M - s.face_height_m), -FACE_MARGIN_M)
    face_axes = np.stack([n, toe, up], axis=1)
    face_centre = ref + up * (u_bottom + s.face_height_m / 2.0)
    parts: list[Shape] = [
        Box(
            face_centre - n * (s.face_depth_m / 2.0),
            (s.face_depth_m / 2.0, s.face_width_m / 2.0, s.face_height_m / 2.0),
            face_axes,
            albedo,
        )
    ]
    if s.body:
        level = np.stack([fwd, toe, zz], axis=1)
        semi_x = (s.depth_m - s.face_depth_m / 2.0) / 2.0
        bottom = float(ref[2] + up[2] * u_bottom) - 0.001
        centre = face_centre - fwd * (s.face_depth_m / 2.0 + semi_x)
        centre[2] = bottom + s.height_m / 2.0
        parts.append(Ellipsoid(centre, (semi_x, s.length_m / 2.0, s.height_m / 2.0), level, albedo))
    if s.back_depth_m > 0.0:
        back_centre = (
            ref
            + up * (u_bottom + s.back_height_m / 2.0)
            - n * (s.face_depth_m + s.back_depth_m / 2.0)
        )
        parts.append(
            Box(
                back_centre,
                (s.back_depth_m / 2.0, 0.45 * s.face_width_m, s.back_height_m / 2.0),
                face_axes,
                albedo,
            )
        )
    # The hosel at the heel, toward the hands; then the shaft.
    heel = (
        ref
        - toe * (s.face_width_m / 2.0 - s.hosel_radius_m)
        + up * (u_bottom + 0.55 * s.face_height_m)
        - n * (s.face_depth_m / 2.0 + s.hosel_radius_m)
    )
    axis = path.centre_fixture_m - heel
    axis /= np.linalg.norm(axis)
    parts.append(Cylinder(heel, axis, s.hosel_radius_m, s.hosel_length_m, albedo))
    sh = None
    if shaft:
        base = heel + axis * s.hosel_length_m
        sh = Cylinder(
            base, axis, s.shaft_radius_m, s.shaft_length_m - s.hosel_length_m, s.shaft_albedo
        )
    return HeadParts(tuple(parts), sh, toe, up, face_centre, u_bottom)


@dataclass(frozen=True, slots=True, eq=False)
class ClubHead:
    """The club head (and the shaft) as a ``SceneObject``. Not static: it is cast again at
    each flash (vision-design.md section 5)."""

    geometry: SessionGeometry
    path: ClubPath
    shape: ClubShape
    hand: Hand
    shaft: bool = True
    head_albedo: float | None = None
    name: str = "club"
    static: bool = False
    parts: HeadParts = field(init=False, repr=False)
    #: The bounding sphere (centre, radius) of each part of ``parts.head`` (the quick test).
    spheres: tuple[tuple[np.ndarray, float], ...] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        parts = head_parts(
            self.path, self.shape, self.hand, shaft=self.shaft, head_albedo=self.head_albedo
        )
        object.__setattr__(self, "parts", parts)
        object.__setattr__(self, "spheres", tuple(bounding_sphere(p) for p in parts.head))

    def moves(self, t0_us: float, t1_us: float) -> bool:
        return True

    def bounds(self, rig: StereoRig, cam: Cam, t0_us: float, t1_us: float) -> Rect | None:
        pts = np.concatenate([p.corners() for p in self.parts.all()])
        times = np.array([t0_us, 0.5 * (t0_us + t1_us), t1_us])
        placed = np.concatenate([self.path.place(pts, np.full(len(pts), t)) for t in times])
        return rect_of_points_3d(rig, cam, self.geometry.fixture_to_unit(placed), pad_px=3)

    def bounds_pieces(
        self, rig: StereoRig, cam: Cam, t0_us: float, t1_us: float
    ) -> list[Rect] | None:
        """Smaller rectangles for the renderer (``scene`` module text): the head and the hosel,
        and the shaft in ``SHAFT_PIECES`` pieces. The shaft is thin and crosses the image: the
        box around it is much larger than its image."""
        sh = self.parts.shaft
        if sh is None:
            return None
        times = np.array([t0_us, 0.5 * (t0_us + t1_us), t1_us])

        def rect(pts: np.ndarray) -> Rect | None:
            placed = np.concatenate([self.path.place(pts, np.full(len(pts), t)) for t in times])
            return rect_of_points_3d(rig, cam, self.geometry.fixture_to_unit(placed), pad_px=3)

        out: list[Rect] = []
        head = rect(np.concatenate([p.corners() for p in self.parts.head]))
        if head is not None:
            out.append(head)
        step = sh.length_m / SHAFT_PIECES
        for j in range(SHAFT_PIECES):
            piece = Cylinder(sh.base + sh.axis * (j * step), sh.axis, sh.radius_m, step)
            r = rect(piece.corners())
            if r is not None:
                out.append(r)
        return out

    def quick_masks(
        self, origin: np.ndarray, dirs: np.ndarray, t_us: np.ndarray
    ) -> list[np.ndarray]:
        """The quick test of each part (``parts.all()``): the rays that can hit the part."""
        return self._quick(origin, dirs, t_us)[-1]

    def _quick(
        self, origin: np.ndarray, dirs: np.ndarray, t_us: np.ndarray
    ) -> tuple[
        np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, list[np.ndarray]
    ]:
        """The rays in the fixture frame, the times (``_ray_times``), the angle, cos and sin of
        each time, and the quick test of each part: a bounding sphere at the time of each ray,
        or the line of the shaft.

        Speed (the same numbers as the first method, bit for bit): the centres of the spheres
        and the shaft are turned in one call of ``_turn``; the spheres come from
        ``__post_init__``; ``d . d`` is calculated one time; with one time, the sign of ``cc``
        is one test. The masks must be the same: a different set of rays changes the input of a
        matrix product in ``intersect``, and the matrix product (BLAS) can then give other last
        bits for the other rays."""
        g = self.geometry
        o = g.unit_to_fixture(origin)
        d = g.dir_to_fixture(dirs)
        uniq, inv = _ray_times(t_us)
        ang = self.path.angle_rad(uniq)
        cos_u, sin_u = np.cos(ang), np.sin(ang)
        k = self.path.axis_fixture
        c = self.path.centre_fixture_m
        nu = uniq.size
        one = nu == 1
        shaft = self.parts.shaft
        pts = [centre - c for centre, _ in self.spheres]
        if shaft is not None:
            pts += [shaft.base - c, shaft.axis]
        n_pts = len(pts)
        turned = _turn(
            np.repeat(np.asarray(pts), nu, axis=0),
            k,
            np.tile(cos_u, n_pts),
            np.tile(sin_u, n_pts),
        ).reshape(n_pts, nu, 3)
        a: np.ndarray | None = None
        masks: list[np.ndarray] = []
        j = 0
        for shape in self.parts.all():
            if shape is shaft:
                masks.append(_near_line(shape, c + turned[-2], turned[-1], o, d, inv, nu))
                continue
            radius = self.spheres[j][1]
            cen = c + turned[j]
            j += 1
            oc = o[None, :] - (cen if one else cen[inv])
            b = np.einsum("ij,ij->i", d, oc)
            cc = np.einsum("ij,ij->i", oc, oc) - radius * radius
            if a is None:
                a = np.einsum("ij,ij->i", d, d)
            if one:
                # One time: ``cc`` has one value (the origin inside the sphere or not).
                m = b * b - a * cc >= 0.0
                if not cc[0] < 0.0:
                    m &= b < 0.0
            else:
                m = (b * b - a * cc >= 0.0) & ((cc < 0.0) | (b < 0.0))
            masks.append(m)
        return o, d, uniq, inv, ang, cos_u, sin_u, masks  # type: ignore[return-value]

    def intersect(self, origin: np.ndarray, dirs: np.ndarray, t_us: np.ndarray) -> Hit:
        """The first hit of each ray. Each part is tested only with the rays that pass a quick
        test at the time of each ray (``_quick``: a bounding sphere, or the line of the shaft);
        only these rays are turned into the frame of the impact, one time (one fixed axis:
        Rodrigues)."""
        g = self.geometry
        o, d, uniq, inv, ang, cos_u, sin_u, masks = self._quick(origin, dirs, t_us)  # type: ignore[misc]
        n_rays = d.shape[0]
        k = self.path.axis_fixture
        c = self.path.centre_fixture_m
        one = uniq.size == 1
        shapes = self.parts.all()
        any_part = masks[0].copy()
        for m in masks[1:]:
            any_part |= m
        sel = np.nonzero(any_part)[0]
        dist = np.full(n_rays, np.inf)
        normal_u = np.zeros((n_rays, 3))
        albedo = np.zeros(n_rays)
        if sel.size == 0:
            return Hit(dist, normal_u, albedo)
        # The candidate rays into the frame of the impact, one time: p_imp = R^T (p - c) + c.
        if one:
            r = rotation(k, float(ang[0]))
            o_a: np.ndarray = c + (o - c) @ r
            d_a = d[sel] @ r
        else:
            cs = cos_u[inv[sel]]
            sn = sin_u[inv[sel]]
            o_a = c + _turn(np.broadcast_to(o - c, (sel.size, 3)), k, cs, -sn)
            d_a = _turn(d[sel], k, cs, -sn)
        best = np.full(sel.size, np.inf)
        nrm = np.zeros((sel.size, 3))
        alb = np.zeros(sel.size)
        for shape, may in zip(shapes, masks, strict=True):
            sub = np.nonzero(may[sel])[0]
            if sub.size == 0:
                continue
            h = shape.hit(o_a if one else o_a[sub], d_a[sub])
            closer = h.dist < best[sub]
            idx = sub[closer]
            best[idx] = h.dist[closer]
            nrm[idx] = h.normal[closer]
            alb[idx] = h.albedo[closer]
        found = np.nonzero(np.isfinite(best))[0]
        if found.size:
            n_now = nrm[found] @ r.T if one else _turn(nrm[found], k, cs[found], sn[found])
            hit_rays = sel[found]
            dist[hit_rays] = best[found]
            normal_u[hit_rays] = g.dir_to_unit(n_now)
            albedo[hit_rays] = alb[found]
        return Hit(dist, normal_u, albedo)


def _ray_times(t_us: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The different times of the rays (sorted) and the index of the time of each ray
    (``np.unique``). All rays at one time (the usual case): no sort."""
    t = np.asarray(t_us, dtype=np.float64).reshape(-1)
    if t.size and t.min() == t.max():
        return t[:1].copy(), np.zeros(t.size, dtype=np.intp)
    uniq, inv = np.unique(t, return_inverse=True)
    return uniq, inv.reshape(-1)


def _near_line(
    cyl: Cylinder,
    base: np.ndarray,
    ax: np.ndarray,
    o: np.ndarray,
    d: np.ndarray,
    inv: np.ndarray,
    nk: int,
) -> np.ndarray:
    """Rays whose line passes within the radius of the axis of the cylinder at the time of
    each ray, and not far beyond its ends. ``base``, ``ax``: the base and the axis at each of
    the ``nk`` times. The test of the ends is calculated only for the rays near the line."""
    if nk > 1:
        base, ax = base[inv], ax[inv]
    else:
        base, ax = base[0], ax[0]
    w = o - base
    dx, dy, dz = d[:, 0], d[:, 1], d[:, 2]
    if nk > 1:
        ax_x, ax_y, ax_z = ax[:, 0], ax[:, 1], ax[:, 2]
        wx, wy, wz = w[:, 0], w[:, 1], w[:, 2]
    else:
        ax_x, ax_y, ax_z = ax
        wx, wy, wz = w
    # cr = d x ax
    cx = dy * ax_z - dz * ax_y
    cy = dz * ax_x - dx * ax_z
    cz = dx * ax_y - dy * ax_x
    nn = cx * cx + cy * cy + cz * cz
    num = cx * wx + cy * wy + cz * wz
    r2 = cyl.radius_m * cyl.radius_m
    near = (num * num <= r2 * nn) | (nn < 1e-18)
    j = np.nonzero(near)[0]
    if j.size == 0:
        return near
    # The point of the axis nearest to the ray line: in the length (with the radius).
    dx, dy, dz, nn = dx[j], dy[j], dz[j], nn[j]
    if nk > 1:
        ax_x, ax_y, ax_z = ax_x[j], ax_y[j], ax_z[j]
        wx, wy, wz = wx[j], wy[j], wz[j]
    dd = dx * dx + dy * dy + dz * dz
    da = dx * ax_x + dy * ax_y + dz * ax_z
    wa = wx * ax_x + wy * ax_y + wz * ax_z
    wd = wx * dx + wy * dy + wz * dz
    with np.errstate(divide="ignore", invalid="ignore"):
        s_axis = (dd * wa - da * wd) / nn
    near[j] = ~np.isfinite(s_axis) | (
        (s_axis >= -cyl.radius_m) & (s_axis <= cyl.length_m + cyl.radius_m)
    )
    return near


def _turn(v: np.ndarray, k: np.ndarray, cos: np.ndarray, sin: np.ndarray) -> np.ndarray:
    """Vectors ``v`` (N, 3) turned about the unit axis ``k`` by the angles with ``cos``, ``sin``
    (N,) (Rodrigues)."""
    kv = v @ k
    kxv = np.empty_like(v)
    kxv[:, 0] = k[1] * v[:, 2] - k[2] * v[:, 1]
    kxv[:, 1] = k[2] * v[:, 0] - k[0] * v[:, 2]
    kxv[:, 2] = k[0] * v[:, 1] - k[1] * v[:, 0]
    return v * cos[:, None] + kxv * sin[:, None] + np.outer(kv * (1.0 - cos), k)


def make_club(
    shot: ShotSpec,
    geometry: SessionGeometry,
    options: ClubOptions,
    club_label: str | None = None,
) -> ClubHead:
    """The club head for a shot. ``shot`` must have the contact time of the club model
    (``club_shot``)."""
    hand = hand_of(geometry)
    shape = club_shape(options, club_label)
    return ClubHead(
        geometry,
        club_path(shot, shape, hand, options),
        shape,
        hand,
        shaft=options.shaft,
        head_albedo=options.head_albedo,
    )


def club_truth(club: ClubHead, truth: ShotTruth, rig: StereoRig) -> dict[str, Any]:
    """The truth of the club head (shot record format section 13.4: ``objects.club``).

    For each flash: the reference point (the point of the face that touches the ball at the
    impact) in the fixture frame and in the unit frame, its velocity, the face normal, the
    distance of the ball from the face plane, its image in each camera, and the part of the
    ball silhouette that the club covers in each camera (0 to 1).
    """
    g, path = club.geometry, club.path
    imp = path.hit
    r_ball = truth.shot.ball_radius_m
    flashes = []
    for f in truth.flashes:
        t = float(f.flash.t_us)
        tt = np.array([t])
        p_f = path.face_fixture_m(tt)[0]
        n_f = path.normal_fixture(tt)[0]
        p_u = g.fixture_to_unit(p_f)
        v_u = g.dir_to_unit(path.face_velocity_fixture_mps(tt)[0])
        ball_f = g.unit_to_fixture(f.p_unit_m)
        cams: dict[Cam, Any] = {}
        for cam in CAMERAS:
            cover = covered_fraction(rig, cam, f.p_unit_m, r_ball, club, t)
            cams[cam] = {**image_point_json(rig, cam, p_u), "ball_covered": cover}
        flashes.append(
            {
                FLASH_KEY: int(f.flash.flash),
                "t_us": t,
                "before_impact": bool(t < path.impact_us),
                "in_contact": bool(path.impact_us <= t < path.separation_us),
                "p_fixture_m": vec(p_f),
                "p_unit_m": vec(p_u),
                "v_unit_mps": vec(v_u),
                "normal_unit": vec(g.dir_to_unit(n_f)),
                "ball_gap_m": float((ball_f - p_f) @ n_f - r_ball),
                "cameras": cams,
            }
        )
    s = club.shape
    return {
        "kind": s.kind,
        "hand": club.hand,
        "club_speed_mps": float(path.speed_mps),
        "speed_after_mps": float(path.speed_after_mps),
        "head_mass_kg": float(imp.head_mass_kg),
        "ball_mass_kg": BALL_MASS_KG,
        "loft_deg": float(imp.loft_deg),
        "face_angle_deg": float(imp.face_angle_deg),
        "launch_ratio": float(s.launch_ratio),
        "normal_fixture": vec(imp.normal),
        "reference_fixture_m": vec(imp.reference_m),
        "contact_us": float(path.impact_us),
        "separation_us": float(path.separation_us),
        "contact_time_us": float(path.contact_time_us),
        "restitution_normal": float(imp.restitution_n),
        "compression_max_m": float(imp.compression_max_m()),
        "arc": {
            "centre_fixture_m": vec(path.centre_fixture_m),
            "axis_fixture": vec(path.axis_fixture),
            "radius_m": float(path.radius_m),
            "plane_deg": float(s.plane_deg),
        },
        "head": {
            "depth_m": s.depth_m,
            "length_m": s.length_m,
            "height_m": s.height_m,
            "face_width_m": s.face_width_m,
            "face_height_m": s.face_height_m,
            "hosel_length_m": s.hosel_length_m,
            "shaft": bool(club.shaft),
            "shaft_length_m": s.shaft_length_m,
        },
        "flashes": flashes,
    }
