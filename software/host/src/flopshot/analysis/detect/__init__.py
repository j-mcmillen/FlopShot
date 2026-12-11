"""The detect step: one frame in, ball and club observations out (vision-design.md section 7).

Modules (section 12.1):

``interface``
    ``Detector`` (the protocol of section 7.1) and ``DetectContext``.
"""

from __future__ import annotations

from flopshot.analysis.detect.interface import DetectContext, Detector

__all__ = ["DetectContext", "Detector"]
