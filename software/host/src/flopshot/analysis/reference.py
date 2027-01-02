"""Step 5 of the analysis: the launch angles in the target frame (vision-design.md section 8.5).

Task V4-T4 (issue #86). Input: the ``BallFit`` of step 4 and the session calibration (or
``None``). Output: ``LaunchAngles``.

1. ``R = R_unit_fixture`` of the session calibration that applies (status ``"ok"`` or
   ``"warning"``, section 6.6). Without one, the nominal orientation of section 8.5: the
   designed mounting of the unit from the pose of camera B (``fit.nominal_r_unit_fixture``;
   ``orientation_source`` ``"nominal"``) with the uncertainty ``nominal_aim_sigma_deg`` and
   ``nominal_level_sigma_deg``. A value ``None`` (not known) gives the angles that need it no
   uncertainty, thus the status ``none``: the aim is not known (the HLA), the level is 3
   degrees (the VLA).
2. ``v_target = R^T v_unit``, ``v_target_cov = R^T v_unit_cov R`` (vision-frames.md section 7).
3. The angles: vision-frames.md section 8.2.
4. The uncertainty: ``v_target_cov`` through the Jacobian of the formulas, then the reference::

       vla_sigma^2 = fit^2 + level_sigma^2
       hla_sigma^2 = fit^2 + aim_sigma^2 + (level_sigma x tan(vla))^2

   ``pointing_sigma_deg`` and the slope of the mat are not in it (section 8.5). A value of the
   session calibration that is not a finite number of 0 or more is not known (``None``).

Only this step uses the aim and the level (with the direction of gravity in step 4).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np

from flopshot.analysis.calibration import SessionCalibration
from flopshot.analysis.lenses import NOMINAL_R_UNIT_FIXTURE
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import BallFit, LaunchAngles


def applies(session_calibration: SessionCalibration | None) -> bool:
    """True if the analysis can use the session calibration: it is there and its status is not
    ``"fail"`` (section 6.6)."""
    return session_calibration is not None and session_calibration.status != "fail"


def _sigma(value: object) -> float | None:
    """A standard uncertainty: a finite number of 0 or more, else ``None`` (not known)."""
    if isinstance(value, bool) or not isinstance(value, int | float | np.floating | np.integer):
        return None
    v = float(value)
    return v if math.isfinite(v) and v >= 0.0 else None


def angles_of(v_target: np.ndarray) -> tuple[float, float, float | None]:
    """(ball speed, VLA, HLA) of vision-frames.md section 8.2. The HLA is ``None`` for a
    velocity without a horizontal part."""
    vx, vy, vz = (float(c) for c in v_target)
    h = math.hypot(vx, vy)
    vla = math.degrees(math.atan2(vz, h))
    hla = math.degrees(math.atan2(-vy, vx)) if h > 0.0 else None
    return math.sqrt(vx * vx + vy * vy + vz * vz), vla, hla


def _gradients(v_target: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
    """The gradients of the VLA and of the HLA (radians) to ``v_target``."""
    vx, vy, vz = (float(c) for c in v_target)
    h2 = vx * vx + vy * vy
    s2 = h2 + vz * vz
    h = math.sqrt(h2)
    if h == 0.0:
        return np.array([0.0, 0.0, 0.0]), None
    g_vla = np.array([-vz * vx / h, -vz * vy / h, h]) / s2
    g_hla = np.array([vy, -vx, 0.0]) / h2
    return g_vla, g_hla


@dataclass(frozen=True, slots=True, eq=False)
class Orientation:
    """The orientation of the target frame that applies (step 1 of the module text).
    ``aim_sigma_deg`` and ``level_sigma_deg``: ``None`` if not known."""

    r_unit_fixture: np.ndarray
    source: Literal["session_calibration", "nominal"]
    aim_sigma_deg: float | None
    level_sigma_deg: float | None
    session_calibration_id: str | None


def orientation(
    session_calibration: SessionCalibration | None,
    settings: AnalysisSettings,
    nominal: np.ndarray | None = None,
) -> Orientation:
    """The orientation of the session calibration that applies, else the nominal one. ``nominal``:
    as for ``reference``."""
    if applies(session_calibration) and session_calibration is not None:
        return Orientation(
            np.asarray(session_calibration.R_unit_fixture, dtype=np.float64),
            "session_calibration",
            _sigma(session_calibration.aim_sigma_deg),
            _sigma(session_calibration.level_sigma_deg),
            session_calibration.session_calibration_id,
        )
    r = NOMINAL_R_UNIT_FIXTURE
    if nominal is not None:
        given = np.asarray(nominal, dtype=np.float64)
        if given.shape == (3, 3) and np.all(np.isfinite(given)):
            r = given
    return Orientation(
        r,
        "nominal",
        _sigma(settings.nominal_aim_sigma_deg),
        _sigma(settings.nominal_level_sigma_deg),
        None,
    )


def reference(
    fit: BallFit,
    session_calibration: SessionCalibration | None,
    settings: AnalysisSettings | None = None,
    *,
    nominal: np.ndarray | None = None,
) -> LaunchAngles | None:
    """Step 5 (vision-design.md section 8.5). ``None`` if the fit has no velocity or the
    velocity is 0.

    ``nominal``: the nominal orientation without a session calibration
    (``fit.nominal_r_unit_fixture`` of the camera calibration); ``None`` gives
    ``NOMINAL_R_UNIT_FIXTURE``.
    """
    settings = settings or AnalysisSettings()
    if fit.v_unit_mps is None or fit.v_unit_cov is None:
        return None
    v = np.asarray(fit.v_unit_mps, dtype=np.float64).reshape(3)
    cov = np.asarray(fit.v_unit_cov, dtype=np.float64).reshape(3, 3)
    if not (np.all(np.isfinite(v)) and np.all(np.isfinite(cov))) or not np.any(v != 0.0):
        return None
    frame = orientation(session_calibration, settings, nominal)
    r, aim, level = frame.r_unit_fixture, frame.aim_sigma_deg, frame.level_sigma_deg
    vt = r.T @ v
    ct = r.T @ cov @ r
    ct = 0.5 * (ct + ct.T)
    _, vla, hla = angles_of(vt)
    g_vla, g_hla = _gradients(vt)
    vla_fit = math.degrees(math.sqrt(max(float(g_vla @ ct @ g_vla), 0.0)))
    vla_sigma = None if level is None else math.hypot(vla_fit, level)
    hla_fit = hla_sigma = None
    if g_hla is not None and hla is not None:
        hla_fit = math.degrees(math.sqrt(max(float(g_hla @ ct @ g_hla), 0.0)))
        if aim is not None and level is not None:
            tilt = level * math.tan(math.radians(vla))
            hla_sigma = math.sqrt(hla_fit**2 + aim**2 + tilt**2)
    return LaunchAngles(
        v_target_mps=vt,
        v_target_cov=ct,
        vla_deg=vla,
        vla_sigma_deg=vla_sigma,
        hla_deg=hla,
        hla_sigma_deg=hla_sigma,
        orientation_source=frame.source,
        session_calibration_id=frame.session_calibration_id,
        vla_fit_sigma_deg=vla_fit,
        hla_fit_sigma_deg=hla_fit,
    )


__all__ = ["Orientation", "angles_of", "applies", "orientation", "reference"]
