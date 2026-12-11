"""The detect step: one frame in, ball and club observations out (vision-design.md section 7).

Modules (section 12.1):

``interface``
    ``Detector`` (the protocol of section 7.1) and ``DetectContext``.
``regions``
    ``find_regions``: the region stage (section 7.3, steps 1 to 3). Public.
``circlefit``
    ``fit_circle``: the sub-pixel circle fit with edge points from the caller. Public.
``classic``
    ``ClassicDetector``: the first detector (section 7.3).

The fixture solver (task V3-T4) uses ``find_regions``, ``edge_points`` and ``fit_circle``.
"""

from __future__ import annotations

from flopshot.analysis.detect.circlefit import CircleFit, fit_circle
from flopshot.analysis.detect.classic import ClassicDetector, EdgePoints, edge_points
from flopshot.analysis.detect.interface import DetectContext, Detector
from flopshot.analysis.detect.regions import Region, RegionSearch, find_regions

__all__ = [
    "CircleFit",
    "ClassicDetector",
    "DetectContext",
    "Detector",
    "EdgePoints",
    "Region",
    "RegionSearch",
    "edge_points",
    "find_regions",
    "fit_circle",
]
