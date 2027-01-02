"""The constant differences between FlopShot and the reference launch monitor in one session
(issue #693; software/docs/dataset-export.md, section 10.6).

Three numbers for each session: the offset of the horizontal launch angle (the aim), the offset of
the vertical launch angle (the level) and the factor of the ball speed (the scale). They come from
the shots that have a value of the two devices. No true value is used: the reference device has its
own errors, and its aim line is not the target line of the session calibration. The numbers change
no value of FlopShot.

Which shots count is wider than in the statistics of the report: a FlopShot value with the status
``"estimated"`` also counts. Reason: with a fixture that is not measured, each ball speed is
``"estimated"`` (flag ``calibration_scale_warning``), and most horizontal launch angles are. A
value after a bounce on the mat does not count: it is not the launch.

The method for one quantity (``fit_constant``):

1. The median of the differences (for the speed: of the logarithms of FlopShot / reference), and
   the scale 1.4826 x MAD, not below ``FLOORS``.
2. A difference that is more than ``CUT`` x the scale from the median is a wrong shot: it does not
   count. The report names these records.
3. The mean of the other differences is the result, their sample standard deviation is the scatter,
   the scatter / sqrt(n) is the standard uncertainty. The limits of 95 % use Student's t.

The sign rules of the reference device are not confirmed on the device. If the values of an angle go
in opposite directions in the two devices, the row tells it: then the offset has no meaning. The
test: the sum of the two values of a shot changes much less from shot to shot than their difference
(the MAD of the sums is below ``OPPOSITE`` x the MAD of the differences). All the shots are in this
test: with opposite signs, step 2 does not know which shots are wrong. A few wrong shots change a
MAD only a little, but they change a correlation much.

With fewer than ``MIN_SHOTS`` shots, there is no result: one wrong shot cannot be found.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, fields
from typing import TYPE_CHECKING

from flopshot.dataset.reference_view import COUNTS, ESTIMATED
from flopshot.dataset.shotdata import KEY_NAMES

if TYPE_CHECKING:
    from flopshot.dataset.reference_comparison import ReferenceSession, ReferenceShot

HLA_OFFSET = "hla_offset_deg"
VLA_OFFSET = "vla_offset_deg"
SPEED_FACTOR = "ball_speed_factor"
#: The quantity -> the shot data key.
QUANTITIES = {HLA_OFFSET: "hla_deg", VLA_OFFSET: "vla_deg", SPEED_FACTOR: "ball_speed_mps"}

#: The smallest number of shots for a result (first value).
MIN_SHOTS = 5
#: Step 2: the limit for a wrong shot, in units of the scale (first value).
CUT = 3.5
#: Step 2: the smallest scale: degrees, degrees, and a relative difference (first values). With
#: few shots that agree by chance, the MAD is too small and good shots do not count.
FLOORS = {HLA_OFFSET: 0.5, VLA_OFFSET: 0.3, SPEED_FACTOR: 0.01}
#: The largest MAD of the sums, as a part of the MAD of the differences, that tells of a wrong sign
#: rule (first value).
OPPOSITE = 0.5

_T95 = (
    12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228,
    2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086,
    2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042,
)  # fmt: skip


def student_t95(dof: int) -> float:
    """The factor of the two limits of 95 % for ``dof`` degrees of freedom (1 or more)."""
    return _T95[dof - 1] if dof <= len(_T95) else 1.96 + 2.5 / dof


def _mad(values: Sequence[float]) -> float:
    """The median of the distances from the median."""
    middle = statistics.median(values)
    return statistics.median(abs(v - middle) for v in values)


@dataclass(frozen=True, slots=True)
class Constant:
    """The result of ``fit_constant``. ``used``: for each input value, if it counts."""

    mean: float
    scatter: float
    sigma: float
    half_width: float
    used: tuple[bool, ...]


def fit_constant(values: Sequence[float], floor: float) -> Constant | None:
    """The robust mean of ``values`` (the steps of the module text). None for fewer than
    ``MIN_SHOTS`` values, or if fewer than ``MIN_SHOTS`` stay after step 2."""
    if len(values) < MIN_SHOTS:
        return None
    middle = statistics.median(values)
    limit = CUT * max(1.4826 * _mad(values), floor)
    used = tuple(abs(v - middle) <= limit for v in values)
    kept = [v for v, on in zip(values, used, strict=True) if on]
    if len(kept) < MIN_SHOTS:
        return None
    scatter = statistics.stdev(kept)
    sigma = scatter / math.sqrt(len(kept))
    return Constant(
        statistics.fmean(kept), scatter, sigma, student_t95(len(kept) - 1) * sigma, used
    )


@dataclass(frozen=True, slots=True)
class OffsetRow:
    """One row of ``reference_offsets.csv``. The fields are the columns. ``shots``: the shots with
    a value of the two devices that can count. ``used``: those that count. ``estimated``: those of
    ``used`` with an estimated FlopShot value. ``value``: FlopShot minus reference (degrees), or
    FlopShot / reference. ``scatter``: of one shot (for the factor: relative to the factor).
    ``uncertainty``: of ``value`` (1 sigma). ``low``, ``high``: its limits of 95 %.
    ``wrong_records``: the records that step 2 left out. ``opposite``: the values of the two devices
    go in opposite directions (a wrong sign rule)."""

    session: str
    synthetic: bool
    quantity: str
    shots: int
    used: int = 0
    estimated: int = 0
    value: float | None = None
    scatter: float | None = None
    uncertainty: float | None = None
    low: float | None = None
    high: float | None = None
    wrong_records: str = ""
    opposite: bool = False

    @property
    def differs(self) -> bool:
        """The limits of 95 % do not contain "no difference"."""
        if self.low is None or self.high is None:
            return False
        none = 1.0 if self.quantity == SPEED_FACTOR else 0.0
        return not self.low <= none <= self.high


OFFSET_COLUMNS = tuple(f.name for f in fields(OffsetRow))


def _difference(shot: ReferenceShot, quantity: str) -> tuple[float, bool] | None:
    """The number of one shot for ``fit_constant``, and if its FlopShot value is estimated. None:
    the shot cannot count."""
    p = shot.pairs[KEY_NAMES.index(QUANTITIES[quantity])]
    if not shot.in_statistics or shot.bounced or p.reason not in (COUNTS, ESTIMATED):
        return None
    if p.kind != "measured" or p.flopshot is None or p.reference is None:
        return None
    if quantity == SPEED_FACTOR:
        if p.flopshot <= 0.0 or p.reference <= 0.0:
            return None
        value = math.log(p.flopshot) - math.log(p.reference)
    else:
        assert p.difference is not None
        value = p.difference
    return (value, p.reason == ESTIMATED) if math.isfinite(value) else None


def opposite_signs(own: Sequence[float], other: Sequence[float]) -> bool:
    """True if the angles of the two devices go in opposite directions (see the module text). False
    for fewer than ``MIN_SHOTS`` shots."""
    if len(own) < MIN_SHOTS:
        return False
    sums = [a + b for a, b in zip(own, other, strict=True)]
    differences = [a - b for a, b in zip(own, other, strict=True)]
    return _mad(sums) < OPPOSITE * _mad(differences)


def _opposite(shots: Sequence[ReferenceShot], quantity: str) -> bool:
    """``opposite_signs`` for one quantity of a session. The ball speed has no sign."""
    if quantity == SPEED_FACTOR:
        return False
    i = KEY_NAMES.index(QUANTITIES[quantity])
    pairs = [(s.pairs[i].flopshot, s.pairs[i].reference) for s in shots]
    both = [(a, b) for a, b in pairs if a is not None and b is not None]
    return opposite_signs([a for a, _ in both], [b for _, b in both])


def session_offsets(session: ReferenceSession) -> list[OffsetRow]:
    """The three rows of one session."""
    out = []
    for quantity in QUANTITIES:
        found = [(s, d) for s in session.rows if (d := _difference(s, quantity)) is not None]
        fit = fit_constant([d[0] for _, d in found], FLOORS[quantity])
        opposite = _opposite([s for s, _ in found], quantity)
        if fit is None:
            out.append(
                OffsetRow(session.name, session.synthetic, quantity, len(found), opposite=opposite)
            )
            continue
        value, low, high = fit.mean, fit.mean - fit.half_width, fit.mean + fit.half_width
        uncertainty = fit.sigma
        if quantity == SPEED_FACTOR:
            value, low, high = math.exp(value), math.exp(low), math.exp(high)
            uncertainty *= value
        marked = list(zip(found, fit.used, strict=True))
        out.append(
            OffsetRow(
                session.name,
                session.synthetic,
                quantity,
                len(found),
                sum(fit.used),
                sum(1 for (_, d), on in marked if on and d[1]),
                value,
                fit.scatter,
                uncertainty,
                low,
                high,
                " ".join(str(s.record) for (s, _), on in marked if not on),
                opposite,
            )
        )
    return out


def offsets(sessions: Iterable[ReferenceSession]) -> list[OffsetRow]:
    """The rows of all the sessions: first the real ones. Never more than one session together: the
    aim and the level are constants of one session only."""
    return [r for s in sorted(sessions, key=lambda s: s.synthetic) for r in session_offsets(s)]


_TITLES = {
    HLA_OFFSET: "Aim: horizontal launch angle",
    VLA_OFFSET: "Level: vertical launch angle",
    SPEED_FACTOR: "Scale: ball speed, FlopShot / reference",
}


def quantity_title(quantity: str) -> str:
    return _TITLES[quantity]


def value_texts(row: OffsetRow) -> tuple[str, str, str, str]:
    """The value, its uncertainty, its limits of 95 % and the scatter of one shot, as texts. Empty
    texts without a result."""
    if row.value is None or row.low is None or row.high is None:
        return "", "", "", ""
    assert row.uncertainty is not None and row.scatter is not None
    if row.quantity == SPEED_FACTOR:
        return (
            f"{row.value:.4f}",
            f"{row.uncertainty:.4f}",
            f"{row.low:.4f} to {row.high:.4f}",
            f"{100.0 * row.scatter:.1f} %",
        )
    return (
        f"{row.value:+.2f} deg",
        f"{row.uncertainty:.2f} deg",
        f"{row.low:+.2f} to {row.high:+.2f} deg",
        f"{row.scatter:.2f} deg",
    )


#: The text for ``OffsetRow.opposite``.
OPPOSITE_TEXT = "the two devices have opposite signs: examine the sign rule of the device first"


def line(row: OffsetRow) -> str:
    """One line for the output of the command."""
    title = _TITLES[row.quantity]
    warning = f" WARNING: {OPPOSITE_TEXT}." if row.opposite else ""
    if row.value is None:
        return (
            f"{title}: no result ({row.shots} shots that can count, {MIN_SHOTS} are necessary "
            f"after the wrong shots are left out).{warning}"
        )
    value, sigma, limits, scatter = value_texts(row)
    wrong = (
        f", left out: record {row.wrong_records.replace(' ', ', ')}" if row.wrong_records else ""
    )
    return (
        f"{title}: {value} +/- {sigma} (95 %: {limits}), {row.used} of {row.shots} shots{wrong}, "
        f"scatter of one shot {scatter}.{warning}"
    )
