"""Tee watcher: a ball with dark marks in the tee zone preview of the setup preview (issue #135).

The preview gives stream frames (``lit`` None) to the detector (``ui.tee_zone.PreviewDetector``)
and measures the reference radius of the ball from its views (``ui/tee_step.py``: the median
of the recent radii). A marked ball gives the same state, the same position and the same
radius as the plain ball. Qt is imported (``ui.tee_zone``), no window is made.
"""

from __future__ import annotations

import math

import cv2
import numpy as np
import pytest
from tee_scenes import BALL_R, IN_ZONE, config, scene

from flopshot.teewatch import TeeWatcher
from flopshot.ui import tee_zone

#: The dots of ``test_teewatch_marked.CENTRE`` (dx, dy, radius in units of the ball radius).
DOTS = ((0.0, 0.0, 0.13), (0.45, -0.3, 0.08), (-0.5, 0.2, 0.08), (0.1, 0.55, 0.13), (0.9, 0.3, 0.1))


def frame(i: int, albedo: float | None) -> np.ndarray:
    """A stream frame: the ball lit (``scene`` with ``lit``), with dots of ``albedo``
    (None: the plain ball)."""
    img = scene([IN_ZONE], lit=True, seed=i).astype(np.float64)
    if albedo is not None:
        bx, by = IN_ZONE
        dark = 4.0 + albedo * (160.0 - 4.0)
        for dx, dy, dr in DOTS:
            centre = (round((bx + dx * BALL_R) * 16), round((by + dy * BALL_R) * 16))
            cv2.circle(img, centre, round(dr * BALL_R * 16), dark, -1, cv2.LINE_AA, 4)
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)


def preview_views(albedo: float | None) -> list:
    # A fixed clock: on a slow computer the preview feeds less often, and a view is then None.
    pd = tee_zone.PreviewDetector(TeeWatcher(), timer=lambda: 0.0)
    base = config()
    pd.configure(base, base.zones)
    views = []
    for i in range(12):
        view = pd.feed("a", 0.25 * i, frame(i, albedo))
        assert view is not None
        views.append(view)
    return views


@pytest.mark.parametrize("albedo", [0.08, 0.3, 0.5])
def test_the_preview_shows_the_marked_ball_as_the_plain_ball(albedo: float) -> None:
    plain = preview_views(None)
    marked = preview_views(albedo)
    assert [v.state for v in marked] == [v.state for v in plain]
    assert marked[-1].state == "still"
    for m, p in zip(marked, plain, strict=True):
        assert m.ball is not None and p.ball is not None
        assert math.dist((m.ball.x, m.ball.y), (p.ball.x, p.ball.y)) <= 0.6
        assert abs(m.ball.r - p.ball.r) <= 0.03 * BALL_R
    # The reference radius that the preview measures (the median of the recent radii).
    r_marked = float(np.median([v.ball.r for v in marked]))
    r_plain = float(np.median([v.ball.r for v in plain]))
    assert abs(r_marked - r_plain) <= 0.03 * r_plain
    assert (
        tee_zone.view_text(marked[-1]).split(",")[0] == tee_zone.view_text(plain[-1]).split(",")[0]
    )
