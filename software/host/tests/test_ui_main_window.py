"""The main window: status, countdown, verdict, images, checks, radar, history, missed shot,
labels, fault window, session start and end, other windows (issues #32, #33, #34)."""

from __future__ import annotations

import math
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, QPointF, QSize, Qt
from PySide6.QtGui import QFont, QFontMetrics, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_ui_end_to_end import EndToEnd
from ui_rig import UiRig, process_events

from flopshot.core import outputs as out
from flopshot.core.health import failed_text
from flopshot.link.protocol import CONTROLLER_PARTS
from flopshot.runner.simulate import make_sim_setup
from flopshot.storage.model import Labels
from flopshot.storage.reader import read_record
from flopshot.ui import fake, style
from flopshot.ui.fit import ElidedLabel
from flopshot.ui.history import HISTORY_LENGTH
from flopshot.ui.keys import Action
from flopshot.ui.main_window import RECORDS_IN_MEMORY, MainWindow

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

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


def arm(now: int, state: str = "armed", **kw: object) -> out.ArmState:
    return out.ArmState(now, state in ("armed", "bench"), kw.pop("text", state), state, **kw)  # type: ignore[arg-type]


# ---------------------------------------------------------------- status row (#32)


def test_status_row_shows_connections_and_disk(rig: UiRig) -> None:
    rig.start()
    row = rig.window.top_bar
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
    # The free disk space is a mark of the top bar (review F3: in the session row it cut the
    # session name and the counts). The time for automatic extensions is in the safety block.
    disk = row.disk_label
    assert disk.text() == "8 GB free" and disk.toolTip() == "8 GB free: low"
    assert style.WARNING in disk.styleSheet()
    assert not hasattr(rig.window.session_row, "disk_label") and not hasattr(
        rig.window.session_row, "auto_label"
    )
    rig.emit(out.LinkStatus(2, False, False, "port lost"))
    assert row.controller_label.text() == "Controller DISCONNECTED"
    assert any("port lost" in e for e in rig.window.messages.entries())


def test_status_row_shows_a_controller_that_does_not_answer(rig: UiRig) -> None:
    """Issue #426: the status row tells NO ANSWER, the message list has only the warning of
    the core, and the button and the menu item to connect again operate."""
    from flopshot.core.core import NO_ANSWER_TEXT

    rig.start()
    now = rig.clock.value
    row = rig.window.top_bar
    rig.emit(
        out.LinkStatus(1, True, True, "ready", {"fw": "0.4.0", "proto": 2}, "COM5"),
        arm(now, arm_end_ns=now + 60 * S),
    )
    rig.emit(
        out.LinkStatus(2, False, False, f"{NO_ANSWER_TEXT} (test)", None, "COM5", no_answer=True),
        out.Message(2, "warning", "link", NO_ANSWER_TEXT),
    )
    assert row.controller_label.text() == "Controller NO ANSWER"
    assert style.FAIL in row.controller_label.styleSheet()
    assert row.controller_label.toolTip() == f"{NO_ANSWER_TEXT} (test)"
    assert row.arm_label.text().startswith("ARMED") and "(link lost)" in row.arm_label.text()
    assert len([e for e in rig.window.messages.entries() if NO_ANSWER_TEXT in e]) == 1
    rig.clear_sent()
    button = row.reconnect_buttons["controller"]
    assert button.isEnabled()
    button.click()
    (action,) = [
        a
        for menu in rig.window.menuBar().actions()
        for a in menu.menu().actions()
        if a.text() == "Connect the controller again"
    ]
    assert action.isEnabled()
    action.trigger()
    assert rig.sent().count("Reconnect") == 2
    rig.emit(out.LinkStatus(3, True, True, "ready again", {"fw": "0.4.0", "proto": 2}, "COM5"))
    assert row.controller_label.text() == "Controller OK fw 0.4.0"
    assert any("ready again" in e for e in rig.window.messages.entries())
    button.click()  # also with a ready link: the core decides
    action.trigger()
    assert rig.sent().count("Reconnect") == 4


def test_status_row_shows_a_start_failure_of_the_controller(rig: UiRig) -> None:
    """Issue #429, finding 1 of the review: a start failure is red with the names. The error of
    the core is the only entry of the message list for it. DISCONNECTED, NO ANSWER and RELEASED
    come first."""
    rig.start()
    label = rig.window.top_bar.controller_label
    hello = {"fw": "0.9.0", "proto": 7}

    def status(ready: bool, **kw: Any) -> None:
        rig.emit(out.LinkStatus(1, ready, ready, "text", hello if ready else None, "COM5", **kw))

    status(True, failed=("radar",))
    assert label.text() == "Controller START FAILURE: radar"
    assert style.FAIL in label.styleSheet()
    assert label.toolTip() == f"text\n{failed_text(('radar',))}"
    status(True, failed=("mic", "radar"))
    assert label.text() == "Controller START FAILURE: mic, radar"
    assert not any("failure" in e.lower() for e in rig.window.messages.entries())
    status(True)
    assert label.text() == "Controller OK fw 0.9.0" and style.OK in label.styleSheet()
    assert label.toolTip() == "text"
    for kw, text in (
        ({}, "Controller DISCONNECTED"),
        ({"no_answer": True}, "Controller NO ANSWER"),
        ({"released": True}, "Controller RELEASED (firmware update)"),
    ):
        status(False, failed=("radar",), **kw)
        assert label.text() == text


def test_a_start_failure_stays_in_the_status_row_of_a_real_session(tmp_path: Path) -> None:
    """The real core and the simulated controller: "'stop' done" replaces the error in the large
    message line, but the status row keeps the failure until a start-up without a failure."""
    sim = make_sim_setup(seed=11, health_failed=("radar",), reset_reason="brownout")
    e = EndToEnd(tmp_path, sim)
    label = e.window.top_bar.controller_label
    failure = "Controller START FAILURE: radar"

    def red() -> bool:
        return label.text() == failure and style.FAIL in label.styleSheet()

    try:
        e.start_from_the_dialog()
        messages = e.window.messages
        e.wait(lambda: any("'stop' done" in x for x in messages.entries()), what="stop done")
        e.wait(lambda: any("start failure" in x for x in messages.entries()), what="the error")
        e.settle(0.5)
        assert red(), label.text()
        assert len([x for x in messages.entries() if "start failure" in x]) == 1
        # The newest entry is first: the error came after the warning of the reset reason.
        order = [x for x in messages.entries() if "start failure" in x or "last restart" in x]
        assert ["start failure" in x for x in order] == [True, False]
        # A lost link, then the same start-up again.
        sim.server.disconnect()
        e.wait(lambda: label.text() == "Controller DISCONNECTED", what="disconnected")
        e.wait(red, what="the failure after the new connection")
        # A restart with the failure, then a restart without it.
        sim.server.controller.restart()
        e.wait(lambda: sum("start failure" in x for x in messages.entries()) == 2, what="again")
        assert red(), label.text()
        sim.server.controller.health_failed = ()
        sim.server.controller.restart()
        e.wait(lambda: label.text().startswith("Controller OK fw 0.13.0"), what="OK again")
        assert style.OK in label.styleSheet()
    finally:
        e.close()
        sim.close()


def test_the_window_fits_with_a_start_failure_of_all_parts(rig: UiRig) -> None:
    fill_with_long_texts(rig)
    hello = {"fw": "0.9.0", "proto": 7}
    rig.emit(out.LinkStatus(9, True, True, "ready", hello, failed=CONTROLLER_PARTS))
    assert_fits_the_screen(rig.window)
    label = rig.window.top_bar.controller_label
    assert isinstance(label, ElidedLabel)
    assert label.is_elided()  # a narrow badge: the tooltip gives all of the names
    assert label.tooltip_text().startswith(f"{label.text()}\n")


def test_the_reconnect_of_the_user_gives_one_entry_and_no_warning(rig: UiRig) -> None:
    """Issue #426: the events of the core for ``Reconnect`` with a ready link."""
    from flopshot.core.core import RECONNECT_TEXT

    rig.start()
    hello = {"fw": "0.4.0", "proto": 2}
    rig.emit(out.LinkStatus(1, True, True, "ready", hello, "COM5"))
    rig.emit(
        out.Message(2, "info", "link", RECONNECT_TEXT),
        out.LinkStatus(2, False, False, RECONNECT_TEXT, None, "COM5", asked=True),
    )
    assert rig.window.top_bar.controller_label.text() == "Controller DISCONNECTED"
    (entry,) = [e for e in rig.window.messages.entries() if RECONNECT_TEXT in e]
    assert "WARNING" not in entry
    rig.emit(out.LinkStatus(3, False, False, "port lost", None, "COM5"))
    rig.emit(out.LinkStatus(4, True, True, "ready again", hello, "COM5"))
    rig.emit(out.LinkStatus(5, False, False, "cable pulled", None, "COM5"))
    assert any("WARNING" in e and "cable pulled" in e for e in rig.window.messages.entries())


def test_arm_countdown_and_auto_time(rig: UiRig) -> None:
    rig.start()
    now = rig.clock.value
    rig.emit(arm(now, arm_end_ns=now + 287 * S, auto_end_ns=now + 41 * 60 * S, can_arm=True))
    row = rig.window.top_bar
    assert row.arm_label.text() == "ARMED 287 s"
    assert style.ARMED in row.arm_label.styleSheet()
    assert rig.window.top_bar.auto_label.text() == "auto 41 min"
    rig.clock.advance(10.5)
    rig.window.tick()
    assert row.arm_label.text() == "ARMED 277 s"
    rig.clock.advance(300)
    rig.window.tick()
    assert row.arm_label.text() == "ARMED 0 s"
    rig.emit(arm(rig.clock.value, "idle", can_arm=True))
    assert row.arm_label.text() == "NOT ARMED"
    assert rig.window.top_bar.auto_label.text() == ""


def test_arm_states_and_the_reason_why_it_cannot_arm(rig: UiRig) -> None:
    rig.start()
    now = rig.clock.value
    row = rig.window.top_bar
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
    label = rig.window.top_bar.arm_label
    assert label.text() == "ARMED 120 s (link lost)"
    assert "stays armed until the end of the arm time" in label.toolTip()


def test_session_row_counts(rig: UiRig) -> None:
    """Owner decision 2: the counts of critical path stage 3 (SessionCountsEvent of
    m4-fix-common.md; fake.SessionCountsEvent until the merge of the core branch)."""
    rig.start("driver-tests")
    row = rig.window.session_row
    assert row.row_label.text() == "ball images in a row -"
    assert row.attempts_label.text() == "attempts -"
    rig.emit(fake.SessionCountsEvent(1, 37, 38, 40, 2, 41, 1))
    texts = [
        row.name_label.text(),
        row.row_label.text(),
        row.first_trigger_label.text(),
        row.false_label.text(),
        row.attempts_label.text(),
    ]
    assert texts == [
        "Session: driver-tests",
        "ball images in a row 37 / 100",
        "first-trigger complete 38 of 40",
        "false triggers 2",
        "attempts 41  missed 1",
    ]
    assert not hasattr(row, "passes_label") and not hasattr(row, "radar_label")


# ---------------------------------------------------------------- arm indicator (review F1)


def test_no_session_says_that_the_arm_state_is_not_known(rig: UiRig) -> None:
    label = rig.window.top_bar.arm_label
    assert label.text() == "Arm state not known (no session)"
    QTest.keyClick(rig.window.centralWidget(), Qt.Key.Key_Escape)
    process_events()
    assert rig.window.messages.line.text() == "No session: the app cannot send stop."


@pytest.mark.parametrize("state", ["idle", "armed", "bench", "stopped", "fault"])
def test_never_not_armed_while_armed(rig: UiRig, state: str) -> None:
    rig.start()
    now = rig.clock.value
    rig.emit(out.ArmState(now, True, state, state, now + 100 * S, None, False, "x"))
    for connected in (True, False):
        rig.emit(out.LinkStatus(now, connected, connected, "link"))
        text = rig.window.top_bar.arm_label.text()
        assert "NOT ARMED" not in text, text
        assert "ARMED" in text or "NOT CONFIRMED" in text, text


def test_stop_sent_but_not_confirmed_shows_still_armed(rig: UiRig) -> None:
    rig.start()
    now = rig.clock.value
    row = rig.window.top_bar
    rig.emit(out.ArmState(now, True, "Stop sent.", "stopped", now + 120 * S, None, False, ""))
    assert row.arm_label.text() == "STOP SENT - STILL ARMED 120 s"
    assert style.ARMED in row.arm_label.styleSheet()
    rig.emit(out.LinkStatus(now, False, False, "lost"))
    assert row.arm_label.text() == "STOP SENT - STILL ARMED 120 s (link lost)"
    rig.emit(out.ArmState(now, True, "Fault.", "fault", now + 120 * S, None, False, ""))
    assert row.arm_label.text() == "FAULT - STOP NOT CONFIRMED (link lost)"
    assert style.FAIL in row.arm_label.styleSheet()
    rig.emit(out.ArmState(now, False, "Stopped.", "stopped", None, None, False, ""))
    assert row.arm_label.text() == "NOT ARMED (stopped)"
    rig.emit(out.ArmState(now, False, "Fault.", "fault", None, None, False, "fault"))
    assert row.arm_label.text() == "FAULT - NOT ARMED"


def test_unconfirmed_arm_shows_maybe_armed_until_a_time(rig: UiRig) -> None:
    from flopshot.ui.status import clock_text

    rig.start()
    wall = 1_800_000_000.0
    rig.window.top_bar.wall_clock = lambda: wall
    now = rig.clock.value
    # ArmState.unconfirmed comes with the core branch: fake.ArmState has the field already.
    rig.emit(fake.ArmState(now, True, "No ack.", "armed", now + 300 * S, None, True, "", 300, True))
    text = rig.window.top_bar.arm_label.text()
    assert text == f"MAYBE ARMED until {clock_text(wall + 300)} (not confirmed)"
    assert "did not confirm" in rig.window.top_bar.arm_label.toolTip()
    rig.emit(fake.ArmState(now, False, "No ack.", "idle", now + 30 * S, None, True, "", 300, True))
    assert rig.window.top_bar.arm_label.text().startswith("MAYBE ARMED until ")


def test_session_end_with_the_link_lost_while_armed_shows_maybe_armed(rig: UiRig) -> None:
    """Review ui-main F1 (inverted): after the end of a session with the link lost, the
    controller stays armed until the end of the arm time. The window said "NOT ARMED"."""
    from flopshot.ui.status import clock_text

    wall = [1_800_000_000.0]
    rig.proxy._wall_clock = lambda: wall[0]
    rig.window.top_bar.wall_clock = lambda: wall[0]
    rig.start()
    now = rig.clock.value
    rig.emit(out.ArmState(now, True, "armed", "armed", now + 300 * S, now + 3600 * S, True, ""))
    rig.emit(out.LinkStatus(now, False, False, "The controller is disconnected."))
    assert rig.window.top_bar.arm_label.text() == "ARMED 300 s (link lost)"
    rig.proxy.end_session()
    rig.proxy.wait_worker(5)
    rig.drain()
    rig.window.tick()
    label = rig.window.top_bar.arm_label
    assert label.text() == f"MAYBE ARMED until {clock_text(wall[0] + 300)} (stop not confirmed)"
    assert style.ARMED in label.styleSheet()
    wall[0] += 301.0
    rig.window.tick()
    assert label.text().startswith("MAYBE ARMED")  # 2 s after the end of the arm time
    wall[0] += 1.5
    rig.window.tick()
    assert label.text() == "Arm state not known (no session)"


def test_session_end_after_a_confirmed_stop_shows_not_known(rig: UiRig) -> None:
    rig.start()
    now = rig.clock.value
    rig.emit(out.ArmState(now, True, "armed", "armed", now + 300 * S, None, True, ""))
    rig.emit(out.ArmState(now, False, "Not armed.", "idle", None, None, True, ""))
    rig.proxy.end_session()
    rig.proxy.wait_worker(5)
    rig.drain()
    assert rig.window.top_bar.arm_label.text() == "Arm state not known (no session)"
    assert rig.window.top_bar.auto_label.text() == ""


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
    box = rig.window.capture_checks  # the verdict is in the title of the checks (decision D4)
    assert box.verdict_text == text
    assert colour in box.verdict_label.styleSheet()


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
    assert w.shot_header.title_label.text() == "Shot #0042"
    info = w.shot_header.info_label.text()
    assert "radar trigger" in info and "Club 7i" in info and "Player Jordan" in info


def test_failed_shot_without_frame_b(rig: UiRig) -> None:
    rig.start()
    rig.emit(fake.completed(fake.make_shot_record(41, verdict="fail")))
    w = rig.window
    assert w.image_pair.views["a"].has_image
    assert not w.image_pair.views["b"].has_image
    assert "missing" in w.image_pair.captions["b"].text()
    assert ("FAIL", "frame_b", True) in w.checks_list.rows()
    row = w.history.row_texts()[0]
    assert row[0] == "#0041" and row[-1].startswith("FAIL: no frame B")


def test_the_example_record_of_the_format_document(rig: UiRig) -> None:
    rig.start()
    record = read_record(EXAMPLE_RECORD, load_images=True)
    rig.emit(fake.completed(record))
    w = rig.window
    assert w.capture_checks.verdict_text == (record.verdict or "").upper()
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


# ---------------------------------------------------------------- history table


def test_history_keeps_ten_summaries_and_three_records(rig: UiRig) -> None:
    rig.start()
    for n in range(1, 13):
        rig.emit(fake.completed(fake.make_shot_record(n, verdict="fail" if n == 5 else "pass")))
    w = rig.window
    rows = w.history.row_texts()
    assert len(rows) == HISTORY_LENGTH
    assert [row[0] for row in rows] == [f"#{n:04d}" for n in range(12, 2, -1)]
    assert rows[0][2] == "7i" and rows[0][-1].startswith("PASS")
    assert list(w.records) == list(range(13 - RECORDS_IN_MEMORY, 13))
    w.history.click(7)  # record 5: only the summary
    process_events()
    assert w.shown_number == 5
    assert w.capture_checks.verdict_text == "FAIL"
    assert "(summary only)" in w.shot_header.older_label.text()
    assert not w.image_pair.views["a"].has_image
    assert w.checks_list.rows()[0][:2] == ("FAIL", "frame_b")
    w.history.click(1)  # record 11: in memory
    process_events()
    assert w.shown_number == 11
    assert w.image_pair.views["a"].has_image
    assert "(summary only)" not in w.shot_header.older_label.text()
    rig.emit(fake.completed(fake.make_shot_record(13)))
    assert w.shown_number == 13  # a new record is shown at once


# ---------------------------------------------------------------- missed shot (#34)


def test_missed_shot_progress_and_wait_message(rig: UiRig) -> None:
    app = rig.start()
    rig.window.buttons[Action.MISSED].click()
    assert app.command_names() == ["UserActivity", "MissedShot"]
    bar = rig.window.shot_header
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
    assert rig.window.capture_checks.verdict_text == "MISSED"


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
    text = f"{w.shot_header.info_label.text()} {w.shot_header.reports_label.text()}"
    for part in ("Club PW", "Ball radar", "Pete", "FALSE TRIGGER", "Note: thin", "pending"):
        assert part in text
    assert w.history.row_texts()[0][2] == "PW"
    assert w.history.results()[0].endswith(", FT, *")
    rig.emit(out.RecordWritten(2, 42, "shot", True, "written"))
    assert "pending" not in w.shot_header.reports_label.text()
    assert w.history.results()[0].endswith(", FT")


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
    rig.emit(out.FaultRaised(1, text, True))
    window = rig.window.fault_window
    assert window is not None and window.isVisible()
    assert window.power_label.isVisible()
    layout = window.layout()
    assert layout.indexOf(window.power_label) < layout.indexOf(window.text_label)
    assert window.text_label.text() == text
    rig.emit(out.FaultRaised(2, text, True))  # the same fault again: one text
    assert window.texts == [text]
    QTest.keyClick(window, Qt.Key.Key_Escape)  # Esc stops, it does not acknowledge
    process_events()
    assert window.isVisible()
    assert app.command_names() == ["Stop"]
    window.close_button.click()
    process_events()
    assert not window.isVisible()
    assert app.command_names() == ["Stop", "AcknowledgeFault"]


def test_fault_window_titles_and_the_text_after_the_close(rig: UiRig) -> None:
    """Review F4: the power-off fault said "THE STROBE IS DISARMED"; after the close the app
    said "Push R to arm again" (the firmware says: restart the controller)."""
    from flopshot.ui import fault_window

    rig.start()
    rig.emit(out.FaultRaised(1, "FAULT: the flash current is too low.", False))
    window = rig.window.fault_window
    assert window is not None
    assert window.title_label.text() == fault_window.TITLE_TEXT
    assert "DISARMED" not in fault_window.TITLE_TEXT
    rig.emit(out.FaultRaised(2, "FAULT: a failure possibly keeps the emitters on.", True))
    assert window.title_label.text() == "STROBE FAULT. THE EMITTERS CAN STILL BE ON."
    window.close_button.click()
    process_events()
    line = rig.window.messages.line.text()
    assert "Disconnect the power supply" in line and "Restart the controller" in line
    assert "Push R" not in line


@pytest.mark.parametrize("key", [Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_a_habit_key_does_not_close_the_fault_window(rig: UiRig, key: Qt.Key) -> None:
    """Review F4 (c) (inverted): the close button had the focus, Space acknowledged."""
    app = rig.start()
    rig.emit(out.FaultRaised(1, "FAULT: disconnect the power supply", True))
    window = rig.window.fault_window
    assert window is not None
    process_events()
    assert window.close_button.focusPolicy() == Qt.FocusPolicy.NoFocus
    QTest.keyClick(QApplication.focusWidget() or window, key)
    process_events()
    assert window.isVisible()
    assert app.command_names() == []


def test_fault_window_without_power_off_and_closed_by_the_core(rig: UiRig) -> None:
    app = rig.start()
    rig.emit(out.FaultRaised(1, "FAULT: the flash current is too low.", False))
    window = rig.window.fault_window
    assert window is not None and not window.power_label.isVisible()
    rig.emit(out.FaultCleared(2))
    assert not window.isVisible()
    assert app.command_names() == []


def test_fault_window_close_button_of_the_title_bar_acknowledges(rig: UiRig) -> None:
    app = rig.start()
    rig.emit(out.FaultRaised(1, "FAULT", False))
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


def test_settings_and_preview_open_with_the_proxy(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    from flopshot.ui import preview_window, settings_window

    calls: list[tuple[str, object, object]] = []

    def fake_settings(p: object, x: object, **kwargs: object) -> None:
        # The main window also gives the controls of the OpenGolfSim tab (issue #61) and of
        # the Firmware tab (issue #195).
        assert kwargs == {"opengolfsim": rig.window.opengolfsim, "firmware": rig.window.firmware}
        calls.append(("settings", p, x))

    monkeypatch.setattr(settings_window, "open_settings", fake_settings)
    monkeypatch.setattr(
        preview_window, "open_preview", lambda p, x: calls.append(("preview", p, x)) or p
    )
    rig.start()
    rig.window.settings_action.trigger()
    rig.window.preview_action.trigger()
    assert calls == [("settings", rig.window, rig.proxy), ("preview", rig.window, rig.proxy)]


def test_preview_only_while_a_session_runs(rig: UiRig) -> None:
    """Review P-1 (inverted): the preview opened without a session and never blocked the
    arm of the next session."""
    from flopshot.ui import preview_window

    window = rig.window
    assert not window.preview_action.isEnabled()
    window.open_preview()  # the menu entry is disabled; a direct call opens nothing
    assert preview_window.find_preview(window) is None
    assert "running session" in window.messages.line.text()
    app = rig.start()
    assert window.preview_action.isEnabled()
    window.preview_action.trigger()
    preview = preview_window.find_preview(window)
    assert preview is not None and app.command_names() == ["SetPreview"]
    assert window.end_session()
    assert not window.preview_action.isEnabled()
    rig.proxy.wait_worker(5)
    rig.drain()
    assert preview.finished_preview  # closed at the end of the app (app_ended)
    assert preview_window.find_preview(window) is None


# ---------------------------------------------------------------- review fixes


def test_second_session_starts_with_an_empty_window(rig: UiRig) -> None:
    """Review F2 (inverted): the second session showed the records of the first."""
    rig.start("first")
    rig.emit(fake.completed(fake.make_shot_record(1)))
    rig.emit(fake.completed(fake.make_shot_record(2, verdict="fail")))
    rig.emit(fake.SessionCountsEvent(0, 1, 1, 2, 0, 2, 0))
    rig.proxy.end_session()
    rig.proxy.wait_worker(5)
    rig.drain()
    rig.start("second")
    w = rig.window
    assert w.history.row_texts() == [] and w.records == {} and w.shown_number is None
    assert w.capture_checks.verdict_text == "-"
    assert not w.image_pair.views["a"].has_image
    assert w.radar_plot.series is None
    assert w.session_row.row_label.text() == "ball images in a row -"
    rig.emit(fake.completed(fake.make_shot_record(1)))  # the numbers start again at 1
    assert [row[0] for row in w.history.row_texts()] == ["#0001"]


def test_note_key_takes_the_note_of_the_last_record(rig: UiRig) -> None:
    """Review F5 (inverted): N showed the note of the shown old record; SetNote goes to the
    last record."""
    from flopshot.core import commands as cmd

    app = rig.start()
    rig.emit(fake.completed(fake.make_shot_record(1)))
    rig.emit(out.LabelsChanged(0, 1, Labels(club="7i", ball="normal", note="thin"), False, ""))
    rig.emit(fake.completed(fake.make_shot_record(2)))
    rig.emit(out.LabelsChanged(0, 2, Labels(club="7i", ball="normal", note="fat"), False, ""))
    rig.window.history.click(1)  # show record 1
    process_events()
    assert "#0002" in rig.window.shot_header.older_label.text()  # the keys change record 2
    app.commands.clear()
    QTest.keyClick(rig.window.centralWidget(), Qt.Key.Key_N)
    note = rig.window.labels_bar.note_edit
    assert note.text() == "fat"
    QTest.keyClick(note, Qt.Key.Key_Return)
    assert cmd.SetNote("fat") in app.commands and cmd.SetNote("thin") not in app.commands
    rig.window.history.click(0)
    process_events()
    assert rig.window.shot_header.older_label.text() == ""


# ---------------------------------------------------------------- window size (design 10.1)

#: 1366 x 768 less the task bar (40 px) and the title bar (30 px).
SCREEN_WIDTH, SCREEN_HEIGHT = 1366, 698
#: The text that measures the width of a font: a bold 14 pt badge of the status row.
WIDTH_SAMPLE = "Controller DISCONNECTED"
#: A normal sans-serif font (Inter, Segoe UI, Arial) gives about 0.58 em for each character of
#: the sample. The wide-font check uses 1.35 x that, or the default font if it is wider (the
#: offscreen platform of the Windows runner has no fonts: each character is 1 em).
WIDE_EM_PER_CHARACTER = 1.35 * 0.58


def em_per_character(font: QFont) -> float:
    badge = QFont(font)
    badge.setPointSize(14)
    badge.setBold(True)
    advance = QFontMetrics(badge).horizontalAdvance(WIDTH_SAMPLE)
    screen = QApplication.primaryScreen()
    em = 14 * screen.logicalDotsPerInchY() / 72  # QFontInfo has no pixel size without fonts
    return advance / len(WIDTH_SAMPLE) / em


@pytest.fixture
def wide_font() -> Iterator[float]:
    """The application font with wider characters (letter spacing): about 1.35 x the width of
    a normal font. Gives the width factor against the default font."""
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    default = app.font()
    normal = em_per_character(default)
    percent = max(100.0, math.ceil(100 * WIDE_EM_PER_CHARACTER / normal))
    font = QFont(default)
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, percent)
    app.setFont(font)
    try:
        wide = em_per_character(font)
        assert wide >= 0.98 * WIDE_EM_PER_CHARACTER, (normal, wide)
        yield wide / normal
    finally:
        app.setFont(default)


def fill_with_long_texts(rig: UiRig) -> None:
    """The widest texts of each row: a long session name, the longest arm text, connections
    that are not ready, 10 records with labels and a note, an older record on show, a
    missed-shot transfer, a long message and the widest shot data."""
    rig.start("driver-tests-of-the-twentieth-of-december-with-the-new-mat-and-the-long-name")
    now = rig.clock.value
    rig.emit(
        out.LinkStatus(1, True, False, "connecting", {"fw": "0.4.0-rc12", "proto": 2}),
        out.CameraStatus(1, "a", True, "trigger", "camera A open"),
        out.CameraStatus(1, "b", False, None, "camera B lost"),
        out.DiskStatusEvent(1, 1863.4, "low", True, "1863 GB free: low"),
        arm(
            now,
            "armed",
            arm_end_ns=now + 599 * S,
            auto_end_ns=now + 3600 * S,
            unconfirmed=True,
            reason="the setup preview is open",
        ),
        fake.SessionCountsEvent(1, 100, 100, 100, 1000, 1000, 1000),
    )
    rig.emit(out.LinkStatus(2, False, False, "port lost"))
    for n in range(1, 13):
        rig.emit(fake.completed(fake.make_shot_record(n, verdict="fail" if n % 2 else "pass")))
    note = "a long note about the shot " * 5
    labels = Labels(club="7i", ball="normal", player="Jordan", false_trigger=True, note=note)
    rig.emit(out.LabelsChanged(3, 12, labels, True, ""))
    rig.emit(out.DumpProgress(4, 13, 500, 1067, 0, 12, "receiving data"))
    rig.emit(out.Message(5, "error", "core", "a long message of the core " * 20))
    # The widest tee text (three lines) with a long hint.
    rig.emit(
        fake.tee_event(
            "dark",
            flash_ok=False,
            reason="Watch flash not seen in the lit frames of camera A and camera B",
            hint="Move the ball 120 mm left and 35 mm back, then keep it still " * 2,
        )
    )
    rig.window.history.click(3)
    process_events()
    # The shot data panel with its widest texts (issue #91): each value of the shown record has
    # the most characters and the two marks; the result is from one camera.
    wide = {"uncertainty": 0.5, "status": "estimated", "confidence": 0.5, "method": "radius"}
    values = {
        "ball_speed_mps": 89.4,
        "vla_deg": 45.5,
        "hla_deg": -12.5,
        "club_speed_mps": 58.1,
        "spin_rate_rpm": 12345,
    }
    shot = {key: {"value": value, **wide} for key, value in values.items()}
    text = "record 9 analysis (analysis.json): partial: values"
    rig.emit(
        out.AnalysisWritten(
            6, 9, True, "partial", "analysis.json", shot, "synthetic", 1234, text, ("b",)
        )
    )
    panel, header = rig.window.shot_panel, rig.window.shot_header
    assert panel.number == 9 and header.result_label.text() == "Shot data: partial, one camera (b)"
    assert panel.texts()["spin_rate_rpm"] == ("12345", "rpm", "± <1", "estimated, low confidence")
    assert "(link lost)" in rig.window.top_bar.arm_label.text()
    # An older record. The missed shot 13 is open: the keys change it (core/labelling.py).
    assert "change #0013" in header.older_label.text()


def assert_fits_the_screen(window: MainWindow) -> QSize:
    """The minimum size fits the screen; at the minimum size the arm text is complete (two
    lines at most) and the Stop button shows its full text in the window."""
    hint = window.minimumSizeHint()
    assert hint.width() <= SCREEN_WIDTH and hint.height() <= SCREEN_HEIGHT, hint
    for width, height in ((hint.width(), hint.height()), (SCREEN_WIDTH, SCREEN_HEIGHT)):
        window.resize(width, height)
        process_events()
        assert (window.width(), window.height()) == (width, height)
        badge = window.top_bar.arm_label
        assert badge.heightForWidth(badge.width()) <= badge.height()
        assert badge.height() >= badge.minimumSizeHint().height()
        stop = window.buttons[Action.STOP]
        assert stop.shown_text() == stop.text() == "Esc  Stop"
        corner = stop.mapTo(window, QPoint(stop.width(), stop.height()))
        assert stop.isVisible() and window.rect().contains(corner - QPoint(1, 1))
        corner = badge.mapTo(window, QPoint(badge.width(), badge.height()))
        assert window.rect().contains(corner - QPoint(1, 1))
        # The tee indicator: its state text is complete, in three lines at most.
        tee = window.top_bar.tee_label
        assert tee.height() >= tee.minimumSizeHint().height()
        assert tee.width() >= tee.minimumSizeHint().width()
        lines = tee.shown_lines()
        assert len(lines) <= tee.LINES
        assert " ".join(lines).startswith(tee.state_text)
        corner = tee.mapTo(window, QPoint(tee.width(), tee.height()))
        assert tee.isVisible() and window.rect().contains(corner - QPoint(1, 1))
        # The two columns (issue #576): each part is in the window, with its minimum size.
        for part in (
            window.shot_header,
            window.shot_panel,
            window.history,
            window.image_pair,
            window.capture_checks,
            window.radar_plot,
        ):
            least = part.minimumSizeHint()
            assert part.isVisible() and part.height() >= least.height(), part
            assert part.width() >= least.width(), part
            corner = part.mapTo(window, QPoint(part.width(), part.height()))
            assert window.rect().contains(corner - QPoint(1, 1)), part
        assert window.radar_plot.height() >= 92
    return hint


def test_the_window_fits_a_1366_x_768_screen(rig: UiRig) -> None:
    """Review F3: the minimum size was 1084 x 814: the Stop button was off a 768 px screen.
    Windows CI: the minimum width was 1649 px (wide font metrics)."""
    assert_fits_the_screen(rig.window)
    screen = rig.window.screen().availableGeometry()
    hint = rig.window.minimumSizeHint()
    rig.window.fit_to_screen()
    assert rig.window.width() <= max(screen.width(), hint.width())
    assert rig.window.height() <= max(screen.height(), hint.height())
    fill_with_long_texts(rig)
    assert_fits_the_screen(rig.window)


def test_the_window_fits_a_1366_x_768_screen_with_wide_fonts(
    wide_font: float, tmp_path: Path
) -> None:
    with UiRig(tmp_path) as rig:
        assert_fits_the_screen(rig.window)
        fill_with_long_texts(rig)
        hint = assert_fits_the_screen(rig.window)
        # The texts elide (start and "..."): the full text stays in text() and the tooltip.
        label = rig.window.shot_header.older_label
        assert "F, B, L and N change #0013" in label.text()
        rig.window.resize(hint.width(), hint.height())
        process_events()
        assert label.is_elided() and label.tooltip_text().startswith(label.text())


#: An empty fontconfig configuration: Qt on Linux then has no fonts, as the offscreen platform
#: of the Windows runner (fontconfig is not used on Windows).
NO_FONTS_CONF = """<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "fonts.dtd">
<fontconfig><dir>{fonts}</dir><cachedir>{cache}</cachedir></fontconfig>
"""


def test_the_window_fits_with_one_em_for_each_character(tmp_path: Path) -> None:
    """The offscreen platform of the Windows runner has no fonts: each character is a box of
    1 em, a space too. Windows CI: the minimum width was 1385 px (1499 px with the long
    texts): the tee badge took a column more in the status row. A wider letter spacing of a
    normal font did not show it on Linux (a space and an "i" stay narrow). Thus the window is
    made in a child process without fonts (tests/fit_without_fonts.py)."""
    (tmp_path / "fonts").mkdir()
    conf = tmp_path / "fonts.conf"
    text = NO_FONTS_CONF.format(fonts=tmp_path / "fonts", cache=tmp_path / "cache")
    conf.write_text(text, encoding="utf-8", newline="\n")
    (tmp_path / "rig").mkdir()
    env = {**os.environ, "FONTCONFIG_FILE": str(conf), "QT_QPA_PLATFORM": "offscreen"}
    script = Path(__file__).resolve().parent / "fit_without_fonts.py"
    result = subprocess.run(
        [sys.executable, str(script), str(tmp_path / "rig")],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "FITS:" in result.stdout


def test_keys_while_the_session_ends(rig: UiRig) -> None:
    app = rig.start()
    rig.proxy._state = "ending"  # as end_session() sets it, without the end thread
    QTest.keyClick(rig.window.centralWidget(), Qt.Key.Key_R)
    assert app.command_names() == []
    assert "only Esc" in rig.window.messages.line.text()
    QTest.keyClick(rig.window.centralWidget(), Qt.Key.Key_Escape)
    assert app.command_names() == ["Stop"]
    rig.proxy._state = "running"


def test_end_and_close_from_the_console(rig: UiRig) -> None:
    """Ctrl+C in the console (ui/app.py): stop, end the session, close; no question."""
    app = rig.start()
    rig.window.confirm = lambda text: pytest.fail("no question")  # type: ignore[method-assign]
    rig.window.end_and_close("Ctrl+C in the console")
    assert app.command_names() == ["Stop"] and rig.proxy.state == "ending"
    rig.proxy.wait_worker(5)
    rig.drain()
    process_events()
    assert app.ended.is_set() and not rig.window.isVisible()


def test_end_and_close_while_the_session_starts(tmp_path: Path) -> None:
    from flopshot.core.app import SessionParams
    from flopshot.ui.preferences import Preferences

    with UiRig(tmp_path) as rig:
        rig.factory.start_delay_s = 0.3
        assert rig.window.start_with(SessionParams("s", None), Preferences())
        assert rig.proxy.state == "starting"
        rig.window.end_and_close("Ctrl+C in the console")
        rig.proxy.wait_worker(5)
        rig.drain()  # started: the window ends the session at once
        assert rig.fake_app.command_names() == ["Stop"]
        rig.proxy.wait_worker(5)
        rig.drain()
        process_events()
        assert not rig.window.isVisible()


def test_end_and_close_without_a_session(rig: UiRig) -> None:
    rig.window.end_and_close("Ctrl+C in the console")
    process_events()
    assert not rig.window.isVisible()


def test_bgr_payload_is_shown_in_grey() -> None:
    """Review ui-runtime 5: numpy mean() took ~120 ms for a 1920 x 1200 BGR frame."""
    import cv2
    import numpy as np

    from flopshot.ui.images import to_qimage

    rng = np.random.default_rng(2)
    bgr = rng.integers(0, 255, (120, 160, 3), dtype=np.uint8)
    image = to_qimage(bgr)
    assert image is not None and (image.width(), image.height()) == (160, 120)
    grey = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    assert image.pixelColor(10, 20).red() == int(grey[20, 10])
    bgra = np.dstack([bgr, np.full((120, 160), 255, np.uint8)])
    image4 = to_qimage(bgra)
    assert image4 is not None and image4.pixelColor(10, 20).red() == int(grey[20, 10])
