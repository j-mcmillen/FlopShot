"""Storage: writer and reader of the shot record format.

Specification: software/docs/shot-record-format.md. This package must not import Qt.

- ``model``: the records as dataclasses, with the JSON of the format.
- ``session``: session folder, session.json, record numbers; ``lock``: the session lock file.
- ``events``: the events.jsonl appender.
- ``writer``: the storage writer thread, the one ordered I/O path of a session; ``payload``:
  the encoding of the payload files.
- ``labels``: pure functions for labels.json (undo and redo).
- ``reader``: read a session and its records.
- ``recovery``: find, complete and end the sessions with no end (after a crash of the app).
- ``disk``: free disk space limits.
- ``fields``: the data keys that are also console command words (``flash``). Only constants:
  the arm text scan of the safety tests permits the word only there.
"""

from flopshot.storage.disk import (
    NO_ARM_FREE_BYTES,
    WARN_FREE_BYTES,
    DiskLevel,
    DiskStatus,
    check_free_space,
)
from flopshot.storage.events import EventLog
from flopshot.storage.model import (
    AppInfo,
    CameraDevice,
    CameraRecord,
    ClockInfo,
    ControllerInfo,
    DetectorInfo,
    FrameRecord,
    LabelChange,
    Labels,
    MissedRecord,
    OrphanFrame,
    PcTimes,
    RadarInfo,
    SessionCounts,
    SessionInfo,
    SessionNotes,
    ShotRecord,
)
from flopshot.storage.reader import (
    FormatError,
    read_events,
    read_missed,
    read_record,
    read_session,
    read_shot,
)
from flopshot.storage.session import (
    Session,
    SessionInUseError,
    data_root_warning,
    default_data_root,
)
from flopshot.storage.writer import StorageWriter, WriteResult, WriteState

__all__ = [
    "NO_ARM_FREE_BYTES",
    "WARN_FREE_BYTES",
    "AppInfo",
    "CameraDevice",
    "CameraRecord",
    "ClockInfo",
    "ControllerInfo",
    "DetectorInfo",
    "DiskLevel",
    "DiskStatus",
    "EventLog",
    "FormatError",
    "FrameRecord",
    "LabelChange",
    "Labels",
    "MissedRecord",
    "OrphanFrame",
    "PcTimes",
    "RadarInfo",
    "Session",
    "SessionCounts",
    "SessionInUseError",
    "SessionInfo",
    "SessionNotes",
    "ShotRecord",
    "StorageWriter",
    "WriteResult",
    "WriteState",
    "check_free_space",
    "data_root_warning",
    "default_data_root",
    "read_events",
    "read_missed",
    "read_record",
    "read_session",
    "read_shot",
]
