"""The values of the page "Camera calibration": the board with its measured sizes, the expected
camera spacing, the height of the cameras above the mat, the mode of the pictures, the time of a
pose, and the optics (issues #630, #637, #658, #665 and #679).

The app keeps the board, the camera spacing, the height and the optics with their two marks
(``ui/board_settings.py``, issue #616); the page "Focus of the lenses" uses the board too. Another
file is another board: its measured sizes start at "as the file" again, and the other kept values
stay. The focus step removes the mark "Focus locked" when its light is on (``unlock_focus``): the
user possibly turned a lens, and must set the mark again. The mode, the time of a pose and the
uncertainty apply until the app ends. Nothing here sends a command.

``SpacingOffer`` shows the camera spacing that a calibration measured, with a button that puts it
into the field. The app never does this by itself: a wrong size of the board gives the same sign.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from flopshot.calibration.board import BoardSpec
from flopshot.core.board_capture import POSE_MAX_S, POSE_MIN_S
from flopshot.ui import style
from flopshot.ui.board_mode import STILL, ModeChoice
from flopshot.ui.board_settings import (
    HEIGHT_MAX_MM,
    HEIGHT_MIN_MM,
    SPACING_MAX_MM,
    SPACING_MIN_MM,
    SPACING_MM,
    BoardValues,
    KeptBoard,
    OpticsValues,
    load_board_values,
    load_height_mm,
    load_optics,
    load_spacing_mm,
    save_board_values,
    save_height_mm,
    save_optics,
    save_spacing_mm,
    valid_height_mm,
)
from flopshot.ui.setting_editors import prepare_editor, set_css, text_label
from flopshot.ui.step_page import Card, push_button

log = logging.getLogger(__name__)

BOARD_TIP = (
    "The file of the printed board. For the board of the repository: "
    "hardware/calibration-target/board.json"
)
SIZE_TIP = "Measure the printed board. The scale of each ball speed comes from this size."
SPACING_TIP = (
    f"The distance between the two cameras of your unit: {SPACING_MM:.0f} mm, or 350 mm for "
    "enclosure version 2. The app refuses a calibration that differs from it by more than 2 %."
)
HEIGHT_TIP = (
    f"Measure from the mat to the middle of the lenses: {HEIGHT_MIN_MM:.0f} mm to "
    f"{HEIGHT_MAX_MM:.0f} mm. The app then does not ask for the parts of the picture below the "
    "mat. 0: not known, the app asks for all the picture."
)
NOT_KNOWN = "not known"
HEIGHT_TEXT = (
    "Cameras above the mat: {value:.0f} mm is not used. Permitted: "
    f'{HEIGHT_MIN_MM:.0f} mm to {HEIGHT_MAX_MM:.0f} mm, or 0 for not known. The app uses "not '
    'known" now.'
)
AS_FILE = "as the file"
#: ``SpacingOffer``.
MEASURED_TEXT = (
    "This calibration measured {measured:.1f} mm between the cameras. The field Camera spacing has "
    "{expected:.1f} mm."
)
CHECK_BOARD_TEXT = (
    "Use the measured value only if the sizes of the board are correct: a wrong size gives the "
    "same difference, and wrong ball speeds."
)
TAKEN_TEXT = "The field Camera spacing has the measured value now: {measured:.1f} mm."
OPTICS = (
    ("Provisional (no IR filters or focus not locked)", "provisional"),
    ("Final (IR filters installed, focus locked)", "final"),
)
OPTICS_TEXT = "A final calibration needs the IR filters installed and the focus locked."
UNLOCKED_TEXT = (
    'The focus step was in use. Lock the focus of the two lenses, then select "Focus locked" again.'
)
HOW_TEXT = (
    "The display tells when to HOLD STILL (two short flash sequences) and when to MOVE. No key is "
    "necessary. Show the board to the two cameras at 0.35 m to 0.8 m: in each corner of the "
    "pictures that the mat permits, and tilted by 20 degrees or more up, down, left and right. The "
    "app stops when the pictures are enough, and calculates. An arm time of 300 s is "
    "sufficient for approximately 35 poses of 8 s."
)


@dataclass(frozen=True, slots=True)
class CaptureValues:
    """The values of ``StartBoardCapture``."""

    board: BoardSpec
    optics: str = "provisional"
    optics_note: str = ""
    pose_s: float = POSE_MIN_S
    uncertainty: bool = True
    trigger: str = STILL
    camera_spacing_m: float = SPACING_MM / 1000.0
    #: 0: not known.
    camera_height_m: float = 0.0


def board_folder() -> str:
    """The folder of the printed calibration target, when the app runs from the repository."""
    parents = Path(__file__).resolve().parents
    folder = parents[5] / "hardware" / "calibration-target" if len(parents) > 5 else None
    return str(folder) if folder is not None and folder.is_dir() else ""


def measured_spacing_mm(result: Any) -> float | None:
    """The camera spacing that a calibration measured, as the field shows it. None: it has none, or
    the calibration is refused for another reason, thus its numbers are not reliable."""
    if result is None or result.stereo is None:
        return None
    if any(reason.code != "baseline" for reason in result.refusals()):
        return None
    spacing = round(result.stereo.baseline_m * 1000.0, 1)
    return spacing if SPACING_MIN_MM <= spacing <= SPACING_MAX_MM else None


class ValuesCard(Card):
    """The values (module text)."""

    changed = Signal()

    def __init__(self, store: Any) -> None:
        super().__init__("Board, time and optics")
        self.store = store
        self.kept = KeptBoard(store)
        values = load_board_values(store)
        self.board_edit = QLineEdit(values.path)
        self.board_edit.setPlaceholderText("the file board.json of your board")
        self.board_edit.setToolTip(BOARD_TIP)
        self.browse_button = push_button("Browse...", BOARD_TIP)
        self.browse_button.clicked.connect(self._browse)
        self.square_spin = self._spin(0.0, 200.0, 3, values.square_mm, SIZE_TIP)
        self.marker_spin = self._spin(0.0, 200.0, 3, values.marker_mm, SIZE_TIP)
        for spin in (self.square_spin, self.marker_spin):
            spin.setSpecialValueText(AS_FILE)
        self.spacing_spin = self._spin(
            SPACING_MIN_MM, SPACING_MAX_MM, 1, load_spacing_mm(store), SPACING_TIP
        )
        self.height_spin = self._spin(0.0, HEIGHT_MAX_MM, 0, load_height_mm(store), HEIGHT_TIP)
        self.height_spin.setSpecialValueText(NOT_KNOWN)
        tip = (
            "By the time: the time from one pose to the next one, 8 s to 30 s. The other mode uses "
            "it only after a fault of the live view."
        )
        self.pose_spin = self._spin(POSE_MIN_S, POSE_MAX_S, 1, POSE_MIN_S, tip)
        self.pose_spin.setSingleStep(0.5)
        self.mode = ModeChoice()
        self.mode.changed.connect(self.changed)
        self.optics_combo = QComboBox()
        for text, state in OPTICS:
            self.optics_combo.addItem(text, state)
        prepare_editor(self.optics_combo)
        # Not the length of its longest text: this was the width of the right part of the page, and
        # the card with the warnings and the buttons was too narrow (Windows, #640).
        self.optics_combo.setMinimumContentsLength(12)
        self.filters_check = QCheckBox("IR filters installed")
        self.focus_check = QCheckBox("Focus locked")
        optics = load_optics(store)
        #: The optics are those of before, and the user did not change them since the start of the
        #: app: a folder of pictures uses its own optics then, as for ``is_kept``.
        self.optics_kept = optics is not None
        if optics is not None:
            self.optics_combo.setCurrentIndex(self.optics_combo.findData(optics.state))
            self.filters_check.setChecked(optics.filters)
            self.focus_check.setChecked(optics.focus)
        self.uncertainty_check = QCheckBox("Calculate the uncertainty (slower)")
        self.uncertainty_check.setChecked(True)
        for check in (self.filters_check, self.focus_check, self.uncertainty_check):
            check.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        #: A problem to store the values, a height that is not permitted, or a mark that the focus
        #: step removed.
        self.message = text_label(colour=style.LEVEL_COLOURS["error"], name="values_message")
        self.message.hide()
        self._height_problem = ""  # until the next change of the height
        self._focus_note = ""  # until the user sets the mark again
        self.how_label = text_label(HOW_TEXT, name="values_how")

        #: The fields have the values of before, and the user did not change them since the start of
        #: the app: a folder of pictures uses its own board then.
        self.is_kept = bool(values.path)
        self._file = values.path  # the file that the measured sizes are for
        self.board_edit.textEdited.connect(self._edited)
        self.board_edit.editingFinished.connect(self.commit)
        for spin in (self.square_spin, self.marker_spin):
            spin.valueChanged.connect(self._size_changed)
        self.spacing_spin.valueChanged.connect(lambda *_: self.commit())
        self.height_spin.valueChanged.connect(self._height_changed)
        self.optics_combo.currentIndexChanged.connect(self._optics_changed)
        for check in (self.filters_check, self.focus_check):
            check.toggled.connect(self._optics_changed)
        self._show_optics()

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(5)
        file_row = QHBoxLayout()
        file_row.addWidget(self.board_edit, 1)
        file_row.addWidget(self.browse_button)
        rows: tuple[tuple[str, Any], ...] = (
            ("Board", file_row),
            ("Measured square (mm)", self.square_spin),
            ("Measured marker (mm)", self.marker_spin),
            ("Camera spacing (mm)", self.spacing_spin),
            ("Cameras above the mat (mm)", self.height_spin),
            ("Take each picture", self.mode),
            ("Time for each pose (s)", self.pose_spin),
            ("Optics", self.optics_combo),
        )
        for row, (text, editor) in enumerate(rows):
            grid.addWidget(text_label(text), row, 0)
            if isinstance(editor, QWidget):
                grid.addWidget(editor, row, 1)
            else:
                grid.addLayout(editor, row, 1)
        checks = QHBoxLayout()
        checks.addWidget(self.filters_check)
        checks.addWidget(self.focus_check)
        checks.addStretch(1)
        grid.addLayout(checks, len(rows), 1)
        grid.addWidget(self.uncertainty_check, len(rows) + 1, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 2)
        self.rows.addLayout(grid)
        self.rows.addWidget(self.message)
        self.rows.addWidget(self.how_label)

    def _spin(self, low: float, high: float, decimals: int, value: float, tip: str) -> Any:
        spin = QDoubleSpinBox()
        spin.setRange(low, high)
        spin.setDecimals(decimals)
        spin.setValue(value)
        spin.setToolTip(tip)
        prepare_editor(spin)
        return spin

    # ------------------------------------------------------------------ the board

    def _browse(self) -> None:
        picked, _ = QFileDialog.getOpenFileName(
            self, "Select board.json", board_folder(), "Board (board.json *.json)"
        )
        if picked:
            self.board_edit.setText(picked)
            self._edited()
            self.commit()

    def _edited(self, *_: Any) -> None:
        """The user changed a value of the board: the values are for all the functions now."""
        self.is_kept = False

    def _size_changed(self, *_: Any) -> None:
        self._edited()
        self.commit()  # the list beside the button shows the sizes that the click sends

    def commit(self) -> None:
        """The user completed a value: the app keeps it."""
        path = self.board_edit.text().strip()
        before, self._file = self._file, path
        if before and path != before:
            self.square_spin.setValue(0.0)  # another board: its measured sizes are not known
            self.marker_spin.setValue(0.0)
        self._keep(
            lambda: save_board_values(self.store, self.board_values()),
            lambda: save_spacing_mm(self.store, self.spacing_mm()),
            lambda: save_height_mm(self.store, self.height_mm()),
        )
        self.changed.emit()

    def _keep(self, *saves: Callable[[], None]) -> None:
        """Store values, and show the messages of the card."""
        problem = ""
        try:
            for save in saves:
                save()
        except Exception as exc:  # the calibration continues
            log.exception("the values of the calibration")
            problem = f"The app did not keep the values: {exc}"
        text = "\n".join(x for x in (problem, self._height_problem, self._focus_note) if x)
        self.message.setText(text)
        self.message.setVisible(bool(text))

    def board_values(self) -> BoardValues:
        return BoardValues(
            self.board_edit.text().strip(), self.square_spin.value(), self.marker_spin.value()
        )

    def spacing_mm(self) -> float:
        """The expected distance between the cameras."""
        return round(self.spacing_spin.value(), 1)

    def spacing_m(self) -> float:
        return self.spacing_mm() / 1000.0

    def _height_changed(self, *_: Any) -> None:
        value = self.height_spin.value()
        bad = value > 0 and not self.height_mm()
        self._height_problem = HEIGHT_TEXT.format(value=value) if bad else ""
        self.commit()

    def height_mm(self) -> float:
        """The height of the cameras above the mat. 0: not known, also for a value that is too
        small."""
        return valid_height_mm(self.height_spin.value())

    def height_m(self) -> float:
        return self.height_mm() / 1000.0

    def keep_file(self, keep: bool) -> None:
        """While the core has pictures of this board, only the sizes, the camera spacing and
        the height of the cameras can change: the core refuses a board with another layout, and the
        window of "Browse..." would end the step."""
        self.board_edit.setEnabled(not keep)
        self.browse_button.setEnabled(not keep)
        self.how_label.setVisible(not keep)

    # ------------------------------------------------------------------ the optics

    def _optics_changed(self, *_: Any) -> None:
        """The user changed the optics."""
        self.optics_kept = False
        if self.focus_check.isChecked():
            self._focus_note = ""
        self._keep_optics()

    def unlock_focus(self) -> None:
        """The light of the focus step is on: the mark "Focus locked" is not proved any more, also
        after a new start of the app. The user sets it again."""
        if self.focus_check.isChecked():
            self.focus_check.blockSignals(True)  # not a change of the user
            self.focus_check.setChecked(False)
            self.focus_check.blockSignals(False)
            self._focus_note = UNLOCKED_TEXT
            self._keep_optics()

    def _keep_optics(self) -> None:
        values = OpticsValues(
            str(self.optics_combo.currentData()),
            self.filters_check.isChecked(),
            self.focus_check.isChecked(),
        )
        self._keep(lambda: save_optics(self.store, values))
        self._show_optics()
        self.changed.emit()

    def _show_optics(self) -> None:
        problem = bool(self.optics_problem())
        set_css(self.optics_combo, f"color: {style.WARNING};" if problem else "")

    def optics(self) -> tuple[str, str]:
        """The state of the optics, and its note."""
        filters, focus = self.filters_check.isChecked(), self.focus_check.isChecked()
        note = ", ".join(
            [
                "filters installed" if filters else "no IR filters",
                "focus locked" if focus else "focus not locked",
            ]
        )
        return str(self.optics_combo.currentData()), note

    def optics_problem(self) -> str:
        checks = self.filters_check.isChecked() and self.focus_check.isChecked()
        final = self.optics_combo.currentData() == "final"
        return OPTICS_TEXT if final and not checks else ""

    # ------------------------------------------------------------------ the click

    def complete(self) -> None:
        """Before a click uses the camera spacing and the height: a number that is not
        complete gets the last value that was, thus the field shows the value that the click
        uses."""
        self.spacing_spin.interpretText()
        self.height_spin.interpretText()
        if self.height_spin.value() > 0 and not self.height_mm():
            problem = self._height_problem
            self.height_spin.setValue(0.0)  # it shows what the click uses: not known
            self._height_problem = problem  # the text that tells why stays
            self.commit()

    def take_board(self) -> BoardSpec | None:
        """The board with its sizes for a click, or None: it is not valid."""
        self.complete()
        self.commit()
        self.kept.look()
        return self.kept.board

    def take(self) -> CaptureValues | None:
        """The values for a click, also of a field that still has the focus. None: the board or the
        optics are not valid, and the list of the page tells it."""
        board = self.take_board()
        if board is None or self.optics_problem():
            return None
        state, note = self.optics()
        return CaptureValues(
            board,
            state,
            note,
            float(self.pose_spin.value()),
            self.uncertainty_check.isChecked(),
            self.mode.trigger,
            self.spacing_m(),
            self.height_m(),
        )


class SpacingOffer(QWidget):
    """The camera spacing that a calibration measured, and the button that uses it (module text).
    It shows only while the field has another value, or to tell what is next after a refusal.

    The measured value is for the board of its calculation. After a change of the board or of its
    sizes it is wrong, and the offer does not show."""

    def __init__(self, values: ValuesCard) -> None:
        super().__init__()
        self.values = values
        self._result: Any = None
        self._again = ""
        self._last: Any = None  # the last result that is not None, and the board of the page then
        self._board = values.board_values()
        self.text = text_label(name="spacing_offer")
        self.button = push_button("Use the measured spacing", "It changes the field Camera spacing")
        self.button.clicked.connect(self._use)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        layout.addWidget(self.text)
        layout.addWidget(self.button)
        values.changed.connect(self._show)
        self._show()

    def show_result(self, result: Any, again: str = "") -> None:
        """``result``: a ``CalibrationResult``, or None. ``again``: the button that calculates with
        the same pictures, or "": there is none."""
        self._result, self._again = result, again
        if result is not None and result is not self._last:
            self._last, self._board = result, self.values.board_values()
        self._show()

    def _show(self) -> None:
        measured, expected = measured_spacing_mm(self._result), self.values.spacing_mm()
        if self.values.board_values() != self._board:
            measured = None
        refused = measured is not None and self._result.refused
        other = measured is not None and measured != expected
        text = ""
        if other:
            text = MEASURED_TEXT.format(measured=measured, expected=expected)
            text += f" {CHECK_BOARD_TEXT}"
            self.button.setText(f"Use {measured:.1f} mm")
        elif refused and self._again:
            text = f'{TAKEN_TEXT.format(measured=measured)} Push "{self._again}".'
        self.text.setText(text)
        self.button.setVisible(other)
        self.setVisible(bool(text))

    def _use(self) -> None:
        measured = measured_spacing_mm(self._result)
        if measured is not None:
            self.values.spacing_spin.setValue(measured)
