"""A fake tee watcher detector (``TeeWatcherLike``) for the core and integration tests.

It is not the detector of ``flopshot.teewatch`` (another agent writes that). It is simple
and deterministic: the ball is the bright pixels (above 128) in the zone of the camera. A lit
watch frame shows strobe light when the mean of its zone is ``flash_min_delta`` above the
mean of the unlit frame before it. It records each call for the tests.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

import numpy as np

from flopshot.teewatch.types import (
    BallSpot,
    CameraId,
    GoneResult,
    TeeState,
    TeeStatus,
    TeeView,
    TeeWatchConfig,
)

BRIGHT = 128


@dataclass
class _Cam:
    unlit_mean: float | None = None
    anchor: tuple[float, float] | None = None
    anchor_t: float = 0.0
    last: TeeView | None = None
    frames_since_reset: list[bool | None] = field(default_factory=list)  # ball seen


class FakeTeeWatcher:
    """See the module text. Thread-safe enough for one detector thread plus test reads."""

    def __init__(self) -> None:
        self.config = TeeWatchConfig()
        self.cams: dict[CameraId, _Cam] = {"a": _Cam(), "b": _Cam()}
        self.calls: list[tuple] = []
        self.lock = threading.Lock()
        self.gone_result: GoneResult | None = None  # a test can force the result

    # --- TeeWatcherLike -------------------------------------------------------------------

    def configure(self, config: TeeWatchConfig) -> None:
        with self.lock:
            self.calls.append(("configure", config))
            self.config = config

    def feed(self, camera: CameraId, t: float, image: np.ndarray, lit: bool | None) -> TeeView:
        with self.lock:
            self.calls.append(("feed", camera, t, lit))
            cam = self.cams[camera]
            zone = self.config.zones.get(camera)
            if zone is None:
                view = TeeView(camera, t, "no_ball", None, 0.0, None)
                cam.last = view
                return view
            h, w = image.shape
            yy, xx = np.ogrid[0:h, 0:w]
            mask = (xx - zone.cx) ** 2 + (yy - zone.cy) ** 2 <= zone.r**2
            values = image[mask]
            mean = float(values.mean()) if values.size else 0.0
            flash_seen: bool | None = None
            if lit is False:
                cam.unlit_mean = mean
                view = TeeView(
                    camera,
                    t,
                    cam.last.state if cam.last else "dark",
                    None,
                    0.0,
                    None,
                )
                return view
            if lit is True and cam.unlit_mean is not None:
                flash_seen = mean - cam.unlit_mean >= self.config.flash_min_delta
            bright = (image > BRIGHT) & mask
            if not bright.any():
                state = "dark" if flash_seen is False else "no_ball"
                cam.anchor = None
                cam.frames_since_reset.append(False if state == "no_ball" else None)
                view = TeeView(camera, t, state, None, 0.0, flash_seen)
                cam.last = view
                return view
            ys, xs = np.nonzero(bright)
            x, y = float(xs.mean()), float(ys.mean())
            r = float(np.sqrt(len(xs) / np.pi))
            mm = 42.67 / (2 * r) if r > 0 else 0.0
            spot = BallSpot(x, y, r, (x - zone.cx) * mm, (y - zone.cy) * mm)
            if cam.anchor is None or np.hypot(x - cam.anchor[0], y - cam.anchor[1]) > max(
                self.config.still_px, 3.0
            ):
                cam.anchor, cam.anchor_t = (x, y), t
            still_for = t - cam.anchor_t
            state = "still" if still_for >= self.config.still_s else "moving"
            cam.frames_since_reset.append(True)
            view = TeeView(camera, t, state, spot, still_for, flash_seen)
            cam.last = view
            return view

    def light(self, camera: CameraId, t: float, image: np.ndarray, lit: bool | None) -> bool | None:
        with self.lock:
            self.calls.append(("light", camera, t, lit))
            cam, zone = self.cams[camera], self.config.zones.get(camera)
            if zone is None:
                return None
            yy, xx = np.ogrid[0 : image.shape[0], 0 : image.shape[1]]
            mean = float(image[(xx - zone.cx) ** 2 + (yy - zone.cy) ** 2 <= zone.r**2].mean())
            if lit is False:
                cam.unlit_mean = mean
            if not lit or cam.unlit_mean is None:
                return None
            return mean - cam.unlit_mean >= self.config.flash_min_delta

    def status(self, t: float) -> TeeStatus:
        with self.lock:
            zones = [c for c in ("a", "b") if c in self.config.zones]
            views = {c: self.cams[c].last for c in zones if self.cams[c].last is not None}
            if not zones:
                return TeeStatus(t, "off", {}, None, None, 0.0, "")
            state: TeeState
            if any(c not in views or t - views[c].t > self.config.stale_s for c in zones):
                state = "stale"
            elif all(views[c].state == "still" for c in zones):
                state = "placed"
            else:
                first = next(views[c].state for c in zones if views[c].state != "still")
                known = ("no_ball", "outside", "moving", "several", "dark")
                state = first if first in known else "moving"  # type: ignore[assignment]
            balls = [v.ball for v in views.values() if v.ball is not None]
            dx = sum(b.dx_mm for b in balls) / len(balls) if balls else None
            dy = sum(b.dy_mm for b in balls) / len(balls) if balls else None
            still = min((v.still_for_s for v in views.values()), default=0.0)
            return TeeStatus(t, state, dict(views), dx, dy, still, "")  # type: ignore[arg-type]

    def reset(self) -> None:
        with self.lock:
            self.calls.append(("reset",))
            for cam in self.cams.values():
                cam.anchor = None
                cam.last = None
                cam.frames_since_reset = []

    def gone(self, before: TeeStatus | None) -> GoneResult:
        with self.lock:
            self.calls.append(("gone", before))
            if self.gone_result is not None:
                return self.gone_result
            seen = [s for c in self.config.zones for s in self.cams[c].frames_since_reset]
            known = [s for s in seen if s is not None]
            if not known:
                return GoneResult("unknown", "No usable frame", len(seen))
            if not any(known):
                return GoneResult("gone", f"No ball in the zone in {len(known)} frames", len(seen))
            if all(known):
                return GoneResult("still_there", f"The ball in {len(known)} frames", len(seen))
            return GoneResult("unknown", "The ball in some frames only", len(seen))

    # --- for the tests --------------------------------------------------------------------

    def count(self, name: str) -> int:
        with self.lock:
            return sum(1 for c in self.calls if c[0] == name)

    def feeds(self, camera: CameraId | None = None) -> list[tuple]:
        with self.lock:
            return [c for c in self.calls if c[0] == "feed" and (camera is None or c[1] == camera)]
