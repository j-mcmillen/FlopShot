"""Stream mode with the real camera services, the simulated controller and the real storage
writer (issue #512): the flashes of each shot are in different frames of the test cameras."""

from __future__ import annotations

import random
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from integration_rig import (
    SimSetup,
    session_folder,
    start_app,
    usual_switch_interval,  # noqa: F401
)
from test_calibration_calframes_e2e import turn_cameras

from flopshot.analysis import frames as fr
from flopshot.cameras.test_layer import ReaderFrames
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.frame_pictures import grey_picture
from flopshot.runner.simulate import make_sim_setup
from flopshot.sim.stream import StreamShutters
from flopshot.storage.reader import read_session, read_shot

pytestmark = pytest.mark.usefixtures("usual_switch_interval")

# A slower camera than the real one (a quarter of the frames), so that a loaded computer keeps up.
SHUTTERS = StreamShutters(
    period_us=33_000, exposure_us=31_200, phase_us={"a": 1000, "b": 21_000}, delay_us=40_000
)
# The frames that wait for a late camera thread: 2 s, as the queue of the camera reader. With the
# usual 8 frames (264 ms), a loaded computer lost the dark frames before the flashes (issue #684).
KEPT_FRAMES = 61


@pytest.fixture
def stream_setup(request: pytest.FixtureRequest) -> Iterator[SimSetup]:
    """The usual frames, or those of the camera reader turned by ``param`` degrees."""
    rotation = getattr(request, "param", None)
    reader = None if rotation is None else ReaderFrames()
    s = make_sim_setup(seed=11, stream=SHUTTERS, reader=reader, kept_frames=KEPT_FRAMES)
    if rotation:
        turn_cameras(s)
    settings = s.server.controller.settings
    settings.update(flash_count=8, flash_period_us=8500)
    assert settings["camera_sync"] == "strobe"  # the app sets ``delay`` for the session
    yield s
    s.close()


def wait_for_delay(s: SimSetup) -> None:
    """The app sets ``camera_sync`` ``delay`` after the start of the session."""
    deadline = time.monotonic() + 5.0
    while s.server.controller.settings["camera_sync"] != "delay":
        assert time.monotonic() < deadline
        time.sleep(0.01)


@pytest.mark.parametrize("stream_setup", [None, 180], indirect=True)
def test_stream_mode_records_with_the_camera_services(
    tmp_path: Path, stream_setup: SimSetup
) -> None:
    app, events = start_app(tmp_path, stream_setup)
    for service in app.services.values():
        assert service.config.mode == "stream" and service.mode == "stream"
        assert service.config.stream_frames_to_sink is False
    settings = stream_setup.server.controller.settings
    wait_for_delay(stream_setup)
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
            assert (cam.stream.frames_missing, cam.status, cam.error) == (0, "ok", None)
            # Each flash is in the frame that shows it, and in no other frame.
            scenes = stream_setup.stream_scenes
            assert scenes is not None
            scene = scenes[c]
            seen = {f.flash for f in cam.stream.ball_outside}
            assert len(cam.stream.ball_outside) == len(seen)
            for f in cam.frames:
                image = grey_picture(f.image)
                assert image is not None
                shown = [i for i in range(8) if image[scene.ball_xy(i)[::-1]] > 200]
                assert shown == [b.flash for b in f.ball_flashes]
                assert f.flash_us == [head["flash_us"][i] for i in shown]
                seen |= set(shown)
            assert seen == set(range(8))
            assert len(fr.ball_frames(r, c)) >= 2
            background = fr.background_frame(r, c)
            assert background is not None and background.close_us <= head["flash_us"][0]
            assert background.level == pytest.approx(scene.DARK, abs=0.05)


def test_a_late_camera_thread_loses_no_frame(tmp_path: Path, stream_setup: SimSetup) -> None:
    """Issue #688: the camera threads stop for up to 0.7 s around each shot. The record of the shot
    waits for the frames, which are in the queue of the camera reader."""
    rng = random.Random(688)
    pause_s = {c: 0.0 for c in ("a", "b")}
    lock = threading.Lock()
    for c, layer in stream_setup.layers.items():

        def read(timeout_s: float, c: str = c, usual: Any = layer.read) -> Any:
            with lock:
                wait_s, pause_s[c] = pause_s[c], 0.0
            time.sleep(wait_s)
            return usual(timeout_s)

        layer.read = read  # type: ignore[method-assign]
    app, events = start_app(tmp_path, stream_setup)
    wait_for_delay(stream_setup)
    stream_setup.server.controller.test_ready()
    time.sleep(0.4)  # the rings fill
    n = 5
    for k in range(n):
        app.command(cmd.ManualTrigger())
        time.sleep(0.1)
        with lock:
            pause_s.update(a=rng.uniform(0.5, 0.7), b=rng.uniform(0.3, 0.7))
        events.wait(out.RecordCompleted, k + 1, pred=lambda e: e.kind == "shot")
        time.sleep(0.3)
    app.end()
    folders = sorted((session_folder(tmp_path) / "records").iterdir())
    assert len(folders) == n
    for folder in folders:
        r = read_shot(folder)
        for c in ("a", "b"):
            cam = r.cameras[c]
            assert cam.stream is not None
            assert (cam.stream.frames_missing, cam.status, cam.error) == (0, "ok", None)
            seen = {b.flash for f in cam.frames for b in f.ball_flashes}
            assert seen | {f.flash for f in cam.stream.ball_outside} == set(range(8))
            assert {f.reason for f in cam.stream.ball_outside} <= {"between_exposures"}
