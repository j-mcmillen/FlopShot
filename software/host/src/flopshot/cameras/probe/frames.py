"""What OpenCV gives back: the layout of a frame, and an 8-bit grey image from it."""

from __future__ import annotations

import zlib
from typing import Any

import cv2
import numpy as np

# A BGR frame is grey if its three channels differ by this much or less.
GREY_TOLERANCE = 2


def jpeg_components(data: bytes) -> int | None:
    """Number of colour components in the first SOF segment of a JPEG (1 = grey)."""
    if len(data) < 4 or data[0] != 0xFF or data[1] != 0xD8:
        return None
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
            i += 1 if marker == 0xFF else 2
            continue
        length = int.from_bytes(data[i + 2 : i + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE):
            if i + 9 < len(data):
                return int(data[i + 9])
            return None
        if marker == 0xDA:  # start of scan before a frame header
            return None
        i += 2 + length
    return None


def checksum(frame: np.ndarray) -> int:
    """A quick checksum of a part of the frame, to find repeated frames."""
    flat = frame.reshape(-1)
    step = max(1, flat.size // 4096)
    return zlib.crc32(np.ascontiguousarray(flat[::step]).tobytes())


def _raw_layout(
    data: np.ndarray, width: int, height: int
) -> tuple[dict[str, Any], np.ndarray | None]:
    raw = data.reshape(-1)
    info: dict[str, Any] = {"bytes": int(raw.size)}
    if raw.size >= 2 and raw[0] == 0xFF and raw[1] == 0xD8:
        info["kind"] = "jpeg"
        info["jpeg_components"] = jpeg_components(raw[:65536].tobytes())
        decoded = cv2.imdecode(raw, cv2.IMREAD_UNCHANGED)
        if decoded is None:
            info["decoded"] = None
            return info, None
        info["decoded"] = {"shape": list(decoded.shape), "dtype": str(decoded.dtype)}
        grey = decoded if decoded.ndim == 2 else decoded[:, :, 0]
        return info, grey
    if width > 0 and height > 0:
        if raw.size == width * height * 2:
            info["kind"] = "yuy2-raw"
            packed = raw.reshape(height, width, 2)
            info["chroma_mean_abs"] = round(
                float(np.abs(packed[:, :, 1].astype(int) - 128).mean()), 3
            )
            return info, packed[:, :, 0]
        if raw.size == width * height:
            info["kind"] = "grey-raw"
            return info, raw.reshape(height, width)
        if raw.size == width * height * 3 // 2:
            info["kind"] = "nv12-raw"
            return info, raw[: width * height].reshape(height, width)
        if raw.size == width * height * 3:
            info["kind"] = "bgr-raw"
            return info, raw.reshape(height, width, 3)[:, :, 0]
    info["kind"] = "raw-unknown"
    return info, None


def analyse(
    frame: np.ndarray | None, width: int = 0, height: int = 0
) -> tuple[dict, np.ndarray | None]:
    """Describe a frame from OpenCV and give an 8-bit grey image of it (or None).

    width and height are the expected frame size. They are necessary to understand raw
    frames (one row of bytes).
    """
    if frame is None or frame.size == 0:
        return {"kind": "empty"}, None
    info: dict[str, Any] = {
        "shape": list(frame.shape),
        "dtype": str(frame.dtype),
        "channels": 1 if frame.ndim == 2 else int(frame.shape[2]),
    }
    grey: np.ndarray | None = None
    if frame.dtype != np.uint8:
        info["kind"] = f"{frame.dtype} image"
        if frame.dtype == np.uint16 and frame.ndim == 2:
            grey = (frame >> 8).astype(np.uint8)
    elif frame.ndim == 1 or (frame.ndim == 2 and frame.shape[0] == 1 and height != 1):
        raw_info, grey = _raw_layout(frame, width, height)
        info.update(raw_info)
    elif frame.ndim == 2:
        info["kind"] = "grey"
        grey = frame
        # A packed YUY2 row read as grey has chroma (128 for a grey camera) in each
        # second column. Show it, so a wrong conversion does not look like a grey image.
        odd = frame[::4, 1::2].astype(np.int16)
        info["odd_columns_near_128"] = round(float((np.abs(odd - 128) <= 2).mean()), 3)
    elif frame.shape[2] == 3:
        small = frame[::4, ::4].astype(np.int16)
        diff = int(
            max(
                np.abs(small[:, :, 0] - small[:, :, 1]).max(),
                np.abs(small[:, :, 1] - small[:, :, 2]).max(),
            )
        )
        info["max_channel_difference"] = diff
        info["kind"] = "bgr-grey" if diff <= GREY_TOLERANCE else "bgr-colour"
        grey = frame[:, :, 1] if diff <= GREY_TOLERANCE else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    elif frame.shape[2] == 2:
        info["kind"] = "yuy2"
        info["chroma_mean_abs"] = round(float(np.abs(frame[:, :, 1].astype(int) - 128).mean()), 3)
        grey = frame[:, :, 0]
    elif frame.shape[2] == 4:
        info["kind"] = "bgra"
        grey = cv2.cvtColor(frame, cv2.COLOR_BGRA2GRAY)
    else:
        info["kind"] = "unknown"
    if grey is not None:
        info["grey_shape"] = list(grey.shape)
        if width and height:
            info["size_matches"] = list(grey.shape[:2]) == [height, width]
    return info, grey


def mean_level(grey: np.ndarray | None) -> float | None:
    """Mean grey level (0 to 255) of a part of the image."""
    if grey is None or grey.size == 0:
        return None
    return round(float(grey[::4, ::4].mean()), 3)
