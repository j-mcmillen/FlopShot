"""The tee panel of the play screen (design 10.1, issue #588): the drawing of the tee zone, the
words of the tee indicator, and the place of the panel in the window. Qt runs offscreen."""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Iterator
from pathlib import Path
from typing import Any, ClassVar

import pytest
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QWidget
from ui_rig import UiRig, font_boxes, process_events, qapp

from flopshot.core import outputs as out
from flopshot.teewatch.types import BallSpot, TeeStatus, TeeView, TeeWatchConfig, TeeZone
from flopshot.ui import fake, style, tee_panel
from flopshot.ui import tee_status as ts
from flopshot.ui.main_window import MainWindow
from flopshot.ui.tee_panel import (
    EMPTY_COLOUR,
    MOVES_COLOUR,
    STILL_COLOUR,
    VIEW_MAX_AGE_S,
    ZONE_COLOUR,
    TeePanel,
    detail_text,
    sketch,
)

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

S = 1_000_000_000
NOW = 500 * S
ZONES = {"a": TeeZone(640.0, 400.0, 80.0), "b": TeeZone(600.0, 420.0, 70.0)}
R = 24.0  # the ball radius (px): 42.67 mm are 48 px
MM = 42.67 / (2 * R)
ARROW_COLOUR = "#ffffff"


@pytest.fixture(autouse=True)
def app() -> object:
    return qapp()


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


def view(camera: str, state: str, dx: float = 0.0, dy: float = 0.0, t_ns: int = NOW) -> TeeView:
    """A view of the detector: the ball is ``dx``, ``dy`` pixels from the centre of the zone."""
    zone = ZONES[camera]
    ball = None
    if state in ("still", "moving", "outside"):
        ball = BallSpot(zone.cx + dx, zone.cy + dy, R, dx * MM, dy * MM)
    return TeeView(camera, t_ns / S, state, ball, 0.4, True)  # type: ignore[arg-type]


def tee(
    state: str, *views: TeeView, zones: Any = ZONES, t_ns: int = NOW, hint: str = "", **more: Any
) -> out.TeeEvent:
    """A ``TeeEvent`` with the views of the cameras, as the core sends it."""
    config = TeeWatchConfig(zones=dict(zones))
    event = fake.tee_event(state, t_ns=t_ns, config=config, hint=hint, **more)
    by_camera = {v.camera: v for v in views}
    status = TeeStatus(t_ns / S, state, by_camera, None, None, 0.4, hint)  # type: ignore[arg-type]
    return dataclasses.replace(event, status=status)


def shown(event: Any, *, armed: bool = True, now_ns: int = NOW, size: Any = (279, 120)) -> TeePanel:
    panel = TeePanel()
    panel.resize(*size)
    panel.show_tee(event, ts.tee_indicator(event, armed), now_ns)
    return panel


# ---------------------------------------------------------------- what the drawing paints


class Pen(QPainter):
    """A painter that keeps each shape and each text with its colour."""

    drawn: ClassVar[list[tuple[Any, ...]]] = []

    def drawEllipse(self, *args: Any) -> None:  # noqa: N802 (Qt name)
        pen = self.pen()
        dashes = pen.style() == Qt.PenStyle.CustomDashLine
        self.drawn.append(("circle", pen.color().name(), dashes, QPointF(args[0]), args[1]))
        super().drawEllipse(*args)

    def drawLine(self, *args: Any) -> None:  # noqa: N802 (Qt name)
        self.drawn.append(("line", self.pen().color().name(), QPointF(args[0]), QPointF(args[1])))
        super().drawLine(*args)

    def drawPolygon(self, *args: Any) -> None:  # noqa: N802 (Qt name)
        self.drawn.append(("arrow", self.brush().color().name(), QPointF(args[0][0])))
        super().drawPolygon(*args)

    def drawText(self, *args: Any) -> None:  # noqa: N802 (Qt name)
        self.drawn.append(("text", self.pen().color().name(), args[-1]))
        super().drawText(*args)


def paint(monkeypatch: pytest.MonkeyPatch, panel: TeePanel) -> list[tuple[Any, ...]]:
    monkeypatch.setattr(tee_panel, "QPainter", Pen)
    Pen.drawn.clear()
    panel.grab()
    return list(Pen.drawn)


def circles(rows: list[tuple[Any, ...]]) -> list[tuple[str, bool]]:
    return [(r[1], r[2]) for r in rows if r[0] == "circle"]


def texts(rows: list[tuple[Any, ...]]) -> dict[str, str]:
    return {r[2]: r[1] for r in rows if r[0] == "text"}


def test_a_still_ball_is_a_green_circle_with_its_word(monkeypatch: pytest.MonkeyPatch) -> None:
    event = tee("placed", view("a", "still", 20, -8), view("b", "still"), gate="open")
    panel = shown(event)
    rows = paint(monkeypatch, panel)
    assert circles(rows) == [(ZONE_COLOUR, False), (STILL_COLOUR, False)]
    assert texts(rows)["still"] == STILL_COLOUR
    assert " ".join(panel.word_lines) == "TEE READY"
    assert {texts(rows)[line] for line in panel.word_lines} == {"#ffffff"}
    # The cross of the zone, and no arrow: the tee watcher accepts this ball.
    assert len([r for r in rows if r[0] == "line"]) == 2
    assert not [r for r in rows if r[0] == "arrow"]
    # The position and the size are to the scale of the zone.
    zone, ball = [r for r in rows if r[0] == "circle"]
    scale = zone[4] / ZONES["a"].r
    assert ball[3].x() - zone[3].x() == pytest.approx(20 * scale)
    assert ball[3].y() - zone[3].y() == pytest.approx(-8 * scale)
    assert ball[4] == pytest.approx(R * scale)


@pytest.mark.parametrize(
    ("event", "word"),
    [
        (tee("moving", view("a", "moving", 40, -12)), "moves"),
        (tee("outside", view("a", "outside", 95, 40), hint="Move the ball"), "outside"),
    ],
)
def test_a_ball_that_is_not_still_is_yellow_with_an_arrow_to_the_centre(
    monkeypatch: pytest.MonkeyPatch, event: Any, word: str
) -> None:
    rows = paint(monkeypatch, shown(event))
    assert circles(rows) == [(ZONE_COLOUR, False), (MOVES_COLOUR, False)]
    assert texts(rows)[word] == MOVES_COLOUR and "still" not in texts(rows)
    zone, ball = [r for r in rows if r[0] == "circle"]
    (line,) = [r for r in rows if r[0] == "line" and r[1] == ARROW_COLOUR]
    (head,) = [r for r in rows if r[0] == "arrow"]
    assert line[2] == ball[3] and head[1:] == (ARROW_COLOUR, zone[3])


@pytest.mark.parametrize("size", [(148, 72), (279, 120), (395, 194), (700, 90)])
@pytest.mark.parametrize("angle", range(0, 360, 45))
def test_all_of_the_ball_is_in_the_drawing(
    monkeypatch: pytest.MonkeyPatch, angle: int, size: tuple[int, int]
) -> None:
    """The detector finds a ball until its radius limit outside the zone: the scale gets smaller."""
    dx, dy = (140 * f(math.radians(angle)) for f in (math.cos, math.sin))
    panel = shown(tee("outside", view("a", "outside", dx, dy)), size=size)
    box = QRectF(0, 0, panel._sketch_side() + 2 * tee_panel.PAD, panel.height())
    for kind, _, _, centre, radius in [r for r in paint(monkeypatch, panel) if r[0] == "circle"]:
        around = QRectF(centre.x() - radius, centre.y() - radius, 2 * radius, 2 * radius)
        assert box.contains(around), (kind, around, box)


def test_the_arrow_shows_only_while_the_ball_is_not_at_its_place() -> None:
    def arrow(state: str, *views: TeeView) -> bool:
        event = tee(state, *views)
        ball = sketch(event, ts.tee_indicator(event, True), NOW).ball
        assert ball is not None
        return ball.arrow

    near, far = 1.4 / MM, 1.6 / MM  # the limit of the words is 2 mm, after rounding
    assert not arrow("moving", view("a", "moving", near, near))
    assert arrow("moving", view("a", "moving", far, 0)) and arrow(
        "moving", view("a", "moving", 0, -far)
    )
    assert not arrow("placed", view("a", "still", 40, 0))
    # Camera A sees a still ball, but it is outside the zone of camera B: the placement help gives
    # the offset of camera A, and the arrow agrees with it.
    assert not arrow("moving", view("a", "still", 40, 0), view("b", "moving", 9, 9))
    assert arrow("outside", view("a", "still", 40, 0), view("b", "outside", 90, 0))


OLD = NOW - round((VIEW_MAX_AGE_S + 0.1) * S)


@pytest.mark.parametrize(
    ("event", "state", "zone", "words"),
    [
        (None, ts.OFF_TEXT, "dashes", "not watched"),
        (tee("placed", view("a", "still"), enabled=False), ts.OFF_TEXT, "dashes", "not watched"),
        (tee("off", zones={}), ts.NO_ZONE_TEXT, "dashes", "no zone"),
        # The core without a zone: no status, and "not watched" while armed.
        (tee("stale", zones={}, enabled=False), ts.OFF_TEXT, "dashes", "no zone"),
        (tee("stale", zones={}), ts.NO_IMAGE_TEXT, "dashes", "no zone"),
        (fake.tee_event(None, watch=False), ts.NO_IMAGE_TEXT, "dashes", "no image"),
        # "stale": the core keeps the last views. They are not in the drawing.
        (tee("stale", view("a", "still")), ts.NO_IMAGE_TEXT, "dashes", "no image"),
        (tee("stale", view("a", "still"), gate="open"), ts.NO_IMAGE_TEXT, "dashes", "no image"),
        # An open gate without a status is TEE READY, but there is no ball to draw.
        (fake.tee_event(None, gate="open"), ts.GATE_OPEN_TEXT, "dashes", "no result"),
        # The watch frames ended, and the core keeps the status with its state.
        (tee("placed", view("a", "still", t_ns=OLD)), ts.PLACED_TEXT, "dashes", "no new image"),
        (tee("no_ball", view("a", "no_ball")), ts.NO_BALL_TEXT, "solid", "no ball"),
        (tee("several", view("a", "several")), ts.SEVERAL_TEXT, "solid", "more than one ball"),
        (tee("dark", view("a", "dark"), view("b", "still")), ts.DARK_TEXT, "dashes", "too dark"),
        (
            tee("placed", view("a", "still"), flash_ok=False, reason="Watch flash not seen"),
            ts.FLASH_FAULT_TEXT,
            "dashes",
            "no result",
        ),
        (
            tee("moving", view("a", "moving"), flash_ok=False, reason="No watch frames"),
            ts.FRAMES_FAULT_TEXT,
            "dashes",
            "no result",
        ),
    ],
)
def test_no_ball_is_drawn_without_a_present_result(
    monkeypatch: pytest.MonkeyPatch, event: Any, state: str, zone: str, words: str
) -> None:
    panel = shown(event)
    assert panel.state_text == state
    rows = paint(monkeypatch, panel)
    (circle,) = [r for r in rows if r[0] == "circle"]  # the zone only
    dashes = zone == "dashes"
    assert (circle[1], circle[2]) == (EMPTY_COLOUR if dashes else ZONE_COLOUR, dashes)
    assert not [r for r in rows if r[0] in ("line", "arrow")]
    found = " ".join(t for t, colour in texts(rows).items() if colour == EMPTY_COLOUR)
    assert found == words
    assert not {"still", "moves", "outside"} & set(texts(rows))


def test_a_ball_goes_away_when_its_view_gets_old_without_an_event(rig: UiRig) -> None:
    rig.start()
    now = rig.clock.value
    rig.emit(tee("placed", view("a", "still", t_ns=now), t_ns=now, watch=False))
    panel = rig.window.tee_panel
    assert panel.sketch.ball is not None and panel.state_text == ts.PLACED_TEXT
    rig.clock.value = now + 3 * S
    rig.window.tick()
    assert panel.sketch.ball is None and panel.sketch.words == "no new image"


def test_the_drawing_is_for_the_first_camera_that_sees_a_ball() -> None:
    def of(event: Any) -> Any:
        return sketch(event, ts.tee_indicator(event, True), NOW)

    both = of(tee("placed", view("a", "still", 8, 0), view("b", "still", -8, 0)))
    assert both.camera == "a" and both.ball.x == pytest.approx(0.1) and not both.other
    only_b = of(tee("no_ball", view("a", "no_ball"), view("b", "moving", -7, 0)))
    assert only_b.camera == "b" and only_b.ball.x == pytest.approx(-0.1)
    assert only_b.other == "Camera A: no ball."
    # The state comes from camera B: the small line tells it.
    event = tee("moving", view("a", "still"), view("b", "moving"))
    assert of(event).camera == "a" and of(event).other == "Camera B: ball moves."
    assert shown(event).small_text.startswith("Camera B: ball moves.")
    # A ball without a zone of its camera cannot be drawn.
    zones = {"b": ZONES["b"]}
    assert of(tee("placed", view("a", "still"), view("b", "still"), zones=zones)).camera == "b"
    assert of(tee("placed", view("a", "still"), zones={})).ball is None


# ---------------------------------------------------------------- the words

EVENTS = [
    None,
    fake.tee_event(enabled=False, reason="The controller firmware is older than 0.5.0"),
    fake.tee_event("off"),
    fake.tee_event("stale", hint="No frames from camera A"),
    fake.tee_event("stale", gate="open"),
    fake.tee_event("no_ball", hint="Put a ball on the tee"),
    fake.tee_event("outside", hint="Move the ball 112 mm right and 104 mm down"),
    fake.tee_event("several", hint="More than one ball in the zone"),
    fake.tee_event("moving", hint="Take your hand away from the ball"),
    fake.tee_event("dark", hint="No light in the tee zone"),
    fake.tee_event("placed"),
    fake.tee_event("placed", gate="open"),
    fake.tee_event("dark", flash_ok=False, reason="Watch flash not seen. Push R to arm again."),
    fake.tee_event(None, flash_ok=False, reason="No watch frames. Push R to arm again."),
]


@pytest.mark.parametrize("event", EVENTS)
@pytest.mark.parametrize("armed", [False, True])
def test_the_words_are_the_words_of_the_tee_indicator(
    monkeypatch: pytest.MonkeyPatch, event: Any, armed: bool
) -> None:
    indicator = ts.tee_indicator(event, armed)
    minimum = TeePanel().minimumSizeHint().toTuple()
    for size in (minimum, (204, 111), (279, 120), (395, 194)):
        panel = shown(event, armed=armed, size=size)
        assert panel.minimumSizeHint().toTuple() == minimum  # never from the state
        assert (panel.state_text, panel.hint_text) == (indicator.text, indicator.hint)
        assert " ".join(panel.word_lines) == indicator.text  # never cut
        assert all(line in panel.toolTip() for line in indicator.detail.split("\n"))
        rows = paint(monkeypatch, panel)
        assert set(panel.word_lines) <= set(texts(rows))
        assert set(panel.hint_lines) <= set(texts(rows))
        words = " ".join(texts(rows)).lower().replace(".", " ").replace(",", " ").split()
        assert "safe" not in words and "off" not in words
        if size == (395, 194) or (size == (279, 120) and not font_boxes()[0]):
            assert " ".join(panel.hint_lines) == indicator.hint
            assert " ".join(panel.small_lines) == panel.small_text or font_boxes()[0]


def test_the_small_line_tells_the_important_details_first() -> None:
    def small(event: Any, armed: bool = True) -> str:
        return detail_text(ts.tee_indicator(event, armed))

    flashes = "The watch frames have watch flashes."
    assert small(fake.tee_event("placed", gate="open")) == flashes
    assert small(fake.tee_event("placed", gate="open", lit=False)) == ts.WATCH_DARK_DETAIL
    assert small(fake.tee_event("placed", gate="open"), False) == ""
    stale = small(fake.tee_event("stale", gate="open"))
    assert stale == f"The ball gate is open: a trigger starts a shot. {flashes}"
    off = small(fake.tee_event(enabled=False, reason="A set was refused", watch=False))
    assert off == "A set was refused. Set the tee zones in the setup preview."
    zone = "No tee zone: set a zone in the setup preview."
    assert small(fake.tee_event(enabled=False, reason=zone, watch=False)) == zone
    fault = small(fake.tee_event("dark", flash_ok=False, reason="Watch flash not seen"))
    assert fault.startswith("The app sent stop. Look at the arm state.")


# ---------------------------------------------------------------- the panel in the window


def test_the_panel_is_beside_the_capture_checks_below_the_images(rig: UiRig) -> None:
    w = rig.window
    for size in ((1920, 1080), (1366, 768), (1366, 698)):
        w.resize(*size)
        process_events()

        def box(widget: QWidget, w: MainWindow = w) -> Any:
            return widget.rect().translated(widget.mapTo(w, QPoint(0, 0)))

        panel, checks = box(w.tee_panel), box(w.capture_checks)
        assert panel.right() < checks.left() and panel.top() == checks.top()
        assert box(w.image_pair).bottom() < panel.top()
        assert panel.bottom() < box(w.radar_plot).top()
    # The top bar has no second place for the state.
    assert not hasattr(w.top_bar, "tee_label")


@pytest.mark.parametrize(("size", "pixels"), [((1920, 1080), 30), ((1366, 768), 22)])
def test_the_size_of_the_word(rig: UiRig, size: tuple[int, int], pixels: int) -> None:
    rig.start()
    rig.window.resize(*size)
    process_events()
    now = rig.clock.value
    rig.emit(out.ArmState(now, True, "armed", "armed", arm_end_ns=now + 200 * S, can_arm=True))
    for event in (e for e in EVENTS if e is not None):
        rig.emit(event)
        panel = rig.window.tee_panel
        if font_boxes()[0]:
            assert panel.word_px >= 12
        elif panel.state_text in (ts.FLASH_FAULT_TEXT, ts.SEVERAL_TEXT, ts.FRAMES_FAULT_TEXT):
            assert panel.word_px >= 0.8 * pixels  # the longest words, or a long hint
        else:
            assert panel.word_px >= pixels - 1, panel.state_text


def test_the_panel_takes_no_focus_and_sends_nothing(rig: UiRig) -> None:
    app = rig.start()
    w = rig.window
    w.centralWidget().setFocus()
    now = rig.clock.value
    rig.emit(tee("outside", view("a", "outside", 90, 0, now), t_ns=now))
    rig.clear_sent()
    assert w.tee_panel.focusPolicy() is Qt.FocusPolicy.NoFocus
    assert not w.tee_panel.findChildren(QAbstractButton)
    QTest.mouseClick(w.tee_panel, Qt.MouseButton.LeftButton)
    QTest.mouseDClick(w.tee_panel, Qt.MouseButton.LeftButton)
    for key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
        QTest.keyClick(w.centralWidget(), key)
    assert app.command_names() == [] and QApplication.focusWidget() is w.centralWidget()
    QTest.keyClick(w.centralWidget(), Qt.Key.Key_Escape)
    assert app.command_names() == ["Stop"]


def test_the_colours_are_the_colours_of_the_indicator() -> None:
    assert shown(fake.tee_event("placed", gate="open")).indicator.colour == style.PASS
    colours = {shown(e).indicator.colour for e in EVENTS}
    assert colours == {style.PASS, style.FAIL, style.WARNING, style.NEUTRAL}
