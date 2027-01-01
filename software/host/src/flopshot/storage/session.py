"""Sessions: the session folder, session.json, record numbers (shot record format, 4 and 6).

- ``Session.create`` makes the folder ``YYYY-MM-DD_hhmmss_<name>`` (local start time; a new
  name with ``-2``, ``-3`` ... if the folder exists), ``records/``, ``orphans/``, writes
  session.json and the ``session_start`` event.
- ``Session.open`` opens an existing session again (a restart of the app). It completes each
  ``.partial`` record whose main JSON file exists and is valid (the writer writes that file
  last, after all the other files), and removes old temporary files.
- An open session holds the lock of ``session.lock`` (``lock.py``). A second ``Session`` on the
  same folder gets ``SessionInUseError``.
- ``allocate_record`` gives the next record number and makes its ``.partial`` folder at once.
  Thus the number is on the disk from the start of the record: it is never used again, also
  if the record stays ``.partial`` or the app stops before the writer starts it. A number that
  has a folder of any kind (``<n>_*``) is not used.
- Each change of the session data rewrites session.json atomically. The record numbers have
  their own lock, so a slow session.json write does not stop ``allocate_record``.
- ``end`` writes ``end_utc`` and the counts, and the ``session_end`` event.
- A data root path longer than ``MAX_DATA_ROOT_CHARS`` gives a warning (``warnings`` and the
  log): Windows can refuse long paths.

The link.log file of the session is ``link_log_path``; ``open_link_log`` gives the writer of
the link package (``flopshot.link.linklog.LinkLog``).
"""

from __future__ import annotations

import copy
import dataclasses
import logging
import os
import platform
import re
import threading
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from flopshot.link.clock import AppClock, format_utc_us, parse_utc
from flopshot.link.linklog import LinkLog
from flopshot.storage import names
from flopshot.storage.events import EventLog, utc_now
from flopshot.storage.fileio import error_cause, fsync_dir, rename_with_retry, write_json_atomic
from flopshot.storage.lock import SessionInUseError as SessionInUseError
from flopshot.storage.lock import SessionLock
from flopshot.storage.model import (
    FORMAT_CALIBRATION,
    FORMAT_RECORD,
    AppInfo,
    CameraDevice,
    SessionCounts,
    SessionInfo,
    SessionNotes,
)
from flopshot.storage.reference import REFERENCE_FILE
from flopshot.storage.results import parse_analysis_file_name

log = logging.getLogger(__name__)

MAX_NAME_SUFFIX = 999
MAX_DATA_ROOT_CHARS = 150
"""Longer data root paths give a warning. The longest path below the data root has about
104 characters; Windows refuses paths of 260 characters or more without LongPathsEnabled."""
EVENT_SOURCE = "storage"


def default_data_root() -> Path:
    """``%USERPROFILE%\\FlopShot\\data`` (format section 4). The settings can give another."""
    return Path.home() / "FlopShot" / "data"


def data_root_warning(data_root: Path) -> str | None:
    """A warning text if the data root path is too long for Windows without long paths."""
    text = str(Path(data_root).absolute())
    if len(text) <= MAX_DATA_ROOT_CHARS:
        return None
    return (
        f"The data root path has {len(text)} characters (more than {MAX_DATA_ROOT_CHARS}). "
        "Windows can refuse the longest file paths of a record. Use a shorter data root."
    )


def computer_name() -> str:
    return os.environ.get("COMPUTERNAME") or platform.node() or ""


def _utc_text(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise ValueError("start must be a time with a time zone")
    delta = dt.astimezone(UTC) - datetime(1970, 1, 1, tzinfo=UTC)
    return format_utc_us((delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds)


@dataclass(frozen=True, slots=True)
class _CompletePartial:
    """A ``.partial`` folder with a complete record: only the rename did not occur."""

    path: Path
    final: Path
    what: str
    """The record in the messages, for example ``record 1 (shot)``."""
    event: Callable[[], object]
    """Adds the event of the completion."""
    record: int | None = None
    """The number of a shot or missed-shot record; None for a calibration record."""


class Session:
    """One open session. Use ``Session.create`` or ``Session.open``.

    Thread-safe. The storage writer does the file writes of the core
    (``StorageWriter.submit_session_update``); the other methods are for the start and the end.
    """

    def __init__(
        self,
        folder: Path,
        info: SessionInfo,
        events: EventLog,
        lock: SessionLock | None = None,
    ) -> None:
        self.folder = Path(folder)
        self._info = info
        self.events = events
        self._file_lock = lock
        self._info_lock = threading.Lock()  # _info and session.json
        self._number_lock = threading.Lock()  # _last_number and the record folders
        self._last_number = last_record_number(self.folder)
        self._last_cal_number = last_calibration_number(self.folder)
        self._ended = False
        self.warnings: list[str] = []
        warning = data_root_warning(self.folder.parent)
        if warning:
            log.warning("%s", warning)
            self.warnings.append(warning)

    # ------------------------------------------------------------ create and open

    @classmethod
    def create(
        cls,
        data_root: Path | None,
        name: str,
        *,
        players: Iterable[str] = (),
        notes: SessionNotes | None = None,
        controller: dict[str, Any] | None = None,
        cameras: dict[str, CameraDevice | None] | None = None,
        camera_settings: dict[str, dict[str, Any] | None] | None = None,
        app: AppInfo | None = None,
        computer: str | None = None,
        start: datetime | None = None,
        session_id: str | None = None,
        now: Callable[[], str] = utc_now,
        extra: Mapping[str, Any] | None = None,
    ) -> Session:
        """Make a new session folder in ``data_root`` (default: ``default_data_root()``).

        ``start``: the start time with a time zone (default: now). The folder name uses its
        local time; session.json uses its UTC time. ``extra``: more fields of session.json,
        written with the first version of the file (for example the synthetic mark of
        format section 6.1, ``flopshot.synth``).
        """
        root = Path(data_root) if data_root is not None else default_data_root()
        root.mkdir(parents=True, exist_ok=True)
        start = start or datetime.now(UTC)
        start_utc = _utc_text(start)
        local = start.astimezone()
        folder = None
        for suffix in range(1, MAX_NAME_SUFFIX + 1):
            candidate = root / names.session_folder_name(local, name, suffix)
            try:
                candidate.mkdir()
            except FileExistsError:
                continue
            folder = candidate
            break
        if folder is None:
            raise FileExistsError(f"no free session folder name for {name!r} in {root}")
        lock = SessionLock.acquire(folder)
        try:
            return cls._create_in(
                folder,
                lock,
                name=name,
                start_utc=start_utc,
                players=players,
                notes=notes,
                controller=controller,
                cameras=cameras,
                camera_settings=camera_settings,
                app=app,
                computer=computer,
                session_id=session_id,
                now=now,
                extra=dict(extra or {}),
            )
        except BaseException:
            lock.release()
            raise

    @classmethod
    def _create_in(
        cls,
        folder: Path,
        lock: SessionLock,
        *,
        name: str,
        start_utc: str,
        players: Iterable[str],
        notes: SessionNotes | None,
        controller: dict[str, Any] | None,
        cameras: dict[str, CameraDevice | None] | None,
        camera_settings: dict[str, dict[str, Any] | None] | None,
        app: AppInfo | None,
        computer: str | None,
        session_id: str | None,
        now: Callable[[], str],
        extra: dict[str, Any] | None = None,
    ) -> Session:
        (folder / names.RECORDS_DIR).mkdir()
        (folder / names.ORPHANS_DIR).mkdir()
        info = SessionInfo(
            session_id=session_id or str(uuid.uuid4()),
            name=name,
            start_utc=start_utc,
            computer=computer if computer is not None else computer_name(),
            app=app or AppInfo.current(),
            controller=controller,
            cameras=dict(cameras or {}),
            camera_settings=dict(camera_settings or {}),
            players=list(players),
            notes=notes or SessionNotes(),
            extra=dict(extra or {}),
        )
        write_json_atomic(folder / names.SESSION_JSON, info.to_json())
        fsync_dir(folder.parent)
        events = EventLog(folder / names.EVENTS_JSONL, now=now)
        try:
            events.session_start(start_utc)
        except BaseException:
            events.close()
            raise
        return cls(folder, info, events, lock)

    @classmethod
    def open(cls, folder: Path, *, now: Callable[[], str] = utc_now) -> Session:
        """Open an existing session again, for example after a restart of the app.

        ``SessionInUseError`` if another app (or Session object) has it open. ``end_utc``
        becomes null again (the session is open) and a ``session_start`` event with
        ``"resume": true`` is added. Then each complete ``.partial`` record is completed
        (``complete_partial_records``). The next record number follows the highest number in
        ``records/``, ``.partial`` folders included.
        """
        from flopshot.storage.reader import read_session_info

        folder = Path(folder)
        if not (folder / names.SESSION_JSON).is_file():
            raise FileNotFoundError(f"no {names.SESSION_JSON} in {folder}")
        lock = SessionLock.acquire(folder)
        events: EventLog | None = None
        try:
            info = read_session_info(folder)
            (folder / names.RECORDS_DIR).mkdir(exist_ok=True)
            (folder / names.ORPHANS_DIR).mkdir(exist_ok=True)
            remove_stale_temp_files(folder)
            events = EventLog(folder / names.EVENTS_JSONL, now=now)
            session = cls(folder, info, events, lock)
            utc = now()
            session._set_info(dataclasses.replace(info, end_utc=None))
            events.session_start(utc, resume=True)
        except BaseException:
            if events is not None:
                events.close()
            lock.release()
            raise
        session.complete_partial_records()
        return session

    # ------------------------------------------------------------ properties

    @property
    def info(self) -> SessionInfo:
        """A copy of the session data."""
        with self._info_lock:
            return copy.deepcopy(self._info)

    @property
    def session_id(self) -> str:
        return self._info.session_id

    @property
    def records_dir(self) -> Path:
        return self.folder / names.RECORDS_DIR

    @property
    def orphans_dir(self) -> Path:
        return self.folder / names.ORPHANS_DIR

    @property
    def link_log_path(self) -> Path:
        return self.folder / names.LINK_LOG

    @property
    def events_path(self) -> Path:
        return self.folder / names.EVENTS_JSONL

    @property
    def ended(self) -> bool:
        return self._ended

    def open_link_log(self, clock: AppClock) -> LinkLog:
        """The link.log writer of the link package for this session (it appends)."""
        return LinkLog(self.link_log_path, clock)

    # ------------------------------------------------------------ record numbers

    @property
    def last_record_number(self) -> int:
        with self._number_lock:
            return self._last_number

    def allocate_record(self, kind: str) -> int:
        """The next record number. Makes ``<number>_<kind>.partial/`` at once (format 4.1).

        A number that has a record folder of any kind, finished or ``.partial``, is skipped.
        """
        if kind not in names.RECORD_KINDS:
            raise ValueError(f"bad record kind {kind!r}")
        with self._number_lock:
            self._check_open()
            number = self._last_number + 1
            while True:
                if self._number_used(number):
                    number += 1
                    continue
                path = names.record_path(self.folder, number, kind, partial=True)
                try:
                    path.mkdir()
                except FileExistsError:
                    number += 1
                    continue
                break
            self._last_number = number
        fsync_dir(self.records_dir)
        return number

    def allocate_calibration(self) -> int:
        """Allocate the next calibration record number and create ``<n>_calibration.partial/``."""
        cal_dir = self.folder / names.CALIBRATIONS_DIR
        with self._number_lock:
            self._check_open()
            cal_dir.mkdir(exist_ok=True)
            number = self._last_cal_number + 1
            while True:
                exists = any(
                    names.calibration_path(self.folder, number, partial).exists()
                    for partial in (False, True)
                )
                if exists:
                    number += 1
                    continue
                path = names.calibration_path(self.folder, number, partial=True)
                try:
                    path.mkdir()
                except FileExistsError:
                    number += 1
                    continue
                break
            self._last_cal_number = number
        fsync_dir(cal_dir)
        return number

    def _number_used(self, number: int) -> bool:
        return any(
            names.record_path(self.folder, number, kind, partial).exists()
            for kind in names.RECORD_KINDS
            for partial in (False, True)
        )

    def complete_partial_records(self) -> list[int]:
        """Rename each ``.partial`` record whose main JSON file exists and is valid.

        The writer writes shot.json, missed.json or calibration.json last, after it wrote and
        fsynced all other files. Thus such a folder is complete; only its rename did not occur
        (a stop of the app, or a rename that Windows refused). For each completed record a
        ``record`` event (a calibration record: a ``calibration`` event) with
        ``"recovered": true`` is added. Returns the numbers of the shot and missed-shot
        records. Call it only while no storage writer of this session runs (``open`` and
        ``end`` call it).
        """
        done: list[int] = []
        for item in self._complete_partials():
            if item.final.exists():
                log.warning("%s: %s exists; the .partial folder stays", item.path, item.final.name)
                continue
            try:
                rename_with_retry(item.path, item.final)
            except OSError as exc:
                text = f"{item.what} stays .partial: {error_cause(exc)}"
                log.warning("%s", text)
                self._event_error(text)
                continue
            fsync_dir(item.final.parent)
            if item.record is not None:
                done.append(item.record)
            try:
                item.event()
            except (OSError, ValueError):
                log.exception("could not write the completion event of %s", item.final.name)
        return done

    def _complete_partials(self) -> Iterator[_CompletePartial]:
        """The ``.partial`` folders that are complete: the records, then the calibrations."""
        from flopshot.storage.reader import list_records

        for ref in list_records(self.folder, partial=True):
            verdict = _complete_record_verdict(ref.path, ref.number, ref.kind)
            if verdict is False:
                continue
            yield _CompletePartial(
                ref.path,
                names.record_path(self.folder, ref.number, ref.kind),
                f"record {ref.number} ({ref.kind})",
                partial(self.events.record, ref.number, ref.kind, verdict, recovered=True),
                record=ref.number,
            )
        cal_dir = self.folder / names.CALIBRATIONS_DIR
        for entry in sorted(cal_dir.iterdir()) if cal_dir.is_dir() else ():
            parsed = names.parse_calibration_folder(entry.name)
            if parsed is None or not parsed.partial or not entry.is_dir():
                continue
            status = _complete_calibration_status(entry, parsed.number)
            if status is False:
                continue
            yield _CompletePartial(
                entry,
                names.calibration_path(self.folder, parsed.number),
                f"calibration {parsed.number}",
                partial(self.events.calibration, parsed.number, status, recovered=True),
            )

    def _event_error(self, text: str) -> None:
        try:
            self.events.error(EVENT_SOURCE, text)
        except (OSError, ValueError):
            log.exception("could not write an error event")

    # ------------------------------------------------------------ session data

    def update(self, **changes: Any) -> SessionInfo:
        """Change fields of session.json (for example ``players=[...]``) and rewrite it.

        The core gives these writes to the storage writer (``submit_session_update``).
        """
        forbidden = {"session_id", "start_utc", "end_utc"} & changes.keys()
        if forbidden:
            raise ValueError(f"cannot change {sorted(forbidden)}")
        with self._info_lock:
            self._check_open()
            new = dataclasses.replace(self._info, **changes)
            self._set_info(new)
            return copy.deepcopy(new)

    def set_players(self, players: Iterable[str]) -> SessionInfo:
        return self.update(players=list(players))

    def set_notes(self, notes: SessionNotes) -> SessionInfo:
        return self.update(notes=notes)

    def set_controller(self, hello: dict[str, Any] | None) -> SessionInfo:
        """The first ``hello`` record of the session (the later ones are events)."""
        return self.update(controller=hello)

    def set_cameras(
        self,
        cameras: dict[str, CameraDevice | None],
        settings: dict[str, dict[str, Any] | None] | None = None,
    ) -> SessionInfo:
        changes: dict[str, Any] = {"cameras": dict(cameras)}
        if settings is not None:
            changes["camera_settings"] = dict(settings)
        return self.update(**changes)

    def end(
        self,
        counts: SessionCounts | None = None,
        utc: str | None = None,
        *,
        recovered: bool = False,
    ) -> SessionInfo:
        """End the session: ``end_utc``, the counts, the ``session_end`` event.

        Close the storage writer first (not in its result callback, and not in the core
        thread: this reads all records). The end completes the ``.partial`` records whose
        rename did not occur (``complete_partial_records``). ``counts``: None counts the
        finished records on the disk and the ``restart`` events. The lock is released.
        ``recovered``: a later end of a session that the app did not end
        (``recovery.end_open_session``): the event has ``"recovered": true``.
        """
        from flopshot.storage.reader import compute_counts

        with self._info_lock:
            self._check_open()
        self.complete_partial_records()
        if counts is None:
            counts = compute_counts(self.folder)
        with self._info_lock:
            self._check_open()
            utc = utc or self.events.now()
            parse_utc(utc)
            if not counts.extra:  # keep the counts of a later version (unknown fields)
                counts = dataclasses.replace(counts, extra=dict(self._info.counts.extra))
            self._set_info(dataclasses.replace(self._info, end_utc=utc, counts=counts))
            self._ended = True
        self.events.session_end(utc, **({"recovered": True} if recovered else {}))
        self.close()
        return self.info

    def close(self) -> None:
        """Close the files and release the lock without an end (``end_utc`` stays null)."""
        self.events.close()
        if self._file_lock is not None:
            self._file_lock.release()

    def _set_info(self, new: SessionInfo) -> None:
        """Write session.json, then keep ``new``. On an error the memory keeps the old data."""
        write_json_atomic(self.folder / names.SESSION_JSON, new.to_json())
        self._info = new

    def _check_open(self) -> None:
        if self._ended:
            raise RuntimeError("the session has ended")


def last_record_number(session_folder: Path) -> int:
    """The highest record number in ``records/``, ``.partial`` folders included (0 if none)."""
    records = Path(session_folder) / names.RECORDS_DIR
    best = 0
    if records.is_dir():
        for entry in records.iterdir():
            parsed = names.parse_record_folder(entry.name)
            if parsed is not None and entry.is_dir():
                best = max(best, parsed.number)
    return best


def last_calibration_number(session_folder: Path) -> int:
    """The highest calibration number in ``calibrations/``, ``.partial`` included."""
    cal_dir = Path(session_folder) / names.CALIBRATIONS_DIR
    best = 0
    if cal_dir.is_dir():
        for entry in cal_dir.iterdir():
            parsed = names.parse_calibration_folder(entry.name)
            if parsed is not None and entry.is_dir():
                best = max(best, parsed.number)
    return best


def _complete_calibration_status(path: Path, number: int) -> str | bool:
    from flopshot.storage.reader import FormatError, _check_format, _read_json

    main = path / names.CALIBRATION_JSON
    if not main.is_file():
        return False
    try:
        data = _read_json(main)
        _check_format(data, FORMAT_CALIBRATION, main)
    except (OSError, FormatError) as exc:
        log.warning("%s is not complete: %s", path.name, exc)
        return False
    if data.get("calibration_number") != number:
        log.warning("%s: calibration_number does not agree", path.name)
        return False
    status = data.get("status")
    return status if isinstance(status, str) else "ok"


def _complete_record_verdict(path: Path, number: int, kind: str) -> str | None | bool:
    """The verdict of a ``.partial`` record whose main JSON is complete; False if not complete.

    Complete: shot.json or missed.json exists, is a JSON object of this format, kind and
    record number.
    """
    from flopshot.storage.reader import FormatError, _check_format, _read_json

    main = path / (names.SHOT_JSON if kind == names.SHOT else names.MISSED_JSON)
    if not main.is_file():
        return False
    try:
        data = _read_json(main)
        _check_format(data, FORMAT_RECORD, main)
    except (OSError, FormatError) as exc:
        log.warning("%s is not complete: %s", path.name, exc)
        return False
    if data.get("kind") != kind or data.get("record") != number:
        log.warning("%s: kind or record number of %s does not agree", path.name, main.name)
        return False
    checks = data.get("checks")
    verdict = checks.get("verdict") if isinstance(checks, dict) else None
    return verdict if isinstance(verdict, str) else None


_TEMP_NAME_RE = re.compile(r"(.+)\.[0-9a-f]{8}\.tmp")
"""``<final name>.<id>.tmp``: the temporary name of ``write_json_atomic`` and of
``write_analysis_file``."""


def _is_added_file_temp(name: str) -> bool:
    """True for the temporary name of an analysis result file or of ``movement.json``."""
    m = _TEMP_NAME_RE.fullmatch(name)
    if m is None:
        return False
    return m.group(1) == "movement.json" or parse_analysis_file_name(m.group(1)) is not None


def remove_stale_temp_files(session_folder: Path) -> list[Path]:
    """Remove the temporary files that a stop of the app left (format section 3).

    ``session.json.<id>.tmp``, and in the record folders ``labels.json.<id>.tmp``,
    ``annotations.json.<id>.tmp`` (format section 5.9.9), ``reference.json.<id>.tmp``
    (section 5.10.5), ``analysis.json.<id>.tmp`` and
    ``analysis_<n>.json.<id>.tmp`` (section 12.2, step 4) and ``movement.json.<id>.tmp``
    (section 6.5). For a file that a program changes, the old file is complete. An analysis
    result or a movement check that a stop interrupted can be made again. For these two, the
    function removes only the names that the program writes (``_is_added_file_temp``).
    Orphan ``.tmp`` files are kept (they can contain the only copy of a frame). Call it only
    while the session lock is held: a program that writes an analysis result holds it too.
    """
    folder = Path(session_folder)
    removed: list[Path] = []
    added = (  # a wide pattern: the name of each file is examined
        f"{names.RECORDS_DIR}/*/analysis*.json.*.tmp",
        f"{names.RECORDS_DIR}/*/movement.json.*.tmp",
    )
    patterns = (
        f"{names.SESSION_JSON}.*.tmp",
        f"{names.RECORDS_DIR}/*/{names.LABELS_JSON}.*.tmp",
        f"{names.RECORDS_DIR}/*/{names.ANNOTATIONS_JSON}.*.tmp",
        f"{names.RECORDS_DIR}/*/{REFERENCE_FILE}.*.tmp",
        *added,
    )
    for pattern in patterns:
        for path in folder.glob(pattern):
            if pattern in added and not _is_added_file_temp(path.name):
                continue
            try:
                path.unlink()
            except OSError:
                log.warning("could not remove %s", path)
                continue
            removed.append(path)
    return removed
