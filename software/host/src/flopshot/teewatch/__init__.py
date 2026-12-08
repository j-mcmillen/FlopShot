"""Tee watcher: finds the ball in the tee zone of each camera (issues #53 and #54). Qt-free.

The detector agent adds ``TeeWatcher`` here. The shared types are in ``types``.
"""

from flopshot.teewatch.types import (
    BALL_DIAMETER_MM,
    BallSpot,
    CameraId,
    GoneResult,
    GoneState,
    TeeState,
    TeeStatus,
    TeeView,
    TeeWatchConfig,
    TeeWatcherLike,
    TeeZone,
    ViewState,
)

__all__ = [
    "BALL_DIAMETER_MM",
    "BallSpot",
    "CameraId",
    "GoneResult",
    "GoneState",
    "TeeState",
    "TeeStatus",
    "TeeView",
    "TeeWatchConfig",
    "TeeWatcherLike",
    "TeeZone",
    "ViewState",
]
