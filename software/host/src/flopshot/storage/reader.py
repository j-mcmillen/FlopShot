"""Reader of the shot record format (software/docs/shot-record-format.md).

- ``read_session``: session.json, events.jsonl, the finished records (``.partial`` folders are
  listed apart and never read as records), the orphan files.
- ``read_record`` / ``read_shot`` / ``read_missed``: one record back into the model. The radar
  and detector arrays and the link lines are read at once; the images only on request
  (``load_images`` or ``load_frame_image``).
- Unknown JSON fields are kept in ``extra`` (format section 3). A file of another format or of
  a later format version gives ``FormatError`` (format section 10).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from flopshot.storage import names
from flopshot.storage.model import (
    FORMAT_LABELS,
    FORMAT_RECORD,
    FORMAT_SESSION,
    FORMAT_VERSION,
    FrameRecord,
    ImagePayload,
    Labels,
    MissedRecord,
    Record,
    SessionCounts,
    SessionInfo,
    ShotRecord,
)

log = logging.getLogger(__name__)


class FormatError(ValueError):
    """The file is not of the expected format, or of a format version this app cannot read."""


@dataclass(frozen=True, slots=True)
class RecordRef:
    number: int
    kind: str
    path: Path


@dataclass(slots=True)
class SessionData:
    folder: Path
    info: SessionInfo
    events: list[dict[str, Any]]
    records: list[RecordRef]
    partial: list[RecordRef] = field(default_factory=list)
    orphans: list[Path] = field(default_factory=list)
    bad_event_lines: int = 0


def _read_json(path: Path) -> dict[str, Any]:
    with Path(path).open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise FormatError(f"{path}: not a JSON object")
    return data


def _check_format(data: dict[str, Any], expected: str, path: Path) -> None:
    if data.get("format") != expected:
        raise FormatError(f"{path}: format is {data.get('format')!r}, not {expected!r}")
    version = data.get("format_version")
    if not isinstance(version, int) or version < 1 or version > FORMAT_VERSION:
        raise FormatError(f"{path}: format_version {version!r} cannot be read by this version")


# ---------------------------------------------------------------- session


def read_session_info(folder: Path) -> SessionInfo:
    path = Path(folder) / names.SESSION_JSON
    data = _read_json(path)
    _check_format(data, FORMAT_SESSION, path)
    return SessionInfo.from_json(data)


def read_events(path: Path) -> tuple[list[dict[str, Any]], int]:
    """The events of events.jsonl and the number of damaged lines that were skipped.

    A stop of the app can leave a damaged last line.
    """
    events: list[dict[str, Any]] = []
    bad = 0
    path = Path(path)
    if not path.exists():
        return events, 0
    with path.open(encoding="utf-8", errors="replace", newline="\n") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                bad += 1
                continue
            if not isinstance(obj, dict) or "utc" not in obj or "type" not in obj:
                bad += 1
                continue
            events.append(obj)
    return events, bad


def list_records(folder: Path, partial: bool = False) -> list[RecordRef]:
    """The record folders of a session, by number. ``partial``: list the ``.partial`` ones."""
    records = Path(folder) / names.RECORDS_DIR
    out: list[RecordRef] = []
    if not records.is_dir():
        return out
    for entry in records.iterdir():
        parsed = names.parse_record_folder(entry.name)
        if parsed is None or parsed.partial != partial or not entry.is_dir():
            continue
        out.append(RecordRef(parsed.number, parsed.kind, entry))
    out.sort(key=lambda r: r.number)
    return out


def list_orphans(folder: Path) -> list[Path]:
    orphans = Path(folder) / names.ORPHANS_DIR
    if not orphans.is_dir():
        return []
    return sorted(p for p in orphans.iterdir() if p.is_file() and p.suffix in (".png", ".jpg"))


def read_session(folder: Path) -> SessionData:
    folder = Path(folder)
    events, bad = read_events(folder / names.EVENTS_JSONL)
    return SessionData(
        folder=folder,
        info=read_session_info(folder),
        events=events,
        records=list_records(folder),
        partial=list_records(folder, partial=True),
        orphans=list_orphans(folder),
        bad_event_lines=bad,
    )


# ---------------------------------------------------------------- records


def read_labels(record_dir: Path) -> Labels:
    path = Path(record_dir) / names.LABELS_JSON
    data = _read_json(path)
    _check_format(data, FORMAT_LABELS, path)
    return Labels.from_json(data)


def read_link_lines(record_dir: Path) -> list[str]:
    path = Path(record_dir) / names.LINK_TXT
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [ln.removesuffix("\r") for ln in lines]


def _load_npy(path: Path) -> np.ndarray:
    return np.load(path, allow_pickle=False)


def _check_record_dir(record_dir: Path) -> names.RecordName:
    parsed = names.parse_record_folder(record_dir.name)
    if parsed is None:
        raise FormatError(f"{record_dir}: not a record folder name")
    if parsed.partial:
        raise FormatError(f"{record_dir}: the record is not complete (.partial)")
    return parsed


def read_shot(record_dir: Path, load_images: bool = False) -> ShotRecord:
    record_dir = Path(record_dir)
    _check_record_dir(record_dir)
    path = record_dir / names.SHOT_JSON
    data = _read_json(path)
    _check_format(data, FORMAT_RECORD, path)
    if data.get("kind") != names.SHOT:
        raise FormatError(f"{path}: kind is {data.get('kind')!r}")
    record = ShotRecord.from_json(data)
    record.labels = read_labels(record_dir)
    record.link_lines = read_link_lines(record_dir)
    if record.radar.file:
        record.radar.samples = _load_npy(record_dir / record.radar.file)
    if load_images:
        load_images_of(record, record_dir)
    return record


def read_missed(record_dir: Path) -> MissedRecord:
    record_dir = Path(record_dir)
    _check_record_dir(record_dir)
    path = record_dir / names.MISSED_JSON
    data = _read_json(path)
    _check_format(data, FORMAT_RECORD, path)
    if data.get("kind") != names.MISSED:
        raise FormatError(f"{path}: kind is {data.get('kind')!r}")
    record = MissedRecord.from_json(data)
    record.labels = read_labels(record_dir)
    record.link_lines = read_link_lines(record_dir)
    if record.radar.file:
        record.radar.samples = _load_npy(record_dir / record.radar.file)
    if record.detector.file:
        record.detector.values = _load_npy(record_dir / record.detector.file)
    return record


def read_record(record_dir: Path, load_images: bool = False) -> Record:
    """A shot or a missed-shot record, by the kind in the folder name."""
    parsed = _check_record_dir(Path(record_dir))
    if parsed.kind == names.SHOT:
        return read_shot(record_dir, load_images)
    return read_missed(record_dir)


def load_frame_image(record_dir: Path, frame: FrameRecord) -> ImagePayload | None:
    """The image of one frame: a uint8 2-D array (PNG) or the JPEG bytes. None if no file."""
    if frame.file is None:
        return None
    path = Path(record_dir) / frame.file
    data = path.read_bytes()  # bytes + imdecode: cv2.imread fails on non-ASCII Windows paths
    if frame.encoding == names.JPEG or path.suffix.lower() == ".jpg":
        return data
    image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    if image is None:
        raise FormatError(f"{path}: cannot decode the PNG image")
    if image.ndim != 2 or image.dtype != np.uint8:
        raise FormatError(f"{path}: not an 8-bit grey image ({image.dtype}, {image.shape})")
    return image


def load_images_of(record: ShotRecord, record_dir: Path) -> None:
    """Load the images of all frames into ``frame.image``."""
    for cam in record.cameras.values():
        for frame in cam.frames:
            frame.image = load_frame_image(record_dir, frame)


# ---------------------------------------------------------------- counts


def compute_counts(folder: Path) -> SessionCounts:
    """The ``counts`` of session.json from the finished records and the events.

    ``restarts``: the ``controller`` events with ``event`` "restart".
    """
    counts = SessionCounts()
    for ref in list_records(folder):
        try:
            labels = read_labels(ref.path)
            if ref.kind == names.SHOT:
                data = _read_json(ref.path / names.SHOT_JSON)
                counts.shots += 1
                verdict = (data.get("checks") or {}).get("verdict")
                if verdict == "pass":
                    counts.passed += 1
                elif verdict == "fail":
                    counts.failed += 1
            else:
                counts.missed += 1
        except (OSError, ValueError) as exc:
            log.warning("cannot count the record %s: %s", ref.path, exc)
            continue
        counts.false_trigger += int(labels.false_trigger)
        counts.bad_capture += int(labels.bad_capture)
    events, _ = read_events(Path(folder) / names.EVENTS_JSONL)
    counts.restarts = sum(
        1 for e in events if e.get("type") == "controller" and e.get("event") == "restart"
    )
    return counts
