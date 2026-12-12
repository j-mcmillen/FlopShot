"""The output folder: results.json, summary.txt and sample frames (8-bit grey PNG)."""

from __future__ import annotations

import dataclasses
import json
import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from flopshot.cameras.models import SOURCE_TEXTS, flag_name
from flopshot.cameras.probe.dual import together_text
from flopshot.cameras.probe.measure import MSMF_SELECTION_NOTE
from flopshot.cameras.probe.trigger import FRAMES_STOPPED_NOTE

RESULTS_FILE = "results.json"
SUMMARY_FILE = "summary.txt"


def to_jsonable(value: Any) -> Any:
    """Convert numpy values, dataclasses, tuples and paths for json. NaN becomes null."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return to_jsonable(dataclasses.asdict(value))
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [to_jsonable(v) for v in value]
    if isinstance(value, np.ndarray):
        return to_jsonable(value.tolist())
    if isinstance(value, np.generic):
        return to_jsonable(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, Path):
        return value.as_posix()
    return value


def write_json(path: Path, data: Any) -> None:
    text = json.dumps(to_jsonable(data), indent=2, ensure_ascii=False)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text + "\n")


def write_text(path: Path, text: str) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text if text.endswith("\n") else text + "\n")


def save_grey_png(folder: Path, name: str, grey: np.ndarray) -> str:
    """Save an 8-bit grey PNG. Returns the file name."""
    image = np.ascontiguousarray(grey)
    if image.ndim != 2:
        raise ValueError(f"grey image must have 2 dimensions, not {image.shape}")
    if image.dtype != np.uint8:
        image = np.clip(image, 0, 255).astype(np.uint8)
    file_name = f"{name}.png"
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise OSError(f"PNG encoding failed for {file_name}")
    (folder / file_name).write_bytes(encoded.tobytes())
    return file_name


def _fmt(value: Any, digits: int = 1, unit: str = "") -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.{digits}f}{unit}"
    return f"{value}{unit}"


def _mode_line(m: dict[str, Any]) -> str:
    mode = m.get("mode", {})
    stats = m.get("stats") or {}
    frame = m.get("frame") or {}
    shape = "x".join(str(s) for s in frame.get("shape", [])) or "-"
    requested = mode.get("label", "?")
    if "native_kind" in m:
        native = m.get("native") or {}
        requested += f" -> native {m.get('native_kind') or '-'}"
        if native.get("fourcc"):
            requested += f" ({native['fourcc']})"
    text = (
        f"    {requested:<26} {m.get('verdict', m.get('error', '?')):<10}"
        f" fps {_fmt(stats.get('fps'))}"
        f"  jitter {_fmt(stats.get('jitter_ms'), 2, ' ms')}"
        f"  max {_fmt(stats.get('interval_ms_max'), 1, ' ms')}"
        f"  lost {_fmt(stats.get('estimated_lost'))}"
        f"  frame {frame.get('kind', '-')} {shape}"
        f"  level {_fmt(m.get('mean_level'))}"
        f"  open {_fmt(m.get('open_s'), 1, ' s')}"
    )
    if m.get("empty_frames"):
        text += f"  empty frames {m['empty_frames']}"
    device_time = m.get("device_time")
    if device_time and device_time.get("usable"):
        text += f"  pos_msec jitter {_fmt(device_time.get('jitter_ms'), 2, ' ms')}"
    return text


def _opencv_reading(readback: dict[str, Any]) -> str:
    """The OpenCV reading of a control. CAP_MSMF gives the default: marked as such."""
    text = _fmt(readback.get("opencv"))
    if readback.get("opencv_meaningful") is False:
        text += " (default, not meaningful)"
    return text


def _device_lines(devices: list[dict[str, Any]]) -> list[str]:
    lines = ["Devices"]
    for d in devices:
        lines.append(f"  {d.get('label')}: {d.get('name')!r}")
        lines.append(f"    identity: {d.get('identity_kind')} = {d.get('identity')}")
        lines.append(
            f"    OpenCV index: MSMF {_fmt(d.get('msmf_index'))},"
            f" DSHOW {_fmt(d.get('dshow_index'))}"
        )
        lines.append(f"    instance: {d.get('instance_id')}")
        lines.append(f"    USB port: {d.get('usb_port')}  controller: {d.get('usb_controller')}")
        lines.append(
            f"    serial number: {d.get('serial') or 'none (identity depends on the port)'}"
        )
        for note in d.get("notes", []):
            lines.append(f"    note: {note}")
    return lines


def _backend_lines(name: str, b: dict[str, Any]) -> list[str]:
    lines = [f"  Backend {name} (index {b.get('index')})"]
    if b.get("skipped"):
        lines.append(f"    skipped: {b['skipped']}")
        return lines
    mapping = b.get("mapping")
    if mapping:
        lines.append(
            f"    index check: verified={mapping.get('verified')} changed={mapping.get('changed')}"
            f" {mapping.get('reason', '')}".rstrip()
        )
    lines.append("    Modes:")
    if name == "MSMF":
        lines.append(f"      note: {MSMF_SELECTION_NOTE}")
    lines.extend("  " + _mode_line(m) for m in b.get("modes", []))
    if b.get("formats"):
        lines.append("    Output formats (what OpenCV gives back):")
        for f in b["formats"]:
            frame = f.get("frame") or {}
            shape = "x".join(str(s) for s in frame.get("shape", [])) or "-"
            extra = ""
            if "max_channel_difference" in frame:
                extra = f" channel difference {frame['max_channel_difference']}"
            if "jpeg_components" in frame:
                extra = f" JPEG components {frame['jpeg_components']}"
            lines.append(
                f"      {f.get('mode', ''):<22} {f.get('experiment', ''):<20}"
                f" set {f.get('set_ok', '-')!s:<5}"
                f" frames {f.get('frames_received', 0)} -> {frame.get('kind', '-')} {shape}"
                f" {frame.get('dtype', '')}{extra} {f.get('error', '')}".rstrip()
            )
    eg = b.get("exposure_gain")
    if eg:
        if eg.get("opencv_readback_note"):
            lines.append(f"    note: {eg['opencv_readback_note']}")
        lines.append(f"    Exposure: {eg.get('exposure_check', {}).get('verdict')}")
        for s in eg.get("exposure", []):
            dev = s.get("readback", {}).get("device")
            lines.append(
                f"      set {s.get('set')} ok {s.get('ok')} -> level {_fmt(s.get('level'))}"
                f" fps {_fmt(s.get('fps'))} opencv {_opencv_reading(s.get('readback', {}))}"
                f" device {dev}"
            )
        lines.append(f"    Gain: {eg.get('gain_check', {}).get('verdict')}")
        for s in eg.get("gain", []):
            dev = s.get("readback", {}).get("device")
            lines.append(
                f"      set {s.get('set')} ok {s.get('ok')} -> level {_fmt(s.get('level'))}"
                f" opencv {_opencv_reading(s.get('readback', {}))} device {dev}"
            )
    trig = b.get("trigger")
    if trig:
        lines.append(
            "    Trigger check: frames stopped with the trigger flag: "
            f"{_yes_no(trig.get('frames_stopped'))} ({FRAMES_STOPPED_NOTE})"
            f" stream resumed={trig.get('stream_resumed')} {trig.get('error', '')}".rstrip()
        )
        meaning = trig.get("focus_meaning")
        if meaning:
            source = meaning.get("source", "")
            lines.append(
                f"      trigger flag: Focus {meaning.get('trigger')}"
                f" (stream flag: Focus {meaning.get('stream')}, from"
                f" {SOURCE_TEXTS.get(source, source)})"
            )
        for a in trig.get("attempts", []):
            w = a.get("watch", {})
            lines.append(
                f"      {a.get('method')}: {a.get('call', '')} ok={a.get('ok')}"
                f" set {_fmt(a.get('set_ms'), 1, ' ms')}"
                f" frames after {w.get('frames')} last at {_fmt(w.get('last_frame_ms'), 0, ' ms')}"
                f" empty frames {w.get('empty_frames', 0)} stopped={w.get('stopped')}"
            )
        resume = trig.get("resume", {})
        lines.append(
            "      back to stream mode: first frame after"
            f" {_fmt(resume.get('first_frame_ms'), 0, ' ms')}"
        )
        if trig.get("reopen"):
            lines.append(f"      reopen: {trig['reopen'].get('verdict')}")
    for err in b.get("errors", []):
        lines.append(f"    ERROR: {err}")
    return lines


def _flag_text(flags: Any) -> str:
    return flag_name(flags) if isinstance(flags, int) else "-"


def _yes_no(value: Any) -> str:
    if value is None:
        return "not known"
    return "yes" if value else "no"


def _focus_lines(cam: dict[str, Any]) -> list[str]:
    """The meaning of the Focus flag of the camera: from the table, measured, or not known."""
    meaning = cam.get("focus_meaning")
    lines = []
    if meaning:
        proven = "" if meaning.get("trigger_proven") else " (trigger mode not proven)"
        lines.append(
            f"  Focus flag: stream mode = {meaning.get('stream')}, trigger mode = "
            f"{meaning.get('trigger')}, from "
            f"{SOURCE_TEXTS.get(meaning.get('source', ''), meaning.get('source'))}{proven}"
        )
    else:
        lines.append("  Focus flag: meaning not known (the probe did not change the flag)")
    measured = cam.get("focus_measurement")
    if measured:
        for step in measured.get("flags", []):
            w = step.get("watch", {})
            lines.append(
                f"    measured: Focus {step.get('flag')}: frames {w.get('frames')}"
                f" empty frames {w.get('empty_frames', 0)} in {w.get('seconds')} s"
            )
    return lines


def summary_text(results: dict[str, Any]) -> str:
    env = results.get("environment", {})
    lines = [
        "FlopShot camera probe",
        f"Started (UTC): {results.get('started_utc')}"
        f"  duration {_fmt(results.get('duration_s'), 0, ' s')}",
        f"Result: {results.get('status')}",
    ]
    lines.extend(f"  {line}" for line in env.get("report", "").splitlines())
    lines.append(f"  OpenCV {env.get('opencv')}  numpy {env.get('numpy')}")
    lines.append(f"  Settings: {results.get('arguments')}")
    lines.append("")
    lines.extend(_device_lines(results.get("devices", [])))
    for err in results.get("enumeration", {}).get("errors", []):
        lines.append(f"  enumeration error: {err}")
    for cam in results.get("cameras", []):
        lines.append("")
        lines.append(f"{cam.get('label')} ({cam.get('device', {}).get('name')})")
        cmp_ = cam.get("native_modes_vs_datasheet")
        if cam.get("native_modes") is not None:
            lines.append(f"  Native modes reported: {len(cam['native_modes'])}")
        if cmp_:
            for key, items in cmp_.items():
                if items:
                    lines.append(f"  {key.replace('_', ' ')}: {'; '.join(items)}")
        for note in cam.get("notes", []):
            lines.append(f"  note: {note}")
        lines.extend(_focus_lines(cam))
        for name, b in cam.get("backends", {}).items():
            lines.extend(_backend_lines(name, b))
        lines.append(f"  Restore at the end: {cam.get('restore')}")
        final = (cam.get("controls_after") or {}).get("focus")
        if final:
            lines.append(
                f"  Focus at the end: value {final.get('value')}"
                f" flag {_flag_text(final.get('flags'))}"
            )
        for err in cam.get("errors", []):
            lines.append(f"  ERROR: {err}")
    if results.get("dual"):
        lines.append("")
        lines.append("Two cameras at the same time")
        for d in results["dual"]:
            parts = [
                f"{label} {_fmt((c.get('stats') or {}).get('fps'))} fps"
                f" ({c.get('verdict', c.get('error'))})"
                for label, c in d.get("cameras", {}).items()
            ]
            if d.get("error"):
                parts.append(f"ERROR {d['error']}")
            lines.append(
                f"  {d.get('backend')} {d.get('mode', {}).get('label')}: {', '.join(parts)}"
            )
        controllers = {d.get("label"): d.get("usb_controller") for d in results.get("devices", [])}
        backends = dict.fromkeys(d.get("backend") for d in results["dual"])
        for backend in backends:
            lines.extend(f"  {t}" for t in together_text(results["dual"], backend, controllers))
    if results.get("final_restore"):
        lines.append("")
        lines.append("Final restore (stream mode = the stream flag of the camera model)")
        for label, r in results["final_restore"].items():
            changed = [a.get("control", a.get("property")) for a in r.get("actions", [])]
            if r.get("focus_flag") is None:
                focus = "Focus not known (no device access)"
            else:
                focus = f"Focus {r['focus_flag']} stream mode={_yes_no(r.get('focus_stream'))}"
            lines.append(f"  {label}: {focus} changed={changed} {r.get('error', '')}".rstrip())
    if results.get("files"):
        lines.append("")
        lines.append("Sample frames: " + ", ".join(results["files"]))
    if results.get("frame_note"):
        lines.append(f"Note: {results['frame_note']}")
    for err in results.get("errors", []):
        lines.append(f"ERROR: {err}")
    return "\n".join(lines)
