"""Helpers of the integration tests: the core with its threads, the simulated controller,
the test cameras and the real storage writer."""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from pathlib import Path
from typing import Any

import pytest

from flopshot.core import app as core_app
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CameraSetup, CaptureApp, SessionParams
from flopshot.core.config import CoreConfig
from flopshot.link.transport import TcpTransport
from flopshot.runner.simulate import SimSetup
from flopshot.storage.model import SessionInfo
from flopshot.storage.reader import read_session_info

HOST_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture
def usual_switch_interval(monkeypatch: pytest.MonkeyPatch) -> None:
    """A session in stream mode does not change the switch interval of Python (issue #540).

    The app uses 0.5 ms (``STREAM_SWITCH_S``) so that a real camera loses no frame. On Windows, each
    thread that waits for the interpreter then uses a processor all the time. On the GitHub runner
    (4 processors) this stopped the core, the controller and the cameras for up to 2.2 s; with the
    usual 5 ms, the longest stop was 0.05 s. The test cameras do not need the short interval."""
    monkeypatch.setattr(core_app, "STREAM_SWITCH_S", sys.getswitchinterval())


class Events:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.items: list[Any] = []

    def __call__(self, event: Any) -> None:
        with self._lock:
            self.items.append(event)

    def of(self, kind: type, pred: Callable[[Any], bool] = lambda e: True) -> list[Any]:
        with self._lock:
            return [e for e in self.items if isinstance(e, kind) and pred(e)]

    def wait(
        self,
        kind: type,
        n: int = 1,
        timeout: float = 10.0,
        pred: Callable[[Any], bool] = lambda e: True,
    ) -> list[Any]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            found = self.of(kind, pred)
            if len(found) >= n:
                return found
            time.sleep(0.02)
        pytest.fail(f"{n} x {kind.__name__} did not arrive in {timeout} s")


def start_app(
    tmp_path: Path,
    s: SimSetup,
    config: CoreConfig | None = None,
    cameras: dict[str, CameraSetup] | None = None,
    tee_factory: Any = None,
    params: SessionParams | None = None,
) -> tuple[CaptureApp, Events]:
    events = Events()
    app = CaptureApp(
        params
        or SessionParams(
            "integration", tmp_path, players=["Jordan"], club="7i", ball="normal", player="Jordan"
        ),
        TcpTransport("127.0.0.1", s.server.port),
        s.cameras if cameras is None else cameras,  # type: ignore[arg-type]
        config=config or CoreConfig(),
        listeners=[events],
        link_options={"reconnect_s": 0.2},
        tee_factory=tee_factory,
    )
    app.start()
    events.wait(out.LinkStatus, pred=lambda e: e.ready)
    # The stop of the session start (design 9.1) is confirmed: a test can arm the simulator
    # with test_ready() now (else that stop can come after it).
    events.wait(out.ArmState, pred=lambda e: e.state != "stopped" and not e.unconfirmed)
    events.wait(out.CameraStatus, 2, pred=lambda e: e.connected)
    return app, events


def session_folder(tmp_path: Path) -> Path:
    (folder,) = [p for p in tmp_path.iterdir() if p.is_dir()]
    return folder


def running_session_info(app: CaptureApp) -> SessionInfo:
    """``session.json`` of a session that runs. The read is a task of the storage writer: this
    thread replaces the file, thus no write is in progress, and the writes that waited are done.
    A read in the thread of the test can come during a write (issue #629): Windows then refuses
    the read, or the ``os.replace`` of the writer."""
    assert app.writer is not None and app.session is not None
    folder = app.session.folder
    result: Future[SessionInfo] = Future()

    def read() -> None:
        try:
            result.set_result(read_session_info(folder))
        except Exception as exc:
            result.set_exception(exc)

    app.writer.submit_task(read, name="session.json read by the test")
    return result.result(timeout=10.0)


def crash(app: CaptureApp) -> None:
    """Close the session as after a crash of the app: all the parts stop and the lock is free,
    but there is no end of the session (``end_utc`` stays null)."""
    app._abort_start()


def shoot(app: CaptureApp, events: Events, numbers: list[int]) -> None:
    """One shot of the simulator for each number; wait until its record is on the disk."""
    for number in numbers:
        app.command(cmd.ManualTrigger())
        events.wait(out.RecordWritten, pred=lambda e, n=number: e.number == n and e.ok)
        time.sleep(0.3)  # radar window + lock-out of the simulator
