"""The parameter values of the commands of the radar bench (issue #413).

A value of an option is ``[<detector>:]v1,v2,...``. Without a detector name, the values are for
each detector (an extra parameter: for each detector that has it). The thresholds of two
detectors can have different meanings, thus the name is useful in a comparison.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass, field

from flopshot.radarbench.replay import Detector, ParameterError, Params

#: The grid of a report when the user gives no values: factors of the default threshold of the
#: detector, and block counts. First values.
THRESHOLD_FACTORS = (0.5, 0.7, 1.0, 1.5, 2.0, 3.0, 5.0)
BLOCK_COUNTS = (1, 2, 3, 4, 5, 6)
POINTS_MAX = 5000


@dataclass(frozen=True, slots=True)
class GridOptions:
    """The texts of the options ``--threshold``, ``--blocks`` and ``--param``."""

    threshold: Sequence[str] = ()
    blocks: Sequence[str] = ()
    param: Sequence[str] = field(default=())


def _split(text: str) -> tuple[str | None, str]:
    name, colon, values = text.rpartition(":")
    return (name if colon else None), values


def _numbers(text: str, option: str, integer: bool = False) -> list[float]:
    try:
        return [int(v) if integer else float(v) for v in text.split(",")]
    except ValueError:
        kind = "whole numbers" if integer else "numbers"
        raise ParameterError(f"{option}: {text!r} is not a list of {kind} (v1,v2,...)") from None


def _known(name: str | None, detectors: Sequence[Detector], option: str) -> None:
    if name is not None and name not in {d.name for d in detectors}:
        raise ParameterError(f"{option}: {name!r} is not a selected detector")


def _values(
    texts: Sequence[str], option: str, detector: Detector, integer: bool = False
) -> list[float]:
    """The values for one detector: those with its name, else those with no name."""
    parts = [_split(t) for t in texts]
    own = [v for name, v in parts if name == detector.name]
    chosen = own or [v for name, v in parts if name is None]
    return [n for v in chosen for n in _numbers(v, option, integer)]


def _param_values(
    texts: Sequence[str], detectors: Sequence[Detector]
) -> dict[str, dict[str, list[float]]]:
    """For each detector: the values of its extra parameters that the user gave."""
    out: dict[str, dict[str, list[float]]] = {d.name: {} for d in detectors}
    own: set[tuple[str, str]] = set()
    parts = []
    for text in texts:
        left, equal, values = text.partition("=")
        if not equal:
            raise ParameterError(f"--param: {text!r} must be name=v1,v2")
        parts.append((*_split(left), _numbers(values, "--param")))
    for name, key, values in sorted(parts, key=lambda p: p[0] is None):
        _known(name, detectors, "--param")
        having = [d for d in detectors if key in {x.name for x in d.extra}]
        if not any(name in (None, d.name) for d in having):
            whom = f"the detector {name}" if name else "no selected detector"
            verb = "does not have" if name else "has"
            raise ParameterError(f"--param: {whom} {verb} the parameter {key!r}")
        for d in having:
            if name == d.name:
                own.add((d.name, key))
            elif name is not None or (d.name, key) in own:
                continue
            out[d.name].setdefault(key, []).extend(values)
    return out


def points(
    detectors: Sequence[Detector], options: GridOptions, *, default_grid: bool
) -> dict[str, list[Params]]:
    """The parameter points of each detector, each one time.

    ``default_grid`` (a report): the defaults of the detector are the first point, and an option
    that the user does not give has the values of the first grid above. Without it (a replay), an
    option that the user does not give has the default of the detector.
    """
    for option, texts in (("--threshold", options.threshold), ("--blocks", options.blocks)):
        for text in texts:
            _known(_split(text)[0], detectors, option)
    extra = _param_values(options.param, detectors)
    out = {}
    for d in detectors:
        thresholds = _values(options.threshold, "--threshold", d)
        blocks = _values(options.blocks, "--blocks", d, integer=True)
        if not thresholds:
            thresholds = [d.threshold]
            if default_grid:
                thresholds = [d.threshold * f for f in THRESHOLD_FACTORS]
        if not blocks:
            blocks = sorted({*BLOCK_COUNTS, d.blocks}) if default_grid else [d.blocks]
        given = extra[d.name]
        count = len(thresholds) * len(blocks)
        for values in given.values():
            count *= len(values)
        if count > POINTS_MAX:
            raise ParameterError(f"{d.name}: {count} points are too many (maximum {POINTS_MAX})")
        found: list[Params] = [d.params()] if default_grid else []
        for t, b, *rest in itertools.product(thresholds, blocks, *given.values()):
            p = d.params(t, int(b), dict(zip(given, rest, strict=True)))
            if p not in found:
                found.append(p)
        out[d.name] = found
    return out
