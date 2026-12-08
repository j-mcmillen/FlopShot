"""The bridge between the core and Qt (contract section 1): queue, drain, start and end."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QThread
from ui_rig import process_events, qapp

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import SessionParams
from flopshot.ui import fake
from flopshot.ui.bridge import SIGNAL_FOR_TYPE, AppEnded, AppProxy, AppStarted, UiEvents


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


def test_outputs_go_to_their_signals_and_unknown_types_are_ignored() -> None:
    proxy, factory = started_proxy()
    got: list[tuple[str, Any]] = []
    for name in ("link_status", "message", "fault_raised", "session_counts", "arm_state"):
        getattr(proxy.events, name).connect(lambda item, n=name: got.append((n, item)))

    @dataclass
    class SomethingNew:
        t_ns: int

    events = [
        out.LinkStatus(1, True, True, "ok"),
        SomethingNew(2),
        out.Message(3, "info", "core", "hello"),
        out.FaultRaised(4, "FAULT", False),
        out.SessionCountsEvent(5, 1, 100.0, 0, 1, 0),
        out.ArmState(6, False, "idle"),
    ]
    for event in events:
        factory.app.emit(event)
    assert proxy.drain() == len(events)
    assert [n for n, _ in got] == [
        "link_status",
        "message",
        "fault_raised",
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
    assert proxy.state == "none" and proxy.app is None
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
    assert proxy.state == "none" and proxy.app is None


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
