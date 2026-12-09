"""A small fake of ``flopshot.dataset`` (contract of milestone 6) for the shot browser tests.

The browser branch does not have the dataset package; the lead merges both branches. The fake
has the names and the signatures of the contract. It records each call, and the thread of the
call (the browser must call the index, the editor and the files only in its worker threads).
"""

from __future__ import annotations

import dataclasses
import threading
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from flopshot.storage import labels as labels_fn
from flopshot.storage.lock import SessionInUseError
from flopshot.storage.model import Labels
from flopshot.ui.browser_api import DatasetApi


@dataclass(frozen=True)
class RecordSummary:
    session_folder: Path
    session_name: str
    session_start_utc: str
    number: int
    kind: str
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


@dataclass(frozen=True)
class SessionSummary:
    folder: Path
    name: str
    start_utc: str
    end_utc: str | None
    records: int
    is_running: bool


@dataclass
class Filter:
    sessions: set[Path] | None = None
    date_from: date | None = None
    date_to: date | None = None
    verdicts: set[str] | None = None
    clubs: set[str] | None = None
    balls: set[str] | None = None
    players: set[str] | None = None
    false_trigger: bool | None = None
    bad_capture: bool | None = None
    failed_check: set[str] | None = None
    text: str | None = None


def verdict_of(record: RecordSummary) -> str:
    return "missed" if record.kind == "missed" else str(record.verdict)


def apply(records: Iterable[RecordSummary], flt: Filter) -> list[RecordSummary]:
    out = []
    for r in records:
        local = datetime.fromisoformat(r.created_utc).astimezone().date()
        if flt.sessions and Path(r.session_folder) not in flt.sessions:
            continue
        if flt.date_from and local < flt.date_from:
            continue
        if flt.date_to and local > flt.date_to:
            continue
        if flt.verdicts and verdict_of(r) not in flt.verdicts:
            continue
        if flt.clubs and r.club not in flt.clubs:
            continue
        if flt.balls and r.ball not in flt.balls:
            continue
        if flt.players and r.player not in flt.players:
            continue
        if flt.false_trigger is not None and r.false_trigger != flt.false_trigger:
            continue
        if flt.bad_capture is not None and r.bad_capture != flt.bad_capture:
            continue
        if flt.failed_check and not set(r.failed_checks) & flt.failed_check:
            continue
        if flt.text and flt.text.lower() not in (r.note or "").lower():
            continue
        out.append(r)
    return out


@dataclass(frozen=True)
class LabelEdit:
    field: str
    value: Any


@dataclass
class EditResult:
    ok: bool
    changed: int
    errors: list[str] = field(default_factory=list)


@dataclass
class SessionStats:
    records: int
    shots: int
    missed: int
    attempts: int
    detection_rate: float | None
    trigger_sources: dict[str, int]
    false_triggers: int
    bad_captures: int


@dataclass
class ExportResult:
    count: int
    dest: Path
    copied: bool


class Calls:
    """The calls to the fake, with the thread name of each call."""

    def __init__(self) -> None:
        self.items: list[tuple[str, tuple[Any, ...], str]] = []
        self._lock = threading.Lock()

    def add(self, name: str, *args: Any) -> None:
        with self._lock:
            self.items.append((name, args, threading.current_thread().name))

    def named(self, name: str) -> list[tuple[Any, ...]]:
        with self._lock:
            return [args for n, args, _t in self.items if n == name]

    def threads(self) -> set[str]:
        with self._lock:
            return {t for _n, _a, t in self.items}

    def clear(self) -> None:
        with self._lock:
            self.items.clear()


class FakeData:
    """The data of the fake index: sessions and records, the labels of each record, and the
    session folders that another app holds (``locked``)."""

    def __init__(self) -> None:
        self.sessions: dict[Path, SessionSummary] = {}
        self.records: dict[tuple[Path, int, str], RecordSummary] = {}
        self.labels: dict[tuple[Path, int, str], Labels] = {}
        self.locked: set[Path] = set()
        self.calls = Calls()
        self.problems: list[str] = []
        self.export_gate: threading.Event | None = None  # export waits for it, if set

    def add_session(self, folder: Path, name: str, start_utc: str, running: bool = False) -> Path:
        folder = Path(folder)
        self.sessions[folder] = SessionSummary(folder, name, start_utc, None, 0, running)
        return folder

    def add_record(self, session: Path, number: int, kind: str = "shot", **values: Any) -> Any:
        folder = Path(session)
        summary = self.sessions[folder]
        base: dict[str, Any] = {
            "session_folder": folder,
            "session_name": summary.name,
            "session_start_utc": summary.start_utc,
            "number": number,
            "kind": kind,
            "folder": folder / "records" / f"{number:04d}_{kind}",
            "created_utc": f"2026-12-20T14:{number % 60:02d}:05.000000Z",
            "verdict": None if kind == "missed" else "pass",
            "failed_checks": (),
            "trigger": None if kind == "missed" else "radar",
            "club": "7i",
            "ball": "normal",
            "player": "Justin",
            "note": "",
            "false_trigger": False,
            "bad_capture": False,
            "real_shot": kind == "shot",
            "status_a": None if kind == "missed" else "ok",
            "status_b": None if kind == "missed" else "ok",
        }
        base.update(values)
        record = RecordSummary(**base)
        key = (folder, number, kind)
        self.records[key] = record
        self.labels[key] = Labels(
            club=record.club,
            ball=record.ball,
            player=record.player,
            note=record.note or "",
            false_trigger=record.false_trigger,
            bad_capture=record.bad_capture,
        )
        self.sessions[folder] = dataclasses.replace(
            summary, records=sum(1 for k in self.records if k[0] == folder)
        )
        return record

    def set_labels(self, key: tuple[Path, int, str], labels: Labels) -> None:
        self.labels[key] = labels
        self.records[key] = dataclasses.replace(
            self.records[key],
            club=labels.club,
            ball=labels.ball,
            player=labels.player,
            note=labels.note,
            false_trigger=labels.false_trigger,
            bad_capture=labels.bad_capture,
        )

    def api(self) -> DatasetApi:
        data = self

        class DataIndex:
            def __init__(self, root: Path) -> None:
                data.calls.add("DataIndex", root)
                self.root = root

            @property
            def problems(self) -> list[str]:
                return list(data.problems)

            def sessions(self) -> list[SessionSummary]:
                data.calls.add("sessions")
                return list(data.sessions.values())

            def records(self, sessions: Iterable[Path]) -> list[RecordSummary]:
                folders = [Path(s) for s in sessions]
                data.calls.add("records", tuple(folders))
                return [r for k, r in sorted(data.records.items()) if k[0] in folders]

            def refresh(self, session_folder: Path) -> None:
                data.calls.add("refresh", Path(session_folder))

        class Editor:
            def __init__(self, index: Any, running: Any) -> None:
                data.calls.add("Editor", running)
                self.running = running

            def _write(self, record: RecordSummary, change: Callable[[Labels], Labels]) -> None:
                key = (Path(record.session_folder), record.number, record.kind)
                running = self.running
                if running is not None and Path(running.folder) == key[0]:
                    # As the real editor: the labels that the core announced, else the disk.
                    known = getattr(running, "known_labels", None)
                    base = known(record.number) if known is not None else None
                    new = change(data.labels[key] if base is None else base)
                    running.submit_labels(record.number, record.kind, new)
                    return
                new = change(data.labels[key])
                if key[0] in data.locked:
                    raise SessionInUseError(f"the session {key[0].name} is in use")
                data.set_labels(key, new)

            def apply(self, records: Sequence[RecordSummary], edit: LabelEdit) -> EditResult:
                data.calls.add("apply", tuple(records), edit)
                utc = "2026-12-21T10:00:00.000000Z"
                for r in records:
                    self._write(
                        r,
                        lambda lb: labels_fn.set_field(lb, edit.field, edit.value, "browser", utc),
                    )
                return EditResult(True, len(records))

            def undo(self, record: RecordSummary) -> EditResult:
                data.calls.add("undo", record)
                self._write(record, lambda lb: labels_fn.undo(lb, "2026-12-21T10:00:01.000000Z"))
                return EditResult(True, 1)

            def mark_bad(self, records: Sequence[RecordSummary], bad: bool) -> EditResult:
                data.calls.add("mark_bad", tuple(records), bad)
                return self.apply(records, LabelEdit("reports.bad_capture", bad))

        def session_stats(records: Sequence[RecordSummary]) -> SessionStats:
            data.calls.add("session_stats", tuple(records))
            shots = [r for r in records if r.kind == "shot"]
            triggers: dict[str, int] = {}
            for r in shots:
                triggers[r.trigger or "-"] = triggers.get(r.trigger or "-", 0) + 1
            attempts = len(records)
            return SessionStats(
                records=len(records),
                shots=len(shots),
                missed=len(records) - len(shots),
                attempts=attempts,
                detection_rate=(len(shots) / attempts) if attempts else None,
                trigger_sources=triggers,
                false_triggers=sum(r.false_trigger for r in records),
                bad_captures=sum(r.bad_capture for r in records),
            )

        def write_csv(stats: Sequence[SessionStats], path: Path) -> None:
            data.calls.add("write_csv", tuple(stats), Path(path))
            Path(path).write_text(f"records\n{len(stats)}\n", encoding="utf-8", newline="\n")

        def write_report(
            stats: Sequence[SessionStats], records: Sequence[RecordSummary], path: Path
        ) -> Path:
            data.calls.add("write_report", tuple(stats), tuple(records), Path(path))
            Path(path).write_text("<html></html>", encoding="utf-8", newline="\n")
            return Path(path)

        def export_manifest(
            records: Sequence[RecordSummary],
            dest: Path,
            copy_files: bool,
            progress: Callable[[int, int], None] | None = None,
            filter_description: str = "",
        ) -> ExportResult:
            data.calls.add(
                "export_manifest", tuple(records), Path(dest), copy_files, filter_description
            )
            if data.export_gate is not None:
                data.export_gate.wait(10.0)
            Path(dest).mkdir(parents=True)
            for n in range(len(records)):
                if progress is not None:
                    progress(n + 1, len(records))
            return ExportResult(len(records), Path(dest), copy_files)

        return DatasetApi(
            DataIndex=DataIndex,
            Filter=Filter,
            apply=apply,
            LabelEdit=LabelEdit,
            Editor=Editor,
            session_stats=session_stats,
            write_csv=write_csv,
            write_report=write_report,
            export_manifest=export_manifest,
        )
