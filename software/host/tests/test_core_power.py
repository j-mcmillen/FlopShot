"""The request against the sleep of the computer and the wake watch (issue #428).

The system call is simulated. Only ``test_windows_real_request`` calls the real Windows
function, and only on Windows.
"""

from __future__ import annotations

import subprocess
import sys
import threading

import pytest

from flopshot.core import power
from flopshot.core.power import (
    ES_CONTINUOUS,
    ES_DISPLAY_REQUIRED,
    ES_SYSTEM_REQUIRED,
    SleepBlock,
    WakeWatch,
    WindowsSleepSystem,
)

WAIT_S = 10.0  # the longest wait for an event; a good run waits much less


class FakeSystem:
    """Records the calls and the thread of each call. A result can be an exception."""

    def __init__(self, set_result: object = 1, clear_result: object = 1) -> None:
        self.set_result = set_result
        self.clear_result = clear_result
        self.calls: list[tuple[str, threading.Thread]] = []

    def _call(self, name: str, result: object) -> int:
        self.calls.append((name, threading.current_thread()))
        if isinstance(result, Exception):
            raise result
        assert isinstance(result, int)
        return result

    def set_request(self) -> int:
        return self._call("set", self.set_result)

    def clear_request(self) -> int:
        return self._call("clear", self.clear_result)

    @property
    def names(self) -> list[str]:
        return [name for name, _ in self.calls]


def in_thread(fn) -> None:
    thread = threading.Thread(target=fn)
    thread.start()
    thread.join(WAIT_S)
    assert not thread.is_alive()


# --- SleepBlock ---------------------------------------------------------------------------


def test_hold_and_release_in_one_own_thread() -> None:
    system = FakeSystem()
    block = SleepBlock(system)
    assert not block.held
    assert block.hold() is True
    assert block.held
    assert "asked the system not to go to sleep" in block.text
    assert system.names == ["set"]
    holder = system.calls[0][1]
    assert holder is not threading.current_thread()
    assert holder.is_alive()  # Windows keeps the request only while its thread lives
    assert holder.daemon
    block.release()
    assert not block.held
    assert "can go to sleep again" in block.text
    assert system.names == ["set", "clear"]
    assert system.calls[1][1] is holder
    assert not holder.is_alive()


def test_two_holds_and_two_releases_make_one_call_each() -> None:
    system = FakeSystem()
    block = SleepBlock(system)
    assert block.hold() and block.hold()
    block.release()
    block.release()
    assert system.names == ["set", "clear"]


def test_hold_again_after_a_release() -> None:
    system = FakeSystem()
    block = SleepBlock(system)
    for _ in range(2):
        assert block.hold()
        block.release()
    assert system.names == ["set", "clear"] * 2


def test_release_with_no_hold_does_nothing() -> None:
    system = FakeSystem()
    block = SleepBlock(system)
    text = block.text
    block.release()
    assert system.calls == []
    assert block.text == text


def test_release_from_another_thread_after_the_end_of_the_first() -> None:
    system = FakeSystem()
    block = SleepBlock(system)
    in_thread(block.hold)  # this thread is gone after the call
    assert block.held
    in_thread(block.release)
    assert not block.held
    assert system.names == ["set", "clear"]
    assert system.calls[0][1] is system.calls[1][1]


def test_holds_and_releases_from_many_threads_stay_in_pairs() -> None:
    system = FakeSystem()
    block = SleepBlock(system)

    def work() -> None:
        for _ in range(20):
            block.hold()
            block.release()

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(WAIT_S)
    block.release()
    assert not block.held
    assert system.names == ["set", "clear"] * (len(system.calls) // 2)
    assert all(a[1] is b[1] for a, b in zip(system.calls[::2], system.calls[1::2], strict=True))


@pytest.mark.parametrize(
    ("result", "text"), [(OSError("no entry point"), "no entry point"), (0, "refused")]
)
def test_failed_set_call(result: object, text: str) -> None:
    system = FakeSystem(set_result=result)
    block = SleepBlock(system)
    assert block.hold() is False
    assert not block.held
    assert text in block.text
    block.release()
    assert system.names == ["set"]  # nothing to clear
    system.set_result = 1
    assert block.hold() is True  # the next call tries again
    block.release()


@pytest.mark.parametrize("result", [OSError("clear failed"), 0])
def test_failed_clear_call(result: object) -> None:
    system = FakeSystem(clear_result=result)
    block = SleepBlock(system)
    assert block.hold()
    block.release()
    assert not block.held
    assert "failed" in block.text
    # The thread is gone also here: Windows has no thread to keep the request for.
    assert not system.calls[0][1].is_alive()


def test_set_call_with_no_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    """``hold()`` gives up. If the call returns later, its thread clears the request."""
    monkeypatch.setattr(power, "THREAD_WAIT_S", 0.05)
    go = threading.Event()
    cleared = threading.Event()

    class Slow(FakeSystem):
        def set_request(self) -> int:
            go.wait(WAIT_S)
            return super().set_request()

        def clear_request(self) -> int:
            result = super().clear_request()
            cleared.set()
            return result

    system = Slow()
    block = SleepBlock(system)
    assert block.hold() is False
    assert "no answer" in block.text
    block.release()
    go.set()
    assert cleared.wait(WAIT_S)
    assert system.names == ["set", "clear"]


def test_no_new_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(self: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    system = FakeSystem()
    block = SleepBlock(system)
    watch = WakeWatch(lambda gap: None)
    with monkeypatch.context() as m:
        m.setattr(threading.Thread, "start", refuse)
        assert block.hold() is False
        watch.start()
    assert "can't start new thread" in block.text
    block.release()
    watch.stop()
    assert system.calls == []


def test_context_manager_releases_after_an_error() -> None:
    system = FakeSystem()
    block = SleepBlock(system)
    with pytest.raises(KeyboardInterrupt), block as same:
        assert same is block
        assert block.held
        raise KeyboardInterrupt
    assert not block.held
    assert system.names == ["set", "clear"]


def test_context_manager_runs_the_block_with_no_request() -> None:
    ran = False
    with SleepBlock(FakeSystem(set_result=0)) as block:
        ran = True
        assert not block.held
    assert ran


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_other_platforms_do_nothing(monkeypatch: pytest.MonkeyPatch, platform: str) -> None:
    monkeypatch.setattr(sys, "platform", platform)
    block = SleepBlock()
    assert block.hold() is False
    assert not block.held
    assert "cannot prevent the sleep" in block.text
    assert platform in block.text
    block.release()


def test_windows_flags() -> None:
    """The system and the display, and the continuous flag alone clears it."""
    flags: list[int] = []

    def call(value: int) -> int:
        flags.append(value)
        return ES_CONTINUOUS

    with SleepBlock(WindowsSleepSystem(call)) as block:
        assert block.held
    assert flags == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED, ES_CONTINUOUS]
    assert flags == [0x80000003, 0x80000000]


@pytest.mark.parametrize("release", [True, False])
def test_end_of_the_process(release: bool) -> None:
    """A held request does not keep the process alive, and an ``atexit`` release works."""
    code = f"""
import atexit
from flopshot.core.power import SleepBlock

class System:
    def set_request(self):
        print("set", flush=True)
        return 1
    def clear_request(self):
        print("clear", flush=True)
        return 1

block = SleepBlock(System())
if {release}:
    atexit.register(block.release)
assert block.hold()
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == (["set", "clear"] if release else ["set"])
    assert done.stderr == ""


@pytest.mark.skipif(sys.platform != "win32", reason="SetThreadExecutionState is in Windows only")
def test_windows_real_request() -> None:
    """The real call, held for a moment. The own thread ends, so no state stays."""
    results: list[int] = []

    class Recorder(WindowsSleepSystem):
        def _state(self, flags: int) -> int:
            results.append(super()._state(flags))
            return results[-1]

    block = SleepBlock(Recorder())
    try:
        assert block.hold() is True, block.text
    finally:
        block.release()
    assert "failed" not in block.text
    assert len(results) == 2
    assert results[0] & ES_CONTINUOUS
    # Each call returns the state before it: the second one shows that the request was set.
    assert results[1] == ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED


# --- WakeWatch ----------------------------------------------------------------------------


class Clocks:
    def __init__(self) -> None:
        self.mono = 100.0
        self.utc = 1_797_000_000.0

    def step(self, mono: float, utc: float) -> None:
        self.mono += mono
        self.utc += utc


def make_watch(clocks: Clocks, on_wake) -> WakeWatch:
    return WakeWatch(
        on_wake,
        interval_s=1.0,
        limit_s=10.0,
        monotonic=lambda: clocks.mono,
        wall=lambda: clocks.utc,
    )


@pytest.mark.parametrize(
    ("mono", "utc", "gap"),
    [
        (1.0, 1.0, None),  # a usual step
        (1.0, 3.0, None),  # a small time correction
        (10.0, 10.0, None),  # the limit itself is not a gap
        (1.0, -3600.0, None),  # the wall clock goes back
        (3600.0, 3600.0, 3600.0),  # Windows: the two clocks continue during the sleep
        (1.0, 3600.0, 3600.0),  # Linux: only the wall clock continues
        (3600.0, 1.0, 3600.0),  # only the monotonic clock
        (3600.0, -5.0, 3600.0),  # a sleep and a correction to the past
    ],
)
def test_gap(mono: float, utc: float, gap: float | None) -> None:
    clocks, gaps = Clocks(), []
    watch = make_watch(clocks, gaps.append)
    assert watch.check() is None  # the first step has no step before it
    clocks.step(mono, utc)
    assert watch.check() == gap
    clocks.step(1.0, 1.0)
    assert watch.check() is None  # one call for each gap
    assert gaps == ([] if gap is None else [gap])


def test_two_gaps_and_an_on_wake_that_raises(caplog: pytest.LogCaptureFixture) -> None:
    clocks, gaps = Clocks(), []

    def on_wake(gap_s: float) -> None:
        gaps.append(gap_s)
        raise RuntimeError("the link is gone")

    watch = make_watch(clocks, on_wake)
    watch.check()
    for seconds in (60.0, 1.0, 90.0):
        clocks.step(1.0, seconds)
        watch.check()
    assert gaps == [60.0, 90.0]
    errors = [str(r.exc_info[1]) for r in caplog.records if r.exc_info]
    assert errors == ["the link is gone"] * 2


@pytest.mark.parametrize(("interval_s", "limit_s"), [(0.0, 10.0), (10.0, 10.0), (-1.0, 5.0)])
def test_bad_times(interval_s: float, limit_s: float) -> None:
    with pytest.raises(ValueError):
        WakeWatch(lambda gap: None, interval_s=interval_s, limit_s=limit_s)


class ThreadRun:
    """A watch with its real thread. Each read of the wall clock adds ``jump``, thus each step
    after the first one is a gap."""

    def __init__(self, *, fail: bool = False, stop_in_call: bool = False) -> None:
        self.wall = 0.0
        self.jump = 100.0
        self.fail = fail
        self.stop_in_call = stop_in_call
        self.gaps: list[float] = []
        self.threads: list[threading.Thread] = []
        self.twice = threading.Event()
        self.called = threading.Event()
        self.watch = WakeWatch(
            self.on_wake,
            interval_s=0.001,
            limit_s=50.0,
            monotonic=lambda: 0.0,
            wall=self.read_wall,
        )

    def read_wall(self) -> float:
        self.wall += self.jump
        return self.wall

    def on_wake(self, gap_s: float) -> None:
        self.gaps.append(gap_s)
        self.threads.append(threading.current_thread())
        if self.stop_in_call:
            self.watch.stop()
        self.called.set()
        if len(self.gaps) >= 2:
            self.twice.set()
        if self.fail:
            raise RuntimeError("on_wake failed")


def test_the_thread_continues_after_an_error_and_stops() -> None:
    run = ThreadRun(fail=True)
    run.watch.start()
    run.watch.start()  # no second thread
    assert run.twice.wait(WAIT_S)
    run.watch.stop()
    run.watch.stop()
    assert len(set(run.threads)) == 1
    thread = run.threads[0]
    assert thread is not threading.current_thread()
    assert thread.daemon
    assert not thread.is_alive()


def test_start_again_does_not_count_the_time_between() -> None:
    clocks, gaps = Clocks(), []
    stepped = threading.Event()

    def wall() -> float:
        stepped.set()
        return clocks.utc

    watch = WakeWatch(
        gaps.append, interval_s=0.001, limit_s=10.0, monotonic=lambda: clocks.mono, wall=wall
    )
    watch.start()
    assert stepped.wait(WAIT_S)
    watch.stop()
    clocks.step(3600.0, 3600.0)
    stepped.clear()
    watch.start()
    assert stepped.wait(WAIT_S)
    watch.stop()
    assert gaps == []


def test_stop_from_on_wake_and_stop_with_no_start() -> None:
    WakeWatch(lambda gap: None).stop()
    run = ThreadRun(stop_in_call=True)
    run.watch.start()
    assert run.called.wait(WAIT_S)
    run.threads[0].join(WAIT_S)
    assert not run.threads[0].is_alive()
    assert len(run.gaps) == 1
