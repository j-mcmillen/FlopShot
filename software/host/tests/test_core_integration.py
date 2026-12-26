"""The core with its threads: simulated controller, test cameras, real storage writer."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from integration_rig import SimSetup, session_folder, start_app

from flopshot.cameras.test_layer import TestCameraLayer
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.storage.reader import read_session, read_shot


def test_shots_report_and_session_end(tmp_path: Path, sim_setup: SimSetup) -> None:
    app, events = start_app(tmp_path, sim_setup)
    sim_setup.server.controller.test_ready()
    n = 4
    for k in range(n):
        app.command(cmd.ManualTrigger())
        events.wait(out.RecordCompleted, k + 1, pred=lambda e: e.kind == "shot")
        time.sleep(0.3)  # radar window + lock-out of the simulator
    app.command(cmd.ToggleReport("false_trigger"))
    events.wait(out.LabelsChanged)
    info = app.end()
    assert info is not None and info.end_utc is not None
    c = info.counts
    assert (c.shots, c.missed, c.passed, c.failed, c.false_trigger, c.restarts) == (
        n,
        0,
        n,
        0,
        1,
        0,
    )
    data = read_session(session_folder(tmp_path))
    assert [r.kind for r in data.records] == ["shot"] * n
    assert data.partial == [] and data.orphans == []
    for ref in data.records[:n]:
        rec = read_shot(ref.path, load_images=True)
        assert rec.checks["verdict"] == "pass"
        names = {r["name"]: r["pass"] for r in rec.checks["results"]}
        assert names["ball_seen_a"] and names["ball_seen_b"]
        for c_id in ("a", "b"):
            cam = rec.cameras[c_id]
            assert cam.status == "ok" and cam.frames[0].image.shape == (800, 1280)
            assert 25 < cam.frames[0].frame_delay_ms < 200
        assert rec.radar.status == "ok" and rec.clock is not None
        assert rec.labels.club == "7i"
    types = [e["type"] for e in data.events]
    assert types[0] == "session_start" and types[-1] == "session_end"
    assert types.count("record") == n and "report" in types
    assert any(e["type"] == "controller" and e["event"] == "connect" for e in data.events)
    assert data.info.controller is not None and data.info.cameras["a"] is not None
    assert data.info.camera_settings["a"]["mode"] == "trigger"
    assert data.info.notes.ball == "normal"
    assert (session_folder(tmp_path) / "link.log").stat().st_size > 0
    assert "stop" in [
        line.split(" ", 1)[1]
        for line in sim_setup.server.controller.lines_received
        if line.startswith("@")
    ]


def test_the_ranges_of_the_camera_controls_are_not_stored(
    tmp_path: Path, sim_setup: SimSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #35: the settings window gets ``ranges``; shot.json and session.json have the
    same camera settings as with a layer that gives no ranges."""
    plain = TestCameraLayer.settings
    limits = {"exposure": [-13, -1], "gain": [0, 100]}
    monkeypatch.setattr(
        TestCameraLayer, "settings", lambda self: {**plain(self), "ranges": dict(limits)}
    )
    app, events = start_app(tmp_path, sim_setup)
    try:
        sim_setup.server.controller.test_ready()
        app.command(cmd.ManualTrigger())
        events.wait(out.RecordCompleted, pred=lambda e: e.kind == "shot")
        shown = {c: app.camera_settings(c) for c in ("a", "b")}
        expected = {c: plain(sim_setup.cameras[c].layer) for c in ("a", "b")}
    finally:
        app.end()
    for c in ("a", "b"):
        assert shown[c] == {**expected[c], "ranges": limits}
    data = read_session(session_folder(tmp_path))
    (ref,) = data.records
    assert data.info.camera_settings == expected
    assert read_shot(ref.path).camera_settings == expected
    for path in (session_folder(tmp_path) / "session.json", ref.path / "shot.json"):
        cameras = json.loads(path.read_text(encoding="utf-8"))
        assert "exposure_unit" in json.dumps(cameras) and "ranges" not in json.dumps(cameras)


def test_restart_sends_the_session_settings_again(tmp_path: Path, sim_setup: SimSetup) -> None:
    sim_setup.server.controller.settings["flash_count"] = 4
    app, events = start_app(tmp_path, sim_setup)
    time.sleep(0.3)  # the first 'get'
    sim_setup.server.restart()
    events.wait(out.ControllerRestarted)
    deadline = time.monotonic() + 5
    while sim_setup.server.controller.settings["flash_count"] != 4 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert sim_setup.server.controller.settings["flash_count"] == 4
    assert sim_setup.server.controller.settings["lockout_ms"] == 100
    time.sleep(0.2)
    info = app.end()
    assert info is not None and info.counts.restarts == 1
    data = read_session(session_folder(tmp_path))
    names = {e["name"] for e in data.events if e["type"] == "settings"}
    assert names == {"flash_count", "lockout_ms"}
