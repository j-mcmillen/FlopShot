"""Tee watcher: odd input never raises; image types of the camera service; the time per frame."""

from __future__ import annotations

import logging
import math
import time
from typing import Any

import core_set
import cv2
import numpy as np
import pytest
from tee_scenes import IN_ZONE, ZONE, H, W, config, feed_pairs, scene

from flopshot.cameras.interface import Frame
from flopshot.teewatch import TeeView, TeeWatchConfig, TeeWatcher, TeeZone
from flopshot.teewatch import watcher as watcher_module

#: The scenes are kept for the module (tests/conftest.py).
pytestmark = pytest.mark.usefixtures("cached_tee_scenes")
#: The scenes of the core set of frames come from their files (tests/core_set.py).
STORED_TEE_SCENES = core_set.tee_image


@pytest.mark.parametrize(
    "image",
    [
        np.zeros((0, 0), np.uint8),
        np.zeros((H, W, 4), np.uint8),
        np.zeros((H * W,), np.uint8),
        np.zeros((H, W), np.float32),
        np.zeros((H, W), np.uint16),
        b"",
        b"not an image",
        None,
        "image",
        42,
    ],
    ids=["empty", "4ch", "1d", "float", "uint16", "nobytes", "badbytes", "none", "str", "int"],
)
def test_odd_image_gives_dark(image: Any, caplog: pytest.LogCaptureFixture) -> None:
    w = TeeWatcher(config())
    with caplog.at_level(logging.WARNING):
        view = w.feed("a", 1.0, image, True)
    assert view.state == "dark"
    assert view.ball is None
    assert "Tee watcher" in caplog.text


def test_odd_image_is_logged_once(caplog: pytest.LogCaptureFixture) -> None:
    w = TeeWatcher(config())
    with caplog.at_level(logging.WARNING):
        for i in range(5):
            w.feed("a", float(i), None, True)
    assert caplog.text.count("no usable image") == 1


def test_nan_time_gives_dark_and_changes_nothing() -> None:
    w = TeeWatcher(config())
    t, _ = feed_pairs(w, 0.0, 11, [IN_ZONE])
    view = w.feed("a", math.nan, scene([], lit=True), True)
    assert view.state == "dark"
    assert w.status(t).state == "placed"
    assert w.status(math.nan).state == "stale"


def test_image_smaller_than_the_zone_position_is_dark() -> None:
    w = TeeWatcher(config())
    view = w.feed("a", 0.0, np.full((100, 100), 50, np.uint8), None)
    assert view.state == "dark"


def test_zone_at_the_edge_of_the_image() -> None:
    zone = TeeZone(W - 30.0, 400.0, 40.0)
    w = TeeWatcher(config(zones={"a": zone}))
    _, views = feed_pairs(w, 0.0, 1, [(zone.cx - 10.0, zone.cy)], cameras="a")
    view = views["a"]
    assert isinstance(view, TeeView)
    assert view.state == "moving"
    assert view.ball is not None and view.ball.x == pytest.approx(zone.cx - 10.0, abs=0.5)


def test_unlit_frame_of_another_size_is_not_a_reference() -> None:
    w = TeeWatcher(config())
    w.feed("a", 0.0, scene([IN_ZONE], lit=False)[:600, :1000], False)
    view = w.feed("a", 0.05, scene([IN_ZONE], lit=True), True)
    assert view.flash_seen is None
    assert view.state == "moving"


def test_camera_service_image_types() -> None:
    lit = scene([IN_ZONE], lit=True)
    unlit = scene([IN_ZONE], lit=False)
    ok, jpeg = cv2.imencode(".jpg", lit, [cv2.IMWRITE_JPEG_QUALITY, 95])
    assert ok
    ok, png = cv2.imencode(".png", lit)
    assert ok
    frame = Frame("a", 0, 0, lit.copy(), "png-gray8", W, H)
    bgr = cv2.cvtColor(lit, cv2.COLOR_GRAY2BGR)
    for image in (jpeg.tobytes(), png.tobytes(), frame, bgr, lit[:, :, None]):
        w = TeeWatcher(config())
        w.feed("a", -0.05, unlit, False)
        w.feed("a", 0.0, unlit, False)
        view = w.feed("a", 0.05, image, True)
        assert view.flash_seen is True, type(image)
        assert view.state == "moving", type(image)
        assert view.ball is not None
        assert view.ball.x == pytest.approx(IN_ZONE[0], abs=0.5)


def test_camera_without_a_zone_is_ignored() -> None:
    w = TeeWatcher(config(zones={"a": ZONE}))
    view = w.feed("b", 0.0, scene([IN_ZONE], lit=True), True)
    assert view.state == "no_ball"
    assert set(w.status(0.0).views) <= {"a"}
    assert w.feed("x", 0.0, None, True).state == "no_ball"  # type: ignore[arg-type]


def test_bad_config_values_take_the_defaults_or_the_limit(
    caplog: pytest.LogCaptureFixture,
) -> None:
    bad = TeeWatchConfig(
        zones={
            "a": ZONE,
            "b": TeeZone(math.nan, 1.0, 40.0),
            "c": ZONE,  # type: ignore[dict-item]
        },
        ball_r_min_px=math.nan,
        ball_r_max_px=-3.0,
        still_s=math.inf,
        still_px=0.0,
        stale_s=math.nan,
        flash_min_delta=-1.0,
    )
    with caplog.at_level(logging.WARNING):
        w = TeeWatcher(bad)
    default = TeeWatchConfig()
    cfg = w.config
    assert set(cfg.zones) == {"a"}
    assert cfg.ball_r_min_px == default.ball_r_min_px
    assert cfg.ball_r_max_px == default.ball_r_max_px
    assert cfg.still_s == default.still_s  # not finite: the default
    assert cfg.still_px == 0.5  # out of range: the limit (review finding m2)
    assert cfg.stale_s == default.stale_s
    assert cfg.flash_min_delta == 1.0
    assert "bad zone" in caplog.text
    t, _ = feed_pairs(w, 0.0, 11, [IN_ZONE], cameras="a")
    assert w.status(t).state == "placed"


def test_radius_range_upside_down_takes_the_defaults() -> None:
    w = TeeWatcher(config(ball_r_min_px=50.0, ball_r_max_px=10.0))
    assert (w.config.ball_r_min_px, w.config.ball_r_max_px) == (6.0, 60.0)


def test_not_a_config_is_off() -> None:
    w = TeeWatcher()
    w.configure(None)  # type: ignore[arg-type]
    assert w.status(0.0).state == "off"
    w.configure(TeeWatchConfig(zones=None))  # type: ignore[arg-type]
    assert w.status(0.0).state == "off"


def test_error_in_the_finder_gives_dark(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*args: object) -> None:
        raise RuntimeError("broken")

    monkeypatch.setattr(watcher_module, "find_spots", broken)
    monkeypatch.setattr(watcher_module, "decide_gone", broken)
    w = TeeWatcher(config())
    with caplog.at_level(logging.ERROR):
        view = w.feed("a", 0.0, scene([IN_ZONE], lit=True), None)
    assert view.state == "dark"
    assert "error for a frame" in caplog.text
    assert w.gone(None).state == "unknown"


def test_time_for_one_frame() -> None:
    """Target: under 5 ms for each 1280 x 800 frame of one camera on a normal PC (approximately
    1.2 ms on the development machine). The limit here is loose for slow CI runners."""
    w = TeeWatcher(config(zones={"a": ZONE}))
    unlit = scene([IN_ZONE], lit=False)
    lit = scene([IN_ZONE], lit=True)
    w.feed("a", 0.0, unlit, False)
    w.feed("a", 0.05, lit, True)  # warm up OpenCV
    best = math.inf
    for i in range(20):
        t = 0.1 + i * 0.1
        w.feed("a", t, unlit, False)
        t0 = time.perf_counter()
        view = w.feed("a", t + 0.05, lit, True)
        best = min(best, time.perf_counter() - t0)
    assert view.flash_seen is True
    assert best < 0.025, f"feed took {best * 1000:.2f} ms"
