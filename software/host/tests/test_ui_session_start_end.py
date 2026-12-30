"""The short start of a session and the end of a session (issue #593; design 10.2)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QMessageBox, QPushButton
from test_ui_top_bar import armed
from ui_rig import UiRig, process_events, qapp

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.storage.reference import ReferenceSettings
from flopshot.ui.app import AppOptions, start_opengolfsim
from flopshot.ui.main_window import MainWindow
from flopshot.ui.page_frame import Page
from flopshot.ui.preferences import Preferences
from flopshot.ui.session_dialog import LESS_TEXT, MORE_TEXT, SessionDialog, params_of
from flopshot.ui.session_end import SAME_TEXT, counts_sentence

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
K = Qt.Key

ARMS = (cmd.Ready, cmd.BenchArm, cmd.ManualTrigger)
PREFS = Preferences(
    clubs=["Dr", "7i"],
    players=["Ann", "Bo"],
    name="range",
    club="7i",
    ball="radar",
    player="Bo",
    location="garage",
    light="LED",
    setup="1.2 m",
    reference=ReferenceSettings(ball="rpt", behind_ball_m=1.5),
    mode="opengolfsim",
)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


@pytest.fixture
def dialog() -> Iterator[SessionDialog]:
    qapp()
    d = SessionDialog(replace(PREFS), None)
    d.show()
    process_events()
    yield d
    d.close()
    d.deleteLater()


def in_the_dialog(window: MainWindow, act: Callable[[SessionDialog], None]) -> None:
    """Open the start-session window from the menu and do ``act`` in it."""
    seen: list[SessionDialog] = []

    def run() -> None:
        (found,) = [d for d in window.findChildren(SessionDialog) if d.isVisible()]
        seen.append(found)
        try:
            act(found)
        finally:
            if found.isVisible():
                found.reject()

    QTimer.singleShot(50, run)
    window.start_action.trigger()
    assert seen


def end(rig: UiRig, counts: dict[str, int] | None = None) -> None:
    rig.window.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert rig.proxy.state == "none"


# ---------------------------------------------------------------- the short form


def test_the_short_form_has_five_values(dialog: SessionDialog) -> None:
    for widget in (
        dialog.name_edit,
        dialog.player_combo,
        dialog.club_combo,
        dialog.ball_combo,
        dialog.mode_combo,
    ):
        assert widget.isVisible()
    hidden = (
        dialog.players_edit,
        dialog.clubs_edit,
        dialog.text_edit,
        dialog.location_edit,
        dialog.light_edit,
        dialog.setup_edit,
        dialog.reference_form,
    )
    assert not any(widget.isVisible() for widget in hidden)
    small = dialog.size()
    assert dialog.more_button.text() == MORE_TEXT
    dialog.more_button.click()
    assert all(widget.isVisible() for widget in hidden)  # the same window
    assert dialog.more_button.text() == LESS_TEXT and dialog.height() > small.height()
    dialog.more_button.click()
    assert not any(widget.isVisible() for widget in hidden) and dialog.size() == small


def test_the_values_behind_more_are_used_while_it_is_closed(dialog: SessionDialog) -> None:
    params = dialog.session_params()
    assert params == params_of(PREFS, None)
    assert (params.club, params.player, params.ball, params.mode) == (
        "7i",
        "Bo",
        "radar",
        "opengolfsim",
    )
    assert params.notes.location == "garage" and params.reference == PREFS.reference
    assert dialog.preferences() == PREFS


def test_a_problem_shows_at_its_field(dialog: SessionDialog) -> None:
    dialog.name_edit.setText(" ")
    dialog._on_ok()
    assert dialog.isVisible() and dialog.name_error.text() == "Type a session name."
    assert dialog.name_error.isVisible() and dialog.focusWidget() is dialog.name_edit
    assert not dialog.more_left.isVisible()
    gap = dialog.name_error.y() - dialog.name_edit.geometry().bottom()
    assert 0 <= gap <= 20
    dialog.name_edit.setText("x")
    assert not dialog.name_error.isVisible()


def test_a_problem_of_a_hidden_field_opens_more(dialog: SessionDialog) -> None:
    dialog.clubs_edit.setText(",")
    dialog.reference_form.behind_edit.setText("two")
    dialog._on_ok()
    assert dialog.more_left.isVisible() and dialog.clubs_error.isVisible()
    assert dialog.reference_error.isVisible() and "metres" in dialog.reference_error.text()
    assert dialog.focusWidget() is dialog.clubs_edit
    dialog.clubs_edit.setText("7i")
    dialog.reference_form.behind_edit.setText("2")
    assert dialog.error_text() == ""
    dialog._on_ok()
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_without_players_a_hint_tells_where_to_add_them() -> None:
    qapp()
    d = SessionDialog(Preferences(), None)
    d.show()
    assert d.no_players_label.isVisible() and MORE_TEXT in d.no_players_label.text()
    d.show_more(True)
    assert not d.no_players_label.isVisible()
    d.players_edit.setText("Ann")
    d.show_more(False)
    assert not d.no_players_label.isVisible() and d.player() == "Ann"
    d.close()


@pytest.mark.parametrize("field", ["name_edit", "club_combo", "more_button"])
def test_enter_starts_the_session_and_nothing_else(rig: UiRig, field: str) -> None:
    def act(d: SessionDialog) -> None:
        d.name_edit.setText("by enter")
        widget = getattr(d, field)
        widget.setFocus()
        QTest.keyClick(widget, K.Key_Return)

    in_the_dialog(rig.window, act)
    assert rig.proxy.wait_worker(5.0)
    rig.drain()
    assert rig.proxy.running and rig.proxy.params.name == "by enter"
    assert not [c for c in rig.fake_app.commands if isinstance(c, ARMS)]


def spy_stop(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    stops: list[int] = []
    monkeypatch.setattr(rig.window, "send_stop", lambda: stops.append(1))
    return stops


def test_esc_in_the_dialog_is_stop_and_closes_it(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Design 11: Esc is Stop in each window, then the window closes. It starts nothing."""
    stops = spy_stop(rig, monkeypatch)
    visible: list[bool] = []

    def act(d: SessionDialog) -> None:
        d.show_more(True)
        d.light_edit.setFocus()
        QTest.keyClick(d.light_edit, K.Key_Escape)
        visible.append(d.isVisible())

    in_the_dialog(rig.window, act)
    assert visible == [False] and stops == [1]
    assert rig.proxy.state == "none"


def test_esc_in_the_question_is_stop_and_no(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    assert rig.window.start_with(params_of(PREFS, None), replace(PREFS))
    rig.proxy.wait_worker(5.0)
    rig.drain()
    end(rig)
    del rig.window.confirm  # the real question
    stops = spy_stop(rig, monkeypatch)
    texts: list[str] = []

    def esc() -> None:
        (box,) = [w for w in rig.window.findChildren(QMessageBox) if w.isVisible()]
        texts.append(box.text())
        QTest.keyClick(box, K.Key_Escape)

    QTimer.singleShot(50, esc)
    rig.window.end_bar.same_button.click()
    assert '"range"' in texts[0] and stops == [1] and rig.proxy.state == "none"


# ---------------------------------------------------------------- the mode


def test_the_mode_of_the_last_session_is_the_next_default(rig: UiRig) -> None:
    window = rig.window
    modes: list[Any] = []
    look = lambda d: modes.append(d.mode_combo.currentData())  # noqa: E731
    in_the_dialog(window, look)
    rig.start(mode="opengolfsim")
    end(rig)
    in_the_dialog(window, look)
    rig.start(mode="opengolfsim")
    rig.emit(out.ModeChanged(1, "capture"))  # the user changed the mode in the session
    end(rig)
    in_the_dialog(window, look)
    assert modes == ["capture", "opengolfsim", "capture"]
    assert Preferences.load(rig.store).mode == "capture"


def test_the_option_opengolfsim_has_priority_over_the_last_mode(rig: UiRig) -> None:
    rig.start(mode="capture")
    end(rig)
    start_opengolfsim(rig.window, AppOptions(sim=True, opengolfsim=True))
    modes: list[Any] = []
    in_the_dialog(rig.window, lambda d: modes.append(d.mode_combo.currentData()))
    assert modes == ["opengolfsim"]


def test_the_option_opengolfsim_also_comes_first_for_the_same_values(rig: UiRig) -> None:
    rig.start(mode="capture")
    end(rig)
    start_opengolfsim(rig.window, AppOptions(sim=True, opengolfsim=True))
    asked: list[str] = []
    rig.window.confirm = lambda text: asked.append(text) or True  # type: ignore[method-assign]
    rig.window.same_action.trigger()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert "OpenGolfSim mode" in asked[0] and "Capture mode" not in asked[0]
    assert rig.proxy.running and rig.proxy.params.mode == "opengolfsim"
    assert rig.window.opengolfsim.wanted


def test_a_damaged_mode_gives_capture_mode(tmp_path: Path) -> None:
    store = QSettings(str(tmp_path / "p.ini"), QSettings.Format.IniFormat)
    assert Preferences.load(store).mode == "capture"
    store.setValue("mode", "simulator")
    assert Preferences.load(store).mode == "capture"


# ---------------------------------------------------------------- the end of a session


@pytest.mark.parametrize(
    ("counts", "text"),
    [
        (None, ""),
        ({}, ""),
        ({"shots": 0, "missed": 0}, "No shots."),
        ({"shots": 1, "pass": 1, "fail": 0}, "1 shot (1 passed the capture checks, 0 failed)."),
        (
            {
                "shots": 12,
                "missed": 1,
                "pass": 10,
                "fail": 2,
                "false_trigger": 2,
                "bad_capture": 1,
                "restarts": 1,
            },
            "12 shots (10 passed the capture checks, 2 failed), 1 missed shot, 2 false triggers, "
            "1 bad capture, 1 restart of the controller.",
        ),
        ({"shots": 0, "missed": 2}, "No shots, 2 missed shots."),
    ],
)
def test_the_counts_are_a_sentence(counts: Any, text: str) -> None:
    assert counts_sentence(counts) == text


def test_the_page_play_shows_the_end_and_the_two_buttons(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = rig.window
    assert not window.end_bar.isVisible() and window.labels_bar.isVisible()
    rig.start("range")
    size = window.minimumSizeHint()
    height = window.labels_place.height()
    end(rig)
    assert window.end_bar.isVisible() and not window.labels_bar.isVisible()
    assert window.end_bar.text_label.text().startswith('The session "range" ended')
    assert not [text for text in window.messages.entries() if "{" in text]
    assert window.labels_place.height() == height  # the other areas keep their height
    assert window.minimumSizeHint().width() <= size.width()
    for button in window.end_bar.findChildren(QPushButton):
        assert button.focusPolicy() is Qt.FocusPolicy.NoFocus
    opened: list[int] = []
    monkeypatch.setattr(SessionDialog, "exec", lambda _self: opened.append(1) or 0)
    window.end_bar.start_button.click()
    assert opened == [1]
    rig.start("next")
    assert not window.end_bar.isVisible() and window.labels_bar.isVisible()


def test_the_real_counts_are_a_sentence_in_the_message(rig: UiRig) -> None:
    from flopshot.ui.bridge import AppEnded

    rig.window.on_app_ended(AppEnded(True, "The session ended.", {"shots": 3, "missed": 1}, ()))
    assert rig.window.messages.entries()[0].endswith("The session ended. 3 shots, 1 missed shot.")
    rig.window.on_app_ended(AppEnded(False, "The session ended with errors.", None, ("disk",)))
    assert "with errors: read the messages." in rig.window.end_bar.text_label.text()


def test_the_same_values_start_after_one_question(rig: UiRig) -> None:
    window = rig.window
    asked: list[str] = []
    answers = [False, True]

    def confirm(text: str) -> bool:
        asked.append(text)
        return answers.pop(0)

    window.confirm = confirm  # type: ignore[method-assign]
    assert window.start_with(params_of(PREFS, None), replace(PREFS))
    rig.proxy.wait_worker(5.0)
    rig.drain()
    first = rig.proxy.params
    rig.emit(out.ModeChanged(1, "capture"))
    end(rig)
    window.end_bar.same_button.click()  # "No": nothing starts
    assert rig.proxy.state == "none" and window.end_bar.isVisible()
    window.end_bar.same_button.click()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert rig.proxy.running and len(asked) == 2 and '"range"' in asked[0]
    assert rig.proxy.params == replace(
        first, mode="capture", data_root=rig.data_root
    )  # the mode of the session that ended
    assert not [c for c in rig.fake_app.commands if isinstance(c, ARMS)]


def test_the_menu_entry_needs_an_earlier_start(rig: UiRig) -> None:
    window = rig.window
    assert window.same_action in window.session_menu.actions()
    assert window.same_action.text() == SAME_TEXT and not window.same_action.isEnabled()
    rig.start("one")
    assert not window.same_action.isEnabled()  # a session runs
    end(rig)
    assert window.same_action.isEnabled()
    # Also in the next run of the app: the store has the values.
    again = MainWindow(rig.proxy, Preferences.load(rig.store), store=rig.store)
    assert again.same_action.isEnabled()
    rig.app.removeEventFilter(again)
    again.close()
    again.deleteLater()


def test_a_start_that_failed_keeps_the_end_bar(rig: UiRig) -> None:
    window = rig.window
    rig.factory.fail_start = "the port is in use"
    window.start_with(params_of(PREFS, None), replace(PREFS))
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert not window.end_bar.isVisible()  # no session ended before
    rig.factory.fail_start = None
    rig.start("range")
    end(rig)
    text = window.end_bar.text_label.text()
    rig.factory.fail_start = "the port is in use"
    window.end_bar.same_button.click()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert rig.proxy.state == "none"
    assert window.end_bar.isVisible() and not window.labels_bar.isVisible()
    assert window.end_bar.text_label.text() == text and '"range"' in text
    rig.factory.fail_start = None
    window.end_bar.same_button.click()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert rig.proxy.running and window.labels_bar.isVisible()


def test_a_session_that_only_continued_gives_no_same_values(rig: UiRig, tmp_path: Path) -> None:
    window = rig.window
    params = replace(params_of(Preferences(), None), continue_folder=tmp_path / "old")
    assert window.start_with(params, Preferences())
    rig.proxy.wait_worker(5.0)
    rig.drain()
    end(rig)
    assert not window.same_action.isEnabled() and not window.end_bar.same_button.isVisible()
    assert window.end_bar.start_button.isVisible()
    window.start_same_session()  # nothing to start
    assert rig.proxy.state == "none"
    again = MainWindow(rig.proxy, Preferences.load(rig.store), store=rig.store)
    assert not again.same_action.isEnabled()  # also in the next run of the app
    rig.app.removeEventFilter(again)
    again.close()
    again.deleteLater()
    # A new start with the form gives them. A later session that continues keeps them.
    rig.start("one")
    end(rig)
    assert window.same_action.isEnabled() and window.end_bar.same_button.isVisible()
    assert window.start_with(params, window.prefs)
    rig.proxy.wait_worker(5.0)
    rig.drain()
    end(rig)
    assert window.same_action.isEnabled() and window.end_bar.same_button.isVisible()


def test_space_and_enter_push_no_button_after_the_end(rig: UiRig) -> None:
    rig.start("one")
    end(rig)
    for page in Page:
        rig.window.show_page(page)
        for key in (K.Key_Space, K.Key_Return, K.Key_R):
            QTest.keyClick(rig.window.centralWidget(), key)
    process_events()
    assert rig.proxy.state == "none"


def test_a_start_is_refused_while_a_session_is_open(rig: UiRig) -> None:
    rig.start("one")
    rig.emit(armed(rig.proxy.now_ns()))
    rig.clear_sent()
    rig.window.start_same_session()
    rig.window.start_session_dialog()
    assert rig.proxy.params.name == "one" and rig.sent() == []


def test_a_start_begins_with_the_kept_arm_time_in_the_box(rig: UiRig) -> None:
    from flopshot.ui.preferences import save_arm_time

    save_arm_time(rig.store, 90)
    rig.start("one")
    end(rig)
    box = rig.window.session_box
    assert box.arm_time_label.text() == "Arm time 90 s (last session)"
