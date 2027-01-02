"""A synthetic unit with the numbers of the real one of 1 January 2027 (issue #683)."""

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
