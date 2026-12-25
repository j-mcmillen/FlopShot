"""The request against the sleep of the computer in the session wiring (issue #428, design
section 5.2): ``CaptureApp`` holds it from the start of the session to its end, releases it on
each exit path, and measures the clock relation of the controller again after a wake.

The system call is simulated (``conftest.simulated_sleep_system``, or a system of the test).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from integration_rig import SimSetup, crash, start_app
from sleep_fake import SimulatedSleepSystem

from flopshot.core import outputs as out
from flopshot.core import power
from flopshot.core.app import CaptureApp, SessionParams, finish_session
from flopshot.link.transport import TcpTransport


def names(system: SimulatedSleepSystem) -> list[str]:
    return [name for name, _thread in system.calls]


def warnings(events: object) -> list[str]:
    return [e.text for e in events.of(out.Message, lambda e: e.level == "warning")]  # type: ignore[attr-defined]


def test_the_request_is_held_from_the_start_to_the_end_of_the_session(
    tmp_path: Path, sim_setup: SimSetup, simulated_sleep_system: list[SimulatedSleepSystem]
) -> None:
    app, events = start_app(tmp_path, sim_setup)
    (system,) = simulated_sleep_system
    assert names(system) == ["set"] and app.sleep_block.held
    assert not [t for t in warnings(events) if "sleep" in t]
    app.end()
    assert names(system) == ["set", "clear"] and not app.sleep_block.held
    # Windows keeps the request for the thread that made it: one thread makes the two calls.
    assert len({thread for _name, thread in system.calls}) == 1
    app.end()  # a second end changes nothing
    assert names(system) == ["set", "clear"]


def test_a_session_that_stops_with_no_end_releases_the_request(
    tmp_path: Path, sim_setup: SimSetup, simulated_sleep_system: list[SimulatedSleepSystem]
) -> None:
    app, _events = start_app(tmp_path, sim_setup)
    crash(app)  # the exit path of a failed start
    (system,) = simulated_sleep_system
    assert names(system) == ["set", "clear"] and not app.sleep_block.held


def test_a_failed_start_holds_no_request(
    tmp_path: Path, simulated_sleep_system: list[SimulatedSleepSystem]
) -> None:
    file = tmp_path / "file"
    file.write_text("not a folder")
    app = CaptureApp(SessionParams("bad", file / "data"), TcpTransport("127.0.0.1", 1))
    with pytest.raises(OSError):
        app.start()
    (system,) = simulated_sleep_system
    assert system.calls == [] and not app.sleep_block.held
    assert app.end() is None and system.calls == []


def test_the_session_end_releases_the_request_also_after_an_error_of_the_end(
    tmp_path: Path,
    sim_setup: SimSetup,
    simulated_sleep_system: list[SimulatedSleepSystem],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, _events = start_app(tmp_path, sim_setup)

    def fail(*_args: object) -> None:
        raise RuntimeError("simulated error of the session end")

    monkeypatch.setattr("flopshot.core.app.finish_session", fail)
    app.end()
    monkeypatch.undo()
    (system,) = simulated_sleep_system
    assert any("simulated error" in text for text in app.end_errors)
    assert names(system) == ["set", "clear"] and not app.sleep_block.held
    session = app.session
    assert session is not None
    session.close()  # the failed end left the lock of the session


class RefusingSystem:
    """``SetThreadExecutionState`` gives 0: the request failed."""

    def set_request(self) -> int:
        return 0

    def clear_request(self) -> int:
        return 0


@pytest.mark.parametrize("system", [None, RefusingSystem()], ids=["no system", "refused"])
def test_a_request_that_is_not_possible_gives_a_message_and_the_session_runs(
    tmp_path: Path,
    sim_setup: SimSetup,
    monkeypatch: pytest.MonkeyPatch,
    system: RefusingSystem | None,
) -> None:
    """A platform with no request (Linux, macOS) gives an information: it comes at each session
    start and is not a fault. A request that the system refused gives a warning."""
    monkeypatch.setattr(power, "platform_sleep_system", lambda: None)  # as Linux and macOS
    monkeypatch.setattr(power, "session_sleep_block", lambda: power.SleepBlock(system))
    app, events = start_app(tmp_path, sim_setup)
    assert not app.sleep_block.held
    text = app.sleep_block.text
    levels = [e.level for e in events.of(out.Message, lambda e: e.text == text)]
    assert levels == (["info"] if system is None else ["warning"])
    assert app.sleep_block.supported is (system is not None)
    info = app.end()
    assert info is not None and info.end_utc is not None


def test_after_a_wake_the_clock_relation_of_the_controller_is_measured_again(
    tmp_path: Path, sim_setup: SimSetup
) -> None:
    app, events = start_app(tmp_path, sim_setup)
    try:
        link = app.link
        assert link is not None
        before = link.relation
        assert before is not None
        app._on_wake(125.0)  # the call of the wake watch
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            now = link.relation
            if now is not None and now.measured_ns > before.measured_ns:
                break
            time.sleep(0.02)
        else:
            pytest.fail("no new clock relation after the wake")
        (text,) = [t for t in warnings(events) if "sleep" in t]
        assert "125 s" in text and "asked for a new measurement of the clock relation" in text
        assert "is measured again" not in text  # with a closed port it is not measured now
    finally:
        app.end()


def test_the_wake_watch_of_the_app_tells_a_wake(
    tmp_path: Path, sim_setup: SimSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = [1000.0]  # the two clocks of the watch
    watch = partial(
        power.WakeWatch,
        interval_s=600.0,  # its thread makes no second step during the test
        limit_s=601.0,
        monotonic=lambda: now[0],
        wall=lambda: now[0],
    )
    monkeypatch.setattr(power, "WakeWatch", watch)
    app, events = start_app(tmp_path, sim_setup)
    try:
        assert app.wake_watch.check() is None
        now[0] += 3600.0
        assert app.wake_watch.check() == 3600.0
        (text,) = [t for t in warnings(events) if "sleep" in t]
        assert "3600 s" in text
    finally:
        app.end()


def test_the_wake_watch_runs_only_during_the_session(tmp_path: Path, sim_setup: SimSetup) -> None:
    app, events = start_app(tmp_path, sim_setup)
    assert app.wake_watch._thread is not None and app.wake_watch._thread.is_alive()
    app.end()
    assert app.wake_watch._thread is None or not app.wake_watch._thread.is_alive()
    app._on_wake(60.0)  # a late call after the end does nothing and does not raise
    assert not [t for t in warnings(events) if "sleep" in t]


def test_the_request_is_held_during_the_last_writes_of_the_session(
    tmp_path: Path, sim_setup: SimSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _events = start_app(tmp_path, sim_setup)
    held: list[bool] = []

    def finish(*args: Any) -> Any:
        held.append(app.sleep_block.held)
        result = finish_session(*args)
        held.append(app.sleep_block.held)
        return result

    monkeypatch.setattr("flopshot.core.app.finish_session", finish)
    info = app.end()
    assert held == [True, True] and not app.sleep_block.held
    assert info is not None and info.end_utc is not None


def record_stops(app: CaptureApp, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The sequence of the stop of the wake watch, the stop of the link and the release."""
    calls: list[str] = []

    def recorded(name: str, real: Callable[[], None]) -> Callable[[], None]:
        def call() -> None:
            calls.append(name)
            real()

        return call

    assert app.link is not None
    for name, owner, method in (
        ("watch", app.wake_watch, "stop"),
        ("link", app.link, "stop"),
        ("release", app.sleep_block, "release"),
    ):
        monkeypatch.setattr(owner, method, recorded(name, getattr(owner, method)))
    return calls


@pytest.mark.parametrize("stop", [CaptureApp.end, crash], ids=["end", "failed start"])
def test_the_wake_watch_stops_before_the_link_and_the_release_is_last(
    tmp_path: Path,
    sim_setup: SimSetup,
    monkeypatch: pytest.MonkeyPatch,
    stop: Callable[[CaptureApp], object],
) -> None:
    """A watch that runs after the stop of the link could ask a stopped link."""
    app, _events = start_app(tmp_path, sim_setup)
    calls = record_stops(app, monkeypatch)
    stop(app)
    assert calls[:2] == ["watch", "link"]
    assert calls[-1] == "release" and calls.count("release") == 1


@pytest.mark.parametrize("stop", [CaptureApp.end, crash], ids=["end", "failed start"])
def test_an_interrupt_in_a_step_of_the_stop_releases_the_request(
    tmp_path: Path,
    sim_setup: SimSetup,
    monkeypatch: pytest.MonkeyPatch,
    simulated_sleep_system: list[SimulatedSleepSystem],
    stop: Callable[[CaptureApp], object],
) -> None:
    app, _events = start_app(tmp_path, sim_setup)
    (system,) = simulated_sleep_system
    link = app.link
    assert link is not None

    def interrupt() -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(link, "stop", interrupt)
        with pytest.raises(KeyboardInterrupt):
            stop(app)
    assert names(system) == ["set", "clear"] and not app.sleep_block.held
    app._abort_start()  # stop the parts that the interrupt left


@pytest.fixture(scope="module")
def app_of_the_module(tmp_path_factory: pytest.TempPathFactory) -> CaptureApp:
    root = tmp_path_factory.mktemp("module-app")
    return CaptureApp(SessionParams("module", root), TcpTransport("127.0.0.1", 1))


def test_an_app_of_a_module_fixture_has_a_simulated_system(
    app_of_the_module: CaptureApp, simulated_sleep_system: list[SimulatedSleepSystem]
) -> None:
    system = app_of_the_module.sleep_block._system
    assert isinstance(system, SimulatedSleepSystem)
    assert simulated_sleep_system == []  # only the apps that are made during the test
