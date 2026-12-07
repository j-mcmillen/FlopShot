"""Pure functions for labels.json (shot record format, section 5.2; design section 8).

Each function returns a new ``Labels`` object; none changes its input. ``rewrite_labels`` is
the only function with I/O: it replaces labels.json of a finished record atomically.

Field names in ``history``: ``club``, ``ball``, ``player``, ``note``,
``reports.false_trigger``, ``reports.bad_capture``.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

from flopshot.storage import names
from flopshot.storage.fileio import write_json_atomic
from flopshot.storage.model import (
    BALL_TYPES,
    LABEL_FIELDS,
    REPORT_FIELDS,
    LabelChange,
    Labels,
)

CAPTURE = "capture"
KEY = "key"
BROWSER = "browser"
USER_SOURCES = (KEY, BROWSER)


def new_labels(club: str | None, ball: str | None, player: str | None, utc: str) -> Labels:
    """The labels at the start of a record: the current club, ball and player of the session.

    Each value that is known gets a history entry with the source "capture". A value that is
    None (not known) gets no entry, because nothing changed.
    """
    _check_value("ball", ball)
    history = tuple(
        LabelChange(utc, name, None, value, CAPTURE)
        for name, value in (("club", club), ("ball", ball), ("player", player))
        if value is not None
    )
    return Labels(club=club, ball=ball, player=player, history=history)


def set_field(labels: Labels, field: str, value: Any, source: str, utc: str) -> Labels:
    """Set one label field and add a history entry. No change (and no entry) if equal."""
    if source not in USER_SOURCES:
        raise ValueError(f"bad source {source!r}: use 'key' or 'browser'")
    _check_value(field, value)
    old = labels.get(field)
    if old == value:
        return labels
    return _apply(labels, LabelChange(utc, field, old, value, source))


def toggle_report(labels: Labels, report: str, source: str, utc: str) -> Labels:
    """Toggle ``false_trigger`` or ``bad_capture`` (also accepts ``reports.<name>``)."""
    field = report if report.startswith("reports.") else f"reports.{report}"
    if field not in REPORT_FIELDS:
        raise ValueError(f"bad report {report!r}")
    return set_field(labels, field, not labels.get(field), source, utc)


def apply_current(
    labels: Labels, club: str | None, ball: str | None, player: str | None, source: str, utc: str
) -> Labels:
    """Key L: apply the current club, ball type and player to the record (one entry each)."""
    for name, value in (("club", club), ("ball", ball), ("player", player)):
        labels = set_field(labels, name, value, source, utc)
    return labels


def last_user_change(labels: Labels) -> LabelChange | None:
    """The last history entry with the source "key" or "browser", or None."""
    for change in reversed(labels.history):
        if change.source in USER_SOURCES:
            return change
    return None


def can_undo(labels: Labels) -> bool:
    return last_user_change(labels) is not None


def undo(labels: Labels, utc: str) -> Labels:
    """Undo the last label (section 5.2).

    Finds the last entry with the source "key" or "browser" (the "capture" entries are
    ignored), sets the field to the ``old`` value of that entry and adds one entry with the
    source "key". No entry is removed. A second undo applies to the entry of the first undo,
    so it sets the value back ("redo"). With nothing to undo, the labels are returned as they
    are.
    """
    target = last_user_change(labels)
    if target is None:
        return labels
    current = labels.get(target.field)
    return _apply(labels, LabelChange(utc, target.field, current, target.old, KEY))


def rewrite_labels(record_dir: Path, labels: Labels) -> None:
    """Replace labels.json of a finished record atomically (temporary file, then os.replace).

    labels.json is the only file of a record that can change (format section 3). A ``.partial``
    record belongs to the storage writer and is refused.
    """
    record_dir = Path(record_dir)
    parsed = names.parse_record_folder(record_dir.name)
    if parsed is None or parsed.partial:
        raise ValueError(f"not a finished record folder: {record_dir}")
    if not record_dir.is_dir():
        raise FileNotFoundError(record_dir)
    write_json_atomic(record_dir / names.LABELS_JSON, labels.to_json())


def _apply(labels: Labels, change: LabelChange) -> Labels:
    attr = change.field.removeprefix("reports.")
    return dataclasses.replace(labels, **{attr: change.new}, history=(*labels.history, change))


def _check_value(field: str, value: Any) -> None:
    if field not in LABEL_FIELDS:
        raise ValueError(f"bad label field {field!r}")
    if field in REPORT_FIELDS:
        if not isinstance(value, bool):
            raise ValueError(f"{field} must be true or false")
    elif field == "note":
        if not isinstance(value, str):
            raise ValueError("note must be text")
    elif value is not None and not isinstance(value, str):
        raise ValueError(f"{field} must be text or None")
    if field == "ball" and value is not None and value not in BALL_TYPES:
        raise ValueError(f"ball must be one of {BALL_TYPES} or None")
