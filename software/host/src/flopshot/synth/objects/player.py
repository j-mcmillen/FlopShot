"""The legs and the shoes of the player (task V2-T3, issue #71).

vision-frames.md section 12: a right-handed player stands on the +Y side of the target line,
behind the ball in the image (farther from the unit). The side comes from the hand of the
player (section 13): the player is on the side opposite the unit. vision-design.md section 5:
the legs and the shoes are lit by each flash and move slowly.

Model (first values): two vertical cylinders (the legs, from the shoe to ``leg_height_m``)
and two ellipsoids (the shoes) on the mat, the feet ``stance_width_m`` apart along the target
line, ``distance_m`` from the target line. Without movement (``sway_m`` 0) the object is
static: one render gets the light of all the flashes. With ``sway_m`` more than 0, the legs and
the shoes move along the target line: ``sway_m x sin(2 pi sway_hz t)`` (a slow movement of the
weight from one foot to the other). This movement is slow (0.025 m/s for the default 10 mm at
0.4 Hz: 0.1 mm in the 4.5 ms of a frame with 4 flashes), thus the object stays static for the
renderer (``Composite.slow``): each frame shows the legs at the position of the middle of the
frame, and the position changes from one frame to the next.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from flopshot.synth.flight import ShotSpec
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.objects.common import hand_of, side_of_player, vec
from flopshot.synth.objects.shapes import Composite, Cylinder, Ellipsoid, Shape


@dataclass(frozen=True, slots=True)
class PlayerOptions:
    stance_width_m: float = 0.42
    distance_m: float = 0.55
    along_m: float = 0.0
    leg_radius_m: float = 0.065
    leg_height_m: float = 0.90
    shoe_length_m: float = 0.30
    shoe_width_m: float = 0.11
    shoe_height_m: float = 0.09
    leg_albedo: float = 0.30
    shoe_albedo: float = 0.55
    sway_m: float = 0.0
    sway_hz: float = 0.4

    def __post_init__(self) -> None:
        if self.distance_m <= self.shoe_width_m:
            raise ValueError("the feet must be on the side of the player, away from the ball")
        if self.sway_m < 0.0 or self.sway_hz < 0.0:
            raise ValueError("sway_m and sway_hz must be 0 or more")


def feet_fixture_m(
    options: PlayerOptions, geometry: SessionGeometry, ball_x_m: float
) -> np.ndarray:
    """The centres of the two shoes on the mat (Z = 0), (2, 3), in the fixture frame."""
    side = side_of_player(geometry)
    x = ball_x_m + options.along_m
    y = side * options.distance_m
    half = options.stance_width_m / 2.0
    return np.array([[x - half, y, 0.0], [x + half, y, 0.0]])


def _shapes(options: PlayerOptions, feet: np.ndarray) -> tuple[Shape, ...]:
    o = options
    shapes: list[Shape] = []
    for foot in feet:
        shoe_centre = foot + np.array([0.0, 0.0, o.shoe_height_m / 2.0])
        shapes.append(
            Ellipsoid(
                shoe_centre,
                (o.shoe_length_m / 2.0, o.shoe_width_m / 2.0, o.shoe_height_m / 2.0),
                albedo=o.shoe_albedo,
            )
        )
        base = foot + np.array([-0.03, 0.0, 0.6 * o.shoe_height_m])
        shapes.append(
            Cylinder(base, np.array([0.0, 0.0, 1.0]), o.leg_radius_m, o.leg_height_m, o.leg_albedo)
        )
    return tuple(shapes)


@dataclass(frozen=True, slots=True)
class SwayOffset:
    """The movement of the legs along the target line: ``amp_m sin(w t)``. A class, not a
    local function: the render workers get the objects as pickled data
    (``flopshot.synth.parallel``)."""

    amp_m: float
    w_radps: float

    def __call__(self, t_us: np.ndarray) -> np.ndarray:
        t = np.asarray(t_us, dtype=np.float64) * 1e-6
        out = np.zeros((t.size, 3))
        out[:, 0] = self.amp_m * np.sin(self.w_radps * t)
        return out


def sway_offset(options: PlayerOptions) -> SwayOffset | None:
    """The movement function of ``Composite`` (None without a movement)."""
    if options.sway_m == 0.0 or options.sway_hz == 0.0:
        return None
    return SwayOffset(options.sway_m, 2.0 * math.pi * options.sway_hz)


def make_player(
    shot: ShotSpec | None, geometry: SessionGeometry, options: PlayerOptions
) -> Composite:
    """The legs and the shoes. ``shot``: the feet are placed relative to its ball (None: the
    reference point)."""
    ball_x = 0.0 if shot is None else float(shot.ball_fixture_m[0])
    feet = feet_fixture_m(options, geometry, ball_x)
    return Composite(
        geometry,
        _shapes(options, feet),
        "player",
        offset=sway_offset(options),
        offset_max_m=options.sway_m,
        slow=True,
    )


def player_truth(
    player: Composite, options: PlayerOptions, flash_t_us: list[float]
) -> dict[str, Any]:
    """The truth of the legs and the shoes (shot record format section 13:
    ``objects.player``): the hand, the feet at rest and the movement at each flash."""
    feet = np.array(
        [s.centre for s in player.shapes if isinstance(s, Ellipsoid)], dtype=np.float64
    ) - np.array([0.0, 0.0, options.shoe_height_m / 2.0])
    offsets = (
        player.offset(np.asarray(flash_t_us, dtype=np.float64))
        if player.offset is not None
        else np.zeros((len(flash_t_us), 3))
    )
    return {
        "hand": hand_of(player.geometry),
        "feet_fixture_m": [vec(f) for f in feet],
        "leg_radius_m": options.leg_radius_m,
        "leg_height_m": options.leg_height_m,
        "shoe_size_m": [options.shoe_length_m, options.shoe_width_m, options.shoe_height_m],
        "sway_m": options.sway_m,
        "sway_hz": options.sway_hz,
        "moves": player.offset is not None,
        "flashes": [
            {"t_us": float(t), "offset_fixture_m": vec(off)}
            for t, off in zip(flash_t_us, offsets, strict=True)
        ],
    }
