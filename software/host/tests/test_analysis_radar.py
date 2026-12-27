"""Tests of the radar values (vision-design.md section 8.10; task V6-T3, issue #96).

- The toy signal of the simulator (``flopshot.sim.radar``: constant tones) gives no club speed
  and no ball speed, with the reason ``no_change``. Thus the existing synthetic ``analysis.json``
  files do not change.
- The physical signal of ``radar_signal.py`` (a test-only generator that integrates the radial
  speed of moving points; it does not use the pass-by formula) with the flash patterns of the
  synth profiles ``study`` and ``study-7`` at 0.5 m, 0.6 m and 0.7 m. The count of cases comes
  from ``FLOPSHOT_RADAR_CASES`` (default 12 for each profile and distance; the acceptance of
  section 8.10 used 100).
- The blanking of the flashes acts; the rejections; ``radar_input`` never raises.
"""

from __future__ import annotations

import dataclasses
import math
import os
import time

import numpy as np
import pytest
import radar_signal as gen

from flopshot.analysis.radar import (
    RADAR_VERSION,
    RadarSettings,
    _record_blanks,
    radar_input,
    radar_speeds,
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

CASES = int(os.environ.get("FLOPSHOT_RADAR_CASES", "12"))
PROFILE_NAMES = ("study", "study-7")
DISTANCES = (0.5, 0.6, 0.7)
SOUND_DELAY_US = 2915  # 1.0 m / 343 m/s, as RadarSettings.sound_delay_hint_us


def _speeds(case: gen.Case, **kw):
    flashes = kw.pop("flashes", case.flashes)
    hint = kw.pop("hint", case.hint_us)
    return radar_speeds(case.samples, case.fs, case.first_us, flashes, hint, RadarSettings(**kw))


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
def test_the_toy_signal_of_the_simulator_gives_no_speed_with_the_reason_no_change(
    profile, first_after_us
):
    samples, first_us, flashes, impact_us = _toy(profile, first_after_us)
    # The hint of radar_input: mic_us - 2915 us = the impact of the simulator.
    r = radar_speeds(samples, 48000.0, first_us, flashes, impact_us)
    assert r.values == RadarValues()
    assert r.club.reason == "no_change" and r.ball.reason == "no_change"
    assert r.club.points >= 8 and r.ball.points >= 8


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
def cases():
    return {
        (p, d): [gen.acceptance_case(p, d, k) for k in range(CASES)]
        for p in PROFILE_NAMES
        for d in DISTANCES
    }


@pytest.fixture(scope="module")
def results(cases):
    out, times = {}, []
    for key, items in cases.items():
        rows = []
        for c in items:
            start = time.perf_counter()
            r = _speeds(c)
            times.append(time.perf_counter() - start)
            rows.append((c, r))
        out[key] = rows
    return out, times


def _errors(rows, kind):
    out = []
    for c, r in rows:
        tr = getattr(r, kind)
        truth = c.club_speed_mps if kind == "club" else c.ball_speed_mps
        if tr.speed_mps is not None:
            out.append(
                ((tr.speed_mps - truth) / truth, (tr.speed_mps - truth) / tr.speed_sigma_mps)
            )
    return np.array(out).reshape(-1, 2)


@pytest.mark.parametrize("profile", PROFILE_NAMES)
@pytest.mark.parametrize("distance", DISTANCES)
def test_the_ball_speed_that_is_found_is_inside_2_percent(results, profile, distance):
    # Section 8.10, "Results": with 100 cases the ball is found in 93 % to 100 % (the ball can
    # leave the beam before the end of the blanked flashes, risk R5); a found value is inside
    # 2 % in 98 % or more. This test keeps that state with fewer cases.
    rows = results[0][(profile, distance)]
    e = _errors(rows, "ball")
    assert len(e) >= math.floor(0.85 * len(rows))
    assert int((np.abs(e[:, 0]) < 0.02).sum()) >= math.ceil(0.95 * len(e))


@pytest.mark.parametrize("profile", PROFILE_NAMES)
@pytest.mark.parametrize("distance", DISTANCES)
def test_the_club_speed_has_the_measured_arc_bias(results, profile, distance):
    # The 3 % target of section 8.10 is NOT met: the arc of the club head is not the straight
    # line of the pass-by model (section 8.10, "Results": with 100 cases, 67 to 91 inside 3 %,
    # the 95th percentile of |error| 3.1 % to 5.1 %, the bias +0.5 % to +1.6 %). This test keeps
    # the measured state with fewer cases: the club is found, the bias is less than 3 %, and
    # 80 % of the cases are inside 6 %.
    rows = results[0][(profile, distance)]
    e = _errors(rows, "club")
    assert len(e) >= math.ceil(0.95 * len(rows))
    assert abs(float(np.mean(e[:, 0]))) < 0.03
    assert int((np.abs(e[:, 0]) < 0.06).sum()) >= math.floor(0.8 * len(rows))


def test_the_ball_uncertainty_is_not_too_small(results):
    """The RMS of z = error / sigma of the ball over all the profiles and distances is 1.5 or
    less. Section 8.10: it is about 0.4, less than the 0.7 of the contract, because the 1 %
    floor of the uncertainty is for errors that the generator does not have (the wavelength,
    +/- 0.5 %, and the drag coefficient)."""
    e = np.concatenate([_errors(rows, "ball") for rows in results[0].values()])
    assert 0.2 <= math.sqrt(float(np.mean(e[:, 1] ** 2))) <= 1.5


def test_the_club_uncertainty_with_the_model_term_from_the_generator_covers_the_errors(results):
    """The club uncertainty has ``club_model_fraction`` (5 %). This term comes from the swing
    models of the generator and of the review (section 8.10), not from real swings. Thus this
    test only shows that the term covers the errors of the generator (RMS z 1.5 or less); it is
    not an independent check of the club uncertainty."""
    e = np.concatenate([_errors(rows, "club") for rows in results[0].values()])
    assert 0.2 <= math.sqrt(float(np.mean(e[:, 1] ** 2))) <= 1.5


def test_the_run_time_is_less_than_50_ms_for_each_record(results):
    times = results[1]
    assert float(np.mean(times)) < 0.050


def test_without_a_hint_the_split_is_in_the_blanked_flashes():
    found = 0
    for k in range(4):
        c = gen.acceptance_case("study-7", 0.6, k)
        r = _speeds(c, hint=None)
        first = min(a for a, _ in c.flashes)
        last = max(a for a, _ in c.flashes) + 1512.0
        assert first <= r.impact_hint_us <= last
        if r.values.ball_speed_mps is not None:
            assert r.values.ball_speed_mps == pytest.approx(c.ball_speed_mps, rel=0.02)
            found += 1
        assert r.values.club_speed_mps == pytest.approx(c.club_speed_mps, rel=0.06)
    assert found >= 3


def test_a_club_on_a_straight_line_gives_the_speed_inside_1_percent():
    # Without the arc (radius 1000 m), the pass-by model is exact: the method has no bias.
    rp = gen.radar_placement(0.6)
    impact = 1_000_000.0
    for k, v in enumerate((26.0, 38.0, 49.0)):
        club = gen.club_arc(
            impact_us=impact,
            ball_m=gen.BALL_AT_REST_M,
            speed_mps=v,
            speed_after_mps=0.7 * v,
            radius_m=1000.0,
            plane_deg=55.0,
        )
        samples = gen.radar_signal(
            first_us=impact - 60_000.0,
            n=7200,
            paths=[gen.Path(impact - 45_000.0, impact + 30_000.0, club, 60_000.0)],
            radar_pos=rp,
            seed=k,
        )
        flashes = [(impact - 3000.0 + 1750.0 * i, 12.0) for i in range(8)]
        r = radar_speeds(samples, 48000.0, impact - 60_000.0, flashes, impact)
        assert r.club.speed_mps == pytest.approx(v, rel=0.01)


@pytest.mark.parametrize("v", [22.0, 25.0, 30.0])
def test_slow_straight_lines_give_the_speed_inside_1_percent(v):
    # Review of pull request #212, finding C2: the mean of each 2 ms window moved the peaks
    # below about 1.2 kHz (at 22 m/s the worst case was +30 %). With one DC value for the
    # record, the error is less than 1 % at 0.5 m, 0.6 m and 0.7 m and for t0 from -2 ms to
    # +8 ms around the impact (section 8.10).
    impact = 1_000_000.0
    flashes = [(impact - 3000.0 + 1750.0 * i, 12.0) for i in range(8)]
    for dist in DISTANCES:
        rp = gen.radar_placement(dist)
        for k, t0_ms in enumerate((-2.0, 2.0, 5.0, 8.0)):
            t0 = impact + t0_ms * 1000.0

            def line(t_us, rp=rp, t0=t0):
                t = (np.asarray(t_us) - t0) * 1e-6
                return np.stack([rp[0] + v * t, np.zeros_like(t), np.full_like(t, 0.03)], axis=1)

            samples = gen.radar_signal(
                first_us=impact - 60_000.0,
                n=7200,
                paths=[gen.Path(impact - 45_000.0, impact + 30_000.0, line, 60_000.0)],
                radar_pos=rp,
                seed=k + int(dist * 100),
            )
            r = radar_speeds(samples, 48000.0, impact - 60_000.0, flashes, impact)
            assert r.club.speed_mps == pytest.approx(v, rel=0.01), (dist, t0_ms)


def test_a_slow_tone_keeps_its_frequency():
    # A pure tone at 350 Hz and 700 Hz: the track points are at the tone (the window mean of
    # the first version moved them by +238 Hz and -56 Hz).
    from flopshot.analysis import radar as mod

    n = 4800
    t = np.arange(n) / 48000.0
    s = RadarSettings()
    for f0 in (350.0, 700.0, 1500.0):
        z = 300000.0 * np.exp(2j * np.pi * f0 * t)
        z = z - z.mean()
        ok = np.ones(n, dtype=bool)
        _, f, _ = mod._track_points(z / 2.0**23, ok, 48000.0, 0.0, 0.0, 1e5, s)
        assert np.max(np.abs(f - f0)) < 5.0


# ---------------------------------------------------------------- a swing without a ball


@pytest.mark.parametrize("after", [1.0, 0.97])
def test_a_practice_swing_without_a_ball_gives_no_ball_value(after):
    # Review finding C3: the club after the impact (at 1.0 and 0.97 x its speed) must not be a
    # ball speed. Section 8.10: 0 of 12 found for both (the first version: 11 of 12 at 1.0).
    for k in range(6):
        c = gen.acceptance_case("study", 0.6, k, ball=False, after_fraction=after)
        r = _speeds(c)
        assert r.values.ball_speed_mps is None
        assert r.ball.reason in {"slower_than_club", "club_line"}
        assert r.values.club_speed_mps is not None


def test_smash_factors_below_1_1_give_no_ball_value_and_above_it_a_value():
    # Section 8.10: smash 1.05 gives no ball value (0 of 12), 1.15 a value in 10 of 12 (the
    # radar club speed is about 1 % high, thus the ratio is near 1.1), 1.3 in 12 of 12.
    found = {1.05: 0, 1.15: 0, 1.3: 0}
    for smash in found:
        for k in range(6):
            c = gen.acceptance_case("study", 0.6, k, smash=smash)
            r = _speeds(c)
            if r.values.ball_speed_mps is not None:
                found[smash] += 1
                assert r.values.ball_speed_mps == pytest.approx(c.ball_speed_mps, rel=0.02)
    assert found[1.05] == 0
    assert found[1.15] >= 4
    assert found[1.3] == 6


def test_a_ball_track_on_the_line_of_the_club_is_rejected():
    from flopshot.analysis import radar as mod

    s = RadarSettings()
    club = mod.RadarTrack("club", 40.0, 2.0, 1_004_000.0, 0.5, 60, 0.3, 10.0, None, 0.0, 40.0)
    same = mod.RadarTrack("ball", 45.0, 0.5, 1_004_500.0, 0.52, 60, 0.3, 10.0, None, 0.0, 45.0)
    other = mod.RadarTrack("ball", 45.0, 0.5, 1_006_000.0, 0.52, 60, 0.3, 10.0, None, 0.0, 45.0)
    assert mod._not_the_club(same, club, s).reason == "club_line"
    assert mod._not_the_club(same, club, s).speed_mps is None
    assert mod._not_the_club(other, club, s).speed_mps == 45.0
    slow = mod.RadarTrack("ball", 43.0, 0.5, 1_009_000.0, 0.8, 60, 0.3, 10.0, None, 0.0, 43.0)
    assert mod._not_the_club(slow, club, s).reason == "slower_than_club"


# ---------------------------------------------------------------- the ball speed at the launch


def test_the_ball_speed_is_the_launch_speed_and_the_track_gives_its_time(results):
    # Review finding C4: the fit has the drag of the flight model of the repo, thus the ball
    # speed is the speed at the launch. Without the drag the bias was -1.4 % (section 8.10).
    e = np.concatenate([_errors(rows, "ball") for rows in results[0].values()])
    assert abs(float(np.mean(e[:, 0]))) < 0.006
    for rows in results[0].values():
        for c, r in rows:
            if r.ball.speed_mps is not None:
                assert c.hint_us + 5_000.0 < r.ball.time_us < c.hint_us + 40_000.0
                assert r.ball.measured_speed_mps < r.ball.speed_mps
    c = gen.acceptance_case("study", 0.6, 1)
    no_drag = _speeds(c, drag_k_per_m=0.0).ball
    with_drag = _speeds(c).ball
    assert no_drag.speed_mps < with_drag.speed_mps
    # The fit without drag gives about the speed of the data (it weights the later points a
    # little more than the mean time).
    assert no_drag.speed_mps == pytest.approx(with_drag.measured_speed_mps, rel=0.01)


# ---------------------------------------------------------------- the blanking


def test_the_blanking_of_the_flashes_acts():
    # The same cases without the flash times (no blanking): the artefacts of 2e6 counts give
    # other track points, thus other numbers or a rejection.
    changed = 0
    for k in range(6):
        c = gen.acceptance_case("study", 0.6, k)
        blanked = _speeds(c)
        raw = _speeds(c, flashes=())
        assert blanked.values.ball_speed_mps is not None
        assert blanked.values.club_speed_mps is not None
        if raw.values != blanked.values:
            changed += 1
    assert changed == 6


def test_the_blanking_removes_an_artefact_in_the_band_of_the_doppler_signal():
    # An artefact that rings at 9 kHz (2e6 counts for 1 ms) at each flash start. With the
    # blanking, the values are exactly the values without the artefact. Without the blanking,
    # the windows near the flashes give track points at 9 kHz (the longest-run rule of the
    # track then removes most of them, thus the speeds change less than the points).
    from flopshot.analysis import radar as mod

    s = RadarSettings()
    for k in range(3):
        clean = _speeds(gen.acceptance_case("study", 0.6, k, artefacts=False))
        c = gen.acceptance_case("study", 0.6, k, artefact_hz=9000.0)
        assert _speeds(c).values == clean.values
        z = (c.samples[:, 0] + 1j * c.samples[:, 1]) / 2.0**23
        first = min(a for a, _ in c.flashes)
        last = max(a for a, _ in c.flashes) + 1000.0
        for blanks, expected in ((c.flashes, 0), ((), 10)):
            ok = mod._usable(c.samples.astype(float), c.fs, c.first_us, blanks, s)
            t, f, _ = mod._track_points(z, ok, c.fs, c.first_us, first - 2000.0, last + 2000.0, s)
            near_9k = int((np.abs(f - 9000.0) < 100.0).sum())
            assert near_9k >= expected if expected else near_9k == 0


def test_without_artefacts_the_blanking_changes_the_speeds_only_a_little():
    # Without artefacts, the blanking only removes data: the speeds stay inside the limits.
    c = gen.acceptance_case("study-7", 0.5, 3, artefacts=False)
    r = _speeds(c)
    assert r.values.ball_speed_mps == pytest.approx(c.ball_speed_mps, rel=0.02)
    assert r.values.club_speed_mps == pytest.approx(c.club_speed_mps, rel=0.06)


def test_the_blanked_interval_is_from_20_us_before_to_1500_us_after_the_flash():
    # A window that touches a blanked sample is not used: with one flash in the middle of a
    # steady tone, no track point has a window centre within 1 ms of the blanked interval.
    n = 4800
    t = np.arange(n) / 48000.0
    z = 200000.0 * np.exp(2j * np.pi * 5000.0 * t)
    samples = np.stack([z.real, z.imag], axis=1).astype(np.int32)
    from flopshot.analysis import radar as mod

    s = RadarSettings()
    ok = mod._usable(samples.astype(float), 48000.0, 0.0, [(50_000.0, 12.0)], s)
    blank_t = np.arange(n)[~ok] * 1e6 / 48000.0
    assert blank_t.min() >= 50_000.0 - 20.0 and blank_t.min() < 50_000.0 - 20.0 + 1e6 / 48000.0
    assert blank_t.max() <= 51_512.0 and blank_t.max() > 51_512.0 - 1e6 / 48000.0


# ---------------------------------------------------------------- the rejections


def test_a_hint_far_from_the_pass_gives_the_reason_t0_or_no_track():
    c = gen.acceptance_case("study", 0.5, 1)
    r = _speeds(c, hint=c.hint_us - 30_000.0)
    assert r.values.club_speed_mps is None
    assert r.club.reason in {"t0", "few_points", "no_change", "no_data", "distance", "residual"}


def test_noise_only_gives_no_values():
    rng = np.random.default_rng(3)
    samples = rng.normal(0.0, 900.0, size=(7200, 2)).astype(np.int32)
    r = radar_speeds(samples, 48000.0, 0.0, [], 60_000.0)
    assert r.values == RadarValues()
    assert r.club.reason is not None and r.ball.reason is not None


def test_a_short_track_gives_the_reason_few_points():
    c = gen.acceptance_case("study", 0.5, 2)
    # 1.5 ms before the start of the blanked flashes: 2 or 3 windows.
    r = _speeds(c, club_track_us=1500.0)
    assert r.values.club_speed_mps is None
    assert r.club.reason in {"few_points", "no_data"}


@pytest.mark.parametrize(
    "samples",
    [
        np.zeros((0, 2), dtype=np.int32),
        np.zeros((10, 2), dtype=np.int32),
        np.zeros((7200, 3), dtype=np.int32),
        np.full((7200, 2), np.nan),
        np.array(["a", "b"]),
    ],
)
def test_bad_samples_give_no_data_and_no_exception(samples):
    r = radar_speeds(samples, 48000.0, 0.0, [], 1000.0)
    assert r.values == RadarValues()
    assert r.club.reason == "no_data" and r.ball.reason == "no_data"


def test_bad_rates_and_times_give_no_data():
    s = np.zeros((7200, 2), dtype=np.int32)
    for fs, first in ((0.0, 0.0), (math.nan, 0.0), (48000.0, math.inf), ("x", 0.0)):
        r = radar_speeds(s, fs, first, [], 1000.0)
        assert r.values == RadarValues()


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


def test_radar_input_gives_the_speeds_of_a_record():
    c = gen.acceptance_case("study", 0.6, 4)
    v = radar_input(_record(c))
    assert v is not None
    assert v.ball_speed_mps == pytest.approx(c.ball_speed_mps, rel=0.02)
    assert v.club_speed_mps == pytest.approx(c.club_speed_mps, rel=0.06)
    assert v.ball_speed_sigma_mps > 0.0 and v.club_speed_sigma_mps > 0.0


def test_radar_input_blanks_the_flashes_of_the_controller_record_without_frames():
    c = gen.acceptance_case("study", 0.6, 4)
    with_frames = radar_input(_record(c))
    without_frames = radar_input(_record(c, frames=False))
    assert without_frames is not None
    assert without_frames.ball_speed_mps == pytest.approx(with_frames.ball_speed_mps, rel=0.002)


def test_radar_input_blanks_the_club_flashes():
    """Protocol 8 (controller link 13): the club flashes come before the impact, in the time of the
    club speed. Their artefacts must not change the values."""
    c = gen.acceptance_case("study", 0.6, 4)
    club = [round(c.flashes[0][0]) - 6000 - 5000 * k for k in range(6)]
    record = _record(c)
    dirty = np.array(record.radar.samples)
    t_us = c.first_us + np.arange(dirty.shape[0]) * 1e6 / 48000
    for start in club:
        near = (t_us >= start) & (t_us < start + 1000)
        dirty[near] += np.where(np.arange(near.sum()) % 2, 2_000_000, -2_000_000)[:, None]
    record.controller_record["club_flash_us"] = club
    assert len(_record_blanks(record)) == len(c.flashes) + 6
    clean = radar_input(record)
    radar = dataclasses.replace(record.radar, samples=dirty)
    same = radar_input(dataclasses.replace(record, radar=radar))
    assert clean is not None and clean.club_speed_mps is not None
    assert same == clean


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
    rec.controller_record = {"mic_us": "late", "flash_us": ["x", None, 5]}
    assert isinstance(radar_input(rec), RadarValues)
    rec.controller_record = None
    rec.cameras = {}
    assert isinstance(radar_input(rec), RadarValues)


def test_without_the_microphone_the_split_must_be_after_the_radar_detection():
    c = gen.acceptance_case("study", 0.6, 4)
    rec = _record(c, mic=False)
    v = radar_input(rec)
    assert isinstance(v, RadarValues)
    # A radar detection after the whole data: the split is before it, thus no values.
    rec.controller_record["radar_us"] = int(c.first_us + 200_000)
    assert radar_input(rec) == RadarValues()


def test_a_late_microphone_time_is_not_the_hint():
    # Firmware 0.6.0 ignored an edge near a flash (mic_blank_us) before mic_us: mic_us is
    # possibly late, thus radar_input uses the split in the blanked flashes, not mic_us.
    c = gen.acceptance_case("study", 0.6, 4)
    late = _record(c)
    late.controller_record["mic_us"] += 9000  # the first edge after the flash sequence
    late.controller_record["mic_blank_us"] = int(c.impact_us + SOUND_DELAY_US)
    no_mic = _record(c, mic=False)
    assert radar_input(late) == radar_input(no_mic)
    assert radar_input(late).ball_speed_mps == pytest.approx(c.ball_speed_mps, rel=0.02)


def test_the_version_and_the_defaults_of_the_documents():
    s = RadarSettings()
    assert RADAR_VERSION == "1.0.0"
    # 24.125 GHz (the middle of the band of the K-LC2); 48 kHz (controller link, section 4.4).
    assert s.wavelength_m == pytest.approx(0.012427, abs=1e-6)
    assert s.window_samples == 96 and s.blank_after_flash_us == 1500.0
