"""Step 8 of the analysis, first version: the value status (vision-design.md sections 8.8 and 10).

Task V4-T4 (issue #86) gives the part of step 8 that the result needs now: the six values with
their status (section 10.3), their uncertainty and the part ``c_u`` of the confidence (section
10.4). Task V4-T5 (issue #87) adds the quality flags of section 10.1, their best status and their
factors of the confidence. Until then ``Quality.flags`` and ``Quality.examined`` are empty: no
flag was examined (shot record format, section 12.6).

The status rule of section 10.3, with the limits of section 10.2, for each key:

1. No value from the step (no fit, a rejected fit, no angle): ``none``.
2. An uncertainty above the estimated limit ``sigma_e``: ``none``.
3. ``estimated`` if a rule below limits the value, or the uncertainty is above the measured
   limit ``sigma_m``.
4. Else ``measured``.

The rules of this version that limit a value to ``estimated`` (no flag yet; each is a
``StatusCause`` in ``Quality.causes`` with the name of the flag that task V4-T5 makes of it):

- ``one_camera``: the method ``radius`` (one camera) for the HLA (sections 5 and 9.5).
- ``no_camera_calibration``: the nominal lens (``BallPositions.nominal_lens``, section 11.4)
  for BS, VLA and HLA.
- ``no_session_calibration``: the nominal orientation (section 11.3) for VLA and HLA.
- ``few_ball_images``: an ambiguous association (``Association.ambiguous`` or
  ``BallPositions.ambiguous``, section 8.2) for BS, VLA, HLA and the launch time.
- Added by the review of task V4-T4, the contradictions of the independent checks of the fit
  (``FitChecks``, section 8.4): ``launch_outside_window`` (the flash timing),
  ``mic_disagrees`` (the microphone) and ``radar_disagrees`` (the radar ball speed) for BS and
  the launch time; ``radius_contradiction`` (a position of the fit or the ball at rest with
  ``radius_contradiction``) for BS, VLA, HLA and the launch time;
  ``calibration_scale_not_known`` (``BallFit.scale_sigma_ratio`` is ``None``) for BS.

The club speed (task V6-T1) and the spin axis (Vision 8) have no step yet: their status is
``none``. ``quality`` gives the spin rate the status ``none`` as well; ``with_spin`` then adds
the spin of step 7 (task V4-T8: the spin model, best status ``estimated``), because the spin
model needs the status of the ball speed and the VLA first (section 8.7.2).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import replace

from flopshot.analysis.types import (
    SHOT_KEYS,
    Association,
    BallFit,
    BallPositions,
    LaunchAngles,
    Quality,
    ShotValue,
    SpinResult,
    StatusCause,
    ValueStatus,
)

#: The key of the launch time in ``StatusCause.keys`` (not a key of the shot data).
LAUNCH_KEY = "launch_us"

_BALL = ("ball_speed_mps", "vla_deg", "hla_deg")
_TIME = ("ball_speed_mps", LAUNCH_KEY)


def causes_of(
    association: Association | None,
    positions: BallPositions,
    fit: BallFit,
    angles: LaunchAngles | None,
) -> tuple[StatusCause, ...]:
    """The rules of the first quality step that apply (see the module text)."""
    out: list[StatusCause] = []

    def add(name: str, keys: tuple[str, ...], text: str) -> None:
        out.append(StatusCause(name, keys, "estimated", text))

    if fit.method == "radius":
        add("one_camera", ("hla_deg",), "The positions come from one camera.")
    if positions.nominal_lens:
        add("no_camera_calibration", _BALL, "The camera calibration does not apply.")
    if angles is not None and angles.orientation_source == "nominal":
        if angles.hla_sigma_deg is None:
            # The aim of the nominal orientation is not known (section 8.5): no HLA.
            add("no_session_calibration", ("vla_deg",), "The nominal orientation.")
            out.append(
                StatusCause(
                    "no_session_calibration",
                    ("hla_deg",),
                    "none",
                    "Without a session calibration the aim of the unit is not known.",
                )
            )
        else:
            add("no_session_calibration", ("vla_deg", "hla_deg"), "The nominal orientation.")
    if (association is not None and association.ambiguous) or positions.ambiguous:
        add("few_ball_images", (*_BALL, LAUNCH_KEY), "The flash numbers are not certain.")
    c = fit.checks
    if c.launch_outside_window:
        add(
            "launch_outside_window",
            _TIME,
            "The launch time is outside the window of the flash timing.",
        )
    if c.mic_contradiction:
        add("mic_disagrees", _TIME, "The launch time disagrees with the microphone.")
    if c.radar_contradiction:
        add("radar_disagrees", _TIME, "The ball speed disagrees with the radar.")
    if c.radius_contradictions > 0 or c.rest_radius_contradiction:
        add(
            "radius_contradiction",
            (*_BALL, LAUNCH_KEY),
            "The radius of a ball image contradicts the distance of its position.",
        )
    if fit.scale_sigma_ratio is None:
        add(
            "calibration_scale_not_known",
            ("ball_speed_mps",),
            "The calibration does not give the uncertainty of its scale.",
        )
    return tuple(out)


class Limit:
    """The two limits of the standard uncertainty of one key (section 10.2). ``relative``: the
    limits are parts of the value (for example 0.005 is 0.5 %)."""

    __slots__ = ("estimated", "measured", "relative")

    def __init__(self, measured: float, estimated: float, relative: bool) -> None:
        self.measured = measured
        self.estimated = estimated
        self.relative = relative

    def bounds(self, value: float) -> tuple[float, float]:
        if self.relative:
            return self.measured * abs(value), self.estimated * abs(value)
        return self.measured, self.estimated


#: Section 10.2 (first values).
LIMITS: Mapping[str, Limit] = {
    "ball_speed_mps": Limit(0.005, 0.03, True),
    "vla_deg": Limit(0.25, 5.0, False),
    "hla_deg": Limit(0.25, 5.0, False),
    "club_speed_mps": Limit(0.015, 0.06, True),
    "spin_rate_rpm": Limit(0.05, 0.5, True),
    "spin_axis_deg": Limit(1.5, 10.0, False),
}


def shot_value(
    key: str,
    value: float | None,
    sigma: float | None,
    method: str | None,
    best: ValueStatus = "measured",
) -> ShotValue:
    """One value with the status of section 10.3 and the confidence ``c_u`` of section 10.4.
    ``best``: the best status that the rules permit."""
    if (
        best == "none"
        or value is None
        or sigma is None
        or not math.isfinite(value)
        or not math.isfinite(sigma)
        or sigma < 0.0
    ):
        return ShotValue(key)
    s_m, s_e = LIMITS[key].bounds(value)
    if not sigma <= s_e:
        return ShotValue(key)
    status: ValueStatus = "measured" if best == "measured" and sigma <= s_m else "estimated"
    c_u = 1.0
    if sigma > s_m:
        c_u = 1.0 - 0.5 * (sigma - s_m) / (s_e - s_m)
    return ShotValue(key, float(value), float(sigma), status, float(c_u), method)


def result_word(values: Mapping[str, ShotValue]) -> str:
    """``Quality.result`` (section 8.8)."""
    if values["ball_speed_mps"].status == "measured" and values["vla_deg"].status == "measured":
        return "ok"
    if any(v.status != "none" for v in values.values()):
        return "partial"
    return "failed"


def quality(
    association: Association | None,
    positions: BallPositions | None,
    fit: BallFit | None,
    angles: LaunchAngles | None,
) -> Quality:
    """The six values of the shot data, ``result`` (section 8.8), the causes that limit the
    status and the status of the launch time; first version."""
    values = {k: ShotValue(k) for k in SHOT_KEYS}
    causes: tuple[StatusCause, ...] = ()
    launch_status: ValueStatus = "none"
    if fit is not None and fit.ok and positions is not None:
        method = fit.method if fit.method != "none" else None
        best: dict[str, ValueStatus] = dict.fromkeys((*_BALL, LAUNCH_KEY), "measured")
        causes = causes_of(association, positions, fit, angles)
        rank = {"none": 0, "estimated": 1, "measured": 2}
        for cause in causes:
            for k in cause.keys:
                if k in best and rank[cause.best] < rank[best[k]]:
                    best[k] = cause.best
        if (
            fit.launch_us is not None
            and fit.launch_sigma_us is not None
            and math.isfinite(fit.launch_us)
        ):
            launch_status = best[LAUNCH_KEY]
        values["ball_speed_mps"] = shot_value(
            "ball_speed_mps",
            fit.ball_speed_mps,
            fit.ball_speed_sigma_mps,
            method,
            best["ball_speed_mps"],
        )
        if angles is not None:
            values["vla_deg"] = shot_value(
                "vla_deg", angles.vla_deg, angles.vla_sigma_deg, method, best["vla_deg"]
            )
            values["hla_deg"] = shot_value(
                "hla_deg", angles.hla_deg, angles.hla_sigma_deg, method, best["hla_deg"]
            )
    return Quality(
        flags=(),
        examined=(),
        values=values,
        result=result_word(values),  # type: ignore[arg-type]
        causes=causes,
        launch_status=launch_status,
    )


def with_spin(q: Quality, spin: SpinResult | None) -> Quality:
    """``q`` with the spin rate and the spin axis of step 7 (section 8.7; task V4-T8).

    A spin from the model (``method`` ``"model"``, section 8.7.2) has the best status
    ``estimated`` for the spin rate (section 10.3, rule 3) and the status ``none`` for the spin
    axis. A measured spin (``"pattern"``, Vision 8) has the best status ``measured``; Vision 8
    adds its own limits (section 8.7.1). ``None`` or ``method`` ``"none"``: no spin values.
    """
    if spin is None or spin.method not in ("model", "pattern"):
        return q
    rate_best: ValueStatus = "estimated" if spin.method == "model" else "measured"
    axis_best: ValueStatus = "none" if spin.method == "model" else "measured"
    values = dict(q.values)
    values["spin_rate_rpm"] = shot_value(
        "spin_rate_rpm", spin.spin_rate_rpm, spin.spin_rate_sigma_rpm, spin.method, rate_best
    )
    values["spin_axis_deg"] = shot_value(
        "spin_axis_deg", spin.spin_axis_deg, spin.spin_axis_sigma_deg, spin.method, axis_best
    )
    return replace(q, values=values, result=result_word(values))


__all__ = [
    "LAUNCH_KEY",
    "LIMITS",
    "Limit",
    "causes_of",
    "quality",
    "result_word",
    "shot_value",
    "with_spin",
]
