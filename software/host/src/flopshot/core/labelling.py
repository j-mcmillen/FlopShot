"""The labels of the last record (design sections 8.2 and 8.3, format section 5.2).

The report keys, undo, "apply the current values" and the note change the last record: the
newest record that has a number. A record gets its number at the first line of its shot (or
at the missed-shot key), before the core builds it: a report key 0.5 s after a shot applies
to that shot, also while the core still waits for its frames. The core keeps the labels of
the recent records in memory:

- An open record (not built yet): the change stays in memory, and the core puts these
  labels into the record when it builds it.
- A record that went to the storage writer: the core gives the change to the writer
  (``submit_labels``). The writer runs its queue in order, so a change of a record that is
  still being written is done after the rename of its ``.partial`` folder (also a pending
  rename): a ``.partial`` record is never changed.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from flopshot.storage.model import Labels

KEEP = 64  # recent records whose labels the core keeps

OPEN = "open"  # the record has its number; the core did not build it yet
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

    ``action``: "write" (give labels.json to the writer), "open" (the record is not built
    yet: the change goes into the record), "none" (nothing changed), "refused" (no record,
    or its write failed). ``queued``: the record is not yet on the disk (open, or still
    being written); the change follows it.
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

    def open(self, number: int, kind: str, labels: Labels) -> None:
        """A new record number: the record becomes the last record (its labels change in
        memory until the core builds the record)."""
        self._put(RecordLabels(number, kind, labels, OPEN))

    def add(self, number: int, kind: str, labels: Labels) -> Labels:
        """A record goes to the writer. Returns the labels for the record: the labels of the
        open record (with the changes of the user), else ``labels``."""
        entry = self._records.get(number)
        if entry is not None and entry.state == OPEN:
            entry.state = WRITING
            return entry.labels
        self._put(RecordLabels(number, kind, labels))
        return labels

    def _put(self, entry: RecordLabels) -> None:
        self._records[entry.number] = entry
        self._records.move_to_end(entry.number)
        while len(self._records) > KEEP:
            self._records.popitem(last=False)
        self.last = entry.number if self.last is None else max(self.last, entry.number)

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
        return self.change_record(self.last, update, what)

    def change_record(self, number: int, update: Callable[[Labels], Labels], what: str) -> Change:
        """Apply ``update`` to the labels of record ``number`` (the tee watcher changes the
        record of its shot, also when a later record exists). The last record stays."""
        entry = self._records.get(number)
        if entry is None:
            return Change(
                "refused", number, None, None, False, f"{what}: record {number} is not known"
            )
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
        # ``extra`` does not count in ==: it has the object "tee" of the tee watcher.
        if new == entry.labels and dict(new.extra) == dict(entry.labels.extra):
            return Change("none", n, entry.kind, new, False, f"{what}: no change")
        entry.labels = new
        if entry.state == OPEN:
            text = f"{what}: record {n} (the change goes into the record)"
            return Change("open", n, entry.kind, new, True, text)
        queued = entry.state == WRITING
        if queued:
            entry.changed_while_writing = True
            text = f"{what}: record {n} is being written; the change follows it"
        else:
            text = f"{what}: record {n}"
        return Change("write", n, entry.kind, new, queued, text)
