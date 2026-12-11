"""The flash pattern of one camera trigger (frame).

vision-design.md sections 5.1 and 6.3, controller-link.md section 7.7: 1 to 16 flashes, equal
intervals (``flash_period_us``) or a list of offsets from the first flash
(``flash_offsets_us``), one flash width (``flash_width_us``). Times are microseconds of the
controller clock. The time of the images of a flash is ``start_us + width_us / 2``.
"""

from __future__ import annotations

from dataclasses import dataclass

from flopshot.synth.constants import (
    FLASH_COUNT_DEFAULT,
    FLASH_COUNT_MAX,
    FLASH_GAP_MIN_US,
    FLASH_PERIOD_DEFAULT_US,
    FLASH_SEQUENCE_MAX_US,
    FLASH_WIDTH_DEFAULT_US,
)


@dataclass(frozen=True, slots=True)
class Flash:
    """One flash (vision-design.md section 6.3, same field names)."""

    frame: int
    flash: int
    start_us: int
    t_us: float
    width_us: int

    @property
    def end_us(self) -> int:
        return self.start_us + self.width_us


@dataclass(frozen=True, slots=True)
class FlashPattern:
    """The flashes of one frame.

    ``first_us`` is the start of the first flash (the first value of ``flash_us`` of the frame,
    shot record format section 5.4). ``offsets_us``, if given, replaces ``period_us`` and
    ``count``: the start of each flash after the first flash, beginning with 0.
    """

    first_us: int
    count: int = FLASH_COUNT_DEFAULT
    period_us: int = FLASH_PERIOD_DEFAULT_US
    width_us: int = FLASH_WIDTH_DEFAULT_US
    offsets_us: tuple[int, ...] | None = None
    frame: int = 0

    def __post_init__(self) -> None:
        offsets = self.offsets()
        if not 1 <= len(offsets) <= FLASH_COUNT_MAX:
            raise ValueError(f"the flash count must be 1 to {FLASH_COUNT_MAX}")
        if self.offsets_us is not None and len(self.offsets_us) != self.count:
            object.__setattr__(self, "count", len(self.offsets_us))
        if offsets[0] != 0:
            raise ValueError("the first offset must be 0")
        if self.width_us < 1:
            raise ValueError("the flash width must be 1 us or more")
        for a, b in zip(offsets, offsets[1:], strict=False):
            if b - (a + self.width_us) < FLASH_GAP_MIN_US:
                raise ValueError(
                    f"the gap from the end of one flash to the next must be {FLASH_GAP_MIN_US} us"
                    " or more (controller-link.md section 7.7)"
                )
        if offsets[-1] + self.width_us > FLASH_SEQUENCE_MAX_US:
            raise ValueError("the flashes must be in 500 ms (controller-link.md section 7.7)")

    def offsets(self) -> tuple[int, ...]:
        if self.offsets_us is not None:
            return tuple(int(v) for v in self.offsets_us)
        return tuple(i * int(self.period_us) for i in range(int(self.count)))

    def flashes(self) -> tuple[Flash, ...]:
        return tuple(
            Flash(
                frame=self.frame,
                flash=i,
                start_us=int(self.first_us) + off,
                t_us=int(self.first_us) + off + self.width_us / 2.0,
                width_us=int(self.width_us),
            )
            for i, off in enumerate(self.offsets())
        )

    def flash_us(self) -> list[int]:
        """The list ``flash_us`` of the frame (shot record format section 5.4)."""
        return [f.start_us for f in self.flashes()]


def pattern_around_launch(
    launch_us: float,
    *,
    before: int = 1,
    after: int = 2,
    period_us: int = FLASH_PERIOD_DEFAULT_US,
    width_us: int = FLASH_WIDTH_DEFAULT_US,
    first_after_us: float = 300.0,
    frame: int = 0,
) -> FlashPattern:
    """Equal intervals with ``before`` flashes before the launch and ``after`` after it.

    The image time of the first flash after the launch is ``launch_us + first_after_us``
    (rounded to whole microseconds for the flash start).
    """
    if before < 0 or after < 0 or before + after < 1:
        raise ValueError("before and after must give 1 flash or more")
    if before and period_us - first_after_us <= width_us / 2:
        raise ValueError("first_after_us leaves no flash before the launch")
    t_first_after = launch_us + first_after_us - width_us / 2.0
    first = round(t_first_after - before * period_us)
    return FlashPattern(
        first_us=int(first),
        count=before + after,
        period_us=period_us,
        width_us=width_us,
        frame=frame,
    )
