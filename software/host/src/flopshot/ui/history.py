"""The summaries of the records of the history (design 10.1: the last 10 records), and the texts
of their send state. The history table (``ui/shot_history.py``) shows them.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from types import SimpleNamespace
from typing import Any

from flopshot.output.sendstate import RecordSend, RecordSendState
from flopshot.ui import style
from flopshot.ui.hit_state import RADAR_DATA_S
from flopshot.ui.tee_settings import false_trigger_is_auto, tee_detail, tee_of, tee_text

HISTORY_LENGTH = 10

#: A press of key M can come a little before the time of a blocked trigger: on a slow link the
#: trigger is older than the event tells.
PRESS_SLACK_S = 1.0
#: Two events with less time between them are for one hit, if the row of the two is not longer than
#: ``JOINED_MAX_S``: a person who moves gives events without a gap for all of the time.
JOIN_S, JOINED_MAX_S = 0.25, 3.0

#: The mark of a record that did not go to OpenGolfSim, in the history table (issue #425).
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


def utc_seconds(utc_text: str | None) -> float | None:
    """The seconds since 1970 of an ISO 8601 UTC time, or None."""
    try:
        return datetime.fromisoformat(utc_text).timestamp() if utc_text else None
    except (ValueError, OverflowError, OSError):
        return None


@dataclass(frozen=True, slots=True)
class BlockedRow:
    """A trigger that the closed ball gate blocked (``TriggerBlocked``): a row of the history that
    is not a record. The trigger came between the two UTC times (s).

    ``ball``: the tee watcher did not tell "no ball on the tee". ``opened_s``: when the ball gate
    opened after the trigger (UTC, s), or None."""

    since_s: float
    end_s: float
    why: str  # the reason in plain words
    club: str | None = None
    tip: str = ""
    ball: bool = True
    opened_s: float | None = None

    @property
    def time_text(self) -> str:
        return datetime.fromtimestamp(self.end_s).astimezone().strftime("%H:%M:%S")

    def holds(self, press_s: float) -> bool:
        """A press of key M at this time can be for the hit of this row: the dump has the radar data
        of the hit, and the ball gate did not open between the two. After an open gate, the press
        is for a different hit."""
        if self.opened_s is not None and self.opened_s < press_s:
            return False
        return self.since_s - PRESS_SLACK_S <= press_s <= self.end_s + RADAR_DATA_S

    def joined(self, other: BlockedRow) -> BlockedRow | None:
        """The row of the two when ``other`` came directly after this row: the noise of one hit can
        be in two counts. It has the reason of ``other``, as the hit state. None: two rows."""
        if self.opened_s is not None or other.since_s - self.end_s > JOIN_S:
            return None
        if other.end_s - self.since_s > JOINED_MAX_S:
            return None
        return replace(other, since_s=self.since_s, ball=self.ball or other.ball)


def row_of_press(rows: Iterable[BlockedRow], press_s: float) -> BlockedRow | None:
    """The row that the missed-shot record of a press of key M replaces, or None. Of the rows that
    ``holds`` permits: the nearest one before the press for which the tee watcher did not tell "no
    ball on the tee", because a hit needs a ball: the user who walks to the computer after the hit
    gives such an event too. If all of them tell "no ball", the nearest one before the press."""
    held = [row for row in rows if row.holds(press_s)]
    return max(held, key=lambda r: (r.ball, r.since_s <= press_s, r.end_s), default=None)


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
    #: The time of ``time_text`` as UTC seconds since 1970, or None. For a missed shot: the press of
    #: key M.
    utc_s: float | None = None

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
            utc_s=utc_seconds(when),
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
