"""The pages of the calibration steps change their widgets only after a change (issue #675): while
the window works, the threads that read the cameras wait. Two things are necessary: an update with
the same inputs does no work, and a page is never old. For the second one, each test compares the
page with itself after a complete update (``complete``)."""

# ruff: noqa: F811 (the fixtures of the other test file)

from __future__ import annotations

from collections import Counter
from dataclasses import fields, replace
from typing import Any

import numpy as np
import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QWidget
from test_ui_board_live_view import coverage, live, moving, sight, target
from test_ui_calibration_step import (  # noqa: F401
    board_file,
    event,
    light,
    result,
    rig,
    shown,
    taking,
)
from test_ui_tee_panel import tee, view
from test_ui_top_bar import armed, idle
from ui_rig import UiRig, process_events

from flopshot.calibration.flash_pictures import CameraPose
from flopshot.core import outputs as out
from flopshot.ui import board_capture as bc
from flopshot.ui import calibration_step as cs
from flopshot.ui import focus_step as fs
from flopshot.ui import session_step as ss
from flopshot.ui.board_live_view import Marks
from flopshot.ui.main_window import Page
from flopshot.ui.setup_steps import StepKey
from flopshot.ui.step_page import set_px

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

VIEW = np.full((400, 640, 3), 90, dtype=np.uint8)
S = 1_000_000_000


def spy(monkeypatch: Any, calls: Counter[str], owner: Any, name: str) -> None:
    before = getattr(owner, name)

    def counted(*args: Any, **kwargs: Any) -> Any:
        calls[name] += 1
        return before(*args, **kwargs)

    monkeypatch.setattr(owner, name, counted)


def look(page: QWidget, places: bool = True) -> list[Any]:
    """What a person sees of each widget of the page."""
    found = []
    for w in page.findChildren(QWidget):
        if isinstance(w, bc.TextRuler):
            continue
        text = w.text() if isinstance(w, QLabel | QAbstractButton) else ""
        place = w.geometry().getRect() if places and w.isVisible() else None
        style = (w.styleSheet(), w.font().pixelSize(), w.font().bold())
        found.append((w.objectName(), text, w.isHidden(), w.isEnabled(), w.toolTip(), style, place))
    return found


def forget(page: Any) -> None:
    """The page and its display know nothing of the last update."""
    page._shown = None
    display = getattr(page, "display", None)
    if display is not None:
        page._card_key = page._arranged = display._fitted = None
        for ruler in page.findChildren(bc.TextRuler):
            ruler._heights.clear()


def assert_not_old(rig: UiRig, page: Any, what: object = "") -> None:
    rig.window.tick()
    process_events(4)
    now = look(page)
    forget(page)
    rig.window.tick()
    process_events(4)
    for one, complete in zip(now, look(page), strict=True):
        assert one == complete, what


# ---------------------------------------------------------------- no work without a change


def test_the_same_state_does_no_work(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    moving(rig, phase_end_ns=None)
    rig.window.countdown.stop()  # only the ticks of this test
    rig.emit(armed(rig.proxy.now_ns(), 200, step=cs.STEP), live(rig))
    rig.window.tick()
    process_events(6)
    calls: Counter[str] = Counter()
    spy(monkeypatch, calls, cs.CalibrationStepPage, "show_state")
    spy(monkeypatch, calls, cs.CalibrationStepPage, "_show")
    spy(monkeypatch, calls, cs.CalibrationStepPage, "_arrange")
    spy(monkeypatch, calls, bc.PoseDisplay, "_texts_height")
    spy(monkeypatch, calls, bc, "draw_picture")
    for k in range(20):
        rig.clock.advance(0.1)  # the time of the arm changes, and no word of the page
        rig.emit(tee("moving", view("a", "moving", k % 5), t_ns=rig.proxy.now_ns()))
        rig.window.tick()
    assert calls == {"show_state": 40}
    rig.emit(live(rig, "still", "Hold the board still."))  # the text and the two pictures
    rig.window.tick()
    assert calls["draw_picture"] == 2 and calls["_arrange"] == 1 and not calls["_show"]
    rig.window.tick()
    assert calls["_arrange"] == 1


@pytest.mark.parametrize("key", [StepKey.FOCUS, StepKey.SESSION_CALIBRATION])
def test_the_other_pages_do_no_work_for_the_same_state(
    rig: UiRig, key: StepKey, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown(rig)
    rig.window.show_step(key)
    page: Any = rig.window.step_pages[key]
    rig.window.countdown.stop()
    rig.emit(armed(rig.proxy.now_ns(), 200))
    process_events(4)
    calls: Counter[str] = Counter()
    spy(monkeypatch, calls, type(page.card), "show_word")
    for _ in range(5):
        rig.clock.advance(0.1)
        rig.window.tick()
    assert not calls
    rig.emit(idle(rig.proxy.now_ns(), "the reason"))
    assert calls["show_word"] >= 1
    assert_not_old(rig, page)


# ---------------------------------------------------------------- never an old page

OTHER: dict[str, Any] = {
    "session": "none",
    "light": light("waiting"),
    "seconds": 20,
    "state": "ending",
    "phase": "paused",
    "trigger": "still",
    "focus": "loose",
}


def other(name: str, value: Any) -> Any:
    """Another value of a field."""
    if name in OTHER:
        return OTHER[name]
    if isinstance(value, bool):
        return not value
    return f"another {name}"


def base_inputs(rig: UiRig, page: Any) -> Any:
    state, _ = rig.window._arm_page_state()
    return page.inputs(state)


@pytest.mark.parametrize("phase", ["off", "move", "paused"])
def test_each_input_changes_the_page(rig: UiRig, phase: str) -> None:
    """Each field of ``BoardInputs`` alone, from three states: the page is the same as after a
    complete update."""
    page = shown(rig)
    if phase != "off":
        rig.emit(event(phase, can_continue=phase == "paused"))
    if phase == "move":  # else the strobe is off: "possibly on" hides the other words
        rig.emit(armed(rig.proxy.now_ns(), 200, step=cs.STEP), light("on"))
    start = base_inputs(rig, page)
    changed = set()
    for field in fields(start):
        page.show_state(start)
        before = look(page, places=False)
        new = replace(start, **{field.name: other(field.name, getattr(start, field.name))})
        page.show_state(new)
        now = look(page, places=False)
        forget(page)
        page.show_state(new)
        assert now == look(page, places=False), field.name
        if now != before:
            changed.add(field.name)
    assert {"connected", "loose"} <= changed
    if phase == "move":
        assert {"seconds", "trigger", "phase"} <= changed
    else:
        assert {
            "state",
            "focus",
            "unconfirmed",
            "board_ok",
            "board_text",
            "camera_problem",
        } <= changed
        assert {"optics_problem", "can_continue", "refused", "ended", "armed"} <= changed


def test_each_state_of_the_step_changes_the_page(rig: UiRig) -> None:
    """What ``show_state`` reads beside its inputs."""
    page = moving(rig, trigger="time")
    step = page.step
    inputs = base_inputs(rig, page)

    def update() -> None:
        page.show_state(inputs)  # always the same inputs

    update()
    assert page.pose_row.label.text().endswith("8 s") and page.calculate_button.isEnabled()
    step._pose_asked = [11.0]
    update()
    assert page.pose_row.label.text().endswith("11 s")
    step.calculate_sent = True
    update()
    assert not page.calculate_button.isEnabled()
    step.last = replace(step.last, text="Another text.", pairs=7)
    update()
    assert "Another text." in page.display.instruction.text()
    assert page.display.count.text().startswith("7 of")
    rig.emit(event("paused", can_continue=True))
    inputs = base_inputs(rig, page)
    update()
    mode = page.values.mode.combo
    before = page.mode_label.text()
    mode.blockSignals(True)
    mode.setCurrentIndex(1 - mode.currentIndex())
    mode.blockSignals(False)
    update()
    assert page.mode_label.text() != before
    step.solved = replace(step.last, result=result(), status="ok")
    update()
    assert page.result_card.isVisible()
    step.solved = None
    update()
    assert page.result_card.isHidden()


@pytest.mark.parametrize("size", [(1366, 768), (1920, 1080)])
def test_the_page_is_never_old_in_a_cycle(rig: UiRig, size: tuple[int, int]) -> None:
    """After each event of a cycle, the widgets and their places are those of a complete update."""
    rig.window.resize(*size)
    page = moving(rig)
    process_events(4)
    long = CameraPose(False, 0, "no picture with the complete light of the burst " * 2, VIEW)
    good = CameraPose(True, 60, "board found, 60 corners", VIEW)
    missing = ("camera A: tilt the board up or down",) * 5
    texts = ("Move the board up.", "Move the board down and farther away from the unit.")
    more: dict[str, Any] = {"trigger": "still", "coverage": coverage(), "pairs_wanted": 20}
    bad = {"pose_good": False, "pose_text": "NOT USED: " + "the board moved. " * 5}
    now = rig.proxy.now_ns()
    events = [
        live(rig, "target", texts[0]),
        live(rig, "target", texts[1]),
        armed(now, 30, step=cs.STEP),
        event("still", **more),
        event("picture", **more, missing=missing),
        event("wait", **more, **bad, cameras={"a": good, "b": long}, missing=missing),
        event("move", **more, **bad, target=target(2), cameras={"a": good, "b": long}),
        live(rig, "target", texts[1], 2),
        event("move", **more, pairs=3, target=target(3, camera="b"), cameras={"a": good}),
        event("paused", **more, can_continue=True, cameras={"a": good, "b": good}),
        idle(now),
        event("calculating", **more),
        event("failed", can_continue=True, result=result(), status="refused"),
    ]
    for one in events:
        rig.emit(one)
        assert_not_old(rig, page, one)
    rig.window.resize(size[0] - 150, size[1] - 60)
    process_events(4)
    assert_not_old(rig, page, "the size")
    rig.window.show_step(StepKey.FOCUS)
    rig.emit(event("off"))
    shown(rig)
    assert_not_old(rig, page, "shown again")


def left_two_times(rig: UiRig) -> cs.CalibrationStepPage:
    """The user left the page during the pictures and came back before the core told their end.
    The next way out changes no input of the page: only the page itself hides."""
    page = moving(rig)
    rig.emit(live(rig))
    rig.window.show_step(StepKey.FOCUS)
    shown(rig)
    assert page.step.state == "ending" and page.step.phase == "move" and not page.step.held
    assert page.display._timer.isActive()
    return page


def test_the_clock_of_the_display_stops_on_a_hidden_page(rig: UiRig) -> None:
    page = left_two_times(rig)
    rig.window.show_page(Page.PLAY)
    rig.window.tick()
    assert not page.isVisible() and not page.display._timer.isActive()
    shown(rig)
    assert page.display._timer.isActive()


def test_a_page_that_shows_again_does_not_show_an_old_picture_as_a_new_one(rig: UiRig) -> None:
    """At once, and not after the next tick of the clock of the display. Without a signal of the
    step, as for a window that the user made small: then no update comes while the page hides."""
    page = left_two_times(rig)
    rig.window.countdown.stop()  # no update while the window is small
    page.step.blockSignals(True)
    rig.window.hide()
    page.step.blockSignals(False)
    assert not page.isVisible()
    page.display._timer.stop()  # only the show of the page is in this test
    title = page.display.panels["a"].title
    before = title.text()
    rig.clock.advance(6)
    rig.window.show()
    rig.window.tick()
    assert title.text() != before and "6 s ago" in title.text()
    assert_not_old(rig, page)


def test_the_session_page_makes_a_complete_update_when_it_shows(
    rig: UiRig, monkeypatch: Any
) -> None:
    """Also with the same inputs: its places were possibly calculated while it was hidden."""
    shown(rig)
    rig.window.show_step(StepKey.SESSION_CALIBRATION)
    process_events(4)
    rig.window.countdown.stop()
    rig.window.tick()
    calls: Counter[str] = Counter()
    spy(monkeypatch, calls, ss.SessionStepPage, "_show")
    rig.window.tick()
    assert not calls
    rig.window.hide()
    rig.window.tick()
    rig.window.show()
    before = calls["_show"]
    rig.window.tick()
    rig.window.tick()
    assert calls["_show"] == before + 1


@pytest.mark.parametrize("way", ["step", "play", "window"])
def test_a_page_that_was_hidden_is_not_old(rig: UiRig, way: str) -> None:
    """The state changes while the page is hidden."""
    status = out.CalibrationStatusEvent(1, "cam", False, "s", "ok", text="a long text " * 30)
    steps = {
        StepKey.CAMERA_CALIBRATION: event("failed", can_continue=True, result=result()),
        StepKey.SESSION_CALIBRATION: status,
    }
    shown(rig)
    for key, change in steps.items():
        rig.window.show_step(key)
        process_events(4)
        page = rig.window.step_pages[key]
        if way == "window":
            rig.window.hide()
        elif way == "play":
            rig.window.show_page(Page.PLAY)
        else:
            rig.window.show_step(StepKey.FOCUS)
        assert not page.isVisible()
        rig.emit(change)
        rig.window.tick()
        rig.window.show()
        rig.window.show_step(key)
        assert_not_old(rig, page, key)


@pytest.mark.parametrize(
    "change",
    [
        {"target": replace(target(), tilt="left_away")},  # its longest live text is longer
        {"pictures": 10**30, "poses": 10**30},  # the line of the details is longer
    ],
    ids=["longest", "details"],
)
def test_a_longer_text_of_the_display_makes_new_heights(rig: UiRig, change: dict[str, Any]) -> None:
    """Each other text of the display is the same."""
    rig.window.resize(1500, 800)
    page = moving(rig, text="Move.")
    process_events(4)
    texts = page.display.texts()
    values = {"trigger": "still", "target": target(), "coverage": coverage(), "pairs_wanted": 20}
    rig.emit(event("move", text="Move.", **{**values, **change}))
    assert page.display.texts() == texts
    assert_not_old(rig, page)


def test_new_letters_of_the_system_make_a_new_layout(rig: UiRig, monkeypatch: Any) -> None:
    page = moving(rig)
    process_events(4)
    calls: Counter[str] = Counter()
    spy(monkeypatch, calls, cs.CalibrationStepPage, "_show")
    for kind in (QEvent.Type.FontChange, QEvent.Type.StyleChange, QEvent.Type.ScreenChangeInternal):
        QApplication.sendEvent(page, QEvent(kind))
        rig.window.tick()
    assert calls["_show"] == 3


def test_the_ruler_gives_the_height_of_the_label(rig: UiRig) -> None:
    """Also with the bold letters of a style sheet, as the text of a problem has."""
    page = taking(rig, "move", pairs_wanted=20)
    rig.emit(out.LinkStatus(1, False, False, "lost"))
    process_events()
    assert "bold" in page.state_label.styleSheet()
    labels = [page.state_label, page.caution_label, page.eyes_label, page.safety_label]
    ruler = bc.TextRuler(page)
    for label in [*labels, page.display.details, page.display.missing]:
        label.setMinimumHeight(0)
        for width in (200, 420, 700):
            for _ in range(2):  # measured, and kept
                assert ruler.height_of(label, width) == max(0, label.heightForWidth(width))
    before = ruler.height_of(page.eyes_label, 300)
    set_px(page.eyes_label, 40, False)
    assert ruler.height_of(page.eyes_label, 300) > before


# ---------------------------------------------------------------- the pictures


def test_a_picture_is_drawn_one_time(rig: UiRig, monkeypatch: pytest.MonkeyPatch) -> None:
    page = moving(rig)
    picture = page.display.panels["a"].picture
    calls: Counter[str] = Counter()
    spy(monkeypatch, calls, bc, "draw_picture")

    def draws(view: Any, marks: Marks) -> int:
        before = calls["draw_picture"]
        picture.show_marks(view, marks)
        return calls["draw_picture"] - before

    one = sight()
    marks = Marks(((0, 1), (1, 0)), target(), one, 1)
    assert draws(VIEW, marks) == 1
    assert draws(VIEW, replace(marks)) == 0  # other ``Marks`` with the same contents
    other_cells = replace(marks, cells=((1, 1), (1, 0)))
    assert draws(VIEW, other_cells) == 1
    for new in (  # each one is different from ``other_cells`` in one field
        replace(other_cells, target=target(2)),
        replace(other_cells, sight=sight()),
        replace(other_cells, sight_target=2),
        replace(other_cells, sight=None),
    ):
        draws(VIEW, other_cells)
        assert draws(VIEW, new) == 1, new
    assert draws(VIEW.copy(), new) == 1
    assert draws(None, Marks()) == 1 and picture.pixmap().isNull()


def test_a_hidden_picture_is_drawn_when_it_shows(rig: UiRig, monkeypatch: Any) -> None:
    page = moving(rig)
    picture = page.display.panels["a"].picture
    calls: Counter[str] = Counter()
    spy(monkeypatch, calls, bc, "draw_picture")
    picture.hide()
    picture.show_marks(VIEW, Marks(sight=sight()))
    assert not calls
    picture.show()
    assert calls["draw_picture"] == 1 and not picture.pixmap().isNull()


def test_the_letters_of_a_widget_are_set_after_another_font(rig: UiRig) -> None:
    label = QLabel("text")
    set_px(label, 20, True)
    font = label.font()
    font.setPixelSize(12)
    label.setFont(font)
    set_px(label, 20, True)
    assert label.font().pixelSize() == 20 and label.font().bold()
    label.setStyleSheet("font-weight: bold;")
    label.ensurePolished()
    set_px(label, 20, False)  # the style sheet makes it bold, not this
    label.setStyleSheet("")
    assert not label.font().bold()


def test_an_old_value_of_the_focus_does_not_stay(rig: UiRig) -> None:
    """The age of a value changes without an event."""
    shown(rig)
    rig.window.show_step(StepKey.FOCUS)
    page, step = rig.window.focus_page, rig.window.focus_step
    now = rig.proxy.now_ns()
    step.state = "active"
    rig.emit(armed(now, 200, step="focus"), light("on"))

    class Reading:
        value, trend, source, view = 5.0, "better", "board", VIEW

    step.run.values["a"] = fs.Shown(Reading(), now, 5.0)
    rig.window.tick()
    assert page.panels["a"].value.text() != "-"
    step.run.values["a"].reading = type("Next", (Reading,), {"value": 9.0})()
    before = page.panels["a"].value.text()
    rig.window.tick()
    assert page.panels["a"].value.text() != before
    rig.clock.advance(fs.FRESH_NS / S + 1)
    rig.window.tick()
    assert page.panels["a"].value.text() == "-"


def test_each_state_of_the_session_calibration_changes_its_page(rig: UiRig) -> None:
    shown(rig)
    rig.window.show_step(StepKey.SESSION_CALIBRATION)
    page = rig.window.session_page
    rig.emit(armed(rig.proxy.now_ns(), 200), light("on"))
    state, _ = rig.window._arm_page_state()
    start = page.inputs(state)
    assert isinstance(start, ss.SessionInputs)
    values = {**OTHER, "others": "board", "hello": {"protocol": 1}}
    values["status"] = out.CalibrationStatusEvent(1, "cam", True, "s", "ok", text="a text")
    for field in fields(start):
        name = field.name
        page.show_state(start)
        value = values[name] if name in values else other(name, getattr(start, name))
        page.show_state(replace(start, **{name: value}))
        now = look(page, places=False)
        forget(page)
        page.show_state(replace(start, **{name: value}))
        assert now == look(page, places=False), name


def test_a_tee_event_shows_the_tee_settings_only_with_a_change(
    rig: UiRig, monkeypatch: Any
) -> None:
    """The hidden page Settings gets each tee event too."""
    shown(rig)
    box = rig.window.settings_page.tee_box
    rig.emit(tee("moving", t_ns=rig.proxy.now_ns()))
    calls: Counter[str] = Counter()
    spy(monkeypatch, calls, type(box), "show_state")
    rig.emit(tee("still", t_ns=rig.proxy.now_ns()))
    assert not calls
    box.still.setValue(box.still.value() + 0.5)  # the user changes a value
    calls.clear()
    rig.emit(tee("moving", t_ns=rig.proxy.now_ns()))
    assert calls["show_state"] == 1
