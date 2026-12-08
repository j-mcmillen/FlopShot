"""StorageWriter.submit_task: small writes of the core in the writer thread, in queue order."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from flopshot.storage.model import OrphanFrame
from flopshot.storage.writer import StorageWriter, WriteResult


def test_task_runs_in_queue_order_and_reports_its_result(tmp_path: Path) -> None:
    results: list[WriteResult] = []
    writer = StorageWriter(tmp_path, on_result=results.append).start()
    seen: list[bool] = []
    image = np.zeros((4, 4), dtype=np.uint8)
    writer.submit(OrphanFrame("a", "2026-12-20T19:30:05.123456Z", "png-gray8", image))
    # The task sees the file of the item before it.
    writer.submit_task(lambda: seen.append(any((tmp_path / "orphans").iterdir())), name="check")

    def fail() -> None:
        raise OSError("disk full")

    writer.submit_task(fail, name="labels.json of record 3")
    assert writer.close(5.0)
    assert seen == [True]
    kinds = [(r.kind, r.ok) for r in results]
    assert kinds == [("orphan", True), ("task", True), ("task", False)]
    assert "labels.json of record 3" in (results[2].error or "")
    with pytest.raises(RuntimeError):
        writer.submit_task(lambda: None, name="late")
