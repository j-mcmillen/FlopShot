"""The club speed of the shot from the images and the radar (vision-design.md section 8.6.2).
Owner decision, issue #627.

The images and the radar each give a speed with a standard uncertainty. ``fuse_club`` gives one
speed and tells its sources (``ClubFusion.rule``):

- ``merged``: the two speeds agree. The mean with the weights ``1 / uncertainty^2``. If the
  difference is larger than one combined uncertainty, the uncertainty of the mean becomes larger by
  the same factor.
- ``images`` or ``radar``: only this source has a speed.
- ``disagree``: the difference is too large for the two uncertainties. There is no mean: the speed
  of the source with the smaller relative uncertainty stays, and its uncertainty is half the
  difference or more. The quality step sets the flag ``radar_disagrees``,
  and gives no club speed if the own uncertainty of this source is above its usual limit.
- ``none``: no source has a speed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import ClubResult, RadarValues

FusionRule = Literal["merged", "images", "radar", "disagree", "none"]
#: ``method`` of a mean of the two sources (shot record format, section 12.4).
METHOD_FUSION = "fusion"
METHOD_RADAR = "radar"


@dataclass(frozen=True, slots=True)
class ClubSource:
    """The speed of one source: its uncertainty and its weight in the speed of the shot (0 to 1)."""

    speed_mps: float
    sigma_mps: float
    method: str
    weight: float = 0.0


@dataclass(frozen=True, slots=True)
class ClubFusion:
    """The club speed of the shot before the quality step, and its two inputs."""

    rule: FusionRule = "none"
    speed_mps: float | None = None
    sigma_mps: float | None = None
    method: str | None = None
    images: ClubSource | None = None
    radar: ClubSource | None = None
    #: (images - radar) / radar, and the difference in combined standard uncertainties.
    difference: float | None = None
    z: float | None = None

    @property
    def uses_images(self) -> bool:
        return self.images is not None and self.images.weight > 0.0

    @property
    def uses_radar(self) -> bool:
        return self.radar is not None and self.radar.weight > 0.0


def _source(speed: object, sigma: object, method: str, weight: float = 0.0) -> ClubSource | None:
    for v in (speed, sigma):
        if isinstance(v, bool) or not isinstance(v, int | float):
            return None
        if not math.isfinite(v) or v <= 0.0:
            return None
    return ClubSource(float(speed), float(sigma), method, weight)  # type: ignore[arg-type]


def fuse_club(
    club: ClubResult | None, radar: RadarValues | None, settings: AnalysisSettings
) -> ClubFusion:
    """The club speed from ``club`` (the images) and ``radar``. See the module text."""
    images = None
    if club is not None and club.method != "none":
        images = _source(club.club_speed_mps, club.club_speed_sigma_mps, club.method, 1.0)
    other = None
    if radar is not None:
        other = _source(radar.club_speed_mps, radar.club_speed_sigma_mps, METHOD_RADAR, 1.0)
    if images is None or other is None:
        one = images or other
        if one is None:
            return ClubFusion()
        rule: FusionRule = "radar" if images is None else "images"
        return ClubFusion(rule, one.speed_mps, one.sigma_mps, one.method, images, other)

    gap = images.speed_mps - other.speed_mps
    difference = gap / other.speed_mps
    z = gap / math.hypot(images.sigma_mps, other.sigma_mps)
    disagree = (
        abs(difference) > settings.radar_difference_min and abs(z) > settings.club_fusion_z_max
    )
    if disagree:
        keep = min(images, other, key=lambda s: s.sigma_mps / s.speed_mps)
        share = 1.0 if keep is images else 0.0
        speed, sigma, method = keep.speed_mps, max(keep.sigma_mps, 0.5 * abs(gap)), keep.method
    else:
        a, b = images.sigma_mps**-2, other.sigma_mps**-2
        share = a / (a + b)
        speed = share * images.speed_mps + (1.0 - share) * other.speed_mps
        sigma, method = math.sqrt(1.0 / (a + b)) * max(1.0, abs(z)), METHOD_FUSION
    return ClubFusion(
        "disagree" if disagree else "merged",
        speed,
        sigma,
        method,
        ClubSource(images.speed_mps, images.sigma_mps, images.method, share),
        ClubSource(other.speed_mps, other.sigma_mps, other.method, 1.0 - share),
        difference,
        z,
    )


__all__ = [
    "METHOD_FUSION",
    "METHOD_RADAR",
    "ClubFusion",
    "ClubSource",
    "FusionRule",
    "fuse_club",
]
