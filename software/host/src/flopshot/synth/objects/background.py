"""A background with objects that do not move (task V2-T3, issue #71).

vision-plan.md section 4.5: the movement check uses objects in the background that do not
move. Section 4.1: the cameras see only the light of the strobe (inverse-square falloff), thus
far objects are dim. Task V2-T4 uses the round bright objects and the glare patches for the
"difficult images".

All the parts are on the far side of the mat, seen from the unit: on the side of the player
(fixture +Y for a right-handed player; the side comes from the hand of the player,
vision-frames.md sections 12 and 13). No background (``SceneOptions.background`` None) is the
other option: then the frame shows only the mat, the tee, the ball and the other objects.

Parts (first values, not measured):

- ``wall``: a vertical wall or net at ``wall_distance_m`` from the target line, ``wall_width_m``
  wide and ``wall_height_m`` high, centred on the reference point along the target line.
- ``edges``: the far edge of the mat (a light strip on the floor along the target line,
  ``mat_edge_m`` from the target line) and two vertical posts of a net frame in front of the
  wall. They give straight edges.
- ``round_objects``: spheres (for example spare balls) at given positions in the fixture frame
  (the Y value is on the side of the player).
- ``glare``: discs on the wall that face the unit, with an albedo far above 1 (a simple model of
  a patch that reflects the strobe to the cameras: a glare patch).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from flopshot.synth.camera import CAMERAS, StereoRig
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.objects.common import side_of_player, vec
from flopshot.synth.objects.shapes import Composite, Cylinder, Disc, Rectangle, Shape, sphere
from flopshot.synth.projection import project_ball
from flopshot.synth.truth import camera_image_json


@dataclass(frozen=True, slots=True)
class BackgroundOptions:
    wall: bool = True
    wall_distance_m: float = 2.5
    wall_width_m: float = 6.0
    wall_height_m: float = 2.5
    wall_albedo: float = 0.35
    edges: bool = True
    mat_edge_m: float = 1.0
    edge_albedo: float = 0.55
    #: (x, y, z, radius) in metres in the fixture frame; y is the distance on the side of the
    #: player.
    round_objects: tuple[tuple[float, float, float, float], ...] = (
        (0.45, 1.3, 0.021335, 0.021335),
        (-0.35, 1.9, 0.040, 0.040),
    )
    round_albedo: float = 0.90
    glare: bool = False
    #: (x, z, radius) of each glare patch on the wall.
    glare_patches: tuple[tuple[float, float, float], ...] = (
        (0.55, 0.30, 0.05),
        (-0.25, 0.45, 0.03),
    )
    glare_albedo: float = 40.0

    def __post_init__(self) -> None:
        if self.wall_distance_m <= self.mat_edge_m:
            raise ValueError("the wall must be farther than the edge of the mat")


def _shapes(options: BackgroundOptions, side: float) -> tuple[Shape, ...]:
    o = options
    out: list[Shape] = []
    y_wall = side * o.wall_distance_m
    if o.wall:
        # u along X, v along Z, normal along Y.
        axes = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, 1.0, 0.0]]).T
        out.append(
            Rectangle(
                np.array([0.0, y_wall, o.wall_height_m / 2.0]),
                axes,
                o.wall_width_m / 2.0,
                o.wall_height_m / 2.0,
                o.wall_albedo,
            )
        )
    if o.edges:
        # A strip 50 mm wide, 1 mm above the floor (flat: cheaper than a box).
        out.append(
            Rectangle(
                np.array([0.0, side * o.mat_edge_m, 0.001]),
                np.eye(3),
                o.wall_width_m / 2.0,
                0.025,
                o.edge_albedo,
            )
        )
        for x in (-1.0, 1.5):
            out.append(
                Cylinder(
                    np.array([x, y_wall - side * 0.10, 0.0]),
                    np.array([0.0, 0.0, 1.0]),
                    0.025,
                    o.wall_height_m * 0.9,
                    o.edge_albedo,
                )
            )
    for x, y, z, r in o.round_objects:
        out.append(sphere((x, side * y, z), r, o.round_albedo))
    if o.glare:
        for x, z, r in o.glare_patches:
            out.append(
                Disc(
                    np.array([x, y_wall - side * 0.005, z]),
                    np.array([0.0, 1.0, 0.0]),
                    r,
                    o.glare_albedo,
                )
            )
    return tuple(out)


def make_background(geometry: SessionGeometry, options: BackgroundOptions) -> Composite:
    """The background: a static object (the light of all the flashes)."""
    shapes = _shapes(options, side_of_player(geometry))
    if not shapes:
        raise ValueError("the background has no part")
    return Composite(geometry, shapes, "background")


def background_truth(
    geometry: SessionGeometry, options: BackgroundOptions, rig: StereoRig
) -> dict[str, Any]:
    """The truth of the background (shot record format section 13: ``objects.background``):
    the parts in the fixture frame, and the image of each round object in each camera (the
    fields of the image of a ball)."""
    side = side_of_player(geometry)
    o = options
    y_wall = side * o.wall_distance_m
    return {
        "wall": (
            {
                "y_fixture_m": y_wall,
                "width_m": o.wall_width_m,
                "height_m": o.wall_height_m,
                "albedo": o.wall_albedo,
            }
            if o.wall
            else None
        ),
        "edges": (
            {
                "mat_edge_y_fixture_m": side * o.mat_edge_m,
                "posts_fixture_m": [vec((x, y_wall - side * 0.10, 0.0)) for x in (-1.0, 1.5)],
            }
            if o.edges
            else None
        ),
        "round_objects": [
            {
                "centre_fixture_m": vec((x, side * y, z)),
                "radius_m": r,
                "albedo": o.round_albedo,
                "cameras": {
                    c: camera_image_json(
                        project_ball(
                            rig, c, geometry.fixture_to_unit(np.array([x, side * y, z])), r
                        )
                    )
                    for c in CAMERAS
                },
            }
            for x, y, z, r in o.round_objects
        ],
        "glare_patches": [
            {
                "centre_fixture_m": vec((x, y_wall - side * 0.005, z)),
                "radius_m": r,
                "albedo": o.glare_albedo,
            }
            for x, z, r in (o.glare_patches if o.glare else ())
        ],
    }
