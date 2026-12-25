"""The summaries of the records and the history strip (design 10.1: the last 10 records).

A click on an entry asks the main window to show that record. The main window keeps only
the newest records in memory (with images and radar data); for an older record it shows the
summary.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from types import SimpleNamespace
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from flopshot.output.sendstate import RecordSend, RecordSendState
from flopshot.ui import style
from flopshot.ui.fit import ElidedButton
from flopshot.ui.tee_settings import false_trigger_is_auto, tee_detail, tee_of, tee_text

HISTORY_LENGTH = 10

#: The mark of a record that did not go to OpenGolfSim, in the history strip (issue #425).
NOT_SENT_MARK = "no OGS"
#: The reason for a record with no outcome of its send when the session ended.
NO_OUTCOME_REASON = "no outcome before the end of the session"


def local_time_text(utc_text: str | None) -> str:
    """``HH:MM:SS`` in local time of an ISO 8601 UTC time, or ``""``."""
    if not utc_text:
        return ""
    try:
        moment = datetime.fromisoformat(utc_text)
    except ValueError:
        return ""
    return moment.astimezone().strftime("%H:%M:%S")


def send_text(send: RecordSend | None) -> str:
    """``OpenGolfSim: sent``, ``OpenGolfSim: not sent: <reason>``, or ``""`` for a record
    without a send state (the output is off)."""
    return "" if send is None else f"OpenGolfSim: {send.text}"


def send_detail(send: RecordSend | None) -> str:
    """The tooltip of the send state: the text and one line for each note."""
    if send is None:
        return ""
    return "\n".join([send_text(send), *(f"Note: {note}" for note in send.notes)])


def failed_check_text(name: str) -> str:
    """Short text of a failed check: ``frame_b`` gives ``no frame B``."""
    if name in ("frame_a", "frame_b"):
        return f"no frame {name[-1].upper()}"
    return name


@dataclass(frozen=True, slots=True)
class RecordSummary:
    """What the UI keeps of each record after the record itself leaves the memory."""

    number: int
    kind: str  # "shot" or "missed"
    verdict: str | None  # "pass", "fail" or None (missed)
    status: str | None  # missed records: "ok", "incomplete", "failed"
    failed: tuple[str, ...]
    trigger: str | None
    time_text: str
    club: str | None
    ball: str | None
    player: str | None
    false_trigger: bool = False
    bad_capture: bool = False
    note: str = ""
    pending: bool = False  # a label change waits for the writer
    #: The false-trigger report came from the ball-gone check (history source "auto").
    false_trigger_auto: bool = False
    #: The result of the ball-gone check (``tee`` object of the record), or "".
    tee_text: str = ""
    tee_detail: str = ""
    #: The send state of the record in the OpenGolfSim output (issue #425), or None.
    send: RecordSend | None = None

    @classmethod
    def from_completed(cls, event: Any) -> RecordSummary:
        record = event.record
        labels = getattr(record, "labels", None)
        if event.kind == "missed":
            when = getattr(record, "press_utc", None)
            trigger = None
        else:
            when = getattr(record, "created_utc", None)
            trigger = getattr(record, "trigger", None)
        tee = tee_of(record, labels)
        return cls(
            number=event.number,
            kind=event.kind,
            verdict=event.verdict,
            status=event.status,
            failed=tuple(event.failed),
            trigger=trigger,
            time_text=local_time_text(when),
            club=None if labels is None else labels.club,
            ball=None if labels is None else labels.ball,
            player=None if labels is None else labels.player,
            false_trigger=bool(labels and labels.false_trigger),
            bad_capture=bool(labels and labels.bad_capture),
            note="" if labels is None else labels.note,
            false_trigger_auto=false_trigger_is_auto(labels),
            tee_text=tee_text(tee),
            tee_detail=tee_detail(tee),
        )

    @classmethod
    def from_record(cls, record: Any) -> RecordSummary:
        """The summary of a record that was read from the disk (a continued session)."""
        shot = record.kind == "shot"
        results = ((record.checks or {}) if shot else {}).get("results", [])
        return cls.from_completed(
            SimpleNamespace(
                number=record.number,
                kind=record.kind,
                verdict=record.verdict,
                status=None if shot else record.status,
                failed=tuple(
                    r.get("name", "")
                    for r in results
                    if isinstance(r, dict) and r.get("pass") is not True and r.get("required")
                ),
                record=record,
            )
        )

    def with_labels(self, labels: Any, pending: bool) -> RecordSummary:
        # The result of the ball-gone check can come later, with the labels (contract
        # section 3: the labels update path).
        tee = tee_of(None, labels)
        tee_parts = (
            {} if tee is None else {"tee_text": tee_text(tee), "tee_detail": tee_detail(tee)}
        )
        return replace(
            self,
            club=labels.club,
            ball=labels.ball,
            player=labels.player,
            false_trigger=bool(labels.false_trigger),
            bad_capture=bool(labels.bad_capture),
            note=labels.note,
            pending=pending,
            false_trigger_auto=false_trigger_is_auto(labels),
            **tee_parts,
        )

    @property
    def verdict_text(self) -> str:
        if self.kind == "missed":
            return "MISSED" if self.status in (None, "ok") else f"MISSED ({self.status})"
        return (self.verdict or "?").upper()

    @property
    def colour(self) -> str:
        if self.kind == "missed":
            return style.MISSED
        return style.PASS if self.verdict == "pass" else style.FAIL

    @property
    def not_sent(self) -> bool:
        """The shot did not go to OpenGolfSim in any attempt. (A missed-shot record is never
        sent: False. An earlier attempt that went or possibly went: False.)"""
        if self.send is None or self.kind == "missed" or self.send.earlier:
            return False
        return self.send.state is RecordSendState.NOT_SENT

    def strip_text(self) -> str:
        """``#0042 PASS 7i``, ``#0041 FAIL no frame_b``, ``#0040 MISSED``."""
        parts = [f"#{self.number:04d}", self.verdict_text]
        if self.kind == "shot" and self.verdict != "pass" and self.failed:
            parts.append(failed_check_text(self.failed[0]))
        elif self.club:
            parts.append(self.club)
        if self.false_trigger:
            parts.append("FT auto" if self.false_trigger_auto else "FT")
        if self.bad_capture:
            parts.append("BAD")
        if self.not_sent:
            parts.append(NOT_SENT_MARK)
        return " ".join(parts)


class HistoryStrip(QFrame):
    """The last 10 records, the newest first. ``selected`` gives the record number."""

    selected = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.summaries: list[RecordSummary] = []  # newest first
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(4, 2, 4, 2)
        self._buttons: list[ElidedButton] = []
        self._empty = QLabel("No records yet")
        self._empty.setStyleSheet(f"color: {style.MUTED};")
        self._layout.addWidget(self._empty)
        self._layout.addStretch(1)

    def add(self, summary: RecordSummary) -> None:
        self.summaries = [s for s in self.summaries if s.number != summary.number]
        self.summaries.insert(0, summary)
        del self.summaries[HISTORY_LENGTH:]
        self._rebuild()

    def update_labels(self, number: int, labels: Any, pending: bool) -> RecordSummary | None:
        for index, summary in enumerate(self.summaries):
            if summary.number == number:
                self.summaries[index] = summary.with_labels(labels, pending)
                self._rebuild()
                return self.summaries[index]
        return None

    def set_send(self, number: int, send: RecordSend) -> RecordSummary | None:
        """The send state of a record (issue #425). Returns the new summary, or None when the
        record is not in the history or its state did not change."""
        for index, summary in enumerate(self.summaries):
            if summary.number == number and summary.send != send:
                self.summaries[index] = replace(summary, send=send)
                self._rebuild()
                return self.summaries[index]
        return None

    def set_pending(self, number: int, pending: bool) -> RecordSummary | None:
        for index, summary in enumerate(self.summaries):
            if summary.number == number:
                self.summaries[index] = replace(summary, pending=pending)
                self._rebuild()
                return self.summaries[index]
        return None

    def summary(self, number: int) -> RecordSummary | None:
        return next((s for s in self.summaries if s.number == number), None)

    def clear(self) -> None:
        self.summaries = []
        self._rebuild()

    def button_texts(self) -> list[str]:
        return [b.text() for b in self._buttons]

    def click(self, index: int) -> None:
        """For tests: a click on an entry (0 = newest)."""
        self._buttons[index].click()

    def _rebuild(self) -> None:
        for button in self._buttons:
            self._layout.removeWidget(button)
            button.hide()
            button.deleteLater()
        self._buttons = []
        self._empty.setVisible(not self.summaries)
        for index, summary in enumerate(self.summaries):
            # Ten records fit a narrow window: a narrow entry shows the start of its text (the
            # tooltip gives the record, the colour gives the verdict).
            button = ElidedButton(summary.strip_text() + (" *" if summary.pending else ""))
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            # Orange letters: not sent to OpenGolfSim (a narrow entry cuts the mark).
            letters = f" color: {style.WARNING};" if summary.not_sent else ""
            button.setStyleSheet(
                f"QPushButton {{ border-left: 6px solid {summary.colour}; padding: 4px 8px; "
                f"text-align: left;{letters} }}"
            )
            tip = f"Record {summary.number}: {summary.verdict_text} {summary.time_text}"
            if summary.failed:
                tip += "\nFailed: " + ", ".join(summary.failed)
            if summary.tee_text:
                tip += f"\n{summary.tee_text}"
            if summary.false_trigger_auto:
                tip += "\nFalse trigger: reported by the app (ball still on the tee)"
            if summary.send is not None:
                tip += f"\n{send_detail(summary.send)}"
            button.setToolTip(tip)
            button.clicked.connect(lambda _=False, n=summary.number: self.selected.emit(n))
            self._layout.insertWidget(index, button)
            self._buttons.append(button)
