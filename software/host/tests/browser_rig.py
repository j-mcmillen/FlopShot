"""Helpers of the shot browser tests: a fake proxy, test data and a browser window."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import shiboken6
from browser_fake import FakeData
from conftest import EXAMPLE
from PySide6.QtCore import QObject, Signal
from ui_rig import process_events, qapp

from flopshot.ui.browser_window import BrowserWindow

OLD = "2026-12-20_143005_driver-tests"
NEW = "2026-12-21_090000_wedges"


class FakeEvents(QObject):
    record_written = Signal(object)
    labels_changed = Signal(object)
    label_edit_result = Signal(object)
    labels_not_written = Signal(object)
    app_started = Signal(object)
    app_ended = Signal(object)


@dataclass
class FakeSession:
    folder: Path


@dataclass
class FakeProxy:
    """The part of ``AppProxy`` that the browser uses."""

    events: FakeEvents = field(default_factory=FakeEvents)
    commands: list[Any] = field(default_factory=list)
    state: str = "none"
    session: FakeSession | None = None
    result: bool = True  # False: as AppProxy without a session (nothing sent)

    def command(self, command: Any) -> bool:
        self.commands.append(command)
        return self.result

    def names(self) -> list[str]:
        return [type(c).__name__ for c in self.commands]


@dataclass(frozen=True)
class FakeEditRecordLabels:
    """The command of the contract (the m6-dataset branch adds it to core/commands.py)."""

    number: int
    kind: str
    labels: Any
    request: int = 0


def make_data(root: Path) -> FakeData:
    """Two sessions. The old one has 6 records; record 1 is the example shot on the disk."""
    data = FakeData()
    old = data.add_session(root / OLD, "driver-tests", "2026-12-20T19:30:05.000000Z")
    new = data.add_session(root / NEW, "wedges", "2026-12-21T14:00:00.000000Z")
    example = EXAMPLE / "records" / "0001_shot"
    data.add_record(old, 1, folder=example, club="DR", note="flushed it")
    data.add_record(
        old,
        2,
        verdict="fail",
        failed_checks=("frame_b",),
        status_b="missing",
        club="DR",
        player="Pete",
    )
    data.add_record(old, 3, "missed", club="7i")
    data.add_record(old, 4, trigger="mic", club="7i", false_trigger=True, note="practice swing")
    data.add_record(
        old,
        5,
        verdict="fail",
        failed_checks=("radar_data", "flash_count"),
        ball="radar",
        bad_capture=True,
    )
    data.add_record(old, 6, trigger="manual", club="PW", player="Pete")
    data.add_record(new, 1, club="SW")
    data.add_record(new, 2, club="SW", verdict="fail", failed_checks=("frame_a",))
    data.add_record(new, 3, club="LW", created_utc="2026-12-22T12:00:00.000000Z")
    return data


class BrowserRig:
    def __init__(self, root: Path, data: FakeData, proxy: FakeProxy | None = None) -> None:
        self.app = qapp()
        self.root = root
        self.data = data
        self.proxy = proxy or FakeProxy()
        self.questions: list[str] = []
        self.answer = True
        self.window = BrowserWindow(None, self.proxy, root, data.api())
        self.window.ask = self._ask  # type: ignore[method-assign]
        self.window.edit_panel.ask = self._ask
        self.window.show()
        self.wait()

    def _ask(self, text: str, answer: Any) -> None:
        self.questions.append(text)
        answer(self.answer)

    def wait(self) -> None:
        assert self.window.runner.wait_idle(10.0), "a browser job did not end"
        process_events()
        assert self.window.runner.wait_idle(10.0)

    def rows(self) -> list[tuple[str, int]]:
        return [(r.session_name, r.number) for r in self.window.model.records]

    def select(self, *numbers: int, session: str | None = None) -> list[Any]:
        """Select the rows of these record numbers (of one session if given)."""
        rows = [
            row
            for n in numbers
            for row, r in enumerate(self.window.model.records)
            if r.number == n and (session is None or r.session_name == session)
        ]
        self.window.select_rows(rows)
        self.wait()
        return self.window.selected_records()

    def close(self) -> None:
        if shiboken6.isValid(self.window):
            self.window.close()
            self.window.deleteLater()
        process_events()


def replace_record(data: FakeData, key: tuple[Path, int, str], **values: Any) -> None:
    data.records[key] = dataclasses.replace(data.records[key], **values)
