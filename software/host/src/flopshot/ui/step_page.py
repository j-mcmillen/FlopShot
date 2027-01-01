"""The frame of a page of one setup step (design 10.1, issue #613).

A step page is a detail view of the page Setup: "Setup › Connection   Step 1 of 8", and at the right
the button "Back to Setup". The main window shows it in the place of the list of the steps. The tab
Setup and Ctrl+2 show the list again.

The body scrolls: a page never makes the window higher or wider. The buttons take no keyboard focus.
``control_in`` is the rule of the keys for a page with controls: while a control of the page has the
focus, only Esc operates (design 11).
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QFrame, QLabel, QScrollArea, QVBoxLayout, QWidget

from flopshot.ui import style
from flopshot.ui.fit import ElidedButton, ElidedLabel, PriorityRow
from flopshot.ui.setting_editors import set_css, text_label
from flopshot.ui.setup_steps import TITLES, StepKey, StepState
from flopshot.ui.top_bar import scaled

#: (small, large): the letters (px).
TITLE_PX, TEXT_PX, CARD_PX = (17, 21), (13, 16), (15, 19)
BACK_TEXT = "Back to Setup"


def set_px(widget: QWidget, pixels: int, bold: bool) -> None:
    """The letters of a widget. Nothing for the letters that it has from here already: Qt calculates
    the style and the layout again each time. ``font().bold()`` cannot tell it, because it is also
    true from a style sheet."""
    font = widget.font()
    if getattr(widget, "_px", None) == (pixels, bold) and font.pixelSize() == pixels:
        return
    font.setPixelSize(pixels)
    font.setBold(bold)
    widget.setFont(font)
    widget._px = (pixels, bold)  # type: ignore[attr-defined]


def control_in(page: QWidget, widget: QWidget | None) -> QWidget | None:
    """``widget`` if it is a control of the page, else None. Each widget inside the page counts, of
    any kind. An open list is a window of its own: it counts as its choice."""
    while widget is not None and widget.window().windowType() == Qt.WindowType.Popup:
        widget = widget.window().parentWidget()
    if widget is None or widget is page or not page.isAncestorOf(widget):
        return None
    return widget


def push_button(text: str, tip: str = "", *, min_text: str = "") -> ElidedButton:
    """A button that takes no keyboard focus: Space and Enter do not push it."""
    button = ElidedButton(text, min_text=min_text or text[:8])
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    button.setToolTip(tip)
    button.setMinimumHeight(30)
    return button


class Card(QFrame):
    """A part of a step page: a title, the word of its state, and its rows."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.setObjectName("stepCard")
        self.setStyleSheet(f"#stepCard {{ background-color: {style.PANEL}; border-radius: 6px; }}")
        self.title_label = ElidedLabel(title)
        self.word_label = ElidedLabel()
        self.head = PriorityRow()
        self.head.setContentsMargins(0, 0, 0, 0)
        self.head.setSpacing(10)
        self.head.add(self.title_label)
        self.head.add(self.word_label)
        self.head.add(QWidget(), priority=9, stretch=1)
        self.rows = QVBoxLayout(self)
        self.rows.setContentsMargins(12, 8, 12, 8)
        self.rows.setSpacing(5)
        self.rows.addLayout(self.head)

    def show_word(self, word: str, colour: str) -> None:
        """The text tells the state: the colour does not do it alone."""
        self.word_label.setText(word)
        set_css(self.word_label, f"color: {colour};")

    def set_window_width(self, width: int) -> None:
        set_px(self.title_label, scaled(CARD_PX, width), True)
        set_px(self.word_label, scaled(TEXT_PX, width), True)


class StepPage(QWidget):
    """One step. ``body`` is the layout for the parts of the page."""

    back_requested = Signal()
    action_requested = Signal(object, str)  # as ``SetupPage.action_requested``

    def __init__(self, key: StepKey, intro: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = key
        number = list(StepKey).index(key) + 1
        self.path_label = ElidedLabel("Setup \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} ")
        self.path_label.setStyleSheet("color: #a4a9b2;")
        self.title_label = ElidedLabel(TITLES[key], min_text=TITLES[key])
        self.number_label = ElidedLabel(f"Step {number} of {len(StepKey)}")
        self.number_label.setStyleSheet("color: #a4a9b2;")
        self.back_button = push_button(
            BACK_TEXT, "Show the list of the steps (key Ctrl+2)", min_text="Back"
        )
        self.back_button.clicked.connect(self.back_requested)
        head = PriorityRow()
        head.setContentsMargins(4, 0, 4, 0)
        head.setSpacing(8)
        head.add(self.path_label, priority=2)
        head.add(self.title_label)
        head.add(self.number_label, priority=3)
        head.add(QWidget(), priority=9, stretch=1)
        head.add(self.back_button)
        self.intro_label = text_label(intro, "#c3c7ce")
        self.content = QWidget()
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(4, 0, 8, 4)
        self.body.setSpacing(6)
        self.body.addWidget(self.intro_label)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.content)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.lines = QVBoxLayout(self)
        self.lines.setContentsMargins(0, 0, 0, 0)
        self.lines.setSpacing(4)
        self.lines.addLayout(head)
        self.lines.addWidget(self.scroll, 1)
        self._width = 0

    def ask_main_window(self, action: str) -> None:
        """Give an action to the main window: the path of the buttons of the list."""
        self.action_requested.emit(self.key, action)

    def control_of(self, widget: QWidget | None) -> QWidget | None:
        return control_in(self, widget)

    # ------------------------------------------------------------------ size

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        """Small: the page Play sets the minimum size of the window."""
        return QSize(500, 150)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 (Qt name)
        """No: wrapped texts must not make the top bar with Stop lower. The body scrolls."""
        return False

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        width = self.window().width()
        if width != self._width:
            self._width = width
            self.set_window_width(width)

    def set_window_width(self, width: int) -> None:
        title, text = scaled(TITLE_PX, width), scaled(TEXT_PX, width)
        # Each label: with the style sheet of the app, a label does not take the font of its parent.
        for label in self.content.findChildren(QLabel):
            set_px(label, text, label.font().bold())
        set_px(self.path_label, title, False)
        set_px(self.title_label, title, True)
        set_px(self.number_label, text, False)
        set_px(self.back_button, text, True)
        for card in self.findChildren(Card):
            card.set_window_width(width)


#: The colours of the words of a state (``setup_page.COLOURS`` has the same ones).
STATE_COLOURS = {
    StepState.DONE: "#4cd27a",
    StepState.TO_DO: "#f0a03c",
    StepState.PROBLEM: "#ff6a63",
    StepState.NOT_KNOWN: "#a4a9b2",
}
