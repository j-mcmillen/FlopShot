"""The analysis result files of a shot record: names, the write rule, the check of the fields
and the rule for a newer analysis (shot record format, sections 12.1 to 12.8).

The analysis makes the JSON object of a result (``flopshot.analysis.result``, task V4-T6; the
benchmark has its own, ``flopshot.benchmark.resultfile``). This module owns only the file
mechanics, so that the live analysis (V5-T1), the replay tool (V4-T6) and the benchmark (V2-T5)
use the same code:

- The first result is ``analysis.json`` with ``run`` 1. A newer result is
  ``analysis_<n>.json`` with ``run`` ``<n>``: the next number that has no file (2, 3, ...).
- The content goes to a temporary file ``<final name>.<id>.tmp`` in the record folder. Then the
  final name is given with an operation that fails if the file exists (``os.link``; if the
  file system has no hard links, an open with the mode ``"x"`` and a copy). If the name exists,
  the content is made again with the next run number. A rename that can replace a file is not
  used.
- No result goes into a ``.partial`` folder (section 12.1). No file is changed or deleted.

Task V4-T6 (issue #88) adds:

- ``check_analysis_object``: the check of each field of an analysis result object against
  sections 12.3 to 12.8 (also: no number that is not finite, section 3). The replay tool
  checks each object before the write (``write_analysis_file(..., check=True)``).
- ``decide``: the rule for a newer analysis of the replay tool (section 12.2). A record without
  a result gets ``analysis.json``. A record with results gets ``analysis_<n>.json`` only if the
  analysis is newer than each result (``analysis_version``, then ``settings_version``, then
  ``detector_version``, compared as version numbers), or if the caller forces it. The force
  does not apply when a result of a newer analysis or a file of a later ``format_version`` is
  there: an older analysis writes outside the record folder (section 12.2).

The command ``flopshot-opengolfsim-send`` adds:

- ``best_result``: the best shot data of a record (section 12.2, "Which file to read"): the
  result with the highest ``analysis_version``, then the highest ``run``. It only reads.

A caller that writes holds the session lock (section 12.2: the replay tool and the benchmark)
or is the storage writer of the app that has the session open.
"""

from __future__ import annotations

import json
import math
import os
import re
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from flopshot.storage import names
from flopshot.storage.fields import FLASH_KEY
from flopshot.storage.fileio import fsync_dir, json_text, write_bytes_durable

FORMAT_ANALYSIS = "flopshot-analysis"
ANALYSIS_FORMAT_VERSION = 1
ORIGINS = ("live", "replay", "benchmark")
"""The values of ``origin`` (shot record format, section 12.3)."""
ORIGIN_REPLAY = "replay"
"""The ``origin`` of the replay tool ``flopshot-analyse`` (section 12.3)."""

ORIGIN_LIVE = "live"
"""The ``origin`` of the live analysis of the app (section 12.3, ``flopshot.core.analysis``)."""

SHOT_DATA_KEYS = (
    "ball_speed_mps",
    "vla_deg",
    "hla_deg",
    "club_speed_mps",
    "spin_rate_rpm",
    "spin_axis_deg",
)
"""The keys of ``shot`` (section 12.5), in the sequence of the format."""
RADAR_KEYS = ("club_speed_mps", "ball_speed_mps")
"""The keys of ``radar`` (section 12.7)."""
COMPARISON_KEYS = {
    "radar_ball_difference": "ball_speed_mps",
    "radar_club_difference": "club_speed_mps",
}
"""The keys of ``comparison`` and the key of ``shot`` and ``radar`` that each compares (12.7)."""
STATUSES = ("measured", "estimated", "none")
"""The value status (section 12.4)."""
METHODS = (
    "stereo",
    "radius",
    "ball_depth",
    "pattern",
    "model",
    "radar",
    "fusion",
    "curve",
    "last_interval",
)
"""The names of ``method`` that this version knows (section 12.4). A reader that does not know a
name uses the status only: the check accepts any text."""
RESULTS = ("ok", "partial", "failed")
"""The values of ``result`` (section 12.3)."""
PATH_STATUSES = ("ok", "rejected", "none")
PATH_MODELS = ("straight", "bounce")
IMAGE_CHECK_STATES = ("agrees", "off", "not_measured")
"""The values of ``status``, ``model`` and ``image_checks[].state`` of ``ball_path`` (12.6)."""
CLUB_RULES = ("merged", "images", "radar", "disagree", "none")
"""The values of ``rule`` of ``club_speed_sources`` (section 12.7)."""
CLUB_VALUE_KEYS = ("attack_angle_deg", "height_at_impact_mm")
CLUB_CONTACTS = ("solid", "topped")
"""The value objects of ``club`` and the values of its ``contact`` (section 12.7)."""
LEVEL_REFERENCES = ("mat", "spirit_level_adjusted")
"""The values of ``level_reference`` that are not ``null`` (section 12.3)."""
NOT_NEGATIVE_KEYS = ("ball_speed_mps", "club_speed_mps", "spin_rate_rpm")
"""The keys with the sign "0 or more" (section 12.5)."""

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
    record_dir: Path, build: Callable[[int], Mapping[str, Any]], *, check: bool = False
) -> tuple[int, Path]:
    """Write a new analysis result file into the complete record folder ``record_dir``.

    ``build(run)`` gives the JSON object for the run number (its ``run`` field must be that
    number). Returns the run number and the path. ``ValueError`` for a ``.partial`` folder or
    a folder that is not a shot record; ``OSError`` if the write fails.

    ``check``: examine the object with ``check_analysis_object`` before the write. A problem
    gives ``ValueError`` and no file. The replay tool uses it.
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
        if check:
            problems = check_analysis_object(obj)
            if problems:
                raise ValueError(
                    f"{folder}: the result object does not agree with the format: "
                    + "; ".join(problems)
                )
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


class LaterFormatError(ValueError):
    """The file has a later ``format_version`` than this program can read: a newer program
    wrote it."""


def read_analysis_file(path: Path) -> dict[str, Any]:
    """The JSON object of a result file. ``ValueError`` for another format,
    ``LaterFormatError`` (a ``ValueError``) for a later ``format_version``."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != FORMAT_ANALYSIS:
        raise ValueError(f"{path}: not a {FORMAT_ANALYSIS} file")
    version = data.get("format_version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ValueError(f"{path}: bad format_version {version!r}")
    if version > ANALYSIS_FORMAT_VERSION:
        raise LaterFormatError(f"{path}: format_version {version} cannot be read by this version")
    return data


# ---------------------------------------------------------------- the check of the fields

_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$")
_CAMERAS = ("a", "b")


ONE_CAMERA_KEYS = ("ball_speed_mps", "vla_deg", "hla_deg")
"""The ball values that a result from one camera does not give as ``measured`` (section 12.8)."""

ONE_CAMERA_ESTIMATED_SINCE = (0, 4, 0)
"""The first ``analysis_version`` whose result from one camera has no measured ball speed and
no measured vertical launch angle (section 12.8). The rule for the horizontal launch angle
applies to each version."""


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_utc(v: Any) -> bool:
    """A computer time of section 4.2: UTC, ISO 8601 with ``Z``, and a real date and time (not
    ``9999-99-99T99:99:99Z``)."""
    if not isinstance(v, str) or not _UTC_RE.match(v):
        return False
    try:
        datetime.strptime(v[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return False
    return True


def _is_num(v: Any) -> bool:
    """A finite JSON number (a bool is not a number)."""
    if isinstance(v, bool) or not isinstance(v, int | float):
        return False
    return math.isfinite(float(v))


class _Checker:
    """Collects the problems of one object. Each problem names the field with its path."""

    def __init__(self) -> None:
        self.problems: list[str] = []

    def bad(self, where: str, text: str) -> None:
        self.problems.append(f"{where}: {text}")

    def obj(self, data: Any, where: str) -> Mapping[str, Any] | None:
        if not isinstance(data, Mapping):
            self.bad(where, "must be an object")
            return None
        return data

    def has(self, data: Mapping[str, Any], key: str, where: str) -> bool:
        if key not in data:
            self.bad(f"{where}{key}", "missing")
            return False
        return True

    def text(self, data: Mapping[str, Any], key: str, where: str, *, null: bool = False) -> None:
        if not self.has(data, key, where):
            return
        v = data[key]
        if v is None and null:
            return
        if not isinstance(v, str):
            self.bad(f"{where}{key}", "must be text" + (" or null" if null else ""))

    def number(
        self,
        data: Mapping[str, Any],
        key: str,
        where: str,
        *,
        null: bool = False,
        low: float | None = None,
        high: float | None = None,
    ) -> None:
        if not self.has(data, key, where):
            return
        v = data[key]
        if v is None and null:
            return
        if not _is_num(v):
            self.bad(f"{where}{key}", "must be a finite number" + (" or null" if null else ""))
            return
        if low is not None and float(v) < low:
            self.bad(f"{where}{key}", f"must be {low} or more")
        if high is not None and float(v) > high:
            self.bad(f"{where}{key}", f"must be {high} or less")

    def one_of(
        self, data: Mapping[str, Any], key: str, where: str, values: tuple[Any, ...]
    ) -> None:
        if self.has(data, key, where) and data[key] not in values:
            self.bad(f"{where}{key}", f"must be one of {values!r}, not {data[key]!r}")

    def vec3(self, data: Mapping[str, Any], key: str, where: str) -> None:
        if not self.has(data, key, where):
            return
        v = data[key]
        if v is None:
            return
        if not isinstance(v, list) or len(v) != 3 or not all(_is_num(x) for x in v):
            self.bad(f"{where}{key}", "must be a list of 3 finite numbers or null")


def _check_value_object(c: _Checker, v: Any, where: str, key: str, *, radar: bool) -> str:
    """The value object of section 12.4. Returns its status (``"none"`` if not valid)."""
    data = c.obj(v, where)
    if data is None:
        return "none"
    for field in ("value", "uncertainty", "status", "confidence", "method"):
        c.has(data, field, f"{where}.")
    status = data.get("status")
    if status not in STATUSES:
        c.bad(f"{where}.status", f"must be one of {STATUSES!r}, not {status!r}")
        return "none"
    if status == "none":
        for field in ("value", "uncertainty", "confidence", "method"):
            if data.get(field) is not None:
                c.bad(f"{where}.{field}", 'must be null when the status is "none"')
        return status
    c.number(data, "value", f"{where}.", low=0.0 if key in NOT_NEGATIVE_KEYS else None)
    c.number(data, "uncertainty", f"{where}.", null=True, low=0.0)
    if radar:
        if status != "measured":
            c.bad(f"{where}.status", 'a radar value has the status "measured" or "none"')
        if data.get("confidence") is not None:
            c.bad(f"{where}.confidence", "must be null for a radar value")
        if data.get("method") != "radar":
            c.bad(f"{where}.method", 'must be "radar"')
    else:
        c.number(data, "confidence", f"{where}.", low=0.0, high=1.0)
        if not isinstance(data.get("method"), str) or not data.get("method"):
            c.bad(f"{where}.method", 'must be text when the status is not "none"')
    return status


def _check_cameras(c: _Checker, data: Mapping[str, Any]) -> None:
    if c.has(data, "cameras_used", ""):
        used = data["cameras_used"]
        if (
            not isinstance(used, list)
            or any(cam not in _CAMERAS for cam in used)
            or len(set(used)) != len(used)
        ):
            c.bad("cameras_used", 'must be a list of "a" and "b", each one time at most')
    cams = c.obj(data.get("cameras"), "cameras") if c.has(data, "cameras", "") else None
    if cams is None:
        return
    for cam in _CAMERAS:
        one = c.obj(cams.get(cam), f"cameras.{cam}")
        if one is None:
            continue
        where = f"cameras.{cam}."
        if c.has(one, "frames", where):
            frames = one["frames"]
            if not isinstance(frames, list) or not all(_is_int(f) and f >= 0 for f in frames):
                c.bad(f"{where}frames", "must be a list of frame numbers")
        for key in ("ball_images", "club_images"):
            if c.has(one, key, where) and not (_is_int(one[key]) and one[key] >= 0):
                c.bad(f"{where}{key}", "must be a whole number, 0 or more")
        c.text(one, "text", where)


def _check_times(c: _Checker, data: Mapping[str, Any]) -> None:
    times = c.obj(data.get("times"), "times") if c.has(data, "times", "") else None
    if times is None:
        return
    if c.has(times, "flash_us", "times."):
        flash_us = times["flash_us"]
        # A controller time is a value of the esp_timer clock (section 4.2), and this clock
        # starts at 0 (controller link document, section 3): never negative.
        if not isinstance(flash_us, list) or not all(_is_int(t) and t >= 0 for t in flash_us):
            c.bad("times.flash_us", "must be a list of whole numbers, 0 or more (controller us)")
    for key in ("launch_us", "impact_us", "mic_difference_us"):
        c.number(times, key, "times.", null=True)
    c.number(times, "duration_ms", "times.", null=True, low=0.0)
    if c.has(times, "impact_utc", "times."):
        utc = times["impact_utc"]
        if utc is not None and not _is_utc(utc):
            c.bad("times.impact_utc", "must be a UTC time (ISO 8601 with Z) or null")
        # Section 12.6: impact_utc is "the same time" as impact_us, changed to computer time.
        # Without impact_us that time is not known.
        if utc is not None and "impact_us" in times and times["impact_us"] is None:
            c.bad("times.impact_utc", "must be null when times.impact_us is null")


def _check_ball_at_rest(c: _Checker, data: Mapping[str, Any]) -> None:
    rest = (
        c.obj(data.get("ball_at_rest"), "ball_at_rest") if c.has(data, "ball_at_rest", "") else None
    )
    if rest is None:
        return
    where = "ball_at_rest."
    c.vec3(rest, "position_unit_m", where)
    c.vec3(rest, "position_fixture_m", where)
    c.number(rest, "uncertainty_m", where, null=True, low=0.0)
    c.one_of(rest, "status", where, STATUSES)
    if rest.get("status") == "none":
        for key in ("position_unit_m", "position_fixture_m", "uncertainty_m", "method"):
            if rest.get(key) is not None:
                c.bad(f"{where}{key}", 'must be null when the status is "none"')
    elif rest.get("status") in STATUSES:
        c.one_of(rest, "method", where, ("stereo", "radius"))
        if rest.get("position_unit_m") is None:
            c.bad(f"{where}position_unit_m", 'must have a value when the status is not "none"')
    cams = c.obj(rest.get("cameras"), f"{where}cameras") if c.has(rest, "cameras", where) else None
    if cams is None:
        return
    for cam in _CAMERAS:
        if not c.has(cams, cam, f"{where}cameras."):
            continue
        circle = cams[cam]
        if circle is None:
            continue
        circle = c.obj(circle, f"{where}cameras.{cam}")
        if circle is not None:
            for key in ("x", "y", "r"):
                c.number(circle, key, f"{where}cameras.{cam}.")


def _check_ball_path(c: _Checker, data: Mapping[str, Any]) -> None:
    """The optional object ``ball_path`` (section 12.6, issue #627). A file without it is valid."""
    if "ball_path" not in data:
        return
    path = c.obj(data["ball_path"], "ball_path")
    if path is None:
        return
    where = "ball_path."
    c.one_of(path, "status", where, PATH_STATUSES)
    c.text(path, "reason", where, null=True)
    c.one_of(path, "model", where, (*PATH_MODELS, None))
    c.number(path, "bounce_us", where, null=True)
    if path.get("bounce_us") is not None and path.get("model") != "bounce":
        c.bad(f"{where}bounce_us", 'must be null when the model is not "bounce"')
    if not c.has(path, "image_checks", where):
        return
    if not isinstance(path["image_checks"], list):
        c.bad(f"{where}image_checks", "must be a list")
        return
    for i, item in enumerate(path["image_checks"]):
        one = c.obj(item, f"{where}image_checks[{i}]")
        if one is None:
            continue
        at = f"{where}image_checks[{i}]."
        c.one_of(one, "camera", at, _CAMERAS)
        if c.has(one, "frame", at) and not (_is_int(one["frame"]) and one["frame"] >= 0):
            c.bad(f"{at}frame", "must be a whole number, 0 or more")
        if c.has(one, FLASH_KEY, at) and not (one[FLASH_KEY] is None or _is_int(one[FLASH_KEY])):
            c.bad(f"{at}{FLASH_KEY}", "must be a whole number or null")
        for key in ("t_us", "x", "y"):
            c.number(one, key, at)
        c.number(one, "r", at, low=0.0)
        c.one_of(one, "state", at, IMAGE_CHECK_STATES)
        c.number(one, "distance_px", at, null=True, low=0.0)
        c.one_of(one, "used", at, (True, False))


def _check_club_sources(c: _Checker, data: Mapping[str, Any]) -> None:
    """The optional object ``club_speed_sources`` (section 12.7, issue #627). A file without it is
    valid."""
    if "club_speed_sources" not in data:
        return
    sources = c.obj(data["club_speed_sources"], "club_speed_sources")
    if sources is None:
        return
    where = "club_speed_sources."
    c.one_of(sources, "rule", where, CLUB_RULES)
    for key in ("difference", "z"):
        c.number(sources, key, where, null=True)
    for key in ("images", "radar"):
        if not c.has(sources, key, where) or sources[key] is None:
            continue
        one = c.obj(sources[key], f"{where}{key}")
        if one is None:
            continue
        for field in ("value", "uncertainty", "weight"):
            c.number(one, field, f"{where}{key}.", low=0.0)
        c.text(one, "method", f"{where}{key}.")


def _check_club(c: _Checker, data: Mapping[str, Any]) -> None:
    """The optional object ``club`` (section 12.7, issue #689). A file without it is valid."""
    if "club" not in data:
        return
    club = c.obj(data["club"], "club")
    if club is None:
        return
    statuses = {
        key: _check_value_object(c, club[key], f"club.{key}", key, radar=False)
        for key in CLUB_VALUE_KEYS
        if c.has(club, key, "club.")
    }
    c.one_of(club, "contact", "club.", (*CLUB_CONTACTS, None))
    if statuses.get("height_at_impact_mm") == "none" and club.get("contact") is not None:
        c.bad("club.contact", 'must be null when club.height_at_impact_mm has the status "none"')
    if c.has(club, "points", "club.") and not (_is_int(club["points"]) and club["points"] >= 0):
        c.bad("club.points", "must be a whole number, 0 or more")
    c.text(club, "reason", "club.", null=True)


def _check_quality(c: _Checker, data: Mapping[str, Any]) -> None:
    q = c.obj(data.get("quality"), "quality") if c.has(data, "quality", "") else None
    if q is None:
        return
    examined: list[str] | None = None
    if c.has(q, "examined", "quality."):
        if isinstance(q["examined"], list) and all(isinstance(n, str) for n in q["examined"]):
            examined = q["examined"]
        else:
            c.bad("quality.examined", "must be a list of flag names")
    if not c.has(q, "flags", "quality."):
        return
    if not isinstance(q["flags"], list):
        c.bad("quality.flags", "must be a list")
        return
    for i, flag in enumerate(q["flags"]):
        f = c.obj(flag, f"quality.flags[{i}]")
        if f is None:
            continue
        where = f"quality.flags[{i}]."
        c.text(f, "name", where)
        c.text(f, "text", where)
        if c.has(f, "keys", where) and not (
            isinstance(f["keys"], list) and all(k in SHOT_DATA_KEYS for k in f["keys"])
        ):
            c.bad(f"{where}keys", "must be a list of shot data keys")
        if c.has(f, "value", where):
            v = f["value"]
            if not (v is None or isinstance(v, str) or _is_num(v)):
                c.bad(f"{where}value", "must be a finite number, text or null")
        # Section 12.6: a flag in flags applies; a flag that is not in examined was not
        # examined, and its condition is not known. Thus a flag that applies is in examined.
        name = f.get("name")
        if examined is not None and isinstance(name, str) and name not in examined:
            c.bad(f"{where}name", f"{name!r} is not in quality.examined")


def _check_numbers_finite(c: _Checker, v: Any, where: str) -> None:
    """Section 3: a number that is not finite is never in the file."""
    if isinstance(v, float) and not math.isfinite(v):
        c.bad(where or "(object)", "a number that is not finite")
    elif isinstance(v, Mapping):
        for k, x in v.items():
            _check_numbers_finite(c, x, f"{where}.{k}" if where else str(k))
    elif isinstance(v, list | tuple):
        for i, x in enumerate(v):
            _check_numbers_finite(c, x, f"{where}[{i}]")


def check_analysis_object(data: Any) -> list[str]:
    """The problems of an analysis result object against the fields of sections 12.3 to 12.7.
    An empty list: the object agrees with the format. Fields that the format does not know are
    permitted (section 3).

    The relations between fields that the format states are also checked: ``result`` and
    ``error`` against the value status (12.3); a real date and time in ``created_utc`` and
    ``times.impact_utc`` (4.2); ``times.flash_us`` not negative (4.2); ``times.impact_utc``
    only with ``times.impact_us`` (12.6); each flag of ``flags`` in ``examined`` (12.6); a
    ``comparison`` value only when the two values have a status (12.7); no measured
    ``hla_deg`` with one camera in ``cameras_used``, and from ``analysis_version`` 0.4.0 also
    no measured ``ball_speed_mps`` and no measured ``vla_deg`` (12.8)."""
    c = _Checker()
    obj = c.obj(data, "(object)")
    if obj is None:
        return c.problems
    _check_numbers_finite(c, obj, "")
    c.one_of(obj, "format", "", (FORMAT_ANALYSIS,))
    c.one_of(obj, "format_version", "", (ANALYSIS_FORMAT_VERSION,))
    for key in ("record", "run"):
        if c.has(obj, key, "") and not (_is_int(obj[key]) and obj[key] >= 1):
            c.bad(key, "must be a whole number, 1 or more")
    c.text(obj, "session_id", "")
    c.one_of(obj, "origin", "", ORIGINS)
    if c.has(obj, "created_utc", "") and not _is_utc(obj["created_utc"]):
        c.bad("created_utc", "must be a real UTC time (ISO 8601 with Z, section 4.2)")
    app = c.obj(obj.get("app"), "app") if c.has(obj, "app", "") else None
    if app is not None:
        c.text(app, "version", "app.")
        c.text(app, "commit", "app.", null=True)
    for key in ("analysis_version", "settings_version", "detector", "detector_version"):
        c.text(obj, key, "")
    c.text(obj, "calibration_id", "", null=True)
    c.text(obj, "session_calibration_id", "", null=True)
    c.one_of(obj, "level_reference", "", (*LEVEL_REFERENCES, None))
    c.number(obj, "pointing_sigma_deg", "", null=True, low=0.0)
    c.one_of(obj, "result", "", RESULTS)
    c.text(obj, "error", "", null=True)
    _check_cameras(c, obj)
    _check_times(c, obj)
    _check_ball_at_rest(c, obj)
    _check_ball_path(c, obj)
    _check_club_sources(c, obj)
    _check_club(c, obj)

    statuses: dict[str, str] = {}
    shot = c.obj(obj.get("shot"), "shot") if c.has(obj, "shot", "") else None
    if shot is not None:
        for key in SHOT_DATA_KEYS:
            if c.has(shot, key, "shot."):
                statuses[key] = _check_value_object(c, shot[key], f"shot.{key}", key, radar=False)
    radar_statuses: dict[str, str] = {}
    radar = c.obj(obj.get("radar"), "radar") if c.has(obj, "radar", "") else None
    if radar is not None:
        for key in RADAR_KEYS:
            if c.has(radar, key, "radar."):
                radar_statuses[key] = _check_value_object(
                    c, radar[key], f"radar.{key}", key, radar=True
                )
    comp = c.obj(obj.get("comparison"), "comparison") if c.has(obj, "comparison", "") else None
    if comp is not None:
        for name, key in COMPARISON_KEYS.items():
            c.number(comp, name, "comparison.", null=True)
            # Section 12.7: the difference is null if one of the two values has the status
            # "none" (the club difference is "the same calculation").
            none = statuses.get(key) == "none" or radar_statuses.get(key) == "none"
            if none and comp.get(name) is not None:
                c.bad(
                    f"comparison.{name}",
                    f'must be null when shot.{key} or radar.{key} has the status "none"',
                )
    _check_quality(c, obj)

    # Section 12.8: a result from one camera (one camera in cameras_used: the ball positions
    # come from the radius method) has no measured horizontal launch angle. From analysis
    # 0.4.0, it also has no measured ball speed and no measured vertical launch angle. A file
    # of an older analysis stays valid: its version permitted these two values.
    used = obj.get("cameras_used")
    if isinstance(used, list) and len(used) == 1:
        version = version_key(obj.get("analysis_version"))
        # An analysis_version that is not a version number gets the rule of all versions only.
        # A missing part of the number is 0: "0.4" is "0.4.0".
        every = version is not None and (*version, 0, 0)[:3] >= ONE_CAMERA_ESTIMATED_SINCE
        for key in ONE_CAMERA_KEYS if every else ("hla_deg",):
            if statuses.get(key) != "measured":
                continue
            text = 'must not be "measured" when cameras_used has one camera'
            if key != "hla_deg":
                text += (
                    f" (analysis_version {'.'.join(map(str, ONE_CAMERA_ESTIMATED_SINCE))} or later)"
                )
            c.bad(f"shot.{key}.status", text)

    # The relations of section 12.3: result, error and the status of the values.
    word = obj.get("result")
    if len(statuses) == len(SHOT_DATA_KEYS) and word in RESULTS:
        ok = statuses["ball_speed_mps"] == "measured" and statuses["vla_deg"] == "measured"
        some = any(s != "none" for s in statuses.values())
        expected = "ok" if ok else ("partial" if some else "failed")
        if word != expected:
            c.bad("result", f"is {word!r}, but the values give {expected!r}")
    if word == "failed" and not (isinstance(obj.get("error"), str) and obj["error"].strip()):
        c.bad("error", 'must tell why the result is "failed"')
    if word in ("ok", "partial") and obj.get("error") is not None:
        c.bad("error", 'must be null when the result is not "failed"')
    return c.problems


# ---------------------------------------------------------------- the rule for a newer analysis


def version_key(text: Any) -> tuple[int, ...] | None:
    """``MAJOR.MINOR.PATCH`` (or any number of parts) as a tuple of numbers, for a comparison
    as version numbers (section 12.2). ``None`` if the text is not a version number, also for a
    part with more digits than Python can change into a number."""
    if not isinstance(text, str) or not re.fullmatch(r"\d+(\.\d+)*", text.strip()):
        return None
    try:
        return tuple(int(p) for p in text.strip().split("."))
    except ValueError:  # more than 4300 digits in one part
        return None


VERSION_FIELDS = ("analysis_version", "settings_version", "detector_version")
"""The version fields that the rule for a newer analysis compares, in this sequence."""


def analysis_key(versions: Mapping[str, Any]) -> tuple[tuple[int, ...], ...] | None:
    """The key of the rule for a newer analysis: ``analysis_version``, then
    ``settings_version``, then ``detector_version``, each as a version number. ``None`` if one
    of them is not a version number."""
    keys = [version_key(versions.get(f)) for f in VERSION_FIELDS]
    if any(k is None for k in keys):
        return None
    return tuple(k for k in keys if k is not None)


@dataclass(frozen=True, slots=True)
class ResultFile:
    """One analysis result file of a record folder, after one read."""

    run: int
    path: Path
    data: dict[str, Any] | None
    #: The error of the read, or of the check of the caller of ``best_result``. Else None.
    error: Exception | None = None

    @property
    def problem(self) -> str:
        """Why the file cannot be read or used, else empty."""
        return "" if self.error is None else str(self.error)

    @property
    def later_format(self) -> bool:
        """True if the file has a later ``format_version`` than this program can read."""
        return isinstance(self.error, LaterFormatError)


def result_files(record_dir: Path, file_names: Iterable[str] | None = None) -> list[ResultFile]:
    """The result files of a record folder, each read one time, in the sequence of ``run``.

    The content of a file never raises: the error is in ``ResultFile.error``. ``file_names``:
    the names of the result files, if the caller listed the folder already."""
    folder = Path(record_dir)
    if file_names is None:
        files = analysis_files(folder)
    else:
        runs = ((parse_analysis_file_name(name), folder / name) for name in file_names)
        files = sorted((run, path) for run, path in runs if run is not None)
    out: list[ResultFile] = []
    for run, path in files:
        try:
            out.append(ResultFile(run, path, read_analysis_file(path)))
        except Exception as exc:  # also RecursionError: a very deep JSON text
            out.append(ResultFile(run, path, None, exc))
    return out


NEW = "new"
"""The record has no result file: the analysis writes ``analysis.json``."""
NEWER = "newer"
"""The analysis is newer than each result of the record: it writes ``analysis_<n>.json``."""
FORCED = "forced"
"""The caller asked for a new result (``--force``)."""
UP_TO_DATE = "up_to_date"
"""A result of the same versions exists: no new file."""
OLDER = "older"
"""A result of a newer analysis exists: an older analysis writes no file into the record folder
(section 12.2)."""
NOT_KNOWN = "not_known"
"""A result file has a version that is not a version number, or the versions of this analysis
are not version numbers: the rule cannot compare. No new file without ``--force``."""
LATER_FORMAT = "later_format"
"""A result file has a later ``format_version`` than this program can read: a newer program
wrote it (section 12.2: the reader "tells the user that a newer result exists"). No new file,
also with ``--force``: this program can be an older analysis, and an older analysis writes
outside the record folder (section 12.2)."""


@dataclass(frozen=True, slots=True)
class Decision:
    """What the rule for a newer analysis decides for one record."""

    action: str
    #: The result that decided it: the newest result for ``UP_TO_DATE``, ``OLDER`` and
    #: ``NEWER``; the file that cannot be compared for ``NOT_KNOWN`` and ``LATER_FORMAT``;
    #: for ``FORCED``, the file of the decision that the force changed. Else None.
    file: ResultFile | None = None
    #: The files that cannot be read (damaged), for a note to the user.
    unreadable: tuple[ResultFile, ...] = ()

    @property
    def write(self) -> bool:
        return self.action in (NEW, NEWER, FORCED)


def decide(record_dir: Path, versions: Mapping[str, Any], *, force: bool = False) -> Decision:
    """The rule for a newer analysis of the replay tool (section 12.2; issue #88).

    - No result file: ``NEW`` (``analysis.json``).
    - A file with a later ``format_version``: ``LATER_FORMAT`` (no file, also with ``force``).
    - The key of ``versions`` (``analysis_key``) is compared with the key of each result that
      can be read. A result with a larger key: ``OLDER`` (an older analysis writes outside the
      record folder; no file, also with ``force``). Else a key that is not a version number:
      ``NOT_KNOWN``. Else a result with the same key: ``UP_TO_DATE``. Else ``NEWER``.
    - ``force`` changes only ``UP_TO_DATE`` and ``NOT_KNOWN`` to ``FORCED`` (a new file with
      the next number).
    - A damaged file (not JSON, another format) does not count; the decision lists it.

    The origin of a result does not count: a live result and a benchmark result of the same
    versions are the same analysis.
    """
    files = result_files(record_dir)
    readable = [f for f in files if f.data is not None]
    unreadable = tuple(f for f in files if f.data is None and not f.later_format)
    if not files:
        return Decision(NEW)
    later = [f for f in files if f.later_format]
    if later:
        return Decision(LATER_FORMAT, later[-1], unreadable)
    mine = analysis_key(versions)
    best: ResultFile | None = None
    best_key: tuple[tuple[int, ...], ...] | None = None
    unknown: ResultFile | None = None
    for f in readable:
        assert f.data is not None
        key = analysis_key(f.data)
        if key is None:
            # A result of the empty analysis of the benchmark or of an unknown program has
            # an empty version: it is older than a real analysis. Other text is not known.
            if any(str(f.data.get(k, "") or "") for k in VERSION_FIELDS):
                unknown = f
            continue
        if best_key is None or key >= best_key:
            best, best_key = f, key
    if mine is not None and best_key is not None and best_key > mine:
        return Decision(OLDER, best, unreadable)
    if mine is None or unknown is not None:
        action, file = NOT_KNOWN, unknown
    elif best_key is None:
        # Only damaged files or results without versions: the record has files, thus the new
        # result is analysis_<n>.json.
        action, file = NEWER, None
    elif best_key == mine:
        action, file = UP_TO_DATE, best
    else:
        action, file = NEWER, best
    if force and action in (UP_TO_DATE, NOT_KNOWN):
        action = FORCED
    return Decision(action, file, unreadable)


@dataclass(frozen=True, slots=True)
class BestResult:
    """The best shot data of a record (section 12.2, ``best_result``) and the files that do
    not count. Each ``ResultFile`` that cannot be read or used has its ``error``."""

    #: The first file of ``candidates`` that the caller can use. None if no file counts.
    file: ResultFile | None
    #: The files that can be read and compared, the best file first: the highest
    #: ``analysis_version``, then the highest ``run``.
    candidates: tuple[ResultFile, ...] = ()
    #: The candidates that the check of the caller refused, before ``file`` in the sequence.
    unusable: tuple[ResultFile, ...] = ()
    #: The files that cannot be read (damaged, or in use by a different program).
    unreadable: tuple[ResultFile, ...] = ()
    #: The files of a later ``format_version`` than this program can read: a newer result
    #: can exist (section 12.2: the reader "tells the user that a newer result exists").
    later_format: tuple[ResultFile, ...] = ()
    #: The files whose ``analysis_version`` is not a version number (for example the empty
    #: analysis of the benchmark): the rule cannot compare them.
    no_version: tuple[ResultFile, ...] = ()


def best_result(
    record_dir: Path,
    check: Callable[[ResultFile], object] | None = None,
    *,
    file_names: Iterable[str] | None = None,
) -> BestResult:
    """The best shot data of the record (section 12.2, table "Which file to read"): "the
    analysis result with the highest ``analysis_version`` (compared as version numbers), then
    the highest ``run``". The index, the comparison report and ``flopshot-opengolfsim-send``
    use this function. It reads each file one time.

    - A file that cannot be read, a file of a later ``format_version`` and a file whose
      ``analysis_version`` is not a version number do not count. ``BestResult`` lists them, so
      that the caller can tell the user. A file that is not there any more (removed after the
      folder was listed) is not in the result.
    - ``check``: the check of the caller. It gets the candidates, the best file first. An
      exception tells that the caller cannot use the file: then the next candidate counts, and
      ``unusable`` has the refused file with the exception as its ``error``.
    - Only ``analysis_version`` and ``run`` count, as section 12.2 says. ``decide`` (the rule
      for a newer analysis of the replay tool) compares also ``settings_version`` and
      ``detector_version``; this function does not change it.
    - ``file_names``: as for ``result_files``.
    """
    unreadable: list[ResultFile] = []
    later_format: list[ResultFile] = []
    no_version: list[ResultFile] = []
    ranked: list[tuple[tuple[tuple[int, ...], int], ResultFile]] = []
    for f in result_files(record_dir, file_names):
        if f.data is None:
            if not isinstance(f.error, FileNotFoundError):
                (later_format if f.later_format else unreadable).append(f)
            continue
        version = version_key(f.data.get("analysis_version"))
        if version is None:
            no_version.append(f)
        else:
            ranked.append(((version, f.run), f))
    ranked.sort(key=lambda item: item[0], reverse=True)
    candidates = tuple(f for _, f in ranked)
    best: ResultFile | None = None
    unusable: list[ResultFile] = []
    for f in candidates:
        try:
            if check is not None:
                check(f)
        except Exception as exc:  # the check of the caller tells: the next file
            unusable.append(replace(f, error=exc))
            continue
        best = f
        break
    return BestResult(
        best,
        candidates,
        tuple(unusable),
        tuple(unreadable),
        tuple(later_format),
        tuple(no_version),
    )


__all__ = [
    "ANALYSIS_FORMAT_VERSION",
    "FORCED",
    "FORMAT_ANALYSIS",
    "LATER_FORMAT",
    "LEVEL_REFERENCES",
    "MAX_TRIES",
    "METHODS",
    "NEW",
    "NEWER",
    "NOT_KNOWN",
    "NOT_NEGATIVE_KEYS",
    "OLDER",
    "ORIGINS",
    "ORIGIN_REPLAY",
    "RADAR_KEYS",
    "RESULTS",
    "SHOT_DATA_KEYS",
    "STATUSES",
    "UP_TO_DATE",
    "VERSION_FIELDS",
    "BestResult",
    "Decision",
    "LaterFormatError",
    "ResultFile",
    "analysis_key",
    "best_result",
    "check_analysis_object",
    "decide",
    "result_files",
    "version_key",
    "analysis_file_name",
    "analysis_files",
    "next_run",
    "parse_analysis_file_name",
    "read_analysis_file",
    "write_analysis_file",
]
