"""The probe sequence for each camera, and the files at the end."""

from __future__ import annotations

import datetime as dt
import platform
import signal
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from flopshot.cameras.devices import CameraDevice
from flopshot.cameras.models import FocusMeaning, flag_name, focus_meaning_for, usb_id_text
from flopshot.cameras.opencv_capture import (
    PROP_AUTO_EXPOSURE,
    PROP_EXPOSURE,
    Opener,
    open_capture,
)
from flopshot.cameras.probe import controls as ctl
from flopshot.cameras.probe.dual import dual_test, largest_together
from flopshot.cameras.probe.focus import measure_focus_meaning
from flopshot.cameras.probe.measure import (
    FORMAT_EXPERIMENTS,
    OpenCamera,
    actual_size,
    apply_mode,
    format_experiment,
    measure_mode,
    readback,
)
from flopshot.cameras.probe.modes import (
    DUAL_MODES,
    FORMAT_TEST_MODES,
    PRIORITY_MODES,
    Mode,
    compare_with_datasheet,
    plan_modes,
)
from flopshot.cameras.probe.report import (
    RESULTS_FILE,
    SUMMARY_FILE,
    save_grey_png,
    summary_text,
    write_json,
    write_text,
)
from flopshot.cameras.probe.trigger import trigger_check
from flopshot.cameras.windows.dshow import FLAG_MANUAL, ControlState

# The sample frames and all measurements use the frames as the camera sends them. The
# capture app can turn the frames (setting "rotation"); the probe does not.
ROTATION_NOTE = (
    "The sample frames are as the camera sends them (not turned). The capture app turns the "
    "frames by the camera setting 'rotation' (0 or 180 degrees); the probe does not."
)

# Exposure for the frame rate measurements: 2^-8 s = 3.9 ms, less than the frame period at
# 120 fps (8.3 ms). With automatic exposure in a dark room the frame rate can go down.
MODE_EXPOSURE = -8
# 2 (December 2026): the meaning of the Focus flag by camera model ("focus_meaning",
# "focus_measurement"); "focus_flag" and "focus_stream" replace "focus_auto" in
# "final_restore"; "empty_frames" in the trigger check.
# 3 (December 2026, review of PR #200): "frames_stopped" replaces "trigger_mode_confirmed"
# in the trigger check (only the stop of the frames is measured); "empty_frames" in the mode
# measurements (an empty read: all pixels 0 and a long read); more two-camera modes, with
# "all_give_frames" for each, and "dual_largest" (for each backend: the largest mode that
# gives frames from both cameras, or null).
FORMAT_VERSION = 3


@dataclass
class ProbeConfig:
    out_dir: Path
    devices: list[CameraDevice]
    enumeration: dict[str, Any]
    backends: list[str]
    seconds: float = 3.0
    arguments: dict[str, Any] = field(default_factory=dict)
    opener: Opener = open_capture
    controls_for: Callable[[CameraDevice], ctl.DeviceControls | None] = lambda _d: None
    native_modes_for: Callable[[CameraDevice], list[Any] | None] = lambda _d: None
    environment: dict[str, Any] = field(default_factory=dict)
    log: Callable[[str], None] = print


def environment_info() -> dict[str, Any]:
    from flopshot.__main__ import environment_report

    return {
        "report": environment_report(),
        "opencv": cv2.__version__,
        "numpy": np.__version__,
        "machine": platform.machine(),
    }


def _error_text(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def ignore_sigint() -> Any:
    """Ignore Ctrl+C. Returns the previous handler for restore_sigint, or None.

    The final restore must not stop half way: a second Ctrl+C there could leave a camera
    in trigger mode. signal.signal works on Windows for SIGINT, in the main thread only.
    """
    try:
        previous = signal.getsignal(signal.SIGINT)
        if previous is None:  # a handler that Python did not install: leave it
            return None
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    except ValueError:  # not the main thread
        return None
    return previous


def restore_sigint(previous: Any) -> None:
    if previous is not None:
        signal.signal(signal.SIGINT, previous)


def _prepare_for(backend: str, controls: ctl.DeviceControls | None) -> Callable[[OpenCamera], dict]:
    """Set a fixed manual exposure after each open, so the frame rate does not depend on light."""

    def prepare(cam: OpenCamera) -> dict[str, Any]:
        out: dict[str, Any] = {"exposure": MODE_EXPOSURE}
        if controls is not None:
            try:
                controls.set("exposure", MODE_EXPOSURE, FLAG_MANUAL)
                out["method"] = "device"
                out["device_exposure"] = list(controls.get("exposure"))
                return out
            except Exception as exc:
                out["device_error"] = _error_text(exc)
        if backend == "DSHOW":
            cam.cap.set(PROP_AUTO_EXPOSURE, 0.0)
        out["method"] = "opencv"
        out["ok"] = bool(cam.cap.set(PROP_EXPOSURE, float(MODE_EXPOSURE)))
        return out

    return prepare


class Probe:
    def __init__(self, config: ProbeConfig) -> None:
        self.config = config
        self.log = config.log
        self.samples: list[str] = []
        self.saved_modes: set[tuple[str, tuple]] = set()
        self.controls: dict[str, ctl.DeviceControls] = {}
        self.before: dict[str, dict[str, ControlState]] = {}
        # The meaning of the Focus flag of each camera (models.py, or measured). A label
        # that is not here, or None: not known (the probe does not change the Focus flag).
        self.meanings: dict[str, FocusMeaning | None] = {}

    # ----- the meaning of the Focus flag ------------------------------------------------------

    def find_meaning(
        self, device: CameraDevice, controls: ctl.DeviceControls | None, result: dict[str, Any]
    ) -> FocusMeaning | None:
        """The table of the camera models, else a measurement (probe/focus.py)."""
        usb_id = usb_id_text(device.vid_pid)
        meaning = focus_meaning_for(device.vid_pid)
        if meaning is not None:
            result["focus_meaning"] = meaning.to_dict()
            result["notes"].append(f"camera model {usb_id}: {meaning.text()}")
            return meaning
        result["notes"].append(
            f"camera model {usb_id} is not in the table of camera models: the probe measures "
            "the meaning of the Focus flag"
        )
        backend = "DSHOW" if "DSHOW" in self.config.backends else self.config.backends[0]
        index = device.index_for(backend)
        if index is None:
            result["focus_measurement"] = {"error": f"{backend} does not list this camera"}
            return None
        self.log(f"  {device.label} {backend}: the meaning of the Focus flag (measurement)")
        meaning, measured = measure_focus_meaning(
            self.config.opener, index, backend, PRIORITY_MODES[0], controls
        )
        result["focus_measurement"] = measured
        result["focus_meaning"] = None if meaning is None else meaning.to_dict()
        reason = measured.get("reason") or measured.get("error")
        result["notes"].append(f"Focus flag measurement: {reason}")
        return meaning

    # ----- one camera -----------------------------------------------------------------------

    def run_camera(self, device: CameraDevice) -> dict[str, Any]:
        cfg = self.config
        label = device.label
        result: dict[str, Any] = {
            "label": label,
            "device": device.to_dict(),
            "backends": {},
            "notes": [],
            "errors": [],
        }
        controls = self.controls.get(label)
        before, error = ctl.safe_read_all(controls)
        result["controls_before"] = ctl.states_to_dict(before)
        if before is not None:
            self.before[label] = before
        if error:
            result["notes"].append(f"device controls: {error}")
        try:
            meaning = self.find_meaning(device, controls, result)
        except Exception as exc:
            meaning = None
            result["errors"].append(f"Focus meaning: {_error_text(exc)}")
        self.meanings[label] = meaning
        if controls is not None and before is not None and meaning is not None:
            try:
                fixed = ctl.ensure_stream_mode(controls, meaning)
                if fixed:
                    result["notes"].append(
                        "the camera was not in stream mode at the start: set Focus "
                        f"{flag_name(meaning.stream_flag)} (stream mode)"
                    )
                    result["stream_mode_at_start"] = fixed
            except Exception as exc:
                result["errors"].append(f"stream mode at start: {_error_text(exc)}")
        native = None
        try:
            native = cfg.native_modes_for(device)
        except Exception as exc:
            result["errors"].append(f"native modes: {_error_text(exc)}")
        if native is not None:
            result["native_modes"] = [
                {"format": m.subtype, "width": m.width, "height": m.height, "fps": round(m.fps, 3)}
                for m in native
            ]
            result["native_modes_vs_datasheet"] = compare_with_datasheet(native)
        plan = plan_modes(native)
        try:
            for backend in cfg.backends:
                result["backends"][backend] = self.run_backend(
                    device, backend, plan, controls, before
                )
        finally:
            result["restore"] = self.restore_camera(device, controls, before)
            after, error = ctl.safe_read_all(controls)
            result["controls_after"] = ctl.states_to_dict(after)
            if error and controls is not None:
                result["errors"].append(f"read after restore: {error}")
        return result

    def restore_camera(
        self,
        device: CameraDevice,
        controls: ctl.DeviceControls | None,
        before: dict[str, ControlState] | None,
    ) -> list[dict[str, Any]]:
        meaning = self.meanings.get(device.label)
        if controls is not None and before is not None:
            return ctl.restore_device(controls, before, meaning)
        return self.restore_opencv(device)

    def restore_opencv(self, device: CameraDevice) -> list[dict[str, Any]]:
        """No device access: automatic exposure and stream mode through OpenCV.

        The stream mode is the stream flag of the camera model. CAP_DSHOW first: it sets the
        flag with the current value. CAP_MSMF writes the value 1 with the auto flag, and that
        fails if 1 is out of the range of the control (cap_msmf.cpp). If a call gives False,
        the probe tries the next backend.
        """
        meaning = self.meanings.get(device.label)
        actions: list[dict[str, Any]] = []
        for backend in dict.fromkeys(["DSHOW", *self.config.backends]):
            index = device.index_for(backend)
            if index is None:
                continue
            with OpenCamera(self.config.opener, index, backend) as cam:
                if not cam.opened:
                    actions.append({"backend": backend, "error": "the camera did not open"})
                    continue
                done = ctl.restore_opencv_defaults(cam.cap, meaning, backend)
            actions.extend({"backend": backend, **a} for a in done)
            if all(a.get("ok") for a in done):
                return actions
        actions.append({"error": "no backend restored the camera through OpenCV"})
        return actions

    # ----- one backend ----------------------------------------------------------------------

    def run_backend(
        self,
        device: CameraDevice,
        backend: str,
        plan: list[Mode],
        controls: ctl.DeviceControls | None,
        before: dict[str, ControlState] | None,
    ) -> dict[str, Any]:
        cfg = self.config
        index = device.index_for(backend)
        out: dict[str, Any] = {"index": index, "errors": []}
        if index is None:
            out["skipped"] = f"{backend} does not list this camera"
            return out
        prepare = _prepare_for(backend, controls)
        try:
            out["mapping"] = self.check_mapping(device, backend, index, before)
        except Exception as exc:
            out["errors"].append(f"index check: {_error_text(exc)}")
        out["modes"] = []
        out["formats"] = []
        try:
            for mode in plan:
                self.log(f"  {device.label} {backend}: {mode.label}")
                try:
                    measured, grey = measure_mode(
                        cfg.opener, index, backend, mode, cfg.seconds, prepare
                    )
                except Exception as exc:  # one mode must not stop the others
                    out["modes"].append({"mode": mode.to_dict(), "error": _error_text(exc)})
                    out["errors"].append(f"mode {mode.label}: {_error_text(exc)}")
                    continue
                out["modes"].append(measured)
                self.save_sample(device, backend, mode, grey)
            for mode in FORMAT_TEST_MODES:
                for name, prop, value in FORMAT_EXPERIMENTS:
                    self.log(f"  {device.label} {backend}: output format {name}, {mode.label}")
                    try:
                        out["formats"].append(
                            format_experiment(cfg.opener, index, backend, mode, name, prop, value)
                        )
                    except Exception as exc:
                        out["formats"].append(
                            {"experiment": name, "mode": mode.label, "error": _error_text(exc)}
                        )
        finally:
            if controls is not None and before is not None:
                out["restore_after_modes"] = ctl.restore_device(
                    controls, before, self.meanings.get(device.label)
                )
        target = self.target_mode(out.get("modes", []))
        out["control_test_mode"] = target.label
        try:
            self.control_tests(device, backend, index, target, controls, before, out)
        except Exception as exc:
            out["errors"].append(f"control tests: {_error_text(exc)}")
            out["traceback_controls"] = traceback.format_exc()
        return out

    def check_mapping(
        self, device: CameraDevice, backend: str, index: int, before: dict[str, ControlState] | None
    ) -> dict[str, Any] | None:
        if device.label not in self.controls or before is None:
            return None
        state = before.get("brightness")
        rng = (state.minimum, state.maximum, state.step) if state else (None, None, None)
        with OpenCamera(self.config.opener, index, backend) as cam:
            if not cam.opened:
                return {"verified": None, "reason": "the camera did not open"}
            return ctl.mapping_check(cam.cap, device.label, self.controls, rng)

    @staticmethod
    def target_mode(modes: list[dict[str, Any]]) -> Mode:
        """The first priority mode that worked. The control tests use it."""
        for priority in PRIORITY_MODES:
            for m in modes:
                if m.get("mode", {}).get("label") == priority.label and m.get("verdict") == "ok":
                    return priority
        for m in modes:
            if (m.get("stats") or {}).get("fps"):
                d = m["mode"]
                return Mode(d["fourcc"], d["width"], d["height"], d["fps"], d["source"])
        return PRIORITY_MODES[0]

    def control_tests(
        self,
        device: CameraDevice,
        backend: str,
        index: int,
        mode: Mode,
        controls: ctl.DeviceControls | None,
        before: dict[str, ControlState] | None,
        out: dict[str, Any],
    ) -> None:
        cfg = self.config
        self.log(f"  {device.label} {backend}: controls, exposure and gain ({mode.label})")
        with OpenCamera(cfg.opener, index, backend) as cam:
            if not cam.opened:
                out["errors"].append("control tests: the camera did not open")
                return
            apply_mode(cam.cap, backend, mode)
            size = actual_size(readback(cam.cap), mode)
            device_now, _ = ctl.safe_read_all(controls)
            out["controls"] = {
                "opencv_get": ctl.read_opencv_controls(cam.cap),
                "opencv_get_meaningful": ctl.opencv_meaningful(backend),
                "device": ctl.states_to_dict(device_now),
            }
            meaning = self.meanings.get(device.label)
            try:
                out["exposure_gain"] = ctl.exposure_gain_test(cam, backend, controls, before, size)
            finally:
                if controls is not None and before is not None:
                    out["restore_after_exposure"] = ctl.restore_device(controls, before, meaning)
                else:
                    out["restore_after_exposure"] = ctl.restore_opencv_defaults(
                        cam.cap, meaning, backend
                    )
            self.log(f"  {device.label} {backend}: trigger mode check")
            out["trigger"] = trigger_check(cam, backend, controls, meaning)
        if out["trigger"].get("stream_resumed") is False:
            self.log(f"  {device.label} {backend}: no frames after the switch back, open again")
            reopen, _ = measure_mode(cfg.opener, index, backend, mode, 1.0)
            out["trigger"]["reopen"] = reopen

    def save_sample(
        self, device: CameraDevice, backend: str, mode: Mode, grey: np.ndarray | None
    ) -> None:
        """One PNG for each priority mode and camera, from the first backend that gives it."""
        key = (device.label, mode.key)
        if grey is None or not mode.priority or key in self.saved_modes:
            return
        try:
            name = save_grey_png(self.config.out_dir, f"{device.label}_{backend}_{mode.slug}", grey)
        except Exception as exc:
            self.log(f"  could not save the sample frame: {exc}")
            return
        self.saved_modes.add(key)
        self.samples.append(name)

    # ----- all --------------------------------------------------------------------------------

    def final_restore(self, devices: list[CameraDevice]) -> dict[str, Any]:
        """After all tests (also after an error): each camera back to its first settings."""
        out: dict[str, Any] = {}
        for device in devices:
            try:
                actions = self.restore_camera(
                    device, self.controls.get(device.label), self.before.get(device.label)
                )
                after, _ = ctl.safe_read_all(self.controls.get(device.label))
                focus = after.get("focus") if after else None
                meaning = self.meanings.get(device.label)
                flags = None if focus is None else focus.flags
                out[device.label] = {
                    "actions": actions,
                    "focus_flag": None if focus is None else flag_name(flags),
                    "focus_stream": None if meaning is None else meaning.is_stream(flags),
                }
            except BaseException as exc:  # also KeyboardInterrupt: go on with the next camera
                out[device.label] = {"error": _error_text(exc)}
        return out

    def run_dual(self, devices: list[CameraDevice]) -> list[dict[str, Any]]:
        cfg = self.config
        results = []
        for backend in cfg.backends:
            cams = [(d.label, d.index_for(backend)) for d in devices]
            usable = [(label, i) for label, i in cams if i is not None]
            if len(usable) < 2:
                continue
            for mode in DUAL_MODES:
                self.log(f"  two cameras, {backend}: {mode.label}")
                preps = {
                    d.label: _prepare_for(backend, self.controls.get(d.label)) for d in devices
                }
                try:
                    results.append(
                        dual_test(
                            cfg.opener,
                            usable,
                            backend,
                            mode,
                            cfg.seconds,
                            lambda label, cam, p=preps: p[label](cam),
                        )
                    )
                except Exception as exc:
                    results.append(
                        {"backend": backend, "mode": mode.to_dict(), "error": _error_text(exc)}
                    )
        return results


def run_probe(config: ProbeConfig) -> dict[str, Any]:
    """Run the probe for the devices of the config. Writes the files. Returns the results."""
    config.out_dir.mkdir(parents=True, exist_ok=True)
    start = time.perf_counter()
    results: dict[str, Any] = {
        "format": "flopshot-camera-probe",
        "format_version": FORMAT_VERSION,
        "started_utc": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "status": "running",
        "arguments": config.arguments,
        "environment": config.environment,
        "enumeration": config.enumeration,
        "devices": [d.to_dict() for d in config.devices],
        "cameras": [],
        "dual": [],
        "errors": [],
        "frame_note": ROTATION_NOTE,
    }
    probe = Probe(config)
    for device in config.devices:
        # The table of the camera models first: the final restore needs the meaning also for
        # a camera that the probe did not reach (Ctrl+C). An unknown model is measured later.
        probe.meanings[device.label] = focus_meaning_for(device.vid_pid)
        try:
            controls = config.controls_for(device)
        except Exception as exc:
            controls = None
            results["errors"].append(f"{device.label} controls: {_error_text(exc)}")
        if controls is not None:
            probe.controls[device.label] = controls
    try:
        for device in config.devices:
            config.log(f"{device.label}: {device.name}")
            results["cameras"].append(probe.run_camera(device))
            # Save after each camera: a crash in native code then keeps the data so far.
            results["files"] = probe.samples
            _save_json(config, results, probe.log)
        if len(config.devices) >= 2:
            config.log("Two cameras at the same time")
            results["dual"] = probe.run_dual(config.devices)
            results["dual_largest"] = {
                b: largest_together(results["dual"], b) for b in config.backends
            }
        results["status"] = "complete"
    except KeyboardInterrupt:
        results["status"] = "interrupted"
        raise
    except Exception as exc:
        results["status"] = "error"
        results["errors"].append(_error_text(exc))
        results["traceback"] = traceback.format_exc()
    finally:
        # Ctrl+C is ignored until the cameras are set back and the files are written.
        previous = ignore_sigint()
        try:
            # First save the results: the final restore can take time.
            _finish(results, probe, start)
            _save_json(config, results, probe.log)
            probe.log("Set the cameras back to their first settings. Wait until the probe stops.")
            results["final_restore"] = probe.final_restore(config.devices)
            _finish(results, probe, start)
            write_json(config.out_dir / RESULTS_FILE, results)
            write_text(config.out_dir / SUMMARY_FILE, summary_text(results))
        finally:
            restore_sigint(previous)
    return results


def _finish(results: dict[str, Any], probe: Probe, start: float) -> None:
    results["finished_utc"] = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    results["duration_s"] = round(time.perf_counter() - start, 1)
    results["files"] = probe.samples


def _save_json(config: ProbeConfig, results: dict[str, Any], log: Callable[[str], None]) -> None:
    """Write results.json. A failure here must not stop the restore of the cameras."""
    try:
        write_json(config.out_dir / RESULTS_FILE, results)
    except Exception as exc:
        log(f"could not write {RESULTS_FILE}: {_error_text(exc)}")
