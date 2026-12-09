"""The tee watcher detector (issues #53 and #54): finds the ball in the tee zone of each camera.

How it decides, for each frame of a camera with a zone (``feed``):

1. Only a square region around the zone is used: a ball is "near the zone" when its centre is
   within the zone radius plus ``ball_r_max_px`` of the zone centre. The region is one more
   ``ball_r_max_px`` larger, so that such a ball is fully in it.
2. Lit frame (``lit`` True) with an unlit frame of the same camera from the last
   ``REF_MAX_AGE_S``: the mean of (lit - unlit) in the zone must be ``flash_min_delta`` or more
   (``flash_seen``). If not, the view is ``dark``. If yes, the ball finder searches the
   difference image, which shows only strobe light. Without a recent unlit frame, the raw
   lit image is searched and ``flash_seen`` is None.
3. Unlit frame (``lit`` False): it becomes the reference of the next lit frame. It also gives a
   view from the raw image. Stream frame (``lit`` None): the raw image, ``flash_seen`` None.
4. The ball images near the zone give the state: none (``no_ball``, or ``dark`` for a raw image
   with a zone mean under ``DARK_MEAN_LEVEL``), more than one (``several``), one with its centre
   outside the zone (``outside``), one in the zone (``moving``, or ``still`` after it stayed
   within ``still_px`` for ``still_s``).

Which frames make the status: with ``config.lit`` True, the lit frames and the stream frames
(``lit`` None); the unlit frames give a view only. With ``config.lit`` False, all frames.

Offsets in mm: from the radius of the ball image (``BALL_DIAMETER_MM``). Directions in the
hint are image directions (left, right, up, down in the image of camera A; of camera B when
camera A has no zone), not directions on the mat.

Robustness: ``feed`` never raises. An odd input (an empty image, a wrong shape or dtype, a
NaN time, a zone outside the image) is logged once and gives a ``dark`` view. ``configure``
replaces bad values (NaN, negative) by the defaults and drops bad zones, with a log line.

Not thread-safe: the core calls it from one thread.
"""

from __future__ import annotations

import dataclasses
import logging
import math
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from flopshot.core.ballfind import decode_image
from flopshot.teewatch.finder import find_spots
from flopshot.teewatch.gone import GONE_MAX_FRAMES, Seen, decide_gone
from flopshot.teewatch.hints import hint_for
from flopshot.teewatch.still import StillTimer
from flopshot.teewatch.types import (
    BALL_DIAMETER_MM,
    BallSpot,
    CameraId,
    GoneResult,
    TeeState,
    TeeStatus,
    TeeView,
    TeeWatchConfig,
    TeeZone,
    ViewState,
)

log = logging.getLogger(__name__)

# --- First values ---------------------------------------------------------------------------

# An unlit frame is the reference of a lit frame of the same camera for this time (s). At
# 20 watch frames per second, the unlit frame is 50 ms before the lit frame.
REF_MAX_AGE_S = 0.2
# Raw image (no difference image) without a ball: the zone is "dark" when its mean grey level
# is below this. Through the 850 nm filter, a room without infrared light gives almost black.
DARK_MEAN_LEVEL = 10.0
# Extra pixels around the search region (for the smoothing filter at the edge).
REGION_MARGIN_PX = 2
# Limits of the configuration values (a bad value takes the default).
MAX_BALL_R_PX = 400.0

CAMERAS: tuple[CameraId, ...] = ("a", "b")

# The order of the status states for the cameras together: the first that one camera shows.
_STATE_ORDER: tuple[ViewState, ...] = ("dark", "several", "outside", "no_ball", "moving")


@dataclass(slots=True)
class _Region:
    """The search region of one camera for one image size."""

    shape: tuple[int, int]
    x0: int
    y0: int
    x1: int
    y1: int
    zone_mask: np.ndarray  # uint8, 255 inside the zone, region coordinates


@dataclass(slots=True)
class _Camera:
    zone: TeeZone
    region: _Region | None = None
    ref: np.ndarray | None = None  # region of the last unlit frame (a copy)
    ref_t: float = -math.inf
    ref_shape: tuple[int, int] | None = None
    still: StillTimer = field(default_factory=StillTimer)
    view: TeeView | None = None  # the last view that counts for the status


def _finite(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


class TeeWatcher:
    """Implements ``TeeWatcherLike``. See the module docstring for the method."""

    def __init__(self, config: TeeWatchConfig | None = None) -> None:
        self._config = TeeWatchConfig()
        self._cams: dict[CameraId, _Camera] = {}
        self._seen: list[Seen] = []
        self._warned: set[str] = set()
        self.configure(config if config is not None else TeeWatchConfig())

    @property
    def config(self) -> TeeWatchConfig:
        """The configuration in use (after the check of ``configure``)."""
        return self._config

    # --- configuration -----------------------------------------------------------------------

    def configure(self, config: TeeWatchConfig) -> None:
        """Use a new configuration. Forgets all frames."""
        self._warned.clear()
        self._config = self._checked(config)
        self._cams = {cam: _Camera(zone) for cam, zone in self._config.zones.items()}
        self._seen = []

    def _checked(self, config: Any) -> TeeWatchConfig:
        default = TeeWatchConfig()
        if not isinstance(config, TeeWatchConfig):
            log.warning("Tee watcher: configuration %r is not a TeeWatchConfig: off", config)
            return default
        values: dict[str, Any] = {}
        positive = ("ball_r_min_px", "ball_r_max_px", "still_px", "stale_s")
        not_negative = ("still_s", "flash_min_delta")
        for name in positive + not_negative:
            value = getattr(config, name)
            ok = _finite(value) and (value > 0 if name in positive else value >= 0)
            if ok and name.startswith("ball_r") and value > MAX_BALL_R_PX:
                ok = False
            if ok:
                values[name] = float(value)
            else:
                log.warning(
                    "Tee watcher: bad %s %r: the default %r is used",
                    name,
                    value,
                    getattr(default, name),
                )
                values[name] = getattr(default, name)
        if values["ball_r_min_px"] > values["ball_r_max_px"]:
            log.warning("Tee watcher: ball_r_min_px is above ball_r_max_px: defaults are used")
            values["ball_r_min_px"] = default.ball_r_min_px
            values["ball_r_max_px"] = default.ball_r_max_px
        zones: dict[CameraId, TeeZone] = {}
        raw_zones = config.zones if isinstance(config.zones, dict) else {}
        for cam, zone in raw_zones.items():
            if (
                cam in CAMERAS
                and isinstance(zone, TeeZone)
                and _finite(zone.cx)
                and _finite(zone.cy)
                and _finite(zone.r)
                and zone.r > 0
            ):
                zones[cam] = TeeZone(float(zone.cx), float(zone.cy), float(zone.r))
            else:
                log.warning("Tee watcher: bad zone %r for camera %r: ignored", zone, cam)
        return dataclasses.replace(config, zones=zones, lit=bool(config.lit), **values)

    def _warn_once(self, key: str, message: str, *args: object) -> None:
        if key not in self._warned:
            self._warned.add(key)
            log.warning("Tee watcher: " + message, *args)

    # --- frames --------------------------------------------------------------------------------

    def _counts(self, lit: bool | None) -> bool:
        """True if a frame with this ``lit`` value makes the status."""
        return lit is not False if self._config.lit else True

    def feed(self, camera: CameraId, t: float, image: Any, lit: bool | None) -> TeeView:
        """Use one frame of one camera. ``image``: a 2-D uint8 array, a BGR array, JPEG or PNG
        bytes, or a camera ``Frame`` (its payload). Never raises."""
        try:
            return self._feed(camera, t, image, lit)
        except Exception:
            log.exception("Tee watcher: error for a frame of camera %r", camera)
            return TeeView(camera, t, "dark", None, 0.0, None)

    def _feed(self, camera: CameraId, t: float, image: Any, lit: bool | None) -> TeeView:
        cam = self._cams.get(camera)
        if cam is None:
            # A camera without a zone is ignored.
            return TeeView(camera, t, "no_ball", None, 0.0, None)
        if not _finite(t):
            self._warn_once(f"t-{camera}", "frame time %r of camera %s: ignored", t, camera)
            return TeeView(camera, t, "dark", None, 0.0, None)
        t = float(t)
        counts = self._counts(lit)
        img = decode_image(getattr(image, "payload", image))
        region = None if img is None else self._region(cam, img.shape)
        if img is None or region is None:
            self._warn_once(
                f"image-{camera}",
                "frame of camera %s has no usable image in the zone (%s): dark",
                camera,
                _describe(image),
            )
            return self._finish(cam, camera, t, "dark", None, 0.0, None, (), counts)
        roi = img[region.y0 : region.y1, region.x0 : region.x1]
        if lit is False:
            cam.ref = roi.copy()
            cam.ref_t = t
            cam.ref_shape = region.shape

        search = roi
        diff = False
        flash_seen: bool | None = None
        if lit is True and cam.ref is not None and cam.ref_shape == region.shape:
            age = t - cam.ref_t
            if 0.0 <= age <= REF_MAX_AGE_S:
                delta = cv2.mean(roi, region.zone_mask)[0] - cv2.mean(cam.ref, region.zone_mask)[0]
                flash_seen = delta >= self._config.flash_min_delta
                if not flash_seen:
                    return self._finish(cam, camera, t, "dark", None, 0.0, False, (), counts)
                search = cv2.subtract(roi, cam.ref)
                diff = True

        cfg = self._config
        zone = cam.zone
        found = find_spots(search, cfg.ball_r_min_px, cfg.ball_r_max_px)
        near_limit = zone.r + cfg.ball_r_max_px
        spots = tuple(
            (s.x + region.x0, s.y + region.y0, s.r)
            for s in found.spots
            if math.dist((s.x + region.x0, s.y + region.y0), (zone.cx, zone.cy)) <= near_limit
        )
        state: ViewState
        ball: BallSpot | None = None
        still_for = 0.0
        if not spots:
            dark = not diff and cv2.mean(roi, region.zone_mask)[0] < DARK_MEAN_LEVEL
            state = "dark" if dark else "no_ball"
        elif len(spots) > 1:
            state = "several"
        else:
            x, y, r = spots[0]
            mm_per_px = BALL_DIAMETER_MM / (2.0 * r)
            ball = BallSpot(x, y, r, (x - zone.cx) * mm_per_px, (y - zone.cy) * mm_per_px)
            if math.dist((x, y), (zone.cx, zone.cy)) > zone.r:
                state = "outside"
            else:
                if counts:
                    still_for = cam.still.add(t, x, y, cfg.still_px)
                else:
                    still_for = cam.still.peek(t, x, y, cfg.still_px)
                state = "still" if still_for >= cfg.still_s else "moving"
        return self._finish(cam, camera, t, state, ball, still_for, flash_seen, spots, counts)

    def _finish(
        self,
        cam: _Camera,
        camera: CameraId,
        t: float,
        state: ViewState,
        ball: BallSpot | None,
        still_for: float,
        flash_seen: bool | None,
        spots: tuple[tuple[float, float, float], ...],
        counts: bool,
    ) -> TeeView:
        view = TeeView(camera, t, state, ball, still_for, flash_seen)
        if counts:
            if state not in ("moving", "still"):
                cam.still.clear()
            cam.view = view
            if len(self._seen) < GONE_MAX_FRAMES:
                self._seen.append(Seen(camera, state, spots))
        return view

    def _region(self, cam: _Camera, shape: tuple[int, ...]) -> _Region | None:
        """The search region for an image of this shape (cached), or None if the zone is not in
        the image."""
        h, w = int(shape[0]), int(shape[1])
        if cam.region is not None and cam.region.shape == (h, w):
            return cam.region
        zone = cam.zone
        half = zone.r + 2.0 * self._config.ball_r_max_px + REGION_MARGIN_PX
        x0 = max(0, math.floor(zone.cx - half))
        y0 = max(0, math.floor(zone.cy - half))
        x1 = min(w, math.ceil(zone.cx + half) + 1)
        y1 = min(h, math.ceil(zone.cy + half) + 1)
        if x1 - x0 < 3 or y1 - y0 < 3:
            return None
        yy, xx = np.ogrid[y0:y1, x0:x1]
        inside = (xx - zone.cx) ** 2 + (yy - zone.cy) ** 2 <= zone.r * zone.r
        if not inside.any():
            return None
        mask = np.where(inside, np.uint8(255), np.uint8(0)).astype(np.uint8)
        cam.region = _Region((h, w), x0, y0, x1, y1, mask)
        return cam.region

    # --- status ----------------------------------------------------------------------------------

    def status(self, t: float) -> TeeStatus:
        """All cameras with a zone together at time ``t``. Never raises."""
        try:
            return self._status(t)
        except Exception:
            log.exception("Tee watcher: error in the status")
            return TeeStatus(t, "dark", {}, None, None, 0.0, hint_for("dark", None))

    def _status(self, t: float) -> TeeStatus:
        cams = [c for c in CAMERAS if c in self._cams]
        if not cams:
            return TeeStatus(t, "off", {}, None, None, 0.0, "")
        views = {c: v for c in cams if (v := self._cams[c].view) is not None}
        with_ball = [views[c] for c in cams if c in views and views[c].ball is not None]
        dx = dy = None
        if with_ball:
            dx = sum(v.ball.dx_mm for v in with_ball if v.ball) / len(with_ball)
            dy = sum(v.ball.dy_mm for v in with_ball if v.ball) / len(with_ball)
        in_zone = [c in views and views[c].state in ("moving", "still") for c in cams]
        still_for = min(views[c].still_for_s for c in cams) if all(in_zone) else 0.0
        hint_view = next((views[c] for c in cams if c in views), None)
        offset = None
        if hint_view is not None and hint_view.ball is not None:
            offset = (hint_view.ball.dx_mm, hint_view.ball.dy_mm)

        stale = [
            c
            for c in cams
            if c not in views or not _finite(t) or t - views[c].t > self._config.stale_s
        ]
        state: TeeState
        if stale:
            state = "stale"
        else:
            shown = {views[c].state for c in cams}
            state = next((s for s in _STATE_ORDER if s in shown), "placed")
        hint = hint_for(state, offset, stale[0] if stale else None)
        return TeeStatus(t, state, views, dx, dy, still_for, hint)

    # --- reset and gone -------------------------------------------------------------------------

    def reset(self) -> None:
        """Forget all frames (the zones and the settings stay)."""
        for cam in self._cams.values():
            cam.ref = None
            cam.ref_t = -math.inf
            cam.ref_shape = None
            cam.still.clear()
            cam.view = None
        self._seen = []

    def gone(self, before: TeeStatus | None) -> GoneResult:
        """Decide from the frames fed since ``reset`` if the ball left the tee.

        ``gone``: no camera with a zone sees a ball within ``GONE_NEAR_MM`` of the ball position
        of ``before`` in any frame with light. ``still_there``: the cameras see a ball there in
        most of the frames with light. ``unknown``: dark, too few frames, or mixed. When
        ``before`` has no ball for a camera, the zone of that camera is the tee position.
        Only the frames that count for the status are used. Never raises.
        """
        try:
            zones = {c: cam.zone for c, cam in self._cams.items()}
            if not zones:
                return GoneResult("unknown", "No camera has a tee zone", 0)
            return decide_gone(self._seen, zones, before)
        except Exception:
            log.exception("Tee watcher: error in the ball-gone check")
            return GoneResult("unknown", "Error in the ball-gone check", 0)


def _describe(image: Any) -> str:
    payload = getattr(image, "payload", image)
    if isinstance(payload, np.ndarray):
        return f"array {payload.shape} {payload.dtype}"
    if isinstance(payload, (bytes, bytearray, memoryview)):
        return f"{len(payload)} bytes"
    return type(payload).__name__
