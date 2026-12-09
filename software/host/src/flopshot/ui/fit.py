"""Widgets that can be narrower than their text (design 10.1: the main window fits a screen
of 1366 x 768 pixels, also with wide fonts).

``ElidedLabel`` and ``ElidedButton`` keep their full text: ``text()`` gives it and
``sizeHint()`` asks for it. When the layout gives less width, they show the start of the
text and an ellipsis ("..."), and the tooltip gives the full text first.
``minimumSizeHint()`` is only the width of ``min_text`` and the ellipsis: a long text never
makes the window wider than the screen.

``two_line_width`` gives the width that a word-wrapped label needs to show a text in no more
than two lines (the arm badge: it can wrap, but it is never cut). ``wrap_words`` and
``lines_width`` do the same for a label that puts its lines itself (the tee badge).
"""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING, cast

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QFontMetrics, QHelpEvent, QResizeEvent
from PySide6.QtWidgets import (
    QLabel,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QToolTip,
    QWidget,
)

ELLIPSIS = "…"
#: ``QFontMetrics.elidedText`` measures with fractions of a pixel: it can need 1 px more.
ELIDE_SLACK = 2
#: A long text to measure the space around the text of a button (without the style minimum).
_PROBE = "X" * 24


def text_width(fm: QFontMetrics, text: str) -> int:
    """The width of a line of text, as the labels and buttons of Qt measure it."""
    return fm.size(0, text).width()


def minimum_text(fm: QFontMetrics, full: str, min_text: str) -> str:
    """The text that the minimum width must show: the full text if it is not wider than
    ``min_text`` and the ellipsis, else ``min_text`` and the ellipsis."""
    short = min_text + ELLIPSIS
    if text_width(fm, full) <= text_width(fm, short):
        return full
    return short


def shown_text(fm: QFontMetrics, full: str, width: int) -> str:
    """``full`` if it fits in ``width`` pixels, else its start and the ellipsis."""
    if text_width(fm, full) <= width:
        return full
    return fm.elidedText(full, Qt.TextElideMode.ElideRight, max(width, 0))


def two_line_width(fm: QFontMetrics, text: str) -> int:
    """The smallest width in which word wrap puts ``text`` in no more than two lines (plus
    the width of a space: the line breaking of Qt can measure a little differently)."""
    words = text.split(" ")
    best = fm.horizontalAdvance(text)
    for index in range(1, len(words)):
        first = " ".join(words[:index])
        second = " ".join(words[index:])
        best = min(best, max(fm.horizontalAdvance(first), fm.horizontalAdvance(second)))
    return best + fm.horizontalAdvance(" ")


def wrap_words(fm: QFontMetrics, text: str, width: int) -> list[str]:
    """The lines of ``text`` when the words are put in lines of ``width`` pixels or less, from
    the left (the fewest lines). A word that is wider than ``width`` gets a line of its own."""
    lines: list[str] = []
    for word in text.split():
        if lines and fm.horizontalAdvance(f"{lines[-1]} {word}") <= width:
            lines[-1] = f"{lines[-1]} {word}"
        else:
            lines.append(word)
    return lines


def lines_width(fm: QFontMetrics, text: str, lines: int) -> int:
    """The smallest width in which ``wrap_words`` puts ``text`` in no more than ``lines``
    lines (plus the width of a space, as ``two_line_width``). For short texts (each split of
    the words is tried)."""
    words = text.split()
    best = fm.horizontalAdvance(" ".join(words))
    for count in range(1, min(lines, len(words))):
        for cuts in itertools.combinations(range(1, len(words)), count):
            edges = (0, *cuts, len(words))
            parts = (" ".join(words[a:b]) for a, b in itertools.pairwise(edges))
            best = min(best, max(fm.horizontalAdvance(part) for part in parts))
    return best + fm.horizontalAdvance(" ")


# A plain Python mixin: a second Qt base class crashes shiboken. The type checker sees QWidget.
_MixinBase = QWidget if TYPE_CHECKING else object


class _Elides(_MixinBase):
    """The common part of ``ElidedLabel`` and ``ElidedButton`` (a mixin before the Qt class).

    The Qt widget shows ``shown_text()``; ``text()`` gives the full text."""

    _full: str
    min_text: str

    def _qt_text(self) -> str:
        raise NotImplementedError

    def _qt_set_text(self, text: str) -> None:
        raise NotImplementedError

    def _padding(self) -> int:
        """The width of the widget less the width for its text."""
        raise NotImplementedError

    def text(self) -> str:
        return self._full

    def setText(self, text: str) -> None:  # noqa: N802 (Qt name)
        self._full = text
        self.updateGeometry()
        self._elide()

    def shown_text(self) -> str:
        """The text on the screen: the full text, or its start and the ellipsis."""
        return self._qt_text()

    def is_elided(self) -> bool:
        return self.shown_text() != self._full

    def tooltip_text(self) -> str:
        """The tooltip on the screen: the full text first when the widget shows less."""
        tip = self.toolTip()
        if not self.is_elided():
            return tip
        return f"{self._full}\n{tip}" if tip and tip != self._full else self._full

    def _minimum_width(self) -> int:
        fm = self.fontMetrics()
        text = minimum_text(fm, self._full, self.min_text)
        width = self._padding() + text_width(fm, text)
        return width if text == self._full else width + ELIDE_SLACK

    def _elide(self) -> None:
        text = shown_text(self.fontMetrics(), self._full, self.width() - self._padding())
        if text != self._qt_text():
            self._qt_set_text(text)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._elide()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt name)
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self.updateGeometry()
            self._elide()

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.ToolTip and self.is_elided():
            QToolTip.showText(cast(QHelpEvent, event).globalPos(), self.tooltip_text(), self)
            return True
        return super().event(event)


class ElidedLabel(_Elides, QLabel):
    """A one-line plain-text label that can be narrower than its text (see the module)."""

    def __init__(self, text: str = "", parent: QWidget | None = None, *, min_text: str = ""):
        QLabel.__init__(self, parent)
        self._full = ""
        self.min_text = min_text
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setText(text)

    def _qt_text(self) -> str:
        return QLabel.text(self)

    def _qt_set_text(self, text: str) -> None:
        QLabel.setText(self, text)

    def _padding(self) -> int:
        """Frame, margins, style sheet padding and indent."""
        padding = self.width() - self.contentsRect().width() + 2 * self.margin()
        if self.indent() >= 0:
            padding += self.indent()
        elif self.frameWidth() > 0 and not self.alignment() & Qt.AlignmentFlag.AlignHCenter:
            padding += self.fontMetrics().horizontalAdvance("x") // 2
        return padding

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        width = self._padding() + text_width(self.fontMetrics(), self._full)
        return QSize(width, QLabel.sizeHint(self).height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        width = min(self._minimum_width(), self.sizeHint().width())
        return QSize(width, QLabel.minimumSizeHint(self).height())


class ElidedButton(_Elides, QPushButton):
    """A push button that can be narrower than its text (see the module)."""

    def __init__(self, text: str = "", parent: QWidget | None = None, *, min_text: str = ""):
        QPushButton.__init__(self, parent)
        self._full = ""
        self.min_text = min_text
        # Preferred, not Minimum (QPushButton): the layout can make the button narrower.
        self.setSizePolicy(QSizePolicy.Policy.Preferred, self.sizePolicy().verticalPolicy())
        self.setText(text)

    def _qt_text(self) -> str:
        return QPushButton.text(self)

    def _qt_set_text(self, text: str) -> None:
        QPushButton.setText(self, text)

    def _size_for(self, text: str) -> QSize:
        """The size of the button with this text (as ``QPushButton::sizeHint``)."""
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = text
        size = self.fontMetrics().size(Qt.TextFlag.TextShowMnemonic, text or "XXXX")
        option.rect.setSize(size)
        return self.style().sizeFromContents(QStyle.ContentsType.CT_PushButton, option, size, self)

    def _padding(self) -> int:
        """Bevel and style sheet padding (measured with a long text: no style minimum)."""
        return self._size_for(_PROBE).width() - text_width(self.fontMetrics(), _PROBE)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return self._size_for(self._full)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        # Without the minimum width of the style (Fusion: 80 px for a text button).
        hint = self.sizeHint()
        return QSize(min(self._minimum_width(), hint.width()), hint.height())
