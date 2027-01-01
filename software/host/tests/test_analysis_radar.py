"""Tests of the club speed from the radar (vision-design.md section 8.10; issues #96 and #627).

- The physical signal of ``radar_signal.py`` (a test-only generator that integrates the radial
  speed of moving points) with the flash patterns of the synth profiles ``study`` and ``study-7``
  at 0.5 m, 0.6 m and 0.7 m. The count of cases comes from ``FLOPSHOT_RADAR_CASES`` (default 8 for
  each profile and distance; section 8.10 used 100).
- A second, weaker reflector at two times the speed, as on the real records.
- The toy signal of the simulator, noise and bad data give no speed. The radar gives no ball speed.
- The place of the radar in the unit, the hint and the blanking.
"""

from __future__ import annotations

import dataclasses
import math
import os
import time

import numpy as np
import pytest
import radar_signal as gen

from flopshot.analysis.calibration import CameraCalibration
from flopshot.analysis.radar import (
    DEFAULT_GEOMETRY,
    RADAR_VERSION,
    RadarGeometry,
    RadarSettings,
    _record_blanks,
    _usable,
    impact_hint_us,
    radar_geometry,
    radar_input,
    radar_speed,
    record_track,
)
from flopshot.analysis.types import RadarValues
from flopshot.sim.radar import SyntheticRadar, sample_index, sample_us
from flopshot.storage.model import (
    AppInfo,
    CameraRecord,
    ControllerInfo,
    FrameRecord,
    RadarInfo,
    ShotRecord,
)
from flopshot.synth.sets.profiles import PROFILES, pattern

CASES = int(os.environ.get("FLOPSHOT_RADAR_CASES", "8"))
PROFILE_NAMES = ("study", "study-7")
DISTANCES = (0.5, 0.6, 0.7)
#: The time of the sound over ``DEFAULT_GEOMETRY``.
SOUND_DELAY_US = DEFAULT_GEOMETRY.distance_m / 343.0 * 1e6


def _geometry(distance_m: float) -> RadarGeometry:
    """The ball relative to the radar in the placement of the generator."""
    return RadarGeometry(*(float(v) for v in gen.BALL_AT_REST_M - gen.radar_placement(distance_m)))


def _track(case: gen.Case, distance_m: float, **kw):
    flashes = kw.pop("flashes", case.flashes)
    hint = kw.pop("hint", case.hint_us)
    samples = kw.pop("samples", case.samples)
    geometry = kw.pop("geometry", _geometry(distance_m))
    return radar_speed(
        samples,
        case.fs,
        case.first_us,
        flashes,
        hint,
        geometry,
        RadarSettings(**kw),
        approach_sign=1,
    )


# ---------------------------------------------------------------- the toy signal of the simulator


def _toy(profile: str, first_after_us: float = 700.0):
    radar = SyntheticRadar(seed=4242)
    impact_index = 50_000
    radar.add_swing(impact_index)
    impact_us = sample_us(impact_index)
    first = sample_index(impact_us - 60_000)
    samples = radar.samples(first, 7200)
    pat = pattern(PROFILES[profile], float(impact_us), first_after_us)
    flashes = [(float(f.start_us), float(f.width_us)) for f in pat.flashes()]
    return samples, float(sample_us(first)), flashes, float(impact_us)


@pytest.mark.parametrize("profile", ["default", "study", "study-7"])
@pytest.mark.parametrize("first_after_us", [150.0, 700.0, 1300.0])
def test_the_toy_signal_of_the_simulator_gives_no_speed(profile, first_after_us):
    samples, first_us, flashes, impact_us = _toy(profile, first_after_us)
    for sign in (-1, 1):
        r = radar_speed(samples, 48000.0, first_us, flashes, impact_us, approach_sign=sign)
        assert r.speed_mps is None and r.reason is not None


def test_the_synthetic_records_get_no_radar_values(tmp_path):
    # Records of flopshot-synth (the simulated controller): radar status "ok", the toy signal.
    # radar_input gives a RadarValues with no value: analysis.json keeps radar.* "none".
    from flopshot.storage.reader import read_session, read_shot
    from flopshot.synth.sets.build import jobs, write_job

    folders = []
    for profile in ("default", "study"):
        for job in jobs(
            sets=["full-irons"], profiles=[profile], distances=[0.5], size="ci", count=2
        ):
            folders.append(write_job(job, tmp_path).folder)
    seen = 0
    for folder in folders:
        session = read_session(folder)
        for ref in session.records:
            record = read_shot(ref.path, load_images=False)
            assert record.radar.status == "ok" and record.radar.samples is not None
            assert radar_input(record) == RadarValues()
            seen += 1
    assert seen == 4


# ---------------------------------------------------------------- the generator


def test_the_generator_gives_the_doppler_frequency_of_a_point_that_moves_away():
    # Independent check of the generator: a point that moves directly away from the radar at
    # 30 m/s gives -2 v / lambda (-4828 Hz), from the integral of the radial speed.
    v = 30.0

    def away(t_us):
        t = (np.asarray(t_us) - 0.0) * 1e-6
        return np.stack([np.zeros_like(t), 1.0 + v * t, np.zeros_like(t)], axis=1)

    s = gen.radar_signal(
        first_us=0.0,
        n=4800,
        paths=[gen.Path(-1.0, 2e5, away, 60000.0)],
        radar_pos=(0.0, 0.0, 0.0),
        noise_sigma=0.0,
    )
    z = (s[:, 0] + 1j * s[:, 1]).astype(complex)[1000:3048]
    spec = np.abs(np.fft.fft(z * np.hanning(z.size), 1 << 16))
    f = np.fft.fftfreq(1 << 16, 1 / 48000.0)[int(np.argmax(spec))]
    assert f == pytest.approx(-2.0 * v / gen.WAVELENGTH_M, abs=2.0)


# ---------------------------------------------------------------- the physical cases


@pytest.fixture(scope="module")
def results():
    out, times = {}, []
    for p in PROFILE_NAMES:
        for d in DISTANCES:
            rows = []
            for k in range(CASES):
                c = gen.acceptance_case(p, d, k)
                start = time.perf_counter()
                r = _track(c, d)
                times.append(time.perf_counter() - start)
                rows.append((c, r))
            out[(p, d)] = rows
    return out, times


IMPACT = 1_000_000.0


def _present_unit(speed: float, after: float, second: float = 0.0) -> np.ndarray:
    """A club in front of the unit of 2026 (``DEFAULT_GEOMETRY``). ``second``: the amplitude of a
    second point at 2.2 times the distance from the radar, thus with 2.2 times the radial speed."""
    g = DEFAULT_GEOMETRY
    radar = gen.BALL_AT_REST_M - np.array([g.along_m, g.across_m, g.up_m])
    club = gen.club_arc(
        impact_us=IMPACT,
        ball_m=gen.BALL_AT_REST_M,
        speed_mps=speed,
        speed_after_mps=after,
        radius_m=1.65,
        plane_deg=55.0,
    )
    span = (IMPACT - 45_000.0, IMPACT + 30_000.0)
    paths = [gen.Path(*span, club, 60_000.0)]
    if second:
        # 2.2 ^ 2: the second point is farther away.
        far = gen.Path(*span, lambda t: radar + 2.2 * (club(t) - radar), 60_000.0 * second * 2.2**2)
        paths.append(far)
    return gen.radar_signal(
        first_us=IMPACT - 60_000.0, n=7200, paths=paths, radar_pos=radar, seed=3
    )


@pytest.mark.parametrize("profile", PROFILE_NAMES)
@pytest.mark.parametrize("distance", DISTANCES)
def test_the_club_speed_is_found_inside_7_percent(results, profile, distance):
    # Section 8.10, "Results". The arc of the generator has another radius and another plane than
    # the model in each case, and the club is slower after the impact.
    rows = results[0][(profile, distance)]
    ratio = np.array([r.speed_mps / c.club_speed_mps for c, r in rows if r.speed_mps is not None])
    assert len(ratio) >= math.ceil(0.95 * len(rows))
    assert abs(float(np.median(ratio)) - 1.0) < 0.03
    assert np.abs(ratio - 1.0).max() < 0.07


def test_the_uncertainty_covers_the_errors_of_the_generator(results):
    z = [
        (r.speed_mps - c.club_speed_mps) / r.speed_sigma_mps
        for rows in results[0].values()
        for c, r in rows
        if r.speed_mps is not None
    ]
    assert math.sqrt(float(np.mean(np.square(z)))) < 1.0


def test_the_points_come_from_the_two_sides_of_the_pass(results):
    # A club that keeps its speed after the impact is on the line of the model on the two sides. A
    # club that becomes slower leaves the line: then the data before the impact gives the speed.
    for rows in results[0].values():
        assert min(r.points_before for _, r in rows) >= RadarSettings().points_before_min
    g = DEFAULT_GEOMETRY
    for after, side in ((20.0, 30), (14.0, 0)):
        r = radar_speed(
            _present_unit(20.0, after), 48000.0, IMPACT - 60_000.0, [], IMPACT, g, approach_sign=1
        )
        assert r.speed_mps == pytest.approx(20.0, rel=0.07)
        assert r.points_before >= 30 and r.points_after >= side


def test_the_run_time_is_less_than_300_ms_for_each_record(results):
    # Measured: 0.04 s (median) on the development computer. The limit is for a loaded computer.
    assert float(np.median(results[1])) < 0.3


@pytest.mark.parametrize("speed", [13.0, 20.0, 35.0])
@pytest.mark.parametrize("level", [0.1, 0.3])
def test_a_weaker_trace_at_two_times_the_speed_is_not_the_club(speed, level):
    """The fault of version 1 (issue #516): the real records have a second trace at 2.1 to 2.3
    times the speed of the club, 20 dB or more below it."""
    for second in (0.0, level):
        r = radar_speed(
            _present_unit(speed, speed, second),
            48000.0,
            IMPACT - 60_000.0,
            [],
            IMPACT + 300.0,
            DEFAULT_GEOMETRY,
            approach_sign=1,
        )
        assert r.speed_mps == pytest.approx(speed, rel=0.05)
        assert r.points_before >= 15 and r.points_after >= 15


def test_a_practice_swing_gives_a_club_speed():
    for seed in range(4):
        c = gen.acceptance_case("study", 0.6, seed, ball=False)
        assert _track(c, 0.6).speed_mps == pytest.approx(c.club_speed_mps, rel=0.07)


def test_the_wrong_sign_of_the_frequency_does_not_give_the_speed():
    # A club that comes nearer and goes away with the other sign goes away and comes nearer.
    c = gen.acceptance_case("study", 0.6, 1)
    r = radar_speed(
        c.samples, c.fs, c.first_us, c.flashes, c.hint_us, _geometry(0.6), approach_sign=-1
    )
    assert r.speed_mps is None


def test_the_distance_is_an_input_of_the_speed():
    # 10 % in the distance changes the speed by less than 5 %: V goes with the square root of the
    # distance near the pass, and less far from it (section 8.10).
    samples = _present_unit(20.0, 20.0)
    g = DEFAULT_GEOMETRY
    near, far = (
        radar_speed(
            samples,
            48000.0,
            IMPACT - 60_000.0,
            [],
            IMPACT,
            dataclasses.replace(g, across_m=k * g.across_m),
            approach_sign=1,
        ).speed_mps
        for k in (1.0, 1.1)
    )
    assert 0.02 < far / near - 1.0 < 0.05


def test_a_distance_that_is_not_measured_makes_the_uncertainty_larger():
    # The default geometry is an assumption: one more part in quadrature, and the same speed.
    assert not DEFAULT_GEOMETRY.measured
    samples = _present_unit(20.0, 20.0)
    known, default = (
        radar_speed(samples, 48000.0, IMPACT - 60_000.0, [], IMPACT, g, approach_sign=1)
        for g in (dataclasses.replace(DEFAULT_GEOMETRY, measured=True), DEFAULT_GEOMETRY)
    )
    assert default.speed_mps == known.speed_mps
    part = RadarSettings().default_distance_sigma_fraction * known.speed_mps
    assert part > 0.0
    assert default.speed_sigma_mps == pytest.approx(math.hypot(known.speed_sigma_mps, part))


# ---------------------------------------------------------------- the blanking


def test_the_blanking_removes_an_artefact_in_the_band_of_the_doppler_signal():
    # An artefact of 0.28 ms that rings at 5 kHz (31 m/s), inside the blanked time.
    c = gen.acceptance_case("study", 0.6, 3, artefacts=False)
    t = c.first_us + np.arange(c.samples.shape[0]) * 1e6 / c.fs
    dirty = c.samples.astype(float)
    for start, _ in c.flashes:
        hit = (t >= start) & (t < start + 280.0)
        ph = 2.0 * math.pi * 5000.0 * (t[hit] - start) * 1e-6
        dirty[hit] += 2e6 * np.stack([np.cos(ph), np.sin(ph)], axis=1)
    clean = _track(c, 0.6)
    assert _track(c, 0.6, samples=np.rint(dirty)) == clean
    assert _track(c, 0.6, samples=np.rint(dirty), flashes=()) != clean


def test_the_blanked_interval_is_from_20_us_before_to_300_us_after_the_flash():
    s = RadarSettings()
    ok = _usable(np.ones((480, 2)), 48000.0, 0.0, [(5000.0, 20.0)], s)
    t = np.nonzero(~ok)[0] * 1e6 / 48000.0
    assert t.min() == pytest.approx(4980.0, abs=21.0) and t.min() >= 4980.0
    assert t.max() == pytest.approx(5320.0, abs=21.0) and t.max() <= 5320.0


# ---------------------------------------------------------------- the rejections


def test_noise_only_gives_no_values():
    for seed in range(5):
        rng = np.random.default_rng(seed)
        samples = np.rint(rng.normal(0.0, 900.0, (7200, 2)))
        r = radar_speed(samples, 48000.0, 0.0, [], 60_000.0)
        assert r.speed_mps is None and r.reason in ("no_data", "few_points", "weak", "ambiguous")


def test_a_constant_tone_gives_no_speed():
    t = np.arange(7200) / 48000.0
    for hz in (-4000.0, -1500.0, 2500.0):
        ph = 2.0 * math.pi * hz * t
        samples = 60_000.0 * np.stack([np.cos(ph), np.sin(ph)], axis=1)
        samples += np.random.default_rng(1).normal(0.0, 900.0, samples.shape)
        assert radar_speed(samples, 48000.0, 0.0, [], 60_000.0).speed_mps is None


@pytest.mark.parametrize("after", [8.0, 6.4])
def test_a_slow_club_gives_no_speed(after):
    """A chip of 8 m/s: its radial speed is below 3.7 m/s for most of the time. Only the limit of
    the mean level (``score_min_db``) refuses the line: without it the result is 18 m/s."""
    r = radar_speed(
        _present_unit(8.0, after),
        48000.0,
        IMPACT - 60_000.0,
        [],
        IMPACT,
        DEFAULT_GEOMETRY,
        approach_sign=1,
    )
    assert r.speed_mps is None and r.reason == "weak"
    assert r.raw_speed_mps > 12.0


def test_a_hint_far_from_the_pass_gives_no_speed():
    c = gen.acceptance_case("study", 0.6, 4)
    assert _track(c, 0.6, hint=c.impact_us - 25_000.0).speed_mps is None
    assert _track(c, 0.6, hint=c.impact_us + 40_000.0).speed_mps is None
    assert _track(c, 0.6, hint=None).reason == "no_hint"


@pytest.mark.parametrize(
    "samples",
    [
        np.zeros((0, 2)),
        np.zeros((7200, 2)),
        np.zeros((7200, 3)),
        np.full((7200, 2), np.nan),
        "not an array",
    ],
)
def test_bad_samples_give_no_data_and_no_exception(samples):
    r = radar_speed(samples, 48000.0, 0.0, [], 1000.0)
    assert r.speed_mps is None and r.reason == "no_data"


def test_bad_rates_and_times_give_no_data():
    s = np.ones((7200, 2))
    for fs, first in ((0.0, 0.0), (math.nan, 0.0), (48000.0, math.inf), (-1.0, 0.0)):
        assert radar_speed(s, fs, first, [], 1000.0).reason == "no_data"


# ---------------------------------------------------------------- the place of the radar


def _calibration(baseline_m: float) -> CameraCalibration:
    return CameraCalibration("c", {}, np.eye(3), np.array([baseline_m, 0.0, 0.0]), None)


def test_the_place_of_the_radar_comes_from_the_design_of_the_unit():
    # The unit frame is the frame of camera A: x toward camera B, y down, z to the ball.
    ball = [0.125, 0.109, 0.65]
    g = radar_geometry(ball, _calibration(0.25))
    assert (g.along_m, g.across_m, g.up_m) == pytest.approx((0.0358, 0.65, -0.040))
    assert g.measured
    # The enclosure version 2: 0.35 m between the cameras, the radar level with the lenses.
    g = radar_geometry([0.175, 0.109, 0.65], _calibration(0.35))
    assert (g.along_m, g.across_m, g.up_m) == pytest.approx((0.120, 0.65, -0.109))


def test_without_a_ball_or_a_calibration_the_geometry_is_the_default():
    assert radar_geometry(None, _calibration(0.25)) == DEFAULT_GEOMETRY  # measured is False
    assert radar_geometry([0.1, 0.1, 0.6], None) == DEFAULT_GEOMETRY
    assert radar_geometry([0.1, 0.1, 9.0], _calibration(0.25)) == DEFAULT_GEOMETRY
    assert radar_geometry([0.1, math.nan, 0.6], _calibration(0.25)) == DEFAULT_GEOMETRY


def test_the_place_of_the_radar_of_version_2_gives_the_speed():
    # The radar is 0.12 m behind the ball: the pass is before the impact.
    impact = 1_000_000.0
    g = RadarGeometry(0.120, 0.67, -0.109)
    club = gen.club_arc(
        impact_us=impact,
        ball_m=gen.BALL_AT_REST_M,
        speed_mps=22.0,
        speed_after_mps=18.0,
        radius_m=1.7,
        plane_deg=57.0,
    )
    samples = gen.radar_signal(
        first_us=impact - 60_000.0,
        n=7200,
        paths=[gen.Path(impact - 45_000.0, impact + 30_000.0, club, 60_000.0)],
        radar_pos=gen.BALL_AT_REST_M - np.array([g.along_m, g.across_m, g.up_m]),
    )
    r = radar_speed(samples, 48000.0, impact - 60_000.0, [], impact, g, approach_sign=1)
    # The club is slower after the impact, and the model is not: the speed is 6 % low.
    assert r.speed_mps == pytest.approx(22.0, rel=0.08)


# ---------------------------------------------------------------- radar_input


def _record(case: gen.Case, *, status="ok", mic=True, frames=True, **radar_kw) -> ShotRecord:
    starts = [int(round(a)) for a, _ in case.flashes]

    def cam():
        if not frames:
            return CameraRecord("missing", None, [FrameRecord(0, "missing")])
        return CameraRecord("ok", None, [FrameRecord(0, "ok", flash_us=list(starts))])

    controller = {
        "t": "shot",
        "mic_us": int(round(case.hint_us + SOUND_DELAY_US)) if mic else None,
        "radar_us": int(round(case.impact_us - 8000.0)),
        "flash_us": list(starts),
        "settings": {"radar_direction": 1},  # the sign of the test generator
    }
    info = dict(fs=48000, first_us=int(case.first_us), n=case.samples.shape[0], missing=0)
    info.update(radar_kw)
    return ShotRecord(
        number=3,
        session_id="s",
        created_utc="2026-12-12T10:00:00Z",
        app=AppInfo(""),
        controller=ControllerInfo(None, None, None, None),
        trigger="radar",
        clock=None,
        controller_record=controller,
        cameras={"a": cam(), "b": cam()},
        radar=RadarInfo(status, samples=case.samples, **info),
    )


def test_radar_input_gives_the_club_speed_and_no_ball_speed():
    c = gen.acceptance_case("study", 0.6, 4)
    v = radar_input(_record(c), _geometry(0.6))
    assert v is not None
    assert v.club_speed_mps == pytest.approx(c.club_speed_mps, rel=0.06)
    assert v.club_speed_sigma_mps >= 0.06 * v.club_speed_mps
    assert v.ball_speed_mps is None and v.ball_speed_sigma_mps is None  # issue #627


def test_radar_input_blanks_the_flashes_of_the_controller_record_without_frames():
    c = gen.acceptance_case("study", 0.6, 4)
    assert radar_input(_record(c)) == radar_input(_record(c, frames=False))


def test_radar_input_blanks_the_club_flashes():
    """Protocol 8 (controller link 13): the club flashes come before the impact, in the time of the
    club speed. Their artefacts must not change the values."""
    c = gen.acceptance_case("study", 0.6, 4)
    club = [round(c.flashes[0][0]) - 6000 - 5000 * k for k in range(4)]
    record = _record(c)
    dirty = np.array(record.radar.samples)
    t_us = c.first_us + np.arange(dirty.shape[0]) * 1e6 / 48000
    for start in club:
        near = (t_us >= start) & (t_us < start + 250)
        dirty[near] += np.where(np.arange(near.sum()) % 2, 2_000_000, -2_000_000)[:, None]
    record.controller_record["club_flash_us"] = club
    assert len(_record_blanks(record)) == len(c.flashes) + 4
    clean = radar_input(record, _geometry(0.6))
    radar = dataclasses.replace(record.radar, samples=dirty)
    same = radar_input(dataclasses.replace(record, radar=radar), _geometry(0.6))
    assert clean is not None and clean.club_speed_mps is not None
    # The mean of the record changes a little with the samples of the artefact that stay.
    assert same.club_speed_mps == pytest.approx(clean.club_speed_mps, rel=1e-3)


@pytest.mark.parametrize("status", ["incomplete", "none", "error"])
def test_radar_input_gives_none_for_a_radar_status_other_than_ok(status):
    c = gen.acceptance_case("study", 0.6, 4)
    assert radar_input(_record(c, status=status)) is None


@pytest.mark.parametrize(
    "radar_kw",
    [{"fs": None}, {"first_us": None}, {"missing": 12}, {"fs": "48000"}, {"first_us": math.nan}],
)
def test_radar_input_gives_none_without_the_rate_the_time_or_with_missing_samples(radar_kw):
    c = gen.acceptance_case("study", 0.6, 4)
    assert radar_input(_record(c, **radar_kw)) is None


def test_radar_input_never_raises_on_bad_data():
    c = gen.acceptance_case("study", 0.6, 4)
    rec = _record(c)
    rec.radar.samples = np.array([[1, 2, 3]])
    assert radar_input(rec) == RadarValues()
    rec.radar.samples = "not an array"
    assert radar_input(rec) in (None, RadarValues())
    rec = _record(c)
    rec.controller_record = {"mic_us": "late", "flash_us": ["x", None, 5], "settings": 3}
    assert radar_input(rec) == RadarValues()
    rec.controller_record = None
    rec.cameras = {}
    assert radar_input(rec) == RadarValues()


def test_the_hint_is_the_microphone_and_else_the_prediction_of_the_firmware():
    g = RadarGeometry(0.0, 0.686, 0.0)  # 2000 us of sound
    hint, exact = impact_hint_us({"mic_us": 10_000, "impact_pred_us": 9_000}, g)
    assert hint == pytest.approx(8000.0) and exact
    assert impact_hint_us({"mic_us": None, "impact_pred_us": 9_000}, g) == (9000.0, False)
    # Firmware 0.6.0 ignored an edge near a flash before mic_us: mic_us is possibly late.
    late = {"mic_us": 10_000, "mic_blank_us": 7_000}
    assert impact_hint_us(late, g) == (None, False)
    assert impact_hint_us({**late, "impact_pred_us": 9_000}, g) == (9000.0, False)
    assert impact_hint_us({}, g) == (None, False)


@pytest.mark.parametrize("error_us", [2000.0, 28_000.0])
def test_the_prediction_of_the_firmware_gives_no_speed(error_us):
    """The prediction is up to 28 ms from the impact (section 8.10). Nothing in the record tells how
    large the error is, thus a small error gives no speed either."""
    c = gen.acceptance_case("study", 0.6, 4, ball=False)
    rec = _record(c, mic=False)
    assert record_track(rec, _geometry(0.6)).reason == "no_hint"
    rec.controller_record["impact_pred_us"] = c.impact_us + error_us
    track = record_track(rec, _geometry(0.6))
    assert track.reason == "hint_not_exact"
    assert track.speed_mps is None and track.speed_sigma_mps is None
    assert track.raw_speed_mps is not None  # the details stay
    assert radar_input(rec, _geometry(0.6)) == RadarValues()
    # With the sound, the same record gives the speed.
    rec.controller_record["mic_us"] = c.hint_us + SOUND_DELAY_US
    speed = record_track(rec, _geometry(0.6)).speed_mps
    assert speed == pytest.approx(c.club_speed_mps, rel=0.07)
    # No samples stays no_data.
    rec.radar.samples = np.zeros((7200, 2))
    rec.controller_record["mic_us"] = None
    assert record_track(rec, _geometry(0.6)).reason == "no_data"


def test_the_version_and_the_defaults_of_the_documents():
    s = RadarSettings()
    assert RADAR_VERSION == "2.1.0"
    # 24.125 GHz (the middle of the band of the K-LC2); 48 kHz (controller link, section 4.4).
    assert s.wavelength_m == pytest.approx(0.012427, abs=1e-6)
    assert s.window_samples == 96 and s.blank_after_flash_us == 300.0
