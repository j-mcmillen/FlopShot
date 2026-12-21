"""One copy for each camera frame (issue #368): from_opencv with the rotation gives the same
frame as the old path, for each payload layout and each rotation, and the payload never shares
memory with the frame of the capture. The old path is a frozen copy of the code of main before
issue #368 (commit d3540ad), in bench_camera_convert.py."""

from __future__ import annotations

import numpy as np
import pytest
from bench_camera_convert import new_path, old_path, sample_frames

from flopshot.cameras.payload import from_opencv
from flopshot.cameras.rotation import ROTATIONS

KINDS = list(sample_frames(40, 24, seed=1))


# The main test is a light test by a mark in this file, not by the list of ``tests/tiers.py``:
# it must run in the tier "Light" also before the lists are made again.
@pytest.mark.light
@pytest.mark.parametrize("size", [(40, 24), (33, 17)])
@pytest.mark.parametrize("rotation", ROTATIONS)
@pytest.mark.parametrize("kind", KINDS)
def test_the_new_path_gives_the_frame_of_the_old_path(
    kind: str, rotation: int, size: tuple[int, int]
) -> None:
    for frame, width, height, fourcc, converter in sample_frames(*size, seed=7)[kind][:2]:
        before = frame.copy()
        old = old_path(frame, width, height, fourcc, converter, rotation)
        new = new_path(frame, width, height, fourcc, converter, rotation)
        assert np.array_equal(frame, before)  # the frame of the capture is not changed
        assert (new.encoding, new.width, new.height) == (old.encoding, old.width, old.height)
        assert (new.format, new.pixels, new.note) == (old.format, old.pixels, old.note)
        if old.encoding == "jpeg":
            assert rotation == 0
            assert new.payload == old.payload
            continue
        assert isinstance(new.payload, np.ndarray) and isinstance(old.payload, np.ndarray)
        assert new.payload.dtype == np.uint8 and new.payload.shape == (height, width)
        assert np.array_equal(new.payload, old.payload)
        flags = new.payload.flags
        assert flags.c_contiguous and flags.owndata and flags.writeable
        # Never a view of the buffer of the capture: the driver uses it again.
        assert not np.shares_memory(new.payload, frame)


@pytest.mark.parametrize("kind", ["bgr-grey", "grey-2d", "raw-yuy2", "raw-nv12"])
def test_rotation_180_turns_the_plane(kind: str) -> None:
    frame, width, height, fourcc, converter = sample_frames(40, 24, seed=3)[kind][0]
    plain = from_opencv(frame, width, height, fourcc, converter)
    turned = from_opencv(frame, width, height, fourcc, converter, 180)
    assert isinstance(plain.payload, np.ndarray) and isinstance(turned.payload, np.ndarray)
    assert np.array_equal(turned.payload, plain.payload[::-1, ::-1])
    assert turned.pixels == plain.pixels


def test_a_jpeg_frame_is_not_turned_by_the_conversion() -> None:
    frame, width, height, fourcc, converter = sample_frames(40, 24, seed=3)["raw-mjpg"][0]
    out = from_opencv(frame, width, height, fourcc, converter, 180)
    assert out.encoding == "jpeg"
    assert out.payload == frame.tobytes()


@pytest.mark.parametrize("rotation", [90, -180, 1])
def test_another_rotation_is_refused(rotation: int) -> None:
    frame = sample_frames(40, 24, seed=3)["grey-2d"][0][0]
    with pytest.raises(ValueError, match="0 or 180"):
        from_opencv(frame, 40, 24, "GREY", "OpenCV", rotation)
