"""The events.jsonl appender (shot record format, section 6.2).

One JSON object on each line: ``utc``, ``type``, then the fields of the type. The file is
only appended to. Each line is flushed at once. ``append`` is thread-safe: the core and the
storage writer use the same object. A float that is not finite is written as null.

If the last line of an existing file has no line end (a stop of the app in the middle of a
line), the log first adds a line end. Thus the damaged line stays one bad line and the next
event is not joined to it.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, TextIO

from flopshot.link.clock import format_utc_us
from flopshot.storage.fileio import json_line

SESSION_START = "session_start"
SESSION_END = "session_end"
SETTINGS = "settings"
STATE = "state"
FAULT = "fault"
RECORD = "record"
CALIBRATION = "calibration"
REPORT = "report"
ORPHAN_FRAME = "orphan_frame"
CONTROLLER = "controller"
ERROR = "error"
#: One finished send attempt to OpenGolfSim. The same text as ``SEND_EVENT_TYPE`` of
#: ``flopshot.output.sendstate`` (this package does not import ``flopshot.output``; a test
#: compares the two).
OPENGOLFSIM_SEND = "opengolfsim_send"
TRIGGER_BLOCKED = "trigger_blocked"
WATCH_FRAMES_DROPPED = "watch_frames_dropped"
EVENT_TYPES = (
    SESSION_START,
    SESSION_END,
    SETTINGS,
    STATE,
    FAULT,
    RECORD,
    CALIBRATION,
    REPORT,
    ORPHAN_FRAME,
    CONTROLLER,
    ERROR,
    OPENGOLFSIM_SEND,
    TRIGGER_BLOCKED,
    WATCH_FRAMES_DROPPED,
)


def utc_now() -> str:
    """The wall-clock time now as ISO 8601 UTC with microseconds."""
    return format_utc_us(time.time_ns() // 1000)


class EventLog:
    """Appends events to events.jsonl.

    ``now``: the source of the ``utc`` field when the caller gives none (the app can give
    ``lambda: app_clock.utc_text(app_clock.now_ns())``; tests give a fixed time).
    ``append`` raises ``OSError`` if the disk refuses the line; the caller decides.
    """

    def __init__(self, path: Path, now: Callable[[], str] = utc_now) -> None:
        self.path = Path(path)
        self._now = now
        self._lock = threading.Lock()
        torn = _ends_without_newline(self.path)
        self._file: TextIO | None = self.path.open("a", encoding="utf-8", newline="\n")
        if torn:
            self._file.write("\n")
            self._file.flush()

    def now(self) -> str:
        """The current time from the time source of the log."""
        return self._now()

    def append(self, type_: str, utc: str | None = None, **fields: Any) -> dict[str, Any]:
        """Add one event. Returns the object that was written."""
        if type_ not in EVENT_TYPES:
            raise ValueError(f"bad event type {type_!r}")
        if "utc" in fields or "type" in fields:
            raise ValueError("'utc' and 'type' are set by the event log")
        obj: dict[str, Any] = {"utc": utc if utc is not None else self._now(), "type": type_}
        obj.update(fields)
        line = json_line(obj)
        with self._lock:
            if self._file is None:
                raise ValueError("the event log is closed")
            self._file.write(line + "\n")
            self._file.flush()
        return obj

    # Helpers with the fields of section 6.2.

    def session_start(self, utc: str | None = None, **extra: Any) -> dict[str, Any]:
        return self.append(SESSION_START, utc, **extra)

    def session_end(self, utc: str | None = None, **extra: Any) -> dict[str, Any]:
        """``extra``: ``recovered=True`` for the later end of a session after a crash."""
        return self.append(SESSION_END, utc, **extra)

    def settings(
        self,
        target: str,
        name: str,
        old: Any,
        new: Any,
        utc: str | None = None,
        *,
        from_record: int | None = None,
    ) -> dict[str, Any]:
        """``from_record``: the first record number that can have the new value (the rotation of a
        camera only)."""
        if target not in ("controller", "camera_a", "camera_b", "app"):
            raise ValueError(f"bad settings target {target!r}")
        more = {} if from_record is None else {"from_record": from_record}
        return self.append(SETTINGS, utc, target=target, name=name, old=old, new=new, **more)

    def state(self, record: dict[str, Any], utc: str | None = None) -> dict[str, Any]:
        return self.append(STATE, utc, record=record)

    def fault(self, record: dict[str, Any], utc: str | None = None) -> dict[str, Any]:
        return self.append(FAULT, utc, record=record)

    def record(
        self, number: int, kind: str, verdict: str | None, utc: str | None = None, **extra: Any
    ) -> dict[str, Any]:
        """``extra``: for example ``recovered=True`` for a record that Session.open completed."""
        return self.append(RECORD, utc, record=number, kind=kind, verdict=verdict, **extra)

    def calibration(
        self, calibration_number: int, status: str, utc: str | None = None, **extra: Any
    ) -> dict[str, Any]:
        """Record completion of a session calibration record (shot record format 6.5)."""
        return self.append(
            CALIBRATION, utc, calibration_number=calibration_number, status=status, **extra
        )

    def report(
        self, number: int, report: str, utc: str | None = None, source: str | None = None
    ) -> dict[str, Any]:
        """``source`` "auto": the app made the report (the tee watcher), not a key."""
        if source is None:
            return self.append(REPORT, utc, record=number, report=report)
        return self.append(REPORT, utc, record=number, report=report, source=source)

    def orphan_frame(self, camera: str, file: str, utc: str | None = None) -> dict[str, Any]:
        return self.append(ORPHAN_FRAME, utc, camera=camera, file=file)

    def controller(
        self, event: str, boot: int, hello: dict[str, Any] | None, utc: str | None = None
    ) -> dict[str, Any]:
        if event not in ("connect", "disconnect", "restart"):
            raise ValueError(f"bad controller event {event!r}")
        return self.append(CONTROLLER, utc, event=event, boot=boot, hello=hello)

    def disconnect(
        self,
        boot: int,
        reason: str,
        false_reads: tuple[int, int] | None,
        utc: str | None = None,
    ) -> dict[str, Any]:
        """The ``controller`` event ``"disconnect"`` with its cause (issue #545). ``false_reads``:
        the false read errors of the serial port, in sequence and all, or None (no serial port)."""
        in_sequence, total = (None, None) if false_reads is None else false_reads
        return self.append(
            CONTROLLER,
            utc,
            event="disconnect",
            boot=boot,
            hello=None,
            reason=reason,
            false_reads_in_sequence=in_sequence,
            false_reads_total=total,
        )

    def error(self, source: str, text: str, utc: str | None = None) -> dict[str, Any]:
        return self.append(ERROR, utc, source=source, text=text)

    def opengolfsim_send(self, fields: Mapping[str, Any], utc: str | None = None) -> dict[str, Any]:
        """One finished send attempt. ``fields``: ``SendEvent.fields()`` of
        ``flopshot.output.sendstate``."""
        return self.append(OPENGOLFSIM_SEND, utc, **fields)

    def trigger_blocked(self, fields: Mapping[str, Any], utc: str | None = None) -> dict[str, Any]:
        """The closed ball gate blocked triggers (issue #559)."""
        return self.append(TRIGGER_BLOCKED, utc, **fields)

    def watch_frames_dropped(
        self, count: Mapping[str, int], first_utc: str, last_utc: str, utc: str | None = None
    ) -> dict[str, Any]:
        """The app did not write these watch frames: their start record was lost (issue #585)."""
        fields = {"count": dict(count), "first_utc": first_utc, "last_utc": last_utc}
        return self.append(WATCH_FRAMES_DROPPED, utc, **fields)

    def close(self) -> None:
        with self._lock:
            if self._file is not None:
                self._file.close()
                self._file = None

    @property
    def closed(self) -> bool:
        return self._file is None

    def __enter__(self) -> EventLog:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _ends_without_newline(path: Path) -> bool:
    """True if the file exists, is not empty and its last byte is not a line end."""
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            if f.tell() == 0:
                return False
            f.seek(-1, 2)
            return f.read(1) != b"\n"
    except FileNotFoundError:
        return False
