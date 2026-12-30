"""Bench check of the compiled reader of the stream cameras (issue #603). It opens real cameras.

    python -m flopshot.cameras.capture_check --list
    python -m flopshot.cameras.capture_check --link "<link>" --link "<link>" --seconds 20

``--list`` shows the cameras and their links and opens none of them. A check reads each camera of
``--link`` in a thread and prints the frames, the lost frames, the times, the processor time of
this process and the time of the stop. It changes no camera setting and writes no file. Close the
app first: a camera streams for only one program.
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from dataclasses import dataclass, field

import numpy as np

from flopshot.cameras import capture_lib
from flopshot.cameras.capture_source import (
    CONTROL_NAMES,
    CaptureSource,
    CaptureSourceError,
    Sample,
)

#: The frames on each side of a mark that give the size of the gap.
_SIDE = 60
#: The shortest part without a mark that gives the time from one frame to the next.
_PART = 200


@dataclass
class Rows:
    """The numbers of the frames of one camera."""

    arrival_ns: list[int] = field(default_factory=list)
    stamp_ns: list[int] = field(default_factory=list)
    size: list[int] = field(default_factory=list)
    marks: list[int] = field(default_factory=list)
    damaged: int = 0
    error: str = ""

    def add(self, sample: Sample) -> None:
        if sample.discontinuity:
            self.marks.append(len(self.size))
        self.arrival_ns.append(sample.arrival_ns)
        self.stamp_ns.append(sample.stamp_ns)
        self.size.append(len(sample.data))
        self.damaged += not (
            sample.data.startswith(b"\xff\xd8") and sample.data.endswith(b"\xff\xd9")
        )


def lost_at_marks(stamp_ns: np.ndarray, marks: list[int]) -> tuple[float, list[int]] | None:
    """The time from one frame to the next (ns), and the number of the lost frames before each
    mark. The mark of the first frame does not count. None: no part without a mark is sufficiently
    long. The sample times are in blocks of 16 ms, thus the median of many frames decides."""
    marks = [m for m in marks if m > 0]
    index = np.arange(stamp_ns.size)
    ends = [0, *marks, stamp_ns.size]
    first, last = max(zip(ends, ends[1:], strict=False), key=lambda part: part[1] - part[0])
    if last - first < _PART:
        return None
    times = (stamp_ns - stamp_ns[0]).astype(np.float64)
    period = float(np.polyfit(index[first:last], times[first:last], 1)[0])
    rest = times - period * index
    lost = [
        round(
            float(np.median(rest[m : m + _SIDE]) - np.median(rest[max(0, m - _SIDE) : m])) / period
        )
        for m in marks
    ]
    return period, lost


def report(name: str, rows: Rows, received: int, dropped: int) -> list[str]:
    """The text about one camera."""
    count = len(rows.size)
    out = [f"{name}: {count} frames read, {received} received, {dropped} dropped by the queue"]
    if rows.error:
        out.append(f"  ERROR {rows.error}")
    if count < 2:
        return out
    arrival, stamp = np.array(rows.arrival_ns), np.array(rows.stamp_ns)
    size = np.array(rows.size)
    found = lost_at_marks(stamp, rows.marks)
    if found is None:
        out.append(f"  marks of lost frames: {len(rows.marks)}, too few frames to count them")
    else:
        period, lost = found
        out.append(
            f"  {1e9 / period:.3f} frames/s; lost {sum(lost)} frames at {len(lost)} marks "
            f"{lost[:20]}"
        )
    delay = (arrival - stamp) / 1e6
    out += [
        f"  largest gap: sample times {np.diff(stamp).max() / 1e6:.1f} ms, "
        f"arrivals {np.diff(arrival).max() / 1e6:.1f} ms",
        f"  arrival after the sample time: median {np.median(delay):.1f} ms, "
        f"largest {delay.max():.1f} ms",
        f"  size: {size.min()} to {size.max()} bytes, median {np.median(size):.0f}; "
        f"{rows.damaged} frames without the start or the end of a JPEG",
    ]
    return out


def _read(source: CaptureSource, rows: Rows, stop: threading.Event) -> None:
    try:
        while not stop.is_set():
            sample = source.read(0.5)
            if sample is not None:
                rows.add(sample)
    except CaptureSourceError as exc:
        rows.error = str(exc)


def _show_controls(source: CaptureSource) -> None:
    for name in CONTROL_NAMES:
        try:
            print(f"  {name}: {source.get_control(name)}")
        except CaptureSourceError as exc:
            print(f"  {exc}")


def check(args: argparse.Namespace) -> int:
    sources: list[CaptureSource] = []
    try:
        for number, link in enumerate(args.link):
            start = time.perf_counter()
            source = capture_lib.open_source(
                *(link, args.width, args.height, args.rate), frames=args.frames, mmcss=args.mmcss
            )
            sources.append(source)
            print(f"camera {number}: open after {(time.perf_counter() - start) * 1000:.0f} ms")
            if args.controls:
                _show_controls(source)
        rows = [Rows() for _ in sources]
        stop = threading.Event()
        threads = [
            threading.Thread(target=_read, args=(s, r, stop), daemon=True)
            for s, r in zip(sources, rows, strict=True)
        ]
        wall, used = time.perf_counter(), time.process_time()
        for thread in threads:
            thread.start()
        time.sleep(args.seconds)
        wall, used = time.perf_counter() - wall, time.process_time() - used
        stop.set()
        for thread in threads:
            thread.join(2.0)
        for number, (source, row) in enumerate(zip(sources, rows, strict=True)):
            stats = source.stats()
            print("\n".join(report(f"camera {number}", row, stats.received, stats.dropped)))
        print(f"processor: {100 * used / wall:.1f} % of one processor in {wall:.1f} s")
    except CaptureSourceError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 1
    finally:
        for number, source in enumerate(sources):
            start = time.perf_counter()
            source.close()
            print(f"camera {number}: stop after {(time.perf_counter() - start) * 1000:.0f} ms")
    return 1 if any(r.error or not r.size for r in rows) else 0


def _list_cameras() -> int:
    from flopshot.cameras.windows import mf

    for device in mf.list_devices():
        print(f"{device.index}: {device.name}\n   {device.symbolic_link}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="python -m flopshot.cameras.capture_check",
        description="Read stream cameras with the compiled reader and show the loss and the times.",
    )
    p.add_argument("--list", action="store_true", help="show the cameras and their links")
    p.add_argument("--link", action="append", default=[], help="the link of a camera (repeat it)")
    p.add_argument("--seconds", type=float, default=20.0, help="time of the check (default 20)")
    p.add_argument("--width", type=int, default=1280)
    p.add_argument("--height", type=int, default=800)
    p.add_argument("--rate", type=float, default=120.0, help="frames each second (default 120)")
    p.add_argument(
        "--frames", type=int, default=capture_lib.QUEUE_FRAMES, help="the size of the queue"
    )
    p.add_argument("--mmcss", action="store_true", help='scheduler class "Capture" (not measured)')
    p.add_argument("--controls", action="store_true", help="show the camera controls also")
    args = p.parse_args(argv)
    if args.list:
        return _list_cameras()
    print(f"reader: {capture_lib.library_state().text}")
    if not args.link:
        p.error("give --link or --list")
    return check(args)


if __name__ == "__main__":
    sys.exit(main())
