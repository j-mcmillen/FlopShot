"""The frames that the core can still match to a shot (design section 7, step 4).

Each camera service gives each frame to the core queue and keeps it in its ring. The core
keeps its own short list of the frames (in the core thread, no lock): it selects frames
from this list and then ``take``s them from the ring of the service, so the ring does not
report them as orphan frames later.

Rules:
- Each frame is used for one shot only.
- A trigger-mode frame that the core does not use becomes an orphan frame when the service
  reports it (``FrameExpired``).
- A stream-mode frame that the core does not use is dropped. It never becomes an orphan.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from flopshot.cameras.interface import CameraId, CameraMode, DeviceIdentity, Frame

USED_MEMORY = 512  # sequence numbers of used frames that the store remembers, per camera


class FrameSource(Protocol):
    """The camera services as the core sees them (thread-safe calls)."""

    def take(self, camera: CameraId, sequence: int) -> Frame | None: ...

    def settings(self, camera: CameraId) -> dict[str, Any] | None: ...

    def identity(self, camera: CameraId) -> DeviceIdentity | None: ...

    def connected(self, camera: CameraId) -> bool: ...

    def stop(self) -> list[Frame]:
        """Stop the cameras. Returns the trigger-mode frames that nobody took."""
        ...


@dataclass(slots=True)
class _Held:
    frame: Frame
    mode: CameraMode  # the camera mode when the frame arrived


class FrameStore:
    """The recent frames of camera A and camera B, oldest first."""

    def __init__(self) -> None:
        self._held: dict[CameraId, deque[_Held]] = {"a": deque(), "b": deque()}
        self._used: dict[CameraId, deque[int]] = {"a": deque(), "b": deque()}
        self._used_set: dict[CameraId, set[int]] = {"a": set(), "b": set()}

    def add(self, frame: Frame, mode: CameraMode) -> None:
        self._held[frame.camera].append(_Held(frame, mode))

    def frames(self, camera: CameraId) -> list[Frame]:
        return [h.frame for h in self._held[camera]]

    def first_between(self, camera: CameraId, start_ns: int, end_ns: int) -> Frame | None:
        """The first frame with ``start_ns <= t_ns < end_ns`` that is not used."""
        for held in self._held[camera]:
            t = held.frame.t_ns
            if t >= end_ns:
                return None
            if t >= start_ns:
                return held.frame
        return None

    def use(self, frame: Frame) -> None:
        """Mark the frame as used and forget it."""
        camera = frame.camera
        held = self._held[camera]
        for i, h in enumerate(held):
            if h.frame is frame or h.frame.sequence == frame.sequence:
                del held[i]
                break
        self._remember_used(camera, frame.sequence)

    def was_used(self, frame: Frame) -> bool:
        return frame.sequence in self._used_set[frame.camera]

    def expired(self, frame: Frame) -> bool:
        """The service reports a trigger-mode frame that left its ring without a take.

        Forgets the frame. True if it is an orphan frame (the core did not use it).
        """
        held = self._held[frame.camera]
        for i, h in enumerate(held):
            if h.frame.sequence == frame.sequence:
                del held[i]
                break
        return not self.was_used(frame)

    def prune(self, now_ns: int, keep_ns: Mapping[CameraMode, int]) -> list[Frame]:
        """Forget the frames older than the keep time of their mode. Returns them."""
        out: list[Frame] = []
        for held in self._held.values():
            while held and now_ns - held[0].frame.t_ns > keep_ns[held[0].mode]:
                out.append(held.popleft().frame)
        return out

    def clear(self) -> list[Frame]:
        out = [h.frame for held in self._held.values() for h in held]
        for held in self._held.values():
            held.clear()
        return out

    def _remember_used(self, camera: CameraId, sequence: int) -> None:
        used, used_set = self._used[camera], self._used_set[camera]
        used.append(sequence)
        used_set.add(sequence)
        while len(used) > USED_MEMORY:
            used_set.discard(used.popleft())


class ServiceFrames:
    """``FrameSource`` for the camera services of the app (cameras/service.py)."""

    def __init__(self, services: Mapping[CameraId, Any]) -> None:
        self._services = dict(services)

    def take(self, camera: CameraId, sequence: int) -> Frame | None:
        service = self._services.get(camera)
        return None if service is None else service.take(sequence)

    def settings(self, camera: CameraId) -> dict[str, Any] | None:
        service = self._services.get(camera)
        return None if service is None else (service.settings() or None)

    def identity(self, camera: CameraId) -> DeviceIdentity | None:
        service = self._services.get(camera)
        return None if service is None else service.identity()

    def connected(self, camera: CameraId) -> bool:
        service = self._services.get(camera)
        return bool(service is not None and service.connected)

    def stop(self) -> list[Frame]:
        out: list[Frame] = []
        for service in self._services.values():
            service.stop()
        for service in self._services.values():
            out.extend(service.remove_all())
        return out


class NoCameras:
    """``FrameSource`` without cameras (for tests of the link part only)."""

    def take(self, camera: CameraId, sequence: int) -> Frame | None:
        return None

    def settings(self, camera: CameraId) -> dict[str, Any] | None:
        return None

    def identity(self, camera: CameraId) -> DeviceIdentity | None:
        return None

    def connected(self, camera: CameraId) -> bool:
        return False

    def stop(self) -> list[Frame]:
        return []


def keep_times_ns(stream_s: float, trigger_s: float) -> dict[CameraMode, int]:
    return {"stream": round(stream_s * 1e9), "trigger": round(trigger_s * 1e9)}


def sequences(frames: Iterable[Frame]) -> list[tuple[str, int]]:
    return [(f.camera, f.sequence) for f in frames]
