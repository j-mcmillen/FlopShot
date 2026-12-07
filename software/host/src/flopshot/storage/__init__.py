"""Storage: writer and reader of the shot record format.

Specification: software/docs/shot-record-format.md. This package must not import Qt.

- ``model``: the records as dataclasses, with the JSON of the format.
- ``session``: session folder, session.json, record numbers.
- ``events``: the events.jsonl appender.
- ``writer``: the storage writer thread.
- ``labels``: pure functions for labels.json (undo and redo).
- ``reader``: read a session and its records.
- ``disk``: free disk space limits.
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
from flopshot.storage.session import Session, default_data_root
from flopshot.storage.writer import StorageWriter, WriteResult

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
    "SessionInfo",
    "SessionNotes",
    "ShotRecord",
    "StorageWriter",
    "WriteResult",
    "check_free_space",
    "default_data_root",
    "read_events",
    "read_missed",
    "read_record",
    "read_session",
    "read_shot",
]
