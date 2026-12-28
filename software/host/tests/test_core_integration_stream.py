"""Stream mode with the real camera services, the simulated controller and the real storage
writer (issue #512): the flashes of each shot are in different frames of the test cameras."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from integration_rig import SimSetup, session_folder, start_app

from flopshot.analysis import frames as fr
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.runner.simulate import make_sim_setup
from flopshot.sim.stream import StreamShutters
from flopshot.storage.reader import read_session, read_shot

# A slower camera than the real one (a quarter of the frames), so that a loaded computer keeps up.
SHUTTERS = StreamShutters(
    period_us=33_000, exposure_us=31_200, phase_us={"a": 1000, "b": 21_000}, delay_us=40_000
)


@pytest.fixture
def stream_setup() -> Iterator[SimSetup]:
    s = make_sim_setup(seed=11, stream=SHUTTERS)
    settings = s.server.controller.settings
    settings.update(flash_count=8, flash_period_us=8500)
    assert settings["camera_sync"] == "strobe"  # the app sets ``delay`` for the session
    yield s
    s.close()


def test_stream_mode_records_with_the_camera_services(
    tmp_path: Path, stream_setup: SimSetup
) -> None:
    app, events = start_app(tmp_path, stream_setup)
    for service in app.services.values():
        assert service.config.mode == "stream" and service.mode == "stream"
        assert service.config.stream_frames_to_sink is False
    settings = stream_setup.server.controller.settings
    deadline = time.monotonic() + 5.0
    while settings["camera_sync"] != "delay":
        assert time.monotonic() < deadline
        time.sleep(0.01)
    stream_setup.server.controller.test_ready()
    time.sleep(0.4)  # the rings fill
    n = 3
    for k in range(n):
        app.command(cmd.ManualTrigger())
        events.wait(out.RecordCompleted, k + 1, pred=lambda e: e.kind == "shot")
        time.sleep(0.3)
    for event in events.of(out.RecordCompleted):
        assert event.verdict == "pass" and not event.failed  # no false warning with ``delay``
    info = app.end()
    assert settings["camera_sync"] == "strobe"  # the value from before, for the next session
    assert info is not None and info.counts.shots == n
    folder = session_folder(tmp_path)
    data = read_session(folder)
    assert data.partial == [] and data.orphans == []  # stream mode gives no orphan frames
    assert data.info.camera_settings["a"]["mode"] == "stream"
    for record_dir in sorted((folder / "records").iterdir()):
        r = read_shot(record_dir, load_images=True)
        head = r.controller_record
        for c in ("a", "b"):
            cam = r.cameras[c]
            assert cam.stream is not None and cam.stream.shutter_source == "edges"
            assert cam.stream.reference == "trigger_us"  # a manual trigger
            assert cam.stream.delay_source == "light"
            # Each flash is in the frame that shows it, and in no other frame.
            scene = stream_setup.layers[c].source
            seen = {f.flash for f in cam.stream.ball_outside}
            assert len(cam.stream.ball_outside) == len(seen)
            for f in cam.frames:
                assert isinstance(f.image, np.ndarray)
                shown = [i for i in range(8) if f.image[scene.ball_xy(i)[::-1]] > 200]
                assert shown == [b.flash for b in f.ball_flashes]
                assert f.flash_us == [head["flash_us"][i] for i in shown]
                seen |= set(shown)
            assert seen == set(range(8))
            assert len(fr.ball_frames(r, c)) >= 2
            background = fr.background_frame(r, c)
            assert background is not None and background.close_us <= head["flash_us"][0]
            assert background.level == pytest.approx(scene.DARK)
