"""The shot data of a record for the data set tools (issue #92, task V5-T3).

The index, the statistics, the export and the shot browser use this module. It reads the
analysis result files of one shot record (shot record format, sections 12.1 to 12.10):

- ``read_record_analysis``: the best result of the record (section 12.2,
  ``flopshot.storage.results.best_result``) as a ``RecordAnalysis``. A record without a result
  file is normal: it gives ``NO_ANALYSIS``. A result file that cannot be read never stops the
  caller: the record then has no shot data, and ``notes`` tells the reason.
- ``analysis_signature``: the names and the file signatures of the result files of a record
  folder. The index compares it to find a result that arrives after the record (the live
  analysis writes ``analysis.json`` after the record; the replay tool adds
  ``analysis_<n>.json`` later).
- ``manifest_analysis``: the object ``analysis`` of the export manifest (data set export,
  section 6.6).
- ``ShotDataStats`` and ``shot_data_stats``: the counts and the mean values of the statistics.

The texts of a value for the screens come from ``flopshot.dataset.shotdata``. This module does
not import Qt and it does not import the analysis package. It never reads ``truth.json``.

The module does not do the full check of the fields (``check_analysis_object``): that check
takes more time than the read of the file, and ``shotdata`` reads each value with care (a
value object that it cannot read has the status ``"none"``).
"""

from __future__ import annotations

import math
import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from flopshot.dataset.shotdata import (
    ESTIMATED,
    KEY_NAMES,
    MEASURED,
    SHOT_KEYS,
    ShotData,
    no_shot_data,
    shot_data_from_result,
)
from flopshot.storage.results import (
    BestResult,
    analysis_files,
    best_result,
    parse_analysis_file_name,
    read_analysis_file,
    version_key,
)

KEY_LABELS: dict[str, str] = {k.key: k.label for k in SHOT_KEYS}

NOTE_LATER_FORMAT = "later format"
"""The start of the note of a result file with a later ``format_version``."""

RESULT_OK = "ok"
RESULT_PARTIAL = "partial"
RESULT_FAILED = "failed"
RESULT_NONE = "none"
RESULT_WORDS = (RESULT_OK, RESULT_PARTIAL, RESULT_FAILED, RESULT_NONE)
"""The result of a shot record in the statistics: the three values of ``result`` (section
12.3) and ``"none"`` for a shot record without a result that can be read."""


# ---------------------------------------------------------------- one record


@dataclass(frozen=True, slots=True)
class RecordAnalysis:
    """The analysis result of one record, as the data set tools need it.

    ``shot_data``: the best result (``shot_data.result`` is None if the record has no result
    that can be read). ``flag_texts``: the text of each flag of ``shot_data.flags``, in the same
    sequence (empty text if the file has none). ``files``: the names of all analysis result
    files of the record folder, in the sequence of ``run``. ``notes``: the files that do not
    count and the reason (a file that cannot be read, a later format, an ``analysis_version``
    that is not a version number). ``transient``: a file could not be opened now; the index
    reads the record again.
    """

    shot_data: ShotData = field(default_factory=no_shot_data)
    flag_texts: tuple[str, ...] = ()
    files: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    transient: bool = False

    @property
    def has_result(self) -> bool:
        return self.shot_data.result is not None

    @property
    def result_word(self) -> str:
        """``"ok"``, ``"partial"``, ``"failed"`` or ``"none"`` (``RESULT_WORDS``)."""
        return self.shot_data.result or RESULT_NONE


NO_ANALYSIS = RecordAnalysis()
"""A record without an analysis result file (also each missed-shot record)."""


def analysis_of(record: Any) -> RecordAnalysis:
    """The ``RecordAnalysis`` of a record summary. A summary without the field (an older
    object, a test fake) has no analysis result."""
    found = getattr(record, "analysis", None)
    return found if isinstance(found, RecordAnalysis) else NO_ANALYSIS


def unreadable_note(path: Path) -> str:
    """The note of an analysis result file that cannot be read: the file name and the type of
    the error only. The text of the error is not used: it can contain the full path (also in
    the repr form, with doubled backslashes), and a report has no path of a user folder."""
    try:
        read_analysis_file(path)
    except Exception as exc:  # the type of each error that the reader gives
        kind = type(exc).__name__
    else:
        kind = "the file changed during the run"
    return f"{Path(path).name} cannot be read ({kind})"


def result_notes(best: BestResult) -> list[str]:
    """The notes of the result files that do not count for the best result (section 12.2)."""
    return [
        *(unreadable_note(f.path) for f in best.unreadable),
        *(
            f"{NOTE_LATER_FORMAT}: {f.path.name} has a later format_version; a newer program "
            "wrote it and this program cannot read it"
            for f in best.later_format
        ),
        *(
            f"{f.path.name} does not count: its analysis_version "
            f"{(f.data or {}).get('analysis_version')!r} is not a version number"
            for f in best.no_version
        ),
    ]


def _cannot_open(path: Path) -> bool:
    """True if the file is there but the program cannot open it now (Windows: a sharing
    violation, a backup or antivirus program)."""
    try:
        with path.open("rb"):
            return False
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _flag_texts(data: Any, flags: Sequence[str]) -> tuple[str, ...]:
    quality = data.get("quality") if isinstance(data, dict) else None
    listed = quality.get("flags") if isinstance(quality, dict) else None
    texts: dict[str, str] = {}
    for f in listed if isinstance(listed, list) else []:
        if isinstance(f, dict) and isinstance(f.get("name"), str):
            text = f.get("text")
            texts.setdefault(f["name"], text if isinstance(text, str) else "")
    return tuple(texts.get(name, "") for name in flags)


def read_record_analysis(record_dir: Path, names: Sequence[str] | None = None) -> RecordAnalysis:
    """The best analysis result of a record folder (section 12.2). It reads only the analysis
    result files. It does not raise for a file that is damaged or missing.

    ``names``: the names of the analysis result files of the folder, if the caller listed the
    folder already (the index, ``analysis_signature``). None: the function lists the folder.
    """
    record_dir = Path(record_dir)
    if names is None:
        try:
            names = [path.name for _, path in analysis_files(record_dir)]
        except OSError as exc:  # the folder cannot be listed now
            note = f"the analysis result files cannot be read now ({type(exc).__name__})"
            return RecordAnalysis(no_shot_data(note), notes=(note,), transient=True)
    # All result files of the folder, in the sequence of ``run`` (also the files that count
    # but are not the best one).
    files = tuple(sorted(names, key=lambda name: parse_analysis_file_name(name) or 0))
    if not files:
        return NO_ANALYSIS
    if len(files) == 1:
        # Most records have one result file. If the program can read it and its
        # ``analysis_version`` is a version number, it is the best result. Each other
        # condition goes to the rule of the storage (``best_result``) below.
        try:
            data = read_analysis_file(record_dir / files[0])
        except (OSError, ValueError):  # also JSONDecodeError and UnicodeDecodeError
            data = None
        if data is not None and version_key(data.get("analysis_version")) is not None:
            return _from_result(data, files[0], files, (), False)
    try:
        best = best_result(record_dir)
    except OSError as exc:
        note = f"the analysis result files cannot be read now ({type(exc).__name__})"
        return RecordAnalysis(no_shot_data(note), (), files, (note,), True)
    notes = tuple(result_notes(best))
    transient = any(_cannot_open(f.path) for f in best.unreadable)
    if best.file is None:
        return RecordAnalysis(no_shot_data("; ".join(notes)), (), files, notes, transient)
    return _from_result(best.file.data, best.file.path.name, files, notes, transient)


def _from_result(
    data: Any, name: str, files: tuple[str, ...], notes: tuple[str, ...], transient: bool
) -> RecordAnalysis:
    shot_data = shot_data_from_result(data, name)
    return RecordAnalysis(shot_data, _flag_texts(data, shot_data.flags), files, notes, transient)


AnalysisSig = tuple[tuple[str, int, int, int], ...]


def analysis_signature(record_dir: Path) -> AnalysisSig | None:
    """The names and the file signatures (time, size, file number) of the analysis result
    files of a record folder, sorted. An empty tuple: no result file. None: the folder cannot
    be listed now.

    The index compares the signature with the one of its last read: a new result file (or a
    file that changed, which the format does not permit) makes it read the record again. The
    time and the size come from ``os.stat`` of the file, not from the folder entry: a file
    that got its name with a hard link (section 12.2) can have old data in the folder entry
    on Windows.
    """
    out: list[tuple[str, int, int, int]] = []
    try:
        with os.scandir(record_dir) as entries:
            found = [e.name for e in entries if parse_analysis_file_name(e.name) is not None]
    except OSError:
        return None
    for name in found:
        try:
            st = os.stat(os.path.join(record_dir, name))
        except OSError:
            continue
        out.append((name, st.st_mtime_ns, st.st_size, st.st_ino))
    out.sort()
    return tuple(out)


# ---------------------------------------------------------------- export manifest


def manifest_analysis(analysis: RecordAnalysis) -> dict[str, Any] | None:
    """The object ``analysis`` of a manifest line (data set export, section 6.6): the fields
    of the best result that the data set tools use (shot record format, section 12.10).
    ``None`` for a record without a result that can be read."""
    data = analysis.shot_data
    if data.result is None:
        return None
    return {
        "file": data.file,
        "result": data.result,
        "run": data.run,
        "origin": data.origin,
        "analysis_version": data.analysis_version,
        "cameras_used": None if data.cameras_used is None else list(data.cameras_used),
        "error": data.error,
        "flags": list(data.flags),
        "shot": {
            v.key: {"value": v.value, "status": v.status, "confidence": v.confidence}
            for v in data.values
        },
    }


# ---------------------------------------------------------------- statistics


@dataclass(frozen=True, slots=True)
class KeyStats:
    """The statistics of one shot data key in a set of shot records.

    ``measured`` / ``estimated``: the number of values with that status. ``mean`` and ``sd``
    are of the MEASURED values only, in the unit of the file (m/s, degrees, RPM). ``mean`` is
    None without a measured value. ``sd`` is the sample standard deviation (divisor n - 1):
    None with fewer than 2 measured values.
    """

    key: str
    measured: int = 0
    estimated: int = 0
    mean: float | None = None
    sd: float | None = None


@dataclass(frozen=True, slots=True)
class ShotDataStats:
    """The shot data of a set of records (the shot records only).

    ``results_ok`` + ``results_partial`` + ``results_failed`` + ``results_none`` is the number
    of the shot records. ``results_none``: the shot records without a result that can be
    read. ``one_camera``: the results from one camera only (section 12.8). ``keys``: one
    ``KeyStats`` for each shot data key, in the sequence of the format (section 12.5).
    """

    results_ok: int = 0
    results_partial: int = 0
    results_failed: int = 0
    results_none: int = 0
    one_camera: int = 0
    keys: tuple[KeyStats, ...] = tuple(KeyStats(k) for k in KEY_NAMES)

    def key(self, name: str) -> KeyStats:
        for k in self.keys:
            if k.key == name:
                return k
        raise KeyError(name)


FILE_UNITS: dict[str, tuple[str, int]] = {
    "ball_speed_mps": ("m/s", 2),
    "vla_deg": ("deg", 2),
    "hla_deg": ("deg", 2),
    "club_speed_mps": ("m/s", 2),
    "spin_rate_rpm": ("rpm", 0),
    "spin_axis_deg": ("deg", 2),
}
"""The unit of each shot data key in the files (section 12.5), and the decimal places of a mean
value in the statistics tab and in the report. The statistics keep the units of the files."""

SD_TEXT = "sample standard deviation, divisor n - 1"


def key_title(key: str) -> str:
    """The name of a key with the unit of the file, for example ``Ball speed (m/s)``."""
    return f"{KEY_LABELS[key]} ({FILE_UNITS[key][0]})"


def stat_number(key: str, value: float | None) -> str:
    """A mean value or a standard deviation of a key as text. Empty for None."""
    return "" if value is None else f"{value:.{FILE_UNITS[key][1]}f}"


def mean_and_sd(values: Sequence[float]) -> tuple[float | None, float | None]:
    """The mean (None without a value) and the sample standard deviation with the divisor
    n - 1 (None with fewer than 2 values)."""
    n = len(values)
    if n == 0:
        return None, None
    mean = math.fsum(values) / n
    if n < 2:
        return mean, None
    return mean, math.sqrt(math.fsum((v - mean) ** 2 for v in values) / (n - 1))


def shot_data_stats(shot_records: Iterable[Any]) -> ShotDataStats:
    """The shot data statistics of these shot records (record summaries of the index)."""
    counts = dict.fromkeys(RESULT_WORDS, 0)
    one_camera = 0
    measured: dict[str, list[float]] = {k: [] for k in KEY_NAMES}
    estimated = dict.fromkeys(KEY_NAMES, 0)
    for r in shot_records:
        analysis = analysis_of(r)
        counts[analysis.result_word] += 1
        data = analysis.shot_data
        if data.result is None:
            continue
        if data.one_camera:
            one_camera += 1
        for v in data.values:
            if not v.has_value or v.value is None:
                continue
            if v.status == MEASURED:
                measured[v.key].append(v.value)
            elif v.status == ESTIMATED:
                estimated[v.key] += 1
    keys = []
    for k in KEY_NAMES:
        mean, sd = mean_and_sd(measured[k])
        keys.append(KeyStats(k, len(measured[k]), estimated[k], mean, sd))
    return ShotDataStats(
        counts[RESULT_OK],
        counts[RESULT_PARTIAL],
        counts[RESULT_FAILED],
        counts[RESULT_NONE],
        one_camera,
        tuple(keys),
    )


__all__ = [
    "FILE_UNITS",
    "NOTE_LATER_FORMAT",
    "NO_ANALYSIS",
    "RESULT_WORDS",
    "AnalysisSig",
    "KeyStats",
    "RecordAnalysis",
    "ShotDataStats",
    "analysis_of",
    "analysis_signature",
    "key_title",
    "stat_number",
    "manifest_analysis",
    "mean_and_sd",
    "read_record_analysis",
    "result_notes",
    "shot_data_stats",
    "unreadable_note",
]
