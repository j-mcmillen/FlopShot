"""A synthetic shot with one frame for each camera, changed to a stream window (issue #512):
the same light, divided over frames. Only the tests read ``truth.json``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

import numpy as np

from flopshot.storage.model import (
    CameraRecord,
    FrameFlash,
    FrameRecord,
    OutsideFlash,
    ShotRecord,
    StreamInfo,
)

#: The painted disc is this much larger than the ball image.
DISC = 1.12


def split_record(
    record: ShotRecord,
    truth: Mapping[str, Any],
    groups: Mapping[str, Sequence[Sequence[int]]],
    dark_before: int = 3,
) -> ShotRecord:
    """``record`` with a stream window for each camera of ``groups``: ``groups[camera]`` has the
    flash numbers of each lit frame. A flash of no group is between two exposures. Dark frames
    come before and after them. In a lit frame, the ball images of the other flashes are painted
    with the level of the scene."""
    times = [int(t) for t in record.controller_record["flash_us"]]
    cameras: dict[str, Any] = dict(record.cameras)
    for camera, lit in groups.items():
        cam = record.cameras[camera]
        full = cam.frames[0].image
        dark = np.full_like(full, 2)
        background = int(np.median(full))
        circles = {f["flash"]: f["cameras"][camera] for f in truth["flashes"]}
        yy, xx = np.mgrid[: full.shape[0], : full.shape[1]]

        def disc(
            n: int, circles: Any = circles, yy: np.ndarray = yy, xx: np.ndarray = xx
        ) -> np.ndarray:
            c = circles[n]
            return (xx - c["x"]) ** 2 + (yy - c["y"]) ** 2 <= (DISC * c["r"]) ** 2

        frames = []
        first = times[lit[0][0]] - 8290 * dark_before - 500

        def add(
            image: np.ndarray,
            flashes: Sequence[int],
            open_us: int,
            close_us: int,
            frames: list[FrameRecord] = frames,
        ) -> None:
            frames.append(
                FrameRecord(
                    frame=len(frames),
                    status="ok",
                    encoding="png-gray8",
                    width=image.shape[1],
                    height=image.shape[0],
                    flash_us=[times[n] for n in flashes],
                    image=image,
                    open_us=open_us,
                    close_us=close_us,
                    ball_flashes=[FrameFlash(n, times[n]) for n in flashes],
                    level=round(float(image.mean()), 2),
                )
            )

        for k in range(dark_before):
            add(dark, (), first + k * 8290, first + k * 8290 + 7831)
        for group in lit:
            image = full.copy()
            keep = np.zeros(image.shape, dtype=bool)
            for n in group:
                keep |= disc(n)
            for n in circles:
                if n not in group:
                    image[disc(n) & ~keep] = background
            add(image, group, times[group[0]] - 300, times[group[-1]] + 300)
        add(dark, (), times[-1] + 9000, times[-1] + 16_831)
        used = {n for group in lit for n in group}
        info = StreamInfo(
            from_us=times[0] - 50_000,
            to_us=times[0] + 150_000,
            reference="trigger_us",
            reference_us=times[0],
            shutter_source="edges",
            first_open_us=first,
            period_us=8290.0,
            exposure_us=7831.0,
            open_rule="exposure_setting",
            frame_delay_us=14_000,
            delay_source="light",
            frames_missing=0,
            ball_outside=[
                OutsideFlash(n, t, "between_exposures")
                for n, t in enumerate(times)
                if n not in used
            ],
        )
        cameras[camera] = CameraRecord("ok", cam.device, frames, None, info)
    return replace(record, cameras=cameras)
