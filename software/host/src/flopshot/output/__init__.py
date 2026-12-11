"""Outputs from the FlopShot capture app to simulator software."""

from .integration import (
    MPS_PER_MPH,
    OpenGolfSimBridge,
    OpenGolfSimConfig,
    OpenGolfSimSnapshot,
    ShotResult,
    is_eligible_record,
    load_live_analysis_result,
    shot_result_from_analysis,
)
from .opengolfsim import OpenGolfSimOutput, OpenGolfSimShot

__all__ = [
    "MPS_PER_MPH",
    "OpenGolfSimBridge",
    "OpenGolfSimConfig",
    "OpenGolfSimOutput",
    "OpenGolfSimShot",
    "OpenGolfSimSnapshot",
    "ShotResult",
    "is_eligible_record",
    "load_live_analysis_result",
    "shot_result_from_analysis",
]
