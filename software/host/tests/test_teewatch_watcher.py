"""Tee watcher: the states, the still timing, stale, the hint, the mm offset and flash_seen."""

from __future__ import annotations

import core_set
import pytest
from tee_scenes import (
    BALL_R,
    IN_ZONE,
    MM_PER_PX,
    PERIOD_S,
    ZONE,
    config,
    feed_pairs,
    scene,
)

from flopshot.teewatch import TeeView, TeeWatchConfig, TeeWatcher, TeeZone
from flopshot.teewatch.types import TeeWatcherLike

#: The scenes are kept for the module (tests/conftest.py).
pytestmark = pytest.mark.usefixtures("cached_tee_scenes")
#: The scenes of the core set of frames come from their files (tests/core_set.py).
STORED_TEE_SCENES = core_set.tee_image


def watcher(**changes: object) -> TeeWatcher:
    return TeeWatcher(config(**changes))


def test_implements_the_interface() -> None:
    w: TeeWatcherLike = TeeWatcher()
    assert isinstance(w, TeeWatcher)
    assert TeeWatcher().status(0.0).state == "off"


def test_no_zone_is_off() -> None:
    w = TeeWatcher(TeeWatchConfig())
    view = w.feed("a", 0.0, scene([IN_ZONE], lit=True), True)
    assert view.state == "no_ball"
    status = w.status(0.0)
    assert status.state == "off"
    assert status.hint == ""
    assert status.views == {}


def test_still_ball_gives_placed_after_still_s() -> None:
    w = watcher()
    # Lit frames at 0.05, 0.15, ... The ball is still from the first lit frame.
    t, views = feed_pairs(w, 0.0, 10, [IN_ZONE])
    assert views["a"].state == "moving"  # type: ignore[attr-defined]
    assert views["a"].still_for_s == pytest.approx(0.9)  # type: ignore[attr-defined]
    status = w.status(t)
    assert status.state == "moving"
    assert status.hint == "Keep the ball still"
    t, views = feed_pairs(w, t, 1, [IN_ZONE])
    for cam in "ab":
        view = views[cam]
        assert isinstance(view, TeeView)
        assert view.state == "still"
        assert view.still_for_s == pytest.approx(1.0)
        assert view.flash_seen is True
    status = w.status(t)
    assert status.state == "placed"
    assert status.hint == ""
    assert status.still_for_s == pytest.approx(1.0)
    assert set(status.views) == {"a", "b"}


def test_still_s_and_still_px_from_the_config() -> None:
    w = watcher(still_s=0.5)
    t, views = feed_pairs(w, 0.0, 5, [IN_ZONE])
    assert views["a"].state == "moving"  # type: ignore[attr-defined]
    t, views = feed_pairs(w, t, 2, [IN_ZONE])
    assert views["a"].state == "still"  # type: ignore[attr-defined]
    assert w.status(t).state == "placed"


def test_small_jitter_is_still() -> None:
    w = watcher()
    t = 0.0
    for i in range(12):
        x = IN_ZONE[0] + (0.6 if i % 2 else -0.6)
        t, views = feed_pairs(w, t, 1, [(x, IN_ZONE[1])])
    assert views["a"].state == "still"  # type: ignore[attr-defined]
    assert w.status(t).state == "placed"


def test_moving_ball() -> None:
    w = watcher()
    t = 0.0
    for i in range(15):
        t, views = feed_pairs(w, t, 1, [(ZONE.cx - 20 + 3 * i, ZONE.cy)])
    view = views["a"]
    assert isinstance(view, TeeView)
    assert view.state == "moving"
    assert view.still_for_s < 0.11
    status = w.status(t)
    assert status.state == "moving"
    assert status.hint == "Keep the ball still"


def test_ball_that_stops_becomes_still_one_still_s_later() -> None:
    w = watcher()
    t = 0.0
    for i in range(5):
        t, _ = feed_pairs(w, t, 1, [(ZONE.cx - 20 + 4 * i, ZONE.cy)])
    stop = (ZONE.cx - 20 + 4 * 5, ZONE.cy)
    t, views = feed_pairs(w, t, 10, [stop])
    assert views["a"].state == "moving"  # type: ignore[attr-defined]
    t, views = feed_pairs(w, t, 1, [stop])
    assert views["a"].state == "still"  # type: ignore[attr-defined]


def test_no_ball() -> None:
    w = watcher()
    t, views = feed_pairs(w, 0.0, 2, None)
    view = views["a"]
    assert isinstance(view, TeeView)
    assert view.state == "no_ball"
    assert view.ball is None
    assert view.flash_seen is True
    status = w.status(t)
    assert status.state == "no_ball"
    assert status.hint == "Put a ball on the tee"
    assert status.dx_mm is None


def test_ball_far_from_the_zone_is_no_ball() -> None:
    w = watcher()
    t, views = feed_pairs(w, 0.0, 2, [(ZONE.cx + 250, ZONE.cy)])
    assert views["a"].state == "no_ball"  # type: ignore[attr-defined]


def test_outside_with_mm_offset_and_hint() -> None:
    w = watcher()
    dx_px = ZONE.r + 15.0
    t, views = feed_pairs(w, 0.0, 2, [(ZONE.cx + dx_px, ZONE.cy)])
    view = views["a"]
    assert isinstance(view, TeeView)
    assert view.state == "outside"
    assert view.ball is not None
    assert view.ball.r == pytest.approx(BALL_R, rel=0.06)
    assert view.ball.dx_mm == pytest.approx(dx_px * MM_PER_PX, rel=0.06)
    assert view.ball.dy_mm == pytest.approx(0.0, abs=1.0)
    status = w.status(t)
    assert status.state == "outside"
    assert status.dx_mm == pytest.approx(view.ball.dx_mm)
    mm = round(view.ball.dx_mm)
    assert 61 <= mm <= 69
    assert status.hint == f"Move the ball {mm} mm left"


def test_outside_up_and_left_directions() -> None:
    w = watcher()
    t, _ = feed_pairs(w, 0.0, 2, [(ZONE.cx - 35.0, ZONE.cy - 35.0)])
    hint = w.status(t).hint
    assert hint.startswith("Move the ball ")
    assert "mm right and " in hint
    assert hint.endswith(" mm down")


def test_mm_offset_in_the_zone() -> None:
    w = watcher()
    t, views = feed_pairs(w, 0.0, 1, [(ZONE.cx + 20.0, ZONE.cy - 10.0)])
    view = views["a"]
    assert isinstance(view, TeeView) and view.ball is not None
    assert view.state == "moving"
    assert view.ball.x == pytest.approx(ZONE.cx + 20.0, abs=0.3)
    assert view.ball.y == pytest.approx(ZONE.cy - 10.0, abs=0.3)
    assert view.ball.dx_mm == pytest.approx(20.0 * MM_PER_PX, rel=0.06)
    assert view.ball.dy_mm == pytest.approx(-10.0 * MM_PER_PX, rel=0.06)


def test_status_offset_is_the_mean_of_the_cameras() -> None:
    zones = {"a": ZONE, "b": TeeZone(ZONE.cx - 10.0, ZONE.cy, ZONE.r)}
    w = watcher(zones=zones)
    t, views = feed_pairs(w, 0.0, 1, [IN_ZONE])
    a, b = views["a"], views["b"]
    assert isinstance(a, TeeView) and isinstance(b, TeeView)
    assert a.ball is not None and b.ball is not None
    status = w.status(t)
    assert status.dx_mm == pytest.approx((a.ball.dx_mm + b.ball.dx_mm) / 2)
    assert status.dy_mm == pytest.approx((a.ball.dy_mm + b.ball.dy_mm) / 2)


def test_two_balls_are_several() -> None:
    w = watcher()
    t, views = feed_pairs(w, 0.0, 2, [IN_ZONE, (ZONE.cx - 45.0, ZONE.cy + 5.0)])
    assert views["a"].state == "several"  # type: ignore[attr-defined]
    status = w.status(t)
    assert status.state == "several"
    assert status.hint == "More than one ball in the zone"


def test_no_light_is_dark() -> None:
    # The flash gives no light at all: lit minus unlit is noise only.
    w = watcher()
    t, views = feed_pairs(w, 0.0, 2, [IN_ZONE], strobe=0, mat_strobe=0)
    view = views["a"]
    assert isinstance(view, TeeView)
    assert view.state == "dark"
    assert view.flash_seen is False
    assert view.ball is None
    status = w.status(t)
    assert status.state == "dark"
    assert status.hint == "No light in the tee zone"


def test_flash_that_does_not_light_the_zone_is_dark() -> None:
    w = watcher()
    t, views = feed_pairs(w, 0.0, 2, [IN_ZONE], dark_zone=True, mat_strobe=60)
    assert views["a"].flash_seen is False  # type: ignore[attr-defined]
    assert views["a"].state == "dark"  # type: ignore[attr-defined]
    assert w.status(t).state == "dark"


def test_flash_min_delta_from_the_config() -> None:
    # The mat gives 15 levels with the flash. A limit of 20 needs the ball in the zone.
    w = watcher(flash_min_delta=20.0)
    _, views = feed_pairs(w, 0.0, 3, None)
    assert views["a"].flash_seen is False  # type: ignore[attr-defined]
    _, views = feed_pairs(w, 1.0, 3, [IN_ZONE])
    assert views["a"].flash_seen is True  # type: ignore[attr-defined]


def test_first_lit_frame_is_not_judged() -> None:
    # The room light change needs two unlit frames: the first lit frame gives None, but the
    # difference image is searched.
    w = watcher()
    _, views = feed_pairs(w, 0.0, 1, [IN_ZONE], lamp=(round(ZONE.cx) - 60, round(ZONE.cy)))
    assert views["a"].flash_seen is None  # type: ignore[attr-defined]
    assert views["a"].state == "moving"  # type: ignore[attr-defined]


def test_room_light_object_is_removed_by_the_unlit_frame() -> None:
    # A bright round object in room light only (for example a lamp reflection) in the zone.
    lamp = (round(ZONE.cx) - 20, round(ZONE.cy) + 10)
    w = watcher()
    t, views = feed_pairs(w, 0.0, 2, None, lamp=lamp)
    assert views["a"].state == "no_ball"  # type: ignore[attr-defined]
    # The same scene in stream mode (raw image): the lamp looks like a ball.
    s = watcher()
    view = s.feed("a", 0.0, scene([], lit=False, lamp=lamp), None)
    assert view.state == "moving"
    assert view.flash_seen is None


def test_lit_frame_without_a_recent_unlit_frame_uses_the_raw_image() -> None:
    w = watcher()
    view = w.feed("a", 0.0, scene([IN_ZONE], lit=True), True)
    assert view.flash_seen is None
    assert view.state == "moving"
    w.feed("a", 0.1, scene([IN_ZONE], lit=False), False)
    view = w.feed("a", 0.35, scene([IN_ZONE], lit=True), True)  # 0.25 s: too old
    assert view.flash_seen is None
    view = w.feed("a", 0.45, scene([IN_ZONE], lit=False), False)
    view = w.feed("a", 0.5, scene([IN_ZONE], lit=True), True)
    assert view.flash_seen is None  # the unlit frames 0.1 and 0.45 are too far apart
    w.feed("a", 0.55, scene([IN_ZONE], lit=False), False)
    view = w.feed("a", 0.6, scene([IN_ZONE], lit=True), True)
    assert view.flash_seen is True


def test_unlit_frames_give_a_view_but_not_the_status() -> None:
    w = watcher()
    t, _ = feed_pairs(w, 0.0, 11, [IN_ZONE])
    assert w.status(t).state == "placed"
    # An unlit frame: no light through the filter. Its view is dark, the status stays.
    view = w.feed("a", t, scene([IN_ZONE], lit=False, ball_ambient=4), False)
    assert view.state == "dark"
    assert view.flash_seen is None
    assert w.status(t).state == "placed"
    assert w.status(t).views["a"].state == "still"


def test_stream_mode_with_room_light() -> None:
    # Stream mode: lit None, no watch flashes, the raw image. Room light shows the ball.
    w = watcher(lit=False)
    t = 0.0
    for i in range(21):
        img = scene([IN_ZONE], lit=False, ambient=30, ball_ambient=140, seed=i)
        for cam in "ab":
            view = w.feed(cam, t, img, None)
        t += PERIOD_S
    assert view.flash_seen is None
    assert view.state == "still"
    assert view.still_for_s == pytest.approx(1.0)
    assert w.status(t - PERIOD_S).state == "placed"


def test_stream_frames_count_also_with_config_lit() -> None:
    w = watcher(lit=True)
    t = 0.0
    for i in range(21):
        img = scene([IN_ZONE], lit=False, ambient=30, ball_ambient=140, seed=i)
        for cam in "ab":
            w.feed(cam, t, img, None)
        t += PERIOD_S
    assert w.status(t - PERIOD_S).state == "placed"


def test_stream_mode_without_light_is_dark() -> None:
    w = watcher(lit=False)
    view = w.feed("a", 0.0, scene([], lit=False, ambient=2), None)
    assert view.state == "dark"
    w.feed("b", 0.0, scene([], lit=False, ambient=2), None)
    assert w.status(0.0).state == "dark"


def test_stale_when_a_camera_has_no_fresh_frame() -> None:
    w = watcher()
    t, _ = feed_pairs(w, 0.0, 11, [IN_ZONE], cameras="a")
    status = w.status(t)
    assert status.state == "stale"
    assert status.hint == "No frames from camera B"
    t, views = feed_pairs(w, t, 11, [IN_ZONE])
    last_lit = min(v.t for v in views.values())  # type: ignore[attr-defined]
    assert w.status(last_lit + 0.5).state == "placed"
    status = w.status(last_lit + 0.51)
    assert status.state == "stale"
    assert status.hint == "No frames from camera A"


def test_placed_needs_every_camera_with_a_zone() -> None:
    w = watcher()
    t = 0.0
    for i in range(11):
        img_lit_a = scene([IN_ZONE], lit=True, seed=i)
        img_lit_b = scene([], lit=True, seed=i)
        for cam in "ab":
            w.feed(cam, t, scene([IN_ZONE] if cam == "a" else [], lit=False, seed=i), False)
        t += PERIOD_S
        w.feed("a", t, img_lit_a, True)
        w.feed("b", t, img_lit_b, True)
        t += PERIOD_S
    status = w.status(t)
    assert status.views["a"].state == "still"
    assert status.views["b"].state == "no_ball"
    assert status.state == "no_ball"
    assert status.still_for_s == 0.0


def test_one_camera_zone_only() -> None:
    w = watcher(zones={"b": ZONE})
    t, _ = feed_pairs(w, 0.0, 11, [IN_ZONE])
    status = w.status(t)
    assert status.state == "placed"
    assert set(status.views) == {"b"}


def test_reset_forgets_the_frames() -> None:
    w = watcher()
    t, _ = feed_pairs(w, 0.0, 11, [IN_ZONE])
    assert w.status(t).state == "placed"
    w.reset()
    assert w.status(t).state == "stale"
    t, views = feed_pairs(w, t, 1, [IN_ZONE])
    assert views["a"].still_for_s == 0.0  # type: ignore[attr-defined]
    assert views["a"].flash_seen is None  # type: ignore[attr-defined]
    t, views = feed_pairs(w, t, 1, [IN_ZONE])
    assert views["a"].flash_seen is True  # type: ignore[attr-defined]


def test_configure_replaces_the_zones_and_forgets_the_frames() -> None:
    w = watcher()
    t, _ = feed_pairs(w, 0.0, 11, [IN_ZONE])
    w.configure(config(zones={"a": TeeZone(200.0, 200.0, 40.0)}))
    assert w.status(t).state == "stale"
    t, _ = feed_pairs(w, t, 2, [IN_ZONE])
    assert w.status(t).state == "no_ball"
