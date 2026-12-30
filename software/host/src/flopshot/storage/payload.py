"""Encoding of the payload files of a record (shot record format, sections 3, 5.4, 5.5, 8).

Each function encodes one file. A payload that does not agree with the record is encoded as it
is, with a warning text; a payload that cannot be encoded without a change of its data gives
``ValueError``. The storage writer decides what to do (``writer.py``).
"""

from __future__ import annotations

import io
import re

import cv2
import numpy as np

from flopshot.cameras.jpeg import decode_grey, rotation_of
from flopshot.storage import names

PNG_COMPRESSION = 1
"""zlib level of cv2.imencode for PNG (0 to 9). PNG is lossless at each level; 1 is fast."""

RADAR_MIN = -8_388_608
RADAR_MAX = 8_388_607
RADAR_DTYPE = np.dtype("<i4")
DETECTOR_DTYPE = np.dtype("<f4")
_LINE_END = re.compile(r"\r\n|\r|\n")


def npy_bytes(array: np.ndarray) -> bytes:
    """The .npy file (format version 1.0 for these arrays) of an array."""
    buf = io.BytesIO()
    np.save(buf, array, allow_pickle=False)
    return buf.getvalue()


def encode_png_gray8(image: np.ndarray, compression: int = PNG_COMPRESSION) -> bytes:
    ok, data = cv2.imencode(".png", image, [cv2.IMWRITE_PNG_COMPRESSION, compression])
    if not ok:
        raise ValueError("cv2.imencode could not encode the PNG image")
    return data.tobytes()


def upright_file(image: object, compression: int = PNG_COMPRESSION) -> bytes:
    """The data of an image file that is right without a JSON file next to it: JPEG or PNG bytes
    without change, or a grey PNG if the picture must be turned first.

    ``ValueError`` if such a picture cannot be decoded.
    """
    if rotation_of(image) == 0:
        return bytes(image)  # type: ignore[call-overload]
    grey = decode_grey(image)  # type: ignore[arg-type]
    if grey is None:
        raise ValueError("the JPEG data cannot be decoded, thus the picture cannot be turned")
    return encode_png_gray8(grey, compression)


def encode_image(
    image: object,
    encoding: str | None,
    width: int | None,
    height: int | None,
    compression: int = PNG_COMPRESSION,
) -> tuple[bytes, tuple[int, int] | None, list[str]]:
    """The file data, the true (width, height) if it is not the given size, the warnings.

    ``ValueError`` if the image cannot be written without a change of its pixels.
    """
    if encoding == names.PNG_GRAY8:
        if not isinstance(image, np.ndarray) or image.dtype != np.uint8 or image.ndim != 2:
            raise ValueError("png-gray8 needs a uint8 2-D array")
        h, w = image.shape
        size, soft = None, []
        if (width is not None and w != width) or (height is not None and h != height):
            size = (w, h)
            soft.append(
                f"the image is {w}x{h}, the record said {width}x{height}; "
                f"written as it is, the record says {w}x{h}"
            )
        return encode_png_gray8(image, compression), size, soft
    if encoding == names.JPEG:  # the turn of a ``JpegImage`` is ``file_rotation`` of the record
        if not isinstance(image, bytes | bytearray | memoryview):
            raise ValueError("jpeg needs the JPEG bytes")
        data = bytes(image)
        soft = []
        if not data.startswith(b"\xff\xd8"):
            soft.append("the JPEG data does not start with the SOI marker; written as it is")
        return data, None, soft
    raise ValueError(f"bad image encoding {encoding!r}")


def prepare_radar(samples: np.ndarray | None, n: int | None) -> tuple[np.ndarray, list[str]]:
    """The radar array as ``<i4`` with shape (rows, 2), and the warnings (section 5.5).

    ``ValueError`` if the array cannot be written as ``<i4`` (n, 2) without a change of a
    value. Rows other than ``n`` and values outside 24 bits are written as they are, with a
    warning.
    """
    if not isinstance(samples, np.ndarray):
        raise ValueError("radar samples are missing")
    if samples.ndim != 2 or samples.shape[1] != 2:
        raise ValueError(f"radar samples must have the shape (n, 2), not {samples.shape}")
    if not np.issubdtype(samples.dtype, np.integer):
        raise ValueError(f"radar samples must be integers, not {samples.dtype}")
    soft: list[str] = []
    rows = samples.shape[0]
    if n is not None and rows != n:
        soft.append(f"{rows} rows, the record said n = {n}; written as they are, n = {rows}")
    if samples.size:
        lo, hi = int(samples.min()), int(samples.max())
        info = np.iinfo(RADAR_DTYPE)
        if lo < info.min or hi > info.max:
            raise ValueError("radar values outside the 32-bit range")
        if lo < RADAR_MIN or hi > RADAR_MAX:
            soft.append("values outside the 24-bit range; written as they are")
    return np.ascontiguousarray(samples, dtype=RADAR_DTYPE), soft


def prepare_detector(values: np.ndarray | None, n: int | None) -> tuple[np.ndarray, list[str]]:
    """The detector values as ``<f4``, one dimension (section 8), and the warnings."""
    if not isinstance(values, np.ndarray):
        raise ValueError("detector values are missing")
    if values.ndim != 1:
        raise ValueError(f"detector values must have one dimension, not {values.shape}")
    if not np.issubdtype(values.dtype, np.number) or np.issubdtype(
        values.dtype, np.complexfloating
    ):
        raise ValueError(f"detector values must be real numbers, not {values.dtype}")
    soft: list[str] = []
    count = values.shape[0]
    if n is not None and count != n:
        soft.append(f"{count} values, the record said n = {n}; written as they are, n = {count}")
    return np.ascontiguousarray(values, dtype=DETECTOR_DTYPE), soft


def link_text(lines: list[str]) -> str:
    """link.txt: one controller line on each text line, LF line ends (section 3).

    Empty lines are removed. A line that contains a line end becomes more lines.
    """
    out: list[str] = []
    for line in lines:
        out.extend(part for part in _LINE_END.split(str(line)) if part)
    return "".join(line + "\n" for line in out)
