"""The camera controls of the session and the automatic exposure (design sections 5 and 12).

``CameraControls`` owns the state of the camera controls. Only this module changes it:

- ``settings``: the last known settings of each camera (session.json ``cameras.<x>.settings``);
- the cameras whose settings wait for the first frame (``pixels`` and ``format``);
- the requests that the camera service did not confirm yet, in their order;
- the cameras that got controls while they were not connected;
- the exposure tune that failed for a flash sequence (no retry loop);
- the exposure that the app cannot check (one warning only).

**The identity of a request.** Each request (``ControlRequest``) has its own ``number``, and the
manager removes a request only by this number, never by a position in the list. The camera
service does not know the number. It gives one ``controls`` event (or one ``error`` event) for
each change that it does on an open camera, with the controls in ``detail["controls"]``. The
manager finds the oldest request with these controls. An event with controls that no request has
belongs to no request: the settings are read again, and no request is removed. An event without
the controls (the camera refused the kept controls at the open) belongs to the oldest request.

**The older requests.** The camera service does the changes of one camera in the order in which
it got them, in one thread. Thus, after the event of a request, an older request of the same
camera can get no event any more. The manager ends it then, before the request of the event, with
the settings that the service read back. A request that stays would stop the automatic exposure.

**The limit.** The service can give an event for a request that is done already: the camera was
not connected at the request, but it opened before the service read the change. If a later
request has equal controls, the manager gives the event to that request, because the event has no
number. That request, and the older ones, then end too early, with the settings of that moment:
a change can get a wrong old value or no ``settings`` event, and an automatic exposure can give a
false warning. The later event belongs to no request, and the settings are read again. Thus the
last settings in session.json are correct, and the exposure is checked again.

A request ends in one of these ways:

- the camera is connected: the ``controls`` event or the ``error`` event of the service, or the
  event of a later request of the camera;
- the camera is not connected at the request: at once (the service keeps the controls and sets
  them when it opens the camera);
- the camera disconnected before the event: at the next ``connected`` event.

The manager runs in the core thread (no locks). It never waits for a camera.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from flopshot.cameras.interface import CAMERA_IDS, CameraId, CameraMode
from flopshot.core import outputs as out
from flopshot.core.exposure import (
    CameraExposureCheck,
    FlashSequence,
    FlashSequenceKey,
    assess_camera_exposure,
    exposure_us_from_log2,
    flash_sequence,
    format_us,
    is_log2_s_unit,
)
from flopshot.core.frames import FrameSource


class ControlsHost(Protocol):
    """What the manager needs from the core."""

    frames: FrameSource
    controller_settings: dict[str, Any] | None
    camera_modes: dict[CameraId, CameraMode]

    def now_ns(self) -> int: ...

    def emit(self, event: out.CoreEvent) -> None: ...

    def message(self, level: out.Level, source: str, text: str) -> None: ...

    def info(self, source: str, text: str) -> None: ...

    def warn(self, source: str, text: str) -> None: ...

    def jsonl_camera_setting(self, camera: CameraId, name: str, old: object, new: object) -> None:
        """One ``settings`` event of events.jsonl."""
        ...

    def write_camera_settings(self) -> None:
        """session.json ``cameras``: the identity and ``CameraControls.settings``."""
        ...


@dataclass(slots=True)
class ControlRequest:
    """One change of the controls that the camera service got."""

    number: int  # the identity: one number for each request of the session
    before: dict[str, Any]  # the settings before the change
    wanted: dict[str, float]
    #: The automatic exposure tune: its target and its flash sequence. None: a user change.
    auto_target: int | None = None
    auto_seq_key: FlashSequenceKey | None = None
    #: The camera disconnected before the event: the service sets the controls at the connect.
    at_connect: bool = False


class CameraControls:
    """The state of the camera controls (see the module text)."""

    def __init__(self, host: ControlsHost) -> None:
        self._host = host
        self.settings: dict[CameraId, dict[str, Any] | None] = {}
        self._after_frame: set[CameraId] = set()
        self._requests: dict[CameraId, list[ControlRequest]] = {c: [] for c in CAMERA_IDS}
        self._last_number = 0
        self._changed_offline: set[CameraId] = set()
        self._tune_blocked: dict[CameraId, tuple[FlashSequenceKey, int]] = {}
        self._unverified_warned: dict[CameraId, tuple[str, object]] = {}

    def pending(self, camera: CameraId) -> tuple[ControlRequest, ...]:
        """The requests without a result, the oldest first."""
        return tuple(self._requests[camera])

    # ================================================================== camera events

    def first_settings(self, camera: CameraId, settings: object) -> None:
        """The settings of the first connect. The core writes session.json after it."""
        self.settings[camera] = dict(settings) if isinstance(settings, dict) else None
        self._after_frame.add(camera)

    def on_connected(self, camera: CameraId, event_settings: Mapping[str, Any] | None) -> None:
        self._forget_exposure_state(camera)
        # Only the requests from before the disconnect: the service set them at the open. A
        # request that came after the connect waits for its own event.
        for request in self.pending(camera):
            if request.at_connect:
                self._done(camera, request)
        if camera in self._changed_offline:
            self._changed_offline.discard(camera)
            self._after_frame.add(camera)  # the settings of the camera again
        settings = dict(self._host.frames.settings(camera) or event_settings or {})
        self.check_exposure(camera, settings=settings)

    def on_rotation(self, camera: CameraId, rotation: int) -> int | None:
        """The camera service changed the rotation (``core/rotation.py``): the known settings.
        Returns the rotation from before (None: not known). The caller writes session.json."""
        known = self.settings.get(camera)
        if known is None:
            return None  # no connection yet: the first settings have the new rotation
        old = known.get("rotation")
        self.settings[camera] = {**known, "rotation": rotation}
        if self._host.frames.connected(camera):
            self._after_frame.add(camera)  # again with the next frame (pixels, encoding)
        return old

    def on_disconnected(self, camera: CameraId) -> None:
        self._forget_exposure_state(camera)
        for request in self._requests[camera]:
            request.at_connect = True

    def on_applied(self, camera: CameraId, detail: Mapping[str, Any]) -> None:
        """The ``controls`` event of the camera service."""
        request = self._request_of(camera, detail)
        self._end_older(camera, request)
        self._done(camera, request)
        self._check_after_apply(camera, request)

    def on_failed(self, camera: CameraId, detail: Mapping[str, Any], text: str) -> None:
        """The ``error`` event of the camera service for controls: no settings event."""
        request = self._request_of(camera, detail)
        self._end_older(camera, request)
        if request is not None:
            self._remove(camera, request)
        self._check_after_failure(camera, request, detail.get("error") or text)

    def on_tick(self) -> None:
        """session.json ``cameras.<x>.settings`` again after the first frame of the camera:
        the service knows ``pixels``, ``format`` and ``frame_note`` only then."""
        for camera in sorted(self._after_frame):
            settings = self._host.frames.settings(camera)
            if not settings or settings.get("pixels") is None:
                continue
            self._after_frame.discard(camera)
            self.settings[camera] = dict(settings)
            self._host.write_camera_settings()
            self.check_exposure(camera, settings=settings)

    # ================================================================== requests

    def request(self, camera: str, controls: object) -> None:
        """``SetCameraControls``: a change of the user."""
        host = self._host
        if camera not in ("a", "b"):
            host.message("error", "camera", f"unknown camera {camera!r}")
            return
        clean = camera_controls(controls)
        if clean is None:
            host.message("error", f"camera_{camera}", f"camera controls not valid: {controls!r}")
            return
        cam: CameraId = "a" if camera == "a" else "b"
        if self._refuse_short_exposure(cam, clean):
            return
        before = self._before(cam, dict(host.frames.settings(cam) or {}))
        try:
            host.frames.set_controls(cam, clean)
        except Exception as exc:
            host.message("error", f"camera_{camera}", f"camera controls not set: {exc}")
            return
        request = self._add(cam, before, clean)
        if not host.frames.connected(cam):
            # The service keeps the controls and sets them when the camera connects. Only this
            # request is done: an older request waits for the connect (issue #338).
            self._done(cam, request)
            host.emit(
                out.CameraStatus(
                    host.now_ns(),
                    cam,
                    False,
                    host.camera_modes.get(cam),
                    f"Camera {cam.upper()} is not connected. The app sets the controls when "
                    "it connects.",
                )
            )

    def _refuse_short_exposure(self, camera: CameraId, controls: dict[str, float]) -> bool:
        """True if the change has an exposure below the minimum of the flash sequence. Then
        nothing is set, also not the other controls of the change (for example the gain)."""
        host = self._host
        seq = flash_sequence(host.controller_settings)
        if "exposure" not in controls or seq is None:
            return False
        unit = self._effective_settings(camera).get("exposure_unit")
        check_log2 = is_log2_s_unit(unit) or (not host.frames.connected(camera) and unit is None)
        if not check_log2 or controls["exposure"] >= seq.min_log2:
            return False
        text = (
            f"Camera {camera.upper()}: exposure {controls['exposure']:g} is below the "
            f"{format_us(seq.min_exposure_us)} minimum for the controller flash settings "
            f"(requires exposure >= {seq.min_log2}, at least "
            f"{format_us(exposure_us_from_log2(seq.min_log2))}). Nothing was set."
        )
        host.message("error", f"camera_{camera}", text)
        mode = host.frames.mode(camera)
        host.emit(
            out.CameraStatus(
                host.now_ns(),
                camera,
                host.frames.connected(camera),
                mode if mode in ("stream", "trigger") else host.camera_modes.get(camera),
                text,
            )
        )
        return True

    def _before(self, camera: CameraId, settings: dict[str, Any]) -> dict[str, Any]:
        """The settings before a new request: ``settings`` with the changes that the service
        did not apply yet."""
        for earlier in self._requests[camera]:
            settings.update(earlier.wanted)
        return settings

    def _add(
        self,
        camera: CameraId,
        before: dict[str, Any],
        wanted: dict[str, float],
        tune: FlashSequence | None = None,
    ) -> ControlRequest:
        self._last_number += 1
        request = ControlRequest(self._last_number, before, wanted)
        if tune is not None:
            request.auto_target, request.auto_seq_key = tune.min_log2, tune.key
        self._requests[camera].append(request)
        return request

    def _request_of(self, camera: CameraId, detail: Mapping[str, Any]) -> ControlRequest | None:
        """The request that an event of the camera service belongs to (see the module text)."""
        requests = self._requests[camera]
        controls = detail.get("controls")
        if controls is None:
            return requests[0] if requests else None
        return next((r for r in requests if r.wanted == controls), None)

    def _end_older(self, camera: CameraId, request: ControlRequest | None) -> None:
        """End the requests before ``request`` that can get no event any more, the oldest first
        (see the module text). ``request`` None: an event of no request ends nothing."""
        if request is None:
            return
        for older in self.pending(camera):
            if older.number < request.number and not older.at_connect:
                self._done(camera, older, no_event=True)
                self._check_after_apply(camera, older)

    def _remove(self, camera: CameraId, request: ControlRequest) -> None:
        self._requests[camera] = [r for r in self._requests[camera] if r.number != request.number]

    def _done(
        self, camera: CameraId, request: ControlRequest | None, *, no_event: bool = False
    ) -> None:
        """events.jsonl ``settings`` events and session.json ``cameras.<x>.settings``.

        A connected camera: the settings that the camera service read back. A camera that is
        not connected: the last settings with the wanted controls (set at the connect).
        ``request`` None: an event without a request. Only session.json is written.
        ``no_event``: a request of a connected camera that got no event. It is not known if the
        camera took it: a control that the service did not read back gives no settings event.
        """
        host = self._host
        if request is not None:
            self._remove(camera, request)
        before = {} if request is None else request.before
        wanted = {} if request is None else request.wanted
        settings = dict(host.frames.settings(camera) or {})
        connected = host.frames.connected(camera)
        if not connected:
            settings.update(wanted)
        for name, value in wanted.items():
            if no_event and name not in settings:
                continue
            new = value if not connected else settings.get(name, value)
            if before.get(name) != new:
                host.jsonl_camera_setting(camera, name, before.get(name), new)
        auto_before, auto = before.get("exposure_auto"), settings.get("exposure_auto")
        if (
            "exposure" in wanted
            and connected
            and auto_before is not None
            and auto is not None
            and auto_before != auto
        ):
            host.jsonl_camera_setting(camera, "exposure_auto", auto_before, auto)
        self.settings[camera] = settings
        host.write_camera_settings()
        if connected:
            self._after_frame.add(camera)  # again with the next frame (pixels)
        else:
            # The service of a camera that is not connected has old settings: no rewrite
            # from them. The settings are read again after the next connect.
            self._after_frame.discard(camera)
            self._changed_offline.add(camera)

    # ================================================================== automatic exposure

    def check_exposures(self) -> None:
        """Verify exposure on connected cameras against the controller flash sequence."""
        for camera in CAMERA_IDS:
            if self._host.frames.connected(camera):
                self.check_exposure(camera)

    def check_exposure(
        self, camera: CameraId, *, settings: Mapping[str, Any] | None = None
    ) -> None:
        """Raise camera exposure if shorter than required or if auto exposure is active."""
        host = self._host
        cam_settings = dict(settings) if settings is not None else self._effective_settings(camera)
        check = assess_camera_exposure(host.controller_settings, cam_settings)
        seq = check.sequence
        if seq is None or check.state == "unknown_flash":
            return
        if check.state == "ok":
            self._forget_exposure_state(camera)
            return
        if check.state in ("unsupported_unit", "unreadable"):
            self._warn_unverified(camera, check, seq)
            return
        # state == "needs_tune"
        for pending in self._requests[camera]:
            if "exposure" in pending.wanted and (
                pending.auto_target == seq.min_log2 or pending.wanted["exposure"] >= seq.min_log2
            ):
                return
        if self._tune_blocked.get(camera) == (seq.key, seq.min_log2):
            return
        controls = {"exposure": float(seq.min_log2)}
        before = self._before(camera, dict(host.frames.settings(camera) or cam_settings))
        min_us_text = format_us(seq.min_exposure_us)
        target_us_text = format_us(exposure_us_from_log2(seq.min_log2))
        try:
            host.frames.set_controls(camera, controls)
        except Exception as exc:
            self._tune_blocked[camera] = (seq.key, seq.min_log2)
            host.warn(
                f"camera_{camera}",
                f"Camera {camera.upper()}: could not raise exposure to {seq.min_log2} "
                f"({target_us_text}) for the controller flash sequence ({min_us_text}): {exc}",
            )
            return
        request = self._add(camera, before, controls, tune=seq)
        host.info(
            f"camera_{camera}",
            f"Camera {camera.upper()}: set exposure to {seq.min_log2} ({target_us_text}) "
            f"because {_tune_reason(check, min_us_text)}; controller flash sequence requires at "
            f"least {min_us_text} (exposure >= {seq.min_log2}).",
        )
        if not host.frames.connected(camera):
            self._done(camera, request)

    def _warn_unverified(
        self, camera: CameraId, check: CameraExposureCheck, seq: FlashSequence
    ) -> None:
        """The app cannot check the exposure: one warning for each reason."""
        key = _unverified_key(check)
        if self._unverified_warned.get(camera) == key:
            return
        self._unverified_warned[camera] = key
        min_us_text = format_us(seq.min_exposure_us)
        if check.state == "unsupported_unit":
            unit_text = repr(check.exposure_unit) if check.exposure_unit is not None else "missing"
            text = (
                f"Camera {camera.upper()}: cannot check or adjust exposure because its "
                f"exposure unit ({unit_text}) is not supported (requires log2 s). Minimum "
                f"for the controller flash sequence: {min_us_text} "
                f"(exposure >= {seq.min_log2})."
            )
        else:
            text = (
                f"Camera {camera.upper()}: could not read current exposure; cannot verify "
                f"the {min_us_text} minimum (exposure >= {seq.min_log2}) for the "
                "controller flash sequence."
            )
        self._host.warn(f"camera_{camera}", text)

    def _check_after_apply(self, camera: CameraId, applied: ControlRequest | None) -> None:
        """Verify exposure readback after controls apply; warn once without retrying on failure."""
        host = self._host
        if not host.frames.connected(camera) or self._exposure_requested(camera):
            return
        seq = flash_sequence(host.controller_settings)
        if seq is None:
            return
        check = assess_camera_exposure(host.controller_settings, self._effective_settings(camera))
        if check.state == "ok":
            self._forget_exposure_state(camera)
            return
        if _is_tune_for(applied, seq):
            self._tune_blocked[camera] = (seq.key, seq.min_log2)
            if check.state in ("unreadable", "unsupported_unit"):
                self._unverified_warned[camera] = _unverified_key(check)
            host.warn(
                f"camera_{camera}",
                f"Camera {camera.upper()}: automatic exposure adjustment to {seq.min_log2} "
                f"({format_us(exposure_us_from_log2(seq.min_log2))}) was not confirmed "
                f"({_readback_reason(check, seq.min_log2)}); controller flash sequence requires "
                f"{format_us(seq.min_exposure_us)}.",
            )
            return
        self.check_exposure(camera)

    def _check_after_failure(
        self, camera: CameraId, failed: ControlRequest | None, error: object
    ) -> None:
        host = self._host
        if not host.frames.connected(camera) or self._exposure_requested(camera):
            return
        seq = flash_sequence(host.controller_settings)
        if seq is not None and _is_tune_for(failed, seq):
            self._tune_blocked[camera] = (seq.key, seq.min_log2)
            host.warn(
                f"camera_{camera}",
                f"Camera {camera.upper()}: automatic exposure adjustment to {seq.min_log2} "
                f"({format_us(exposure_us_from_log2(seq.min_log2))}) failed ({error}); "
                f"controller flash sequence requires {format_us(seq.min_exposure_us)}.",
            )
            return
        self.check_exposure(camera)

    def _exposure_requested(self, camera: CameraId) -> bool:
        """A request with an exposure has no result yet: its event does the check."""
        return any("exposure" in r.wanted for r in self._requests[camera])

    def _forget_exposure_state(self, camera: CameraId) -> None:
        self._tune_blocked.pop(camera, None)
        self._unverified_warned.pop(camera, None)

    def _effective_settings(self, camera: CameraId) -> dict[str, Any]:
        """The settings of the camera service, or the last known settings without them."""
        return dict(self._host.frames.settings(camera) or self.settings.get(camera) or {})


# ====================================================================== helpers


def camera_controls(controls: object) -> dict[str, float] | None:
    """The camera controls as names and finite numbers, or None if they are not valid."""
    if not isinstance(controls, dict) or not controls:
        return None
    clean: dict[str, float] = {}
    for name, value in controls.items():
        if not isinstance(name, str) or not name:
            return None
        if isinstance(value, bool) or not isinstance(value, int | float):
            return None
        if not math.isfinite(value):
            return None
        clean[name] = float(value)
    return clean


def _is_tune_for(request: ControlRequest | None, seq: FlashSequence) -> bool:
    """The request is the automatic exposure tune for this flash sequence."""
    return (
        request is not None and request.auto_target is not None and request.auto_seq_key == seq.key
    )


def _unverified_key(check: CameraExposureCheck) -> tuple[str, object]:
    return check.state, check.exposure_unit if check.state == "unsupported_unit" else None


def _tune_reason(check: CameraExposureCheck, min_us_text: str) -> str:
    parts: list[str] = []
    if check.exposure_auto is True:
        parts.append("auto exposure was on")
    if (
        check.exposure is not None
        and check.sequence is not None
        and check.exposure < check.sequence.min_log2
    ):
        parts.append(
            f"exposure {check.exposure:g} ({format_us(exposure_us_from_log2(check.exposure))}) "
            f"was below {min_us_text}"
        )
    return " and ".join(parts) if parts else f"exposure was below {min_us_text}"


def _readback_reason(check: CameraExposureCheck, target_log2: int) -> str:
    if check.state == "unsupported_unit":
        return f"unsupported exposure unit {check.exposure_unit!r}"
    if check.state == "unreadable" or check.exposure is None:
        return "exposure readback is not available"
    if check.exposure_auto is True:
        return f"exposure_auto stayed True (exposure {check.exposure:g})"
    return f"readback is {check.exposure:g} (requires >= {target_log2})"
