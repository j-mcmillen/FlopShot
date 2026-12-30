"""The frame clock: numbers and times of the frames from the sample times (issue #603)."""

from __future__ import annotations

import numpy as np
import pytest
from stamp_sim import Stream, bursts, lines, stream

from flopshot.cameras.frameclock import HOLD_NS, FrameClock, TimedFrame

NOMINAL = 1e9 / 120
PERIOD = 8.29e6


def feed(clock: FrameClock, s: Stream, first: int = 0, hint: np.ndarray | None = None) -> list:
    out: list[TimedFrame] = []
    for i in range(len(s.stamp)):
        out += clock.add(
            int(s.stamp[i]),
            int(s.arrival[i]),
            bool(s.mark[i]),
            first + i,
            gap_possible=hint is not None and bool(hint[i]),
        )
    return out


def errors_ms(out: list[TimedFrame], line: np.ndarray) -> np.ndarray:
    return np.array([f.line_ns - line[f.item] for f in out]) / 1e6


def check_sequence(out: list[TimedFrame], count: int) -> None:
    assert [f.item for f in out] == list(range(count))
    assert (np.diff([f.line_ns for f in out]) > 0).all()
    assert (np.diff([f.number for f in out]) > 0).all()


def simulated(seed: int, seconds: float = 20, every: float | None = None) -> Stream:
    rng = np.random.default_rng(seed)
    period = rng.uniform(8.27e6, 8.31e6)
    line = lines(int(seconds * 1e9 / period), period, rng)
    lost = np.zeros(len(line), bool) if every is None else bursts(len(line), every, rng)
    return stream(line, lost, rng)


@pytest.mark.parametrize("seed", range(6))
def test_without_a_loss_the_times_are_sure_after_one_second(seed: int) -> None:
    s = simulated(seed)
    clock = FrameClock(NOMINAL)
    out = feed(clock, s) + clock.flush()
    check_sequence(out, len(s.stamp))
    sure = np.array([f.sure for f in out])
    assert not sure[:100].any()
    assert sure[130:].mean() > 0.999
    error = errors_ms(out, s.line)
    assert np.abs(error[sure]).max() < 1.0
    # Before that: late, never more than one block.
    assert error[~sure].min() > -1.5
    assert error[~sure].max() < 16.5 + 9
    assert clock.lost == 0
    assert clock.period_ns == pytest.approx(np.diff(s.line).mean(), rel=5e-5)


def test_the_number_of_the_lost_frames_over_many_losses() -> None:
    events = wrong = not_sure = frames = 0
    errors = []
    for seed in range(12):
        s = simulated(100 + seed, every=400)
        clock = FrameClock(NOMINAL)
        out = feed(clock, s) + clock.flush()
        check_sequence(out, len(s.stamp))
        sure = np.array([f.sure for f in out])
        start = int(np.argmax(sure))
        assert out[-1].number - out[start].number == s.number[-1] - s.number[start]
        got = np.array([f.lost_before for f in out])
        events += int((s.lost[start:] > 0).sum())
        wrong += int(((got != s.lost) & sure)[start:].sum())
        frames += len(out) - start
        not_sure += int((~sure[start:]).sum())
        errors.append(errors_ms(out, s.line)[sure])
    assert events > 100
    assert wrong <= events * 0.02
    assert not_sure < frames * 0.01
    assert np.percentile(np.abs(np.concatenate(errors)), 99.9) < 1.0


def test_a_loss_without_a_mark_is_found_and_the_hint_gives_its_place() -> None:
    """The queue of the library drops frames without a mark."""
    s = simulated(7, seconds=8, every=1e9)
    kept = np.ones(len(s.stamp), bool)
    kept[500:503] = False
    kept[700:701] = False
    s = Stream(*(a[kept] for a in (s.number, s.line, s.stamp, s.arrival, s.mark)))
    for hint in (None, s.lost > 0):
        clock = FrameClock(NOMINAL)
        out = feed(clock, s, hint=hint) + clock.flush()
        check_sequence(out, len(s.stamp))
        assert clock.lost == 4
        if hint is not None:
            assert [f.lost_before for f in out] == s.lost.tolist()


def test_a_frame_waits_100_ms_at_most_and_then_it_is_not_sure() -> None:
    clock = FrameClock(NOMINAL)
    rng = np.random.default_rng(3)
    line = lines(600, PERIOD, rng)
    s = stream(line, np.zeros(600, bool), rng, late=0)
    feed(clock, s)
    # The loss: one frame arrives alone. Its stamp agrees with two numbers.
    for lost in range(3, 9):
        end = line[-1] + (lost + 1) * PERIOD
        stamp = round(end + 5e6)  # the other number is 8.29 ms later: 13.3 ms above the line
        test = FrameClock(NOMINAL)
        feed(test, s)
        assert test.add(stamp, stamp + 500_000, True, "x") == []
        assert test.hold_until_ns == stamp + 500_000 + HOLD_NS
        assert test.expire(stamp + 500_000 + HOLD_NS - 1) == []
        (frame,) = test.expire(stamp + 500_000 + HOLD_NS)
        assert not frame.sure
        assert frame.lost_before in (lost - 1, lost)
        assert test.not_sure == 1


@pytest.mark.parametrize("pause_s", [2, 10])
@pytest.mark.parametrize("new_phase_ns", [0, 5_000_000])
def test_a_long_pause_keeps_the_period(pause_s: int, new_phase_ns: int) -> None:
    rng = np.random.default_rng(pause_s)
    line = lines(3000, PERIOD, rng)
    lost = round(pause_s * 1e9 / PERIOD)
    more = line[-1] + new_phase_ns + (lost + 1 + np.arange(600)) * PERIOD
    clock = FrameClock(NOMINAL)
    feed(clock, stream(line, np.zeros(3000, bool), rng))
    after = stream(more, np.zeros(600, bool), rng, late=0)
    out = feed(clock, after)
    assert abs(out[0].lost_before - lost) <= 2
    assert not out[0].sure
    sure = np.array([f.sure for f in out])
    assert np.argmax(sure) < 40  # 0.3 s: the period is known
    assert np.abs(errors_ms(out, more)[sure]).max() < 1.0


@pytest.mark.parametrize("told", [True, False])
@pytest.mark.parametrize("period", [8.5e6, 16.6e6])
def test_a_new_period_is_found(told: bool, period: float) -> None:
    rng = np.random.default_rng(5)
    line = lines(1200, PERIOD, rng)
    clock = FrameClock(NOMINAL)
    feed(clock, stream(line, np.zeros(1200, bool), rng))
    if told:
        clock.flush()
        clock.restart()
        assert clock.state == "search"
    after = line[-1] + (1 + np.arange(1500)) * period
    out = feed(clock, stream(after, np.zeros(1500, bool), rng, late=0))
    assert clock.state == "locked"
    assert clock.period_ns == pytest.approx(period, rel=1e-4)
    late = [f for f in out if f.item > 900]
    assert all(f.sure for f in late)
    assert np.abs(errors_ms(late, after)).max() < 1.0


def test_stamps_that_do_not_increase_do_not_stop_the_clock() -> None:
    clock = FrameClock(NOMINAL)
    out = [f for _ in range(200) for f in clock.add(1000, 2000, False)]
    out += clock.flush()
    assert len(out) == 200
    assert (np.diff([f.line_ns for f in out]) > 0).all()


def test_the_nominal_period_must_be_positive() -> None:
    with pytest.raises(ValueError, match="bad period"):
        FrameClock(0)
