"""Changes of the reference data (reference.json) from the shot browser (issue #140; shot
record format section 5.10.5).

This is the pattern of ``annotation_edit.py``. The browser reads the file (``read``), makes a
``Command`` with the builders of ``flopshot.storage.reference`` and gives it to ``submit``:

- **A session that the app records now** (``running``): the command goes through the core to the
  storage writer of the session (``RunningSession.submit_reference_command``). The editor waits
  for the result, at most ``timeout_s``.
- **A different session**: the editor takes the session lock for the time of one write. If a
  different app holds the lock, the record does not change and the result tells the user.

A ``ConflictError`` (the file changed after the browser read it) gives a result that is not ok:
the browser reads the file again and shows the new data.
"""

from __future__ import annotations

import concurrent.futures
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from flopshot.dataset.annotation_edit import RUNNING_TIMEOUT_S, _error, _reason, _summary
from flopshot.dataset.edit import EditResult, RunningSession
from flopshot.dataset.index import RecordSummary, same_folder
from flopshot.storage import reference as ref
from flopshot.storage.events import utc_now
from flopshot.storage.lock import SessionInUseError, SessionLock
from flopshot.storage.reader import FormatError, read_session_info
from flopshot.storage.reference import Command, Reference, ReferenceSettings, ReferenceValue

BROWSER = "browser"  # the source of the history entries

CONFLICT_TEXT = (
    "The reference data of record {number} changed after it was read (a different program or "
    "window changed it). Nothing was written. Look at the new data and do the change again."
)


@dataclass(frozen=True, slots=True)
class ReferenceData:
    """The reference data of a record, the problems of its file, and the settings of its
    session (the units, the device and the ball type for a new value)."""

    reference: Reference
    problems: tuple[str, ...]
    settings: ReferenceSettings


def set_values(
    data: ReferenceData, values: Mapping[str, ReferenceValue], *, utc: str | None = None
) -> Command:
    """The command for the values that a person typed in the browser. A record that has
    reference data keeps its device and its ball type."""
    device, ball = _identity(data)
    return ref.set_values(
        data.reference,
        values,
        utc=utc or utc_now(),
        source="manual",
        device=device,
        ball=ball,
        history_source=BROWSER,
    )


def set_no_reading(data: ReferenceData, *, utc: str | None = None) -> Command:
    device, ball = _identity(data)
    return ref.set_no_reading(
        data.reference,
        utc=utc or utc_now(),
        source="manual",
        device=device,
        ball=ball,
        history_source=BROWSER,
    )


def clear(data: ReferenceData, *, utc: str | None = None) -> Command:
    return ref.clear(data.reference, utc=utc or utc_now(), history_source=BROWSER)


def undo(data: ReferenceData, *, utc: str | None = None) -> Command:
    """``LookupError`` or ``ConflictError`` if there is no change to undo."""
    return ref.undo(data.reference, utc=utc or utc_now(), history_source=BROWSER)


def _identity(data: ReferenceData) -> tuple[ref.Device, str | None]:
    if ref.has_data(data.reference):
        return data.reference.state.device, data.reference.state.ball
    return data.settings.device, data.settings.ball


class ReferenceEditor:
    """Reads the reference data of a record and sends commands (see the module text).

    ``running``: the session that the app records now, or None."""

    def __init__(self, running: RunningSession | None = None) -> None:
        self.running = running
        self.timeout_s = RUNNING_TIMEOUT_S

    def read(self, session_folder: Path, record_dir: Path) -> ReferenceData:
        """``FormatError`` or ``OSError`` if the file of the record cannot be read: the browser
        must not write such a record. A bad session.json gives the default settings."""
        result = ref.read_reference(Path(record_dir))
        settings = ReferenceSettings()
        problems = result.problems
        try:
            settings, more = ref.read_reference_settings(read_session_info(Path(session_folder)))
            problems = (*problems, *more)
        except (OSError, FormatError) as exc:
            problems = (*problems, f"session.json: {exc}")
        return ReferenceData(result.reference, problems, settings)

    def submit(
        self, session_folder: Path, number: int, kind: str, record_dir: Path, command: Command
    ) -> EditResult:
        """Write one command to reference.json of one record. Never raises for an error of the
        write: the result is not ok and ``text`` tells why."""
        summary = _summary(Path(session_folder), number, kind, Path(record_dir))
        running = self.running
        if running is not None and same_folder(summary.session_folder, running.folder):
            return self._submit_running(running, summary, command)
        return self._write_locked(summary, command)

    def _submit_running(
        self, running: RunningSession, summary: RecordSummary, command: Command
    ) -> EditResult:
        utc = command.utc
        try:
            future = running.submit_reference_command(summary.number, summary.kind, command)
        except Exception as exc:  # the session ended, the writer is closed
            return _error(utc, summary, f"record {summary.number}: not sent: {exc}")
        try:
            future.result(self.timeout_s)
        except concurrent.futures.TimeoutError:
            # The command waits in the writer (for example a pending rename of the record).
            return EditResult(utc, submitted=(summary,))
        except ref.ConflictError:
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
                f"app has it open). The reference data was not changed. ({exc})"
            )
            return _error(utc, summary, text)
        except OSError as exc:
            return _error(utc, summary, f"{folder.name}: cannot take the session lock: {exc}")
        try:
            ref.write_command(summary.folder, command)
        except ref.ConflictError:
            return _error(utc, summary, CONFLICT_TEXT.format(number=summary.number))
        except (OSError, FormatError, ValueError) as exc:
            return _error(utc, summary, f"record {summary.number}: {_reason(exc)}")
        finally:
            lock.release()
        return EditResult(utc, written=(summary,))
