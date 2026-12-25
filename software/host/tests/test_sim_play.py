"""The session player: the app records a session from a synthetic session (task V2-T7, issue
#131). The new records have the same frames and the same flash times as the source.

The source is the ``ci`` size of the set ``full-driver`` (320 x 200, two shots at 0.6 m), made
with ``flopshot-synth sets``.

The rule of the times (``flopshot.sim.play``): each controller time of a played record is the
source time plus ``offset_us`` of the record. ``offset_us`` is a multiple of 5000 us and is in
``truth.json`` (``played.offset_us``). Thus the times relative to the trigger are equal.
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from integration_rig import Events, session_folder
from test_core_safety import is_arm_command

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.runner import cli, simulate
from flopshot.runner.play import TruthWriter, played_params
from flopshot.sim.play import (
    ABSENT_AFTER_LOCKOUT_US,
    OFFSET_STEP_US,
    PLAY_SIM_ONLY,
    PlayError,
    SessionPlayer,
    load_source,
    offset_for,
    shift_shot_record,
    shift_truth,
)
from flopshot.storage.model import tee_of
from flopshot.storage.reader import load_frame_image, read_link_lines, read_session, read_shot
from flopshot.synth.cli import main as synth_main
from flopshot.synth.replay import calibration_frames, replay_scene, watch_images
from flopshot.synth.truth import read_truth
from flopshot.teewatch.types import TeeWatchConfig, TeeZone


class NoKeys:
    def get(self, timeout: float) -> str | None:
        time.sleep(timeout)
        return None


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The ``ci`` session of the set full-driver at 0.6 m (two shots)."""
    out_dir = tmp_path_factory.mktemp("sets")
    args = ["sets", str(out_dir), "--size", "ci", "--set", "full-driver", "--distance", "0.6"]
    assert synth_main(args) == 0
    (folder,) = (out_dir / "study" / "full-driver" / "0.60m").iterdir()
    return folder


@pytest.fixture(scope="module")
def source_3_flashes(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """As ``source``, with the profile ``default`` (the model rig). In the ``ci`` size
    (320 x 200) the tee watcher does not find the ball of the profile ``study`` in camera B:
    the lit part of the small ball image is too narrow. It finds the ball in the full size."""
    out_dir = tmp_path_factory.mktemp("sets-3")
    args = ["sets", str(out_dir), "--size", "ci", "--set", "full-driver", "--distance", "0.6"]
    assert synth_main([*args, "--profile", "default"]) == 0
    (folder,) = (out_dir / "default" / "full-driver" / "0.60m").iterdir()
    return folder


@pytest.fixture(scope="module")
def source_study_full(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The set full-driver at 0.6 m of the profile ``study`` at the full size (1280 x 800), one
    shot: the smallest session in which the tee watcher finds the ball of camera B. A custom
    count and scale have no hashes in the manifest."""
    out_dir = tmp_path_factory.mktemp("sets-full")
    args = ["sets", str(out_dir), "--size", "ci", "--set", "full-driver", "--distance", "0.6"]
    assert synth_main([*args, "--scale", "1.0", "--count", "1"]) == 0
    (folder,) = (out_dir / "study" / "full-driver" / "0.60m").iterdir()
    return folder


def _shot(record_dir: Path) -> dict[str, Any]:
    return json.loads((record_dir / "shot.json").read_text(encoding="utf-8"))


def _head(record_dir: Path) -> dict[str, Any]:
    return json.loads(read_link_lines(record_dir)[0][1:])


# ---------------------------------------------------------------- the rule of the times


def test_the_offset_is_a_multiple_of_one_detector_block() -> None:
    for src, now in ((29_997_326, 1_234_567), (10, 10), (5_000_000, 4_999_999)):
        off = offset_for(src, now)
        assert off % OFFSET_STEP_US == 0
        assert 0 <= src + off - now < OFFSET_STEP_US


def test_shift_moves_the_times_and_keeps_the_durations(source: Path) -> None:
    rec = source / "records" / "0001_shot"
    raw = _head(rec)
    moved = shift_shot_record(raw, 15_000)
    for key in ("trigger_us", "radar_us", "mic_us", "camera_us", "bank_t_us"):
        assert moved[key] == raw[key] + 15_000
    assert moved["flash_us"] == [f + 15_000 for f in raw["flash_us"]]
    assert moved["frame_flash_us"] == [[f + 15_000 for f in raw["flash_us"]]]
    assert moved["shutter_a"]["edge_us"] == [v + 15_000 for v in raw["shutter_a"]["edge_us"]]
    assert moved["radar"]["first_us"] == raw["radar"]["first_us"] + 15_000
    for key in ("camera_delay_us", "trigger_high_us", "flash", "settings", "flags"):
        assert moved[key] == raw[key]
    with pytest.raises(PlayError, match="does not know"):
        shift_shot_record({**raw, "new_time_us": 1}, 0)
    # Protocol 4 (controller link 9): the time of the first blanked edge moves too. The
    # synthetic sessions have protocol 3: no such field.
    assert "mic_blank_us" not in raw and "mic_blank_us" not in moved
    assert shift_shot_record({**raw, "mic_blank_us": None}, 15_000)["mic_blank_us"] is None
    blanked = shift_shot_record({**raw, "mic_blank_us": 7_000, "mic_blanked": 3}, 15_000)
    assert blanked["mic_blank_us"] == 22_000 and blanked["mic_blanked"] == 3


def test_shift_truth_moves_only_the_times(source: Path) -> None:
    truth = read_truth(source / "records" / "0001_shot")
    moved = shift_truth(truth, -5000)
    assert moved["times"]["flash_us"] == [f - 5000 for f in truth["times"]["flash_us"]]
    assert moved["times"]["launch_us"] == truth["times"]["launch_us"] - 5000
    assert moved["times"]["impact_us"] is None
    for a, b in zip(moved["flashes"], truth["flashes"], strict=True):
        assert (a["start_us"], a["t_us"]) == (b["start_us"] - 5000, b["t_us"] - 5000)
        assert a["width_us"] == b["width_us"] and a["p_unit_m"] == b["p_unit_m"]
    assert moved["shot"] == truth["shot"] and moved["rig"] == truth["rig"]


# ---------------------------------------------------------------- the source session


def test_only_a_synthetic_session_is_played(source: Path, tmp_path: Path) -> None:
    real = tmp_path / "real"
    shutil.copytree(source, real)
    info = json.loads((real / "session.json").read_text(encoding="utf-8"))
    del info["synthetic"]
    (real / "session.json").write_text(json.dumps(info), encoding="utf-8")
    with pytest.raises(PlayError, match="not a synthetic session"):
        load_source(real)
    with pytest.raises(PlayError, match="not a session folder"):
        load_source(tmp_path / "nothing")
    src = load_source(source)
    assert [r.number for r in src.records] == [1, 2]
    assert src.mark["set"] == "full-driver-study"


def test_the_watch_frames_are_lit_and_unlit_with_and_without_the_ball(source: Path) -> None:
    truth = read_truth(source / "records" / "0001_shot")
    scene = replay_scene(truth)
    on, off = watch_images(scene, "on_tee"), watch_images(scene, "absent")
    ball = truth["ball_at_rest"]["cameras"]
    for c in ("a", "b"):
        x, y = round(ball[c]["x"]), round(ball[c]["y"])
        assert on[True][c][y, x] > 100  # the lit ball on the tee
        assert off[True][c][y, x] < on[True][c][y, x] - 50  # no ball after the shot
        assert on[False][c].mean() < 2 and off[False][c].mean() < 2  # unlit: dark


# ---------------------------------------------------------------- flopshot-record --sim --play


def _no_arm_sim(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    made: dict[str, Any] = {}
    real = simulate.make_sim_setup

    def spy(*args: Any, **kwargs: Any) -> Any:
        made["sim"] = real(*args, **kwargs)
        return made["sim"]

    monkeypatch.setattr(simulate, "make_sim_setup", spy)
    return made


def _compare(src_dir: Path, new_dir: Path) -> int:
    """Compare one played record with its source; returns its offset_us."""
    src_shot, new_shot = _shot(src_dir), _shot(new_dir)
    truth = read_truth(new_dir)
    played = truth["played"]
    offset = played["offset_us"]
    assert offset % OFFSET_STEP_US == 0
    s_head, n_head = _head(src_dir), _head(new_dir)
    # The rule: new time = source time + offset_us (each time of the record).
    assert n_head["trigger_us"] == s_head["trigger_us"] + offset
    for c in ("a", "b"):
        (fs,) = src_shot["cameras"][c]["frames"]
        (fn,) = new_shot["cameras"][c]["frames"]
        assert fn["status"] == "ok"
        assert fn["flash_us"] == [f + offset for f in fs["flash_us"]]
        assert fn["trigger_us"] == fs["trigger_us"] + offset
        rel_s = [f - s_head["trigger_us"] for f in fs["flash_us"]]
        rel_n = [f - n_head["trigger_us"] for f in fn["flash_us"]]
        assert rel_n == rel_s
        # The same pixels.
        a = load_frame_image(src_dir, read_shot(src_dir).cameras[c].frames[0])
        b = load_frame_image(new_dir, read_shot(new_dir).cameras[c].frames[0])
        assert isinstance(a, np.ndarray) and isinstance(b, np.ndarray)
        assert np.array_equal(a, b)
    assert n_head["flash"] == s_head["flash"]  # count, width, period, delay
    # The source has protocol 3; the simulated controller (protocol 4) adds the fields of the
    # microphone blank (controller link 9.3): it blanks no edge.
    assert "mic_blank_us" not in s_head
    assert n_head["mic_blank_us"] is None and n_head["mic_blanked"] == 0
    assert len(n_head["flash_us"]) == s_head["flash"]["count"]
    # The checks and the verdict as in the source. impact_time gives mic_us: it moves too.
    assert new_shot["checks"]["verdict"] == src_shot["checks"]["verdict"]
    for rs, rn in zip(src_shot["checks"]["results"], new_shot["checks"]["results"], strict=True):
        assert (rn["name"], rn["pass"], rn["required"]) == (rs["name"], rs["pass"], rs["required"])
        want = rs["value"] + offset if rs["name"] == "impact_time" else rs["value"]
        assert rn["value"] == want
    # truth.json: the source truth with the times moved, the new number and session.
    src_truth = read_truth(src_dir)
    assert truth["record"] == new_shot["record"]
    assert truth["session_id"] == new_shot["session_id"]
    assert truth["times"]["flash_us"] == new_shot["cameras"]["a"]["frames"][0]["flash_us"]
    assert truth["shot"] == src_truth["shot"] and truth["ball_at_rest"] == src_truth["ball_at_rest"]
    assert played["record"] == int(src_dir.name[:4])
    return int(offset)


def test_record_plays_a_synthetic_session_with_the_same_frames_and_flash_times(
    source: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    made = _no_arm_sim(monkeypatch)
    args = ["--sim", "--play", str(source), "--every", "1", "--data-root", str(tmp_path)]
    assert cli.main(args, keys=NoKeys()) == 0
    text = capsys.readouterr().out
    # The end: the player stops after the last record and tells the user (no loop).
    assert cli.PLAY_END_TEXT.format(n=2) in text
    sim = made["sim"]
    assert sim.player.sent == 2 and sim.player.finished
    assert not [ln for ln in sim.server.controller.lines_received if is_arm_command(ln)]
    assert "trig" not in sim.server.controller.lines_received  # the player gives the shots

    data = read_session(session_folder(tmp_path))
    assert data.info.end_utc is not None and data.partial == [] and data.orphans == []
    mark = data.info.synthetic
    src_info = read_session(source).info
    assert (
        mark is not None
        and mark["set"] == "full-driver-study"
        and mark["seed"] == src_info.synthetic["seed"]
    )  # type: ignore[index]
    assert mark["played"]["session_id"] == src_info.session_id
    assert mark["played"]["player"] == "flopshot-sim"
    assert data.info.counts.shots == 2 and data.info.counts.passed == 2
    src_records = sorted((source / "records").iterdir())
    new_records = [r.path for r in data.records]
    assert len(new_records) == 2
    offsets = [_compare(s, n) for s, n in zip(src_records, new_records, strict=True)]
    assert offsets[0] != offsets[1]  # each record has its own offset
    # Vision 5: the benchmark runs on a played session (the truth was copied).
    from flopshot.benchmark.cli import main as bench_main

    report = tmp_path / "bench"
    assert bench_main([str(data.folder), "--out", str(report), "--no-write-results"]) == 0
    assert (report / "report.html").is_file()


def test_the_rig_and_the_geometry_of_truth_json_are_read_again(source: Path) -> None:
    from flopshot.synth.truth import geometry_from_json, geometry_json, rig_from_json, rig_json

    truth = read_truth(source / "records" / "0001_shot")
    assert rig_json(rig_from_json(truth["rig"])) == truth["rig"]
    assert geometry_json(geometry_from_json(truth["geometry"])) == truth["geometry"]


def test_play_is_refused_without_sim(source: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """SAFETY: a session is never played to a real controller."""
    from flopshot.__main__ import main as app_main
    from flopshot.ui import app as ui_app

    for argv in (
        ["--port", "COM5", "--play", str(source)],
        ["--tcp", "127.0.0.1:7878", "--play", str(source)],
    ):
        with pytest.raises(SystemExit) as exc:
            cli.main(argv, keys=NoKeys())
        assert exc.value.code == 2
        assert PLAY_SIM_ONLY in capsys.readouterr().err
        with pytest.raises(SystemExit) as exc:
            app_main(argv)
        assert exc.value.code == 2
        assert PLAY_SIM_ONLY in capsys.readouterr().err
    with pytest.raises(ValueError, match="only with --sim"):
        ui_app.make_factory(ui_app.AppOptions(port="COM5", play=source))


def test_a_session_that_cannot_be_played_gives_a_clear_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = cli.main(["--sim", "--play", str(tmp_path / "x"), "--data-root", str(tmp_path)])
    assert code == 1
    assert "The session cannot be played" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == []  # no session was started


# ---------------------------------------------------------------- the simulated controller


def _wait(cond: Any, timeout: float = 15.0, what: str = "condition") -> None:
    deadline = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < deadline, f"timed out: {what}"
        time.sleep(0.02)


def test_shots_come_only_while_armed_and_stop_after_the_last_record(
    source: Path, make_client: Any
) -> None:
    from flopshot.sim.controller import PLAYER_END

    player = SessionPlayer(load_source(source), every_s=0.2, watch=False)
    s = simulate.make_sim_setup(seed=3, player=player)
    try:
        ctl = s.server.controller
        time.sleep(0.8)
        assert player.started == 0  # not armed: no shot
        client = make_client(s.server)
        ctl.test_ready()
        _wait(lambda: player.done.is_set(), what="the two records")
        assert [p.source.number for p in player.history] == [1, 2]
        assert player.history[1].trigger_us - player.history[0].trigger_us >= 200_000
        _wait(lambda: ctl.seq == "ready", what="the end of the lock-out")
        reply = client.request("trig")
        assert not reply.ok and reply.text == PLAYER_END
        assert not ctl.inject_shot("radar")  # no third shot
        assert ctl.shot_id == 2
    finally:
        s.close()


def test_the_calibration_frames_come_through_the_test_cameras(
    source: Path, make_client: Any
) -> None:
    """The command ``calframes`` of the simulated controller: the test cameras give the
    calibration frames of the player. The player has 2 frames, the command asks for 3: the
    index is modulo the number of frames of the player."""
    player = SessionPlayer(load_source(source), watch=False, calibration_frames=2)
    s = simulate.make_sim_setup(seed=3, player=player)
    try:
        want = calibration_frames(
            replay_scene(read_truth(source / "records" / "0001_shot")), frames=2
        )
        for layer in s.layers.values():
            layer.open()
            layer.set_mode("trigger")
        client = make_client(s.server)
        assert client.request("set ball_gate 1").ok  # the gate stays closed: no shot starts
        s.server.controller.test_ready()
        reply = client.request("calframes 3")
        assert reply.ok, reply.text
        for k in range(3):
            for c, layer in s.layers.items():
                frame = layer.read(3.0)
                assert frame is not None
                assert np.array_equal(frame.payload, want[k % 2].images[c])  # type: ignore[arg-type]
        assert not np.array_equal(want[0].images["a"], want[1].images["a"])
        for layer in s.layers.values():
            assert layer.read(0.4) is None  # no frame 4
            assert layer.source.tags["calibration"] == 3  # type: ignore[attr-defined]
        assert player.started == 0
    finally:
        for layer in s.layers.values():
            layer.close()
        s.close()


# ---------------------------------------------------------------- the tee watcher


def test_with_the_tee_watcher_the_ball_is_on_the_tee_before_each_shot(
    source_3_flashes: Path, tmp_path: Path
) -> None:
    """Watch frames from truth.json: the real detector sees the still ball, the gate opens
    (ball present, protocol 3), the record plays; after the shot the ball has gone."""
    _play_with_the_tee_watcher(source_3_flashes, tmp_path, shots=2)


def test_with_the_tee_watcher_a_full_size_session_of_the_profile_study_plays(
    source_study_full: Path, tmp_path: Path
) -> None:
    """As the test before, with the profile ``study`` (8 flashes, the decided arrangement) at
    the full size, where the tee watcher finds the ball of the two cameras."""
    assert (
        read_truth(source_study_full / "records" / "0001_shot")["rig"]["cameras"]["b"]["width_px"]
        == 1280
    )
    _play_with_the_tee_watcher(source_study_full, tmp_path, shots=1)


def _play_with_the_tee_watcher(source: Path, tmp_path: Path, *, shots: int) -> None:
    player = SessionPlayer(load_source(source), every_s=0.3)
    s = simulate.make_sim_setup(seed=5, player=player)
    s.server.controller.settings["lockout_ms"] = 100
    truth = read_truth(source / "records" / "0001_shot")
    ball = truth["ball_at_rest"]["cameras"]
    zones = {c: TeeZone(ball[c]["x"], ball[c]["y"], 30.0) for c in ("a", "b")}
    app, events = _start_played(tmp_path, s, player)
    try:
        app.command(cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones)))  # type: ignore[arg-type]
        events.wait(out.TeeEvent, pred=lambda e: e.enabled)
        time.sleep(1.5)
        assert player.started == 0  # not armed: no shot
        app.command(cmd.Ready())
        events.wait(out.RecordCompleted, shots, timeout=40, pred=lambda e: e.kind == "shot")
        events.wait(
            out.LabelsChanged,
            shots,
            timeout=15,
            pred=lambda e: e.labels.tee is not None and e.labels.tee.gone is not None,
        )
    finally:
        app.command(cmd.Stop())
        time.sleep(0.3)
        app.end()
        s.close()
    assert len(events.of(out.TeeEvent, lambda e: e.gate == "open")) >= shots
    data = read_session(session_folder(tmp_path))
    assert len(data.records) == shots
    assert data.orphans == []  # watch frames never become orphan frames
    for ref in data.records:
        rec = read_shot(ref.path)
        assert rec.tee is not None and rec.tee.gate == "open" and rec.tee.lit is True
        tee = tee_of(rec)
        assert tee is not None and tee.gone == "gone"  # the ball left the tee
    sources = s.layers["a"].source.tags  # type: ignore[attr-defined]
    assert sources.get("lit", 0) > 0 and sources.get("unlit", 0) > 0 and sources["shot"] == shots
    assert ABSENT_AFTER_LOCKOUT_US > 500_000  # the check "gone" uses the first 0.5 s


def _start_played(tmp_path: Path, s: Any, player: SessionPlayer) -> tuple[Any, Events]:
    """As ``integration_rig.start_app``, with the mark and the truth writer of the player."""
    from flopshot.core.app import CaptureApp, SessionParams
    from flopshot.link.transport import TcpTransport

    events = Events()
    writer = TruthWriter(player)
    params = played_params(SessionParams("played", tmp_path, players=["Synth"]), player)
    app = CaptureApp(
        params,
        TcpTransport("127.0.0.1", s.server.port),
        s.cameras,
        listeners=[events, writer],
        link_options={"reconnect_s": 0.2},
    )
    writer.bind(app)
    app.start()
    events.wait(out.LinkStatus, pred=lambda e: e.ready)
    events.wait(out.ArmState, pred=lambda e: e.state != "stopped" and not e.unconfirmed)
    events.wait(out.CameraStatus, 2, pred=lambda e: e.connected)
    return app, events
