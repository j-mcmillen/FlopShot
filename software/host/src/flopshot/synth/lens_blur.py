"""The blur of the lens: a Gaussian approximation, and its use on a rendered frame.

Inputs from the documents:

- Focal length 4 mm, pixel 3 micrometres, 1280 x 800 (vision-design.md section 6.2).
- F-number: F2.0 from the page of the seller (hardware/filter-cap/README.md, "Parts that the
  cap is made for"). Nobody measured it.
- The filter passes approximately 815 nm to 880 nm (same README); the module uses 850 nm for
  the diffraction.

Thin-lens formulas. The blur diameter on the sensor of a point at the distance ``d`` when the
lens is focused at ``s``: ``c = (f^2 / N) * |d - s| / (d * (s - f))``. A Gaussian approximation
of the point spread function has the standard deviation ``sqrt((c / 4)^2 + (0.42 lambda N)^2)``
(a uniform disc of diameter ``c`` has ``c / 4``; the Airy pattern is approximately a Gaussian
of ``0.42 lambda N``).

The renderer (``flopshot.synth.render``) has no lens blur. The studies, the calibration
benchmark and tests add it to the signal (electrons) before the noise: ``blur_and_expose``.
"""

from __future__ import annotations

import math

import cv2
import numpy as np

from flopshot.synth.arrangement import Placement
from flopshot.synth.camera import Cam
from flopshot.synth.render import camera_rng, expose

FOCAL_MM = 4.0
PIXEL_UM = 3.0
F_NUMBER_SELLER = 2.0
WAVELENGTH_UM = 0.85


def blur_diameter_um(
    d_m: float, focus_m: float, f_number: float, focal_mm: float = FOCAL_MM
) -> float:
    """Geometric blur diameter on the sensor (micrometres) of a point at ``d_m``."""
    d = d_m * 1000.0
    s = focus_m * 1000.0
    return 1000.0 * (focal_mm**2 / f_number) * abs(d - s) / (d * (s - focal_mm))


def psf_sigma_px(d_m: float, focus_m: float, f_number: float, pixel_um: float = PIXEL_UM) -> float:
    """Gaussian approximation of the blur (defocus and diffraction), in pixels."""
    c = blur_diameter_um(d_m, focus_m, f_number)
    sig = math.hypot(c / 4.0, 0.42 * WAVELENGTH_UM * f_number)
    return sig / pixel_um


def blur_and_expose(
    electrons: np.ndarray, sigma_px: float, placement: Placement, cam: Cam, seed: int
) -> np.ndarray:
    e = electrons.astype(np.float64)
    if sigma_px > 0.0:
        e = cv2.GaussianBlur(e, (0, 0), sigmaX=sigma_px, sigmaY=sigma_px)
    return expose(e, placement.rig.sensor(cam), camera_rng(seed, cam))
