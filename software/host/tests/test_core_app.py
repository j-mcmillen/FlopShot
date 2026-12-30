"""CaptureApp and core start and end robustness (review m3-core items 4, 6, 9, 17)."""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from core_rig import Rig
from integration_rig import SimSetup, session_folder, start_app

from flopshot.core import app as app_mod
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp, SessionParams
from flopshot.core.frames import ServiceFrames
from flopshot.link.client import LinkClient
from flopshot.link.transport import TcpTransport
from flopshot.storage.lock import SessionLock
from flopshot.storage.reader import read_session_info

CAM = 31e-6
APP_THREADS = ("core", "storage-writer", "flopshot-camera", "link", "core-link")


def app_threads() -> list[str]:
    return [
        t.name for t in threading.enumerate() if t.is_alive() and t.name.startswith(APP_THREADS)
    ]


def assert_released(folder: Path) -> None:
    lock = SessionLock.acquire(folder)  # SessionInUseError if the lock is still held
    lock.release()


class Boom(Exception):
    pass


def test_start_failure_before_the_core_runs_closes_all(
    tmp_path: Path, sim_setup: SimSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reviewer script start_fail.py: Core() raises after the session, link.log, link
    client, camera services and writer exist."""

    def bad_core(*args: Any, **kwargs: Any) -> Any:
        raise Boom("Core() failed")

    before = set(app_threads())
    monkeypatch.setattr(app_mod, "Core", bad_core)
    app = CaptureApp(
        SessionParams("x", tmp_path), TcpTransport("127.0.0.1", sim_setup.server.port),
        sim_setup.cameras,
    )  # fmt: skip
    with pytest.raises(Boom):
        app.start()
    assert app.end() is None
    folder = session_folder(tmp_path)
    assert read_session_info(folder).end_utc is None  # closed without an end
    assert app.link_log is not None and app.link_log._closed
    assert_released(folder)
    assert set(app_threads()) <= before


def test_start_failure_after_the_core_runs_closes_all(
    tmp_path: Path, sim_setup: SimSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    def bad_start(self: LinkClient) -> None:
        raise Boom("the link did not start")

    before = set(app_threads())
    monkeypatch.setattr(LinkClient, "start", bad_start)
    app = CaptureApp(
        SessionParams("x", tmp_path), TcpTransport("127.0.0.1", sim_setup.server.port),
        sim_setup.cameras,
    )  # fmt: skip
    with pytest.raises(Boom):
        app.start()
    assert app.end() is None
    assert_released(session_folder(tmp_path))
    assert set(app_threads()) <= before


def test_end_error_still_stops_the_link_and_releases_the_session(
    tmp_path: Path, sim_setup: SimSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = set(app_threads())
    app, events = start_app(tmp_path, sim_setup)
    assert app.session is not None

    def bad_end(*args: Any, **kwargs: Any) -> Any:
        raise OSError("disk full")

    monkeypatch.setattr(app.session, "end", bad_end)
    info = app.end()
    assert info is not None and info.end_utc is None
    assert any("session end was not written" in e for e in app.end_errors)
    assert_released(session_folder(tmp_path))
    assert set(app_threads()) <= before


def test_the_session_end_tells_a_camera_that_did_not_stop(
    tmp_path: Path, sim_setup: SimSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _events = start_app(tmp_path, sim_setup)
    service = app.services["b"]
    stop = service.stop
    monkeypatch.setattr(service, "stop", lambda *a: stop(*a) and False)
    assert app.end() is not None
    assert [e for e in app.end_errors if "did not stop" in e and "camera B" in e]
    assert not any("camera A" in e for e in app.end_errors)
    assert_released(session_folder(tmp_path))


def test_the_cameras_stop_at_the_same_time() -> None:
    """The release of a camera without frames needs up to 5 s."""
    calls: list[str] = []

    def service(name: str) -> Any:
        return SimpleNamespace(
            request_stop=lambda: calls.append(f"request {name}"),
            stop=lambda: calls.append(f"wait {name}"),
            remove_all=lambda: [],
        )

    ServiceFrames({"a": service("a"), "b": service("b")}).stop()
    assert calls == ["request a", "request b", "wait a", "wait b"]


def test_core_keeps_no_events_by_default(tmp_path: Path, sim_setup: SimSetup) -> None:
    """Review core-runtime 1: Core.events kept every record (about 2 MB each)."""
    app, events = start_app(tmp_path, sim_setup)
    try:
        assert app.core is not None and app.core.events is None
    finally:
        app.end()


def test_record_goes_to_the_writer_before_record_completed(tmp_path: Path) -> None:
    """Review item 4 (design 16): the writer first, then the event."""
    rig = Rig(tmp_path)
    rig.ready()
    seen: list[bool] = []
    rig.core.add_listener(
        lambda e: (
            seen.append(bool(rig.writer.records)) if isinstance(e, out.RecordCompleted) else None
        )
    )
    rig.frame("a", 5.0 + CAM + 0.03)
    rig.frame("b", 5.0 + CAM + 0.03)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    assert seen == [True]


def test_session_end_drops_the_queued_link_jobs(tmp_path: Path) -> None:
    """Review core-runtime 6: stop is the last command of the session."""
    rig = Rig(tmp_path)
    rig.ready()
    rig.core.handle(cmd.ManualTrigger())  # queued, not yet sent
    rig.core.handle(cmd.EndSession())
    assert "trig" not in rig.link.commands
    assert rig.link.commands[-1] == "stop"
    assert rig.link_jobs.after_close == []


def test_session_end_error_still_ends_the_core(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()

    def bad_stop() -> list[Any]:
        raise RuntimeError("camera stop failed")

    rig.frames.stop = bad_stop  # type: ignore[method-assign]
    rig.core.handle(cmd.EndSession())
    assert rig.core.ended  # app.end() does not wait 60 s for the core
    assert any("camera stop failed" in m for m in rig.messages("error"))
