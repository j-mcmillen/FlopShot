"""Reference data of a second launch monitor: ``reference.json`` (issue #138).

The format is in ``software/docs/shot-record-format.md``, section 5.10; the session settings
(``settings.mode`` and ``settings.reference`` of session.json) are in section 6.1. Only this
module writes the file. The other code reads it with ``read_reference`` and changes it with a
``Command`` (``set_values``, ``set_no_reading``, ``clear``, ``undo``).

The file keeps each value as the screen of the device shows it: the number, the unit, and the
sign or the side letter. ``to_flopshot`` changes a value to the units and the signs of FlopShot.
Its tables (``FLOPSHOT_KEYS``, ``SIGN_RULES``) are NOT confirmed on the device. If a check with
the device finds a wrong sign, only the table changes: no stored file changes.

The analysis does not read this file.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from flopshot.link.clock import parse_utc
from flopshot.storage import names
from flopshot.storage.fileio import FormatTexts, json_safe, read_format_json, write_json_atomic
from flopshot.storage.model import SessionInfo
from flopshot.storage.reader import FormatError

REFERENCE_FILE = "reference.json"
FORMAT = "flopshot-reference"
FORMAT_VERSION = 1

VALUES = "values"
NO_READING = "no_reading"
NONE = "none"
READINGS = (VALUES, NO_READING, NONE)
SOURCES = ("manual", "import", "live")
HISTORY_SOURCES = ("manual", "browser", "import", "live")
MEASURED = "measured"
CALCULATED = "calculated"
KINDS = (MEASURED, CALCULATED)
SIDES = ("L", "R")
#: The ball type with the marks that the device needs for a measured spin.
RPT_BALL = "rpt"
DEFAULT_MODEL = "Rapsodo MLM2PRO"

MODES = ("capture", "opengolfsim")
DEFAULT_MODE = "capture"
#: The keys in session.json ``settings``.
MODE_KEY = "mode"
REFERENCE_SETTINGS_KEY = "reference"


# ---------------------------------------------------------------- the fields


@dataclass(frozen=True, slots=True)
class FieldSpec:
    """One value of the device. ``direction``: the value can have a side letter. ``signed``: the
    number can be less than 0. ``default_kind``: the published split, for an RPT ball."""

    key: str
    title: str
    group: str
    direction: bool
    default_kind: str
    signed: bool = False


_SPECS = (
    FieldSpec("ball_speed", "Ball speed", "speed", False, MEASURED),
    FieldSpec("club_speed", "Club speed", "speed", False, MEASURED),
    FieldSpec("launch_angle", "Launch angle", "angle", False, MEASURED, signed=True),
    FieldSpec("launch_direction", "Launch direction", "angle", True, MEASURED, signed=True),
    FieldSpec("spin_rate", "Spin rate", "spin", False, MEASURED),
    FieldSpec("spin_axis", "Spin axis", "angle", True, MEASURED, signed=True),
    FieldSpec("carry", "Carry distance", "distance", False, CALCULATED),
    FieldSpec("total", "Total distance", "distance", False, CALCULATED),
    FieldSpec("side_carry", "Side carry", "distance", True, CALCULATED, signed=True),
    FieldSpec("apex", "Apex", "apex", False, CALCULATED),
    FieldSpec("descent_angle", "Descent angle", "angle", False, CALCULATED, signed=True),
    FieldSpec("smash_factor", "Smash factor", "ratio", False, CALCULATED),
    FieldSpec("club_path", "Club path", "angle", True, MEASURED, signed=True),
    FieldSpec("attack_angle", "Angle of attack", "angle", False, MEASURED, signed=True),
    FieldSpec("shot_type", "Shot type", "text", False, CALCULATED),
)
FIELDS: Mapping[str, FieldSpec] = MappingProxyType({s.key: s for s in _SPECS})
FIELD_KEYS: tuple[str, ...] = tuple(FIELDS)
#: The fields that the user types by default: the values of the shot view of the Rapsodo MLM2PRO
#: (issue #691; the owner decided the list and its sequence). Not confirmed on the device.
DEFAULT_FIELDS: tuple[str, ...] = (
    "ball_speed",
    "launch_angle",
    "launch_direction",
    "club_speed",
    "spin_rate",
    "spin_axis",
    "carry",
)
_SPIN_FIELDS = ("spin_rate", "spin_axis")

#: The units that the app offers for each group; the first is the default. A group without a
#: unit has an empty list (the unit is None).
UNITS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "speed": ("mph", "km/h", "m/s"),
        "angle": ("deg",),
        "distance": ("yd", "m"),
        "apex": ("yd", "ft", "m"),
        "spin": ("rpm",),
        "ratio": (),
        "text": (),
    }
)
#: The groups whose unit the user can select (``settings.reference.units``).
UNIT_SETTINGS = ("speed", "distance", "apex")

_LENGTH_M = {"yd": 0.9144, "ft": 0.3048, "m": 1.0}
#: The factor from each unit to the FlopShot unit. A command accepts these units.
_FACTORS: Mapping[str, Mapping[str | None, float]] = {
    "speed": {"mph": 0.44704, "km/h": 1 / 3.6, "m/s": 1.0},
    "angle": {"deg": 1.0},
    "distance": _LENGTH_M,
    "apex": _LENGTH_M,
    "spin": {"rpm": 1.0},
    "ratio": {None: 1.0},
    "text": {None: 1.0},
}


def default_kind(key: str, ball: str | None) -> str:
    """``"measured"`` or ``"calculated"``: the published split of Rapsodo. The spin fields are
    measured only with an RPT ball. ``KeyError`` for an unknown key."""
    spec = FIELDS[key]
    if key in _SPIN_FIELDS and ball != RPT_BALL:
        return CALCULATED
    return spec.default_kind


# ---------------------------------------------------------------- the model


@dataclass(frozen=True)
class ReferenceValue:
    """One value as the screen of the device shows it. ``side``: ``"L"`` or ``"R"`` if the
    screen shows a letter; the number is then 0 or more."""

    value: float | str
    unit: str | None
    kind: str
    side: str | None = None
    extra: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Device:
    model: str | None = None
    serial: str | None = None
    app_version: str | None = None
    firmware_version: str | None = None
    extra: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class State:
    """One reading. ``extra``: the unknown fields of a state in ``history``; the unknown fields
    at the top of the file are in ``Reference.extra``. ``ignored``: the known fields with a bad
    value, as they are in the file, kept to write them back. Not for use."""

    reading: str = NONE
    source: str | None = None
    entry_utc: str | None = None
    device: Device = field(default_factory=Device)
    ball: str | None = None
    match: Mapping[str, Any] | None = None
    values: Mapping[str, ReferenceValue] = field(default_factory=dict)
    extra: Mapping[str, Any] = field(default_factory=dict)
    ignored: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class HistoryEntry:
    """One change. ``old`` is None for the first entry of a record."""

    utc: str
    source: str
    old: State | None
    new: State
    extra: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Reference:
    """The content of one file. A record without the file has the content ``EMPTY``."""

    state: State = field(default_factory=State)
    history: tuple[HistoryEntry, ...] = ()
    extra: Mapping[str, Any] = field(default_factory=dict)


NO_DATA = State()
EMPTY = Reference()


@dataclass(frozen=True)
class ReadResult:
    reference: Reference
    exists: bool
    problems: tuple[str, ...]  # texts for the user


@dataclass(frozen=True)
class Command:
    """One change. Make it with the builders below. ``base`` and ``base_entries``: the state and
    the number of history entries that the caller read. ``source``: the source of the entry."""

    base: State
    base_entries: int
    new: State
    utc: str
    source: str


class ConflictError(RuntimeError):
    """The file is not in the state that the command expects. Nothing is written."""


def has_data(reference: Reference | None) -> bool:
    """True if the record has one value or more, or the mark "no reading"."""
    if reference is None:
        return False
    state = reference.state
    return state.reading == NO_READING or (state.reading == VALUES and bool(state.values))


# ---------------------------------------------------------------- reading


_TEXTS = FormatTexts(bad_version="{where}: format_version {found!r} cannot be read by this app")
_DEVICE_FIELDS = ("model", "serial", "app_version", "firmware_version")
_VALUE_KNOWN = frozenset(("value", "unit", "kind", "side"))
_STATE_KNOWN = frozenset(("reading", "source", "entry_utc", "device", "ball", "match", "values"))
_TOP_KNOWN = _STATE_KNOWN | {"format", "format_version", "history"}
_HISTORY_KNOWN = frozenset(("utc", "source", "old", "new"))


def read_reference(record_dir: Path) -> ReadResult:
    """Read the file of a record. An absent file gives ``EMPTY`` and no problem.

    A file that is not JSON, of another format or of a later format version, with an unknown
    ``reading``, with a damaged ``values`` or ``history``, or with too many levels, gives
    ``FormatError``: a write must not replace such a file. Another bad field gives a problem: it
    is ignored and kept for the next write. An unknown ``source`` (of the data or of a history
    entry) and a bad time of a history entry give a problem and stay as they are.
    """
    path = Path(record_dir) / REFERENCE_FILE
    if not path.exists():
        return ReadResult(EMPTY, False, ())
    try:
        return _read_file(path)
    except RecursionError as exc:
        raise FormatError(f"{path.name}: the file has too many levels") from exc


def _read_file(path: Path) -> ReadResult:
    data = read_format_json(
        path, FORMAT, FORMAT_VERSION, error=FormatError, texts=_TEXTS, where=path.name
    )
    data = json_safe(data)  # a NaN of a different program: it is not equal to itself
    problems: list[str] = []
    state = _parse_state(data, path.name, problems)
    raw_history = data.get("history", [])
    if not isinstance(raw_history, list):
        raise FormatError(f"{path.name}: 'history' is not a list")
    history = tuple(
        _parse_entry(raw, n, path.name, problems) for n, raw in enumerate(raw_history, 1)
    )
    if history and not _same_data(history[-1].new, state):
        problems.append("the last history entry does not agree with the data; the data is used")
    elif not history and state != NO_DATA:
        problems.append("the data has no history entry")
    extra = {k: v for k, v in data.items() if k not in _TOP_KNOWN}
    return ReadResult(Reference(state, history, extra), True, tuple(problems))


def _parse_entry(raw: Any, number: int, where: str, problems: list[str]) -> HistoryEntry:
    name = f"history entry {number}"
    where = f"{where}: {name}"
    if not isinstance(raw, Mapping):
        raise FormatError(f"{where} is damaged")
    utc, source, old, new = (raw.get(k) for k in ("utc", "source", "old", "new"))
    if (
        not isinstance(utc, str)
        or not isinstance(source, str)
        or not isinstance(new, Mapping)
        or not (old is None or isinstance(old, Mapping))
    ):
        raise FormatError(f"{where} is damaged")
    if not _is_time(utc):
        problems.append(f"{name}: utc {utc!r} is not a time")
    if source not in HISTORY_SOURCES:
        problems.append(f"{name}: source {source!r} is not known")

    def state(data: Mapping[str, Any]) -> State:
        # The problems of an old state are not for the user.
        extra = {k: _json_copy(v) for k, v in data.items() if k not in _STATE_KNOWN}
        return dataclasses.replace(_parse_state(data, where, []), extra=extra)

    extra = {k: v for k, v in raw.items() if k not in _HISTORY_KNOWN}
    return HistoryEntry(utc, source, None if old is None else state(old), state(new), extra)


def _parse_state(data: Mapping[str, Any], where: str, problems: list[str]) -> State:
    reading = data.get("reading")
    if reading not in READINGS:
        raise FormatError(f"{where}: reading {reading!r} is not known")
    raw_values = data.get("values", {})
    if not isinstance(raw_values, Mapping):
        raise FormatError(f"{where}: 'values' is not an object")
    ignored: dict[str, Any] = {}

    def bad(name: str, text: str) -> None:
        problems.append(f"{name}: {text}; ignored")
        ignored[name] = data[name]

    texts: dict[str, str | None] = {}
    for name in ("source", "entry_utc", "ball"):
        value = data.get(name)
        if value is not None and not isinstance(value, str):
            bad(name, "not a text")
            value = None
        texts[name] = value
    source, entry_utc = texts["source"], texts["entry_utc"]
    if source is not None and source not in SOURCES:
        # Not ignored: a later version can add a source (format section 10).
        problems.append(f"source {source!r} is not known")
    if entry_utc is not None and not _is_time(entry_utc):
        bad("entry_utc", "not a time")
        entry_utc = None
    match = data.get("match")
    if match is not None:
        text = _match_problem(match)
        if text is None and source != "import":
            text = "only for the source 'import'"
        if text:
            bad("match", text)
            match = None
    raw_device = data.get("device")
    device = Device()
    if isinstance(raw_device, Mapping):
        device, bad_device = _parse_device(raw_device)
        if bad_device:
            problems.extend(f"device.{name}: not a text; ignored" for name in bad_device)
            ignored["device"] = bad_device
    elif raw_device is not None:
        bad("device", "not an object")
    values: dict[str, ReferenceValue] = {}
    bad_values: dict[str, Any] = {}
    for key, raw in raw_values.items():
        value = _parse_value(key, raw) if reading == VALUES else "the reading has no values"
        if isinstance(value, str):
            problems.append(f"value {key}: {value}; ignored")
            bad_values[key] = raw
        else:
            values[key] = value
    if bad_values:
        ignored["values"] = bad_values
    if reading == VALUES and not values:
        problems.append("the reading is 'values', but there is no value")
    return State(
        reading,
        source,
        entry_utc,
        device,
        texts["ball"],
        match,
        values,
        ignored=ignored,
    )


def _parse_device(raw: Mapping[str, Any]) -> tuple[Device, dict[str, Any]]:
    """The device and its fields with a bad value."""
    bad = {
        name: raw[name]
        for name in _DEVICE_FIELDS
        if raw.get(name) is not None and not isinstance(raw[name], str)
    }
    good = {name: raw.get(name) for name in _DEVICE_FIELDS if name not in bad}
    extra = {k: v for k, v in raw.items() if k not in _DEVICE_FIELDS}
    return Device(**good, extra=extra), bad


def _parse_value(key: str, raw: Any) -> ReferenceValue | str:
    """The value object, or the problem in words. An unknown unit is not a problem."""
    if not isinstance(raw, Mapping):
        return "not an object"
    extra = {k: v for k, v in raw.items() if k not in _VALUE_KNOWN}
    value = ReferenceValue(
        raw.get("value"),  # type: ignore[arg-type]  # _value_problem examines the type
        raw.get("unit"),
        raw.get("kind"),  # type: ignore[arg-type]
        raw.get("side"),
        extra,
    )
    return _value_problem(key, value) or value


def _value_problem(key: str, value: ReferenceValue) -> str | None:
    """The rules for a value object that apply to a reader and to a command."""
    spec = FIELDS.get(key)
    number = value.value
    if isinstance(number, str):
        if spec is not None and spec.group != "text":
            return "the value is not a number"
    elif not _is_number(number):
        return "the value is not a finite number"
    elif spec is not None and spec.group == "text":
        return "the value is not a text"
    if value.unit is not None and not isinstance(value.unit, str):
        return "the unit is not a text"
    if value.kind not in KINDS:
        return f"the kind {value.kind!r} is not 'measured' or 'calculated'"
    if value.side is not None:
        if value.side not in SIDES:
            return f"the side {value.side!r} is not 'L' or 'R'"
        if spec is not None and not spec.direction:
            return "this field has no side"
        if isinstance(number, str) or number < 0:
            return "a value with a side must be 0 or more"
    if spec is not None and not spec.signed and not isinstance(number, str) and number < 0:
        return "the value is less than 0"
    return None


def _match_problem(match: Any) -> str | None:
    if not isinstance(match, Mapping):
        return "not an object"
    confidence = match.get("confidence")
    if confidence is not None and not (_is_number(confidence) and 0 <= confidence <= 1):
        return "the confidence is not a number from 0 to 1"
    return None


# ---------------------------------------------------------------- command builders (pure)
# Each builder reads ``reference`` (a recent read) and gives a Command. Nothing is written.


def set_values(
    reference: Reference,
    values: Mapping[str, ReferenceValue],
    *,
    utc: str,
    source: str,
    device: Device,
    ball: str | None,
    history_source: str | None = None,
    match: Mapping[str, Any] | None = None,
) -> Command:
    """Set all the values of the record. A field that is not in ``values`` becomes empty.

    ``values`` must have one or more fields (else use ``set_no_reading`` or ``clear``).
    ``history_source``: the source of the history entry (default: ``source``). ``match``: only
    for the source ``"import"``. ``ValueError`` for a bad value, also in the free fields of
    ``match``, of a value and of the device (the file must give back the same content). A value
    that is equal to the value in ``reference`` is always accepted, thus a value with a unit that
    this app does not know can stay. The unknown fields of the file are kept: a field key that
    this app does not know, and the unknown JSON fields of a value that did not change.
    """
    if not values:
        raise ValueError("no value: use set_no_reading or clear")
    if match is not None:
        if source != "import":
            raise ValueError("match is only for the source 'import'")
        text = _match_problem(match)
        if text:
            raise ValueError(f"match: {text}")
    old = reference.state.values
    new: dict[str, ReferenceValue] = {}
    for key, value in values.items():
        if not isinstance(key, str):
            raise ValueError(f"the field key {key!r} is not a text")
        before = old.get(key)
        extra = _checked_extra(value.extra, _VALUE_KNOWN, key)
        if before is not None and dataclasses.replace(before, extra=value.extra) == value:
            new[key] = dataclasses.replace(before, extra=extra) if extra else before
            continue
        _check_value(key, value)
        new[key] = dataclasses.replace(value, extra=extra)
    for key, value in old.items():
        if key not in FIELDS:
            new.setdefault(key, value)
    state = State(VALUES, source, utc, device, ball, _checked_json(match, "match"), new)
    return _entry_command(reference, state, utc, history_source or source)


def set_no_reading(
    reference: Reference,
    *,
    utc: str,
    source: str,
    device: Device,
    ball: str | None,
    history_source: str | None = None,
) -> Command:
    """The device did not read the shot."""
    state = State(NO_READING, source, utc, device, ball)
    return _entry_command(reference, state, utc, history_source or source)


def clear(reference: Reference, *, utc: str, history_source: str) -> Command:
    """Remove the reference data of the record. The file and its history stay."""
    return _command(reference, NO_DATA, utc, history_source)


def undo(reference: Reference, *, utc: str, history_source: str) -> Command:
    """Undo the last change: set the state ``old`` of the last history entry again. The second
    undo is the redo. ``LookupError`` if there is no change; ``ConflictError`` if the last entry
    does not agree with the data (a different program changed the file without an entry)."""
    if not reference.history:
        raise LookupError("there is no change of the reference data to undo")
    last = reference.history[-1]
    if not _same_data(last.new, reference.state):
        raise ConflictError("undo: the last history entry does not agree with the data")
    return _command(reference, _plain(last.old or NO_DATA), utc, history_source)


def can_undo(reference: Reference) -> bool:
    """True if ``undo`` gives a command."""
    return bool(reference.history) and _same_data(reference.history[-1].new, reference.state)


def _entry_command(reference: Reference, state: State, utc: str, history_source: str) -> Command:
    """An entry of a reading. The same reading again is no change."""
    if state.source not in SOURCES:
        raise ValueError(f"bad source {state.source!r}: use one of {SOURCES}")
    if state.ball is not None and not isinstance(state.ball, str):
        raise ValueError("ball must be text or None")
    _check_device(state.device)
    extra = _checked_extra(state.device.extra, _DEVICE_FIELDS, "device")
    state = dataclasses.replace(state, device=dataclasses.replace(state.device, extra=extra))
    if dataclasses.replace(state, entry_utc=reference.state.entry_utc) == reference.state:
        state = reference.state
    return _command(reference, state, utc, history_source)


def _command(reference: Reference, new: State, utc: str, history_source: str) -> Command:
    if history_source not in HISTORY_SOURCES:
        raise ValueError(f"bad history source {history_source!r}: use one of {HISTORY_SOURCES}")
    if not isinstance(utc, str):
        raise ValueError("utc must be a text")
    parse_utc(utc)
    return Command(reference.state, len(reference.history), new, utc, history_source)


def _check_device(device: Device) -> None:
    for name in _DEVICE_FIELDS:
        value = getattr(device, name)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"device.{name} must be text or None")


def _check_value(key: str, value: ReferenceValue) -> None:
    text = _value_problem(key, value)
    if text:
        raise ValueError(f"{key}: {text}")
    spec = FIELDS.get(key)
    if spec is not None and value.unit not in _FACTORS[spec.group]:
        raise ValueError(f"{key}: the unit {value.unit!r} is not known")
    if spec is not None and spec.group == "text" and not str(value.value).strip():
        raise ValueError(f"{key}: the text is empty")


def _checked_extra(extra: Mapping[str, Any], known: Collection[str], where: str) -> dict[str, Any]:
    """A copy of the free fields of an object, for the file."""
    for name in extra:
        if name in known:
            raise ValueError(f"{where}: {name!r} is not a free field")
    return _checked_json(extra, where)


def _checked_json(value: Any, where: str) -> Any:
    """A copy with only the types of JSON. ``ValueError`` for a value that the file cannot give
    back without a change: a number that is not finite, a key that is not text, another type."""
    if isinstance(value, Mapping):
        for key in value:
            if not isinstance(key, str):
                raise ValueError(f"{where}: the key {key!r} is not a text")
        return {k: _checked_json(v, f"{where}.{k}") for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_checked_json(v, where) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{where}: {value} is not a finite number")
    if value is not None and not isinstance(value, str | int | float):
        raise ValueError(f"{where}: a {type(value).__name__} is not a JSON value")
    return value


# ---------------------------------------------------------------- applying and writing


def apply_command(reference: Reference, command: Command) -> Reference:
    """Apply a command in memory. ``ConflictError`` if the content is not the content that the
    caller of the builder had. A command without a change gives ``reference`` back."""
    if reference.state != command.base or len(reference.history) != command.base_entries:
        raise ConflictError(
            "the reference data of the record is not the data that the command expects: a "
            "different program changed it. Nothing was written. Read the file again."
        )
    if command.new == reference.state:
        return reference
    first = not reference.history and reference.state == NO_DATA
    entry = HistoryEntry(
        command.utc, command.source, None if first else reference.state, command.new
    )
    return Reference(command.new, (*reference.history, entry), reference.extra)


def write_command(record_dir: Path, command: Command) -> Reference:
    """Read the file from the disk, apply the command, write it safely (temporary file
    ``reference.json.<id>.tmp``, then replace). Refuses a ``.partial`` folder (ValueError).
    The caller holds the session lock or is the storage writer thread. Gives the new content.
    A command without a change writes nothing."""
    record_dir = Path(record_dir)
    parsed = names.parse_record_folder(record_dir.name)
    if parsed is None or parsed.partial:
        raise ValueError(f"not a finished record folder: {record_dir.name}")
    if not record_dir.is_dir():
        raise FileNotFoundError(f"the record {record_dir.name} is not there")
    current = read_reference(record_dir).reference
    new = apply_command(current, command)
    if new is not current:
        write_json_atomic(record_dir / REFERENCE_FILE, reference_to_json(new))
    return new


def reference_to_json(reference: Reference) -> dict[str, Any]:
    """The JSON object of the file. Unknown and ignored fields are kept."""
    out: dict[str, Any] = {"format": FORMAT, "format_version": FORMAT_VERSION}
    out.update(_state_to_json(reference.state))
    out["history"] = [
        _with_extra(
            {
                "utc": h.utc,
                "source": h.source,
                "old": None if h.old is None else _state_to_json(h.old),
                "new": _state_to_json(h.new),
            },
            h.extra,
        )
        for h in reference.history
    ]
    return _with_extra(out, reference.extra)


def _state_to_json(state: State) -> dict[str, Any]:
    out: dict[str, Any] = {
        "reading": state.reading,
        "source": state.source,
        "entry_utc": state.entry_utc,
        "device": _device_to_json(state.device),
        "ball": state.ball,
        "match": _json_copy(state.match),
        "values": {key: _value_to_json(value) for key, value in state.values.items()},
    }
    for name, raw in state.ignored.items():
        raw = _json_copy(raw)
        if name in ("device", "values") and isinstance(raw, dict):
            out[name].update(raw)
        else:
            out[name] = raw
    return _with_extra(out, state.extra)


def _device_to_json(device: Device) -> dict[str, Any]:
    return _with_extra({name: getattr(device, name) for name in _DEVICE_FIELDS}, device.extra)


def _value_to_json(value: ReferenceValue) -> dict[str, Any]:
    out: dict[str, Any] = {"value": value.value, "unit": value.unit}
    if value.side is not None:
        out["side"] = value.side
    out["kind"] = value.kind
    return _with_extra(out, value.extra)


# ---------------------------------------------------------------- conversion to FlopShot


FLOPSHOT_KEYS: Mapping[str, str] = MappingProxyType(
    {
        "ball_speed": "ball_speed_mps",
        "club_speed": "club_speed_mps",
        "launch_angle": "vla_deg",
        "launch_direction": "hla_deg",
        "spin_rate": "spin_rate_rpm",
        "spin_axis": "spin_axis_deg",
        "carry": "carry_m",
        "total": "total_m",
        "side_carry": "side_carry_m",
        "apex": "apex_m",
        "descent_angle": "descent_angle_deg",
        "smash_factor": "smash_factor",
        "club_path": "club_path_deg",
        "attack_angle": "attack_angle_deg",
        "shot_type": "shot_type",
    }
)


@dataclass(frozen=True, slots=True)
class SignRule:
    """How the sign of a device value becomes the sign of FlopShot.

    ``factor``: 1 (the same sign) or -1 (the opposite sign) for a signed number. ``right``: the
    sign of the FlopShot value for the side ``"R"``; None for a field without a side.
    ``absolute``: use the number without its sign. ``confirmed``: a person examined the rule on
    the device. ``source``: where the rule comes from.
    """

    factor: int
    right: int | None
    source: str
    absolute: bool = False
    confirmed: bool = False


#: The rules of the signs. NOT confirmed on the device (shot record format, section 5.10.6).
SIGN_RULES: Mapping[str, SignRule] = MappingProxyType(
    {
        "launch_angle": SignRule(1, None, "Assumption: positive is up"),
        "launch_direction": SignRule(1, 1, "Assumption: positive is right of the aim line"),
        "spin_axis": SignRule(
            -1, -1, "A page of another person: positive is a fade (right-handed player)"
        ),
        "side_carry": SignRule(1, 1, "The CSV converter of another person: positive is right"),
        "descent_angle": SignRule(
            1, None, "Assumption: the size of the angle below the horizontal", absolute=True
        ),
        "club_path": SignRule(
            1,
            1,
            "Rapsodo article: positive is in-to-out (right-handed player). Assumption: R is "
            "in-to-out",
        ),
        "attack_angle": SignRule(1, None, "Rapsodo articles: a downward strike is negative"),
    }
)


def to_flopshot(key: str, value: ReferenceValue) -> float | str | None:
    """The value in the unit and with the sign of ``FLOPSHOT_KEYS[key]``. None: no conversion
    (an unknown key or unit, or a bad value)."""
    spec = FIELDS.get(key)
    if spec is None or _value_problem(key, value):
        return None
    factor = _FACTORS[spec.group].get(value.unit)
    if factor is None:
        return None
    if isinstance(value.value, str):
        return value.value
    number = value.value * factor
    rule = SIGN_RULES.get(key)
    if rule is not None:
        if value.side is not None and rule.right is not None:
            number *= rule.right if value.side == "R" else -rule.right
        else:
            number = abs(number) if rule.absolute else number * rule.factor
    if not math.isfinite(number):
        return None
    return float(number) + 0.0  # no negative zero


def flopshot_values(state: State) -> dict[str, float | str | None]:
    """The value of each FlopShot key; None for an empty field."""
    return {
        name: to_flopshot(key, state.values[key]) if key in state.values else None
        for key, name in FLOPSHOT_KEYS.items()
    }


# ---------------------------------------------------------------- session.json


@dataclass(frozen=True)
class ReferenceSettings:
    """``settings.reference`` of session.json (format section 6.1).

    ``behind_ball_m``: the distance of the device behind the ball. ``offset_right_m``: the
    offset of the device from the target line, positive right, seen from behind the ball.
    None: not known. ``extra`` keeps the unknown fields, also those of ``position`` and
    ``units`` (as objects with these names).

    ``ignored``: the values of ``units`` and the list ``fields`` of the file that have a unit or
    a field key that this version does not know. ``reference_settings_to_json`` writes them
    again. A change of that unit or of ``fields`` removes them. Not for use. Make a changed copy
    with ``dataclasses.replace``, which keeps ``extra`` and ``ignored``.
    """

    device: Device = field(default_factory=lambda: Device(model=DEFAULT_MODEL))
    ball: str | None = None
    behind_ball_m: float | None = None
    offset_right_m: float | None = None
    units: Mapping[str, str] = field(
        default_factory=lambda: {group: UNITS[group][0] for group in UNIT_SETTINGS}
    )
    fields: tuple[str, ...] = DEFAULT_FIELDS
    auto_open: bool = False
    extra: Mapping[str, Any] = field(default_factory=dict)
    ignored: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # ``dataclasses.replace`` also comes here: a stored value stays only while the setting
        # has the value that the reader gave for it.
        kept: dict[str, Any] = {}
        units = {
            group: unit
            for group, unit in self.ignored.get("units", {}).items()
            if self.units.get(group) == UNITS[group][0]
        }
        if units:
            kept["units"] = units
        keys = self.ignored.get("fields", ())
        if keys and tuple(self.fields) == (_known_keys(keys) or DEFAULT_FIELDS):
            kept["fields"] = tuple(keys)
        object.__setattr__(self, "ignored", kept)


_SETTINGS_KNOWN = frozenset(("device", "ball", "position", "units", "fields", "auto_open"))
_POSITION_FIELDS = ("behind_ball_m", "offset_right_m")


def reference_settings_from_json(obj: Any) -> tuple[ReferenceSettings, list[str]]:
    """The settings and the problems in words. A field that is not there or not correct gets its
    default value. A unit and a field key that this version does not know stay in the file until
    the user changes that setting (``ReferenceSettings.ignored``)."""
    default = ReferenceSettings()
    if obj is None:
        return default, []
    if not isinstance(obj, Mapping):
        return default, [f"{REFERENCE_SETTINGS_KEY} is not an object: the default is used"]
    problems: list[str] = []
    extra = {k: v for k, v in obj.items() if k not in _SETTINGS_KNOWN}

    def problem(name: str, text: str) -> None:
        problems.append(f"{REFERENCE_SETTINGS_KEY}.{name} {text}: the default is used")

    def part(name: str, known: tuple[str, ...]) -> Mapping[str, Any]:
        raw = obj.get(name)
        if raw is None:
            return {}
        if not isinstance(raw, Mapping):
            problem(name, "is not an object")
            return {}
        rest = {k: v for k, v in raw.items() if k not in known}
        if rest and name != "device":
            extra[name] = rest
        return raw

    raw_device, bad = _parse_device({"model": DEFAULT_MODEL, **part("device", _DEVICE_FIELDS)})
    for name in bad:
        problem(f"device.{name}", "is not a text")
    texts = {name: (getattr(raw_device, name) or "").strip() or None for name in _DEVICE_FIELDS}
    if "model" in bad:
        texts["model"] = DEFAULT_MODEL
    device = Device(**texts, extra=raw_device.extra)

    ball = obj.get("ball")
    if ball is not None and not isinstance(ball, str):
        problem("ball", "is not a text")
        ball = None
    position = part("position", _POSITION_FIELDS)
    numbers: dict[str, float | None] = {}
    for name in _POSITION_FIELDS:
        value = position.get(name)
        if value is not None and not _is_number(value):
            problem(f"position.{name}", "is not a number")
            value = None
        elif value is not None and name == "behind_ball_m" and value < 0:
            problem(f"position.{name}", "is less than 0")
            value = None
        numbers[name] = value
    raw_units = part("units", UNIT_SETTINGS)
    units = dict(default.units)
    unknown_units: dict[str, str] = {}
    for group in UNIT_SETTINGS:
        value = raw_units.get(group)
        if value is None:
            continue
        if not isinstance(value, str) or value not in UNITS[group]:
            problem(f"units.{group}", f"is not one of {', '.join(UNITS[group])}")
            if isinstance(value, str):
                unknown_units[group] = value
            continue
        units[group] = value
    stored_fields: tuple[str, ...] = ()
    raw_fields = obj.get("fields")
    if raw_fields is not None:
        stored_fields = _field_list(raw_fields, problems)
    fields = _known_keys(stored_fields) or default.fields
    ignored: dict[str, Any] = {"units": unknown_units}
    if any(key not in FIELDS for key in stored_fields):
        ignored["fields"] = stored_fields
    auto_open = obj.get("auto_open", default.auto_open)
    if not isinstance(auto_open, bool):
        problem("auto_open", "is not true or false")
        auto_open = default.auto_open
    settings = ReferenceSettings(
        device,
        ball,
        numbers["behind_ball_m"],
        numbers["offset_right_m"],
        units,
        fields,
        auto_open,
        extra,
        ignored,
    )
    return settings, problems


def _field_list(raw: Any, problems: list[str]) -> tuple[str, ...]:
    """The field keys, each one time, also the keys that this version does not know. No known
    key: use the default."""
    where = f"{REFERENCE_SETTINGS_KEY}.fields"
    if not isinstance(raw, list | tuple):
        problems.append(f"{where} is not a list: the default is used")
        return ()
    out: list[str] = []
    for key in raw:
        if not isinstance(key, str) or key not in FIELDS or key in out:
            problems.append(f"{where}: {key!r} is not a field, or it is there two times; ignored")
        if isinstance(key, str) and key not in out:
            out.append(key)
    if not _known_keys(out):
        problems.append(f"{where} has no field: the default is used")
    return tuple(out)


def _known_keys(keys: Iterable[str]) -> tuple[str, ...]:
    return tuple(key for key in keys if key in FIELDS)


def reference_settings_to_json(settings: ReferenceSettings) -> dict[str, Any]:
    out: dict[str, Any] = {
        "device": _device_to_json(settings.device),
        "ball": settings.ball,
        "position": {name: getattr(settings, name) for name in _POSITION_FIELDS},
        "units": {**settings.units, **settings.ignored.get("units", {})},
        "fields": list(settings.ignored.get("fields", settings.fields)),
        "auto_open": settings.auto_open,
    }
    for name in ("position", "units"):
        rest = settings.extra.get(name)
        if isinstance(rest, Mapping):
            out[name] = _with_extra(out[name], rest)
    return _with_extra(out, settings.extra)


def session_mode(settings_json: Mapping[str, Any] | None) -> tuple[str, str | None]:
    """The mode of a session from ``settings`` of session.json, and a problem in words. A mode
    that is not there or not correct is ``"capture"``."""
    if settings_json is None:
        return DEFAULT_MODE, None
    if not isinstance(settings_json, Mapping):
        return DEFAULT_MODE, f"settings is not an object: the mode is {DEFAULT_MODE}"
    mode = settings_json.get(MODE_KEY)
    if mode is None:
        return DEFAULT_MODE, None
    if mode not in MODES:
        return DEFAULT_MODE, f"{MODE_KEY} {mode!r} is not known: the mode is {DEFAULT_MODE}"
    return mode, None


def read_reference_settings(info: SessionInfo) -> tuple[ReferenceSettings, list[str]]:
    """The settings of a session (``SessionInfo.extra``); the defaults if it has none."""
    settings = info.extra.get("settings")
    if settings is None:
        return ReferenceSettings(), []
    if not isinstance(settings, Mapping):
        return ReferenceSettings(), ["settings is not an object: the default is used"]
    return reference_settings_from_json(settings.get(REFERENCE_SETTINGS_KEY))


def with_reference_settings(
    extra: Mapping[str, Any], settings: ReferenceSettings
) -> dict[str, Any]:
    """A copy of ``SessionInfo.extra`` with ``settings.reference``; the other settings stay. If
    ``settings`` is not an object, the new object replaces it (also in ``with_session_mode``).
    Use: ``session.update(extra=with_reference_settings(session.info.extra, settings))``."""
    return _with_setting(extra, REFERENCE_SETTINGS_KEY, reference_settings_to_json(settings))


def with_session_mode(extra: Mapping[str, Any], mode: str) -> dict[str, Any]:
    """A copy of ``SessionInfo.extra`` with ``settings.mode``; the other settings stay."""
    if mode not in MODES:
        raise ValueError(f"bad mode {mode!r}: use one of {MODES}")
    return _with_setting(extra, MODE_KEY, mode)


def _with_setting(extra: Mapping[str, Any], key: str, value: Any) -> dict[str, Any]:
    settings = extra.get("settings")
    return {
        **extra,
        "settings": {**(settings if isinstance(settings, Mapping) else {}), key: value},
    }


# ---------------------------------------------------------------- private: small helpers


def _plain(state: State) -> State:
    """A state of ``history`` without its unknown fields, to use it as the data of the file (the
    unknown fields at the top of the file are in ``Reference.extra``)."""
    return dataclasses.replace(state, extra={}) if state.extra else state


def _same_data(a: State, b: State) -> bool:
    """Compare two states without the unknown fields of the states and of their objects (the
    device and each value). A field key that this app does not know is data."""

    def bare(state: State) -> State:
        return dataclasses.replace(
            state,
            device=dataclasses.replace(state.device, extra={}),
            values={k: dataclasses.replace(v, extra={}) for k, v in state.values.items()},
            extra={},
        )

    return bare(a) == bare(b)


def _is_time(text: str) -> bool:
    """The form of the times of the format (section 4.2)."""
    try:
        parse_utc(text)
    except ValueError:
        return False
    return True


def _with_extra(out: dict[str, Any], extra: Mapping[str, Any]) -> dict[str, Any]:
    for key, value in extra.items():
        if key not in out:
            out[key] = _json_copy(value)
    return out


def _json_copy(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {k: _json_copy(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_json_copy(v) for v in value]
    return value


def _is_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # a whole number that is too large for a float
        return False
