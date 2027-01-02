"""The nominal unit of enclosure version 2 (software/docs/unit-geometry-study.md section 2), for the
tests of the calibrations: 350 mm between the cameras, camera A turned 15 degrees toward the target,
camera B 10 degrees back, the two cameras 1 degree up and 120 mm above the mat."""

from __future__ import annotations

import math

import numpy as np

from flopshot.synth.arrangement import Arrangement, Placement
from flopshot.synth.camcal import LENS_A, LENS_B
from flopshot.synth.camera import CameraModel, StereoRig
from flopshot.synth.geometry import SessionGeometry

SPACING_M = 0.35
HEIGHT_M = 0.120
#: The ball in front of the middle of the unit, from the plane of the lenses (m).
BALL_M = 0.67
TURN_A_DEG, TURN_B_DEG, UP_DEG = 15.0, -10.0, 1.0


def _axes(turn_deg: float) -> np.ndarray:
    """The camera axes (columns) in the fixture frame: x toward the target, y from the unit to
    the ball, z up. ``turn_deg``: positive toward the target."""
    turn, up = math.radians(turn_deg), math.radians(UP_DEG)
    z = np.array([math.sin(turn) * math.cos(up), math.cos(turn) * math.cos(up), math.sin(up)])
    x = np.array([math.cos(turn), -math.sin(turn), 0.0])
    return np.stack([x, np.cross(z, x), z], axis=1)


def v2_rig(lens_a: CameraModel = LENS_A, lens_b: CameraModel = LENS_B) -> StereoRig:
    a = _axes(TURN_A_DEG)
    return StereoRig(
        camera_a=lens_a,
        camera_b=lens_b,
        R_unit_cam_b=a.T @ _axes(TURN_B_DEG),
        t_unit_cam_b=a.T @ np.array([SPACING_M, 0.0, 0.0]),
    )


def v2_placement(ball_m: float = BALL_M, against_flight_m: float = 0.0) -> Placement:
    """The unit with the fixture ``ball_m`` in front of it, ``against_flight_m`` from the middle
    toward the side of camera A."""
    a, rig = _axes(TURN_A_DEG), v2_rig()
    cam_a = np.array([against_flight_m - SPACING_M / 2, -ball_m, HEIGHT_M])
    return Placement(
        arrangement=Arrangement(SPACING_M, "toed"),
        distance_m=float(np.linalg.norm(cam_a)),
        rig=rig,
        geometry=SessionGeometry(a.T, -(a.T @ cam_a)),
        cam_a_fixture_m=cam_a,
        cam_b_fixture_m=cam_a + np.array([SPACING_M, 0.0, 0.0]),
        view_centre_x_m=against_flight_m,
        up_unit_m=a.T @ np.array([0.0, 0.0, 1.0]),
    )
