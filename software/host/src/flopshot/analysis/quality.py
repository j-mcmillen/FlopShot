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

The rules of this version that limit a value to ``estimated`` (no new flag; they follow from
the method and from the steps):

- The method ``radius`` (one camera) for the HLA (sections 5 and 9.5).
- The nominal lens (no camera calibration that applies, section 11.4) for BS, VLA and HLA.
- The nominal orientation (no session calibration, section 11.3) for VLA and HLA.
- An ambiguous association (``Association.ambiguous``, section 8.2) for BS, VLA and HLA: the
  best status of the flag ``few_ball_images`` of section 10.1. The flag itself is task V4-T5.

The club speed (task V6-T1), the spin rate (task V4-T8) and the spin axis (Vision 8) have no
step yet: their status is ``none``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

from flopshot.analysis.types import (
    SHOT_KEYS,
    Association,
    BallFit,
    BallPositions,
    LaunchAngles,
    Quality,
    ShotValue,
    ValueStatus,
)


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
    """The six values of the shot data and ``result`` (section 8.8), first version."""
    values = {k: ShotValue(k) for k in SHOT_KEYS}
    if fit is not None and fit.ok and positions is not None:
        method = fit.method if fit.method != "none" else None
        best: dict[str, ValueStatus] = dict.fromkeys(
            ("ball_speed_mps", "vla_deg", "hla_deg"), "measured"
        )

        def limit(keys: tuple[str, ...]) -> None:
            for k in keys:
                if best[k] == "measured":
                    best[k] = "estimated"

        if fit.method == "radius":
            limit(("hla_deg",))
        if positions.nominal_lens:
            limit(("ball_speed_mps", "vla_deg", "hla_deg"))
        if angles is not None and angles.orientation_source == "nominal":
            limit(("vla_deg", "hla_deg"))
        if association is not None and association.ambiguous:
            limit(("ball_speed_mps", "vla_deg", "hla_deg"))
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
    return Quality(flags=(), examined=(), values=values, result=result_word(values))  # type: ignore[arg-type]


__all__ = ["LIMITS", "Limit", "quality", "result_word", "shot_value"]
