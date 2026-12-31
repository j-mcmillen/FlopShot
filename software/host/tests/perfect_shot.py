"""A perfect shot from the synthetic truth: the images, the positions, the fit and the launch
angles, without a picture and without the flight fit. Not a test module.

The circles of the ball images are those of the truth (``flopshot.synth.shot.shot_truth``), and the
velocity of the fit is the true one, with small uncertainties. The tests of the quality step change
one thing of such a shot.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from flopshot.analysis.calibration import CameraCalibration, SessionCalibration
from flopshot.analysis.reference import reference
from flopshot.analysis.types import (
    Association,
    BallAtRest,
    BallFit,
    BallImage,
    BallObservation,
    BallPosition,
    BallPositions,
    Circle,
    Flash,
    ImageCheck,
    LaunchAngles,
    StereoPair,
)
from flopshot.synth import ShotSpec
from flopshot.synth.calibration import (
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
from flopshot.synth.sets import profiles
from flopshot.synth.sets.build import BALL_Z_M
from flopshot.synth.shot import shot_truth

LAUNCH_US = 1_000_000.0
#: The standard uncertainties of the fit: of the velocity (m/s) in each axis of the unit frame (the
#: depth is the largest), of a position (m) and of the launch time (us).
V_SIGMA = (0.05, 0.05, 0.15)
P_SIGMA = 0.0003
LAUNCH_SIGMA_US = 5.0


@dataclass(frozen=True, eq=False)
class PerfectShot:
    association: Association
    positions: BallPositions
    fit: BallFit
    angles: LaunchAngles
    flashes: tuple[Flash, ...]
    cal: CameraCalibration
    session: SessionCalibration


def ball(cam: str, circle, **changes) -> BallObservation:
    """The observation of a ball image: ``circle`` is a ``BallProjection`` of the truth."""
    obs = BallObservation(
        camera=cam,  # type: ignore[arg-type]
        frame=0,
        x=float(circle.outline_x_px),
        y=float(circle.outline_y_px),
        r=float(circle.outline_r_px),
        confidence=0.9,
        centre_sigma_px=0.25,
        r_sigma_px=0.25,
        brightness=60.0,
        saturated_fraction=0.0,
        arc_deg=360.0,
        merged=False,
    )
    return replace(obs, **changes)


def perfect_shot(
    *,
    profile: str = "study",
    distance_m: float = 0.7,
    speed_mps: float = 60.0,
    vla_deg: float = 12.0,
    hla_deg: float = 3.0,
    first_after_us: float = 700.0,
) -> PerfectShot:
    """``first_after_us``: the time from the launch to the first flash after it."""
    prof = profiles.PROFILES[profile]
    rig, geometry = profiles.unit(prof, distance_m, 1.0)
    cal = synthetic_camera_calibration(rig)
    # A calibration whose level was set with the spirit level: no flag of the calibration.
    session = replace(
        synthetic_session_calibration(geometry, rig),
        level_reference="spirit_level_adjusted",
        reasons=(),
    )
    spec = ShotSpec(
        ball_speed_mps=speed_mps,
        vla_deg=vla_deg,
        hla_deg=hla_deg,
        launch_us=LAUNCH_US,
        spin_rate_rpm=3000.0,
        spin_axis_deg=0.0,
        club_speed_mps=speed_mps / 1.45,
        ball_fixture_m=(0.0, 0.0, BALL_Z_M),
    )
    pattern = profiles.pattern(prof, LAUNCH_US, first_after_us)
    t = shot_truth(spec, geometry, rig, pattern)
    flashes = tuple(
        Flash(f.frame, f.flash, f.start_us, f.t_us, f.width_us) for f in pattern.flashes()
    )
    moving: dict[str, list[BallImage]] = {"a": [], "b": []}
    pairs, positions, checks = [], [], []
    for f in t.moving():
        number, t_us, images = f.flash.flash, f.flash.t_us, {}
        for cam in ("a", "b"):
            c, size = f.images[cam], cal.cameras[cam]
            x, y, r = c.outline_x_px, c.outline_y_px, c.outline_r_px
            if not (r <= x < size.width_px - r and r <= y < size.height_px - r):
                continue
            images[cam] = BallImage(ball(cam, c), False, number, t_us)
            moving[cam].append(images[cam])
            checks.append(ImageCheck(cam, 0, number, t_us, x, y, r, "agrees", 0.1, True))
        if len(images) == 2:
            pairs.append(StereoPair(0, number, t_us, images["a"], images["b"], 0.0))
            cov = np.eye(3) * P_SIGMA**2
            positions.append(
                BallPosition(number, t_us, f.p_unit_m, cov, "stereo", 0.1, images=images)
            )
    v = _launch_velocity(t)
    speed = float(np.linalg.norm(v))
    v_cov = np.diag(np.square(V_SIGMA))
    sigma = float(np.sqrt(v @ v_cov @ v)) / speed
    rest = {
        c: Circle(p.outline_x_px, p.outline_y_px, p.outline_r_px)
        for c, p in t.at_rest_images.items()
    }
    association = Association(
        flashes=flashes,
        at_rest={c: BallImage(ball(c, t.at_rest_images[c]), True, None, None) for c in ("a", "b")},
        flashes_at_rest=prof.before,
        moving={c: tuple(m) for c, m in moving.items()},
        pairs=tuple(pairs),
        club={"a": (), "b": ()},
    )
    at_rest = BallAtRest(
        p_unit_m=t.p0_unit_m,
        p_unit_cov=np.eye(3) * P_SIGMA**2,
        p_fixture_m=t.p0_fixture_m,
        status="measured",
        method="stereo",
        circles=rest,
        flashes_at_rest=prof.before,
        reprojection_px=0.1,
    )
    fit = BallFit(
        t0_us=LAUNCH_US,
        p_unit_m=t.p0_unit_m,
        v_unit_mps=v,
        v_unit_cov=v_cov,
        ball_speed_mps=speed,
        ball_speed_sigma_mps=sigma,
        launch_us=LAUNCH_US,
        launch_sigma_us=LAUNCH_SIGMA_US,
        n_positions=len(positions),
        removed=(),
        chi2_per_dof=1.0,
        gravity=True,
        status="ok",
        method="stereo",
        p_unit_cov=np.eye(3) * P_SIGMA**2,
        ball_speed_fit_sigma_mps=sigma,
        scale_sigma_ratio=0.0,
        drag_sigma_ratio=0.001,
        model="straight",
        image_checks=tuple(checks),
    )
    angles = reference(fit, session)
    assert angles is not None
    found = BallPositions(tuple(positions), at_rest, "stereo", None)
    return PerfectShot(association, found, fit, angles, flashes, cal, session)


def _launch_velocity(t) -> np.ndarray:
    """The velocity at the launch in the unit frame, from the first moving image and gravity."""
    first = t.moving()[0]
    down = t.geometry.R_unit_fixture[:, 2]
    return first.v_unit_mps + 9.80665 * down * (first.flash.t_us - t.launch_us) * 1e-6
