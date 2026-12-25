"""The sessions that have no end, for example after a crash of the app (shot record format 6.1).

- ``find_open_sessions``: the sessions of a data root with ``end_utc`` null that no app has open.
- ``complete_session``: completes the ``.partial`` records of such a session (the rename did not
  occur before the stop), without a continue and without an end: ``end_utc`` stays null.
- ``end_open_session``: ends such a session. ``end_utc`` is the time of its last event or of
  its last record.
- ``read_earlier_records``: what a session that the app continues must know again: its records
  (without the images and the radar data), the current values, the controller start-up.

``Session.open`` continues a session (``CaptureApp`` with ``SessionParams.continue_folder``).

A damaged or unreadable session folder never stops the search: it gives a line in the log. The
search reads only ``session.json`` of a session that has an end. For a session without an end
it also lists the names of the record folders.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from flopshot.link.clock import parse_utc
from flopshot.storage import names
from flopshot.storage.events import EventLog, utc_now
from flopshot.storage.lock import SessionInUseError, SessionLock
from flopshot.storage.model import (
    FORMAT_RECORD,
    FORMAT_SESSION,
    MissedRecord,
    Record,
    SessionInfo,
    ShotRecord,
)
from flopshot.storage.reader import (
    FormatError,
    RecordRef,
    _parse,
    _read_format,
    list_records,
    read_events,
    read_labels,
    read_session_info,
)
from flopshot.storage.session import Session, remove_stale_temp_files

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OpenSession:
    """A session with no end that no app has open."""

    folder: Path
    name: str
    session_id: str
    start_utc: str
    records: int
    """The number of complete records (shots and missed shots)."""
    partial: int
    """The number of ``.partial`` record folders."""
    players: tuple[str, ...] = ()
    synthetic: bool = False
    """A synthetic session (format section 6.1): the app does not continue it."""


@dataclass(frozen=True, slots=True)
class EarlierRecords:
    """The part of a continued session that is on the disk (``read_earlier_records``)."""

    records: tuple[Record, ...] = ()
    """The complete records by number, with their labels. No images, no radar data and no link
    lines. A record that cannot be read is not here."""
    club: str | None = None
    ball: str | None = None
    player: str | None = None
    boot: int = 0
    """The number of the last controller start-up of the session (0: none)."""
    boot_id: int | None = None
    """The ``boot`` value of the ``hello`` record of that start-up."""
    controller_settings: dict[str, Any] | None = field(default=None)
    """The controller settings of the last shot, with the changes of the user after it."""


# ---------------------------------------------------------------- find


def find_open_sessions(data_root: Path) -> list[OpenSession]:
    """The sessions of ``data_root`` with no end that no app has open, the newest first.

    A folder that cannot be read is left out, with a line in the log. Never raises ``OSError``.
    """
    root = Path(data_root)
    try:
        folders = [p for p in root.iterdir() if p.is_dir()]
    except FileNotFoundError:
        return []
    except OSError as exc:
        log.warning("the data root %s cannot be read: %s", root, exc)
        return []
    found: list[OpenSession] = []
    for folder in folders:
        try:
            item = _open_session(folder)
        except Exception as exc:  # one damaged session must not stop the start of the app
            log.warning("session %s is left out: %s: %s", folder.name, type(exc).__name__, exc)
            continue
        if item is not None:
            found.append(item)
    found.sort(key=lambda s: (s.start_utc, s.folder.name), reverse=True)
    return found


def _open_session(folder: Path) -> OpenSession | None:
    """None: not a session folder, a session with an end, or a session that an app has open."""
    path = folder / names.SESSION_JSON
    if not path.is_file():
        return None
    data = _read_format(path, FORMAT_SESSION)
    if data.get("end_utc") is not None:
        return None
    info = _parse(path, SessionInfo.from_json, data)
    parse_utc(info.start_utc)  # ValueError: a damaged file
    try:
        SessionLock.acquire(folder).release()
    except SessionInUseError:
        return None
    return OpenSession(
        folder=folder,
        name=info.name,
        session_id=info.session_id,
        start_utc=info.start_utc,
        records=len(list_records(folder)),
        partial=len(list_records(folder, partial=True)),
        players=tuple(info.players),
        synthetic=info.synthetic is not None,
    )


# ---------------------------------------------------------------- complete and end


def _hold(folder: Path, now: Callable[[], str]) -> Session:
    """The session with its lock, for a completion or an end. Not ``Session.open``: that is a
    continue (it adds a ``session_start`` event)."""
    folder = Path(folder)
    lock = SessionLock.acquire(folder)
    events: EventLog | None = None
    try:
        info = read_session_info(folder)
        if info.end_utc is not None:
            raise ValueError(f"the session {folder.name} has an end already")
        remove_stale_temp_files(folder)
        events = EventLog(folder / names.EVENTS_JSONL, now=now)
        return Session(folder, info, events, lock)
    except BaseException:
        if events is not None:
            events.close()
        lock.release()
        raise


def complete_session(folder: Path, *, now: Callable[[], str] = utc_now) -> list[int]:
    """Complete the ``.partial`` records of a session with no end
    (``Session.complete_partial_records``). ``end_utc`` stays null and no ``session_start``
    event is added. Returns the numbers of the completed records.

    ``SessionInUseError`` if an app has the session open. It can wait for some seconds when
    Windows refuses a rename: do not call it in the UI thread.
    """
    folder = Path(folder)
    if not _has_partials(folder):
        return []
    session = _hold(folder, now)
    try:
        return session.complete_partial_records()
    finally:
        session.close()


def _has_partials(folder: Path) -> bool:
    if list_records(folder, partial=True):
        return True
    cal_dir = folder / names.CALIBRATIONS_DIR
    if not cal_dir.is_dir():
        return False
    parsed = (names.parse_calibration_folder(p.name) for p in cal_dir.iterdir())
    return any(p is not None and p.partial for p in parsed)


def end_open_session(folder: Path, *, now: Callable[[], str] = utc_now) -> SessionInfo:
    """End a session that the app did not end. Its ``.partial`` records are completed first.

    ``end_utc`` is the time of the last event or of the last record of the session (the later
    one, ``last_activity_utc``), not the present time. The ``session_end`` event has
    ``"recovered": true``. ``SessionInUseError`` if an app has the session open; ``ValueError``
    if the session has an end.
    """
    session = _hold(folder, now)
    try:
        session.complete_partial_records()
        return session.end(utc=last_activity_utc(session.folder), recovered=True)
    finally:
        session.close()


def last_activity_utc(folder: Path) -> str:
    """The latest time of the session: its start, its events and ``created_utc`` of each
    complete record.

    The events that a later completion added do not count: they have the time of the completion.
    A record counts also without an event: the app can stop between the rename of the record and
    its event. Reads only the main JSON file of each record."""
    events, _ = read_events(Path(folder) / names.EVENTS_JSONL)
    times: list[Any] = [
        event.get("utc")
        for event in events
        if event.get("recovered") is not True and not _is_completion_error(event)
    ]
    times += [_created_utc(ref) for ref in list_records(folder)]
    start = read_session_info(folder).start_utc
    return max([start, *filter(_valid_utc, times)], key=parse_utc)


def _main_json(ref: RecordRef) -> Path:
    return ref.path / (names.SHOT_JSON if ref.kind == names.SHOT else names.MISSED_JSON)


def _created_utc(ref: RecordRef) -> Any:
    """``created_utc`` of a complete record, or None if its main JSON file is damaged."""
    try:
        return _read_format(_main_json(ref), FORMAT_RECORD).get("created_utc")
    except (OSError, FormatError) as exc:
        log.warning("the time of record %s is not known: %s", ref.path.name, exc)
        return None


def _is_completion_error(event: Mapping[str, Any]) -> bool:
    """The error event of ``Session.complete_partial_records`` (a rename that was refused)."""
    return event.get("type") == "error" and "stays .partial" in str(event.get("text"))


def _valid_utc(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parse_utc(value)
    except ValueError:
        return False
    return True


# ---------------------------------------------------------------- the data for a continue


def _read_or_none(ref: RecordRef) -> Record | None:
    """The main JSON file and the labels of a complete record, or None if it is damaged."""
    build: Callable[[dict[str, Any]], Record]
    build = ShotRecord.from_json if ref.kind == names.SHOT else MissedRecord.from_json
    path = _main_json(ref)
    try:
        record = _parse(path, build, _read_format(path, FORMAT_RECORD))
        record.labels = read_labels(ref.path)
    except (OSError, FormatError) as exc:
        log.warning("record %s is left out: %s", ref.path.name, exc)
        return None
    return record


def read_earlier_records(folder: Path) -> EarlierRecords:
    """The records and the last values of the session in ``folder``, for a continue.

    The current club, ball type and player are the labels of the last record (the values at its
    capture and its later changes); without a record, the ball type of ``notes.ball``."""
    folder = Path(folder)
    records = [r for r in map(_read_or_none, list_records(folder)) if r is not None]
    boot, boot_id, settings = 0, None, None
    of_record = {r.number: r.controller_settings for r in records if isinstance(r, ShotRecord)}
    events, _ = read_events(folder / names.EVENTS_JSONL)
    for event in events:
        kind = event["type"]
        if kind == "controller" and isinstance(event.get("hello"), dict):
            number, value = event.get("boot"), event["hello"].get("boot")
            if isinstance(number, int) and isinstance(value, int):
                boot, boot_id = number, value
        elif kind == "record" and isinstance(event.get("record"), int):
            settings = dict(of_record.get(event["record"]) or {}) or settings
        elif kind == "settings" and event.get("target") == "controller" and settings is not None:
            settings[str(event.get("name"))] = event.get("new")
    # A session of which the events were lost: the start-up number of the last record.
    if records and (records[-1].controller.boot or 0) > boot:
        last = records[-1].controller
        boot, boot_id = last.boot or 0, last.boot_id
    if records:
        labels = records[-1].labels
        club, ball, player = labels.club, labels.ball, labels.player
    else:
        club, ball, player = None, read_session_info(folder).notes.ball, None
    return EarlierRecords(tuple(records), club, ball, player, boot, boot_id, settings)
