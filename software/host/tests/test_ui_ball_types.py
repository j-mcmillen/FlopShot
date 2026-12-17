"""The ball types in the lists of the user interface (issue #135).

Each list where the user selects the ball type has the four values, in the order of
``BALL_TYPES``: the start-session window, the labels bar of the main window and the label
panel of the shot browser. A stored preference of an old app ("normal" or "radar") reads as
before. A value from outside the list (a ball type of a later app) is shown as it is.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QSettings
from ui_rig import qapp

from flopshot.storage.model import BALL_TYPES
from flopshot.ui.browser_edit import NONE_TEXT, EditPanel
from flopshot.ui.labels_bar import LabelsBar
from flopshot.ui.preferences import Preferences
from flopshot.ui.session_dialog import SessionDialog

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

ALL = ["normal", "radar", "marked", "radar-marked"]


def items(combo: object) -> list[str]:
    return [combo.itemText(i) for i in range(combo.count())]  # type: ignore[attr-defined]


@pytest.mark.parametrize("ball", ALL)
def test_session_dialog_has_each_ball_type(ball: str) -> None:
    qapp()
    dialog = SessionDialog(Preferences(ball=ball), None)
    assert items(dialog.ball_combo) == ALL
    assert dialog.ball_combo.currentText() == ball  # from the preferences
    assert dialog.session_params().ball == ball
    assert dialog.preferences().ball == ball


@pytest.mark.parametrize(
    ("stored", "read"),
    [*((b, b) for b in ALL), ("golf", "normal"), (None, "normal")],
)
def test_preferences_ball(tmp_path: Path, stored: str | None, read: str) -> None:
    """A test settings file in tmp_path, not the real settings of the app."""
    qapp()
    path = str(tmp_path / "p.ini")
    store = QSettings(path, QSettings.Format.IniFormat)
    if stored is not None:
        store.setValue("ball", stored)
        store.sync()
    assert Preferences.load(QSettings(path, QSettings.Format.IniFormat)).ball == read


def test_labels_bar_has_each_ball_type() -> None:
    qapp()
    bar = LabelsBar()
    assert items(bar.combos["ball"]) == [NONE_TEXT, *ALL]
    for ball in BALL_TYPES:
        bar.set_current(None, ball, None)
        assert bar.current("ball") == ball
    assert items(bar.combos["ball"]) == [NONE_TEXT, *ALL]  # no value added


def record(ball: str | None, number: int = 1) -> SimpleNamespace:
    return SimpleNamespace(
        session_folder=Path("s"),
        session_name="s",
        number=number,
        kind="shot",
        club="7i",
        ball=ball,
        player=None,
        note="",
        false_trigger=False,
        bad_capture=False,
        can_undo=False,
    )


def test_browser_edit_panel_has_each_ball_type() -> None:
    qapp()
    panel = EditPanel()
    asked: list[tuple[str, object]] = []
    panel.edit_requested.connect(lambda field, value, _records: asked.append((field, value)))
    assert items(panel.ball) == [NONE_TEXT, *ALL]
    for number, ball in enumerate(ALL, start=1):
        panel.show_records([record(ball, number)])
        assert panel.ball.currentText() == ball
    panel.show_records([record("normal", 9)])
    panel.ball.textActivated.emit("radar-marked")
    assert asked == [("ball", "radar-marked")]


def test_browser_edit_panel_shows_an_unknown_ball_type() -> None:
    """A ball type of a later app: the panel shows it, and removes it for the next record."""
    qapp()
    panel = EditPanel()
    panel.show_records([record("future-ball", 1)])
    assert panel.ball.currentText() == "future-ball"
    assert items(panel.ball) == [NONE_TEXT, *ALL, "future-ball"]
    panel.show_records([record(None, 2)])
    assert panel.ball.currentText() == NONE_TEXT
    assert items(panel.ball) == [NONE_TEXT, *ALL]
