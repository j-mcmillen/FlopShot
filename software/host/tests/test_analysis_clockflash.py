"""The flash times of the stream frames from the frame clock (issue #603; ``clockflash``)."""

from __future__ import annotations

import collections

import numpy as np
import pytest
from clock_shots import PERIOD, WIDTH, ClockShot, make

from flopshot.analysis import clockflash as cf
from flopshot.analysis import streamflash as sf
from flopshot.analysis.clockflash import FrameTime

CLUB = [8000 + 5000 * k for k in range(5)]
BALL = [40_000 + 4400 * k for k in range(8)]
SHOTS = {"club and ball": CLUB + BALL, "ball": BALL, "two": [40_000, 44_400], "one": [40_000]}


@pytest.mark.parametrize("gap", [True, False])
@pytest.mark.parametrize("lose", [0.0, 0.04])
@pytest.mark.parametrize("name", list(SHOTS))
def test_no_wrong_list_in_a_simulation(name: str, lose: float, gap: bool) -> None:
    rng = np.random.default_rng(7)
    counts: collections.Counter[str] = collections.Counter()
    for _ in range(80):
        shot = make(rng, SHOTS[name], gap=gap, clock_us=600.0, lose=lose)
        found = shot.solve()
        wrong = 0 if found.reason else shot.faults(found)
        # "assumed" tells that the lists are possibly wrong.
        assert not wrong or found.source == "assumed"
        counts["wrong"] += bool(wrong)
        counts["lists"] += found.reason is None
    # Without a closed time the light tells the frame of almost each flash.
    assert counts["wrong"] <= 2 and counts["lists"] >= (70 if not gap else 52)


def grid(n: int = 20, first: float = 8_200.0) -> list[FrameTime]:
    return [FrameTime(first + k * PERIOD, True) for k in range(n)]


def solve(
    times: list[FrameTime], count: list[float], starts: list[int], **change: object
) -> cf.ClockTimes | None:
    levels = [2.0 + 3.0 * c for c in count]
    lit = [c > 0 for c in count]
    args: dict = {"exposure_us": 15_625.0, "tolerance_us": 700.0, "known_period_us": PERIOD}
    args |= change
    return cf.clock_flash_times(
        times, levels, [v if any(lit) else None for v in lit], starts, WIDTH, **args
    )


def lists(found: cf.ClockTimes | None, starts: list[int]) -> dict[int, list[int]]:
    assert found is not None and found.reason is None, found
    inside, _ = found.flashes(starts, WIDTH)
    return {k: [f.flash for f in v] for k, v in inside.items()}


def test_two_lit_frames_are_sufficient() -> None:
    """The light alone needs 4 frames with flashes (``FEW_FRAMES``). The exposure of frame k is
    from 8000 - P + k P to 8000 + k P here."""
    starts = [8000 + 5 * 8290 - 4000, 8000 + 6 * 8290 - 4000]
    count = [0.0] * 20
    count[5] = count[6] = 1.0
    found = solve(grid(), count, starts)
    assert lists(found, starts) == {5: [0], 6: [1]}
    assert found is not None and found.source == "light" and found.places == tuple(range(20))
    assert found.window(5) == (8000 + 4 * 8290, 8000 + 5 * 8290)
    old = sf.flash_times(
        [t.t_us for t in grid()], [2 + 3 * c for c in count], starts, WIDTH, PERIOD
    )
    assert old.reason is not None


def test_the_light_decides_a_flash_near_a_border() -> None:
    border = 8000 + 5 * 8290
    starts = [border + 100, border + 3 * 8290 - 4000]
    for first in (5, 6):
        count = [0.0] * 20
        count[first] = count[8] = 1.0
        found = solve(grid(), count, starts)
        assert lists(found, starts) == {first: [0], 8: [1]}
        assert found is not None and found.source == "light"
    # Without light nothing tells it.
    found = solve(grid(), [0.0] * 20, starts)
    assert found is not None and found.reason == sf.BORDER_FLASH
    # Light in completely different frames: the times are wrong.
    count = [0.0] * 20
    count[2] = count[12] = count[13] = 1.0
    found = solve(grid(), count, starts)
    assert found is not None and found.reason == sf.NO_PATTERN


@pytest.mark.parametrize("part", [0.7, 0.3])
def test_a_flash_in_two_frames_goes_to_the_frame_with_more_light(part: float) -> None:
    border = 8000 + 5 * 8290
    middle = [border + k * 8290 - 4000 for k in (2, 3, 4)]
    starts = [border - WIDTH // 2, *middle]
    count = [0.0] * 20
    count[5], count[6] = part, 1.0 - part
    count[7] = count[8] = count[9] = 1.0
    found = solve(grid(), count, starts)
    want = 5 if part > 0.5 else 6
    assert lists(found, starts) == {want: [0], 7: [1], 8: [2], 9: [3]}


def test_the_line_alone_is_sufficient_far_from_a_border() -> None:
    starts = [8000 + 5 * 8290 - 4000]
    found = solve(grid(), [0.0] * 20, starts)  # no light, for example a covered camera
    assert lists(found, starts) == {5: [0]}
    assert found is not None and found.source == "frame_clock"


def test_one_pattern_with_the_light_in_other_frames_gives_nothing() -> None:
    """No other pattern is possible, but the light tells that the frame times are wrong."""
    starts = [8000 + 5 * 8290 - 4000]
    count = [0.0] * 20
    count[12] = 1.0
    found = solve(grid(), count, starts)
    assert found is not None and found.reason == sf.NO_PATTERN


def test_a_flash_between_two_exposures_and_a_lost_frame() -> None:
    times = grid()
    # The setting -7: the shutter is open from 188 us to 8000 us of each period.
    starts = [8000 + 5 * 8290 - 4000, 8000 + 6 * 8290 + 230, 8000 + 9 * 8290 - 4000]
    count = [0.0] * 20
    count[5] = count[9] = 1.0
    del times[9], count[9]
    found = solve(times, count, starts, exposure_us=7812.5, tolerance_us=150.0)
    assert lists(found, starts) == {5: [0]}
    assert found is not None
    _, outside = found.flashes(starts, WIDTH)
    assert [(o.flash, o.reason) for o in outside] == [(1, "between_exposures"), (2, "no_frame")]
    assert found.missing(8000 + 2 * 8290, 8000 + 15 * 8290) == 1


def test_a_frame_with_only_the_time_of_arrival() -> None:
    times, count = grid(), [0.0] * 20
    count[5] = 1.0
    starts = [8000 + 5 * 8290 - 4000]
    times[5] = FrameTime(times[5].t_us + 17_000, False)
    assert lists(solve(times, count, starts), starts) == {5: [0]}  # only one place is free
    del times[6], count[6]  # two places, one frame
    found = solve(times, count, starts)
    assert found is not None and found.reason == sf.FRAME_TIMES


def test_times_that_are_not_sufficient_give_nothing() -> None:
    count, starts = [0.0] * 20, [40_000]
    count[4] = 1.0
    arrivals = [FrameTime(t.t_us, False) for t in grid()]
    assert solve(arrivals, count, starts) is None
    assert solve(grid(), count, starts, tolerance_us=3000.0) is None
    jump = [FrameTime(t.t_us + (3000 if k > 9 else 0), True) for k, t in enumerate(grid())]
    assert solve(jump, count, starts) is None
    assert solve(grid(), count, [10**400]).reason == sf.NO_PATTERN  # type: ignore[union-attr]
    assert solve(grid(), count, []).reason == sf.NO_FLASHES  # type: ignore[union-attr]


def test_the_grid_with_lost_frames() -> None:
    times = [FrameTime(100.0 + k * PERIOD, True) for k in (0, 1, 4, 5, 9)]
    found = cf.grid_of(times)
    assert found is not None and found[2] == (0, 1, 4, 5, 9)
    assert found[1] == pytest.approx(PERIOD)
    # Each second frame is lost: only the period of the session tells it.
    times = [FrameTime(100.0 + k * PERIOD, True) for k in (0, 2, 4, 6)]
    found = cf.grid_of(times, PERIOD * 1.01)
    assert found is not None and found[2] == (0, 2, 4, 6)
    assert cf.grid_of(times[:1]) is None
    assert cf.clock_tolerance_us(1000.0, 2.0) == pytest.approx(800.0)


def test_the_shots_of_the_simulation_have_divided_flashes() -> None:
    rng = np.random.default_rng(3)
    shots: list[ClockShot] = [make(rng, SHOTS["club and ball"], gap=False) for _ in range(300)]
    divided = [s for s in shots if s.divided]
    assert divided
    good = [s for s in divided if s.solve().reason is None]
    assert len(good) >= 0.6 * len(divided) and all(s.faults(s.solve()) == 0 for s in good)


#: The levels of three frames of the bench (30 December 2026, 8 flashes, 1750 us apart). The
#: exposures and the flashes are relative to the start of frame 6.
@pytest.mark.parametrize(
    ("light", "want"),
    [((10.16, 14.25, 1.74), [3, 4, 1]), ((1.86, 13.71, 8.97), [1, 4, 3])],
)
def test_a_lit_frame_with_one_flash_is_not_a_dark_frame(
    light: tuple[float, ...], want: list[int]
) -> None:
    """Without the one flash, the pattern 3 + 5 (5 + 3) also agrees with the light."""
    times = grid()
    opens = 8000 - PERIOD + 6 * PERIOD
    starts = [round(opens + PERIOD - 300 - 1750 * (want[0] - 1 - n)) for n in range(8)]
    levels = [0.02 * (k % 2) for k in range(20)]
    levels[6:9] = light
    lit: list[bool | None] = [k in (6, 7, 8) for k in range(20)]
    found = cf.clock_flash_times(times, levels, lit, starts, WIDTH, 15_625.0, 700.0, PERIOD)
    assert {k: len(v) for k, v in lists(found, starts).items()} == dict(
        zip((6, 7, 8), want, strict=True)
    )
    assert found is not None and found.source == "light"


def test_the_flashes_of_the_ball_at_1750_us() -> None:
    """The spacing of the bench. The exposure setting -6: no time between two exposures."""
    rng = np.random.default_rng(11)
    ball = [40_000 + 1750 * k for k in range(8)]
    counts: collections.Counter[str] = collections.Counter()
    for _ in range(200):
        shot = make(rng, ball, gap=False, clock_us=600.0)
        found = shot.solve()
        wrong = found.reason is None and shot.faults(found) > 0
        assert not wrong or found.source == "assumed"
        counts["wrong"] += wrong
        counts["lists"] += found.reason is None
    assert counts["wrong"] <= 2 and counts["lists"] >= 140


def certain(shot: ClockShot, found: cf.ClockTimes) -> bool:
    """The lists count as sure: ``delay_source`` and no frame whose light disagrees."""
    if found.reason is not None or found.source == "assumed":
        return False
    inside, _ = found.flashes(shot.starts, WIDTH)
    pairs = zip(found.places, shot.lit, strict=True)
    return all(lit is None or lit == (k in inside) for k, lit in pairs)


#: (flashes, time between them, exposure -7, light of the last flash): the smallest number of the
#: sure lists of 100 shots. Without ``_other_explains``, wrong lists of the same shots counted as
#: sure (1750 us): 2 with 0.6 and 24 with 0.5 (exposure -6), 14 and 16 (exposure -7).
FALLS = [
    *((8, 1750, False, fall, least) for fall, least in ((1.0, 60), (0.8, 75), (0.6, 0), (0.5, 3))),
    *((8, 1750, True, fall, 0) for fall in (1.0, 0.8, 0.6, 0.5)),
    *((7, 4400, gap, fall, 90) for gap in (False, True) for fall in (1.0, 0.8)),
]


@pytest.mark.parametrize(("count", "period", "gap", "fall", "least"), FALLS)
def test_light_that_falls_during_the_shot_gives_no_wrong_sure_list(
    count: int, period: int, gap: bool, fall: float, least: int
) -> None:
    starts = [1000 + period * k for k in range(count)]
    sure = wrong = 0
    for seed in range(100):
        rng = np.random.default_rng(seed)
        shot = make(rng, starts, gap=gap, spread=0.05, fall=fall, start_offset=1.15)
        found = shot.solve()
        if certain(shot, found):
            sure += 1
            wrong += shot.faults(found) > 0
    assert wrong == 0
    assert sure >= least
