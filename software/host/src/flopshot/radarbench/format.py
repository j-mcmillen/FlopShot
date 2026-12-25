"""The radar bench set: a folder of radar I/Q cases with their truth (issue #413).

``software/docs/radar-detector-bench.md``, section 4, is the specification of the format. A set
is a folder::

    <set>/set.json            the list of the cases and their truth
    <set>/cases/<name>.npy    the samples of one case

A case file has the format of ``radar.npy`` of a shot record (shot record format, section 5.5):
an int32 array of the shape (n, 2), column 0 = Q, column 1 = I, 24-bit values. Row k is at
``first_us + k x 1e6 / fs``.

The truth of a set is for the bench only. Analysis code does not read it.
"""

from __future__ import annotations

import json
import math
import re
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

FORMAT_NAME = "flopshot-radar-bench-set"
FORMAT_VERSION = 1
SET_FILE = "set.json"
CASES_FOLDER = "cases"
FS_HZ = 48_000
S24_MIN = -(2**23)
S24_MAX = 2**23 - 1

#: The kinds of a case. A kind with ``swing`` true must give one detection before the impact.
#: A kind with ``swing`` false must give no detection.
SWING_KINDS = ("swing", "practice_swing", "address_then_swing")
OTHER_KINDS = ("noise", "waggle", "walk", "ball_place", "other")
KINDS = SWING_KINDS + OTHER_KINDS

#: The errors of ``np.load`` for a file that is not a correct array file.
_BAD_FILE = (OSError, ValueError, EOFError, OverflowError, MemoryError, zipfile.BadZipFile)

_NAME = re.compile(r"[a-z0-9][a-z0-9_.-]*\Z")


class BenchSetError(ValueError):
    """A set folder that does not obey the format."""


@dataclass(frozen=True, slots=True)
class BenchCase:
    """One case of a set: the truth, and the name of its sample file.

    ``impact_us`` is the time when the club head is at the position of the ball (a swing with
    no ball has it also). It is ``None`` for a case that is not a swing. ``motion_from_us`` is
    the time of the first movement of the case: before it the data is noise only (the noise
    floor of a detector needs this time). ``swing_from_us`` is the start of the downswing of a
    swing (``None`` if the case is not a swing): a detection before it is a false detection.
    ``blank_us`` are intervals (from, to) that a detector must ignore, as the flashes on the
    board. ``params`` are the values that the generator used (club speed, distance, seed, ...).
    """

    name: str
    kind: str
    n: int
    first_us: float = 0.0
    impact_us: float | None = None
    motion_from_us: float | None = None
    swing_from_us: float | None = None
    blank_us: tuple[tuple[float, float], ...] = ()
    params: Mapping[str, Any] = field(default_factory=dict)

    @property
    def swing(self) -> bool:
        return self.kind in SWING_KINDS

    @property
    def file(self) -> str:
        return f"{CASES_FOLDER}/{self.name}.npy"


@dataclass(frozen=True, slots=True)
class BenchSet:
    """A set that was read: its folder, the data of the generator and the cases."""

    folder: Path
    generator: Mapping[str, Any]
    cases: tuple[BenchCase, ...]
    fs: int = FS_HZ

    def samples(self, case: BenchCase) -> np.ndarray:
        """The (n, 2) int32 samples of a case: column 0 is Q, column 1 is I."""
        return read_samples(self.folder / case.file, case.n)


def check_samples(samples: np.ndarray) -> np.ndarray:
    """The samples as an (n, 2) int32 array, or ``BenchSetError``."""
    a = np.asarray(samples)
    if a.ndim != 2 or a.shape[1] != 2 or a.dtype != np.int32:
        raise BenchSetError(
            f"the samples must be int32 of the shape (n, 2), not {a.dtype} {a.shape}"
        )
    if a.size and (int(a.min()) < S24_MIN or int(a.max()) > S24_MAX):
        raise BenchSetError("a sample is out of the 24-bit range")
    return a


def read_samples(path: Path, n: int | None = None) -> np.ndarray:
    """The samples of a file. ``BenchSetError``: the file cannot be read (it does not exist, it is
    empty, cut or damaged), or its data is not correct."""
    try:
        a = check_samples(np.load(path, allow_pickle=False))
    except _BAD_FILE as exc:
        reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else exc
        raise BenchSetError(f"{path.name} cannot be read: {reason}") from exc
    if n is not None and a.shape[0] != n:
        raise BenchSetError(f"{path.name} has {a.shape[0]} rows, the set tells {n}")
    return a


def _check_case(case: BenchCase) -> None:
    if not _NAME.match(case.name):
        raise BenchSetError(
            f"the case name {case.name!r} must be lower case, digits, '_', '.', '-'"
        )
    if case.kind not in KINDS:
        raise BenchSetError(f"case {case.name}: the kind {case.kind!r} is not known")
    times = (case.first_us, case.impact_us, case.motion_from_us, case.swing_from_us)
    for value in (*times, *(v for interval in case.blank_us for v in interval)):
        if value is not None and not math.isfinite(value):
            raise BenchSetError(f"case {case.name}: a time is not a finite number ({value})")
    if case.swing != (case.impact_us is not None):
        raise BenchSetError(f"case {case.name}: only a swing has impact_us, and each swing has it")
    if not case.swing and case.swing_from_us is not None:
        raise BenchSetError(f"case {case.name}: only a swing has swing_from_us")
    for lo, hi in case.blank_us:
        if not lo < hi:
            raise BenchSetError(f"case {case.name}: a blank interval must have from < to")


def case_to_json(case: BenchCase) -> dict[str, Any]:
    return {
        "name": case.name,
        "file": case.file,
        "kind": case.kind,
        "swing": case.swing,
        "n": case.n,
        "first_us": case.first_us,
        "impact_us": case.impact_us,
        "motion_from_us": case.motion_from_us,
        "swing_from_us": case.swing_from_us,
        "blank_us": [[lo, hi] for lo, hi in case.blank_us],
        "params": dict(case.params),
    }


def case_from_json(obj: Mapping[str, Any]) -> BenchCase:
    try:
        case = BenchCase(
            name=str(obj["name"]),
            kind=str(obj["kind"]),
            n=int(obj["n"]),
            first_us=float(obj["first_us"]),
            impact_us=None if obj["impact_us"] is None else float(obj["impact_us"]),
            motion_from_us=(
                None if obj.get("motion_from_us") is None else float(obj["motion_from_us"])
            ),
            swing_from_us=(
                None if obj.get("swing_from_us") is None else float(obj["swing_from_us"])
            ),
            blank_us=tuple((float(lo), float(hi)) for lo, hi in obj.get("blank_us", [])),
            params=dict(obj.get("params", {})),
        )
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise BenchSetError(f"a case of the set cannot be read: {exc!r}") from exc
    _check_case(case)
    if obj.get("file") != case.file or obj.get("swing") != case.swing:
        raise BenchSetError(
            f"case {case.name}: 'file' or 'swing' does not agree with the name and kind"
        )
    return case


def _set_text(generator: Mapping[str, Any], cases: Sequence[BenchCase]) -> str:
    """The text of ``set.json``. JSON has no value that is not finite."""
    data = {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "fs": FS_HZ,
        "generator": dict(generator),
        "cases": [case_to_json(case) for case in cases],
    }
    try:
        return json.dumps(data, indent=1, allow_nan=False)
    except ValueError as exc:
        raise BenchSetError(f"{SET_FILE} cannot have a value that is not finite: {exc}") from exc


def _finite(text: str) -> float:
    """A number of ``set.json``. NaN, Infinity and a number that is too large are errors."""
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"the value {text} is not finite")
    return value


def write_set(
    folder: Path,
    generator: Mapping[str, Any],
    cases: Sequence[tuple[BenchCase, np.ndarray]],
) -> BenchSet:
    """Writes a set into a folder that does not exist or is empty. ``set.json`` is written last."""
    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise BenchSetError(f"the folder {folder.name} is not empty")
    names = [case.name for case, _ in cases]
    if len(set(names)) != len(names):
        raise BenchSetError("two cases have the same name")
    for case, _ in cases:
        _check_case(case)
    text = _set_text(generator, [case for case, _ in cases])
    (folder / CASES_FOLDER).mkdir(parents=True, exist_ok=True)
    for case, samples in cases:
        a = check_samples(samples)
        if a.shape[0] != case.n:
            raise BenchSetError(
                f"case {case.name}: n is {case.n}, the samples have {a.shape[0]} rows"
            )
        np.save(folder / case.file, a, allow_pickle=False)
    tmp = folder / (SET_FILE + ".tmp")
    tmp.write_text(text + "\n", encoding="utf-8")
    tmp.replace(folder / SET_FILE)
    return BenchSet(folder, dict(generator), tuple(case for case, _ in cases))


def read_set(folder: Path) -> BenchSet:
    """Reads ``set.json`` of a set folder. The sample files are read by ``BenchSet.samples``."""
    folder = Path(folder)
    try:
        text = (folder / SET_FILE).read_text(encoding="utf-8")
        obj = json.loads(text, parse_constant=_finite, parse_float=_finite)
    except (OSError, ValueError) as exc:
        raise BenchSetError(f"{SET_FILE} of {folder.name} cannot be read: {exc}") from exc
    if not isinstance(obj, dict) or obj.get("format") != FORMAT_NAME:
        raise BenchSetError(f"{folder.name} is not a radar bench set")
    if obj.get("version") != FORMAT_VERSION or obj.get("fs") != FS_HZ:
        raise BenchSetError(f"{folder.name}: the version or the sample rate is not known")
    generator, listed = obj.get("generator", {}), obj.get("cases", [])
    if not isinstance(generator, dict):
        raise BenchSetError(f"{folder.name}: 'generator' of {SET_FILE} is not an object")
    if not isinstance(listed, list):
        raise BenchSetError(f"{folder.name}: 'cases' of {SET_FILE} is not a list")
    cases = tuple(case_from_json(c) for c in listed)
    if len({c.name for c in cases}) != len(cases):
        raise BenchSetError(f"{folder.name}: two cases have the same name")
    return BenchSet(folder, generator, cases)
