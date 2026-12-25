"""The offer to continue a session with no end (issue #428, ui/continue_offer.py), the
start-session window with it, and the main window after a continue."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from integration_rig import SimSetup
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog, QDialogButtonBox
from test_storage_factory import missed_record, shot_record
from test_ui_end_to_end import EndToEnd
from ui_rig import UiRig, process_events, qapp

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.storage import recovery
from flopshot.storage.reader import read_events, read_session, read_session_info
from flopshot.storage.recovery import find_open_sessions
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter
from flopshot.ui import continue_offer
from flopshot.ui.continue_offer import SYNTHETIC_TEXT, ContinueOffer
from flopshot.ui.main_window import EARLIER_TEXT, MainWindow
from flopshot.ui.preferences import Preferences
from flopshot.ui.session_dialog import SessionDialog
from flopshot.ui.shot_data_row import no_data_entry

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

T0 = "2026-12-20T19:32:05.000000Z"


def crashed(root: Path, name: str, day: int = 20, records: int = 1, **kw: Any) -> Path:
    """A session with no end; its last record is complete but still ``.partial``."""
    start = datetime(2026, 12, day, 19, tzinfo=UTC)
    s = Session.create(root, name, computer="PC", now=lambda: T0, start=start, **kw)
    writer = StorageWriter(s.folder, s.events)
    for _ in range(records):
        assert writer.write_now(shot_record(s.allocate_record("shot"))).ok
    s.close()
    if records:
        done = s.records_dir / f"{records:04d}_shot"
        done.rename(done.with_name(done.name + ".partial"))
    return s.folder


def offer_of(root: Path) -> ContinueOffer:
    qapp()
    offer = ContinueOffer(root)
    assert offer.wait_idle()
    return offer


# ------------------------------------------------------------ the widget


def test_offer_is_hidden_without_a_session(tmp_path: Path) -> None:
    Session.create(tmp_path, "ended").end()
    for root in (tmp_path, tmp_path / "no-folder"):
        offer = offer_of(root)
        assert offer.isHidden() and offer.offered == []
        assert offer.selected_folder() is None and offer.session_params() is None
        assert not offer.continue_button.isEnabled() and not offer.end_button.isEnabled()
        offer.stop()


def test_offer_shows_the_sessions_and_completes_their_records(tmp_path: Path) -> None:
    old = crashed(tmp_path, "old", 20, records=2, players=["Ann"])
    new = crashed(tmp_path, "new", 21)
    (old / "records" / "0003_shot.partial").mkdir()
    offer = offer_of(tmp_path)
    assert not offer.isHidden()
    titles = [offer.list.item(i).text() for i in range(offer.list.count())]
    assert titles[0].startswith("new ") and titles[0].endswith(" 1 record")
    assert titles[1].startswith("old ") and titles[1].endswith(" 2 records, 1 not complete")
    # The complete records are visible now, also without a continue. There is no end.
    assert [r.number for r in read_session(old).records] == [1, 2]
    assert read_session_info(old).end_utc is None and read_session_info(new).end_utc is None
    assert offer.selected_folder() == new
    assert "no session calibration" in offer.detail_label.text()
    got: list[Path] = []
    offer.continue_requested.connect(got.append)
    offer.list.setCurrentRow(1)
    offer.continue_button.click()
    assert got == [old]
    params = offer.session_params()
    assert params is not None and params.continue_folder == old
    assert (params.name, params.data_root, list(params.players)) == ("old", tmp_path, ["Ann"])
    assert (params.club, params.ball, params.player) == (None, None, None)
    offer.stop()


def test_offer_ends_a_session(tmp_path: Path) -> None:
    folder = crashed(tmp_path, "one", 20)
    other = crashed(tmp_path, "two", 21)
    offer = offer_of(tmp_path)
    offer.list.setCurrentRow(1)
    offer.end_button.click()
    assert not offer.continue_button.isEnabled()  # the worker has the session
    assert offer.wait_idle()
    info = read_session_info(folder)
    assert info.end_utc == T0 and info.counts.shots == 1
    events, _ = read_events(folder / "events.jsonl")
    assert events[-1] == {"utc": T0, "type": "session_end", "recovered": True}
    assert offer.selected_folder() == other and offer.list.count() == 1
    offer.end_button.click()
    assert offer.wait_idle()
    assert offer.isHidden() and find_open_sessions(tmp_path) == []
    offer.stop()


def test_offer_shows_an_error_and_continues(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    crashed(tmp_path, "one")

    def fail(folder: Path) -> None:
        raise OSError("disk error")

    monkeypatch.setattr(continue_offer, "complete_session", fail)
    offer = offer_of(tmp_path)
    assert offer.list.count() == 1  # the offer comes also without the completion
    monkeypatch.setattr(continue_offer, "end_open_session", fail)
    offer.end_button.click()
    assert offer.wait_idle()
    assert offer.detail_label.text() == "Not done: disk error"
    assert offer.continue_button.isEnabled() and offer.end_button.isEnabled()
    offer.stop()


def test_offer_does_not_continue_a_synthetic_session(tmp_path: Path) -> None:
    crashed(tmp_path, "played", extra={"synthetic": {"seed": 7}})
    offer = offer_of(tmp_path)
    assert offer.detail_label.text() == SYNTHETIC_TEXT
    assert not offer.continue_button.isEnabled() and offer.end_button.isEnabled()
    offer.stop()


# ------------------------------------------------------------ the start-session window


def test_dialog_continues_a_session(tmp_path: Path) -> None:
    qapp()
    folder = crashed(tmp_path, "old session")
    prefs = Preferences(name="next", players=["Bo"])
    dialog = SessionDialog(prefs, tmp_path, offer_root=tmp_path)
    assert dialog.offer is not None and dialog.offer.wait_idle()
    dialog.name_edit.setText("")  # the form is not used
    dialog.offer.continue_button.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    params = dialog.session_params()
    assert params.continue_folder == folder and params.name == "old session"
    assert dialog.preferences() == prefs  # the values of the next new session stay
    assert dialog.offer._jobs.closed


def test_dialog_starts_a_new_session_with_an_offer(tmp_path: Path) -> None:
    app = qapp()
    folder = crashed(tmp_path, "old")
    dialog = SessionDialog(Preferences(name="new"), tmp_path, offer_root=tmp_path)
    assert dialog.offer is not None
    dialog.show()
    assert dialog.offer.wait_idle()
    process_events()
    assert dialog.offer.isVisible()
    assert dialog.focusWidget() is dialog.name_edit
    ok = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
    assert ok.isDefault() and not dialog.offer.continue_button.isDefault()
    assert dialog.sizeHint().height() <= 700  # it fits a 1366 x 768 screen
    ok.click()
    params = dialog.session_params()
    assert params.continue_folder is None and params.name == "new"
    assert read_session_info(folder).end_utc is None  # no end without an action of the user
    app.processEvents()


def test_dialog_without_an_offer_root_reads_no_data_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(*args: object) -> None:
        raise AssertionError("no data root")

    monkeypatch.setattr(recovery, "find_open_sessions", refuse)
    monkeypatch.setattr(continue_offer, "find_open_sessions", refuse)
    qapp()
    assert SessionDialog(Preferences(), None).offer is None


# ------------------------------------------------------------ the main window


def test_main_window_shows_the_earlier_records(tmp_path: Path) -> None:
    with UiRig(tmp_path) as rig:
        rig.start("continued")
        missed = missed_record(2)
        rig.emit(
            out.SessionContinued(0, "folder", 12, (shot_record(1), missed), "The text."),
            out.CurrentValues(0, "PW", "radar", "Pete"),
            out.SessionCountsEvent(0, 1, 1, 2, 0, 12, 1),
        )
        window: MainWindow = rig.window
        assert window.history.button_texts()[0].startswith("#0002 MISSED")
        assert window.history.button_texts()[1].startswith("#0001 PASS")
        assert window.shot_data[1] == no_data_entry(EARLIER_TEXT)
        assert window.mapper.current == {"club": "PW", "ball": "radar", "player": "Pete"}
        window.history.click(1)
        assert window.shown_number == 1
        assert any("The text." in text for text in window.messages.entries())
        # The next session starts with an empty window.
        rig.proxy.end_session()
        rig.proxy.wait_worker(5.0)
        rig.drain()
        assert window.history.summaries != []
        rig.start("new")
        assert window.history.summaries == [] and window.shot_data == {}


def test_continue_from_the_start_window_to_the_record(tmp_path: Path, sim_setup: SimSetup) -> None:
    """The complete path: the window finds the session after a crash, the user continues it,
    the simulator gives a shot, and the session ends."""
    folder = crashed(tmp_path, "crashed", players=["Ann"])
    ui = EndToEnd(tmp_path, sim_setup)
    window = ui.window

    def push() -> None:
        dialog = window.findChild(SessionDialog)
        assert dialog is not None and dialog.offer is not None
        if not dialog.offer.wait_idle():
            dialog.reject()
            return
        dialog.offer.continue_button.click()

    QTimer.singleShot(50, push)
    window.start_session_dialog()
    ui.wait(lambda: ui.proxy.running, what="the session runs")
    assert ui.proxy.session.folder == folder
    assert window.history.button_texts()[0].startswith("#0001")
    assert window.labels_bar.current("club") == shot_record(1).labels.club
    ui.wait(
        lambda: window.status_row.link_status is not None and window.status_row.link_status.ready,
        what="the link is ready",
    )
    ui.wait(lambda: len(window.status_row.cameras) == 2, what="the cameras")
    ui.ctl.test_ready()
    ui.proxy.command(cmd.ManualTrigger())
    ui.wait(lambda: 2 in window.records, what="record 2")
    window.end_session()
    ui.wait(lambda: ui.proxy.state == "none", timeout=30, what="the end")
    ui.close()
    data = read_session(folder)
    assert [r.number for r in data.records] == [1, 2] and data.info.end_utc is not None
    assert data.info.counts.shots == 2
    assert [p.name for p in tmp_path.iterdir() if (p / "session.json").exists()] == [folder.name]
