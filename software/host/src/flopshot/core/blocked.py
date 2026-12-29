"""The triggers that the closed ball gate blocked (issue #559). Pure: no thread, no link.

The controller counts each trigger that the closed ball gate blocked (firmware rule R12). The
``tick`` and ``stop`` records of the watch frames have the count since their ``start`` record
(``gated``, controller link section 8.5). ``BlockedTriggers`` makes the new triggers from these
counts, with what the core knew in that time.

- **The time.** A record does not tell the time of a trigger. It is between the record before and
  this record (normally 1 s). The controller takes the count before it waits for the link: on a
  slow link, a trigger can be some seconds before the arrival of the record before.
- **The count.** It starts at 0 at each ``start`` record and after a restart of the controller. A
  lost ``tick`` record: the next one has its triggers too. A lost ``stop`` record: its last
  triggers are lost. A repeated record gives nothing. A record after a ``stop`` record, a count
  that is smaller than before, or fewer frames than before: new watch frames whose ``start``
  record was lost, so the count starts at 0. The first record of a run that this app did not
  see start (for example the ``stop`` of an arm from before the app) gives nothing: its triggers
  are possibly old.
- **The source.** The records do not tell it. "manual": the app sent ``trig``, and the controller
  refused it because the gate was closed (or gave no answer). "radar" or "mic": the settings of
  the controller had the other detector off for the full time. Else None.
- **The state of that time.** ``sample`` gets each change of the state between two records. The
  state at the start of the time explains the triggers, not a change that the record itself
  tells (for example ``ball present`` or the end of the arm). Its status is the newest one of
  that state. A state with no result of the detector yet loses against a later result.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from flopshot.core.outputs import BlockReason, TriggerBlocked, TriggerSource
from flopshot.teewatch.types import TeeStatus

#: A part of the text of the controller when it refuses ``trig`` with the gate closed. The other
#: refusals of ``trig`` (IDLE, a shot, the lock-out) are not in the count.
TRIG_GATE_TEXT = "the ball gate is closed"

#: ``TriggerBlocked.text`` for each reason. The text never tells that there was a shot.
BLOCK_TEXTS: dict[BlockReason, str] = {
    "calibration": "A calibration is active.",
    "after_shot": "The app still did the check after the last shot.",
    "watch_fault": "The tee watcher did not see its watch flash.",
    "gate_not_known": "The app did not know the state of the ball gate.",
    "not_watched": "The tee watcher did not operate.",
    "no_status": "The tee watcher had no result yet.",
    "no_frames": "The cameras gave no new frames.",
    "dark": "The frames were too dark.",
    "no_ball": "There was no ball on the tee.",
    "outside": "The ball was not in the tee zone.",
    "several": "There was more than one ball.",
    "moving": "The ball was not still for long enough.",
    "just_placed": "The ball was just placed. The ball gate was not open yet.",
}


@dataclass(frozen=True, slots=True)
class Moment:
    """What the core knew at one moment. ``sources``: the detectors that can give a trigger with
    the settings of the controller; None: the settings are not known."""

    reason: BlockReason
    status: TeeStatus | None
    arm_state: str
    sources: frozenset[TriggerSource] | None

    @property
    def key(self) -> tuple[object, ...]:
        return self.reason, self.arm_state, self.sources


def _weight(m: Moment) -> int:
    """Which moment explains a blocked trigger: the largest number, then the first one. The states
    from before the first result of the detector lose against each other state."""
    return {"not_watched": 0, "no_status": 1, "calibration": 3}.get(m.reason, 2)


class _Interval:
    """What the core knew between two records: a fixed size, also after many changes."""

    def __init__(self, first: Moment) -> None:
        self.main = self.last = first
        self.reasons: list[BlockReason] = [first.reason]
        #: The detectors that were on in a part of the time. None: not known in a part of it.
        self.sources = first.sources

    def add(self, m: Moment) -> None:
        if m.key == self.last.key:  # the same state: keep its newest status
            if self.main is self.last:
                self.main = m
            self.last = m
            return
        self.last = m
        if _weight(m) > _weight(self.main):
            self.main = m
        if m.reason not in self.reasons:
            self.reasons.append(m.reason)
        old, new = self.sources, m.sources
        self.sources = None if old is None or new is None else old | new

    @property
    def source(self) -> TriggerSource | None:
        """ "radar" or "mic" if it was the only detector that was on for the full time."""
        return next(iter(self.sources)) if self.sources and len(self.sources) == 1 else None


class BlockedTriggers:
    """The counter. The core thread calls it."""

    def __init__(self) -> None:
        self._known = False  # the count of ``_gated`` is from a run that this app follows
        self._gated = 0
        self._frames = 0
        self._since_ns = 0
        self._run_ns = 0  # the start of the run
        self._start_us: int | None = None
        self._seen: set[tuple[object, ...]] = set()  # the records of this run
        #: The time of a ``stop`` with the reason "calibration": the count of the next run has
        #: also the triggers during the calibration frames.
        self._cal_stop_ns: int | None = None
        self._stopped = False  # the last record was a ``stop``: the next count starts at 0
        self._state: _Interval | None = None
        #: The manual triggers that the gate refused and that no count had yet: their times.
        self._manual: list[int] = []
        self._manual_out = 0  # ``trig`` commands without a result
        self._held: list[TriggerBlocked] = []

    # ------------------------------------------------------------------ the state

    def sample(self, moment: Moment) -> None:
        """The state now. Call it before each record and at each change."""
        if self._state is None:
            self._state = _Interval(moment)
        else:
            self._state.add(moment)

    # ------------------------------------------------------------------ the records

    def _new_run(self, since_ns: int) -> None:
        self._known, self._stopped = True, False
        self._gated = self._frames = 0
        self._since_ns = since_ns
        self._seen.clear()

    def started(self, t_ns: int, start_us: int) -> None:
        """A ``start`` record. ``t_ns``: its app time."""
        if self._known and start_us == self._start_us:
            return  # the same record again
        self._start_us = start_us
        cal, self._cal_stop_ns = self._cal_stop_ns, None
        if cal is None:
            self._state = None
        self._new_run(t_ns if cal is None else cal)
        self._run_ns = t_ns
        if not self._held:
            self._manual = [t for t in self._manual if t >= t_ns]

    def arm_ended(self) -> None:
        """The triggers during the calibration frames are not in the counts of a later arm."""
        self._cal_stop_ns = None

    def restarted(self, t_ns: int) -> None:
        """The controller restarted: its counts are 0."""
        self._new_run(t_ns)
        self._run_ns = t_ns
        self._start_us = self._cal_stop_ns = None
        self._state = None
        self._manual.clear()

    def counted(
        self, t_ns: int, ev: str, frames: int | None, gated: int | None, why: str | None = None
    ) -> list[TriggerBlocked]:
        """A ``tick`` or ``stop`` record. The events for its new triggers: normally none, one
        for the manual triggers and one for the others."""
        if gated is None or self._state is None:
            return []
        key = (ev, frames, gated)
        if key in self._seen:
            return []  # the same record again
        fewer = (frames is not None and frames < self._frames) or gated < self._gated
        if self._stopped or fewer:
            self._new_run(self._since_ns)  # the ``start`` record of new watch frames was lost
        self._seen.add(key)
        new = gated - self._gated if self._known else 0
        since, state = self._since_ns, self._state
        self._known = True
        self._gated, self._since_ns = gated, t_ns
        self._frames = self._frames if frames is None else frames
        self._state = _Interval(state.last)
        self._cal_stop_ns = t_ns if ev == "stop" and why == "calibration" else None
        if ev == "stop":
            self._stopped = True
            self._seen = {key}  # each later ``tick`` is of new watch frames
        if new > 0:
            self._held.append(_event(t_ns, since, new, state))
        events = self._release()
        if not self._held:
            # A refused manual trigger is in the next count. Two records without it: in none.
            self._manual = [t for t in self._manual if t >= since]
        return events

    # ------------------------------------------------------------------ the manual trigger

    def manual_sent(self) -> None:
        """The app gives ``trig`` to the link. A count can come before the answer: the events
        wait for the answer."""
        self._manual_out += 1

    def manual_done(self, blocked_ns: int | None, number: int = 1) -> list[TriggerBlocked]:
        """The results of ``number`` commands. ``blocked_ns``: the time of the answer if the gate
        possibly blocked the trigger, else None."""
        self._manual_out = max(0, self._manual_out - number)
        # An answer from before the ``start`` record: its trigger is not in the counts of this
        # run. But a count that waits can be from before that record.
        if blocked_ns is not None and (self._held or blocked_ns >= self._run_ns):
            self._manual.append(blocked_ns)
        return self._release()

    def ended(self, t_ns: int) -> list[TriggerBlocked]:
        """The end of the session: no answer comes any more. The gate possibly blocked a manual
        trigger without an answer."""
        self._manual += [t_ns] * self._manual_out
        self._manual_out = 0
        return self._release()

    def _release(self) -> list[TriggerBlocked]:
        if self._manual_out:
            return []
        held, self._held = self._held, []
        events: list[TriggerBlocked] = []
        for e in held:
            manual = min(e.count, len(self._manual))
            del self._manual[:manual]
            if manual:
                events.append(replace(e, count=manual, source="manual"))
            if e.count > manual:
                events.append(replace(e, count=e.count - manual))
        return events


def _event(t_ns: int, since_ns: int, count: int, state: _Interval) -> TriggerBlocked:
    m = state.main
    return TriggerBlocked(
        t_ns,
        since_ns,
        count,
        state.source,
        m.reason,
        BLOCK_TEXTS[m.reason],
        m.status,
        m.arm_state,
        tuple(state.reasons),
    )
