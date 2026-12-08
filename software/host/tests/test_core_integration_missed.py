"""The missed-shot key with the threads, the simulated dump and the real storage writer."""

from __future__ import annotations

from pathlib import Path

import pytest
from integration_rig import SimSetup, session_folder, start_app

import flopshot.sim.controller as sim_controller
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.config import CoreConfig
from flopshot.storage.reader import read_missed, read_session


def test_shot_and_missed_shot_counts(tmp_path: Path, sim_setup: SimSetup) -> None:
    app, events = start_app(tmp_path, sim_setup)
    sim_setup.server.controller.test_ready()
    app.command(cmd.ManualTrigger())
    events.wait(out.RecordCompleted, pred=lambda e: e.kind == "shot")
    app.command(cmd.MissedShot())
    events.wait(out.RecordCompleted, pred=lambda e: e.kind == "missed", timeout=20)
    info = app.end()
    assert info is not None
    c = info.counts
    assert (c.shots, c.missed, c.passed) == (1, 1, 1)
    data = read_session(session_folder(tmp_path))
    assert [r.kind for r in data.records] == ["shot", "missed"]
    assert read_missed(data.records[1].path).status == "ok"


def test_missed_shot_has_10_s_of_radar_data(
    tmp_path: Path, sim_setup: SimSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The simulated controller has 12 s of radar history at once.
    monkeypatch.setattr(sim_controller, "BOOT_START_US", 12_000_000)
    app, events = start_app(tmp_path, sim_setup)
    app.command(cmd.MissedShot())
    progress = events.wait(out.DumpProgress, 1)
    assert progress[0].text.startswith("Missed shot")
    (done,) = events.wait(out.RecordCompleted, pred=lambda e: e.kind == "missed", timeout=30)
    assert done.status == "ok"
    app.end()
    data = read_session(session_folder(tmp_path))
    rec = read_missed(data.records[0].path)
    assert rec.radar.n == 10 * 48_000 and rec.radar.samples.shape == (480_000, 2)
    assert rec.detector.values is not None and rec.detector.n == len(rec.detector.values)
    assert rec.dump_end["complete"] is True and rec.status == "ok"
    assert rec.radar.chunks_received == rec.radar.chunks_expected


def test_refused_dump_gives_a_failed_record(tmp_path: Path, sim_setup: SimSetup) -> None:
    app, events = start_app(tmp_path, sim_setup)
    sim_setup.server.controller.dump_active = True  # the simulator refuses a second dump
    app.command(cmd.MissedShot())
    (done,) = events.wait(out.RecordCompleted, pred=lambda e: e.kind == "missed")
    assert done.status == "failed"
    app.end()
    data = read_session(session_folder(tmp_path))
    assert data.partial == [] and read_missed(data.records[0].path).status == "failed"
    assert any("refused the dump" in e.get("text", "") for e in data.events)


def test_dump_without_dump_end_completes_as_incomplete(tmp_path: Path, sim_setup: SimSetup) -> None:
    sim_setup.server.faults.drop_filter = lambda kind, line: kind == "dump_end"
    app, events = start_app(tmp_path, sim_setup, CoreConfig(dump_timeout_s=1.5))
    app.command(cmd.MissedShot())
    (done,) = events.wait(out.RecordCompleted, pred=lambda e: e.kind == "missed")
    assert done.status == "incomplete"
    app.end()
    rec = read_missed(read_session(session_folder(tmp_path)).records[0].path)
    assert rec.status == "incomplete" and rec.dump_end is None and rec.radar.samples is not None


def test_dump_with_lost_link_completes_as_incomplete(tmp_path: Path, sim_setup: SimSetup) -> None:
    sim_setup.server.faults.rate_bytes_per_s = 150_000  # a slow link: the dump takes some seconds
    app, events = start_app(tmp_path, sim_setup)
    app.command(cmd.MissedShot())
    events.wait(out.DumpProgress, 2, timeout=10)
    sim_setup.server.disconnect()
    (done,) = events.wait(out.RecordCompleted, pred=lambda e: e.kind == "missed")
    assert done.status in ("incomplete", "failed")
    sim_setup.server.faults.rate_bytes_per_s = 0
    app.end()
    data = read_session(session_folder(tmp_path))
    assert data.partial == [] and len(data.records) == 1
    assert any("link was lost" in e.get("text", "") for e in data.events)
