"""The plans of the shot sets: the fixed seeds, the shot data and the parameters of each set.

A plan is data only (no render): the shot data of each shot, the objects, the unit position and
the movement of the unit. ``flopshot.synth.sets.build`` makes a ``SessionSpec`` from a plan, a
profile, a distance and an image scale. The shot data of a set do not depend on the distance or
the profile: each distance and each profile get the same shots (the noise seeds are different
for each distance). Thus a comparison of two distances or two profiles uses the same shots.

All random values come from ``numpy.random.default_rng([seed, key])``. The plan uses only
the uniform values of the generator and the operations +, -, x and / (exact in IEEE 754 on each
platform). Thus the plan, and its hash (``spec_json``), is the same on Windows and on Linux.

The sets (vision-plan.md section 4.8.1 gives the purpose of each set and the later tasks that
use it):

``full-driver``, ``full-woods``, ``full-hybrids``, ``full-irons``, ``full-wedges``
    Full swings of the clubs of the group, in turn (``clubs.CLUB_GROUPS``).
``chips``
    Chips from 5 m/s to 33 m/s, the speeds stratified over the range (vision-plan.md, Vision 7).
``tee-offset``
    Full swings with the ball away from the reference point: X -0.08 m to +0.10 m along the
    target line (only the part where the full ball at rest is in the two images), Y -0.05 m to
    +0.05 m across it.
``moved-background``, ``moved-plain``
    Sessions where the unit turns or tilts between two shots (a different geometry in the
    records after the movement), with and without a background.
``difficult-glare``, ``difficult-round``, ``difficult-out``
    Glare patches on the wall; round bright objects near the flight of the ball; more flashes
    after the impact until a ball image is cut by the edge of an image or is outside it (8
    flashes at most, then a longer time between the flashes: docs/safety.md section 2.4).
``club-cover``
    The club head and a unit behind the ball (camera A 0.20 m behind the reference point, the
    limit of calibration-fixture-spec.md section 6.1), the first flash 20 us to 700 us after the
    impact: in the contact phase (approximately 450 us) or soon after it. The club head covers
    a part of this ball image in camera A (issue #166: up to approximately two thirds at
    0.5 m; never all of it). Camera B is in front of the face: the head does not cover a ball
    image in camera B.
``two-images``
    The club head, and only 2 flashes after the impact (the other flashes before it).
``difficult-player``
    The legs and the shoes of the player and a background, no club head (issue #415). The flight
    of the ball is in front of the legs in camera A: the detector can lose the ball images there
    (issue #414), and then only two moving images stay.
``full-scene``
    The scene of a real full swing (issue #416): the club head with the shaft, the legs and the
    shoes of the player behind the flight of the ball, and the background, in each shot record.
    The unit is at the usual position of the profile, and the flashes are those of a full swing.
    The benchmark of Vision 4 uses it with the profile ``measured``.

The spin sets of Vision 8 (``SPIN_SETS``, task V8-T4, issue #105) are not in ``SETS``: the
benchmark of Vision 8 (``flopshot.benchmark.vision8``) makes them, and the manifest of the
package does not have them (thus the manifest and the hashes of the sets of ``SETS`` do not
change). ``set_def`` gives the definition of a set of either kind.

``spin-nominal``, ``spin-placed``
    Full swings of a marked ball (the dot pattern ``a1``, ``SPIN_PATTERN``), the clubs of
    ``SPIN_CLUBS`` in turn; the first driver of each turn has a low spin (``LOW_DRIVER_SPIN_RPM``).
    The two sets have the same shots and the same orientation of each ball at rest. In
    ``spin-placed`` each dot of the rendered ball is moved by a random placement error of
    ``SPIN_PLACEMENT_DEG`` (owner decision 4 of 17 December 2026); the analysis uses the nominal
    pattern.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from flopshot.synth.cli import HLA_RANGE_DEG, SPIN_AXIS_RANGE_DEG, ClubRange
from flopshot.synth.sets.clubs import CHIP_CLUBS, CLUB_DATA, CLUB_GROUPS, MIXED_CLUBS

#: The distances of each set (vision-plan.md section 5, Vision 3 and Vision 4: 0.5 m and 0.7 m;
#: 0.6 m in the middle).
DISTANCES_M: tuple[float, ...] = (0.5, 0.6, 0.7)
#: Objects of the scene of a set (``build.scene_options``).
#: ``scene``: the club, the player and the background together.
OBJECTS = ("none", "club", "background", "glare", "round", "player", "scene")
#: The time from the impact to the image time of the first flash after the impact, as a window
#: (us). The impact is ``launch_us`` for a shot without the club head, and the start of the
#: contact phase with it (``ShotSpec.impact_us``). The upper limit None is the flash period
#: less 100 us (the impact can come at each time between two flashes: the trigger time of the
#: controller is not fixed to the impact).
DEFAULT_WINDOW_US: tuple[float, float | None] = (100.0, None)
#: The window of the club-cover set: the first flash in the contact phase of the club model
#: (approximately 450 us, ``flopshot.synth.objects.club``) or soon after it (issue #166).
COVER_WINDOW_US: tuple[float, float | None] = (20.0, 700.0)
#: The difficult-out set: after 8 flashes (docs/safety.md section 2.4), the time between the
#: flashes increases in steps of ``OUT_PERIOD_STEP_US`` up to ``OUT_PERIOD_MAX_US`` until a ball
#: image leaves the image.
OUT_PERIOD_STEP_US = 250
OUT_PERIOD_MAX_US = 10_000
#: Camera A along the target line for the club-cover set: the limit of the placement
#: (calibration-fixture-spec.md section 6.1: 0.20 m behind to 0.20 m in front).
COVER_ALONG_M = -0.20
#: The tee positions of the tee-offset set (fixture frame, metres). X: within the placement
#: tolerance along the target line (calibration-fixture-spec.md section 4, +-100 mm), and 0.08 m
#: behind the tee at most (the common view of the study arrangement starts 0.08 m behind the
#: tee, camera-geometry-study.md section 3.1). Each X moves into the part of this range where
#: the full ball at rest is in the two images (``SessionPlan.tee_in_view``). Y: first value.
TEE_X_RANGE_M = (-0.08, 0.10)
TEE_Y_RANGE_M = (-0.05, 0.05)
#: Chips: ball speed range (vision-plan.md, Vision 7), VLA range, spin rate per m/s of ball
#: speed, and smash factor. First values.
CHIP_SPEED_MPS = (5.0, 33.0)
CHIP_VLA_DEG = (15.0, 45.0)
CHIP_SPIN_PER_MPS = (100.0, 220.0)
CHIP_SMASH = (1.0, 1.15)
#: The movements of the moved sets, in turn: (kind, degrees). A turn is about the vertical (the
#: fixture Z axis) through camera A, positive counterclockwise seen from above. A tilt is about
#: the X axis of camera A, positive turns the optical axis down. "none" is a session without a
#: movement (the check must not find one).
MOVES: tuple[tuple[str, float], ...] = (
    ("turn", 0.5),
    ("turn", -1.0),
    ("turn", 2.0),
    ("tilt", 0.5),
    ("none", 0.0),
)
#: Extra round bright objects of the difficult-round set (x, y, z, radius in the fixture
#: frame; y on the side of the player): spare balls on the mat behind the flight of the ball,
#: and a larger round object. Added to the round objects of ``BackgroundOptions``.
NEAR_ROUND_OBJECTS: tuple[tuple[float, float, float, float], ...] = (
    (0.20, 0.35, 0.021335, 0.021335),
    (-0.05, 0.55, 0.021335, 0.021335),
    (0.30, 0.80, 0.040, 0.040),
)


@dataclass(frozen=True, slots=True)
class ShotPlan:
    """One shot: the shot data (vision-frames.md section 8), the club label, the place of the
    impact between two flashes (``phase`` 0 to 1 in the window of the set), the ball position
    and the flashes."""

    club: str
    ball_speed_mps: float
    vla_deg: float
    hla_deg: float
    spin_rate_rpm: float
    spin_axis_deg: float
    club_speed_mps: float
    phase: float
    tee_x_m: float = 0.0
    tee_y_m: float = 0.0
    #: True: only 2 flashes after the impact, the others before it.
    two_after: bool = False
    #: True: more flashes after the impact until a ball image is cut by the edge of an image.
    until_out: bool = False

    def json(self) -> dict[str, Any]:
        return {
            "club": self.club,
            "ball_speed_mps": self.ball_speed_mps,
            "vla_deg": self.vla_deg,
            "hla_deg": self.hla_deg,
            "spin_rate_rpm": self.spin_rate_rpm,
            "spin_axis_deg": self.spin_axis_deg,
            "club_speed_mps": self.club_speed_mps,
            "phase": self.phase,
            "tee_x_m": self.tee_x_m,
            "tee_y_m": self.tee_y_m,
            "two_after": self.two_after,
            "until_out": self.until_out,
        }


@dataclass(frozen=True, slots=True)
class SessionPlan:
    """One session of a set. ``label`` makes the session name unique in the set (empty for a
    set with one session). ``move_after``: the number of shots before the movement (None: no
    movement)."""

    label: str
    shots: tuple[ShotPlan, ...]
    objects: str = "none"
    along_m: float | None = None
    window_us: tuple[float, float | None] = DEFAULT_WINDOW_US
    move_after: int | None = None
    move: tuple[str, float] = ("none", 0.0)
    #: True: the X of each ball moves into the part of ``TEE_X_RANGE_M`` where the full ball at
    #: rest is in the two images (``build.tee_x_in_view``).
    tee_in_view: bool = False
    #: A marked ball: the name of the dot pattern (``flopshot.synth.objects.marked``,
    #: ``placed_pattern``), or None (the plain ball). ``placement_deg``: the placement error of
    #: the dots of the rendered ball. ``ball_seed``: shot ``k`` has the ball seed
    #: ``ball_seed + k`` (the orientation at rest and the placement error).
    marked: str | None = None
    placement_deg: float = 0.0
    ball_seed: int = 0

    def json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "label": self.label,
            "tee_in_view": self.tee_in_view,
            "objects": self.objects,
            "along_m": self.along_m,
            "window_us": list(self.window_us),
            "move_after": self.move_after,
            "move": list(self.move),
            "shots": [s.json() for s in self.shots],
        }
        # Only for a marked ball: the specification (and its hash) of a plain session does not
        # change.
        if self.marked is not None:
            out["marked"] = {
                "pattern": self.marked,
                "placement_deg": self.placement_deg,
                "ball_seed": self.ball_seed,
            }
        return out


Maker = Callable[[np.random.Generator, int, str], list[SessionPlan]]
"""A function that makes the sessions of a set: (generator, count, size) to the sessions."""


@dataclass(frozen=True, slots=True)
class SetDef:
    """A shot set: the name, the fixed seed, the counts of the two sizes, the purpose, the later
    tasks that use it, and the function that makes its sessions. ``count`` is the number of
    shots, or the number of sessions for a set with ``shots_per_session``."""

    name: str
    seed: int
    purpose: str
    used_by: str
    objects: str
    counts: dict[str, int]
    make: Maker = field(repr=False)
    shots_per_session: dict[str, int] | None = None

    def json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "seed": self.seed,
            "purpose": self.purpose,
            "used_by": self.used_by,
            "objects": self.objects,
            "count": dict(self.counts),
            "count_unit": "sessions" if self.shots_per_session else "shots",
        }
        if self.shots_per_session:
            out["shots_per_session"] = dict(self.shots_per_session)
        return out


# ---------------------------------------------------------------- random shots


def _u(rng: np.random.Generator, lo_hi: Sequence[float]) -> float:
    return float(rng.uniform(lo_hi[0], lo_hi[1]))


def full_swing(rng: np.random.Generator, club: ClubRange, **kw: Any) -> ShotPlan:
    """A full swing with random shot data in the ranges of ``club`` (same order of draws as
    ``flopshot.synth.cli.random_full_swing``), and a random phase."""
    ball = _u(rng, club.ball_speed_mps)
    vla = _u(rng, club.vla_deg)
    hla = _u(rng, HLA_RANGE_DEG)
    spin = _u(rng, club.spin_rate_rpm)
    axis = _u(rng, SPIN_AXIS_RANGE_DEG)
    smash = _u(rng, club.smash)
    phase = float(rng.uniform())
    return ShotPlan(club.club, ball, vla, hla, spin, axis, ball / smash, phase, **kw)


def _cycle(clubs: Sequence[str], k: int) -> ClubRange:
    return CLUB_DATA[clubs[k % len(clubs)]]


def _swings(clubs: Sequence[str], **kw: Any) -> Maker:
    def make(rng: np.random.Generator, count: int, size: str) -> list[SessionPlan]:
        shots = tuple(full_swing(rng, _cycle(clubs, k), **kw) for k in range(count))
        return [SessionPlan("", shots)]

    return make


def _with(make: Maker, **changes: Any) -> Maker:
    """``make`` with other values of the fields of each ``SessionPlan``."""

    def wrapped(rng: np.random.Generator, count: int, size: str) -> list[SessionPlan]:
        return [replace(s, **changes) for s in make(rng, count, size)]

    return wrapped


def _chips(rng: np.random.Generator, count: int, size: str) -> list[SessionPlan]:
    lo, hi = CHIP_SPEED_MPS
    shots = []
    for k in range(count):
        # Stratified: shot k is in the part k of count equal parts of the range.
        ball = lo + (hi - lo) * (k + float(rng.uniform())) / count
        vla = _u(rng, CHIP_VLA_DEG)
        hla = _u(rng, HLA_RANGE_DEG)
        spin = ball * _u(rng, CHIP_SPIN_PER_MPS)
        axis = _u(rng, SPIN_AXIS_RANGE_DEG)
        smash = _u(rng, CHIP_SMASH)
        phase = float(rng.uniform())
        club = CHIP_CLUBS[k % len(CHIP_CLUBS)]
        shots.append(ShotPlan(club, ball, vla, hla, spin, axis, ball / smash, phase))
    return [SessionPlan("", tuple(shots))]


def _tee_offset(rng: np.random.Generator, count: int, size: str) -> list[SessionPlan]:
    shots = []
    for k in range(count):
        x = _u(rng, TEE_X_RANGE_M)
        y = _u(rng, TEE_Y_RANGE_M)
        shots.append(full_swing(rng, _cycle(MIXED_CLUBS, k), tee_x_m=x, tee_y_m=y))
    return [SessionPlan("", tuple(shots), tee_in_view=True)]


def _moved(objects: str) -> Maker:
    def make(rng: np.random.Generator, count: int, size: str) -> list[SessionPlan]:
        per = MOVED_SHOTS_PER_SESSION[size]
        out = []
        k = 0
        for j in range(count):
            shots = []
            for _ in range(per):
                shots.append(full_swing(rng, _cycle(MIXED_CLUBS, k)))
                k += 1
            move = MOVES[j % len(MOVES)]
            out.append(
                SessionPlan(
                    f"{j + 1:02d}-{move[0]}",
                    tuple(shots),
                    objects=objects,
                    move_after=None if move[0] == "none" else per // 2,
                    move=move,
                )
            )
        return out

    return make


MOVED_SHOTS_PER_SESSION = {"full": 6, "ci": 2}

_FULL_CI = ("full", "ci")


def _counts(full: int, ci: int) -> dict[str, int]:
    return dict(zip(_FULL_CI, (full, ci), strict=True))


def _defs() -> list[SetDef]:
    out: list[SetDef] = []
    seed = 72_000
    for group, clubs in CLUB_GROUPS.items():
        seed += 1
        out.append(
            SetDef(
                f"full-{group}",
                seed,
                f"Full swings, clubs {', '.join(clubs)} in turn.",
                "V4-T7 (Vision 4 targets), V5-T4",
                "none",
                _counts(100, 2),
                _swings(clubs),
            )
        )
    out += [
        SetDef(
            "chips",
            72_101,
            "Chips from 5 m/s to 33 m/s (speeds stratified). Below about 33 m/s the ball "
            "images overlap with 1500 us between the flashes (vision-design.md section 5).",
            "V7-T3, V7-T4 (Vision 7 targets)",
            "none",
            _counts(100, 3),
            _chips,
        ),
        SetDef(
            "tee-offset",
            72_102,
            "Full swings with the ball away from the reference point (X -0.08 m to +0.10 m, "
            "Y -0.05 m to +0.05 m). Also VLA above 24 degrees (study item O11).",
            "V4-T3, V4-T7",
            "none",
            _counts(100, 2),
            _tee_offset,
        ),
        SetDef(
            "moved-background",
            72_103,
            "Sessions where the unit turns (0.5, 1, 2 degrees) or tilts (0.5 degrees) between "
            "two shots, with a background; and sessions without a movement.",
            "V3-T6, V3-T7, V3-T8 (Vision 3: the check finds a turn of 0.5 degrees)",
            "background",
            _counts(10, 1),
            _moved("background"),
            MOVED_SHOTS_PER_SESSION,
        ),
        SetDef(
            "moved-plain",
            72_104,
            "The same movements without a background: the movement check gives 'not known' "
            "(vision-plan.md section 4.5).",
            "V3-T6, V3-T8",
            "none",
            _counts(10, 1),
            _moved("none"),
            MOVED_SHOTS_PER_SESSION,
        ),
        SetDef(
            "difficult-glare",
            72_105,
            "Full swings with a background with glare patches.",
            "V4-T1, V4-T5, V4-T7",
            "glare",
            _counts(50, 1),
            _with(_swings(MIXED_CLUBS), objects="glare"),
        ),
        SetDef(
            "difficult-round",
            72_106,
            "Full swings with round bright objects in the background and on the mat near the "
            "flight of the ball.",
            "V4-T1, V4-T2, V4-T7",
            "round",
            _counts(50, 1),
            _with(_swings(MIXED_CLUBS), objects="round"),
        ),
        SetDef(
            "difficult-out",
            72_107,
            "Full swings with more flashes after the impact until a ball image is cut by the "
            "edge of an image or is outside it: a ball that goes out of the frame. 8 flashes "
            "at most, then a longer time between the flashes (docs/safety.md section 2.4).",
            "V4-T1, V4-T2, V4-T5, V4-T7",
            "none",
            _counts(50, 1),
            _swings(MIXED_CLUBS, until_out=True),
        ),
        SetDef(
            "club-cover",
            72_108,
            "The club head; camera A 0.20 m behind the reference point; the first flash 20 us "
            "to 700 us after the impact (in the contact phase or soon after it): the club head "
            "covers a part of a ball image in camera A.",
            "V4-T2, V4-T5 (flag club_overlap), V4-T7, V6-T1, V6-T2",
            "club",
            _counts(100, 2),
            _with(
                _swings(MIXED_CLUBS),
                objects="club",
                along_m=COVER_ALONG_M,
                window_us=COVER_WINDOW_US,
            ),
        ),
        SetDef(
            "two-images",
            72_109,
            "The club head, and only 2 flashes after the impact (the other flashes of the "
            "profile before the impact).",
            "V4-T2, V4-T4, V4-T5, V4-T7, V6-T1, V6-T2",
            "club",
            _counts(100, 1),
            _with(_swings(MIXED_CLUBS, two_after=True), objects="club"),
        ),
        # New sets go at the end, with a new seed (72_110 and 72_111: the spin sets).
        SetDef(
            "difficult-player",
            72_112,
            "Full swings with the legs and the shoes of the player and a background (no club "
            "head): the ball flies in front of the legs in camera A, where the detector can lose "
            "ball images (issues #414 and #415).",
            "V4-T1, V4-T2, V4-T5, V4-T7",
            "player",
            _counts(50, 1),
            _with(_swings(MIXED_CLUBS), objects="player"),
        ),
        # 72_112 was the first seed of this set; the set ``difficult-player`` (issue #415) came
        # to the main branch with that seed before this set.
        SetDef(
            "full-scene",
            72_113,
            "The scene of a real full swing: the club head with the shaft, the legs and the "
            "shoes of the player behind the flight of the ball, and the background; the usual "
            "position of the unit and all the flashes of the profile.",
            "V4-T7 (reported); issues #414, #415 and #418",
            "scene",
            _counts(100, 2),
            _with(_swings(MIXED_CLUBS), objects="scene"),
        ),
    ]
    return out


SETS: dict[str, SetDef] = {d.name: d for d in _defs()}
SIZES = _FULL_CI
#: The image scale of each size (1: 1280 x 800; 0.25: 320 x 200).
SCALES: dict[str, float] = {"full": 1.0, "ci": 0.25}


# ---------------------------------------------------------------- the spin sets (Vision 8)

#: The dot pattern of the marked balls (ball-marking-pattern.md; provisional, issue #134).
SPIN_PATTERN = "a1"
#: The placement error of the dots of ``spin-placed`` (degrees, for each of the two tangent
#: axes; owner decision 4 of 17 December 2026: an assumption, nobody printed the jig).
SPIN_PLACEMENT_DEG = 1.5
#: The clubs of the spin sets in turn: each club group (driver, woods, hybrids, irons, wedges),
#: the driver two times. The first 6 are the shots of the small part of the benchmark: a low
#: spin driver, a wood, a hybrid, two irons and a wedge.
SPIN_CLUBS: tuple[str, ...] = (
    "DR",
    "3W",
    "4H",
    "5i",
    "7i",
    "PW",
    "SW",
    "DR",
    "5W",
    "3H",
    "9i",
    "GW",
    "LW",
)
#: The spin range of the first driver of each turn of ``SPIN_CLUBS``: the low end of the driver
#: spin, where the axis error of a measurement is largest (ball-marking-pattern.md section 5.5).
LOW_DRIVER_SPIN_RPM: tuple[float, float] = (1800.0, 2600.0)
#: The seed of the shot data of the two spin sets (the same shots in both sets).
SPIN_SHOTS_SEED = 72_110
#: The base of the ball seeds of the two spin sets (the same balls in both sets).
SPIN_BALL_SEED = 721_100_000


def _spin(placement_deg: float) -> Maker:
    def make(_rng: np.random.Generator, count: int, size: str) -> list[SessionPlan]:
        # The same generator for the two sets: the same shots.
        rng = np.random.default_rng([SPIN_SHOTS_SEED, 200])
        shots = []
        for k in range(count):
            club = _cycle(SPIN_CLUBS, k)
            if k % len(SPIN_CLUBS) == 0:
                club = replace(club, spin_rate_rpm=LOW_DRIVER_SPIN_RPM)
            shots.append(full_swing(rng, club))
        return [
            SessionPlan(
                "",
                tuple(shots),
                marked=SPIN_PATTERN,
                placement_deg=placement_deg,
                ball_seed=SPIN_BALL_SEED,
            )
        ]

    return make


SPIN_SETS: dict[str, SetDef] = {
    d.name: d
    for d in (
        SetDef(
            "spin-nominal",
            72_110,
            f"Full swings of a marked ball (pattern {SPIN_PATTERN}, the nominal dots), the clubs "
            "of each group in turn, a low spin driver in each turn.",
            "V8-T4 (Vision 8 benchmark, reported)",
            "none",
            _counts(52, 6),
            _spin(0.0),
        ),
        SetDef(
            "spin-placed",
            72_111,
            f"The shots of spin-nominal; each dot of the rendered ball moved by a random "
            f"placement error of {SPIN_PLACEMENT_DEG:g} degrees (the analysis uses the nominal "
            "pattern).",
            "V8-T4 (Vision 8 targets)",
            "none",
            _counts(52, 6),
            _spin(SPIN_PLACEMENT_DEG),
        ),
    )
}


def set_def(name: str) -> SetDef:
    """The definition of a set of ``SETS`` or of ``SPIN_SETS``. ``KeyError`` if unknown."""
    if name in SETS:
        return SETS[name]
    return SPIN_SETS[name]


def plan_set(name: str, size: str, count: int | None = None) -> list[SessionPlan]:
    """The sessions of the set ``name`` for the size ``size`` (``count``: another count)."""
    d = set_def(name)
    n = d.counts[size] if count is None else int(count)
    if n < 1:
        raise ValueError("the count must be 1 or more")
    rng = np.random.default_rng([d.seed, 200])
    return d.make(rng, n, size)


def spec_json(
    set_name: str,
    plan: SessionPlan,
    *,
    profile: str,
    distance_m: float,
    scale: float,
    seed: int,
    name: str,
) -> dict[str, Any]:
    """The full specification of one session (input of the spec hash)."""
    return {
        "set": set_name,
        "profile": profile,
        "distance_m": distance_m,
        "scale": scale,
        "seed": seed,
        "name": name,
        "session": plan.json(),
    }
