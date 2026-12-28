"""Stream mode: the frames of the window of a shot, with their shutter and flash times (issue
#512; ``core/stream.py``, ``core/shots.py``)."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import Rig, shot_head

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


def play(rig: Rig, lines: list[str], shutters: StreamShutters = SHUTTERS, **args: Any) -> Any:
    """The frames and the lines of one shot; the clock then goes to the end of the window."""
    sent = rig.stream_frames(shutters, lines, 4.5, 5.4, **args)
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
            radar + 150_000,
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
            and SHUTTERS.open_us(c, k) < radar + 150_000
        ]
        assert [f.frame for f in cam.frames] == list(range(len(due))) and len(due) >= 24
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
        assert 23 <= len(cam.frames) <= 26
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
    (r,) = records(rig)
    b = r.cameras["b"]
    assert b.status == "missing" and not b.frames and b.error == st.NO_FRAMES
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
    assert r.cameras["a"].stream is not None and len(r.cameras["a"].frames) >= 24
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
    r, _ = play(rig, [dumps_record(head), *lines[1:]], lost=gone)
    a, b = r.cameras["a"], r.cameras["b"]
    assert a.stream.shutter_source == "none" and a.stream.frames_missing == lost
    assert (b.stream.frames_missing, b.status) == (0, "ok")
    assert a.status == ("partial" if lost else "ok")
    if lost:
        assert a.error == f"{lost} of {len(a.frames) + lost} frames of the window are missing"


def test_the_period_of_the_arrivals_with_jitter_and_lost_frames() -> None:
    rng = np.random.default_rng(532)
    for _ in range(200):
        due = np.arange(37) * 8000.0
        lost = rng.random(37) < 0.3
        times = np.sort(due[~lost] + rng.exponential(700.0, int((~lost).sum())))
        period = st.arrival_period_us(list(times))
        assert period == pytest.approx(8000.0, rel=0.05)
    assert st.arrival_period_us([0.0, 8000.0, 16_000.0]) is None
    assert st.missing_by_arrival([], 0, 200_000) is None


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
    assert st.exposure_setting_us(settings) == want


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
