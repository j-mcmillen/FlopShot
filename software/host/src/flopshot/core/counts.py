"""The counts of the session row (design 10.1, critical path stage 3), in the core thread.

Owner decision 2 (milestone 4 review, core-verify COUNTS):

- An attempt: a shot record with the trigger "radar" or "mic" and no false-trigger report, or
  a missed-shot record. A manual-trigger record (``trig``), a false-trigger record and a shot
  record without a trigger source (its ``shot`` record was lost) are not attempts: they do
  not count and they do not end a row.
- Ball images in a row (target 100): the attempts back from the newest for which
  ``checks.is_real_shot`` is true. A missed-shot record, a shot that is not real, or a
  bad-capture report ends the row.
- First-trigger complete (target 95 of 100): of the last ``WINDOW`` attempts (fewer at the
  start of the session), the shots with the trigger "radar" and the verdict "pass".
- False triggers: the records with the false-trigger report.

The reports are the current labels: a report that the user removes does not count, so the
counts are calculated again at each event. When the app continues a session (issue #428), the core
adds the records of the earlier part first: the counts are for the complete session.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from flopshot.core import outputs as out
from flopshot.core.checks import is_real_shot
from flopshot.storage import names
from flopshot.storage.model import Labels, MissedRecord, ShotRecord

#: The attempts of the first-trigger-complete count (critical path stage 3: 95 of 100).
WINDOW = 100
#: The triggers of an attempt: the radar or the microphone started the shot.
ATTEMPT_TRIGGERS = frozenset({"radar", "mic"})


@dataclass(frozen=True, slots=True)
class _Entry:
    number: int
    missed: bool
    trigger: str | None
    verdict: str | None
    real: bool


@dataclass
class SessionCounter:
    entries: list[_Entry] = field(default_factory=list)  # in the order of completion
    false_trigger: dict[int, bool] = field(default_factory=dict)  # record number -> report
    bad_capture: dict[int, bool] = field(default_factory=dict)

    def add(self, record: ShotRecord | MissedRecord) -> None:
        if record.kind == names.SHOT and isinstance(record, ShotRecord):
            self.entries.append(
                _Entry(
                    record.number,
                    False,
                    record.trigger,
                    record.verdict,
                    is_real_shot(record.checks or {}),
                )
            )
        else:
            self.entries.append(_Entry(record.number, True, None, None, False))
        self.labels(record.number, record.labels)

    def labels(self, number: int, labels: Labels) -> None:
        self.false_trigger[number] = labels.false_trigger is True
        self.bad_capture[number] = labels.bad_capture is True

    def _is_attempt(self, e: _Entry) -> bool:
        if e.missed:
            return True
        return e.trigger in ATTEMPT_TRIGGERS and not self.false_trigger.get(e.number, False)

    def attempts(self) -> list[_Entry]:
        return [e for e in self.entries if self._is_attempt(e)]

    def event(self, t_ns: int) -> out.SessionCountsEvent:
        attempts = self.attempts()
        in_a_row = 0
        for e in reversed(attempts):
            if e.missed or not e.real or self.bad_capture.get(e.number, False):
                break
            in_a_row += 1
        window = attempts[-WINDOW:]
        complete = sum(
            1 for e in window if not e.missed and e.trigger == "radar" and e.verdict == "pass"
        )
        return out.SessionCountsEvent(
            t_ns,
            in_a_row,
            complete,
            len(window),
            sum(self.false_trigger.values()),
            len(attempts),
            sum(1 for e in self.entries if e.missed),
        )
