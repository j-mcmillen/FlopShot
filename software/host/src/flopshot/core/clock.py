"""The app clock (design section 5.1) and small time helpers for the core.

The app uses one clock for all times: ``time.perf_counter_ns()``. ``AppClock`` of the link
package keeps the UTC anchor (the UTC time and the ``perf_counter_ns()`` value, taken
together at the start) and changes app times to UTC text for the files. The core reuses it.

``ManualClock`` is an ``AppClock`` whose time only moves when a test (or a replay) moves it.
"""

from __future__ import annotations

from flopshot.analysis.clockflash import clock_tolerance_us
from flopshot.link.clock import AppClock, ClockRelation, format_utc_us

__all__ = [
    "AppClock",
    "ManualClock",
    "best_relation",
    "controller_utc_text",
    "controller_utc_us",
    "delay_ms",
    "format_utc_us",
    "ns_from_s",
]


class ManualClock(AppClock):
    """An ``AppClock`` for tests: ``now_ns()`` gives the value that the test sets."""

    def __init__(self, start_ns: int = 1_000_000_000, utc_ns: int = 1_797_000_000_000_000_000):
        super().__init__(perf_ns=start_ns, utc_ns=utc_ns)
        self._now_ns = start_ns

    def now_ns(self) -> int:  # type: ignore[override]  # an instance method on purpose
        return self._now_ns

    def set_ns(self, value: int) -> None:
        self._now_ns = value

    def advance(self, seconds: float) -> int:
        self._now_ns += ns_from_s(seconds)
        return self._now_ns


def ns_from_s(seconds: float) -> int:
    return round(seconds * 1e9)


def best_relation(old: ClockRelation | None, new: ClockRelation, now_ns: int) -> ClockRelation:
    """The relation with the smaller error now: ``new``, or ``old`` if the round trip of ``new``
    was long (the computer or the link was busy, issue #561). The error is half the round trip plus
    the drift of the clocks since the measurement. Thus an old relation does not stay for long.

    ``old`` stays only if the two relations agree within their errors. Else the clock of the app or
    of the controller made a step: a sleep of the computer stops the app clock on some systems.
    The round trip and the age do not show this, and only ``new`` is then correct."""
    if old is None or (old.boot, old.generation) != (new.boot, new.generation):
        return new

    def error_us(relation: ClockRelation) -> float:
        return clock_tolerance_us(relation.rtt_ns / 1000, relation.age_s(now_ns))

    old_us, new_us = error_us(old), error_us(new)
    if abs(new.offset_ns - old.offset_ns) / 1000 > old_us + new_us:
        return new
    return old if old_us < new_us else new


def controller_utc_us(relation: ClockRelation, controller_us: int, clock: AppClock) -> int:
    """A controller time as UTC microseconds, through the app clock."""
    return clock.utc_us(relation.to_app_ns(controller_us))


def controller_utc_text(relation: ClockRelation, controller_us: int, clock: AppClock) -> str:
    return format_utc_us(controller_utc_us(relation, controller_us, clock))


def delay_ms(later_utc_us: int, earlier_utc_us: int) -> float:
    """``later - earlier`` in milliseconds, rounded to 1 us (shot record ``frame_delay_ms``)."""
    return round((later_utc_us - earlier_utc_us) / 1000, 3)
