"""Names of folders and files (shot record format, sections 4.1, 5.4 and 6.4)."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from flopshot.link.clock import format_utc_us

NAME_MAX = 40
"""Maximum length of the session name part of the session folder (section 4.1)."""

DEFAULT_SESSION_NAME = "session"
"""Name part used when the user name has no letter or digit."""

SHOT = "shot"
MISSED = "missed"
RECORD_KINDS = (SHOT, MISSED)
PARTIAL_SUFFIX = ".partial"

SESSION_JSON = "session.json"
EVENTS_JSONL = "events.jsonl"
LINK_LOG = "link.log"
RECORDS_DIR = "records"
ORPHANS_DIR = "orphans"
CALIBRATIONS_DIR = "calibrations"
CALIBRATION_KIND = "calibration"

SHOT_JSON = "shot.json"
MISSED_JSON = "missed.json"
LABELS_JSON = "labels.json"
ANNOTATIONS_JSON = "annotations.json"
LINK_TXT = "link.txt"
RADAR_NPY = "radar.npy"
DETECTOR_NPY = "detector.npy"
TRUTH_JSON = "truth.json"
"""The truth of a synthetic record (shot record format, section 13). Only the generator
(``flopshot.synth``) writes it; the analysis never reads it."""
CALIBRATION_JSON = "calibration.json"
FIXTURE_JSON = "fixture.json"
ANALYSIS_JSON = "analysis.json"
"""The first analysis result of a shot record (shot record format, section 12.1). A newer
result is ``analysis_<n>.json`` (section 12.2, ``flopshot.storage.results``)."""

PNG_GRAY8 = "png-gray8"
JPEG = "jpeg"
ENCODINGS = (PNG_GRAY8, JPEG)
CAMERAS = ("a", "b")

_RECORD_RE = re.compile(r"^(\d{4,})_(shot|missed)(\.partial)?$")
_CALIBRATION_RE = re.compile(r"^(\d{4,})_calibration(\.partial)?$")


def sanitise_name(name: str) -> str:
    """The session name for the folder: lower-case letters, digits and hyphens, max 40 chars.

    Accents are removed ("Café" -> "cafe"). Each run of other characters becomes one hyphen.
    Hyphens at the start and the end are removed. An empty result becomes "session".
    """
    text = unicodedata.normalize("NFKD", name)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    text = text[:NAME_MAX].rstrip("-")
    return text or DEFAULT_SESSION_NAME


def session_folder_name(start_local: datetime, name: str, suffix: int = 1) -> str:
    """``YYYY-MM-DD_hhmmss_<name>`` with the local start time.

    ``suffix`` > 1 gives ``<name>-<suffix>`` for a folder name that is already used; the name
    is shortened so that the name part stays at 40 characters or less.
    """
    clean = sanitise_name(name)
    if suffix > 1:
        tail = f"-{suffix}"
        clean = clean[: NAME_MAX - len(tail)].rstrip("-") + tail
    return f"{start_local.strftime('%Y-%m-%d_%H%M%S')}_{clean}"


def record_folder_name(number: int, kind: str, partial: bool = False) -> str:
    """``0001_shot``; 4 digits, more digits after 9999 (section 4.1)."""
    if kind not in RECORD_KINDS:
        raise ValueError(f"bad record kind {kind!r}")
    if number < 1:
        raise ValueError(f"bad record number {number}")
    return f"{number:04d}_{kind}" + (PARTIAL_SUFFIX if partial else "")


@dataclass(frozen=True, slots=True)
class RecordName:
    number: int
    kind: str
    partial: bool


def parse_record_folder(name: str) -> RecordName | None:
    """The parts of a record folder name, or None if the name is not a record folder."""
    m = _RECORD_RE.match(name)
    if m is None:
        return None
    return RecordName(int(m.group(1)), m.group(2), m.group(3) is not None)


def record_path(session_folder: Path, number: int, kind: str, partial: bool = False) -> Path:
    return Path(session_folder) / RECORDS_DIR / record_folder_name(number, kind, partial)


def calibration_folder_name(number: int, partial: bool = False) -> str:
    """``0001_calibration``; 4 digits, more digits after 9999 (section 6.5)."""
    if number < 1:
        raise ValueError(f"bad calibration number {number}")
    return f"{number:04d}_{CALIBRATION_KIND}" + (PARTIAL_SUFFIX if partial else "")


@dataclass(frozen=True, slots=True)
class CalibrationName:
    number: int
    partial: bool


def parse_calibration_folder(name: str) -> CalibrationName | None:
    """The parts of a calibration record folder name, or None."""
    m = _CALIBRATION_RE.match(name)
    if m is None:
        return None
    return CalibrationName(int(m.group(1)), m.group(2) is not None)


def calibration_path(session_folder: Path, number: int, partial: bool = False) -> Path:
    return Path(session_folder) / CALIBRATIONS_DIR / calibration_folder_name(number, partial)


def image_extension(encoding: str) -> str:
    if encoding == PNG_GRAY8:
        return "png"
    if encoding == JPEG:
        return "jpg"
    raise ValueError(f"bad image encoding {encoding!r}")


def frame_file_name(camera: str, frame: int, encoding: str) -> str:
    """``cam_a_0.png`` or ``cam_b_1.jpg`` (section 5.4)."""
    if camera not in CAMERAS:
        raise ValueError(f"bad camera {camera!r}")
    return f"cam_{camera}_{frame}.{image_extension(encoding)}"


def orphan_file_name(utc_us: int, camera: str, encoding: str) -> str:
    """``<utc>_<camera>.png`` with ``:`` and ``.`` of the time changed to ``-`` (section 6.4).

    Example: ``2026-12-20T19-30-05-123456Z_a.png``.
    """
    if camera not in CAMERAS:
        raise ValueError(f"bad camera {camera!r}")
    stamp = format_utc_us(utc_us).replace(":", "-").replace(".", "-")
    return f"{stamp}_{camera}.{image_extension(encoding)}"
