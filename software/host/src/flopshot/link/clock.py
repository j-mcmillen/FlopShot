"""The app clock and the relation to the controller clock.

Design section 5.1: the app uses ``time.perf_counter_ns()`` for all times. At the start it
records the UTC time and the ``perf_counter_ns()`` value together (the UTC anchor), and uses
them to change each time to UTC for the files.

Controller link section 7.2: the relation between the controller clock (``esp_timer``, us)
and the app clock comes from ``clock`` requests. The result with the shortest round trip
is kept. Its error is approximately half the round-trip time.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def format_utc_us(utc_us: int) -> str:
    """UTC microseconds since 1970 as ISO 8601 with microseconds, e.g. 2026-12-20T19:30:05.123456Z.

    Integer arithmetic only, so no rounding error.
    """
    return (_EPOCH + timedelta(microseconds=utc_us)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_utc(text: str) -> int:
    """The inverse of ``format_utc_us``: UTC microseconds since 1970."""
    dt = datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)
    delta = dt - _EPOCH
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


class AppClock:
    """``perf_counter_ns()`` with a UTC anchor. One instance for the whole app.

    ``perf_ns`` and ``utc_ns`` can be given for tests.
    """

    def __init__(self, perf_ns: int | None = None, utc_ns: int | None = None) -> None:
        self.anchor_perf_ns = time.perf_counter_ns() if perf_ns is None else perf_ns
        self.anchor_utc_ns = time.time_ns() if utc_ns is None else utc_ns

    @staticmethod
    def now_ns() -> int:
        """The app time: ``time.perf_counter_ns()``."""
        return time.perf_counter_ns()

    def utc_us(self, app_ns: int) -> int:
        """An app time as UTC microseconds since 1970."""
        return (self.anchor_utc_ns + (app_ns - self.anchor_perf_ns)) // 1000

    def utc_text(self, app_ns: int) -> str:
        """An app time as ISO 8601 UTC text (shot record format, section 4.2)."""
        return format_utc_us(self.utc_us(app_ns))


@dataclass(frozen=True, slots=True)
class ClockSample:
    """One ``clock`` request: app times before the send and at the reception of the ack."""

    t1_ns: int
    t2_ns: int
    now_us: int

    @property
    def rtt_ns(self) -> int:
        return self.t2_ns - self.t1_ns

    @property
    def mid_ns(self) -> int:
        return (self.t1_ns + self.t2_ns) // 2

    @property
    def offset_ns(self) -> int:
        """App time minus controller time, in ns."""
        return self.mid_ns - self.now_us * 1000


@dataclass(frozen=True, slots=True)
class ClockRelation:
    """The relation of the controller clock to the app clock.

    ``app_ns = controller_us * 1000 + offset_ns``. The error is approximately ``rtt_ns / 2``.
    """

    offset_ns: int
    rtt_ns: int
    measured_ns: int  # app time of the best sample (middle of its round trip)
    tries: int  # requests sent
    good: int  # acks received
    boot: int | None  # the boot value of the controller at the measurement
    generation: int  # restart generation of the client at the measurement

    @classmethod
    def from_samples(
        cls, samples: list[ClockSample], tries: int, boot: int | None, generation: int
    ) -> ClockRelation:
        if not samples:
            raise ValueError("no clock samples")
        best = min(samples, key=lambda s: s.rtt_ns)
        return cls(
            offset_ns=best.offset_ns,
            rtt_ns=best.rtt_ns,
            measured_ns=best.mid_ns,
            tries=tries,
            good=len(samples),
            boot=boot,
            generation=generation,
        )

    def to_app_ns(self, controller_us: int) -> int:
        """A controller time as app time (``perf_counter_ns`` scale)."""
        return controller_us * 1000 + self.offset_ns

    def to_utc_us(self, controller_us: int, clock: AppClock) -> int:
        return clock.utc_us(self.to_app_ns(controller_us))

    def age_s(self, now_ns: int) -> float:
        return (now_ns - self.measured_ns) / 1e9

    def to_record(self, clock: AppClock) -> dict[str, int | str]:
        """The ``clock`` object of shot.json (shot record format, section 5.3)."""
        offset_us = clock.utc_us(self.measured_ns) - (self.measured_ns - self.offset_ns) // 1000
        return {
            "offset_us": offset_us,
            "rtt_us": self.rtt_ns // 1000,
            "measured_utc": clock.utc_text(self.measured_ns),
        }
