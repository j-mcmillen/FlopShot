"""Builders of storage records for the other storage tests, and a check of the builders."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from flopshot.storage import labels as lb
from flopshot.storage.model import (
    AppInfo,
    CameraDevice,
    CameraRecord,
    ClockInfo,
    ControllerInfo,
    DetectorInfo,
    FrameRecord,
    MissedRecord,
    PcTimes,
    RadarInfo,
    ShotRecord,
)

UTC0 = "2026-12-20T19:30:35.826767Z"
SESSION_ID = "05eb487d-beff-4607-a4be-a47777c7da46"


def gray_image(width: int = 64, height: int = 40, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, size=(height, width), dtype=np.uint8)


def jpeg_bytes(width: int = 64, height: int = 40, seed: int = 2) -> bytes:
    ok, data = cv2.imencode(".jpg", gray_image(width, height, seed))
    assert ok
    return data.tobytes()


def radar_samples(n: int = 450, seed: int = 3) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(-8_388_608, 8_388_608, size=(n, 2)).astype(np.int32)


def frame(camera: str, k: int = 0, *, jpeg: bool = False, seed: int = 1) -> FrameRecord:
    image: np.ndarray | bytes = jpeg_bytes(seed=seed) if jpeg else gray_image(seed=seed)
    return FrameRecord(
        frame=k,
        status="ok",
        encoding="jpeg" if jpeg else "png-gray8",
        width=64,
        height=40,
        trigger_us=41_203_342 + 10_000 * k,
        trigger_utc="2026-12-20T19:30:35.176798Z",
        flash_us=[41_205_431, 41_206_931, 41_208_431],
        frame_utc="2026-12-20T19:30:35.215198Z",
        frame_delay_ms=38.4,
        error=None,
        image=image,
    )


def shot_record(number: int = 1, *, jpeg_b: bool = False, frames: int = 1) -> ShotRecord:
    dev_a = CameraDevice("U20CAM-9281M", "USB#a", None)
    dev_b = CameraDevice("U20CAM-9281M", "USB#b", "SN1")
    radar = radar_samples()
    return ShotRecord(
        number=number,
        session_id=SESSION_ID,
        created_utc=UTC0,
        app=AppInfo("0.1.0", None),
        controller=ControllerInfo("0.4.0", 2, 1, 3660599584, 7),
        trigger="radar",
        clock=ClockInfo(1797794993973456, 1400, "2026-12-20T19:30:31.976767Z"),
        pc_times=PcTimes("2026-12-20T19:30:35.646767Z", "2026-12-20T19:30:35.176798Z"),
        controller_record={"t": "shot", "id": 7, "trigger": "radar", "flash_us": [1, 2, 3]},
        controller_settings={"flash_count": 3, "radar_threshold": 6.0},
        camera_settings={
            "a": {"mode": "trigger", "width": 64, "height": 40, "format": "GREY", "gain": 4},
            "b": {"mode": "trigger", "width": 64, "height": 40, "format": "MJPG", "gain": 4},
        },
        cameras={
            "a": CameraRecord("ok", dev_a, [frame("a", k, seed=10 + k) for k in range(frames)]),
            "b": CameraRecord(
                "ok", dev_b, [frame("b", k, jpeg=jpeg_b, seed=20 + k) for k in range(frames)]
            ),
        },
        radar=RadarInfo(
            status="ok",
            fs=48000,
            first_us=41_153_311,
            n=radar.shape[0],
            missing=0,
            chunks_expected=1,
            chunks_received=1,
            det_first_us=41_153_311,
            det=[0.91, 2213.5],
            samples=radar,
        ),
        checks={"version": 1, "verdict": "pass", "results": []},
        link_lines=['@{"t":"shot","id":7}', '@{"t":"shot_end","id":7}'],
        labels=lb.new_labels("7i", "normal", "Justin", UTC0),
    )


def missed_record(number: int = 2, n: int = 4800) -> MissedRecord:
    radar = radar_samples(n, seed=5)
    det = np.linspace(0.5, 9999.99, n // 240, dtype=np.float32)
    return MissedRecord(
        number=number,
        session_id=SESSION_ID,
        created_utc=UTC0,
        app=AppInfo("0.1.0", "abc1234"),
        controller=ControllerInfo("0.4.0", 2, 1, 3660599584),
        clock=ClockInfo(1797794993973456, 1400, "2026-12-20T19:30:31.976767Z"),
        press_utc="2026-12-20T19:30:20.000000Z",
        dump_record={"t": "dump", "dump": 1, "req": 4, "radar": {"fs": 48000, "n": n}},
        dump_end={"t": "dump_end", "dump": 1, "complete": True, "reason": None},
        radar=RadarInfo(
            status="ok",
            fs=48000,
            first_us=1_000_000,
            n=n,
            missing=0,
            chunks_expected=11,
            chunks_received=11,
            samples=radar,
        ),
        detector=DetectorInfo(block_us=5000, first_us=1_000_000, n=det.shape[0], values=det),
        status="ok",
        link_lines=['@{"t":"dump","dump":1}', '@{"t":"dump_end","dump":1}'],
        labels=lb.new_labels("DR", None, "Justin", UTC0),
    )


def test_the_built_records_are_valid(tmp_path: Path) -> None:
    from flopshot.storage.session import Session
    from flopshot.storage.writer import StorageWriter, WriteState

    session = Session.create(tmp_path, "factory", computer="PC")
    writer = StorageWriter(session.folder, session.events)
    for rec in (shot_record(), shot_record(jpeg_b=True, frames=2), missed_record()):
        rec.number = session.allocate_record(rec.kind)
        res = writer.write_now(rec)
        assert res.ok and res.state is WriteState.WRITTEN, res.error
        assert res.warnings == ()  # the builders give records without problems
    session.close()
