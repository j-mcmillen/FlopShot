"""A person who holds the calibration board where the target tells it (issue #558, step 3)."""

from __future__ import annotations

import numpy as np

from flopshot.calibration.board_target import BoardTarget
from flopshot.synth.camcal import BoardPose


def user_pose(
    target: BoardTarget,
    rng: np.random.Generator | None = None,
    name: str = "pose",
    error: float = 1.0,
) -> BoardPose:
    """The pose of the target. ``rng``: with the errors of a person (one standard deviation: 15 px,
    3 % of the distance, 3 degrees), times ``error``."""
    e = np.zeros(6) if rng is None else error * rng.normal(0.0, 1.0, 6)
    x, y = target.centre_px
    tilt_x = {"top_away": -1.0, "bottom_away": 1.0}.get(target.tilt, 0.0) * target.tilt_deg
    tilt_y = {"left_away": 1.0, "right_away": -1.0}.get(target.tilt, 0.0) * target.tilt_deg
    return BoardPose(
        name,
        target.camera,
        float((x + 0.5 + 15 * e[0]) / target.width_px),
        float((y + 0.5 + 15 * e[1]) / target.height_px),
        float(target.distance_m * (1 + 0.03 * e[2])),
        float(tilt_x + 3 * e[3]),
        float(tilt_y + 3 * e[4]),
        float(3 * e[5]),
    )
