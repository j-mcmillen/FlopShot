"""The number of ball flashes with the ball in the pictures, before the shots (issue #683,
vision-design.md section 8.11): the functions of ``analysis/view.py`` and the text of the core."""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from test_tee_core import _armed_and_watching
from view_rig import BALL, calibrations, version_2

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


def away_from_unit(scene: view.Scene, angle_deg: float) -> view.Scene:
    """The scene with a target line that is turned away from the unit (+Y of the fixture frame)."""
    c, s = np.cos(np.radians(angle_deg)), np.sin(np.radians(angle_deg))
    turned = scene.r_unit_fixture @ np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
    return replace(scene, r_unit_fixture=turned)


def test_the_numbers_of_the_real_shots(scene: view.Scene) -> None:
    """The records of 1 January 2027 have 4 images in camera A and 3 in camera B. These shots went
    4 to 15 degrees away from the unit, thus the ball moved fewer pixels for each flash (113 to
    139 px and 151 to 179 px) than along the target line. The test turns the target line by 10
    degrees. The fastest shot is at the limit: the synthetic unit gives one image less in B."""
    at = {c: v.project(BALL) for c, v in scene.views.items()}
    assert 716 <= at["a"][0] <= 732 and 764 <= at["b"][0] <= 786
    real = away_from_unit(scene, 10.0)
    assert real.r_unit_fixture[2, 0] > scene.r_unit_fixture[2, 0]  # +Z: away from the cameras
    p = view.flight(real, BALL, np.array(PATTERN.times_s()[:3]), 25.0, 12.0)
    steps = {c: float(np.diff(v.project(p)[:, 0]).mean()) for c, v in scene.views.items()}
    assert 113 <= steps["a"] <= 139 and 151 <= steps["b"] <= 179
    counts = view.flash_counts(real, BALL, PATTERN.times_s(), SPEEDS, [12.0])
    assert counts["a"][:, 0].tolist() == [4] * 7
    assert counts["b"][:, 0].tolist() == [3] * 6 + [2]
    along = view.flash_counts(scene, BALL, PATTERN.times_s(), SPEEDS, [12.0])
    assert along["a"][:, 0].tolist() == [4] * 3 + [3] * 4
    assert along["b"][:, 0].tolist() == [3] * 4 + [2] * 3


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
    # The advice is 0.03 m into the range of the best places: an error of the user of 0.03 m keeps
    # the count, and no new advice comes.
    for error_m in (-0.03, -0.01, 0.01, 0.03):
        near = moved + error_m * scene.r_unit_fixture[:, 0]
        again = view.flash_counts(scene, near, times, [25.0], [12.0])
        assert {c: int(n[0, 0]) for c, n in again.items()} == better.counts
        assert view.better_place(scene, near, times, 25.0, 12.0) is None
    edge = moved + 0.04 * scene.r_unit_fixture[:, 0]
    again = view.flash_counts(scene, edge, times, [25.0], [12.0])
    assert {c: int(n[0, 0]) for c, n in again.items()} != better.counts


@pytest.mark.parametrize(
    ("good", "move_m"),
    [
        (range(-20, -11), -0.15),  # 0.08 m long: 0.03 m into it
        (range(-16, -11), -0.14),  # 0.04 m long: its middle
        (range(-12, -11), -0.12),
        (range(5, 20), 0.08),
        (range(-2, 0), None),  # its middle is less than 0.03 m away
        (range(-3, -2), -0.03),
    ],
)
def test_the_place_in_the_range_of_the_best_count(
    scene: view.Scene, monkeypatch: pytest.MonkeyPatch, good: range, move_m: float | None
) -> None:
    """The moves (0.01 m) of ``good`` have one flash in the pictures, the other ones have none."""
    ahead = scene.r_unit_fixture[:, 0]

    def in_picture(_: Any, p: np.ndarray) -> np.ndarray:
        if p.ndim == 2:  # the ball at rest and the side of the club
            return np.ones(len(p), dtype=bool)
        moves = np.rint((p[:, 0] - BALL) @ ahead / view.MOVE_STEP_M)
        return np.isin(moves, list(good))[:, None]

    monkeypatch.setattr(view, "in_picture", in_picture)
    monkeypatch.setattr(view, "DISTANCE_MAX_M", 2.0)
    monkeypatch.setattr(view, "DISTANCE_MIN_M", 0.0)
    better = view.better_place(scene, BALL, [0.0], 25.0, 12.0)
    assert (None if better is None else better.move_m) == (
        None if move_m is None else pytest.approx(move_m)
    )


@pytest.mark.parametrize(
    ("ball", "limit"),
    [
        ((0.2, 0.073, 0.5), 0.5),  # each better place is nearer: not below 0.5 m
        ((0.1, 0.073, 0.45), None),  # already too near: no place that is nearer
        ((-0.1, 0.073, 0.7), 0.7),  # already too far: no place that is farther
    ],
)
def test_a_better_place_has_the_distance_of_the_setup(
    scene: view.Scene, monkeypatch: pytest.MonkeyPatch, ball: Any, limit: float | None
) -> None:
    start, times = np.array(ball), PATTERN.times_s()
    now = float(np.linalg.norm(start))

    def distance() -> float | None:
        found = view.better_place(scene, start, times, 25.0, 12.0)
        if found is None:
            return None
        return float(np.linalg.norm(start + found.move_m * scene.r_unit_fixture[:, 0]))

    got = distance()
    if limit is None:
        assert got is None
    else:
        assert got is not None and min(0.5, now) <= got <= max(0.7, now)
    monkeypatch.setattr(view, "DISTANCE_MIN_M", 0.0)
    monkeypatch.setattr(view, "DISTANCE_MAX_M", 2.0)
    free = distance()
    assert free is not None and not min(0.5, now) <= free <= max(0.7, now)


def test_the_flight_has_gravity(scene: view.Scene) -> None:
    (p,) = view.flight(scene, BALL, np.array([0.1]), 0.0, 0.0)
    assert p - BALL == pytest.approx(-0.5 * 9.81 * 0.01 * scene.r_unit_fixture[:, 2], abs=1e-4)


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

    def period(club: float, fw: str | None = "0.16.0", **changes: Any) -> tuple[int, int]:
        got = bp.flash_pattern({**settings, **changes}, fw, club, 0.686)
        assert got is not None
        return got.count, got.period_us

    assert [period(v) for v in (5, 9, 19, 29)] == [(8, 8500), (7, 4400), (8, 3500), (8, 2000)]
    assert period(30) == (8, 1500)  # a full swing (issue #690)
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
    chip = bp.SHOT_TYPES["chip"]
    start = "Ball pictures (chip, 25 m/s, 12 degrees): A 4, B 3 of 8."
    assert bp.pictures_text(chip, now, 8) == start  # type: ignore[arg-type]
    better = view.BetterPlace(-0.18, {"a": 6, "b": 5})
    assert bp.pictures_text(chip, now, 8, [better]) == (  # type: ignore[arg-type]
        f"{start} A move against the flight direction: 0.18 m gives A 6, B 5. "
        "After a move, set the tee zones again."
    )
    other = replace(better, move_m=0.1)
    assert "A move in the flight direction: 0.10 m" in bp.pictures_text(chip, now, 8, [other])  # type: ignore[arg-type]
    # Two places, and the radar curve: its distance belongs to the place of the ball.
    step = view.BetterPlace(-0.10, {"a": 5, "b": 4})
    text = bp.pictures_text(chip, now, 8, [step, better], curve=True)  # type: ignore[arg-type]
    assert "direction: 0.10 m gives A 5, B 4; 0.18 m gives A 6, B 5. The radar" in text
    assert "The radar can limit the move. After it, set the tee zones and the distance" in text
    assert text.endswith("from the radar to the impact again.")
    assert "radar" not in bp.pictures_text(chip, now, 8, curve=True)  # type: ignore[arg-type]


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


class Chip(bp.BallPictures):
    """The text of the shot type "chip"."""

    def text(self, now: TeeStatus | None, sizes: Any) -> str:
        return dict(self.texts(now, sizes)).get("chip", "")


def test_each_shot_type_has_its_text(scene: view.Scene) -> None:
    """The speed, the angle and the flash period are those of the type: a chip has 3500 us, the
    full swings have 1500 us (the table of firmware 0.16.0)."""
    texts = bp.BallPictures(fake_core()).texts(status(circles(scene, BALL)), {})
    assert [name for name, _ in texts] == ["chip", "wedge", "iron", "driver"]
    for name, text in texts:
        shot = bp.SHOT_TYPES[name]
        period = 3500 if name == "chip" else 1500
        times = [(SOUND_US + k * period) * 1e-6 for k in range(8)]
        n = view.flash_counts(scene, BALL, times, [shot.speed_mps], [shot.angle_deg])
        assert f"({name}, {shot.speed_mps:g} m/s, {shot.angle_deg:g} degrees)" in text
        assert f": A {n['a'][0, 0]}, B {n['b'][0, 0]} of 8." in text
        assert "against the flight direction" in text
        assert "the distance from the radar to the impact again" in text  # club_auto 2


def test_the_advice_is_that_of_the_active_calibration() -> None:
    """Enclosure version 2 has another distance between the cameras and other turns: the texts come
    from its calibrations."""
    camera, session, ball = version_2()
    unit = view.scene_of(camera, session)
    assert unit is not None
    core = fake_core(camera_calibration=camera, session_calibration=session)
    texts = dict(bp.BallPictures(core).texts(status(circles(unit, ball)), {}))
    assert list(texts) == list(bp.SHOT_TYPES)
    # The ball on the design mark, 0.10 m against the flight, and the best place. The best place of
    # the wedge is near: it has no first step.
    for name, now, moves in (
        ("chip", "A 4, B 4", "0.10 m gives A 6, B 5; 0.22 m gives A 7, B 7"),
        ("wedge", "A 7, B 6", "0.13 m gives A 8, B 8"),
        ("iron", "A 4, B 4", "0.10 m gives A 5, B 5; 0.20 m gives A 7, B 6"),
        ("driver", "A 3, B 2", "0.10 m gives A 4, B 3; 0.21 m gives A 5, B 5"),
    ):
        gains = f"{now} of 8. A move against the flight direction: {moves}."
        assert gains in texts[name]


@pytest.mark.parametrize("height", [0.0, 0.045])  # on the mat, on a tee peg
def test_one_place_of_version_2_is_good_for_all_the_shot_types(height: float) -> None:
    """net-session.md: 0.10 m against the flight, each type has 3 ball pictures or more in each
    camera, with the flashes that the controller gives to it. On the design mark, a driver has 2 in
    camera B."""
    camera, session, ball = version_2()
    unit = view.scene_of(camera, session)
    assert unit is not None
    here = ball + height * unit.r_unit_fixture[:, 2]
    moved = here - 0.10 * unit.r_unit_fixture[:, 0]
    settings = default_settings() | {"club_auto": 2, "radar_detector": 1, "flash_count": 8}
    for name, shot in bp.SHOT_TYPES.items():
        club_mps = shot.speed_mps / bp.BALL_TO_CLUB
        pattern = bp.flash_pattern(settings, "0.16.0", club_mps, session.distance_m)
        assert pattern is not None and pattern.period_us == (3500 if name == "chip" else 1500)
        times = pattern.times_s()
        old, new = (
            view.flash_counts(unit, p, times, [shot.speed_mps], [shot.angle_deg])
            for p in (here, moved)
        )
        assert all(new[c][0, 0] > old[c][0, 0] and new[c][0, 0] >= 3 for c in "ab"), name


def test_the_recommended_place_of_version_2_still_gives_a_move() -> None:
    """net-session.md, section 3.3: at 0.10 m the text gives one more move, which the radar does not
    permit. Thus the text names the radar."""
    camera, session, ball = version_2()
    unit = view.scene_of(camera, session)
    assert unit is not None
    core = fake_core(camera_calibration=camera, session_calibration=session)
    moved = ball - 0.10 * unit.r_unit_fixture[:, 0]
    texts = dict(bp.BallPictures(core).texts(status(circles(unit, moved)), {}))
    for name in ("chip", "iron", "driver"):
        assert "A move against the flight direction: 0.1" in texts[name]
        assert "The radar can limit the move." in texts[name]


def test_the_first_step_is_only_for_a_large_move_with_a_gain(scene: view.Scene) -> None:
    times = PATTERN.times_s()
    far = view.BetterPlace(-0.21, {"a": 6, "b": 5})
    step = view.first_step(scene, BALL, times, 25.0, 12.0, far)
    assert step is not None and step.move_m == -0.10
    assert sum(step.counts.values()) > 4 + 3
    near = replace(far, move_m=-0.14)
    assert view.first_step(scene, BALL, times, 25.0, 12.0, near) is None
    wrong_way = replace(far, move_m=0.21)
    assert view.first_step(scene, BALL, times, 25.0, 12.0, wrong_way) is None


def test_the_text_of_a_ball_at_rest(scene: view.Scene) -> None:
    core = fake_core()
    texts = Chip(core)
    assert texts.text(None, {}) == ""
    here = circles(scene, BALL)
    assert texts.text(status(here, "moving"), {}) == ""
    text = texts.text(status(here), {"a": (1280, 800)})
    assert "A 4, B 3 of 8" in text and "against the flight" in text
    assert texts.text(None, {}) == text  # the ball is hit: the text stays
    moved = circles(scene, BALL - 0.18 * scene.r_unit_fixture[:, 0])
    assert "move" not in (good := texts.text(status(moved), {})) and good != text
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
    assert Chip(fake_core(**changes)).text(status(circles(scene, BALL)), {}) == ""


def test_no_text_for_another_image_size_or_one_camera(scene: view.Scene) -> None:
    here = circles(scene, BALL)
    assert Chip(fake_core()).text(status(here), {"b": (640, 400)}) == ""
    assert Chip(fake_core()).text(status({"a": here["a"]}), {}) == ""


@pytest.mark.parametrize("changes", [{"status": "fail"}, {"calibration_id": "cal-2"}])
def test_no_text_with_a_session_calibration_that_does_not_apply(
    scene: view.Scene, changes: dict[str, Any]
) -> None:
    session = replace(calibrations()[1], **changes)
    texts = Chip(fake_core(session_calibration=session))
    assert texts.text(status(circles(scene, BALL)), {}) == ""


def test_a_small_difference_of_the_circles_is_the_same_ball(
    scene: view.Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Any] = []
    position = view.ball_position
    monkeypatch.setattr(view, "ball_position", lambda *a: calls.append(a) or position(*a))
    texts, here = Chip(fake_core()), circles(scene, BALL)
    for shift, count in ((0.0, 1), (1.9, 1), (2.1, 2)):
        texts.text(status({c: (x + shift, y, r) for c, (x, y, r) in here.items()}), {})
        assert len(calls) == count


def test_a_fault_of_the_text_does_not_reach_the_tee_watcher(
    scene: view.Scene, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The tee watcher asks at each tick: the log has the same fault one time."""
    texts, now = Chip(fake_core()), status(circles(scene, BALL))

    def fault(*_: Any) -> Any:
        raise TypeError("no distance")

    with caplog.at_level(logging.ERROR, logger=bp.__name__), monkeypatch.context() as patch:
        patch.setattr(bp, "flash_pattern", fault)
        assert [texts.text(now, {}) for _ in range(5)] == [""] * 5
        assert len(caplog.records) == 1
        patch.setattr(bp, "_circles", lambda _: 1 / 0)
        patch.setattr(bp, "flash_pattern", lambda *_: PATTERN)
        assert [texts.text(now, {}) for _ in range(5)] == [""] * 5
        assert len(caplog.records) == 2  # another fault
    assert "A 4, B 3 of 8" in texts.text(now, {})


def test_the_tee_event_has_the_text(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The tee watcher gives its result of the two cameras to ``BallPictures``, and the event has
    the text. The gate opens as before."""
    seen: list[TeeStatus] = []

    def texts(self: Any, now: TeeStatus | None, sizes: Any) -> bp.Texts:
        if now is not None and now.state == "placed":
            seen.append(now)
        return (("iron", "the text"),) if seen else ()

    monkeypatch.setattr(bp.BallPictures, "texts", texts)
    t = _armed_and_watching(tmp_path)
    assert t.tee_events()[-1].ball_pictures == ()
    t.watch_frames(1.5)
    assert t.core.tee.gate == "open"
    assert t.tee_events()[-1].ball_pictures == (("iron", "the text"),)
    assert set(seen[0].views) == {"a", "b"}
