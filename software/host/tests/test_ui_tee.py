"""Tee watcher in the main window (issues #53 and #54): the tee indicator of the status row,
the proxy, the remembered settings and the tee result of a record. Qt runs offscreen."""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QHBoxLayout, QWidget
from ui_rig import (
    UiRig,
    process_events,
    qapp,
    qt_objects_end_in_the_ui_thread,  # noqa: F401 (autouse)
)

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.storage.model import LabelChange, Labels
from flopshot.teewatch.types import TeeWatchConfig, TeeZone
from flopshot.ui import fake, style
from flopshot.ui import tee_settings as tee
from flopshot.ui import tee_status as ts
from flopshot.ui.browser_detail import Detail, DetailPanel
from flopshot.ui.fit import lines_width, wrap_words
from flopshot.ui.history import RecordSummary
from flopshot.ui.keys import Action

S = 1_000_000_000
ZONES = {"a": TeeZone(640.0, 400.0, 80.0), "b": TeeZone(600.0, 420.0, 70.0)}


@pytest.fixture(autouse=True)
def app() -> object:
    return qapp()


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


def armed(now: int, seconds: int = 287) -> out.ArmState:
    return out.ArmState(now, True, "armed", "armed", arm_end_ns=now + seconds * S, can_arm=True)


# ---------------------------------------------------------------- indicator texts (no Qt)


@pytest.mark.parametrize(
    ("event", "text", "colour"),
    [
        (None, ts.OFF_TEXT, style.NEUTRAL),
        (fake.tee_event(enabled=False), ts.OFF_TEXT, style.NEUTRAL),
        (fake.tee_event("no_ball"), ts.NO_BALL_TEXT, style.WARNING),
        (fake.tee_event("outside"), ts.NO_BALL_TEXT, style.WARNING),
        (fake.tee_event("several"), ts.SEVERAL_TEXT, style.WARNING),
        (fake.tee_event("moving"), ts.STILL_TEXT, style.WARNING),
        (fake.tee_event("dark"), ts.DARK_TEXT, style.WARNING),
        (fake.tee_event("placed"), ts.PLACED_TEXT, style.NEUTRAL),
        (fake.tee_event("placed", gate="open"), ts.GATE_OPEN_TEXT, style.PASS),
        (fake.tee_event(None, gate="open", watch=False), ts.GATE_OPEN_TEXT, style.PASS),
        (fake.tee_event("off"), ts.NO_ZONE_TEXT, style.NEUTRAL),
        (fake.tee_event("stale"), ts.NO_IMAGE_TEXT, style.NEUTRAL),
        (fake.tee_event(None, watch=False), ts.NO_IMAGE_TEXT, style.NEUTRAL),
        (
            fake.tee_event("dark", flash_ok=False, reason="Watch flash not seen"),
            ts.FLASH_FAULT_TEXT,
            style.FAIL,
        ),
        (
            fake.tee_event(None, flash_ok=False, gate="closed", reason="No watch frames"),
            ts.FRAMES_FAULT_TEXT,
            style.FAIL,
        ),
    ],
)
def test_each_state_of_the_tee_indicator(event: object, text: str, colour: str) -> None:
    # Armed: the open gate counts only while the strobe can be armed (review finding X7).
    view = ts.tee_indicator(event, armed=True)
    assert (view.text, view.colour) == (text, colour)
    assert view.text in ts.STATE_TEXTS


@pytest.mark.parametrize(
    ("event", "text"),
    [
        (fake.tee_event("placed", gate="open"), ts.PLACED_TEXT),
        (fake.tee_event(None, gate="open", watch=False), ts.NO_IMAGE_TEXT),
        (fake.tee_event("no_ball", gate="open"), ts.NO_BALL_TEXT),
    ],
)
def test_an_open_gate_without_the_arm_is_not_tee_ready(event: object, text: str) -> None:
    """Review finding X7: an old "open" gate after the arm ended (the arm manager ended the
    arm itself, or the link was lost) gave "TEE READY". Without the arm, the gate value is
    not shown."""
    view = ts.tee_indicator(event, armed=False)
    assert view.text == text and view.colour != style.PASS
    assert ts.GATE_OPEN_DETAIL not in view.detail


def test_the_off_state_gives_the_reason_of_the_core() -> None:
    reason = "The controller firmware is older than 0.5.0"
    view = ts.tee_indicator(fake.tee_event(enabled=False, reason=reason))
    assert view.text == ts.OFF_TEXT and view.detail.startswith(reason)
    assert "setup preview" in ts.tee_indicator(None).detail


def test_place_ball_shows_the_hint_of_the_detector() -> None:
    view = ts.tee_indicator(fake.tee_event("outside", hint="Move the ball 12 mm left"))
    assert (view.text, view.hint) == (ts.NO_BALL_TEXT, "Move the ball 12 mm left")
    still = ts.tee_indicator(fake.tee_event("moving", still_for_s=0.4))
    assert still.text == ts.STILL_TEXT and "0.4 s" in still.detail


def test_a_fault_wins_over_an_open_gate() -> None:
    view = ts.tee_indicator(fake.tee_event("placed", gate="open", flash_ok=False), True)
    assert view.text == ts.FLASH_FAULT_TEXT and view.colour == style.FAIL
    assert "stop" in view.detail and "R" in view.hint


def test_a_ball_that_is_still_without_an_open_gate_is_not_ready() -> None:
    """Only the open ball gate gives TEE READY: then a trigger starts a shot."""
    view = ts.tee_indicator(fake.tee_event("placed", gate="closed"), True)
    assert view.text == ts.PLACED_TEXT and "not open" in view.detail
    assert ts.tee_indicator(fake.tee_event("placed", gate=None), False).hint == "Push R to arm"


def test_while_armed_the_tooltip_says_that_the_watch_frames_flash() -> None:
    lit = ts.tee_indicator(fake.tee_event("no_ball", watch=True, lit=True), True)
    assert ts.WATCH_FLASH_DETAIL in lit.detail
    dark = ts.tee_indicator(fake.tee_event("no_ball", watch=True, lit=False), True)
    assert ts.WATCH_DARK_DETAIL in dark.detail
    assert ts.WATCH_FLASH_DETAIL not in ts.tee_indicator(fake.tee_event(watch=False), True).detail


STATES = (None, "placed", "no_ball", "outside", "moving", "several", "dark", "stale", "off")


@pytest.mark.parametrize(
    ("state", "gate", "flash_ok", "enabled"),
    list(itertools.product(STATES, (None, "closed", "open"), (None, True, False), (False, True))),
)
def test_the_tee_indicator_never_says_safe_or_off_while_armed(
    state: str | None, gate: str | None, flash_ok: bool | None, enabled: bool
) -> None:
    for watch, lit in itertools.product((False, True), (False, True)):
        event = fake.tee_event(
            state, gate=gate, flash_ok=flash_ok, enabled=enabled, watch=watch, lit=lit
        )
        view = ts.tee_indicator(event, True)
        words = f"{view.text} {view.hint}".lower().replace(",", " ").split()
        assert "safe" not in words and "off" not in words, view
        assert "not armed" not in f"{view.text} {view.hint} {view.detail}".lower()
        assert "safe" not in view.detail.lower()


def test_no_state_text_starts_with_the_arm_command_word() -> None:
    """The source scan (test_core_safety.py) refuses a UI text that starts with it."""
    from test_core_safety import is_arm_command

    assert not [t for t in ts.STATE_TEXTS if is_arm_command(t)]


# ---------------------------------------------------------------- the badge


def test_wrap_words_and_lines_width() -> None:
    label = ts.TeeBadge()
    fm = label.fontMetrics()
    text = "WATCH FLASH NOT SEEN"
    for lines in (1, 2, 3):
        width = lines_width(fm, text, lines)
        assert len(wrap_words(fm, text, width)) <= lines
        assert len(wrap_words(fm, text, width - fm.horizontalAdvance(" ") - 1)) > lines
    assert wrap_words(fm, "", 10) == []
    assert wrap_words(fm, "A VERYLONGWORD", 1) == ["A", "VERYLONGWORD"]
    label.deleteLater()


def badge_in_a_row(width: int) -> tuple[QWidget, ts.TeeBadge]:
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    badge = ts.TeeBadge()
    layout.addWidget(badge)
    badge.show_indicator(ts.tee_indicator(fake.tee_event("outside")))
    row.show()
    row.resize(width, 200)
    process_events()
    return row, badge


def test_the_badge_shows_each_state_in_three_lines_at_its_minimum_width() -> None:
    qapp()
    row, badge = badge_in_a_row(10)
    assert badge.width() == badge.minimumSizeHint().width()
    for text in ts.STATE_TEXTS:
        view = ts.TeeIndicator(text, "Move the ball 12 mm left and 3 mm back", style.WARNING, "")
        badge.show_indicator(view)
        process_events()
        lines = badge.shown_lines()
        assert len(lines) <= ts.TeeBadge.LINES
        state_lines = wrap_words(badge.fontMetrics(), text, badge.contentsRect().width())
        assert " ".join(lines[: len(state_lines)]) == text  # never cut
        assert badge.minimumSizeHint().height() >= ts.TeeBadge.LINES * (
            badge.fontMetrics().lineSpacing()
        )
    row.deleteLater()


def test_the_badge_shows_the_hint_in_the_free_lines_and_shortens_it() -> None:
    qapp()
    hint = "Move the ball 12 mm left and 3 mm back, then keep it still"
    row, badge = badge_in_a_row(2000)
    badge.show_indicator(ts.TeeIndicator(ts.NO_BALL_TEXT, hint, style.WARNING, "detail"))
    process_events()
    assert badge.shown_lines()[0] == ts.NO_BALL_TEXT
    assert badge.shown_hint() == hint
    assert badge.toolTip().startswith(hint)
    row.resize(badge.minimumSizeHint().width(), 200)
    process_events()
    lines = badge.shown_lines()
    assert len(lines) == ts.TeeBadge.LINES and lines[-1].endswith("…")
    assert badge.state_text == ts.NO_BALL_TEXT and badge.hint_text == hint
    row.deleteLater()


# ---------------------------------------------------------------- main window and proxy


def tee_label(rig: UiRig) -> ts.TeeBadge:
    return rig.window.status_row.tee_label


def test_the_status_row_shows_the_tee_events(rig: UiRig) -> None:
    rig.start()
    assert tee_label(rig).state_text == ts.OFF_TEXT
    rig.emit(fake.tee_event("outside", hint="Move the ball 12 mm left"))
    assert tee_label(rig).state_text == ts.NO_BALL_TEXT
    assert tee_label(rig).hint_text == "Move the ball 12 mm left"
    assert style.WARNING in tee_label(rig).styleSheet()
    rig.emit(fake.tee_event("moving"))
    assert tee_label(rig).state_text == ts.STILL_TEXT
    rig.emit(fake.tee_event("placed", gate="open", watch=False))
    # Not armed: the gate value does not count (review finding X7).
    assert tee_label(rig).state_text == ts.PLACED_TEXT
    rig.emit(armed(rig.clock.value))
    assert tee_label(rig).state_text == ts.GATE_OPEN_TEXT
    assert style.PASS in tee_label(rig).styleSheet()
    # The arm ends (the arm state idle) with the old "open" gate: not TEE READY.
    rig.emit(out.ArmState(rig.clock.value, False, "idle", "idle", can_arm=True))
    assert tee_label(rig).state_text == ts.PLACED_TEXT
    assert style.PASS not in tee_label(rig).styleSheet()
    rig.emit(fake.tee_event("dark", flash_ok=False, reason="Watch flash not seen"))
    assert tee_label(rig).state_text == ts.FLASH_FAULT_TEXT
    assert style.FAIL in tee_label(rig).styleSheet()
    assert rig.proxy.tee_event is not None


def test_the_arm_badge_keeps_its_rules_while_the_tee_watcher_watches(rig: UiRig) -> None:
    rig.start()
    now = rig.clock.value
    rig.emit(armed(now), fake.tee_event("no_ball", watch=True, lit=True))
    row = rig.window.status_row
    assert row.arm_label.text() == "ARMED 287 s"
    assert ts.WATCH_FLASH_DETAIL in tee_label(rig).toolTip()
    rig.emit(fake.tee_event(enabled=False, reason="A set was refused"))
    assert row.arm_label.text() == "ARMED 287 s"
    assert tee_label(rig).state_text == ts.OFF_TEXT
    # The tee text follows the arm state too (the countdown refresh).
    rig.emit(out.ArmState(now, False, "idle", "idle", can_arm=True))
    assert row.arm_label.text() == "NOT ARMED"


def test_a_new_session_starts_without_the_tee_state_of_the_last_one(rig: UiRig) -> None:
    rig.start()
    rig.emit(fake.tee_event("placed", gate="open"))
    rig.proxy.end_session()
    assert rig.proxy.wait_worker(5.0)
    rig.drain()
    assert rig.proxy.tee_event is None and tee_label(rig).state_text == ts.OFF_TEXT
    rig.start("second")
    assert rig.proxy.tee_event is None and rig.proxy.tee_watch is None


def test_the_proxy_keeps_a_sent_set_tee_watch(rig: UiRig) -> None:
    sent: list[object] = []
    rig.proxy.events.tee_watch_sent.connect(sent.append)
    command = cmd.SetTeeWatch(True, TeeWatchConfig(zones=dict(ZONES)))
    assert not rig.proxy.command(command)  # no session: not sent, not kept
    assert rig.proxy.tee_watch is None and sent == []
    app = rig.start()
    assert rig.proxy.command(command)
    assert app.commands[-1] is command
    assert rig.proxy.tee_watch is command and rig.proxy.remembered_tee_watch is command
    assert sent == [command]


def test_the_main_window_remembers_the_tee_settings_but_does_not_send_them(
    tmp_path: Path,
) -> None:
    command = cmd.SetTeeWatch(True, TeeWatchConfig(zones=dict(ZONES), still_s=1.5, lit=False))
    with UiRig(tmp_path) as rig:
        rig.start()
        assert rig.proxy.command(command)
        assert rig.store.value(tee.STORE_KEY)
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    assert tee.load_remembered(store) == command
    with UiRig(tmp_path) as rig:
        assert rig.proxy.remembered_tee_watch == command
        app = rig.start("next")
        assert "SetTeeWatch" not in app.command_names()  # the tee watcher starts off
        assert rig.proxy.tee_watch is None
        assert tee.base_tee_watch(rig.proxy) == (command, "remembered")


# ---------------------------------------------------------------- settings JSON (no Qt)


def test_the_tee_settings_survive_the_store_text() -> None:
    config = TeeWatchConfig(zones=dict(ZONES), still_s=2.5, lit=False, ball_r_max_px=40.0)
    value = cmd.SetTeeWatch(True, config)
    assert tee.tee_watch_from_text(tee.tee_watch_to_text(value)) == value
    assert tee.tee_watch_from_text("") is None
    assert tee.tee_watch_from_text("{not json") is None
    assert tee.tee_watch_from_text("[1, 2]") is None
    bad = '{"enabled": true, "config": {"zones": {"a": {"cx": 1, "cy": 2, "r": -3}, "c": {}},'
    bad += ' "still_s": "x", "lit": 1}}'
    parsed = tee.tee_watch_from_text(bad)
    assert parsed == cmd.SetTeeWatch(False, TeeWatchConfig())  # no zone: off


def test_a_saved_zone_turns_the_tee_watcher_on_unless_the_user_turned_it_off() -> None:
    class Proxy:
        tee_watch: object = None
        remembered_tee_watch: object = None

    proxy = Proxy()
    assert tee.with_zones(proxy, {"a": ZONES["a"], "b": None}).enabled
    assert not tee.with_zones(proxy, {"a": None, "b": None}).enabled
    proxy.tee_watch = cmd.SetTeeWatch(False, TeeWatchConfig(zones=dict(ZONES)))
    assert not tee.with_zones(proxy, dict(ZONES)).enabled  # off in this session: stays off
    proxy.tee_watch = None
    proxy.remembered_tee_watch = cmd.SetTeeWatch(False, TeeWatchConfig(zones=dict(ZONES)))
    assert tee.with_zones(proxy, dict(ZONES)).enabled
    options = tee.with_options(proxy, True, False, 9.0)
    assert options.config.zones == ZONES and options.config.still_s == tee.STILL_MAX_S
    assert not options.config.lit


# ---------------------------------------------------------------- record results


def auto_labels(on: bool = True, source: str = tee.AUTO_SOURCE) -> Labels:
    history = (LabelChange("2026-12-08T10:00:00Z", "reports.false_trigger", not on, on, source),)
    return Labels(club="7i", ball="normal", player="Justin", false_trigger=on, history=history)


def test_the_verdict_bar_shows_the_tee_result_of_a_record(rig: UiRig) -> None:
    rig.start()
    rig.emit(fake.completed(fake.make_shot_record(1, tee=fake.tee_result("gone"))))
    bar = rig.window.verdict_bar
    assert "Tee: ball gone" in bar.labels_label.text()
    assert "10 frames checked" in bar.labels_label.toolTip()
    rig.emit(fake.completed(fake.make_shot_record(2, tee=fake.tee_result("still_there"))))
    assert "Tee: BALL STILL THERE" in bar.labels_label.text()
    rig.emit(fake.completed(fake.make_shot_record(3, tee=fake.tee_result("unknown"))))
    assert "Tee: not known" in bar.labels_label.text()
    rig.emit(fake.completed(fake.make_shot_record(4, tee=fake.tee_result(None))))
    assert "Tee: not checked" in bar.labels_label.text()
    rig.emit(fake.completed(fake.make_shot_record(5)))
    assert "Tee:" not in bar.labels_label.text()


def test_the_automatic_false_trigger_report_shows_as_automatic(rig: UiRig) -> None:
    app = rig.start()
    rig.emit(fake.completed(fake.make_shot_record(7)))
    labels = auto_labels()
    # The result of the check comes later, with the labels (the labels update path).
    labels = Labels(
        club=labels.club,
        ball=labels.ball,
        player=labels.player,
        false_trigger=True,
        history=labels.history,
        extra={"tee": fake.tee_result("still_there")},
    )
    rig.emit(out.LabelsChanged(1, 7, labels, False, ""))
    bar = rig.window.verdict_bar
    assert "FALSE TRIGGER (auto)" in bar.labels_label.text()
    assert "Tee: BALL STILL THERE" in bar.labels_label.text()
    assert "Push F" in bar.labels_label.toolTip()
    assert rig.window.history.button_texts()[0].endswith("FT auto")
    # The user removes it as now: key F (a toggle of the last record).
    rig.clear_sent()
    rig.window.on_button(Action.FALSE_TRIGGER)
    assert app.command_names() == ["UserActivity", "ToggleReport"]
    rig.emit(out.LabelsChanged(2, 7, auto_labels(False, "key"), False, ""))
    assert "FALSE TRIGGER" not in bar.labels_label.text()
    assert "FT" not in rig.window.history.button_texts()[0]


def test_a_false_trigger_of_the_user_is_not_automatic() -> None:
    assert not tee.false_trigger_is_auto(auto_labels(True, "key"))
    assert tee.false_trigger_is_auto(auto_labels(True))
    assert not tee.false_trigger_is_auto(auto_labels(False))
    assert not tee.false_trigger_is_auto(None)
    summary = RecordSummary.from_completed(fake.completed(fake.make_shot_record(3)))
    assert not summary.false_trigger_auto and summary.tee_text == ""


def test_the_shot_browser_detail_shows_the_tee_result() -> None:
    qapp()
    panel = DetailPanel()
    record = fake.make_shot_record(4, tee=fake.tee_result("still_there"))
    summary = SimpleNamespace(
        number=4,
        kind="shot",
        verdict="pass",
        trigger="radar",
        session_name="s",
        created_utc=record.created_utc,
        club="7i",
        ball="normal",
        player="Justin",
        note="",
        false_trigger=False,
        bad_capture=False,
    )
    panel.show_record(summary, Detail(record))
    assert "Tee: BALL STILL THERE" in panel.labels.text()
    assert "Ball at the gate" in panel.labels.toolTip()
    panel.show_none("none")
    assert panel.tee_text == ""
    panel.deleteLater()
