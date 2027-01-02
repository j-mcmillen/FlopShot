"""The number of ball flashes with the ball in the pictures, before the shots (issue #683,
vision-design.md section 8.11): the functions of ``analysis/view.py`` and the text of the core."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from test_tee_core import _armed_and_watching
from view_rig import BALL, calibrations

from flopshot.analysis import view
from flopshot.core import ball_pictures as bp
from flopshot.sim.records import FLASH_TABLE
from flopshot.sim.settings import default_settings
from flopshot.teewatch.types import BallSpot, TeeStatus, TeeView

#: The ball speeds of the real shots 7, 10, 8, 14, 18, 19 and 6 (m/s), 1 January 2027.
SPEEDS = (22.7, 22.8, 23.6, 25.6, 26.0, 27.0, 27.3)
SOUND_US = 0.71 / 343.0 * 1e6
PATTERN = bp.FlashPattern(8, 3500, SOUND_US)


@pytest.fixture(scope="module")
def scene() -> view.Scene:
    found = view.scene_of(*calibrations())
    assert found is not None
    return found


def circles(scene: view.Scene, ball: np.ndarray) -> dict[Any, tuple[float, float, float]]:
    return {c: tuple(float(x) for x in v.circles(ball[None])[0]) for c, v in scene.views.items()}


def test_the_numbers_of_the_real_shots(scene: view.Scene) -> None:
    """The records of 1 January 2027 have 4 images in camera A and 3 in camera B. The launch angle
    of these shots is not an input of the test: with 30 degrees, the movement in the pictures is
    nearest to the measured one (113 to 139 px and 151 to 179 px for each flash)."""
    at = {c: v.project(BALL) for c, v in scene.views.items()}
    assert 716 <= at["a"][0] <= 732 and 764 <= at["b"][0] <= 786
    p = view.flight(scene, BALL, np.array(PATTERN.times_s()[:3]), 25.0, 30.0)
    steps = {c: float(np.diff(v.project(p)[:, 0]).mean()) for c, v in scene.views.items()}
    assert 113 <= steps["a"] <= 139 and 151 <= steps["b"] <= 179
    counts = view.flash_counts(scene, BALL, PATTERN.times_s(), SPEEDS, [30.0])
    assert counts["a"][:, 0].tolist() == [4] * 7 and counts["b"][:, 0].tolist() == [3] * 7


def test_the_reference_shot_at_the_real_place(scene: view.Scene) -> None:
    times = PATTERN.times_s()
    counts = view.flash_counts(scene, BALL, times, [25.0], [12.0])
    assert (counts["a"][0, 0], counts["b"][0, 0]) == (4, 3)
    better = view.better_place(scene, BALL, times, 25.0, 12.0)
    assert better is not None and -0.25 <= better.move_m <= -0.15
    moved = BALL + better.move_m * scene.r_unit_fixture[:, 0]
    again = view.flash_counts(scene, moved, times, [25.0], [12.0])
    assert {c: int(n[0, 0]) for c, n in again.items()} == better.counts
    assert better.counts["a"] > 4 and better.counts["b"] > 3
    # The club side stays in the two pictures, and there is no better place from there.
    before = moved - view.CLUB_SIDE_M * scene.r_unit_fixture[:, 0]
    assert all(view.in_picture(v, before) for v in scene.views.values())
    assert view.better_place(scene, moved, times, 25.0, 12.0) is None


def test_a_slow_ball_and_a_short_period_give_more_flashes(scene: view.Scene) -> None:
    times = PATTERN.times_s()
    slow = view.flash_counts(scene, BALL, times, [5.0, 25.0], [12.0])
    assert slow["a"][0, 0] == slow["b"][0, 0] == 8
    short = [PATTERN.delay_us * 1e-6 + k * 2e-3 for k in range(8)]
    fast = view.flash_counts(scene, BALL, short, [25.0], [12.0])
    assert fast["a"][0, 0] > 4 and fast["b"][0, 0] > 3


def test_a_flight_that_goes_out_at_the_top(scene: view.Scene) -> None:
    counts = view.flash_counts(scene, BALL, PATTERN.times_s(), [25.0], [12.0, 80.0])
    assert counts["a"][0, 1] < 8
    p = view.flight(scene, BALL, np.array([0.02]), 25.0, 80.0)
    assert scene.views["a"].project(p)[0, 1] < 0 < scene.views["a"].project(p)[0, 0] < 1280


def test_the_position_of_the_ball_from_its_circles(scene: view.Scene) -> None:
    good = circles(scene, BALL)
    found = view.ball_position(scene, good)
    assert found is not None and np.allclose(found, BALL, atol=1e-5)
    x, y, r = good["b"]
    assert view.ball_position(scene, {**good, "b": (x, y + 40.0, r)}) is None


def test_the_flash_pattern_of_the_settings() -> None:
    settings = {"flash_count": 8, "flash_period_us": 1750, "club_auto": 2, "radar_detector": 1}

    def period(club: float, fw: str | None = "0.15.1", **changes: Any) -> tuple[int, int]:
        got = bp.flash_pattern({**settings, **changes}, fw, club, 0.686)
        assert got is not None
        return got.count, got.period_us

    assert [period(v) for v in (5, 9, 19, 30)] == [(8, 8500), (7, 4400), (8, 3500), (8, 2000)]
    assert period(19, "0.15.0") == (7, 4400) and period(19, None) == (8, 3500)
    assert period(19, flash_count=4) == (4, 3500)
    assert period(19, club_auto=0) == (8, 1750) == period(19, radar_detector=0)
    assert bp.flash_pattern({}, "0.15.1", 19, 0.686) is None
    # The microphone starts the ball flashes, or the camera trigger.
    auto = bp.flash_pattern(settings, None, 19, 0.686)
    plain = {**settings, "club_auto": 0, "camera_sync": "delay", "camera_delay_us": 900}
    late = bp.flash_pattern(plain, None, 19, 0.686)
    club = bp.flash_pattern({**plain, "club_flash_count": 4}, None, 19, 0.686)
    assert auto is not None and auto.delay_us == pytest.approx(2000)
    assert late is not None and late.delay_us == pytest.approx(2900)
    assert club is not None and club.delay_us == pytest.approx(2000)


def test_the_table_is_that_of_the_firmware() -> None:
    assert tuple(row[:3] for row in FLASH_TABLE) == bp.FLASH_TABLE


def test_the_words() -> None:
    now = {"a": 4, "b": 3}
    start = "Ball pictures for each shot: 4 (camera A) and 3 (camera B) of 8 at 25 m/s, 12 degrees."
    assert bp.pictures_text(now, 8, None) == start  # type: ignore[arg-type]
    better = view.BetterPlace(-0.18, {"a": 6, "b": 5})
    assert bp.pictures_text(now, 8, better) == (  # type: ignore[arg-type]
        f"{start} Move the ball 0.18 m against the flight direction for 6 and 5, then set the tee "
        "zones again."
    )
    other = replace(better, move_m=0.1)
    assert "0.10 m in the flight direction" in bp.pictures_text(now, 8, other)  # type: ignore[arg-type]


def status(at: dict[Any, tuple[float, float, float]], state: str = "placed") -> TeeStatus:
    views = {c: TeeView(c, 1.0, "still", BallSpot(*v, 0.0, 0.0), 2.0, None) for c, v in at.items()}
    return TeeStatus(1.0, state, views, 0.0, 0.0, 2.0, "")  # type: ignore[arg-type]


def fake_core(**changes: Any) -> Any:
    camera, session = calibrations()
    manager = SimpleNamespace(
        camera_calibration=camera,
        session_calibration=session,
        session_cal_active=False,
        movement_status=SimpleNamespace(movement="not_run"),
    )
    settings = default_settings() | {"club_auto": 2, "radar_detector": 1, "flash_count": 8}
    core = SimpleNamespace(
        calibration=manager, hello=SimpleNamespace(fw="0.15.1"), known_settings=lambda: settings
    )
    for name, value in changes.items():
        setattr(manager, name, value)
    return core


def test_the_text_of_a_ball_at_rest(scene: view.Scene) -> None:
    core = fake_core()
    texts = bp.BallPictures(core)
    assert texts.text(None, {}) == ""
    here = circles(scene, BALL)
    assert texts.text(status(here, "moving"), {}) == ""
    text = texts.text(status(here), {"a": (1280, 800)})
    assert "4 (camera A) and 3 (camera B) of 8" in text and "against the flight" in text
    assert texts.text(None, {}) == text  # the ball is hit: the text stays
    moved = circles(scene, BALL - 0.18 * scene.r_unit_fixture[:, 0])
    assert "Move" not in (good := texts.text(status(moved), {})) and good != text
    # A new session calibration: nothing is known until the next ball.
    core.calibration.session_calibration = replace(
        core.calibration.session_calibration, session_calibration_id="session-2"
    )
    assert texts.text(None, {}) == ""
    assert texts.text(status(moved), {}) == good


@pytest.mark.parametrize(
    "changes",
    [
        {"camera_calibration": None},
        {"session_calibration": None},
        {"session_cal_active": True},
        {"movement_status": SimpleNamespace(movement="moved")},
    ],
)
def test_no_text_without_the_values(scene: view.Scene, changes: dict[str, Any]) -> None:
    assert bp.BallPictures(fake_core(**changes)).text(status(circles(scene, BALL)), {}) == ""


def test_no_text_for_another_image_size_or_one_camera(scene: view.Scene) -> None:
    here = circles(scene, BALL)
    assert bp.BallPictures(fake_core()).text(status(here), {"b": (640, 400)}) == ""
    assert bp.BallPictures(fake_core()).text(status({"a": here["a"]}), {}) == ""


def test_a_fault_of_the_text_does_not_reach_the_tee_watcher() -> None:
    assert bp.BallPictures(SimpleNamespace()).text(None, {}) == ""  # type: ignore[arg-type]


def test_the_tee_event_has_the_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The tee watcher gives its result of the two cameras to ``BallPictures``, and the event has
    the text. The gate opens as before."""
    seen: list[TeeStatus] = []

    def text(self: Any, now: TeeStatus | None, sizes: Any) -> str:
        if now is not None and now.state == "placed":
            seen.append(now)
        return "the text" if seen else ""

    monkeypatch.setattr(bp.BallPictures, "text", text)
    t = _armed_and_watching(tmp_path)
    assert t.tee_events()[-1].ball_pictures == ""
    t.watch_frames(1.5)
    assert t.core.tee.gate == "open"
    assert t.tee_events()[-1].ball_pictures == "the text"
    assert set(seen[0].views) == {"a", "b"}
