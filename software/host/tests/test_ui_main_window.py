"""The main window: status, countdown, verdict, images, checks, radar, history, missed shot,
labels, fault window, session start and end, other windows (issues #32, #33, #34)."""

from __future__ import annotations

import sys
import types
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from ui_rig import UiRig, process_events

from flopshot.core import outputs as out
from flopshot.storage.model import Labels
from flopshot.storage.reader import read_record
from flopshot.ui import fake, style
from flopshot.ui.history import HISTORY_LENGTH
from flopshot.ui.keys import Action
from flopshot.ui.main_window import RECORDS_IN_MEMORY

S = 1_000_000_000
EXAMPLE_RECORD = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "examples"
    / "shot-record"
    / "2026-12-20_143005_example"
    / "records"
    / "0001_shot"
)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


def arm(now: int, state: str = "armed", **kw: object) -> fake.ArmState:
    return fake.ArmState(now, state in ("armed", "bench"), kw.pop("text", state), state, **kw)  # type: ignore[arg-type]


# ---------------------------------------------------------------- status row (#32)


def test_status_row_shows_connections_and_disk(rig: UiRig) -> None:
    rig.start()
    row = rig.window.status_row
    assert row.controller_label.text() == "Controller -"
    rig.emit(
        out.LinkStatus(1, True, True, "ready", {"fw": "0.4.0", "proto": 2}),
        out.CameraStatus(1, "a", True, "trigger", "camera A open"),
        out.CameraStatus(1, "b", False, None, "camera B lost"),
        out.DiskStatusEvent(1, 8.4, "low", True, "8 GB free: low"),
    )
    assert row.controller_label.text() == "Controller OK fw 0.4.0"
    assert row.camera_labels["a"].text() == "Camera A OK trigger"
    assert row.camera_labels["b"].text() == "Camera B DISCONNECTED"
    assert style.FAIL in row.camera_labels["b"].styleSheet()
    assert row.disk_label.text() == "8 GB free"
    assert style.WARNING in row.disk_label.styleSheet()
    rig.emit(out.LinkStatus(2, False, False, "port lost"))
    assert row.controller_label.text() == "Controller DISCONNECTED"
    assert any("port lost" in e for e in rig.window.messages.entries())


def test_arm_countdown_and_auto_time(rig: UiRig) -> None:
    rig.start()
    now = rig.clock.value
    rig.emit(arm(now, arm_end_ns=now + 287 * S, auto_end_ns=now + 41 * 60 * S, can_arm=True))
    row = rig.window.status_row
    assert row.arm_label.text() == "ARMED 287 s"
    assert style.ARMED in row.arm_label.styleSheet()
    assert row.auto_label.text() == "auto 41 min"
    assert rig.window.session_row.auto_label.text() == "auto 41 min"
    rig.clock.advance(10.5)
    rig.window.tick()
    assert row.arm_label.text() == "ARMED 277 s"
    rig.clock.advance(300)
    rig.window.tick()
    assert row.arm_label.text() == "ARMED 0 s"
    rig.emit(arm(rig.clock.value, "idle", can_arm=True))
    assert row.arm_label.text() == "NOT ARMED"
    assert row.auto_label.text() == "auto -"


def test_arm_states_and_the_reason_why_it_cannot_arm(rig: UiRig) -> None:
    rig.start()
    now = rig.clock.value
    row = rig.window.status_row
    rig.emit(arm(now, "idle", can_arm=False, reason="the setup preview is open"))
    assert row.arm_label.text() == "NOT ARMED"
    assert "Cannot arm: the setup preview is open" in row.arm_label.toolTip()
    assert rig.window.session_row.reason_label.text() == "Cannot arm: the setup preview is open"
    rig.emit(arm(now, "bench", arm_end_ns=now + 60 * S))
    assert row.arm_label.text() == "ARMED (bench test) 60 s"
    assert rig.window.session_row.reason_label.text() == ""
    rig.emit(arm(now, "stopped"))
    assert row.arm_label.text() == "NOT ARMED (stopped)"
    rig.emit(arm(now, "fault", reason="fault not acknowledged"))
    assert row.arm_label.text() == "FAULT - NOT ARMED"


def test_link_lost_while_armed_says_the_strobe_stays_armed(rig: UiRig) -> None:
    rig.start()
    now = rig.clock.value
    rig.emit(out.LinkStatus(now, True, True, "ok"), arm(now, arm_end_ns=now + 120 * S))
    rig.emit(out.LinkStatus(now, False, False, "lost"))
    label = rig.window.status_row.arm_label
    assert label.text() == "ARMED 120 s (link lost)"
    assert "stays armed until the end of the arm time" in label.toolTip()


def test_session_row_counts(rig: UiRig) -> None:
    rig.start("driver-tests")
    rig.emit(fake.SessionCountsEvent(1, 37, 94.4, 2, 40, 1))
    row = rig.window.session_row
    texts = [
        row.name_label.text(),
        row.passes_label.text(),
        row.radar_label.text(),
        row.false_label.text(),
        row.shots_label.text(),
    ]
    assert texts == [
        "Session: driver-tests",
        "passes in a row 37",
        "radar start 94 %",
        "false triggers 2",
        "shots 40  missed 1",
    ]


# ---------------------------------------------------------------- last-shot view (#33)


@pytest.mark.parametrize(
    ("record", "text", "colour"),
    [
        (lambda: fake.make_shot_record(42), "PASS", style.PASS),
        (lambda: fake.make_shot_record(41, verdict="fail"), "FAIL", style.FAIL),
        (lambda: fake.make_missed_record(40), "MISSED", style.MISSED),
        (
            lambda: fake.make_missed_record(39, status="incomplete"),
            "MISSED (incomplete)",
            style.MISSED,
        ),
    ],
)
def test_verdict_colours(rig: UiRig, record: object, text: str, colour: str) -> None:
    rig.start()
    rig.emit(fake.completed(record()))  # type: ignore[operator]
    bar = rig.window.verdict_bar
    assert bar.verdict_text == text
    assert colour in bar.verdict_label.styleSheet()


def test_record_fills_images_checks_and_radar(rig: UiRig) -> None:
    rig.start()
    rig.emit(fake.completed(fake.make_shot_record(42)))
    w = rig.window
    assert w.image_pair.views["a"].has_image and w.image_pair.views["b"].has_image
    assert "640x400 png-gray8" in w.image_pair.captions["a"].text()
    rows = w.checks_list.rows()
    assert rows[0] == ("ok", "frame_a", True)  # required: bold
    assert ("ok", "trigger_source", False) in rows
    series = w.radar_plot.series
    assert series is not None and series.has_radar and len(series.t_ms) == 7200
    names = {name for name, _ in series.markers}
    assert names == {"trigger", "radar detection", "impact (mic)", "camera trigger", "flash"}
    assert series.det is not None and len(series.det) == 30
    info = w.verdict_bar.info_label.text()
    assert "#0042" in info and "radar trigger" in info
    assert "Club 7i" in w.verdict_bar.labels_label.text()


def test_failed_shot_without_frame_b(rig: UiRig) -> None:
    rig.start()
    rig.emit(fake.completed(fake.make_shot_record(41, verdict="fail")))
    w = rig.window
    assert w.image_pair.views["a"].has_image
    assert not w.image_pair.views["b"].has_image
    assert "missing" in w.image_pair.captions["b"].text()
    assert ("FAIL", "frame_b", True) in w.checks_list.rows()
    assert w.history.button_texts()[0] == "#0041 FAIL no frame B"


def test_the_example_record_of_the_format_document(rig: UiRig) -> None:
    rig.start()
    record = read_record(EXAMPLE_RECORD, load_images=True)
    rig.emit(fake.completed(record))
    w = rig.window
    assert w.verdict_bar.verdict_text == (record.verdict or "").upper()
    assert w.image_pair.views["a"].has_image
    series = w.radar_plot.series
    assert series is not None and series.has_radar
    assert ("trigger", 0.0) in series.markers
    assert len([m for m in series.markers if m[0] == "flash"]) == 3


def test_missed_record_radar_and_no_images(rig: UiRig) -> None:
    rig.start()
    rig.emit(fake.completed(fake.make_missed_record(40)))
    w = rig.window
    assert not w.image_pair.views["a"].has_image
    series = w.radar_plot.series
    assert series is not None and series.zero == "key press"
    assert series.t_ms[0] == pytest.approx(-2000.0)
    assert series.det is not None and len(series.det) == 400
    assert w.checks_list.rows()[0][1] == "Missed-shot record: status ok"


def test_image_zoom_and_fit(rig: UiRig) -> None:
    rig.start()
    rig.emit(fake.completed(fake.make_shot_record(42)))
    view = rig.window.image_pair.views["a"]
    fitted = view.zoom
    centre = QPointF(view.viewport().rect().center())
    wheel = QWheelEvent(
        centre,
        QPointF(view.mapToGlobal(centre.toPoint())),
        QPoint(0, 0),
        QPoint(0, 240),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(view.viewport(), wheel)
    assert view.zoom == pytest.approx(fitted * 1.25**2)
    assert not view.fit_mode
    rig.window.image_pair.fit_button.click()
    assert view.zoom == pytest.approx(fitted)
    assert view.fit_mode


def test_jpeg_payload_is_decoded() -> None:
    import cv2

    from flopshot.ui.images import to_qimage

    ok, data = cv2.imencode(".jpg", fake.synthetic_image())
    assert ok
    image = to_qimage(data.tobytes())
    assert image is not None and (image.width(), image.height()) == (640, 400)
    assert to_qimage(b"not a jpeg") is None
    assert to_qimage(None) is None


# ---------------------------------------------------------------- history strip


def test_history_keeps_ten_summaries_and_three_records(rig: UiRig) -> None:
    rig.start()
    for n in range(1, 13):
        rig.emit(fake.completed(fake.make_shot_record(n, verdict="fail" if n == 5 else "pass")))
    w = rig.window
    texts = w.history.button_texts()
    assert len(texts) == HISTORY_LENGTH
    assert texts[0] == "#0012 PASS 7i" and texts[-1] == "#0003 PASS 7i"
    assert list(w.records) == list(range(13 - RECORDS_IN_MEMORY, 13))
    w.history.click(7)  # record 5: only the summary
    process_events()
    assert w.shown_number == 5
    assert w.verdict_bar.verdict_text == "FAIL"
    assert "(summary only)" in w.verdict_bar.info_label.text()
    assert not w.image_pair.views["a"].has_image
    assert w.checks_list.rows()[0][:2] == ("FAIL", "frame_b")
    w.history.click(1)  # record 11: in memory
    process_events()
    assert w.shown_number == 11
    assert w.image_pair.views["a"].has_image
    assert "(summary only)" not in w.verdict_bar.info_label.text()
    rig.emit(fake.completed(fake.make_shot_record(13)))
    assert w.shown_number == 13  # a new record is shown at once


# ---------------------------------------------------------------- missed shot (#34)


def test_missed_shot_progress_and_wait_message(rig: UiRig) -> None:
    app = rig.start()
    rig.window.buttons[Action.MISSED].click()
    assert app.command_names() == ["UserActivity", "MissedShot"]
    bar = rig.window.verdict_bar
    rig.emit(out.DumpProgress(1, 43, 500, 1067, 0, 12, "receiving data"))
    assert bar.dump_label.isVisibleTo(rig.window)
    assert bar.dump_label.text() == "#0043 Missed shot: receiving data"
    assert (bar.dump_bar.value(), bar.dump_bar.maximum()) == (500, 1079)
    QTest.keyClick(rig.window.centralWidget(), Qt.Key.Key_M)
    rig.emit(out.Message(2, "warning", "core", "A missed-shot transfer is in progress. Wait."))
    assert "Wait" in rig.window.messages.line.text()
    rig.emit(out.DumpProgress(3, 43, 1067, 1067, 12, 12, "receiving data"))
    assert bar.dump_bar.value() == 1079
    rig.emit(fake.completed(fake.make_missed_record(43)))
    assert not bar.dump_label.isVisibleTo(rig.window)
    assert bar.verdict_text == "MISSED"


def test_dump_progress_with_unknown_size() -> None:
    from flopshot.ui.last_shot import dump_progress_text

    text, value, maximum = dump_progress_text(out.DumpProgress(1, 7, 10, None, 0, None, "waiting"))
    assert (value, maximum) == (0, 0)
    assert "radar 10/?" in text.lower()


# ---------------------------------------------------------------- labels (#34)


def test_labels_changed_shows_pending_until_written(rig: UiRig) -> None:
    rig.start()
    rig.emit(fake.completed(fake.make_shot_record(42)))
    labels = Labels(club="PW", ball="radar", player="Pete", false_trigger=True, note="thin")
    rig.emit(out.LabelsChanged(1, 42, labels, True, "false trigger on #0042"))
    w = rig.window
    text = w.verdict_bar.labels_label.text()
    for part in ("Club PW", "Ball radar", "Pete", "FALSE TRIGGER", "Note: thin", "pending"):
        assert part in text
    assert w.history.button_texts()[0] == "#0042 PASS PW FT *"
    rig.emit(out.RecordWritten(2, 42, "shot", True, "written"))
    assert "pending" not in w.verdict_bar.labels_label.text()
    assert w.history.button_texts()[0] == "#0042 PASS PW FT"


def test_current_values_update_the_selectors(rig: UiRig) -> None:
    rig.start()
    rig.emit(out.CurrentValues(1, "PW", "radar", "Pete"))
    bar = rig.window.labels_bar
    assert (bar.current("club"), bar.current("ball"), bar.current("player")) == (
        "PW",
        "radar",
        "Pete",
    )
    assert rig.sent() == []  # an update from the core sends nothing back


def test_write_error_is_shown_in_red(rig: UiRig) -> None:
    rig.start()
    rig.emit(out.RecordWritten(1, 7, "shot", False, "the disk is full"))
    assert "the disk is full" in rig.window.messages.line.text()
    assert "#ff5a52" in rig.window.messages.line.styleSheet()


# ---------------------------------------------------------------- fault window (design 9)


def test_fault_window_power_off_first_and_acknowledge(rig: UiRig) -> None:
    app = rig.start()
    text = "FAULT: The bank voltage is 16.02 V. Disconnect the power supply and examine it."
    rig.emit(fake.FaultRaised(1, text, True))
    window = rig.window.fault_window
    assert window is not None and window.isVisible()
    assert window.power_label.isVisible()
    layout = window.layout()
    assert layout.indexOf(window.power_label) < layout.indexOf(window.text_label)
    assert window.text_label.text() == text
    rig.emit(fake.FaultRaised(2, text, True))  # the same fault again: one text
    assert window.texts == [text]
    QTest.keyClick(window, Qt.Key.Key_Escape)  # Esc stops, it does not acknowledge
    process_events()
    assert window.isVisible()
    assert app.command_names() == ["Stop"]
    window.close_button.click()
    process_events()
    assert not window.isVisible()
    assert app.command_names() == ["Stop", "AcknowledgeFault"]


def test_fault_window_without_power_off_and_closed_by_the_core(rig: UiRig) -> None:
    app = rig.start()
    rig.emit(fake.FaultRaised(1, "FAULT: the flash current is too low.", False))
    window = rig.window.fault_window
    assert window is not None and not window.power_label.isVisible()
    rig.emit(fake.FaultCleared(2))
    assert not window.isVisible()
    assert app.command_names() == []


def test_fault_window_close_button_of_the_title_bar_acknowledges(rig: UiRig) -> None:
    app = rig.start()
    rig.emit(fake.FaultRaised(1, "FAULT", False))
    window = rig.window.fault_window
    assert window is not None
    window.close()
    process_events()
    assert not window.isVisible()
    assert app.command_names() == ["AcknowledgeFault"]


# ---------------------------------------------------------------- session start and end


def test_start_failure_is_shown(tmp_path: Path) -> None:
    with UiRig(tmp_path, fail_start="the session folder is in use") as rig:
        from flopshot.core.app import SessionParams
        from flopshot.ui.preferences import Preferences

        rig.window.start_with(SessionParams("x"), Preferences())
        rig.proxy.wait_worker(5.0)
        rig.drain()
        assert rig.proxy.state == "none"
        assert "the session folder is in use" in rig.window.messages.line.text()
        assert rig.window.start_action.isEnabled()


def test_close_ends_the_session_with_stop_first(rig: UiRig) -> None:
    app = rig.start()
    assert not rig.window.start_action.isEnabled() and rig.window.end_action.isEnabled()
    questions: list[str] = []
    rig.window.confirm = lambda text: questions.append(text) or True  # type: ignore[method-assign]
    assert not rig.window.close()  # the window waits for the end
    assert questions == ["End the session and close the app?"]
    assert app.command_names() == ["Stop"]
    assert rig.proxy.state == "ending"
    rig.proxy.wait_worker(5.0)
    rig.drain()
    process_events()
    assert app.ended.is_set()
    assert not rig.window.isVisible()


def test_close_can_be_cancelled(rig: UiRig) -> None:
    app = rig.start()
    rig.window.confirm = lambda text: False  # type: ignore[method-assign]
    assert not rig.window.close()
    assert rig.proxy.running and app.commands == []


def test_end_from_the_menu(rig: UiRig) -> None:
    app = rig.start()
    rig.window.end_action.trigger()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert app.command_names() == ["Stop"] and app.ended.is_set()
    assert rig.window.isVisible() and rig.window.start_action.isEnabled()
    assert "The session ended." in " ".join(rig.window.messages.entries())


def test_start_with_sets_the_lists_and_saves_the_preferences(rig: UiRig) -> None:
    rig.start(players=("Ann", "Bob"), clubs=["Dr", "PW"], club="PW", player="Bob")
    w = rig.window
    assert w.mapper.clubs == ["Dr", "PW"] and w.mapper.players == ["Ann", "Bob"]
    assert w.labels_bar.current("club") == "PW" and w.labels_bar.current("player") == "Bob"
    assert rig.store.value("clubs") == "Dr,PW"
    assert rig.fake_app.params.name == "test"


# ---------------------------------------------------------------- other windows


def test_settings_and_preview_not_available(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "flopshot.ui.settings_window", None)
    monkeypatch.setitem(sys.modules, "flopshot.ui.preview_window", None)
    rig.window.settings_action.trigger()
    assert "settings window is not available" in rig.window.messages.line.text()
    rig.window.preview_action.trigger()
    assert "setup preview is not available" in rig.window.messages.line.text()


def test_settings_and_preview_open_with_the_proxy(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    import flopshot.ui as ui_package

    calls: list[tuple[str, object, object]] = []
    for module_name, function in (
        ("settings_window", "open_settings"),
        ("preview_window", "open_preview"),
    ):
        stub = types.ModuleType(f"flopshot.ui.{module_name}")
        setattr(
            stub,
            function,
            lambda parent, proxy, f=function: calls.append((f, parent, proxy)),
        )
        monkeypatch.setitem(sys.modules, f"flopshot.ui.{module_name}", stub)
        monkeypatch.setattr(ui_package, module_name, stub, raising=False)
    rig.window.settings_action.trigger()
    rig.window.preview_action.trigger()
    assert calls == [
        ("open_settings", rig.window, rig.proxy),
        ("open_preview", rig.window, rig.proxy),
    ]
