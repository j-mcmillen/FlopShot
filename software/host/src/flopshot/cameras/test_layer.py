"""The test camera layer: a camera without hardware (design section 14).

Images come from a source:
- `SyntheticImages`: a dark background with bright round blobs ("balls") at given positions;
- `ImageFiles`: image files (PNG as 8-bit grey, JPEG bytes without change).

In stream mode the layer gives frames at a set rate. In trigger mode it gives one frame for
each call of `trigger()`, a set delay after the trigger time. `trigger()` is the hook for
a test or for the simulated controller at the camera trigger time; it can be called from
any thread. `make_trigger_hook()` gives one hook for two cameras.

`unplug()`, `plug()` and `fail_opens` simulate a camera that disconnects and comes back.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np

from flopshot.cameras.interface import (
    CameraDisconnected,
    CameraError,
    CameraMode,
    DeviceIdentity,
    Encoding,
    Payload,
    RawFrame,
)
from flopshot.cameras.payload import jpeg_info

Point = tuple[float, float]
# Waits shorter than this use time.sleep (see TestCameraLayer.read).
COARSE_WAIT_S = 0.02
Clock = Callable[[], int]


class ImageSource(Protocol):
    """Gives image number `index` (from 0): payload, encoding, width, height."""

    @property
    def description(self) -> str: ...

    def image(self, index: int) -> tuple[Payload, Encoding, int, int]: ...


def synthetic_image(
    width: int,
    height: int,
    blobs: Sequence[Point],
    radius: int = 12,
    background: int = 12,
    level: int = 240,
    noise: int = 0,
    seed: int = 0,
) -> np.ndarray:
    """A dark 8-bit grey image with a bright filled circle at each (x, y) position."""
    image = np.full((height, width), background, dtype=np.uint8)
    if noise > 0:
        rng = np.random.default_rng(seed)
        values = image.astype(np.int16) + rng.integers(-noise, noise + 1, image.shape)
        image = np.clip(values, 0, 255).astype(np.uint8)
    for x, y in blobs:
        cv2.circle(
            image, (round(x), round(y)), radius, int(level), thickness=-1, lineType=cv2.LINE_AA
        )
    return image


class SyntheticImages:
    """Synthetic images. `blobs` is a list of positions, or a function of the image number.

    With encoding "jpeg" the layer gives JPEG bytes, as a camera that sends MJPEG only.
    """

    def __init__(
        self,
        width: int = 1280,
        height: int = 800,
        blobs: Sequence[Point] | Callable[[int], Sequence[Point]] = (),
        radius: int = 12,
        background: int = 12,
        level: int = 240,
        noise: int = 0,
        encoding: Encoding = "png-gray8",
        jpeg_quality: int = 95,
    ) -> None:
        if encoding not in ("png-gray8", "jpeg"):
            raise ValueError(f"unknown encoding {encoding!r}")
        self.width, self.height = width, height
        self.blobs = blobs
        self.radius, self.background, self.level, self.noise = radius, background, level, noise
        self.encoding: Encoding = encoding
        self.jpeg_quality = jpeg_quality

    @property
    def description(self) -> str:
        return "synthetic"

    def positions(self, index: int) -> list[Point]:
        blobs = self.blobs(index) if callable(self.blobs) else self.blobs
        return [(float(x), float(y)) for x, y in blobs]

    def image(self, index: int) -> tuple[Payload, Encoding, int, int]:
        grey = synthetic_image(
            self.width,
            self.height,
            self.positions(index),
            self.radius,
            self.background,
            self.level,
            self.noise,
            seed=index,
        )
        if self.encoding == "png-gray8":
            return grey, "png-gray8", self.width, self.height
        ok, data = cv2.imencode(".jpg", grey, [cv2.IMWRITE_JPEG_QUALITY, self.jpeg_quality])
        if not ok:
            raise CameraError("JPEG encoding of the synthetic image failed")
        return data.tobytes(), "jpeg", self.width, self.height


def load_image_file(path: Path) -> tuple[Payload, Encoding, int, int]:
    """A PNG (or other image) file as 8-bit grey, or the bytes of a JPEG file without change."""
    data = path.read_bytes()
    info = jpeg_info(data)
    if info is not None:
        return data, "jpeg", info.width, info.height
    # imdecode from bytes: cv2.imread cannot open some non-ASCII paths on Windows.
    grey = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    if grey is None:
        raise CameraError(f"cannot read the image file {path}")
    height, width = grey.shape
    return grey, "png-gray8", width, height


class ImageFiles:
    """Images from files, in the given order. After the last file it starts again."""

    def __init__(self, paths: Sequence[Path | str]) -> None:
        if not paths:
            raise ValueError("no image files")
        self.paths = [Path(p) for p in paths]
        self._images = [load_image_file(p) for p in self.paths]

    @property
    def description(self) -> str:
        return "files"

    def image(self, index: int) -> tuple[Payload, Encoding, int, int]:
        return self._images[index % len(self._images)]


class TestCameraLayer:
    """A CameraLayer without hardware. See the module text."""

    __test__ = False  # not a pytest test class

    def __init__(
        self,
        source: ImageSource | None = None,
        *,
        fps: float = 30.0,
        trigger_delay_s: float = 0.03,
        identity: DeviceIdentity | None = None,
        clock: Clock = time.perf_counter_ns,
    ) -> None:
        if fps <= 0 or trigger_delay_s < 0:
            raise ValueError("fps must be more than 0 and the trigger delay 0 or more")
        self.source: ImageSource = source or SyntheticImages(blobs=[(400, 400)])
        self.fps = fps
        self.trigger_delay_s = trigger_delay_s
        self._identity = identity or DeviceIdentity("FlopShot test camera", "test://camera", None)
        self._clock = clock
        self._cond = threading.Condition()
        self._open = False
        self._mode: CameraMode = "stream"
        self._controls: dict[str, float] = {"exposure": -8.0, "gain": 0.0}
        self._due: deque[int] = deque()  # trigger mode: times when the frames arrive
        self._next_ns = 0  # stream mode: time of the next frame
        self._index = 0
        self._unplugged = False
        # Simulation and inspection (tests):
        self.fail_opens = 0  # the next N calls of open() fail
        self.opens = 0
        self.closes = 0
        self.triggers = 0
        self.ignored_triggers = 0
        self.modes: list[CameraMode] = []

    # ----- simulation hooks (any thread) ----------------------------------------------------

    def trigger(self, at_ns: int | None = None) -> bool:
        """A camera trigger at `at_ns` (default: now). The frame arrives after the delay.

        Returns False if the camera ignores the trigger: not open, unplugged or stream mode.
        """
        with self._cond:
            if not self._open or self._unplugged or self._mode != "trigger":
                self.ignored_triggers += 1
                return False
            start = self._clock() if at_ns is None else at_ns
            self._due.append(start + round(self.trigger_delay_s * 1e9))
            self.triggers += 1
            self._cond.notify_all()
            return True

    def unplug(self) -> None:
        """The camera disappears: read() raises CameraDisconnected, open() fails."""
        with self._cond:
            self._unplugged = True
            self._due.clear()
            self._cond.notify_all()

    def plug(self) -> None:
        with self._cond:
            self._unplugged = False

    @property
    def mode(self) -> CameraMode:
        return self._mode

    # ----- CameraLayer ----------------------------------------------------------------------

    @property
    def is_open(self) -> bool:
        return self._open

    def open(self) -> None:
        with self._cond:
            if self._unplugged:
                raise CameraError("the test camera is unplugged")
            if self.fail_opens > 0:
                self.fail_opens -= 1
                raise CameraError("the test camera did not open (simulated)")
            self._open = True
            self.opens += 1
            self._next_ns = self._clock()
            self._due.clear()

    def set_mode(self, mode: CameraMode) -> dict[str, Any]:
        if mode not in ("stream", "trigger"):
            raise ValueError(f"unknown mode {mode!r}")
        with self._cond:
            self._require_open()
            self._mode = mode
            self.modes.append(mode)
            self._due.clear()  # a mode change loses the triggers in progress
            self._next_ns = self._clock()
            self._cond.notify_all()
        return {"mode": mode, "verified": True}

    def set_controls(self, controls: Mapping[str, float]) -> dict[str, Any]:
        with self._cond:
            self._require_open()
            self._controls.update({k: float(v) for k, v in controls.items()})
        return {name: {"set": float(v), "verified": True} for name, v in controls.items()}

    def read(self, timeout_s: float) -> RawFrame | None:
        deadline = self._clock() + round(max(timeout_s, 0.0) * 1e9)
        while True:
            with self._cond:
                if self._unplugged:
                    raise CameraDisconnected("the test camera is unplugged")
                self._require_open()
                now = self._clock()
                due = self._next_due(now)
                if due is not None and due <= now:
                    self._consume(now)
                    break
                if now >= deadline:
                    return None
                wait_s = ((deadline if due is None else min(due, deadline)) - now) / 1e9
                if wait_s > COARSE_WAIT_S:
                    # A trigger, a mode change or unplug() can end this wait.
                    self._cond.wait(wait_s - COARSE_WAIT_S / 2)
                    continue
            # The last part of the wait: time.sleep has a high resolution on Windows
            # (Python 3.11 and later). A Condition wait can take up to 15.6 ms more there.
            time.sleep(wait_s)
        payload, encoding, width, height = self.source.image(self._index)
        self._index += 1
        return RawFrame(self._clock(), payload, encoding, width, height)

    def settings(self) -> dict[str, Any]:
        payload, encoding, width, height = self.source.image(0)
        settings: dict[str, Any] = {
            "mode": self._mode,
            "width": width,
            "height": height,
            "format": f"test-{self.source.description}",
            "encoding": encoding,
            "fps": self.fps,
            "trigger_delay_s": self.trigger_delay_s,
        }
        settings.update(self._controls)
        return settings

    def identity(self) -> DeviceIdentity | None:
        return self._identity

    def is_alive(self) -> bool | None:
        return self._open and not self._unplugged

    def close(self) -> None:
        with self._cond:
            if self._open:
                self.closes += 1
            self._open = False
            self._due.clear()
            self._cond.notify_all()

    # ----- inside -----------------------------------------------------------------------------

    def _require_open(self) -> None:
        if not self._open:
            raise CameraError("the test camera is not open")

    def _next_due(self, now: int) -> int | None:
        if self._mode == "trigger":
            return min(self._due) if self._due else None
        return self._next_ns

    def _consume(self, now: int) -> None:
        if self._mode == "trigger":
            self._due.remove(min(self._due))
            return
        period = round(1e9 / self.fps)
        self._next_ns += period
        if self._next_ns < now - period:  # the reader was late: the camera dropped frames
            self._next_ns = now + period


def make_trigger_hook(*layers: TestCameraLayer) -> Callable[[int | None], None]:
    """One hook that triggers all the layers at the same time (one trigger line, design 7)."""

    def hook(at_ns: int | None = None) -> None:
        at = time.perf_counter_ns() if at_ns is None else at_ns
        for layer in layers:
            layer.trigger(at)

    return hook
