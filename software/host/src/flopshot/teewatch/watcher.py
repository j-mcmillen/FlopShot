"""The tee watcher detector (issues #53 and #54): finds the ball in the tee zone of each camera.

How it decides, for each frame of a camera with a zone (``feed``):

1. Only a region around the zone is used: a ball is "near the zone" when its centre is
   within the zone radius plus the largest ball radius of the camera of the zone centre. The
   region is one more largest ball radius larger, so that such a ball is fully in it. Below
   the zone it goes farther: a tee stem of ``TEE_STEM_MAX_LENGTH`` ball radii under a ball
   in the zone does not reach its edge (a stem at the edge is not a tee). The
   ball radius range of a camera: ``REF_MIN_FACTOR`` to ``REF_MAX_FACTOR`` times
   ``ball_r_ref_px`` (measured in the setup preview) when the camera has one, else
   ``ball_r_min_px`` to ``ball_r_max_px``.
2. A frame of another size than ``image_sizes`` of its camera gives a ``dark`` view; the
   status hint tells why.
3. Lit frame (``lit`` True) with an unlit frame of the same camera from the last
   ``REF_MAX_AGE_S``: the strobe light level of (lit - unlit) in the zone (``_light``: a high
   percentile less the noise; it needs strobe light on at least 5 % of the zone samples, a
   lit mat or a ball that covers that much) must be ``flash_min_delta`` or more above the
   room light change
   (``_Camera.ambient``: the largest light level between two unlit frames in the last
   ``AMBIENT_WINDOW_S``). The lit frame before it must also pass the same test against both
   of its unlit neighbours (the unlit frame after a lit frame arrives only after its view was
   given). If this test fails, the strobe light is still seen when the mean of the zone mean
   of the last lit frames less their two unlit neighbours is high and steady enough, and
   the two newest of these values are not low (``LIGHT_MEAN_*``: a working strobe on an
   empty tee in room light that flickers, review finding N4; final check finding F5). The
   result is ``flash_seen``; it is None until the camera has given two unlit frames close
   together. ``flash_seen`` False gives a ``dark`` view. Else the ball finder
   searches the difference image, which shows only strobe light. Without a recent unlit
   frame, the raw lit image is searched and ``flash_seen`` is None.
4. Unlit frame (``lit`` False): it becomes the reference of the next lit frame. With
   ``config.lit`` True it is only that: the detector does not look for a ball in it (its view is
   ``dark`` or ``no_ball``; the search was a third of the time of the detector, issue #532).
   Stream frame (``lit`` None): the raw image, ``flash_seen`` None.
5. The ball images near the zone give the state: none (``no_ball``, or ``dark`` for a raw image
   with a zone mean under ``DARK_MEAN_LEVEL``), more than one (``several``), one with its centre
   outside the zone (``outside``), one in the zone (``moving``, or ``still`` after it stayed
   within ``still_px`` for ``still_s``).
6. A hand on the ball (review finding M3): the ball does not become still, and the hint is
   ``HINT_HAND``, when the bright region of the ball has more than ``HAND_EXTRA_FRACTION`` of
   the ball area outside the ball (the tee stem is not counted), or when the search region
   outside the ball changed since the last frame of the camera (more than
   ``SCENE_MAX_FRACTION`` of the ball area in pixels changed by the larger of
   ``SCENE_CHANGE_LEVEL`` and ``SCENE_NOISE_FACTOR`` times a robust sigma of the change).
   These rules only stop a ball that is not still yet (review findings N1 and X8): a still
   ball stays still while it stays within ``still_px`` (a club at address, the takeaway).
   When the finder does not find a still ball (a club head in touch with it), the ball stays
   still while the ball image of its first still frame stays bright (``KEEP_LOST_FACTOR``)
   and a part of the ring around it stays dark (``KEEP_RING_MIN_DARK``: a club head covers
   a part of the ring; a hand over the tee covers all of it, also after it took the ball
   away, final check finding F2). A ball that moves or leaves ends the still time.
7. Gaps (review finding X1): a frame more than ``stale_s`` after the last position of the
   ball starts a new still time, and it is not compared with the scene of the frame before.

Which frames make the status: with ``config.lit`` True, the lit frames and the stream frames
(``lit`` None); the unlit frames give a view only. With ``config.lit`` False, all frames.

A status is ``stale`` when a camera has no such frame for ``stale_s``. Exception (issue #532): in
stream mode a watch flash can come between two exposures, sometimes one after the other. While the
camera gives unlit frames, its last lit view stays for ``LIT_GAP_MAX_S``. This is never so for the
status ``placed``: the ball gate opens only with a lit frame of the last ``stale_s``.

Offsets in mm: from the radius of the ball image (``BALL_DIAMETER_MM``). Directions in the
hint are image directions (left, right, up, down in the image of camera A; of camera B when
camera A has no zone), not directions on the mat.

Robustness: ``feed`` never raises. An odd input (an empty image, a wrong shape or dtype, a
NaN time, a zone outside the image) is logged once and gives a ``dark`` view. ``configure``
puts each value in its range (``limits.checked_config``) and drops bad zones, with a log line.

Not thread-safe: the core calls it from one thread.
"""

from __future__ import annotations

import logging
import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from flopshot.core.ballfind import decode_image
from flopshot.teewatch.finder import (
    TEE_ABOVE_BACKGROUND,
    TEE_RING_INNER,
    TEE_RING_OUTER,
    TEE_RING_SAMPLES,
    TEE_STEM_MAX_LENGTH,
    find_spots,
    median_int,
    percentile_of_counts,
)
from flopshot.teewatch.gone import GONE_MAX_FRAMES, Seen, decide_gone
from flopshot.teewatch.hints import hint_for
from flopshot.teewatch.limits import CAMERAS, checked_config, finite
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
# 19 watch frames per second, the unlit frame is 53 ms before the lit frame.
REF_MAX_AGE_S = 0.2
# Raw image (no difference image) without a ball: the zone is "dark" when its mean grey level
# is below this. Through the 850 nm filter, a room without infrared light gives almost black.
DARK_MEAN_LEVEL = 10.0
# Extra pixels around the search region (for the smoothing filter at the edge).
REGION_MARGIN_PX = 2
# With a measured ball radius (``ball_r_ref_px``), the ball image must have this radius range,
# as a factor of the measured radius (review finding M2).
REF_MIN_FACTOR = 0.75
REF_MAX_FACTOR = 1.3
# The strobe light level of a difference image (``_light``): this high percentile of the
# zone, less the noise (the same low percentile below 0).
LIGHT_PERCENTILE = 95.0
# The light level uses at most this many pixels of the zone (a regular subsample).
LIGHT_MAX_SAMPLES = 20000
# Room light that changes (lamps on mains power, review finding m1): the light levels between
# two unlit frames of a camera in this time (s) are kept. Two unlit frames more than
# ``AMBIENT_PAIR_MAX_S`` apart are not compared.
AMBIENT_WINDOW_S = 1.0
AMBIENT_PAIR_MAX_S = 0.3
# A lit frame and the lit frame before it are compared when they are this close (s).
LIT_PAIR_MAX_S = 0.3
# Hand on the ball (review finding M3).
# - The bright area of the ball region outside the ball, as a fraction of the ball area.
HAND_EXTRA_FRACTION = 0.3
# - Scene change between two frames of the camera: a pixel changed when it changed by this
#   (grey levels) or more after the change of the whole region (the median) is removed.
SCENE_CHANGE_LEVEL = 25
SCENE_NOISE_FACTOR = 6.0
# - The region changed when more pixels than this fraction of the ball area changed, outside
#   the ball (its radius plus ``still_px`` plus ``SCENE_BALL_MARGIN``).
SCENE_MAX_FRACTION = 0.1
SCENE_BALL_MARGIN = (3.0, 0.2)
# - The level is at least ``SCENE_NOISE_FACTOR`` times a robust sigma of the change image (the
#   camera noise, review finding N3), and at least ``SCENE_CHANGE_LEVEL``.
# Two frames more than ``stale_s`` apart are not compared (review finding X1).
# A ball that is still (review findings N1 and X8): the hand rules only stop a ball that is not
# still yet. A ball that is still stays still while it stays within ``still_px``. When the
# ball finder does not find it (for example a club head at address touches it and their
# bright regions join), it stays still while the bright pixels of the ball image of the
# first still frame stay bright: at most ``KEEP_LOST_FACTOR * r * still_px`` of them may get
# dark (a ball that moves by ``still_px`` makes about ``2 * r * still_px`` dark).
KEEP_LOST_FACTOR = 1.0
# The ball image of the first still frame: the box of radius r plus this margin (px).
KEEP_MARGIN_PX = 4
# The keep rule also needs this fraction of the ring around the ball dark (final check finding
# F2: a hand over the tee kept the ball image bright after it took the ball away, and the
# gate stayed open). The ring is that of the ball finder (``TEE_RING_INNER`` and
# ``TEE_RING_OUTER``). A ring sample is dark below the "bright" level of the finder for the
# background of the first still frame (and below the half level of the ball).
KEEP_RING_MIN_DARK = 0.35
# Watch flashes and room light that flickers (review findings N4 and N5): the zone mean of a
# lit frame less the mean of its two unlit neighbours. A lamp that flickers gives values
# around 0 (the second difference also removes a slow change); a working strobe gives the
# strobe light of the zone. The last values (at least ``LIGHT_MEAN_MIN_PAIRS`` in
# ``LIGHT_MEAN_WINDOW_S``), less the largest and the smallest (a sudden change of the room
# light), give a mean. When the mean is ``flash_min_delta`` or more and ``LIGHT_MEAN_Z`` or
# more times its standard error (a strong flicker spreads the values), the strobe light is
# seen also if the percentile level is not above the room light change.
LIGHT_MEAN_WINDOW_S = 2.0
LIGHT_MEAN_MIN_PAIRS = 8
LIGHT_MEAN_Z = 3.0
# The two newest values must also be this fraction of ``flash_min_delta`` or more (final check
# finding F5: a dead strobe in room light that flickers near 104.5, 123.5 or 199.5 Hz, odd
# multiples of half the watch rate, was "seen").
LIGHT_MEAN_NEWEST_FACTOR = 0.5

# A camera that gives frames, but whose last watch flashes were between two exposures (stream mode):
# its last lit view stays in the status for this time, except for ``placed`` (issue #532).
LIT_GAP_MAX_S = 1.0

_RING_ANGLES = np.linspace(0.0, 2.0 * math.pi, TEE_RING_SAMPLES, endpoint=False)
_RING_COS = np.cos(_RING_ANGLES)
_RING_SIN = np.sin(_RING_ANGLES)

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
    # The samples of the zone for the light level (``_light_counts``): the box around them (with
    # their step), and their positions in the flat box.
    light_box: tuple[slice, slice]
    light_index: np.ndarray


@dataclass(slots=True)
class _LastLit:
    """The last lit frame of a camera, for the test against the unlit frame after it."""

    t: float
    roi: np.ndarray
    light_before: float
    light_min: float | None = None  # the smaller of the two light levels, after the next unlit
    mean: float = 0.0  # zone mean of the lit frame
    mean_before: float = 0.0  # zone mean of the unlit frame before it


@dataclass(slots=True)
class _Placed:
    """The ball image of the first still frame of a run (review findings N1 and X8)."""

    x: float
    y: float
    r: float
    diff: bool  # True: a difference image
    box: tuple[int, int, int, int]  # x0, y0, x1, y1 in region coordinates
    bright: np.ndarray  # bool, the ball pixels (smoothed image at or above ``level``)
    level: float  # half the level between the background and the ball
    dark: float  # a ring sample below this level is dark (``KEEP_RING_MIN_DARK``)


@dataclass(slots=True)
class _Camera:
    zone: TeeZone
    r_min: float
    r_max: float
    size: tuple[int, int] | None  # the image size of the zone (width, height), or None
    region: _Region | None = None
    ref: np.ndarray | None = None  # region of the last unlit frame (a copy)
    ref_t: float = -math.inf
    ref_shape: tuple[int, int] | None = None
    # (time, light level) of the room light changes between unlit frames.
    ambient: deque[tuple[float, float]] = field(default_factory=deque)
    last_lit: _LastLit | None = None
    # (time of the lit frame, zone mean less the mean of its unlit neighbours).
    light_means: deque[tuple[float, float]] = field(default_factory=deque)
    placed: _Placed | None = None
    # The search image of the last counted frame, for the scene change test.
    scene: np.ndarray | None = None
    scene_t: float = -math.inf
    scene_ball: tuple[float, float, float] | None = None
    still: StillTimer = field(default_factory=StillTimer)
    view: TeeView | None = None  # the last view that counts for the status
    hand: bool = False  # ``view`` is "moving" because of a hand (for the hint)
    hand_t: float = -math.inf  # the time of the last frame with a hand
    frame_t: float = -math.inf  # the time of the last usable frame, lit or not
    size_reason: str = ""  # why ``view`` is dark because of the image size


def _light_samples(inside: np.ndarray, step: int) -> tuple[tuple[slice, slice], np.ndarray]:
    """``light_box`` and ``light_index`` of a region: each ``step``-th pixel of each ``step``-th
    row that is ``inside`` the zone (possibly none)."""
    sub = inside[::step, ::step]
    rows, cols = np.flatnonzero(sub.any(axis=1)), np.flatnonzero(sub.any(axis=0))
    if rows.size == 0:
        return (slice(0, 0), slice(0, 0)), np.zeros(0, np.intp)
    y0, y1, x0, x1 = int(rows[0]), int(rows[-1]) + 1, int(cols[0]), int(cols[-1]) + 1
    box = (slice(y0 * step, y1 * step, step), slice(x0 * step, x1 * step, step))
    return box, np.flatnonzero(sub[y0:y1, x0:x1])


def _light_counts(a: np.ndarray, b: np.ndarray, region: _Region) -> np.ndarray:
    """How frequently each value of ``a - b`` occurs in the zone samples: 511 counts, for -255
    to 255. The same counts in the opposite sequence are those of ``b - a``."""
    box = region.light_box
    diff = np.subtract(a[box], b[box], dtype=np.int16)
    diff += 255  # np.bincount needs values of 0 or more
    return np.bincount(diff.ravel()[region.light_index], minlength=511)


def _light(a: np.ndarray, b: np.ndarray, region: _Region) -> float:
    """The strobe light level of ``a - b`` in the zone (``_light_level``)."""
    return _light_level(_light_counts(a, b, region))


def _light_level(counts: np.ndarray) -> float:
    """The strobe light level (grey levels) of a difference in the zone (``_light_counts``).

    A high percentile of the difference, less the noise: the same low percentile when it is
    below 0. Without light the difference is noise around 0 and the result is about 0. With
    light on all of the zone (a dark mat), or on a part of it (a ball), the result is about
    the light of the brightest part. Thus it does not depend on the ball coverage.
    """
    cumulative = np.cumsum(counts)
    if cumulative[-1] == 0:
        return 0.0
    high = percentile_of_counts(cumulative, LIGHT_PERCENTILE, 255)
    low = percentile_of_counts(cumulative, 100.0 - LIGHT_PERCENTILE, 255)
    return high + min(low, 0.0)


def _zone_mean(image: np.ndarray, region: _Region) -> float:
    """The mean grey level of the zone."""
    return float(cv2.mean(image, region.zone_mask)[0])


def _placed_image(
    search: np.ndarray, diff: bool, ball: BallSpot, region: _Region
) -> _Placed | None:
    """The ball image of a still ball (``_Placed``), or None when its contrast is too low."""
    h, w = search.shape
    cx, cy = ball.x - region.x0, ball.y - region.y0
    reach = ball.r + KEEP_MARGIN_PX
    x0, y0 = max(0, math.floor(cx - reach)), max(0, math.floor(cy - reach))
    x1, y1 = min(w, math.ceil(cx + reach) + 1), min(h, math.ceil(cy + reach) + 1)
    if x1 - x0 < 3 or y1 - y0 < 3:
        return None
    smooth = cv2.blur(search[y0:y1, x0:x1], (3, 3))
    yy, xx = np.ogrid[y0:y1, x0:x1]
    d2 = (xx - cx) ** 2 + (yy - cy) ** 2
    core = smooth[d2 <= (0.5 * ball.r) ** 2]
    if core.size == 0:
        return None
    background = float(np.median(search[::4, ::4]))
    level = (background + float(np.median(core))) / 2.0
    if level - background < TEE_ABOVE_BACKGROUND / 2.0:
        return None
    bright = (smooth >= level) & (d2 <= (ball.r + 2.0) ** 2)
    dark = min(level, background + TEE_ABOVE_BACKGROUND)
    return _Placed(ball.x, ball.y, ball.r, diff, (x0, y0, x1, y1), bright, level, dark)


def _ring_dark_fraction(search: np.ndarray, region: _Region, placed: _Placed) -> float:
    """The fraction of the ring samples around the ball of ``placed`` that are dark in
    ``search`` (smoothed as the ball image). Samples outside ``search`` are dark."""
    h, w = search.shape
    cx, cy, r = placed.x - region.x0, placed.y - region.y0, placed.r
    outer = r + max(TEE_RING_OUTER[0], TEE_RING_OUTER[1] * r)
    reach = outer + 2.0
    x0, y0 = max(0, math.floor(cx - reach)), max(0, math.floor(cy - reach))
    x1, y1 = min(w, math.ceil(cx + reach) + 1), min(h, math.ceil(cy + reach) + 1)
    if x1 - x0 < 3 or y1 - y0 < 3:
        return 1.0
    smooth = cv2.blur(search[y0:y1, x0:x1], (3, 3))
    dark = total = 0
    for add, scale in (TEE_RING_INNER, TEE_RING_OUTER):
        rr = r + max(add, scale * r)
        xs = np.rint(cx + rr * _RING_COS).astype(np.int64) - x0
        ys = np.rint(cy + rr * _RING_SIN).astype(np.int64) - y0
        inside = (xs >= 0) & (xs < x1 - x0) & (ys >= 0) & (ys < y1 - y0)
        lit = np.zeros(xs.shape, dtype=bool)
        lit[inside] = smooth[ys[inside], xs[inside]] >= placed.dark
        dark += int(np.count_nonzero(~lit))
        total += xs.size
    return dark / total if total else 1.0


def _ambient_level(cam: _Camera, t: float) -> float | None:
    """The largest room light change of the camera in the last ``AMBIENT_WINDOW_S``, or None
    when there is none yet."""
    while cam.ambient and cam.ambient[0][0] < t - AMBIENT_WINDOW_S:
        cam.ambient.popleft()
    if not cam.ambient:
        return None
    return max(level for _, level in cam.ambient)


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
        self._cams = {}
        for cam, zone in self._config.zones.items():
            r_min, r_max = self.radius_range(cam)
            size = self._config.image_sizes.get(cam)
            self._cams[cam] = _Camera(zone, r_min, r_max, size)
        self._seen = []

    def radius_range(self, camera: CameraId) -> tuple[float, float]:
        """The radius range (px) of a ball image of ``camera`` (module docstring, step 1)."""
        ref = self._config.ball_r_ref_px.get(camera)
        if ref is not None:
            return REF_MIN_FACTOR * ref, REF_MAX_FACTOR * ref
        return self._config.ball_r_min_px, self._config.ball_r_max_px

    def _checked(self, config: Any) -> TeeWatchConfig:
        if not isinstance(config, TeeWatchConfig):
            log.warning("Tee watcher: configuration %r is not a TeeWatchConfig: off", config)
            return TeeWatchConfig()
        checked, problems = checked_config(config)
        for problem in problems:
            log.warning("Tee watcher: %s", problem)
        return checked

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

    def light(self, camera: CameraId, t: float, image: Any, lit: bool | None) -> bool | None:
        """Only ``flash_seen`` of the view that ``feed`` gives for a watch frame (issue #675): no
        search for the ball, and no effect on the status. Call ``reset`` before the next ``feed``.
        Never raises."""
        try:
            return self._watch_light(camera, t, image, lit)
        except Exception:
            log.exception("Tee watcher: error for the light of a frame of camera %r", camera)
            return None

    def _watch_light(self, camera: CameraId, t: float, image: Any, lit: bool | None) -> bool | None:
        cam = self._cams.get(camera)
        if cam is None or lit is None or not finite(t):
            return None
        t = float(t)
        img = decode_image(getattr(image, "payload", image))
        if img is None or (cam.size is not None and (img.shape[1], img.shape[0]) != cam.size):
            return None
        region = self._region(cam, img.shape)
        if region is None:
            return None
        roi = img[region.y0 : region.y1, region.x0 : region.x1]
        if not lit:
            self._unlit(cam, t, roi, region)
            return None
        if cam.ref_shape != region.shape or not 0.0 <= t - cam.ref_t <= REF_MAX_AGE_S:
            return None
        return self._flash_seen(cam, t, roi, region)

    def _feed(self, camera: CameraId, t: float, image: Any, lit: bool | None) -> TeeView:
        cam = self._cams.get(camera)
        if cam is None:
            # A camera without a zone is ignored.
            return TeeView(camera, t, "no_ball", None, 0.0, None)
        if not finite(t):
            self._warn_once(f"t-{camera}", "frame time %r of camera %s: ignored", t, camera)
            return TeeView(camera, t, "dark", None, 0.0, None)
        t = float(t)
        counts = self._counts(lit)
        img = decode_image(getattr(image, "payload", image))
        if img is not None and cam.size is not None:
            got = (int(img.shape[1]), int(img.shape[0]))
            if got != cam.size:
                reason = (
                    f"Camera {camera.upper()} gives {got[0]} x {got[1]} images, but its tee "
                    f"zone is for {cam.size[0]} x {cam.size[1]}. Save the tee zones again"
                )
                self._warn_once(f"size-{camera}", "%s", reason)
                return self._finish(cam, camera, t, "dark", None, 0.0, None, (), counts, reason)
        region = None if img is None else self._region(cam, img.shape)
        if img is None or region is None:
            self._warn_once(
                f"image-{camera}",
                "frame of camera %s has no usable image in the zone (%s): dark",
                camera,
                _describe(image),
            )
            return self._finish(cam, camera, t, "dark", None, 0.0, None, (), counts)
        state: ViewState
        cam.frame_t = max(cam.frame_t, t)
        roi = img[region.y0 : region.y1, region.x0 : region.x1]
        if lit is False:
            self._unlit(cam, t, roi, region)
            if not counts:
                state = "dark" if _zone_mean(roi, region) < DARK_MEAN_LEVEL else "no_ball"
                return self._finish(cam, camera, t, state, None, 0.0, None, (), False)

        search = roi
        diff = False
        flash_seen: bool | None = None
        if lit is True and cam.ref is not None and cam.ref_shape == region.shape:
            age = t - cam.ref_t
            if 0.0 <= age <= REF_MAX_AGE_S:
                flash_seen = self._flash_seen(cam, t, roi, region)
                if flash_seen is False:
                    return self._finish(cam, camera, t, "dark", None, 0.0, False, (), counts)
                search = cv2.subtract(roi, cam.ref)
                diff = True

        cfg = self._config
        zone = cam.zone
        found = find_spots(search, cam.r_min, cam.r_max)
        near_limit = zone.r + cam.r_max
        near = [
            s
            for s in found.spots
            if math.dist((s.x + region.x0, s.y + region.y0), (zone.cx, zone.cy)) <= near_limit
        ]
        spots = tuple((s.x + region.x0, s.y + region.y0, s.r) for s in near)
        ball: BallSpot | None = None
        still_for = 0.0
        hand = False
        kept = None if spots else self._kept_ball(cam, t, search, diff, region)
        if kept is not None:
            # A still ball that the finder does not find now, but its image stays.
            x, y, r = kept
            mm_per_px = BALL_DIAMETER_MM / (2.0 * r)
            ball = BallSpot(x, y, r, (x - zone.cx) * mm_per_px, (y - zone.cy) * mm_per_px)
            spots = (kept,)
            still_for = cam.still.add(t, x, y, cfg.still_px, cfg.stale_s)
            state = "still" if still_for >= cfg.still_s else "moving"
        elif not spots:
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
                # The hand rules stop only a ball that is not still yet (N1, X8).
                was_still = self._was_still(cam, t)
                hand = not was_still and near[0].extra > HAND_EXTRA_FRACTION * math.pi * r * r
                if not hand and not was_still:
                    hand = self._scene_changed(cam, t, search, region, (x, y, r))
                if hand:
                    cam.still.clear()
                    still_for = 0.0
                else:
                    still_for = cam.still.add(t, x, y, cfg.still_px, cfg.stale_s)
                state = "still" if still_for >= cfg.still_s and not hand else "moving"
        cam.scene = search.copy()
        cam.scene_t = t
        cam.scene_ball = None if ball is None else (ball.x, ball.y, ball.r)
        if state != "still" or ball is None:
            cam.placed = None
        elif cam.placed is None or cam.placed.diff != diff:
            cam.placed = _placed_image(search, diff, ball, region)
        return self._finish(
            cam, camera, t, state, ball, still_for, flash_seen, spots, counts, hand=hand
        )

    def _was_still(self, cam: _Camera, t: float) -> bool:
        """True if the last view of the camera that counts is ``still`` and not too old."""
        view = cam.view
        return (
            view is not None
            and view.state == "still"
            and 0.0 <= t - view.t <= (self._config.stale_s)
        )

    def _kept_ball(
        self, cam: _Camera, t: float, search: np.ndarray, diff: bool, region: _Region
    ) -> tuple[float, float, float] | None:
        """The still ball when the finder does not find a ball now but the ball image of the
        first still frame stays (module docstring, step 6), else None."""
        placed = cam.placed
        if placed is None or placed.diff != diff or not self._was_still(cam, t):
            return None
        x0, y0, x1, y1 = placed.box
        if search.shape[0] < y1 or search.shape[1] < x1:
            return None
        now = cv2.blur(search[y0:y1, x0:x1], (3, 3))
        lost = int(np.count_nonzero(placed.bright & (now < placed.level)))
        if lost > KEEP_LOST_FACTOR * placed.r * self._config.still_px:
            return None
        if _ring_dark_fraction(search, region, placed) < KEEP_RING_MIN_DARK:
            return None  # all of the ring is bright: a hand over the tee, not a club (F2)
        return placed.x, placed.y, placed.r

    def _unlit(self, cam: _Camera, t: float, roi: np.ndarray, region: _Region) -> None:
        """An unlit frame: the room light change since the last unlit frame, the test of the
        last lit frame against this frame, and the new reference."""
        ref = cam.ref
        if (
            ref is not None
            and cam.ref_shape == region.shape
            and 0.0 < t - cam.ref_t <= AMBIENT_PAIR_MAX_S
        ):
            counts = _light_counts(roi, ref, region)
            change = max(_light_level(counts), _light_level(counts[::-1]))
            cam.ambient.append((t, max(change, 0.0)))
        last = cam.last_lit
        if last is not None and last.roi.shape == roi.shape and 0.0 < t - last.t <= REF_MAX_AGE_S:
            last.light_min = min(last.light_before, _light(last.roi, roi, region))
            after = _zone_mean(roi, region)
            cam.light_means.append((last.t, last.mean - (last.mean_before + after) / 2.0))
        cam.ref = roi.copy()
        cam.ref_t = t
        cam.ref_shape = region.shape

    def _flash_seen(self, cam: _Camera, t: float, roi: np.ndarray, region: _Region) -> bool | None:
        """``flash_seen`` of a lit frame with a recent unlit reference (module docstring)."""
        assert cam.ref is not None
        before = _light(roi, cam.ref, region)
        previous = cam.last_lit
        mean, mean_before = _zone_mean(roi, region), _zone_mean(cam.ref, region)
        cam.last_lit = _LastLit(t, roi.copy(), before, mean=mean, mean_before=mean_before)
        ambient = _ambient_level(cam, t)
        if ambient is None:
            return None  # not two unlit frames yet: the room light change is not known
        limit = self._config.flash_min_delta + ambient
        seen = before >= limit
        if (
            previous is not None
            and previous.light_min is not None
            and 0.0 < t - previous.t <= LIT_PAIR_MAX_S
        ):
            seen = seen and previous.light_min >= limit
        if not seen:
            seen = self._mean_light_seen(cam, t)
        return seen

    def _mean_light_seen(self, cam: _Camera, t: float) -> bool:
        """True if the mean of the zone means of the last lit frames less their unlit
        neighbours shows strobe light (the constants ``LIGHT_MEAN_*``; review findings N4,
        N5)."""
        means = cam.light_means
        while means and means[0][0] < t - LIGHT_MEAN_WINDOW_S:
            means.popleft()
        if len(means) < LIGHT_MEAN_MIN_PAIRS:
            return False
        # The two newest values must show strobe light too (final check finding F5): room
        # light that flickers near an odd multiple of half the watch rate gives values that
        # change slowly, and their mean can be high while the newest values are not.
        newest = (means[-1][1], means[-2][1])
        if min(newest) < LIGHT_MEAN_NEWEST_FACTOR * self._config.flash_min_delta:
            return False
        values = np.sort(np.array([value for _, value in means]))[1:-1]
        mean = float(values.mean())
        error = float(values.std(ddof=1)) / math.sqrt(values.size)
        return mean >= self._config.flash_min_delta and mean >= LIGHT_MEAN_Z * error

    def _scene_changed(
        self,
        cam: _Camera,
        t: float,
        search: np.ndarray,
        region: _Region,
        ball: tuple[float, float, float],
    ) -> bool:
        """True if the search region outside the ball changed since the last counted frame
        while the ball stayed (a ball that moves is "moving" anyway; its tee moves with it)."""
        prev = cam.scene
        if prev is None or prev.shape != search.shape:
            return False
        if not 0.0 < t - cam.scene_t <= self._config.stale_s:
            return False
        last = cam.scene_ball
        if last is not None and math.dist(ball[:2], last[:2]) > self._config.still_px:
            return False
        change = search.astype(np.int16) - prev.astype(np.int16)
        sample = change[::2, ::2]
        # The values of np.median, counted (``median_int``, issue #300: the time of a frame).
        median = median_int(sample, 255)
        change -= np.int16(median)
        # The camera noise (review finding N3): a robust sigma of the change image. The
        # deviations from a median of half a grey level are counted in half grey levels.
        doubled = np.abs(2 * sample.astype(np.int32) - round(2 * median))
        sigma = 1.4826 * (median_int(doubled) / 2.0)
        level = max(float(SCENE_CHANGE_LEVEL), SCENE_NOISE_FACTOR * sigma)
        moved = (np.abs(change) >= level).astype(np.uint8)
        x, y, r = ball
        add = max(SCENE_BALL_MARGIN[0], SCENE_BALL_MARGIN[1] * r) + self._config.still_px
        for bx, by, br in (ball, last) if last is not None else (ball,):
            centre = (round(bx - region.x0), round(by - region.y0))
            cv2.circle(moved, centre, math.ceil(br + add), 0, thickness=-1)
        return int(np.count_nonzero(moved)) > SCENE_MAX_FRACTION * math.pi * r * r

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
        size_reason: str = "",
        *,
        hand: bool = False,
    ) -> TeeView:
        view = TeeView(camera, t, state, ball, still_for, flash_seen)
        if counts:
            if state not in ("moving", "still"):
                cam.still.clear()
            cam.view = view
            if hand:
                cam.hand_t = t
            # The hint stays while the still time runs again after the hand.
            cam.hand = state == "moving" and t - cam.hand_t <= self._config.still_s
            cam.size_reason = size_reason
            if state == "dark":
                cam.scene = None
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
        half = zone.r + 2.0 * cam.r_max + REGION_MARGIN_PX
        # The tee stem under a ball at the bottom of the zone (final check finding F4).
        down = max(half, zone.r + (1.0 + TEE_STEM_MAX_LENGTH) * cam.r_max + 2 * REGION_MARGIN_PX)
        x0 = max(0, math.floor(zone.cx - half))
        y0 = max(0, math.floor(zone.cy - half))
        x1 = min(w, math.ceil(zone.cx + half) + 1)
        y1 = min(h, math.ceil(zone.cy + down) + 1)
        if x1 - x0 < 3 or y1 - y0 < 3:
            return None
        yy, xx = np.ogrid[y0:y1, x0:x1]
        inside = (xx - zone.cx) ** 2 + (yy - zone.cy) ** 2 <= zone.r * zone.r
        count = int(np.count_nonzero(inside))
        if count == 0:
            return None
        mask = np.where(inside, np.uint8(255), np.uint8(0)).astype(np.uint8)
        step = max(1, math.ceil(math.sqrt(count / LIGHT_MAX_SAMPLES)))
        cam.region = _Region((h, w), x0, y0, x1, y1, mask, *_light_samples(inside, step))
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
            if c not in views or not finite(t) or t - views[c].t > self._config.stale_s
        ]
        between = bool(stale) and all(self._flash_missed(c, t) for c in stale)
        state: TeeState = "stale"
        if not stale or between:
            shown = {views[c].state for c in cams}
            state = next((s for s in _STATE_ORDER if s in shown), "placed")
            if stale and state == "placed":
                state = "stale"
        live = [c for c in cams if c in views]
        hint = hint_for(
            state,
            offset,
            stale[0] if stale else None,
            flash_missed=bool(stale) and self._gives_frames(stale[0], t),
            hand=any(self._cams[c].hand for c in live),
            reason=next((r for c in live if (r := self._cams[c].size_reason)), ""),
        )
        return TeeStatus(t, state, views, dx, dy, still_for, hint)

    def _flash_missed(self, camera: CameraId, t: float) -> bool:
        """The camera gives frames, but the last watch flashes were in none of them, and its last
        lit view is not older than ``LIT_GAP_MAX_S``."""
        cam = self._cams[camera]
        return (
            cam.view is not None
            and t - cam.view.t <= LIT_GAP_MAX_S
            and self._gives_frames(camera, t)
        )

    def _gives_frames(self, camera: CameraId, t: float) -> bool:
        return t - self._cams[camera].frame_t <= self._config.stale_s

    # --- reset and gone -------------------------------------------------------------------------

    def reset(self) -> None:
        """Forget all frames (the zones and the settings stay)."""
        for cam in self._cams.values():
            cam.ref = None
            cam.ref_t = -math.inf
            cam.ref_shape = None
            cam.ambient.clear()
            cam.last_lit = None
            cam.light_means.clear()
            cam.placed = None
            cam.scene = None
            cam.scene_t = -math.inf
            cam.scene_ball = None
            cam.still.clear()
            cam.view = None
            cam.hand = False
            cam.hand_t = -math.inf
            cam.frame_t = -math.inf
            cam.size_reason = ""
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
