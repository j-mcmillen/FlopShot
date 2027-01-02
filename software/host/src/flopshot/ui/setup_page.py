"""The page "Setup" of the main window (design 10.1, issue #593).

At the left: the list of the steps (``ui/setup_steps.py`` calculates them), the box "Session" and
one line that tells what comes after the steps. At the right: what the cameras see now
(``ui/setup_pictures.py``).

Safety: this module sends no command. A button of a step gives its action to the main window, which
uses the same functions as the menus. No button takes the keyboard focus: Space and Enter push
none of them.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from flopshot.ui import style
from flopshot.ui.fit import (
    ElidedButton,
    ElidedLabel,
    PriorityRow,
    cut_lines,
    text_width,
    wrap_words,
)
from flopshot.ui.hit_state import Symbol
from flopshot.ui.session_box import SessionBox
from flopshot.ui.setup_pictures import CameraPictures
from flopshot.ui.setup_steps import (
    BUTTON_TEXTS,
    DETAILS,
    Step,
    StepKey,
    StepState,
    first_open_step,
)
from flopshot.ui.top_bar import SMALL_WIDTH, draw_symbol, scaled

#: The width of the list, in parts of 100. The pictures have the rest.
LIST_PART = 62
#: A page that is narrower than this shows only the list.
PICTURES_MIN_WIDTH = 900
#: (small, large): the letters (px), the button, and the space between two rows.
TITLE_PX, TEXT_PX = (15, 19), (13, 16)
BUTTON_WIDTH_PX = (170, 220)
#: The space of a button for its border and its style sheet padding, with some reserve.
BUTTON_SPACE_PX = 14
ROW_GAP_PX = 3
COLUMN_GAP_PX = 8
#: The largest height of a row, in parts of its smallest height.
ROW_GROWTH = 1.7

SYMBOLS: dict[StepState, Symbol] = {
    StepState.DONE: "check",
    StepState.TO_DO: "alert",
    StepState.OPTIONAL: "dots",
    StepState.PROBLEM: "cross",
    StepState.NOT_KNOWN: "question",
}
#: The colours of the word and the symbol: light enough for the dark row.
COLOURS = {
    StepState.DONE: "#4cd27a",
    StepState.TO_DO: "#f0a03c",
    StepState.OPTIONAL: "#a4a9b2",
    StepState.PROBLEM: "#ff6a63",
    StepState.NOT_KNOWN: "#a4a9b2",
}
#: The border of the row that the hit state selected.
MARK_COLOUR = "#4f8cf0"
LINK_CSS = (
    "QPushButton { background: transparent; color: #9dc0ff; border: none; padding: 0px 4px; "
    "text-decoration: underline; } QPushButton:hover { color: #ffffff; }"
)
NEXT_TEXT = "When all necessary steps are done: push R, put a ball on the tee, wait for TEE READY."


def _set_px(widget: QWidget, pixels: int, bold: bool) -> None:
    font = widget.font()
    font.setPixelSize(pixels)
    font.setBold(bold)
    widget.setFont(font)


class StepSymbol(QWidget):
    """The symbol of a state. Each state has another shape."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = StepState.NOT_KNOWN
        self.setFixedWidth(24)

    def set_state(self, state: StepState) -> None:
        self.state = state
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt name)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height())
        box = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
        draw_symbol(painter, SYMBOLS[self.state], box, QColor(COLOURS[self.state]))
        painter.end()


class StepText(QWidget):
    """The text of a step: one line, or two lines when the row has the height for them. A text that
    is too long shows its start and "..."; the tooltip of the row gives all of it."""

    MAX_LINES = 2

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._text = ""
        self.lines: list[str] = []
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def text(self) -> str:
        return self._text

    def set_text(self, text: str) -> None:
        if text != self._text:
            self._text = text
            self._fit()
            self.updateGeometry()

    def is_complete(self) -> bool:
        return " ".join(self.lines) == " ".join(self._text.split())

    def _wrapped(self) -> list[str]:
        return wrap_words(self.fontMetrics(), self._text, max(self.width(), 1))

    def _fit(self) -> None:
        fm = self.fontMetrics()
        rows = min(max(self.height() // fm.height(), 1), self.MAX_LINES)
        self.lines = cut_lines(fm, self._wrapped(), rows, self.width())
        self.update()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.updateGeometry()  # another number of lines
        self._fit()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt name)
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._fit()
            self.updateGeometry()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return QSize(0, self.fontMetrics().height())

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        rows = min(max(len(self._wrapped()), 1), self.MAX_LINES)
        return QSize(200, rows * self.fontMetrics().height())

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt name)
        painter = QPainter(self)
        painter.setPen(QColor("#c3c7ce"))
        fm = self.fontMetrics()
        for index, line in enumerate(self.lines):
            painter.drawText(0, index * fm.height() + fm.ascent(), line)
        painter.end()


class StepRow(QFrame):
    """One step: its number, the symbol, the title with the word of the state, its text, and one
    button."""

    pushed = Signal(object, str)  # the ``StepKey`` and the action

    def __init__(self, key: StepKey, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = key
        self.step: Step | None = None
        self.marked = self.next = False
        self.setObjectName("stepRow")
        self.number_label = ElidedLabel()
        self.number_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.number_label.setStyleSheet(f"color: {style.MUTED};")
        self.symbol = StepSymbol()
        self.title_label = ElidedLabel()
        self.state_label = ElidedLabel()
        self.text_label = StepText()
        self.button = ElidedButton("")
        self.button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Space never pushes a button
        self.button.clicked.connect(self._on_button)
        #: The second button, as a small link: the page of the step while the button does more.
        self.details_button = ElidedButton(DETAILS, min_text=DETAILS)
        self.details_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.details_button.setStyleSheet(LINK_CSS)
        self.details_button.clicked.connect(self._on_details)
        self.details_button.hide()
        head = PriorityRow()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(10)
        head.add(self.title_label)
        head.add(self.state_label)
        head.add(self.details_button)
        head.add(QWidget(), priority=9, stretch=1)
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(0)
        texts.addStretch(1)
        texts.addLayout(head)
        texts.addWidget(self.text_label)
        texts.addStretch(1)
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 2, 8, 2)
        row.setSpacing(10)
        row.addWidget(self.number_label)
        row.addWidget(self.symbol)
        row.addLayout(texts, 1)
        row.addWidget(self.button)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.set_window_width(SMALL_WIDTH)

    def _on_button(self) -> None:
        if self.step is not None and self.step.action:
            self.pushed.emit(self.key, self.step.action)

    def _on_details(self) -> None:
        if self.step is not None and self.step.details:
            self.pushed.emit(self.key, self.step.details)

    def set_window_width(self, width: int) -> None:
        title, text = scaled(TITLE_PX, width), scaled(TEXT_PX, width)
        _set_px(self.details_button, text, False)
        # Not higher than the title: each row keeps its height.
        self.details_button.setMaximumHeight(self.title_label.fontMetrics().height())
        _set_px(self.number_label, title, True)
        self.number_label.setFixedWidth(title + 4)
        _set_px(self.title_label, title, True)
        _set_px(self.state_label, text, True)
        _set_px(self.text_label, text, False)
        _set_px(self.button, text, True)
        self.symbol.setFixedWidth(round(title * 1.5))
        # The same width in each row, and wide enough for each text: also with wide fonts.
        fm = self.button.fontMetrics()
        widest = max(text_width(fm, text) for text in BUTTON_TEXTS) + BUTTON_SPACE_PX
        self.button.setFixedWidth(max(scaled(BUTTON_WIDTH_PX, width), widest))
        lines = self.title_label.fontMetrics().height() + self.text_label.fontMetrics().height()
        self.setMinimumHeight(lines + 6)
        self.setMaximumHeight(round((lines + 6) * ROW_GROWTH))

    def show_step(self, step: Step, *, marked: bool, is_next: bool) -> None:
        if (step, marked, is_next) == (self.step, self.marked, self.next):
            return
        self.step, self.marked, self.next = step, marked, is_next
        self.number_label.setText(str(step.number))
        self.symbol.set_state(step.state)
        self.title_label.setText(step.title)
        self.state_label.setText(step.state_word)
        self.state_label.setStyleSheet(f"color: {COLOURS[step.state]};")
        self.text_label.set_text(step.text)
        self.setToolTip(step.text)
        self.setAccessibleName(f"{step.number}. {step.title}: {step.state_word}. {step.text}")
        self.button.setText(step.button)
        self.button.setToolTip(step.tip)
        self.button.setVisible(bool(step.button))
        self.details_button.setText(step.details_text)
        self.details_button.setToolTip(step.details_tip)
        self.details_button.setVisible(bool(step.details))
        self.button.setStyleSheet(
            style.button_css(style.MISSED, style.BACKGROUND, 3)
            if is_next
            else style.button_css(style.NEUTRAL, style.TEXT, 3)
        )
        border = MARK_COLOUR if marked else style.MISSED if is_next else style.PANEL
        pixels = 3 if marked else 1
        background = "#2a3346" if marked else style.PANEL
        self.setStyleSheet(
            f"#stepRow {{ background-color: {background}; border: {pixels}px solid {border}; "
            "border-radius: 6px; }"
        )


class SetupPage(QWidget):
    """The page. ``action_requested`` gives the action of a pushed button to the main window."""

    action_requested = Signal(object, str)  # the ``StepKey`` and the action

    def __init__(self, proxy: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.steps: tuple[Step, ...] = ()
        #: The step that the button of the hit state selected.
        self.marked: StepKey | None = None
        self.rows = {key: StepRow(key) for key in StepKey}
        self.session_box = SessionBox()
        self.next_label = ElidedLabel(NEXT_TEXT)
        self.next_label.setStyleSheet("color: #c3c7ce;")
        content = QWidget()
        lines = QVBoxLayout(content)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(ROW_GAP_PX)
        for row in self.rows.values():
            row.pushed.connect(self.action_requested)
            lines.addWidget(row)
        lines.addWidget(self.session_box)
        lines.addWidget(self.next_label)
        lines.addStretch(0)
        #: The list scrolls in a very low window: the page never makes the window higher.
        self.scroll = QScrollArea()
        self.scroll.setWidget(content)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pictures = CameraPictures(proxy)
        self.columns = columns = QGridLayout(self)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setHorizontalSpacing(COLUMN_GAP_PX)
        columns.addWidget(self.scroll, 0, 0)
        columns.addWidget(self.pictures, 0, 1)
        columns.setColumnStretch(0, LIST_PART)
        self._width = 0

    def show_steps(self, steps: tuple[Step, ...]) -> None:
        self.steps = steps
        following = first_open_step(steps)
        for step in steps:
            self.rows[step.key].show_step(
                step, marked=step.key is self.marked, is_next=step is following
            )

    def mark(self, key: StepKey | None) -> None:
        """Mark a row (the button of the hit state), or no row."""
        self.marked = key
        self.show_steps(self.steps)
        if key is not None:
            self.scroll.ensureWidgetVisible(self.rows[key])

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        """Small: the page Play sets the minimum size of the window."""
        return QSize(500, 150)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        width = self.window().width()
        pictures = self.width() >= PICTURES_MIN_WIDTH
        self.pictures.setVisible(pictures)
        # Without the pictures, the list gets all the width.
        self.columns.setColumnStretch(1, 100 - LIST_PART if pictures else 0)
        self.columns.setHorizontalSpacing(COLUMN_GAP_PX if pictures else 0)
        if width != self._width:
            self._width = width
            for row in self.rows.values():
                row.set_window_width(width)
            _set_px(self.next_label, scaled(TEXT_PX, width), False)
