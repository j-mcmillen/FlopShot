"""Helpers that many test files use: the folder of the example record, and the functions that
wait for the items of a link client.

This module imports as little as possible. A test file that imports it gets its imports in the
import graph of ``tiers.py``. Thus it does not import ``conftest`` (which imports the simulated
controller, the link and the cameras), and ``conftest.py`` does not import it (else a change of
this module selects all test files)."""

from __future__ import annotations

import queue
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from flopshot.link.client import LineReceived

EXAMPLE = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "examples"
    / "shot-record"
    / "2026-12-20_143005_example"
)

#: Name patterns of the files that the analysis adds to a complete record (shot record format,
#: section 12). The storage writer does not write them with the record.
ANALYSIS_FILE_PATTERNS = ("analysis*.json",)


def wait_item(q: queue.Queue, pred: Callable[[Any], bool], timeout: float = 5.0) -> Any:
    """The first item of the queue for which ``pred`` is true. Fails after ``timeout``."""
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            pytest.fail("the expected item did not arrive")
        try:
            item = q.get(timeout=remaining)
        except queue.Empty:
            continue
        if pred(item):
            return item


def record_of(kind: type) -> Callable[[Any], bool]:
    """A predicate for ``wait_item``: a received line with a record of this type."""
    return lambda it: isinstance(it, LineReceived) and isinstance(it.item, kind)


def drain(q: queue.Queue) -> list[Any]:
    out = []
    while True:
        try:
            out.append(q.get_nowait())
        except queue.Empty:
            return out
