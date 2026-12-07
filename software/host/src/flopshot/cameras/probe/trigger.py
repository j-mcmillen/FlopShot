"""Trigger mode check without trigger wiring.

The datasheet of the camera (Innomaker U20CAM-9281M, revision 1.0, section 3.1) enables the
trigger mode with the UVC control "Focus": in AMCap, Camera Control, clear the "Auto" box of
Focus. The default is Auto set (stream mode). Thus:
- trigger mode = focus flag manual,
- stream mode = focus flag auto.

Without a trigger signal the camera sends no frames in trigger mode. The check switches to
trigger mode, makes sure that the frames stop, and switches back. The switch back is in a
`finally` block: the probe never leaves a camera in trigger mode, also after an error.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from flopshot.cameras.opencv_capture import PROP_AUTOFOCUS, PROP_FOCUS, VideoCaptureLike
from flopshot.cameras.probe.controls import DeviceControls, opencv_meaningful
from flopshot.cameras.probe.measure import OpenCamera
from flopshot.cameras.probe.reader import TimedReader
from flopshot.cameras.windows.dshow import FLAG_AUTO, FLAG_MANUAL

DOCUMENTED_METHOD = (
    "Datasheet section 3.1: UVC control Focus, clear Auto (manual) = trigger mode; "
    "Auto = stream mode (default). The focus value stays (AMCap shows 1)."
)
BEFORE_S = 1.0
WATCH_S = 3.0
QUIET_S = 1.5
RESUME_S = 5.0

Clock = Callable[[], int]


def watch(reader: TimedReader, seconds: float, clock: Clock = time.perf_counter_ns) -> dict:
    """Count the frames that arrive in `seconds`. 'stopped': none in the last QUIET_S."""
    start = clock()
    arrivals: list[float] = []
    failures = 0
    while True:
        remaining = seconds - (clock() - start) / 1e9
        if remaining <= 0:
            break
        event = reader.read(min(0.5, remaining))
        if event is None:
            continue
        if event.ok:
            arrivals.append((event.t_ns - start) / 1e6)
        else:
            failures += 1
    quiet_from = (seconds - min(QUIET_S, seconds / 2)) * 1000
    return {
        "seconds": seconds,
        "frames": len(arrivals),
        "read_failures": failures,
        "last_frame_ms": round(arrivals[-1], 1) if arrivals else None,
        "stopped": not any(t >= quiet_from for t in arrivals),
    }


def _focus_state(
    cap: VideoCaptureLike, controls: DeviceControls | None, backend: str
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
            state["device"] = {"value": value, "flags": flags, "auto": bool(flags & FLAG_AUTO)}
        except Exception as exc:
            state["device_error"] = str(exc)
    return state


def enter_trigger_opencv(cap: VideoCaptureLike, backend: str, focus_value: int | None) -> dict:
    """Switch to trigger mode through OpenCV.

    CAP_DSHOW: set(AUTOFOCUS, 0) sends Set(Focus, current value, manual).
    CAP_MSMF: set(AUTOFOCUS, 0) would also write the value 0. set(FOCUS, v) sends
    Set(Focus, v, manual) and keeps the value (cap_msmf.cpp, setProperty).
    """
    if backend == "DSHOW":
        return {"call": "set(CAP_PROP_AUTOFOCUS, 0)", "ok": bool(cap.set(PROP_AUTOFOCUS, 0.0))}
    value = focus_value if focus_value is not None else float(cap.get(PROP_FOCUS))
    return {
        "call": f"set(CAP_PROP_FOCUS, {value:g})",
        "ok": bool(cap.set(PROP_FOCUS, float(value))),
    }


def restore_stream(
    cap: VideoCaptureLike, controls: DeviceControls | None, focus_before: tuple[int, int] | None
) -> list[dict[str, Any]]:
    """Back to stream mode. Never raises. OpenCV first, then the device (exact value)."""
    actions: list[dict[str, Any]] = []
    try:
        actions.append(
            {"call": "set(CAP_PROP_AUTOFOCUS, 1)", "ok": bool(cap.set(PROP_AUTOFOCUS, 1.0))}
        )
    except Exception as exc:
        actions.append({"call": "set(CAP_PROP_AUTOFOCUS, 1)", "ok": False, "error": str(exc)})
    if controls is not None:
        try:
            value = focus_before[0] if focus_before else controls.get("focus")[0]
            controls.set("focus", value, FLAG_AUTO)
            actions.append({"call": f"device Set(Focus, {value}, auto)", "ok": True})
        except Exception as exc:
            actions.append({"call": "device Set(Focus, auto)", "ok": False, "error": str(exc)})
        try:
            value, flags = controls.get("focus")
            actions.append(
                {"device_focus_after": value, "flags": flags, "auto": bool(flags & FLAG_AUTO)}
            )
        except Exception as exc:
            actions.append({"device_focus_after": None, "error": str(exc)})
    return actions


def wait_resume(reader: TimedReader, seconds: float, clock: Clock = time.perf_counter_ns) -> dict:
    start = clock()
    while True:
        remaining = seconds - (clock() - start) / 1e9
        if remaining <= 0:
            return {"resumed": False, "waited_s": seconds}
        event = reader.read(remaining)
        if event is None:
            return {"resumed": False, "waited_s": seconds}
        if event.ok:
            return {"resumed": True, "first_frame_ms": round((event.t_ns - start) / 1e6, 1)}


def trigger_check(
    cam: OpenCamera,
    backend: str,
    controls: DeviceControls | None,
    watch_s: float | None = None,
    resume_s: float | None = None,
    clock: Clock = time.perf_counter_ns,
) -> dict[str, Any]:
    """Switch to trigger mode, check that the frames stop, switch back to stream mode."""
    watch_s = WATCH_S if watch_s is None else watch_s
    resume_s = RESUME_S if resume_s is None else resume_s
    result: dict[str, Any] = {"backend": backend, "documented_method": DOCUMENTED_METHOD}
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
    result["focus_before"] = _focus_state(cam.cap, controls, backend)
    attempts: list[dict[str, Any]] = []
    result["attempts"] = attempts
    try:
        attempt: dict[str, Any] = {"method": f"OpenCV {backend}"}
        attempts.append(attempt)
        t0 = clock()
        attempt.update(
            enter_trigger_opencv(cam.cap, backend, focus_before[0] if focus_before else None)
        )
        attempt["set_ms"] = round((clock() - t0) / 1e6, 1)
        attempt["focus_after_set"] = _focus_state(cam.cap, controls, backend)
        attempt["watch"] = watch(reader, watch_s, clock)
        if not attempt["watch"]["stopped"] and controls is not None and focus_before is not None:
            second: dict[str, Any] = {
                "method": "device: IAMCameraControl Set(Focus, value, manual)"
            }
            attempts.append(second)
            t0 = clock()
            controls.set("focus", focus_before[0], FLAG_MANUAL)
            second["ok"] = True
            second["set_ms"] = round((clock() - t0) / 1e6, 1)
            second["focus_after_set"] = _focus_state(cam.cap, controls, backend)
            second["watch"] = watch(reader, watch_s, clock)
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        result["restore"] = restore_stream(cam.cap, controls, focus_before)
        result["resume"] = wait_resume(reader, resume_s, clock)
    stopped = [a["method"] for a in attempts if a.get("watch", {}).get("stopped")]
    result["frames_stopped_with"] = stopped
    result["trigger_mode_confirmed"] = bool(stopped)
    result["stream_resumed"] = result["resume"]["resumed"]
    return result
