"""The count of the calibration flash sequences of the last 60 s (firmware rule R14 (b);
docs/safety.md section 2.5, issue #558). ``core/board_capture.py`` asks it before each sequence,
thus the app does not ask for more sequences than the firmware permits. The firmware stays the
protection: it has its own count, and this one changes nothing in it.

Each time is later than the true start of its sequence (the arrival of a record, or the end of the
wait for it), and the firmware examines its limit after the app did. Thus this count is never too
small for the sequences that the app knows. The start record of each command also tells the count of
the firmware (``used``): the core adds the sequences that it does not know, for example from before
a restart of the app. No thread."""

from __future__ import annotations

from flopshot.link.protocol import Cal, CalFrame

#: The limit of the firmware (``STROBE_CAL_WINDOW_MAX``, ``STROBE_CAL_WINDOW_US``).
FLASH_MAX = 16
#: 60 s, and 0.1 s for the difference of the two clocks.
FLASH_WINDOW_NS = 60_100_000_000


class FlashLimit:
    def __init__(self) -> None:
        self._times: list[int] = []
        #: The core asked for a sequence of the board, and its record did not come yet.
        self._asked = False

    def _count(self, now: int) -> int:
        self._times = [t for t in self._times if now - t < FLASH_WINDOW_NS]
        return len(self._times)

    def asked(self, now: int) -> None:
        """The core asks for one sequence now."""
        self.ended(now)
        self._asked = True

    def ended(self, now: int, refused: bool = False) -> None:
        """The wait for the sequence ended. Without its record it counts too (a lost record), but
        not if the firmware ``refused`` it."""
        if self._asked and not refused:
            self._times.append(now)
        self._asked = False

    def on_record(self, rec: Cal | CalFrame, now: int) -> None:
        """Each record of calibration frames, also those of a session calibration."""
        if isinstance(rec, CalFrame):
            if rec.flash_us:
                self._times.append(now)
                self._asked = False
        elif rec.ev == "start" and rec.used is not None:
            self._times += [now] * (rec.used - self._count(now))

    def free_ns(self, count: int, now: int) -> int:
        """When ``count`` more sequences are permitted (``now``: at once)."""
        over = self._count(now) + self._asked + count - FLASH_MAX
        if over <= 0:
            return now
        return (self._times[over - 1] if over <= len(self._times) else now) + FLASH_WINDOW_NS


__all__ = ["FLASH_MAX", "FLASH_WINDOW_NS", "FlashLimit"]
