"""The test camera layer: a camera without hardware (design section 14).

Images come from a source:
- `SyntheticImages`: a dark background with bright round blobs ("balls") at given positions;
- `ImageFiles`: image files (PNG as 8-bit grey, JPEG bytes without change).

In stream mode the layer gives frames at a set rate. In trigger mode it gives one frame for each
call of `trigger()`, a set delay after the trigger time. A trigger can carry a tag (for example
"lit", "unlit" or "shot" from the simulated controller); a source with an `image_for(index, t_ns,
tag)` method (`TeeScene`) makes the image for that tag. `trigger()` is the hook for a test or for
the simulated controller at the camera trigger time; it can be called from any thread.
`make_trigger_hook()` gives one hook for two cameras. Options simulate a camera that loses frames
(`trigger_drop`) and a delay that is not constant (`trigger_jitter_s`).

The time of a frame (`t_ns`) is the time when the frame is due: the trigger time plus the
delay, or the time of the next frame of the stream. The layer takes it before it makes the
image, so the time of the image work does not change it.

The clock: by default time.perf_counter_ns. A test can give its own clock (for example a
clock of the simulator). That clock must advance: the frames are due by that clock. read()
also ends after its time limit in real time, so a clock that does not advance makes no
frames but never blocks the camera service.

`reader` (`ReaderFrames`) gives the stream frames as the camera reader of the app gives them (issue
#603): JPEG bytes with a turn that is not done yet, and the time of the frame clock.

`unplug()`, `plug()` and `fail_opens` simulate a camera that disconnects and comes back.
"""

from __future__ import annotations

import random
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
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
from flopshot.cameras.jpeg import JpegImage, decode_grey, rotation_of
from flopshot.cameras.payload import PIXELS_UNCHANGED, Converted, jpeg_info
from flopshot.cameras.rotation import check_rotation, rotate_converted

Point = tuple[float, float]
# Waits shorter than this use time.sleep (see TestCameraLayer.read).
COARSE_WAIT_S = 0.02
#: Stream mode at fixed times: a reader that is late gets this many frames later, as with the reader
#: thread of the real layer (``STREAM_READ_AHEAD`` in opencv_layer.py). The older frames are lost.
STREAM_KEPT_FRAMES = 8
Clock = Callable[[], int]
EXPOSURE_UNIT = "log2 s: the value v is 2^v s (DirectShow, Media Foundation)"


@dataclass(frozen=True)
class ReaderFrames:
    """Stream frames as the camera reader of the app gives them (issue #603): `JpegImage` data with
    the rotation of the layer, and the time of the frame clock."""

    #: The time from the end of the frame on the line (`t_ns`) to its arrival, which is the time
    #: when the frame is due.
    lead_ns: int = 6_000_000
    quality: int = 95
    #: The same frames, but decoded and turned: the twin for a comparison.
    decoded: bool = False
    #: The frames that the camera loses (by the number of the due time): the next frame tells it.
    lose: Callable[[int], bool] | None = None
    #: The frames with only the time of arrival (`time_source` "arrival").
    no_clock: Callable[[int], bool] | None = None

    def payload(self, image: Payload, rotation: int) -> Payload:
        """The payload of a picture of the sensor (before the turn)."""
        if isinstance(image, np.ndarray):
            ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, self.quality])
            if not ok:
                raise CameraError("JPEG encoding of the test image failed")
            image = data.tobytes()
        made = JpegImage(image, rotation)
        if not self.decoded:
            return made
        grey = decode_grey(made)
        if grey is None:
            raise CameraError("the JPEG test image cannot be decoded")
        return grey


class ImageSource(Protocol):
    """Gives image number `index` (from 0) for the frame time `t_ns`: payload, encoding,
    width, height."""

    @property
    def description(self) -> str: ...

    def image(self, index: int, t_ns: int = 0) -> tuple[Payload, Encoding, int, int]: ...


class TeeScene:
    """A synthetic tee scene for the tee watcher (issues #53 and #54): one ball that a test (or
    the sim UI) can place, move and remove, seen through the 850 nm filter.

    The tag of the trigger gives the light of the frame:
    - "unlit": a watch frame without a watch flash: room light only, nearly dark.
    - "lit": a watch frame with a watch flash: the strobe lights the scene. With
      `flash_lights` False the flash does not light the scene (the health-check test).
    - "shot": a shot frame (the strobe flashes): the ball at three positions (a ball in flight,
      so the check `ball_seen` passes), or a dark scene without a ball.
    - None (stream mode, or an untagged trigger): enough room light to see the ball.
    Thread-safe: the camera threads read it, the test changes it.
    """

    def __init__(
        self,
        width: int = 1280,
        height: int = 800,
        ball: Point | None = (640.0, 520.0),
        *,
        radius: int = 14,
        noise: int = 2,
        flash_lights: bool = True,
        flight_step: float = 140.0,
    ) -> None:
        self.width, self.height = width, height
        self.radius = radius
        self.noise = noise
        self.flash_lights = flash_lights
        self.flight_step = flight_step
        self._lock = threading.Lock()
        self._ball = None if ball is None else (float(ball[0]), float(ball[1]))
        self.tags: dict[str, int] = {}  # images made, by tag (tests)

    @property
    def description(self) -> str:
        return "tee-scene"

    @property
    def ball(self) -> Point | None:
        with self._lock:
            return self._ball

    def place(self, x: float, y: float) -> None:
        with self._lock:
            self._ball = (float(x), float(y))

    def move(self, dx: float, dy: float) -> None:
        with self._lock:
            if self._ball is not None:
                self._ball = (self._ball[0] + dx, self._ball[1] + dy)

    def remove(self) -> None:
        with self._lock:
            self._ball = None

    def image(self, index: int, t_ns: int = 0) -> tuple[Payload, Encoding, int, int]:
        return self.image_for(index, t_ns, None)

    def image_for(self, index: int, t_ns: int, tag: object) -> tuple[Payload, Encoding, int, int]:
        with self._lock:
            ball = self._ball
            self.tags[str(tag)] = self.tags.get(str(tag), 0) + 1
        blobs: list[Point] = [] if ball is None else [ball]
        lit = tag in ("lit", "shot") and self.flash_lights
        if tag == "shot" and ball is not None:
            blobs = [(ball[0] + k * self.flight_step, ball[1] - k * 20.0) for k in range(3)]
        if tag in ("lit", "unlit", "shot") and not lit:
            background, level = 6, 12  # room light through the 850 nm filter
        elif tag in ("lit", "shot"):
            background, level = 34, 225  # the strobe lights the scene
        else:
            background, level = 30, 200  # stream mode: enough light to see the ball
        grey = synthetic_image(
            self.width,
            self.height,
            blobs,
            self.radius,
            background,
            level,
            self.noise,
            seed=index,
        )
        return grey, "png-gray8", self.width, self.height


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

    `blobs_at` is a function of the frame time t_ns (time.perf_counter_ns, or the clock of
    the layer) instead: for a ball that moves at a set speed, also when frames are lost.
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
        blobs_at: Callable[[int], Sequence[Point]] | None = None,
    ) -> None:
        if encoding not in ("png-gray8", "jpeg"):
            raise ValueError(f"unknown encoding {encoding!r}")
        if blobs_at is not None and blobs:
            raise ValueError("give blobs or blobs_at, not both")
        self.width, self.height = width, height
        self.blobs = blobs
        self.blobs_at = blobs_at
        self.radius, self.background, self.level, self.noise = radius, background, level, noise
        self.encoding: Encoding = encoding
        self.jpeg_quality = jpeg_quality

    @property
    def description(self) -> str:
        return "synthetic"

    def positions(self, index: int, t_ns: int = 0) -> list[Point]:
        if self.blobs_at is not None:
            blobs = self.blobs_at(t_ns)
        else:
            blobs = self.blobs(index) if callable(self.blobs) else self.blobs
        return [(float(x), float(y)) for x, y in blobs]

    def image(self, index: int, t_ns: int = 0) -> tuple[Payload, Encoding, int, int]:
        grey = synthetic_image(
            self.width,
            self.height,
            self.positions(index, t_ns),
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

    def image(self, index: int, t_ns: int = 0) -> tuple[Payload, Encoding, int, int]:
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
        trigger_drop: float = 0.0,
        trigger_jitter_s: float = 0.0,
        seed: int = 0,
        exposure: float | None = -6.0,
        exposure_auto: bool = False,
        exposure_unit: str | None = EXPOSURE_UNIT,
        stream_due: Callable[[int], int] | None = None,
        rotation: int = 0,
        reader: ReaderFrames | None = None,
        kept_frames: int = STREAM_KEPT_FRAMES,
    ) -> None:
        """trigger_drop: the probability that a trigger gives no frame (0 to 1).
        trigger_jitter_s: each trigger delay is trigger_delay_s plus a random time from 0 to
        trigger_jitter_s. seed: the seed of these random values.
        stream_due: stream mode with frames at fixed times (``flopshot.sim.stream``): a function
        that gives the time of the first frame after a time (ns, the clock of the layer).
        ``fps`` is then only the value of the settings.
        rotation: the frames are turned by this angle (0 or 180), as in the OpenCV layer.
        reader: the stream frames are those of the camera reader (`ReaderFrames`).
        kept_frames: with stream_due, a reader that is late by more than this many frames loses
        the older ones."""
        if fps <= 0 or trigger_delay_s < 0:
            raise ValueError("fps must be more than 0 and the trigger delay 0 or more")
        if not 0.0 <= trigger_drop <= 1.0 or trigger_jitter_s < 0:
            raise ValueError("trigger_drop must be 0 to 1 and trigger_jitter_s 0 or more")
        if kept_frames < 1:
            raise ValueError("kept_frames must be 1 or more")
        self.source: ImageSource = source or SyntheticImages(blobs=[(400, 400)])
        self.fps = fps
        self.trigger_delay_s = trigger_delay_s
        self.trigger_drop = trigger_drop
        self.trigger_jitter_s = trigger_jitter_s
        self._rng = random.Random(seed)
        self._identity = identity or DeviceIdentity("FlopShot test camera", "test://camera", None)
        self._clock = clock
        self._cond = threading.Condition()
        self._open = False
        self._mode: CameraMode = "stream"
        # Default -6.0 covers the firmware 0.6.1 8-flash sequence (12 462 us -> min -6).
        self._controls: dict[str, float] = {"gain": 0.0}
        if exposure is not None:
            self._controls["exposure"] = float(exposure)
        self._exposure_auto = bool(exposure_auto)
        self._exposure_unit = exposure_unit
        # Trigger mode: (time when the frame arrives, trigger number, tag).
        self._due: deque[tuple[int, int, object]] = deque()
        self._next_ns = 0  # stream mode: time of the next frame
        self._stream_due = stream_due
        self._kept_frames = kept_frames
        self._rotation = check_rotation(rotation)
        self._reader = reader
        self._due_count = 0  # stream mode: the number of the due time, also of a lost frame
        self._lost = 0  # frames lost before the next one
        self._index = 0
        self._unplugged = False
        # Simulation and inspection (tests):
        self.fail_opens = 0  # the next N calls of open() fail
        self.opens = 0
        self.closes = 0
        self.triggers = 0
        self.ignored_triggers = 0
        self.dropped_triggers = 0  # triggers that gave no frame (trigger_drop)
        self.modes: list[CameraMode] = []

    # ----- simulation hooks (any thread) ----------------------------------------------------

    def trigger(self, at_ns: int | None = None, tag: object = None) -> bool:
        """A camera trigger at `at_ns` (default: now, by the clock of the layer). The frame
        arrives after the delay. `tag` goes to a source with `image_for` (`TeeScene`).

        Returns False if the camera ignores the trigger: not open, unplugged or stream mode.
        A trigger that `trigger_drop` loses returns True (the camera took it) but gives no
        frame.
        """
        with self._cond:
            if not self._open or self._unplugged or self._mode != "trigger":
                self.ignored_triggers += 1
                return False
            self.triggers += 1
            if self.trigger_drop and self._rng.random() < self.trigger_drop:
                self.dropped_triggers += 1
                return True
            start = self._clock() if at_ns is None else at_ns
            delay_s = self.trigger_delay_s
            if self.trigger_jitter_s:
                delay_s += self._rng.uniform(0.0, self.trigger_jitter_s)
            self._due.append((start + round(delay_s * 1e9), self.triggers, tag))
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

    @property
    def clock(self) -> Clock:
        return self._clock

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
            self._next_ns = self._first_ns()
            self._due.clear()

    def set_mode(self, mode: CameraMode) -> dict[str, Any]:
        if mode not in ("stream", "trigger"):
            raise ValueError(f"unknown mode {mode!r}")
        with self._cond:
            self._require_open()
            self._mode = mode
            self.modes.append(mode)
            self._due.clear()  # a mode change loses the triggers in progress
            self._next_ns = self._first_ns()
            self._cond.notify_all()
        return {"mode": mode, "verified": True}

    def set_controls(self, controls: Mapping[str, float]) -> dict[str, Any]:
        with self._cond:
            self._require_open()
            self._controls.update({k: float(v) for k, v in controls.items()})
            if "exposure" in controls:
                self._exposure_auto = False
        return {name: {"set": float(v), "verified": True} for name, v in controls.items()}

    def set_rotation(self, rotation: int) -> None:
        self._rotation = check_rotation(rotation)

    def read(self, timeout_s: float) -> RawFrame | None:
        timeout_s = max(timeout_s, 0.0)
        deadline = self._clock() + round(timeout_s * 1e9)
        # Also a limit in real time: an injected clock that does not advance must not
        # block the caller.
        real_deadline = time.monotonic() + timeout_s
        while True:
            with self._cond:
                if self._unplugged:
                    raise CameraDisconnected("the test camera is unplugged")
                self._require_open()
                now = self._clock()
                due = self._next_due(now)
                if due is not None and due <= now:
                    tag = self._consume(now)
                    number, reader = self._due_count, self._reader
                    if self._mode != "stream":
                        reader = None
                    elif reader is not None:
                        self._due_count += 1
                        if reader.lose is not None and reader.lose(number):
                            self._lost += 1
                            continue
                    lost, self._lost = self._lost, 0
                    t_ns = due  # the frame time: when the frame is due
                    break
                real_left = real_deadline - time.monotonic()
                if now >= deadline or real_left <= 0:
                    return None
                wait_s = ((deadline if due is None else min(due, deadline)) - now) / 1e9
                wait_s = min(wait_s, real_left)
                if wait_s > COARSE_WAIT_S:
                    # A trigger, a mode change or unplug() can end this wait.
                    self._cond.wait(wait_s - COARSE_WAIT_S / 2)
                    continue
            # The last part of the wait: time.sleep has a high resolution on Windows
            # (Python 3.11 and later). A Condition wait can take up to 15.6 ms more there.
            time.sleep(wait_s)
        image_for = getattr(self.source, "image_for", None)
        if callable(image_for):
            payload, encoding, width, height = image_for(self._index, t_ns, tag)
        else:
            payload, encoding, width, height = self.source.image(self._index, t_ns)
        self._index += 1
        if reader is not None:
            return self._reader_frame(reader, number, lost, t_ns, payload, (width, height))
        if self._rotation and rotation_of(payload):  # a played picture with a turn to do
            assert isinstance(payload, bytes)
            turn = (rotation_of(payload) + self._rotation) % 360
            return RawFrame(t_ns, JpegImage(payload, turn), encoding, width, height)
        if self._rotation:
            made = Converted(payload, encoding, width, height, "test", PIXELS_UNCHANGED)
            turned = rotate_converted(made, self._rotation)
            payload, encoding = turned.payload, turned.encoding
        return RawFrame(t_ns, payload, encoding, width, height)

    def _reader_frame(
        self,
        reader: ReaderFrames,
        number: int,
        lost: int,
        due_ns: int,
        image: Payload,
        size: tuple[int, int],
    ) -> RawFrame:
        payload = reader.payload(image, self._rotation)
        clocked = reader.no_clock is None or not reader.no_clock(number)
        return RawFrame(
            due_ns - reader.lead_ns if clocked else due_ns,
            payload,
            "png-gray8" if reader.decoded else "jpeg",
            *size,
            arrival_ns=due_ns,
            time_source="frame_clock" if clocked else "arrival",
            lost_before=lost,
        )

    def settings(self) -> dict[str, Any]:
        payload, encoding, width, height = self.source.image(0)
        if self._reader is not None:
            encoding = "png-gray8" if self._reader.decoded else "jpeg"
        settings: dict[str, Any] = {
            "mode": self._mode,
            "width": width,
            "height": height,
            "format": f"test-{self.source.description}",
            "pixels": "unchanged",
            "frame_note": None,
            "encoding": encoding,
            "fps": self.fps,
            "exposure": None,
            "exposure_auto": self._exposure_auto,
            "exposure_unit": self._exposure_unit,
            "rotation": self._rotation,
            "trigger_delay_s": self.trigger_delay_s,
            "trigger_drop": self.trigger_drop,
            "trigger_jitter_s": self.trigger_jitter_s,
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

    def _first_ns(self) -> int:
        now = self._clock()
        return now if self._stream_due is None else self._stream_due(now)

    def _next_due(self, now: int) -> int | None:
        if self._mode == "trigger":
            return min(self._due)[0] if self._due else None
        return self._next_ns

    def _consume(self, now: int) -> object:
        """Take the frame that is due. Returns the tag of its trigger (None in stream mode)."""
        if self._mode == "trigger":
            first = min(self._due)
            self._due.remove(first)
            return first[2]
        period = round(1e9 / self.fps)
        if self._stream_due is not None:
            # The reader was late: frames are lost.
            late = self._next_ns < now - self._kept_frames * period
            before = self._next_ns
            self._next_ns = self._stream_due(now if late else self._next_ns)
            if late:  # the next frame tells the loss
                self._lost += max(round((self._next_ns - before) / period) - 1, 0)
            return None
        self._next_ns += period
        if self._next_ns < now - period:  # the reader was late: the camera dropped frames
            self._next_ns = now + period
        return None


def make_trigger_hook(*layers: TestCameraLayer) -> Callable[..., None]:
    """One hook that triggers all the layers at the same time (one trigger line, design 7).

    Without `at_ns` the trigger time is now by the clock of the first layer. The layers
    must use the same clock. `tag` goes to each layer (see `TestCameraLayer.trigger`).
    """
    if not layers:
        raise ValueError("no layers")
    clock = layers[0].clock

    def hook(at_ns: int | None = None, tag: object = None) -> None:
        at = clock() if at_ns is None else at_ns
        for layer in layers:
            layer.trigger(at, tag)

    return hook
