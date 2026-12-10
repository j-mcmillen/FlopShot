"""The analysis result files of a shot record: names and the write rule (shot record format,
sections 12.1 and 12.2).

The analysis makes the JSON object of a result (``flopshot.analysis.result``, Vision 4; the
benchmark has its own until then). This module owns only the file mechanics, so that the live
analysis (V5-T1), the replay tool (V4-T6) and the benchmark (V2-T5) use the same code:

- The first result is ``analysis.json`` with ``run`` 1. A newer result is
  ``analysis_<n>.json`` with ``run`` ``<n>``: the next number that has no file (2, 3, ...).
- The content goes to a temporary file ``<final name>.<id>.tmp`` in the record folder. Then the
  final name is given with an operation that fails if the file exists (``os.link``; if the
  file system has no hard links, an open with the mode ``"x"`` and a copy). If the name exists,
  the content is made again with the next run number. A rename that can replace a file is not
  used.
- No result goes into a ``.partial`` folder (section 12.1). No file is changed or deleted.

The caller holds the session lock (section 12.2: the replay tool and the benchmark) or is the
storage writer of the app that has the session open.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from flopshot.storage import names
from flopshot.storage.fileio import fsync_dir, json_text, write_bytes_durable

FORMAT_ANALYSIS = "flopshot-analysis"
ANALYSIS_FORMAT_VERSION = 1
ORIGINS = ("live", "replay", "benchmark")
"""The values of ``origin`` (shot record format, section 12.3)."""

#: The largest number of names that ``write_analysis_file`` tries (a guard against a loop).
MAX_TRIES = 1000

_NAME_RE = re.compile(r"^analysis(?:_(\d+))?\.json$")


def analysis_file_name(run: int) -> str:
    """``analysis.json`` for run 1, else ``analysis_<run>.json`` (section 12.2)."""
    if isinstance(run, bool) or not isinstance(run, int) or run < 1:
        raise ValueError(f"bad run number {run!r}")
    return names.ANALYSIS_JSON if run == 1 else f"analysis_{run}.json"


def parse_analysis_file_name(name: str) -> int | None:
    """The run number of a result file name, or None if the name is not one.
    ``analysis_1.json`` is not a valid name: run 1 is ``analysis.json``."""
    m = _NAME_RE.match(name)
    if m is None:
        return None
    if m.group(1) is None:
        return 1
    run = int(m.group(1))
    return run if run >= 2 and m.group(1) == str(run) else None


def analysis_files(record_dir: Path) -> list[tuple[int, Path]]:
    """The result files of a record folder, in the sequence of ``run``."""
    out: list[tuple[int, Path]] = []
    folder = Path(record_dir)
    if not folder.is_dir():
        return out
    for entry in folder.iterdir():
        run = parse_analysis_file_name(entry.name)
        if run is not None and entry.is_file():
            out.append((run, entry))
    out.sort(key=lambda item: item[0])
    return out


def next_run(record_dir: Path) -> int:
    """The next run number that has no file: 1 if there is no ``analysis.json``, else the
    first of 2, 3, ... that has no file (section 12.2)."""
    folder = Path(record_dir)
    run = 1
    while (folder / analysis_file_name(run)).exists():
        run += 1
    return run


def _claim(tmp: Path, final: Path, data: bytes) -> bool:
    """Give the final name to the content of ``tmp``. False if ``final`` exists."""
    try:
        os.link(tmp, final)
        return True
    except FileExistsError:
        return False
    except OSError:
        pass  # no hard links on this file system: open with the mode "x"
    try:
        with final.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except FileExistsError:
        return False
    return True


def write_analysis_file(
    record_dir: Path, build: Callable[[int], Mapping[str, Any]]
) -> tuple[int, Path]:
    """Write a new analysis result file into the complete record folder ``record_dir``.

    ``build(run)`` gives the JSON object for the run number (its ``run`` field must be that
    number). Returns the run number and the path. ``ValueError`` for a ``.partial`` folder or
    a folder that is not a shot record; ``OSError`` if the write fails.
    """
    folder = Path(record_dir)
    parsed = names.parse_record_folder(folder.name)
    if parsed is None or parsed.kind != names.SHOT:
        raise ValueError(f"{folder}: not a shot record folder")
    if parsed.partial:
        raise ValueError(f"{folder}: no program writes a result into a .partial folder")
    if not folder.is_dir():
        raise ValueError(f"{folder}: the record folder does not exist")
    run = next_run(folder)
    for _ in range(MAX_TRIES):
        obj = build(run)
        if obj.get("run") != run:
            raise ValueError(f"the result object has run {obj.get('run')!r}, not {run}")
        data = json_text(obj).encode("utf-8")
        final = folder / analysis_file_name(run)
        tmp = folder / f"{final.name}.{uuid.uuid4().hex[:8]}.tmp"
        try:
            write_bytes_durable(tmp, data)
            claimed = _claim(tmp, final, data)
        finally:
            tmp.unlink(missing_ok=True)
        if claimed:
            fsync_dir(folder)
            return run, final
        run += 1
        while (folder / analysis_file_name(run)).exists():
            run += 1
    raise OSError(f"{folder}: no free name for an analysis result after {MAX_TRIES} tries")


def read_analysis_file(path: Path) -> dict[str, Any]:
    """The JSON object of a result file. ``ValueError`` for another format or a later
    ``format_version``."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != FORMAT_ANALYSIS:
        raise ValueError(f"{path}: not a {FORMAT_ANALYSIS} file")
    version = data.get("format_version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ValueError(f"{path}: bad format_version {version!r}")
    if version > ANALYSIS_FORMAT_VERSION:
        raise ValueError(f"{path}: format_version {version} cannot be read by this version")
    return data


__all__ = [
    "ANALYSIS_FORMAT_VERSION",
    "FORMAT_ANALYSIS",
    "MAX_TRIES",
    "ORIGINS",
    "analysis_file_name",
    "analysis_files",
    "next_run",
    "parse_analysis_file_name",
    "read_analysis_file",
    "write_analysis_file",
]
