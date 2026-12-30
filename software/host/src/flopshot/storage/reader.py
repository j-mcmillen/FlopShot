"""Reader of the shot record format (software/docs/shot-record-format.md).

- ``read_session``: session.json, events.jsonl, the finished records (``.partial`` folders are
  listed apart and never read as records), the orphan files.
- ``read_record`` / ``read_shot`` / ``read_missed``: one record back into the model. The radar
  and detector arrays and the link lines are read at once; the images only on request
  (``load_images`` or ``load_frame_image``).
- Unknown JSON fields are kept in ``extra`` (format section 3). A file of another format or of
  a later format version gives ``FormatError`` (format section 10). A damaged file (not JSON,
  a required field missing, a value of a bad type) also gives ``FormatError``.
- ``radar.npy`` must be ``<i4`` with the shape (n, 2) and ``detector.npy`` ``<f4`` with the
  shape (n,), with the ``n`` of the record; else ``FormatError``. If the main JSON file names
  one of them and the file is missing, the record is read without that data: a warning in the
  log, ``samples`` or ``values`` is ``None``, and ``file`` keeps the name.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import Any

import cv2
import numpy as np

from flopshot.cameras.jpeg import JpegImage
from flopshot.storage import names
from flopshot.storage.fileio import check_format, read_format_json
from flopshot.storage.model import (
    FORMAT_LABELS,
    FORMAT_RECORD,
    FORMAT_SESSION,
    FrameRecord,
    ImagePayload,
    Labels,
    MissedRecord,
    Record,
    SessionCounts,
    SessionInfo,
    ShotRecord,
    newest_version,
)

log = logging.getLogger(__name__)

RADAR_DTYPE = np.dtype("<i4")
DETECTOR_DTYPE = np.dtype("<f4")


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
    """The JSON object of a file. ``OSError`` if it cannot be read; ``FormatError`` if damaged."""
    return read_format_json(path, None, error=FormatError)


def _check_format(data: dict[str, Any], expected: str, path: Path) -> None:
    check_format(data, expected, newest_version(expected), error=FormatError, where=str(path))


def _read_format(path: Path, expected: str) -> dict[str, Any]:
    return read_format_json(path, expected, newest_version(expected), error=FormatError)


def _parse[T](path: Path, build: Callable[[dict[str, Any]], T], data: dict[str, Any]) -> T:
    """``build(data)``; a missing field or a bad value type gives ``FormatError``."""
    try:
        return build(data)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise FormatError(f"{path}: bad or missing field: {type(exc).__name__}: {exc}") from exc


# ---------------------------------------------------------------- session


def read_session_info(folder: Path) -> SessionInfo:
    path = Path(folder) / names.SESSION_JSON
    data = _read_format(path, FORMAT_SESSION)
    return _parse(path, SessionInfo.from_json, data)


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
    data = _read_format(path, FORMAT_LABELS)
    return _parse(path, Labels.from_json, data)


def read_link_lines(record_dir: Path) -> list[str]:
    path = Path(record_dir) / names.LINK_TXT
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [ln.removesuffix("\r") for ln in lines]


def _load_npy(path: Path) -> np.ndarray | None:
    """The array of a .npy file. ``None`` and a warning in the log if the file is missing (the
    other data of the record is still good); ``FormatError`` if the file is damaged."""
    try:
        array = np.load(path, allow_pickle=False)
    except FileNotFoundError:
        log.warning("%s: the file %s is missing; ignored", path.parent.name, path.name)
        return None
    except (ValueError, EOFError) as exc:
        raise FormatError(f"{path}: not a valid .npy file: {exc}") from exc
    if not isinstance(array, np.ndarray):
        raise FormatError(f"{path}: not one array")
    return array


def load_radar(path: Path, n: int | None) -> np.ndarray | None:
    """radar.npy: ``<i4``, shape (n, 2) (format section 5.5). ``FormatError`` if not.
    ``None`` if the file is missing."""
    array = _load_npy(path)
    if array is None:
        return None
    if array.dtype != RADAR_DTYPE or array.ndim != 2 or array.shape[1] != 2:
        raise FormatError(f"{path}: radar data must be <i4 (n, 2), not {array.dtype} {array.shape}")
    if n is not None and array.shape[0] != n:
        raise FormatError(f"{path}: {array.shape[0]} rows, the record says n = {n}")
    return array


def load_detector(path: Path, n: int | None) -> np.ndarray | None:
    """detector.npy: ``<f4``, shape (n,) (format section 8). ``FormatError`` if not.
    ``None`` if the file is missing."""
    array = _load_npy(path)
    if array is None:
        return None
    if array.dtype != DETECTOR_DTYPE or array.ndim != 1:
        raise FormatError(
            f"{path}: detector data must be <f4 (n,), not {array.dtype} {array.shape}"
        )
    if n is not None and array.shape[0] != n:
        raise FormatError(f"{path}: {array.shape[0]} values, the record says n = {n}")
    return array


def _check_record_dir(record_dir: Path) -> names.RecordName:
    parsed = names.parse_record_folder(record_dir.name)
    if parsed is None:
        raise FormatError(f"{record_dir}: not a record folder name")
    if parsed.partial:
        raise FormatError(f"{record_dir}: the record is not complete (.partial)")
    return parsed


def frame_name_problem(file: object) -> str:
    """The problem of the text of a frame file name from ``shot.json``, or "" if it is a plain
    file name (no path separator, no drive). No access to the disk."""
    if not isinstance(file, str) or not file:
        return "the frame file name is not a text"
    if (
        file in (".", "..")
        or "/" in file
        or "\\" in file
        or PureWindowsPath(file).name != file
        or Path(file).name != file
    ):
        return f"the frame file {file!r} is not a plain file name"
    return ""


def frame_file_problem(record_dir: Path, file: object) -> str:
    """The problem of a frame file name from ``shot.json``, or "" if it is good. A good name is
    a plain file name (``frame_name_problem``) of a file in the record folder."""
    problem = frame_name_problem(file)
    if problem:
        return problem
    record_dir = Path(record_dir)
    try:
        inside = (record_dir / file).resolve().is_relative_to(record_dir.resolve())
    except (OSError, ValueError):
        inside = False
    if not inside:
        return f"the frame file {file!r} is not in the record folder"
    return ""


def _drop_bad_frame_files(record: ShotRecord, record_dir: Path) -> None:
    """A frame file name that is not a plain file name in the record folder is ignored (the
    frame then has no image file). The log and ``record.frame_problems`` tell the problem."""
    for camera, cam in record.cameras.items():
        for frame in cam.frames:
            if frame.file is None:
                continue
            problem = frame_file_problem(record_dir, frame.file)
            if problem:
                log.warning(
                    "%s: camera %s frame %s: %s; ignored",
                    record_dir.name,
                    camera,
                    frame.frame,
                    problem,
                )
                record.frame_problems[(camera, frame.frame)] = problem
                frame.file = None


def read_shot(record_dir: Path, load_images: bool = False) -> ShotRecord:
    record_dir = Path(record_dir)
    _check_record_dir(record_dir)
    path = record_dir / names.SHOT_JSON
    data = _read_format(path, FORMAT_RECORD)
    if data.get("kind") != names.SHOT:
        raise FormatError(f"{path}: kind is {data.get('kind')!r}")
    record = _parse(path, ShotRecord.from_json, data)
    _drop_bad_frame_files(record, record_dir)
    record.labels = read_labels(record_dir)
    record.link_lines = read_link_lines(record_dir)
    if record.radar.file:
        record.radar.samples = load_radar(record_dir / record.radar.file, record.radar.n)
    if load_images:
        load_images_of(record, record_dir)
    return record


def read_missed(record_dir: Path) -> MissedRecord:
    record_dir = Path(record_dir)
    _check_record_dir(record_dir)
    path = record_dir / names.MISSED_JSON
    data = _read_format(path, FORMAT_RECORD)
    if data.get("kind") != names.MISSED:
        raise FormatError(f"{path}: kind is {data.get('kind')!r}")
    record = _parse(path, MissedRecord.from_json, data)
    record.labels = read_labels(record_dir)
    record.link_lines = read_link_lines(record_dir)
    if record.radar.file:
        record.radar.samples = load_radar(record_dir / record.radar.file, record.radar.n)
    if record.detector.file:
        record.detector.values = load_detector(record_dir / record.detector.file, record.detector.n)
    return record


def read_record(record_dir: Path, load_images: bool = False) -> Record:
    """A shot or a missed-shot record, by the kind in the folder name."""
    parsed = _check_record_dir(Path(record_dir))
    if parsed.kind == names.SHOT:
        return read_shot(record_dir, load_images)
    return read_missed(record_dir)


def load_frame_image(record_dir: Path, frame: FrameRecord) -> ImagePayload | None:
    """The image of one frame: a uint8 2-D array (PNG) or the JPEG bytes with
    the turn that ``cameras.jpeg.decode_grey`` does (``file_rotation``). None if no file."""
    if frame.file is None:
        return None
    problem = frame_file_problem(Path(record_dir), frame.file)
    if problem:
        log.warning("%s: frame %s: %s; ignored", Path(record_dir).name, frame.frame, problem)
        return None
    path = Path(record_dir) / frame.file
    data = path.read_bytes()  # bytes + imdecode: cv2.imread fails on non-ASCII Windows paths
    if frame.encoding == names.JPEG or path.suffix.lower() == ".jpg":
        return JpegImage(data, frame.file_rotation)
    try:
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    except cv2.error as exc:  # an empty file: OpenCV refuses the empty buffer
        raise FormatError(f"{path}: cannot decode the PNG image: {exc}") from exc
    if image is None:
        raise FormatError(f"{path}: cannot decode the PNG image")
    if image.ndim != 2 or image.dtype != np.uint8:
        raise FormatError(f"{path}: not an 8-bit grey image ({image.dtype}, {image.shape})")
    return cv2.flip(image, -1) if frame.file_rotation == 180 else image


def load_images_of(record: ShotRecord, record_dir: Path) -> None:
    """Load the images of all frames into ``frame.image``."""
    for cam in record.cameras.values():
        for frame in cam.frames:
            frame.image = load_frame_image(record_dir, frame)


# ---------------------------------------------------------------- counts


def compute_counts(folder: Path) -> SessionCounts:
    """The ``counts`` of session.json from the finished records and the events.

    A record that cannot be read is not counted (a warning in the log).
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
        except Exception as exc:  # one damaged record must not stop the end of the session
            log.warning("cannot count the record %s: %s: %s", ref.path, type(exc).__name__, exc)
            continue
        counts.false_trigger += int(labels.false_trigger)
        counts.bad_capture += int(labels.bad_capture)
    events, _ = read_events(Path(folder) / names.EVENTS_JSONL)
    counts.restarts = sum(
        1 for e in events if e.get("type") == "controller" and e.get("event") == "restart"
    )
    return counts
