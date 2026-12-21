"""Frame payloads: JPEG headers, and the image as the camera sent it from an OpenCV frame.

shot-record-format.md section 5.4: an uncompressed image is kept as 8-bit grey without a
change of the pixels; a JPEG image is kept as the JPEG data without change.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from flopshot.cameras.interface import CameraError, Encoding, Payload

# Start-of-frame markers (baseline, extended, progressive, lossless; Huffman and arithmetic).
_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
_DHT = 0xC4
_SOS = 0xDA
_EOI = 0xD9

# A BGR frame is grey if its channels differ by this much or less (same as the probe).
GREY_TOLERANCE = 2

PIXELS_UNCHANGED = "unchanged"


@dataclass(frozen=True)
class JpegInfo:
    width: int
    height: int
    components: int
    has_huffman_tables: bool
    end: int | None  # index after the EOI marker, or None if there is no EOI


def jpeg_info(data: bytes | memoryview) -> JpegInfo | None:
    """Read the JPEG header: size, components, DHT present, end of the image. None if bad.

    UVC cameras can send MJPEG frames without Huffman tables (DHT): a decoder must then use
    the standard tables. `has_huffman_tables` shows it.
    """
    view = memoryview(data)
    n = len(view)
    if n < 4 or view[0] != 0xFF or view[1] != 0xD8:
        return None
    i = 2
    size: tuple[int, int, int] | None = None
    dht = False
    while i + 4 <= n:
        if view[i] != 0xFF:
            return None
        marker = view[i + 1]
        if marker == 0xFF:  # fill byte
            i += 1
            continue
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        length = int.from_bytes(view[i + 2 : i + 4], "big")
        if length < 2:
            return None
        if marker in _SOF and i + 10 <= n:
            height = int.from_bytes(view[i + 5 : i + 7], "big")
            width = int.from_bytes(view[i + 7 : i + 9], "big")
            size = (width, height, int(view[i + 9]))
        elif marker == _DHT:
            dht = True
        elif marker == _SOS:
            if size is None:
                return None
            # In the entropy-coded data, a 0xFF byte is followed by 0x00 or a restart marker.
            # Thus the first 0xFF 0xD9 after the scan header is the end of the image.
            start = i + 2 + length
            end = bytes(view[start:]).find(b"\xff\xd9")
            return JpegInfo(size[0], size[1], size[2], dht, None if end < 0 else start + end + 2)
        i += 2 + length
    return None


@dataclass(frozen=True)
class Converted:
    """The payload for a Frame, and how it was made from the OpenCV frame."""

    payload: Payload
    encoding: Encoding
    width: int
    height: int
    format: str  # what the camera sent: "MJPG", "YUY2", "GREY", "NV12", or the FOURCC
    pixels: str  # PIXELS_UNCHANGED, or how the backend changed the image
    note: str | None = None


def _grey(
    plane: np.ndarray,
    fmt: str,
    pixels: str = PIXELS_UNCHANGED,
    rotation: int = 0,
    owned: bool = False,
) -> Converted:
    """The grey payload of a plane, turned by `rotation` degrees (0 or 180).

    The rotation and the copy are one operation (issue #368). For a C-contiguous plane,
    cv2.flip writes the turned image into a new array. For another plane (a channel of a
    BGR or YUY2 frame), the turn by 180 degrees is a view with negative steps, and the copy
    of that view makes the turned image. A turn does not change the value of a pixel
    (rotation.py).

    owned is True only for an array that this module made and that nothing else refers to
    (the result of cv2.cvtColor). Such an array needs no copy for rotation 0.
    """
    if rotation not in (0, 180):
        raise ValueError(f"rotation must be 0 or 180, not {rotation!r}")
    if rotation == 180 and plane.dtype == np.uint8 and plane.flags.c_contiguous:
        # cv2.flip is approximately 10 times faster than the copy of a numpy view with
        # negative steps (1280 x 800: 0.05 ms against 0.46 ms). Its result is a new array.
        image = cv2.flip(plane, -1)
    elif rotation == 180:
        image = np.array(plane[::-1, ::-1], dtype=np.uint8, copy=True, order="C")
    elif owned:
        image = plane
    else:
        # A copy: the frame must own its memory and must not keep a buffer of OpenCV or of
        # the driver (a Y plane is a view of a buffer two times larger; the capture uses
        # its buffer again for the next frame).
        image = np.array(plane, dtype=np.uint8, copy=True, order="C")
    height, width = image.shape
    return Converted(image, "png-gray8", width, height, fmt, pixels)


def _jpeg(raw: np.ndarray) -> Converted:
    data = raw.tobytes()
    info = jpeg_info(data)
    if info is None:
        raise CameraError("a raw MJPG frame has no valid JPEG header")
    notes: list[str] = []
    if info.end is None:
        notes.append("no JPEG end marker: the frame can be incomplete")
    elif info.end < len(data):
        notes.append(f"{len(data) - info.end} bytes after the JPEG end marker removed")
        data = data[: info.end]
    if not info.has_huffman_tables:
        notes.append("the JPEG data has no Huffman tables (DHT)")
    note = "; ".join(notes) or None
    return Converted(data, "jpeg", info.width, info.height, "MJPG", PIXELS_UNCHANGED, note)


def _raw_bytes(
    raw: np.ndarray, width: int, height: int, native_fourcc: str | None, rotation: int
) -> Converted:
    # The native FOURCC first, if known: an uncompressed frame can start with 0xFF 0xD8 too.
    if native_fourcc == "MJPG" or (
        native_fourcc is None and raw.size >= 2 and raw[0] == 0xFF and raw[1] == 0xD8
    ):
        return _jpeg(raw)  # not turned: see from_opencv
    if width > 0 and height > 0:
        pixels = width * height
        if raw.size == pixels * 2:
            plane = raw.reshape(height, width, 2)[:, :, 0]
            return _grey(plane, "YUY2", rotation=rotation)
        if raw.size == pixels:
            fmt = native_fourcc if native_fourcc in ("GREY", "Y800") else "GREY"
            return _grey(raw.reshape(height, width), fmt, rotation=rotation)
        if raw.size == pixels * 3 // 2:
            return _grey(raw[:pixels].reshape(height, width), "NV12", rotation=rotation)
    raise CameraError(
        f"unknown raw frame layout: {raw.size} bytes for {width}x{height}"
        + (f" ({native_fourcc})" if native_fourcc else "")
    )


def from_opencv(
    frame: np.ndarray,
    width: int,
    height: int,
    native_fourcc: str | None = None,
    converter: str = "OpenCV",
    rotation: int = 0,
) -> Converted:
    """The payload of a cv2.VideoCapture.read() frame: grey turned by `rotation`, JPEG not turned.

    width and height are the frame size that the capture reports. They are necessary to
    understand a raw frame (one row of bytes, CAP_PROP_CONVERT_RGB 0). native_fourcc is the
    format that the camera sends, if known: it names the source of a converted frame, and it
    decides between JPEG and uncompressed data in a raw frame. converter names what changed
    the pixels of a converted frame: "DirectShow" for CAP_DSHOW (its sample grabber converts
    to RGB24), "OpenCV" for CAP_MSMF. Raises CameraError for a frame that it cannot
    understand.

    rotation (0 or 180, the camera setting, rotation.py) turns a grey payload in the same
    copy that makes it: one copy for each frame (issue #368). The result is the same as
    rotate_converted(from_opencv(..., rotation=0), rotation). A JPEG payload (raw MJPG) is
    NOT turned here: the turn needs a decode, thus the caller gives it to rotate_converted.
    Raises ValueError for another rotation.
    """
    if rotation not in (0, 180):
        raise ValueError(f"rotation must be 0 or 180, not {rotation!r}")
    if frame is None or frame.size == 0:
        raise CameraError("empty frame")
    if frame.dtype != np.uint8:
        raise CameraError(f"frame data type {frame.dtype} is not supported")
    source = native_fourcc or "unknown"
    if frame.ndim == 1 or (frame.ndim == 2 and frame.shape[0] == 1 and height != 1):
        return _raw_bytes(frame.reshape(-1), width, height, native_fourcc, rotation)
    if frame.ndim == 2:
        # A 2-D frame is the grey plane: CAP_DSHOW gives GREY and Y800 cameras this way.
        pixels = f"decoded from MJPG by {converter}" if source == "MJPG" else PIXELS_UNCHANGED
        return _grey(frame, source, pixels, rotation)
    channels = frame.shape[2]
    if channels == 2:  # packed YUY2: Y in channel 0
        return _grey(frame[:, :, 0], "YUY2", rotation=rotation)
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
            green = f"{how} to BGR by {converter}, green channel"
            return _grey(frame[:, :, 1], source, green, rotation)
        grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        bgr = f"{how} to BGR by {converter}, then BGR to grey"
        return _grey(grey, source, bgr, rotation, owned=True)
    if channels == 4:
        grey = cv2.cvtColor(frame, cv2.COLOR_BGRA2GRAY)
        bgra = f"{how} to BGRA by {converter}, then BGRA to grey"
        return _grey(grey, source, bgra, rotation, owned=True)
    raise CameraError(f"frame with {channels} channels is not supported")
