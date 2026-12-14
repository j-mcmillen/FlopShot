"""The shot browser shows the shot data of a live shot (the join of issues #91 and #92).

The real path: the simulated controller plays a synthetic session, the live analysis writes
``analysis.json``, the core gives ``AnalysisWritten``, the bridge emits the signal
``analysis_written``, and the open browser reads the record again. No fake signal and no
direct call of the handler.

The test proves the effect of the handler ``BrowserWindow.on_analysis_written``, without a
dependence on speed: a gate holds the live analysis of record 2 until the browser shows
record 2 without a result and has no read that waits. After that, only the signal can make
the browser read the record again.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from ui_rig import process_events, qapp

from flopshot.core.analysis import LiveAnalysis
from flopshot.core.app import SessionParams
from flopshot.dataset.shotdata import KEY_NAMES, shot_data_from_result
from flopshot.storage.reader import read_session
from flopshot.synth.cli import main as synth_main
from flopshot.ui import app as ui_app
from flopshot.ui import browser_window
from flopshot.ui.bridge import AppProxy, UiEvents
from flopshot.ui.main_window import MainWindow
from flopshot.ui.preferences import Preferences

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


def _wait(proxy: AppProxy, condition: Any, timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        proxy.drain()
        process_events()
        if condition():
            return
        time.sleep(0.02)
    pytest.fail("the condition did not become true")


def test_the_bridge_has_the_signal_that_the_browser_connects() -> None:
    assert hasattr(UiEvents, "analysis_written")


def test_the_open_browser_shows_the_shot_data_of_a_played_live_shot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    qapp()
    sets = tmp_path / "sets"
    args = ["sets", str(sets), "--size", "ci", "--set", "full-driver", "--distance", "0.6"]
    assert synth_main(args) == 0
    (source,) = (sets / "study" / "full-driver" / "0.60m").iterdir()
    root = tmp_path / "data"
    root.mkdir()

    # The gate: the live analysis of record 2 waits until the test opens it.
    gate = threading.Event()
    held: list[int] = []
    real_analysis = LiveAnalysis._analysis

    def gated(
        self: LiveAnalysis, session: Any, record_dir: Path, record: Any, versions: Any
    ) -> Any:
        if record.number == 2:
            held.append(record.number)
            gate.wait(120.0)
        return real_analysis(self, session, record_dir, record, versions)

    monkeypatch.setattr(LiveAnalysis, "_analysis", gated)

    # A wrapper counts the calls of the real handler. The browser connects the signal to the
    # bound method, thus the wrapper is there before the browser is made.
    handled: list[tuple[int, bool]] = []
    real_handler = browser_window.BrowserWindow.on_analysis_written

    def counted(self: Any, event: Any) -> None:
        handled.append((event.number, event.ok))
        real_handler(self, event)

    monkeypatch.setattr(browser_window.BrowserWindow, "on_analysis_written", counted)

    options = ui_app.AppOptions(sim=True, play=source, play_every=0.5, data_root=root)
    factory, cleanup = ui_app.make_factory(options)
    sim = factory.sim  # type: ignore[attr-defined]
    sim.server.controller.settings["lockout_ms"] = 100
    proxy = AppProxy(factory, autostart_timer=False)
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    window = MainWindow(proxy, Preferences(), store=store, data_root=root)
    window.confirm = lambda text: True  # type: ignore[method-assign]
    browser = None
    try:
        params = SessionParams("browser-live", root, players=["Synth"], club="DR")
        assert window.start_with(params, Preferences())
        assert proxy.wait_worker(20.0)
        proxy.drain()
        assert proxy.running and proxy.live_analysis
        window.open_browser()
        browser = browser_window.find_browser(window)
        assert browser is not None
        connected = [s for s, slot in browser._connections if slot == browser.on_analysis_written]
        assert connected == [proxy.events.analysis_written]  # the real signal of the bridge
        panel = browser.detail.shot_data

        def shown(number: int) -> Any:
            return next((r for r in browser.model.records if r.number == number), None)

        def show_record(number: int) -> None:
            row = next(k for k, r in enumerate(browser.model.records) if r.number == number)
            browser.select_rows([row])
            _wait(
                proxy,
                lambda: (
                    browser.detail.summary is not None and browser.detail.summary.number == number
                ),
            )

        def quiet() -> bool:
            """The browser has no read that waits or runs."""
            return not browser._refresh_timer.isActive() and browser.runner.wait_idle(0.0)

        (folder,) = [p for p in root.iterdir() if p.is_dir()]
        result_2 = folder / "records" / "0002_shot" / "analysis.json"
        _wait(proxy, lambda: proxy.arm_state is not None and proxy.arm_state.state == "idle")
        sim.server.controller.test_ready()  # simulator only: no arm command
        # Record 1 gets its result. The analysis of record 2 waits at the gate.
        _wait(proxy, lambda: held == [2] and shown(2) is not None)
        _wait(proxy, lambda: shown(1) is not None and shown(1).shot_data.has_result)
        show_record(2)
        _wait(proxy, quiet)
        # The browser read record 2 WITHOUT a result, and nothing makes it read again.
        assert not result_2.exists()
        assert shown(2).analysis.files == () and not shown(2).shot_data.has_result
        assert panel.headline.text() == "No shot data"
        assert set(panel.texts().values()) == {"- | "}
        assert window.shot_data[2].pending
        assert [n for n, _ in handled] == [1]  # no event for record 2 yet
        for _ in range(10):  # 0.2 s: no read starts by itself
            proxy.drain()
            process_events()
            time.sleep(0.02)
        assert quiet() and panel.headline.text() == "No shot data"

        gate.set()
        # Only the signal ``analysis_written`` and its handler can show the result now.
        _wait(proxy, lambda: panel.shot_data is not None and panel.shot_data.has_result)
        assert handled == [(1, True), (2, True)]
        assert browser.detail.summary.number == 2  # the record stays selected
        _wait(proxy, lambda: not any(e.pending for e in window.shot_data.values()))
        records = {r.number: r for r in read_session(folder).records if r.kind == "shot"}
        for number in (2, 1):
            obj = json.loads((records[number].path / "analysis.json").read_text("utf-8"))
            assert obj["origin"] == "live"
            data = shot_data_from_result(obj, "analysis.json")
            show_record(number)
            assert panel.headline.text() == data.headline
            texts = panel.texts()
            for key in KEY_NAMES:
                assert texts[key].startswith(data.value(key).line.split(",")[0])
            assert panel.source.text().startswith("analysis.json   run 1   live")
        assert window.end_session()
        assert proxy.wait_worker(30.0)
        proxy.drain()
    finally:
        gate.set()
        if proxy.state == "running":
            proxy.end_session()
            proxy.wait_worker(30.0)
        if browser is not None:
            assert browser.runner.wait_idle(30.0)
            browser.close()
            browser.deleteLater()
        QApplication.instance().removeEventFilter(window)  # type: ignore[union-attr]
        window.close()
        window.deleteLater()
        process_events()
        cleanup()
