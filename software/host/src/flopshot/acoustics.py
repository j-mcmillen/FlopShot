"""The speed of sound, for the capture app (``flopshot.core.checks``) and for the analysis
(``flopshot.analysis.pipeline``). The analysis does not import the core, thus the value is in a
module that imports nothing."""

from __future__ import annotations

SPEED_OF_SOUND_M_S = 343.0
"""The speed of sound in air at 20 degrees Celsius (m/s). It changes by 0.6 m/s for each degree:
0.17 %, 2.5 us for 0.5 m."""
