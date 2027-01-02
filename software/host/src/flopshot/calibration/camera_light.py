"""Does one camera give much less light than the other one (issue #680)?

No camera, no thread, no Qt.

At the bench on 1 January 2027, camera B gave approximately 40 % of the light of camera A, with the
same settings, until the two cameras were disconnected and connected again. A larger gain did not
change its pictures. The two cameras see the same flashes, thus the app compares the mean levels of
their frames.

- ``light_warning``: the rule for the levels of the same flashes (a list for each camera).
- ``board_level``, ``board_pair``: the levels for this rule while a person holds a board. Each
  camera has another part of the board in its picture, thus the mean levels are different with two
  good cameras too. But the two cameras see the white squares with the same light.
- ``LightWatch``: the same rule for the watch flashes of a session, one picture after the other.
- ``dark_cause``: the same rule for the frames of a shot, where the frames of the two cameras are
  not pairs.

If the dark camera has a shorter exposure or a smaller gain than the other one, the texts of
``light_warning`` and of ``LightWatch`` name this as the probable cause. The remedy "disconnect" is
then wrong.
"""

from __future__ import annotations

import statistics
from collections import deque
from collections.abc import Mapping, Sequence
from typing import Any, NamedTuple

import numpy as np

from flopshot.cameras.interface import CameraId

#: A camera is dark when it has less than this part of the light of the other one.
DARK_RATIO = 0.7
#: ``LightWatch``: the light is equal again from this part on. The distance from ``DARK_RATIO``
#: prevents a warning again and again when the light is near the limit.
EQUAL_RATIO = 0.85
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
#: ``board_level``: the level of the white squares is this percentile of the pixels. The board is
#: smaller than 2 % of the picture only farther away than the targets.
WHITE_PERCENTILE = 98
#: The picture has a bright part (a board) when this level has this many times the mean level, or
#: more. The pictures of the bench (30 December 2026) had 2 to 4.
WHITE_MIN = 1.5
#: A level of white squares from this on does not tell the light: the pixels are at their limit.
WHITE_MAX = 250.0
#: ``board_level`` uses each 8th pixel of each 8th row.
LEVEL_STEP = 8

#: The settings of each camera, as the core knows them.
Settings = Mapping[CameraId, Mapping[str, Any] | None]


class BoardLevel(NamedTuple):
    """The levels of one picture (0 to 255): the mean, and the white squares."""

    mean: float
    white: float

    @property
    def board(self) -> bool:
        return self.white >= WHITE_MIN * self.mean and self.white > 0


def board_level(image: np.ndarray) -> BoardLevel:
    small = image[::LEVEL_STEP, ::LEVEL_STEP]
    return BoardLevel(float(small.mean()), float(np.percentile(small, WHITE_PERCENTILE)))


def board_pair(a: BoardLevel, b: BoardLevel) -> tuple[float, float] | None:
    """The levels of the two cameras for ``light_warning``, from their pictures of one flash: the
    white squares, or without a board the mean levels. None: the pair does not count, because only
    one camera has a board in its picture, or the white squares are at their limit."""
    if a.board != b.board or max(a.white, b.white) >= WHITE_MAX:
        return None
    return (a.white, b.white) if a.board else (a.mean, b.mean)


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


def _settings_cause(dark: CameraId, settings: Settings | None) -> str:
    """The text when the dark camera has a shorter exposure or a smaller gain, or ""."""
    mine, its = ((settings or {}).get(c) or {} for c in (dark, "a" if dark == "b" else "b"))
    less = []
    for key, name in (("exposure", "exposure"), ("gain", "gain")):
        low, high = mine.get(key), its.get(key)
        if isinstance(low, int | float) and isinstance(high, int | float) and low < high:
            less.append(f"{name} {low:g}, the other camera {high:g}")
    if not less:
        return ""
    return (
        f"Probable cause: camera {dark.upper()} has other settings ({'; '.join(less)}). Give the "
        "two cameras the same settings."
    )


def _text(
    dark: CameraId, part: float, settings: Settings | None = None, board: bool = False
) -> str:
    """``part``: the light of the dark camera / the light of the other one."""
    name, other = ("B", "A") if dark == "b" else ("A", "B")
    cause = _settings_cause(dark, settings)
    if board:
        text = (
            f"Camera {name} is possibly darker than camera {other}: with the same flashes, the "
            f"bright parts of its pictures have approximately {100 * part:.0f} % of the brightness."
        )
        return f"{text} " + (
            cause
            or "The position of the board can also cause this. Continue with the pictures. If the "
            f"warning comes at the next start too, end the pictures, then examine camera {name}: "
            "it possibly needs a new connection."
        )
    remedy = cause or f"Disconnect camera {name} and connect it again."
    return (
        f"Camera {name} is much darker than camera {other}: with the same flashes, its pictures "
        f"have approximately {100 * part:.0f} % of the brightness. {remedy}"
    )


def light_warning(
    levels_a: Sequence[float],
    levels_b: Sequence[float],
    *,
    settings: Settings | None = None,
    board: bool = False,
) -> str | None:
    """The warning when one camera has less than ``DARK_RATIO`` of the light of the other one.

    The mean levels (0 to 255) of the frames of the two cameras for the same flashes, in the same
    sequence. The median of the ratios counts, from ``PAIRS_MIN`` pairs on. A pair with two dark
    frames (``LEVEL_MIN``) does not count. ``settings``: the settings of the cameras (module text).
    ``board``: a person holds a board, and the levels are those of ``board_pair``. The text then
    tells "possibly", and it does not ask to disconnect a camera during the pictures."""
    ratios = _ratios(levels_a, levels_b)
    if len(ratios) < PAIRS_MIN:
        return None
    ratio = statistics.median(ratios)
    dark = _dark(ratio)
    return None if dark is None else _text(dark, _part(dark, ratio), settings, board)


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

    def add(
        self,
        camera: CameraId,
        flash_ns: int,
        level: float,
        lit: bool = True,
        settings: Settings | None = None,
    ) -> str | None:
        """What a camera shows of one watch flash: the level of its lit frame, or with ``lit``
        False the level of its brightest frame. The text of the warning when the state changed to
        "one camera is dark" (also when it is now the other camera), "" when the light is equal
        again, else None. ``settings``: the settings of the cameras (module text)."""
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
        return self._judge(settings)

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

    def _judge(self, settings: Settings | None) -> str | None:
        ratio = self._ratio()
        if ratio is None:
            return None
        dark = _dark(ratio)
        if dark is not None and dark != self.dark:
            self.dark = dark
            return _text(dark, _part(dark, ratio), settings)
        if self.dark is not None and _dark(ratio, EQUAL_RATIO) is None:
            self.dark = None
            return ""
        return None


class _Seen(NamedTuple):
    t_ns: int
    level: float
    lit: bool
