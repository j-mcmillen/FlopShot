"""Open a camera in one mode, and measure the frame rate and what OpenCV gives back."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from flopshot.cameras.opencv_capture import (
    BACKENDS,
    PROP_CONVERT_RGB,
    PROP_FORMAT,
    PROP_FOURCC,
    PROP_FPS,
    PROP_FRAME_HEIGHT,
    PROP_FRAME_WIDTH,
    STREAM_PROPERTIES,
    Opener,
    VideoCaptureLike,
    fourcc_code,
    fourcc_text,
)
from flopshot.cameras.probe.frames import analyse, checksum, mean_level
from flopshot.cameras.probe.modes import Mode
from flopshot.cameras.probe.reader import TimedReader, is_empty_read
from flopshot.cameras.probe.stats import device_time_stats, interval_stats

WARMUP_S = 0.5
READ_TIMEOUT_S = 2.5
FIRST_FRAME_TIMEOUT_S = 6.0
MAX_CONSECUTIVE_FAILURES = 5

# The output format experiments: (name, property, value).
# CAP_MSMF selects its output format with a FOURCC, through CAP_PROP_FORMAT or
# CAP_PROP_FOURCC (cap_msmf.cpp, CV_CAP_MODE_*): "BGR3" (the default), "RGB3", "GREY",
# "YUYV". Other values give False. CAP_DSHOW does not use CAP_PROP_FORMAT (False).
# -1 is a negative control: no backend accepts it, so its set_ok must be False.
FORMAT_EXPERIMENTS: tuple[tuple[str, int | None, float | None], ...] = (
    ("default", None, None),
    ("convert_rgb_0", PROP_CONVERT_RGB, 0),
    ("format_grey", PROP_FORMAT, fourcc_code("GREY")),
    ("format_yuyv", PROP_FORMAT, fourcc_code("YUYV")),
    ("negative_control_-1", PROP_FORMAT, -1),
)


class OpenCamera:
    """An open capture and its timed reader. Use it in a `with` block."""

    def __init__(self, opener: Opener, index: int, backend: str) -> None:
        self.index = index
        self.backend = backend
        t0 = time.perf_counter()
        self.cap: VideoCaptureLike = opener(index, BACKENDS[backend])
        self.opened = bool(self.cap.isOpened())
        self.open_s = round(time.perf_counter() - t0, 3)
        self.reader = TimedReader(self.cap) if self.opened else None
        self.close_info: dict[str, Any] = {}

    def __enter__(self) -> OpenCamera:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> dict[str, Any]:
        if self.close_info:
            return self.close_info
        stuck = self.reader is not None and not self.reader.close(timeout_s=READ_TIMEOUT_S)
        if stuck:
            # Do not release a capture while read() still runs in the reader thread.
            self.close_info = {"released": False, "reason": "read() still waits"}
        else:
            self.cap.release()
            self.close_info = {"released": True}
        return self.close_info


def apply_mode(cap: VideoCaptureLike, backend: str, mode: Mode) -> list[dict[str, Any]]:
    """Request a mode. The order of the properties depends on the backend.

    CAP_DSHOW: the frame rate first, because a change of the frame rate restarts the
    device with the default format. Then width, height and FOURCC (cap_dshow.cpp).
    CAP_MSMF: FOURCC, width, height, frame rate. For CAP_MSMF, CAP_PROP_FOURCC selects the
    output format (BGR3, RGB3, GREY, YUYV), not the native format: a native FOURCC such as
    MJPG or YUY2 gives False and changes nothing. The probe sends it and records the
    answer. CAP_MSMF selects the native format by the nearest size and then the nearest
    frame rate only; a tie goes to the first media type of the camera (cap_msmf.cpp,
    findBestVideoFormat, VideoIsBetterThan). See `native_format`.
    """
    code = fourcc_code(mode.fourcc)
    if backend == "DSHOW":
        order = [
            ("fps", PROP_FPS, mode.fps),
            ("frame_width", PROP_FRAME_WIDTH, mode.width),
            ("frame_height", PROP_FRAME_HEIGHT, mode.height),
            ("fourcc", PROP_FOURCC, code),
        ]
    else:
        order = [
            ("fourcc", PROP_FOURCC, code),
            ("frame_width", PROP_FRAME_WIDTH, mode.width),
            ("frame_height", PROP_FRAME_HEIGHT, mode.height),
            ("fps", PROP_FPS, mode.fps),
        ]
    steps = []
    for name, prop, value in order:
        t0 = time.perf_counter()
        ok = bool(cap.set(prop, float(value)))
        steps.append(
            {
                "property": name,
                "value": value,
                "ok": ok,
                "ms": round((time.perf_counter() - t0) * 1000, 1),
            }
        )
    return steps


def readback(cap: VideoCaptureLike) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for name, prop in STREAM_PROPERTIES.items():
        try:
            value = float(cap.get(prop))
        except Exception as exc:  # recorded in the report
            values[name] = f"error: {exc}"
            continue
        values[name] = fourcc_text(value) if name == "fourcc" else value
    return values


@dataclass
class Collected:
    times_ns: list[int] = field(default_factory=list)
    device_ms: list[float | None] = field(default_factory=list)
    levels: list[float] = field(default_factory=list)
    read_failures: int = 0
    empty_frames: int = 0  # empty reads of CAP_DSHOW (reader.py is_empty_read): not frames
    timeouts: int = 0
    duplicates: int = 0
    stalled: bool = False
    first_frame_ns: int | None = None
    last_frame: np.ndarray | None = None
    errors: list[str] = field(default_factory=list)


def collect(
    reader: TimedReader,
    seconds: float,
    warmup_s: float | None = None,
    timeout_s: float = READ_TIMEOUT_S,
    first_timeout_s: float = FIRST_FRAME_TIMEOUT_S,
    with_levels: bool = False,
    size: tuple[int, int] = (0, 0),
    clock: Callable[[], int] = time.perf_counter_ns,
) -> Collected:
    """Read frames for `seconds` after a warm-up. Stops early if the frames stop.

    An empty read (reader.py `is_empty_read`) is not a frame: it counts in `empty_frames`
    and, like a failed read, toward the stop after MAX_CONSECUTIVE_FAILURES in a row.
    """
    warmup_s = WARMUP_S if warmup_s is None else warmup_s
    out = Collected()
    start = clock()
    previous: int | None = None
    consecutive = 0
    while True:
        now = clock()
        if out.first_frame_ns is None:
            if now - start > first_timeout_s * 1e9:
                out.stalled = True
                break
        elif now - out.first_frame_ns > (warmup_s + seconds) * 1e9:
            break
        event = reader.read(timeout_s if out.first_frame_ns is not None else first_timeout_s)
        if event is None:
            out.timeouts += 1
            out.stalled = True
            break
        empty = is_empty_read(event)
        if not event.ok or empty:
            if empty:
                out.empty_frames += 1
            else:
                out.read_failures += 1
                if event.error and len(out.errors) < 5:
                    out.errors.append(event.error)
            consecutive += 1
            if consecutive >= MAX_CONSECUTIVE_FAILURES:
                out.stalled = True
                break
            continue
        consecutive = 0
        if out.first_frame_ns is None:
            out.first_frame_ns = event.t_ns
        if event.t_ns - out.first_frame_ns < warmup_s * 1e9 or event.frame is None:
            continue
        value = checksum(event.frame)
        if value == previous:
            out.duplicates += 1
        previous = value
        out.times_ns.append(event.t_ns)
        out.device_ms.append(event.device_ms)
        out.last_frame = event.frame
        if with_levels:
            _, grey = analyse(event.frame, *size)
            level = mean_level(grey)
            if level is not None:
                out.levels.append(level)
    return out


def actual_size(values: dict[str, Any], mode: Mode) -> tuple[int, int]:
    width, height = values.get("frame_width"), values.get("frame_height")
    if isinstance(width, float) and isinstance(height, float) and width > 0 and height > 0:
        return int(width), int(height)
    return mode.width, mode.height


def summary_of(
    col: Collected, start_ns: int, size: tuple[int, int]
) -> tuple[dict, np.ndarray | None]:
    info, grey = analyse(col.last_frame, *size)
    result: dict[str, Any] = {
        "first_frame_s": None
        if col.first_frame_ns is None
        else round((col.first_frame_ns - start_ns) / 1e9, 3),
        "frame": info,
        "stats": interval_stats(col.times_ns),
        "device_time": device_time_stats(col.times_ns, col.device_ms),
        "read_failures": col.read_failures,
        "empty_frames": col.empty_frames,
        "timeouts": col.timeouts,
        "repeated_frames": col.duplicates,
        "stalled": col.stalled,
        "mean_level": mean_level(grey),
    }
    if col.errors:
        result["errors"] = col.errors
    return result, grey


Prepare = Callable[[OpenCamera], dict[str, Any]]

MSMF_SELECTION_NOTE = (
    "CAP_MSMF selects the native format by size and frame rate only, not by FOURCC: "
    "'native' is the format that the camera sent."
)


def native_format(cam: OpenCamera, size: tuple[int, int]) -> dict[str, Any]:
    """CAP_MSMF: which native format the camera sends in the current mode.

    Set CAP_PROP_CONVERT_RGB 0 and read one frame: CAP_MSMF then gives the native data as
    one row of bytes (JPEG data for MJPG, packed bytes for YUY2) and CAP_PROP_FOURCC gives
    the native subtype. Use this after the measurement: the change restarts the stream.
    """
    out: dict[str, Any] = {}
    if cam.reader is None or cam.reader.pending:
        out["kind"] = None
        out["error"] = "a read still waits: not checked"
        return out
    try:
        out["set_ok"] = bool(cam.cap.set(PROP_CONVERT_RGB, 0.0))
        out["fourcc"] = fourcc_text(float(cam.cap.get(PROP_FOURCC)))
    except Exception as exc:  # recorded in the report
        out["kind"] = None
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out
    event = cam.reader.read(FIRST_FRAME_TIMEOUT_S)
    if event is None or not event.ok or event.frame is None:
        out["kind"] = None
        out["error"] = "no frame" if event is None or not event.error else event.error
        return out
    info, _ = analyse(event.frame, *size)
    out["kind"] = info.get("kind")
    out["bytes"] = info.get("bytes")
    return out


def measure_mode(
    opener: Opener,
    index: int,
    backend: str,
    mode: Mode,
    seconds: float,
    prepare: Prepare | None = None,
) -> tuple[dict[str, Any], np.ndarray | None]:
    """Open, request the mode, measure. Returns the result and a grey sample frame."""
    result: dict[str, Any] = {"mode": mode.to_dict(), "backend": backend, "index": index}
    grey = None
    with OpenCamera(opener, index, backend) as cam:
        result["open_s"] = cam.open_s
        if not cam.opened or cam.reader is None:
            result["error"] = "the camera did not open"
            return result, None
        result["set"] = apply_mode(cam.cap, backend, mode)
        result["readback"] = readback(cam.cap)
        if prepare is not None:
            result["prepare"] = prepare(cam)
        size = actual_size(result["readback"], mode)
        start = time.perf_counter_ns()
        col = collect(cam.reader, seconds)
        summary, grey = summary_of(col, start, size)
        result.update(summary)
        result["verdict"] = verdict(result, mode)
        if backend == "MSMF":
            if result["verdict"] == "no-frames":
                native = {"kind": None, "error": "no frames in this mode: not checked"}
            else:
                native = native_format(cam, size)
            result["native"] = native
            result["native_kind"] = native.get("kind")
    result["close"] = cam.close_info
    return result, grey


def verdict(result: dict[str, Any], mode: Mode) -> str:
    """One word: ok, slow, wrong-size, no-frames."""
    stats = result.get("stats") or {}
    fps = stats.get("fps")
    if not fps:
        return "no-frames"
    if result.get("frame", {}).get("size_matches") is False:
        return "wrong-size"
    if fps < 0.9 * mode.fps:
        return "slow"
    return "ok"


def format_experiment(
    opener: Opener,
    index: int,
    backend: str,
    mode: Mode,
    name: str,
    prop: int | None,
    value: float | None,
    frames: int = 5,
) -> dict[str, Any]:
    """Open in `mode`, set one output property, and describe the frame that comes back."""
    result: dict[str, Any] = {"experiment": name, "mode": mode.label, "backend": backend}
    with OpenCamera(opener, index, backend) as cam:
        if not cam.opened or cam.reader is None:
            result["error"] = "the camera did not open"
            return result
        apply_mode(cam.cap, backend, mode)
        if prop is not None and value is not None:
            result["set_ok"] = bool(cam.cap.set(prop, float(value)))
        result["readback"] = readback(cam.cap)
        size = actual_size(result["readback"], mode)
        received = 0
        last = None
        for _ in range(frames * 3):
            event = cam.reader.read(READ_TIMEOUT_S)
            if event is None:
                result["stalled"] = True
                break
            if is_empty_read(event):
                result["empty_frames"] = result.get("empty_frames", 0) + 1
            elif event.ok and event.frame is not None:
                received += 1
                last = event.frame
                if received >= frames:
                    break
        result["frames_received"] = received
        info, grey = analyse(last, *size)
        result["frame"] = info
        result["mean_level"] = mean_level(grey)
    result["close"] = cam.close_info
    return result
