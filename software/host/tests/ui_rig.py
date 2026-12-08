"""Helpers of the Qt tests (test_ui_*): the QApplication, the fake app and the main window.

The tests use ``flopshot.ui.fake``: the stand-ins of the milestone 4 contract names are
installed in the core modules if the core does not have them yet.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from flopshot.core.app import SessionParams  # noqa: E402
from flopshot.ui import fake  # noqa: E402
from flopshot.ui.bridge import AppProxy  # noqa: E402
from flopshot.ui.main_window import MainWindow  # noqa: E402
from flopshot.ui.preferences import Preferences  # noqa: E402

STAND_INS = fake.install_stand_ins()


def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(["flopshot-tests"])
    assert isinstance(app, QApplication)
    return app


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
        self.window = MainWindow(self.proxy, Preferences(), store=self.store)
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
        players: tuple[str, ...] = ("Justin", "Pete"),
        club: str | None = "7i",
        ball: str | None = "normal",
        player: str | None = "Justin",
        clubs: list[str] | None = None,
    ) -> fake.FakeApp:
        params = SessionParams(name, None, players=players, club=club, ball=ball, player=player)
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
