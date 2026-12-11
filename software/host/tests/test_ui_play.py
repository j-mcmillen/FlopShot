"""The app with ``--sim --play`` (task V2-T7, issue #131): the window shows the played shots,
the new session has the synthetic mark and the truth of each record, and the window tells the
user after the last record. Offscreen Qt (ui_rig)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from test_core_safety import is_arm_command
from ui_rig import (
    process_events,
    qapp,
    qt_objects_end_in_the_ui_thread,  # noqa: F401 (autouse)
)

from flopshot.__main__ import main
from flopshot.core.app import SessionParams
from flopshot.storage.reader import load_frame_image, read_session, read_shot
from flopshot.synth.cli import main as synth_main
from flopshot.synth.truth import read_truth
from flopshot.ui import app as ui_app
from flopshot.ui.bridge import AppProxy
from flopshot.ui.main_window import MainWindow
from flopshot.ui.preferences import Preferences


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out_dir = tmp_path_factory.mktemp("sets")
    args = ["sets", str(out_dir), "--size", "ci", "--set", "full-driver", "--distance", "0.6"]
    assert synth_main(args) == 0
    (folder,) = (out_dir / "default" / "full-driver" / "0.60m").iterdir()
    return folder


def _wait(proxy: AppProxy, condition: Any, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        proxy.drain()
        process_events()
        if condition():
            return
        time.sleep(0.02)
    pytest.fail("the condition did not become true")


def test_main_passes_the_play_options(source: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    got: list[ui_app.AppOptions] = []
    monkeypatch.setattr(ui_app, "run_app", lambda options: got.append(options) or 0)
    assert main(["--sim", "--play", str(source), "--speed", "2", "--play-calibration", "1"]) == 0
    o = got[0]
    assert o.play == source and o.play_every is None and o.speed == 2.0
    assert o.play_calibration == 1 and o.every == 15.0
    assert main(["--sim", "--play", str(source), "--every", "3"]) == 0
    assert got[1].play_every == 3.0


def test_a_session_that_cannot_be_played_gives_a_clear_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--sim", "--play", str(tmp_path / "nothing")]) == 1
    assert "The session cannot be played" in capsys.readouterr().out


def test_the_app_records_the_played_session(source: Path, tmp_path: Path) -> None:
    qapp()
    options = ui_app.AppOptions(sim=True, play=source, play_every=0.5, data_root=tmp_path)
    factory, cleanup = ui_app.make_factory(options)
    sim = factory.sim  # type: ignore[attr-defined]
    sim.server.controller.settings["lockout_ms"] = 100
    proxy = AppProxy(factory, autostart_timer=False)
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    window = MainWindow(proxy, Preferences(), store=store, data_root=tmp_path)
    window.confirm = lambda text: True  # type: ignore[method-assign]
    timer = ui_app.watch_play_end(factory, window, interval_ms=50)
    assert timer is not None
    try:
        params = SessionParams("ui-play", tmp_path, players=["Synth"], club="DR")
        assert window.start_with(params, Preferences())
        assert proxy.wait_worker(20.0)
        proxy.drain()
        assert proxy.running, window.messages.entries()
        _wait(proxy, lambda: proxy.arm_state is not None and proxy.arm_state.state == "idle")
        time.sleep(0.6)
        proxy.drain()
        assert sim.player.started == 0  # not armed: no shot
        sim.server.controller.test_ready()  # simulator only: no arm command
        _wait(proxy, lambda: window.shown_number == 2, 20.0)
        assert window.verdict_bar.verdict_text == "PASS"
        assert window.image_pair.views["a"].has_image
        end_text = ui_app.PLAY_END_TEXT.format(n=2)
        _wait(proxy, lambda: any(end_text in e for e in window.messages.entries()))
        assert window.end_session()
        assert proxy.wait_worker(30.0)
        proxy.drain()
        assert proxy.state == "none"
    finally:
        timer.stop()
        if proxy.state == "running":
            proxy.end_session()
            proxy.wait_worker(30.0)
        QApplication.instance().removeEventFilter(window)  # type: ignore[union-attr]
        window.close()
        window.deleteLater()
        process_events()
        cleanup()
    assert not [ln for ln in sim.server.controller.lines_received if is_arm_command(ln)]
    folder = next(p for p in tmp_path.iterdir() if p.is_dir())
    data = read_session(folder)
    mark = json.loads((folder / "session.json").read_text(encoding="utf-8"))["synthetic"]
    assert mark["played"]["session_id"] == read_session(source).info.session_id
    assert [r.number for r in data.records] == [1, 2]
    for src_dir, ref in zip(sorted((source / "records").iterdir()), data.records, strict=True):
        truth = read_truth(ref.path)
        new = read_shot(ref.path)
        assert truth["played"]["record"] == int(src_dir.name[:4])
        assert truth["times"]["flash_us"] == new.cameras["a"].frames[0].flash_us
        for c in ("a", "b"):
            a = load_frame_image(src_dir, read_shot(src_dir).cameras[c].frames[0])
            b = load_frame_image(ref.path, new.cameras[c].frames[0])
            assert np.array_equal(a, b)  # type: ignore[arg-type]
