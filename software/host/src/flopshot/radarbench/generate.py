"""The generator of radar I/Q data for the bench of the club detectors (issue #413).

**THE DATA IS A MODEL. IT IS NOT A MEASUREMENT** of a swing, of a player or of the radar. No person
compared it with data of the board. A detector that operates on this data possibly does not
operate on the board.

It makes cases of each kind of ``flopshot.radarbench.format``:

- ``swing``: a backswing, a downswing through the ball and a follow-through, and the ball that
  leaves. From chips (5 m/s) to drivers (55 m/s).
- ``practice_swing``: the same with no ball.
- ``address_then_swing``: waggles and small movements of the body at the address, then a swing.
- ``noise``: noise only, with a larger DC value and more mains hum.
- ``waggle``: the club head goes away from the ball and comes back, some times.
- ``walk``: a person walks past the radar (``style`` = ``pass``) or walks to it and stops
  (``approach``).
- ``ball_place``: a hand puts a ball down and goes back.
- ``other``: the player takes the address position, puts the club down on the mat, or lifts it to
  the shoulder (``action``).

``motion.py`` tells the movements, ``gen_signal.py`` tells the signal of a moving reflector. The
assumptions of this module:

- **Placement** (vision-design.md section 8.10): the radar is 0.06 m above the mat, 0.18 m to
  0.23 m ahead of the ball along the target line, and 0.25 m to 1.5 m to the side. Its beam looks
  across the target line, with an error of the direction.
- **Reflectors.** A swing has the club head, 3 points of the shaft, the hands, an elbow, the
  chest and the knees. The other movements have the parts that move. Each is one point. The
  amplitudes are first values around the amplitudes of ``flopshot.sim.radar`` (club head 60 000
  counts, noise 900 counts); the body is stronger than the club. No measurement gives them.
- **Speeds.** The hands have 0.4 (chip) to 0.2 (driver) of the club head speed at the impact. The
  durations, the lengths and the angles are usual values for golf, not values of a study.
- **The club head becomes faster until the impact.** 20 ms before the impact it has approximately
  0.88 to 0.94 of its speed at the impact (25 m/s to 55 m/s). ``flopshot.analysis.radar`` uses a
  straight line with a constant speed. Thus its club speed is approximately 9 % less than
  ``club_speed_mps`` on this data. On the same path with a constant speed it is approximately 3 %
  more. The test ``test_the_analysis_finds_the_club_speed`` examines the two.
- All values are independent draws in ``RANGES``, or a value around a centre that depends on the
  club speed (see the text of the range).
- The board gives a flash only after a detection. Thus a case has no flash and ``blank_us`` is
  empty.

``MAX_SPEED_MPS`` is the limit for the speed of each reflector of a kind that is not a swing.

**The same seed gives the same data**, bit for bit, on the same computer with the same version of
numpy. A different processor can change the last bit of a sine, and then a sample by 1 count.
"""

from __future__ import annotations

import argparse
import math
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.analysis.types import BALL_RADIUS_M
from flopshot.radarbench import motion as mo
from flopshot.radarbench.format import (
    FS_HZ,
    KINDS,
    SWING_KINDS,
    BenchCase,
    BenchSet,
    BenchSetError,
    write_set,
)
from flopshot.radarbench.gen_signal import (
    Channel,
    Radar,
    Reflector,
    range_and_amplitude,
    render,
)

GENERATOR_NAME = "flopshot.radarbench.generate"
GENERATOR_VERSION = "1.0.0"
NOTE = "The data is a model. It is not a measurement of a real swing."

BALL_MASS_KG = 0.04593
RADAR_HEIGHT_M = 0.06
CHEST_M, KNEE_M = 1.10, 0.45
#: The largest angles (rad) of the arms and of the club in the backswing.
ARM_ANGLE_MAX, CLUB_ANGLE_MAX = 2.8, 4.7

#: The limit (m/s) for the speed of each reflector of the kinds that are not swings.
MAX_SPEED_MPS: dict[str, float] = {
    "noise": 0.0,
    "waggle": 3.1,
    "walk": 5.5,
    "ball_place": 2.1,
    "other": 3.1,
}

STYLES = ("pass", "approach")
ACTIONS = ("take_address", "club_down", "club_to_shoulder")

#: The number of cases of each kind of the standard set.
DEFAULT_COUNTS: dict[str, int] = {
    "swing": 60,
    "practice_swing": 20,
    "address_then_swing": 20,
    "noise": 20,
    "waggle": 20,
    "walk": 20,
    "ball_place": 20,
    "other": 21,
}


@dataclass(frozen=True, slots=True)
class Range:
    """The range of a value. ``log``: uniform in the logarithm."""

    low: float
    high: float
    text: str
    log: bool = False


#: The ranges of the values. ``<kind>.<name>`` is the range for one kind.
RANGES: dict[str, Range] = {
    # The radar, the noise and the channels
    "radar_side_m": Range(0.25, 1.5, "side distance from the ball to the radar"),
    "ball_place.radar_side_m": Range(0.25, 0.8, "the same; the hand is near the radar"),
    "radar_ahead_m": Range(0.18, 0.23, "the radar is this far ahead of the ball"),
    "beam_yaw_deg": Range(-10.0, 10.0, "direction error of the beam, positive to the target"),
    "beam_pitch_deg": Range(-5.0, 10.0, "direction error of the beam, positive up"),
    "noise_sigma": Range(500.0, 1500.0, "noise of each channel (counts)", True),
    "dc_q": Range(-20_000.0, 20_000.0, "DC value of Q (counts)"),
    "dc_i": Range(-20_000.0, 20_000.0, "DC value of I (counts)"),
    "noise.dc_q": Range(-200_000.0, 200_000.0, "DC value of Q (counts)"),
    "noise.dc_i": Range(-200_000.0, 200_000.0, "DC value of I (counts)"),
    "hum_counts": Range(0.0, 300.0, "amplitude of the mains hum (counts)"),
    "noise.hum_counts": Range(0.0, 5000.0, "amplitude of the mains hum (counts)"),
    "iq_gain_db": Range(-1.5, 1.5, "gain of I against Q"),
    "iq_phase_deg": Range(-10.0, 10.0, "phase error between I and Q"),
    "fade_db": Range(0.0, 3.0, "standard deviation of the fading of a reflector"),
    "noise_only_s": Range(2.0, 2.5, "time before the first movement"),
    "noise.duration_s": Range(4.0, 8.0, "length of the case"),
    # The player and the club
    "head_counts": Range(20_000.0, 120_000.0, "club head at 0.5 m on the axis (counts)", True),
    "shaft_ratio": Range(0.1, 0.4, "each point of the shaft against the club head"),
    "hands_ratio": Range(0.3, 1.0, "hands and elbow against the club head"),
    "body_counts": Range(150_000.0, 600_000.0, "chest at 0.5 m on the axis (counts)", True),
    "ball_z_m": Range(BALL_RADIUS_M, 0.05, "height of the ball centre (mat to tee)"),
    "arm_m": Range(0.60, 0.70, "from the hub to the hands"),
    "club_m": Range(0.85, 1.16, "hands to club head; 0.88 (5 m/s) to 1.13 (55 m/s) +/- 0.03"),
    "plane_deg": Range(42.0, 65.0, "swing plane; 62 (5 m/s) to 45 (55 m/s) +/- 3"),
    "attack_deg": Range(-5.0, 5.0, "attack angle"),
    "path_deg": Range(-4.0, 4.0, "club path"),
    "body_sway_m": Range(0.02, 0.10, "movement of the chest in a swing"),
    # The swing
    "club_speed_mps": Range(5.0, 55.0, "club head speed at the impact"),
    "hands_fraction": Range(0.15, 0.45, "hands against club head at the impact; 0.4 to 0.2"),
    "backswing_s": Range(0.8, 1.2, "duration of the backswing"),
    "top_s": Range(0.0, 0.08, "stop at the top"),
    "downswing_s": Range(0.21, 0.40, "duration of the downswing; 0.36 to 0.25 +/- 0.03"),
    "arm_power": Range(1.5, 1.9, "exponent of the downswing of the arms"),
    "club_power": Range(2.0, 2.6, "exponent of the downswing of the club"),
    "follow": Range(0.7, 1.0, "follow-through against the backswing"),
    "after_s": Range(0.4, 0.6, "length of the case after the impact"),
    # The ball
    "smash": Range(0.9, 1.5, "ball speed / club speed; 1.0 to 1.4 +/- 0.08"),
    "head_kg": Range(0.19, 0.30, "mass of the club head; 0.29 to 0.20 +/- 0.01"),
    "vla_deg": Range(5.0, 45.0, "launch angle; 35 to 12 +/- 7"),
    "hla_deg": Range(-6.0, 6.0, "launch direction"),
    "launch_delay_us": Range(400.0, 500.0, "from the impact to the start of the ball"),
    "ball_ratio": Range(0.8, 1.6, "ball against the club head (amplitude)"),
    "net_m": Range(2.0, 5.0, "distance to the net, where the ball signal ends"),
    # Waggles
    "waggle_mps": Range(0.5, 3.0, "largest club head speed of the waggles"),
    "waggle_s": Range(2.0, 5.0, "duration of the waggles"),
    "waggle_hz": Range(0.8, 2.0, "frequency of the waggles"),
    "wait_s": Range(0.3, 1.0, "at rest between the waggles and the swing"),
    # Walk
    "walk_mps": Range(1.0, 2.0, "speed of the body"),
    "walk_near_m": Range(0.9, 3.0, "smallest distance from the line of the walk to the radar"),
    "walk_heading_deg": Range(-8.0, 8.0, "direction of a pass against the target line"),
    "walk_from_deg": Range(-60.0, 60.0, "direction from which an approach comes; 0 is the axis"),
    "walk_m": Range(3.0, 6.0, "length of the walk"),
    "stride_m": Range(1.2, 1.6, "length of two steps"),
    # A hand puts the ball down
    "hand_counts": Range(40_000.0, 150_000.0, "hand at 0.5 m on the axis (counts)", True),
    "hand_mps": Range(0.6, 2.0, "largest speed of the hand"),
    "hand_x_m": Range(-0.4, 0.4, "start of the hand along the target line"),
    "hand_y_m": Range(0.6, 1.0, "start of the hand, from the ball to the player"),
    "hand_z_m": Range(0.8, 1.1, "start of the hand, height"),
    "hand_stay_s": Range(0.3, 1.2, "time of the hand at the ball"),
    # Other movements of the club and the player
    "club_move_mps": Range(0.8, 3.0, "largest speed of the club head or of the hands"),
    "body_move_mps": Range(0.4, 1.0, "largest speed of the body to the address"),
    "body_move_m": Range(0.6, 1.5, "distance of the body to the address"),
}


@dataclass(slots=True)
class _Draws:
    """The random values of one case. Each value goes into ``params``. A given value replaces
    the random one; the other values do not change."""

    kind: str
    rng: np.random.Generator
    given: dict[str, Any]
    params: dict[str, Any] = field(default_factory=dict)

    def _keep(self, name: str, value: Any) -> Any:
        self.params[name] = self.given.pop(name, value)
        return self.params[name]

    def _range(self, name: str) -> Range:
        return RANGES.get(f"{self.kind}.{name}") or RANGES[name]

    def _number(self, name: str, value: float) -> float:
        value = float(self._keep(name, value))
        if not math.isfinite(value):
            raise ValueError(f"the value of {name} is not a number")
        self.params[name] = value
        return value

    def __call__(self, name: str) -> float:
        r = self._range(name)
        u = float(self.rng.random())
        if r.log:
            return self._number(name, r.low * (r.high / r.low) ** u)
        return self._number(name, r.low + (r.high - r.low) * u)

    def around(self, name: str, centre: float, spread: float) -> float:
        r = self._range(name)
        value = centre + spread * float(self.rng.uniform(-1.0, 1.0))
        return self._number(name, min(max(value, r.low), r.high))

    def choice(self, name: str, options: Sequence[Any]) -> Any:
        value = self._keep(name, options[int(self.rng.integers(len(options)))])
        if value not in options:
            raise ValueError(f"{name} must be one of {', '.join(map(str, options))}")
        return value


@dataclass(frozen=True, slots=True)
class Plan:
    """One case before its samples are made: the reflectors, the radar and the truth."""

    kind: str
    seed: int
    n: int
    radar: Radar
    channel: Channel
    fade_db: float
    reflectors: tuple[Reflector, ...]
    motion_from_s: float | None
    impact_s: float | None
    swing_from_s: float | None
    params: Mapping[str, Any]

    def samples(self) -> np.ndarray:
        return render(
            self.reflectors,
            self.radar,
            self.channel,
            self.n,
            motion_from_s=self.motion_from_s,
            fade_db=self.fade_db,
            seed=self.seed,
        )

    def case(self, name: str) -> BenchCase:
        def us(t: float | None) -> float | None:
            return None if t is None else t * 1e6

        return BenchCase(
            name=name,
            kind=self.kind,
            n=self.n,
            first_us=0.0,
            impact_us=us(self.impact_s),
            motion_from_us=us(self.motion_from_s),
            swing_from_us=us(self.swing_from_s),
            params=dict(self.params),
        )


@dataclass(slots=True)
class _Scene:
    """The result of the functions below: what moves, and when."""

    reflectors: list[Reflector]
    end_s: float
    motion_from_s: float | None = None
    impact_s: float | None = None
    swing_from_s: float | None = None


def _speed_mix(speed: float, slow: float, fast: float) -> float:
    """A value between the value of a chip (5 m/s) and the value of a driver (55 m/s)."""
    return slow + (fast - slow) * min(max((speed - 5.0) / 50.0, 0.0), 1.0)


def _club(
    d: _Draws,
    hands: mo.Motion,
    head: mo.Motion,
    elbow: mo.Motion,
    grip: mo.Motion | None = None,
) -> list[Reflector]:
    """The club and the arms. ``grip``: the end of the club, if the hands do not hold it."""
    grip = grip or hands
    a = d("head_counts")
    shaft, arm = a * d("shaft_ratio"), a * d("hands_ratio")
    return [
        Reflector("club_head", head, a),
        *(Reflector(f"shaft_{k}", mo.between(grip, head, k / 4.0), shaft) for k in (1, 2, 3)),
        Reflector("hands", hands, arm),
        Reflector("elbow", elbow, arm),
    ]


def _body(
    d: _Draws, place: Sequence[float], moves: Sequence[tuple[Sequence[float], float, float]]
) -> list[Reflector]:
    """The chest and the knees. ``place``: (x, y) of the player at the start. ``moves``: the
    steps (dx, dy, dz of the chest; from s; to s). The knees move half of it in x and y."""
    a = d("body_counts")
    out = []
    for name, dy, z, part, lift, amp in (
        ("chest", 0.0, CHEST_M, 1.0, 1.0, a),
        ("knees", -0.1, KNEE_M, 0.5, 0.0, 0.4 * a),
    ):
        p = np.array([place[0], place[1] + dy, z])
        points = [p]
        for (mx, my, mz), _, _ in moves:
            p = p + np.array([part * mx, part * my, lift * mz])
            points.append(p)
        out.append(Reflector(name, mo.stops(points, [(t0, t1) for _, t0, t1 in moves]), amp))
    return out


def _plane(d: _Draws, speed: float) -> mo.ClubPlane:
    return mo.ClubPlane(
        ball=(0.0, 0.0, d("ball_z_m")),
        arm_m=d("arm_m"),
        club_m=d.around("club_m", _speed_mix(speed, 0.88, 1.13), 0.03),
        plane_deg=d.around("plane_deg", _speed_mix(speed, 62.0, 45.0), 3.0),
        attack_deg=d("attack_deg"),
        path_deg=d("path_deg"),
    )


#: The arms turn this part of the angle of the club in a waggle.
_WAGGLE_ARMS = 0.15


def _waggles(d: _Draws, plane: mo.ClubPlane, start_s: float) -> tuple[mo.Angle, float]:
    """The angle of the club for some waggles, and their end (s). The strongest one has the
    speed ``waggle_mps``."""
    speed, duration, hz = d("waggle_mps"), d("waggle_s"), d("waggle_hz")
    count = max(1, round(duration / 1.7))
    scales = d.rng.uniform(0.4, 1.0, count)
    scales[int(d.rng.integers(count))] = 1.0
    d.params["waggle_scales"] = [float(s) for s in scales]
    rate = speed / (plane.club_m + _WAGGLE_ARMS * plane.arm_m)
    step = duration / count
    bursts = [
        (start_s + k * step, start_s + (k + 0.9) * step, hz, rate * float(scales[k]))
        for k in range(count)
    ]
    return mo.waggle_angle(bursts), start_s + duration


def _waggle(d: _Draws, start_s: float) -> _Scene:
    plane = _plane(d, float(d.rng.uniform(5.0, 55.0)))
    angle, end = _waggles(d, plane, start_s)
    hands, head = plane.points(mo.scaled(angle, _WAGGLE_ARMS), angle)
    sway = d("body_sway_m") * 0.5
    mid = 0.5 * (start_s + end)
    body = _body(
        d, plane.hub[:2], [((sway, 0.0, 0.0), start_s, mid), ((-sway, 0.0, 0.0), mid, end)]
    )
    club = _club(d, hands, head, mo.between(mo.still(plane.hub), hands, 0.5))
    return _Scene(club + body, end + 0.4, start_s)


def _swing(d: _Draws, start_s: float) -> _Scene:
    speed = d("club_speed_mps")
    if speed <= 0.0:
        raise ValueError("club_speed_mps must be more than 0")
    plane = _plane(d, speed)
    moves: list[tuple[Sequence[float], float, float]] = []
    back = start_s
    before: mo.Angle | None = None
    if d.kind == "address_then_swing":
        before, end = _waggles(d, plane, start_s)
        shift = float(d.rng.uniform(0.01, 0.04))
        mid = 0.5 * (start_s + end)
        moves += [((shift, 0.0, 0.0), start_s, mid), ((-shift, 0.0, 0.0), mid, end)]
        back = end + d("wait_s")
    top = back + d("backswing_s")
    down = top + d("top_s")
    down_s = d.around("downswing_s", _speed_mix(speed, 0.36, 0.25), 0.03)
    times = mo.SwingTimes(back, top, down, down + down_s)

    # The angular speeds at the impact: the hands and the club head have the given speeds.
    share = d.around("hands_fraction", _speed_mix(speed, 0.4, 0.2), 0.04)
    arm_rate = share * speed / plane.arm_m
    club_rate = (1.0 - share) * speed / plane.club_m
    arm_angle = min(arm_rate * down_s / d("arm_power"), ARM_ANGLE_MAX)
    club_angle = min(club_rate * down_s / d("club_power"), CLUB_ANGLE_MAX)
    follow = d("follow")

    ball: list[Reflector] = []
    after = speed
    if d.kind != "practice_swing":
        ball_speed = speed * d.around("smash", _speed_mix(speed, 1.0, 1.4), 0.08)
        after -= (
            ball_speed * BALL_MASS_KG / d.around("head_kg", _speed_mix(speed, 0.29, 0.20), 0.01)
        )
        launch = times.impact + d("launch_delay_us") * 1e-6
        flight = mo.ball_flight(
            plane.ball,
            launch,
            ball_speed,
            d.around("vla_deg", _speed_mix(speed, 35.0, 12.0), 7.0),
            d("hla_deg"),
        )
        gone = launch + mo.flight_time(ball_speed, d("net_m"))
        ball = [Reflector("ball", flight, d("ball_ratio"), gone)]
        d.params["ball_speed_mps"] = ball_speed
    club_after = (after - share * speed) / plane.club_m
    arm = mo.swing_angle(times, arm_angle, arm_rate, arm_rate, follow * arm_angle)
    club = mo.swing_angle(times, club_angle, club_rate, club_after, follow * club_angle)
    if before is not None:
        arm, club = mo.plus(mo.scaled(before, _WAGGLE_ARMS), arm), mo.plus(before, club)
    hands, head = plane.points(arm, club)
    parts = _club(d, hands, head, mo.between(mo.still(plane.hub), hands, 0.5))
    ball = [Reflector(b.name, b.motion, b.amplitude * parts[0].amplitude, b.until_s) for b in ball]
    sway = d("body_sway_m")
    moves += [
        ((-sway, 0.3 * sway, 0.0), back, top),
        ((1.5 * sway, -0.3 * sway, 0.0), top, times.impact + 0.3),
    ]
    d.params["speed_after_mps"] = after
    d.params["backswing_deg"] = math.degrees(club_angle)
    return _Scene(
        [*parts, *ball, *_body(d, plane.hub[:2], moves)],
        times.impact + d("after_s"),
        start_s,
        times.impact,
        down,
    )


def _noise(d: _Draws) -> _Scene:
    return _Scene([], d("duration_s"))


def _walk(d: _Draws, start_s: float, radar: Radar) -> _Scene:
    style = d.choice("style", STYLES)
    near, length, speed = d("walk_near_m"), d("walk_m"), d("walk_mps")
    xr, yr, _ = radar.position
    if style == "pass":
        h = math.radians(d("walk_heading_deg"))
        way = float(d.choice("walk_direction", (1, -1)))
        middle = (xr - near * math.sin(h), yr + near * math.cos(h))
        dx, dy = 0.5 * length * way * math.cos(h), 0.5 * length * way * math.sin(h)
        a, b = (middle[0] - dx, middle[1] - dy), (middle[0] + dx, middle[1] + dy)
    else:
        h = math.radians(d("walk_from_deg"))
        u = (math.sin(h), math.cos(h))
        a = (xr + (near + length) * u[0], yr + (near + length) * u[1])
        b = (xr + near * u[0], yr + near * u[1])
    walk = mo.Walk(a, b, speed, start_s, d("stride_m"))
    c = d("body_counts")
    parts = [Reflector("chest", walk.point(0.0, CHEST_M), c)]
    for side, sign, phase in (("left", 1.0, 0.0), ("right", -1.0, math.pi)):
        parts += [
            Reflector(f"hand_{side}", walk.point(0.25 * sign, 0.9, 0.0, -0.2, phase), 0.15 * c),
            Reflector(f"thigh_{side}", walk.point(0.1 * sign, 0.7, 0.25, 0.0, phase), 0.4 * c),
            Reflector(f"shin_{side}", walk.point(0.1 * sign, 0.35, 0.5, 0.0, phase), 0.4 * c),
            Reflector(f"foot_{side}", walk.point(0.1 * sign, 0.06, 1.0, 0.0, phase), 0.2 * c),
        ]
    return _Scene(parts, walk.until_s + 0.3, start_s)


def _ball_place(d: _Draws, start_s: float) -> _Scene:
    c, speed = d("hand_counts"), d("hand_mps")
    ball = np.array([0.0, 0.0, d("ball_z_m")])
    start = np.array([d("hand_x_m"), d("hand_y_m"), d("hand_z_m")])
    at_ball = ball + (0.0, 0.0, 0.05)
    move = mo.ease_time(math.dist(start, at_ball), speed)
    down = (start_s, start_s + move)
    up = (down[1] + d("hand_stay_s"), down[1] + d.params["hand_stay_s"] + move)
    hand = mo.stops([start, at_ball, start], [down, up])
    shoulder = start + (0.0, 0.3, 0.4)
    bend = np.array([0.0, -0.25, -0.35])
    shoulder_way = mo.stops([shoulder, shoulder + bend, shoulder], [down, up])
    body = _body(d, (start[0], start[1] + 0.35), [(bend, *down), (-bend, *up)])
    return _Scene(
        [
            Reflector("hand", hand, c),
            Reflector("elbow", mo.between(shoulder_way, hand, 0.5), 0.7 * c),
            Reflector("ball", mo.stops([start - (0.0, 0.0, 0.05), ball], [down]), 0.3 * c),
            *body,
        ],
        up[1] + 0.3,
        start_s,
    )


def _other(d: _Draws, start_s: float) -> _Scene:
    action = d.choice("action", ACTIONS)
    plane = _plane(d, float(d.rng.uniform(5.0, 55.0)))
    speed = d("club_move_mps")
    hub, head0, hands0 = plane.hub, plane.contact, plane.hands
    up = np.array([0.0, 0.0, 1.0])

    def step(t0: float, *ways: tuple[np.ndarray, np.ndarray]) -> tuple[float, float]:
        """The interval of a step in which the longest of the ways has the given speed."""
        return t0, t0 + mo.ease_time(max(math.dist(a, b) for a, b in ways), speed)

    grip = None
    if action == "take_address":
        # The body goes to the ball with the club up, then the club comes down to the ball.
        size, body_speed = d("body_move_m"), d("body_move_mps")
        h = math.radians(float(d.rng.uniform(-45.0, 45.0)))
        away = size * np.array([math.sin(h), math.cos(h), 0.0])
        first = (start_s, start_s + mo.ease_time(size, body_speed))
        hands1 = hands0 + 0.15 * up
        head1 = hands1 + plane.club_m * np.array([-0.3, -0.3, 0.9])
        second = step(first[1], (head1, head0), (hands1, hands0))
        steps = [first, second]
        hands = mo.stops([hands1 + away, hands1, hands0], steps)
        head = mo.stops([head1 + away, head1, head0], steps)
        shoulder = mo.stops([hub + away, hub], [first])
        body = _body(d, (hub + away)[:2], [(-away, *first)])
    elif action == "club_down":
        # The hands lay the grip on the mat and come up again. The club stays on the mat.
        low = np.array([head0[0] + 0.3 * plane.club_m, head0[1] + 0.95 * plane.club_m, 0.03])
        first = step(start_s, (hands0, low))
        second = step(first[1] + 0.2, (hands0, low))
        steps = [first, second]
        hands = mo.stops([hands0, low, hands0], steps)
        grip = mo.stops([hands0, low], [first])
        head = mo.still(head0)
        bend = np.array([0.0, -0.15, -0.45])
        shoulder = mo.stops([hub, hub + bend, hub], steps)
        body = _body(d, hub[:2], [(bend, *first), (-bend, *second)])
    else:
        hands1 = hands0 + (0.0, 0.1, 0.35)
        head1 = hands1 + plane.club_m * np.array([0.2, 0.7, 0.68])
        steps = [step(start_s, (head0, head1), (hands0, hands1))]
        hands = mo.stops([hands0, hands1], steps)
        head = mo.stops([head0, head1], steps)
        shoulder = mo.still(hub)
        body = _body(d, hub[:2], [((0.03, 0.05, 0.0), *steps[0])])
    club = _club(d, hands, head, mo.between(shoulder, hands, 0.5), grip)
    return _Scene(club + body, steps[-1][1] + 0.4, start_s)


def _club_snr_db(head: Reflector, radar: Radar, impact_s: float, sigma: float) -> float:
    """The largest signal / noise power of the club head in a 5 ms part of the last 50 ms before
    the impact (the noise of the full band, no fading)."""
    t = impact_s - np.arange(2400, 0, -1) / FS_HZ
    _, amp = range_and_amplitude(head, radar, t)
    power = float((amp**2).reshape(10, 240).mean(axis=1).max())
    return 10.0 * math.log10(power / (2.0 * sigma**2))


def plan_case(kind: str, seed: int, **given: Any) -> Plan:
    """One case with no samples yet. ``given`` replaces random values (the names of ``RANGES``,
    and ``style``, ``walk_direction``, ``action``, ``hum_hz``). A given value can be out of its
    range. Raises ``ValueError`` for a name that the kind does not use."""
    if kind not in KINDS:
        raise ValueError(f"the kind {kind!r} is not known")
    seed = int(seed)
    d = _Draws(kind, np.random.default_rng([seed, 0]), dict(given))
    d.params.update(seed=seed, given=sorted(given))
    radar = Radar(
        (d("radar_ahead_m"), -d("radar_side_m"), RADAR_HEIGHT_M),
        d("beam_yaw_deg"),
        d("beam_pitch_deg"),
    )
    channel = Channel(
        noise_sigma=d("noise_sigma"),
        dc_q=d("dc_q"),
        dc_i=d("dc_i"),
        hum_hz=float(d.choice("hum_hz", (50, 60))),
        hum_counts=d("hum_counts"),
        iq_gain_db=d("iq_gain_db"),
        iq_phase_deg=d("iq_phase_deg"),
    )
    if channel.noise_sigma <= 0.0:
        raise ValueError("noise_sigma must be more than 0")
    fade = d("fade_db")
    if kind == "noise":
        scene = _noise(d)
    else:
        start = d("noise_only_s")
        if start < 2.0:
            raise ValueError("noise_only_s must be 2 or more (radar-detector-bench.md, 4.2)")
        if kind in SWING_KINDS:
            scene = _swing(d, start)
        elif kind == "waggle":
            scene = _waggle(d, start)
        elif kind == "walk":
            scene = _walk(d, start, radar)
        elif kind == "ball_place":
            scene = _ball_place(d, start)
        else:
            scene = _other(d, start)
    if d.given:
        raise ValueError(f"the kind {kind} has no value {', '.join(sorted(d.given))}")
    if scene.impact_s is not None:
        head = scene.reflectors[0]
        d.params["club_snr_db"] = _club_snr_db(head, radar, scene.impact_s, channel.noise_sigma)
    return Plan(
        kind=kind,
        seed=seed,
        n=240 * math.ceil(scene.end_s * FS_HZ / 240),
        radar=radar,
        channel=channel,
        fade_db=fade,
        reflectors=tuple(scene.reflectors),
        motion_from_s=scene.motion_from_s,
        impact_s=scene.impact_s,
        swing_from_s=scene.swing_from_s,
        params=d.params,
    )


def make_case(
    kind: str, seed: int, *, name: str | None = None, **given: Any
) -> tuple[BenchCase, np.ndarray]:
    """One case and its (n, 2) int32 samples. ``given``: see ``plan_case``.

    A case ``c`` of a set is made again with
    ``make_case(c.kind, c.params["seed"], **{k: c.params[k] for k in c.params["given"]})``."""
    plan = plan_case(kind, seed, **given)
    return plan.case(name or f"{kind}_{int(seed)}"), plan.samples()


class _LateSamples:
    """The samples of a plan, made when ``write_set`` changes them to an array. Thus only one
    case of a set is in the memory at a time."""

    def __init__(self, plan: Plan) -> None:
        self._plan = plan

    def __array__(self, dtype: Any = None, copy: bool | None = None) -> np.ndarray:
        a = self._plan.samples()
        return a if dtype is None else a.astype(dtype, copy=False)


def _set_counts(counts: Mapping[str, int] | None) -> dict[str, int]:
    out = dict(DEFAULT_COUNTS)
    for kind, count in (counts or {}).items():
        if kind not in KINDS:
            raise ValueError(f"the kind {kind!r} is not known")
        if int(count) < 0:
            raise ValueError(f"the number of cases of {kind} must be 0 or more")
        out[kind] = int(count)
    return out


def plan_set(seed: int, counts: Mapping[str, int] | None = None) -> list[tuple[str, Plan]]:
    """The names and the plans of a set. ``counts`` replaces the numbers of ``DEFAULT_COUNTS``
    of the kinds that it names. The club speeds of each kind of swing fill the range evenly: one
    random speed in each of ``count`` equal parts."""
    if int(seed) < 0:
        raise ValueError("the seed must be 0 or more")
    out = []
    for kind, count in _set_counts(counts).items():
        speeds = RANGES["club_speed_mps"]
        for i in range(count):
            key = np.random.SeedSequence([int(seed), KINDS.index(kind), i])
            case_seed = int(key.generate_state(1)[0])
            given: dict[str, Any] = {}
            if kind in SWING_KINDS:
                u = (i + float(np.random.default_rng(key).random())) / count
                given["club_speed_mps"] = speeds.low + (speeds.high - speeds.low) * u
            elif kind == "walk":
                given["style"] = STYLES[i % len(STYLES)]
            elif kind == "other":
                given["action"] = ACTIONS[i % len(ACTIONS)]
            out.append((f"{kind}_{i:03d}", plan_case(kind, case_seed, **given)))
    return out


def generate_set(folder: Path, *, seed: int, counts: Mapping[str, int] | None = None) -> BenchSet:
    """Writes a set into a folder that does not exist or is empty (``write_set``). The default
    is the standard set (``DEFAULT_COUNTS``). See ``plan_set`` for ``counts``."""
    plans = plan_set(seed, counts)
    generator = {
        "name": GENERATOR_NAME,
        "version": GENERATOR_VERSION,
        "note": NOTE,
        "seed": int(seed),
        "counts": _set_counts(counts),
        "ranges": {k: [r.low, r.high, r.text] for k, r in RANGES.items()},
        "max_speed_mps": dict(MAX_SPEED_MPS),
    }
    cases = [(plan.case(name), _LateSamples(plan)) for name, plan in plans]
    return write_set(Path(folder), generator, cases)  # type: ignore[arg-type]


# ---------------------------------------------------------------- command line


def _count(text: str) -> tuple[str, int]:
    kind, sep, number = text.partition("=")
    if not sep or kind not in KINDS or not number.isdecimal():
        raise argparse.ArgumentTypeError(
            f"{text!r} must be KIND=NUMBER, with a kind of {', '.join(KINDS)}"
        )
    return kind, int(number)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("folder", type=Path, help="the folder of the set (new or empty)")
    parser.add_argument("--seed", type=int, default=0, help="the seed of the set (default 0)")
    parser.add_argument(
        "--count",
        type=_count,
        action="append",
        default=[],
        metavar="KIND=NUMBER",
        help="the number of cases of a kind, for example walk=5 (more than one is permitted); "
        "defaults: " + ", ".join(f"{k}={n}" for k, n in DEFAULT_COUNTS.items()),
    )
    parser.add_argument(
        "--only", action="store_true", help="make only the kinds that --count names"
    )


def run(args: argparse.Namespace) -> int:
    """0: the set is written. 2: it is not (the reason is on stderr)."""
    counts = dict(args.count)
    if args.only and not counts:
        print("The set is not written: --only needs --count KIND=NUMBER", file=sys.stderr)
        return 2
    if args.only:
        counts = {kind: counts.get(kind, 0) for kind in KINDS}
    try:
        made = generate_set(args.folder, seed=args.seed, counts=counts)
    except (BenchSetError, ValueError, OSError) as exc:
        print(f"The set is not written: {exc}", file=sys.stderr)
        return 2
    print(f"{len(made.cases)} cases in {made.folder}. {NOTE}")
    return 0
