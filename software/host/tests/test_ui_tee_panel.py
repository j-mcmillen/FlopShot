"""The tee panel of the play screen (design 10.1, issue #588): the drawing of the tee zone, the
words of the tee indicator, and the place of the panel in the window. Qt runs offscreen."""

from __future__ import annotations

import ast
import dataclasses
import math
import re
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
from flopshot.core import tee as core_tee
from flopshot.core import tee_fw
from flopshot.teewatch.types import BallSpot, TeeStatus, TeeView, TeeWatchConfig, TeeZone
from flopshot.ui import fake, style, tee_panel
from flopshot.ui import tee_status as ts
from flopshot.ui.main_window import MainWindow
from flopshot.ui.page_names import page_names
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
def test_a_ball_that_is_not_still_is_yellow_and_only_a_ball_outside_has_an_arrow(
    monkeypatch: pytest.MonkeyPatch, event: Any, word: str
) -> None:
    rows = paint(monkeypatch, shown(event))
    assert circles(rows) == [(ZONE_COLOUR, False), (MOVES_COLOUR, False)]
    assert texts(rows)[word] == MOVES_COLOUR and "still" not in texts(rows)
    zone, ball = [r for r in rows if r[0] == "circle"]
    if word == "moves":  # KEEP STILL: an arrow would tell the user to move the ball
        assert not [r for r in rows if r[0] == "arrow" or r[1] == ARROW_COLOUR]
        return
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


def test_the_arrow_shows_only_when_the_user_must_move_the_ball() -> None:
    def arrow(state: str, *views: TeeView) -> bool:
        event = tee(state, *views)
        ball = sketch(event, ts.tee_indicator(event, True), NOW).ball
        assert ball is not None
        return ball.arrow

    near, far = 1.4 / MM, 1.6 / MM  # the limit of the words is 2 mm, after rounding
    assert not arrow("outside", view("a", "outside", near, near))
    assert arrow("outside", view("a", "outside", far, 0))
    assert arrow("outside", view("a", "outside", 0, -far))
    # The placement help of a ball that moves in the zone gives no direction.
    assert not arrow("moving", view("a", "moving", 40, 0))
    assert not arrow("moving", view("a", "still", 40, 0), view("b", "moving", 40, 0))
    assert not arrow("placed", view("a", "still", 40, 0))
    # Camera A sees a still ball, but it is outside the zone of camera B: the placement help gives
    # the offset of camera A, and the arrow agrees with it.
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


HELD_LINE = "Ball seen when the gate opened."


def test_an_open_gate_keeps_the_ball_of_its_opening_in_its_own_style(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    views = view("a", "still", 20, -8, OLD), view("b", "still", t_ns=OLD)
    panel = shown(tee("placed", *views, gate="open", watch=False))
    assert panel.state_text == ts.GATE_OPEN_TEXT and panel.sketch.camera == "a"
    rows = paint(monkeypatch, panel)
    # Only lines of dashes, and no green: nothing that looks as a present ball.
    (zone, zone_dashes), (ball, ball_dashes) = circles(rows)
    assert zone == ZONE_COLOUR and zone_dashes and ball_dashes
    assert ball not in (STILL_COLOUR, MOVES_COLOUR, ZONE_COLOUR)
    colours = {r[1] for r in rows if r[0] != "text"} | {r[1] for r in rows if r[0] == "text"}
    assert STILL_COLOUR not in colours
    assert not [r for r in rows if r[0] == "arrow"]
    assert not {"still", "moves", "outside"} & set(texts(rows))
    assert " ".join(panel.small_lines).startswith(HELD_LINE) and HELD_LINE in panel.toolTip()
    circle_zone, circle_ball = [r for r in rows if r[0] == "circle"]
    scale = circle_zone[4] / ZONES["a"].r
    assert circle_ball[3].x() - circle_zone[3].x() == pytest.approx(20 * scale)
    # A view that is not old shows as a present ball, without the words.
    now = shown(tee("placed", view("a", "still"), gate="open"))
    assert circles(paint(monkeypatch, now)) == [(ZONE_COLOUR, False), (STILL_COLOUR, False)]
    assert HELD_LINE not in now.small_text


OLD_BALL = view("a", "still", t_ns=OLD)


@pytest.mark.parametrize(
    ("event", "armed"),
    [
        (tee("placed", OLD_BALL, gate="closed"), True),
        (tee("placed", OLD_BALL, gate=None), True),
        (tee("placed", OLD_BALL, gate="open"), False),  # after Stop: an old gate value
        # The core does not know the gate.
        (dataclasses.replace(tee("placed", OLD_BALL, gate="open"), gate_known=False), True),
        (tee("stale", OLD_BALL, gate="open"), True),
        (tee("moving", OLD_BALL, gate="open"), True),  # not the status of an opening
        (tee("placed", OLD_BALL, gate="open", enabled=False), True),
        (tee("placed", OLD_BALL, gate="open", flash_ok=False, reason="No watch frames"), True),
        (tee("placed", OLD_BALL, gate="open", zones={}), True),
    ],
)
def test_no_other_state_shows_an_old_ball(event: Any, armed: bool) -> None:
    panel = shown(event, armed=armed)
    assert panel.sketch.ball is None and panel.sketch.zone == "dashes"
    assert HELD_LINE not in panel.small_text and HELD_LINE not in panel.toolTip()


def test_the_check_of_a_stale_status_does_not_need_the_words() -> None:
    """Without the words of the indicator too, a "stale" status has no ball in the drawing."""
    ready = ts.tee_indicator(fake.tee_event("placed", gate="open"), True)
    for t_ns in (NOW, OLD):
        event = tee("stale", view("a", "still", t_ns=t_ns), gate="open")
        drawing = sketch(event, ready, NOW)
        assert drawing.ball is None and drawing.words == "no result"


@pytest.mark.parametrize("end", ["closed", "shot", "stop", "session"])
def test_the_ball_of_the_opening_goes_away_when_the_gate_closes(rig: UiRig, end: str) -> None:
    rig.start()
    now = rig.clock.value
    arm = out.ArmState(now, True, "armed", "armed", arm_end_ns=now + 200 * S, can_arm=True)
    ball = view("a", "still", t_ns=now)
    rig.emit(arm, tee("placed", ball, t_ns=now, gate="open", watch=False))
    panel = rig.window.tee_panel
    assert panel.sketch.ball is not None and not panel.held
    now = rig.clock.advance(3)
    rig.window.tick()
    assert panel.state_text == ts.GATE_OPEN_TEXT and panel.sketch.ball is not None and panel.held
    closed = tee("placed", ball, t_ns=now, gate="closed", watch=False)
    if end == "closed":  # the end of the hold time
        rig.emit(closed)
    elif end == "shot":
        rig.emit(out.ShotStarted(now, 1, 1), closed)
    elif end == "stop":  # before a new TeeEvent
        rig.emit(out.ArmState(now, False, "idle", "idle", can_arm=True))
    else:
        rig.proxy.end_session()
        assert rig.proxy.wait_worker(5)
        rig.drain()
    assert panel.sketch.ball is None and not panel.held and HELD_LINE not in panel.small_text


@pytest.mark.parametrize("size", [(1920, 1080), (1366, 768), (1366, 698)])
def test_the_words_of_an_old_ball_are_readable(rig: UiRig, size: tuple[int, int]) -> None:
    rig.start()
    rig.window.resize(*size)
    process_events()
    now = rig.clock.value
    arm = out.ArmState(now, True, "armed", "armed", arm_end_ns=now + 200 * S, can_arm=True)
    old = now - 3 * S
    rig.emit(arm, tee("placed", view("a", "still", t_ns=old), t_ns=old, gate="open", watch=False))
    panel = rig.window.tee_panel
    assert " ".join(panel.small_lines) == HELD_LINE and panel.small_px >= 10


@pytest.mark.parametrize("state", ["still", "moving", "outside"])
def test_a_ball_or_a_zone_without_a_size_gives_no_error(
    monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    def without_size(dx: float) -> Any:
        seen = view("a", state, dx, 0)
        assert seen.ball is not None
        return dataclasses.replace(seen, ball=dataclasses.replace(seen.ball, r=0.0))

    status = "placed" if state == "still" else state
    for dx in (0.0, 30.0):
        rows = paint(monkeypatch, shown(tee(status, without_size(dx))))
        assert len(circles(rows)) == 1  # the zone only
    no_zone = {"a": TeeZone(640.0, 400.0, 0.0)}
    rows = paint(monkeypatch, shown(tee(status, view("a", state), zones=no_zone)))
    assert len(circles(rows)) == 1
    # The scale of the drawing has its own guard.
    panel = shown(None)
    panel.sketch = tee_panel.Sketch("a", "solid", tee_panel.DrawnBall(0.0, 0.0, 0.0, state, True))
    assert len(circles(paint(monkeypatch, panel))) == 2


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
    fake.tee_event(enabled=False, reason="The tee watcher is off."),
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
    assert off == "A set was refused. Set the tee zones on the page Tee zones."
    zone = "No tee zone: set a zone on the page Tee zones."
    assert small(fake.tee_event(enabled=False, reason=zone, watch=False)) == page_names(zone)
    fault = small(fake.tee_event("dark", flash_ok=False, reason="Watch flash not seen"))
    assert fault.startswith("The app sent stop. Look at the arm state.")
    off = small(fake.tee_event(enabled=False, reason="The tee watcher is off.", watch=False))
    assert off == "The app does not watch the tee. Set the tee zones on the page Tee zones."


def core_texts() -> list[str]:
    """Each text of core/tee.py and core/tee_fw.py that can be a reason, and the reasons that the
    core makes from them. (The parts of an f-string count too.)"""
    found: set[str] = set()
    for module in (core_tee, tee_fw):
        assert module.__file__ is not None
        for node in ast.walk(ast.parse(Path(module.__file__).read_text(encoding="utf-8"))):
            text = node.value if isinstance(node, ast.Constant) else None
            if isinstance(text, str) and " " in text.strip() and "\n" not in text:
                found.add(text.strip())
    return sorted(found)


def test_no_reason_of_the_core_gives_the_words_off_or_safe() -> None:
    reasons = core_texts()
    assert "The tee watcher is off." in reasons and tee_fw.OLD_FIRMWARE in reasons
    refused = "The controller refused 'set watch_hz 19': the strobe is OFF. Try again."
    reasons += [refused, "It is safe", f"{tee_fw.OLD_FIRMWARE}. The tee watcher is off."]
    word = re.compile(r"\b(off|safe)\b", re.IGNORECASE)
    for reason in reasons:
        shown = page_names(reason)  # the name of the page, not of the old window
        for more in ({"enabled": False}, {}, {"flash_ok": False}, {"gate": "open"}):
            event = fake.tee_event("no_ball", reason=reason, **more)  # type: ignore[arg-type]
            for armed in (False, True):
                indicator = ts.tee_indicator(event, armed)
                text = detail_text(indicator)
                assert not word.search(text), (reason, text)
                assert shown in indicator.detail  # the tooltip has all of it
                whole = " ".join(shown.lower().split())
                if not word.search(reason) and reason[-1] == "." and whole not in text.lower():
                    # The line can put "The app did not arm." first, and nothing goes away.
                    assert "The app did not arm." in reason, (reason, text)
    event = fake.tee_event(enabled=False, reason=refused, watch=False)
    assert detail_text(ts.tee_indicator(event)).startswith("Try again.")


#: The events with a line about the strobe, and that line.
UNKNOWN = (
    "The controller refused 'set ball_gate 1': busy. The watch and gate settings of the "
    "controller are not known. The app did not arm. Push R to arm again."
)
STOP_LINE = "The app sent stop. Look at the arm state."
STROBE_EVENTS = [
    (fake.tee_event("dark", flash_ok=False, reason=EVENTS[-3].reason), STOP_LINE),
    (fake.tee_event(None, flash_ok=False, reason=EVENTS[-2].reason), STOP_LINE),
    (
        fake.tee_event("stale", gate="open", hint="Camera A did not see the last watch flashes"),
        "The ball gate is open: a trigger starts a shot.",
    ),
    (fake.tee_event("stale", gate=None, reason=UNKNOWN), "The app did not arm."),
]


@pytest.mark.parametrize("size", [(1920, 1080), (1366, 768), (1366, 698), None])
def test_the_line_about_the_strobe_shows_at_each_size(
    rig: UiRig, size: tuple[int, int] | None
) -> None:
    rig.start()
    w = rig.window
    w.resize(*(size or w.minimumSizeHint().toTuple()))
    process_events()
    now = rig.clock.value
    rig.emit(out.ArmState(now, True, "armed", "armed", arm_end_ns=now + 200 * S, can_arm=True))
    panel = w.tee_panel
    for event, line in STROBE_EVENTS:
        rig.emit(event)
        assert " ".join(panel.small_lines).startswith(line), (panel.size(), panel.small_lines)
        assert " ".join(panel.word_lines) == panel.state_text
        used = panel._word_box(panel.word_px, len(panel.word_lines))
        for pixels, bold, lines in (
            (panel.small_px, True, int(panel.has_title)),
            (panel.hint_px, True, len(panel.hint_lines)),
            (panel.small_px, False, len(panel.small_lines)),
        ):
            used += lines * panel._metrics(pixels, bold).height()
        assert used <= panel.height() - tee_panel.PAD


def test_the_space_of_the_line_about_the_strobe_does_not_depend_on_the_splitter() -> None:
    """At the minimum size of the panel itself."""
    for event, line in STROBE_EVENTS:
        panel = shown(event, size=TeePanel().minimumSizeHint().toTuple())
        assert " ".join(panel.small_lines).startswith(line), panel.small_lines


def test_an_ellipsis_is_only_at_the_end_of_a_text() -> None:
    least = TeePanel().minimumSizeHint().toTuple()
    events = [e for e in EVENTS if e is not None] + [e for e, _ in STROBE_EVENTS]
    sizes = [least, (194, 84), *((width, 107) for width in range(204, 300, 5)), (279, 120)]
    for event in events:
        for size in sizes:
            panel = shown(event, size=size)
            for lines, full in (
                (panel.word_lines, panel.state_text),
                (panel.hint_lines, panel.hint_text),
                (panel.small_lines, panel.small_text),
            ):
                assert not any("…" in line for line in lines[:-1]), (size, lines)
                if lines and "…" not in lines[-1] and " ".join(lines) != full:
                    # The line about the strobe has all its words, and no space is left.
                    must = tee_panel.must_text(panel.indicator, panel.held)
                    assert lines is panel.small_lines and " ".join(lines) == must, (size, lines)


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
