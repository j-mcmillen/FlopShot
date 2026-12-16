"""Changes of the image labels (annotations.json) from the tools (format section 5.9.9).

The tools (the labelling view, the review queue, a VLM batch run) make a ``Command`` with the
builders of ``flopshot.storage.annotations`` and give it to ``AnnotationEditor.submit``. The
editor sends it on the correct path:

- **A session that the app records now** (``running``): the command goes to the storage
  writer of the session (``RunningSession.submit_annotation_command``), in order with the
  other writes of the session. The editor waits for the result. If the rename of the record
  folder waits (format section 3), the command waits too: after ``timeout`` the result tells
  that the command was sent and is not written yet.
- **A different session**: the editor takes the session lock for the time of one write
  (``storage.lock``), and writes with ``write_command``. If a different app holds the lock, the
  record does not change and the result tells the user.

Each command is one write, all or nothing. A ``ConflictError`` (a different program changed
the items after the tool read the file) gives a result that is not ok, with a text for the
user: the tool reads the file again (``read``) and shows the new state.

This is the pattern of ``edit.py`` (labels.json). The ``RecordSummary`` objects in the result
are small: only ``session_folder``, ``number``, ``kind`` and ``folder`` have true values. The
tool reads the image labels again after a change; ``EditResult`` does not carry them.
"""

from __future__ import annotations

import concurrent.futures
from pathlib import Path
from typing import Literal

from flopshot.dataset.edit import EditError, EditResult, RunningSession
from flopshot.dataset.index import RecordSummary, same_folder
from flopshot.storage import names
from flopshot.storage.annotations import (
    Command,
    ConflictError,
    ReadResult,
    read_annotations,
    write_command,
)
from flopshot.storage.lock import SessionInUseError, SessionLock
from flopshot.storage.reader import FormatError

#: The time that ``submit`` waits for the storage writer of the running session (seconds).
RUNNING_TIMEOUT_S = 30.0

CONFLICT_TEXT = (
    "The image labels of record {number} changed after they were read (a different program "
    "or window changed them). Nothing was written. Read the labels again and do the change "
    "again."
)


class AnnotationEditor:
    """Reads the image labels of a record and sends commands (see the module text).

    ``running`` can change at any time (the UI sets it when a session starts or ends).
    """

    def __init__(self, running: RunningSession | None = None) -> None:
        self.running = running
        self.timeout_s = RUNNING_TIMEOUT_S

    def read(self, record_dir: Path) -> ReadResult:
        """The image labels of a record (``read_annotations``). ``FormatError`` or ``OSError``
        if the file cannot be read: the tool must not write such a record."""
        return read_annotations(Path(record_dir))

    def submit(
        self,
        session_folder: Path,
        number: int,
        kind: str,
        record_dir: Path,
        command: Command,
    ) -> EditResult:
        """Write one command to annotations.json of one record. Never raises for an error of
        the write: the result is not ok and ``text`` tells why."""
        session_folder = Path(session_folder)
        record_dir = Path(record_dir)
        summary = _summary(session_folder, number, kind, record_dir)
        running = self.running
        if running is not None and same_folder(session_folder, running.folder):
            return self._submit_running(running, summary, command)
        return self._write_locked(summary, command)

    # ------------------------------------------------------------ work

    def _submit_running(
        self, running: RunningSession, summary: RecordSummary, command: Command
    ) -> EditResult:
        utc = command.utc
        try:
            future = running.submit_annotation_command(summary.number, summary.kind, command)
        except Exception as exc:  # the session ended, the writer is closed
            return _error(utc, summary, f"record {summary.number}: not sent: {exc}")
        try:
            future.result(self.timeout_s)
        except concurrent.futures.TimeoutError:
            # The command waits in the writer (for example a pending rename of the record).
            return EditResult(utc, submitted=(summary,))
        except ConflictError:
            return _error(utc, summary, CONFLICT_TEXT.format(number=summary.number))
        except Exception as exc:
            return _error(utc, summary, f"record {summary.number}: {_reason(exc)}")
        return EditResult(utc, written=(summary,))

    def _write_locked(self, summary: RecordSummary, command: Command) -> EditResult:
        utc = command.utc
        folder = summary.session_folder
        try:
            lock = SessionLock.acquire(folder)
        except SessionInUseError as exc:
            text = (
                f"{folder.name}: the session is open in a FlopShot app (it records, or another "
                f"app has it open). The image labels were not changed. ({exc})"
            )
            return _error(utc, summary, text)
        except OSError as exc:
            return _error(utc, summary, f"{folder.name}: cannot take the session lock: {exc}")
        try:
            write_command(summary.folder, command)
        except ConflictError:
            return _error(utc, summary, CONFLICT_TEXT.format(number=summary.number))
        except (OSError, FormatError, ValueError) as exc:
            return _error(utc, summary, f"record {summary.number}: {_reason(exc)}")
        finally:
            lock.release()
        return EditResult(utc, written=(summary,))


def _reason(exc: BaseException) -> str:
    if isinstance(exc, ValueError | RuntimeError):
        return str(exc)
    return f"{type(exc).__name__}: {exc}"


def _error(utc: str, summary: RecordSummary, text: str) -> EditResult:
    return EditResult(utc, errors=(EditError(summary, text),))


def _summary(session_folder: Path, number: int, kind: str, record_dir: Path) -> RecordSummary:
    """A small ``RecordSummary`` for the result (only the identity of the record is true)."""
    if kind not in names.RECORD_KINDS:
        raise ValueError(f"bad record kind {kind!r}")
    record_kind: Literal["shot", "missed"] = "shot" if kind == names.SHOT else "missed"
    return RecordSummary(
        session_folder=session_folder,
        session_name=session_folder.name,
        session_start_utc="",
        number=number,
        kind=record_kind,
        folder=record_dir,
        created_utc="",
        verdict=None,
        failed_checks=(),
        trigger=None,
        club=None,
        ball=None,
        player=None,
        note=None,
        false_trigger=False,
        bad_capture=False,
        real_shot=False,
        status_a=None,
        status_b=None,
    )
