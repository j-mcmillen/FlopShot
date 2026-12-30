"""The JPEG picture of a camera frame and its decode (``flopshot.cameras.jpeg``, issue #603)."""

from __future__ import annotations

import pickle

import cv2
import numpy as np
import pytest

from flopshot.cameras.interface import Frame, RawFrame
from flopshot.cameras.jpeg import JpegImage, decode_grey, rotation_of


def _jpeg() -> bytes:
    image = np.zeros((80, 128), np.uint8)
    image[8:24, 16:40] = 200  # not symmetric: a turn shows
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 95])
    assert ok
    return data.tobytes()


@pytest.mark.parametrize("reduce", [1, 2, 4, 8])
def test_the_decode_turns_the_picture(reduce: int) -> None:
    data = _jpeg()
    plain = decode_grey(JpegImage(data), reduce)
    turned = decode_grey(JpegImage(data, 180), reduce)
    assert plain is not None and turned is not None
    assert plain.shape == (80 // reduce, 128 // reduce)
    assert not np.array_equal(plain, turned)
    assert np.array_equal(turned, plain[::-1, ::-1])
    assert turned.flags.c_contiguous


def test_the_turn_goes_to_a_worker_process() -> None:
    image = pickle.loads(pickle.dumps(JpegImage(_jpeg(), 180)))
    assert isinstance(image, JpegImage)
    assert (rotation_of(image), bytes(image)) == (180, _jpeg())


def test_plain_bytes_and_arrays_have_no_turn() -> None:
    grey = np.arange(256, dtype=np.uint8).reshape(16, 16)
    assert decode_grey(grey) is grey
    assert rotation_of(grey) == rotation_of(_jpeg()) == 0
    assert np.array_equal(decode_grey(_jpeg()), decode_grey(JpegImage(_jpeg())))


@pytest.mark.parametrize("data", [b"", b"\xff\xd8", b"not a jpeg"])
def test_damaged_data_gives_none(data: bytes) -> None:
    assert decode_grey(JpegImage(data)) is None


def test_a_bad_rotation_is_refused() -> None:
    with pytest.raises(ValueError):
        JpegImage(_jpeg(), 90)


def test_the_frame_keeps_the_turn_and_the_times() -> None:
    raw = RawFrame(50, JpegImage(_jpeg(), 180), "jpeg", 128, 80, 70, "frame_clock", 2)
    frame = Frame.from_raw("a", 3, raw)
    assert rotation_of(frame.payload) == 180
    assert (frame.t_ns, frame.arrival_ns, frame.time_source, frame.lost_before) == (
        50,
        70,
        "frame_clock",
        2,
    )


def test_the_turn_comes_only_from_the_field_not_from_exif() -> None:
    """The camera never sends an EXIF field; a decode that uses one turns the picture twice."""
    tiff = (
        b"II*\x00\x08\x00\x00\x00"
        + b"\x01\x00"
        + b"\x12\x01\x03\x00\x01\x00\x00\x00\x03\x00\x00\x00"
    )
    body = b"Exif\x00\x00" + tiff + b"\x00\x00\x00\x00"
    data = _jpeg()
    turned = data[:2] + b"\xff\xe1" + (len(body) + 2).to_bytes(2, "big") + body + data[2:]
    seen = cv2.imdecode(np.frombuffer(turned, np.uint8), cv2.IMREAD_GRAYSCALE)
    plain = decode_grey(JpegImage(data))
    assert plain is not None and np.array_equal(seen, plain[::-1, ::-1])  # OpenCV knows the field
    assert np.array_equal(decode_grey(JpegImage(turned)), plain)
