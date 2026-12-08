"""Stream mode with the real camera services (review m3-core N1 and item 19): the services
keep the stream frames in their rings (stream_frames_to_sink False); the core takes them
when the records arrive."""

from __future__ import annotations

import time
from pathlib import Path

from integration_rig import SimSetup, session_folder, start_app

from flopshot.cameras.test_layer import SyntheticImages, TestCameraLayer
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CameraSetup
from flopshot.storage.reader import read_session

FPS = 120.0


def stream_cameras() -> dict[str, CameraSetup]:
    images = SyntheticImages(320, 200, blobs=[(100, 100), (140, 100), (180, 100)], radius=6)
    return {c: CameraSetup(TestCameraLayer(images, fps=FPS), "stream") for c in ("a", "b")}


def test_stream_mode_records_with_the_camera_services(tmp_path: Path, sim_setup: SimSetup) -> None:
    app, events = start_app(tmp_path, sim_setup, cameras=stream_cameras())
    for service in app.services.values():
        assert service.config.mode == "stream" and service.mode == "stream"
        assert service.config.stream_frames_to_sink is False
    sim_setup.server.controller.test_ready()
    time.sleep(0.3)  # the rings fill
    n = 3
    for k in range(n):
        app.command(cmd.ManualTrigger())
        events.wait(out.RecordCompleted, k + 1, pred=lambda e: e.kind == "shot")
        time.sleep(0.3)
    info = app.end()
    assert info is not None and info.counts.shots == n
    done = events.of(out.RecordCompleted)
    for e in done:
        for c in ("a", "b"):
            cam = e.record.cameras[c]
            assert cam.status == "ok", (e.number, c, cam.error)
            # The first frame at or after the camera trigger: one frame period at most.
            assert 0 <= cam.frames[0].frame_delay_ms < 1000 / FPS + 5
    data = read_session(session_folder(tmp_path))
    assert data.partial == [] and data.orphans == []  # stream mode gives no orphan frames
    assert data.info.camera_settings["a"]["mode"] == "stream"
