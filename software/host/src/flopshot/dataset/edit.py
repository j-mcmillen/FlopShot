"""Label changes from the shot browser (shot record format section 5.2, design section 8.2).

The editor changes only labels.json; it never changes or deletes another file of a record
("mark as bad" sets ``reports.bad_capture``).

The rule of the I/O path (design section 6): a record of the session that this app records
now is never written by the browser. The editor gives the new labels to ``running`` (the UI
sends them to the core as ``EditRecordLabels``; the storage writer thread writes them, in
order with the label changes of the keys). A record of another session is written here,
with ``storage.labels.rewrite_labels`` (atomic), while the editor holds the session lock.
If another app holds the lock, the edit is refused for the records of that session.

Each change reads labels.json again just before it applies the change, so it starts from the
newest labels on the disk. For a record of the running session it starts from the labels
that the core announced last (``RunningSession.known_labels``), if the session gives them:
the storage writer can still have the last change in its queue. One ``apply`` gives one
history entry for each record that changes, all with one ``utc`` and the source "browser".
``undo`` is the undo of format section 5.2 (``storage.labels.undo``: the entries that it
adds have the source "key", as the format says).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol

from flopshot.dataset.index import DataIndex, RecordSummary, folder_key, same_folder
from flopshot.link.clock import format_utc_us, parse_utc
from flopshot.storage import labels as lab
from flopshot.storage.events import utc_now
from flopshot.storage.lock import SessionInUseError, SessionLock
from flopshot.storage.model import LABEL_FIELDS, Labels
from flopshot.storage.reader import FormatError, read_labels

if TYPE_CHECKING:
    from flopshot.storage.annotations import Annotations, Command
    from flopshot.storage.reference import Command as ReferenceCommand
    from flopshot.storage.reference import Reference

LabelField = Literal[
    "club", "ball", "player", "note", "reports.false_trigger", "reports.bad_capture"
]


@dataclass(frozen=True, slots=True)
class LabelEdit:
    """Set one label field. ``value``: text or None for club, ball, player; text for the
    note; True or False for the reports."""

    field: LabelField
    value: str | bool | None


class RunningSession(Protocol):
    """The session that this app records now. ``submit_labels`` sends the new labels of one
    of its records to the core (``EditRecordLabels``). ``submit_annotation_command`` sends one
    command of the image label store (``EditRecordAnnotations``; ``annotation_edit.py``).

    Optional: ``known_labels(number) -> Labels | None``, the newest labels that the core
    announced for the record (``LabelsChanged``). The storage writer writes labels.json after
    the announcement; the editor starts from these labels, so a second change does not start
    from an old labels.json. None: the editor reads labels.json."""

    @property
    def folder(self) -> Path: ...

    def submit_labels(self, number: int, kind: str, labels: Labels) -> None: ...

    def submit_annotation_command(
        self, number: int, kind: str, command: Command
    ) -> Future[Annotations]:
        """Send one command of the image label store (annotations.json, format section 5.9.9)
        to the storage writer of the session. The future gets the new content or the
        exception of the write (``AnnotationEditor`` waits for it)."""
        ...

    def submit_reference_command(
        self, number: int, kind: str, command: ReferenceCommand
    ) -> Future[Reference]:
        """Send one command for reference.json (format section 5.10.5) to the core
        (``EditRecordReference``). The future gets the new content or the exception of the write
        (``ReferenceEditor`` of ``reference_edit.py`` waits for it)."""
        ...


@dataclass(frozen=True, slots=True)
class EditError:
    record: RecordSummary
    text: str


@dataclass(frozen=True, slots=True)
class EditResult:
    """The result of one edit.

    ``written``: records of other sessions whose labels.json changed (their new summaries).
    ``submitted``: records of the running session; the core writes the change (the UI gets
    ``LabelsChanged``, or a warning if the core refuses it). These are the old summaries.
    ``unchanged``: the value was already set (or nothing to undo). ``errors``: not changed.
    """

    utc: str
    written: tuple[RecordSummary, ...] = ()
    submitted: tuple[RecordSummary, ...] = ()
    unchanged: tuple[RecordSummary, ...] = ()
    errors: tuple[EditError, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def text(self) -> str:
        parts: list[str] = []
        if self.written:
            parts.append(f"{_n(len(self.written))} changed")
        if self.submitted:
            parts.append(f"{_n(len(self.submitted))} sent to the running session")
        if self.unchanged:
            parts.append(f"{_n(len(self.unchanged))} not changed")
        if self.errors:
            parts.append(f"{_n(len(self.errors))} not changed because of an error")
            parts.append(self.errors[0].text)
        return "; ".join(parts) if parts else "no record"


def _n(count: int) -> str:
    return f"{count} record" if count == 1 else f"{count} records"


Update = Callable[[Labels], Labels]


class Editor:
    """Applies label changes to records (see the module text).

    ``running`` can change at any time (the UI sets it when a session starts or ends).
    """

    def __init__(self, index: DataIndex, running: RunningSession | None = None) -> None:
        self.index = index
        self.running = running
        self._last_utc_us = 0

    # ------------------------------------------------------------ public

    def apply(self, records: Sequence[RecordSummary], edit: LabelEdit) -> EditResult:
        """Set one field of one or more records. ValueError for a bad field or value."""
        if edit.field not in LABEL_FIELDS:
            raise ValueError(f"bad label field {edit.field!r}")
        utc = self._utc()
        # Check the value once (set_field raises ValueError), before any record changes.
        lab.set_field(Labels(), edit.field, edit.value, lab.BROWSER, utc)
        field, value = edit.field, edit.value
        return self._change(
            records, lambda labels: lab.set_field(labels, field, value, lab.BROWSER, utc), utc
        )

    def mark_bad(self, records: Sequence[RecordSummary], bad: bool) -> EditResult:
        """Set (or clear) the report "bad capture". Nothing is deleted."""
        return self.apply(records, LabelEdit("reports.bad_capture", bool(bad)))

    def undo(self, record: RecordSummary) -> EditResult:
        """Undo the last change of the user of one record (format 5.2; a second undo is a
        redo)."""
        utc = self._utc()
        return self._change([record], lambda labels: lab.undo(labels, utc), utc)

    # ------------------------------------------------------------ work

    def _utc(self) -> str:
        """The time of a change; always later than the last one of this editor, so that two
        quick changes never become one change for undo (same ``utc`` and source)."""
        now = parse_utc(utc_now())
        now = max(now, self._last_utc_us + 1)
        self._last_utc_us = now
        return format_utc_us(now)

    def _change(self, records: Sequence[RecordSummary], update: Update, utc: str) -> EditResult:
        groups: dict[str, list[RecordSummary]] = {}
        for r in records:
            groups.setdefault(folder_key(r.session_folder), []).append(r)
        written: list[RecordSummary] = []
        submitted: list[RecordSummary] = []
        unchanged: list[RecordSummary] = []
        errors: list[EditError] = []
        running = self.running
        for group in groups.values():
            folder = group[0].session_folder
            if running is not None and same_folder(folder, running.folder):
                self._submit(running, group, update, submitted, unchanged, errors)
            else:
                self._write(folder, group, update, written, unchanged, errors)
        return EditResult(utc, tuple(written), tuple(submitted), tuple(unchanged), tuple(errors))

    @staticmethod
    def _submit(
        running: RunningSession,
        group: list[RecordSummary],
        update: Update,
        submitted: list[RecordSummary],
        unchanged: list[RecordSummary],
        errors: list[EditError],
    ) -> None:
        known = getattr(running, "known_labels", None)
        for r in group:
            try:
                labels = known(r.number) if known is not None else None
                if labels is None:
                    labels = read_labels(r.folder)
                new = update(labels)
                if new == labels:
                    unchanged.append(r)
                    continue
                running.submit_labels(r.number, r.kind, new)
                submitted.append(r)
            except (OSError, FormatError, RuntimeError, ValueError) as exc:
                errors.append(EditError(r, f"record {r.number}: {exc}"))

    def _write(
        self,
        folder: Path,
        group: list[RecordSummary],
        update: Update,
        written: list[RecordSummary],
        unchanged: list[RecordSummary],
        errors: list[EditError],
    ) -> None:
        try:
            lock = SessionLock.acquire(folder)
        except SessionInUseError as exc:
            text = (
                f"{folder.name}: the session is open in a FlopShot app (it records, or another "
                f"app has it open). The labels were not changed. ({exc})"
            )
            errors.extend(EditError(r, text) for r in group)
            return
        except OSError as exc:
            text = f"{folder.name}: cannot take the session lock: {exc}"
            errors.extend(EditError(r, text) for r in group)
            return
        changed: list[RecordSummary] = []
        try:
            for r in group:
                try:
                    labels = read_labels(r.folder)
                    new = update(labels)
                    if new == labels:
                        unchanged.append(r)
                        continue
                    lab.rewrite_labels(r.folder, new)
                    changed.append(r)
                except (OSError, FormatError, ValueError) as exc:
                    errors.append(EditError(r, f"record {r.number}: {exc}"))
        finally:
            lock.release()
        if changed:
            self.index.refresh(folder)
            for r in changed:
                written.append(self.index.record(folder, r.number, r.kind) or r)
