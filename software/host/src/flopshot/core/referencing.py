"""The mode of the session and the reference data of the records (design section 10.3, issue
#140), in the core thread.

The reference data is the shot data of a second launch monitor (``flopshot.storage.reference``,
shot record format section 5.10). The core never reads or writes ``reference.json``: each change
is a command for the storage writer, in order with the records. One exception: at the start of a
continued session (issue #428), ``publish`` reads the file of the last record.

The manager keeps the newest expected ``Reference`` of each record that it changed in this run.
It makes each command from this state and sets the new state at once. Thus two changes of one
record in a short time are both written, in order, without a conflict. When a write fails, the
manager forgets the state of that record: the next change reads the file in the writer thread.
The changes that were made from the state that was not written are lost with it: the user gets
one warning for all of them, with the reason of the first one.

``UndoReference`` undoes only the last change of the reference panel, and only while it is the
last entry of the history of its record.

A record that is still open (it waits for its frames or its dump) keeps its changes here. The
core gives them to the storage writer directly after the record. Each accepted change gives the
event ``ReferenceChanged`` with ``queued``; the result of the write gives the second one.
"""

from __future__ import annotations

import contextlib
import dataclasses
import logging
import os
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.labelling import FAILED, OPEN
from flopshot.storage import names
from flopshot.storage import reference as ref
from flopshot.storage.reader import FormatError
from flopshot.storage.reference import Command, Reference, ReferenceValue
from flopshot.storage.writer import WriteResult

if TYPE_CHECKING:
    from flopshot.core.core import Core

log = logging.getLogger(__name__)

SOURCE = "reference"  # the source of the messages
MANUAL = "manual"  # the source of an entry of the main window (format section 5.10.5)
COUNT_TASK = "count of the reference data"

MODE_NAMES: Mapping[str, str] = {"capture": "capture mode", "opengolfsim": "OpenGolfSim mode"}
#: The reference panel and its keys in OpenGolfSim mode.
CAPTURE_ONLY_TEXT = "The reference panel is for capture mode only (menu Session, Mode)."
#: ``SetOpenGolfSim`` with the output on in capture mode.
OUTPUT_OFF_TEXT = (
    "The OpenGolfSim output stays off: the session is in capture mode. To use the output, "
    "select OpenGolfSim mode in the menu Session, Mode."
)
NO_RECORD_TEXT = "Reference data: there is no record yet."
ENDED_TEXT = "The session ended. The reference data was not changed. Do the change again."

NOTHING_TO_UNDO_TEXT = "Reference data: there is no change of this run of the app to undo."

_TASK_NAME = re.compile(rf"{re.escape(ref.REFERENCE_FILE)} of record (\d+)\b")


def task_number(name: str | None) -> int | None:
    """The record number of a writer task for ``reference.json``, or None."""
    match = _TASK_NAME.match(name or "")
    return int(match[1]) if match else None


@dataclass(frozen=True, slots=True)
class DiskCount:
    """The records of the session folder, and those with reference data (a writer task)."""

    records: frozenset[int]
    with_data: frozenset[int]
    problems: tuple[str, ...]


def count_on_disk(session_folder: Path) -> DiskCount:
    """Writer thread: read each ``reference.json`` of the session."""
    records: set[int] = set()
    with_data: set[int] = set()
    problems: list[str] = []
    for folder in sorted((session_folder / names.RECORDS_DIR).iterdir()):
        parsed = names.parse_record_folder(folder.name)
        if parsed is None or parsed.partial:
            continue
        records.add(parsed.number)
        try:
            if ref.has_data(ref.read_reference(folder).reference):
                with_data.add(parsed.number)
        except (OSError, FormatError) as exc:
            problems.append(f"record {parsed.number}: {exc}")
    return DiskCount(frozenset(records), frozenset(with_data), tuple(problems))


@dataclass(slots=True)
class _Change:
    """One change of the reference data of one record, until its result is known.

    ``command`` None: the state of the record is not known; ``make`` makes the command in the
    writer thread, from the file. ``advanced``: the change set the expected state. ``lost``: the
    reason of an earlier change that was not written; this change cannot be written either."""

    number: int
    kind: str
    request: int
    make: Callable[[Reference], Command]
    command: Command | None = None
    advanced: bool = False
    done: Future[Any] | None = None
    future: Future[Any] | None = None
    lost: str | None = None
    # For the undo of the reference panel:
    undo: bool = False
    previous: _Change | None = None  # the change of the panel before it
    mark: tuple[int, str, str] | None = None  # its history entry (``_mark``), when it is known
    unchanged: bool = False  # the file had the same data: no history entry
    failed: bool = False


class ReferenceManager:
    def __init__(
        self, host: Core, writer: Callable[[], Any], earlier: Collection[int] = ()
    ) -> None:
        """``writer``: gives the storage writer of the core. ``earlier``: the records of the
        earlier part of a continued session."""
        self.host = host
        self._writer = writer
        self._earlier = frozenset(earlier)
        info = host.session.info
        self.mode, problem = ref.session_mode(info.extra.get("settings"))
        #: ``settings.reference`` of the session: the device, the ball type and the units.
        self.settings, problems = ref.read_reference_settings(info)
        self._problems = [*([problem] if problem else []), *problems]
        #: The expected state of each record that changed in this run. None: not known.
        self._states: dict[int, Reference | None] = {}
        self._waiting: dict[int, list[_Change]] = {}  # the record is still open
        self._flights: dict[int, list[_Change]] = {}  # given to the writer, no result yet
        self._last_change: _Change | None = None  # of the main window
        self._records: set[int] = set()
        self._with_data: set[int] = set()

    @property
    def capture_mode(self) -> bool:
        return self.mode == ref.DEFAULT_MODE

    # ------------------------------------------------------------------ start

    def publish(self) -> None:
        """The start of the core: the mode, the settings and the count for the windows. A
        writer task counts the records of a session that the app opened again. A continued
        session also gives the reference data of its last record."""
        now = self.host.now_ns()
        for text in self._problems:
            self.host.warn(SOURCE, f"session.json: {text}")
        self.host.emit(out.ModeChanged(now, self.mode))
        self.host.emit(out.ReferenceSettingsChanged(now, self.settings))
        if self._earlier:
            self._load_last(max(self._earlier))
        self._emit_count()
        folder = self.host.session.folder
        self.host.write_task(COUNT_TASK, lambda: count_on_disk(folder))

    def _load_last(self, number: int) -> None:
        """The start of a continued session, before the core thread runs. The app has the lock of
        the session, and the writer has no change of a ``reference.json`` yet."""
        entry, reference = self.host.labels.get(number), None
        if entry is None:
            return
        try:
            folder = names.record_path(self.host.session.folder, number, entry.kind)
            reference = self._states[number] = ref.read_reference(folder).reference
        except (OSError, FormatError) as exc:  # the count task gives the warning
            log.warning("reference data of record %d not read: %s", number, exc)
        self.host.emit(out.ReferenceLoaded(self.host.now_ns(), number, reference))

    # ------------------------------------------------------------------ commands

    def set_mode(self, mode: str) -> bool:
        """Change the mode of the session. True: it changed."""
        if mode not in ref.MODES:
            self.host.warn(SOURCE, f"unknown mode {mode!r}: the mode did not change")
            return False
        old, self.mode = self.mode, mode
        if mode == old:
            self.host.info(SOURCE, f"The session is in {MODE_NAMES[mode]} already.")
            return False
        session = self.host.session
        self.host.write_task(
            "session.json mode",
            # In the writer thread, from the newest session.json: no other change is lost.
            lambda: session.update(extra=ref.with_session_mode(session.info.extra, mode)),
        )
        self.host.jsonl_mode(old, mode)
        self.host.emit(out.ModeChanged(self.host.now_ns(), mode))
        self.host.info(SOURCE, f"The session is in {MODE_NAMES[mode]} now.")
        return True

    def set_settings(self, settings: ref.ReferenceSettings) -> None:
        try:
            # ``ignored``: stored content of a later version. It is kept, and it is not a problem.
            shown = dataclasses.replace(settings, ignored={})
            _, problems = ref.reference_settings_from_json(ref.reference_settings_to_json(shown))
        except Exception as exc:
            problems = [f"{type(exc).__name__}: {exc}"]
        if problems:
            self.host.warn(SOURCE, f"Reference data settings not changed: {'; '.join(problems)}")
            return
        self.settings = settings
        session = self.host.session
        self.host.write_task(
            "session.json reference settings",
            # In the writer thread, from the newest session.json: no other change is lost.
            lambda: session.update(extra=ref.with_reference_settings(session.info.extra, settings)),
        )
        self.host.emit(out.ReferenceSettingsChanged(self.host.now_ns(), settings))

    def enter(self, c: cmd.EnterReference) -> None:
        """The reference panel: the values, or "no reading", of the record ``c.number`` (None:
        the last record)."""
        number = self.host.labels.last if c.number is None else c.number
        if not self.capture_mode:
            self._refuse(number, "", c.request, CAPTURE_ONLY_TEXT)
            return
        entry = None if number is None else self.host.labels.get(number)
        if number is None or entry is None:
            text = (
                NO_RECORD_TEXT
                if number is None
                else f"Reference data: record {number} is not a recent record of this run of the "
                "app. Use the shot browser."
            )
            self._refuse(number, "", c.request, text)
            return
        settings, values, utc = self.settings, c.values, self.host.utc_text()

        def make(reference: Reference) -> Command:
            if values is None:
                return ref.set_no_reading(
                    reference, utc=utc, source=MANUAL, device=settings.device, ball=settings.ball
                )
            _check_values(values)
            return ref.set_values(
                reference,
                values,
                utc=utc,
                source=MANUAL,
                device=settings.device,
                ball=settings.ball,
            )

        self._change(_Change(number, entry.kind, c.request, make))

    def undo(self, c: cmd.UndoReference) -> None:
        """Undo the last change of the main window. A second undo is the redo."""
        target = self._undo_target()
        number = c.number if target is None else target.number
        problem = None
        if target is None or self.host.labels.get(target.number) is None:
            problem = NOTHING_TO_UNDO_TEXT
        elif c.number is not None and c.number != target.number:
            problem = (
                f"Nothing to undo for record {c.number}: the last change of the reference panel is "
                f"of record {target.number}. Use the shot browser to change that record."
            )
        elif target.failed:
            problem = (
                f"Nothing to undo: the last change of the reference panel (record {number}) was "
                "not written. The data in the file did not change."
            )
        if target is None or problem is not None:
            self._refuse(number, "", c.request, problem or NOTHING_TO_UNDO_TEXT)
            return
        utc = self.host.utc_text()

        def make(reference: Reference) -> Command:
            # Also in the writer thread, after the change before it.
            if target.unchanged:
                raise LookupError("the last entry changed nothing. Push Undo again.")
            if target.mark is None or _mark(reference) != target.mark:
                raise LookupError(
                    "nothing to undo: the data changed after the last change of the reference "
                    "panel (for example in the shot browser). Use the undo of the shot browser."
                )
            return ref.undo(reference, utc=utc, history_source=MANUAL)

        self._change(_Change(target.number, target.kind, c.request, make, undo=True))

    def _undo_target(self) -> _Change | None:
        """The last change of the main window. An entry that changed nothing, and an undo that
        was not written, do not count."""
        change = self._last_change
        while change is not None and (change.unchanged or (change.failed and change.undo)):
            change = change.previous
        return change

    def edit(self, c: cmd.EditRecordReference) -> None:
        """The shot browser changed the reference data of a record of this session. The browser
        made the command from the file; the storage writer compares it with the file again."""
        try:
            entry = self.host.labels.get(c.number)
            if c.folder is None or not _same_folder(c.folder, self.host.session.folder):
                raise ValueError(
                    f"the command is for the session folder {getattr(c.folder, 'name', None)!r}, "
                    "not for the running session"
                )
            if c.kind not in names.RECORD_KINDS or not isinstance(c.command, Command):
                raise ValueError(f"bad change of the reference data (kind {c.kind!r})")
            if entry is not None and entry.kind != c.kind:
                raise ValueError(f"record {c.number} is a {entry.kind} record, not {c.kind}")
            change = _Change(c.number, c.kind, 0, lambda _r: c.command, c.command, done=c.done)
            known = self._known(c.number)
            expected = None
            if known is not None:
                # A conflict: the browser did not see the last change. The writer refuses it.
                with contextlib.suppress(ref.ConflictError):
                    expected = ref.apply_command(known, c.command)
            if expected is not None and expected is not known:
                self._states[c.number] = expected
                change.advanced = True
            self._accept(change, expected)
        except Exception as exc:
            _set_exception(c.done, exc)
            self.host.warn(SOURCE, f"reference data of record {c.number} not written: {exc}")

    # ------------------------------------------------------------------ records

    def record_added(self, number: int) -> None:
        """A record is complete (its write can still wait)."""
        self._records.add(number)
        self._emit_count()

    def record_given(self, number: int, problem: str | None = None) -> None:
        """The core gave the record to the storage writer: its changes follow it. ``problem``:
        the writer did not take the record."""
        waiting = self._waiting.pop(number, [])
        if problem is None:
            for change in waiting:
                self._submit(change)
        elif waiting:
            first, *others = waiting
            self._failed(first, f"the record was not written: {problem}", others)
            for change in others:
                self._failed(change, problem)

    def record_written(self, number: int, ok: bool) -> None:
        if not ok:
            self._records.discard(number)
            self._emit_count()

    def on_task(self, result: WriteResult) -> bool:
        """The result of a writer task. False: the task is not of the reference data."""
        if result.name == COUNT_TASK:
            self._on_count(result)
            return True
        number = task_number(result.name)
        if number is None:
            return False
        if result.rename_pending:
            return True  # the change waits for the rename; its result comes later
        flights = self._flights.get(number, [])
        if not flights:
            log.warning("a result without a change: %s", result.name)
            return True
        change = flights.pop(0)  # the writer does the changes of one record in order
        if result.ok and isinstance(result.value, Reference):
            if not flights:
                self._states[number] = result.value
            self._written(change, result.value)
        else:
            # The changes that were made from the state of this one cannot be written.
            others = [c for c in flights if c.advanced and c.lost is None]
            self._failed(change, _reason(change, result.error), others)
        return True

    def end(self) -> None:
        """The last step of the session end: each open record went to the writer. A change that
        still waits is lost: tell it."""
        for number in list(self._waiting):
            self.record_given(number, "the session ended")

    def unwritten(self) -> list[str]:
        """After the close of the storage writer: the changes that were not written and whose
        result did not reach the core (it had ended)."""
        texts = []
        for number, flights in self._flights.items():
            reason, others = None, 0  # of the first change that was not written
            for change in flights:
                future = change.future
                if change.lost is not None:
                    continue  # it is in the warning of an earlier change
                if future is None or not future.done():
                    problem = "the storage writer did not write it"
                elif (exc := future.exception()) is not None:
                    problem = str(exc)
                else:
                    continue
                if reason is None:
                    reason = problem
                elif change.advanced:
                    others += 1
                else:
                    texts.append(_not_written_text(number, problem))
            if reason is not None:
                texts.append(_not_written_text(number, reason, others))
        return texts

    def refuse_after_end(
        self, c: cmd.EnterReference | cmd.UndoReference | cmd.EditRecordReference
    ) -> None:
        """A change that came after the session end (any thread)."""
        if isinstance(c, cmd.EditRecordReference):
            _set_exception(c.done, RuntimeError(ENDED_TEXT))
            return
        number = c.number if isinstance(c, cmd.EnterReference) else None
        self._refuse(number, "", c.request, ENDED_TEXT)

    # ------------------------------------------------------------------ work

    def _known(self, number: int) -> Reference | None:
        """The state of the record as the core knows it, or None. A record of this run starts
        without reference data. A record of the earlier part of a continued session can have
        reference data: the file tells it."""
        if number in self._states:
            return self._states[number]
        if number in self._earlier:
            return None
        return ref.EMPTY if self.host.labels.get(number) is not None else None

    def _change(self, change: _Change) -> None:
        """A change of the main window. When it changes something, it is the last change."""
        number, kind, request = change.number, change.kind, change.request
        known = self._known(number)
        expected: Reference | None = None
        entry = self.host.labels.get(number)
        if entry is not None and entry.state == FAILED:
            text = f"record {number} was not written: it cannot have reference data."
            self._refuse(number, kind, request, text)
            return
        if known is not None:
            try:
                change.command = change.make(known)
                expected = ref.apply_command(known, change.command)
            except Exception as exc:  # a bad value, nothing to undo
                self._refuse(number, kind, request, f"Reference data of record {number}: {exc}")
                return
            if expected is known:
                text = f"record {number}: the reference data did not change"
                self._emit(change, known, True, False, text)
                return
            self._states[number] = expected
            change.advanced = True
            change.mark = _mark(expected)
        change.previous, self._last_change = self._last_change, change
        self._accept(change, expected)

    def _accept(self, change: _Change, expected: Reference | None) -> None:
        number = change.number
        entry = self.host.labels.get(number)
        waits = entry is not None and entry.state == OPEN
        text = f"record {number}: the reference data waits for the record" if waits else ""
        self._emit(change, expected, True, True, text)
        if waits:
            self._waiting.setdefault(number, []).append(change)
        else:
            self._submit(change)

    def _submit(self, change: _Change) -> None:
        writer = self._writer()
        try:
            if change.command is not None:
                future = writer.submit_reference_command(change.number, change.kind, change.command)
            else:
                future = self._submit_read(writer, change)
        except Exception as exc:  # the writer is closed
            self._failed(change, str(exc))
            return
        change.future = future
        self._flights.setdefault(change.number, []).append(change)
        if change.done is not None:
            done = change.done
            future.add_done_callback(lambda f: _copy(f, done))

    def _submit_read(self, writer: Any, change: _Change) -> Future[Any]:
        """The state is not known: a writer task reads the file, makes the command and writes
        it."""
        folder = names.record_path(self.host.session.folder, change.number, change.kind)
        future: Future[Any] = Future()

        def run() -> Reference:
            try:
                current = ref.read_reference(folder).reference
                new = ref.write_command(folder, change.make(current))
                change.mark = _mark(new)
                change.unchanged = len(new.history) == len(current.history)
            except Exception as exc:
                future.set_exception(exc)
                raise
            future.set_result(new)
            return new

        writer.submit_task(run, name=f"{ref.REFERENCE_FILE} of record {change.number} (read first)")
        return future

    def _written(self, change: _Change, reference: Reference) -> None:
        number = change.number
        if not change.unchanged:
            change.previous = None
        if ref.has_data(reference):
            self._with_data.add(number)
        else:
            self._with_data.discard(number)
        self._emit(change, reference, True, False, f"record {number}: reference data written")
        self._emit_count()

    def _failed(self, change: _Change, reason: str, others: Sequence[_Change] = ()) -> None:
        """``others``: the changes that are lost with this one. Its warning tells them too."""
        change.failed = True
        if change.advanced:
            self._states[change.number] = None  # the next change reads the file first
        for other in others:
            other.lost = reason
        text = _not_written_text(change.number, change.lost or reason, len(others))
        if change.done is not None:
            _set_exception(change.done, RuntimeError(text))
        if change.lost is None:
            self.host.warn(SOURCE, text)
        self._emit(change, None, False, False, text)

    def _refuse(self, number: int | None, kind: str, request: int, text: str) -> None:
        self.host.warn(SOURCE, text)
        now = self.host.now_ns()
        self.host.emit(out.ReferenceChanged(now, number, kind, None, False, request, False, text))

    def _emit(
        self, change: _Change, reference: Reference | None, ok: bool, queued: bool, text: str
    ) -> None:
        self.host.emit(
            out.ReferenceChanged(
                self.host.now_ns(),
                change.number,
                change.kind,
                reference,
                ref.has_data(reference),
                change.request,
                ok,
                text,
                queued,
            )
        )

    def _on_count(self, result: WriteResult) -> None:
        count = result.value
        if not result.ok or not isinstance(count, DiskCount):
            self.host.warn(
                SOURCE, f"the records with reference data are not counted: {result.error}"
            )
            return
        self._records |= count.records
        self._with_data |= count.with_data
        for text in count.problems:
            self.host.warn(SOURCE, text)
        self._emit_count()

    def _emit_count(self) -> None:
        with_data = len(self._with_data & self._records)
        self.host.emit(out.ReferenceCount(self.host.now_ns(), with_data, len(self._records)))


def _check_values(values: Any) -> None:
    if not isinstance(values, Mapping) or not all(
        isinstance(v, ReferenceValue) for v in values.values()
    ):
        raise ValueError("the values are not reference values")


def _mark(reference: Reference) -> tuple[int, str, str] | None:
    """The last history entry: its position, its time and its source."""
    if not reference.history:
        return None
    last = reference.history[-1]
    return len(reference.history), last.utc, last.source


def _not_written_text(number: int, reason: str, others: int = 0) -> str:
    """``others``: the later changes of the record that are lost too."""
    text = f"The reference data of record {number} was not written: {reason.rstrip('.')}."
    if others:
        what = "change" if others == 1 else f"{others} changes"
        text += f" The {what} after it {'was' if others == 1 else 'were'} not written either."
    return text


def _reason(change: _Change, error: str | None) -> str:
    """The exception text without the name of the task."""
    exc = change.future.exception() if change.future is not None and change.future.done() else None
    return str(exc) if exc is not None else error or "not known"


def _same_folder(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _set_exception(future: Future[Any], exc: BaseException) -> None:
    if not future.done() and future.set_running_or_notify_cancel():
        future.set_exception(exc)


def _copy(source: Future[Any], target: Future[Any]) -> None:
    """The outcome of the write for the shot browser (the writer thread calls it)."""
    exc = source.exception()
    if exc is not None:
        _set_exception(target, exc)
    elif not target.done() and target.set_running_or_notify_cancel():
        target.set_result(source.result())
