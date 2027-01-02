"""The club panel of the play screen (design 10.1, issue #689): the contact class, the attack angle
with its mark, the side view, the states without values and the place in the window. Offscreen Qt
(ui_rig)."""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget
from test_ui_shot_panel import shot, shot_record, start_live, value, written
from ui_rig import UiRig, process_events, qapp

from flopshot.core import outputs as out
from flopshot.core.analysis import summary_of
from flopshot.ui.club_panel import (
    NO_CONTACT_TEXT,
    NO_TRACK_TEXT,
    ClubContent,
    ClubPanel,
    club_content,
)
from flopshot.ui.shot_entry import PENDING, ShotDataEntry, entry_of_event, no_data_entry
from flopshot.ui.shot_panel import ANALYSIS_TEXT, NO_SHOT_TEXT, NOT_AVAILABLE

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    r = UiRig(tmp_path)
    yield r
    r.close()


def club(
    attack: float | None = -3.9,
    height: float | None = 8.8,
    contact: str | None = "solid",
    *,
    points: int = 3,
    confidence: float = 0.9,
    method: str = "curve",
) -> dict[str, Any]:
    def obj(number: float | None, sigma: float) -> dict[str, Any]:
        status = "none" if number is None else "estimated"
        return value(number, status, confidence, method, sigma)

    return {
        "attack_angle_deg": obj(attack, 3.4),
        "height_at_impact_mm": obj(height, 4.0),
        "contact": contact,
        "points": points,
        "reason": None if contact else "no_impact_time",
    }


def event(
    obj: dict[str, Any] | None, number: int = 1, shot_obj: dict[str, Any] | None = None
) -> out.AnalysisWritten:
    return replace(written(number, shot_obj), club=obj)


def entry(obj: dict[str, Any] | None, shot_obj: dict[str, Any] | None = None) -> ShotDataEntry:
    return entry_of_event(event(obj, 1, shot_obj))


def panel(
    content: ShotDataEntry | None, width: int = 260, height: int = 180
) -> tuple[ClubPanel, QWidget]:
    """The panel in a window of 1366 px: the sizes of the letters come from the window."""
    qapp()
    window = QWidget()
    window.resize(1366, 768)
    p = ClubPanel(window)
    p.resize(width, height)
    p.show_entry(content)
    return p, window


def test_the_contact_and_the_attack_angle_with_their_marks() -> None:
    c = club_content(entry(club()))
    assert (c.contact_word, c.contact_status) == ("Solid", "estimated")
    assert (c.attack_text, c.attack_sigma) == ("3.9° down", "± 3.4")
    assert (c.attack_mark, c.attack_status) == ("estimated", "estimated")
    assert (c.attack, c.launch) == (-3.9, 17.8)
    assert "9 mm above the centre of the ball" in c.tip and "one 6 iron" in c.tip
    assert "not the centre of the face" in c.tip and "method: curve" in c.tip
    c = club_content(entry(club(1.24, 34.0, "topped", confidence=0.6)))
    assert (c.contact_word, c.attack_text) == ("Topped", "1.2° up")
    assert c.attack_mark == "estimated, low confidence"
    assert club_content(entry(club(-0.04))).attack_text == "0.0°"


def test_an_angle_of_the_last_interval_tells_that_it_is_before_the_impact() -> None:
    c = club_content(entry(club(-7.7, method="last_interval")))
    assert (c.attack_text, c.attack_note, c.attack) == ("7.7° down", "before impact", -7.7)
    assert "measured before the impact" in c.tip and "usually too much down" in c.tip
    assert "method: last_interval" in c.tip
    assert club_content(entry(club())).attack_note == ""
    assert "before the impact" not in club_content(entry(club())).tip


@pytest.mark.parametrize("size", [(1366, 698), (1920, 1040)])
def test_the_window_shows_the_line_before_impact(rig: UiRig, size: tuple[int, int]) -> None:
    start_live(rig)
    shot_record(rig, 1)
    rig.emit(event(club(-7.7, method="last_interval")))
    rig.window.resize(*size)
    process_events()
    panel = rig.window.club_panel
    texts = panel.texts()
    assert texts[3].startswith("7.7° down") and len(texts) == 6
    # Without the fonts of a computer, each letter is a wide box: the small window then cuts it.
    assert texts[4] == "before impact" or (size[0] == 1366 and texts[4].startswith("before"))
    assert sum(line.height for line in panel.lines()) <= panel._text_area().height()
    assert "7.7° down, before impact" in panel.accessibleName()


def test_an_angle_without_a_contact() -> None:
    c = club_content(entry(club(height=None, contact=None)))
    assert (c.contact_word, c.contact_status) == (NO_CONTACT_TEXT, "none")
    assert c.attack_text == "3.9° down"


@pytest.mark.parametrize(
    ("content", "text", "launch"),
    [
        (None, NO_SHOT_TEXT, None),
        (PENDING, ANALYSIS_TEXT, None),
        (no_data_entry("the live analysis is off"), NOT_AVAILABLE, None),
        ("no club", NOT_AVAILABLE, 17.8),
        ("no track", NO_TRACK_TEXT, 17.8),
        ("not certain", NOT_AVAILABLE, 17.8),
        ("damaged", NO_TRACK_TEXT, 17.8),
    ],
)
def test_without_values_the_text_is_neutral(content: Any, text: str, launch: float | None) -> None:
    objects: dict[str, Any] = {
        "no club": None,
        "no track": club(None, None, None, points=0),
        "not certain": club(None, None, None, points=2),
        "damaged": {"contact": 5, "attack_angle_deg": "x"},
    }
    if isinstance(content, str):
        content = entry(objects[content])
    assert club_content(content) == ClubContent(text, launch=launch, tip=f"Club: {text}")
    p, _window = panel(content)
    assert len(p.texts()) == 2
    assert not p.grab().isNull()


def slope(line: tuple[Any, Any]) -> float:
    """The angle of a line of the side view (degrees, positive up)."""
    start, end = line
    return math.degrees(math.atan2(start.y() - end.y(), end.x() - start.x()))


@pytest.mark.parametrize("attack", [-26.0, -3.9, 0.0, 5.0])
def test_the_side_view_has_the_angles_of_the_values(attack: float) -> None:
    for launch in (-12.0, 17.8, 60.0):
        p, _window = panel(entry(club(attack), shot(vla_deg=value(launch))))
        area, centre, radius, lines = p.view_lines()
        assert slope(lines["club"]) == pytest.approx(attack, abs=0.01)
        assert slope(lines["ball"]) == pytest.approx(launch, abs=0.01)
        # The club comes from the left to the ball, the ball goes to the right.
        assert lines["club"][0].x() < lines["club"][1].x() < centre.x() < lines["ball"][1].x()
        roomy = area.adjusted(-1, -1, 1, 1)
        assert all(roomy.contains(point) for line in lines.values() for point in line)
        assert area.top() < centre.y() - radius and centre.y() + radius < area.bottom()
        assert area.left() >= p._text_area().right()  # the view does not cover the texts


def test_a_line_without_a_value_is_not_there() -> None:
    p, _window = panel(entry(club(), shot(vla_deg=value(None, "none"))))
    assert set(p.view_lines()[3]) == {"club"}
    p.show_entry(entry(None))
    assert set(p.view_lines()[3]) == {"ball"}
    p.show_entry(None)
    assert not p.view_lines()[3]


def test_the_panel_paints_its_texts(monkeypatch: pytest.MonkeyPatch) -> None:
    drawn: list[str] = []
    real = QPainter.drawText

    def draw(self: QPainter, *args: Any) -> Any:
        drawn.append(args[-1])
        return real(self, *args)

    monkeypatch.setattr(QPainter, "drawText", draw)
    p, _window = panel(entry(club()), 420, 220)
    p.grab()
    assert drawn == p.texts() and drawn[:3] == ["CLUB", "Solid", "estimated"]
    assert drawn[3].startswith("3.9° down")


def test_the_window_shows_the_club_of_the_shown_record(rig: UiRig) -> None:
    start_live(rig)
    w = rig.window
    assert w.club_panel.content.contact_word == NO_SHOT_TEXT
    shot_record(rig, 1)
    assert w.club_panel.content.contact_word == ANALYSIS_TEXT
    rig.emit(event(club()))
    assert w.club_panel.content.contact_word == "Solid"
    shot_record(rig, 2)
    rig.emit(event(club(contact="topped", height=34.0), 2))
    assert w.club_panel.content.contact_word == "Topped"
    w.show_record(1)
    assert w.club_panel.content.contact_word == "Solid"
    w.clear_records()
    assert w.club_panel.content.contact_word == NO_SHOT_TEXT


@pytest.mark.parametrize("size", [(1366, 698), (1920, 1040)])
def test_the_panel_is_small_and_moves_no_value(rig: UiRig, size: tuple[int, int]) -> None:
    start_live(rig)
    shot_record(rig, 1)
    rig.emit(event(club()))
    w = rig.window
    w.resize(*size)
    process_events()

    def places() -> list[Any]:
        tiles = [*w.shot_panel.tiles.values(), *w.shot_panel.small.values()]
        parts = (w.shot_column, w.shot_header, w.history, w.image_pair, w.tee_row)
        return [part.geometry() for part in (*tiles, *parts)]

    before = places()
    box = w.club_panel
    assert box.isVisible() and box.height() == w.radar_plot.height() >= 92
    assert box.width() * box.height() < 0.06 * w.width() * w.height()
    assert box.width() < w.radar_plot.width()
    box.hide()
    process_events()
    assert places() == before


def test_the_summary_of_a_result_has_the_club() -> None:
    obj = {"result": "ok", "shot": shot(), "times": {}, "club": club()}
    assert summary_of(obj).club == club()
    assert summary_of({**obj, "club": None}).club is None
    del obj["club"]
    assert summary_of(obj).club is None
