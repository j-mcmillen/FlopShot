"""The flash times of the frames in stream mode without shutter edges (issue #533;
``flopshot.analysis.streamflash``)."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from flopshot.analysis import analyse_record
from flopshot.analysis import streamflash as sf
from flopshot.analysis.detect import ClassicDetector
from flopshot.analysis.frames import (
    NO_SHUTTER_TIMES,
    ball_frames,
    ball_record,
    club_frames,
    flashes_without_frame,
    image_flashes,
    lit_frames,
)
from flopshot.analysis.types import AnalysisInput
from flopshot.link.clock import format_utc_us
from flopshot.storage.model import (
    AppInfo,
    CameraRecord,
    ClockInfo,
    ControllerInfo,
    FrameRecord,
    Labels,
    ShotRecord,
    StreamInfo,
)

# The numbers of four camera records of 29 December 2026 (issue #533). The arrival times and the
# flash times are from the trigger (us). ``lit``: the first lit frame and the levels. The other
# levels are 0. ``period``: the period of the session. ``counts``: counted in the pictures.
CLUB_11 = [56359, 59734, 63264, 66740, 68638, 73038, 77438, 81838, 86238, 90638, 95038]
RECORDS: dict[str, dict[str, Any]] = {
    "11a": {
        "arrivals": "-29481 -22731 -13555 -6792 2428 9233 18450 25245 34518 51170 57905 66460 73302"
        " 82474 89617 98888 105910 114882 121960 130723 137326 146602 153301 162717 169347",
        "lit": (14, [2.62, 5.55, 0.36, 2.21, 2.12, 0.21]),
        "flashes": CLUB_11,
        "period": 8152.69,
        "counts": (2, 3, 1, 2, 2, 1),
    },
    # A time of two periods between two frames with flashes, and no flash is missing.
    "17b": {
        "arrivals": "-21222 -14837 -5694 1086 10573 17121 26715 33870 43823 50192 59707 66459 75241"
        " 82593 91354 107229 113938 123893 130556 138637 145586 155363 161646",
        "lit": (13, [2.31, 5.09, 2.21, 0.3, 2.18, 0.29]),
        "flashes": [52455, 55843, 59335, 62840, 66408, 70808, 75208, 79608, 84008, 88408, 92808],
        "period": 8160.13,
        "counts": (2, 3, 2, 1, 2, 1),
    },
    "24b": {
        "arrivals": "-20492 -13042 -4704 2397 11152 18396 27137 34175 43362 50710 59459 66618 75435"
        " 82515 91798 99337 107761 115465 123985 131754 139261 146175 155443 162579",
        "lit": (14, [4.96, 2.24, 2.32, 2.17, 1.84]),
        "flashes": [56530, 59917, 63423, 66921, 70529, 74929, 79329, 83729, 88129, 92529, 96929],
        "period": 8160.13,
        "counts": (3, 2, 2, 2, 2),
    },
    # 8 ball flashes, 1750 us apart, no club flash.
    "4a": {
        "arrivals": "-21677 -15027 -5525 1047 10333 17281 26348 33489 44136 51148 58453 65269 74479"
        " 81151 90398 97100 106313 113115 122486 129533 138879 146357 154505 161508",
        "lit": (7, [2.76, 11.47, 0.37]),
        "flashes": [3502, 5252, 7002, 8752, 10502, 12252, 14002, 15752],
        "period": 8178.75,
        "counts": (2, 5, 1),
    },
}


def data(name: str) -> tuple[list[int], list[float], list[int], float, tuple[int, ...]]:
    r = RECORDS[name]
    arrivals = [int(v) for v in r["arrivals"].split()]
    first, lit = r["lit"]
    levels = [0.0] * len(arrivals)
    levels[first : first + len(lit)] = lit
    return arrivals, levels, r["flashes"], r["period"], r["counts"]


# ---------------------------------------------------------------- real numbers


@pytest.mark.parametrize("name", ["11a", "17b", "24b"])
def test_the_real_records(name: str) -> None:
    arrivals, levels, flashes, period, counts = data(name)
    found = sf.flash_times(arrivals, levels, flashes, 12, period)
    assert found.reason is None and found.counts == counts
    first = RECORDS[name]["lit"][0]
    assert found.places[first : first + len(counts)] == tuple(range(len(counts)))
    assert found.window_us > 0 and found.count_error < 0.25
    assert 30_000 < found.delay_us < 42_000
    # Each flash is in the exposure of its frame.
    lists = found.flashes(flashes, 12)
    assert [len(lists[k]) for k in range(len(counts))] == list(counts)
    for k, items in lists.items():
        opens, closes = found.window(k)
        assert all(opens <= f.start_us + 6 <= closes for f in items)


def test_frames_after_a_long_time_have_no_exposure() -> None:
    """A frame before the long time (frames 8 and 9) can be one exposure earlier, or not."""
    arrivals, levels, flashes, period, _ = data("11a")
    found = sf.flash_times(arrivals, levels, flashes, 12, period)
    assert found.places[:9] == (None,) * 9
    assert found.places[9:] == tuple(range(-5, 11))
    # The same for the frames after a long time that follows the flashes.
    arrivals[22:] = [t + 8200 for t in arrivals[22:]]
    found = sf.flash_times(arrivals, levels, flashes, 12, period)
    assert found.places[9:] == (*range(-5, 8), None, None, None)


@pytest.mark.parametrize("gone", range(14, 20))
def test_a_lost_frame_with_flashes_is_not_certain(gone: int) -> None:
    arrivals, levels, flashes, period, _ = data("11a")
    del arrivals[gone], levels[gone]
    found = sf.flash_times(arrivals, levels, flashes, 12, period)
    assert found.reason in (sf.FRAME_LOST, sf.MORE_PATTERNS)
    assert found.places == () and found.counts == ()


def test_a_flash_in_two_frames_is_not_certain() -> None:
    """A half of a flash in each of two frames: no whole number agrees."""
    arrivals, levels, flashes, period, _ = data("24b")
    levels[14:16] = [3.6, 3.6]
    found = sf.flash_times(arrivals, levels, flashes, 12, period)
    assert found.reason == sf.NO_PATTERN


def test_few_frames_with_many_flashes_are_not_certain() -> None:
    """8 flashes in 3 frames, 5 in one of them: one pattern agrees, but the line through 3 levels
    also agrees with wrong patterns when the light of the frames differs."""
    arrivals, levels, flashes, period, _ = data("4a")
    found = sf.flash_times(arrivals, levels, flashes, 12, period)
    assert found.reason == sf.FEW_FRAMES and found.places == () and found.counts == ()


@pytest.mark.parametrize(
    ("step", "counts", "reason"),
    [
        (4400, (2, 2, 2, 2), None),
        (3000, (3, 3, 2), sf.FEW_FRAMES),  # 3 frames
        (2000, (2, 4, 4, 4), sf.FEW_FRAMES),  # 4 frames, 4 flashes in one of them
    ],
)
def test_the_limits_of_the_frames_and_of_the_flashes(
    step: int, counts: tuple[int, ...], reason: str | None
) -> None:
    flashes = [50_000 + step * n for n in range(sum(counts))]
    first = flashes[counts[0]] - 8250 - step // 2  # the opening of exposure 0
    where = [(t - first) // 8250 for t in flashes]
    assert tuple(where.count(k) for k in range(len(counts))) == counts
    arrivals = [first + 8250 * k + 33_000 for k in range(-12, 12)]
    levels = [0.0] * 12 + [2.0 * n for n in counts] + [0.0] * (12 - len(counts))
    found = sf.flash_times(arrivals, levels, flashes, 12, 8250.0)
    assert (found.reason, found.counts) == (reason, () if reason else counts)


@pytest.mark.parametrize("light", [1.0, 0.7, 0.5])
def test_falling_light_gives_no_wrong_result(light: float) -> None:
    """8 ball flashes 1750 us apart: the light falls from the first to the last lit frame. Before
    the limits of the frames, up to 70 % of the results were wrong."""
    rng = np.random.default_rng(551)
    for _ in range(20):
        opens = -rng.uniform(0, 8250) + np.arange(-12, 13) * 8250
        flashes = [1750 * n for n in range(8)]
        counts = np.array([sum(o <= t < o + 8250 for t in flashes) for o in opens])
        levels = np.interp(counts, [0, 1, 2, 3, 4, 5], [0, 0.37, 2.4, 5.4, 8.6, 11.6])
        lit = counts > 0
        levels[lit] *= np.linspace(1, light, np.count_nonzero(lit))
        found = sf.flash_times((opens + 33_000).tolist(), levels.tolist(), flashes, 0, 8250.0)
        assert found.reason is not None


def test_two_patterns_that_agree_are_not_certain() -> None:
    """8 flashes in 4 frames. The third level is between 2 and 3 flashes and the fourth between 1
    and 2: (2, 2, 2, 2) and (2, 2, 3, 1) agree. No frame is lost."""
    flashes = [3500 * n for n in range(8)]
    arrivals = [31_500 + 8250 * k for k in range(-12, 12)]
    levels = [0.0] * 12 + [2.3, 2.3, 3.5, 1.5] + [0.0] * 8
    found = sf.flash_times(arrivals, levels, flashes, 12, 8250.0)
    assert found.reason == sf.MORE_PATTERNS and found.counts == ()
    levels[12:16] = [2.4, 2.4, 2.4, 2.4]
    assert sf.flash_times(arrivals, levels, flashes, 12, 8250.0).counts == (2, 2, 2, 2)


def test_a_pattern_with_a_large_error_is_not_certain() -> None:
    """Only one pattern agrees, with an error of 0.4 flash."""
    arrivals, levels, flashes, period, _ = data("11a")
    levels[17] = 1.55
    assert sf.flash_times(arrivals, levels, flashes, 12, period).reason == sf.NO_PATTERN


def test_a_second_pattern_with_a_lost_frame_is_not_certain() -> None:
    """One pattern has all the flashes in the frames (error 0.3 or less). A second one, with a
    flash in a lost frame at the long time, has an error between 0.3 and 0.5."""
    arrivals, levels, flashes, period, _ = data("17b")
    levels[13:19] = [2.31, 5.09, 2.21, 0.45, 2.18, 0.2]
    found = sf.flash_times(arrivals, levels, flashes, 12, period)
    assert found.reason == sf.MORE_PATTERNS


def test_frames_with_one_flash_that_differ_too_much() -> None:
    arrivals, levels, flashes, period, counts = data("11a")
    levels[16], levels[19] = 0.2, 0.6
    assert sf.flash_times(arrivals, levels, flashes, 12, period).counts == counts
    levels[16] = 0.1
    assert sf.flash_times(arrivals, levels, flashes, 12, period).reason == sf.NO_PATTERN


def test_equal_levels_do_not_agree_with_different_numbers() -> None:
    """The second and the third frame have the same level: a pattern with 1 and 2 flashes in them
    is not a second pattern."""
    arrivals, levels, _, period, _ = data("17b")
    flashes = [52455, 55977, 59499, 63021, 65522, 69922, 74322, 78722, 83122, 87522, 91922]
    levels[13:19] = [5.4, 2.4, 2.4, 2.4, 2.4, 0.0]
    assert sf.flash_times(arrivals, levels, flashes, 12, period).counts == (3, 2, 2, 2, 2)


@pytest.mark.parametrize(("move", "good"), [(0, True), (-33_000, False), (70_000, False)])
def test_a_delay_that_is_not_possible(move: int, good: bool) -> None:
    """The frames of the pattern arrive 4 ms or 107 ms after the opening of the shutter."""
    arrivals, levels, flashes, period, _ = data("11a")
    found = sf.flash_times([t + move for t in arrivals], levels, flashes, 12, period)
    assert found.reason == (None if good else sf.NO_PATTERN)


def test_a_period_that_the_flashes_do_not_permit() -> None:
    """The period of the session is 2 % shorter than in the record: a longer one agrees."""
    arrivals, levels, flashes, period, counts = data("24b")
    known = 0.98 * period
    found = sf.flash_times(arrivals, levels, flashes, 12, known)
    assert found.counts == counts and found.period_us > known
    middles = [t + 6.0 for t in flashes]
    assert counts not in [p.counts for p in sf.patterns(middles, known)]


def test_the_middle_of_a_flash_selects_its_exposure() -> None:
    found = sf.FlashTimes(None, counts=(1, 1), first_open_us=1000.0, period_us=8000.0)
    lists = found.flashes([996, 8990, 8996], 12)  # the middles: 1002, 8996, 9002
    assert {k: [f.flash for f in v] for k, v in lists.items()} == {0: [0, 1], 1: [2]}


def test_the_levels_of_the_live_app_and_of_the_record_give_the_same() -> None:
    """The record has 2 decimals."""
    arrivals, levels, flashes, period, _ = data("11a")
    live = [v + 0.0049 if v else v for v in levels]
    assert [round(v, 2) for v in live] == levels
    found = sf.flash_times(arrivals, live, flashes, 12, period)
    assert found == sf.flash_times(arrivals, levels, flashes, 12, period)


def test_the_other_reasons() -> None:
    arrivals, levels, flashes, period, _ = data("11a")

    def reason(a: Any = arrivals, v: Any = levels, f: Any = flashes, p: Any = period) -> Any:
        return sf.flash_times(a, v, f, 12, p).reason

    assert reason(f=[]) == sf.NO_FLASHES
    assert reason(p=None) == reason(p=0.0) == reason(p=math.nan) == sf.NO_PERIOD
    assert reason(a=[]) == reason(a=[0] * len(levels)) == sf.NO_PERIOD
    assert reason(a=[], v=[]) == sf.NO_LIGHT
    assert reason(v=[0.0] * len(levels)) == reason(v=[None, *levels[1:]]) == sf.NO_LIGHT
    assert reason(f=[0, 10_000_000]) == sf.NO_PATTERN
    assert reason(f=[*flashes, 10**400]) == reason(f=[10**300]) == sf.NO_PATTERN
    assert reason(a=[i * 20_000 for i in range(len(levels))]) == sf.MANY_GAPS
    assert set(sf.REASON_TEXTS) == {
        sf.NO_FLASHES, sf.NO_PERIOD, sf.NO_LIGHT, sf.NO_PATTERN, sf.MORE_PATTERNS, sf.FRAME_LOST,
        sf.MANY_GAPS, sf.FEW_FRAMES, sf.EXPOSURE_SHORT, sf.BORDER_FLASH, sf.FRAME_TIMES,
    }  # fmt: skip


def test_an_exposure_shorter_than_the_period_is_not_certain() -> None:
    """A flash can be in the closed time. The patterns do not have a closed time."""
    arrivals, levels, flashes, period, counts = data("11a")
    found = sf.flash_times(arrivals, levels, flashes, 12, period, 7812.5)
    assert found.reason == sf.EXPOSURE_SHORT and found.places == ()
    for exposure in (None, period, 15_625.0):
        assert sf.flash_times(arrivals, levels, flashes, 12, period, exposure).counts == counts


@pytest.mark.parametrize("name", ["11a", "17b", "24b"])
def test_the_phase_window_has_all_the_possible_periods(name: str) -> None:
    """The largest distance of a possible border from the border of the result, over the periods:
    calculated here again with small steps of the period and of the phase."""
    arrivals, levels, flashes, period, counts = data(name)
    found = sf.flash_times(arrivals, levels, flashes, 12, period)
    middles = np.array(flashes) + 6.0
    place = np.repeat(np.arange(len(counts)), counts)
    far = 0.0
    for p in np.linspace(0.99 * period, 1.04 * period, 101):
        for first in np.arange(middles[0] - p, middles[0], 10.0):
            if (np.floor((middles - first) / p) == place).all():
                for k in range(len(counts) + 1):
                    far = max(far, abs(first + k * p - found.first_open_us - k * found.period_us))
    assert far <= found.window_us / 2 + 1
    assert found.window_us / 2 == pytest.approx(far, abs=60)


def test_the_patterns_of_one_period() -> None:
    """Each pattern has all the flashes, and each phase of its window gives it."""
    middles = [0.0, 3400.0, 6900.0, 10_400.0, 12_300.0, 16_700.0, 21_100.0]
    found = sf.patterns(middles, 8200.0)
    assert len({p.counts for p in found}) == len(found) > 4
    assert sum(p.high_us - p.low_us for p in found) == pytest.approx(8200.0)
    for p in found:
        for first in np.linspace(p.low_us + 1, p.high_us - 1, 5):
            where = [math.floor((m - first) / 8200.0) for m in middles]
            assert tuple(where.count(k) for k in range(max(where) + 1)) == p.counts


# ---------------------------------------------------------------- a simulation


def simulate(rng: np.random.Generator, spread: float, room: float = 0.0) -> Any:
    """One window as the real ones: a period of 8.15 ms to 8.28 ms, frames that arrive each
    8.0 ms and one time later by a period, the levels of the camera with a random part."""
    period, n = rng.uniform(8150, 8280), 25
    step, wait = rng.uniform(3300, 4500), rng.uniform(1500, 3000)
    flashes = np.r_[np.arange(4) * step, 3 * step + wait + np.arange(7) * 4400].round().astype(int)
    opens = -rng.uniform(0, period) + (np.arange(n) - 12) * period
    counts = [int(np.sum((flashes >= o) & (flashes < o + period))) for o in opens]
    levels = np.interp(counts, range(4), [0, 0.37, 2.4, 5.4]) * np.exp(rng.normal(0, spread, n))
    levels += room * (1 + 0.2 * np.linspace(-1, 1, n)) + rng.normal(0, 0.01, n).clip(0)
    slip = np.where(np.arange(n) >= rng.integers(0, 40), 8000, 0)
    arrivals = opens + 33_000 - 200 * np.arange(n) + slip + rng.uniform(-900, 900, n)
    known = rng.choice([8030, 8060, 8160, 8190])
    return arrivals.tolist(), levels.tolist(), flashes.tolist(), float(known), counts


@pytest.mark.parametrize(("room", "good"), [(0.0, 50), (4.0, 50)])
def test_no_wrong_result_in_a_simulation(room: float, good: int) -> None:
    rng = np.random.default_rng(533)
    known = 0
    for _ in range(60):
        arrivals, levels, flashes, period, counts = simulate(rng, 0.06, room)
        found = sf.flash_times(arrivals, levels, flashes, 0, period)
        if found.reason is None:
            known += 1
            got = [found.count(k) for k in found.places]
            assert got == counts
    assert known >= good


# ---------------------------------------------------------------- a stored record


OFFSET = 1_700_000_000_000_000
TRIGGER = 137_107_945_013


def stored(name: str = "11a", club: int = 4, **stream: Any) -> ShotRecord:
    arrivals, levels, flashes, period, _ = data(name)
    frames = [
        FrameRecord(
            frame=i,
            status="ok",
            frame_utc=format_utc_us(OFFSET + TRIGGER + t),
            level=v,
            light=v > 0.3,
        )
        for i, (t, v) in enumerate(zip(arrivals, levels, strict=True))
    ]
    info = StreamInfo(**{"missing_period_us": period, "delay_source": "assumed", **stream})
    times = [TRIGGER + t for t in flashes]
    return ShotRecord(
        number=1,
        session_id="s",
        created_utc="2026-12-29T14:33:31.330201Z",
        app=AppInfo("0", None),
        controller=ControllerInfo("0", 9, 1, 1, 1),
        trigger="radar",
        clock=ClockInfo(OFFSET, 1000, "2026-12-29T14:33:30.194260Z"),
        controller_record={
            "flash_us": times[club:],
            "club_flash_us": times[:club],
            "flash": {"width_us": 12},
        },
        cameras={"a": CameraRecord("ok", None, frames, None, info)},
    )


def test_a_stored_record_gets_its_flash_times() -> None:
    old = stored()
    new = sf.with_flash_times(old)
    cam = new.cameras["a"]
    info = cam.stream
    assert info is not None and info.shutter_source == sf.SOURCE == "flashes"
    assert info.shutter_reason is None and info.delay_source == "light"
    assert info.phase_window_us is not None and 0 < info.phase_window_us < 8200
    assert (info.frames_lit, info.light_disagrees) == (6, 0)
    balls = {f.frame: [b.flash for b in f.ball_flashes] for f in ball_frames(new, "a")}
    clubs = {f.frame: [b.flash for b in f.club_flashes] for f in club_frames(new, "a")}
    assert balls == {15: [0], 16: [1], 17: [2, 3], 18: [4, 5], 19: [6]}
    assert clubs == {14: [0, 1], 15: [2, 3]}
    assert image_flashes(new, "a") == {k: tuple(v) for k, v in balls.items()}
    # The relation of the frame clock is sufficient only if no light disagrees with it.
    assert info.lit_without_flash == info.flash_without_light == 0
    known = image_flashes(new, "a")
    for source, dark, want in (
        ("frame_clock", 0, known),
        ("frame_clock", 1, None),
        ("assumed", 0, None),
    ):
        changed = replace(info, delay_source=source, flash_without_light=dark)
        cameras = {"a": replace(cam, stream=changed)}
        assert image_flashes(replace(new, cameras=cameras), "a") == want
    # Frame 19 with one flash was too dark for ``light`` of the older app.
    assert [f.frame for f in lit_frames(new, "a")] == [14, 15, 16, 17, 18, 19]
    assert flashes_without_frame(new, "a", "ball") == []
    frame = cam.frames[17]
    assert frame.flash_us == [b.start_us for b in frame.ball_flashes]
    assert frame.open_us is not None and frame.close_us is not None
    assert frame.open_us <= frame.flash_us[0] and frame.flash_us[-1] <= frame.close_us
    assert cam.frames[0].open_us is None  # before the long time
    # The record itself did not change, and the new one stays the same in a second run.
    assert old.cameras["a"].stream.shutter_source == "none"  # type: ignore[union-attr]
    assert not old.cameras["a"].frames[17].ball_flashes
    assert sf.with_flash_times(new) is new


class Spy(ClassicDetector):
    """The frames that the analysis gives to the detector, with their number of flashes."""

    def __init__(self) -> None:
        super().__init__()
        self.seen: dict[int, int] = {}

    def detect(self, image: Any, ctx: Any) -> Any:
        self.seen[ctx.frame] = ctx.flash_count
        return super().detect(image, ctx)


def test_the_analysis_uses_the_flash_times_of_a_stored_record() -> None:
    """``analyse_record`` with a record without shutter times: the frames with ball flashes go to
    the detector."""
    record = stored()
    for frame in record.cameras["a"].frames:
        frame.image = np.full((80, 128), 2, np.uint8)
    spy = Spy()
    res = analyse_record(AnalysisInput(record, None, Labels()), spy)
    assert spy.seen == {15: 1, 16: 1, 17: 2, 18: 2, 19: 1}
    assert not res.camera_text["a"].startswith(NO_SHUTTER_TIMES)


def test_a_stored_record_with_a_flash_time_that_is_too_large() -> None:
    for key in ("flash_us", "club_flash_us"):
        record = stored()
        record.controller_record[key].append(10**400)  # type: ignore[index]
        info = sf.with_flash_times(record).cameras["a"].stream
        assert info is not None and info.shutter_reason == sf.NO_PATTERN
    record = stored()
    record.controller_record["flash"]["width_us"] = 10**400  # type: ignore[index]
    info = sf.with_flash_times(record).cameras["a"].stream  # as a record without a width
    assert info is not None and info.shutter_source == sf.SOURCE


@pytest.mark.parametrize(
    ("exposure", "reason"), [(-7, sf.EXPOSURE_SHORT), (-6, None), (None, None), (10**400, None)]
)
def test_a_stored_record_with_an_exposure_setting(exposure: Any, reason: str | None) -> None:
    record = stored()
    record.camera_settings["a"] = {
        "exposure": exposure, "exposure_auto": False, "exposure_unit": "log2 s: 2^v s",
    }  # fmt: skip
    info = sf.with_flash_times(record).cameras["a"].stream
    assert info is not None and info.shutter_reason == reason
    record.camera_settings["a"] = "x"  # type: ignore[assignment]
    info = sf.with_flash_times(record).cameras["a"].stream
    assert info is not None and info.shutter_reason is None


def test_the_new_fields_go_to_the_disk_and_back() -> None:
    cam = sf.with_flash_times(stored()).cameras["a"]
    out = cam.to_json("a")
    shutter = out["stream"]["shutter"]
    assert shutter["source"] == "flashes" and shutter["reason"] is None
    assert shutter["phase_window_us"] > 0
    assert CameraRecord.from_json(out).stream == cam.stream
    del shutter["phase_window_us"], shutter["reason"]  # an older record
    old = CameraRecord.from_json(out).stream
    assert old is not None and old.phase_window_us is None and old.shutter_reason is None


def test_a_record_that_is_not_certain_tells_the_reason() -> None:
    record = stored()
    del record.cameras["a"].frames[16]
    new = sf.with_flash_times(record)
    info = new.cameras["a"].stream
    assert info is not None and info.shutter_source == "none"
    assert info.shutter_reason == sf.FRAME_LOST
    assert not any(f.lit or f.open_us for f in new.cameras["a"].frames)
    _, notes = ball_record(new)
    assert notes["a"] == f"{NO_SHUTTER_TIMES} A frame with a flash is lost."


def test_records_that_the_rule_cannot_use() -> None:
    record = stored()
    for bad in (
        replace(record, clock=None),
        replace(record, controller_record=None),
        replace(record, cameras={}),
        stored(shutter_source="edges"),
    ):
        assert sf.with_flash_times(bad) is bad
    for text in (None, "", "yesterday", 5):
        bad = stored()
        bad.cameras["a"].frames[3].frame_utc = text  # type: ignore[assignment]
        info = sf.with_flash_times(bad).cameras["a"].stream
        assert info is not None and info.shutter_reason == sf.NO_PERIOD
    bad = replace(record, controller_record={"flash_us": "x", "club_flash_us": [None, True]})
    info = sf.with_flash_times(bad).cameras["a"].stream
    assert info is not None and info.shutter_reason == sf.NO_FLASHES
    bad = stored()
    bad.cameras["a"].frames[3].level = "x"  # type: ignore[assignment]
    info = sf.with_flash_times(bad).cameras["a"].stream
    assert info is not None and info.shutter_reason == sf.NO_LIGHT
