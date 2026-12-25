"""A process that writes records with the storage writer and stops hard in one phase.

``python crash_child.py <data root> <phase>``: makes a session, writes record 1 completely,
then stops with ``os._exit`` in the phase of the write of record 2 (``RECORD_PHASES``), or in a
rewrite of a small file (``REWRITE_PHASES``). ``test_storage_recovery.py`` runs it. The writer
module is not changed: this process replaces the functions that the module calls.

The stop is a stop of the process, not a loss of power: the operating system keeps the data
that the process wrote.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from test_storage_factory import shot_record

from flopshot.storage import fileio
from flopshot.storage import labels as lb
from flopshot.storage import writer as writer_mod
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter

START = datetime(2026, 12, 20, 19, 30, 0, tzinfo=UTC)
EVENT_UTC = "2026-12-20T19:30:40.000000Z"
#: ``created_utc`` of record 2: later than each event of the session.
SECOND_UTC = "2026-12-20T19:45:00.000000Z"
#: The files of the test record, in the order of the writes. The main JSON file is the last.
FILES = ("cam_a_0.png", "cam_b_0.png", "radar.npy", "link.txt", "labels.json", "shot.json")

#: The phases of a record write -> True if the record is complete after the stop.
RECORD_PHASES: dict[str, bool] = {
    "allocated": False,  # the number is allocated, the record did not go to the writer
    **{f"before:{name}": False for name in FILES},
    **{f"torn:{name}": False for name in FILES},  # one half of the file is on the disk
    "after:shot.json": True,  # before the fsync of the folder
    "before-rename": True,
    "after-rename": True,  # before the fsync of the folder and the record event
    "before-event": True,
    "torn-event": True,  # one half of the line of the record event is in the file
    "after-event": True,
}
#: The rewrites of labels.json (of record 1) and of session.json -> True if the new content
#: is on the disk after the stop.
REWRITE_PHASES: dict[str, bool] = {
    f"{file}:{step}": step == "after-replace"
    for file in ("labels", "session")
    for step in ("torn-temp", "before-replace", "after-replace")
}
EXIT_CODE = 42
NEW_NOTE = "a new note"
NEW_PLAYER = "New player"


def stop() -> None:
    os._exit(EXIT_CODE)


def wrap(module: Any, name: str, make: Callable[[Any], Any]) -> None:
    setattr(module, name, make(getattr(module, name)))


def stop_in_record(phase: str, session: Session) -> None:
    """Replace the functions of the writer module so that the next record write stops."""
    step, _, file = phase.partition(":")

    def write_file(real: Any) -> Any:
        def run(path: Path, data: bytes) -> None:
            if path.name == file and step == "before":
                stop()
            if path.name == file and step == "torn":
                path.write_bytes(data[: len(data) // 2])
                stop()
            real(path, data)
            if path.name == file and step == "after":
                stop()

        return run

    def rename(real: Any) -> Any:
        def run(*args: Any, **kwargs: Any) -> None:
            if step == "before-rename":
                stop()
            real(*args, **kwargs)
            if step == "after-rename":
                stop()

        return run

    def event(real: Any) -> Any:
        def run(*args: Any, **kwargs: Any) -> None:
            if step == "before-event":
                stop()
            if step == "torn-event":
                with session.events_path.open("ab") as f:
                    f.write(b'{"utc": "2026-12-20T19:30:40.000000Z", "type": "rec')
                stop()
            real(*args, **kwargs)
            if step == "after-event":
                stop()

        return run

    wrap(writer_mod, "_write_file", write_file)
    wrap(writer_mod, "rename_with_retry", rename)
    wrap(session.events, "record", event)


def stop_in_rewrite(step: str) -> None:
    """The same for the next atomic rewrite of a file (``fileio.write_bytes_atomic``)."""

    def write(real: Any) -> Any:
        def run(path: Path, data: bytes) -> None:
            if step == "torn-temp":
                path.write_bytes(data[: len(data) // 2])
                stop()
            real(path, data)

        return run

    def rename(real: Any) -> Any:
        def run(*args: Any, **kwargs: Any) -> None:
            if step == "before-replace":
                stop()
            real(*args, **kwargs)
            stop()

        return run

    wrap(fileio, "write_bytes_durable", write)
    wrap(fileio, "rename_with_retry", rename)


def main(data_root: Path, phase: str) -> None:
    session = Session.create(
        data_root, "crash", computer="PC", players=["Ann"], now=lambda: EVENT_UTC, start=START
    )
    writer = StorageWriter(session.folder, session.events).start()
    first = shot_record(session.allocate_record("shot"))
    writer.submit(first)
    assert writer.wait_idle(20)
    if phase in REWRITE_PHASES:
        file, step = phase.split(":")
        stop_in_rewrite(step)
        if file == "labels":
            writer.submit_labels(
                1, "shot", lb.set_field(first.labels, "note", NEW_NOTE, "key", EVENT_UTC)
            )
        else:
            writer.submit_task(lambda: session.set_players(["Ann", NEW_PLAYER]), name="players")
    else:
        assert phase in RECORD_PHASES
        second = shot_record(session.allocate_record("shot"))
        second.created_utc = SECOND_UTC
        if phase == "allocated":
            stop()
        stop_in_record(phase, session)
        writer.submit(second)
    writer.wait_idle(20)
    sys.exit("the phase did not stop the process")


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
