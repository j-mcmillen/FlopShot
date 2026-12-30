"""Helpers of the Qt tests (test_ui_*): the QApplication, the fake app and the main window.

The tests use ``flopshot.ui.fake`` (a fake ``CaptureApp``) with the real commands and outputs
of the core. The Qt test modules delete the Qt objects of each test in the UI thread with the
fixture ``qt_garbage_ends_in_the_ui_thread`` of conftest.py.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtGui import QFont, QFontMetrics  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from flopshot.core.app import SessionParams  # noqa: E402
from flopshot.storage.reference import ReferenceSettings  # noqa: E402
from flopshot.ui import bench_arm, fake, firmware_panel  # noqa: E402
from flopshot.ui.bridge import AppProxy  # noqa: E402
from flopshot.ui.main_window import MainWindow  # noqa: E402
from flopshot.ui.preferences import Preferences  # noqa: E402


def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(["flopshot-tests"])
    assert isinstance(app, QApplication)
    return app


#: Characters of different widths in a normal font.
FONT_PROBE = ("i", "M", " ", "W", "1", ".")


def font_boxes() -> tuple[bool, dict[str, int], float]:
    """True if this process has no fonts: each character is a box of about 1 em (the
    offscreen platform of the Windows runner of CI; Linux with an empty fontconfig
    configuration). Also the probe widths and the em (px) of a 14 pt bold font."""
    app = qapp()
    font = QFont(app.font())
    font.setPointSize(14)
    font.setBold(True)
    fm = QFontMetrics(font)
    widths = {c: fm.horizontalAdvance(c) for c in FONT_PROBE}
    em = 14 * app.primaryScreen().logicalDotsPerInchY() / 72
    boxes = len(set(widths.values())) == 1 and min(widths.values()) >= 0.98 * em
    return boxes, widths, em


def forbid_confirmation_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test must not open the real confirmation window of the bench arm or of the firmware update:
    its event loop would hold the test. A test that wants an answer replaces the function again."""

    def fail(*_args: object) -> bool:
        pytest.fail("the app opened a confirmation window that this test does not expect")

    monkeypatch.setattr(bench_arm, "run_confirm_box", fail)
    monkeypatch.setattr(firmware_panel, "run_confirm_box", fail)


def process_events(rounds: int = 3) -> None:
    app = qapp()
    for _ in range(rounds):
        app.processEvents()


class UiRig:
    """A main window with a proxy over ``FakeApp`` objects. The drain timer is off: the test
    drains the queue itself (``emit`` and ``drain``)."""

    def __init__(self, tmp_path: Path, *, fail_start: str | None = None) -> None:
        self.app = qapp()
        self.factory = fake.FakeFactory(fail_start=fail_start)
        self.proxy = AppProxy(self.factory, autostart_timer=False)
        self.store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
        # Not the default data root: the start-session window examines its sessions (#428).
        self.data_root = tmp_path / "data-root"
        self.window = MainWindow(
            self.proxy, Preferences(), store=self.store, data_root=self.data_root
        )
        self.window.confirm = lambda text: True  # type: ignore[method-assign]
        self.window.show()
        self.window.activateWindow()
        self.window.centralWidget().setFocus()
        process_events()

    @property
    def clock(self) -> fake.FakeClock:
        return self.factory.clock

    @property
    def fake_app(self) -> fake.FakeApp:
        return self.factory.app

    def start(
        self,
        name: str = "test",
        *,
        players: tuple[str, ...] = ("Jordan", "Pete"),
        club: str | None = "7i",
        ball: str | None = "normal",
        player: str | None = "Jordan",
        clubs: list[str] | None = None,
        mode: str | None = None,
        reference: ReferenceSettings | None = None,
    ) -> fake.FakeApp:
        params = SessionParams(
            name,
            None,
            players=players,
            club=club,
            ball=ball,
            player=player,
            mode=mode,
            reference=reference,
        )
        prefs = Preferences(clubs=clubs or list(Preferences().clubs), players=list(players))
        assert self.window.start_with(params, prefs)
        assert self.proxy.wait_worker(5.0)
        self.drain()
        assert self.proxy.running
        return self.fake_app

    def drain(self) -> int:
        count = self.proxy.drain()
        process_events()
        return count

    def emit(self, *events: Any) -> None:
        for event in events:
            self.fake_app.emit(event)
        self.drain()

    def sent(self) -> list[str]:
        return self.fake_app.command_names()

    def clear_sent(self) -> None:
        self.fake_app.commands.clear()

    def close(self) -> None:
        if self.proxy.state == "running":
            self.proxy.end_session()
            self.proxy.wait_worker(5.0)
            self.drain()
        self.window.close_after_end = False
        self.window.close()
        self.app.removeEventFilter(self.window)
        self.window.deleteLater()
        process_events()

    def __enter__(self) -> UiRig:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
