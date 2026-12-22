"""Time of the conversion of a camera frame, old and new path (issue #368; not a test: run it
by hand). It does not open a camera.

    python tests/bench_camera_convert.py [--frames N] [--npy FILE] [--kinds K,K] [--block N]

The old path is a frozen copy of the code of ``main`` before issue #368 (commit d3540ad): the
old ``from_opencv`` makes a copy of each grey plane, then the old ``rotate_converted`` copies
it again for the turn by 180 degrees. The new path gives the rotation to ``from_opencv``: one
copy does the two operations (as ``OpenCvCameraLayer._frame_of``).

Frames: synthetic frames of the real size and format (1280 x 800; the BGR frame that DirectShow
gives for the YUY2 stream mode is the usual one), mostly dark with noise, in a pool of 8
different frames (a new frame is not in the cache of the processor). With ``--npy FILE``, the
frames come from a NumPy file of data type uint8: one frame or a stack of frames (first axis),
in the layout of cv2.VideoCapture.read() (for example ``(800, 1280, 3)`` BGR,
``(N, 800, 1280, 3)``, or ``(N, 800, 1280)`` grey).

The output gives the median and the 95th percentile of the time of each frame, in ms, for
rotation 0 and 180, old and new. Without ``--block``, all frames of the old path are timed,
then all frames of the new path. With ``--block N``, the two paths alternate in blocks of N
frames, thus a change of the load of the computer affects the two paths the same.

The test ``test_camera_convert_one_copy.py`` uses ``old_path``, ``new_path`` and
``sample_frames`` of this module.
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np

from flopshot.cameras.interface import CameraError
from flopshot.cameras.payload import (
    GREY_TOLERANCE,
    PIXELS_UNCHANGED,
    Converted,
    _jpeg,
    from_opencv,
)
from flopshot.cameras.rotation import rotate_converted

WIDTH = 1280
HEIGHT = 800
POOL = 8

#: name -> (frame, width, height, native FOURCC, converter)
Sample = tuple[np.ndarray, int, int, str | None, str]


# --- Frozen copy of the old path --------------------------------------------------------------
#
# The functions _old_* below are a copy of the conversion and the turn of ``main`` before issue
# #368 (commit d3540ad): from_opencv, _grey and _raw_bytes of cameras/payload.py, and
# turn_grey and rotate_converted of cameras/rotation.py. Do not change this copy: it is the
# reference of the test and of the times "old". The helpers that issue #368 did not change
# (Converted, _jpeg, GREY_TOLERANCE, PIXELS_UNCHANGED, CameraError) come from the package.


def _old_grey(plane: np.ndarray, fmt: str, pixels: str = PIXELS_UNCHANGED) -> Converted:
    image = np.array(plane, dtype=np.uint8, copy=True, order="C")
    height, width = image.shape
    return Converted(image, "png-gray8", width, height, fmt, pixels)


def _old_raw_bytes(
    raw: np.ndarray, width: int, height: int, native_fourcc: str | None
) -> Converted:
    if native_fourcc == "MJPG" or (
        native_fourcc is None and raw.size >= 2 and raw[0] == 0xFF and raw[1] == 0xD8
    ):
        return _jpeg(raw)
    if width > 0 and height > 0:
        pixels = width * height
        if raw.size == pixels * 2:
            return _old_grey(raw.reshape(height, width, 2)[:, :, 0], "YUY2")
        if raw.size == pixels:
            fmt = native_fourcc if native_fourcc in ("GREY", "Y800") else "GREY"
            return _old_grey(raw.reshape(height, width), fmt)
        if raw.size == pixels * 3 // 2:
            return _old_grey(raw[:pixels].reshape(height, width), "NV12")
    raise CameraError(
        f"unknown raw frame layout: {raw.size} bytes for {width}x{height}"
        + (f" ({native_fourcc})" if native_fourcc else "")
    )


def _old_from_opencv(
    frame: np.ndarray,
    width: int,
    height: int,
    native_fourcc: str | None = None,
    converter: str = "OpenCV",
) -> Converted:
    if frame is None or frame.size == 0:
        raise CameraError("empty frame")
    if frame.dtype != np.uint8:
        raise CameraError(f"frame data type {frame.dtype} is not supported")
    source = native_fourcc or "unknown"
    if frame.ndim == 1 or (frame.ndim == 2 and frame.shape[0] == 1 and height != 1):
        return _old_raw_bytes(frame.reshape(-1), width, height, native_fourcc)
    if frame.ndim == 2:
        pixels = f"decoded from MJPG by {converter}" if source == "MJPG" else PIXELS_UNCHANGED
        return _old_grey(frame, source, pixels)
    channels = frame.shape[2]
    if channels == 2:
        return _old_grey(frame[:, :, 0], "YUY2")
    how = "decoded from MJPG" if source == "MJPG" else f"converted from {source}"
    if channels == 3:
        small = frame[::8, ::8].astype(np.int16)
        diff = int(
            max(
                np.abs(small[:, :, 0] - small[:, :, 1]).max(),
                np.abs(small[:, :, 1] - small[:, :, 2]).max(),
            )
        )
        if diff <= GREY_TOLERANCE:
            return _old_grey(frame[:, :, 1], source, f"{how} to BGR by {converter}, green channel")
        grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        return _old_grey(grey, source, f"{how} to BGR by {converter}, then BGR to grey")
    if channels == 4:
        grey = cv2.cvtColor(frame, cv2.COLOR_BGRA2GRAY)
        return _old_grey(grey, source, f"{how} to BGRA by {converter}, then BGRA to grey")
    raise CameraError(f"frame with {channels} channels is not supported")


def _old_turn_grey(image: np.ndarray, rotation: int) -> np.ndarray:
    if rotation == 0:
        return image
    if rotation == 180:
        return np.ascontiguousarray(image[::-1, ::-1])
    raise ValueError(f"rotation must be 0 or 180, not {rotation!r}")


def _old_rotate_converted(converted: Converted, rotation: int) -> Converted:
    if rotation == 0:
        return converted
    if converted.encoding == "png-gray8":
        assert isinstance(converted.payload, np.ndarray)
        return replace(converted, payload=_old_turn_grey(converted.payload, rotation))
    data = np.frombuffer(bytes(converted.payload), dtype=np.uint8)
    grey = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    if grey is None:
        raise CameraError("a JPEG frame could not be decoded for the rotation")
    how = "JPEG decoded to grey by OpenCV for the rotation"
    pixels = how if converted.pixels == PIXELS_UNCHANGED else f"{converted.pixels}; {how}"
    height, width = grey.shape
    return replace(
        converted,
        payload=_old_turn_grey(grey, rotation),
        encoding="png-gray8",
        width=width,
        height=height,
        pixels=pixels,
    )


# --- End of the frozen copy ------------------------------------------------------------------


def old_path(
    frame: np.ndarray, width: int, height: int, fourcc: str | None, converter: str, rotation: int
) -> Converted:
    """The path of ``main`` before issue #368 (frozen copy): the conversion, then the rotation
    (two copies for a grey frame with rotation 180)."""
    return _old_rotate_converted(
        _old_from_opencv(frame, width, height, fourcc, converter), rotation
    )


def new_path(
    frame: np.ndarray, width: int, height: int, fourcc: str | None, converter: str, rotation: int
) -> Converted:
    """The path of the layer after issue #368 (``OpenCvCameraLayer._frame_of``)."""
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
    path: Callable[..., Converted], frames: list[Sample], rotation: int, count: int, start: int = 0
) -> np.ndarray:
    out = np.empty(count)
    clock = time.perf_counter_ns
    for i in range(count):
        frame, width, height, fourcc, converter = frames[(start + i) % len(frames)]
        t0 = clock()
        path(frame, width, height, fourcc, converter, rotation)
        out[i] = (clock() - t0) / 1e6
    return out


def _measure(frames: list[Sample], rotation: int, count: int, block: int) -> dict[str, np.ndarray]:
    """The times of each path. block 0: one path after the other; else alternate blocks."""
    paths = {"old": old_path, "new": new_path}
    for path in paths.values():
        _times_ms(path, frames, rotation, min(50, count))  # warm-up
    if block <= 0:
        return {label: _times_ms(path, frames, rotation, count) for label, path in paths.items()}
    parts: dict[str, list[np.ndarray]] = {label: [] for label in paths}
    done = 0
    while done < count:
        n = min(block, count - done)
        for label, path in paths.items():
            parts[label].append(_times_ms(path, frames, rotation, n, done))
        done += n
    return {label: np.concatenate(part) for label, part in parts.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--frames", type=int, default=1000, help="frames for each time (1000)")
    parser.add_argument("--npy", type=Path, help="frames from this NumPy file (uint8)")
    parser.add_argument(
        "--kinds",
        default="bgr-grey,raw-yuy2",
        help="layouts of the synthetic frames (default bgr-grey,raw-yuy2; 'all' for all)",
    )
    parser.add_argument(
        "--block",
        type=int,
        default=0,
        help="alternate old and new in blocks of this many frames (default 0: no alternation)",
    )
    args = parser.parse_args()
    if args.npy is not None:
        sets = {f"npy {args.npy.name}": npy_frames(args.npy)}
    else:
        pool = sample_frames()
        names = list(pool) if args.kinds == "all" else args.kinds.split(",")
        sets = {name: pool[name] for name in names}
    how = f"alternate blocks of {args.block}" if args.block > 0 else "old, then new"
    print(f"{args.frames} frames for each time ({how}); ms for each frame (median / p95)")
    for name, frames in sets.items():
        shape = "x".join(str(n) for n in frames[0][0].shape)
        for rotation in (0, 180):
            times = _measure(frames, rotation, args.frames, args.block)
            row = [
                f"{label} {np.median(t):.3f} / {np.percentile(t, 95):.3f}"
                for label, t in times.items()
            ]
            print(f"{name:12s} {shape:>14s} rotation {rotation:3d}: " + "   ".join(row))


if __name__ == "__main__":
    main()
