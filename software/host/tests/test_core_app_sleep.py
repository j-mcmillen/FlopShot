"""The request against the sleep of the computer in the session wiring (issue #428, design
section 5.2): ``CaptureApp`` holds it from the start of the session to its end, releases it on
each exit path, and measures the clock relation of the controller again after a wake.

The system call is simulated (``conftest.simulated_sleep_system``, or a system of the test).
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from conftest import SimulatedSleepSystem
from integration_rig import SimSetup, crash, start_app

from flopshot.core import outputs as out
from flopshot.core import power
from flopshot.core.app import CaptureApp, SessionParams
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
def test_a_request_that_is_not_possible_gives_a_warning_and_the_session_runs(
    tmp_path: Path,
    sim_setup: SimSetup,
    monkeypatch: pytest.MonkeyPatch,
    system: RefusingSystem | None,
) -> None:
    monkeypatch.setattr(power, "platform_sleep_system", lambda: None)  # as Linux and macOS
    monkeypatch.setattr(power, "session_sleep_block", lambda: power.SleepBlock(system))
    app, events = start_app(tmp_path, sim_setup)
    assert not app.sleep_block.held
    assert app.sleep_block.text in warnings(events)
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
        assert "125 s" in text and "measured again" in text
    finally:
        app.end()


def test_the_wake_watch_runs_only_during_the_session(tmp_path: Path, sim_setup: SimSetup) -> None:
    app, _events = start_app(tmp_path, sim_setup)
    assert app.wake_watch._thread is not None and app.wake_watch._thread.is_alive()
    app.end()
    assert app.wake_watch._thread is None or not app.wake_watch._thread.is_alive()
    app._on_wake(60.0)  # a late call after the end does nothing and does not raise
