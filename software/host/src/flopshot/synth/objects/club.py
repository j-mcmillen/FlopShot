"""The club head and the shaft, before and after the impact (task V2-T3, issue #71).

vision-plan.md section 4.8 and vision-design.md section 5 (fact 2): after the impact the club
head follows the ball and can cover the first images of the ball (quality flag
``club_overlap``, vision-design.md section 10.1). The club comes to the ball from the left of
the image for a right-handed player (vision-frames.md section 12); the side of the player
comes from the hand of the player (section 13).

Model (simple shape, first values, not measured):

- The head is an ellipsoid. At the address it has its depth along the target line (fixture
  +X), its length from the heel to the toe across the target line (heel on the side of the
  player) and its height along fixture +Z. The shaft is a cylinder from the hosel (at the heel,
  above the centre of the head) to the hands.
- The club reference point is the centre of the face: the front point of the head ellipsoid.
  At the impact it touches the ball: it is ``ball_radius`` behind the centre of the ball at
  rest (fixture -X).
- The swing arc is a circle in the swing plane. The swing plane contains the target line and
  the direction from the ball to the hands (``plane_deg`` above the horizontal, to the side
  of the player). The lowest point of the arc is the reference point at the impact (attack
  angle 0). The radius is the shaft length plus ``ARM_M``.
- The full club (head and shaft) turns about the axis of the arc. Before the impact the
  reference point moves with ``ShotSpec.club_speed_mps``. After the impact it moves with
  ``club_speed_mps x speed_after_factor`` (default 0.8, slower than the ball: the ball speed
  is about 1.2 to 1.5 times the club speed). The impact is at ``ShotSpec.launch_us``: the
  model has no contact time.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from flopshot.storage.fields import FLASH_KEY
from flopshot.synth.camera import CAMERAS, Cam, StereoRig
from flopshot.synth.flight import ShotSpec
from flopshot.synth.geometry import Hand, SessionGeometry
from flopshot.synth.objects.common import covered_fraction, hand_of, image_point_json, vec
from flopshot.synth.objects.shapes import Cylinder, Ellipsoid, nearest, rotation
from flopshot.synth.scene import Hit, Rect, rect_of_points_3d
from flopshot.synth.shot import ShotTruth

#: The length from the hands to the centre of the arc (the arm), added to the shaft length.
ARM_M = 0.60


@dataclass(frozen=True, slots=True)
class ClubShape:
    """The simple shape of one kind of club (first values)."""

    kind: str
    head_depth_m: float
    head_length_m: float
    head_height_m: float
    shaft_length_m: float
    plane_deg: float
    shaft_radius_m: float = 0.0065
    head_albedo: float = 0.35
    shaft_albedo: float = 0.45

    @property
    def arc_radius_m(self) -> float:
        return self.shaft_length_m + ARM_M


CLUB_SHAPES: dict[str, ClubShape] = {
    "driver": ClubShape("driver", 0.110, 0.120, 0.060, 1.14, 45.0),
    "iron": ClubShape("iron", 0.030, 0.078, 0.048, 0.95, 55.0),
    "wedge": ClubShape("wedge", 0.032, 0.080, 0.055, 0.90, 58.0),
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
    """The club head object of a session. ``kind``: a key of ``CLUB_SHAPES``, or None for the
    kind from the club label of the record (``club_kind``). ``shaft``: draw the shaft."""

    kind: str | None = None
    speed_after_factor: float = 0.8
    shaft: bool = True
    head_albedo: float | None = None

    def __post_init__(self) -> None:
        if self.kind is not None and self.kind not in CLUB_SHAPES:
            raise ValueError(f"the club kind must be one of {', '.join(CLUB_SHAPES)}")
        if not 0.0 < self.speed_after_factor <= 1.0:
            raise ValueError("speed_after_factor must be more than 0 and 1 or less")


@dataclass(frozen=True, slots=True, eq=False)
class ClubPath:
    """The swing arc in the fixture frame (see the module text)."""

    face_impact_fixture_m: np.ndarray
    centre_fixture_m: np.ndarray
    axis_fixture: np.ndarray
    radius_m: float
    speed_mps: float
    speed_after_mps: float
    impact_us: float

    def angle_rad(self, t_us: np.ndarray) -> np.ndarray:
        """The turn of the club from its position at the impact (positive to the target)."""
        tau = (np.asarray(t_us, dtype=np.float64) - self.impact_us) * 1e-6
        speed = np.where(tau < 0.0, self.speed_mps, self.speed_after_mps)
        return tau * speed / self.radius_m

    def rotations(self, t_us: np.ndarray) -> np.ndarray:
        """(N, 3, 3): fixture frame of the address to the fixture frame at the times."""
        return rotation(self.axis_fixture, self.angle_rad(np.atleast_1d(t_us)))

    def place(self, p_fixture_m: np.ndarray, t_us: np.ndarray) -> np.ndarray:
        """Points of the club at the address (N, 3) or one point (3,) at the times (N,)."""
        r = self.rotations(t_us)
        c = self.centre_fixture_m
        p = np.broadcast_to(np.asarray(p_fixture_m, dtype=np.float64), (r.shape[0], 3))
        return c + np.einsum("nij,nj->ni", r, p - c)

    def face_fixture_m(self, t_us: np.ndarray) -> np.ndarray:
        return self.place(self.face_impact_fixture_m, np.atleast_1d(t_us))

    def face_velocity_fixture_mps(self, t_us: np.ndarray) -> np.ndarray:
        t = np.atleast_1d(np.asarray(t_us, dtype=np.float64))
        p = self.face_fixture_m(t) - self.centre_fixture_m
        tau = (t - self.impact_us) * 1e-6
        w = np.where(tau < 0.0, self.speed_mps, self.speed_after_mps) / self.radius_m
        return np.cross(self.axis_fixture[None, :] * w[:, None], p)


def club_path(
    shot: ShotSpec, shape: ClubShape, hand: Hand, speed_after_factor: float = 0.8
) -> ClubPath:
    if shot.club_speed_mps is None or not shot.club_speed_mps > 0.0:
        raise ValueError("the club head needs ShotSpec.club_speed_mps (more than 0)")
    side = 1.0 if hand == "right" else -1.0
    p0 = np.asarray(shot.ball_fixture_m, dtype=np.float64)
    face = p0 - np.array([shot.ball_radius_m, 0.0, 0.0])
    a = math.radians(shape.plane_deg)
    toward_hands = np.array([0.0, side * math.cos(a), math.sin(a)])
    r = shape.arc_radius_m
    axis = np.cross(np.array([1.0, 0.0, 0.0]), toward_hands)
    return ClubPath(
        face_impact_fixture_m=face,
        centre_fixture_m=face + r * toward_hands,
        axis_fixture=axis / np.linalg.norm(axis),
        radius_m=r,
        speed_mps=float(shot.club_speed_mps),
        speed_after_mps=float(shot.club_speed_mps) * speed_after_factor,
        impact_us=float(shot.launch_us),
    )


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

    def _parts(self) -> tuple[Ellipsoid, Cylinder | None]:
        """Head and shaft at the address (the position at the impact)."""
        s = self.shape
        side = 1.0 if self.hand == "right" else -1.0
        face = self.path.face_impact_fixture_m
        centre = face - np.array([s.head_depth_m / 2.0, 0.0, 0.0])
        albedo = s.head_albedo if self.head_albedo is None else self.head_albedo
        head = Ellipsoid(
            centre,
            (s.head_depth_m / 2.0, s.head_length_m / 2.0, s.head_height_m / 2.0),
            albedo=albedo,
        )
        if not self.shaft:
            return head, None
        hosel = centre + np.array([0.0, side * 0.40 * s.head_length_m, 0.30 * s.head_height_m])
        axis = self.path.centre_fixture_m - hosel
        axis /= np.linalg.norm(axis)
        shaft = Cylinder(hosel, axis, s.shaft_radius_m, s.shaft_length_m, s.shaft_albedo)
        return head, shaft

    def moves(self, t0_us: float, t1_us: float) -> bool:
        return True

    def bounds(self, rig: StereoRig, cam: Cam, t0_us: float, t1_us: float) -> Rect | None:
        head, shaft = self._parts()
        pts = head.corners()
        if shaft is not None:
            pts = np.concatenate([pts, shaft.corners()])
        times = np.array([t0_us, 0.5 * (t0_us + t1_us), t1_us])
        placed = np.concatenate([self.path.place(pts, np.full(len(pts), t)) for t in times])
        return rect_of_points_3d(rig, cam, self.geometry.fixture_to_unit(placed), pad_px=3)

    def intersect(self, origin: np.ndarray, dirs: np.ndarray, t_us: np.ndarray) -> Hit:
        g = self.geometry
        o = g.unit_to_fixture(origin)
        d = g.dir_to_fixture(dirs)
        uniq, inv = np.unique(np.asarray(t_us, dtype=np.float64), return_inverse=True)
        rot = self.path.rotations(uniq)  # address -> now
        c = self.path.centre_fixture_m
        head, shaft = self._parts()
        parts = [head] if shaft is None else [head, shaft]
        # Rays into the frame of the address: p_addr = R^T (p - c) + c.
        if uniq.size == 1:
            r = rot[0]
            h = nearest(parts, c + (o - c) @ r, d @ r)
            return Hit(h.dist, g.dir_to_unit(h.normal @ r.T), h.albedo)
        rt = np.transpose(rot, (0, 2, 1))[inv]
        o_a = c + np.einsum("nij,nj->ni", rt, np.broadcast_to(o - c, d.shape))
        d_a = np.einsum("nij,nj->ni", rt, d)
        h = nearest(parts, o_a, d_a)
        n_now = np.einsum("nij,nj->ni", rot[inv], h.normal)
        return Hit(h.dist, g.dir_to_unit(n_now), h.albedo)


def make_club(
    shot: ShotSpec,
    geometry: SessionGeometry,
    options: ClubOptions,
    club_label: str | None = None,
) -> ClubHead:
    hand = hand_of(geometry)
    shape = CLUB_SHAPES[options.kind or club_kind(club_label)]
    return ClubHead(
        geometry,
        club_path(shot, shape, hand, options.speed_after_factor),
        shape,
        hand,
        shaft=options.shaft,
        head_albedo=options.head_albedo,
    )


def club_truth(club: ClubHead, truth: ShotTruth, rig: StereoRig) -> dict[str, Any]:
    """The truth of the club head (shot record format section 13: ``objects.club``).

    For each flash: the reference point (the centre of the face) in the fixture frame and in
    the unit frame, its velocity, its image in each camera, and the part of the ball
    silhouette that the club covers in each camera (0 to 1).
    """
    g, path = club.geometry, club.path
    flashes = []
    for f in truth.flashes:
        t = float(f.flash.t_us)
        p_f = path.face_fixture_m(np.array([t]))[0]
        p_u = g.fixture_to_unit(p_f)
        v_u = g.dir_to_unit(path.face_velocity_fixture_mps(np.array([t]))[0])
        cams: dict[Cam, Any] = {}
        for cam in CAMERAS:
            cover = covered_fraction(rig, cam, f.p_unit_m, truth.shot.ball_radius_m, club, t)
            cams[cam] = {**image_point_json(rig, cam, p_u), "ball_covered": cover}
        flashes.append(
            {
                FLASH_KEY: int(f.flash.flash),
                "t_us": t,
                "before_impact": bool(t < path.impact_us),
                "p_fixture_m": vec(p_f),
                "p_unit_m": vec(p_u),
                "v_unit_mps": vec(v_u),
                "cameras": cams,
            }
        )
    s = club.shape
    return {
        "kind": s.kind,
        "hand": club.hand,
        "club_speed_mps": float(path.speed_mps),
        "speed_after_mps": float(path.speed_after_mps),
        "contact_us": float(path.impact_us),
        "arc": {
            "centre_fixture_m": vec(path.centre_fixture_m),
            "axis_fixture": vec(path.axis_fixture),
            "radius_m": float(path.radius_m),
            "plane_deg": float(s.plane_deg),
        },
        "head": {
            "depth_m": s.head_depth_m,
            "length_m": s.head_length_m,
            "height_m": s.head_height_m,
            "shaft": bool(club.shaft),
            "shaft_length_m": s.shaft_length_m,
        },
        "flashes": flashes,
    }
