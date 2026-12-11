"""Step 7 of the analysis until Vision 8: the spin rate from a model (vision-design.md section
8.7.2). Task V4-T8, issue #150.

Until Vision 8 measures the spin (section 8.7.1), the analysis gives a spin rate from a model
(owner decision, 8 December 2026). Thus an output does no physics. The inputs are the club of
the labels (``labels.club``), the ball speed and the vertical launch angle (VLA) of the record.
The result has ``method`` ``"model"``: its best status is ``estimated``, never ``measured``
(section 10.3, rule 3). The model gives no spin axis: the spin axis has the status ``none``.

The model, first version
------------------------

1. A table (``CLUB_SPIN``) gives for each club a reference shot: the usual spin rate at a
   reference ball speed and a reference VLA.
2. The spin rate changes with the ball speed and the VLA of the record::

       spin = S_ref × (v / v_ref) ** speed_exponent × (vla / vla_ref) ** vla_exponent

   Each row has its two exponents. The two ratios are limited to ``SPEED_RATIO_RANGE`` and
   ``VLA_RATIO_RANGE``, and the result to ``SPIN_RANGE_RPM``. Thus a value far outside the
   table gives no extreme spin.

   - The irons, the hybrids and the wedges: ``SPEED_EXPONENT`` = 0.5 and ``VLA_EXPONENT`` =
     0.5. The speed exponent 0.5 is between 1 (the same spin loft, a faster swing: the spin is
     in proportion to the speed) and 0 (the averages of good and weak players for one club are
     similar, because a slower player usually has more spin loft). From the ground, a higher
     launch with the same club usually comes from more dynamic loft, thus more spin.
   - The driver and the fairway woods (``DR``, ``3W``, ``5W``, ``7W``):
     ``WOOD_VLA_EXPONENT`` = 0, the VLA does not change the spin. A driver from a tee gets a
     higher launch from a hit up and a hit high on the face. These go with LESS spin, not
     more. Thus the rule of the irons is wrong for these clubs. The model does not know the
     angle of attack or the point of impact, thus it does not use the VLA. The fairway woods
     are also hit from a tee or with a sweep; they get the same rule.
   - The driver: ``DRIVER_SPEED_EXPONENT`` = 0.25. A slower driver swing has less spin than
     the tour average, but less than in proportion to the square root: a slower player usually
     has more spin loft and hits less up.

   All exponents are first values. No data in the repo supports them; they are not fitted to
   data. Change them when real data (issue #138) is available.
3. The uncertainty is ``MODEL_SIGMA_RATIO`` (30 %, the upper end of the first value of the
   issue) of the spin rate.
4. No club row: no value (``method`` ``"none"``). This applies to no club label, a club label
   that is not in the table (a name that the user added) and the putter (``PT``: a putt is not
   a full swing, owner decision "full swings only"). The reason: without the club, the ball
   speed and the VLA do not tell the spin well enough. A driver and a long iron or a hybrid
   launch at about the same VLA, but the driver has about half the spin. A straight line of
   the reference spin over the reference VLA of all rows (least squares) gives 1.76 times the
   spin of the driver row. That error is more than the estimated limit of section 10.2 (50 %),
   so rule 2 of section 10.3 gives the status ``none`` in any case.
5. No value (``method`` ``"none"``) also for a ball speed that is not a finite positive number,
   or a VLA that is not a finite number. The pipeline runs the model only if the ball speed and
   the VLA do not have the status ``none`` (section 8.7.2). An ``estimated`` ball speed or VLA is
   used.

The source of the table values
------------------------------

The rows ``DR``, ``3W``, ``5W``, ``3H``, ``3i`` to ``9i`` and ``PW`` are the TrackMan PGA Tour
averages (ball speed, launch angle, spin rate) as they are widely published (for example
driver 167 mph, 10.9 degrees, 2686 rpm; 7-iron 120 mph, 16.3 degrees, 7097 rpm; pitching wedge
102 mph, 24.2 degrees, 9304 rpm; the "hybrid" row of that table is ``3H`` here). These values
are from general public knowledge of typical launch monitor averages. They are NOT verified
against a cited document on this machine. The other rows (``7W``, ``2H``, ``4H`` to ``6H``,
``2i``, ``GW``, ``SW``, ``LW``) are interpolated or extrapolated from those rows by the author of
this module (``source`` ``"derived"``). The synthetic shot sets (``flopshot.synth.sets.clubs``)
use ranges from the same tour averages: an agreement with the synthetic truth is thus not an
independent check. Change the table when real data (issue #138) is available.

The speeds of the table are in mph in the source; the table gives them in m/s (1 mph =
0.44704 m/s).

A measured spin (Vision 8, ``flopshot.analysis.spin``, method ``"pattern"``) takes precedence:
``select_spin`` gives the measured spin if it has a value, else the model.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import numpy as np

from flopshot.analysis.types import SpinResult

#: 1 mph in m/s.
MPH_MPS = 0.44704

#: The exponents of the speed ratio and the VLA ratio of the irons, the hybrids and the
#: wedges (first values, see the module text).
SPEED_EXPONENT = 0.5
VLA_EXPONENT = 0.5
#: The VLA exponent of the driver and the fairway woods: the VLA does not change the spin.
WOOD_VLA_EXPONENT = 0.0
#: The speed exponent of the driver.
DRIVER_SPEED_EXPONENT = 0.25
#: The limits of the ratios v / v_ref and vla / vla_ref before the exponent.
SPEED_RATIO_RANGE = (0.3, 1.3)
VLA_RATIO_RANGE = (0.5, 2.0)
#: The limits of the spin rate of the model (RPM). The usual full swings are 1500 RPM to
#: 11000 RPM.
SPIN_RANGE_RPM = (500.0, 12000.0)
#: The standard uncertainty of the model, a part of the spin rate (first value, issue #150).
MODEL_SIGMA_RATIO = 0.30


@dataclass(frozen=True, slots=True)
class ClubSpin:
    """The reference shot of one club: the usual spin rate at a ball speed and a VLA."""

    club: str
    spin_rpm: float
    ball_speed_mps: float
    vla_deg: float
    #: ``"tour_average"``: the TrackMan PGA Tour average as widely published (not verified
    #: against a document on this machine). ``"derived"``: interpolated or extrapolated from
    #: those rows (see the module text).
    source: Literal["tour_average", "derived"]
    #: The exponents of the speed ratio and the VLA ratio for this club (see the module text).
    speed_exponent: float = SPEED_EXPONENT
    vla_exponent: float = VLA_EXPONENT


def _row(
    club: str,
    mph: float,
    vla: float,
    spin: float,
    source: Literal["tour_average", "derived"],
    speed_exponent: float = SPEED_EXPONENT,
    vla_exponent: float = VLA_EXPONENT,
) -> ClubSpin:
    return ClubSpin(club, spin, mph * MPH_MPS, vla, source, speed_exponent, vla_exponent)


_TOUR: Literal["tour_average"] = "tour_average"
_DERIVED: Literal["derived"] = "derived"

#: The club names of shot-record-format.md section 7 (without ``PT``) to the reference shot.
CLUB_SPIN: Mapping[str, ClubSpin] = {
    r.club: r
    for r in (
        _row("DR", 167.0, 10.9, 2686.0, _TOUR, DRIVER_SPEED_EXPONENT, WOOD_VLA_EXPONENT),
        _row("3W", 158.0, 9.2, 3655.0, _TOUR, vla_exponent=WOOD_VLA_EXPONENT),
        _row("5W", 152.0, 9.4, 4350.0, _TOUR, vla_exponent=WOOD_VLA_EXPONENT),
        _row("7W", 148.0, 10.5, 4700.0, _DERIVED, vla_exponent=WOOD_VLA_EXPONENT),
        _row("2H", 150.0, 9.8, 4100.0, _DERIVED),
        _row("3H", 146.0, 10.2, 4437.0, _TOUR),
        _row("4H", 142.0, 11.0, 4800.0, _DERIVED),
        _row("5H", 138.0, 12.0, 5200.0, _DERIVED),
        _row("6H", 134.0, 13.0, 5600.0, _DERIVED),
        _row("2i", 146.0, 9.8, 4400.0, _DERIVED),
        _row("3i", 142.0, 10.4, 4630.0, _TOUR),
        _row("4i", 137.0, 11.0, 4836.0, _TOUR),
        _row("5i", 132.0, 12.1, 5361.0, _TOUR),
        _row("6i", 127.0, 14.1, 6231.0, _TOUR),
        _row("7i", 120.0, 16.3, 7097.0, _TOUR),
        _row("8i", 115.0, 18.1, 7998.0, _TOUR),
        _row("9i", 109.0, 20.4, 8647.0, _TOUR),
        _row("PW", 102.0, 24.2, 9304.0, _TOUR),
        _row("GW", 97.0, 26.0, 9600.0, _DERIVED),
        _row("SW", 92.0, 28.0, 9900.0, _DERIVED),
        _row("LW", 86.0, 31.0, 10100.0, _DERIVED),
    )
}

#: Other names of the same clubs. Only ``"DRIVER"`` (any case). The labels of the default club
#: list of the user interface (for example ``"Dr"`` and ``"3w"``) need no alias: the lookup
#: does not see the case.
_ALIASES: Mapping[str, str] = {"DRIVER": "DR"}

_LOOKUP: Mapping[str, ClubSpin] = {k.upper(): v for k, v in CLUB_SPIN.items()}


def club_row(club: object) -> ClubSpin | None:
    """The row of ``CLUB_SPIN`` for a club label, or ``None`` (no label, the putter, or a name
    that is not in the table). The case and the spaces at the ends do not matter."""
    if not isinstance(club, str):
        return None
    key = club.strip().upper()
    return _LOOKUP.get(_ALIASES.get(key, key))


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float | np.integer | np.floating):
        return None
    try:
        v = float(value)
    except OverflowError:  # an int too large for a float, for example 10**400
        return None
    return v if math.isfinite(v) else None


def _clamp(value: float, limits: tuple[float, float]) -> float:
    return min(max(value, limits[0]), limits[1])


def model_spin(club: object, ball_speed_mps: object, vla_deg: object) -> SpinResult:
    """The spin rate of the model (section 8.7.2; see the module text).

    ``club``: the club label (``labels.club``), any text or ``None``. Returns a ``SpinResult``
    with ``method`` ``"model"``, or ``method`` ``"none"`` and no value if the club has no row
    of ``CLUB_SPIN``, the ball speed is not a finite positive number or the VLA is not a finite
    number. It does not raise.
    """
    speed = _number(ball_speed_mps)
    vla = _number(vla_deg)
    row = club_row(club)
    if speed is None or speed <= 0.0 or vla is None or row is None:
        return SpinResult()
    f_speed = _clamp(speed / row.ball_speed_mps, SPEED_RATIO_RANGE) ** row.speed_exponent
    f_vla = _clamp(vla / row.vla_deg, VLA_RATIO_RANGE) ** row.vla_exponent
    spin = _clamp(row.spin_rpm * f_speed * f_vla, SPIN_RANGE_RPM)
    return SpinResult(
        spin_rate_rpm=spin,
        spin_rate_sigma_rpm=MODEL_SIGMA_RATIO * spin,
        method="model",
        model_club=row.club,
    )


def select_spin(measured: SpinResult | None, model: SpinResult | None) -> SpinResult | None:
    """The spin of the result: the measured spin (Vision 8, section 8.7.1) if it has a spin
    rate, else the model (section 8.7.2; issue #150)."""
    if measured is not None and measured.spin_rate_rpm is not None:
        return measured
    return model


__all__ = [
    "CLUB_SPIN",
    "DRIVER_SPEED_EXPONENT",
    "MODEL_SIGMA_RATIO",
    "SPEED_EXPONENT",
    "SPEED_RATIO_RANGE",
    "SPIN_RANGE_RPM",
    "VLA_EXPONENT",
    "VLA_RATIO_RANGE",
    "WOOD_VLA_EXPONENT",
    "ClubSpin",
    "club_row",
    "model_spin",
    "select_spin",
]
