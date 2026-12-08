"""The labels of the last record (design sections 8.2 and 8.3, format section 5.2).

The report keys, undo, "apply the current values" and the note change the last record: the
record that the core gave to the storage writer last. The core keeps the labels of the
recent records in memory and gives each change to the storage writer as a task
(``rewrite_labels`` of the finished record folder). The writer runs its queue in order, so
a change of a record that is still being written is done after the rename of its
``.partial`` folder: a ``.partial`` record is never changed.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from flopshot.storage.model import Labels

KEEP = 64  # recent records whose labels the core keeps

WRITING = "writing"
WRITTEN = "written"
FAILED = "failed"


@dataclass(slots=True)
class RecordLabels:
    number: int
    kind: str
    labels: Labels
    state: str = WRITING
    changed_while_writing: bool = False


@dataclass(frozen=True, slots=True)
class Change:
    """The result of a label command.

    ``action``: "write" (give labels.json to the writer), "none" (nothing changed),
    "refused" (no record, or its write failed). ``queued``: the record is still being
    written; the writer does the change after it.
    """

    action: str
    number: int | None
    kind: str | None
    labels: Labels | None
    queued: bool
    text: str


class LabelBook:
    def __init__(self) -> None:
        self._records: OrderedDict[int, RecordLabels] = OrderedDict()
        self.last: int | None = None

    def get(self, number: int) -> RecordLabels | None:
        return self._records.get(number)

    def add(self, number: int, kind: str, labels: Labels) -> None:
        """A record goes to the writer; it becomes the last record."""
        self._records[number] = RecordLabels(number, kind, labels)
        self._records.move_to_end(number)
        while len(self._records) > KEEP:
            self._records.popitem(last=False)
        self.last = number

    def written(self, number: int, ok: bool) -> str | None:
        """The writer finished a record. A text if a label change of it is lost."""
        entry = self._records.get(number)
        if entry is None:
            return None
        entry.state = WRITTEN if ok else FAILED
        if not ok and entry.changed_while_writing:
            return f"record {number} was not written; its label change is lost"
        return None

    def change(self, update: Callable[[Labels], Labels], what: str) -> Change:
        """Apply ``update`` to the labels of the last record."""
        if self.last is None or self.last not in self._records:
            return Change("refused", None, None, None, False, f"{what}: there is no record yet")
        entry = self._records[self.last]
        n = entry.number
        if entry.state == FAILED:
            return Change(
                "refused",
                n,
                entry.kind,
                entry.labels,
                False,
                f"{what}: record {n} was not written, its labels cannot change",
            )
        new = update(entry.labels)
        if new == entry.labels:
            return Change("none", n, entry.kind, new, False, f"{what}: no change")
        entry.labels = new
        queued = entry.state == WRITING
        if queued:
            entry.changed_while_writing = True
            text = f"{what}: record {n} is being written; the change follows it"
        else:
            text = f"{what}: record {n}"
        return Change("write", n, entry.kind, new, queued, text)
