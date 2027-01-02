"""The typed text of the reference data: parse, range warnings and texts (issue #140, no Qt).

The reference panel of the main window and the editor of the shot browser use this module. The
user types a value as the screen of the reference device shows it: a number, for some fields
with a sign or with the side letter L or R (shot record format, section 5.10). ``parse_field``
makes the ``ReferenceValue``; the unit is the unit of the session setting.

``RANGES`` are limits of a golf shot, to find typing errors. They are not data of the device. A
value outside gives a warning, not a refusal.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType

from flopshot.storage import reference as ref
from flopshot.storage.reference import FIELDS, ReferenceSettings, ReferenceValue, State

#: Short titles for the narrow fields of the panel. ``FIELDS`` has the full titles.
SHORT_TITLES: Mapping[str, str] = MappingProxyType(
    {
        "ball_speed": "Ball",
        "club_speed": "Club",
        "launch_angle": "Launch",
        "launch_direction": "Dir",
        "spin_rate": "Spin",
        "spin_axis": "Axis",
        "carry": "Carry",
        "total": "Total",
        "side_carry": "Side",
        "apex": "Apex",
        "descent_angle": "Desc",
        "smash_factor": "Smash",
        "club_path": "Path",
        "attack_angle": "Attack",
        "shot_type": "Type",
    }
)
_UNIT_TEXTS = {"deg": "°"}

#: The sensible range of each value, in the FlopShot unit (``reference.to_flopshot``).
RANGES: Mapping[str, tuple[float, float]] = MappingProxyType(
    {
        "ball_speed": (5.0, 100.0),
        "club_speed": (5.0, 70.0),
        "launch_angle": (-5.0, 60.0),
        "launch_direction": (-30.0, 30.0),
        "spin_rate": (100.0, 15000.0),
        "spin_axis": (-60.0, 60.0),
        "carry": (0.0, 350.0),
        "total": (0.0, 400.0),
        "side_carry": (-100.0, 100.0),
        "apex": (0.0, 80.0),
        "descent_angle": (0.0, 80.0),
        "smash_factor": (0.5, 1.6),
        "club_path": (-20.0, 20.0),
        "attack_angle": (-20.0, 20.0),
    }
)

#: The largest number of characters of ``shot_type``.
TEXT_MAX = 40
_NUMBER = re.compile(
    r"(?P<left>[LR])? ?(?P<sign>[+-])? ?(?P<number>[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)"
    r" ?(?P<right>[LR])?",
    re.IGNORECASE,
)
#: "7,100": a decimal comma or a mark between the thousands.
_THOUSANDS = re.compile(r"[0-9]{1,3}(,[0-9]{3})+")


@dataclass(frozen=True, slots=True)
class ParseResult:
    """``value``: the value, or None for an empty field. ``error``: why the text is not a value
    (then ``value`` is None)."""

    value: ReferenceValue | None = None
    error: str | None = None


def unit_of(key: str, units: Mapping[str, str]) -> str | None:
    """The unit that the user types for a field. ``units``: ``ReferenceSettings.units``."""
    group = FIELDS[key].group
    offered = ref.UNITS[group]
    return units.get(group, offered[0]) if offered else None


def unit_text(unit: str | None) -> str:
    return "" if unit is None else _UNIT_TEXTS.get(unit, unit)


def field_title(key: str, unit: str | None) -> str:
    """The title above a field, for example ``Ball mph``."""
    return f"{SHORT_TITLES[key]} {unit_text(unit)}".rstrip()


def parse_field(
    key: str, text: str, units: Mapping[str, str], ball: str | None = None
) -> ParseResult:
    """The value of a typed text. ``ball``: the ball type of the device (for the kind)."""
    spec = FIELDS[key]
    text = " ".join(text.replace("\u2212", "-").split())
    if not text:
        return ParseResult()
    kind = ref.default_kind(key, ball)
    if spec.group == "text":
        if len(text) > TEXT_MAX:
            return _error(key, f"the text has more than {TEXT_MAX} characters")
        return ParseResult(ReferenceValue(text, None, kind))
    if _THOUSANDS.fullmatch(text.strip("LRlr+- ")):
        return _error(key, f"{text!r} is not clear. Type the number without the comma.")
    match = _NUMBER.fullmatch(text)
    if match is None:
        example = "125.3, -3.2 or 3.2 L" if spec.direction else "125.3"
        return _error(key, f"{text!r} is not a number. Type for example {example}.")
    number = float(match["number"].replace(",", "."))
    side = match["left"] or match["right"]
    if match["left"] and match["right"]:
        return _error(key, "type one side letter only")
    if side and not spec.direction:
        return _error(key, "this value has no side letter")
    if side and match["sign"]:
        return _error(key, "type a sign or a side letter, not the two")
    if not math.isfinite(number):
        return _error(key, "the number is too large")
    if match["sign"] == "-" and number:
        number = -number
    if number < 0 and not spec.signed:
        return _error(key, "the number cannot be less than 0")
    unit = unit_of(key, units)
    return ParseResult(ReferenceValue(number, unit, kind, side.upper() if side else None))


def _error(key: str, text: str) -> ParseResult:
    return ParseResult(error=f"{FIELDS[key].title}: {text}")


def range_warning(key: str, value: ReferenceValue) -> str | None:
    """The warning for a value outside ``RANGES``, in the unit of the value, or None."""
    limits = RANGES.get(key)
    number = ref.to_flopshot(key, value)
    if limits is None or not isinstance(number, float) or limits[0] <= number <= limits[1]:
        return None
    one = ref.to_flopshot(key, ReferenceValue(1.0, value.unit, value.kind))
    factor = abs(one) if isinstance(one, float) and one else 1.0
    low, high = (_short_number(limit / factor) for limit in limits)
    unit = unit_text(value.unit)
    return (
        f"{FIELDS[key].title}: {value_text(value, with_unit=True)} is not usual for a golf shot "
        f"({low} to {high}{' ' if unit else ''}{unit}). Check the number."
    )


def _short_number(value: float) -> str:
    return f"{value:.1f}" if abs(value) < 10 and not value.is_integer() else f"{value:.0f}"


def number_text(number: float) -> str:
    """The shortest decimal text of a number, without an exponent (``parse_field`` accepts it
    and gives the same number)."""
    text = format(Decimal(repr(number)), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def value_text(value: ReferenceValue, *, with_unit: bool = False) -> str:
    """The value as the user types it (``parse_field`` gives the same number and side), or with
    its unit for a text of a window."""
    number = value.value
    text = number if isinstance(number, str) else number_text(number)
    unit = unit_text(value.unit) if with_unit else ""
    text += unit if unit in ("", "°") else f" {unit}"
    return text if value.side is None else f"{text} {value.side}"


def reading_text(state: State | None, *, limit: int = 4) -> str:
    """A short text of the reference data of a record."""
    if state is None or state.reading == ref.NONE:
        return "no reference data"
    if state.reading == ref.NO_READING:
        return "no reading"
    parts = [
        f"{FIELDS[key].title.lower()} {value_text(state.values[key], with_unit=True)}"
        for key in FIELDS
        if key in state.values
    ]
    more = f" and {len(parts) - limit} more" if len(parts) > limit else ""
    return ", ".join(parts[:limit]) + more if parts else "values of unknown fields"


# ---------------------------------------------------------------- one entry


@dataclass(frozen=True, slots=True)
class EntryField:
    """The start of one field of the panel: the stored value (None: empty) and its text."""

    key: str
    stored: ReferenceValue | None
    text: str
    unit: str | None


@dataclass(frozen=True, slots=True)
class EntryResult:
    """The typed fields together. ``values``: all the values of the record for ``set_values``,
    also the stored values of the fields that the panel does not show. ``errors`` and
    ``warnings``: a text for a field key. ``typed``: a shown field has a value."""

    values: Mapping[str, ReferenceValue]
    errors: Mapping[str, str]
    warnings: Mapping[str, str]
    typed: bool


def entry_field(key: str, state: State | None, units: Mapping[str, str]) -> EntryField:
    stored = None if state is None else state.values.get(key)
    if stored is None:
        return EntryField(key, None, "", unit_of(key, units))
    return EntryField(key, stored, value_text(stored), stored.unit)


def parse_entry_field(
    start: EntryField, text: str, units: Mapping[str, str], ball: str | None
) -> ParseResult:
    """A text that did not change gives the stored value back, with its unit and its kind. A
    changed text has the unit that the field shows."""
    if start.stored is not None:
        if text.strip() == start.text:
            return ParseResult(start.stored)
        group = FIELDS[start.key].group
        known = ref.to_flopshot(start.key, start.stored) is not None
        if start.unit is not None and known:
            units = {**units, group: start.unit}
    return parse_field(start.key, text, units, ball)


def collect(
    starts: Mapping[str, EntryField],
    texts: Mapping[str, str],
    state: State | None,
    settings: ReferenceSettings,
    ball: str | None = None,
) -> EntryResult:
    """Parse the texts of the shown fields. ``ball``: the ball type for the kind of a new value
    (None: the ball type of the settings)."""
    ball = settings.ball if ball is None else ball
    values: dict[str, ReferenceValue] = {}
    errors: dict[str, str] = {}
    warnings: dict[str, str] = {}
    for key, start in starts.items():
        result = parse_entry_field(start, texts.get(key, ""), settings.units, ball)
        if result.error is not None:
            errors[key] = result.error
        elif result.value is not None:
            values[key] = result.value
            warning = range_warning(key, result.value)
            if warning is not None:
                warnings[key] = warning
    typed = bool(values)
    if state is not None:
        hidden = {k: v for k, v in state.values.items() if k not in starts and k in FIELDS}
        values = {**hidden, **values}
    return EntryResult(values, errors, warnings, typed)


@dataclass(frozen=True, slots=True)
class PartResult:
    """The part of an entry that the app can save without the user (``collect_valid``).
    ``values``: all the values of the record, or None: there is nothing to save. ``refused``: the
    field keys and the texts that are not values. ``warnings``: as in ``EntryResult``."""

    values: Mapping[str, ReferenceValue] | None
    refused: Mapping[str, str]
    warnings: Mapping[str, str]


def collect_valid(
    starts: Mapping[str, EntryField],
    texts: Mapping[str, str],
    state: State | None,
    settings: ReferenceSettings,
    ball: str | None = None,
) -> PartResult:
    """The values of the valid texts (issue #691: the panel closes at the next ball). A field
    with a text that is not a value keeps its stored value. With all the fields empty, or with
    the values that are stored already, there is nothing to save."""
    result = collect(starts, texts, state, settings, ball)
    values = dict(result.values)
    for key in result.errors:
        stored = starts[key].stored
        if stored is not None:
            values[key] = stored
    shown = any(key in values for key in starts)
    old = {} if state is None else {k: v for k, v in state.values.items() if k in FIELDS}
    refused = {key: texts.get(key, "").strip() for key in result.errors}
    return PartResult(values if shown and values != old else None, refused, result.warnings)
