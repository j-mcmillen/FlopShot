"""The state of the page Play after the end of a session (design 10.2, issue #593): what the
session had, and the two buttons for the next one. The bar takes the place of the labels bar: the
labels have no function without a session, and the other areas keep their height.
"""

from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QVBoxLayout, QWidget

from flopshot.ui import style
from flopshot.ui.fit import ElidedButton, ElidedLabel, PriorityRow

SAME_TEXT = "New session with the same values"
START_TEXT = "Start a session..."
SAME_TIP = (
    "Start a new session with the values of the last start (name, player, club, ball type, the "
    'values of "More...") and the last mode. The app asks one time before it starts.'
)
#: The counts of ``SessionCounts.to_json``: the key, the text for one and for more than one.
COUNT_TEXTS = (
    ("shots", "shot", "shots"),
    ("missed", "missed shot", "missed shots"),
    ("false_trigger", "false trigger", "false triggers"),
    ("bad_capture", "bad capture", "bad captures"),
    ("restarts", "restart of the controller", "restarts of the controller"),
)


def counts_sentence(counts: Mapping[str, int] | None) -> str:
    """The counts of a session in words. It always gives the shots, and the others when they are
    not 0: "12 shots (10 passed the capture checks, 2 failed), 1 missed shot."."""
    if not counts:
        return ""
    parts = []
    for key, one, more in COUNT_TEXTS:
        n = int(counts.get(key) or 0)
        if n == 0 and key != "shots":
            continue
        text = "no shots" if n == 0 else f"{n} {one if n == 1 else more}"
        if key == "shots" and n:
            passed, failed = int(counts.get("pass") or 0), int(counts.get("fail") or 0)
            if passed or failed:
                text += f" ({passed} passed the capture checks, {failed} failed)"
        parts.append(text)
    sentence = ", ".join(parts)
    return f"{sentence[0].upper()}{sentence[1:]}."


class SessionEndBar(QFrame):
    """One line. Its buttons take no focus: Space and Enter never push them."""

    same_requested = Signal()
    start_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sessionEndBar")
        self.setStyleSheet(
            f"#sessionEndBar {{ background-color: {style.PANEL}; border-radius: 6px; }}"
        )
        self.text_label = ElidedLabel(min_text="")
        style.set_font(self.text_label, 13)
        self.same_button = ElidedButton(SAME_TEXT, min_text="New session")
        self.same_button.setToolTip(SAME_TIP)
        self.start_button = ElidedButton(START_TEXT, min_text="Start")
        self.start_button.setToolTip("Open the window for a new session")
        lines = QVBoxLayout(self)
        lines.setContentsMargins(8, 2, 8, 2)
        row = PriorityRow()
        row.setContentsMargins(0, 0, 0, 0)
        row.add(self.text_label, priority=2, stretch=1)
        for button, signal in (
            (self.same_button, self.same_requested),
            (self.start_button, self.start_requested),
        ):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            style.set_font(button, 13, bold=True)
            button.clicked.connect(lambda _=False, s=signal: s.emit())
            row.add(button, priority=0)
        lines.addLayout(row)

    def show_end(self, name: str, ok: bool, counts: Mapping[str, int] | None) -> None:
        text = f'The session "{name}" ended.' if name else "The session ended."
        if not ok:
            text = f"{text[:-1]} with errors: read the messages."
        text = f"{text} {counts_sentence(counts)}".strip()
        self.text_label.setText(text)
        self.text_label.setToolTip(text)
