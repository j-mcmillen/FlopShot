"""Does one camera give much less light than the other one (issue #680)?

No camera, no thread, no Qt.

At the bench on 1 January 2027, camera B gave approximately 40 % of the light of camera A, with the
same settings, until the two cameras were disconnected and connected again. A larger gain did not
change its pictures. The two cameras see the same flashes, thus the app compares the mean levels of
their frames.

- ``light_warning``: the rule for the levels of the same flashes (a list for each camera).
- ``LightWatch``: the same rule for the watch flashes of a session, one picture after the other.
- ``dark_cause``: the same rule for the frames of a shot, where the frames of the two cameras are
  not pairs.
"""

from __future__ import annotations

import statistics
from collections import deque
from collections.abc import Sequence
from typing import NamedTuple

from flopshot.cameras.interface import CameraId

#: A camera is dark when it has less than this part of the light of the other one.
DARK_RATIO = 0.7
#: ``LightWatch``: the light is equal again from this part on. The distance from ``DARK_RATIO``
#: prevents a warning again and again when the light is near the limit.
EQUAL_RATIO = 0.8
#: A frame is dark below this mean level (grey levels). A pair of two dark frames does not count.
LEVEL_MIN = 0.5
#: The rule needs this number of pairs or more.
PAIRS_MIN = 4
#: ``LightWatch``: the last pairs that count (4 s of watch flashes), and the smallest number of
#: pairs with light in the two cameras for a decision. A person who walks through the picture does
#: not fill them.
WATCH_PAIRS = 40
WATCH_PAIRS_MIN = 10
#: ``LightWatch``: with fewer such pairs, a camera is examined when the other one has light in this
#: number of pairs or more, and it has light in less than this part of them (a good one: 0.7).
WATCH_ONE_MIN = 20
WATCH_SEEN_MIN = 0.25
#: ``LightWatch``: older pairs do not count. The watch flashes of one arm can end after 2 s (the
#: ball gate opens), thus the pairs of some arms count together.
WATCH_AGE_NS = 120_000_000_000
#: ``LightWatch``: two cameras with a smaller time between them have the light of the same watch
#: flash. The flashes come each 105 ms. In stream mode the two cameras have the same time (the
#: flash), in trigger mode the times of their frames.
SAME_FLASH_NS = 40_000_000


def _ratios(levels_a: Sequence[float], levels_b: Sequence[float]) -> list[float]:
    """Light of B / light of A for each pair that counts (infinite: A has no light)."""
    return [
        b / a if a > 0 else float("inf")
        for a, b in zip(levels_a, levels_b, strict=True)
        if a >= LEVEL_MIN or b >= LEVEL_MIN
    ]


def _dark(ratio: float, limit: float = DARK_RATIO) -> CameraId | None:
    if ratio < limit:
        return "b"
    return "a" if ratio * limit > 1.0 else None


def _part(dark: CameraId, ratio: float) -> float:
    return ratio if dark == "b" else 1.0 / ratio


def _text(dark: CameraId, part: float) -> str:
    """``part``: the light of the dark camera / the light of the other one."""
    name, other = ("B", "A") if dark == "b" else ("A", "B")
    return (
        f"Camera {name} is much darker than camera {other}: with the same flashes, its pictures "
        f"have approximately {100 * part:.0f} % of the brightness. Disconnect camera {name} and "
        "connect it again."
    )


def light_warning(levels_a: Sequence[float], levels_b: Sequence[float]) -> str | None:
    """The warning when one camera has less than ``DARK_RATIO`` of the light of the other one, else None.

    The mean levels (0 to 255) of the frames of the two cameras for the same flashes, in the same
    sequence. The median of the ratios counts, from ``PAIRS_MIN`` pairs on. A pair with two dark
    frames (``LEVEL_MIN``) does not count."""
    ratios = _ratios(levels_a, levels_b)
    if len(ratios) < PAIRS_MIN:
        return None
    ratio = statistics.median(ratios)
    dark = _dark(ratio)
    return None if dark is None else _text(dark, _part(dark, ratio))


def dark_cause(
    levels: Sequence[float], other: Sequence[float], other_lit: int, camera: CameraId
) -> str:
    """Why the frames of ``camera`` in a shot have no flash times: the light of the camera, or ""
    when it is not much darker.

    ``levels``, ``other``: the levels of all the frames of the shot of this camera and of the other
    one. ``other_lit``: how many frames of the other camera have light. The exposures of the two
    cameras do not start together, thus the brightest frames of the one are compared with the
    brightest frames of the other, in their sequence."""
    count = min(other_lit, len(levels), len(other))
    mine, its = (sorted(v, reverse=True)[:count] for v in (levels, other))
    ratios = _ratios(its, mine)  # the light of this camera / that of the other one
    if len(ratios) < PAIRS_MIN or (part := statistics.median(ratios)) >= DARK_RATIO:
        return ""
    text = _text(camera, part)
    return f"Probable cause: {text[0].lower()}{text[1:]}"


class LightWatch:
    """The rule for the watch flashes of a session, as they come. One user, one thread.

    A watch flash can come between two exposures of a camera (approximately 1 of 4): then no frame
    of this camera has its light, also when the camera is good. Thus the pairs with light in the two
    cameras count first. But the light of a dark camera can be too small for the search of the lit
    frame (1 grey level). Thus a camera that almost never has light in the flashes that the other
    camera sees is dark too."""

    def __init__(self) -> None:
        self._waiting: dict[CameraId, _Seen | None] = {"a": None, "b": None}
        self._pairs: deque[dict[CameraId, _Seen]] = deque(maxlen=WATCH_PAIRS)
        #: The camera that the last text named, or None.
        self.dark: CameraId | None = None

    def add(self, camera: CameraId, flash_ns: int, level: float, lit: bool = True) -> str | None:
        """What a camera shows of one watch flash: the level of its lit frame, or with ``lit``
        False the level of its brightest frame. The text of the warning when the state changed to
        "one camera is dark" (also when it is now the other camera), "" when the light is equal
        again, else None."""
        new = _Seen(flash_ns, level, lit)
        other: CameraId = "b" if camera == "a" else "a"
        found = self._waiting[other]
        if found is None or abs(found.t_ns - flash_ns) > SAME_FLASH_NS:
            self._waiting[camera] = new
            return None
        self._waiting[other] = None
        self._pairs.append({camera: new, other: found})
        while flash_ns - self._pairs[0][camera].t_ns > WATCH_AGE_NS:
            self._pairs.popleft()
        return self._judge()

    def _ratio(self) -> float | None:
        """Light of B / light of A, or None: not known."""
        both = [p for p in self._pairs if p["a"].lit and p["b"].lit]
        if len(both) < WATCH_PAIRS_MIN:
            for one, other in (("a", "b"), ("b", "a")):
                both = [p for p in self._pairs if p[one].lit]
                seen = sum(p[other].lit for p in both)
                if len(both) >= WATCH_ONE_MIN and seen < WATCH_SEEN_MIN * len(both):
                    break
            else:
                return None
        ratios = _ratios([p["a"].level for p in both], [p["b"].level for p in both])
        return statistics.median(ratios) if ratios else None

    def _judge(self) -> str | None:
        ratio = self._ratio()
        if ratio is None:
            return None
        dark = _dark(ratio)
        if dark is not None and dark != self.dark:
            self.dark = dark
            return _text(dark, _part(dark, ratio))
        if self.dark is not None and _dark(ratio, EQUAL_RATIO) is None:
            self.dark = None
            return ""
        return None


class _Seen(NamedTuple):
    t_ns: int
    level: float
    lit: bool
