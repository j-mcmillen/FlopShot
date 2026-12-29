"""The fixes of the app review with the simulated controller and the test cameras (threads):
a missing frame 0 and late watch frames (review A4, flow 1: the test hook ``watch_late_us`` of
the simulator), and a shot right after the gate opened (review flow 3)."""

from __future__ import annotations

import time
from pathlib import Path

from core_rig import tee_problems
from test_tee_integration import _start, _wait

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.runner.simulate import TEE_BALL, TEST_FRAME_DELAY_S, SimSetup
from flopshot.storage.reader import read_session, read_shot


def test_missing_frame_0_and_late_frames_give_no_false_fault(
    tmp_path: Path, tee_sim_setup: SimSetup
) -> None:
    s = tee_sim_setup
    sim = s.server.controller
    assert s.scenes is not None
    # Frame 0 is late by more than a quarter period (the firmware skips it); every 5th frame
    # is 6 ms late (it comes late).
    sim.watch_late_us = lambda i: 10**6 if i == 0 else (6000 if i % 5 == 3 else 0)
    for scene in s.scenes.values():
        scene.remove()  # no ball: the gate stays closed, the health check runs
    app, events, watchers = _start(tmp_path, s)
    try:
        app.command(cmd.Ready())
        events.wait(out.TeeEvent, pred=lambda e: e.watch)
        time.sleep(4.5)
        assert not tee_problems(events)
        assert events.of(out.TeeEvent)[-1].flash_ok is True
        assert sim.watch_on and sim.armed
        # The ball comes: the gate opens.
        s.scenes["a"].place(*TEE_BALL["a"])
        s.scenes["b"].place(*TEE_BALL["b"])
        events.wait(out.TeeEvent, pred=lambda e: e.gate == "open", timeout=10)
        assert not tee_problems(events)
    finally:
        app.command(cmd.Stop())
        time.sleep(0.3)
        app.end()
    assert read_session(tmp_path / next(p.name for p in tmp_path.iterdir())).orphans == []


def test_shot_right_after_the_gate_opened_keeps_its_frame(
    tmp_path: Path, tee_sim_setup: SimSetup
) -> None:
    s = tee_sim_setup
    sim = s.server.controller
    app, events, _ = _start(tmp_path, s)
    try:
        app.command(cmd.Ready())
        events.wait(out.TeeEvent, pred=lambda e: e.watch)
        _wait(lambda: sim.gate_open, timeout=10, what="gate open")
        # Some ms after the end of the last watch frame (the simulator opens the gate then).
        assert sim.inject_shot("radar")
        done = events.wait(out.RecordCompleted, pred=lambda e: e.kind == "shot", timeout=10)[0]
        assert done.record is not None
    finally:
        app.command(cmd.Stop())
        time.sleep(0.3)
        app.end()
    data = read_session(tmp_path / next(p.name for p in tmp_path.iterdir()))
    records = [read_shot(r.path) for r in data.records if r.kind == "shot"]
    assert len(records) == 1
    for camera, delay_s in zip(("a", "b"), TEST_FRAME_DELAY_S, strict=True):
        frames = records[0].cameras[camera].frames
        assert [f.status for f in frames] == ["ok"]
        # The frame of the shot trigger (not the last watch frame: its delay would be
        # smaller by the time from the watch frame to the shot).
        assert frames[0].frame_delay_ms is not None
        assert abs(frames[0].frame_delay_ms - delay_s * 1000) < 3.0
    assert data.orphans == []
