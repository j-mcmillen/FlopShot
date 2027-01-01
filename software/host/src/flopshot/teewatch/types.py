"""Shared types of the tee watcher (issues #53 and #54). Qt-free.

The lead fixed these types before the build. The detector (``flopshot.teewatch``), the core
and the UI all use them. Change them only with the lead.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol

import numpy as np

#: Diameter of a golf ball (mm). The detector uses it to change pixels into millimetres.
BALL_DIAMETER_MM = 42.67

CameraId = Literal["a", "b"]

#: What one camera sees in its tee zone.
#: - ``no_ball``: no ball in or near the zone.
#: - ``outside``: one ball near the zone, but its centre is outside the zone.
#: - ``moving``: one ball in the zone, but it moved in the last ``still_s``.
#: - ``still``: one ball in the zone, still for ``still_s`` or more.
#: - ``several``: more than one ball candidate in or near the zone.
#: - ``dark``: the zone is too dark to decide (no light, or a lit frame without strobe light).
ViewState = Literal["no_ball", "outside", "moving", "still", "several", "dark"]

#: The result for all cameras together (``TeeWatcher.status``).
#: ``placed``: every camera with a zone is ``still`` on the same ball (the word "ready" is
#: kept out of tee code: the arm-word scan of tests/test_core_safety.py forbids it).
#: ``stale``: no frame (with watch flashes: no lit frame) from a camera with a zone in the last
#: ``stale_s``. For the exception see ``watcher.py``.
#: ``off``: no camera has a zone.
TeeState = Literal["placed", "no_ball", "outside", "moving", "several", "dark", "stale", "off"]

GoneState = Literal["gone", "still_there", "unknown"]


@dataclass(frozen=True, slots=True)
class TeeZone:
    """A circle on the image of one camera, in pixels (image coordinates, origin top left)."""

    cx: float
    cy: float
    r: float


@dataclass(frozen=True, slots=True)
class TeeWatchConfig:
    """Session settings of the tee watcher. ``zones``: one zone for each camera that takes
    part; a camera without a zone is ignored. First values: measure them on the real setup."""

    zones: dict[CameraId, TeeZone] = field(default_factory=dict)
    #: Radius range of the ball image (pixels).
    ball_r_min_px: float = 6.0
    ball_r_max_px: float = 60.0
    #: The ball must stay within ``still_px`` of its position for ``still_s`` (owner: 1 s).
    still_s: float = 1.0
    still_px: float = 2.0
    #: A camera with no frame for this time makes the status ``stale``.
    stale_s: float = 0.5
    #: True: the firmware gives watch flashes (every ``flash_div``-th watch frame is lit).
    lit: bool = True
    #: Lit frame minus its unlit neighbours: the strobe light level in the zone (grey levels,
    #: 8 bit; a high percentile less the noise, above the room light change) that shows strobe
    #: light. 1 or more. First value (review finding M1: a dark mat gives about 6).
    flash_min_delta: float = 4.0
    #: The ball radius (pixels) that the setup preview measured for each camera when the user
    #: saved the zones. When a camera has a value, the detector accepts only a ball of about
    #: this size (review finding M2); without one it uses ``ball_r_min_px``..``ball_r_max_px``.
    ball_r_ref_px: dict[CameraId, float] = field(default_factory=dict)
    #: The image size (width, height) of each camera when the user saved its zone. A frame of
    #: another size makes that camera's view "dark" with a reason (review finding m3).
    image_sizes: dict[CameraId, tuple[int, int]] = field(default_factory=dict)
    #: The rotation (0 or 180 degrees, cameras/rotation.py) of each camera when the user saved
    #: its zone. With another rotation the zone is at the wrong place in the image: the core
    #: does not use the zone and tells the user to set it again (core/tee.py).
    rotations: dict[CameraId, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class BallSpot:
    """One ball in the image of one camera."""

    x: float
    y: float
    r: float
    #: Offset of the ball centre from the zone centre, in mm, from the ball size in the image.
    #: +x: right in the image, +y: down in the image.
    dx_mm: float
    dy_mm: float


@dataclass(frozen=True, slots=True)
class TeeView:
    """The result of one frame of one camera (``TeeWatcher.feed``)."""

    camera: CameraId
    t: float  # computer time of the frame (s, monotonic, the clock of the frame times)
    state: ViewState
    ball: BallSpot | None
    still_for_s: float
    #: Lit frames: True if the strobe light was seen, False if not. None: not a lit frame, or
    #: no unlit frame before it to compare with.
    flash_seen: bool | None


@dataclass(frozen=True, slots=True)
class TeeStatus:
    """All cameras together, at time ``t`` (``TeeWatcher.status``)."""

    t: float
    state: TeeState
    views: dict[CameraId, TeeView]
    #: Mean offset from the zone centre over the cameras that see the ball (mm), or None.
    dx_mm: float | None
    dy_mm: float | None
    still_for_s: float
    #: Placement help in words for the main window, for example "Move the ball 12 mm left".
    #: Empty when nothing to say.
    hint: str


@dataclass(frozen=True, slots=True)
class GoneResult:
    """Ball-gone check after a shot (``TeeWatcher.gone``)."""

    state: GoneState
    #: Short reason in words, for the record and the log.
    reason: str
    #: Number of frames that the check used.
    frames: int


class TeeWatcherLike(Protocol):
    """The interface that the core uses. ``flopshot.teewatch.TeeWatcher`` implements it; tests
    can use a fake."""

    def configure(self, config: TeeWatchConfig) -> None: ...

    def feed(self, camera: CameraId, t: float, image: np.ndarray, lit: bool | None) -> TeeView: ...

    def light(self, camera: CameraId, t: float, image: np.ndarray, lit: bool | None) -> bool | None:
        """Only ``flash_seen`` of ``feed``: no ball and no status (a calibration holds the gate)."""
        ...

    def status(self, t: float) -> TeeStatus: ...

    def reset(self) -> None:
        """Forget all frames (for example after the ball gate opened, or after a shot)."""
        ...

    def gone(self, before: TeeStatus | None) -> GoneResult:
        """Decide from the frames fed since the last ``reset`` (the first watch frames after a
        shot) if the ball left the tee. ``before``: the status when the gate opened."""
        ...
