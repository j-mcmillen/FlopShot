"""The measured unit of the owner: the lens of each camera and the position of camera B.

Source: the stereo calibration of the unit of the owner of 12 December 2026, WITH the 850 nm
filters, a continuous infrared lamp, after the owner set the focus. The values (all digits: the
lenses, R, t) are in issue #219, comment "The full values of the stereo calibration with the
850 nm filters, 12 December 2026". Issue #75 has the comparison with the calibration in room
light. The values come from a rough script: ``lens_calibrate.py`` of commit ``9225eff`` (pull
request #224), now in ``software/tools/bench/archive``. They are still first values: the camera
calibration of the app will replace them.

A new measurement changes the values of this module, and also the values derived from them:
the text of ``--unit measured`` in ``software/host/README.md`` (baseline, the turn of each
camera, the distortion at the corners) and the expected values in
``tests/test_synth_measured.py`` (the values of the source, the baseline, the turn of each
camera 11.66 and 10.73 degrees, the angle between the axes 22.40 degrees, the limits from
``t`` and from the angle of the profile ``study``, the undistorted radius at the corners).

The profiles ``measured`` and ``measured-7`` of the fixed shot sets
(``flopshot.synth.sets.profiles``) use this module. Thus a new measurement also changes the
images of these two profiles: make their ``pixels`` and ``files`` hashes of
``flopshot/synth/sets/manifest.json`` again on Linux (``flopshot-synth sets --write-manifest``),
and the entry ``profiles`` of the manifest if ``MEASURED_SOURCE`` or the baseline changes. The
profiles ``default``, ``study`` and ``study-7`` do not use this module.

- Camera A is the camera with the USB serial SN0001. The frames are turned 180 degrees (the
  upright image). Image size 1280 x 800, image coordinates of OpenCV (the centre of pixel (0, 0)
  is at (0, 0), vision-frames.md section 4.1), lens distortion of OpenCV (k1, k2, p1, p2, k3).
- The unit frame is camera frame A: ``p_unit = R_unit_cam_b @ p_cam_b + t_unit_cam_b`` (the
  convention of ``StereoRig``). Baseline 245.43 mm. Camera A turned 11.66 degrees, camera B
  10.73 degrees, 22.40 degrees between the optical axes. The size of the target square
  (23.90 mm) is in ``t_unit_cam_b``. Fit RMS 0.227 px (camera A) and 0.182 px (camera B),
  0.259 px for the stereo fit, 20 pairs.
- The source gives the rotation with 8 to 10 digits. ``measured_R_unit_cam_b`` gives the
  nearest exact rotation (SVD): ``StereoRig`` checks the orthogonality to 1e-9.

The synthetic images of a measured unit have the distortion of the real lenses (73 px to 138 px
between the distorted and the pinhole position at the corners of the image). In the image the
undistorted radius (``r`` of the normalised coordinates) is 0.71 or less (0.708 camera A,
0.684 camera B). With k3 = 0 the radial function ``r (1 + k1 r^2 + k2 r^4)`` increases for each
``r`` if 9 k1^2 - 20 k2 < 0: -2.26 for camera A, -2.41 for camera B (also tested to ``r`` = 3).
The session geometry comes from ``flopshot.synth.arrangement.place_rig``: the placement
of the study for this rig.
"""

from __future__ import annotations

import math

import numpy as np

from flopshot.synth.arrangement import place_rig
from flopshot.synth.camera import (
    CameraModel,
    SensorModel,
    StereoRig,
    scaled_image_size,
    scaled_lens,
)
from flopshot.synth.geometry import SessionGeometry

#: The source of the values (for a report or a debug output).
MEASURED_SOURCE = (
    "stereo calibration of the unit of the owner, 12 December 2026, with the 850 nm filters "
    "and an infrared lamp; values: issue #219, comment 'The full values of the stereo "
    "calibration with the 850 nm filters, 12 December 2026'; comparison with room light: "
    "issue #75; first values (the camera calibration of the app will replace them)"
)

MEASURED_CAMERA_A = CameraModel(
    fx_px=1372.5259021618,
    fy_px=1372.7026753536,
    cx_px=703.0334599516,
    cy_px=351.2233503944,
    dist=(-0.3749806576, 0.1764192399, 0.0002096211, -0.0010023531, 0.0),
)
MEASURED_CAMERA_B = CameraModel(
    fx_px=1371.5835003898,
    fy_px=1372.5908952889,
    cx_px=689.4242460667,
    cy_px=372.8758611216,
    dist=(-0.3763909598, 0.184078905, 0.0005236885, 0.0002412702, 0.0),
)

#: The rotation of the source, rounded to 8 to 10 digits (not an exact rotation).
_R_UNIT_CAM_B_SOURCE = (
    (0.92456542, 0.002865046, -0.3810125663),
    (-0.0021823659, 0.999995146, 0.0022237903),
    (0.3810170881, -0.0012245307, 0.9245671847),
)
#: Camera B in the unit frame, metres.
MEASURED_T_UNIT_CAM_B = (0.2403534747, -0.0024539236, 0.0496171819)
#: The baseline of the measured unit, metres: the length of ``MEASURED_T_UNIT_CAM_B``. The
#: value is in the manifest of the shot sets, thus it comes from exact operations (a correctly
#: rounded sum and square root): it is the same on each platform.
MEASURED_BASELINE_M = math.sqrt(math.fsum(v * v for v in MEASURED_T_UNIT_CAM_B))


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
    distance_m: float,
    *,
    scale: float = 1.0,
    height_m: float = 0.10,
    along_m: float | None = None,
) -> tuple[StereoRig, SessionGeometry]:
    """The measured rig (image ``scale``) and its session geometry at ``distance_m``.

    The placement is that of the study (``place_rig``): the rig level, the baseline along the
    target line, the centre of the baseline ``height_m`` above the mat, and the left edge of
    the common view 0.08 m behind the tee. The placement uses the full-size rig: a smaller
    image has the same view, thus the same geometry.

    ``along_m`` (None: the placement above) puts camera A at this position along the target
    line (fixture X) instead, for example behind the ball for the club-cover shot set. The
    other parts of the placement do not change.
    """
    # ``place_rig`` takes the centre of the baseline: camera A is half a baseline before it.
    centre = None if along_m is None else along_m + MEASURED_BASELINE_M / 2.0
    geometry = place_rig(measured_rig(), distance_m, height_m=height_m, view_centre_x_m=centre)
    return measured_rig(scale), geometry
