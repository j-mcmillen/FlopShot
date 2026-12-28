"""The stream frame that has the light of a watch flash (issue #527). Pure code, Qt-free.

The cameras in stream mode expose all the time and ignore the trigger of the watch frames. The
watch flash comes at a fixed time, thus it is in one frame of a camera, or in none: it can come
between two exposures (approximately 1 of 4 flashes in the trial with the real cameras), and a
frame can be lost. The time from the flash to its frame is not known, but it is less than the time
between two watch flashes. Thus the stream frames of a camera are divided into windows: one window
for each watch flash. In each window, the lit frame is the one that is brighter than its two
neighbours.
"""

from __future__ import annotations

from collections.abc import Sequence

from flopshot.cameras.interface import Frame
from flopshot.core.stream import mean_level

#: A frame is lit if its mean level is this much (grey levels) above the frame before it and the
#: frame after it. In the trial with the real cameras, a watch flash of 40 us gave 6 levels above
#: dark frames of 0. The limit is lower: an empty dark mat gives less light than the fixture.
WATCH_LIGHT_MIN = 1.0


def lit_frame(
    frames: Sequence[Frame],
    first: int,
    expected_ns: int | None = None,
    limit: float = WATCH_LIGHT_MIN,
) -> int | None:
    """The index of the frame with the light of the watch flash, or None.

    ``first``: the first frame that can be it (the frames before it are only neighbours).
    ``expected_ns``: where the light was in the windows before: the search starts there, so that
    it does not measure each frame (approximately 2 ms for one frame of the real cameras).
    """
    levels: dict[int, float | None] = {}

    def level(k: int) -> float | None:
        if k not in levels:
            levels[k] = mean_level(frames[k].payload)
        return levels[k]

    order = list(range(first, len(frames)))
    if expected_ns is not None:
        order.sort(key=lambda k: abs(frames[k].t_ns - expected_ns))
    for k in order:
        value = level(k)
        if value is None or value < limit:
            continue
        around = [level(j) for j in (k - 1, k + 1) if 0 <= j < len(frames)]
        dark = [v for v in around if v is not None]
        if dark and value - max(dark) >= limit:
            return k
    return None
