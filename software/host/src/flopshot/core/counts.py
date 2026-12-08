"""The counts of the session row (design 10.1, critical path stage 3), in the core thread.

- Passes in a row: shot records with the verdict "pass" since the last shot record with a
  different verdict. Missed-shot records do not count and do not break the row.
- Radar start: the shots that the radar started (``trigger`` "radar") as a part of the shots
  with a controller record. A shot whose ``shot`` record is lost has no trigger source.
- False triggers: the records with the false-trigger report (the current labels: a report
  that the user removes does not count).

The counts are for the records of this run of the app.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from flopshot.core import outputs as out
from flopshot.storage import names
from flopshot.storage.model import Labels, MissedRecord, ShotRecord


@dataclass
class SessionCounter:
    verdicts: list[str | None] = field(default_factory=list)  # shot records, in order
    with_controller: int = 0
    radar_started: int = 0
    missed: int = 0
    false_trigger: dict[int, bool] = field(default_factory=dict)  # record number -> report

    def add(self, record: ShotRecord | MissedRecord) -> None:
        if record.kind == names.SHOT and isinstance(record, ShotRecord):
            self.verdicts.append(record.verdict)
            if record.controller_record is not None:
                self.with_controller += 1
                if record.trigger == "radar":
                    self.radar_started += 1
        else:
            self.missed += 1
        self.labels(record.number, record.labels)

    def labels(self, number: int, labels: Labels) -> None:
        self.false_trigger[number] = labels.false_trigger is True

    @property
    def passes_in_a_row(self) -> int:
        n = 0
        for verdict in reversed(self.verdicts):
            if verdict != "pass":
                break
            n += 1
        return n

    @property
    def radar_start_percent(self) -> float | None:
        if self.with_controller == 0:
            return None
        return 100.0 * self.radar_started / self.with_controller

    def event(self, t_ns: int) -> out.SessionCountsEvent:
        return out.SessionCountsEvent(
            t_ns,
            self.passes_in_a_row,
            self.radar_start_percent,
            sum(self.false_trigger.values()),
            len(self.verdicts),
            self.missed,
        )
