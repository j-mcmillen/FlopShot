"""Helpers of the Qt tests (test_ui_*): the QApplication, the fake app and the main window.

The tests use ``flopshot.ui.fake`` (a fake ``CaptureApp``) with the real commands and outputs
of the core.
"""

from __future__ import annotations

import gc
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from flopshot.core.app import SessionParams  # noqa: E402
from flopshot.ui import fake  # noqa: E402
from flopshot.ui.bridge import AppProxy  # noqa: E402
from flopshot.ui.main_window import MainWindow  # noqa: E402
from flopshot.ui.preferences import Preferences  # noqa: E402


def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication(["flopshot-tests"])
    assert isinstance(app, QApplication)
    return app


@pytest.fixture(autouse=True)
def qt_objects_end_in_the_ui_thread() -> Iterator[None]:
    """Delete the Qt objects of a test in the UI thread, after the test.

    ``processEvents`` does not run ``deleteLater``, and Python can collect garbage in any
    thread: a widget, a QTimer or an AppProxy that only Python owns could then be deleted in a
    core or camera thread, which can block the UI thread (a hang of the end-to-end tests).
    Each test module imports this fixture (autouse)."""
    yield
    gc.collect()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()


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
