"""The start-session window (design 10.2) and the stored preferences."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QDialog
from ui_rig import qapp

from flopshot.core.app import SessionParams
from flopshot.ui.keys import DEFAULT_CLUBS
from flopshot.ui.preferences import Preferences, split_list
from flopshot.ui.session_dialog import SessionDialog

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


def test_default_club_list_of_the_contract() -> None:
    assert list(DEFAULT_CLUBS) == [
        "Dr", "3w", "5w", "4h", "4i", "5i", "6i", "7i", "8i", "9i",
        "PW", "GW", "SW", "LW", "Putter",
    ]  # fmt: skip
    assert Preferences().clubs == list(DEFAULT_CLUBS)


def test_dialog_builds_session_params(tmp_path: Path) -> None:
    qapp()
    dialog = SessionDialog(Preferences(), tmp_path / "data")
    dialog.name_edit.setText("  driver-tests ")
    dialog.players_edit.setText("Jordan, Pete,, Jordan")
    dialog.player_combo.setCurrentText("Pete")
    dialog.clubs_edit.setText("Dr, 7i, PW")
    dialog.club_combo.setCurrentText("7i")
    dialog.ball_combo.setCurrentText("radar")
    dialog.location_edit.setText("garage")
    dialog.light_edit.setText("LED panel")
    dialog.setup_edit.setText("cameras 1.2 m")
    dialog.text_edit.setPlainText("first test")
    params = dialog.session_params()
    assert isinstance(params, SessionParams)
    assert params.name == "driver-tests"
    assert params.data_root == tmp_path / "data"
    assert list(params.players) == ["Jordan", "Pete"]
    assert (params.club, params.ball, params.player) == ("7i", "radar", "Pete")
    notes = params.notes
    assert (notes.location, notes.light, notes.setup, notes.text) == (
        "garage",
        "LED panel",
        "cameras 1.2 m",
        "first test",
    )
    assert dialog.clubs() == ["Dr", "7i", "PW"]
    prefs = dialog.preferences()
    assert prefs.clubs == ["Dr", "7i", "PW"] and prefs.players == ["Jordan", "Pete"]


def test_dialog_without_player_and_club(tmp_path: Path) -> None:
    qapp()
    dialog = SessionDialog(Preferences(), None)
    params = dialog.session_params()
    assert params.player is None and params.club is None and params.ball == "normal"
    assert params.data_root is None


def test_dialog_lists_follow_the_text(tmp_path: Path) -> None:
    qapp()
    dialog = SessionDialog(Preferences(players=["A"], player="A"), None)
    assert dialog.player() == "A"
    dialog.players_edit.setText("B, C")
    assert [dialog.player_combo.itemText(i) for i in range(dialog.player_combo.count())] == [
        "(none)",
        "B",
        "C",
    ]
    dialog.clubs_edit.setText("Dr")
    assert dialog.club_combo.count() == 2


def test_dialog_refuses_an_empty_name_or_club_list() -> None:
    qapp()
    dialog = SessionDialog(Preferences(), None)
    dialog.name_edit.setText(" ")
    dialog._on_ok()
    assert dialog.result() != QDialog.DialogCode.Accepted
    assert dialog.error_label.text() == "Type a session name."
    dialog.name_edit.setText("x")
    dialog.clubs_edit.setText(" , ")
    assert dialog.validate() == "Type at least one club in the club list."
    dialog.clubs_edit.setText("7i")
    dialog._on_ok()
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_preferences_are_stored(tmp_path: Path) -> None:
    qapp()
    store = QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat)
    assert Preferences.load(store) == Preferences()
    prefs = Preferences(
        clubs=["Dr", "PW"], players=["Ann"], name="n", club="PW", ball="radar", player="Ann"
    )
    prefs.location = "garage"
    prefs.save(store)
    again = Preferences.load(QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat))
    assert again == prefs


def test_split_list() -> None:
    assert split_list(" a, b ,,a\nc ") == ["a", "b", "c"]
    assert split_list("") == []
