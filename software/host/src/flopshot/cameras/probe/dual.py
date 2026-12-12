"""Two cameras at the same time: the frame rate of each (USB 2.0 bandwidth).

The sequence for each mode: open camera A, request the mode, open camera B, request the
mode, then read both in parallel. Measured with two 0C45:636D cameras on one USB 2.0
controller (11 December 2026, DSHOW): when camera A streams in 1280x800 (MJPG 120, 60 or
30 fps, or YUY2 10 fps), 1280x720 MJPG, 800x600 MJPG, 640x400 YUY2 30 fps, or its open
mode (YUY2 640x480), camera B does not open. In MJPG 640x400 120 fps both give 120 fps. The
other sequence, both cameras first in MJPG 640x400 and then each changed to the target
mode, does not help: camera B stops when it changes (its set of the frame rate gives
False, its frame size reads -1). The probable cause is the USB bandwidth that each camera
reserves. `largest_together` finds the largest mode in which both cameras give frames.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from flopshot.cameras.opencv_capture import Opener
from flopshot.cameras.probe.measure import (
    Collected,
    OpenCamera,
    actual_size,
    apply_mode,
    collect,
    readback,
    summary_of,
    verdict,
)
from flopshot.cameras.probe.modes import Mode

DualPrepare = Callable[[str, OpenCamera], dict[str, Any]]


def dual_test(
    opener: Opener,
    cameras: list[tuple[str, int]],
    backend: str,
    mode: Mode,
    seconds: float,
    prepare: DualPrepare | None = None,
) -> dict[str, Any]:
    """Open all `cameras` (label, index) in `mode` and read them in parallel."""
    result: dict[str, Any] = {"backend": backend, "mode": mode.to_dict(), "cameras": {}}
    opened: list[tuple[str, OpenCamera]] = []
    try:
        for label, index in cameras:
            cam = OpenCamera(opener, index, backend)
            opened.append((label, cam))
            entry: dict[str, Any] = {"index": index, "open_s": cam.open_s}
            result["cameras"][label] = entry
            if not cam.opened:
                others = [other for other, c in opened if c.opened and other != label]
                entry["error"] = "the camera did not open" + (
                    f" while {', '.join(others)} streams (probably the USB bandwidth)"
                    if others
                    else ""
                )
                continue
            entry["set"] = apply_mode(cam.cap, backend, mode)
            entry["readback"] = readback(cam.cap)
            if prepare is not None:
                entry["prepare"] = prepare(label, cam)
        collected: dict[str, Collected] = {}
        starts: dict[str, int] = {}

        def work(label: str, cam: OpenCamera) -> None:
            assert cam.reader is not None
            starts[label] = time.perf_counter_ns()
            collected[label] = collect(cam.reader, seconds)

        threads = [
            threading.Thread(target=work, args=(label, cam), daemon=True)
            for label, cam in opened
            if cam.opened and cam.reader is not None
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(seconds + 30)
        for label, _cam in opened:
            entry = result["cameras"][label]
            if label not in collected:
                continue
            size = actual_size(entry.get("readback", {}), mode)
            summary, _ = summary_of(collected[label], starts[label], size)
            entry.update(summary)
            entry["verdict"] = verdict(entry, mode)
    finally:
        for label, cam in opened:
            result["cameras"][label]["close"] = cam.close()
    fps = [c.get("stats", {}).get("fps") for c in result["cameras"].values()]
    result["total_fps"] = round(sum(f for f in fps if f), 3)
    result["all_give_frames"] = len(fps) >= 2 and all(fps)
    return result


def largest_together(results: list[dict[str, Any]], backend: str) -> dict[str, Any] | None:
    """The largest mode (frame size, then frame rate) in which all cameras gave frames."""
    best: dict[str, Any] | None = None
    best_key: tuple[int, float] | None = None
    for r in results:
        if r.get("backend") != backend or not r.get("all_give_frames"):
            continue
        mode = r.get("mode", {})
        key = (int(mode.get("width", 0)) * int(mode.get("height", 0)), float(r["total_fps"]))
        if best_key is None or key > best_key:
            best_key = key
            best = {
                "mode": mode.get("label"),
                "width": mode.get("width"),
                "height": mode.get("height"),
                "fps": {
                    label: (c.get("stats") or {}).get("fps")
                    for label, c in r.get("cameras", {}).items()
                },
            }
    return best


def together_text(
    results: list[dict[str, Any]], backend: str, controllers: dict[str, str | None]
) -> list[str]:
    """The result in plain words, for the summary."""
    tried = [r for r in results if r.get("backend") == backend and "cameras" in r]
    if not tried:
        return []
    best = largest_together(tried, backend)
    full_ok = any(
        r.get("all_give_frames")
        and (r.get("mode", {}).get("width"), r.get("mode", {}).get("height")) == (1280, 800)
        for r in tried
    )
    lines = []
    if best is None:
        lines.append(f"{backend}: no mode of the list gives frames from both cameras together.")
    else:
        rates = ", ".join(f"{label} {fps} fps" for label, fps in best["fps"].items())
        lines.append(
            f"{backend}: largest mode with frames from both cameras: {best['mode']} ({rates})."
        )
    if not full_ok:
        known = {c for c in controllers.values() if c}
        same = len(known) == 1 and len(controllers) >= 2 and None not in controllers.values()
        where = (
            "Both cameras are on the same USB host controller. "
            if same
            else "The USB controller of each camera is in the device list above. "
        )
        lines.append(
            "1280x800 is not possible with both cameras at the same time: the second camera "
            "does not open or gives no frames. The probable cause is the USB bandwidth that the "
            f"first camera reserves. {where}Connect the cameras to separate USB host "
            "controllers (not only separate ports of one hub or controller), or use a smaller "
            "mode."
        )
    return lines
