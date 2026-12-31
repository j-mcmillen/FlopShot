"""Issue #614, the review of pull request 617: the settings of an arm and its arm command are one
unit. An old settings job of the app must not switch the ball gate off between them. The core with
its threads and the simulated controller. The arm thread is late directly before the write of the
arm command: only this test delays it."""

from __future__ import annotations

import threading
import time
import traceback
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from integration_rig import start_app, usual_switch_interval  # noqa: F401
from test_calibration_arms import CAMERA, FOCUS
from test_calibration_arms_sim import setup  # noqa: F401
from test_tee_integration import _wait

from flopshot.core import commands as cmd
from flopshot.core import tee
from flopshot.core.jobs import JobDone
from flopshot.core.safety import SettingsLock
from flopshot.core.tee_fw import TeePrep
from flopshot.runner.simulate import SimSetup
from flopshot.teewatch.types import TeeWatchConfig, TeeZone

pytestmark = pytest.mark.usefixtures("usual_switch_interval")

READY = "ready 300"
LAST_SET = "set ball_hold_s 120"
#: A limit for a job that this test holds: it does not end by itself on a slow computer.
HOLD_S = 30.0


class LateLink:
    """The link client of the arm manager. It waits before it writes the arm command."""

    def __init__(self, link: Any, delay_s: float) -> None:
        self._link, self.delay_s = link, delay_s

    def __getattr__(self, name: str) -> Any:
        return getattr(self._link, name)

    def request(self, command: str, *args: Any, **kwargs: Any) -> Any:
        if command == READY:
            time.sleep(self.delay_s)
        return self._link.request(command, *args, **kwargs)


class RaceRig:
    """``path``: "step" (``ArmForCalibration``), "pictures" (``ArmAndStartBoardCapture``, issue
    #638), "light" (``SetWatchLight``, then R) or "zone" (R with a tee zone)."""

    def __init__(self, tmp_path: Path, sim: SimSetup, path: str) -> None:
        self.path, self.sim = path, sim.server.controller
        self.app, self.events = start_app(tmp_path, sim)
        self.core: Any = self.app.core
        self.late = LateLink(self.core.arm._arm_link._link, 0.0)
        self.core.arm._arm_link._link = self.late
        self.lines: list[str] = []
        self.sent: list[str] = []  # each line, also ``get``
        self.arms: list[tuple[int, int, int]] = []  # the settings of the controller at each arm
        self.set_time_s = 0.0
        self.on_line: Callable[[str], None] = lambda line: None
        handle = self.sim.handle_line

        def record(line: str) -> Any:
            text = line.split(" ", 1)[1] if line.startswith("@") else line
            self.sent.append(text)
            if text.startswith("set "):
                time.sleep(self.set_time_s)
            if text.startswith(("set ", "ready", "stop")):
                self.lines.append(text)
                self.on_line(text)
            if text == READY:
                s = self.sim.settings
                names = ("ball_gate", "watch_hz", "watch_flash_div")
                self.arms.append(tuple(int(s[n]) for n in names))  # type: ignore[arg-type]
            return handle(line)

        self.sim.handle_line = record  # type: ignore[method-assign]
        zones = {c: TeeZone(640.0, 600.0, 30.0) for c in ("a", "b")}
        self.config = TeeWatchConfig(zones=zones)  # type: ignore[arg-type]

    def do(self, *commands: Any) -> None:
        for c in commands:
            self.app.command(c)

    def arm(self) -> None:
        n = len(self.arms)
        if self.path == "step":
            self.do(FOCUS, CAMERA)
        elif self.path == "pictures":
            self.do(cmd.ArmAndStartBoardCapture())
        elif self.path == "light":
            self.do(FOCUS, cmd.SetWatchLight("calibration", True), cmd.Ready())
        else:
            self.do(cmd.SetTeeWatch(True, self.config), cmd.Ready())
        # The simulator arms before the core has the answer.
        _wait(lambda: len(self.arms) > n and self.sim.armed and self.core.arm.owned, what="the arm")

    def end(self) -> None:
        """The arm ends, and the app wants the settings without a gate."""
        ends = {"zone": cmd.Stop(), "pictures": cmd.EndBoardCapture(False)}
        self.do(ends.get(self.path, cmd.SetFocusStep(False)))
        _wait(lambda: not self.sim.armed and not self.core.arm.stop_pending, what="the stop")
        if self.path == "zone":
            self.do(cmd.SetTeeWatch(False, self.config))
        _wait(lambda: self.core.tee._settings_out, what="the settings job for IDLE")

    def started(self) -> None:
        """The first settings of the session: the core read them, and the job for IDLE ended."""
        core, watcher = self.core, self.core.tee
        _wait(
            lambda: (
                core.session_settings is not None
                and watcher._idle_key is not None
                and not watcher._settings_out
            ),
            timeout=HOLD_S,
            what="the settings of the start",
        )

    def link_jobs_done(self) -> None:
        """Each link job of now ended, and the core has the result of the one for IDLE."""
        done = threading.Event()
        self.core.submit_link_job("test_mark", lambda link: done.set())
        assert done.wait(HOLD_S)
        _wait(lambda: not self.core.tee._settings_out, what="the result of the job for IDLE")

    def good(self) -> bool:
        """Each arm had the gate, and its last ``set`` was directly before it."""
        before = [self.lines[i - 1] for i, line in enumerate(self.lines) if line == READY]
        return set(self.arms) == {(1, 19, 2)} and set(before) == {LAST_SET}


@pytest.fixture
def make(tmp_path: Path, setup: SimSetup) -> Iterator[Callable[[str], RaceRig]]:  # noqa: F811
    rigs: list[RaceRig] = []

    def start(path: str) -> RaceRig:
        rigs.append(RaceRig(tmp_path, setup, path))
        return rigs[-1]

    yield start
    for rig in rigs:
        rig.app.end()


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


PATHS = pytest.mark.parametrize("path", ["step", "pictures", "light", "zone"])


def _change(rig: RaceRig) -> None:
    rig.do(cmd.ChangeSetting("ball_gate", 0))


def _apply(rig: RaceRig) -> None:
    rig.do(cmd.ApplySettings({"flash_count": 3, "ball_gate": 0}))


def _restore(rig: RaceRig) -> None:
    rig.core.session_settings["flash_count"] = 3
    rig.core._submit_restore(attempt=2)


@PATHS
@pytest.mark.parametrize(
    ("delay_ms", "other"),
    [(2, None), (20, None), (20, _change), (20, _apply), (20, _restore)],
)
def test_an_old_settings_job_does_not_go_between(
    make: Callable[[str], RaceRig],
    path: str,
    delay_ms: int,
    other: Callable[[RaceRig], None] | None,
) -> None:
    """The settings job for IDLE of the arm before (and one more job of the app) starts when the
    new arm job sent its last ``set``."""
    rig = make(path)
    rig.arm()
    for _ in range(2):
        go = threading.Event()
        rig.core.submit_link_job("test_wait", lambda link, go=go: go.wait(HOLD_S))
        rig.end()
        if other is not None:
            other(rig)
        rig.late.delay_s = delay_ms / 1000
        rig.on_line = lambda line, go=go: go.set() if line == LAST_SET else None
        rig.arm()
        rig.on_line = lambda line: None
        rig.link_jobs_done()
    assert rig.good(), (rig.arms, rig.lines)


@PATHS
def test_a_new_click_0_6_s_after_the_end_with_a_busy_link(
    make: Callable[[str], RaceRig], path: str
) -> None:
    """The link job runner is busy until 0.3 s after the click, and each ``set`` takes 60 ms."""
    rig = make(path)
    rig.arm()
    rig.late.delay_s, rig.set_time_s = 0.005, 0.06
    for _ in range(2):
        go = threading.Event()
        rig.core.submit_link_job("test_busy", lambda link, go=go: go.wait(HOLD_S))
        rig.end()
        time.sleep(0.6)
        threading.Timer(0.3, go.set).start()
        rig.arm()
        rig.link_jobs_done()
    assert rig.good(), (rig.arms, rig.lines)


def _burst(rig: RaceRig) -> None:
    rig.core.submit_link_job("test_burst", lambda link: link.request("set cal_flash_count 4"))


def _idle_job(rig: RaceRig) -> None:
    rig.do(cmd.SetTeeWatch(True, rig.config))


def _sync(rig: RaceRig) -> None:
    rig.core.session_camera_modes.update(a="trigger", b="trigger")
    rig.core._trigger_camera_sync({"camera_sync": "delay"})


@pytest.mark.parametrize("job", [_change, _apply, _restore, _burst, _idle_job, _sync])
def test_each_set_needs_the_lock_and_a_stop_does_not(
    make: Callable[[str], RaceRig], asked: Asked, job: Callable[[RaceRig], None]
) -> None:
    rig = make("step")
    rig.started()
    n = len(rig.lines)
    with rig.core.settings_lock:
        k = len(asked)
        job(rig)
        rig.do(cmd.Stop())
        _wait(lambda: "stop" in rig.lines[n:], what="the stop")
        _wait(lambda: "core-link-jobs" in [name for name, _ in asked[k:]], what="the job")
        time.sleep(0.4)
        assert rig.lines[n:] == ["stop"]
    _wait(lambda: any(x.startswith("set ") for x in rig.lines[n:]), what="the setting")


def test_no_arm_after_a_restart_that_the_core_knows(make: Callable[[str], RaceRig]) -> None:
    """The settings of the job are not in the controller any more."""
    rig = make("step")

    def restart(line: str) -> None:
        if line == LAST_SET:
            rig.core.boot_id = 99

    rig.on_line = restart
    rig.do(FOCUS, CAMERA)
    _wait(lambda: LAST_SET in rig.lines, what="the settings")
    _wait(lambda: "restarted" in rig.core.light.text, what="the refusal of the arm")
    assert rig.arms == [] and not rig.sim.armed
    assert not rig.core.light.requested and "restarted" in rig.core.light.text


@pytest.mark.parametrize("result", ["before the arm", "after the arm"])
def test_no_settings_after_the_stop_of_an_arm_that_sent_them(
    make: Callable[[str], RaceRig], monkeypatch: pytest.MonkeyPatch, result: str
) -> None:
    """A settings job for IDLE stops because of an arm job. The arm job sends the same settings:
    they do not go again after the next ``stop``. ``result``: when the core gets the one of the
    job for IDLE."""
    monkeypatch.setattr(tee, "IDLE_RETRY_S", 0.2)
    rig = make("zone")
    watcher = rig.core.tee
    rig.started()
    at_set, go = threading.Event(), threading.Event()
    if result == "before the arm":
        request = rig.core._link.request

        def held(command: str, *args: Any) -> Any:
            if command.startswith("set "):
                at_set.set()
                assert go.wait(HOLD_S)
            return request(command, *args)

        rig.core._link.request = held  # only the job for IDLE: the arm job has its own link
        rig.do(cmd.SetTeeWatch(True, rig.config))
        assert at_set.wait(HOLD_S)
    else:
        rig.do(cmd.SetTeeWatch(True, rig.config))
        _wait(lambda: LAST_SET in rig.lines, what="the job for IDLE")
        _wait(lambda: not watcher._settings_out, what="its result")
    n = len(rig.arms)
    rig.do(cmd.Ready())
    if result == "before the arm":
        _wait(lambda: rig.core.arm.arm_jobs_out, what="the arm job")
        assert watcher._settings_out and len(rig.arms) == n
        go.set()  # the job sends one line, then it sees the arm job
    _wait(lambda: len(rig.arms) > n and rig.core.arm.owned, what="the arm")
    if result == "after the arm":
        late = TeePrep(watcher.want(), False, "Cancelled.", cancelled=True)
        rig.core.put(JobDone(tee.TAG_SETTINGS, late))
    time.sleep(0.4)
    rig.do(cmd.Stop())
    _wait(lambda: rig.lines[-1] == "stop" and not rig.sim.armed, what="the stop")
    time.sleep(1.5)
    assert rig.lines[-1] == "stop" and rig.good(), rig.lines


@PATHS
@pytest.mark.parametrize("order", ["after the arm", "with the lock"])
def test_a_settings_job_for_idle_sends_nothing_in_an_arm(
    make: Callable[[str], RaceRig], monkeypatch: pytest.MonkeyPatch, path: str, order: str
) -> None:
    """Issue #632. The job for IDLE gets the settings lock directly after ``ready``, and the core
    knows the arm. ``order``: the job starts then, or it waited for the lock before it."""
    rig = make(path)
    rig.started()
    rig.arm()
    arm = rig.core.arm
    go = threading.Event()
    rig.core.submit_link_job("test_wait", lambda link: go.wait(HOLD_S))
    rig.end()
    n = len(rig.sent)

    def known() -> bool:
        return bool(arm.owned and arm.armed and not arm.arm_jobs_out)

    if order == "with the lock":
        # The lock is free after the answer to ``ready``. Then the core gets this answer first.
        enter = SettingsLock.__enter__

        def entered(lock: SettingsLock) -> SettingsLock:
            got = enter(lock)
            if threading.current_thread().name == "core-link-jobs":
                _wait(known, timeout=HOLD_S, what="the arm in the core")
            return got

        rig.on_line = lambda line: go.set() if line == LAST_SET else None
        monkeypatch.setattr(SettingsLock, "__enter__", entered)
    rig.arm()
    _wait(known, timeout=HOLD_S, what="the result of the arm")
    go.set()
    rig.link_jobs_done()
    sent = rig.sent[n:]
    after = sent[sent.index(READY) + 1 :]
    # The pictures of the board have a job of their own: ``get`` and the settings of the burst.
    words = ("set ",) if path == "pictures" else ("set ", "get")
    assert not [x for x in after if x.startswith(words) and "set cal_flash" not in x], after
    assert rig.good() and rig.sim.armed
    # The settings of the session go after the end of the arm.
    monkeypatch.undo()
    rig.do(cmd.Stop(), cmd.EndBoardCapture(False), cmd.SetFocusStep(False))
    rig.do(cmd.SetTeeWatch(False, rig.config))
    _wait(lambda: rig.sim.settings["ball_gate"] == 0, timeout=HOLD_S, what="the settings in IDLE")
