"""Issue #614, the second review of pull request 617: a ``stop`` never waits for the settings lock
(``SettingsLock``), also not at the session end, and not through another lock. The core with its
threads and the simulated controller."""

from __future__ import annotations

import threading
import time
import traceback
from collections.abc import Callable
from typing import Any

import pytest
from integration_rig import usual_switch_interval  # noqa: F401
from test_calibration_arms_race import RaceRig, make  # noqa: F401
from test_calibration_arms_sim import setup  # noqa: F401
from test_tee_integration import _wait

from flopshot.core import commands as cmd
from flopshot.core.safety import SafeLink, SettingsLock
from flopshot.runner.simulate import SimSetup

pytestmark = pytest.mark.usefixtures("usual_switch_interval")

Make = Callable[[str], RaceRig]
SYNC_BACK = "set camera_sync strobe"
FLASHES_BACK = ["set cal_flash_count 8", "set cal_flash_period_us 1500"]
#: The repeat of a lost ``stop`` at the session end: its time-out (0.5 s) and the grace time
#: (0.4 s). A ``set`` without an answer holds the lock for 4.2 s.
REPEAT_S = 2.0
#: "At once", on a computer with a high load.
AT_ONCE_S = 0.4


class Wire:
    """The lines that the app writes, with the time and the thread. ``lose``: the controller does
    not get the first line with each of these texts."""

    def __init__(self, rig: RaceRig) -> None:
        self.rows: list[tuple[float, str, str]] = []
        self.lose: list[str] = []
        transport, handle = rig.app.link.transport, rig.sim.handle_line
        write = transport.write_line

        def write_line(line: str) -> None:
            write(line)
            row = time.monotonic(), line.split(" ", 1)[-1], threading.current_thread().name
            self.rows.append(row)

        def handle_line(line: str) -> Any:
            text = line.split(" ", 1)[-1]
            if text in self.lose:
                self.lose.remove(text)
                return None
            return handle(line)

        transport.write_line = write_line  # type: ignore[method-assign]
        rig.sim.handle_line = handle_line  # type: ignore[method-assign]

    def since(self, t: float) -> list[tuple[float, str]]:
        """The ``stop`` and ``set`` lines from ``t``, with the seconds after it."""
        return [(s - t, x) for s, x, _ in self.rows if s >= t and x.startswith(("stop", "set "))]

    def stops(self, t: float) -> list[float]:
        return [s for s, x in self.since(t) if x == "stop"]


Asked = list[tuple[str, str]]


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> Asked:
    """The thread and the stack of each request for a settings lock, before the wait for it."""
    found: Asked = []
    enter = SettingsLock.__enter__

    def recorded(lock: SettingsLock) -> SettingsLock:
        stack = "".join(traceback.format_stack(limit=8))
        found.append((threading.current_thread().name, stack))
        return enter(lock)

    monkeypatch.setattr(SettingsLock, "__enter__", recorded)
    return found


def _burst(rig: RaceRig) -> None:
    """The pictures of the board started: the controller has the calibration flashes for them."""
    board = rig.core.board
    rig.do(cmd.StartBoardCapture(pose_s=8.0, start_delay_s=5.0, uncertainty=False))
    _wait(lambda: board._burst_on and not board._settings_busy, what="the settings of the burst")


# ====================================================================== the session end


@pytest.mark.parametrize("place", ["camera_sync", "burst"])
def test_a_set_without_an_answer_does_not_delay_the_repeat_of_the_stop(
    make: Make,  # noqa: F811
    place: str,
) -> None:
    """The first ``stop`` of the session end is lost while a ``set`` holds the lock."""
    rig = make("step")
    wire = Wire(rig)
    rig.arm()
    if place == "burst":
        _burst(rig)
    wire.lose = ["set ball_hold_s 119", "stop"]
    rig.do(cmd.ChangeSetting("ball_hold_s", 119))
    _wait(lambda: rig.core.settings_lock.locked(), what="the set without an answer")
    assert rig.sim.armed
    t = time.monotonic()
    rig.app.end()
    sent = wire.since(t)
    print("\n", place, [(round(s, 2), x) for s, x in sent])
    assert wire.stops(t)[1] < REPEAT_S, sent
    back = [*(FLASHES_BACK if place == "burst" else []), SYNC_BACK]
    assert [x for _, x in sent if x != "stop"] == back and sent[-1][1] == "stop"
    assert not rig.sim.armed and rig.sim.settings["camera_sync"] == "strobe"


def test_a_job_that_waits_for_the_lock_does_not_delay_the_repeat_of_the_stop(
    make: Make,  # noqa: F811
    asked: Asked,
) -> None:
    """The job for the settings of the burst is on its way and waits for the settings lock. The core
    needs the lock of these jobs (``BoardCaptureManager._settings_lock``) at the session end."""
    rig = make("step")
    wire = Wire(rig)
    rig.arm()
    _burst(rig)
    ending = threading.Thread(target=rig.app.end)
    try:
        with rig.core.settings_lock:  # as an arm job that waits for an answer
            n = len(asked)
            rig.do(cmd.EndBoardCapture(False))
            _wait(lambda: rig.core.board._settings_busy, what="the job that sets the values back")
            _wait(lambda: len(asked) > n, what="the job at the lock")
            assert asked[n][0] == "core-link-jobs"
            wire.lose = ["stop"]
            t = time.monotonic()
            ending.start()
            _wait(lambda: len(wire.stops(t)) >= 2, timeout=3.0, what="the repeat of the stop")
            assert wire.stops(t)[1] < REPEAT_S
    finally:
        ending.join(30.0)
    sent = [x for _, x in wire.since(t)]
    assert sent[-1] == "stop" and FLASHES_BACK[0] in sent
    assert rig.sim.settings["cal_flash_count"] == 8


def test_the_link_without_the_lock_only_after_the_arm_manager_ended(
    make: Make,  # noqa: F811
) -> None:
    """The premise: after ``ArmManager.shutdown`` no arm command can go, also not one of a job that
    is between its settings and its arm command."""
    rig = make("step")
    core = rig.core
    assert core.end_link() is core._link  # with the lock
    at_send, go = threading.Event(), threading.Event()
    request = core.arm._arm_link.request

    def late(*args: Any, **kwargs: Any) -> Any:
        at_send.set()
        assert go.wait(10.0)
        return request(*args, **kwargs)

    core.arm._arm_link.request = late  # the job sent its settings; its ``ready`` waits here
    rig.do(cmd.SetFocusStep(True), cmd.ArmForCalibration("calibration"))
    assert at_send.wait(10.0)
    wire = Wire(rig)
    t = time.monotonic()
    ending = threading.Thread(target=rig.app.end)
    ending.start()
    try:
        # The arm job has the settings lock now: the session end does not wait for it.
        _wait(lambda: len(wire.stops(t)) >= 2, timeout=5.0, what="the last stop")
        link = core.end_link()
        assert isinstance(link, SafeLink) and link is not core._link and link._lock is None
        assert core.settings_lock.locked()
    finally:
        go.set()
        ending.join(30.0)
    assert [x for _, x in wire.since(t)] == ["stop", SYNC_BACK, "stop"]
    assert rig.arms == [] and not rig.sim.armed


# ====================================================================== each way to a stop


def _step_end(rig: Any) -> None:
    rig.do(cmd.EndBoardCapture(False))


def _light_off(rig: RaceRig) -> None:
    rig.do(cmd.SetWatchLight("calibration", False))


def _preview(rig: RaceRig) -> None:
    rig.do(cmd.SetPreview(True))


def _fault(rig: RaceRig) -> None:
    rig.sim.inject_fault("Test fault.")


def _core_call(rig: Any, fn: Callable[[], None]) -> None:
    """``fn`` in the core thread, with the next command."""
    info = rig.core.warn

    def warn(*args: Any) -> None:
        rig.core.warn = info
        fn()

    rig.core.warn = warn
    rig.do(cmd.Reconnect("no such target"))  # type: ignore[arg-type]


def _tee_problem(rig: RaceRig) -> None:
    arm = rig.core.arm
    _core_call(rig, lambda: arm.tee_problem("no_frames", "Test.", None))


def _disk(rig: RaceRig) -> None:
    _core_call(rig, lambda: rig.core.arm.on_disk(True))


def _link_return(rig: Any) -> None:
    """The ``stop`` goes while the link is lost, and again when the link is back."""
    rig.server.disconnect()
    _wait(lambda: not rig.core.link_ready, what="the lost link")
    rig.t = time.monotonic()
    rig.do(cmd.Stop())


def _session_end(rig: Any) -> None:
    rig.ending = threading.Thread(target=rig.app.end)
    rig.ending.start()


WAYS: dict[str, Callable[[Any], None]] = {
    "user": lambda rig: rig.do(cmd.Stop()),
    "step end": _step_end,
    "light off": _light_off,
    "preview": _preview,
    "fault": _fault,
    "tee problem": _tee_problem,
    "disk": _disk,
    "link return": _link_return,
    "session end": _session_end,
}


@pytest.mark.parametrize("way", list(WAYS))
def test_no_stop_takes_the_settings_lock(
    make: Make,  # noqa: F811
    setup: SimSetup,  # noqa: F811
    asked: Asked,
    way: str,
) -> None:
    """The test has the lock from before the wish for the ``stop`` until the line. No thread that
    wants or writes a ``stop`` asks for the lock, in all of the session."""
    rig: Any = make("step")
    rig.server = setup.server
    wire = Wire(rig)
    rig.arm()
    _burst(rig)  # the session end has the two settings to set back
    rig.ending = None
    with rig.core.settings_lock:
        n, rig.t = len(asked), time.monotonic()
        WAYS[way](rig)
        lines = 3 if way == "session end" else 1  # each ``stop`` of the session end
        limit = 5.0 if way in ("session end", "link return") else 1.0
        _wait(lambda: len(wire.stops(rig.t)) >= lines, timeout=limit, what="the stop")
        first = wire.stops(rig.t)[0]
        assert way == "link return" or first < AT_ONCE_S
        in_time = asked[n:]
    if rig.ending is not None:
        rig.ending.join(30.0)
    rig.app.end()
    writers = {name for _, line, name in wire.rows if line == "stop"}
    print("\n", way, f"{first:.4f} s", writers, {name for name, _ in asked})
    # The core thread wants each ``stop``; it or the thread of the stop jobs writes the line.
    assert writers <= {"core", "core-stop-jobs"}
    allowed = {"core-arm-jobs", "core-link-jobs"}
    assert not [a for a in in_time if a[0] not in allowed], in_time
    others = [a for a in asked if a[0] not in {*allowed, threading.current_thread().name}]
    assert not others, others[0][1]
