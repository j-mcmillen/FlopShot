"""The page frame of the main window (design 10.1, issue #593): the tab bar and the pages.

The window has three pages: ``Play`` (the shots), ``Setup`` (the list of the steps and the counts
of the session) and ``Settings`` (issue #599). The top bar with the hit
state, the arm state, Ready and Stop is above the tab bar. It is one widget outside the pages: it is
the same on each page.

Safety: a change of the page is only a change of the view. It sends no command: no arm, no stop,
no trigger, no user activity. The parts of the tab bar take no keyboard focus: Space and Enter
push none of them.
"""

from __future__ import annotations

from enum import IntEnum

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import QFrame, QMenu, QSizePolicy, QWidget

from flopshot.ui import style
from flopshot.ui.fit import ElidedButton, ElidedLabel, PriorityRow
from flopshot.ui.keys import Action
from flopshot.ui.status import mode_text
from flopshot.ui.top_bar import SMALL_WIDTH, scaled

#: (small, large): the height of the tab bar and its letters (px).
TAB_BAR_PX = (30, 40)
#: The height in a window that is lower than these heights (px): the shot data and the history need
#: the height more.
LOW_WINDOWS = ((850, 26), (960, 30))
TAB_TEXT_PX = (15, 20)
INFO_TEXT_PX = (13, 16)
#: The line below the tab of the page on show.
LINE_PX = 4
ACTIVE_LINE = "#4f8cf0"
CHANGES_COLOUR = "#2f62b8"
NO_SESSION_NAME = "No session"
#: The start of the session name that also shows at the minimum width.
NAME_MIN_CHARS = 8


class Page(IntEnum):
    """The pages. The values are the positions in the stack."""

    PLAY = 0
    SETUP = 1
    SETTINGS = 2


PAGE_TITLES = {Page.PLAY: "Play", Page.SETUP: "Setup", Page.SETTINGS: "Settings"}
PAGE_KEYS = {Page.PLAY: "Ctrl+1", Page.SETUP: "Ctrl+2", Page.SETTINGS: "Ctrl+3"}
PAGE_OF_ACTION = {
    Action.PAGE_PLAY: Page.PLAY,
    Action.PAGE_SETUP: Page.SETUP,
    Action.PAGE_SETTINGS: Page.SETTINGS,
}
#: The keys that operate on the pages Setup and Settings. R and Esc operate on each page. M
#: operates too: it makes a new record and changes none, and the controller keeps the radar data
#: of a hit only for some seconds. The other keys change the labels or the reference data of a
#: record, or the club, the ball and the player of the next shots: the user must see the page Play
#: for that. While a field has the focus, only Esc operates (the main window).
SETUP_ACTIONS = frozenset({Action.READY, Action.STOP, Action.MISSED, *PAGE_OF_ACTION})
PLAY_ONLY_TEXT = "This key operates only on the page Play. Push Ctrl+1 to go to it."


def _set_px(widget: QWidget, pixels: int, bold: bool) -> None:
    font = widget.font()
    font.setPixelSize(pixels)
    font.setBold(bold)
    widget.setFont(font)


def _mark_css(colour: str, ink: str) -> str:
    return (
        f"QPushButton {{ background-color: {colour}; color: {ink}; border: none; "
        "border-radius: 8px; padding: 1px 9px; }"
    )


class TabButton(ElidedButton):
    """One tab: a flat text with a line below it while its page shows."""

    def __init__(self, page: Page, parent: QWidget | None = None) -> None:
        title = PAGE_TITLES[page]
        super().__init__(title, parent, min_text=title)
        self.page = page
        self.active = False
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Space never pushes a button
        self.setToolTip(f"Show the page {title} (key {PAGE_KEYS[page]})")
        self.set_active(False)

    def set_active(self, active: bool) -> None:
        self.active = active
        colour = "#ffffff" if active else "#a4a9b2"
        self.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {colour}; border: none; "
            f"padding: 0px 10px {LINE_PX}px 10px; }}"
            "QPushButton:hover { color: #ffffff; }"
        )
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt name)
        super().paintEvent(event)
        if self.active:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(ACTIVE_LINE))
            line = QRectF(4, self.height() - LINE_PX, self.width() - 8, LINE_PX)
            painter.drawRoundedRect(line, 2, 2)
            painter.end()


class TabBar(QFrame):
    """``Play`` | ``Setup`` with its mark | ``Settings`` with its mark; at the right the session,
    its mode and a menu."""

    page_requested = Signal(int)  # a ``Page``

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("tabBar")
        self.setStyleSheet(
            f"#tabBar {{ background-color: {style.PANEL}; border-bottom: 1px solid #343842; }}"
        )
        self.tabs = {page: TabButton(page) for page in Page}
        for page, tab in self.tabs.items():
            tab.clicked.connect(lambda _=False, p=page: self.page_requested.emit(int(p)))
        #: The mark of the page Setup: a click on it shows the page.
        self.mark_button = ElidedButton("", min_text="")
        self.mark_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.mark_button.clicked.connect(lambda: self.page_requested.emit(int(Page.SETUP)))
        self.mark_button.hide()
        self._mark: tuple[str, str, str] | None = None  # what the mark shows
        #: The mark of the page Settings: the number of the changes that are not applied.
        self.changes_button = ElidedButton("", min_text="")
        self.changes_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.changes_button.clicked.connect(lambda: self.page_requested.emit(int(Page.SETTINGS)))
        self.changes_button.setStyleSheet(_mark_css(CHANGES_COLOUR, "#ffffff"))
        self.changes_button.hide()
        self.name_label = ElidedLabel()
        self.name_label.setMaximumWidth(420)
        self.mode_label = ElidedLabel(min_text="")
        self.mode_label.setStyleSheet("color: #c3c7ce;")
        self.session_button = ElidedButton("Session", min_text="Session")
        self.session_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.session_button.setToolTip("Start or end a session, or change its mode")
        row = PriorityRow(self)
        row.setContentsMargins(4, 0, 4, 0)
        row.setSpacing(8)
        row.add(self.tabs[Page.PLAY])
        row.add(self.tabs[Page.SETUP])
        row.add(self.mark_button)
        row.add(self.tabs[Page.SETTINGS])
        row.add(self.changes_button)
        row.add(QWidget(), priority=9, stretch=1)
        row.add(self.name_label, priority=1)
        row.add(self.mode_label, priority=2)
        row.add(self.session_button)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._size = (0, 0)
        self.show_page(Page.PLAY)
        self.show_session("", None)
        self.set_window_size(SMALL_WIDTH, 768)

    def set_menu(self, menu: QMenu) -> None:
        """The menu of the button "Session". Its owner is the main window: Esc in the open menu
        sends Stop, as in the menu bar (ui/stop_path.py)."""
        self.session_button.setMenu(menu)

    def show_page(self, page: Page) -> None:
        for key, tab in self.tabs.items():
            tab.set_active(key is page)

    def show_mark(self, text: str, colour: str, tooltip: str) -> None:
        """The mark of the page Setup. Its text tells the state: the colour does not do it
        alone."""
        if (text, colour, tooltip) == self._mark:
            return  # each event of the core comes here: no new layout with no change
        self._mark = (text, colour, tooltip)
        self.mark_button.min_text = text
        self.mark_button.setText(text)
        self.mark_button.setToolTip(tooltip)
        self.mark_button.setAccessibleName(f"Setup: {text}")
        ink = style.BACKGROUND if colour in (style.WARNING, style.MISSED) else "#ffffff"
        self.mark_button.setStyleSheet(_mark_css(colour, ink))
        self.mark_button.setVisible(bool(text))

    def show_changes(self, count: int) -> None:
        """The mark of the page Settings. The number is the text: the colour does not tell it
        alone."""
        text = f"{count} to apply" if count else ""
        self.changes_button.min_text = text
        self.changes_button.setText(text)
        words = "1 change is" if count == 1 else f"{count} changes are"
        tip = f"{words} not applied on the page Settings. Click to show the page." if count else ""
        self.changes_button.setToolTip(tip)
        self.changes_button.setAccessibleName(f"Settings: {text}" if count else "")
        self.changes_button.setVisible(bool(count))

    def show_session(self, name: str, mode: str | None) -> None:
        text = name or NO_SESSION_NAME
        self.name_label.min_text = text[:NAME_MIN_CHARS]
        self.name_label.setText(text)
        self.name_label.setStyleSheet(f"color: {style.TEXT if name else style.MUTED};")
        shown = mode_text(mode) if name else ""
        self.mode_label.setText(shown)
        self.mode_label.setToolTip(f"{shown} (button Session, Mode)" if shown else "")
        self.mode_label.setVisible(bool(shown))

    def set_window_size(self, width: int, height: int) -> None:
        if (width, height) == self._size:
            return
        self._size = (width, height)
        low = (pixels for limit, pixels in LOW_WINDOWS if height < limit)
        bar = next(low, scaled(TAB_BAR_PX, width))
        for tab in self.tabs.values():
            _set_px(tab, min(scaled(TAB_TEXT_PX, width), round(bar * 0.58)), True)
        info = min(scaled(INFO_TEXT_PX, width), round(bar * 0.5))
        for mark in (self.mark_button, self.changes_button):
            _set_px(mark, info, True)
            mark.setMaximumHeight(round(bar * 0.72))
        _set_px(self.name_label, info, True)
        _set_px(self.mode_label, info, False)
        _set_px(self.session_button, info, True)
        # The size hint of the style is too small for the text and the arrow of the menu.
        self.session_button.setMinimumWidth(self.session_button.sizeHint().width() + info + 4)
        self.setFixedHeight(bar)
        self.session_button.setMaximumHeight(bar - 4)
