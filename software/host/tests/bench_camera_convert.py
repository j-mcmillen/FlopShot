"""Time of the conversion of a camera frame, old and new path (issue #368; not a test: run it
by hand). It does not open a camera.

    uv run python tests/bench_camera_convert.py [--frames N] [--npy FILE] [--kinds K,K]

The old path makes two copies of each grey frame: ``from_opencv`` copies the plane, then
``rotate_converted`` copies it again for the turn by 180 degrees. The new path gives the
rotation to ``from_opencv``: one copy does the two operations (as ``OpenCvLayer._frame_of``).

Frames: synthetic frames of the real size and format (1280 x 800; the BGR frame that DirectShow
gives for the YUY2 stream mode is the usual one), mostly dark with noise, in a pool of 8
different frames (a new frame is not in the cache of the processor). With ``--npy FILE``, the
frames come from a NumPy file: one frame or a stack of frames (first axis), in the layout of
cv2.VideoCapture.read() (for example ``(800, 1280, 3)`` BGR or ``(N, 800, 1280, 3)``).

The output gives the median and the 95th percentile of the time of each frame, in ms, for
rotation 0 and 180. The test ``test_camera_convert_one_copy.py`` uses ``old_path``,
``new_path`` and ``sample_frames`` of this module.
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np

from flopshot.cameras.payload import Converted, from_opencv
from flopshot.cameras.rotation import rotate_converted

WIDTH = 1280
HEIGHT = 800
POOL = 8

#: name -> (frame, width, height, native FOURCC, converter)
Sample = tuple[np.ndarray, int, int, str | None, str]


def old_path(
    frame: np.ndarray, width: int, height: int, fourcc: str | None, converter: str, rotation: int
) -> Converted:
    """The path before issue #368: the conversion, then the rotation (two copies)."""
    return rotate_converted(from_opencv(frame, width, height, fourcc, converter), rotation)


def new_path(
    frame: np.ndarray, width: int, height: int, fourcc: str | None, converter: str, rotation: int
) -> Converted:
    """The path of the layer after issue #368 (``OpenCvLayer._frame_of``)."""
    converted = from_opencv(frame, width, height, fourcc, converter, rotation)
    if converted.encoding != "png-gray8":
        converted = rotate_converted(converted, rotation)
    return converted


def _scene(rng: np.random.Generator, width: int, height: int) -> np.ndarray:
    """A mostly dark grey image with noise and one bright disc (a ball under a flash)."""
    grey = rng.integers(0, 24, size=(height, width), dtype=np.uint8)
    cv2.circle(grey, (width // 3, height // 2), max(4, height // 40), 220, -1)
    return grey


def sample_frames(
    width: int = WIDTH, height: int = HEIGHT, seed: int = 368
) -> dict[str, list[Sample]]:
    """A pool of frames for each layout that ``from_opencv`` accepts."""
    rng = np.random.default_rng(seed)
    out: dict[str, list[Sample]] = {}
    pixels = width * height
    for _ in range(POOL):
        grey = _scene(rng, width, height)
        colour = rng.integers(0, 256, size=(height, width, 3), dtype=np.uint8)
        bgr_grey = cv2.merge([grey, grey, grey])
        bgra = cv2.cvtColor(colour, cv2.COLOR_BGR2BGRA)
        yuyv = np.empty((height, width, 2), dtype=np.uint8)
        yuyv[:, :, 0] = grey
        yuyv[:, :, 1] = 128
        nv12 = np.full(pixels * 3 // 2, 128, dtype=np.uint8)
        nv12[:pixels] = grey.reshape(-1)
        ok, jpeg = cv2.imencode(".jpg", grey)
        assert ok
        kinds: dict[str, Sample] = {
            # DirectShow, YUY2 stream mode: BGR with equal channels (green channel path).
            "bgr-grey": (bgr_grey, width, height, "YUY2", "DirectShow"),
            # BGR with colour (cvtColor path).
            "bgr-colour": (colour, width, height, "YUY2", "DirectShow"),
            "bgra": (bgra, width, height, "MJPG", "OpenCV"),
            "grey-2d": (grey.copy(), width, height, "GREY", "DirectShow"),
            "yuy2-2ch": (yuyv, width, height, "YUY2", "OpenCV"),
            # Raw frames (CAP_PROP_CONVERT_RGB 0): one row of bytes.
            "raw-yuy2": (yuyv.reshape(1, -1), width, height, "YUY2", "OpenCV"),
            "raw-grey": (grey.reshape(-1).copy(), width, height, "GREY", "OpenCV"),
            "raw-nv12": (nv12.reshape(1, -1), width, height, "NV12", "OpenCV"),
            "raw-mjpg": (jpeg.reshape(1, -1), width, height, "MJPG", "OpenCV"),
        }
        for name, sample in kinds.items():
            out.setdefault(name, []).append(sample)
    return out


def npy_frames(path: Path) -> list[Sample]:
    """Frames from a NumPy file: one frame, or a stack of frames on the first axis."""
    data = np.load(path)
    if data.dtype != np.uint8:
        raise SystemExit(f"{path}: data type {data.dtype}, uint8 is necessary")
    if data.ndim == 4 or (data.ndim == 3 and data.shape[-1] not in (2, 3, 4)):
        stack = data  # (N, H, W, C) or (N, H, W) grey frames
    else:
        stack = data[None]  # one frame
    frames: list[Sample] = []
    for frame in stack:
        frame = np.ascontiguousarray(frame)
        height, width = frame.shape[:2]
        fourcc = "GREY" if frame.ndim == 2 else "YUY2"
        frames.append((frame, width, height, fourcc, "DirectShow"))
    return frames


def _times_ms(
    path: Callable[..., Converted], frames: list[Sample], rotation: int, count: int
) -> np.ndarray:
    out = np.empty(count)
    clock = time.perf_counter_ns
    for i in range(count):
        frame, width, height, fourcc, converter = frames[i % len(frames)]
        t0 = clock()
        path(frame, width, height, fourcc, converter, rotation)
        out[i] = (clock() - t0) / 1e6
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--frames", type=int, default=1000, help="frames for each time (1000)")
    parser.add_argument("--npy", type=Path, help="frames from this NumPy file")
    parser.add_argument(
        "--kinds",
        default="bgr-grey,raw-yuy2",
        help="layouts of the synthetic frames (default bgr-grey,raw-yuy2; 'all' for all)",
    )
    args = parser.parse_args()
    if args.npy is not None:
        sets = {f"npy {args.npy.name}": npy_frames(args.npy)}
    else:
        pool = sample_frames()
        names = list(pool) if args.kinds == "all" else args.kinds.split(",")
        sets = {name: pool[name] for name in names}
    print(f"{args.frames} frames for each time; times in ms for each frame (median / p95)")
    for name, frames in sets.items():
        shape = "x".join(str(n) for n in frames[0][0].shape)
        for rotation in (0, 180):
            row = []
            for label, path in (("old", old_path), ("new", new_path)):
                _times_ms(path, frames, rotation, min(50, args.frames))  # warm-up
                t = _times_ms(path, frames, rotation, args.frames)
                row.append(f"{label} {np.median(t):.3f} / {np.percentile(t, 95):.3f}")
            print(f"{name:12s} {shape:>14s} rotation {rotation:3d}: " + "   ".join(row))


if __name__ == "__main__":
    main()
