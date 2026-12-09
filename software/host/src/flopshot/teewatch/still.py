"""Still timer of one camera: how long the ball centre stayed within ``still_px``."""

from __future__ import annotations

import math
from collections import deque

# Positions kept for the still test. The start time of the run is kept apart, so a long run
# (stream mode, 20 frames per second) does not need all its positions.
STILL_MAX_POINTS = 256


class StillTimer:
    """The run of frames with one ball in the zone.

    The ball is still since the oldest position of the run from which on all positions are
    within ``still_px`` of the newest position. A frame without one ball in the zone ends the
    run (``clear``). A gap of more than ``max_gap_s`` since the newest position also ends the
    run (review finding X1): without frames, nothing tells that the ball stayed.
    """

    def __init__(self) -> None:
        self._points: deque[tuple[float, float, float]] = deque(maxlen=STILL_MAX_POINTS)
        self._since: float | None = None

    def clear(self) -> None:
        self._points.clear()
        self._since = None

    def _newest_far(self, x: float, y: float, still_px: float) -> int:
        """Index of the newest kept position farther than ``still_px`` from (x, y), or -1."""
        for i in range(len(self._points) - 1, -1, -1):
            _, px, py = self._points[i]
            if math.dist((x, y), (px, py)) > still_px:
                return i
        return -1

    def _gap(self, t: float, max_gap_s: float) -> bool:
        """True if the newest position is more than ``max_gap_s`` before ``t``."""
        return bool(self._points) and t - self._points[-1][0] > max_gap_s

    def _since_for(self, t: float, x: float, y: float, still_px: float) -> float:
        if not self._points or self._since is None:
            return t
        far = self._newest_far(x, y, still_px)
        if far < 0:
            return self._since
        if far == len(self._points) - 1:
            return t
        return self._points[far + 1][0]

    def add(
        self, t: float, x: float, y: float, still_px: float, max_gap_s: float = math.inf
    ) -> float:
        """Add a position; return the still time (s) at ``t``. A new run starts when the newest
        position is more than ``max_gap_s`` before ``t``."""
        if self._points and t < self._points[-1][0]:
            # A frame older than the newest one: do not change the run, only answer.
            return self.peek(t, x, y, still_px)
        if self._gap(t, max_gap_s):
            self.clear()
        since = self._since_for(t, x, y, still_px)
        far = self._newest_far(x, y, still_px) if self._points else -1
        for _ in range(far + 1):
            self._points.popleft()
        self._since = since
        self._points.append((t, x, y))
        return max(0.0, t - since)

    def peek(
        self, t: float, x: float, y: float, still_px: float, max_gap_s: float = math.inf
    ) -> float:
        """The still time for this position at ``t``, without a change of the run."""
        if self._gap(t, max_gap_s):
            return 0.0
        return max(0.0, t - self._since_for(t, x, y, still_px))
