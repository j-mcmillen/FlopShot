"""A hit while the ball gate is closed (owner decision D12) and a problem of the tee watcher (owner
decision D13) in the hit state, in the history and in the main window (issue #588)."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, get_args

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from test_core_safety import is_arm_command
from test_ui_end_to_end import EndToEnd
from test_ui_hit_state import (
    ARMED,
    CAL,
    FIXTURE,
    IDLE,
    LINK,
    LOST,
    MAYBE,
    NO_CAL,
    NOW,
    RESULT,
    S,
    cannot_arm,
    inputs,
)
from ui_rig import UiRig, font_boxes, process_events

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.blocked import BLOCK_TEXTS
from flopshot.runner.simulate import TEE_BALL
from flopshot.teewatch.types import TeeWatchConfig, TeeZone
from flopshot.ui import fake, history, style
from flopshot.ui import hit_state as hs
from flopshot.ui import tee_status as ts
from flopshot.ui.history import RecordSummary, utc_seconds
from flopshot.ui.hit_state import (
    BLOCK_REASONS,
    BLOCKED_S,
    BlockedHit,
    HitKind,
    HitState,
    ShotInWork,
    hit_state,
    shows_blocked,
)
from flopshot.ui.shot_history import BLOCKED_ROWS, HistoryTable
from flopshot.ui.top_bar import ACTION_BUTTONS

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

NO_BALL = fake.tee_event("no_ball", hint="Put a ball on the tee")
PROBLEM = (
    "Watch flash not seen. The app stopped the strobe. Check the cameras, the zones and the "
    "strobe. Push R to arm again."
)
PAGE_OPEN = "The page with the pictures is open. Leave"


def blocked(reason: str = "no_ball", source: Any = None, age_s: float = 1.0) -> BlockedHit:
    text = BLOCK_TEXTS.get(reason, "")  # type: ignore[call-overload]
    return BlockedHit(NOW - round(age_s * S), reason, source, text)


def event(
    reason: str = "no_ball", source: Any = None, *, t_ns: int = 0, since_ns: int | None = None
) -> out.TriggerBlocked:
    since = t_ns - S if since_ns is None else since_ns
    text = BLOCK_TEXTS[reason]  # type: ignore[index]
    return out.TriggerBlocked(
        t_ns,
        since,
        1,
        source,
        reason,  # type: ignore[arg-type]
        text,
        None,
        "armed",
        (reason,),  # type: ignore[arg-type]
    )


def is_heard(state: HitState) -> bool:
    return "but no shot recorded" in state.action


# ---------------------------------------------------------------- the blocked trigger: the words


@pytest.mark.parametrize("reason", get_args(out.BlockReason))
def test_each_reason_has_plain_words_and_a_next_action(reason: str) -> None:
    state = hit_state(inputs(tee=NO_BALL, blocked=blocked(reason)))
    assert (state.kind, state.word) == (HitKind.NOT_READY, "NOT READY")
    why, action = BLOCK_REASONS[reason]
    assert state.action == f"Hit heard, but no shot recorded: {why}."
    assert state.detail == (action or "Put a ball on the tee.")
    assert state.button == "missed" and state.colour == style.MISSED
    # The words fit in the sentence, and no text is the arm command.
    assert why[0].islower() and why[-1] not in ".!?"
    assert not any(is_arm_command(t) for t in (why, action, state.action, state.detail))


def test_the_table_has_each_reason_of_the_core() -> None:
    assert set(BLOCK_REASONS) == set(get_args(out.BlockReason)) == set(BLOCK_TEXTS)


def test_a_new_reason_of_the_core_shows_the_text_of_the_core() -> None:
    hit = BlockedHit(NOW, "later", None, "The gate had  a new reason.")
    state = hit_state(inputs(tee=NO_BALL, blocked=hit))
    assert state.action.endswith("recorded: the gate had a new reason.")
    assert state.detail == "Put a ball on the tee."
    assert BlockedHit(NOW, "later").why == "the ball gate was closed"


@pytest.mark.parametrize(
    ("source", "words"),
    [("radar", "Swing or hit heard"), ("mic", "Hit heard"), (None, "Hit heard")],
)
def test_a_count_of_the_radar_alone_is_not_certainly_a_hit(source: Any, words: str) -> None:
    state = hit_state(inputs(tee=NO_BALL, blocked=blocked(source=source)))
    assert state.action.startswith(f"{words}, but no shot recorded: ")


# ---------------------------------------------------------------- the time and the sequence


def test_the_time_limit() -> None:
    assert BLOCKED_S == 15.0 > hs.RESULT_S
    assert is_heard(hit_state(inputs(tee=NO_BALL, blocked=blocked(age_s=0))))
    late = hit_state(inputs(tee=NO_BALL, blocked=blocked(age_s=14.9)))
    assert is_heard(late) and late.button is None
    state = hit_state(inputs(tee=NO_BALL, blocked=blocked(age_s=15)))
    assert state == hit_state(inputs(tee=NO_BALL))


TOO_LATE = "Key M does not get the radar data of this hit any more."


@pytest.mark.parametrize("reason", ["no_ball", "not_watched", "just_placed"])
def test_the_button_goes_away_when_the_radar_data_of_the_hit_are_gone(reason: str) -> None:
    """The dump of the controller has the last 10 s before the push of the key."""
    now = hit_state(inputs(tee=NO_BALL, blocked=blocked(reason, age_s=7.9)))
    late = hit_state(inputs(tee=NO_BALL, blocked=blocked(reason, age_s=8.0)))
    assert now.button == "missed" and TOO_LATE not in now.detail
    # The text stays, and the second line tells it. The next action stays too.
    assert late.button is None and late.action == now.action and is_heard(late)
    assert late.detail == f"{TOO_LATE} {now.detail}"


@pytest.mark.parametrize(
    ("changes", "kind", "action"),
    [
        ({"fault": "Strobe on time"}, HitKind.FAULT, "Strobe on time."),
        ({"link_status": LOST}, HitKind.NOT_CONNECTED, "Keep away"),
        ({"session": "none"}, HitKind.NOT_CONNECTED, "There is no session."),
        ({"shot": ShotInWork(1, NOW)}, HitKind.SHOT, "Receiving"),
        ({"shot": ShotInWork(1, NOW, "missed")}, HitKind.SHOT, "Missed shot"),
        ({"result": RESULT}, HitKind.RESULT, "NO RESULT"),
        # The gate is open now: a hit is recorded.
        ({"tee": fake.tee_event("placed", gate="open")}, HitKind.READY, "Hit the ball."),
        ({"tee": fake.tee_event("stale", gate="open")}, HitKind.ARMED_NOT_WATCHED, "The ball g"),
        ({"tee": fake.tee_event(enabled=False)}, HitKind.ARMED_NOT_WATCHED, "A trigger starts"),
        # The steps that come first.
        ({"arm": MAYBE}, HitKind.NOT_READY, hs.DOUBT_TEXT),
        (
            {"arm": fake.ArmState(0, True, "stop sent", "stopped", can_arm=True)},
            HitKind.NOT_READY,
            hs.STOP_SENT_TEXT,
        ),
        ({"arm": fake.ArmState(0, True, "bench", "bench")}, HitKind.NOT_READY, hs.BENCH_TEXT),
        ({"arm": None}, HitKind.NOT_READY, hs.NO_ARM_STATE_TEXT),
        ({"arm": IDLE, "after_fault": hs.AFTER_FAULT_TEXT}, HitKind.NOT_READY, "Do the steps"),
        ({"calibration": FIXTURE}, HitKind.NOT_READY, hs.FIXTURE_ARMED_TEXT),
        ({"tee_problem": PROBLEM, "arm": IDLE}, HitKind.NOT_READY, "Watch flash not seen."),
        (
            {"link_status": dataclasses.replace(LINK, failed=("radar",))},
            HitKind.NOT_READY,
            "Push Stop (Esc) first.",
        ),
    ],
)
def test_the_states_that_come_before_a_blocked_trigger(
    changes: dict[str, Any], kind: HitKind, action: str
) -> None:
    state = hit_state(inputs(**{"tee": NO_BALL, "blocked": blocked()} | changes))
    assert state.kind is kind and state.action.startswith(action) and not is_heard(state)
    assert state.button != "missed"


@pytest.mark.parametrize(
    ("changes", "detail"),
    [
        # The arm ended: a ball on the tee is not sufficient. The second line gives the next step.
        ({"arm": IDLE}, hs.ARM_TEXT),
        ({"arm": cannot_arm("The setup preview is open.")}, PAGE_OPEN),
        ({"arm": IDLE, "calibration": NO_CAL, "live_calibration": None}, "There is no camera"),
        ({"arm": dataclasses.replace(ARMED, arm_end_ns=NOW)}, "Put a ball on the tee and"),
        ({"result": dataclasses.replace(RESULT, t_ns=NOW - 9 * S)}, "Put a ball on the tee and"),
    ],
)
def test_a_blocked_trigger_comes_before_the_other_states(
    changes: dict[str, Any], detail: str
) -> None:
    state = hit_state(inputs(**{"tee": NO_BALL, "blocked": blocked()} | changes))
    assert is_heard(state) and state.detail.startswith(detail)


def test_the_blocked_trigger_shows_after_the_result_of_the_shot_before() -> None:
    """A trigger during the result shows when the result ends: it is not lost."""
    result = dataclasses.replace(RESULT, t_ns=NOW)
    hit = BlockedHit(NOW + S, "no_ball")
    for seconds, heard in ((1.0, False), (7.9, False), (8.0, True), (15.9, True), (16.0, False)):
        now = NOW + round(seconds * S)
        arm = dataclasses.replace(ARMED, arm_end_ns=now + 100 * S)
        state = hit_state(inputs(now_ns=now, arm=arm, tee=NO_BALL, blocked=hit, result=result))
        assert is_heard(state) == heard, seconds
        if heard:  # the time of the button counts from the event, not from the end of the result
            assert (state.button == "missed") == (seconds < 9.0)
            assert (TOO_LATE in state.detail) == (seconds >= 9.0)


@pytest.mark.parametrize(
    ("reason", "source", "shows"),
    [
        ("no_ball", None, True),
        ("no_ball", "radar", True),
        ("no_ball", "manual", False),
        ("calibration", None, False),
        ("after_shot", None, False),
        ("watch_fault", "mic", True),
    ],
)
def test_which_events_show(reason: str, source: Any, shows: bool) -> None:
    assert shows_blocked(event(reason, source)) is shows


# ---------------------------------------------------------------- the problem of the tee watcher


def test_the_problem_shows_until_the_next_arm() -> None:
    state = hit_state(inputs(arm=IDLE, tee_problem=PROBLEM))
    assert (state.kind, state.action) == (HitKind.NOT_READY, PROBLEM)
    # A missing calibration or an open gate of an old event does not hide it.
    no_cal = {"calibration": NO_CAL, "live_calibration": None}
    assert hit_state(inputs(arm=IDLE, tee_problem=PROBLEM, **no_cal)).action == PROBLEM
    assert hit_state(inputs(tee_problem=PROBLEM)).action == PROBLEM
    # Also the result of the shot before does not hide it.
    assert hit_state(inputs(arm=IDLE, tee_problem=PROBLEM, result=RESULT)).action == PROBLEM
    # "Push R" is always in the text, and one time.
    short = hit_state(inputs(arm=IDLE, tee_problem="No watch frames (camera B)"))
    assert short.action == "No watch frames (camera B). Push R to arm again."
    blocked_arm = cannot_arm("The setup preview is open.")
    state = hit_state(inputs(arm=blocked_arm, tee_problem=PROBLEM))
    assert state.action == PROBLEM and state.detail.startswith(PAGE_OPEN)


@pytest.mark.parametrize(
    ("changes", "kind"),
    [
        ({"fault": "Strobe on time"}, HitKind.FAULT),
        ({"link_status": LOST}, HitKind.NOT_CONNECTED),
        ({"shot": ShotInWork(1, NOW)}, HitKind.SHOT),
    ],
)
def test_the_states_before_the_problem(changes: dict[str, Any], kind: HitKind) -> None:
    assert hit_state(inputs(**{"arm": IDLE, "tee_problem": PROBLEM} | changes)).kind is kind
    doubt = hit_state(inputs(arm=MAYBE, tee_problem=PROBLEM))
    assert doubt.action == hs.DOUBT_TEXT


# ---------------------------------------------------------------- the main window with a fake core


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        # The UTC time of the window goes with the clock of the test.
        r.proxy._wall_clock = lambda: UTC_0 + r.clock.value / S  # type: ignore[method-assign]
        r.window.resize(1920, 1080)
        process_events()
        yield r


UTC_0 = 1_797_000_000.0


def utc_text(t_ns: int) -> str:
    moment = datetime.fromtimestamp(UTC_0 + t_ns / S, UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def start_armed(rig: UiRig, tee: Any = NO_BALL) -> Any:
    app = rig.start()
    now = rig.clock.value
    arm = out.ArmState(now, True, "armed", "armed", arm_end_ns=now + 280 * S, can_arm=True)
    cameras = [out.CameraStatus(0, c, True, "trigger", "ok") for c in ("a", "b")]
    rig.emit(LINK, *cameras, CAL, out.LiveCalibrationStatus(0, "full"), arm, tee)
    rig.clear_sent()
    return app


def banner(rig: UiRig) -> HitState:
    return rig.window.top_bar.banner.state


def missed(number: int, press_ns: int) -> Any:
    record = dataclasses.replace(fake.make_missed_record(number), press_utc=utc_text(press_ns))
    return fake.completed(record)


def shot(number: int, t_ns: int) -> Any:
    record = dataclasses.replace(fake.make_shot_record(number), created_utc=utc_text(t_ns))
    return fake.completed(record)


def rows(rig: UiRig) -> list[tuple[str, str]]:
    """The first and the last text of each row of the history."""
    return [(row[0], row[-1]) for row in rig.window.history.row_texts()]


NO_BALL_ROW = ("-", "no record: there was no ball on the tee")


def test_the_banner_and_the_history_row(rig: UiRig) -> None:
    app = start_armed(rig)
    now = rig.clock.value
    rig.emit(shot(1, now - 60 * S), event(t_ns=now))
    assert not is_heard(banner(rig))  # the result of the shot before keeps its time
    now = rig.clock.advance(9)
    rig.emit(event(t_ns=now))
    assert is_heard(banner(rig)) and rig.window.top_bar.arm_label.text().startswith("ARMED")
    table = rig.window.history
    local = datetime.fromtimestamp(UTC_0 + now / S).astimezone().strftime("%H:%M:%S")
    assert table.row_texts()[0] == ("-", local, "7i", NO_BALL_ROW[1])
    # It is no record: the newest record, the keys and a click do not change.
    assert [s.number for s in table.summaries] == [1] and rig.window.last_number == 1
    selected: list[int] = []
    table.selected.connect(selected.append)
    table.click(0)
    assert selected == [] and rig.window.shown_number == 1
    table.click(2)
    assert selected == [1]
    assert app.command_names() == []
    # The time limit, without a new event.
    rig.clock.advance(15)
    rig.window.tick()
    assert not is_heard(banner(rig)) and len(table.lines) == 3


def test_the_button_sends_what_key_m_sends(rig: UiRig) -> None:
    app = start_armed(rig)
    w = rig.window
    rig.emit(event(t_ns=rig.clock.value))
    button = w.top_bar.banner.button
    assert button.isVisible() and button.focusPolicy() is Qt.FocusPolicy.NoFocus
    assert font_boxes()[0] or button.text() == ACTION_BUTTONS["missed"][0]
    for key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
        QTest.keyClick(w.centralWidget(), key)
    QTest.mouseClick(w.top_bar.banner, Qt.MouseButton.LeftButton)
    assert app.command_names() == []
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    by_button = list(app.commands)
    assert by_button == [cmd.UserActivity(), cmd.MissedShot(rig.clock.value)]
    assert QApplication.focusWidget() is w.centralWidget()
    rig.clear_sent()
    QTest.keyClick(w.centralWidget(), Qt.Key.Key_M)
    assert list(app.commands) == by_button
    rig.clear_sent()
    QTest.keyClick(w.centralWidget(), Qt.Key.Key_Escape)
    assert app.command_names() == ["Stop"]
    rig.clear_sent()
    QTest.keyClick(w.centralWidget(), Qt.Key.Key_R)
    assert app.command_names() == ["UserActivity", "Ready"]


@pytest.mark.parametrize("size", [(1366, 768), (1366, 698), (1000, 698)])
def test_the_texts_of_the_banner_are_complete_in_a_small_window(
    rig: UiRig, size: tuple[int, int]
) -> None:
    rig.window.resize(*size)
    start_armed(rig)
    for reason in BLOCK_REASONS:
        if reason in ("calibration", "after_shot"):
            continue
        rig.emit(event(reason, "radar", t_ns=rig.clock.value))
        shown = rig.window.top_bar.banner
        assert is_heard(shown.state)
        if size[0] >= 1366 and not font_boxes()[0]:
            assert shown.complete and shown.button.isVisible(), reason
            corner = shown.button.geometry()
            assert shown.rect().contains(corner)


def test_the_button_hides_8_s_after_the_time_of_the_event(rig: UiRig) -> None:
    app = start_armed(rig)
    shown = rig.window.top_bar.banner
    now = rig.clock.value
    # The event comes to the window 3 s after its own time, while a result shows.
    rig.emit(shot(1, now), event(t_ns=now - 3 * S))
    assert not is_heard(shown.state)
    rig.clock.advance(4.9)
    rig.window.tick()
    assert not is_heard(shown.state)
    rig.clock.advance(3.2)  # the end of the result, 11.1 s after the event
    rig.window.tick()
    assert is_heard(shown.state) and not shown.button.isVisible()
    assert shown.state.detail.startswith(TOO_LATE)
    assert app.command_names() == []
    # Without a result: the button, then only the text.
    now = rig.clock.advance(20)
    rig.emit(event(t_ns=now))
    assert shown.button.isVisible()
    rig.clock.advance(7.9)
    rig.window.tick()
    assert shown.button.isVisible()
    rig.clock.advance(0.1)
    rig.window.tick()
    assert is_heard(shown.state) and not shown.button.isVisible()


@pytest.mark.parametrize("size", [(1920, 1080), (1366, 768), (1366, 698)])
@pytest.mark.parametrize("calibrated", [True, False])
def test_the_text_about_the_radar_data_is_complete(
    rig: UiRig, size: tuple[int, int], calibrated: bool
) -> None:
    rig.window.resize(*size)
    start_armed(rig)
    if not calibrated:  # the mark about the calibration is in the second line too
        rig.emit(NO_CAL, out.LiveCalibrationStatus(1, "nominal"))
    for reason in BLOCK_REASONS:
        if reason in ("calibration", "after_shot"):
            continue
        rig.emit(event(reason, "radar", t_ns=rig.clock.value))
        rig.clock.advance(9)
        rig.window.tick()
        shown = rig.window.top_bar.banner
        assert is_heard(shown.state) and TOO_LATE in shown.state.detail
        assert font_boxes()[0] or shown.complete, reason


@pytest.mark.parametrize("push", [Qt.Key.Key_M, None])
def test_a_push_that_the_core_refuses_does_not_hide_the_next_hit(rig: UiRig, push: Any) -> None:
    """The core refuses key M while a missed-shot transfer runs (core/dumping.py)."""
    start_armed(rig)
    w = rig.window
    first = rig.clock.value
    QTest.keyClick(w.centralWidget(), Qt.Key.Key_M)
    rig.emit(out.DumpProgress(first, 1, 100, 1067, 0, 12, "receiving data"))
    rig.clock.advance(5)
    rig.emit(out.DumpProgress(rig.clock.value, 1, 500, 1067, 0, 12, "receiving data"))
    if push is not None:
        QTest.keyClick(w.centralWidget(), push)
    now = rig.clock.advance(0.6)
    rig.emit(event(t_ns=now))
    assert w.blocked_hit is not None and rows(rig) == [NO_BALL_ROW]
    rig.emit(missed(1, first))
    rig.clock.advance(8)  # the time of the record in the banner, less than BLOCKED_S
    w.tick()
    assert is_heard(banner(rig))
    # A push after the transfer counts again.
    press = rig.clock.advance(20)
    QTest.keyClick(w.centralWidget(), Qt.Key.Key_M)
    rig.emit(out.DumpProgress(press, 2, 100, 1067, 0, 12, "receiving data"))
    rig.emit(event(t_ns=rig.clock.advance(0.6)))
    assert w.blocked_hit is None
    # The core can accept a push before the window has the record of the transfer before.
    press = rig.clock.advance(12)
    QTest.keyClick(w.centralWidget(), Qt.Key.Key_M)
    rig.emit(out.DumpProgress(press, 3, 100, 1067, 0, 12, "receiving data"))
    rig.emit(event(t_ns=rig.clock.advance(0.6)))
    assert w.blocked_hit is None


def test_an_open_gate_ends_the_blocked_state_for_good(rig: UiRig) -> None:
    start_armed(rig)
    rig.emit(event(t_ns=rig.clock.value))
    assert is_heard(banner(rig))
    rig.emit(fake.tee_event("placed", gate="open"))
    assert banner(rig).kind is HitKind.READY
    rig.emit(NO_BALL)
    assert banner(rig).kind is HitKind.NOT_READY and not is_heard(banner(rig))
    # Also when the gate opened while a result was in the banner.
    rig.emit(shot(1, rig.clock.value), event(t_ns=rig.clock.value))
    rig.emit(fake.tee_event("placed", gate="open"), NO_BALL)
    rig.clock.advance(9)
    rig.window.tick()
    assert not is_heard(banner(rig))


def test_a_new_shot_ends_the_blocked_state(rig: UiRig) -> None:
    start_armed(rig)
    rig.emit(event(t_ns=rig.clock.value), out.ShotStarted(1, 1, 1))
    assert banner(rig).kind is HitKind.SHOT and rig.window.blocked_hit is None
    assert rows(rig) == [NO_BALL_ROW]  # the row stays


def test_events_that_do_not_show(rig: UiRig) -> None:
    app = start_armed(rig)
    now = rig.clock.value
    before = banner(rig)
    count = len(rig.window.messages.entries())
    rig.emit(event("no_ball", "manual", t_ns=now), event("calibration", t_ns=now))
    assert len(rig.window.messages.entries()) == count
    rig.emit(event("after_shot", "radar", t_ns=now))
    assert banner(rig) == before and rows(rig) == []
    entry = rig.window.messages.entries()[0]
    assert "Swing or hit heard directly after a shot" in str(entry)
    assert app.command_names() == []


def test_the_missed_record_replaces_the_row(rig: UiRig) -> None:
    """One hit, one row: the event, then key M, then the record."""
    start_armed(rig)
    w = rig.window
    rig.emit(event(t_ns=rig.clock.value))
    press = rig.clock.advance(4)
    QTest.keyClick(w.centralWidget(), Qt.Key.Key_M)
    rig.emit(out.DumpProgress(press, 1, 100, 1067, 0, 12, "receiving data"))
    assert banner(rig).kind is HitKind.SHOT and rows(rig) == [NO_BALL_ROW]
    rig.clock.advance(2)
    rig.emit(missed(1, press))
    assert rows(rig) == [("#0001", "MISSED")]
    assert banner(rig).word == "MISSED" and w.blocked_hit is None
    rig.clock.advance(9)
    rig.window.tick()
    assert not is_heard(banner(rig))


@pytest.mark.parametrize("record_first", [False, True])
def test_an_event_that_comes_after_key_m(rig: UiRig, record_first: bool) -> None:
    """The count comes up to 1 s after the hit: the user can be faster."""
    start_armed(rig)
    press = rig.clock.value
    QTest.keyClick(rig.window.centralWidget(), Qt.Key.Key_M)
    now = rig.clock.advance(0.6)
    parts = [event(t_ns=now), missed(1, press)]
    for part in reversed(parts) if record_first else parts:
        rig.emit(part)
        assert not is_heard(banner(rig))
    assert rows(rig) == [("#0001", "MISSED")]


def test_a_missed_record_replaces_only_the_row_of_its_hit(rig: UiRig) -> None:
    start_armed(rig)
    first = rig.clock.value
    rig.emit(event("moving", t_ns=first))
    second = rig.clock.advance(6)
    rig.emit(event(t_ns=second))
    press = rig.clock.advance(3)
    rig.emit(missed(1, press))
    moving = ("-", "no record: the ball was not still for long enough")
    assert rows(rig) == [("#0001", "MISSED"), moving]
    # A second record 10 s after the first hit: it does not have the radar data of that hit.
    rig.emit(missed(2, press + S))
    assert rows(rig) == [("#0002", "MISSED"), ("#0001", "MISSED"), moving]
    now = rig.clock.advance(60)
    rig.emit(event(t_ns=now), missed(3, now + round(8.1 * S)))
    assert rows(rig)[:2] == [("#0003", "MISSED"), NO_BALL_ROW]
    rig.emit(missed(4, now + 8 * S))
    assert NO_BALL_ROW not in rows(rig)
    now = rig.clock.advance(60)
    rig.emit(event(t_ns=now))
    # A shot record never replaces a row.
    rig.emit(shot(5, now + S))
    assert NO_BALL_ROW in rows(rig)


MOVING_ROW = ("-", "no record: the ball was not still for long enough")


@pytest.mark.parametrize("seconds", [6.0, 13.0])
def test_a_record_after_an_open_gate_replaces_no_row_of_before(rig: UiRig, seconds: float) -> None:
    """A practice swing is blocked, then TEE READY, then a hit without a trigger, then key M."""
    start_armed(rig)
    rig.emit(event("moving", t_ns=rig.clock.value))
    now = rig.clock.advance(2)
    rig.emit(fake.tee_event("placed", t_ns=now, gate="open"))
    now = rig.clock.advance(1)
    rig.emit(fake.tee_event("no_ball", t_ns=now, gate="closed"))
    press = rig.clock.advance(seconds - 3)
    rig.emit(missed(1, press))
    assert rows(rig) == [("#0001", "MISSED"), MOVING_ROW]


def test_an_open_gate_after_the_push_does_not_end_the_match(rig: UiRig) -> None:
    """The transfer of the data takes seconds: the gate can open before the record is complete."""
    start_armed(rig)
    rig.emit(event("moving", t_ns=rig.clock.value))
    press = rig.clock.advance(3)
    now = rig.clock.advance(4)
    rig.emit(fake.tee_event("placed", t_ns=now, gate="open"))
    rig.clock.advance(8)
    rig.emit(missed(1, press))
    assert rows(rig) == [("#0001", "MISSED")]


def test_the_last_count_before_the_gate_opened_comes_after_the_open_gate(rig: UiRig) -> None:
    start_armed(rig)
    now = rig.clock.value
    rig.emit(fake.tee_event("placed", t_ns=now, gate="open"), event("moving", t_ns=now))
    rig.emit(missed(1, rig.clock.advance(4)))
    assert rows(rig) == [("#0001", "MISSED"), MOVING_ROW]


def test_the_record_replaces_the_row_of_the_hit_and_not_of_the_walk_after_it(rig: UiRig) -> None:
    """A blocked hit, 3 s later the user moves near the radar without a ball, 2 s later key M."""
    start_armed(rig)
    rig.emit(event("moving", t_ns=rig.clock.value))
    rig.emit(event("no_ball", t_ns=rig.clock.advance(3)))
    rig.emit(missed(1, rig.clock.advance(2)))
    assert rows(rig) == [("#0001", "MISSED"), NO_BALL_ROW]


def test_the_rule_for_the_row_of_a_push() -> None:
    def row(since: float, end: float, ball: bool = True) -> history.BlockedRow:
        return history.BlockedRow(since, end, "", ball=ball)

    of = history.row_of_press
    old, near, walk = row(3, 4), row(6, 7), row(8, 9, ball=False)
    after = row(10.5, 11.5)
    assert of([walk, near, old], 10) is near  # the nearest one with a ball
    assert of([after, walk, near, old], 10) is near  # not one that starts after the push
    assert of([walk], 10) is walk  # the detector can lose a ball
    assert of([after], 10) is after  # a slow link
    assert of([old], 12) is old and of([old], 12.1) is None
    assert of([], 10) is None


def test_a_joined_row_has_a_limit_and_the_newest_reason(rig: UiRig) -> None:
    """A person moves near the radar for 60 s: each second has an event."""
    start_armed(rig)
    table = rig.window.history
    rig.emit(event("just_placed", t_ns=rig.clock.value))
    rig.emit(event("moving", t_ns=rig.clock.advance(1)))
    assert rows(rig) == [MOVING_ROW]  # one hit: one row, with the reason of the hit state
    assert banner(rig).action.endswith(f"{table.blocked[0].why}.")
    for _ in range(58):
        rig.emit(event("no_ball", t_ns=rig.clock.advance(1)))
        newest = table.blocked[0]
        assert newest.why == "there was no ball on the tee"
        assert newest.end_s - newest.since_s <= 3.0
    assert rows(rig) == [NO_BALL_ROW] * BLOCKED_ROWS
    # Two events with 0.5 s between them are two rows.
    rig.emit(event("moving", t_ns=rig.clock.advance(5)))
    rig.emit(event("no_ball", t_ns=rig.clock.advance(1.5)))
    assert rows(rig)[:2] == [NO_BALL_ROW, MOVING_ROW]


def test_the_rows_are_in_the_sequence_of_the_time(rig: UiRig) -> None:
    start_armed(rig)
    t = rig.clock.value
    rig.emit(shot(1, t - 30 * S), event(t_ns=t), shot(2, t + 5 * S))
    assert [r[0] for r in rows(rig)] == ["#0002", "-", "#0001"]
    # The counts of two adjacent seconds are one hit.
    rig.emit(event("moving", t_ns=t + S, since_ns=t))
    assert [r[0] for r in rows(rig)] == ["#0002", "-", "#0001"]
    for n in range(2, 8):
        rig.emit(event(t_ns=t + 10 * n * S))
    assert [r[0] for r in rows(rig)] == ["-"] * BLOCKED_ROWS + ["#0002", "#0001"]


def test_a_new_session_has_no_old_blocked_trigger(rig: UiRig) -> None:
    start_armed(rig)
    rig.emit(event(t_ns=rig.clock.value), out.TeeWatchProblem(1, "flash_not_seen", PROBLEM))
    rig.proxy.end_session()
    assert rig.proxy.wait_worker(5)
    rig.drain()
    assert rig.window.blocked_hit is None and rig.window.tee_problem == ""
    rig.start("second")
    assert rows(rig) == []


def test_the_times_of_the_summaries() -> None:
    assert utc_seconds("1970-01-01T00:00:10.500000Z") == 10.5
    assert utc_seconds(None) is None and utc_seconds("?") is None
    summary = RecordSummary.from_completed(fake.completed(fake.make_missed_record(1)))
    assert summary.utc_s == utc_seconds("2026-12-20T19:31:00.000000Z")
    table = HistoryTable()
    table.add(dataclasses.replace(summary, utc_s=None))  # a time that is not known
    assert len(table.lines) == 1
    table.deleteLater()


def test_the_problem_is_no_fault_in_the_window(rig: UiRig) -> None:
    app = start_armed(rig)
    w = rig.window
    reason = "Watch flash not seen. Push R to arm again."
    bad = fake.tee_event("dark", flash_ok=False, reason=reason)
    idle = out.ArmState(1, False, "idle", "idle", can_arm=True)
    rig.emit(out.TeeWatchProblem(1, "flash_not_seen", PROBLEM), bad, idle)
    assert banner(rig).kind is HitKind.NOT_READY and banner(rig).action == PROBLEM
    assert w.fault_window is None and w.open_fault is None
    assert w.tee_panel.state_text == ts.FLASH_FAULT_TEXT
    assert w.tee_panel.indicator.colour == style.FAIL
    # Without a calibration too: before, NOT CALIBRATED came first.
    rig.emit(NO_CAL, out.LiveCalibrationStatus(1, "nominal"))
    assert banner(rig).action == PROBLEM
    # A fault of the controller opens the window as before.
    rig.emit(out.FaultRaised(2, "Strobe on time", False))
    assert w.fault_window is not None and w.fault_window.isVisible()
    assert banner(rig).kind is HitKind.FAULT
    rig.emit(out.FaultCleared(3))
    assert banner(rig).action == PROBLEM
    # The core ends the problem at the next arm of the user.
    rig.emit(fake.tee_event("no_ball", flash_ok=None))
    assert w.tee_problem == "" and banner(rig).action != PROBLEM
    assert app.command_names() == []


# ---------------------------------------------------------------- the real core


@pytest.fixture
def e2e(tmp_path: Path, tee_sim_setup: Any) -> Iterator[EndToEnd]:
    rig = EndToEnd(tmp_path, tee_sim_setup)
    rig.window.resize(1920, 1080)
    try:
        yield rig
    finally:
        rig.close()


def watch_the_tee(e2e: EndToEnd) -> None:
    zones = {c: TeeZone(*TEE_BALL[c], 45.0) for c in ("a", "b")}
    e2e.proxy.command(cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones, still_s=0.5)))  # type: ignore[arg-type]
    e2e.wait(lambda: e2e.proxy.tee_event is not None and e2e.proxy.tee_event.enabled, what="tee")


def test_a_trigger_while_the_gate_is_closed_then_key_m(e2e: EndToEnd) -> None:
    e2e.start_from_the_dialog("blocked")
    w, scenes = e2e.window, e2e.sim.scenes
    assert scenes is not None
    for scene in scenes.values():
        scene.remove()
    watch_the_tee(e2e)
    e2e.arm_with_r()
    e2e.wait(lambda: w.tee_panel.state_text == ts.NO_BALL_TEXT, 30.0, "no ball in the panel")
    assert w.tee_panel.sketch.ball is None and w.tee_panel.sketch.words == "no ball"
    arms = e2e.arm_lines()
    assert not e2e.ctl.inject_shot("radar")  # the gate is closed: no shot
    e2e.wait(lambda: is_heard(w.top_bar.banner.state), 30.0, "the blocked trigger")
    state = w.top_bar.banner.state
    assert state.action == "Hit heard, but no shot recorded: there was no ball on the tee."
    assert e2e.arm_text().startswith("ARMED")
    assert w.history.row_texts()[0][::3] == ("-", "no record: there was no ball on the tee")
    assert w.history.summaries == []
    e2e.key(Qt.Key.Key_M)
    e2e.wait(lambda: any(s.kind == "missed" for s in w.history.summaries), 60.0, "the record")
    (row,) = w.history.row_texts()  # the record took the place of the blocked trigger
    assert row[0] == "#0001" and row[-1].startswith("MISSED")
    assert e2e.arm_lines()[len(arms) :] in ([], ["ready extend 300"])  # key M is user activity
    # A ball on the tee: the drawing shows it, and the next hit is recorded.
    for camera, scene in scenes.items():
        scene.place(*TEE_BALL[camera])
    e2e.wait(lambda: w.tee_panel.state_text == ts.GATE_OPEN_TEXT, 30.0, "the open gate")
    ball = w.tee_panel.sketch.ball
    assert ball is not None and ball.state == "still" and not ball.arrow
    assert abs(ball.x) < 0.1 and abs(ball.y) < 0.1 and w.tee_panel.sketch.camera == "a"
    # The controller makes no watch frames now: the ball of the opening stays, in its own style.
    e2e.wait(lambda: w.tee_panel.held, 10.0, "the ball of the opening")
    assert w.tee_panel.state_text == ts.GATE_OPEN_TEXT
    e2e.settle(1.0)
    held = w.tee_panel.sketch.ball
    assert held is not None and held.held and abs(held.x) < 0.1
    assert w.tee_panel.small_text.startswith("Ball seen when the gate opened.")
    e2e.key(Qt.Key.Key_Escape)
    e2e.wait(lambda: not e2e.ctl.armed, what="not armed")
    e2e.wait(lambda: w.tee_panel.state_text != ts.GATE_OPEN_TEXT, 10.0, "the closed gate")
    assert w.tee_panel.sketch.ball is None


@pytest.mark.parametrize(
    ("kind", "panel", "words"),
    [
        ("flash_not_seen", ts.FLASH_FAULT_TEXT, "Watch flash not seen"),
        ("no_frames", ts.FRAMES_FAULT_TEXT, "No watch frames"),
    ],
)
def test_the_problems_of_the_tee_watcher(e2e: EndToEnd, kind: str, panel: str, words: str) -> None:
    problems: list[Any] = []
    e2e.proxy.events.tee_watch_problem.connect(problems.append)
    e2e.start_from_the_dialog("problem")
    w, scenes = e2e.window, e2e.sim.scenes
    assert scenes is not None
    if kind == "flash_not_seen":
        for scene in scenes.values():
            scene.flash_lights = False
    else:
        e2e.sim.layers["b"].trigger_drop = 1.0  # camera B gives no watch frames
    watch_the_tee(e2e)
    e2e.push_ready()
    e2e.wait(lambda: bool(problems), 40.0, "the problem")
    assert problems[0].kind == kind
    e2e.wait(lambda: not e2e.ctl.armed and e2e.arm.can_arm, 20.0, "stopped")
    e2e.settle(0.5)
    state = w.top_bar.banner.state
    assert state.kind is HitKind.NOT_READY and state.action == problems[0].text
    assert state.action.startswith(words) and state.action.endswith("Push R to arm again.")
    assert w.tee_panel.state_text == panel and w.tee_panel.indicator.colour == style.FAIL
    assert w.tee_panel.sketch.ball is None
    assert w.fault_window is None and w.open_fault is None
    # R arms again, and the problem ends. A real fault then opens the fault window.
    for scene in scenes.values():
        scene.flash_lights = True
    e2e.sim.layers["b"].trigger_drop = 0.0
    e2e.arm_with_r()
    e2e.wait(lambda: w.tee_problem == "", 20.0, "the end of the problem")
    e2e.wait(lambda: w.tee_panel.state_text != panel, 20.0, "the panel")
    e2e.ctl.inject_fault()
    e2e.wait(lambda: w.fault_window is not None and w.fault_window.isVisible(), 20.0, "the fault")
    assert w.top_bar.banner.state.kind is HitKind.FAULT
