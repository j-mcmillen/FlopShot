"""The frames as the core sees them: the rings of the camera services (design section 7).

The core keeps no frames of its own. Each camera service keeps its recent frames in a ring
(cameras/ring.py): trigger-mode frames for 5 s, stream-mode frames for 4 s (the memory
limit can make this shorter: 2.18 s for 1 MB frames at 120 fps). In trigger mode, the core
finds the frame of a camera trigger in the ring and takes it in one step
(``take_first_between``). In stream mode, it reads all the frames of the window of the shot
(``between``, ``flopshot.core.stream``). A ``Frame`` that a service gives to the core queue
(trigger mode) only tells the core to try the matching again; stream-mode frames stay in the
ring and the timer tick of the core drives their matching.

Rules:
- Trigger mode: each frame is used for one shot only: ``take_first_between`` removes it from
  the ring. Stream mode: a shot gets all the frames of its window with ``between``. They stay
  in the ring: the windows of two shots can overlap.
- A trigger-mode frame that the core does not take leaves the ring as ``FrameExpired``: an
  orphan frame. A frame that the core took never expires.
- A stream-mode frame that the core does not take is dropped. It never becomes an orphan.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Protocol

from flopshot.cameras.interface import CameraId, CameraMode, DeviceIdentity, Frame


class FrameSource(Protocol):
    """The camera services as the core sees them (thread-safe calls)."""

    def take_first_between(self, camera: CameraId, start_ns: int, end_ns: int) -> Frame | None:
        """Take the first frame with ``start_ns <= t_ns <= end_ns`` (bounds inclusive)."""
        ...

    def first_between(self, camera: CameraId, start_ns: int, end_ns: int) -> Frame | None:
        """The first frame with ``start_ns <= t_ns <= end_ns``; it stays in the ring."""
        ...

    def between(self, camera: CameraId, start_ns: int, end_ns: int) -> list[Frame]:
        """All the frames with ``start_ns <= t_ns <= end_ns``, oldest first; they stay in the
        ring (the frames of a stream window)."""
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

    def left_ns(self, camera: CameraId) -> int | None:
        """The time of the newest frame that left the ring and that nobody took (None: none)."""
        ...

    def latest(self, camera: CameraId) -> Frame | None:
        """The newest frame in the ring (the setup preview). It stays in the ring."""
        ...

    def stop(self) -> list[Frame]:
        """Stop the cameras. Returns the trigger-mode frames that nobody took."""
        ...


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

    def between(self, camera: CameraId, start_ns: int, end_ns: int) -> list[Frame]:
        service = self._services.get(camera)
        return [] if service is None else service.frames_between(start_ns, end_ns)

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

    def set_rotation(
        self, camera: CameraId, rotation: int, request: int, refusal: Callable[[], str]
    ) -> None:
        """Ask the service for another rotation (``CameraService.set_rotation``). Does not wait; a
        ``rotation`` event follows. Optional in a ``FrameSource``, as ``set_trigger_rate``."""
        service = self._services.get(camera)
        if service is None:
            raise ValueError(f"camera {camera.upper()} has no camera service")
        service.set_rotation(rotation, request, refusal)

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

    def left_ns(self, camera: CameraId) -> int | None:
        service = self._services.get(camera)
        return None if service is None else service.left_ns()

    def latest(self, camera: CameraId) -> Frame | None:
        service = self._services.get(camera)
        return None if service is None else service.latest()

    def stop(self) -> list[Frame]:
        out: list[Frame] = []
        for service in self._services.values():
            service.request_stop()  # all at the same time: a release can need 5 s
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

    def between(self, camera: CameraId, start_ns: int, end_ns: int) -> list[Frame]:
        return []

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

    def left_ns(self, camera: CameraId) -> int | None:
        return None

    def latest(self, camera: CameraId) -> Frame | None:
        return None

    def stop(self) -> list[Frame]:
        return []
