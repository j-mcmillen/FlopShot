"""The index of the data root: the sessions and a summary of each finished record.

The index reads only session.json, shot.json / missed.json, labels.json, reference.json, the
analysis result files and annotations.json of a shot record (never the images or the radar data;
the reader of annotations.json only tests that the image files are there), so that the first read
of a large data root stays short. It caches each session; ``refresh`` reads one session again
and parses only the records whose files changed (a new record, a labels.json or a reference.json
that the app or the editor rewrote, or a new analysis result file). It never writes a file.

The cost of the read (``tests/bench_dataset_index.py``, 50 sessions of 500 records = 25 000
records, one read thread; measured on one Linux computer; not measured on Windows):

- The first read: 3.3 s without analysis result files, 5.7 s when each shot record has one
  result file. Thus the shot data makes the first read approximately 2 times longer. The cost
  is one more small JSON file for each shot record (approximately 90 microseconds).
- A ``refresh`` of a session of 500 records that did not change: 13 ms without result files,
  16 ms with them. The shot data adds one ``scandir`` and one ``stat`` for each shot record.

Shot data (shot record format, sections 12.2 and 12.10; ``flopshot.dataset.analysis_index``):

- Each shot record carries the best analysis result of its folder (``RecordSummary.analysis``).
  A record without a result file is normal. A missed-shot record has no result.
- A result file that cannot be read does not skip the record: the record has no shot data and
  ``analysis.notes`` gives the reason.
- A result can arrive after the record: the live analysis writes ``analysis.json`` after the
  record folder is complete, and the replay tool adds ``analysis_<n>.json`` later. The cache
  keeps the names and the file signatures of the result files of each shot record. ``refresh``
  lists each shot record folder again and reads the record again if they changed.

Rules (shot record format, sections 3 and 4):

- A ``.partial`` record folder is never read; it is only counted.
- A damaged record (a main JSON file or labels.json that is missing, not JSON, or of another
  format) is skipped and listed in ``problems``. One damaged record never stops the index.
- A session folder with a damaged or missing session.json is still listed if its name is a
  session folder name and it has a ``records`` folder: the name and the start time then come
  from the folder name (and a problem is listed).
- ``is_running``: the session lock (``session.lock``) is held, by another app or by the
  running session of this app. The index tests the lock only if the file exists, so it
  never makes a file in a session.
- ``synthetic``: session.json has the synthetic mark (shot record format, section 6.1). The
  session and each of its records carry it, so that the statistics keep synthetic sessions
  apart from real sessions. A session without the field (an older session) is real.

Image labels (shot record format, section 5.9.9, change 3): each shot record with
``annotations.json`` carries a small summary (``RecordSummary.image_labels``,
``flopshot.dataset.annotation_index``): the state of each frame for each kind and the number
of current items of each source. The review queue uses it. A damaged file does not skip the
record: ``image_labels.error`` gives the reason. The cache keeps the file signature of
annotations.json, so ``refresh`` reads the record again after a change of the image labels.

Reference data (shot record format, section 5.10): each record, also a missed-shot record, carries
the content of its reference.json without the history (``RecordSummary.reference``,
``flopshot.dataset.reference_index``). A file that cannot be read does not skip the record:
``reference.error`` gives the reason. The cache keeps the file signature of reference.json. A file
that is in use at the time of the read is read again at the next read, as a result file.

``Filter`` and ``apply`` select records for the shot browser and the export.
"""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

from flopshot.core.checks import is_real_shot
from flopshot.dataset.analysis_index import (
    NO_ANALYSIS,
    AnalysisSig,
    RecordAnalysis,
    analysis_signature,
    read_record_analysis,
)
from flopshot.dataset.annotation_index import (
    NO_IMAGE_LABELS,
    ImageLabelSummary,
    read_summary,
)
from flopshot.dataset.reference_index import (
    NO_REFERENCE,
    RecordReference,
    read_record_reference,
    reference_of,
)
from flopshot.dataset.shotdata import ShotData
from flopshot.storage import names
from flopshot.storage.fileio import FormatTexts, is_plain_utf8, read_format_json
from flopshot.storage.labels import CHANGE_SOURCES
from flopshot.storage.lock import LOCK_FILE, SessionInUseError, SessionLock
from flopshot.storage.model import (
    FORMAT_LABELS,
    FORMAT_RECORD,
    FORMAT_SESSION,
    newest_version,
    synthetic_mark,
)
from flopshot.storage.reference import NO_READING, REFERENCE_FILE

RecordKind = Literal["shot", "missed"]

_SESSION_FOLDER_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(\d{6})_(.+)$")
#: The history sources that undo can revert (storage labels.CHANGE_SOURCES: the user, and the
#: automatic false-trigger report of the tee watcher, source "auto").
_USER_SOURCES = CHANGE_SOURCES


# ---------------------------------------------------------------- summaries


@dataclass(frozen=True, slots=True)
class RecordSummary:
    """One finished record, as the browser list and the statistics need it.

    ``verdict``: ``checks.verdict`` of a shot ("pass" / "fail"), None for a missed-shot record.
    ``failed_checks``: the names of all checks that did not pass (required or not).
    ``real_shot``: ``core.checks.is_real_shot`` (false for a missed-shot record).
    ``status_a`` / ``status_b``: ``cameras.<x>.status`` of a shot (None for a missed record).

    Additional fields (after the contract fields): ``missed_status`` (``status`` of
    missed.json), ``can_undo`` (labels.json has a change of the user, or the automatic
    false-trigger report of the tee watcher, that undo can revert),
    ``session_id``, ``synthetic`` (the record is in a synthetic session), ``analysis`` (the
    best analysis result of a shot record and the names of its result files; ``NO_ANALYSIS``
    for a record without a result file and for a missed-shot record).
    """

    session_folder: Path
    session_name: str
    session_start_utc: str
    number: int
    kind: RecordKind
    folder: Path
    created_utc: str
    verdict: str | None
    failed_checks: tuple[str, ...]
    trigger: str | None
    club: str | None
    ball: str | None
    player: str | None
    note: str | None
    false_trigger: bool
    bad_capture: bool
    real_shot: bool
    status_a: str | None
    status_b: str | None
    missed_status: str | None = None
    can_undo: bool = False
    session_id: str = ""
    synthetic: bool = False
    analysis: RecordAnalysis = NO_ANALYSIS
    #: The summary of annotations.json (``annotation_index``); ``NO_IMAGE_LABELS`` without it.
    image_labels: ImageLabelSummary = NO_IMAGE_LABELS
    #: The reference data of reference.json (``reference_index``); ``NO_REFERENCE`` without it.
    reference: RecordReference = NO_REFERENCE

    @property
    def shot_data(self) -> ShotData:
        """The shot data of the best analysis result (``result`` None: no result)."""
        return self.analysis.shot_data

    @property
    def key(self) -> tuple[str, int, str]:
        """An identity of the record: (session folder, number, kind)."""
        return (folder_key(self.session_folder), self.number, self.kind)

    @property
    def verdict_or_missed(self) -> str | None:
        """ "pass", "fail" or "missed" (the values of ``Filter.verdicts``)."""
        return names.MISSED if self.kind == names.MISSED else self.verdict


@dataclass(frozen=True, slots=True)
class SessionSummary:
    """One session of the data root.

    ``records``: the finished record folders, also the damaged ones (the ``.partial``
    folders are in ``partial``).
    ``end_utc``: None if the session did not end, or if it is running now.
    Additional fields: ``partial``, ``problems`` (damaged records and a damaged session.json,
    known after the records of the session were read), ``session_id``, ``synthetic`` (the
    synthetic mark of session.json, shot record format section 6.1).
    """

    folder: Path
    name: str
    start_utc: str
    end_utc: str | None
    records: int
    is_running: bool
    partial: int = 0
    problems: int = 0
    session_id: str = ""
    synthetic: bool = False


@dataclass(frozen=True, slots=True)
class IndexProblem:
    """A file that the index could not read. ``path``: the record or session folder."""

    path: Path
    text: str


# ---------------------------------------------------------------- helpers


def folder_key(path: Path) -> str:
    """A key that compares two paths of the same folder as equal (Windows: no case)."""
    return os.path.normcase(os.path.abspath(path))


def same_folder(a: Path, b: Path) -> bool:
    return folder_key(a) == folder_key(b)


def is_session_folder_name(name: str) -> bool:
    """True for the name of a session folder (``<date>_<time>_<name>``)."""
    return _SESSION_FOLDER_RE.match(name) is not None


class _Damaged(Exception):
    pass


class _Transient(_Damaged):
    """The file exists but cannot be read now (Windows: a sharing violation, a pending delete,
    a backup or antivirus program). Not cached: the index reads the record again."""


_TEXTS = FormatTexts(
    not_json="{where} is not valid JSON",
    not_object="{where} is not a JSON object",
    bad_version="{where}: format_version {found!r} cannot be read",
)


def _load_json(path: Path, expected: str) -> dict[str, Any]:
    """The JSON object of a file of the format ``expected``; ``_Damaged`` if it is not usable."""
    return _load_with_bytes(path, expected)[0]


def _load_with_bytes(path: Path, expected: str) -> tuple[dict[str, Any], bytes]:
    """``_load_json``, and the bytes of the file."""
    try:
        raw = path.read_bytes()
        data = read_format_json(
            path,
            expected,
            newest_version(expected),
            error=_Damaged,
            texts=_TEXTS,
            where=path.name,
            detect_encoding=True,
            raw=raw,
        )
        return data, raw
    except FileNotFoundError as exc:
        raise _Damaged(f"{path.name} is missing") from exc
    except OSError as exc:
        raise _Transient(f"{path.name} cannot be read now: {exc}") from exc


def _text(v: Any) -> str | None:
    return None if v is None else str(v)


def _mapping(v: Any) -> Mapping[str, Any]:
    return v if isinstance(v, dict) else {}  # JSON objects are dicts (faster than Mapping)


def failed_check_names(checks: Mapping[str, Any]) -> tuple[str, ...]:
    """The names of the checks of a ``checks`` object that did not pass, in their order."""
    results = checks.get("results")
    if not isinstance(results, list):
        return ()
    out: list[str] = []
    for r in results:
        if isinstance(r, Mapping) and r.get("pass") is not True and isinstance(r.get("name"), str):
            out.append(r["name"])
    return tuple(out)


@dataclass(frozen=True, slots=True)
class _SessionMeta:
    folder: Path
    name: str
    start_utc: str
    end_utc: str | None
    session_id: str
    problem: str | None
    synthetic: bool = False


def _start_from_folder_name(folder: Path) -> str:
    m = _SESSION_FOLDER_RE.match(folder.name)
    if m is None:
        return ""
    try:
        local = datetime.strptime(f"{m.group(1)}_{m.group(2)}", "%Y-%m-%d_%H%M%S").astimezone()
    except ValueError:
        return ""
    return local.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _read_session_meta(folder: Path) -> _SessionMeta | None:
    """session.json of a folder; None if the folder is not a session folder."""
    path = folder / names.SESSION_JSON
    try:
        data = _load_json(path, FORMAT_SESSION)
        return _SessionMeta(
            folder,
            str(data.get("name") or ""),
            str(data.get("start_utc") or ""),
            _text(data.get("end_utc")),
            str(data.get("session_id") or ""),
            None,
            synthetic_mark(data) is not None,
        )
    except _Damaged as exc:
        m = _SESSION_FOLDER_RE.match(folder.name)
        if m is None or not (folder / names.RECORDS_DIR).is_dir():
            return None
        return _SessionMeta(folder, m.group(3), _start_from_folder_name(folder), None, "", str(exc))


def _lock_held(folder: Path) -> bool:
    """True if another holder has the session lock (another app, or this app's session).

    Only an existing ``session.lock`` is tested: the app makes the file when it opens the
    session, and the index must not make files. The test takes the lock for a moment.
    """
    if not (folder / LOCK_FILE).is_file():
        return False
    try:
        lock = SessionLock.acquire(folder)
    except SessionInUseError:
        return True
    except OSError:
        return False  # cannot open the file (read-only share): nobody writes there either
    lock.release()
    return False


def _stat_sig(path: Path) -> tuple[int, int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size, st.st_ino)


def _summarise(
    meta: _SessionMeta,
    folder: Path,
    number: int,
    kind: str,
    result_names: Sequence[str] | None = None,
    has_reference: bool = True,
) -> RecordSummary:
    """The summary of one record. ``result_names``: the names of the analysis result files
    of the folder, if the caller listed it (empty: the record has no result). None: the
    function lists the folder. ``has_reference`` False: the caller knows that the record has no
    reference.json."""
    main_name = names.SHOT_JSON if kind == names.SHOT else names.MISSED_JSON
    main_path = folder / main_name
    data, raw = _load_with_bytes(main_path, FORMAT_RECORD)
    if data.get("kind") != kind:
        raise _Damaged(f"{main_name}: kind is {data.get('kind')!r}, not {kind!r}")
    labels_path = folder / names.LABELS_JSON
    labels = _load_json(labels_path, FORMAT_LABELS)
    reports = _mapping(labels.get("reports"))
    history = labels.get("history")
    can_undo = isinstance(history, list) and any(
        isinstance(h, dict) and h.get("source") in _USER_SOURCES for h in history
    )
    common: dict[str, Any] = {
        "session_folder": meta.folder,
        "session_name": meta.name,
        "session_start_utc": meta.start_utc,
        "number": number,
        "kind": kind,
        "folder": folder,
        "created_utc": str(data.get("created_utc") or ""),
        "club": _text(labels.get("club")),
        "ball": _text(labels.get("ball")),
        "player": _text(labels.get("player")),
        "note": _text(labels.get("note")),
        "false_trigger": reports.get("false_trigger") is True,
        "bad_capture": reports.get("bad_capture") is True,
        "can_undo": can_undo,
        "session_id": meta.session_id,
        "synthetic": meta.synthetic,
        "reference": read_record_reference(folder) if has_reference else NO_REFERENCE,
    }
    if kind == names.SHOT:
        checks = _mapping(data.get("checks"))
        cams = _mapping(data.get("cameras"))
        return RecordSummary(
            **common,
            verdict=_text(checks.get("verdict")),
            failed_checks=failed_check_names(checks),
            trigger=_text(data.get("trigger")),
            real_shot=is_real_shot(checks),
            status_a=_text(_mapping(cams.get("a")).get("status")),
            status_b=_text(_mapping(cams.get("b")).get("status")),
            analysis=read_record_analysis(folder, result_names),
            image_labels=read_summary(folder, data if is_plain_utf8(raw) else None),
        )
    return RecordSummary(
        **common,
        verdict=None,
        failed_checks=(),
        trigger=None,
        real_shot=False,
        status_a=None,
        status_b=None,
        missed_status=_text(data.get("status")),
    )


# ---------------------------------------------------------------- the index


_Sig = tuple[int, int, int] | None

#: Records to read before the index uses its read threads (if it has more than one).
PARALLEL_MIN = 64


@dataclass(slots=True)
class _CachedRecord:
    summary: RecordSummary | None  # None: damaged
    main_sig: _Sig
    labels_sig: _Sig
    problem: str | None = None
    #: The result files of a shot record at the read (``analysis_signature``). Empty for a
    #: missed-shot record: it has no result.
    analysis_sig: AnalysisSig | None = ()
    #: annotations.json of a shot record at the read (None: no file).
    annotations_sig: _Sig = None
    reference_sig: _Sig = None  # reference.json at the read (None: no file)
    transient: bool = False  # not read now; no signatures, so the next read tries again


@dataclass(slots=True)
class _CachedSession:
    meta: _SessionMeta
    session_sig: _Sig
    records: dict[str, _CachedRecord] = field(default_factory=dict)  # folder name -> record
    partial: int = 0
    loaded: bool = False
    transient: bool = False  # a record could not be read now: read the session again


class DataIndex:
    """The sessions of one data root and the summaries of their records (see module text).

    Thread-safe: one lock protects the cache. The methods read files; call them from a
    worker thread if the data root is large.
    """

    def __init__(self, root: Path, *, read_threads: int = 1) -> None:
        """``read_threads`` > 1: read the records of a session in parallel threads. On a
        fast Linux disk (2 cores) this is a little slower than one thread; on a slow disk
        (antivirus, network) 4 threads are approximately 4 times faster. The shot browser
        uses 4. Measure on Windows with tests/bench_dataset_index.py."""
        self.root = Path(root)
        self.read_threads = max(1, int(read_threads))
        self._lock = threading.RLock()
        self._sessions: dict[str, _CachedSession] = {}

    # ------------------------------------------------------------ sessions

    def sessions(self) -> list[SessionSummary]:
        """All sessions of the data root, oldest first. Reads session.json files that changed
        and lists the record folders; it does not read the records."""
        found: list[SessionSummary] = []
        try:
            entries = sorted(p for p in self.root.iterdir() if p.is_dir())
        except OSError:
            entries = []
        with self._lock:
            seen: set[str] = set()
            for folder in entries:
                cached = self._session(folder)
                if cached is None:
                    continue
                seen.add(folder_key(folder))
                found.append(self._summary(cached))
            for key in list(self._sessions):
                if key not in seen:
                    del self._sessions[key]
        found.sort(key=lambda s: (s.start_utc, s.folder.name))
        return found

    def session(self, folder: Path) -> SessionSummary | None:
        """The summary of one session folder (None if it is not a session)."""
        with self._lock:
            cached = self._session(Path(folder))
            return None if cached is None else self._summary(cached)

    def _summary(self, cached: _CachedSession) -> SessionSummary:
        folder = cached.meta.folder
        running = _lock_held(folder)
        if cached.loaded:
            n_records, partial = len(cached.records), cached.partial
        else:
            n_records, partial = _count_record_folders(folder)
        problems = sum(1 for r in cached.records.values() if r.summary is None)
        problems += 1 if cached.meta.problem else 0
        return SessionSummary(
            folder=folder,
            name=cached.meta.name,
            start_utc=cached.meta.start_utc,
            end_utc=None if running else cached.meta.end_utc,
            records=n_records,
            is_running=running,
            partial=partial,
            problems=problems,
            session_id=cached.meta.session_id,
            synthetic=cached.meta.synthetic,
        )

    def _session(self, folder: Path) -> _CachedSession | None:
        """The cache entry of a session folder; session.json is read again if it changed."""
        key = folder_key(folder)
        sig = _stat_sig(folder / names.SESSION_JSON)
        cached = self._sessions.get(key)
        if cached is not None and cached.session_sig == sig:
            return cached
        meta = _read_session_meta(folder)
        if meta is None:
            self._sessions.pop(key, None)
            return None
        if cached is None:
            cached = _CachedSession(meta, sig)
            self._sessions[key] = cached
        else:
            cached.meta, cached.session_sig = meta, sig
            # The session data changed (name, end): the summaries carry it.
            for rec in cached.records.values():
                rec.summary = None if rec.summary is None else _with_meta(rec.summary, meta)
        return cached

    # ------------------------------------------------------------ records

    def records(self, sessions: Iterable[Path]) -> list[RecordSummary]:
        """The finished, readable records of these sessions, by session start and number.

        A session that the index has not read yet is read now (also a session with a record
        that could not be read now, for example a file that another program has open); the
        others come from the cache (call ``refresh`` to read a session again).
        """
        out: list[RecordSummary] = []
        with self._lock:
            for folder in dict.fromkeys(Path(s) for s in sessions):
                cached = self._session(folder)
                if cached is None:
                    continue
                if not cached.loaded or cached.transient:
                    self._load(cached)
                out.extend(r.summary for r in cached.records.values() if r.summary is not None)
        out.sort(key=lambda r: (r.session_start_utc, r.session_folder.name, r.number))
        return out

    def refresh(self, session_folder: Path) -> None:
        """Read one session again: session.json if it changed, the new records, the removed
        records, and each record whose labels.json (or main JSON file, annotations.json or
        reference.json) changed or whose analysis result files changed (a new result of the
        live analysis or of the replay tool)."""
        with self._lock:
            cached = self._session(Path(session_folder))
            if cached is not None:
                self._load(cached)

    def record(self, session_folder: Path, number: int, kind: str) -> RecordSummary | None:
        """The cached summary of one record (None if not known or damaged)."""
        with self._lock:
            cached = self._sessions.get(folder_key(session_folder))
            if cached is None:
                return None
            entry = cached.records.get(names.record_folder_name(number, kind))
            return None if entry is None else entry.summary

    @property
    def problems(self) -> list[IndexProblem]:
        """The damaged records (and session.json files) of the sessions read so far."""
        out: list[IndexProblem] = []
        with self._lock:
            for cached in self._sessions.values():
                if cached.meta.problem:
                    out.append(IndexProblem(cached.meta.folder, cached.meta.problem))
                for name, rec in sorted(cached.records.items()):
                    if rec.summary is None and rec.problem:
                        out.append(
                            IndexProblem(cached.meta.folder / names.RECORDS_DIR / name, rec.problem)
                        )
        return out

    def _load(self, cached: _CachedSession) -> None:
        folder = cached.meta.folder
        records_dir = folder / names.RECORDS_DIR
        old = cached.records
        new: dict[str, _CachedRecord] = {}
        todo: list[tuple[str, Path, int, str, _Sig, _Sig, AnalysisSig | None, _Sig, _Sig]] = []
        partial = 0
        try:
            entries = list(os.scandir(records_dir))
        except OSError:
            entries = []
        for entry in entries:
            parsed = names.parse_record_folder(entry.name)
            if parsed is None or not entry.is_dir():
                continue
            if parsed.partial:
                partial += 1
                continue
            rec_folder = Path(entry.path)
            main = names.SHOT_JSON if parsed.kind == names.SHOT else names.MISSED_JSON
            main_sig = _stat_sig(rec_folder / main)
            labels_sig = _stat_sig(rec_folder / names.LABELS_JSON)
            # The result files are listed BEFORE the read: a file that arrives during the
            # read gives a different list at the next ``refresh``, thus it is never lost.
            result_sig: AnalysisSig | None = (
                analysis_signature(rec_folder) if parsed.kind == names.SHOT else ()
            )
            labels_file = rec_folder / names.ANNOTATIONS_JSON
            image_sig = _stat_sig(labels_file) if parsed.kind == names.SHOT else None
            reference_sig = _stat_sig(rec_folder / REFERENCE_FILE)
            prev = old.get(entry.name)
            if (
                prev is not None
                and prev.main_sig == main_sig
                and prev.labels_sig == labels_sig
                and prev.analysis_sig == result_sig
                and prev.annotations_sig == image_sig
                and prev.reference_sig == reference_sig
                and main_sig is not None
                and labels_sig is not None
                and result_sig is not None
            ):
                new[entry.name] = prev
                continue
            todo.append(
                (
                    entry.name,
                    rec_folder,
                    parsed.number,
                    parsed.kind,
                    main_sig,
                    labels_sig,
                    result_sig,
                    image_sig,
                    reference_sig,
                )
            )
        meta = cached.meta

        def read(
            item: tuple[str, Path, int, str, _Sig, _Sig, AnalysisSig | None, _Sig, _Sig],
        ) -> _CachedRecord:
            _, rec_folder, number, kind, main_sig, labels_sig, result_sig, image_sig, ref_sig = item
            try:
                result_names = None if result_sig is None else [f[0] for f in result_sig]
                summary = _summarise(
                    meta, rec_folder, number, kind, result_names, ref_sig is not None
                )
            except _Transient as exc:
                return _CachedRecord(None, None, None, str(exc), transient=True)
            except _Damaged as exc:
                return _CachedRecord(None, main_sig, labels_sig, str(exc), result_sig)
            if summary.analysis.transient or summary.reference.transient or result_sig is None:
                # A result file or reference.json cannot be opened now: the record is shown, and
                # the next read tries again (no signatures).
                return _CachedRecord(summary, None, None, transient=True)
            return _CachedRecord(
                summary,
                main_sig,
                labels_sig,
                analysis_sig=result_sig,
                annotations_sig=image_sig,
                reference_sig=ref_sig,
            )

        if self.read_threads > 1 and len(todo) >= PARALLEL_MIN:
            threads = self.read_threads
            with ThreadPoolExecutor(threads, thread_name_prefix="dataset-index") as pool:
                results = list(pool.map(read, todo))
        else:
            results = [read(item) for item in todo]
        for item, result in zip(todo, results, strict=True):
            new[item[0]] = result
        cached.records = new
        cached.partial = partial
        cached.loaded = True
        cached.transient = any(r.transient for r in new.values())


def _with_meta(summary: RecordSummary, meta: _SessionMeta) -> RecordSummary:
    return replace(
        summary,
        session_name=meta.name,
        session_start_utc=meta.start_utc,
        session_id=meta.session_id,
        synthetic=meta.synthetic,
    )


def _count_record_folders(folder: Path) -> tuple[int, int]:
    """(finished, partial) record folders of a session, from the folder names only."""
    finished = partial = 0
    try:
        entries = list(os.scandir(folder / names.RECORDS_DIR))
    except OSError:
        return 0, 0
    for entry in entries:
        parsed = names.parse_record_folder(entry.name)
        if parsed is None:
            continue
        if parsed.partial:
            partial += 1
        else:
            finished += 1
    return finished, partial


# ---------------------------------------------------------------- filter


@dataclass(slots=True)
class Filter:
    """The filter of the shot browser. Each field is optional: None (or an empty set, or an
    empty text) does not filter. AND between the fields, OR inside a set.

    - ``sessions``: session folders.
    - ``date_from`` / ``date_to``: local dates (both included) of ``created_utc``.
    - ``verdicts``: "pass", "fail", "missed" (a missed-shot record is "missed").
    - ``clubs``, ``balls``, ``players``: label values; None in the set selects "not known".
    - ``false_trigger`` / ``bad_capture``: the report must have this value.
    - ``failed_check``: the record failed at least one of these checks.
    - ``text``: in the note (no difference between upper and lower case).
    - ``synthetic``: True selects only the records of synthetic sessions, False only the
      records of real sessions (shot record format, section 6.1).
    - ``has_reference``: True selects the records with reference data (one value or more, or the
      mark "no reading"), False the other records, also a record whose reference.json cannot be
      read.
    - ``no_reading``: True selects the records with the mark "no reading", False the others.
    - ``reference_sources``: the source of the reference data ("manual", "import", "live"). A
      record without reference data has no source.
    """

    sessions: set[Path] | None = None
    date_from: date | None = None
    date_to: date | None = None
    verdicts: set[str] | None = None
    clubs: set[str | None] | None = None
    balls: set[str | None] | None = None
    players: set[str | None] | None = None
    false_trigger: bool | None = None
    bad_capture: bool | None = None
    failed_check: set[str] | None = None
    text: str | None = None
    synthetic: bool | None = None
    has_reference: bool | None = None
    no_reading: bool | None = None
    reference_sources: set[str] | None = None

    def matches(self, r: RecordSummary, session_keys: set[str] | None = None) -> bool:
        if self.sessions:
            keys = session_keys if session_keys is not None else _keys(self.sessions)
            if folder_key(r.session_folder) not in keys:
                return False
        if self.date_from is not None or self.date_to is not None:
            day = local_date(r.created_utc)
            if day is None:
                return False
            if self.date_from is not None and day < self.date_from:
                return False
            if self.date_to is not None and day > self.date_to:
                return False
        if self.verdicts and r.verdict_or_missed not in self.verdicts:
            return False
        if self.clubs and r.club not in self.clubs:
            return False
        if self.balls and r.ball not in self.balls:
            return False
        if self.players and r.player not in self.players:
            return False
        if self.false_trigger is not None and r.false_trigger != self.false_trigger:
            return False
        if self.bad_capture is not None and r.bad_capture != self.bad_capture:
            return False
        if self.failed_check and not self.failed_check.intersection(r.failed_checks):
            return False
        if self.synthetic is not None and getattr(r, "synthetic", False) != self.synthetic:
            return False
        if not self._reference_matches(reference_of(r)):
            return False
        return not (self.text and self.text.casefold() not in (r.note or "").casefold())

    def _reference_matches(self, reference: RecordReference) -> bool:
        if self.has_reference is not None and reference.has_data != self.has_reference:
            return False
        no_reading = reference.reading == NO_READING
        if self.no_reading is not None and no_reading != self.no_reading:
            return False
        return not self.reference_sources or reference.source in self.reference_sources

    def describe(self) -> str:
        """The filter in words, for export.json. "all records" without a filter."""
        parts: list[str] = []
        if self.sessions:
            parts.append("sessions " + ", ".join(sorted(Path(s).name for s in self.sessions)))
        if self.date_from is not None:
            parts.append(f"from {self.date_from.isoformat()}")
        if self.date_to is not None:
            parts.append(f"to {self.date_to.isoformat()}")
        for label, values in (
            ("verdict", self.verdicts),
            ("club", self.clubs),
            ("ball", self.balls),
            ("player", self.players),
            ("failed check", self.failed_check),
        ):
            if values:
                shown = sorted("(not known)" if v is None else str(v) for v in values)
                parts.append(f"{label} {' or '.join(shown)}")
        if self.false_trigger is not None:
            parts.append(f"false trigger {'yes' if self.false_trigger else 'no'}")
        if self.bad_capture is not None:
            parts.append(f"bad capture {'yes' if self.bad_capture else 'no'}")
        if self.text:
            parts.append(f"note contains {self.text!r}")
        if self.synthetic is not None:
            parts.append("synthetic sessions only" if self.synthetic else "real sessions only")
        if self.has_reference is not None:
            parts.append(f"reference data {'yes' if self.has_reference else 'no'}")
        if self.no_reading is not None:
            parts.append(f"no reading {'yes' if self.no_reading else 'no'}")
        if self.reference_sources:
            parts.append(f"reference source {' or '.join(sorted(self.reference_sources))}")
        return "; ".join(parts) if parts else "all records"


def _keys(folders: Iterable[Path]) -> set[str]:
    return {folder_key(Path(f)) for f in folders}


def apply(records: Sequence[RecordSummary], filter: Filter) -> list[RecordSummary]:
    """The records that match the filter, in their order."""
    keys = _keys(filter.sessions) if filter.sessions else None
    return [r for r in records if filter.matches(r, keys)]


_local_date_cache: dict[str, date | None] = {}


def local_date(utc_text: str) -> date | None:
    """The local date (time zone of this computer) of a UTC time of the format."""
    day = _local_date_cache.get(utc_text)
    if day is not None or utc_text in _local_date_cache:
        return day
    try:
        dt = datetime.fromisoformat(utc_text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        day = dt.astimezone().date()
    except ValueError:
        day = None
    if len(_local_date_cache) > 200_000:
        _local_date_cache.clear()
    _local_date_cache[utc_text] = day
    return day
