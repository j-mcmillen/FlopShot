"""Stream mode: the frames of the window of a shot, with their shutter and flash times (issue
#512; ``core/stream.py``, ``core/shots.py``)."""

from __future__ import annotations

import copy
import json
import random
from fractions import Fraction
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import Rig, shot_head

from flopshot.analysis.streamflash import exposure_setting_us, with_flash_times
from flopshot.cameras.ring import RingLimits
from flopshot.cameras.service import CameraEvent
from flopshot.cameras.test_layer import synthetic_image
from flopshot.core import stream as st
from flopshot.core.checks import FrameInput, check_ball_seen
from flopshot.link.protocol import dumps_record
from flopshot.sim.stream import StreamShutters
from flopshot.storage.model import ShotRecord
from flopshot.storage.reader import read_shot

STREAM = {"a": "stream", "b": "stream"}
SHUTTERS = StreamShutters()
CLUB = {
    "mic_enable": 1,
    "mic_wait_ms": 100,
    "club_flash_count": 5,
    "club_delay_us": 8000,
    "club_flash_period_us": 5000,
    "flash_count": 8,
    "flash_period_us": 4400,
    "camera_sync": "delay",
    "shutter_open_level": 0,
}


def stream_rig(tmp_path: Any, **args: Any) -> Rig:
    rig = Rig(tmp_path, modes=dict(STREAM), **args)  # type: ignore[arg-type]
    rig.ready()
    for c in ("a", "b"):
        rig.frames.controls[c]["exposure"] = -7.0  # type: ignore[index]
    return rig


def records(rig: Rig) -> list[ShotRecord]:
    return [r for r in rig.writer.records if isinstance(r, ShotRecord)]


def club_lines(rig: Rig, shutters: StreamShutters = SHUTTERS, **args: Any) -> list[str]:
    """A shot with a radar detection at 5.0 s, 5 club flashes and 8 ball flashes."""
    lines = rig.lines(1, 5.0, settings=CLUB, stream=shutters, mic_s=0.034, **args)
    head = shot_head(lines)
    assert len(head["club_flash_us"]) == 5 and len(head["flash_us"]) == 8
    return lines


def play(
    rig: Rig,
    lines: list[str],
    shutters: StreamShutters = SHUTTERS,
    *,
    start_s: float = 4.5,
    **args: Any,
) -> Any:
    """The frames and the lines of one shot; the clock then goes to the end of the window."""
    sent = rig.stream_frames(shutters, lines, start_s, 5.4, **args)
    rig.feed(lines, at_s=5.27)
    assert not records(rig)  # the last frame of the window can still arrive
    rig.at(5.4)
    (r,) = records(rig)
    return r, sent


def true_flashes(
    head: dict[str, Any], key: str, camera: str, shutters: StreamShutters = SHUTTERS
) -> dict[int | None, list[int]]:
    """The flash numbers by the number of the exposure (None: no exposure)."""
    out: dict[int | None, list[int]] = {}
    for n, t in enumerate(head[key]):
        out.setdefault(shutters.exposure_at(camera, t + 6), []).append(n)
    return out


# ---------------------------------------------------------------- the window


def test_the_window_has_all_frames_with_their_flashes(tmp_path: Path) -> None:
    rig = stream_rig(tmp_path)
    lines = club_lines(rig)
    r, sent = play(rig, lines)
    head = shot_head(lines)
    radar = head["radar_us"]
    for c in ("a", "b"):
        cam = r.cameras[c]
        info = cam.stream
        assert cam.status == "ok" and cam.error is None
        assert (info.reference, info.from_us, info.to_us) == (
            "radar_us",
            radar - 50_000,
            radar + 220_000,
        )
        assert info.shutter_source == "edges" and info.open_rule == "exposure_setting"
        assert info.delay_source == "light" and abs(info.frame_delay_us - 14_000) < 50
        assert info.period_us == pytest.approx(8290, abs=1)
        assert info.exposure_us == pytest.approx(7831, abs=2)
        # Each exposure that overlaps the window, once, in the sequence of the time.
        due = [
            k
            for k in range(560, 660)
            if SHUTTERS.open_us(c, k) + 7831 > radar - 50_000
            and SHUTTERS.open_us(c, k) < radar + 220_000
        ]
        assert [f.frame for f in cam.frames] == list(range(len(due))) and len(due) >= 32
        ball, club = (true_flashes(head, k, c) for k in ("flash_us", "club_flash_us"))
        for f, k in zip(cam.frames, due, strict=True):
            assert abs(f.open_us - SHUTTERS.open_us(c, k)) <= 2
            assert abs(f.close_us - f.open_us - 7831) <= 2
            assert f.image is sent[c][k].payload
            assert [x.flash for x in f.ball_flashes] == ball.get(k, [])
            assert [x.flash for x in f.club_flashes] == club.get(k, [])
            assert f.flash_us == [head["flash_us"][n] for n in ball.get(k, [])]
            assert f.trigger_us is None and f.frame_delay_ms is None
        assert [x.flash for x in info.ball_outside] == ball.get(None, [])
        assert [x.flash for x in info.club_outside] == club.get(None, [])
        assert {x.reason for x in info.ball_outside + info.club_outside} <= {"between_exposures"}
        # Flashes after the 16th edge are in a frame too: the period gives their exposure.
        edges = head[f"shutter_{c}"]["edge_us"]
        assert len(edges) == 16
    assert r.format_version == 2 and r.checks["version"] == 2


def test_the_record_on_the_disk_is_the_same(tmp_path: Path) -> None:
    rig = stream_rig(tmp_path)
    r, _ = play(rig, club_lines(rig))
    rig.written()
    (folder,) = list((rig.session.folder / "records").iterdir())
    data = json.loads((folder / "shot.json").read_text("utf-8"))
    assert data["format_version"] == 2
    again = read_shot(folder, load_images=True)
    for c in ("a", "b"):
        assert again.cameras[c].stream == r.cameras[c].stream
        assert again.cameras[c].to_json(c) == r.cameras[c].to_json(c)
        assert [f.image.shape for f in again.cameras[c].frames] == [(16, 32)] * len(
            r.cameras[c].frames
        )


def test_a_shot_without_a_radar_detection_uses_the_trigger(tmp_path: Path) -> None:
    rig = stream_rig(tmp_path)
    lines = club_lines(rig)
    head = shot_head(lines)
    head["radar_us"], head["trigger"] = None, "manual"
    r, _ = play(rig, [dumps_record(head), *lines[1:]])
    info = r.cameras["a"].stream
    assert (info.reference, info.reference_us) == ("trigger_us", head["trigger_us"])


def test_a_lost_shot_record_keeps_the_frames_without_flash_times(tmp_path: Path) -> None:
    rig = stream_rig(tmp_path)
    lines = club_lines(rig)
    rig.stream_frames(SHUTTERS, lines, 4.5, 5.4)
    rig.feed(lines[1:], at_s=5.27)
    rig.at(9.0)
    (r,) = records(rig)
    for c in ("a", "b"):
        cam = r.cameras[c]
        assert cam.stream.reference == "estimate" and cam.stream.shutter_source == "none"
        assert 31 <= len(cam.frames) <= 34
        assert all(f.open_us is None and not f.lit for f in cam.frames)
        assert cam.frames_to_examine() == cam.frames


def test_the_frames_stay_when_the_ring_drops_them_during_the_shot(tmp_path: Path) -> None:
    """The first line keeps the frames of the window start."""
    rig = stream_rig(tmp_path, ring=RingLimits(stream_keep_s=0.33))
    lines = club_lines(rig)
    rig.stream_frames(SHUTTERS, lines, 4.5, 5.26)
    rig.feed(lines, at_s=5.27)
    rig.stream_frames(SHUTTERS, lines, 5.26, 5.6)
    rig.at(5.6)
    (r,) = records(rig)
    assert [r.cameras[c].status for c in "ab"] == ["ok", "ok"]


def test_a_window_that_the_ring_lost_is_partial(tmp_path: Path) -> None:
    rig = stream_rig(tmp_path)
    lines = club_lines(rig)
    rig.stream_frames(SHUTTERS, lines, 5.02, 5.4)
    rig.feed(lines, at_s=5.4)
    (r,) = records(rig)
    for c in ("a", "b"):
        cam = r.cameras[c]
        assert cam.status == "partial" and "frames of the window are missing" in cam.error
        assert cam.stream.frames_missing > 5 and len(cam.frames) > 10


def test_no_frame_is_missing(tmp_path: Path) -> None:
    rig = stream_rig(tmp_path)
    lines = club_lines(rig)
    rig.stream_frames(SHUTTERS, lines, 4.5, 5.4, cameras="a")
    rig.feed(lines, at_s=5.4)
    for t in (7.5, 7.6):  # the record waits 2.1 s for a silent camera (issue #688)
        rig.at(t)
    (r,) = records(rig)
    b = r.cameras["b"]
    assert b.status == "missing" and not b.frames and b.error.startswith(st.NO_FRAMES)
    assert {f.reason for f in b.stream.ball_outside} <= {"no_frame", "between_exposures"}
    assert len(b.stream.ball_outside) == 8
    results = {x["name"]: x["pass"] for x in r.checks["results"]}
    assert results["frame_a"] and not results["frame_b"]


def test_a_lost_frame_with_a_flash_fails_the_check(tmp_path: Path) -> None:
    rig = stream_rig(tmp_path)
    lines = club_lines(rig)
    ball = true_flashes(shot_head(lines), "flash_us", "a")
    k = next(k for k in ball if k is not None)
    r, _ = play(rig, lines, lost={("a", k)})
    cam = r.cameras["a"]
    assert cam.status == "partial" and cam.stream.frames_missing == 1
    gone = [f.flash for f in cam.stream.ball_outside if f.reason == "no_frame"]
    assert gone == ball[k]
    results = {x["name"]: x["pass"] for x in r.checks["results"]}
    assert not results["frame_a"] and results["frame_b"]


def test_two_shots_can_use_the_same_frames(tmp_path: Path) -> None:
    """The windows of two shots can overlap: a frame stays in the ring."""
    rig = stream_rig(tmp_path)
    lines = club_lines(rig)
    rig.stream_frames(SHUTTERS, lines, 4.5, 5.6)
    second = rig.lines(2, 5.15, settings=CLUB, stream=SHUTTERS, mic_s=0.034)
    rig.feed(lines + second, at_s=5.6)
    r1, r2 = records(rig)
    for c in ("a", "b"):
        assert r1.cameras[c].status == r2.cameras[c].status == "ok"


def test_one_camera_in_each_mode(tmp_path: Path) -> None:
    rig = stream_rig(tmp_path)
    rig.frames.modes["b"] = "trigger"
    lines = club_lines(rig)
    rig.stream_frames(SHUTTERS, lines, 4.5, 5.4, cameras="a")
    fb = rig.frame("b", 5.03)
    rig.feed(lines, at_s=5.4)
    (r,) = records(rig)
    assert r.cameras["a"].stream is not None and len(r.cameras["a"].frames) >= 32
    assert r.cameras["b"].stream is None and r.cameras["b"].frames[0].image is fb.payload
    assert r.format_version == 2


# ---------------------------------------------------------------- the shutter


def edges_of(shutters: StreamShutters, camera: str = "a", start: int = 100_000) -> dict[str, Any]:
    return shutters.edges(camera, start, start + 300_000, 0)


@pytest.mark.parametrize("start", [100_000, 104_000, 108_000])
@pytest.mark.parametrize("good_levels", [True, False])
@pytest.mark.parametrize("setting", [None, 7812.5])
def test_the_direction_of_an_edge_is_not_used(
    start: int, good_levels: bool, setting: float | None
) -> None:
    """#503: the recorded level of an edge can be wrong. The openings are the same."""
    shutters = StreamShutters(good_levels=good_levels)
    found = st.shutter_of(edges_of(shutters, start=start), 0, setting)
    assert found is not None
    k = found.exposure_at(shutters.open_us("a", 40) + 100)
    assert abs(found.open_us(k) - shutters.open_us("a", 40)) <= 2
    want = "exposure_setting" if setting else ("levels" if good_levels else "longer_interval")
    assert found.rule == want


def test_a_short_exposure_needs_the_setting_or_the_levels() -> None:
    shutters = StreamShutters(exposure_us=1000)
    by_setting = st.shutter_of(edges_of(shutters), 0, 976.6)
    assert by_setting is not None and by_setting.exposure_us == pytest.approx(1000, abs=2)
    # Without the setting and with wrong levels, the longer interval is not the exposure. The
    # record tells the rule, so a reader can see that nothing confirmed it.
    guess = st.shutter_of(edges_of(shutters), 0, None)
    assert guess is not None and guess.rule == "longer_interval"
    assert guess.exposure_us == pytest.approx(7290, abs=2)


@pytest.mark.parametrize(
    ("exposure_us", "setting"), [(7831, -7.0), (3925, -8.0), (1970, -9.0), (1000, -10.0)]
)
def test_the_exposure_setting_selects_the_openings(
    tmp_path: Path, exposure_us: int, setting: float
) -> None:
    """Also with the setting -8, where the open and the closed time are almost equal (3.93 ms and
    4.37 ms), and with the wrong levels of the real controller."""
    shutters = StreamShutters(exposure_us=exposure_us)
    found = st.shutter_of(edges_of(shutters), 0, 2.0**setting * 1e6)
    assert found is not None and found.rule == "exposure_setting"
    assert found.exposure_us == pytest.approx(exposure_us, abs=2)
    rig = stream_rig(tmp_path)
    for c in ("a", "b"):
        rig.frames.controls[c]["exposure"] = setting  # type: ignore[index]
    lines = club_lines(rig, shutters)
    r, _ = play(rig, lines, shutters)
    for c in ("a", "b"):
        info = r.cameras[c].stream
        assert info.open_rule == "exposure_setting"
        assert info.exposure_us == pytest.approx(exposure_us, abs=2)
        assert info.delay_source == "light" and abs(info.frame_delay_us - 14_000) < 50
        ball = true_flashes(shot_head(lines), "flash_us", c, shutters)
        assert [x.flash for x in info.ball_outside] == ball.pop(None, [])
        got = [[x.flash for x in f.ball_flashes] for f in r.cameras[c].frames if f.ball_flashes]
        assert got == [ball[k] for k in sorted(ball)]  # type: ignore[type-var]
        assert info.light_disagrees == 0


def test_a_setting_that_agrees_with_the_two_lengths_or_with_none() -> None:
    half = StreamShutters(exposure_us=4145)  # the open and the closed time are equal
    both = st.shutter_of(edges_of(half), 0, 4145.0)
    assert both is not None and both.rule == "longer_interval"
    # Far from the two lengths: the setting decides only if it is clearly nearer to one.
    far = st.shutter_of(edges_of(StreamShutters(exposure_us=1300)), 0, 976.6)
    assert far is not None and far.rule == "exposure_setting"
    assert far.exposure_us == pytest.approx(1300, abs=2)
    unclear = st.shutter_of(edges_of(StreamShutters(exposure_us=4700)), 0, 3906.25)
    assert unclear is not None and unclear.rule == "longer_interval"


def test_a_lost_edge_and_an_extra_edge_do_not_move_the_openings() -> None:
    good = edges_of(SHUTTERS)["edge_us"]
    for changed in (
        good[:5] + good[6:],
        good[1:],
        sorted([*good, good[4] + 3000]),
    ):
        found = st.shutter_of({"edge_us": changed}, 0, 7812.5)
        assert found is not None
        k = found.exposure_at(SHUTTERS.open_us("a", 40) + 100)
        assert k is not None and abs(found.open_us(k) - SHUTTERS.open_us("a", 40)) <= 3


@pytest.mark.parametrize(
    "edges",
    [
        None,
        {},
        {"edge_us": []},
        {"edge_us": [1000, 8831]},  # one exposure (trigger mode): no period
        {"edge_us": [5, 3, 1]},
        {"edge_us": "abc"},
        {"edge_us": [0, 1000, 9000, 9500, 30000, 31000, 52000, 90000]},  # not periodic
    ],
)
def test_no_period_gives_no_shutter(edges: Any) -> None:
    assert st.shutter_of(edges, 0, 7812.5) is None


def test_the_frames_stay_without_edges(tmp_path: Path) -> None:
    rig = stream_rig(tmp_path)
    lines = club_lines(rig)
    head = shot_head(lines)
    for c in ("a", "b"):
        head[f"shutter_{c}"].update(edges=0, edge_us=[], edge_level=[], open_us=None)
    r, _ = play(rig, [dumps_record(head), *lines[1:]])
    cam = r.cameras["a"]
    assert cam.stream.shutter_source == "none" and cam.stream.first_open_us is None
    assert cam.stream.delay_source == "assumed" and len(cam.frames) >= 23
    assert not any(f.lit for f in cam.frames) and not cam.stream.ball_outside
    assert cam.stream.frames_lit > 3 and cam.stream.light_disagrees is None
    # The frame of the shot is a bright one, not the first one.
    main = cam.main_frame()
    assert main.light and main.level == max(f.level for f in cam.frames)
    # The check looks at the frames with light: the app does not know their flashes.
    assert next(x for x in r.checks["results"] if x["name"] == "frame_a")["pass"]


@pytest.mark.parametrize("lost", [0, 1, 8])
def test_the_missing_frames_are_counted_without_edges(tmp_path: Path, lost: int) -> None:
    """Issue #532: the records of the first trials had 17 of 25 frames and ``null``."""
    rig = stream_rig(tmp_path)
    lines = club_lines(rig)
    head = shot_head(lines)
    for c in ("a", "b"):
        head[f"shutter_{c}"].update(edges=0, edge_us=[], edge_level=[], open_us=None)
    k0 = SHUTTERS.exposure_at("a", head["radar_us"] - 20_000)
    assert k0 is not None
    gone = {("a", k0 + d) for d in (0, 1, 3, 6, 8, 10, 13, 15)[:lost]}
    # The app knows the period from the frames before the shot.
    r, _ = play(rig, [dumps_record(head), *lines[1:]], start_s=3.5, lost=gone)
    a, b = r.cameras["a"], r.cameras["b"]
    assert a.stream.shutter_source == "none" and a.stream.frames_missing == lost
    assert (b.stream.frames_missing, b.status) == (0, "ok")
    assert a.status == ("partial" if lost else "ok")
    if lost:
        assert a.error == f"{lost} of {len(a.frames) + lost} frames of the window are missing"


def _exponential(rng: np.random.Generator, n: int) -> np.ndarray:
    return rng.exponential(2000.0, n)


def _one_of_ten_late(rng: np.random.Generator, n: int) -> np.ndarray:
    return rng.exponential(300.0, n) + (rng.random(n) < 0.1) * rng.uniform(4000, 20_000, n)


def _one_of_four_late(rng: np.random.Generator, n: int) -> np.ndarray:
    return rng.exponential(300.0, n) + (rng.random(n) < 0.25) * rng.uniform(2000, 7000, n)


PERIOD = 8290.0


def _windows(times: np.ndarray, due: np.ndarray, kept: np.ndarray, period: float) -> Any:
    """For each window of 200 ms: (the lost frames, the number that the app tells). The app has
    the frames from 20 ms before the window to 80 ms after it (core/shots.py)."""
    for start in np.arange(3e6, due[-1] - 1e6, 311_000.0):
        end = start + 200_000
        have = times[kept & (times >= start - 20_000) & (times <= end + 80_000)]
        lost = np.count_nonzero(~kept & (due >= start) & (due <= end))
        yield int(lost), st.missing_by_arrival(list(have), start, end, period)


@pytest.mark.parametrize("late", [_exponential, _one_of_ten_late, _one_of_four_late])
@pytest.mark.parametrize("lost", [0.0, 0.04])
def test_the_missing_frames_agree_with_the_truth(late: Any, lost: float) -> None:
    """Late frames are not lost frames; single lost frames are counted. The period is the one that
    the app learns from the same frames."""
    rng = np.random.default_rng(532)
    n = 12_000  # 100 s
    due = np.arange(n) * PERIOD
    times = np.maximum.accumulate(due + late(rng, n))
    kept = rng.random(n) >= lost
    memory = st.CameraMemory()
    for t in range(2, 98):
        memory.observe(times[kept & (times > (t - 2) * 1e6) & (times <= t * 1e6)])
    period, source = memory.period() or (0.0, "")
    assert source == "session" and period == pytest.approx(PERIOD, rel=0.01)
    pairs = list(_windows(times, due, kept, period))
    errors = np.array([told - truth for truth, told in pairs])
    assert len(pairs) > 250 and abs(errors).max() <= 1
    if lost:
        assert (errors == 0).mean() > 0.9
        assert sum(truth for truth, _ in pairs) > 200
    else:
        assert not errors.any()


@pytest.mark.parametrize("read_us", [9500.0, 10_500.0, 12_500.0])
def test_a_reader_that_is_always_too_slow_loses_frames(read_us: float) -> None:
    """Each read takes longer than the period, and the camera keeps only its newest frame: the
    times are regular, but 3 to 8 frames of each window are lost. The first 3 s were good."""
    n = 2400
    due = np.arange(n) * PERIOD
    times, kept = due + 500.0, np.zeros(n, dtype=bool)
    kept[due < 2.9e6] = True
    t, k = 2.9e6, int(np.count_nonzero(kept)) - 1
    while True:
        k = max(k + 1, int(t // PERIOD))  # the newest frame, or the next one
        if k >= n:
            break
        t = max(t, due[k]) + read_us
        kept[k], times[k] = True, t
    memory = st.CameraMemory()
    for s in range(2, 19):
        memory.observe(times[kept & (times > (s - 2) * 1e6) & (times <= s * 1e6)])
    period, _ = memory.period() or (0.0, "")
    assert period == pytest.approx(PERIOD, rel=0.01)
    pairs = list(_windows(times, due, kept, period))
    assert all(3 <= truth <= 9 and abs(told - truth) <= 1 for truth, told in pairs), pairs


def test_the_period_of_the_camera_in_the_session() -> None:
    assert st.shortest_period_us(np.arange(95) * PERIOD) is None
    assert st.missing_by_arrival([], 0, 200_000, PERIOD) is None
    memory = st.CameraMemory()
    assert memory.period() is None
    memory.use_settings({"exposure": -7.0}, 5)
    memory.observe(np.arange(200) * PERIOD)
    memory.observe(np.arange(200) * 10_000.0)  # frames were lost: the shorter period stays
    memory.use_settings({"exposure": -7.0}, 6)
    period, source = memory.period() or (0.0, "")
    assert (round(period), source, memory.since_ns) == (8290, "session", 0)
    memory.edges_us = 8300.0
    assert memory.period() == (8300.0, "earlier_edges")
    memory.use_settings({"exposure": -5.0}, 7)  # a new exposure can change the period
    assert memory.period() is None and memory.since_ns == 7


def test_late_frames_keep_the_status_of_the_shot(tmp_path: Path) -> None:
    """The record tells the period and its source, and a shot whose frames are only late is a
    recorded shot with its frames for the triage."""
    rig = stream_rig(tmp_path)
    lines = club_lines(rig)
    head = shot_head(lines)
    for c in ("a", "b"):
        head[f"shutter_{c}"].update(edges=0, edge_us=[], edge_level=[], open_us=None)
    r, _ = play(
        rig,
        [dumps_record(head), *lines[1:]],
        late_us=lambda _c, k: 6000 if k % 7 == 0 else 0,
    )
    for cam in r.cameras.values():
        info = cam.stream
        assert (info.frames_missing, cam.status, cam.error) == (0, "ok", None)
        assert info.missing_period_source == "session"
        assert info.missing_period_us == pytest.approx(SHUTTERS.period_us, rel=0.01)


def test_the_period_of_an_earlier_shot_is_used_without_edges(tmp_path: Path) -> None:
    rig = stream_rig(tmp_path)
    first, _ = play(rig, club_lines(rig))
    info = first.cameras["a"].stream
    assert info.missing_period_source == "edges" and info.missing_period_us == info.period_us
    lines = rig.lines(2, 7.0, settings=CLUB, stream=SHUTTERS, mic_s=0.034)
    head = shot_head(lines)
    for c in ("a", "b"):
        head[f"shutter_{c}"].update(edges=0, edge_us=[], edge_level=[], open_us=None)
    rig.stream_frames(SHUTTERS, lines, 6.5, 7.5)
    rig.feed([dumps_record(head), *lines[1:]], at_s=7.5)
    second = records(rig)[1].cameras["a"].stream
    assert (second.missing_period_source, second.frames_missing) == ("earlier_edges", 0)
    assert second.missing_period_us == info.period_us


# ---------------------------------------------------------------- frame and exposure


def test_the_delay_of_an_earlier_shot_is_used_without_light(tmp_path: Path) -> None:
    shutters = StreamShutters(delay_us=41_000)
    rig = stream_rig(tmp_path)
    lines = club_lines(rig, shutters)
    r1, _ = play(rig, lines, shutters)
    assert r1.cameras["a"].stream.delay_source == "light"
    dark = rig.lines(2, 7.0, settings=CLUB, stream=shutters, mic_s=0.034)
    rig.stream_frames(shutters, dark, 6.5, 7.5, light=False)
    rig.feed(dark, at_s=7.5)
    r2 = records(rig)[1]
    info = r2.cameras["a"].stream
    assert info.delay_source == "session" and abs(info.frame_delay_us - 41_000) < 100


def test_late_and_lost_frames_get_the_correct_exposure() -> None:
    """Random delays, late frames and lost frames: the light gives the exposure numbers."""
    rng = random.Random(4)
    shutter = st.shutter_of(edges_of(SHUTTERS), 0, None)
    assert shutter is not None
    flashes = {6: 1, 7: 2, 8: 1, 10: 1, 11: 2, 12: 2, 13: 2, 14: 1}
    for _ in range(300):
        delay = rng.uniform(8_500, 80_000)
        numbers = [k for k in range(-4, 30) if rng.random() > 0.05]
        times = [shutter.open_us(k) + delay + min(rng.expovariate(1 / 500), 6_000) for k in numbers]
        levels = [2.0 + 4.0 * flashes.get(k, 0) for k in numbers]
        found = st.match_frames(
            times,
            levels,
            shutter,
            flashes,
            known_delay_us=None,
            first_delay_us=20_000,
            delay_max_us=100_000,
        )
        assert found is not None and found.source == "light"
        assert list(found.exposures) == numbers


def test_light_that_is_not_from_the_flashes_is_not_used() -> None:
    shutter = st.shutter_of(edges_of(SHUTTERS), 0, None)
    assert shutter is not None
    times = [shutter.open_us(k) + 14_000 for k in range(20)]
    levels = [2.0 + 5.0 * (k % 3 == 0) for k in range(20)]
    found = st.match_frames(
        times,
        levels,
        shutter,
        {5: 1},
        known_delay_us=None,
        first_delay_us=14_000,
        delay_max_us=100_000,
    )
    assert found is not None and found.source == "assumed"
    assert list(found.exposures) == list(range(20))


#: The levels of the lit frames of a shot as the real cameras gave them: 1 club flash 3 levels,
#: 1 ball flash 1.8 levels, 5 ball flashes 26 levels.
LIT = {3: 3.1, 4: 8.9, 5: 2.9, 7: 7.3, 8: 18.7, 9: 1.8}
FLASHES = {3: 1, 4: 2, 5: 1, 7: 2, 8: 4, 9: 1}


@pytest.mark.parametrize("part", [1.0, 0.3, 0.2])
@pytest.mark.parametrize("change", [0.0, 2.0, 3.0, -3.0])
def test_weak_flashes_and_a_slow_change_of_the_room_light(part: float, change: float) -> None:
    """The dark level can change by 3 grey levels in the window, and the flashes can be weak."""
    rng = random.Random(7)
    shutter = st.shutter_of(edges_of(SHUTTERS), 0, 7812.5)
    assert shutter is not None
    numbers = list(range(-4, 26))
    for delay in (8_500, 14_000, 33_000, 58_000):
        levels = [
            5.0 + change * (k + 4) / 30 + part * LIT.get(k, 0.0) + rng.gauss(0, 0.02)
            for k in numbers
        ]
        found = st.match_frames(
            [shutter.open_us(k) + delay for k in numbers],
            levels,
            shutter,
            FLASHES,
            known_delay_us=None,
            first_delay_us=20_000,
            delay_max_us=100_000,
        )
        assert found is not None and found.source == "light"
        assert list(found.exposures) == numbers
        _, lit = st.brightness(numbers, levels)
        assert [k for k, v in zip(numbers, lit, strict=True) if v] == sorted(LIT)


def test_the_brightness_of_a_window_without_light() -> None:
    for levels in ([], [None, None], [4.0], [4.0 + 0.1 * k for k in range(25)], [2.0] * 25):
        _, lit = st.brightness(range(len(levels)), levels)
        assert not lit.any()


def test_the_record_tells_how_the_light_agrees(tmp_path: Path) -> None:
    """The light confirms the relation: 0 frames disagree, and each frame has its light."""
    rig = stream_rig(tmp_path)
    r, _ = play(rig, club_lines(rig))
    for c in ("a", "b"):
        cam = r.cameras[c]
        assert [f.light for f in cam.frames] == [f.lit for f in cam.frames]
        assert cam.stream.frames_lit == sum(f.lit for f in cam.frames) > 3
        assert (cam.stream.lit_without_flash, cam.stream.flash_without_light) == (0, 0)


def light_shot(tmp_path: Path, lit: Any) -> Any:
    """A shot whose frames have light at the exposures of ``lit`` (camera, number), not at the
    flashes."""
    rig = stream_rig(tmp_path)
    lines = club_lines(rig)
    k0 = {c: SHUTTERS.exposure_at(c, 5_030_000) or 0 for c in ("a", "b")}
    for c in ("a", "b"):
        t = SHUTTERS.next_arrival_us(c, 4_500_000)
        while t <= 5_400_000:
            k = SHUTTERS.exposure_at(c, t - SHUTTERS.delay_us + 1)
            assert k is not None
            image = np.full((16, 32), 20 if lit(k - k0[c]) else 2, dtype=np.uint8)
            rig.frame(c, t / 1e6, image=image)  # type: ignore[arg-type]
            t += SHUTTERS.period_us
    rig.feed(lines, at_s=5.4)
    (r,) = records(rig)
    return r


def test_light_that_disagrees_with_an_assumed_relation_fails_the_check(tmp_path: Path) -> None:
    r = light_shot(tmp_path, lambda k: k % 4 == 0)
    results = {x["name"]: x for x in r.checks["results"]}
    for c in ("a", "b"):
        cam = r.cameras[c]
        info = cam.stream
        assert info.delay_source == "assumed" and info.frames_lit > 3
        assert info.lit_without_flash == sum(bool(f.light) and not f.lit for f in cam.frames) > 0
        assert info.flash_without_light == sum(f.light is False and f.lit for f in cam.frames) > 0
        assert not results[f"frame_{c}"]["pass"]
        assert "does not agree with their flash times" in results[f"frame_{c}"]["text"]
    assert r.checks["verdict"] == "fail"


def test_a_shot_without_light_stays_usable(tmp_path: Path) -> None:
    """No lit frame (for example a simulated shot): nothing disagrees, the check passes."""
    r = light_shot(tmp_path, lambda k: False)
    results = {x["name"]: x["pass"] for x in r.checks["results"]}
    for c in ("a", "b"):
        info = r.cameras[c].stream
        assert info.delay_source == "assumed" and info.frames_lit == 0
        assert info.lit_without_flash is None and info.light_disagrees is None
        assert all(f.light is None for f in r.cameras[c].frames)
        assert any(f.ball_flashes for f in r.cameras[c].frames) and results[f"frame_{c}"]


@pytest.mark.parametrize("window_us", [100_000, 300_000])
def test_a_flash_exactly_on_a_border_is_in_the_exposure(window_us: int) -> None:
    """Issue #684: the calculation of the openings had a rounding error of less than 1 ns."""
    shutters = StreamShutters(33_000, 31_200, {"a": 1000, "b": 21_000}, 40_000)
    for trigger in range(1_155_963, 1_155_963 + 40 * 33_000, 32_999):
        for c in ("a", "b"):
            shutter = st.shutter_of(shutters.edges(c, trigger, trigger + window_us, 1))
            assert shutter is not None
            first = shutters.exposure_at(c, trigger + 33_000)
            k0 = 1 + (trigger - shutters.phase_us[c]) // 33_000 if first is None else first
            for k in range(k0, k0 + 3):
                opens = shutters.open_us(c, k)
                inside = [shutter.exposure_at(t) for t in (opens, opens + 31_200)]
                assert inside[0] is not None and inside[0] == inside[1]
                assert shutter.exposure_at(opens - 1) is None
                assert shutter.exposure_at(opens + 31_201) is None


def test_a_flash_exactly_on_a_border_of_a_fit_with_fractions() -> None:
    """Issue #684: the edges are whole numbers, but the openings of the fit are not (for example
    x.1666...). The middle of a flash is a multiple of 0.5 us, and some borders are too."""
    rng = random.Random(684)
    half = Fraction(1, 2)
    checked = 0
    for _ in range(100):
        t0 = rng.randrange(1_000_000, 4_000_000_000)
        edges = [
            t0 + i // 2 * 33_000 + i % 2 * 31_200 + rng.randint(-2, 2) for i in range(16)
        ]  # 8 openings and 8 closings
        # The same least squares fit, without a rounding error.
        groups = edges[::2], edges[1::2]
        slope = sum((k - 7 * half) * t for g in groups for k, t in enumerate(g)) / 84
        opening, closing = (Fraction(sum(g), 8) - slope * 7 * half for g in groups)
        shutter = st.shutter_of({"edge_us": edges, "edge_level": [1] * 16})
        assert shutter is not None
        for k in range(-20, 40):
            for border, outside in ((opening + k * slope, -half), (closing + k * slope, half)):
                if slope.denominator > 2 and (2 * border).denominator == 1:
                    assert shutter.exposure_at(float(border)) == k
                    assert shutter.exposure_at(float(border + outside)) is None
                    checked += 1
    assert checked > 50


def test_a_flash_at_the_edge_of_an_exposure() -> None:
    shutter = st.Shutter(0.0, 8290.0, 7831.0, "levels")
    assert shutter.exposure_at(7831) == 0 and shutter.exposure_at(7832) is None
    assert shutter.exposure_at(8290) == 1 and shutter.exposure_at(-100) is None


@pytest.mark.parametrize(
    ("settings", "want"),
    [
        ({"exposure_auto": False, "exposure": -7.0, "exposure_unit": "log2 s: x"}, 7812.5),
        ({"exposure_auto": True, "exposure": -7.0, "exposure_unit": "log2 s: x"}, None),
        ({"exposure_auto": False, "exposure": -7.0, "exposure_unit": None}, None),
        ({"exposure_auto": False, "exposure": 78.0, "exposure_unit": "log2 s: x"}, None),
        (None, None),
    ],
)
def test_the_exposure_of_the_settings(settings: Any, want: float | None) -> None:
    assert exposure_setting_us(settings) == want


# ---------------------------------------------------------------- the modes


def test_stream_frames_do_not_reach_the_core_queue(tmp_path: Path) -> None:
    rig = stream_rig(tmp_path)
    rig.stream_frames(SHUTTERS, club_lines(rig), 4.5, 5.2)
    assert rig.core.inbox.empty() and len(rig.frames.rings["a"]) > 60


def test_the_mode_of_the_service_at_the_match_time(tmp_path: Path) -> None:
    """The mode that the service has now, not the mode of an event."""
    rig = Rig(tmp_path)  # the core starts with trigger mode for both cameras
    rig.frames.modes.update(STREAM)  # type: ignore[arg-type]  # the services stream
    rig.ready()
    r, _ = play(rig, club_lines(rig))
    assert all(r.cameras[c].stream is not None for c in ("a", "b"))
    assert rig.core.camera_modes == {"a": "stream", "b": "stream"}


def test_failed_mode_change_keeps_the_mode_of_the_service(tmp_path: Path) -> None:
    rig = Rig(tmp_path, modes=STREAM)  # type: ignore[arg-type]
    # The service did not change to trigger mode: its event has the requested mode.
    event = CameraEvent(
        "a", "error", 0, "Camera A: mode trigger not set.", {"mode": "trigger", "error": "x"}
    )
    rig.core.handle(event)
    assert rig.core.camera_modes["a"] == "stream"
    rig.frames.modes["a"] = None  # type: ignore[assignment]  # no service: use the event
    rig.core.handle(
        CameraEvent("a", "mode", 0, "Camera A: mode trigger set.", {"service_mode": "trigger"})
    )
    assert rig.core.camera_modes["a"] == "trigger"


def test_trigger_frames_are_taken_from_the_ring(tmp_path: Path) -> None:
    """Trigger mode: the frame in the core queue is a wake-up; the core takes the frame
    from the ring (it never becomes an orphan). The record stays format version 1."""
    rig = Rig(tmp_path)
    rig.ready()
    fa = rig.frame("a", 5.03)
    fb = rig.frame("b", 5.03)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    (r,) = records(rig)
    assert r.cameras["a"].frames[0].image is fa.payload
    assert r.cameras["b"].frames[0].image is fb.payload
    assert len(rig.frames.rings["a"]) == 0
    assert r.format_version == 1 and r.checks["version"] == 1
    assert "stream" not in r.cameras["a"].to_json("a")
    assert "open_us" not in r.cameras["a"].to_json("a")["frames"][0]


# ---------------------------------------------------------------- the check "ball seen"


def _seen(*places: tuple[int, int], stream: bool = True) -> tuple[bool, Any]:
    frames = [FrameInput("ok", synthetic_image(640, 400, [p], radius=14)) for p in places]
    result = check_ball_seen("a", frames, stream)
    return result["pass"], result["value"]


def test_the_ball_positions_of_all_stream_frames_count_together() -> None:
    """One flash in each frame: no frame shows two positions, but the ball moves."""
    assert _seen((100, 200), (200, 190), (300, 180)) == (True, 3)
    assert _seen((100, 200), (100, 200)) == (False, 1)  # a lamp, or a ball at rest
    assert _seen((100, 200), (200, 190), stream=False) == (False, 1)  # trigger mode: no change


def test_a_stream_camera_without_a_ball_frame_does_not_see_the_ball() -> None:
    result = check_ball_seen("a", [], True)
    assert not result["pass"] and "ball flash" in result["text"]


# ---------------------------------------------------------------- without shutter edges (#533)


def open_rig(tmp_path: Path, exposure: float = -6.0) -> Rig:
    """The exposure setting is longer than the period: the shutter is always open."""
    rig = stream_rig(tmp_path)
    for c in ("a", "b"):
        rig.frames.controls[c]["exposure"] = exposure  # type: ignore[index]
    return rig


def test_the_flash_times_without_edges_agree_with_the_truth(tmp_path: Path) -> None:
    """The live record has the flash times, and the analysis of a stored record without them
    finds the same."""
    shutters = StreamShutters(exposure_us=8290)  # the shutter is always open
    rig = open_rig(tmp_path)
    lines = club_lines(rig, shutters)
    head = shot_head(lines)
    for c in ("a", "b"):
        head[f"shutter_{c}"].update(edges=0, edge_us=[], edge_level=[], open_us=None)
    r, _ = play(rig, [dumps_record(head), *lines[1:]], shutters, start_s=3.5)
    old = copy.deepcopy(r)
    for camera in ("a", "b"):
        cam = r.cameras[camera]
        info = cam.stream
        assert (info.shutter_source, info.shutter_reason) == ("flashes", None)
        assert info.delay_source == "light" and info.light_disagrees == 0
        assert not info.ball_outside and not info.club_outside
        assert abs(info.frame_delay_us - shutters.delay_us) <= info.phase_window_us
        for key, name in (("flash_us", "ball_flashes"), ("club_flash_us", "club_flashes")):
            truth = true_flashes(head, key, camera, shutters)
            want = [n for _, n in sorted(truth.items(), key=lambda i: i[1])]
            assert [
                [b.flash for b in getattr(f, name)] for f in cam.frames if getattr(f, name)
            ] == (want)
        old.cameras[camera].stream.shutter_source = "none"
        for f in old.cameras[camera].frames:
            f.open_us = f.close_us = f.light = None
            f.flash_us, f.ball_flashes, f.club_flashes = [], [], []
    again = with_flash_times(old)
    for camera in ("a", "b"):
        assert again.cameras[camera].to_json(camera) == r.cameras[camera].to_json(camera)


def test_a_lost_frame_without_edges_gives_no_flash_times(tmp_path: Path) -> None:
    shutters = StreamShutters(exposure_us=8290)
    rig = open_rig(tmp_path)
    lines = club_lines(rig, shutters)
    head = shot_head(lines)
    for c in ("a", "b"):
        head[f"shutter_{c}"].update(edges=0, edge_us=[], edge_level=[], open_us=None)
    lost = {("a", shutters.exposure_at("a", head["flash_us"][2] + 6))}
    r, _ = play(rig, [dumps_record(head), *lines[1:]], shutters, start_s=3.5, lost=lost)
    a, b = r.cameras["a"], r.cameras["b"]
    assert (a.stream.shutter_source, a.stream.shutter_reason) == ("none", "frame_lost")
    assert not any(f.lit for f in a.frames)
    assert b.stream.shutter_source == "flashes"


def test_a_short_exposure_without_edges_gives_no_flash_times(tmp_path: Path) -> None:
    """With the setting -7 (7.8 ms) the shutter is closed for a part of each period. The levels
    and the times are the same as with -6: only the setting tells it."""
    shutters = StreamShutters(exposure_us=8290)
    rig = open_rig(tmp_path, -7.0)
    rig.frames.controls["b"]["exposure"] = -6.0
    lines = club_lines(rig, shutters)
    head = shot_head(lines)
    for c in ("a", "b"):
        head[f"shutter_{c}"].update(edges=0, edge_us=[], edge_level=[], open_us=None)
    r, _ = play(rig, [dumps_record(head), *lines[1:]], shutters, start_s=3.5)
    a, b = r.cameras["a"], r.cameras["b"]
    assert (a.stream.shutter_source, a.stream.shutter_reason) == ("none", "exposure_short")
    assert not any(f.lit for f in a.frames)
    assert b.stream.shutter_source == "flashes"
    # The stored record has the settings: the analysis gives the same reason.
    assert with_flash_times(r).cameras["a"].stream.shutter_reason == "exposure_short"
