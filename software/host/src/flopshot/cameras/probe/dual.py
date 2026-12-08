"""Two cameras at the same time: the frame rate of each (USB 2.0 bandwidth)."""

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
                entry["error"] = "the camera did not open"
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
    return result
