"""Sessions: the session folder, session.json, record numbers (shot record format, 4 and 6).

- ``Session.create`` makes the folder ``YYYY-MM-DD_hhmmss_<name>`` (local start time; a new
  name with ``-2``, ``-3`` ... if the folder exists), ``records/``, ``orphans/``, writes
  session.json and the ``session_start`` event.
- ``Session.open`` opens an existing session again (a restart of the app).
- ``allocate_record`` gives the next record number and makes its ``.partial`` folder at once.
  Thus the number is on the disk from the start of the record: it is never used again, also
  if the record stays ``.partial`` or the app stops before the writer starts it.
- Each change of the session data rewrites session.json atomically.
- ``end`` writes ``end_utc`` and the counts, and the ``session_end`` event.

The link.log file of the session is ``link_log_path``; ``open_link_log`` gives the writer of
the link package (``flopshot.link.linklog.LinkLog``).
"""

from __future__ import annotations

import copy
import dataclasses
import os
import platform
import threading
import uuid
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from flopshot.link.clock import AppClock, format_utc_us, parse_utc
from flopshot.link.linklog import LinkLog
from flopshot.storage import names
from flopshot.storage.events import EventLog, utc_now
from flopshot.storage.fileio import fsync_dir, write_json_atomic
from flopshot.storage.model import (
    AppInfo,
    CameraDevice,
    SessionCounts,
    SessionInfo,
    SessionNotes,
)

MAX_NAME_SUFFIX = 999


def default_data_root() -> Path:
    """``%USERPROFILE%\\FlopShot\\data`` (format section 4). The settings can give another."""
    return Path.home() / "FlopShot" / "data"


def computer_name() -> str:
    return os.environ.get("COMPUTERNAME") or platform.node() or ""


def _utc_text(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise ValueError("start must be a time with a time zone")
    delta = dt.astimezone(UTC) - datetime(1970, 1, 1, tzinfo=UTC)
    return format_utc_us((delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds)


class Session:
    """One open session. Use ``Session.create`` or ``Session.open``.

    Thread-safe. The core uses it; the storage writer uses only ``folder`` and ``events``.
    """

    def __init__(self, folder: Path, info: SessionInfo, events: EventLog) -> None:
        self.folder = Path(folder)
        self._info = info
        self.events = events
        self._lock = threading.Lock()
        self._last_number = last_record_number(self.folder)
        self._ended = False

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
    ) -> Session:
        """Make a new session folder in ``data_root`` (default: ``default_data_root()``).

        ``start``: the start time with a time zone (default: now). The folder name uses its
        local time; session.json uses its UTC time.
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
        )
        write_json_atomic(folder / names.SESSION_JSON, info.to_json())
        fsync_dir(root)
        events = EventLog(folder / names.EVENTS_JSONL, now=now)
        events.session_start(start_utc)
        return cls(folder, info, events)

    @classmethod
    def open(cls, folder: Path, *, now: Callable[[], str] = utc_now) -> Session:
        """Open an existing session again, for example after a restart of the app.

        ``end_utc`` becomes null again (the session is open) and a ``session_start`` event
        with ``"resume": true`` is added. The next record number follows the highest number in
        ``records/``, ``.partial`` folders included.
        """
        from flopshot.storage.reader import read_session_info

        folder = Path(folder)
        info = read_session_info(folder)
        (folder / names.RECORDS_DIR).mkdir(exist_ok=True)
        (folder / names.ORPHANS_DIR).mkdir(exist_ok=True)
        events = EventLog(folder / names.EVENTS_JSONL, now=now)
        session = cls(folder, info, events)
        utc = now()
        with session._lock:
            session._info.end_utc = None
            session._write()
        events.session_start(utc, resume=True)
        return session

    # ------------------------------------------------------------ properties

    @property
    def info(self) -> SessionInfo:
        """A copy of the session data."""
        with self._lock:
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
        with self._lock:
            return self._last_number

    def allocate_record(self, kind: str) -> int:
        """The next record number. Makes ``<number>_<kind>.partial/`` at once (format 4.1)."""
        if kind not in names.RECORD_KINDS:
            raise ValueError(f"bad record kind {kind!r}")
        with self._lock:
            self._check_open()
            number = self._last_number + 1
            while True:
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

    # ------------------------------------------------------------ session data

    def update(self, **changes: Any) -> SessionInfo:
        """Change fields of session.json (for example ``players=[...]``) and rewrite it."""
        forbidden = {"session_id", "start_utc", "end_utc"} & changes.keys()
        if forbidden:
            raise ValueError(f"cannot change {sorted(forbidden)}")
        with self._lock:
            self._check_open()
            new = dataclasses.replace(self._info, **changes)
            write_json_atomic(self.folder / names.SESSION_JSON, new.to_json())
            self._info = new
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

    def end(self, counts: SessionCounts | None = None, utc: str | None = None) -> SessionInfo:
        """End the session: ``end_utc``, the counts, the ``session_end`` event.

        ``counts``: None counts the finished records on the disk and the ``restart`` events.
        Stop the storage writer before the end, so that its records are counted.
        """
        from flopshot.storage.reader import compute_counts

        if counts is None:
            counts = compute_counts(self.folder)
        with self._lock:
            self._check_open()
            utc = utc or self.events.now()
            parse_utc(utc)
            self._info.end_utc = utc
            self._info.counts = counts
            self._write()
            self._ended = True
        self.events.session_end(utc)
        self.events.close()
        return self.info

    def close(self) -> None:
        """Close the files without an end (the session stays open, ``end_utc`` null)."""
        self.events.close()

    def _write(self) -> None:
        write_json_atomic(self.folder / names.SESSION_JSON, self._info.to_json())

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
