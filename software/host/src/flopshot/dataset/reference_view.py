"""FlopShot and the reference data side by side: the difference, the rows that count and the texts
(issue #144, no Qt). The shot browser and the report ``flopshot-compare-reference`` use the same
rules:

- **Difference**: FlopShot minus reference, in the unit and with the sign of the shot data key
  (shot record format, section 12.5). The difference of two angles is in -180 to +180 degrees,
  as in the benchmark. The sign rules of the device are not confirmed (section 5.10.6).
- **A difference counts** in the statistics only if the record has no report (false trigger, bad
  capture), the FlopShot value has the status ``"measured"`` and the reference value has the kind
  ``"measured"`` (``Pair.reason``).
- **The FlopShot values** are those of the best analysis result that agrees with the format
  (``report_shot_data``: the full check of the fields, as ``flopshot-compare``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from flopshot.dataset.comparison import _best
from flopshot.dataset.reference_entry import value_text
from flopshot.dataset.shotdata import (
    KEY_NAMES,
    MEASURED,
    MPS_PER_MPH,
    NO_VALUE_TEXT,
    ShotData,
    no_shot_data,
    shot_data_from_result,
)
from flopshot.dataset.shotdata import NONE as NO_STATUS
from flopshot.storage import reference as ref
from flopshot.storage.reference import FIELDS, FLOPSHOT_KEYS, ReferenceValue, State

#: Shot data key -> field key of reference.json, for the six keys that FlopShot measures.
REFERENCE_FIELDS: Mapping[str, str] = MappingProxyType(
    {name: key for key, name in FLOPSHOT_KEYS.items() if name in KEY_NAMES}
)
SPEED_KEYS = ("ball_speed_mps", "club_speed_mps")

COUNTS = "counts"
REPORTED = "reported"
ESTIMATED = "estimated"
REFERENCE_CALCULATED = "reference_calculated"
NO_FLOPSHOT_VALUE = "no_flopshot_value"
NO_REFERENCE_VALUE = "no_reference_value"
REASONS = (
    COUNTS,
    REPORTED,
    ESTIMATED,
    REFERENCE_CALCULATED,
    NO_FLOPSHOT_VALUE,
    NO_REFERENCE_VALUE,
)
"""The values of ``Pair.reason``: the difference counts, or the one reason why it does not."""

REASON_TEXTS: Mapping[str, str] = MappingProxyType(
    {
        COUNTS: "counts in the statistics",
        REPORTED: "does not count: the record has a report (false trigger or bad capture)",
        ESTIMATED: "does not count: the FlopShot value is estimated",
        REFERENCE_CALCULATED: "does not count: the reference value is calculated",
        NO_FLOPSHOT_VALUE: "no FlopShot value",
        NO_REFERENCE_VALUE: "no reference value",
    }
)


def _is_angle(key: str) -> bool:
    return key.endswith("_deg")


def difference(key: str, flopshot: float, reference: float) -> float:
    """FlopShot minus reference. An angle: in -180 to +180 degrees (+180 for -180)."""
    out = flopshot - reference
    if _is_angle(key) and abs(out) >= 180.0:
        out = 180.0 - (180.0 - out) % 360.0
    return out


@dataclass(frozen=True, slots=True)
class Pair:
    """One shot data key of one record. The values are in the unit of the key. ``status``: the
    status of the FlopShot value. ``kind``: the kind of the reference value (None: no value, or a
    value that the program cannot change to the unit of the key). ``reported``: the record has the
    report "false trigger" or "bad capture"."""

    key: str
    flopshot: float | None
    status: str
    reference: float | None
    kind: str | None
    reported: bool = False

    @property
    def difference(self) -> float | None:
        if self.flopshot is None or self.reference is None:
            return None
        return difference(self.key, self.flopshot, self.reference)

    @property
    def reason(self) -> str:
        """One of ``REASONS``. If more than one reason applies: a report, then no reference value,
        then no FlopShot value, then estimated, then calculated."""
        if self.reported:
            return REPORTED
        if self.reference is None:
            return NO_REFERENCE_VALUE
        if self.flopshot is None:
            return NO_FLOPSHOT_VALUE
        if self.status != MEASURED:
            return ESTIMATED
        return COUNTS if self.kind == ref.MEASURED else REFERENCE_CALCULATED


def pair(key: str, data: ShotData, state: State, *, reported: bool = False) -> Pair:
    """The pair of a shot data key. ``data``: the best analysis result of the record.
    ``reported``: see ``Pair``."""
    shown = data.value(key)
    stored = state.values.get(REFERENCE_FIELDS[key])
    number = None if stored is None else ref.to_flopshot(REFERENCE_FIELDS[key], stored)
    known = isinstance(number, float)
    return Pair(
        key,
        shown.value if shown.has_value else None,
        shown.status if shown.has_value else NO_STATUS,
        number if known else None,
        stored.kind if stored is not None and known else None,
        reported,
    )


def report_shot_data(record_dir: Path) -> ShotData:
    """The FlopShot values of a shot record that the report uses. The index does a lighter check
    of the analysis results (``analysis_index``), thus it can have a result that the report
    refuses. ``error`` then gives the reason. This function reads the result files."""
    try:
        chosen, notes = _best(record_dir)
    except OSError as exc:  # the folder cannot be listed; the text can have the path
        return no_shot_data(f"the analysis results cannot be read ({type(exc).__name__})")
    if chosen is None:
        return no_shot_data("; ".join(notes))
    return shot_data_from_result(chosen.data or {}, chosen.path.name)


# ---------------------------------------------------------------- texts


_UNITS = {"spin_rate_rpm": ("rpm", 0)}


def signed_text(key: str, value: float) -> str:
    """A difference with its sign: ``+1.2 mph (+0.5 m/s)``, ``-0.4°``, ``+150 rpm``."""
    if key in SPEED_KEYS:
        return f"{_signed(value / MPS_PER_MPH, 1)} mph ({_signed(value, 1)} m/s)"
    if _is_angle(key):
        return f"{_signed(value, 1)}°"
    unit, digits = _UNITS[key]
    return f"{_signed(value, digits)} {unit}"


def _signed(value: float, digits: int) -> str:
    """The number with its sign. A number that rounds to zero has no sign."""
    text = f"{value:+.{digits}f}"
    return text[1:] if float(text) == 0.0 else text


@dataclass(frozen=True, slots=True)
class ReferenceRow:
    """One field of the reference data, ready for a screen. ``device``: the value as the device
    showed it. ``flopshot`` and ``difference``: ``-`` without a value, and empty for a field that
    FlopShot does not calculate. ``tip``: the details. ``counts``: the difference counts."""

    key: str
    title: str
    device: str
    kind: str
    flopshot: str
    difference: str
    tip: str
    counts: bool = False


def reference_rows(state: State, data: ShotData, *, reported: bool = False) -> list[ReferenceRow]:
    """The fields of the reference data, in the sequence of ``FIELDS``, then the fields that this
    version does not know. ``data``: from ``report_shot_data``. ``reported``: see ``Pair``."""
    keys = [k for k in FIELDS if k in state.values]
    keys += [k for k in state.values if k not in FIELDS]
    return [_row(k, state.values[k], state, data, reported) for k in keys]


def _row(
    key: str, value: ReferenceValue, state: State, data: ShotData, reported: bool
) -> ReferenceRow:
    title = FIELDS[key].title if key in FIELDS else key
    device = value_text(value, with_unit=True)
    tip = [f"{title}: {device}, {value.kind}"]
    name = FLOPSHOT_KEYS.get(key)
    if name not in REFERENCE_FIELDS:
        return ReferenceRow(key, title, device, value.kind, "", "", tip[0])
    assert name is not None
    found = pair(name, data, state, reported=reported)
    shown = data.value(name)
    if found.reference is None:
        tip.append("The program cannot change this value to the unit of FlopShot.")
    delta = NO_VALUE_TEXT
    tip.append(f"FlopShot: {shown.line}")
    if found.difference is not None:
        delta = signed_text(name, found.difference)
        tip.append(f"FlopShot minus reference: {delta}{_direction(name, found.difference)}")
    why = f" ({data.error})" if data.result is None and data.error else ""  # no result to use
    tip.append(f"The report: {REASON_TEXTS[found.reason]}{why}.")
    number = shown.line.partition(", ")[0].partition(" (")[0]
    short = delta.partition(" (")[0]
    counts = found.reason == COUNTS
    return ReferenceRow(key, title, device, value.kind, number, short, "\n".join(tip), counts)


#: The meaning of a positive and of a negative difference of a key with a side.
_DIRECTIONS = {
    "hla_deg": ("more to the right", "more to the left"),
    "spin_axis_deg": ("more curve to the left", "more curve to the right"),
}


def _direction(key: str, value: float) -> str:
    texts = _DIRECTIONS.get(key)
    if texts is None or float(_signed(value, 1)) == 0.0:  # the digits of ``signed_text``
        return ""
    return f" (FlopShot: {texts[0] if value > 0 else texts[1]})"


def entry_text(state: State) -> str:
    """How the data came: ``manual, Rapsodo MLM2PRO, ball rpt``. Empty without data."""
    if state.reading == ref.NONE:
        return ""
    ball = None if state.ball is None else f"ball {state.ball}"
    return ", ".join(t for t in (state.source, state.device.model, ball) if t)
