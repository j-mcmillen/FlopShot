"""The box "Session" of the page Setup (design 10.1, issue #593, owner decision D4).

It shows the session name, the mode, the arm time, the folder, and the counts of critical path
stage 3 (``SessionCountsEvent``): the ball images in a row, the first-trigger complete sets in the
last attempts, the false triggers, the attempts and the missed shots. In capture mode it also
counts the records with reference data. The page Play does not show these texts: the player does
not need them between two hits.

The reason why the app cannot arm shows here only when the hit state does not show all of it.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import QFrame, QVBoxLayout, QWidget

from flopshot.ui import style
from flopshot.ui.fit import ElidedLabel, PriorityRow
from flopshot.ui.status import (
    ATTEMPTS_WINDOW,
    FIRST_TRIGGER_TARGET,
    ROW_TARGET,
    cannot_arm_text,
    counts_texts,
    mode_text,
    reference_count_text,
)

#: The space between two texts of a line (px).
GAP_PX = 16
#: The characters of "Session: <name>" that also show at the minimum width.
NAME_MIN_CHARS = 16
TEXT_POINTS = 11


def arm_time_text(arm: Any | None, kept_s: int | None, session: bool) -> str:
    """The arm time setting: the value of the core while a session runs, else the kept value."""
    seconds = getattr(arm, "arm_time_s", None)
    if session:
        return "" if seconds is None else f"Arm time {seconds} s"
    return "" if kept_s is None else f"Arm time {kept_s} s (last session)"


class SessionBox(QFrame):
    """Three lines: the session, its counts, and the count of the reference data, the reason "Cannot
    arm" and the folder."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sessionBox")
        self.setStyleSheet(
            f"#sessionBox {{ background-color: {style.PANEL}; border-radius: 6px; }}"
        )
        self.name = ""
        self.folder = ""
        self.kept_arm_time_s: int | None = None
        self.counts: Any | None = None
        self.arm: Any | None = None
        self.mode: str | None = None
        self.reference_count: Any | None = None
        #: The hit state shows the reason why the app cannot arm: the box does not repeat it.
        self.reason_shown = False
        self.name_label = ElidedLabel()
        self.mode_label = ElidedLabel(min_text="")
        self.arm_time_label = ElidedLabel()
        self.reference_label = ElidedLabel()
        self.reference_label.setToolTip(
            "Records of the session with reference data (values or 'no reading')"
        )
        self.row_label = ElidedLabel()
        self.row_label.setToolTip(
            f"Attempts in a row with a ball in the images of both cameras (target {ROW_TARGET})"
        )
        self.first_trigger_label = ElidedLabel()
        self.first_trigger_label.setToolTip(
            f"Attempts with the radar trigger and a pass, in the last {ATTEMPTS_WINDOW} "
            f"attempts (target {FIRST_TRIGGER_TARGET} of {ATTEMPTS_WINDOW})"
        )
        self.false_label = ElidedLabel()
        self.attempts_label = ElidedLabel()
        self.folder_label = ElidedLabel(min_text="")
        self.folder_label.setStyleSheet(f"color: {style.MUTED};")
        self.reason_label = ElidedLabel(min_text="Cannot arm")
        self.reason_label.setStyleSheet(f"color: {style.WARNING};")
        lines = QVBoxLayout(self)
        lines.setContentsMargins(10, 4, 10, 4)
        lines.setSpacing(1)
        for labels in (
            ((self.name_label, 1), (self.mode_label, 0), (self.arm_time_label, 0)),
            (
                (self.row_label, 0),
                (self.first_trigger_label, 0),
                (self.false_label, 0),
                (self.attempts_label, 0),
            ),
            # The count of the reference data first: the second line has no space for it at 1366 px.
            ((self.reference_label, 0), (self.reason_label, 1), (self.folder_label, 2)),
        ):
            row = PriorityRow()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(GAP_PX)
            for label, priority in labels:
                bold = label in (self.name_label, self.reason_label)
                style.set_font(label, TEXT_POINTS, bold=bold)
                row.add(label, priority=priority)
            row.add(QWidget(), priority=9, stretch=1)
            lines.addLayout(row)
        self.refresh()

    def set_name(self, name: str) -> None:
        self.name = name
        self.refresh()

    def set_folder(self, folder: str) -> None:
        self.folder = folder
        self.refresh()

    def set_kept_arm_time(self, seconds: int | None) -> None:
        self.kept_arm_time_s = seconds
        self.refresh()

    def set_counts(self, counts: Any) -> None:
        self.counts = counts
        self.refresh()

    def set_arm(self, arm: Any) -> None:
        self.arm = arm
        self.refresh()

    def set_reason_shown(self, shown: bool) -> None:
        """``shown``: the hit state shows all of the reason why the app cannot arm."""
        if shown != self.reason_shown:
            self.reason_shown = shown
            self.refresh()

    def set_mode(self, mode: str | None) -> None:
        self.mode = mode
        self.refresh()

    def set_reference_count(self, count: Any | None) -> None:
        self.reference_count = count
        self.refresh()

    def clear(self) -> None:
        """No session: no name, no counts, no arm."""
        self.name, self.folder, self.counts, self.arm = "", "", None, None
        self.mode, self.reference_count = None, None
        self.refresh()

    def refresh(self) -> None:
        name = f"Session: {self.name}" if self.name else "No session"
        # At its minimum width the name shows its start (the other texts show less).
        self.name_label.min_text = name[:NAME_MIN_CHARS]
        self.name_label.setText(name)
        self.mode_label.setText(mode_text(self.mode) if self.name else "")
        self.arm_time_label.setText(arm_time_text(self.arm, self.kept_arm_time_s, bool(self.name)))
        count = reference_count_text(self.mode, self.reference_count)
        self.reference_label.min_text = count  # never cut
        self.reference_label.setText(count)
        row, first, false, attempts = counts_texts(self.counts)
        self.row_label.setText(row)
        self.first_trigger_label.setText(first)
        self.false_label.setText(false)
        self.attempts_label.setText(attempts)
        self.folder_label.setText(f"Folder: {self.folder}" if self.folder else "")
        self.reason_label.setText("" if self.reason_shown else cannot_arm_text(self.arm))
        for label in (self.mode_label, self.arm_time_label, self.reference_label):
            label.setVisible(bool(label.text()))
        self.reason_label.setVisible(bool(self.reason_label.text()))
