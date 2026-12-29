"""``SetCameraRotation``: the rotation of a camera changes during the session (issue #556).

The frames of one record never have two rotations. The rules:

- The core refuses the command, with a reason for the user, while a flash or a record is possible
  or while pictures of a calibration are in work (``CameraRotations.refusal``).
- The change itself is in the thread of the camera service, between two frames. The strobe can be
  armed in the short time between the command and the change (normally less than 0.1 s; longer
  while the service opens the camera). Thus the service asks ``refusal`` again directly before
  the change. An arm wins: then the rotation does not change. The arm has no new rule, and it
  does not wait.
- The service drops the frames of the old rotation from its ring in the same step. When the core
  gets the event of the change, it drops what it made from the old frames, and it examines the
  tee zones and the calibrations again.

Each command gets one ``CameraRotationChanged``. The class is in the core thread; only
``refusal`` is also called in the camera threads (it only reads).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from flopshot.cameras.interface import CameraId
from flopshot.cameras.rotation import check_rotation
from flopshot.core import outputs as out

if TYPE_CHECKING:
    from flopshot.core.core import Core

log = logging.getLogger(__name__)

#: The ``shot`` record of a trigger arrives after the trigger: also after a ``stop``. The command
#: waits for this time after the last time that the strobe was possibly armed.
AFTER_ARM_NS = 2_000_000_000

ENDS_TEXT = "The session ends."
ARMED_TEXT = "The strobe is armed. Push Stop first."
POSSIBLY_ARMED_TEXT = (
    "The strobe is possibly armed: the controller did not confirm that it is not armed."
)
ARM_ON_WAY_TEXT = "A command that arms the strobe is on its way to the controller."
RECENT_TEXT = "The strobe was armed a short time ago, and a shot can still arrive. Try again."
SHOT_TEXT = "The app still works on a shot. Try again after the shot."
DUMP_TEXT = "The app still reads the data of a missed shot. Try again after it."
BOARD_TEXT = "The camera calibration takes pictures, or its focus step is open. End it first."
BOARD_SOLVE_TEXT = "The app calculates a camera calibration. Try again after it."
SESSION_CALIBRATION_TEXT = (
    "The session calibration is active. End it and take the fixture away first."
)
SOLVE_TEXT = "The app calculates a session calibration. Try again after it."
IN_PROGRESS_TEXT = "The app already changes the rotation of this camera."
NO_SERVICE_TEXT = "This session has no such camera."
STOPPED_TEXT = "The camera service stopped."


class CameraRotations:
    """The rotation changes of the session (see the module text)."""

    def __init__(self, core: Core) -> None:
        self._core = core
        self._last_number = 0
        #: The changes that the camera services did not answer yet: (number, rotation).
        self._pending: dict[CameraId, tuple[int, int]] = {}
        self._armed_ns: int | None = None  # the strobe was possibly armed at this time

    # ================================================================== the refusals

    def _possibly_armed(self) -> str:
        arm = self._core.arm
        if arm.arm_jobs_out:
            return ARM_ON_WAY_TEXT
        if arm.unconfirmed or arm.stop_pending:
            return POSSIBLY_ARMED_TEXT
        return ARMED_TEXT if arm.armed else ""

    def refusal(self) -> str:
        """Why no camera can change its rotation now (empty: it can). Any thread."""
        core = self._core
        if core.ending:
            return ENDS_TEXT
        if reason := self._possibly_armed():
            return reason
        if core.dumps.active:
            return DUMP_TEXT
        if core.shot_in_work or core.tee.gone is not None:
            return SHOT_TEXT
        if self._armed_ns is not None and core.now_ns() - self._armed_ns < AFTER_ARM_NS:
            return RECENT_TEXT
        if core.board.in_use:
            return BOARD_TEXT
        if core.board.phase == "calculating":
            return BOARD_SOLVE_TEXT
        calibration = core.calibration
        if calibration.session_cal_active or calibration.frames_in_work:
            return SESSION_CALIBRATION_TEXT
        return SOLVE_TEXT if calibration.solving else ""

    # ================================================================== the command

    def request(self, camera: object, rotation: object) -> None:
        """``SetCameraRotation``."""
        core = self._core
        if camera not in ("a", "b"):
            self._answer(str(camera), rotation, f"Unknown camera {camera!r}.")
            return
        cam: CameraId = "a" if camera == "a" else "b"
        try:
            if isinstance(rotation, bool) or not isinstance(rotation, int):
                raise ValueError(f"rotation must be 0 or 180, not {rotation!r}")
            wanted = check_rotation(rotation)
        except ValueError as exc:
            self._answer(cam, rotation, f"{exc}.")
            return
        change = getattr(core.frames, "set_rotation", None)
        if core.frames.mode(cam) is None or not callable(change):
            self._answer(cam, wanted, NO_SERVICE_TEXT)
            return
        reason = IN_PROGRESS_TEXT if cam in self._pending else self.refusal()
        if reason:
            self._answer(cam, wanted, reason)
            return
        self._last_number += 1
        self._pending[cam] = (self._last_number, wanted)
        try:
            change(cam, wanted, self._last_number, self.refusal)
        except Exception as exc:
            del self._pending[cam]
            self._answer(cam, wanted, f"The camera service did not take the change: {exc}")

    def _answer(self, camera: str, rotation: object, reason: str) -> None:
        """The answer of the command. ``reason`` empty: the rotation changed."""
        core = self._core
        value = rotation if isinstance(rotation, int) else -1
        name = f"Camera {camera.upper()}"
        if reason:
            core.warn("cameras", f"{name}: the rotation did not change. {reason}")
        else:
            core.info("cameras", f"{name} now turns its frames by {value} degrees.")
        core.emit(out.CameraRotationChanged(core.now_ns(), camera, value, not reason, reason))

    # ================================================================== the camera service

    def on_event(self, camera: CameraId, detail: Mapping[str, Any]) -> None:
        """The ``rotation`` event of the camera service: the change is done, or not done."""
        pending = self._pending.get(camera)
        if pending is not None and pending[0] == detail.get("request"):
            del self._pending[camera]
        rotation = int(detail["rotation"])
        reason = str(detail.get("reason") or "")
        if not reason:
            self._changed(camera, rotation)
        self._answer(camera, rotation, reason)

    def on_stopped(self, camera: CameraId) -> None:
        """The camera service ended: a change without an answer does not come."""
        pending = self._pending.pop(camera, None)
        if pending is not None:
            self._answer(camera, pending[1], STOPPED_TEXT)

    def on_tick(self, now_ns: int) -> None:
        if self._possibly_armed():
            self._armed_ns = now_ns

    def _changed(self, camera: CameraId, rotation: int) -> None:
        """The camera gives frames of the new rotation. No shot record is open, thus the next
        record number is the first one with the new rotation."""
        core = self._core
        old = core.controls.on_rotation(camera, rotation)
        if old == rotation:
            return
        core.jsonl_camera_rotation(camera, old, rotation)
        # The detector before the calibrations: a result from the old frames does not count.
        core.tee.on_camera_rotation(camera, old)
        core.write_camera_settings()  # session.json, and the check of the camera calibration
        core.calibration.on_camera_rotation()
