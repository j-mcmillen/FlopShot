"""Two synthetic units (issue #683): one with the numbers of the real unit of 1 January 2027, and
enclosure version 2 with its design values (unit-geometry-study.md section 2)."""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np

from flopshot.analysis.calibration import CameraCalibration, CameraModel, SessionCalibration

#: The ball at rest (unit frame, m). The centre of the ball is 0.073 m below the cameras.
BALL = np.array([0.015, 0.073, 0.708])
#: The turn of each camera toward the other one (measured unit of issue #218, degrees).
TURN_A, TURN_B = 11.7, 10.7


def turn(deg: float) -> np.ndarray:
    """A rotation about the vertical axis (Y of camera A)."""
    c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]])


def calibrations() -> tuple[CameraCalibration, SessionCalibration]:
    """Focal length 1333 px, baseline 0.245 m. The principal columns put the ball at rest at the
    measured columns (camera A 716 to 732, camera B 764 to 786)."""
    along = turn(-TURN_A)[:, 0]  # the target line, in the frame of camera A
    r_b, t_b = turn(-TURN_A - TURN_B), 0.245 * along
    camera = CameraCalibration(
        "cal-1",
        {
            "a": CameraModel(1333.0, 1333.0, 696.0, 364.0),
            "b": CameraModel(1333.0, 1333.0, 692.0, 364.0),
        },
        r_b,
        t_b,
    )
    r_fixture = np.stack([along, np.cross([0.0, -1.0, 0.0], along), [0.0, -1.0, 0.0]], axis=1)
    session = SessionCalibration(
        "session-1",
        "cal-1",
        "fixture",
        datetime(2027, 1, 1, tzinfo=UTC),
        "ok",
        r_fixture,
        BALL + np.array([0.0, 0.0213, 0.0]),
        t_b,
        0.71,
        0.1,
        0.1,
    )
    return camera, session


#: The lenses of the unit study (calibration of 29 December 2026).
LENSES = {
    "a": CameraModel(
        1371.90, 1370.10, 646.17, 388.84, (-0.39573, 0.33512, -0.000408, 0.004138, -0.34774)
    ),
    "b": CameraModel(
        1371.08, 1371.04, 659.96, 370.96, (-0.39834, 0.34329, -0.0000701, 0.001849, -0.31780)
    ),
}


def _looks(turn_deg: float, up_deg: float) -> np.ndarray:
    """The axes of a camera (columns: right, down, forward). World: X the target line, Y away from
    the unit, Z up. ``turn_deg``: toward the target."""
    a, e = np.radians(turn_deg), np.radians(up_deg)
    forward = np.array([np.sin(a) * np.cos(e), np.cos(a) * np.cos(e), np.sin(e)])
    right = np.array([np.cos(a), -np.sin(a), 0.0])
    return np.stack([right, np.cross(forward, right), forward], axis=1)


def version_2() -> tuple[CameraCalibration, SessionCalibration, np.ndarray]:
    """Enclosure version 2: 350 mm between the cameras, A turned 15 degrees toward the target, B 10
    degrees back, 1 degree up, 120 mm above the mat. Also the centre of the ball on the design mark:
    in front of the middle, 670 mm from the lenses (unit frame, m)."""
    a, b = _looks(15.0, 1.0), _looks(-10.0, 1.0)
    t_b = a.T @ np.array([0.35, 0.0, 0.0])
    camera = CameraCalibration("cal-v2", dict(LENSES), a.T @ b, t_b)
    point = a.T @ np.array([0.175, 0.67, -0.12])
    session = SessionCalibration(
        "session-v2",
        "cal-v2",
        "fixture",
        datetime(2027, 1, 3, tzinfo=UTC),
        "ok",
        a.T,
        point,
        t_b,
        float(np.linalg.norm(point)),
        0.1,
        0.1,
    )
    return camera, session, a.T @ np.array([0.175, 0.67, -0.12 + 0.0213])
