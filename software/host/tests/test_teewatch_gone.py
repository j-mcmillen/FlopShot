"""Tee watcher: the ball-gone check after a shot (``TeeWatcher.gone``)."""

from __future__ import annotations

import core_set
import pytest
from tee_scenes import IN_ZONE, MM_PER_PX, PERIOD_S, config, feed_pairs, scene

from flopshot.teewatch import TeeStatus, TeeWatcher
from flopshot.teewatch import watcher as watcher_module

#: The scenes are kept for the module (tests/conftest.py).
pytestmark = pytest.mark.usefixtures("cached_tee_scenes")
#: The scenes of the core set of frames come from their files (tests/core_set.py).
STORED_TEE_SCENES = core_set.tee_image

# The core feeds the first 0.5 s of watch frames: 5 (unlit, lit) pairs, 5 lit frames for each
# camera, 10 frames for the check.
PAIRS = 5


def placed_watcher(**changes: object) -> tuple[TeeWatcher, TeeStatus, float]:
    """A watcher with a still ball at IN_ZONE; the status at the gate opening; then reset."""
    w = TeeWatcher(config(**changes))
    t, _ = feed_pairs(w, 0.0, 11, [IN_ZONE])
    before = w.status(t)
    assert before.state == "placed"
    w.reset()
    return w, before, t + 3.0


def test_ball_gone() -> None:
    w, before, t = placed_watcher()
    feed_pairs(w, t, PAIRS, None)
    result = w.gone(before)
    assert result.state == "gone"
    assert result.frames == 10
    assert result.reason == "No ball at the tee position in 10 frames"


def test_ball_still_there() -> None:
    w, before, t = placed_watcher()
    feed_pairs(w, t, PAIRS, [IN_ZONE])
    result = w.gone(before)
    assert result.state == "still_there"
    assert result.frames == 10
    assert result.reason == "Ball at the tee position in 10 of 10 frames"


def test_ball_moved_a_little_is_still_there() -> None:
    w, before, t = placed_watcher()
    shift = 3.0 / MM_PER_PX  # 3 mm
    feed_pairs(w, t, PAIRS, [(IN_ZONE[0] + shift, IN_ZONE[1])])
    assert w.gone(before).state == "still_there"


def test_ball_that_fell_from_the_tee_is_gone() -> None:
    # The ball fell 10 mm lower (still in the zone): not at the tee position.
    w, before, t = placed_watcher()
    drop = 10.0 / MM_PER_PX
    feed_pairs(w, t, PAIRS, [(IN_ZONE[0], IN_ZONE[1] + drop)], tee=False)
    assert w.gone(before).state == "gone"


def test_mixed_frames_are_unknown() -> None:
    w, before, t = placed_watcher()
    t, _ = feed_pairs(w, t, 2, [IN_ZONE])
    feed_pairs(w, t, 3, None)
    result = w.gone(before)
    assert result.state == "unknown"
    assert result.reason == "Ball at the tee position in 4 of 10 frames"


def test_most_frames_with_the_ball_is_still_there() -> None:
    w, before, t = placed_watcher()
    t, _ = feed_pairs(w, t, 3, [IN_ZONE])
    feed_pairs(w, t, 2, None)
    result = w.gone(before)
    assert result.state == "still_there"
    assert result.reason == "Ball at the tee position in 6 of 10 frames"


def test_dark_frames_are_unknown() -> None:
    w, before, t = placed_watcher()
    feed_pairs(w, t, PAIRS, [IN_ZONE], strobe=0, mat_strobe=0)
    result = w.gone(before)
    assert result.state == "unknown"
    # The first lit frame of each camera is not judged (flash_seen None): it is searched.
    assert result.reason == "No light in the tee zone in 8 of 10 frames"


def test_no_frames_is_unknown() -> None:
    w, before, _ = placed_watcher()
    result = w.gone(before)
    assert result.state == "unknown"
    assert result.frames == 0
    assert TeeWatcher().gone(None).state == "unknown"


def test_too_few_frames_is_unknown() -> None:
    w, before, t = placed_watcher()
    feed_pairs(w, t, 1, None)
    result = w.gone(before)
    assert result.state == "unknown"
    assert result.reason == "Only 2 frames with light"


def test_without_before_the_zone_is_the_tee_position() -> None:
    w, _, t = placed_watcher()
    feed_pairs(w, t, PAIRS, [IN_ZONE])
    result = w.gone(None)
    assert result.state == "still_there"
    assert result.reason == "Ball in the zone in 10 of 10 frames"
    w.reset()
    feed_pairs(w, t + 1.0, PAIRS, None)
    assert w.gone(None).reason == "No ball in the zone in 10 frames"


def test_unlit_frames_do_not_count() -> None:
    w, before, t = placed_watcher()
    for i in range(PAIRS):
        for cam in "ab":
            w.feed(cam, t + i * PERIOD_S, scene([IN_ZONE], lit=False, seed=i), False)
    assert w.gone(before).frames == 0


def test_stream_frames_count() -> None:
    w = TeeWatcher(config(lit=False))
    t = 0.0
    for i in range(30):
        img = scene([IN_ZONE] if i < 21 else [], lit=False, ambient=30, ball_ambient=140, seed=i)
        for cam in "ab":
            w.feed(cam, t, img, None)
        if i == 20:
            before = w.status(t)
            assert before.state == "placed"
            w.reset()
        t += PERIOD_S
    result = w.gone(before)
    assert result.state == "gone"
    assert result.frames == 18


def test_only_the_first_frames_after_the_reset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(watcher_module, "GONE_MAX_FRAMES", 4)
    w, before, t = placed_watcher()
    t, _ = feed_pairs(w, t, 2, None)
    feed_pairs(w, t, 3, [IN_ZONE])
    result = w.gone(before)
    assert result.state == "gone"
    assert result.frames == 4


def test_no_zone_is_unknown() -> None:
    assert TeeWatcher().gone(None).reason == "No camera has a tee zone"
