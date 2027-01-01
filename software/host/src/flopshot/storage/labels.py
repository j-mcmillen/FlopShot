"""Pure functions for labels.json (shot record format, section 5.2; design section 8).

Each function returns a new ``Labels`` object; none changes its input. ``rewrite_labels`` is
the only function with I/O: it replaces labels.json of a finished record atomically.

Field names in ``history``: ``club``, ``ball``, ``player``, ``note``,
``reports.false_trigger``, ``reports.bad_capture``.

Sources: ``capture`` (the values at the start of a record), ``key`` (a key of the main
window), ``browser`` (the shot browser) and ``auto`` (the app: the automatic false-trigger
report of the tee watcher, issues #53 and #54). Undo applies to ``key``, ``browser`` and
``auto`` changes: the user can undo an automatic report.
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
AUTO = "auto"
USER_SOURCES = (KEY, BROWSER)
#: The sources that ``set_field`` accepts and that undo applies to.
CHANGE_SOURCES = (KEY, BROWSER, AUTO)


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
    if source not in CHANGE_SOURCES:
        raise ValueError(f"bad source {source!r}: use 'key', 'browser' or 'auto'")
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
    """Key L: apply the current club, ball type and player to the record.

    One entry for each field that changes, all with the same ``utc`` and ``source``. Thus
    ``undo`` sees them as one change (section 5.2).
    """
    for name, value in (("club", club), ("ball", ball), ("player", player)):
        labels = set_field(labels, name, value, source, utc)
    return labels


def last_user_change(labels: Labels) -> LabelChange | None:
    """The last history entry with the source "key", "browser" or "auto", or None."""
    group = last_user_group(labels)
    return group[-1] if group else None


def last_user_group(labels: Labels) -> tuple[LabelChange, ...]:
    """The last change of the user: one entry, or more entries that one command wrote.

    The last entry with the source "key", "browser" or "auto" (the automatic false-trigger
    report: the user can undo it), and the entries directly before it with the same ``utc``
    and the same ``source`` (key L writes up to three such entries). Empty if there is no such
    entry.
    """
    history = labels.history
    end = len(history)
    while end > 0 and history[end - 1].source not in CHANGE_SOURCES:
        end -= 1
    if end == 0:
        return ()
    last = history[end - 1]
    start = end - 1
    while (
        start > 0
        and history[start - 1].utc == last.utc
        and history[start - 1].source == last.source
    ):
        start -= 1
    return tuple(history[start:end])


def can_undo(labels: Labels) -> bool:
    return last_user_change(labels) is not None


def undo(labels: Labels, utc: str) -> Labels:
    """Undo the last label (section 5.2).

    Finds the last change of the user or of the tee watcher (``last_user_group``; the "capture"
    entries are ignored). For each entry of that change, from the last to the first, sets the field
    to the ``old`` value of the entry and adds one entry with the source "key" and this ``utc``. No
    entry is removed. A second undo applies to the entries of the first undo (same ``utc``, source
    "key"), so it sets all the values back ("redo"). With nothing to undo, the labels are returned
    as they are.
    """
    group = last_user_group(labels)
    for target in reversed(group):
        current = labels.get(target.field)
        labels = _apply(labels, LabelChange(utc, target.field, current, target.old, KEY))
    return labels


def rewrite_labels(record_dir: Path, labels: Labels) -> None:
    """Replace labels.json of a finished record atomically (temporary file, then os.replace).

    labels.json is the only file of a record that can change (format section 3). A ``.partial``
    record belongs to the storage writer and is refused.
    """
    record_dir = Path(record_dir)
    parsed = names.parse_record_folder(record_dir.name)
    if parsed is None or parsed.partial:
        raise ValueError(f"not a finished record folder: {record_dir.name}")
    if not record_dir.is_dir():
        raise FileNotFoundError(f"no record folder {record_dir.name}")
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
