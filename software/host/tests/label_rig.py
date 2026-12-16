"""Helpers of the labelling tests (V9-T2 to V9-T4): a copy of the example session, an editor
on the image label store and the labelling panel."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shutil
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from conftest import EXAMPLE

from flopshot.storage import annotations as store
from flopshot.storage.annotations import Annotations, NewBall, NewClub, NewTag
from flopshot.storage.reader import read_shot

UTC = "2026-12-21T09:00:00.000000Z"


def copy_session(tmp: Path, numbers: tuple[int, ...] = (1,)) -> Path:
    """A copy of the example session with the record 0001 as the records ``numbers``."""
    session = tmp / EXAMPLE.name
    shutil.copytree(EXAMPLE, session, ignore=shutil.ignore_patterns("records"))
    for number in numbers:
        target = session / "records" / f"{number:04d}_shot"
        shutil.copytree(EXAMPLE / "records" / "0001_shot", target)
        (target / store.FILE_NAME).unlink(missing_ok=True)
    return session


def summary(session: Path, number: int = 1) -> Any:
    return SimpleNamespace(
        folder=session / "records" / f"{number:04d}_shot",
        session_folder=session,
        session_name="example",
        number=number,
        kind="shot",
    )


@dataclass
class StoreEditor:
    """``AnnotationEditor`` of the contract for a session that the app does not record: the
    store writes the file. Counts the calls."""

    running: Any = None
    reads: int = 0
    writes: list[Any] = field(default_factory=list)

    def read(self, record_dir: Path) -> store.ReadResult:
        self.reads += 1
        return store.read_annotations(record_dir)

    def submit(
        self, session_folder: Path, number: int, kind: str, record_dir: Path, command: Any
    ) -> Any:
        store.write_command(record_dir, command)
        self.writes.append(command)
        return SimpleNamespace(written=(number,), submitted=(), unchanged=(), errors=())


def seed_finder(
    record_dir: Path,
    camera: str = "a",
    frame: int = 0,
    items: tuple[Any, ...] = (),
    version: str = "classic 1.6.0",
    utc: str = UTC,
) -> Annotations:
    annotations = store.read_annotations(record_dir).annotations
    command = store.examine(
        annotations,
        source="finder",
        source_version=version,
        camera=camera,
        frame=frame,
        kinds=("ball", "club"),
        items=items,
        utc=utc,
    )
    return store.write_command(record_dir, command)


def seed_vlm(
    record_dir: Path, items: tuple[Any, ...], camera: str = "a", frame: int = 0, utc: str = UTC
) -> Annotations:
    annotations = store.read_annotations(record_dir).annotations
    command = store.examine(
        annotations,
        source="vlm",
        source_version="model-x",
        camera=camera,
        frame=frame,
        kinds=("ball",),
        items=items,
        utc=utc,
    )
    return store.write_command(record_dir, command)


#: Three ball images of a typical frame and one club head (finder values).
BALLS = (
    NewBall(300.2, 560.4, 48.1, confidence=0.98),
    NewBall(533.1, 519.1, 47.1, confidence=0.95),
    NewBall(770.8, 475.8, 42.8, confidence=0.41),
)
CLUB = NewClub(150.0, 600.0, 239.0, 700.0, 194.5, 650.0, confidence=0.7)
TAG = NewTag("balls_overlap", confidence=0.5)


def current(record_dir: Path, **filters: Any) -> tuple[Any, ...]:
    return store.read_annotations(record_dir).annotations.current_items(**filters)


def make_panel(session: Path, number: int = 1, editor: StoreEditor | None = None) -> Any:
    """A labelling panel that runs its jobs at once (no worker), with the record shown."""
    from flopshot.ui.label_panel import LabelPanel

    editor = editor or StoreEditor()
    panel = LabelPanel(editor_factory=lambda _running: editor)
    panel.resize(1200, 700)
    record_dir = session / "records" / f"{number:04d}_shot"
    panel.show_record(summary(session, number), read_shot(record_dir, load_images=True))
    return panel
