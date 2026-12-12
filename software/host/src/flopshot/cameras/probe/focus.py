"""Find the meaning of the Focus flag of a camera by measurement (camera of an unknown model).

cameras/models.py gives the meaning for the known camera models. For a camera of another
model the probe does not guess: it sets each flag of the UVC control Focus (Auto, then
Manual), counts the frames that come, and reports which flag gives frames. Then:
- exactly one flag gives frames: that flag is the stream mode, the other flag is possibly
  the trigger mode (not proven without a trigger signal);
- both flags give frames: the Focus flag does not select a trigger mode on this camera;
- no flag gives frames: no result (for example a covered lens, or a USB problem).

An empty read of CAP_DSHOW (reader.py `is_empty_read`) is not a frame.
At the end the camera gets the stream flag that the measurement found. Without a result it
gets its first flag again. This is also done after an error and after Ctrl+C (`finally`).

The first flag comes from the device controls (DirectShow). Without device access it comes
from CAP_DSHOW get(CAP_PROP_AUTOFOCUS), which gives the flags (1 Auto, 2 Manual). If the
first flag cannot be read (for example CAP_MSMF: its get() gives the default), the probe
does not measure: it could not put the first flag back.
"""

from __future__ import annotations

import time
from typing import Any

from flopshot.cameras.models import FocusMeaning, flag_name, other_flag
from flopshot.cameras.opencv_capture import PROP_AUTOFOCUS, Opener
from flopshot.cameras.probe.controls import DeviceControls
from flopshot.cameras.probe.measure import OpenCamera, apply_mode, readback
from flopshot.cameras.probe.modes import Mode
from flopshot.cameras.probe.trigger import Clock, set_focus_flag_opencv, watch
from flopshot.cameras.windows.dshow import FLAG_AUTO, FLAG_MANUAL

# The time for each flag, and the frames in that time that mean "the flag gives frames".
# The first read after a change can give a frame that was already on its way: thus more
# than one frame is necessary.
FLAG_WATCH_S = 2.0
MIN_FRAMES = 4
SETTLE_S = 0.3


def _set_flag(
    cam: OpenCamera,
    backend: str,
    controls: DeviceControls | None,
    flag: int,
    value: int | None,
) -> dict[str, Any]:
    if controls is not None and value is not None:
        try:
            controls.set("focus", value, flag)
            return {"call": f"device Set(Focus, {value}, {flag_name(flag)})", "ok": True}
        except Exception as exc:
            out: dict[str, Any] = {"device_error": f"{type(exc).__name__}: {exc}"}
            out.update(set_focus_flag_opencv(cam.cap, backend, flag, float(value)))
            return out
    return set_focus_flag_opencv(cam.cap, backend, flag, None if value is None else float(value))


def decide(by_flag: dict[int, dict[str, Any]]) -> tuple[FocusMeaning | None, str]:
    """The meaning from the frame counts of each flag, and the reason in words."""
    gives = [flag for flag, w in by_flag.items() if w.get("frames", 0) >= MIN_FRAMES]
    if len(gives) == 1:
        stream = gives[0]
        meaning = FocusMeaning(
            stream,
            other_flag(stream),
            "measured",
            False,
            "the camera probe measured it: only this flag gives frames",
        )
        return meaning, (
            f"only Focus {flag_name(stream)} gives frames: stream mode = Focus "
            f"{flag_name(stream)}, trigger mode = Focus {flag_name(other_flag(stream))} "
            "(not proven with a trigger signal)"
        )
    if len(gives) == 2:
        return None, "both flags give frames: the Focus flag does not stop the frames"
    return None, "no flag gives frames: no result"


def measure_focus_meaning(
    opener: Opener,
    index: int,
    backend: str,
    mode: Mode,
    controls: DeviceControls | None,
    watch_s: float | None = None,
    settle_s: float | None = None,
    clock: Clock = time.perf_counter_ns,
) -> tuple[FocusMeaning | None, dict[str, Any]]:
    """Set Focus Auto, then Manual, and count the frames. See the module text."""
    watch_s = FLAG_WATCH_S if watch_s is None else watch_s
    settle_s = SETTLE_S if settle_s is None else settle_s
    result: dict[str, Any] = {"backend": backend, "mode": mode.label, "min_frames": MIN_FRAMES}
    meaning: FocusMeaning | None = None
    with OpenCamera(opener, index, backend) as cam:
        if not cam.opened or cam.reader is None:
            result["error"] = "the camera did not open"
            result["meaning"] = None
            return None, result
        apply_mode(cam.cap, backend, mode)
        result["readback"] = readback(cam.cap)
        first: tuple[int, int] | None = None
        first_flag: int | None = None
        if controls is not None:
            try:
                first = controls.get("focus")
                first_flag = first[1]
                result["focus_before"] = {"value": first[0], "flag": flag_name(first[1])}
            except Exception as exc:
                result["device_error"] = f"{type(exc).__name__}: {exc}"
        if first_flag is None:
            first_flag = _opencv_flag(cam, backend)
            if first_flag is not None:
                result["focus_before"] = {
                    "value": None,
                    "flag": flag_name(first_flag),
                    "source": "CAP_DSHOW get(CAP_PROP_AUTOFOCUS)",
                }
        if first_flag is None:
            result["error"] = (
                "the first Focus flag cannot be read (no device access, and the backend "
                f"{backend} does not give it): not measured, because the probe could not put "
                "the first flag back"
            )
            result["meaning"] = None
            return None, result
        value = None if first is None else first[0]
        by_flag: dict[int, dict[str, Any]] = {}
        steps: list[dict[str, Any]] = []
        result["flags"] = steps
        try:
            for flag in (FLAG_AUTO, FLAG_MANUAL):
                step: dict[str, Any] = {"flag": flag_name(flag)}
                steps.append(step)
                step["set"] = _set_flag(cam, backend, controls, flag, value)
                if settle_s > 0:
                    watch(cam.reader, settle_s, clock)  # frames on their way: not counted
                step["watch"] = watch(cam.reader, watch_s, clock)
                by_flag[flag] = step["watch"]
            meaning, reason = decide(by_flag)
            result["reason"] = reason
        except Exception as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            end_flag = meaning.stream_flag if meaning is not None else first_flag
            result["end"] = _set_flag(cam, backend, controls, end_flag, value)
            result["end"]["flag"] = flag_name(end_flag)
    result["meaning"] = None if meaning is None else meaning.to_dict()
    return meaning, result


def _opencv_flag(cam: OpenCamera, backend: str) -> int | None:
    """The Focus flag through CAP_DSHOW get(CAP_PROP_AUTOFOCUS): 1 Auto, 2 Manual.

    None for another backend (CAP_MSMF get() gives the default) or another value.
    """
    if backend != "DSHOW":
        return None
    try:
        flag = int(float(cam.cap.get(PROP_AUTOFOCUS)))
    except Exception:  # an unsupported property can raise in some builds
        return None
    return flag if flag in (FLAG_AUTO, FLAG_MANUAL) else None
