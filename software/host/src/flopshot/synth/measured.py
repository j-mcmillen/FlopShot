"""The measured unit of the owner: the lens of each camera and the position of camera B.

Source: the first stereo calibration of the unit of the owner, 12 December 2026. The values
(all digits: the lenses, R, t) are in issue #219, comment "The full values of the first stereo
calibration of 12 December 2026". Issue #75 (comment of 12 December 2026) describes the
measurement and gives rounded values only. It was measured in room light, WITHOUT the 850 nm
filters. Thus these values are first values: a measurement with the filters will replace them.

A new measurement changes the values of this module, and also the values derived from them:
the text of ``--unit measured`` in ``software/host/README.md`` (baseline, the turn of each
camera, the distortion at the corners) and the expected values in
``tests/test_synth_measured.py`` (the values of the source, the baseline, the turn of each
camera 12.0 and 10.8 degrees, the 5 mm limit from ``t`` of the profile ``study``, the
undistorted radius at the corners). The shot sets do not use this module.

- Camera A is the camera with the USB serial SN0001. The frames are turned 180 degrees (the
  upright image). Image size 1280 x 800, image coordinates of OpenCV (the centre of pixel (0, 0)
  is at (0, 0), vision-frames.md section 4.1), lens distortion of OpenCV (k1, k2, p1, p2, k3).
- The unit frame is camera frame A: ``p_unit = R_unit_cam_b @ p_cam_b + t_unit_cam_b`` (the
  convention of ``StereoRig``). Baseline 245.6 mm. The size of the target square (23.90 mm) is
  in ``t_unit_cam_b``. Fit RMS 0.230 px (camera A) and 0.224 px (camera B), 0.307 px for the
  stereo fit, 20 pairs.
- The source gives the rotation with 10 digits. ``measured_R_unit_cam_b`` gives the nearest
  exact rotation (SVD): ``StereoRig`` checks the orthogonality to 1e-9.

The synthetic images of a measured unit have the distortion of the real lenses (70 px to 140 px
between the distorted and the pinhole position at the corners of the image). In the image the
undistorted radius (``r`` of the normalised coordinates) is 0.72 or less; the radial function
of each lens increases monotonically far beyond this (tested to ``r`` = 3). The session
geometry comes from
``flopshot.synth.study.arrangement.place_rig``: the placement of the study for this rig.
"""

from __future__ import annotations

import numpy as np

from flopshot.synth.camera import (
    CameraModel,
    SensorModel,
    StereoRig,
    scaled_image_size,
    scaled_lens,
)
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.study.arrangement import place_rig

#: The source of the values (for a report or a debug output).
MEASURED_SOURCE = (
    "first stereo calibration of the unit of the owner, 12 December 2026, room light, without "
    "the 850 nm filters; values: issue #219, comment 'The full values of the first stereo "
    "calibration of 12 December 2026'; measurement: issue #75"
)

MEASURED_CAMERA_A = CameraModel(
    fx_px=1368.8657685221,
    fy_px=1368.8114939858,
    cx_px=710.6824477346,
    cy_px=358.5616644207,
    dist=(-0.3722690313, 0.1730929064, 0.0000918603, -0.001419548, 0.0),
)
MEASURED_CAMERA_B = CameraModel(
    fx_px=1374.5523086219,
    fy_px=1374.2432800521,
    cx_px=699.2553504681,
    cy_px=371.0348792908,
    dist=(-0.3784075657, 0.1835004272, 0.000276324, -0.0005407259, 0.0),
)

#: The rotation of the source, rounded to 10 digits (not an exact rotation).
_R_UNIT_CAM_B_SOURCE = (
    (0.9218070272, 0.0029219424, -0.3876380618),
    (-0.0053406365, 0.9999724128, -0.0051624816),
    (0.3876122834, 0.0068290458, 0.9217972021),
)
#: Camera B in the unit frame, metres.
MEASURED_T_UNIT_CAM_B = (0.2402297274, -0.0029833753, 0.0509775028)


def nearest_rotation(m: np.ndarray) -> np.ndarray:
    """The rotation matrix nearest to ``m`` (Frobenius norm): ``U V^T`` of the SVD."""
    u, _s, vt = np.linalg.svd(np.asarray(m, dtype=np.float64))
    r = u @ vt
    if np.linalg.det(r) < 0:
        raise ValueError("the matrix is not near a rotation")
    return r


def measured_R_unit_cam_b() -> np.ndarray:
    """``R_unit_cam_b`` of the measured unit (an exact rotation, a new array)."""
    return nearest_rotation(np.array(_R_UNIT_CAM_B_SOURCE))


def measured_rig(scale: float = 1.0) -> StereoRig:
    """The measured unit: each camera with its own lens, camera B at its measured position.
    ``scale`` (more than 0 to 1): a smaller image with the same view (``scaled_lens``)."""
    w, h = scaled_image_size(scale)
    sensor = SensorModel(width_px=w, height_px=h)
    return StereoRig(
        camera_a=scaled_lens(MEASURED_CAMERA_A, w, h),
        camera_b=scaled_lens(MEASURED_CAMERA_B, w, h),
        R_unit_cam_b=measured_R_unit_cam_b(),
        t_unit_cam_b=np.array(MEASURED_T_UNIT_CAM_B),
        sensor_a=sensor,
        sensor_b=sensor,
    )


def measured_unit(
    distance_m: float, *, scale: float = 1.0, height_m: float = 0.10
) -> tuple[StereoRig, SessionGeometry]:
    """The measured rig (image ``scale``) and its session geometry at ``distance_m``.

    The placement is that of the study (``place_rig``): the rig level, the baseline along the
    target line, the centre of the baseline ``height_m`` above the mat, and the left edge of
    the common view 0.08 m behind the tee. The placement uses the full-size rig: a smaller
    image has the same view, thus the same geometry.
    """
    geometry = place_rig(measured_rig(), distance_m, height_m=height_m)
    return measured_rig(scale), geometry
