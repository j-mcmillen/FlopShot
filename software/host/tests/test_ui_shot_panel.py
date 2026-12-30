"""The shot data panel of the play screen (issues #91 and #576; design 10.1): the values of the live
analysis with their marks and their uncertainty, the smash factor, the carry, the states without
values, a shot in work, an older record, the session end, the size of the window, and a played
synthetic session through the real path. Offscreen Qt (ui_rig)."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, ClassVar

import pytest
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtGui import QFontMetrics, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from test_core_safety import is_arm_command
from test_ui_main_window import SCREEN_HEIGHT, SCREEN_WIDTH, assert_fits_the_screen
from ui_rig import UiRig, font_boxes, process_events, qapp

from flopshot.core import outputs as out
from flopshot.core.analysis import LiveSummary
from flopshot.core.app import SessionParams
from flopshot.dataset.shotdata import (
    MPS_PER_MPH,
    no_shot_data,
    shot_data_from_result,
    shot_data_from_shot,
)
from flopshot.output.sendstate import RecordSend, RecordSendState
from flopshot.storage.model import Labels
from flopshot.storage.reader import read_session
from flopshot.synth.cli import main as synth_main
from flopshot.ui import app as ui_app
from flopshot.ui import fake, shot_panel, style
from flopshot.ui.bridge import AppProxy
from flopshot.ui.fit import ELLIPSIS
from flopshot.ui.history import HISTORY_LENGTH
from flopshot.ui.main_window import MainWindow
from flopshot.ui.play_screen import ANALYSIS_RUNS_TEXT, NO_RECORD_TEXT
from flopshot.ui.preferences import Preferences
from flopshot.ui.shot_entry import (
    LIVE_OFF_TEXT,
    MISSED_TEXT,
    NO_MARKS_TEXT,
    NO_SESSION_CALIBRATION_TEXT,
    NOT_WRITTEN_TEXT,
    PENDING,
    SESSION_ENDED_TEXT,
    ShotDataEntry,
    calibration_reasons,
    entry_of_event,
    event_reason,
    no_data_entry,
)
from flopshot.ui.shot_panel import (
    ANALYSIS_TEXT,
    CARRY,
    ESTIMATED_COLOUR,
    MAIN_TILES,
    NAME_PX,
    NO_SHOT_TEXT,
    NUMBER_PX,
    SMASH,
    SMASH_MARK,
    SMASH_REASON,
    ShotPanel,
    ShotTile,
)
from flopshot.ui.top_bar import scaled

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

KEYS = tuple(key for row in MAIN_TILES for key, _ in row)


def value(
    number: float | None,
    status: str = "measured",
    confidence: float | None = 1.0,
    method: str | None = "stereo",
    uncertainty: float | None = 0.2,
) -> dict[str, Any]:
    if status == "none":
        return {
            "value": None,
            "uncertainty": None,
            "status": "none",
            "confidence": None,
            "method": None,
        }
    return {
        "value": number,
        "uncertainty": uncertainty,
        "status": status,
        "confidence": confidence,
        "method": method,
    }


def shot(**changes: dict[str, Any]) -> dict[str, Any]:
    """A ``shot`` object: two measured speeds, a measured VLA, an estimated HLA, an estimated
    spin rate with a low confidence, and no spin axis."""
    obj = {
        "ball_speed_mps": value(56.0),
        "vla_deg": value(17.8, confidence=0.9),
        "hla_deg": value(-1.6, "estimated", 0.87),
        "club_speed_mps": value(38.1),
        "spin_rate_rpm": value(7100, "estimated", 0.72, "model"),
        "spin_axis_deg": value(None, "none"),
    }
    obj.update(changes)
    return obj


def written(
    number: int,
    shot_obj: dict[str, Any] | None = None,
    result: str = "ok",
    *,
    cameras: tuple[str, ...] | None = ("a", "b"),
    calibration: str | None = None,
    text: str | None = None,
) -> out.AnalysisWritten:
    """The event of a result that is on the disk, as ``Core._on_analysis_written`` makes it."""
    obj = shot() if shot_obj is None else shot_obj
    line = text or f"record {number} analysis (analysis.json): {result}: values"
    return out.AnalysisWritten(
        0, number, True, result, "analysis.json", obj, calibration, 61, line, cameras
    )


def not_written(number: int, reason: str) -> out.AnalysisWritten:
    """The event of a record without a result, as ``Core._live_not_written`` makes it."""
    text = f"record {number}: {reason}"
    return out.AnalysisWritten(0, number, False, None, None, {}, None, None, text)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


def start_live(rig: UiRig, name: str = "test") -> None:
    """Start a session whose app tells that the live analysis is on."""
    rig.start(name)
    rig.fake_app.live_analysis = True  # type: ignore[attr-defined]


def shot_record(rig: UiRig, number: int, **kw: Any) -> None:
    rig.emit(fake.completed(fake.make_shot_record(number, **kw)))


def data_entry(obj: dict[str, Any], result: str = "ok") -> ShotDataEntry:
    return ShotDataEntry(shot_data_from_shot(obj, result))


def shown_panel(obj: dict[str, Any] | None = None, result: str = "ok") -> ShotPanel:
    """A panel alone, with the width of the left column at 1920 px and with a result."""
    qapp()
    panel = ShotPanel()
    panel.resize(1100, 400)
    panel.show_entry(42, data_entry(shot() if obj is None else obj, result), "normal")
    panel.show()
    process_events()
    return panel


def numbers(panel: ShotPanel) -> dict[str, str]:
    return {key: texts[0] for key, texts in panel.texts().items()}


def marks(panel: ShotPanel) -> dict[str, str]:
    return {key: texts[3] for key, texts in panel.texts().items()}


def assert_no_values(panel: ShotPanel) -> None:
    """No number of any shot is on the screen."""
    assert set(numbers(panel).values()) <= {"-"}


# ---------------------------------------------------------------- the panel alone


def test_the_panel_shows_each_value_with_its_unit_its_mark_and_its_uncertainty() -> None:
    panel = shown_panel()
    names = [tile.content.name for tile in panel.tiles.values()]
    assert names == ["BALL SPEED", "LAUNCH", "DIRECTION", "CLUB SPEED", "SPIN", "SPIN AXIS"]
    # A speed: miles per hour (large), then m/s (small). The files keep m/s, also for the
    # uncertainty: 0.2 m/s are 0.4 mph.
    assert panel.texts() == {
        "ball_speed_mps": ("125.3", "mph", "± 0.4   56.0 m/s", "measured"),
        "vla_deg": ("17.8", "deg", "± 0.2", "measured"),
        "hla_deg": ("1.6 L", "deg", "± 0.2", "estimated"),
        "club_speed_mps": ("85.2", "mph", "± 0.4   38.1 m/s", "measured"),
        "spin_rate_rpm": ("7100", "rpm", "± <1", "estimated, low confidence"),
        "spin_axis_deg": ("-", "deg", "", f"not available: {NO_MARKS_TEXT}"),
        SMASH: ("1.47", "", "", SMASH_MARK),
    }
    tip = panel.tiles["ball_speed_mps"].toolTip()
    assert tip.startswith("Ball speed: 125.3 mph (56.0 m/s), measured (method: stereo)")
    assert "Uncertainty (1 sigma): ± 0.4 mph" in tip
    assert "method: model" in panel.tiles["spin_rate_rpm"].toolTip()


@pytest.mark.parametrize(
    ("key", "uncertainty", "text"),
    [
        ("vla_deg", 0.34, "± 0.3"),
        ("vla_deg", 0.02, "± <0.1"),  # a value is never exact
        ("vla_deg", None, ""),
        ("vla_deg", 0.0, ""),
        ("spin_rate_rpm", 312.0, "± 312"),
        ("ball_speed_mps", 0.18, "± 0.4   10.0 m/s"),
        ("ball_speed_mps", None, "10.0 m/s"),
    ],
)
def test_the_uncertainty(key: str, uncertainty: float | None, text: str) -> None:
    panel = shown_panel(shot(**{key: value(10.0, uncertainty=uncertainty)}))
    assert panel.texts()[key][2] == text


def test_the_side_letters_of_the_direction_and_of_the_spin_axis() -> None:
    """The direction is positive to the right, the spin axis is positive to the left (shot record
    format, section 12.5)."""
    for sign, sides in ((1, ("R", "L")), (-1, ("L", "R"))):
        panel = shown_panel(shot(hla_deg=value(2.0 * sign), spin_axis_deg=value(5.0 * sign)))
        now = numbers(panel)
        assert (now["hla_deg"], now["spin_axis_deg"]) == (f"2.0 {sides[0]}", f"5.0 {sides[1]}")


def painted_colours(tile: ShotTile) -> set[str]:
    image = tile.grab().toImage()
    return {
        image.pixelColor(x, y).name()
        for x in range(0, image.width(), 2)
        for y in range(0, image.height(), 2)
    }


def test_an_estimated_value_is_different_from_a_measured_value_in_text_and_style() -> None:
    """A text, a symbol, the colour and italic letters: not a colour alone."""
    panel = shown_panel()
    measured, estimated = panel.tiles["vla_deg"], panel.tiles["hla_deg"]
    assert (measured.content.status, estimated.content.status) == ("measured", "estimated")
    assert (measured.content.mark, estimated.content.mark) == ("measured", "estimated")
    assert (measured.content.symbol, estimated.content.symbol) == ("check", "about")
    assert not measured._number_font(50).italic() and estimated._number_font(50).italic()
    assert ESTIMATED_COLOUR in painted_colours(estimated)
    assert ESTIMATED_COLOUR not in painted_colours(measured)
    assert style.TEXT in painted_colours(measured)


# ---- what the tiles paint


class Pen(QPainter):
    """A painter that keeps each text with its place and its colour."""

    texts: ClassVar[list[tuple[str, float, float, str]]] = []

    def drawText(self, *args: Any) -> None:  # noqa: N802 (Qt name)
        place = args[0]
        self.texts.append((args[-1], place.x(), place.y(), self.pen().color().name()))
        super().drawText(*args)


def painted(monkeypatch: pytest.MonkeyPatch, tile: QWidget) -> list[tuple[str, float, float, str]]:
    """The texts that the tile gives to its painter."""
    monkeypatch.setattr(shot_panel, "QPainter", Pen)
    Pen.texts.clear()
    tile.grab()
    return list(Pen.texts)


def test_the_tiles_paint_the_number_the_side_the_unit_and_the_mark(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The tests of the content do not see a tile that paints something else (review, finding 8)."""
    panel = shown_panel(shot(spin_axis_deg=value(4.3, "estimated", 0.5)))
    expected = {
        "ball_speed_mps": ["BALL SPEED", "125.3", "measured", "± 0.4"],
        "vla_deg": ["LAUNCH", "deg", "17.8", "measured", "± 0.2"],
        "hla_deg": ["DIRECTION", "deg", "1.6", "L", "estimated", "± 0.2"],
        "club_speed_mps": ["CLUB SPEED", "85.2", "measured", "± 0.4"],
        "spin_rate_rpm": ["SPIN", "rpm", "7100", "estimated, low confidence", "± <1"],
        "spin_axis_deg": ["SPIN AXIS", "deg", "4.3", "L", "estimated, low confidence", "± 0.2"],
    }
    for key, texts in expected.items():
        tile = panel.tiles[key]
        rows = painted(monkeypatch, tile)
        shown = [row[0] for row in rows]
        words = " ".join(shown)
        assert all(text in words for text in texts), (key, shown)
        number = next(row for row in rows if row[0] == tile.content.number)
        colour = ESTIMATED_COLOUR if tile.content.status == "estimated" else style.TEXT
        assert number[3] == colour, key
        if tile.content.side:  # the letter is at the right of the number, on the same line
            side = next(row for row in rows if row[0] == tile.content.side)
            assert side[1] > number[1] + tile.number_px and side[2] == number[2]
        if key.endswith("_mps"):
            assert "mph" in words and "m/s" in words
        assert words.index(tile.content.name) < words.index(tile.content.number)
    smash = [row[0] for row in painted(monkeypatch, panel.small[SMASH])]
    assert smash[:2] == ["SMASH FACTOR", "1.47"] and " ".join(smash[2:]) == SMASH_MARK
    # A missing value: a dash (no text) and "not available".
    panel.show_entry(1, data_entry(shot(vla_deg=value(None, "none"))), "normal")
    missing = [row[0] for row in painted(monkeypatch, panel.tiles["vla_deg"])]
    assert missing == ["LAUNCH", "deg", "not available"]


def test_different_values_give_different_pictures() -> None:
    """Another number, another side, and another status change the picture on the screen."""

    def picture(**changes: dict[str, Any]) -> Any:
        panel = shown_panel(shot(**changes))
        return panel.tiles["hla_deg"].grab().toImage()

    first = picture(hla_deg=value(-1.6, "estimated"))
    assert picture(hla_deg=value(-1.6, "estimated")) == first
    assert picture(hla_deg=value(-1.6, "measured")) != first
    assert picture(hla_deg=value(-1.6, "estimated", 0.5)) != first
    if not font_boxes()[0]:  # without fonts, each character is the same box
        assert picture(hla_deg=value(-1.8, "estimated")) != first
        assert picture(hla_deg=value(1.6, "estimated")) != first


def test_low_confidence_is_below_0_8_and_has_a_mark_and_a_border() -> None:
    obj = shot(
        ball_speed_mps=value(56.0, "measured", 0.79),
        vla_deg=value(17.8, "measured", 0.8),
        hla_deg=value(-1.6, "estimated", 0.5),
        club_speed_mps=value(38.1, "estimated", None),
    )
    panel = shown_panel(obj, "partial")
    assert marks(panel) == {
        "ball_speed_mps": "measured, low confidence",
        "vla_deg": "measured",
        "hla_deg": "estimated, low confidence",
        "club_speed_mps": "estimated",  # no confidence: no mark
        "spin_rate_rpm": "estimated, low confidence",
        "spin_axis_deg": f"not available: {NO_MARKS_TEXT}",
        SMASH: f"not available: {SMASH_REASON}",
    }
    low = {key for key, tile in panel.tiles.items() if tile.content.low_confidence}
    assert low == {"ball_speed_mps", "hla_deg", "spin_rate_rpm"}
    # The broken border is orange, also around a white number.
    assert ESTIMATED_COLOUR in painted_colours(panel.tiles["ball_speed_mps"])


def test_a_missing_value_shows_a_dash_and_not_available() -> None:
    obj = shot(club_speed_mps=value(None, "none"), spin_rate_rpm={"status": "great", "value": 1})
    panel = shown_panel(obj, "partial")
    for key, unit in (("club_speed_mps", "mph"), ("spin_rate_rpm", "rpm")):
        assert panel.texts()[key] == ("-", unit, "", "not available")
        assert panel.tiles[key].toolTip().endswith(": not available")
    # Without a spin from the model, the marks of the ball are not the reason.
    assert marks(panel)["spin_axis_deg"] == "not available"
    assert numbers(panel)["ball_speed_mps"] == "125.3" and panel.tiles_shown
    panel.clear()
    assert panel.number is None and panel.tiles_shown
    assert_no_values(panel)
    assert set(marks(panel).values()) == {NO_SHOT_TEXT}


@pytest.mark.parametrize(
    ("ball", "method", "reason"),
    [
        ("normal", "model", NO_MARKS_TEXT),
        ("radar", "model", NO_MARKS_TEXT),
        ("marked", "model", ""),  # the marks were possibly not found: the panel does not know it
        ("radar-marked", "model", ""),
        (None, "model", ""),
        ("a new type", "model", ""),
        ("normal", "pattern", ""),
    ],
)
def test_the_reason_of_a_missing_spin_axis(ball: str | None, method: str, reason: str) -> None:
    panel = shown_panel()
    obj = shot(spin_rate_rpm=value(3000, "estimated", 0.9, method))
    panel.show_entry(1, data_entry(obj), ball)
    expected = f"not available: {reason}" if reason else "not available"
    assert marks(panel)["spin_axis_deg"] == expected


def calibration(mode: str, cal: str | None = None, session: str | None = None) -> Any:
    return out.LiveCalibrationStatus(1, mode, "", "", None, cal, session)


@pytest.mark.parametrize(
    ("status", "known"),
    [
        (calibration("nominal"), True),
        (calibration("nominal", session="s1"), False),  # it has one: another reason
        (calibration("no_session", "c1"), False),  # not the calibration of this result
        (calibration("unknown"), False),
        (calibration("full", "c1", "s1"), False),
        (None, False),
    ],
)
def test_the_reason_of_a_missing_direction(status: Any, known: bool) -> None:
    """Only the calibration state of the result itself proves the reason."""
    entry = calibration_reasons(data_entry(shot(hla_deg=value(None, "none"))), status, None)
    panel = shown_panel()
    panel.show_entry(1, entry, "normal")
    reason = f"not available: {NO_SESSION_CALIBRATION_TEXT}"
    assert marks(panel)["hla_deg"] == (reason if known else "not available")
    with_value = data_entry(shot())
    assert calibration_reasons(with_value, calibration("nominal"), None) is with_value


def test_the_smash_factor_needs_two_measured_speeds() -> None:
    missing = ("-", "", "", f"not available: {SMASH_REASON}")
    for name in ("ball_speed_mps", "club_speed_mps"):
        for other in (value(50.0, "estimated"), value(None, "none")):
            assert shown_panel(shot(**{name: other})).texts()[SMASH] == missing
    assert shown_panel(shot(club_speed_mps=value(0.0))).texts()[SMASH] == missing
    panel = shown_panel(shot(ball_speed_mps=value(60.0), club_speed_mps=value(40.0)))
    assert panel.texts()[SMASH] == ("1.50", "", "", "calculated: ball speed / club speed")
    # A measured speed with a low confidence: the smash factor tells it too.
    low = shown_panel(shot(club_speed_mps=value(38.1, "measured", 0.5))).small[SMASH].content
    assert low.number == "1.47" and low.low_confidence and low.mark.endswith("low confidence")


NO_CARRY = ("-", "m", "", "no carry from OpenGolfSim for this shot")
#: The tile while the switch ``SHOW_OPENGOLFSIM_CARRY`` is off.
HIDDEN_CARRY = ("-", "", "", "not available: not checked with OpenGolfSim yet")


@pytest.fixture
def carry_switch_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tile CARRY after the check of one real result line (issue #435)."""
    monkeypatch.setattr(shot_panel, "SHOW_OPENGOLFSIM_CARRY", True)


def assert_no_carry_number(panel: ShotPanel) -> None:
    tile = panel.small[CARRY]
    assert panel.texts()[CARRY] == HIDDEN_CARRY
    assert tile.toolTip().startswith("Carry: not available.") and "issue #435" in (
        tile.toolTip().lower()
    )
    texts = (tile.toolTip(), tile.accessibleName(), tile.shown_mark())
    assert not re.search(r"\d", "".join(texts).replace("#435", ""))


def test_the_switch_of_the_carry_is_off() -> None:
    """The owner decides it, after the check of one real result line (issue #435)."""
    assert shot_panel.SHOW_OPENGOLFSIM_CARRY is False


@pytest.mark.parametrize("carry", [None, 0.0, 182.88, 1000.0])
def test_with_the_switch_off_no_carry_gives_a_number(carry: float | None) -> None:
    panel = shown_panel()
    wide = panel.small[SMASH].width()
    assert panel.number is not None
    panel.set_sends([sent(panel.number, carry)])
    assert CARRY not in panel.texts()
    panel.set_carry(True)
    assert_no_carry_number(panel)
    assert panel.small[SMASH].width() < wide
    panel.set_dimmed(True)
    assert_no_carry_number(panel)
    panel.set_carry(False)
    assert CARRY not in panel.texts() and panel.small[SMASH].width() == wide


@pytest.mark.usefixtures("carry_switch_on")
def test_the_carry_shows_no_number_and_only_while_the_output_is_on() -> None:
    """No result names the record of the panel."""
    panel = shown_panel()
    assert CARRY not in panel.texts()
    wide = panel.small[SMASH].width()
    panel.set_carry(True)
    assert panel.texts()[CARRY] == NO_CARRY
    tip = panel.small[CARRY].toolTip()
    for reason in ("was not sent", "did not come yet", "does not have the values", "same values"):
        assert reason in tip
    assert panel.small[SMASH].width() < wide
    panel.set_carry(False)
    assert CARRY not in panel.texts() and panel.small[SMASH].width() == wide


def test_no_tile_for_the_club_path_and_the_face_angle() -> None:
    panel = shown_panel()
    names = [t.content.name.lower() for t in (*panel.tiles.values(), *panel.small.values())]
    assert not any("path" in name or "face" in name for name in names)


def test_a_record_without_any_value_shows_its_reason_in_large_letters() -> None:
    panel = shown_panel()
    failed = shot_data_from_shot({}, "failed", error="a reason")
    panel.show_entry(1, ShotDataEntry(failed))
    box = panel.reason_box
    assert not panel.tiles_shown and panel.texts() == {}
    assert (box.headline, box.reason) == ("Shot data: failed", "a reason")
    assert box.colour == style.LEVEL_COLOURS["error"] and box.geometry() == panel.rect()
    assert box.reason_lines()[0] >= scaled(NAME_PX, panel.width())
    for reason in (MISSED_TEXT, LIVE_OFF_TEXT, NOT_WRITTEN_TEXT, SESSION_ENDED_TEXT, ""):
        panel.show_entry(2, no_data_entry(reason))
        assert not panel.tiles_shown and (box.headline, box.reason) == ("No shot data", reason)
    panel.show_entry(2, PENDING)
    assert panel.tiles_shown and set(marks(panel).values()) == {ANALYSIS_TEXT}
    assert_no_values(panel)


def test_a_value_with_the_status_none_keeps_its_tile() -> None:
    """Only a record without any value has no tiles. A failed result that has a value (not usual)
    and a partial result show the tiles."""
    none = value(None, "none")
    one = dict.fromkeys(KEYS, none) | {"vla_deg": value(12.0)}
    for result in ("partial", "failed"):
        panel = shown_panel(one, result)
        assert panel.tiles_shown and numbers(panel)["vla_deg"] == "12.0"
        assert numbers(panel)["ball_speed_mps"] == "-"
    panel = shown_panel(dict.fromkeys(KEYS, none), "partial")
    assert panel.tiles_shown
    assert_no_values(panel)
    only_axis = dict.fromkeys(KEYS, none) | {"spin_axis_deg": value(3.0)}
    assert shown_panel(only_axis, "failed").tiles_shown


def test_no_part_of_the_panel_takes_the_focus() -> None:
    panel = shown_panel()
    for widget in (panel, *panel.findChildren(QWidget)):
        assert widget.focusPolicy() is Qt.FocusPolicy.NoFocus


def test_a_result_from_one_camera_says_one_camera(rig: UiRig) -> None:
    """The statuses of the analysis are shown as they are, and the header tells "one camera"."""
    start_live(rig)
    shot_record(rig, 7)
    obj = shot(
        ball_speed_mps=value(56.0, "estimated", 0.5, "radius"),
        vla_deg=value(11.2, "estimated", 0.5, "radius"),
        hla_deg=value(0.6, "estimated", 0.4, "radius"),
    )
    rig.emit(written(7, obj, "partial", cameras=("b",)))
    label = rig.window.shot_header.result_label
    assert label.text() == "Shot data: partial, one camera (b)"
    for key in ("ball_speed_mps", "vla_deg", "hla_deg"):
        assert marks(rig.window.shot_panel)[key] == "estimated, low confidence"
    shot_record(rig, 8)
    rig.emit(written(8))
    assert label.text() == "Shot data: ok"


def test_the_entry_of_an_event() -> None:
    entry = entry_of_event(written(3, calibration="synthetic"))
    assert entry.data == shot_data_from_shot(
        shot(), "ok", cameras_used=("a", "b"), file="analysis.json"
    )
    assert entry.detail == "synthetic calibration, 61 ms" and not entry.pending
    assert entry_of_event(written(3)).detail == "nominal calibration, 61 ms"
    # An event of an older core (no field cameras_used) gives no "one camera".
    old = entry_of_event(written(3, cameras=None))
    assert old.data is not None and old.data.cameras_used is None and not old.data.one_camera
    assert PENDING.pending and PENDING.data is None


def test_the_reason_of_an_event_without_values_is_the_text_of_the_core() -> None:
    """The texts are the texts of ``Core._on_analysis_written`` and ``_live_not_written``."""
    summary = LiveSummary("failed", {}, "Camera A: no ball image. Camera B: no frame", 8, None)
    text = f"record 12 analysis (analysis.json): {summary.text()}"
    failed = written(12, {}, "failed", text=text)
    assert event_reason(failed) == "Camera A: no ball image. Camera B: no frame"
    entry = entry_of_event(failed)
    assert entry.data is not None and entry.data.result == "failed"
    assert entry.data.headline == "Shot data: failed: Camera A: no ball image. Camera B: no frame"
    none = not_written(12, "the live analysis result was not written: disk full")
    assert event_reason(none) == "the live analysis result was not written: disk full"
    assert entry_of_event(none).data == no_shot_data(
        "the live analysis result was not written: disk full"
    )
    odd = out.AnalysisWritten(0, 12, False, None, None, {}, None, None, "no number in the text")
    assert event_reason(odd) == "no number in the text"
    # A result word that the format does not have gives no values.
    bad = out.AnalysisWritten(
        0, 12, True, "great", "analysis.json", shot(), None, 1, "record 12: ?"
    )
    assert entry_of_event(bad).data == no_shot_data("?")


# ---------------------------------------------------------------- the main window


def result_line(rig: UiRig) -> str:
    return rig.window.shot_header.result_label.text()


def reason_text(rig: UiRig) -> str:
    """The reason of a record without values, on the screen, or ``""``."""
    panel = rig.window.shot_panel
    return "" if panel.tiles_shown else panel.reason_box.reason


def test_the_play_screen_has_two_columns_below_the_top_bar(rig: UiRig) -> None:
    w = rig.window
    for width, height in ((1920, 1040), (SCREEN_WIDTH, SCREEN_HEIGHT)):
        w.resize(width, height)
        process_events()

        def box(widget: QWidget) -> Any:
            return widget.rect().translated(widget.mapTo(w, QPoint(0, 0)))

        left, right = box(w.shot_column), box(w.right_column)
        assert left.right() < right.left() and left.top() == right.top()
        assert left.top() > box(w.tab_bar).top() > box(w.top_bar).bottom()
        assert 0.55 <= left.width() / (left.width() + right.width()) <= 0.61
        tops = [box(p).top() for p in (w.shot_header, w.shot_panel, w.history, w.labels_bar)]
        assert tops == sorted(tops) and len(set(tops)) == 4
        tops = [box(p).top() for p in (w.image_pair, w.capture_checks, w.radar_plot, w.labels_bar)]
        assert tops == sorted(tops) and len(set(tops)) == 4
    assert w.shot_header.title_label.text() == NO_RECORD_TEXT
    assert w.capture_checks.verdict_text == "-"


def test_a_completed_record_shows_that_its_analysis_runs_then_its_values(rig: UiRig) -> None:
    """The panel never shows the values of the shot before for the new record."""
    start_live(rig)
    w, panel = rig.window, rig.window.shot_panel
    shot_record(rig, 1)
    assert panel.number == 1 and panel.pending and panel.tiles_shown
    assert result_line(rig) == ANALYSIS_RUNS_TEXT == "Shot data: analysis..."
    assert_no_values(panel)
    rig.emit(written(1))
    assert not panel.pending and result_line(rig) == "Shot data: ok"
    assert w.shot_header.detail_label.text() == "nominal calibration, 61 ms"
    assert numbers(panel)["ball_speed_mps"] == "125.3"
    shot_record(rig, 2)
    assert w.shown_number == 2 and panel.number == 2 and panel.pending and not panel.dimmed
    assert_no_values(panel)
    rig.emit(written(2, shot(ball_speed_mps=value(60.0)), calibration="synthetic"))
    assert numbers(panel)["ball_speed_mps"] == "134.2"
    assert w.shot_header.detail_label.text() == "synthetic calibration, 61 ms"


def test_the_values_of_the_last_shot_are_dim_while_a_new_shot_is_in_work(rig: UiRig) -> None:
    start_live(rig)
    w, panel, title = rig.window, rig.window.shot_panel, rig.window.shot_header.title_label
    shot_record(rig, 41)
    rig.emit(written(41))
    assert title.text() == "Shot #0041" and not panel.dimmed
    bright = panel.tiles["vla_deg"].grab().toImage()
    rig.emit(out.ShotStarted(1, 42, 1))
    assert title.text() == "Previous shot #0041" and panel.dimmed
    assert w.shot_header.activity_label.text() == "Shot #0042: receiving the data"
    assert w.shot_header.activity_label.isVisible()
    assert all(tile.dimmed for tile in panel.tiles.values())
    assert panel.tiles["vla_deg"].grab().toImage() != bright
    assert numbers(panel)["vla_deg"] == "17.8"
    # The record of the new shot replaces the old values at once.
    shot_record(rig, 42)
    assert title.text() == "Shot #0042" and not panel.dimmed
    assert_no_values(panel)
    assert w.shot_header.activity_label.text() == ""
    # A result that comes for an older record while the user looks at it: not dim by mistake.
    rig.emit(written(42))
    assert not panel.dimmed and numbers(panel)["vla_deg"] == "17.8"


def test_a_missed_shot_in_work_dims_the_values_and_shows_its_progress(rig: UiRig) -> None:
    start_live(rig)
    header, panel = rig.window.shot_header, rig.window.shot_panel
    shot_record(rig, 1)
    rig.emit(written(1))
    rig.emit(out.DumpProgress(1, 2, 500, 1067, 0, 12, "receiving data"))
    assert header.title_label.text() == "Previous shot #0001" and panel.dimmed
    assert header.dump_label.isVisible() and header.dump_bar.isVisible()
    rig.emit(fake.completed(fake.make_missed_record(2)))
    assert header.title_label.text() == "Missed shot #0002" and not panel.dimmed
    assert not header.dump_label.isVisible()


def test_an_older_record_tells_that_it_is_not_the_last_one(rig: UiRig) -> None:
    start_live(rig)
    header, panel = rig.window.shot_header, rig.window.shot_panel
    for n in (1, 2):
        shot_record(rig, n)
        rig.emit(written(n))
    assert not header.older_label.isVisible()
    rig.window.history.click(1)
    assert header.title_label.text() == "Shot #0001"
    assert header.older_label.isVisible()
    assert header.older_label.text() == (
        "Not the last record. F, B, L, N change the last record #0002"
    )
    # A new shot starts: this is not the last shot, thus the title does not say it.
    rig.emit(out.ShotStarted(1, 3, 1))
    assert header.title_label.text() == "Shot #0001" and panel.dimmed
    rig.window.history.click(0)
    assert header.title_label.text() == "Previous shot #0002" and panel.dimmed


def test_a_failed_check_is_visible_in_the_low_box(rig: UiRig) -> None:
    start_live(rig)
    checks = rig.window.checks_list
    rig.window.resize(SCREEN_WIDTH, SCREEN_HEIGHT)
    results = [
        {"name": f"check_{n}", "pass": n not in (8, 11), "required": n == 8, "text": "long " * 40}
        for n in range(12)
    ]
    checks.show_checks({"results": results})
    process_events()
    # The failed required check, the other failed check, then the rest in the present order.
    names = [name for _, name, _ in checks.rows()]
    assert names == ["check_8", "check_11", *(f"check_{n}" for n in range(12) if n not in (8, 11))]
    shown = checks.visualItemRect(checks.topLevelItem(0))
    assert checks.viewport().rect().contains(shown.center())
    assert not checks.horizontalScrollBar().isVisible()
    assert checks.topLevelItem(0).toolTip(2) == "long " * 40


@pytest.mark.parametrize("size", [(1920, 1080), (1366, 768), (1366, 698)])
def test_a_reason_of_a_check_that_is_too_long_ends_with_an_ellipsis(
    rig: UiRig, size: tuple[int, int]
) -> None:
    """The tree view puts "..." at the end of a cut text only when the column ends in the list."""
    start_live(rig)
    checks = rig.window.checks_list
    names = ["frame_a", "flashes_in_exposure", "camera_trigger_events", "radar_data"]
    checks.show_checks(
        {
            "results": [
                {"name": n, "pass": n != "radar_data", "required": True, "text": "frame 0: missing"}
                for n in names
            ]
        }
    )
    for width, height in (size, (size[0] - 1, size[1])):  # also after a change of the size
        rig.window.resize(width, height)
        process_events()
        widths = [checks.columnWidth(column) for column in range(3)]
        assert sum(widths) == checks.viewport().width()
        assert widths[2] >= 0.4 * (sum(widths) - widths[0])
    assert checks.textElideMode() is Qt.TextElideMode.ElideRight
    first = checks.topLevelItem(0)
    assert (first.text(1), first.toolTip(1)) == ("radar_data", "radar_data")
    assert first.toolTip(2) == "frame 0: missing"
    # The status is always complete.
    assert widths[0] >= checks.fontMetrics().horizontalAdvance("FAIL")


def test_a_failed_result_and_a_result_that_was_not_written_show_the_reason(rig: UiRig) -> None:
    start_live(rig)
    box, label = rig.window.shot_panel.reason_box, rig.window.shot_header.result_label
    shot_record(rig, 1)
    text = "record 1 analysis (analysis.json): failed: Camera A: No ball image in the frame."
    rig.emit(written(1, {}, "failed", text=text))
    assert reason_text(rig) == "Camera A: No ball image in the frame."
    assert box.headline == label.text() == "Shot data: failed"
    full = "Shot data: failed: Camera A: No ball image in the frame."
    assert box.toolTip() == label.toolTip() == full
    assert style.LEVEL_COLOURS["error"] in label.styleSheet()
    shot_record(rig, 2)
    rig.emit(not_written(2, "the live analysis result was not written: disk full"))
    assert reason_text(rig) == "the live analysis result was not written: disk full"
    assert box.headline == label.text() == "No shot data"
    # The refusal of the live analysis (a full queue): the text of ``LiveAnalysis.submit``.
    shot_record(rig, 3)
    refused = "record 3: no live analysis: 50 shot records wait for the analysis (limit 50)."
    rig.emit(out.AnalysisWritten(0, 3, False, None, None, {}, None, None, refused))
    assert reason_text(rig).startswith("no live analysis: 50 shot records wait")


def test_a_shot_record_that_was_not_written_gets_no_analysis(rig: UiRig) -> None:
    start_live(rig)
    panel = rig.window.shot_panel
    shot_record(rig, 1)
    rig.emit(out.RecordWritten(0, 1, "shot", True, "record 1 written"))
    assert panel.pending  # the analysis starts after the write
    shot_record(rig, 2)
    rig.emit(out.RecordWritten(0, 2, "shot", False, "record 2 NOT written: disk full"))
    assert not panel.pending and reason_text(rig) == NOT_WRITTEN_TEXT
    rig.emit(out.RecordWritten(0, None, "shot", False, "a record was NOT written"))  # no number
    assert rig.window.shot_data[1].pending


def test_a_missed_shot_record_has_no_shot_data(rig: UiRig) -> None:
    start_live(rig)
    panel = rig.window.shot_panel
    shot_record(rig, 1)
    rig.emit(written(1))
    rig.emit(fake.completed(fake.make_missed_record(2)))
    assert rig.window.shown_number == 2 and panel.number == 2 and not panel.pending
    assert reason_text(rig) == MISSED_TEXT and result_line(rig) == "No shot data"
    assert rig.window.capture_checks.verdict_text == "MISSED"


def test_without_the_live_analysis_the_panel_does_not_wait(rig: UiRig) -> None:
    """``--no-live-analysis``. The app of the session tells if results come."""
    rig.start()
    assert not rig.proxy.live_analysis
    panel = rig.window.shot_panel
    shot_record(rig, 1)
    assert not panel.pending and reason_text(rig) == LIVE_OFF_TEXT
    # An event that comes all the same is shown.
    rig.emit(written(1))
    assert result_line(rig) == "Shot data: ok" and numbers(panel)["vla_deg"] == "17.8"


def test_the_capture_app_tells_if_the_live_analysis_is_on() -> None:
    from flopshot.core.app import CaptureApp

    params = SessionParams("t", None)
    assert CaptureApp(params, object(), live_analysis=True).live_analysis is True  # type: ignore[arg-type]
    assert CaptureApp(params, object()).live_analysis is False  # type: ignore[arg-type]


def test_a_click_on_the_history_shows_the_shot_data_of_that_record(rig: UiRig) -> None:
    start_live(rig)
    w, panel = rig.window, rig.window.shot_panel

    def speed() -> str:
        return numbers(panel)["ball_speed_mps"]

    shot_record(rig, 1)
    rig.emit(written(1, shot(ball_speed_mps=value(50.0))))
    shot_record(rig, 2)
    shot_record(rig, 3)
    # The event of record 2 comes late, after record 3: it is kept and does not replace the
    # values of record 3.
    rig.emit(written(2, shot(ball_speed_mps=value(60.0)), "partial", cameras=("a",)))
    assert w.shown_number == 3 and panel.number == 3 and panel.pending and speed() == "-"
    w.history.click(1)  # record 2
    assert w.shown_number == 2 and panel.number == 2 and speed() == "134.2"
    assert result_line(rig) == "Shot data: partial, one camera (a)"
    w.history.click(2)  # record 1
    assert panel.number == 1 and speed() == "111.8"
    # The event of record 3 comes while the window shows record 1.
    rig.emit(written(3, shot(ball_speed_mps=value(70.0))))
    assert panel.number == 1 and speed() == "111.8"
    w.history.click(0)
    assert panel.number == 3 and speed() == "156.6"
    # A second result of a record replaces the first one.
    rig.emit(written(3, shot(ball_speed_mps=value(71.0))))
    assert speed() == "158.8"


def test_the_shot_data_stays_for_the_records_of_the_history_only(rig: UiRig) -> None:
    """The window keeps the shot data of the 10 records of the history, also for the records
    whose images left the memory."""
    start_live(rig)
    w, panel = rig.window, rig.window.shot_panel
    for n in range(1, HISTORY_LENGTH + 3):
        shot_record(rig, n)
        rig.emit(written(n, shot(spin_rate_rpm=value(1000 + n, "measured"))))
    kept = list(range(3, HISTORY_LENGTH + 3))
    assert sorted(w.shot_data) == sorted(w.history.entries) == kept
    w.history.click(HISTORY_LENGTH - 1)  # the oldest record: only its summary is in memory
    assert w.shown_number == 3 and 3 not in w.records
    assert panel.number == 3 and numbers(panel)["spin_rate_rpm"] == "1003"
    # An event of a record that left the history is not kept.
    rig.emit(written(1))
    assert sorted(w.shot_data) == kept and panel.number == 3


def test_a_new_session_clears_everything(rig: UiRig) -> None:
    start_live(rig, "first")
    w, panel = rig.window, rig.window.shot_panel
    shot_record(rig, 1)
    rig.emit(written(1))
    rig.emit(out.ShotStarted(1, 2, 1))
    assert panel.dimmed
    rig.proxy.end_session()
    rig.proxy.wait_worker(5)
    rig.drain()
    # The last record stays after the end. No shot is in work now.
    assert panel.number == 1 and numbers(panel)["vla_deg"] == "17.8" and not panel.dimmed
    assert w.shot_header.activity_label.text() == ""
    start_live(rig, "second")
    assert w.shot_data == {} and panel.number is None and panel.tiles_shown
    assert_no_values(panel)
    assert w.shot_header.title_label.text() == NO_RECORD_TEXT and result_line(rig) == ""
    assert w.shot_header.info_label.text() == "" and w.history.row_texts() == []
    assert w.capture_checks.verdict_text == "-"
    shot_record(rig, 1)  # the numbers start again at 1: not the values of the first session
    assert panel.pending
    assert_no_values(panel)


def test_a_late_result_during_the_session_end_is_shown(rig: UiRig) -> None:
    """The core gives the last results while the session ends. A record that gets no event before
    the end of the app does not show "analysis..." for ever."""
    start_live(rig)
    w, panel = rig.window, rig.window.shot_panel
    shot_record(rig, 1)
    shot_record(rig, 2)
    assert panel.number == 2 and panel.pending
    app = rig.fake_app
    real_end = app.end

    def end(timeout: float = 60.0) -> Any:
        # The core gives the result of the last record in its end, before the end returns.
        app.emit(written(2, shot(ball_speed_mps=value(60.0))))
        return real_end(timeout)

    app.end = end  # type: ignore[method-assign]
    assert rig.proxy.end_session()
    rig.proxy.wait_worker(5)
    assert rig.proxy.state == "ending" and panel.pending  # not drained yet
    rig.drain()
    assert rig.proxy.state == "none"
    assert panel.number == 2 and numbers(panel)["ball_speed_mps"] == "134.2"
    # Record 1 got no event: it has no shot data.
    w.history.click(1)
    assert panel.number == 1 and not panel.pending and reason_text(rig) == SESSION_ENDED_TEXT


def test_the_calibration_state_of_the_result_gives_the_reason(rig: UiRig) -> None:
    """The core gives ``LiveCalibrationStatus`` of a result before its ``AnalysisWritten``. A later
    change of the calibration does not change the reason of an older record."""
    start_live(rig)
    none = shot(hla_deg=value(None, "none"))
    shot_record(rig, 1)
    rig.emit(calibration("no_session", "c1"), written(1, none, "partial", calibration="c1"))
    reason = f"not available: {NO_SESSION_CALIBRATION_TEXT}"
    assert marks(rig.window.shot_panel)["hla_deg"] == reason
    rig.emit(calibration("full", "c1", "s1"))
    assert marks(rig.window.shot_panel)["hla_deg"] == reason
    shot_record(rig, 2)
    rig.emit(written(2, none, "partial", calibration="c1"))
    assert marks(rig.window.shot_panel)["hla_deg"] == "not available"


def test_the_ball_type_of_a_record_can_change(rig: UiRig) -> None:
    start_live(rig)
    shot_record(rig, 1)
    rig.emit(written(1))
    assert marks(rig.window.shot_panel)["spin_axis_deg"].endswith(NO_MARKS_TEXT)
    rig.emit(out.LabelsChanged(1, 1, Labels(club="7i", ball="marked"), False, ""))
    assert marks(rig.window.shot_panel)["spin_axis_deg"] == "not available"


def ogs_status(*sends: RecordSend, enabled: bool = True, **values: Any) -> out.OpenGolfSimStatus:
    return out.OpenGolfSimStatus(
        1, enabled, enabled, "127.0.0.1", 1, "connected", "", sends=sends, **values
    )


def sent(number: int, carry_m: float | None = None) -> RecordSend:
    return RecordSend(number, RecordSendState.SENT, answer="shot echoed", carry_m=carry_m)


def test_with_the_switch_off_the_window_shows_no_carry(rig: UiRig) -> None:
    """The results name their records, but the play screen shows no number (issue #435)."""
    start_live(rig)
    panel = rig.window.shot_panel
    for number in (1, 2):
        shot_record(rig, number)
        rig.emit(written(number))
    # The newest record has a carry, then a new attempt of it is on its way, then its result comes.
    pending = RecordSend(2, RecordSendState.PENDING, carry_m=91.44)
    for newest in (sent(2, 91.44), pending, sent(2, 95.5)):
        rig.emit(ogs_status(sent(1, 182.88), newest, last_result_record=2))
        assert panel.number == 2
        assert_no_carry_number(panel)
    # An older record of the history has a carry too.
    rig.window.show_record(1)
    assert panel.number == 1
    assert_no_carry_number(panel)
    # The reason is complete in the tile, also in a small window.
    for size in ((1366, 698), (1920, 1080)):
        rig.window.resize(*size)
        process_events()
        assert panel.small[CARRY].shown_mark() == HIDDEN_CARRY[3]
    # A new record that waits for its analysis.
    shot_record(rig, 3)
    assert panel.number == 3
    assert_no_carry_number(panel)
    # The output is off: no tile.
    rig.emit(ogs_status(sent(1, 182.88), sent(2, 91.44), enabled=False))
    assert CARRY not in panel.texts()


@pytest.mark.usefixtures("carry_switch_on")
def test_the_carry_shows_only_for_the_record_of_the_result(rig: UiRig) -> None:
    """Issue #577. The tile shows the number as OpenGolfSim sent it, without a conversion."""
    start_live(rig)
    panel = rig.window.shot_panel
    for number in (1, 2):
        shot_record(rig, number)
        rig.emit(written(number))
    rig.emit(ogs_status(sent(1), sent(2)))
    assert panel.number == 2 and panel.texts()[CARRY] == NO_CARRY
    # The late result of record 1 does not show on record 2.
    rig.emit(ogs_status(sent(1, 182.88), sent(2), last_result_record=1))
    assert panel.texts()[CARRY] == NO_CARRY
    rig.window.show_record(1)
    assert panel.texts()[CARRY] == ("183", "m", "", "m, from OpenGolfSim")
    tip = panel.small[CARRY].toolTip()
    assert tip.startswith("Carry: 182.88, from OpenGolfSim.") and "as OpenGolfSim sent it" in tip
    assert "help pages" in tip and "not checked with the real program" in tip
    assert "If it is metres, it is 200 yd." in tip and "did not measure" in tip
    # The mark and the number are complete, also in a small window.
    for size in ((1366, 698), (1920, 1080)):
        rig.window.resize(*size)
        process_events()
        assert panel.small[CARRY].shown_mark() == "m, from OpenGolfSim"
        assert panel.small[CARRY].number_fits()
    # The result of record 2 comes; record 1 keeps its own.
    rig.emit(ogs_status(sent(1, 182.88), sent(2, 91.44), last_result_record=2))
    assert panel.texts()[CARRY][0] == "183"
    rig.window.show_record(2)
    assert panel.texts()[CARRY][0] == "91"
    # The largest carry that the bridge gives fits too.
    rig.emit(ogs_status(sent(1), sent(2, 1000.0), last_result_record=2))
    for size in ((1366, 698), (1920, 1080)):
        rig.window.resize(*size)
        process_events()
        assert panel.texts()[CARRY][0] == "1000" and panel.small[CARRY].number_fits()
        assert panel.small[CARRY].shown_mark() == "m, from OpenGolfSim"
    # A new record waits for its analysis: no carry of another record.
    shot_record(rig, 3)
    assert panel.number == 3 and panel.texts()[CARRY] == NO_CARRY
    # The output is off: no tile.
    rig.emit(ogs_status(sent(1, 182.88), sent(2, 91.44), enabled=False))
    assert CARRY not in panel.texts()


@pytest.mark.usefixtures("carry_switch_on")
def test_a_new_session_forgets_the_carry(rig: UiRig) -> None:
    start_live(rig)
    shot_record(rig, 1)
    rig.emit(written(1))
    rig.emit(ogs_status(sent(1, 182.88), last_result_record=1))
    assert rig.window.shot_panel.texts()[CARRY][0] == "183"
    rig.proxy.end_session()
    rig.proxy.wait_worker(5)
    rig.drain()
    start_live(rig)
    assert rig.window.shot_panel.carries == {}


@pytest.mark.usefixtures("carry_switch_on")
def test_the_carry_follows_the_output(rig: UiRig) -> None:
    """A result without a proved record never shows as the carry of a record."""
    start_live(rig)
    shot_record(rig, 1)
    rig.emit(written(1))
    panel = rig.window.shot_panel
    on = out.OpenGolfSimStatus(
        1,
        True,
        True,
        "127.0.0.1",
        1,
        "connected",
        "",
        last_sent_record=1,
        last_result={"carry": 212.0},
    )
    rig.emit(on)
    assert panel.texts()[CARRY][0] == "-" and "212" not in str(panel.texts()[CARRY])
    # The reason is complete in the tile, also in a small window.
    for size in ((1366, 698), (1920, 1080)):
        rig.window.resize(*size)
        process_events()
        assert panel.small[CARRY].shown_mark() == NO_CARRY[3]
    rig.emit(out.OpenGolfSimStatus(2, False, False, "127.0.0.1", 1, "disabled", ""))
    assert CARRY not in panel.texts()
    rig.emit(on)
    rig.proxy.end_session()
    rig.proxy.wait_worker(5)
    rig.drain()
    assert CARRY not in panel.texts()


def test_the_keys_operate_and_the_new_widgets_send_nothing(rig: UiRig) -> None:
    """A click on each new part sends no command, and Esc stays Stop."""
    app = rig.start()
    shot_record(rig, 1)
    w = rig.window
    rig.clear_sent()
    for widget in (w.shot_header, *w.shot_panel.tiles.values(), w.history.viewport()):
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton)
    for widget in (w.capture_checks, w.checks_list.viewport()):
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton)
    assert app.command_names() == []
    assert QApplication.focusWidget() is w.centralWidget()
    QTest.keyClick(w.centralWidget(), Qt.Key.Key_Escape)
    assert app.command_names() == ["Stop"]


# ---------------------------------------------------------------- window size (design 10.1)


@pytest.fixture
def app_style() -> Iterator[None]:
    """The style of the app (``apply_dark_style``): the Fusion style and a base font of 11
    points at least. The other tests use the default font of the test platform, which is
    smaller: the rows of the window are lower there."""
    app = qapp()
    font, palette, name = app.font(), app.palette(), app.style().objectName()
    style.apply_dark_style(app)
    try:
        yield
    finally:
        app.setStyle(name)
        app.setPalette(palette)
        app.setFont(font)


#: The widest values: each number has its most characters, each value has the two marks.
WIDE_SHOT = {
    "ball_speed_mps": value(199.9 * MPS_PER_MPH, "estimated", 0.5, "radius", 0.8),
    "vla_deg": value(45.5, "estimated", 0.5, "radius", 1.2),
    "hla_deg": value(-12.3, "estimated", 0.5, "radius", 1.2),
    "club_speed_mps": value(199.9 * MPS_PER_MPH, "estimated", 0.5, "stereo", 0.8),
    "spin_rate_rpm": value(15000, "estimated", 0.5, "model", 1200.0),
    "spin_axis_deg": value(-25.5, "estimated", 0.5, "pattern", 3.0),
}


def show_wide_values(rig: UiRig) -> None:
    start_live(rig, "driver-tests")
    shot_record(rig, 1)
    rig.emit(written(1, WIDE_SHOT, "partial", cameras=("b",), calibration="synthetic"))
    assert numbers(rig.window.shot_panel) == {
        "ball_speed_mps": "199.9",
        "vla_deg": "45.5",
        "hla_deg": "12.3 L",
        "club_speed_mps": "199.9",
        "spin_rate_rpm": "15000",
        "spin_axis_deg": "25.5 R",
        SMASH: "-",
    }


def assert_the_texts_are_complete(window: MainWindow, name: str) -> None:
    """Each number and each text below it is complete and in its tile."""
    panel = window.shot_panel
    for key, tile in panel.tiles.items():
        corner = tile.mapTo(window, QPoint(tile.width(), tile.height()))
        assert tile.isVisible() and window.rect().contains(corner - QPoint(1, 1)), (name, key)
        content, inner, foot = tile.content, tile._inner(), tile.foot()
        if content.number != "-":
            assert tile.number_width(tile.number_px) <= inner.width(), (name, key)
        assert " ".join(foot.mark) == content.mark, (name, key, foot)
        # The value in m/s is beside the unit, or below the number.
        beside = tile.unit_text() != content.unit
        assert foot.detail == (content.detail if beside else content.details), (name, key, foot)
        assert not beside or content.second in tile.unit_text(), (name, key)
        assert tile._name_height() + tile.box_height + tile._foot_height(foot) <= inner.height()
        assert tile.box_height >= 0.7 * tile.number_px, (name, key)
    for key, small in panel.small.items():
        if small.isVisible():
            assert small.shown_mark() == small.content.mark, (name, key)
            assert small.number_fits(), (name, key)


@pytest.mark.parametrize("wide", [False, True])
def test_the_numbers_are_large_and_complete(app_style: None, tmp_path: Path, wide: bool) -> None:
    """With the style of the app: 108 px at 1920 x 1080, and 64 px or more at 1366 x 768, also
    without the height of a task bar and with the reference panel. With the fonts of the Windows
    runner of CI (1 em for each character), the complete number comes before its size."""
    with UiRig(tmp_path) as rig:
        if wide:
            show_wide_values(rig)
        else:
            start_live(rig)
            shot_record(rig, 1)
            rig.emit(written(1))
        w = rig.window
        for size, pixels in (
            ((1920, 1080), 100),
            ((1366, 768), 64),
            ((1366, 698), 64),
            ((1100, 698), 40),
        ):
            for reference in (False, True):
                if reference:
                    w.open_reference_panel()
                else:
                    w.hide_reference_panel()
                w.resize(*size)
                process_events()
                name = f"{size} reference={reference}"
                if size[0] >= 1366 or not font_boxes()[0]:
                    assert (w.width(), w.height()) == size
                assert_the_texts_are_complete(w, name)
                sizes = {t.number_px for t in w.shot_panel.tiles.values()}
                assert len(sizes) == 1  # one size for all
                if font_boxes()[0]:
                    assert sizes.pop() >= 34, name
                else:
                    assert sizes.pop() >= pixels, name


#: No calibration applies: with the output on, the window shows its warning.
NO_CALIBRATION = out.LiveCalibrationStatus(1, "nominal", "", "no camera calibration", None, None)
OUTPUT_ON = out.OpenGolfSimStatus(1, True, True, "127.0.0.1", 1, "connected", "")
OUTPUT_OFF = out.OpenGolfSimStatus(1, False, False, "127.0.0.1", 1, "disabled", "")

#: The size of the window, and the smallest number (px) and the smallest count of the history rows
#: without another row of the window, with the calibration warning, and with the reference panel.
LOW_WINDOWS = {
    (1920, 1080): ((108, 8), (108, 6), (108, 6)),
    (1920, 900): ((86, 4), (80, 3), (84, 4)),
    (1920, 850): ((80, 4), (74, 3), (76, 3)),
    (1920, 800): ((74, 3), (60, 3), (68, 3)),
    (1366, 768): ((72, 4), (68, 3), (70, 4)),
    (1366, 698): ((70, 3), (54, 2), (64, 3)),
}


def test_the_numbers_get_smaller_in_proportion_in_a_low_window(
    app_style: None, tmp_path: Path
) -> None:
    """The sizes come from the width and from the height (review, finding 4). A wide window never
    has smaller numbers than a narrow window with the same height or less."""
    with UiRig(tmp_path) as rig:
        start_live(rig)
        for number in range(1, HISTORY_LENGTH + 1):
            shot_record(rig, number)
            rig.emit(written(number))
        w = rig.window
        for state in range(3):
            rig.emit(NO_CALIBRATION, OUTPUT_ON if state == 1 else OUTPUT_OFF)
            if state == 2:
                w.open_reference_panel()
            assert w.calibration_warning_bar.isVisible() == (state == 1)
            assert w.reference_panel.isVisible() == (state == 2)
            seen = {}
            for size, limits in LOW_WINDOWS.items():
                w.resize(*size)
                process_events()
                name = f"{size}, state {state}"
                assert (w.width(), w.height()) == size, name
                px = seen[size] = w.shot_panel.tiles["vla_deg"].number_px
                assert px <= scaled(NUMBER_PX, size[0]), name  # not more than for the width
                if font_boxes()[0]:
                    assert px >= 40, name
                    continue
                assert_the_texts_are_complete(w, name)
                pixels, rows = limits[state]
                assert px >= pixels and w.history.rows_visible() >= rows, (name, px)
            if font_boxes()[0]:
                continue
            assert seen[1920, 1080] >= seen[1920, 900] >= seen[1920, 850] >= seen[1920, 800]
            assert seen[1920, 800] >= seen[1366, 698]
            # A higher window gives the large sizes again.
            w.resize(1920, 1080)
            process_events()
            assert w.shot_panel.tiles["vla_deg"].number_px == seen[1920, 1080]


def test_the_unit_of_a_tile_is_always_complete(
    app_style: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also at the minimum width of the window: the letters get smaller, or the name shorter."""
    with UiRig(tmp_path) as rig:
        show_wide_values(rig)
        w = rig.window
        for width in (w.minimumSizeHint().width(), 854, 880, 1100, 1366):
            w.resize(width, 698)
            process_events()
            for key, tile in w.shot_panel.tiles.items():
                texts = [row[0].split(" ")[0] for row in painted(monkeypatch, tile)]
                assert tile.content.unit in texts, (width, key, texts)
                px, name, unit = tile.head()
                assert unit.startswith(tile.content.unit) and tile.content.unit, (width, key)
                fm = QFontMetrics(shot_panel.pixel_font(tile, px))
                bold = QFontMetrics(shot_panel.pixel_font(tile, px, bold=True))
                used = bold.horizontalAdvance(name) + fm.horizontalAdvance(unit)
                assert used <= tile._inner().width(), (width, key)
                assert name == tile.content.name or font_boxes()[0], (width, key)


def test_the_window_with_the_shot_data_fits_a_1366_x_768_screen(rig: UiRig) -> None:
    show_wide_values(rig)
    assert_fits_the_screen(rig.window)


def test_the_minimum_size_does_not_change_with_the_state(rig: UiRig) -> None:
    """A minimum that changes makes the window larger at one event (Windows CI)."""
    w, sizes = rig.window, set()

    def look() -> None:
        process_events()
        for part in (w.shot_column, w.shot_header, w.shot_panel, w.history, w.capture_checks):
            sizes.add((part, part.minimumSizeHint().toTuple()))

    look()
    start_live(rig)
    shot_record(rig, 1)
    look()
    rig.emit(written(1, WIDE_SHOT, "partial", cameras=("b",)))
    look()
    rig.emit(out.OpenGolfSimStatus(1, True, True, "127.0.0.1", 1, "connected", ""))
    rig.emit(out.DumpProgress(1, 2, 500, 1067, 0, 12, "receiving data"))
    look()
    rig.emit(fake.completed(fake.make_missed_record(2, status="incomplete")))
    look()
    for n in range(3, 14):
        shot_record(rig, n, verdict="fail")
        rig.emit(written(n, {}, "failed", text=f"record {n}: failed: {'long ' * 40}"))
    w.history.click(5)
    look()
    assert len(sizes) == 5, sizes


def test_the_window_with_the_shot_data_fits_with_the_style_of_the_app(
    app_style: None, tmp_path: Path
) -> None:
    """The app sets a larger base font than the test platform. At 1366 x 698 pixels each row has
    its minimum height at least."""
    with UiRig(tmp_path) as rig:
        show_wide_values(rig)
        hint = assert_fits_the_screen(rig.window)
        w = rig.window
        assert (w.width(), w.height()) == (SCREEN_WIDTH, SCREEN_HEIGHT), hint
        for view in w.image_pair.views.values():
            assert view.height() >= view.minimumHeight() >= 80
        assert w.image_pair.height() >= w.image_pair.minimumSizeHint().height()
        assert w.radar_plot.height() >= w.radar_plot.minimumHeight() >= 80
        assert w.messages.height() >= w.messages.minimumSizeHint().height()
        captions, view = w.image_pair.captions["a"], w.image_pair.views["a"]
        assert captions.geometry().top() >= view.geometry().bottom()  # no overlap


#: A reason of the analysis that is longer than one line at 1366 pixels (reviews R1 and R6).
LONG_REASON = (
    "The analysis gave no value. Camera A: No ball image in the frame. Fewer than 2 usable "
    "positions: no fit. Camera B: No ball image in the frame. Fewer than 2 usable positions: "
    "no fit."
)
LONG_RESULT_TEXT = f"record 2 analysis (analysis.json): failed: {LONG_REASON}"


def test_a_long_reason_is_readable_and_the_layout_stays(app_style: None, tmp_path: Path) -> None:
    """The reason uses the area of the tiles. No other row moves between a record with values, the
    state "analysis..." and a record without values."""
    with UiRig(tmp_path) as rig:
        start_live(rig, "driver-tests")
        w, panel = rig.window, rig.window.shot_panel
        w.resize(SCREEN_WIDTH, SCREEN_HEIGHT)
        shot_record(rig, 1)
        rig.emit(written(1, WIDE_SHOT, "partial", cameras=("b",), calibration="synthetic"))
        process_events()

        def places() -> list[Any]:
            parts = (panel, w.history, w.labels_bar, w.image_pair, w.radar_plot)
            return [part.geometry() for part in parts]

        with_values = places()
        shot_record(rig, 2)
        process_events()
        assert panel.pending and places() == with_values
        rig.emit(written(2, {}, "failed", text=LONG_RESULT_TEXT))
        process_events()
        assert places() == with_values and reason_text(rig) == LONG_REASON
        pixels, lines = panel.reason_box.reason_lines()
        assert " ".join(lines) == LONG_REASON  # complete, also with 1 em for each character
        assert pixels >= scaled(NAME_PX, SCREEN_WIDTH)
        # Too long for the box: the end is "...", and the tooltip gives all of it.
        text = f"record 2 analysis (analysis.json): failed: {LONG_REASON * 12}"
        rig.emit(written(2, {}, "failed", text=text))
        process_events()
        assert panel.reason_box.reason_lines()[1][-1].endswith(ELLIPSIS)
        assert LONG_REASON * 12 in panel.reason_box.toolTip()
        assert places() == with_values
        w.history.click(1)  # the values come back with the tiles
        assert panel.number == 1 and panel.tiles_shown and places() == with_values


def test_the_large_message_line_is_one_line_and_is_never_cut(
    app_style: None, tmp_path: Path
) -> None:
    """Review R1: at 1366 x 698 pixels with the style of the app, a message of two lines got
    the height of about one line and a half: its letters were cut. The large line is one line:
    a long text ends with "..." and the tooltip gives all of it."""
    with UiRig(tmp_path) as rig:
        start_live(rig, "driver-tests")
        w = rig.window
        line = w.messages.line
        w.resize(SCREEN_WIDTH, SCREEN_HEIGHT)
        process_events()
        assert (w.width(), w.height()) == (SCREEN_WIDTH, SCREEN_HEIGHT)
        one_line = line.fontMetrics().height()
        without_text = (line.height(), w.messages.geometry())
        rig.emit(out.Message(1, "info", "", "The session started."))
        process_events()
        assert line.shown_text() == line.text() == "The session started."
        assert not line.is_elided() and line.height() >= one_line
        rig.emit(out.Message(2, "error", "analysis", LONG_RESULT_TEXT))
        process_events()
        full = f"analysis: {LONG_RESULT_TEXT}"
        assert line.text() == full and w.messages.entries()[0].endswith(full)
        assert style.LEVEL_COLOURS["error"] in line.styleSheet()
        shown = line.shown_text()
        assert line.is_elided() and shown.endswith(ELLIPSIS) and "\n" not in shown
        assert full.startswith(shown[: -len(ELLIPSIS)])
        assert not line.wordWrap()
        assert line.fontMetrics().horizontalAdvance(shown) <= line.width()
        assert line.height() >= one_line  # not cut
        assert line.height() >= QLabel.sizeHint(line).height()  # what Qt needs for the text
        assert line.toolTip() == full and line.tooltip_text() == full
        # The message area does not change its size with the length of the message.
        assert (line.height(), w.messages.geometry()) == without_text
        # A narrower window: the text is made again for the new width. A lower window: the
        # line keeps the height of one line.
        hint = w.minimumSizeHint()
        w.resize(hint.width(), hint.height())
        process_events()
        narrow = line.shown_text()
        assert len(narrow) < len(shown) and narrow.endswith(ELLIPSIS)
        assert line.height() >= one_line and line.toolTip() == full
        corner = line.mapTo(w, QPoint(line.width(), line.height()))
        assert w.rect().contains(corner - QPoint(1, 1))
        # A message with a line break is one line too.
        rig.emit(out.Message(3, "warning", "core", "first line\nsecond line"))
        process_events()
        assert line.shown_text() == "core: first line second line"
        assert line.toolTip() == "core: first line\nsecond line"
        assert line.height() >= one_line


# ---------------------------------------------------------------- a played session


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The ``ci`` session of the set full-driver at 0.6 m (two shots)."""
    out_dir = tmp_path_factory.mktemp("sets")
    args = ["sets", str(out_dir), "--size", "ci", "--set", "full-driver", "--distance", "0.6"]
    assert synth_main(args) == 0
    (folder,) = (out_dir / "study" / "full-driver" / "0.60m").iterdir()
    return folder


def _wait(proxy: AppProxy, condition: Any, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        proxy.drain()
        process_events()
        if condition():
            return
        time.sleep(0.02)
    pytest.fail("the condition did not become true")


def test_a_played_session_ends_with_the_shot_data_in_the_main_window(
    source: Path, tmp_path: Path
) -> None:
    """The real path: the simulated controller plays a synthetic session, the core writes the
    records, the live analysis writes ``analysis.json``, the core gives ``AnalysisWritten``,
    and the panel of the main window shows the values of the file."""
    qapp()
    options = ui_app.AppOptions(sim=True, play=source, play_every=0.5, data_root=tmp_path)
    assert options.live_analysis
    factory, cleanup = ui_app.make_factory(options)
    sim = factory.sim  # type: ignore[attr-defined]
    sim.server.controller.settings["lockout_ms"] = 100
    proxy = AppProxy(factory, autostart_timer=False)
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    window = MainWindow(proxy, Preferences(), store=store, data_root=tmp_path)
    window.confirm = lambda text: True  # type: ignore[method-assign]
    panel, header = window.shot_panel, window.shot_header
    seen: list[tuple[int | None, bool, str]] = []
    try:
        params = SessionParams("ui-shot-data", tmp_path, players=["Synth"], club="DR")
        assert window.start_with(params, Preferences())
        assert proxy.wait_worker(20.0)
        proxy.drain()
        assert proxy.running, window.messages.entries()
        assert proxy.live_analysis and header.title_label.text() == NO_RECORD_TEXT
        proxy.events.record_completed.connect(
            lambda e: seen.append((panel.number, panel.pending, header.result_label.text()))
        )
        _wait(proxy, lambda: proxy.arm_state is not None and proxy.arm_state.state == "idle")
        sim.server.controller.test_ready()  # simulator only: no arm command
        _wait(proxy, lambda: window.shown_number == 2)
        _wait(proxy, lambda: all(n in window.shot_data for n in (1, 2)))
        _wait(proxy, lambda: not any(e.pending for e in window.shot_data.values()), 60.0)
        # Each record showed "analysis..." when it was complete (the window connected first).
        assert seen == [(1, True, ANALYSIS_RUNS_TEXT), (2, True, ANALYSIS_RUNS_TEXT)]
        shown = {}
        for index, number in ((0, 2), (1, 1)):
            window.history.click(index)
            process_events()
            assert panel.number == number and not panel.pending
            shown[number] = (
                header.result_label.text(),
                header.detail_label.text(),
                panel.texts(),
            )
        assert window.end_session()
        assert proxy.wait_worker(30.0)
        proxy.drain()
        assert proxy.state == "none"
        assert panel.number == 1 and shown[1][2] == panel.texts()  # the values stay
    finally:
        if proxy.state == "running":
            proxy.end_session()
            proxy.wait_worker(30.0)
        QApplication.instance().removeEventFilter(window)  # type: ignore[union-attr]
        window.close()
        window.deleteLater()
        process_events()
        cleanup()
    assert not [ln for ln in sim.server.controller.lines_received if is_arm_command(ln)]
    (folder,) = [p for p in tmp_path.iterdir() if p.is_dir()]
    records = [ref for ref in read_session(folder).records if ref.kind == "shot"]
    assert [ref.number for ref in records] == [1, 2]
    for ref in records:
        obj = json.loads((ref.path / "analysis.json").read_text(encoding="utf-8"))
        assert obj["origin"] == "live" and obj["result"] in ("ok", "partial")
        data = shot_data_from_result(obj, "analysis.json")
        headline, detail, texts = shown[ref.number]
        assert headline == data.headline
        assert detail.startswith("synthetic calibration, ")
        for key in KEYS:
            v = data.value(key)
            assert texts[key][0] == v.text and texts[key][2].endswith(v.second_text), key
            assert not v.has_value or texts[key][3] == ", ".join(v.marks), key
        # The played driver shot has a ball speed, a VLA and an HLA.
        assert all(data.value(k).has_value for k in ("ball_speed_mps", "vla_deg", "hla_deg"))
        assert texts["ball_speed_mps"][1] == "mph" and texts["ball_speed_mps"][2].endswith(" m/s")
