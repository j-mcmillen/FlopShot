"""The camera layer of the stream mode: the JPEG frames of the camera through Media Foundation
(design section 5, issue #603).

A ``CaptureSource`` (capture_source.py) reads the camera: the compiled library, or a simulated one
in the tests. The layer decodes nothing: a frame is a ``JpegImage``, the bytes of the camera and
the turn that ``jpeg.decode_grey`` does.

**Time.** ``FrameClock`` (frameclock.py) gives the time of each frame. ``time_source`` is
"frame_clock" when the clock is sure. Else it is "arrival": then ``t_ns`` is the best estimate
(after the start up to 16 ms late; after a loss perhaps one frame period wrong). It is never later
than the arrival: the layer makes sure of this. After a loss, the frames come up to 100 ms later,
until the clock knows how many are lost.

**A sample time that is wrong.** Another camera or driver can give sample times on another clock.
``StampCheck`` compares them with the arrivals. While they are not good, no time is sure. If they
stay wrong (2 s), the layer uses the arrival until the next open: the frames are then as those of
DirectShow (``arrival_ns`` None), ``frame_clock`` of the settings is "arrival", and the camera
service sends one error event. A loss that Windows marks then counts as one frame, because nothing
tells how many frames are gone.

**Open.** The open succeeds also when another program has the camera. Thus the camera is open only
after its first frame. Then the layer examines Focus and the exposure: a start of the stream can
change them.

**Controls.** ``DirectShowControls`` reads and sets them, also while the camera streams (30 December
2026: no frame was lost), because it knows all the controls that the settings window and the records
show. The source knows four of them: the layer uses it only without DirectShow access. One camera of
the owner takes the value of the exposure only at the second set after Auto. Thus each set is read
back and repeated.

**Only stream mode.** The trigger mode stays on DirectShow (opencv_layer.py), and
``set_mode("trigger")`` is refused. The frames of a camera without the stream flag of Focus stop,
and its release then needs 4.3 s. Thus the layer sets the flag before the start and before the
release.

**Silence.** The source reports no error when a camera stops: ``read`` gives None, and the camera
service opens the camera again after ``stream_silence_s``.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

from flopshot.cameras.assignment import identity_of
from flopshot.cameras.capture_source import (
    CONTROL_NAMES,
    CaptureSource,
    CaptureSourceError,
    CaptureSourceLost,
    Sample,
    SourceFactory,
)
from flopshot.cameras.devices import CameraDevice
from flopshot.cameras.frameclock import CHECK_EARLY_NS, FrameClock, StampCheck, TimedFrame
from flopshot.cameras.interface import (
    CameraDisconnected,
    CameraError,
    CameraMode,
    DeviceIdentity,
    RawFrame,
)
from flopshot.cameras.jpeg import JpegImage
from flopshot.cameras.models import (
    FocusMeaning,
    flag_name,
    focus_meaning_for,
    meaning_from_stream_focus,
    unknown_model_text,
    usb_id_text,
)
from flopshot.cameras.opencv_layer import (
    CONTROL_OF_DEVICE,
    EXPOSURE_UNIT,
    SETTABLE_CONTROLS,
    USB_BANDWIDTH_TEXT,
    Clock,
    ControlsFactory,
    Locator,
    default_controls_for,
    layer_closed,
    layer_opened,
    other_layers_open,
    usable_range,
)
from flopshot.cameras.payload import PIXELS_UNCHANGED, jpeg_info
from flopshot.cameras.probe.controls import DeviceControls
from flopshot.cameras.rotation import check_rotation
from flopshot.cameras.windows.dshow import FLAG_AUTO, FLAG_MANUAL, ControlState

log = logging.getLogger(__name__)

FORMAT = "MJPG"
#: The first frame comes after 0.2 to 0.3 s.
FIRST_FRAME_S = 1.5
#: MF_E_HW_MFT_FAILED_START_STREAMING: the first read, when another program has the camera.
IN_USE_CODE = 0xC00D3704
IN_USE_TEXT = "another program uses the camera: close the other camera programs"
TRIGGER_TEXT = (
    "the Media Foundation reader has no trigger mode: the camera stays in stream mode. For the "
    "trigger mode, start a session with the camera mode trigger (DirectShow)"
)
#: A frame goes out with a time that is at most this much before its arrival. A frame that is older
#: has a wrong sample time.
OLDEST_NS = 500_000_000
#: An arrival can be late by this much. The time between two arrivals plus this limits the number of
#: the lost frames between them: a jump of the sample time is no loss.
ARRIVAL_LATE_NS = 150_000_000
#: A control is set again until it has the value.
SET_TRIES = 3
BOTH_FLAGS = FLAG_AUTO | FLAG_MANUAL
#: An exposure longer than this part of the frame period can change the period.
LONG_EXPOSURE = 0.8

#: ``TimedFrame.number`` of a frame that did not go through the frame clock.
BY_ARRIVAL = -1

_SOI, _EOI = b"\xff\xd8", b"\xff\xd9"


@dataclass(frozen=True)
class MfConfig:
    """The camera must have an MJPG type with exactly this size and rate: the 0C45:636D cameras
    have 1280x800 only at 120 frames each second. ``stream_focus`` and ``rotation``: as in
    ``OpenCvConfig``."""

    width: int = 1280
    height: int = 800
    fps: float = 120.0
    stream_focus: str | None = None
    rotation: int = 0
    first_frame_s: float = FIRST_FRAME_S

    def __post_init__(self) -> None:
        if self.stream_focus is not None:
            meaning_from_stream_focus(self.stream_focus)  # raises for a bad value
        object.__setattr__(self, "rotation", check_rotation(self.rotation))
        if self.width <= 0 or self.height <= 0 or not self.fps > 0 or not self.first_frame_s > 0:
            raise ValueError("the size, the rate and first_frame_s must be more than 0")

    @property
    def label(self) -> str:
        return f"{FORMAT} {self.width}x{self.height} @{self.fps:g}"


class _SourceControls:
    """The four controls of the source as ``DeviceControls``, without DirectShow access."""

    def __init__(self, source: CaptureSource) -> None:
        self._source = source

    def read_all(self) -> dict[str, ControlState]:
        states: dict[str, ControlState] = {}
        for name in CONTROL_NAMES:
            try:
                c = self._source.get_control(name)
            except CaptureSourceError as exc:  # the camera does not have this control
                states[name] = ControlState(name, "source", error=str(exc))
                continue
            states[name] = ControlState(
                name, "source", c.value, c.flags, minimum=c.minimum, maximum=c.maximum
            )
        return states

    def get(self, name: str) -> tuple[int, int]:
        control = self._source.get_control(name)
        return control.value, control.flags

    def set(self, name: str, value: int, flags: int) -> None:
        self._source.set_control(name, value, flags)


class MfCameraLayer:
    """A CameraLayer for one UVC camera in stream mode. ``locate``: as ``OpenCvCameraLayer``."""

    #: The camera service refuses another mode without a call of ``set_mode``.
    supported_modes: tuple[CameraMode, ...] = ("stream",)

    def __init__(
        self,
        locate: Locator,
        config: MfConfig | None = None,
        *,
        source_factory: SourceFactory,
        controls_for: ControlsFactory = default_controls_for,
        clock: Clock = time.perf_counter_ns,
    ) -> None:
        self.config = config or MfConfig()
        self._locate = locate
        self._source_factory = source_factory
        self._controls_for = controls_for
        self._clock = clock
        self._source: CaptureSource | None = None
        self._controls: DeviceControls | None = None
        self._controls_source: str | None = None
        self._frames = FrameClock(1e9 / self.config.fps)
        self._stamps = StampCheck()
        self._by_arrival = False  # the sample times are wrong: the arrival is the time
        self._last_arrival_ns: int | None = None  # of the last frame that went out
        self._ready: deque[TimedFrame] = deque()
        self._identity: DeviceIdentity | None = None
        self._device_source: str | None = None
        self._meaning: FocusMeaning | None = None
        self._usb_id: str | None = None
        self._size = (self.config.width, self.config.height)
        self._values: dict[str, Any] = {}
        self._values_source: str | None = None
        self._ranges: dict[str, tuple[int, int]] = {}
        self._has_frame = False
        self._dropped = 0  # of the queue of the source, at the last look
        self._drop_near = False
        self._carry = 0  # lost and damaged frames before the next frame that goes out
        self.lost = 0  # since the open, also the damaged frames
        self.late = 0  # the part of ``lost`` that the queue of the source dropped (a late reader)
        self.damaged = 0
        self.notes: list[str] = []

    # ----- open and close -------------------------------------------------------------------

    @property
    def is_open(self) -> bool:
        return self._source is not None

    def open(self) -> None:
        if self._source is not None:
            return
        device = self._locate()
        source_of_device = getattr(self._locate, "source", None)
        if device is None:
            raise CameraError("the camera is not connected (no device agrees with the setting)")
        try:
            meaning = focus_meaning_for(device.vid_pid, self.config.stream_focus)
        except ValueError as exc:  # a setting that differs from the table of the model
            raise CameraError(str(exc)) from exc
        if meaning is None:  # do not guess: a wrong flag stops the frames (models.py)
            raise CameraError(unknown_model_text(device.vid_pid, device.name))
        if not device.msmf_link:
            raise CameraError(f"Media Foundation does not show the camera {device.name!r}")
        self._meaning, self._usb_id = meaning, usb_id_text(device.vid_pid)
        controls = self._device_controls(device)
        others = other_layers_open(self)
        before = self._before_the_start(controls, meaning)
        config = self.config
        try:
            source = self._source_factory(device.msmf_link, config.width, config.height, config.fps)
        except CaptureSourceError as exc:
            raise CameraError(self._open_text(exc, others)) from exc
        try:
            first = self._first_sample(source, others)
            self._size = self._examine_size(first)
            self._controls = controls if controls is not None else _SourceControls(source)
            self._controls_source = "device" if controls is not None else "source"
            self._after_the_start(before, meaning)
            self._frames = FrameClock(1e9 / config.fps)
            self._stamps, self._by_arrival = StampCheck(), False
            self._last_arrival_ns = None
            self._ready.clear()
            self._carry = self.lost = self.late = self.damaged = 0
            self._drop_near = False
            self._source = source
            self._read_values()
            fresh = self._fresh_sample(source, first, others)
            self._dropped = source.stats().dropped
            self._add(fresh, self._dropped)
        except Exception:
            self._source = self._controls = None
            source.close()
            raise
        self._has_frame = True
        self._identity = identity_of(device)
        self._device_source = source_of_device if isinstance(source_of_device, str) else None
        layer_opened(self)
        note = f"; {meaning.note}" if meaning.note else ""
        self._note(f"camera model {self._usb_id}: {meaning.text()}{note}")

    def _device_controls(self, device: CameraDevice) -> DeviceControls | None:
        try:
            return self._controls_for(device)
        except Exception as exc:
            self._note(f"no device controls: {type(exc).__name__}: {exc}")
            return None

    def _before_the_start(
        self, controls: DeviceControls | None, meaning: FocusMeaning
    ) -> tuple[int, int] | None:
        """The stream flag of Focus: without it the camera gives no frames. Returns the
        exposure (value, flags), if known."""
        if controls is None:
            return None
        try:
            value, flags = controls.get("focus")
            if not meaning.is_stream(flags):
                controls.set("focus", value, meaning.stream_flag)
        except Exception as exc:
            self._note(f"Focus not set before the start: {type(exc).__name__}: {exc}")
        try:
            return controls.get("exposure")
        except Exception as exc:
            self._note(f"exposure not read before the start: {type(exc).__name__}: {exc}")
            return None

    def _after_the_start(self, exposure: tuple[int, int] | None, meaning: FocusMeaning) -> None:
        """A start of the stream can change the controls: put Focus and the exposure back. An
        exposure on Auto is never right for the flashes: Manual, with the value that it has."""
        focus = self._get("focus")
        if focus is not None and not meaning.is_stream(focus[1]):
            self._set("focus", focus[0], meaning.stream_flag)
            self._note("the stream start changed Focus: the stream flag is set again")
        now = self._get("exposure")
        if now is None:
            return
        wanted = exposure[0] if exposure is not None else now[0]
        if now[0] != wanted or now[1] & FLAG_AUTO:
            result = self._set("exposure", wanted, FLAG_MANUAL)
            self._note(
                f"the exposure was {now[0]} ({flag_name(now[1])}) after the stream start: "
                f"{wanted} (Manual) set, verified {result['verified']}"
            )

    def _open_text(self, exc: CaptureSourceError, others: bool) -> str:
        if exc.code == IN_USE_CODE:
            return f"the camera gives no frame: {IN_USE_TEXT}"
        text = f"the camera did not start {self.config.label}: {exc}"
        return f"{text}. {USB_BANDWIDTH_TEXT}" if others else text

    def _first_sample(self, source: CaptureSource, others: bool) -> Sample:
        limit_s = self.config.first_frame_s
        end = self._clock() + round(limit_s * 1e9)
        while (left := (end - self._clock()) / 1e9) > 0:
            try:
                sample = source.read(left)
            except CaptureSourceError as exc:
                raise CameraError(self._open_text(exc, others)) from exc
            if sample is not None and _is_complete(sample.data):
                return sample
        text = f"the camera opened, but it gave no frame in {limit_s:g} s ({self.config.label})"
        raise CameraError(f"{text}. {USB_BANDWIDTH_TEXT}" if others else text)

    def _fresh_sample(self, source: CaptureSource, first: Sample, others: bool) -> Sample:
        """The sample where the count of the frames starts. The samples that came during the open
        do not go out: a camera can miss frames directly after its first one (measured with the
        0C45:636D at 5 of 6 opens), and the queue can be full before the controls are set. Nobody
        uses the camera at that time, thus this is not a loss."""
        limit = self._clock()
        sample = first
        while sample.arrival_ns <= limit:
            sample = self._first_sample(source, others)
        return sample

    def _examine_size(self, sample: Sample) -> tuple[int, int]:
        info = jpeg_info(sample.data)
        if info is None:
            raise CameraError("the first frame of the camera is not a JPEG picture")
        if (info.width, info.height) != (self.config.width, self.config.height):
            raise CameraError(
                f"the camera sends {info.width}x{info.height}, not {self.config.label}"
            )
        return info.width, info.height

    def close(self) -> None:
        source = self._source
        if source is None:
            return
        layer_closed(self)
        try:
            self.restore_stream_flag()
        finally:
            self._source = self._controls = None
            self._ready.clear()
            source.close()

    def restore_stream_flag(self) -> bool:
        """Set the stream flag of the model if Focus does not have it: other programs then get
        frames, and the release is fast. Also for the atexit hook of opencv_layer.py. True if it
        set the flag."""
        controls, meaning = self._controls, self._meaning
        if controls is None or meaning is None:
            return False
        try:
            value, flags = controls.get("focus")
            if meaning.is_stream(flags):
                return False
            controls.set("focus", value, meaning.stream_flag)
        except Exception as exc:  # a camera that is gone
            self._note(f"Focus not examined at the close: {type(exc).__name__}: {exc}")
            return False
        return True

    # ----- mode and controls ----------------------------------------------------------------

    def set_mode(self, mode: CameraMode) -> dict[str, Any]:
        if mode not in ("stream", "trigger"):
            raise ValueError(f"unknown mode {mode!r}")
        self._require_open()
        if mode == "trigger":
            raise CameraError(TRIGGER_TEXT)
        meaning = self._meaning
        assert meaning is not None  # open() sets it
        actions: list[dict[str, Any]] = []
        focus = self._get("focus")
        verified: bool | None = None if focus is None else meaning.is_stream(focus[1])
        if focus is not None and verified is False:
            result = self._set("focus", focus[0], meaning.stream_flag)
            actions.append(result)
            verified = bool(result["verified"])
            self._read_values()
        return {"mode": mode, "actions": actions, "verified": verified, "layer_mode": "stream"}

    def set_rotation(self, rotation: int) -> None:
        """From the next ``read`` on, also for a frame that waits for the frame clock."""
        self.config = replace(self.config, rotation=rotation)

    def set_controls(self, controls: Mapping[str, float]) -> dict[str, Any]:
        unknown = sorted(set(controls) - set(SETTABLE_CONTROLS))
        if unknown:
            raise ValueError(f"unknown camera controls: {', '.join(unknown)}")
        self._require_open()
        results: dict[str, Any] = {}
        for name, value in controls.items():
            before = self._get("exposure") if name == "exposure" else None
            results[name] = {
                "set": value,
                **self._set(SETTABLE_CONTROLS[name], round(value), FLAG_MANUAL),
            }
            if name == "exposure" and self._can_change_period(before, round(value)):
                self._ready.extend(self._frames.flush())
                self._frames.restart()
        self._read_values()
        return results

    def _can_change_period(self, before: tuple[int, int] | None, value: int) -> bool:
        """A camera with a long exposure gives fewer frames. The frame clock then starts again."""
        if before is None or before[1] & FLAG_AUTO:
            return True
        limit_s = LONG_EXPOSURE / self.config.fps
        return before[0] != value and max(2.0 ** before[0], 2.0**value) > limit_s

    def _set(self, name: str, value: int, flags: int) -> dict[str, Any]:
        """Set a control, read it back, and set it again if it did not take the value."""
        out: dict[str, Any] = {"verified": False}
        controls = self._controls
        assert controls is not None
        for tries in range(1, SET_TRIES + 1):
            out["sets"] = tries
            try:
                controls.set(name, value, flags)
                state = controls.get(name)
            except Exception as exc:
                out["error"] = f"{type(exc).__name__}: {exc}"
                break
            out["device"] = {"value": state[0], "auto": bool(state[1] & FLAG_AUTO)}
            # Focus: only the flag counts, the camera can keep another value.
            if state[1] & BOTH_FLAGS == flags and (state[0] == value or name == "focus"):
                out["verified"] = True
                break
        return out

    # ----- frames ---------------------------------------------------------------------------

    def read(self, timeout_s: float) -> RawFrame | None:
        source = self._require_open()
        end = self._clock() + round(timeout_s * 1e9)
        while True:
            frame = self._next_ready()
            if frame is not None:
                return frame
            now = self._clock()
            until = self._frames.hold_until_ns
            wait_ns = end - now if until is None else min(end, until) - now
            try:
                sample = source.read(max(wait_ns, 0) / 1e9)
            except CaptureSourceLost as exc:
                self._ready.extend(self._frames.flush())
                frame = self._next_ready()  # the error comes again at the next read
                if frame is not None:
                    return frame
                if exc.code == IN_USE_CODE:
                    raise CameraDisconnected(IN_USE_TEXT) from exc
                raise CameraDisconnected(str(exc)) from exc
            except CaptureSourceError as exc:
                raise CameraDisconnected(str(exc)) from exc
            if sample is not None:
                self._add(sample, source.stats().dropped)
            else:
                self._ready.extend(self._frames.expire(self._clock()))
            if not self._ready and self._clock() >= end:
                return None

    def read_all(self, timeout_s: float) -> list[RawFrame]:
        """All the frames that are there, the oldest first. Waits for the first one as ``read``,
        and gives the same frames: ``read`` is the reference. The camera service uses this method:
        a thread that was late needs the interpreter only one time for all the frames that wait,
        and not some times for each of them (issue #675)."""
        source = self._require_open()
        end = self._clock() + round(timeout_s * 1e9)
        out = self._take_ready()
        while not out:
            now = self._clock()
            until = self._frames.hold_until_ns
            wait_ns = end - now if until is None else min(end, until) - now
            try:
                samples, dropped = source.read_all(max(wait_ns, 0) / 1e9)
            except CaptureSourceLost as exc:
                self._ready.extend(self._frames.flush())
                out = self._take_ready()  # the error comes again at the next read
                if out:
                    return out
                if exc.code == IN_USE_CODE:
                    raise CameraDisconnected(IN_USE_TEXT) from exc
                raise CameraDisconnected(str(exc)) from exc
            except CaptureSourceError as exc:
                raise CameraDisconnected(str(exc)) from exc
            for sample in samples:
                # One after the other: a frame gets the state of the checks at its own time.
                self._add(sample, dropped)
                out += self._take_ready()
            if not samples:
                self._ready.extend(self._frames.expire(self._clock()))
                out += self._take_ready()
            if self._clock() >= end:
                break
        return out

    def _take_ready(self) -> list[RawFrame]:
        out = []
        while (frame := self._next_ready()) is not None:
            out.append(frame)
        return out

    def _add(self, sample: Sample, dropped: int) -> None:
        """Give the sample to the frame clock. A damaged frame has a time, but it does not go
        out: it counts as lost. ``dropped``: of the queue of the source, at this time."""
        # The queue of the source marks the first sample after a drop. The number of the dropped
        # samples can increase before or after the read of that sample.
        new_drops, self._dropped = dropped - self._dropped, dropped
        self.late += new_drops
        drop_before, self._drop_near = self._drop_near, new_drops != 0
        if not _is_complete(sample.data):
            self.damaged += 1
        self._stamps.add(sample.stamp_ns, sample.arrival_ns)
        if not self._by_arrival and self._stamps.wrong:
            self._by_arrival = True
            self._ready.extend(self._frames.flush())
            self._note("the sample times are not on the clock of the arrivals: the arrival counts")
        if self._by_arrival:
            lost = new_drops or int(sample.discontinuity and not drop_before)
            self._ready.append(TimedFrame(sample, BY_ARRIVAL, sample.arrival_ns, lost, False))
            return
        self._ready.extend(
            self._frames.add(
                sample.stamp_ns,
                sample.arrival_ns,
                sample.discontinuity,
                sample,
                gap_possible=new_drops != 0 or drop_before,
            )
        )

    def _next_ready(self) -> RawFrame | None:
        while self._ready:
            timed = self._ready.popleft()
            sample: Sample = timed.item
            complete = _is_complete(sample.data)
            missing = self._possible_loss(timed.lost_before, sample) + (not complete)
            self.lost += missing
            self._carry += missing
            if not complete:
                continue
            lost, self._carry = self._carry, 0
            arrival_ns, line_ns = sample.arrival_ns, timed.line_ns
            sure = (
                timed.sure
                and self._stamps.good
                and arrival_ns - OLDEST_NS <= line_ns <= arrival_ns + CHECK_EARLY_NS
            )
            return RawFrame(
                min(max(line_ns, arrival_ns - OLDEST_NS), arrival_ns),
                JpegImage(sample.data, self.config.rotation),
                "jpeg",
                *self._size,
                arrival_ns=None if timed.number == BY_ARRIVAL else arrival_ns,
                time_source="frame_clock" if sure else "arrival",
                lost_before=lost,
            )
        return None

    def _possible_loss(self, lost: int, sample: Sample) -> int:
        """``lost`` of the frame clock, if the time between the arrivals permits it."""
        before, self._last_arrival_ns = self._last_arrival_ns, sample.arrival_ns
        if before is None or not lost:
            return lost
        longest_ns = sample.arrival_ns - before + ARRIVAL_LATE_NS
        if lost * 1e9 / self.config.fps <= longest_ns:
            return lost
        return int(sample.discontinuity)

    # ----- settings and identity ------------------------------------------------------------

    def frame_state(self) -> dict[str, Any]:
        """The part of ``settings`` that changes while the camera streams. Reads no control."""
        period = self._frames.period_ns
        known = self._frames.locks > 0 and not self._by_arrival
        return {
            # Measured. None in the first second, and with wrong sample times.
            "fps": round(1e9 / period, 3) if known and period is not None else None,
            "frame_clock": "arrival" if self._by_arrival else self._frames.state,
            "frames_lost": self.lost,
            "frames_damaged": self.damaged,
        }

    def settings(self) -> dict[str, Any]:
        width, height = self._size
        meaning = self._meaning
        settings: dict[str, Any] = {
            "mode": "stream",
            "width": width,
            "height": height,
            "format": FORMAT,
            "encoding": "jpeg" if self._has_frame else None,
            "pixels": PIXELS_UNCHANGED if self._has_frame else None,
            "frame_note": None,
            "exposure": None,
            "gain": None,
            "exposure_unit": EXPOSURE_UNIT,
            "backend": "MF",
            "requested": self.config.label,
            "requested_format": FORMAT,
            "requested_fps": self.config.fps,
            **self.frame_state(),
            "output": "raw",
            "output_set": True,
            "output_ok": True if self._has_frame else None,
            "trigger_verified": None,
            "controls_source": self._values_source,
            "device_source": self._device_source,
            "rotation": self.config.rotation,
            "usb_id": self._usb_id,
            "stream_focus": None if meaning is None else meaning.stream_focus,
            "focus_meaning_source": None if meaning is None else meaning.source,
        }
        settings.update(self._values)
        # For the settings window only: the camera service does not give it to the records.
        settings["ranges"] = {name: list(limits) for name, limits in self._ranges.items()}
        return settings

    def identity(self) -> DeviceIdentity | None:
        return self._identity

    def is_alive(self) -> bool | None:
        """Ask for the Focus control. False: the device is not there. None: not known."""
        if self._source is None:
            return False
        assert self._controls is not None
        try:
            self._controls.get("focus")
        except KeyError as exc:  # a LookupError too, but not "device not found"
            self._note(f"liveness check: no Focus control: {exc}")
            return None
        except LookupError:
            return False
        except Exception as exc:
            self._note(f"liveness check: {type(exc).__name__}: {exc}")
            return None
        return True

    # ----- inside ---------------------------------------------------------------------------

    def _require_open(self) -> CaptureSource:
        if self._source is None:
            raise CameraError("the camera is not open")
        return self._source

    def _get(self, name: str) -> tuple[int, int] | None:
        assert self._controls is not None
        try:
            return self._controls.get(name)
        except Exception as exc:
            self._note(f"device get {name}: {type(exc).__name__}: {exc}")
            return None

    def _read_values(self) -> None:
        """Read the controls for ``settings``."""
        values: dict[str, Any] = {}
        ranges: dict[str, tuple[int, int]] = {}
        assert self._controls is not None
        try:
            states: dict[str, ControlState] = self._controls.read_all()
        except Exception as exc:
            self._note(f"device controls not read: {type(exc).__name__}: {exc}")
            self._values, self._values_source, self._ranges = {}, None, {}
            return
        for name, state in states.items():
            values[name] = state.value
            limits = usable_range(state)
            if limits is not None:
                ranges[CONTROL_OF_DEVICE.get(name, name)] = limits
            if name == "exposure":
                values["exposure_auto"] = state.auto
            elif name == "focus" and state.flags is not None:
                values["focus_flag"] = flag_name(state.flags)
                meaning = self._meaning
                values["focus_stream"] = None if meaning is None else meaning.is_stream(state.flags)
        self._values, self._ranges = values, ranges
        self._values_source = self._controls_source

    def _note(self, text: str) -> None:
        log.debug("%s", text)
        self.notes = [*self.notes[-19:], text]


def _is_complete(data: bytes) -> bool:
    return data.startswith(_SOI) and data.endswith(_EOI)
