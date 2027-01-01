"""The default lens: the lens that the analysis uses for a camera without a camera calibration
(vision-design.md section 11.4; issue #230, decision of the owner of 13 December 2026).

``default_camera_model`` is the ONE place that gives this lens. The detect step uses it for the size
of the ball images, and ``lenses.Lenses`` uses it for a camera without a calibration. The flight fit
needs a camera calibration. Without one the shot has no ball values and no club speed (the club step
needs the ball at rest of the flight fit), and it does not go to OpenGolfSim (issue #627).

The values are the MEASURED lens values of one unit, the unit of the owner. They are not the
values of the design (``geometry.nominal_camera_model``: 1333.3 px, the centre of the image, no
distortion). The real lenses have 73 px to 138 px of distortion at the corners of the image and
a focal length of approximately 1372 px. With the nominal lens the ball speed of a shot without
a camera calibration was 12 % to 19 % too high on this unit.

Source of the values: the stereo calibration of the unit of the owner of 12 December 2026, with
the 850 nm filters and a continuous infrared lamp, after the owner set the focus. All digits
are in issue #219, comment "The full values of the stereo calibration with the 850 nm filters,
12 December 2026". The values come from a rough script (``lens_calibrate.py`` of commit
``9225eff``, now in ``software/tools/bench/archive``), from one set of 20 image pairs.
``flopshot.synth.measured`` has the same values for the synthetic images of the measured unit;
a test makes sure that the two copies are equal (the analysis does not import the synthetic
generator).

Limits (the result has the flag ``no_camera_calibration``):

- LENS ONLY. The measured position of camera B is not here and is not used.
- Camera A is the camera with the USB serial SN0001 in the measurement, camera B is the other
  camera. The values are for the upright image (the frames turned 180 degrees, as the capture
  layer gives them), 1280 x 800, image coordinates and lens distortion of OpenCV.
- Another unit has another lens sample and another focus. The same unit has other values after
  a change of the focus (the image centre moved 7 px to 10 px with a new focus). The error of
  the default lens on such a unit is not known. Only a camera calibration of the unit gives ball
  values.
"""

from __future__ import annotations

from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.types import IMAGE_HEIGHT_PX, IMAGE_WIDTH_PX, Camera

#: The source of the values (for a report or a debug output).
DEFAULT_LENS_SOURCE = (
    "measured lens of the unit of the owner: stereo calibration of 12 December 2026 with the "
    "850 nm filters, rough tool, 20 pairs; values: issue #219, comment 'The full values of the "
    "stereo calibration with the 850 nm filters, 12 December 2026'"
)

#: The default lens of each camera at the full image size (1280 x 800).
DEFAULT_LENS: dict[Camera, CameraModel] = {
    "a": CameraModel(
        fx_px=1372.5259021618,
        fy_px=1372.7026753536,
        cx_px=703.0334599516,
        cy_px=351.2233503944,
        dist=(-0.3749806576, 0.1764192399, 0.0002096211, -0.0010023531, 0.0),
        width_px=IMAGE_WIDTH_PX,
        height_px=IMAGE_HEIGHT_PX,
    ),
    "b": CameraModel(
        fx_px=1371.5835003898,
        fy_px=1372.5908952889,
        cx_px=689.4242460667,
        cy_px=372.8758611216,
        dist=(-0.3763909598, 0.184078905, 0.0005236885, 0.0002412702, 0.0),
        width_px=IMAGE_WIDTH_PX,
        height_px=IMAGE_HEIGHT_PX,
    ),
}


def default_camera_model(camera: Camera, width_px: int, height_px: int) -> CameraModel:
    """The default lens of ``camera`` for an image of this size (module text).

    An image of another size than 1280 x 800 gets the same view (the rule of
    ``flopshot.synth.camera.scaled_lens``): the image coordinates scale about the outer edge of
    the image, ``x' = k (x + 0.5) - 0.5`` with ``k = width_px / 1280`` (``height_px / 800`` for
    y), the focal lengths scale with ``k``, and the distortion coefficients do not change.
    """
    model = DEFAULT_LENS[camera]
    if (width_px, height_px) == (model.width_px, model.height_px):
        return model
    kx = width_px / model.width_px
    ky = height_px / model.height_px
    return CameraModel(
        fx_px=model.fx_px * kx,
        fy_px=model.fy_px * ky,
        cx_px=kx * (model.cx_px + 0.5) - 0.5,
        cy_px=ky * (model.cy_px + 0.5) - 0.5,
        dist=model.dist,
        width_px=width_px,
        height_px=height_px,
    )


__all__ = ["DEFAULT_LENS", "DEFAULT_LENS_SOURCE", "default_camera_model"]
