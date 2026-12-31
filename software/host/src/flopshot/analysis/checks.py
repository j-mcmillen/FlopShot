"""The checks of the ball path with the microphone and the radar (vision-design.md section 8.4).

They are not inputs of the flight fit: they do not change a value. ``with_checks`` puts them into
``FitChecks``, and the quality step limits the status of a value that one of them contradicts.
"""

from __future__ import annotations

import math
from dataclasses import replace

from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import BallFit, RadarValues


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    v = float(value)
    return v if math.isfinite(v) else None


def mic_check(
    launch_us: float, sigma_us: float, mic_us: float, settings: AnalysisSettings
) -> tuple[float, float | None]:
    """(``mic_launch_difference_us``, ``mic_launch_z``) of ``FitChecks``."""
    diff = launch_us - (mic_us + settings.contact_half_us)
    combined = math.hypot(sigma_us, settings.impact_sigma_us)
    return diff, diff / combined if combined > 0.0 and math.isfinite(diff) else None


def radar_check(
    speed: float, speed_sigma: float | None, radar: RadarValues | None, settings: AnalysisSettings
) -> tuple[float | None, float | None, bool | None]:
    """(``radar_ball_difference``, ``radar_ball_z``, ``radar_contradiction``) of ``FitChecks``."""
    radar_speed = _finite(getattr(radar, "ball_speed_mps", None))
    if radar_speed is None or not radar_speed > 0.0:
        return None, None, None
    diff = (speed - radar_speed) / radar_speed
    r_sigma = _finite(getattr(radar, "ball_speed_sigma_mps", None))
    if r_sigma is None or speed_sigma is None or not r_sigma > 0.0:
        return diff, None, None
    rz = (speed - radar_speed) / math.hypot(speed_sigma, r_sigma)
    return (
        diff,
        rz,
        abs(diff) > settings.radar_difference_min and abs(rz) > settings.radar_sigma_factor,
    )


def with_checks(
    fit: BallFit, mic_us: float | None, radar: RadarValues | None, settings: AnalysisSettings
) -> BallFit:
    """``fit`` with the checks of the microphone and of the radar in ``BallFit.checks``.

    ``mic_us``: the impact time from the microphone, or ``None`` (not evidence, section 8.4).
    After a bounce there is no radar check: the radar can measure the ball before the bounce, and
    the fit gives the speed after it."""
    if not fit.ok or fit.ball_speed_mps is None:
        return fit
    out = fit.checks
    mic = _finite(mic_us)
    if mic is not None and fit.launch_us is not None and fit.launch_sigma_us is not None:
        diff, z = mic_check(fit.launch_us, fit.launch_sigma_us, mic, settings)
        out = replace(
            out,
            mic_launch_difference_us=diff,
            mic_launch_z=z,
            mic_contradiction=None if z is None else abs(z) > settings.mic_launch_z_max,
        )
    if fit.model != "bounce":
        diff_part, rz, wrong = radar_check(
            fit.ball_speed_mps, fit.ball_speed_sigma_mps, radar, settings
        )
        out = replace(
            out, radar_ball_difference=diff_part, radar_ball_z=rz, radar_contradiction=wrong
        )
    return replace(fit, checks=out)


__all__ = ["mic_check", "radar_check", "with_checks"]
