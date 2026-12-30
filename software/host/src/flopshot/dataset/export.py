"""Export of a data set: a manifest of records, with or without a copy of the record folders.

Specification: software/docs/dataset-export.md.

- The export never writes into the data root's sessions: ``dest`` (with its links and
  junctions resolved) must not be inside a session folder (a folder with session.json, or a
  session folder name with a ``records`` folder). The record files are only read.
- Copy mode: ``dest`` must not exist. Each record folder is copied without change (no new
  encoding) to ``<dest>/<session folder>/records/<record folder>/``, with the session.json
  of its session. Temporary files (``*.tmp``) of an interrupted labels.json write are not
  copied. The manifest then reads the copied files, so it agrees with them.
- Manifest only: ``dest`` must not exist, or must be an empty folder. The paths in the
  manifest are the absolute paths of the original files.
- Shot data (issue #92): each manifest line has the best analysis result of the record
  (``analysis``, shot record format section 12.2) and the paths of its result files
  (``files.analysis_json``, ``files.analysis_files``). They are read from the same folder as
  the other files of the line (the copy, or the original), not from the index: a result that
  arrived after the index read the record is in the export. The copy contains the result
  files, because it copies each file of a record folder.
- Free space: on the volume of the data root, ``WARN_FREE_BYTES`` (10 GB) must stay free
  after a copy, so that a running session can still arm; on another volume, 256 MiB.
- A record that cannot be read, or whose files cannot be copied, is skipped (``skipped``,
  with the reason): its files are not copied (a copy that failed is removed) and the export
  continues.
- Image labels (task V9-T5): each shot line has ``files.annotations_json`` and the summary
  ``image_labels``. With ``image_labels`` options, the export also writes the COCO file
  ``image_labels_coco.json`` (``label_export``), from the same folder as the line.
- Reference data (issue #144): each line has ``files.reference_json`` and the object ``reference``
  (``reference_index.manifest_reference``). The export reads reference.json from the same folder
  as the other files of the line. If a line has reference data, the export also writes
  ``reference.csv``: one row for each line, with the values in the units of FlopShot.
- The manifest (``manifest.jsonl``) is written last: first to a temporary name, then
  renamed. ``export.json`` is renamed just before it. Thus an export without
  ``manifest.jsonl`` is not complete. If the export fails (or ``progress`` raises, which
  cancels it), the files of the export are removed again.
"""

from __future__ import annotations

import json
import os
import shutil
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flopshot import __version__
from flopshot.cameras.jpeg import JpegImage
from flopshot.dataset.analysis_index import NO_ANALYSIS, manifest_analysis, read_record_analysis
from flopshot.dataset.annotation_index import LabelFile, read_label_file
from flopshot.dataset.csv_text import csv_text
from flopshot.dataset.index import (
    RecordSummary,
    failed_check_names,
    folder_key,
    is_session_folder_name,
)
from flopshot.dataset.label_export import (
    COCO_FILE,
    CocoBuilder,
    ImageLabelOptions,
    read_for_export,
)
from flopshot.dataset.reference_index import (
    CSV_COLUMNS,
    csv_values,
    manifest_reference,
    read_record_reference,
)
from flopshot.storage import names
from flopshot.storage.disk import WARN_FREE_BYTES
from flopshot.storage.events import utc_now
from flopshot.storage.fileio import (
    FormatTexts,
    check_format,
    is_plain_utf8,
    json_line,
    json_text,
    read_format_json,
    rename_with_retry,
    write_text_durable,
)
from flopshot.storage.model import FORMAT_LABELS, FORMAT_RECORD, newest_version
from flopshot.storage.payload import upright_file
from flopshot.storage.reference import NO_READING, REFERENCE_FILE, VALUES

EXPORT_FORMAT = "flopshot-export"
#: The newest version. ``export.json`` has it only if an image of the manifest has a
#: ``file_rotation``: a reader of version 1 would show that picture upside down. Else version 1.
EXPORT_FORMAT_VERSION = 2
COCO_IMAGES = "image_labels_coco"  # the turned image files of the COCO file
MANIFEST = "manifest.jsonl"
EXPORT_JSON = "export.json"
REFERENCE_CSV = "reference.csv"
#: Free space that must stay on the disk after a copy (a volume without the data root).
FREE_MARGIN_BYTES = 256 * 1024 * 1024
#: Free space that must stay on the volume of the data root after a copy: the warning level
#: of the app (design 12), well above the level at which a running session cannot arm.
DATA_FREE_BYTES = WARN_FREE_BYTES

Progress = Callable[[int, int], None]


class ExportError(RuntimeError):
    """The export cannot start (a bad destination, not enough free space)."""


@dataclass(frozen=True, slots=True)
class SkippedRecord:
    record: RecordSummary
    text: str


@dataclass(frozen=True, slots=True)
class ExportResult:
    dest: Path
    manifest: Path
    export_json: Path
    count: int
    copy_files: bool
    bytes_copied: int = 0
    files_copied: int = 0
    skipped: tuple[SkippedRecord, ...] = ()
    #: The lines of the manifest with an analysis result (``analysis`` is not ``null``).
    with_analysis: int = 0
    #: The COCO file of the image labels (None: not requested), and its numbers.
    image_labels_file: Path | None = None
    image_label_images: int = 0
    image_label_annotations: int = 0
    #: The lines of the manifest with reference data (values or "no reading").
    with_reference: int = 0


# ---------------------------------------------------------------- checks


def _inside(path: Path, folder: Path) -> bool:
    p, f = folder_key(path), folder_key(folder)
    return p == f or p.startswith(f.rstrip(os.sep) + os.sep)


def nearest_existing(path: Path) -> Path:
    """The path, or its nearest parent folder that exists."""
    for candidate in (path, *path.parents):
        if candidate.exists():
            return candidate
    return Path(path.anchor or ".")


def resolved(path: Path) -> Path:
    """``path`` with the links and junctions of its existing part resolved."""
    path = Path(os.path.abspath(path))
    base = nearest_existing(path)
    try:
        real = base.resolve(strict=True)
    except (OSError, RuntimeError):
        real = base
    return real.joinpath(*path.parts[len(base.parts) :])


def is_session_folder(folder: Path) -> bool:
    """True for a session folder: it has session.json, or it has the name of a session
    folder and a ``records`` folder."""
    try:
        if (folder / names.SESSION_JSON).is_file():
            return True
        return is_session_folder_name(folder.name) and (folder / names.RECORDS_DIR).is_dir()
    except OSError:
        return False


def _check_dest(dest: Path, records: Sequence[RecordSummary], copy_files: bool) -> None:
    real = resolved(dest)
    for folder in {folder_key(r.session_folder): r.session_folder for r in records}.values():
        if _inside(dest, folder) or _inside(real, resolved(folder)):
            raise ExportError(f"the export folder must not be inside a session: {folder}")
    for parent in (real, *real.parents):
        if parent.exists() and is_session_folder(parent):
            raise ExportError(f"the export folder must not be inside a session: {parent}")
    if dest.exists():
        if copy_files:
            raise ExportError(f"the export folder exists: {dest}. Give a new folder.")
        if not dest.is_dir() or any(dest.iterdir()):
            raise ExportError(f"the export folder must be new or empty: {dest}")


def _check_free_space(dest: Path, records: Sequence[RecordSummary], size: int) -> None:
    """Enough free space for a copy of ``size`` bytes (see the module text)."""
    target = nearest_existing(Path(os.path.abspath(dest)))
    keep = FREE_MARGIN_BYTES
    try:
        device = target.stat().st_dev
        roots = {r.session_folder.parent for r in records}
        if any(root.exists() and root.stat().st_dev == device for root in roots):
            keep = DATA_FREE_BYTES  # the volume of the data root: the capture needs it
    except OSError:
        keep = DATA_FREE_BYTES
    free = shutil.disk_usage(target).free
    if size + keep > free:
        raise ExportError(
            f"not enough free space: the copy needs {size / 2**30:.2f} GB and "
            f"{keep / 2**30:.2f} GB must stay free on this disk; {free / 2**30:.2f} GB free"
        )


def _copy_list(record: RecordSummary) -> list[Path]:
    return sorted(
        p for p in record.folder.rglob("*") if p.is_file() and not p.name.endswith(".tmp")
    )


# ---------------------------------------------------------------- manifest lines


_TEXTS = FormatTexts(
    not_json=None,  # the reason of the skipped record has the error of the JSON module
    not_object="{where} is not a JSON object",
    bad_format="not a record of the shot record format",
    bad_version="{where}: format_version {found!r} cannot be read",
)


def _load(path: Path) -> tuple[dict[str, Any], bytes]:
    """The JSON object of a file, and the bytes of the file."""
    raw = path.read_bytes()
    data = read_format_json(
        path, None, texts=_TEXTS, where=path.name, detect_encoding=True, raw=raw
    )
    return data, raw


def _map(v: Any) -> Mapping[str, Any]:
    return v if isinstance(v, Mapping) else {}


def _int(v: Any) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _check_value(checks: Mapping[str, Any], name: str) -> Any:
    for r in checks.get("results") or []:
        if isinstance(r, Mapping) and r.get("name") == name:
            return r.get("value")
    return None


def manifest_entry(
    record: RecordSummary, folder: Path, path_of: Callable[[Path], str]
) -> dict[str, Any]:
    """The manifest object of one record. ``folder``: where its files are read (the copy or
    the original). ``path_of``: the text of a path in the manifest."""
    return _entry_and_labels(record, folder, path_of)[0]


def _entry_and_labels(
    record: RecordSummary, folder: Path, path_of: Callable[[Path], str]
) -> tuple[dict[str, Any], LabelFile]:
    """``manifest_entry``, and the read of ``annotations.json`` that it used: the COCO file uses
    the same read."""
    main_name = names.SHOT_JSON if record.kind == names.SHOT else names.MISSED_JSON
    data, raw = _load(folder / main_name)
    labels, _ = _load(folder / names.LABELS_JSON)
    record_version = newest_version(FORMAT_RECORD)
    check_format(data, FORMAT_RECORD, record_version, texts=_TEXTS, where=main_name)
    labels_version = newest_version(FORMAT_LABELS)
    check_format(labels, FORMAT_LABELS, labels_version, texts=_TEXTS, where=names.LABELS_JSON)
    reports = _map(labels.get("reports"))
    radar = _map(data.get("radar"))

    def file_or_none(name: Any) -> str | None:
        if not isinstance(name, str) or not name:
            return None
        p = folder / name
        return path_of(p) if p.is_file() else None

    files: dict[str, Any] = {
        "folder": path_of(folder),
        "record_json": path_of(folder / main_name),
        "labels_json": path_of(folder / names.LABELS_JSON),
        "link_txt": file_or_none(names.LINK_TXT),
        "radar_npy": file_or_none(radar.get("file")),
        "truth_json": file_or_none(names.TRUTH_JSON),
        "reference_json": file_or_none(REFERENCE_FILE),
    }
    reference = read_record_reference(folder)
    if reference.transient:
        raise OSError(f"{REFERENCE_FILE} cannot be read now")
    # The analysis result files of the folder (a missed-shot record has none, section 12.1).
    analysis = read_record_analysis(folder) if record.kind == names.SHOT else NO_ANALYSIS
    if analysis.transient:
        raise OSError("an analysis result file cannot be read now")
    # The path of the best result, only if the line has that result (``analysis`` not null).
    shown = manifest_analysis(analysis)
    files["analysis_json"] = None if shown is None else file_or_none(analysis.shot_data.file)
    files["analysis_files"] = [path_of(folder / name) for name in analysis.files]
    entry: dict[str, Any] = {
        "session": {
            "folder": record.session_folder.name,
            "name": record.session_name,
            "session_id": record.session_id or data.get("session_id"),
            "start_utc": record.session_start_utc,
            "synthetic": getattr(record, "synthetic", False),
        },
        "record": record.number,
        "kind": record.kind,
        "created_utc": data.get("created_utc"),
        "files": files,
        "labels": {
            "club": labels.get("club"),
            "ball": labels.get("ball"),
            "player": labels.get("player"),
            "note": labels.get("note") or "",
            "false_trigger": reports.get("false_trigger") is True,
            "bad_capture": reports.get("bad_capture") is True,
        },
    }
    radar_summary: dict[str, Any] = {
        "status": radar.get("status"),
        "fs": radar.get("fs"),
        "first_us": radar.get("first_us"),
        "n": radar.get("n"),
        "missing": radar.get("missing"),
    }
    if record.kind == names.SHOT:
        files["images"] = _images(data, folder, path_of)
        files["detector_npy"] = None
        checks = _map(data.get("checks"))
        ctrl = _map(data.get("controller_record"))
        flags = _map(ctrl.get("flags"))
        settings = _map(data.get("settings"))
        entry["capture"] = {
            "verdict": checks.get("verdict"),
            "checks_version": checks.get("version"),
            "failed_checks": list(failed_check_names(checks)),
            "real_shot": record.real_shot,
            "trigger": data.get("trigger"),
            "camera_status": {
                c: _map(_map(data.get("cameras")).get(c)).get("status") for c in "ab"
            },
            "flash_us": ctrl.get("flash_us"),
            "flash_error": ctrl.get("flash_error"),
            "frames": _frames(data),
            "stream": {c: _stream(data, c) for c in "ab"},
            "settings": {
                "controller": settings.get("controller"),
                "cameras": settings.get("cameras"),
            },
            "clock_offset_us": _map(data.get("clock")).get("offset_us"),
        }
        trigger_us = _int(ctrl.get("trigger_us"))
        impact_us = _int(ctrl.get("mic_us")) if flags.get("mic_seen") is True else None
        lead = _check_value(checks, "detection_before_impact")
        radar_summary.update(
            {
                "trigger_us": trigger_us,
                "radar_us": _int(ctrl.get("radar_us")),
                "impact_us": impact_us,
                "detection_lead_us": _int(lead),
                "chunks_expected": radar.get("chunks_expected"),
                "chunks_received": radar.get("chunks_received"),
            }
        )
    else:
        detector = _map(data.get("detector"))
        files["images"] = []
        files["detector_npy"] = file_or_none(detector.get("file"))
        entry["capture"] = {
            "verdict": None,
            "failed_checks": [],
            "real_shot": False,
            "trigger": None,
            "missed_status": data.get("status"),
            "press_utc": data.get("press_utc"),
            "detector": {
                "block_us": detector.get("block_us"),
                "first_us": detector.get("first_us"),
                "n": detector.get("n"),
            },
            "clock_offset_us": _map(data.get("clock")).get("offset_us"),
        }
        radar_summary.update(
            {"trigger_us": None, "radar_us": None, "impact_us": None, "detection_lead_us": None}
        )
    entry["radar"] = radar_summary
    entry["analysis"] = shown
    label_file = LabelFile()
    if record.kind == names.SHOT:
        files["annotations_json"] = file_or_none(names.ANNOTATIONS_JSON)
        label_file = read_label_file(folder, data if is_plain_utf8(raw) else None)
    else:
        files["annotations_json"] = None
    entry["image_labels"] = label_file.summary().to_json()
    entry["reference"] = manifest_reference(reference)
    return entry, label_file


def _camera_frames(data: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    cams = _map(data.get("cameras"))
    out: list[tuple[str, Mapping[str, Any]]] = []
    for c in names.CAMERAS:
        for f in _map(cams.get(c)).get("frames") or []:
            if isinstance(f, Mapping):
                out.append((c, f))
    return out


def _images(
    data: Mapping[str, Any], folder: Path, path_of: Callable[[Path], str]
) -> list[dict[str, Any]]:
    images = []
    for camera, f in _camera_frames(data):
        name = f.get("file")
        if not isinstance(name, str) or not (folder / name).is_file():
            continue
        image = {
            "camera": camera,
            "frame": f.get("frame"),
            "path": path_of(folder / name),
            "encoding": f.get("encoding"),
            "width": f.get("width"),
            "height": f.get("height"),
        }
        if f.get("file_rotation"):  # shot record format, section 5.4
            image["file_rotation"] = f["file_rotation"]
        images.append(image)
    return images


def _frames(data: Mapping[str, Any]) -> list[dict[str, Any]]:
    out = []
    for camera, f in _camera_frames(data):
        entry = {
            "camera": camera,
            "frame": f.get("frame"),
            "status": f.get("status"),
            "trigger_us": f.get("trigger_us"),
            "flash_us": f.get("flash_us"),
            "frame_delay_ms": f.get("frame_delay_ms"),
        }
        # A frame of a stream window (shot record format, section 5.7).
        for key in ("open_us", "close_us", "ball_flashes", "club_flashes", "level", "light"):
            if key in f:
                entry[key] = f[key]
        out.append(entry)
    return out


def _stream(data: Mapping[str, Any], camera: str) -> dict[str, Any] | None:
    """How far the flash lists of the frames of a stream window can be trusted (shot record
    format, section 5.7). None for a camera without a stream window."""
    stream = _map(_map(data.get("cameras")).get(camera)).get("stream")
    if not isinstance(stream, Mapping):
        return None
    shutter = _map(stream.get("shutter"))
    return {
        "shutter_source": shutter.get("source"),
        "open_rule": shutter.get("open_rule"),
        "frame_delay_source": stream.get("frame_delay_source"),
        "light": stream.get("light"),
        "frames_missing": stream.get("frames_missing"),
        "flashes_outside": stream.get("flashes_outside"),
    }


# ---------------------------------------------------------------- export


def export_manifest(
    records: Sequence[RecordSummary],
    dest: Path,
    copy_files: bool,
    progress: Progress | None = None,
    *,
    description: str = "",
    image_labels: ImageLabelOptions | Mapping[str, Any] | None = None,
) -> ExportResult:
    """Export ``records`` (normally the records that the browser filter shows) to ``dest``.

    ``description``: the filter in words (``Filter.describe``), for export.json.
    ``image_labels``: also write the COCO file of the image labels with these options
    (``label_export.ImageLabelOptions``, or a mapping of its fields). None: no COCO file.
    ``progress(done, total)`` is called at the start and after each record; an exception
    from it cancels the export. A record that cannot be read is skipped (``skipped``).
    """
    dest = Path(os.path.abspath(dest))
    options = None if image_labels is None else ImageLabelOptions.from_value(image_labels)
    _check_dest(dest, records, copy_files)
    total = len(records)
    plan: list[list[Path]] = []
    if copy_files:
        plan = [_copy_list(r) for r in records]
        size = sum(_size(p) for files in plan for p in files)
        _check_free_space(dest, records, size)
    created = not dest.exists()
    try:
        dest.mkdir(parents=True, exist_ok=not created)
    except FileExistsError as exc:  # made at this moment by another program
        raise ExportError(f"the export folder exists: {dest}. Give a new folder.") from exc
    tag = uuid.uuid4().hex[:8]
    manifest_tmp = dest / f"{MANIFEST}.{tag}.tmp"
    export_tmp = dest / f"{EXPORT_JSON}.{tag}.tmp"
    coco_tmp = dest / f"{COCO_FILE}.{tag}.tmp"
    csv_tmp = dest / f"{REFERENCE_CSV}.{tag}.tmp"
    written: list[Path] = []

    def upright(entry: Mapping[str, Any], image: Mapping[str, Any]) -> str:
        path = _write_upright(dest, entry, image)
        written.append(path)
        return path_text(path)

    path_text = _path_text(dest, copy_files)
    coco = CocoBuilder(options, upright) if options is not None else None
    try:
        if progress is not None:
            progress(0, total)
        lines: list[str] = []
        reference_rows: list[list[Any]] = []
        skipped: list[SkippedRecord] = []
        n_files = n_bytes = synthetic = with_analysis = with_reference = 0
        turned = False
        copied_sessions: set[str] = set()
        for k, record in enumerate(records):
            try:
                # First from the original files: a record that cannot be read is skipped
                # before any of its files is copied.
                entry, label_file = _entry_and_labels(
                    record, record.folder, path_text if not copy_files else str
                )
            except (OSError, ValueError) as exc:
                skipped.append(SkippedRecord(record, f"{type(exc).__name__}: {exc}"))
                entry = None
            if entry is not None and copy_files:
                copied = _copy_record(record, plan[k], dest, copied_sessions)
                if isinstance(copied, str):
                    skipped.append(SkippedRecord(record, copied))
                    entry = None
                else:
                    n_files, n_bytes = n_files + copied[0], n_bytes + copied[1]
                    target = dest / record.session_folder.name / names.RECORDS_DIR
                    target = target / record.folder.name
                    try:
                        # Again from the copied files, so that the manifest agrees with them.
                        entry, label_file = _entry_and_labels(record, target, path_text)
                    except (OSError, ValueError) as exc:
                        shutil.rmtree(target, ignore_errors=True)
                        skipped.append(SkippedRecord(record, f"{type(exc).__name__}: {exc}"))
                        entry = None
            if entry is not None and coco is not None and record.kind == names.SHOT:
                source = record.folder
                if copy_files:
                    source = dest / record.session_folder.name / names.RECORDS_DIR
                    source = source / record.folder.name
                try:
                    labels, problems = read_for_export(source, label_file)
                except OSError as exc:  # cannot be read now: as an analysis file
                    if copy_files:
                        shutil.rmtree(source, ignore_errors=True)
                    skipped.append(SkippedRecord(record, f"{type(exc).__name__}: {exc}"))
                    entry = None
                else:
                    coco.add_record(entry, labels, problems)
            if entry is not None:
                lines.append(json_line(entry) + "\n")
                turned |= any("file_rotation" in image for image in entry["files"]["images"])
                synthetic += 1 if entry["session"]["synthetic"] else 0
                with_analysis += 1 if entry["analysis"] is not None else 0
                reference_rows.append(csv_values(entry))
                with_reference += 1 if _has_reference(entry) else 0
            if progress is not None:
                progress(k + 1, total)
        info = {
            "format": EXPORT_FORMAT,
            "format_version": EXPORT_FORMAT_VERSION if turned else 1,
            "created_utc": utc_now(),
            "app": {"version": __version__},
            "filter": description or "",
            "count": len(lines),
            "synthetic": synthetic,
            "with_analysis": with_analysis,
            "with_reference": with_reference,
            "copy_files": copy_files,
            "skipped": [
                {
                    "session": s.record.session_folder.name,
                    "record": s.record.number,
                    "kind": s.record.kind,
                    "reason": s.text,
                }
                for s in skipped
            ],
            "manifest": MANIFEST,
            "image_labels": None,
            "reference_csv": REFERENCE_CSV if with_reference else None,
        }
        if with_reference:  # with a byte order mark, as the other CSV files of the app
            write_text_durable(csv_tmp, "\ufeff" + csv_text(CSV_COLUMNS, reference_rows))
            rename_with_retry(csv_tmp, dest / REFERENCE_CSV)
            written.append(dest / REFERENCE_CSV)
        if coco is not None:
            info["image_labels"] = {
                "file": COCO_FILE,
                "format": "coco",
                "images": len(coco.images),
                "annotations": len(coco.annotations),
                "options": coco.options.to_json(),
            }
            created_utc = str(info["created_utc"])
            write_text_durable(coco_tmp, json_text(coco.to_json(created_utc, description or "")))
            rename_with_retry(coco_tmp, dest / COCO_FILE)
            written.append(dest / COCO_FILE)
        write_text_durable(manifest_tmp, "".join(lines))
        write_text_durable(export_tmp, json_text(info))
        rename_with_retry(export_tmp, dest / EXPORT_JSON)
        written.append(dest / EXPORT_JSON)
        rename_with_retry(manifest_tmp, dest / MANIFEST)  # last: the export is complete
    except BaseException:
        manifest_tmp.unlink(missing_ok=True)
        export_tmp.unlink(missing_ok=True)
        coco_tmp.unlink(missing_ok=True)
        csv_tmp.unlink(missing_ok=True)
        for p in written:
            p.unlink(missing_ok=True)
        if created:
            shutil.rmtree(dest, ignore_errors=True)
        raise
    return ExportResult(
        dest,
        dest / MANIFEST,
        dest / EXPORT_JSON,
        len(lines),
        copy_files,
        n_bytes,
        n_files,
        tuple(skipped),
        with_analysis,
        dest / COCO_FILE if coco is not None else None,
        len(coco.images) if coco is not None else 0,
        len(coco.annotations) if coco is not None else 0,
        with_reference,
    )


def _write_upright(dest: Path, entry: Mapping[str, Any], image: Mapping[str, Any]) -> Path:
    """The turned copy of an image file with a ``file_rotation``, for the COCO file: a training
    program does not know the field, thus the labels would be on a picture that is upside down."""
    source = dest / str(image["path"])  # a full path stays as it is
    data = upright_file(JpegImage(source.read_bytes(), int(image["file_rotation"])))
    folder = dest / COCO_IMAGES / str(entry["session"]["folder"]) / source.parent.name
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{source.stem}.png"
    path.write_bytes(data)
    return path


def _has_reference(entry: Mapping[str, Any]) -> bool:
    """The line has reference data. A file with an error or with only bad values has none."""
    found = entry["reference"]
    return found is not None and found["reading"] in (VALUES, NO_READING)


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0  # the copy of the record fails later and skips it


def _copy_record(
    record: RecordSummary, files: Sequence[Path], dest: Path, copied_sessions: set[str]
) -> tuple[int, int] | str:
    """Copy the files of one record (and session.json of its session, once). Returns (files,
    bytes), or the reason of a skip: then nothing of the record stays in the export."""
    session_dest = dest / record.session_folder.name
    target = session_dest / names.RECORDS_DIR / record.folder.name
    if target.exists():
        return "the record is twice in the list"
    n_files = n_bytes = 0
    try:
        for src in files:
            out = target / src.relative_to(record.folder)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, out)
            n_files += 1
            n_bytes += out.stat().st_size
    except OSError as exc:  # for example a file that another program has open
        shutil.rmtree(target, ignore_errors=True)
        return f"the files were not copied: {type(exc).__name__}: {exc}"
    key = folder_key(record.session_folder)
    if key not in copied_sessions:
        src = record.session_folder / names.SESSION_JSON
        try:
            if src.is_file():
                session_dest.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, session_dest / names.SESSION_JSON)
                n_files += 1
                n_bytes += src.stat().st_size
            copied_sessions.add(key)
        except OSError:
            pass  # the record is complete; the next record of the session tries again
    return n_files, n_bytes


def _path_text(dest: Path, copy_files: bool) -> Callable[[Path], str]:
    if copy_files:
        return lambda p: p.relative_to(dest).as_posix()
    return lambda p: os.path.abspath(p)


def read_manifest(path: Path) -> list[dict[str, Any]]:
    """The objects of a manifest.jsonl file (for the tests and for later tools)."""
    with Path(path).open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
