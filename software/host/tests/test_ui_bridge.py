"""The bridge between the core and Qt (contract section 1): queue, drain, start and end."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

import pytest
from PySide6.QtCore import QThread
from ui_rig import process_events, qapp

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import SessionParams
from flopshot.ui import bridge, fake
from flopshot.ui.bridge import SIGNAL_FOR_TYPE, AppEnded, AppProxy, AppStarted, UiEvents

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


def make_proxy(**factory_args: Any) -> tuple[AppProxy, fake.FakeFactory]:
    qapp()
    factory = fake.FakeFactory(**factory_args)
    return AppProxy(factory, autostart_timer=False), factory


def started_proxy() -> tuple[AppProxy, fake.FakeFactory]:
    proxy, factory = make_proxy()
    assert proxy.start_session(SessionParams("t"))
    assert proxy.wait_worker(5.0)
    proxy.drain()
    assert proxy.running
    return proxy, factory


def test_each_signal_of_the_brief_exists() -> None:
    names = [
        "link_status",
        "arm_state",
        "camera_status",
        "record_completed",
        "record_written",
        "dump_progress",
        "labels_changed",
        "current_values",
        "disk_status",
        "message",
        "session_counts",
        "controller_settings",
        "fault_raised",
        "fault_cleared",
        "session_ended",
    ]
    for name in names:
        assert hasattr(UiEvents, name)
    assert set(SIGNAL_FOR_TYPE.values()) >= set(names)
    for name in SIGNAL_FOR_TYPE.values():
        assert hasattr(UiEvents, name)


def test_the_analysis_event_has_the_signal_of_the_shot_data() -> None:
    """Issue #91: the main window and the shot browser connect to ``analysis_written``."""
    assert SIGNAL_FOR_TYPE["AnalysisWritten"] == "analysis_written"
    proxy, factory = started_proxy()
    got: list[Any] = []
    proxy.events.analysis_written.connect(got.append)
    event = out.AnalysisWritten(1, 3, True, "ok", "analysis.json", {}, None, 20, "text", ("a", "b"))
    factory.app.emit(event)
    proxy.drain()
    assert got == [event]
    assert not proxy.live_analysis  # the fake app does not tell it
    factory.app.live_analysis = True  # type: ignore[attr-defined]
    assert proxy.live_analysis
    proxy.end_session()
    assert proxy.wait_worker(5.0)
    proxy.drain()
    assert not proxy.live_analysis  # no session


def test_outputs_go_to_their_signals_and_unknown_types_are_ignored() -> None:
    proxy, factory = started_proxy()
    got: list[tuple[str, Any]] = []
    names = ("link_status", "message", "fault_raised", "tee_watch_problem")
    for name in (*names, "session_counts", "arm_state"):
        getattr(proxy.events, name).connect(lambda item, n=name: got.append((n, item)))

    @dataclass
    class SomethingNew:
        t_ns: int

    events = [
        out.LinkStatus(1, True, True, "ok"),
        SomethingNew(2),
        out.Message(3, "info", "core", "hello"),
        out.FaultRaised(4, "FAULT", False),
        out.TeeWatchProblem(4, "no_frames", "No watch frames", "a"),
        fake.SessionCountsEvent(5, 1, 1, 1, 0, 1, 0),
        out.ArmState(6, False, "idle"),
    ]
    for event in events:
        factory.app.emit(event)
    assert proxy.drain() == len(events)
    assert [n for n, _ in got] == [
        "link_status",
        "message",
        "fault_raised",
        "tee_watch_problem",
        "session_counts",
        "arm_state",
    ]


def test_a_slot_error_does_not_stop_the_drain() -> None:
    proxy, factory = started_proxy()
    got: list[str] = []

    def bad(_item: Any) -> None:
        raise ValueError("slot error")

    proxy.events.message.connect(bad)
    proxy.events.message.connect(lambda m: got.append(m.text))
    factory.app.emit(out.Message(1, "info", "core", "a"))
    factory.app.emit(out.Message(2, "info", "core", "b"))
    assert proxy.drain() == 2
    assert got == ["a", "b"]


def test_events_from_a_worker_thread_reach_the_slots_in_the_ui_thread() -> None:
    proxy, factory = started_proxy()
    seen: list[tuple[bool, bool]] = []
    app = qapp()

    def slot(_item: Any) -> None:
        seen.append(
            (
                threading.current_thread() is threading.main_thread(),
                QThread.currentThread() is app.thread(),
            )
        )

    proxy.events.message.connect(slot)
    worker = threading.Thread(
        target=lambda: [factory.app.emit(out.Message(i, "info", "t", "x")) for i in range(50)]
    )
    worker.start()
    worker.join(5.0)
    assert seen == []  # the listener only puts the items in the queue
    assert proxy.drain() == 50
    assert seen == [(True, True)] * 50


def test_the_drain_timer_empties_the_queue() -> None:
    qapp()
    factory = fake.FakeFactory()
    proxy = AppProxy(factory, drain_interval_ms=5)
    got: list[Any] = []
    proxy.events.app_started.connect(got.append)
    proxy.start_session(SessionParams("t"))
    assert proxy.wait_worker(5.0)
    for _ in range(50):
        process_events()
        if got:
            break
        threading.Event().wait(0.01)
    assert got and got[0].ok and proxy.running


def test_start_and_end_run_off_the_ui_thread() -> None:
    proxy, factory = make_proxy(start_delay_s=0.2)
    started: list[AppStarted] = []
    ended: list[AppEnded] = []
    proxy.events.app_started.connect(started.append)
    proxy.events.app_ended.connect(ended.append)
    assert proxy.start_session(SessionParams("t"))
    assert proxy.state == "starting"
    assert not proxy.start_session(SessionParams("t2"))  # one session at a time
    assert not proxy.command(cmd.UndoLabel())  # not before the start is complete
    assert proxy.wait_worker(5.0)
    proxy.drain()
    assert started[0].ok and started[0].folder is not None and proxy.running
    assert proxy.command(cmd.UndoLabel())
    assert factory.app.command_names() == ["UndoLabel"]
    assert proxy.end_session()
    assert proxy.state == "ending"
    assert proxy.wait_worker(5.0)
    proxy.drain()
    assert ended[0].ok and ended[0].counts == {"records": 1}
    assert proxy.state == "none" and proxy._app is None
    assert not proxy.command(cmd.UndoLabel())


def test_a_failed_start_gives_the_reason() -> None:
    proxy, _ = make_proxy(fail_start="the port is in use")
    started: list[AppStarted] = []
    proxy.events.app_started.connect(started.append)
    proxy.start_session(SessionParams("t"))
    proxy.wait_worker(5.0)
    proxy.drain()
    assert not started[0].ok
    assert "the port is in use" in started[0].text
    assert proxy.state == "none" and proxy._app is None


def test_accessors_only_while_running() -> None:
    proxy, factory = make_proxy()
    assert proxy.latest_frame("a") is None and proxy.camera_settings("a") == {}
    proxy.start_session(SessionParams("t"))
    proxy.wait_worker(5.0)
    proxy.drain()
    factory.app.frames["a"] = "frame"
    assert proxy.latest_frame("a") == "frame"
    assert proxy.camera_settings("b")["width"] == 1280
    factory.clock.value = 123
    assert proxy.now_ns() == 123


def test_proxy_keeps_params_session_and_the_last_arm_state() -> None:
    proxy, factory = make_proxy()
    assert proxy.params is None and proxy.session is None and proxy.arm_state is None
    proxy.start_session(SessionParams("t"))
    proxy.wait_worker(5.0)
    proxy.drain()
    assert proxy.params.name == "t" and proxy.session is factory.app.session
    state = out.ArmState(1, False, "Not armed.", "idle", can_arm=True, arm_time_s=300)
    factory.app.emit(state)
    proxy.drain()
    assert proxy.arm_state is state
    proxy.end_session()
    proxy.wait_worker(5.0)
    proxy.drain()
    assert proxy.arm_state is None and proxy.params is None


def test_the_proxy_gives_no_access_to_the_app_object() -> None:
    """Review ui-runtime 2: AppProxy.app gave the raw CaptureApp (and its link) to the UI."""
    proxy, _ = started_proxy()
    assert not hasattr(proxy, "app")
    assert not hasattr(AppProxy, "app")


def test_a_factory_error_is_a_failed_start_with_the_reason() -> None:
    """Review ui-runtime 3 (inverted): a factory error (for example a bad port) raised in the
    UI thread; nothing was shown and the state stayed "none" without a message."""
    qapp()

    def factory(params: Any, listeners: Any) -> Any:
        raise ValueError("invalid literal for int() with base 10: 'abc'")

    proxy = AppProxy(factory, autostart_timer=False)
    started: list[AppStarted] = []
    proxy.events.app_started.connect(started.append)
    assert proxy.start_session(SessionParams("t"))
    assert proxy.state == "starting"
    proxy.drain()
    assert len(started) == 1 and not started[0].ok
    assert "ValueError" in started[0].text and "'abc'" in started[0].text
    assert proxy.state == "none" and proxy._app is None
    assert proxy.start_session(SessionParams("t"))  # a new start is possible


def test_only_stop_acknowledge_and_preview_close_while_ending() -> None:
    """Review ui-main F8: in "ending" a Ready could reach the core before the end command."""
    proxy, factory = make_proxy()
    factory.start_delay_s = 0.0
    proxy.start_session(SessionParams("t"))
    proxy.wait_worker(5.0)
    proxy.drain()
    app = factory.app
    proxy._state = "ending"  # as end_session() sets it, without the end thread
    assert not proxy.command(cmd.UserActivity())
    assert not proxy.command(cmd.Ready())
    assert not proxy.command(cmd.SetPreview(open=True))
    assert proxy.command(cmd.Stop())
    assert proxy.command(cmd.AcknowledgeFault())
    assert proxy.command(cmd.SetPreview(open=False))
    assert app.command_names() == ["Stop", "AcknowledgeFault", "SetPreview"]
    proxy._state = "running"


def test_the_proxy_keeps_the_last_camera_status_of_each_camera() -> None:
    """Review P-3: a window that opens later starts from the last CameraStatus."""
    proxy, factory = started_proxy()
    assert proxy.camera_status("a") is None
    first = out.CameraStatus(1, "a", True, "trigger", "Camera A connected.")
    second = out.CameraStatus(2, "a", False, None, "Camera A disconnected.")
    other = out.CameraStatus(3, "b", True, "trigger", "Camera B connected.")
    for event in (first, second, other):
        factory.app.emit(event)
    proxy.drain()
    assert proxy.camera_status("a") is second and proxy.camera_status("b") is other
    proxy.end_session()
    proxy.wait_worker(5.0)
    proxy.drain()
    assert proxy.camera_status("a") is None and proxy.camera_status("b") is None


def end_with(proxy: AppProxy, factory: fake.FakeFactory, *arm_states: Any) -> None:
    for state in arm_states:
        factory.app.emit(state)
    proxy.drain()
    proxy.end_session()
    proxy.wait_worker(5.0)
    proxy.drain()


def test_an_arm_that_can_still_be_on_after_the_session_end_is_kept() -> None:
    """Review ui-main F1: after the end of a session with the link lost, the strobe stays armed
    until the end of its arm time. The proxy keeps this time (wall clock)."""
    wall = [5000.0]
    qapp()
    factory = fake.FakeFactory()
    proxy = AppProxy(factory, autostart_timer=False, wall_clock=lambda: wall[0])
    proxy.start_session(SessionParams("t"))
    proxy.wait_worker(5.0)
    proxy.drain()
    now = factory.clock.value
    armed = out.ArmState(now, True, "armed", "armed", now + 120 * 10**9, None, True, "")
    end_with(proxy, factory, armed)
    assert proxy.arm_state is None
    assert proxy.maybe_armed_until_s == 5120.0
    # Review arm-recheck finding 1: the next session starts with "stop" (design 9.1). Its
    # ArmStates before the confirmation of the controller ("stopped", unconfirmed, also with
    # armed False) keep the time; a confirmed state replaces it.
    proxy.start_session(SessionParams("t2"))
    proxy.wait_worker(5.0)
    proxy.drain()
    assert proxy.maybe_armed_until_s == 5120.0
    unknown = out.ArmState(now, False, "start", "stopped", None, None, False, "", 300, True)
    stop_sent = out.ArmState(now, False, "start", "stopped", None, None, True, "", 300, False)
    fault = out.ArmState(now, False, "fault", "fault", None, None, False, "f", 300, True)
    for state in (unknown, stop_sent, fault):
        factory.app.emit(state)
        proxy.drain()
        assert proxy.maybe_armed_until_s == 5120.0, state
    factory.app.emit(out.ArmState(now, False, "idle"))
    proxy.drain()
    assert proxy.maybe_armed_until_s is None


@pytest.mark.parametrize("state", ["idle", "armed", "bench", "fault"])
def test_a_confirmed_arm_state_of_the_next_session_clears_the_time(state: str) -> None:
    wall = [5000.0]
    qapp()
    factory = fake.FakeFactory()
    proxy = AppProxy(factory, autostart_timer=False, wall_clock=lambda: wall[0])
    proxy.start_session(SessionParams("t"))
    proxy.wait_worker(5.0)
    proxy.drain()
    now = factory.clock.value
    end_with(proxy, factory, out.ArmState(now, True, "armed", "armed", now + 120 * 10**9))
    proxy.start_session(SessionParams("t2"))
    proxy.wait_worker(5.0)
    proxy.drain()
    armed = state in ("armed", "bench")
    arm = out.ArmState(now, armed, "x", state, None, None, False, "", 300, False)
    factory.app.emit(arm)
    proxy.drain()
    assert proxy.maybe_armed_until_s is None


@pytest.mark.parametrize(
    ("armed", "state", "end_s", "until"),
    [
        (False, "idle", None, None),
        (True, "stopped", 30, 1030.0),
        (False, "bench", 10, 1010.0),
        (True, "fault", None, 1000.0 + bridge.FIRMWARE_MAX_ARM_S),
    ],
)
def test_which_last_arm_states_are_kept(
    armed: bool, state: str, end_s: int | None, until: float | None
) -> None:
    qapp()
    factory = fake.FakeFactory()
    proxy = AppProxy(factory, autostart_timer=False, wall_clock=lambda: 1000.0)
    proxy.start_session(SessionParams("t"))
    proxy.wait_worker(5.0)
    proxy.drain()
    now = factory.clock.value
    end_ns = None if end_s is None else now + end_s * 10**9
    end_with(proxy, factory, out.ArmState(now, armed, "", state, end_ns))
    assert proxy.maybe_armed_until_s == until


def test_drain_limit_per_tick() -> None:
    """Review ui-runtime 7: 2000 items in one tick took ~260 ms; the limit is 300."""
    assert bridge.DRAIN_MAX_ITEMS == 300
    proxy, factory = started_proxy()
    for i in range(700):
        factory.app.emit(out.Message(i, "info", "t", "x"))
    assert proxy.drain() == 300
    assert proxy.drain() == 300
    assert proxy.drain() == 100
