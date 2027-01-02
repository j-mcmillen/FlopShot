"""Tests of the flight fit (issue #627, ``flopshot.analysis.flight``) with rendered shots.

The truth of the render is only for the comparison. The limits are larger than the errors that
``fit_flight`` had with 48 random shots of 12 to 75 m/s (0.3 % RMS in the speed, 0.1 degree RMS in
the vertical direction)."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from functools import cache
from typing import Any

import numpy as np
import pytest

from flopshot.analysis import AnalysisInput, analyse_record
from flopshot.analysis.calibration import CameraCalibration, SessionCalibration
from flopshot.analysis.flight import FlightResult, fit_flight, solve_shot
from flopshot.analysis.flight import result as flight_result
from flopshot.analysis.flight.engine import rest_missing
from flopshot.analysis.flight.pictures import FlashFrames, Pictures
from flopshot.analysis.reference import angles_of
from flopshot.analysis.result import to_json
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import Flash
from flopshot.core.analysis import summary_of
from flopshot.output.shotvalues import decide_shot
from flopshot.storage.model import (
    AppInfo,
    CameraRecord,
    ControllerInfo,
    FrameFlash,
    FrameRecord,
    Labels,
    ShotRecord,
    StreamInfo,
)
from flopshot.synth import Renderer, ShotSpec, render_shot
from flopshot.synth.calibration import (
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
from flopshot.synth.flash import FlashPattern
from flopshot.synth.geometry import place_unit
from flopshot.synth.sets import profiles
from flopshot.synth.sets.build import BALL_Z_M

LAUNCH_US = 1_000_000.0


@dataclass(frozen=True)
class Shot:
    """A rendered shot: all the flashes in one picture of each camera."""

    pictures: Pictures
    cameras: CameraCalibration
    session: SessionCalibration

    def fit(self, impact_us: float | None = None, **changes: object) -> FlightResult:
        return fit_flight(
            replace(self.pictures, **changes),  # type: ignore[arg-type]
            self.cameras,
            self.session,
            impact_us=impact_us,
        )

    def values(self, result: FlightResult) -> tuple[float, float, float]:
        """The speed (m/s), the vertical and the horizontal direction (degrees)."""
        v = result.fit.v_unit_mps
        assert v is not None, result.fit
        speed, vla, hla = angles_of(self.session.R_unit_fixture.T @ v)
        assert hla is not None
        return speed, vla, hla


@cache
def shot(
    profile: str,
    distance_m: float,
    speed: float,
    vla: float,
    hla: float,
    hand: str = "right",
    delay_us: float = 700.0,
) -> Shot:
    prof = profiles.PROFILES[profile]
    rig, geometry = profiles.unit(prof, distance_m)
    if hand == "left":
        geometry = place_unit(distance_m, height_m=prof.height_m, hand="left")
    spec = ShotSpec(
        ball_speed_mps=speed,
        vla_deg=vla,
        hla_deg=hla,
        launch_us=LAUNCH_US,
        spin_rate_rpm=3000.0,
        spin_axis_deg=0.0,
        club_speed_mps=speed / 1.4,
        ball_fixture_m=(0.0, 0.0, BALL_Z_M),
    )
    pattern: FlashPattern = profiles.pattern(prof, LAUNCH_US, delay_us)
    frames = render_shot(spec, geometry, rig, pattern, seed=7, renderer=Renderer(rig))
    flashes = tuple(
        Flash(f.frame, f.flash, f.start_us, f.t_us, f.width_us) for f in pattern.flashes()
    )
    lists = tuple(FlashFrames("ball", 0, f.flash, f.t_us, (0,)) for f in flashes)
    return Shot(
        Pictures(
            {("a", 0): frames.images["a"], ("b", 0): frames.images["b"]},
            {"a": lists, "b": lists},
            ball_flashes=flashes,
        ),
        synthetic_camera_calibration(rig),
        synthetic_session_calibration(geometry, rig),
    )


@pytest.mark.parametrize(
    ("profile", "distance", "speed", "vla", "hla"),
    [
        ("study", 0.7, 70.0, 11.0, 2.0),
        ("study", 0.5, 15.0, 20.0, 0.0),  # the ball images overlap
        ("measured", 0.6, 45.0, 20.0, -5.0),
    ],
)
def test_the_values_of_a_shot(
    profile: str, distance: float, speed: float, vla: float, hla: float
) -> None:
    s = shot(profile, distance, speed, vla, hla)
    result = s.fit()
    fit = result.fit
    assert (fit.status, fit.reason, fit.model) == ("ok", None, "straight")
    got = s.values(result)
    assert got[0] == pytest.approx(speed, rel=0.008)
    assert got[1] == pytest.approx(vla, abs=0.4)
    assert got[2] == pytest.approx(hla, abs=1.5)
    if speed == 70.0:
        # The ball is out of the view before the last flash: launch times one flash apart are
        # possible (``test_the_microphone_selects_the_launch_time``).
        assert fit.launch_us is None and fit.launch_sigma_us is None
    else:
        assert fit.launch_us == pytest.approx(LAUNCH_US, abs=150.0)
    assert fit.bounce_us is None
    assert fit.ball_speed_sigma_mps is not None and fit.ball_speed_sigma_mps < 0.02 * speed
    assert fit.image_checks and all(c.state == "agrees" for c in fit.image_checks)
    # The other steps get each image with its flash.
    moving = result.association.moving
    assert len(moving["a"]) >= 3 and all(i.flash is not None for i in moving["a"])


@pytest.mark.parametrize(
    ("speed", "vla", "hla", "delay_us", "distance"),
    [
        # The ball at rest and the first image overlap: with a wrong place of the ball at rest, a
        # path with each second image had half the speed.
        (54.8, 18.2, 2.3, 633.0, 0.5),
        # Three flashes: a second image of the ball was taken as the ball at rest (15 % slower).
        (13.2, 25.8, -4.7, 1062.0, 0.6),
    ],
)
def test_few_flashes_give_the_correct_speed_or_none(
    speed: float, vla: float, hla: float, delay_us: float, distance: float
) -> None:
    s = shot("default", distance, speed, vla, hla, delay_us=delay_us)
    result = s.fit()
    if result.fit.status == "ok":
        assert s.values(result)[0] == pytest.approx(speed, rel=0.02)
    else:
        assert result.fit.reason is not None


def test_the_microphone_selects_the_launch_time() -> None:
    """The fast ball is out of the view before the last flash: the images do not tell which flash
    made the first one."""
    s = shot("study", 0.7, 70.0, 11.0, 2.0)
    without, result = s.fit().fit, s.fit(impact_us=LAUNCH_US - 300.0)
    assert without.status == "ok" and without.launch_us is None
    assert result.fit.launch_us == pytest.approx(LAUNCH_US, abs=150.0)
    assert result.fit.launch_sigma_us is not None and result.fit.launch_sigma_us < 150.0
    assert s.values(result) == pytest.approx((70.0, 11.0, 2.0), abs=0.6)


def test_the_flashes_outside_need_a_certain_launch_time() -> None:
    """Issue #683: with a straight path, a launch time that is one flash wrong moves the numbers of
    the flashes at which the ball is outside. Without a certain launch time there are none."""
    s = shot("study", 0.7, 70.0, 11.0, 2.0)
    without = s.fit().fit
    assert without.ok and without.launch_us is None and without.outside == {}
    assert s.fit(impact_us=LAUNCH_US - 300.0).fit.outside == {"a": (7,), "b": (6, 7)}


def test_a_cut_image_that_the_fit_used_is_not_outside(monkeypatch: pytest.MonkeyPatch) -> None:
    """The edge of the picture of camera B cuts the ball of flash 7, but the fit has its image."""
    cut: dict[str, tuple[int, ...]] = {}
    examine = flight_result.not_in_picture

    def spy(view: Any, *args: Any) -> tuple[int, ...]:
        cut[view.camera] = examine(view, *args)
        return cut[view.camera]

    monkeypatch.setattr(flight_result, "not_in_picture", spy)
    fit = shot("measured", 0.6, 50.0, 12.0, 0.0).fit(impact_us=LAUNCH_US - 300.0).fit
    assert cut == {"a": (), "b": (7,)}
    assert fit.ok and fit.outside == {"a": (), "b": ()}


def test_a_left_handed_player() -> None:
    s = shot("default", 0.6, 40.0, 18.0, 3.0, "left")
    result = s.fit()
    assert result.fit.status == "ok"
    speed, vla, hla = s.values(result)
    assert speed == pytest.approx(40.0, rel=0.02)
    assert vla == pytest.approx(18.0, abs=0.8) and hla == pytest.approx(3.0, abs=4.0)


@cache
def bounce_shot(
    speed: float, vla: float, hla: float, ahead_m: float, flash_before: bool = False
) -> Shot:
    """A ball that leaves the mat ``ahead_m`` before the ball at rest: one picture has the ball at
    rest, and one has 7 flashes with the flight after the bounce. ``flash_before``: one more picture
    with a flash 2 ms before the bounce. The ball is then between its place at rest and the
    bounce."""
    prof = profiles.PROFILES["study"]
    rig, geometry = profiles.unit(prof, 0.6)
    spec = ShotSpec(
        ball_speed_mps=speed,
        vla_deg=vla,
        hla_deg=hla,
        launch_us=LAUNCH_US,
        spin_rate_rpm=3000.0,
        spin_axis_deg=0.0,
        club_speed_mps=None,
        ball_fixture_m=(ahead_m, 0.0, BALL_Z_M),
    )
    still = replace(spec, launch_us=LAUNCH_US + 1e6, ball_fixture_m=(0.0, 0.0, BALL_Z_M))
    renderer = Renderer(rig)
    first = FlashPattern(int(LAUNCH_US) - 9000, 1, 3000)
    later = FlashPattern(int(LAUNCH_US) + 1000, 7, 3000)
    views = [(still, first), (spec, later)]
    if flash_before:
        rolls = replace(still, ball_fixture_m=(0.6 * ahead_m, 0.0, BALL_Z_M))
        views.insert(1, (rolls, FlashPattern(int(LAUNCH_US) - 2000, 1, 3000)))
    images = {}
    for frame, (what, pattern) in enumerate(views):
        made = render_shot(what, geometry, rig, pattern, seed=3, renderer=renderer, tee=False)
        images["a", frame], images["b", frame] = made.images["a"], made.images["b"]
    times = [(f, frame) for frame, (_, pattern) in enumerate(views) for f in pattern.flashes()]
    flashes = tuple(Flash(0, k, f.start_us, f.t_us, f.width_us) for k, (f, _) in enumerate(times))
    lists = tuple(FlashFrames("ball", 0, k, f.t_us, (frame,)) for k, (f, frame) in enumerate(times))
    return Shot(
        Pictures(images, {"a": lists, "b": lists}, stream=True, ball_flashes=flashes),
        synthetic_camera_calibration(rig),
        synthetic_session_calibration(geometry, rig),
    )


def test_a_bounce_gives_the_flight_after_it() -> None:
    s = bounce_shot(14.0, 30.0, 2.0, 0.08)
    result = s.fit()
    fit = result.fit
    assert (fit.status, fit.model) == ("ok", "bounce"), fit.reason
    assert s.values(result) == pytest.approx((14.0, 30.0, 2.0), abs=1.0)
    assert fit.bounce_us is not None and abs(fit.bounce_us - LAUNCH_US) < 400.0
    assert fit.t0_us == fit.bounce_us
    # The impact of the club was before the bounce.
    assert fit.launch_us is not None and fit.launch_us < fit.bounce_us


def test_a_flash_between_the_launch_and_the_bounce() -> None:
    """The picture of that flash is dark at the place of the ball at rest: the ball left it. That is
    usual before a bounce, and it does not reject the flight (issue #692)."""
    s = bounce_shot(14.0, 30.0, 2.0, 0.08, flash_before=True)
    solution = solve_shot(s.pictures, s.cameras, s.session, scale_sigma_ratio=0.0)
    result, best, ctx = solution.result, solution.candidates[0], solution.context
    assert (result.fit.status, result.fit.model) == ("ok", "bounce"), result.fit.reason
    assert s.values(result) == pytest.approx((14.0, 30.0, 2.0), abs=1.0)
    # The place is dark before the bounce. Only a flash before the earliest launch counts.
    assert ctx is not None and best.rest_missing == 0
    assert rest_missing(ctx.shot, best, best.begin) == 2


def test_a_record_with_a_bounce_from_the_pictures_to_the_output() -> None:
    """The complete analysis of a stream record: the values are ``estimated``, they are those after
    the bounce, and what needs the speed at the impact (spin model, smash factor, launch time for
    the offset learning) does not use them."""
    s = bounce_shot(14.0, 30.0, 2.0, 0.08)
    lists = s.pictures.flashes["a"]
    cameras = {}
    for cam in ("a", "b"):
        frames = []
        for frame in (0, 1):
            own = [f for f in lists if f.frames == (frame,)]
            times = [int(f.t_us) for f in own]
            image = s.pictures.images[cam, frame]
            frames.append(
                FrameRecord(
                    frame,
                    "ok",
                    encoding="png-gray8",
                    width=image.shape[1],
                    height=image.shape[0],
                    flash_us=times,
                    image=image,
                    open_us=times[0] - 300,
                    close_us=times[-1] + 300,
                    ball_flashes=[FrameFlash(f.flash, int(f.t_us)) for f in own],
                    level=float(image.mean()),
                )
            )
        info = StreamInfo(
            from_us=int(LAUNCH_US) - 50_000,
            to_us=int(LAUNCH_US) + 150_000,
            reference="trigger_us",
            reference_us=int(LAUNCH_US),
            shutter_source="edges",
            first_open_us=frames[0].open_us,
            period_us=8290.0,
            exposure_us=7831.0,
            open_rule="exposure_setting",
            frame_delay_us=14_000,
            delay_source="light",
            frames_missing=0,
            ball_outside=[],
        )
        cameras[cam] = CameraRecord("ok", None, frames, None, info)
    record = ShotRecord(
        number=1,
        session_id="s",
        created_utc="2026-12-31T10:00:00Z",
        app=AppInfo("test"),
        controller=ControllerInfo(None, None, None, None),
        trigger="radar",
        clock=None,
        controller_record={"flash_us": [int(f.t_us) for f in lists]},
        cameras=cameras,
    )
    result = analyse_record(
        AnalysisInput(
            record=record,
            record_dir=None,
            labels=Labels(),
            camera_calibration=s.cameras,
            session_calibration=s.session,
        )
    )
    obj = to_json(
        result, 1, "live", record_number=1, session_id="s", created_utc="x", app=AppInfo("test")
    )
    assert obj["ball_path"]["status"] == "ok" and obj["ball_path"]["model"] == "bounce"
    shot_values = obj["shot"]
    for key, true, limit in (("ball_speed_mps", 14.0, 0.5), ("vla_deg", 30.0, 1.0)):
        assert shot_values[key]["status"] == "estimated", key
        assert shot_values[key]["value"] == pytest.approx(true, abs=limit)
    assert "ball_bounced" in [f["name"] for f in obj["quality"]["flags"]]
    assert obj["times"]["launch_us"] < obj["ball_path"]["bounce_us"]
    assert result.spin is None or shot_values["spin_rate_rpm"]["status"] == "none"
    assert summary_of(obj).bounced
    sent = decide_shot(obj)
    assert sent.sent, sent


def test_the_same_pictures_give_the_same_result() -> None:
    s = shot("study", 0.7, 70.0, 11.0, 2.0)
    a, b = s.fit().fit, s.fit().fit
    assert np.array_equal(a.v_unit_mps, b.v_unit_mps)
    assert np.array_equal(a.v_unit_cov, b.v_unit_cov)
    assert a.launch_us == b.launch_us


def test_one_camera_has_a_larger_uncertainty() -> None:
    s = shot("measured", 0.6, 45.0, 20.0, -5.0)
    two = s.fit().fit
    result = s.fit(flashes={"a": s.pictures.flashes["a"]})
    one = result.fit
    if one.status != "ok":  # no value is permitted, a wrong one is not
        assert one.reason is not None
        return
    assert one.radius_camera == "a"
    assert one.ball_speed_sigma_mps is not None and two.ball_speed_sigma_mps is not None
    assert one.ball_speed_sigma_mps > two.ball_speed_sigma_mps
    assert abs(s.values(result)[0] - 45.0) < 4.0 * one.ball_speed_sigma_mps


def test_no_calibration_gives_a_reason() -> None:
    s = shot("study", 0.7, 70.0, 11.0, 2.0)
    fit = fit_flight(s.pictures, None).fit
    assert (fit.status, fit.reason) == ("none", "no_calibration")
    assert fit.v_unit_mps is None and fit.image_checks == ()


def test_pictures_without_a_moving_ball_give_no_value() -> None:
    s = shot("study", 0.7, 70.0, 11.0, 2.0)
    dark = {key: np.zeros_like(image) for key, image in s.pictures.images.items()}
    assert s.fit(images=dark).fit.reason == "no_path"
    # Only the ball at rest: the part of the pictures behind it.
    still = {}
    for (camera, frame), image in s.pictures.images.items():
        part = image.copy()
        rest = s.fit().association.at_rest[camera]
        assert rest is not None
        part[:, math.ceil(rest.obs.x + rest.obs.r) + 2 :] = 0
        still[camera, frame] = part
    assert s.fit(images=still).fit.status != "ok"


def test_a_camera_without_light_says_nothing_about_the_path() -> None:
    """A black picture (a covered lens) is not a list of missing ball images."""
    black = np.zeros((90, 120), np.uint8)
    ball = black.copy()
    ball[30:50, 30:50] = 200
    flashes = tuple(FlashFrames("ball", 0, k, 1000.0 * k, (0,)) for k in range(3))
    both = Pictures({("a", 0): ball, ("b", 0): black}, {"a": flashes, "b": flashes})
    lit = both.with_light(AnalysisSettings().flight_no_light_dn)
    assert set(lit.images) == {("a", 0)} and set(lit.flashes) == {"a"}
    # A weak light of the room is not a flash.
    dim = Pictures({("a", 0): ball, ("b", 0): black + 6}, both.flashes)
    assert set(dim.with_light(AnalysisSettings().flight_no_light_dn).images) == {("a", 0)}
