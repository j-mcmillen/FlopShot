"""The manifest of the shot sets, the index of an output folder and the hash check.

Three hashes (SHA-256) for each session:

- ``spec``: the specification of the session (``build.Job.spec_json``: set, profile, distance,
  scale, seed, name and the plan with all the shot data). The plan uses only exact operations
  (``flopshot.synth.sets.plan``), thus this hash is the same on each platform and does not
  need a render.
- ``pixels``: the pixels of each image (the decoded PNG files): not the PNG bytes. A different
  PNG encoder (another OpenCV or zlib build) does not change it.
- ``files``: all the files of the session folder (relative paths, without the session lock): the
  exact bytes of each file, but for ``truth.json`` its JSON data with each float rounded to
  ``TRUTH_DECIMALS`` decimals (``truth_bytes``). It includes the version of the generator
  (``session.json``, ``shot.json``, ``truth.json``).

Why ``truth.json`` is rounded (issue #396): NumPy calculates its matrix products with OpenBLAS,
and OpenBLAS uses different machine code for each type of processor. The last digits of the
floats of ``truth.json`` are thus not the same on each computer of one platform. The pixels and
the other files are the same. The rounding hides almost all of these differences, but not each
one: a value that is very near a rounding limit ((k + 0.5) x 1e-6) can round to the other side.
Then ``files`` of that session is different on the other type of processor, although ``pixels``
is the same. The section "Make the shot sets" of the README tells how probable this is.

The renderer uses NumPy functions such as ``sin``, ``exp`` and ``sqrt``. NumPy can use other
machine code for them on another platform or processor (for example SIMD code on Linux only).
A difference of one bit can change one grey level. This module cannot prove that the pixels
are the same on Windows and on Linux. Thus the manifest keeps ``pixels`` and ``files`` for each
platform (``platform_key``), with the versions of the generator, NumPy and OpenCV. ``spec``
is the same for all platforms.

The manifest (``manifest.json`` in this package) has the set definitions, the profiles, the
sizes and the hashes. The command ``flopshot-synth sets --write-manifest`` writes it.
The index (``sets.json`` in an output folder) lists the sessions that a run wrote, with the
three hashes and ``bytes``: the exact bytes of all the files (``bytes_digest``). ``--verify``
uses ``bytes`` to find each change of a file after the run, also a change that the rounding
hides. An index entry without ``bytes`` is from a program before issue #396: its ``files`` has
the exact bytes.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from flopshot import __version__
from flopshot.storage.fileio import write_bytes_durable
from flopshot.storage.lock import LOCK_FILE
from flopshot.storage.names import TRUTH_JSON
from flopshot.synth.sets import plan as plans
from flopshot.synth.sets.build import INDEX_FILE, Job, jobs
from flopshot.synth.sets.profiles import PROFILES

MANIFEST_FORMAT = "flopshot-shot-sets"
#: 2: ``files`` has the rounded floats of ``truth.json`` (issue #396). 1: the exact bytes.
MANIFEST_VERSION = 2
#: The decimals of the floats of ``truth.json`` in the hash ``files`` (decision of the owner).
TRUTH_DECIMALS = 6
MANIFEST_PATH = Path(__file__).with_name("manifest.json")


def platform_key() -> str:
    """The platform of the ``pixels`` and ``files`` hashes, for example ``linux-x86_64``."""
    return f"{sys.platform}-{platform.machine().lower() or 'unknown'}"


def environment() -> dict[str, str]:
    return {
        "generator_version": __version__,
        "numpy": np.__version__,
        "opencv": cv2.__version__,
        "python": platform.python_version(),
    }


# ---------------------------------------------------------------- hashes


def canonical(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def spec_digest(job: Job) -> str:
    return hashlib.sha256(canonical(job.spec_json())).hexdigest()


def _files(folder: Path) -> list[tuple[str, Path]]:
    out = []
    for p in Path(folder).rglob("*"):
        if p.is_file() and p.name != LOCK_FILE:
            out.append((p.relative_to(folder).as_posix(), p))
    return sorted(out)


def _rounded(data: Any) -> Any:
    """A copy of JSON data with each float rounded to ``TRUTH_DECIMALS`` decimals, and -0.0 as
    0.0. The other values (also the integers) do not change."""
    if isinstance(data, float):
        return round(data, TRUTH_DECIMALS) + 0.0  # -0.0 + 0.0 is 0.0
    if isinstance(data, dict):
        return {k: _rounded(v) for k, v in data.items()}
    if isinstance(data, list):
        return [_rounded(v) for v in data]
    return data


def truth_bytes(raw: bytes) -> bytes:
    """The bytes that the hash ``files`` uses for a ``truth.json``: its JSON data with rounded
    floats, as canonical JSON. ``ValueError`` for a text that is not valid JSON."""
    return canonical(_rounded(json.loads(raw)))


def _digest(folder: Path, *, exact: bool) -> str:
    h = hashlib.sha256()
    for rel, p in _files(folder):
        data = p.read_bytes()
        if not exact and p.name == TRUTH_JSON:
            try:
                data = truth_bytes(data)
            except ValueError as exc:
                raise ValueError(f"{rel} is not valid JSON ({exc})") from exc
        h.update(rel.encode("utf-8") + b"\0")
        h.update(len(data).to_bytes(8, "little"))
        h.update(data)
    return h.hexdigest()


def files_digest(folder: Path) -> str:
    """The hash ``files``: all the files of a session folder, with their relative paths. The
    exact bytes, but the data with rounded floats for each ``truth.json`` (``truth_bytes``).
    ``ValueError`` with the path for a ``truth.json`` that is not valid JSON."""
    return _digest(folder, exact=False)


def bytes_digest(folder: Path) -> str:
    """The exact bytes of all the files of a session folder, with their relative paths."""
    return _digest(folder, exact=True)


def pixels_digest(folder: Path) -> str:
    """The pixels of all the PNG images of a session folder (decoded), with their paths."""
    h = hashlib.sha256()
    for rel, p in _files(folder):
        if not rel.lower().endswith(".png"):
            continue
        image = cv2.imdecode(np.frombuffer(p.read_bytes(), dtype=np.uint8), cv2.IMREAD_UNCHANGED)
        if image is None:
            raise ValueError(f"{rel}: not a PNG image")
        image = np.ascontiguousarray(image)
        h.update(rel.encode("utf-8") + b"\0")
        h.update(f"{image.shape}{image.dtype.str}".encode())
        h.update(image.tobytes())
    return h.hexdigest()


# ---------------------------------------------------------------- the index of an output folder


def read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: not a JSON object")
    return data


def write_json(path: Path, data: Mapping[str, Any]) -> None:
    """Write the file through a temporary file and a rename (a stop never leaves half a file)."""
    text = json.dumps(data, indent=1, sort_keys=True, allow_nan=False) + "\n"
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    write_bytes_durable(tmp, text.encode("utf-8"))
    os.replace(tmp, path)


def index_entry(job: Job, out: Path, folder: Path, seconds: float | None) -> dict[str, Any]:
    return {
        "size": job.size,
        "profile": job.profile,
        "set": job.set_name,
        "distance_m": job.distance_m,
        "count": job.count,
        "scale": job.scale,
        "name": job.name,
        "folder": Path(folder).relative_to(out).as_posix(),
        "spec": spec_digest(job),
        "pixels": pixels_digest(folder),
        "files": files_digest(folder),
        "bytes": bytes_digest(folder),
        "platform": platform_key(),
        "environment": environment(),
        "seconds": None if seconds is None else round(seconds, 1),
    }


def add_to_index(out: Path, key: str, entry: Mapping[str, Any]) -> None:
    """Add one session to ``<out>/sets.json`` (after each session: a stopped run keeps the
    sessions that are complete)."""
    path = Path(out) / INDEX_FILE
    index = read_json(path) or {"format": "flopshot-shot-sets-index", "sessions": {}}
    index["sessions"][key] = dict(entry)
    write_json(path, index)


# ---------------------------------------------------------------- the manifest


def manifest_base() -> dict[str, Any]:
    """The parts of the manifest that come from the code: the sets, the profiles, the sizes and
    the ``spec`` hash of each session of each size, profile, set and distance."""
    sessions: dict[str, dict[str, Any]] = {}
    for size in plans.SIZES:
        for job in jobs(profiles=list(PROFILES), size=size):
            sessions[job.key] = {"spec": spec_digest(job)}
    return {
        "format": MANIFEST_FORMAT,
        "format_version": MANIFEST_VERSION,
        "distances_m": list(plans.DISTANCES_M),
        "sizes": {s: {"scale": plans.SCALES[s]} for s in plans.SIZES},
        "profiles": {name: p.json() for name, p in PROFILES.items()},
        "sets": {name: d.json() for name, d in plans.SETS.items()},
        "sessions": sessions,
        "platforms": {},
    }


def load_manifest(path: Path = MANIFEST_PATH) -> dict[str, Any]:
    data = read_json(path)
    if data and (
        data.get("format") != MANIFEST_FORMAT or data.get("format_version") != MANIFEST_VERSION
    ):
        raise ValueError(
            f"{path}: not a manifest of format {MANIFEST_FORMAT} {MANIFEST_VERSION} (the file has "
            f"{data.get('format')} {data.get('format_version')})"
        )
    return data


def _make_again(entry: Mapping[str, Any]) -> str:
    """The steps to make a session again: a run does not write a session again when the index
    and the output folder have it."""
    return (
        f"remove the session folder {entry.get('folder')} from the output folder, then do the "
        "same command again (do this for each session with this fault, or use a new output "
        "folder)"
    )


def update_manifest(path: Path, entries: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Write the manifest: the parts from the code, the ``pixels`` and ``files`` hashes that the
    manifest had (for the sessions that are still in it), then the hashes of ``entries`` (index
    entries of this platform). A hash of a different generator version replaces the files
    hashes of all the sessions of that platform (they are then not complete)."""
    old = load_manifest(path)
    new = manifest_base()
    key = platform_key()
    env = environment()
    old_env = (old.get("platforms") or {}).get(key)
    keep_files = old_env is None or old_env.get("generator_version") == env["generator_version"]
    for k, s in (old.get("sessions") or {}).items():
        if k in new["sessions"]:
            for field in ("pixels", "files"):
                values = dict(s.get(field) or {})
                if field == "files" and not keep_files:
                    values.pop(key, None)
                if values:
                    new["sessions"][k][field] = values
    platforms = dict(old.get("platforms") or {})
    for k, e in entries.items():
        if k not in new["sessions"]:
            continue
        if e.get("platform") != key:
            raise ValueError(f"{k}: the hashes are from platform {e.get('platform')}, not {key}")
        if e.get("spec") != new["sessions"][k]["spec"]:
            raise ValueError(f"{k}: the spec hash differs from the code: {_make_again(e)}")
        if "bytes" not in e:
            raise ValueError(
                f"{k}: the index entry is from an older program, its files hash has another "
                f"definition: {_make_again(e)}"
            )
        for field in ("pixels", "files"):
            new["sessions"][k].setdefault(field, {})[key] = e[field]
    if entries:
        platforms[key] = env
    new["platforms"] = platforms
    write_json(path, new)
    return new


# ---------------------------------------------------------------- check


@dataclass(frozen=True, slots=True)
class Check:
    key: str
    ok: bool
    lines: tuple[str, ...]


def _job_of(entry: Mapping[str, Any]) -> Job:
    """The job of an index entry: the same plan as the run that wrote it."""
    size = str(entry["size"])
    count = int(entry["count"])
    base = "full" if size == "custom" else size
    default_count = plans.set_def(str(entry["set"])).counts[base]
    for job in jobs(
        sets=[str(entry["set"])],
        profiles=[str(entry["profile"])],
        distances=[float(entry["distance_m"])],
        size=base,
        count=None if (size != "custom" and count == default_count) else count,
        scale=float(entry["scale"]),
    ):
        if job.name == entry["name"]:
            return job
    raise ValueError(f"no session {entry['name']} in the plan of set {entry['set']}")


def verify(out: Path, manifest: Mapping[str, Any]) -> list[Check]:
    """Check each session of the index of ``out``: the files on the disk against the index, the
    spec against the code and the manifest, and the pixels and files against the manifest of
    this platform."""
    index = read_json(Path(out) / INDEX_FILE)
    entries = index.get("sessions") or {}
    if not entries:
        raise ValueError(f"no index {INDEX_FILE} with sessions in {out}")
    key_p = platform_key()
    env = environment()
    m_sessions = manifest.get("sessions") or {}
    m_env = (manifest.get("platforms") or {}).get(key_p) or {}
    results = []
    for key in sorted(entries):
        e = entries[key]
        lines: list[str] = []
        ok = True
        folder = Path(out) / str(e["folder"])
        if not folder.is_dir():
            results.append(Check(key, False, ("the session folder is not there",)))
            continue
        pixels = pixels_digest(folder)
        spec = spec_digest(_job_of(e))
        # An entry without "bytes" is from an older program: its "files" has the exact bytes.
        if bytes_digest(folder) != e.get("bytes", e.get("files")):
            ok = False
            lines.append("the files changed after the run (index)")
        try:
            files = files_digest(folder)
        except ValueError as exc:
            results.append(Check(key, False, (*lines, f"files: {exc}")))
            continue
        if spec != e.get("spec"):
            ok = False
            lines.append("the code gives another spec than the run (index)")
        m = m_sessions.get(key)
        if m is None and str(e.get("set")) in plans.SPIN_SETS:
            lines.append("a spin set of Vision 8, not in the manifest: no manifest check")
        elif m is None:
            lines.append("not in the manifest (a custom count or scale): no manifest check")
        else:
            if spec != m.get("spec"):
                ok = False
                lines.append("spec: differs from the manifest")
            else:
                lines.append("spec: same as the manifest")
            mp = (m.get("pixels") or {}).get(key_p)
            if mp is None:
                lines.append(f"pixels: the manifest has no hash for {key_p}")
            elif mp == pixels:
                lines.append("pixels: same as the manifest")
            else:
                ok = False
                lines.append(f"pixels: differ from the manifest ({key_p})")
            mf = (m.get("files") or {}).get(key_p)
            if mf is None:
                lines.append(f"files: the manifest has no hash for {key_p}")
            elif m_env.get("generator_version") != env["generator_version"]:
                lines.append(
                    f"files: not compared (generator {env['generator_version']}, manifest "
                    f"{m_env.get('generator_version')})"
                )
            elif mf == files:
                lines.append("files: same as the manifest")
            else:
                ok = False
                lines.append(f"files: differ from the manifest ({key_p})")
        results.append(Check(key, ok, tuple(lines)))
    return results


def entries_of(out: Path, keys: Iterable[str] | None = None) -> dict[str, dict[str, Any]]:
    """The index entries of ``out`` (all, or only ``keys``)."""
    sessions = read_json(Path(out) / INDEX_FILE).get("sessions") or {}
    if keys is None:
        return dict(sessions)
    wanted = set(keys)
    return {k: v for k, v in sessions.items() if k in wanted}
