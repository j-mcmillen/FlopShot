"""The image of the last shot, for a record with a stream window (issue #512)."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from flopshot.storage.model import CameraRecord, FrameFlash, FrameRecord, StreamInfo
from flopshot.ui.last_shot import frame_payload


def test_the_brightest_frame_shows_if_no_frame_has_a_flash() -> None:
    def main(*levels: float | None) -> int:
        frames = [FrameRecord(frame=k, status="ok", level=v) for k, v in enumerate(levels)]
        found = CameraRecord("ok", None, frames, None, StreamInfo()).main_frame()
        assert found is not None
        return found.frame

    assert main(2.0, 2.1, 9.0, 4.0) == 2
    assert main(2.0, 2.0) == 0 and main(None, None) == 0 and main(None, 1.0) == 1


def test_the_last_shot_shows_the_frame_with_the_most_flashes() -> None:
    def frame(k: int, *flashes: int) -> FrameRecord:
        return FrameRecord(
            frame=k,
            status="ok",
            encoding="png-gray8",
            width=16,
            height=16,
            image=np.full((16, 16), k, dtype=np.uint8),
            ball_flashes=[FrameFlash(n, 1000 * n) for n in flashes],
        )

    camera = CameraRecord(
        "ok", None, [frame(0), frame(1, 0), frame(2, 1, 2), frame(3)], None, StreamInfo()
    )
    image, text = frame_payload(SimpleNamespace(cameras={"a": camera}), "a")
    assert image[0, 0] == 2 and "(frame 3 of 4)" in text
