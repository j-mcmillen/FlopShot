"""Trigger mode check without trigger wiring, and the change of the Focus flag.

The cameras select the trigger mode with the flag of the UVC control "Focus". Which flag
gives which mode is a property of the camera model (cameras/models.py, `FocusMeaning`):
- 32E4:9281 (Innomaker U20CAM-9281M, datasheet revision 1.0, section 3.1): stream mode =
  Focus Auto (the default), trigger mode = Focus Manual ("clear the Auto box").
- 0C45:636D (the cameras of the owner, measured 11 December 2026): the opposite. Stream
  mode = Focus Manual, and Focus Auto gives no frames (trigger mode, not proven with a
  trigger signal).

Without a trigger signal the camera sends no frames in trigger mode. The check switches to
trigger mode, checks if the frames stop, and switches back. The switch back is in a
`finally` block: the probe never leaves a camera in trigger mode, also after an error.
The check measures only "the frames stop" (`frames_stopped`): it does not prove the trigger
mode without a trigger signal.

CAP_DSHOW does not wait for ever when no frame comes: after its read time limit (1 s,
measured) read() gives True and an empty frame. `watch` does not count such a frame as a
frame (reader.py `is_empty_read`: all pixels 0 and a long read). A fast frame with all
pixels 0 is a real dark frame and counts.

Measured on the two 0C45:636D cameras (11 December 2026, DSHOW): with Focus Auto the frames
stop in YUY2 1280x800 10 fps (11 of 11 tries) and MJPG 1280x800 30 fps (4 of 4). In MJPG
1280x800 at 120 fps the frames often go on, while Focus reads back Auto:
set(CAP_PROP_AUTOFOCUS, 1) through OpenCV stopped them in 1 of 13 tries, the device call
IAMCameraControl Set(Focus, Auto) alone in 6 of 7 tries. At 60 fps: 2 of 4 tries through
OpenCV. The exposure value, automatic exposure and the order of the earlier calls made no
difference; both camera units show it. Thus the check tries the device call first.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from flopshot.cameras.models import FocusMeaning, flag_name
from flopshot.cameras.opencv_capture import PROP_AUTOFOCUS, PROP_FOCUS, VideoCaptureLike
from flopshot.cameras.probe.controls import DeviceControls, opencv_meaningful
from flopshot.cameras.probe.measure import OpenCamera
from flopshot.cameras.probe.reader import EMPTY_READ_MIN_S, TimedReader, is_empty_read
from flopshot.cameras.windows.dshow import FLAG_AUTO

BEFORE_S = 1.0
WATCH_S = 3.0
QUIET_S = 1.5
RESUME_S = 5.0

Clock = Callable[[], int]

FRAMES_STOPPED_NOTE = "trigger mode not proven without a trigger signal"


def watch(reader: TimedReader, seconds: float, clock: Clock = time.perf_counter_ns) -> dict:
    """Count the frames that arrive in `seconds`. 'stopped': none in the last QUIET_S.

    An empty read (reader.py `is_empty_read`) is not a frame: it is counted in
    "empty_frames". "slow_frames": frames that are not empty but whose read took at least
    EMPTY_READ_MIN_S (old image data at the read time limit, see reader.py); they count as
    frames.
    """
    start = clock()
    arrivals: list[float] = []
    failures = 0
    empty = 0
    slow = 0
    while True:
        remaining = seconds - (clock() - start) / 1e9
        if remaining <= 0:
            break
        event = reader.read(min(0.5, remaining))
        if event is None:
            continue
        if is_empty_read(event):
            empty += 1
        elif event.ok:
            arrivals.append((event.t_ns - start) / 1e6)
            if event.read_ns is not None and event.read_ns >= EMPTY_READ_MIN_S * 1e9:
                slow += 1
        else:
            failures += 1
    quiet_from = (seconds - min(QUIET_S, seconds / 2)) * 1000
    return {
        "seconds": seconds,
        "frames": len(arrivals),
        "empty_frames": empty,
        "slow_frames": slow,
        "read_failures": failures,
        "last_frame_ms": round(arrivals[-1], 1) if arrivals else None,
        "stopped": not any(t >= quiet_from for t in arrivals),
    }


def _focus_state(
    cap: VideoCaptureLike,
    controls: DeviceControls | None,
    backend: str,
    meaning: FocusMeaning | None = None,
) -> dict[str, Any]:
    """Focus through OpenCV and through the device. CAP_MSMF gives the default only."""
    state: dict[str, Any] = {}
    try:
        state["opencv_autofocus"] = float(cap.get(PROP_AUTOFOCUS))
        state["opencv_focus"] = float(cap.get(PROP_FOCUS))
    except Exception as exc:
        state["opencv_error"] = str(exc)
    state["opencv_meaningful"] = opencv_meaningful(backend)
    if controls is not None:
        try:
            value, flags = controls.get("focus")
            device: dict[str, Any] = {
                "value": value,
                "flags": flags,
                "flag": flag_name(flags),
                "auto": bool(flags & FLAG_AUTO),
            }
            if meaning is not None:
                device["stream"] = meaning.is_stream(flags)
            state["device"] = device
        except Exception as exc:
            state["device_error"] = str(exc)
    return state


def set_focus_flag_opencv(
    cap: VideoCaptureLike, backend: str, flag: int, focus_value: float | None
) -> dict[str, Any]:
    """Set the flag of Focus through OpenCV.

    CAP_DSHOW: set(AUTOFOCUS, 1) sends Set(Focus, current value, auto), set(AUTOFOCUS, 0)
    sends Set(Focus, current value, manual); get(AUTOFOCUS) gives the flags (1 or 2).
    CAP_MSMF: set(AUTOFOCUS, v) also writes the value v. Thus Manual is set(FOCUS, v): it
    sends Set(Focus, v, manual) and keeps the value; Auto is set(AUTOFOCUS, 1)
    (cap_msmf.cpp, setProperty).
    """
    if backend == "MSMF" and flag != FLAG_AUTO:
        value = focus_value if focus_value is not None else float(cap.get(PROP_FOCUS))
        return {
            "call": f"set(CAP_PROP_FOCUS, {value:g})",
            "flag": flag_name(flag),
            "ok": bool(cap.set(PROP_FOCUS, float(value))),
        }
    number = 1 if flag == FLAG_AUTO else 0
    return {
        "call": f"set(CAP_PROP_AUTOFOCUS, {number})",
        "flag": flag_name(flag),
        "ok": bool(cap.set(PROP_AUTOFOCUS, float(number))),
    }


def enter_trigger_opencv(
    cap: VideoCaptureLike, backend: str, focus_value: int | None, meaning: FocusMeaning
) -> dict:
    """Switch to trigger mode through OpenCV: the trigger flag of the camera model."""
    return set_focus_flag_opencv(
        cap, backend, meaning.trigger_flag, None if focus_value is None else float(focus_value)
    )


def restore_stream(
    cap: VideoCaptureLike,
    controls: DeviceControls | None,
    focus_before: tuple[int, int] | None,
    meaning: FocusMeaning,
    backend: str = "DSHOW",
) -> list[dict[str, Any]]:
    """Back to stream mode (the stream flag of the model). Never raises.

    OpenCV first, then the device (exact value).
    """
    actions: list[dict[str, Any]] = []
    flag = meaning.stream_flag
    try:
        value = None if focus_before is None else float(focus_before[0])
        actions.append(set_focus_flag_opencv(cap, backend, flag, value))
    except Exception as exc:
        actions.append({"call": "OpenCV stream mode", "ok": False, "error": str(exc)})
    if controls is not None:
        try:
            value = focus_before[0] if focus_before else controls.get("focus")[0]
            controls.set("focus", value, flag)
            actions.append({"call": f"device Set(Focus, {value}, {flag_name(flag)})", "ok": True})
        except Exception as exc:
            actions.append(
                {"call": f"device Set(Focus, {flag_name(flag)})", "ok": False, "error": str(exc)}
            )
        try:
            value, flags = controls.get("focus")
            actions.append(
                {
                    "device_focus_after": value,
                    "flags": flags,
                    "flag": flag_name(flags),
                    "stream": meaning.is_stream(flags),
                }
            )
        except Exception as exc:
            actions.append({"device_focus_after": None, "error": str(exc)})
    return actions


def wait_resume(reader: TimedReader, seconds: float, clock: Clock = time.perf_counter_ns) -> dict:
    """Wait for the first real frame (not an empty frame) after the switch back."""
    start = clock()
    while True:
        remaining = seconds - (clock() - start) / 1e9
        if remaining <= 0:
            return {"resumed": False, "waited_s": seconds}
        event = reader.read(remaining)
        if event is None:
            return {"resumed": False, "waited_s": seconds}
        if event.ok and not is_empty_read(event):
            return {"resumed": True, "first_frame_ms": round((event.t_ns - start) / 1e6, 1)}


def trigger_check(
    cam: OpenCamera,
    backend: str,
    controls: DeviceControls | None,
    meaning: FocusMeaning | None,
    watch_s: float | None = None,
    resume_s: float | None = None,
    clock: Clock = time.perf_counter_ns,
) -> dict[str, Any]:
    """Switch to trigger mode, check that the frames stop, switch back to stream mode."""
    watch_s = WATCH_S if watch_s is None else watch_s
    resume_s = RESUME_S if resume_s is None else resume_s
    result: dict[str, Any] = {"backend": backend}
    if meaning is None:
        result["error"] = (
            "the meaning of the Focus flag is not known for this camera model: check not done"
        )
        return result
    result["focus_meaning"] = meaning.to_dict()
    if cam.reader is None:
        result["error"] = "the camera is not open"
        return result
    reader = cam.reader
    result["before"] = watch(reader, BEFORE_S, clock)
    if result["before"]["frames"] < 3:
        result["error"] = "no frames in stream mode before the check: check not done"
        return result
    focus_before: tuple[int, int] | None = None
    if controls is not None:
        try:
            focus_before = controls.get("focus")
        except Exception as exc:
            result["device_error"] = str(exc)
    result["focus_before"] = _focus_state(cam.cap, controls, backend, meaning)
    attempts: list[dict[str, Any]] = []
    result["attempts"] = attempts
    # The device call first (as the capture layer): through OpenCV the frames often did not
    # stop (module text). OpenCV is the second method, or the only one without device access.
    methods = ["opencv"]
    if controls is not None and focus_before is not None:
        methods.insert(0, "device")
    try:
        for method in methods:
            attempt: dict[str, Any] = {}
            attempts.append(attempt)
            t0 = clock()
            if method == "device":
                assert controls is not None and focus_before is not None
                flag = flag_name(meaning.trigger_flag)
                attempt["method"] = f"device: IAMCameraControl Set(Focus, value, {flag})"
                controls.set("focus", focus_before[0], meaning.trigger_flag)
                attempt["ok"] = True
            else:
                attempt["method"] = f"OpenCV {backend}"
                value = focus_before[0] if focus_before else None
                attempt.update(enter_trigger_opencv(cam.cap, backend, value, meaning))
            attempt["set_ms"] = round((clock() - t0) / 1e6, 1)
            attempt["focus_after_set"] = _focus_state(cam.cap, controls, backend, meaning)
            attempt["watch"] = watch(reader, watch_s, clock)
            if attempt["watch"]["stopped"]:
                break
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        result["restore"] = restore_stream(cam.cap, controls, focus_before, meaning, backend)
        result["resume"] = wait_resume(reader, resume_s, clock)
    stopped = [a["method"] for a in attempts if a.get("watch", {}).get("stopped")]
    result["frames_stopped_with"] = stopped
    # Only "the frames stopped" is measured, not the trigger mode (module text).
    result["frames_stopped"] = bool(stopped)
    result["frames_stopped_note"] = FRAMES_STOPPED_NOTE
    result["stream_resumed"] = result["resume"]["resumed"]
    return result
