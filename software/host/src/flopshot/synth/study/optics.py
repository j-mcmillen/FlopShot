"""Lens, focus, light and first-order estimates for spin and club speed (study only).

Inputs from the documents:

- Focal length 4 mm, pixel 3 micrometres, 1280 x 800 (vision-design.md section 6.2).
- F-number: F2.0 from the page of the seller (hardware/filter-cap/README.md, "Parts that the
  cap is made for"). Nobody measured it. The study gives the results for a range of F-numbers.
- The filter passes approximately 815 nm to 880 nm (same README); the study uses 850 nm for
  the diffraction.

Thin-lens formulas. The blur diameter on the sensor of a point at the distance ``d`` when the
lens is focused at ``s``: ``c = (f^2 / N) * |d - s| / (d * (s - f))``. The best single focus for
the range ``d_near`` to ``d_far`` gives the same blur at the two ends:
``s = 2 d_near d_far / (d_near + d_far)``. A Gaussian approximation of the point spread function
has the standard deviation ``sqrt((c / 4)^2 + (0.42 lambda N)^2)`` (a uniform disc of diameter
``c`` has ``c / 4``; the Airy pattern is approximately a Gaussian of ``0.42 lambda N``).
"""

from __future__ import annotations

import math

from flopshot.analysis import errors

FOCAL_MM = 4.0
PIXEL_UM = 3.0
F_NUMBER_SELLER = 2.0
WAVELENGTH_UM = 0.85


def best_focus_m(d_near_m: float, d_far_m: float) -> float:
    return 2.0 * d_near_m * d_far_m / (d_near_m + d_far_m)


def blur_diameter_um(
    d_m: float, focus_m: float, f_number: float, focal_mm: float = FOCAL_MM
) -> float:
    """Geometric blur diameter on the sensor (micrometres) of a point at ``d_m``."""
    d = d_m * 1000.0
    s = focus_m * 1000.0
    return 1000.0 * (focal_mm**2 / f_number) * abs(d - s) / (d * (s - focal_mm))


def airy_diameter_um(f_number: float, wavelength_um: float = WAVELENGTH_UM) -> float:
    """Diameter of the first dark ring of the Airy pattern: ``2.44 lambda N``."""
    return 2.44 * wavelength_um * f_number


def hyperfocal_m(f_number: float, coc_um: float, focal_mm: float = FOCAL_MM) -> float:
    return (focal_mm**2 / (f_number * coc_um * 1e-3) + focal_mm) / 1000.0


def depth_of_field_m(
    focus_m: float, f_number: float, coc_um: float, focal_mm: float = FOCAL_MM
) -> tuple[float, float]:
    """Near and far limits (metres) where the blur diameter is ``coc_um`` or less."""
    h = hyperfocal_m(f_number, coc_um, focal_mm)
    f = focal_mm / 1000.0
    near = focus_m * (h - f) / (h + focus_m - 2.0 * f)
    far = focus_m * (h - f) / (h - focus_m) if focus_m < h else math.inf
    return near, far


def psf_sigma_px(d_m: float, focus_m: float, f_number: float, pixel_um: float = PIXEL_UM) -> float:
    """Gaussian approximation of the blur (defocus and diffraction), in pixels."""
    c = blur_diameter_um(d_m, focus_m, f_number)
    sig = math.hypot(c / 4.0, 0.42 * WAVELENGTH_UM * f_number)
    return sig / pixel_um


def ball_diameter_px(distance_m: float) -> float:
    return 2.0 * errors.ball_radius_px(distance_m)


def light_ratio_inverse_square(d_m: float, d_ref_m: float) -> float:
    """Light on the ball at ``d_m`` relative to ``d_ref_m`` for a strobe at the unit."""
    return (d_ref_m / d_m) ** 2


# ----------------------------------------------------------------- spin (vision-plan Vision 8)


def spin_orientation_sigma_needed_deg(
    rate_rpm: float, rel_error: float, dt_s: float, n_images: int, coverage: float = 2.0
) -> float:
    """The orientation error of one image (degrees) that gives a spin rate error of
    ``rel_error * rate`` for ``coverage`` standard deviations (vision-design.md 8.7.1)."""
    sigma_rate = rel_error * rate_rpm / coverage
    return sigma_rate * 360.0 * dt_s * math.sqrt(errors.s_n(n_images)) / 60.0


def orientation_sigma_from_marks_deg(
    distance_m: float, sigma_mark_px: float, n_marks: int
) -> float:
    """A first-order estimate of the orientation error from ``n_marks`` marks near the centre
    of the ball image, each with a position error ``sigma_mark_px``: an angle of
    ``sigma / r`` radians for each mark (ASSUMPTION of the study; task V8-T1 gives the real
    method)."""
    r = errors.ball_radius_px(distance_m)
    return math.degrees(sigma_mark_px / r / math.sqrt(n_marks))


# ----------------------------------------------------------------- club speed (Vision 6)


def club_speed_rel_sigma(
    distance_m: float,
    dt_s: float,
    club_speed_mps: float,
    sigma_club_px: float = 3.0,
    depth_sigma_m: float | None = None,
) -> float:
    """First-order relative error of the club speed from 2 club images (vision-design.md
    section 8.6: 3 px for the club point; ``depth_sigma_m`` = 0.020 for the method
    ``ball_depth``, assumption A8): ``sqrt(2) D sigma / (f dt v)`` and the scale error
    ``depth_sigma / D`` of an assumed depth."""
    pos = math.sqrt(2.0) * errors.sigma_lateral_m(distance_m, sigma_club_px)
    rel = pos / (dt_s * club_speed_mps)
    if depth_sigma_m is not None:
        rel = math.hypot(rel, depth_sigma_m / distance_m)
    return rel
