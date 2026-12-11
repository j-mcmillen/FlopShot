"""Outputs from the FlopShot capture app to simulator software.

The names are imported lazily (PEP 562): ``import flopshot.output`` loads only the standard
library. ``flopshot.output.integration`` (the bridge of the capture app) pulls the core checks,
cv2 and numpy; it is imported only when one of its names is used. The small test command
(``flopshot.output.cli``) and the transport (``flopshot.output.opengolfsim``) stay light.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .integration import (
        OpenGolfSimBridge,
        OpenGolfSimConfig,
        OpenGolfSimSnapshot,
        is_eligible_record,
        load_live_analysis_result,
        shot_result_from_analysis,
    )
    from .opengolfsim import OpenGolfSimOutput, OpenGolfSimShot
    from .shotvalues import MPS_PER_MPH, ShotResult

#: Each public name and the module that has it.
_WHERE = {
    "MPS_PER_MPH": "shotvalues",
    "ShotResult": "shotvalues",
    "OpenGolfSimBridge": "integration",
    "OpenGolfSimConfig": "integration",
    "OpenGolfSimSnapshot": "integration",
    "is_eligible_record": "integration",
    "load_live_analysis_result": "integration",
    "shot_result_from_analysis": "integration",
    "OpenGolfSimOutput": "opengolfsim",
    "OpenGolfSimShot": "opengolfsim",
}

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


def __getattr__(name: str) -> Any:
    module = _WHERE.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f".{module}", __name__), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})
