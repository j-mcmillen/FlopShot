"""The frames as the core sees them: the rings of the camera services (design section 7).

The core keeps no frames of its own. Each camera service keeps its recent frames in a ring
(cameras/ring.py): trigger-mode frames for 5 s, stream-mode frames for 4 s (the memory
limit can make this shorter: 2.18 s for 1 MB frames at 120 fps). The core finds the frame
of a camera trigger in the ring and takes it in one step (``take_first_between``), in both
modes. A ``Frame`` that a service gives to the core queue (trigger mode) only tells the core
to try the matching again; stream-mode frames stay in the ring and the timer tick of the core
drives their matching.

Rules:
- Each frame is used for one shot only: ``take_first_between`` removes it from the ring.
- A trigger-mode frame that the core does not take leaves the ring as ``FrameExpired``: an
  orphan frame. A frame that the core took never expires.
- A stream-mode frame that the core does not take is dropped. It never becomes an orphan.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from flopshot.cameras.interface import CameraId, CameraMode, DeviceIdentity, Frame

#: The start of "all time" for a ring query: older than any frame.
EARLIEST_NS = -(2**62)


class FrameSource(Protocol):
    """The camera services as the core sees them (thread-safe calls)."""

    def take_first_between(self, camera: CameraId, start_ns: int, end_ns: int) -> Frame | None:
        """Take the first frame with ``start_ns <= t_ns <= end_ns`` (bounds inclusive)."""
        ...

    def first_between(self, camera: CameraId, start_ns: int, end_ns: int) -> Frame | None:
        """The first frame with ``start_ns <= t_ns <= end_ns``; it stays in the ring."""
        ...

    def mode(self, camera: CameraId) -> CameraMode | None:
        """The mode that the camera service files its frames with (None: no service)."""
        ...

    def settings(self, camera: CameraId) -> dict[str, Any] | None: ...

    def identity(self, camera: CameraId) -> DeviceIdentity | None: ...

    def connected(self, camera: CameraId) -> bool: ...

    def set_mode(self, camera: CameraId, mode: CameraMode) -> None:
        """Ask the service for a mode (the setup preview). Does not wait."""
        ...

    def set_controls(self, camera: CameraId, controls: Mapping[str, float]) -> None:
        """Ask the service for new controls. Does not wait; a ``controls`` event follows."""
        ...

    def reconnect(self, camera: CameraId) -> None:
        """Ask the service to open the camera now (design 12). Does not wait."""
        ...

    def latest(self, camera: CameraId) -> Frame | None:
        """The newest frame in the ring (the setup preview). It stays in the ring."""
        ...

    def stop(self) -> list[Frame]:
        """Stop the cameras. Returns the trigger-mode frames that nobody took."""
        ...


def holds_older_frame(frames: FrameSource, camera: CameraId, start_ns: int) -> bool:
    """True if the ring still holds a frame older than ``start_ns``.

    The coverage guard of the stream mode: the ring drops its oldest frames first. If it
    still holds a frame from before the window, it holds all frames of the window, and the
    first frame in the window is the true first frame.
    """
    return frames.first_between(camera, EARLIEST_NS, start_ns - 1) is not None


class ServiceFrames:
    """``FrameSource`` for the camera services of the app (cameras/service.py)."""

    def __init__(self, services: Mapping[CameraId, Any]) -> None:
        self._services = dict(services)

    def take_first_between(self, camera: CameraId, start_ns: int, end_ns: int) -> Frame | None:
        service = self._services.get(camera)
        return None if service is None else service.take_first_between(start_ns, end_ns)

    def first_between(self, camera: CameraId, start_ns: int, end_ns: int) -> Frame | None:
        service = self._services.get(camera)
        return None if service is None else service.first_between(start_ns, end_ns)

    def mode(self, camera: CameraId) -> CameraMode | None:
        service = self._services.get(camera)
        return None if service is None else service.mode

    def settings(self, camera: CameraId) -> dict[str, Any] | None:
        service = self._services.get(camera)
        return None if service is None else (service.settings() or None)

    def identity(self, camera: CameraId) -> DeviceIdentity | None:
        service = self._services.get(camera)
        return None if service is None else service.identity()

    def connected(self, camera: CameraId) -> bool:
        service = self._services.get(camera)
        return bool(service is not None and service.connected)

    def set_mode(self, camera: CameraId, mode: CameraMode) -> None:
        service = self._services.get(camera)
        if service is not None:
            service.set_mode(mode)

    def set_controls(self, camera: CameraId, controls: Mapping[str, float]) -> None:
        service = self._services.get(camera)
        if service is None:
            raise ValueError(f"camera {camera.upper()} has no camera service")
        service.set_controls(controls)

    def set_trigger_rate(self, camera: CameraId, hz: float) -> None:
        """The watch frames (tee watcher): the trigger rate that is not a shot. Optional in a
        ``FrameSource``: the core calls it only if the source has it."""
        service = self._services.get(camera)
        if service is not None:
            service.set_trigger_rate(hz)

    def reconnect(self, camera: CameraId) -> None:
        service = self._services.get(camera)
        if service is None:
            raise ValueError(f"camera {camera.upper()} has no camera service")
        service.reconnect_now()

    def latest(self, camera: CameraId) -> Frame | None:
        service = self._services.get(camera)
        return None if service is None else service.latest()

    def stop(self) -> list[Frame]:
        out: list[Frame] = []
        for service in self._services.values():
            service.stop()
        for service in self._services.values():
            out.extend(service.remove_all())
        return out


class NoCameras:
    """``FrameSource`` without cameras (for tests of the link part only)."""

    def take_first_between(self, camera: CameraId, start_ns: int, end_ns: int) -> Frame | None:
        return None

    def first_between(self, camera: CameraId, start_ns: int, end_ns: int) -> Frame | None:
        return None

    def mode(self, camera: CameraId) -> CameraMode | None:
        return None

    def settings(self, camera: CameraId) -> dict[str, Any] | None:
        return None

    def identity(self, camera: CameraId) -> DeviceIdentity | None:
        return None

    def connected(self, camera: CameraId) -> bool:
        return False

    def set_mode(self, camera: CameraId, mode: CameraMode) -> None:
        return None

    def set_controls(self, camera: CameraId, controls: Mapping[str, float]) -> None:
        raise ValueError("no cameras in this session")

    def reconnect(self, camera: CameraId) -> None:
        raise ValueError("no cameras in this session")

    def latest(self, camera: CameraId) -> Frame | None:
        return None

    def stop(self) -> list[Frame]:
        return []
