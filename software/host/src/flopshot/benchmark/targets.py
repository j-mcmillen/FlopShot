"""The first accuracy targets of each shot data value, in one table.

Source: the "Complete when" of the milestones in software/docs/vision-plan.md, section 5.
vision-design.md section 10.2 tells that the targets of Vision 4, 6 and 8 are for 95 of 100
shots. A change of a target is one edit in ``TARGETS``.

- Vision 4: ball speed 1 percent, vertical and horizontal launch angle 0.5 degrees, for 95 of
  100 shots, at 0.5 m and at 0.7 m. A result from one camera only does not count.
- Vision 6: club speed 3 percent.
- Vision 7: the set of chips obeys the targets of Vision 4 down to 5 m/s (the same table).
- Vision 8: spin rate 10 percent, spin axis 3 degrees.

Vision 3 (aim, level, scale, movement) has targets for the calibration, not for the shot data.
The benchmark of the shot data does not examine them.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

#: The shot data keys, in the sequence of shot record format section 12.5.
SHOT_KEYS: tuple[str, ...] = (
    "ball_speed_mps",
    "vla_deg",
    "hla_deg",
    "club_speed_mps",
    "spin_rate_rpm",
    "spin_axis_deg",
)

#: The unit of each key (shot record format, section 12.5).
UNITS: dict[str, str] = {
    "ball_speed_mps": "m/s",
    "vla_deg": "deg",
    "hla_deg": "deg",
    "club_speed_mps": "m/s",
    "spin_rate_rpm": "rpm",
    "spin_axis_deg": "deg",
}

#: The keys that are angles: the difference is wrapped to -180 to +180 degrees.
ANGLE_KEYS: frozenset[str] = frozenset({"vla_deg", "hla_deg", "spin_axis_deg"})

PERCENT = "percent"
ABSOLUTE = "absolute"

#: "for 95 of 100 shots" (vision-plan.md, Vision 4; vision-design.md section 10.2).
SHOTS_INSIDE_SHARE = 0.95


@dataclass(frozen=True, slots=True)
class Target:
    """The first target of one value: the error must be less than ``limit`` for the part
    ``share`` of the shots. ``kind`` ``percent``: the limit is a percent of the true value;
    ``absolute``: the limit is in the unit of the key."""

    key: str
    limit: float
    kind: str
    source: str
    share: float = SHOTS_INSIDE_SHARE

    @property
    def unit(self) -> str:
        return "%" if self.kind == PERCENT else UNITS[self.key]

    def text(self) -> str:
        """For example "less than 1 % for 95 of 100 shots"."""
        limit = f"{self.limit:g}"
        unit = " %" if self.kind == PERCENT else f" {UNITS[self.key]}"
        return f"less than {limit}{unit} for {round(self.share * 100)} of 100 shots"

    def required(self, shots: int) -> int:
        """The number of shots that must be inside the target, of ``shots`` shots."""
        return math.ceil(self.share * shots - 1e-9)


TARGETS: dict[str, Target] = {
    "ball_speed_mps": Target("ball_speed_mps", 1.0, PERCENT, "vision-plan.md, Vision 4"),
    "vla_deg": Target("vla_deg", 0.5, ABSOLUTE, "vision-plan.md, Vision 4"),
    "hla_deg": Target("hla_deg", 0.5, ABSOLUTE, "vision-plan.md, Vision 4"),
    "club_speed_mps": Target("club_speed_mps", 3.0, PERCENT, "vision-plan.md, Vision 6"),
    "spin_rate_rpm": Target("spin_rate_rpm", 10.0, PERCENT, "vision-plan.md, Vision 8"),
    "spin_axis_deg": Target("spin_axis_deg", 3.0, ABSOLUTE, "vision-plan.md, Vision 8"),
}

#: vision-design.md section 7.3: for x, y and r, (error / reported uncertainty) must have a
#: standard deviation in this range and a mean in ``Z_MEAN_RANGE``.
Z_SD_RANGE: tuple[float, float] = (0.8, 1.25)
Z_MEAN_RANGE: tuple[float, float] = (-0.2, 0.2)
#: vision-design.md section 8.3: the first value of ``centre_sigma_floor_px``. The benchmark
#: uses it when the analysis settings do not give the value.
CENTRE_SIGMA_FLOOR_PX = 0.25

__all__ = [
    "ABSOLUTE",
    "ANGLE_KEYS",
    "CENTRE_SIGMA_FLOOR_PX",
    "PERCENT",
    "SHOTS_INSIDE_SHARE",
    "SHOT_KEYS",
    "TARGETS",
    "UNITS",
    "Z_MEAN_RANGE",
    "Z_SD_RANGE",
    "Target",
]
