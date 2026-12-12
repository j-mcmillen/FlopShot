"""Camera controls: read them, prove that exposure and gain work, and restore them.

Two ways to the controls:
- OpenCV (cap.get / cap.set). Note: CAP_MSMF get() of a camera control gives the default
  value, not the current value (readComplexProperty in cap_msmf.cpp calls GetRange after
  Get and returns its default). The probe shows this side by side.
- The device itself through DirectShow (`DeviceControls`): value, flags, range, default.
  The probe uses this way to record and restore the original settings exactly.
"""

from __future__ import annotations

import time
from typing import Any, Protocol

from flopshot.cameras.models import FocusMeaning, flag_name
from flopshot.cameras.opencv_capture import (
    CONTROL_PROPERTIES,
    PROP_AUTO_EXPOSURE,
    PROP_BRIGHTNESS,
    PROP_EXPOSURE,
    PROP_GAIN,
    VideoCaptureLike,
)
from flopshot.cameras.probe.measure import OpenCamera, collect
from flopshot.cameras.probe.stats import interval_stats
from flopshot.cameras.windows.dshow import FLAG_AUTO, FLAG_MANUAL, ControlState

# The probe never sets these controls.
READ_ONLY = {"low_light_compensation"}

EXPOSURE_UNITS = (
    "DirectShow and Media Foundation (IAMCameraControl, CAP_PROP_EXPOSURE on Windows) give "
    "the exposure in log2 seconds: the value v is 2^v s. -13 is 122 us, -10 is 0.98 ms."
)
# CAP_MSMF get() of a control gives its default (readComplexProperty in cap_msmf.cpp
# replaces the value and the flags of Get with the output of GetRange).
MSMF_GET_NOTE = (
    "CAP_MSMF get() of a camera control gives its default value, not the current value "
    "or auto flag: the 'opencv' readings of MSMF are not meaningful."
)
DEFAULT_EXPOSURE_RANGE = (-13, -1)
TARGET_EXPOSURES = (-10, -8, -6)
DEFAULT_GAINS = (0, 32, 64)

# A grey level at or above this value counts as saturated.
SATURATED = 250.0
# Time to let a new setting act, and time to measure the grey level after it.
SETTLE_S = 0.4
LEVEL_S = 0.8
DARK = 3.0


class DeviceControls(Protocol):
    """Direct access to the controls of one camera (value and auto/manual flags)."""

    def read_all(self) -> dict[str, ControlState]: ...

    def get(self, name: str) -> tuple[int, int]: ...

    def set(self, name: str, value: int, flags: int) -> None: ...


def read_opencv_controls(cap: VideoCaptureLike) -> dict[str, float | None]:
    values: dict[str, float | None] = {}
    for name, prop in CONTROL_PROPERTIES.items():
        try:
            values[name] = float(cap.get(prop))
        except Exception:  # an unsupported property can raise in some builds
            values[name] = None
    return values


def safe_read_all(
    controls: DeviceControls | None,
) -> tuple[dict[str, ControlState] | None, str | None]:
    if controls is None:
        return None, "no device access (no DirectShow device path)"
    try:
        return controls.read_all(), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def states_to_dict(states: dict[str, ControlState] | None) -> dict[str, Any] | None:
    return None if states is None else {name: s.to_dict() for name, s in states.items()}


def target_flags(name: str, before: ControlState, meaning: FocusMeaning | None) -> int:
    """The flags to restore. Focus goes to the stream flag of the camera model (models.py).

    An unknown model (meaning None): Focus goes back to its recorded flags.
    """
    flags = int(before.flags or 0)
    if name == "focus" and meaning is not None:
        return meaning.stream_flag
    return flags


def restore_device(
    controls: DeviceControls,
    before: dict[str, ControlState],
    meaning: FocusMeaning | None,
) -> list[dict[str, Any]]:
    """Set each control back to its recorded value and flags if it changed.

    Focus is an exception: it always ends with the stream flag of the camera model (stream
    mode), also if it had the trigger flag before, and also if its first reading failed.
    Thus the probe never leaves a camera in trigger mode. For a camera model with an
    unknown meaning, Focus gets its recorded value and flags (if they are known).
    """
    actions: list[dict[str, Any]] = []
    try:
        now = controls.read_all()
    except Exception as exc:
        now = {}
        actions.append({"control": "*", "error": f"read failed: {exc}"})
    focus_done = False
    order = sorted(before, key=lambda n: (n == "focus", n))  # focus last
    for name in order:
        b = before[name]
        if name in READ_ONLY or b.value is None or b.flags is None:
            continue
        flags = target_flags(name, b, meaning)
        focus_done = focus_done or name == "focus"
        n = now.get(name)
        if n is not None and n.value == b.value and n.flags == flags:
            continue
        actions.append(_set_action(controls, name, b.value, flags))
    if not focus_done and meaning is not None:
        action = _focus_to_stream(controls, before.get("focus"), now.get("focus"), meaning)
        if action is not None:
            actions.append(action)
    return actions


def _set_action(controls: DeviceControls, name: str, value: int, flags: int) -> dict[str, Any]:
    action: dict[str, Any] = {"control": name, "value": value, "flags": flags}
    try:
        controls.set(name, value, flags)
        action["ok"] = True
    except Exception as exc:
        action["ok"] = False
        action["error"] = f"{type(exc).__name__}: {exc}"
    return action


def _focus_to_stream(
    controls: DeviceControls,
    before: ControlState | None,
    now: ControlState | None,
    meaning: FocusMeaning,
) -> dict[str, Any] | None:
    """Focus to the stream flag when its first reading failed. None if it is in stream now."""
    if now is not None and meaning.is_stream(now.flags):
        return None
    flag = meaning.stream_flag
    states = [s for s in (before, now) if s is not None]
    # The recorded value, else the value now, else the default of the control.
    candidates = [s.value for s in states] + [s.default for s in states]
    value = next((v for v in candidates if v is not None), None)
    if value is None:
        try:
            value = controls.get("focus")[0]
        except Exception as exc:
            return {
                "control": "focus",
                "flags": flag,
                "ok": False,
                "error": f"no value: {exc}",
            }
    return _set_action(controls, "focus", value, flag)


def ensure_stream_mode(controls: DeviceControls, meaning: FocusMeaning) -> dict[str, Any] | None:
    """If Focus does not have the stream flag of the model, set it (stream mode)."""
    value, flags = controls.get("focus")
    if meaning.is_stream(flags):
        return None
    controls.set("focus", value, meaning.stream_flag)
    return {
        "control": "focus",
        "value": value,
        "flags_before": flags,
        "flags": meaning.stream_flag,
        "flag": flag_name(meaning.stream_flag),
    }


def restore_opencv_defaults(
    cap: VideoCaptureLike, meaning: FocusMeaning | None, backend: str = "DSHOW"
) -> list[dict[str, Any]]:
    """Without device access: automatic exposure (camera default) and stream mode.

    The stream mode is the stream flag of the camera model. For an unknown model (meaning
    None) the Focus flag does not change.
    """
    from flopshot.cameras.probe.trigger import set_focus_flag_opencv

    actions: list[dict[str, Any]] = []
    try:
        ok = bool(cap.set(PROP_AUTO_EXPOSURE, 1.0))
        actions.append({"property": "auto_exposure", "value": 1, "ok": ok})
    except Exception as exc:
        actions.append({"property": "auto_exposure", "value": 1, "ok": False, "error": str(exc)})
    if meaning is None:
        actions.append(
            {"property": "autofocus", "ok": True, "note": "Focus meaning not known: not changed"}
        )
        return actions
    try:
        action = set_focus_flag_opencv(cap, backend, meaning.stream_flag, None)
        actions.append({"property": "autofocus", **action})
    except Exception as exc:
        actions.append({"property": "autofocus", "ok": False, "error": str(exc)})
    return actions


def choose_exposures(minimum: int | None, maximum: int | None) -> list[int]:
    lo, hi = DEFAULT_EXPOSURE_RANGE
    if minimum is not None and maximum is not None and maximum > minimum:
        lo, hi = minimum, maximum
    if hi - lo > 20:  # not log2 units: take parts of the range
        span = hi - lo
        values = [round(lo + span * f) for f in (0.02, 0.1, 0.4)]
    else:
        values = [min(max(v, lo), hi) for v in TARGET_EXPOSURES]
    return sorted(set(values))


def choose_gains(minimum: int | None, maximum: int | None) -> list[int]:
    if minimum is not None and maximum is not None and maximum > minimum:
        return sorted({minimum, (minimum + maximum) // 2, maximum})
    return list(DEFAULT_GAINS)


def evaluate_levels(points: list[tuple[float, float | None]]) -> dict[str, Any]:
    """Judge if the mean grey level follows a setting (exposure or gain).

    The level must not decrease when the setting increases, and it must increase by at
    least 3 grey levels and 20 % in total. Saturated and dark images cannot prove it.
    """
    valid = sorted((s, lv) for s, lv in points if lv is not None)
    result: dict[str, Any] = {"points": [{"setting": s, "level": lv} for s, lv in valid]}
    if len(valid) < 2:
        result["verdict"] = "not enough data"
        return result
    levels = [lv for _, lv in valid]
    if max(levels) < DARK:
        result["verdict"] = "too dark to judge"
        return result
    if min(levels) >= SATURATED:
        result["verdict"] = "saturated"
        return result
    useful = [lv for lv in levels if lv < SATURATED] or levels
    rising = all(b >= a - max(1.0, 0.05 * a) for a, b in zip(levels, levels[1:], strict=False))
    change = useful[-1] - useful[0] if len(useful) > 1 else levels[-1] - levels[0]
    result["change"] = round(change, 3)
    if rising and change >= max(3.0, 0.2 * max(useful[0], 1.0)):
        result["verdict"] = "works"
    elif abs(change) < 3.0:
        result["verdict"] = "no change"
    else:
        result["verdict"] = "not monotonic"
    return result


def _measure_level(
    cam: OpenCamera, settle_s: float, measure_s: float, size: tuple[int, int]
) -> dict:
    assert cam.reader is not None
    col = collect(cam.reader, measure_s, warmup_s=settle_s, with_levels=True, size=size)
    stats = interval_stats(col.times_ns)
    level = round(sum(col.levels) / len(col.levels), 3) if col.levels else None
    return {
        "level": level,
        "fps": stats.get("fps"),
        "frames": stats.get("frames"),
        "empty_frames": col.empty_frames,
    }


def opencv_meaningful(backend: str) -> bool:
    """False for CAP_MSMF: its get() of a camera control gives the default (MSMF_GET_NOTE)."""
    return backend != "MSMF"


def _readback(
    cap: VideoCaptureLike, controls: DeviceControls | None, name: str, prop: int, backend: str
) -> dict:
    out: dict[str, Any] = {"opencv": float(cap.get(prop))}
    if name == "exposure":
        out["opencv_auto_exposure"] = float(cap.get(PROP_AUTO_EXPOSURE))
    out["opencv_meaningful"] = opencv_meaningful(backend)
    if controls is not None:
        try:
            value, flags = controls.get(name)
            out["device"] = {"value": value, "flags": flags, "auto": bool(flags & FLAG_AUTO)}
        except Exception as exc:
            out["device_error"] = str(exc)
    return out


def exposure_gain_test(
    cam: OpenCamera,
    backend: str,
    controls: DeviceControls | None,
    before: dict[str, ControlState] | None,
    size: tuple[int, int],
    settle_s: float | None = None,
    measure_s: float | None = None,
) -> dict[str, Any]:
    """Set manual exposure, then gain, through OpenCV. Measure the mean grey level each time.

    The caller restores the controls afterwards.
    """
    settle_s = SETTLE_S if settle_s is None else settle_s
    measure_s = LEVEL_S if measure_s is None else measure_s
    exp_state = before.get("exposure") if before else None
    gain_state = before.get("gain") if before else None
    exposures = choose_exposures(
        exp_state.minimum if exp_state else None, exp_state.maximum if exp_state else None
    )
    gains = choose_gains(
        gain_state.minimum if gain_state else None, gain_state.maximum if gain_state else None
    )
    result: dict[str, Any] = {"units": EXPOSURE_UNITS, "exposure": [], "gain": []}
    if not opencv_meaningful(backend):
        result["opencv_readback_note"] = MSMF_GET_NOTE
    cap = cam.cap
    if backend == "DSHOW":
        # CAP_DSHOW: AUTO_EXPOSURE 0 sets the manual flag. set(EXPOSURE) alone sends flags 0.
        result["manual_exposure_set"] = bool(cap.set(PROP_AUTO_EXPOSURE, 0.0))
    for value in exposures:
        t0 = time.perf_counter()
        ok = bool(cap.set(PROP_EXPOSURE, float(value)))
        step: dict[str, Any] = {
            "set": value,
            "ok": ok,
            "set_ms": round((time.perf_counter() - t0) * 1000, 1),
        }
        if -20 <= value <= 5:
            step["exposure_s_if_log2"] = 2.0**value
        step["readback"] = _readback(cap, controls, "exposure", PROP_EXPOSURE, backend)
        step.update(_measure_level(cam, settle_s, measure_s, size))
        result["exposure"].append(step)
    result["exposure_check"] = evaluate_levels([(s["set"], s["level"]) for s in result["exposure"]])
    middle = exposures[len(exposures) // 2]
    cap.set(PROP_EXPOSURE, float(middle))
    result["gain_at_exposure"] = middle
    for value in gains:
        ok = bool(cap.set(PROP_GAIN, float(value)))
        readback = _readback(cap, controls, "gain", PROP_GAIN, backend)
        step = {"set": value, "ok": ok, "readback": readback}
        step.update(_measure_level(cam, settle_s, measure_s, size))
        result["gain"].append(step)
    result["gain_check"] = evaluate_levels([(s["set"], s["level"]) for s in result["gain"]])
    return result


def mapping_check(
    cap: VideoCaptureLike,
    expected: str,
    all_controls: dict[str, DeviceControls],
    brightness_range: tuple[int | None, int | None, int | None],
) -> dict[str, Any]:
    """Prove which device the OpenCV index opens.

    Change the brightness through OpenCV by one step, read the brightness of every camera
    through its device path, then set it back. Only the expected camera may change.
    """
    result: dict[str, Any] = {"control": "brightness", "expected": expected}
    before: dict[str, tuple[int, int]] = {}
    for label, controls in all_controls.items():
        try:
            before[label] = controls.get("brightness")
        except Exception as exc:
            result.setdefault("errors", []).append(f"{label}: {exc}")
    if expected not in before:
        result["verified"] = None
        result["reason"] = "cannot read the brightness of the expected camera"
        return result
    value, _ = before[expected]
    minimum, maximum, step = brightness_range
    step = step if step and step > 0 else 1
    marker = value + step if maximum is None or value + step <= maximum else value - step
    if minimum is not None and marker < minimum:
        result["verified"] = None
        result["reason"] = "brightness range too small"
        return result
    try:
        result["set_ok"] = bool(cap.set(PROP_BRIGHTNESS, float(marker)))
        time.sleep(0.1)
        changed = []
        for label, controls in all_controls.items():
            if label in before and controls.get("brightness")[0] != before[label][0]:
                changed.append(label)
        result["changed"] = changed
        result["verified"] = changed == [expected]
    finally:
        for label in dict.fromkeys([expected, *result.get("changed", [])]):
            if label in before:
                try:
                    all_controls[label].set("brightness", *before[label])
                except Exception as exc:
                    result.setdefault("errors", []).append(f"restore {label}: {exc}")
    return result


__all__ = [
    "FLAG_AUTO",
    "FLAG_MANUAL",
    "MSMF_GET_NOTE",
    "DeviceControls",
    "ensure_stream_mode",
    "evaluate_levels",
    "exposure_gain_test",
    "mapping_check",
    "opencv_meaningful",
    "read_opencv_controls",
    "restore_device",
    "restore_opencv_defaults",
]
