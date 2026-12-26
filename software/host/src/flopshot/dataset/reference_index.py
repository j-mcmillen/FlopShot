"""The reference data of a record for the data set tools (issue #144; format section 5.10).

The index, the shot browser, the export and the comparison report read ``reference.json`` of a
record with ``read_record_reference``. It uses the reader of ``flopshot.storage.reference`` and
never raises for the file of one record: ``RecordReference.error`` gives the reason (without a
path), and the record stays in the index. The object does not keep the history of the file.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from flopshot.storage import reference as ref
from flopshot.storage.reader import FormatError
from flopshot.storage.reference import Reference, State


@dataclass(frozen=True, slots=True)
class RecordReference:
    """``present``: the record has the file. ``state``: the data as the device showed it.
    ``problems``: the texts of the reader (bad fields, which it ignores). ``error``: the file
    cannot be read; ``state`` is then empty. ``transient``: the file is there, but the program
    cannot open it now (the index reads the record again)."""

    present: bool = False
    state: State = field(default=ref.NO_DATA, hash=False)  # it has mappings
    problems: tuple[str, ...] = ()
    error: str | None = None
    transient: bool = False

    @property
    def has_data(self) -> bool:
        """One value or more, or the mark "no reading" (``storage.reference.has_data``)."""
        return ref.has_data(Reference(self.state))

    @property
    def reading(self) -> str:
        """``"values"``, ``"no_reading"``, or ``"none"`` (no data, also a file that cannot be
        read and a reading "values" without a value that can be used)."""
        return self.state.reading if self.has_data else ref.NONE

    @property
    def source(self) -> str | None:
        """``"manual"``, ``"import"`` or ``"live"`` (or a text of a later version). None without
        reference data."""
        return self.state.source if self.has_data else None

    @property
    def flopshot(self) -> dict[str, float | str | None]:
        """The values in the units and with the signs of FlopShot (``FLOPSHOT_KEYS``)."""
        return ref.flopshot_values(self.state)

    @property
    def notes(self) -> tuple[str, ...]:
        """The error or the problems of the file, for a person."""
        return (self.error,) if self.error is not None else self.problems


NO_REFERENCE = RecordReference()
"""A record without ``reference.json``."""


def reference_of(record: Any) -> RecordReference:
    """The reference data of a record summary. A summary without the field (a fake of a test)
    has none."""
    found = getattr(record, "reference", None)
    return found if isinstance(found, RecordReference) else NO_REFERENCE


def read_record_reference(record_dir: Path) -> RecordReference:
    """Read ``reference.json`` of a record (see the module text)."""
    try:
        result = ref.read_reference(record_dir)
    except FileNotFoundError:  # removed after the test for the file
        return NO_REFERENCE
    except OSError as exc:  # the text of the error can have the path
        text = f"{ref.REFERENCE_FILE} cannot be read now ({type(exc).__name__})"
        return RecordReference(True, error=text, transient=True)
    except FormatError as exc:
        return RecordReference(True, error=str(exc))
    if not result.exists:
        return NO_REFERENCE
    return RecordReference(True, result.reference.state, result.problems)


def signs_confirmed() -> bool:
    """True when a person examined each sign rule on the device."""
    return all(rule.confirmed for rule in ref.SIGN_RULES.values())


# ---------------------------------------------------------------- export


def manifest_reference(reference: RecordReference) -> dict[str, Any] | None:
    """The object ``reference`` of a manifest line (data set export, section 6.8). None for a
    record without reference data, if its file (if it has one) has no problem. The object has the
    values that the reader accepts, not the bad fields of the file."""
    if not reference.has_data and not reference.notes:
        return None
    state = dataclasses.replace(reference.state, ignored={}, extra={})
    data = ref.reference_to_json(Reference(state))
    return {
        "reading": None if reference.error is not None else reference.reading,
        "error": reference.error,
        "problems": list(reference.problems),
        **{k: data[k] for k in ("source", "entry_utc", "device", "ball", "match", "values")},
        "flopshot": reference.flopshot,
        "signs_confirmed": signs_confirmed(),
    }


_FLOPSHOT_KEYS = tuple(ref.FLOPSHOT_KEYS.values())
CSV_COLUMNS = (
    "session",
    "record",
    "kind",
    "created_utc",
    "synthetic",
    "club",
    "ball",
    "false_trigger",
    "bad_capture",
    "reference_reading",
    "reference_source",
    *(f"reference_{key}{end}" for key in _FLOPSHOT_KEYS for end in ("", "_kind")),
)
"""The columns of ``reference.csv`` of an export (data set export, section 6.9)."""


def csv_values(entry: Mapping[str, Any]) -> list[Any]:
    """The cells of the CSV row of one manifest line, in the sequence of ``CSV_COLUMNS``. None:
    not known."""
    labels, session = entry["labels"], entry["session"]
    found = entry["reference"]
    out: list[Any] = [
        session["folder"],
        entry["record"],
        entry["kind"],
        entry["created_utc"],
        session["synthetic"],
        labels["club"],
        labels["ball"],
        labels["false_trigger"],
        labels["bad_capture"],
        ref.NONE if found is None else found["reading"],
        None if found is None else found["source"],
    ]
    for key, name in ref.FLOPSHOT_KEYS.items():
        number = None if found is None else found["flopshot"][name]
        kind = None if found is None else found["values"].get(key, {}).get("kind")
        out += [number, kind]
    return out
