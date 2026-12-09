"""The Qt app: ``flopshot`` (contract section 6).

- ``--sim``: the simulated controller (NOT THE FIRMWARE) in this process and two test
  cameras in trigger mode with synthetic balls (runner/simulate.py). The simulated
  controller gives a shot each ``--every`` seconds while it is armed.
- ``--port COM5`` or ``--tcp HOST:PORT``: the controller; the OpenCV cameras in stream mode
  (as ``flopshot-record``), or no cameras with ``--no-cameras``. ``--camera-mode trigger``
  opens them in trigger mode (the cameras need the hardware trigger, camera probe #26): only
  trigger mode gives the watch frames and the watch flashes of the tee watcher.

The entry point (``flopshot/__main__.py``) calls ``flopshot.cameras.prepare_environment()``
before this module is imported.
"""

from __future__ import annotations

import contextlib
import logging
import signal
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication

from flopshot.core import commands as cmd
from flopshot.ui.bridge import AppFactory, AppProxy, Listener
from flopshot.ui.main_window import MainWindow
from flopshot.ui.preferences import Preferences
from flopshot.ui.style import apply_dark_style

log = logging.getLogger(__name__)

#: How long the app waits for the session end when the window closes (design 9: stop last).
END_WAIT_S = 90.0


@dataclass
class AppOptions:
    sim: bool = False
    port: str | None = None
    tcp: str | None = None
    camera_a: str | None = None
    camera_b: str | None = None
    no_cameras: bool = False
    data_root: Path | None = None
    every: float = 15.0
    seed: int | None = None
    start_dialog: bool = True
    #: The mode of the real cameras: "stream" (default) or "trigger" (watch frames).
    camera_mode: str = "stream"


#: The modes of the real cameras (``--camera-mode``).
CAMERA_MODES = ("stream", "trigger")


def real_cameras(options: AppOptions) -> dict[str, Any]:
    """The OpenCV cameras in the mode of ``camera_mode`` (default stream, as
    ``flopshot-record``), or none."""
    if options.no_cameras:
        return {}
    if options.camera_mode not in CAMERA_MODES:
        raise ValueError(f"camera mode must be stream or trigger, not {options.camera_mode!r}")
    from flopshot.cameras.assignment import CameraSelection, make_locators
    from flopshot.cameras.opencv_layer import OpenCvCameraLayer
    from flopshot.core.app import CameraSetup

    locators = make_locators(CameraSelection(options.camera_a, options.camera_b))
    mode = options.camera_mode
    return {c: CameraSetup(OpenCvCameraLayer(locators[c]), mode) for c in ("a", "b")}


def make_factory(options: AppOptions) -> tuple[AppFactory, Callable[[], None]]:
    """The factory of the ``CaptureApp`` of each session, and a function for the app end."""
    from flopshot.core.app import CaptureApp
    from flopshot.link.transport import SerialTransport, TcpTransport

    if options.sim:
        from flopshot.runner.simulate import make_sim_setup

        sim = make_sim_setup(seed=options.seed, shot_every_s=options.every)

        def sim_factory(params: Any, listeners: Sequence[Listener]) -> Any:
            transport = TcpTransport("127.0.0.1", sim.server.port)
            return CaptureApp(params, transport, sim.cameras, listeners=listeners)

        return sim_factory, sim.close

    def factory(params: Any, listeners: Sequence[Listener]) -> Any:
        if options.tcp:
            host, _, port = options.tcp.rpartition(":")
            # The entry point checks the port; an error here is shown as a failed start.
            transport: Any = TcpTransport(host or "127.0.0.1", int(port))
        else:
            assert options.port is not None
            transport = SerialTransport(options.port)
        return CaptureApp(params, transport, real_cameras(options), listeners=listeners)

    return factory, lambda: None


def settings_store() -> QSettings:
    return QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, "FlopShot", "capture")


def run_app(options: AppOptions, qt_args: Sequence[str] | None = None) -> int:
    """Start the window and the Qt event loop. Returns the exit code."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    app = QApplication.instance() or QApplication([sys.argv[0], *(qt_args or [])])
    assert isinstance(app, QApplication)
    app.setApplicationName("FlopShot capture")
    apply_dark_style(app)
    factory, cleanup = make_factory(options)
    proxy = AppProxy(factory)
    store = settings_store()
    window = MainWindow(proxy, Preferences.load(store), store=store, data_root=options.data_root)
    window.showMaximized()  # the window fits a 1366 x 768 screen too
    if options.sim:
        window.messages.add(
            "warning",
            "",
            "Simulated controller (not the firmware) and test cameras. After R, the simulated "
            f"controller gives a shot each {options.every:g} s.",
        )
    if options.start_dialog:
        QTimer.singleShot(0, window.start_session_dialog)
    old_handler = install_console_interrupt(window)
    try:
        code = app.exec()
    finally:
        restore_console_interrupt(old_handler)
        # The window closes only without a session; this is a last guard: end the session
        # (stop is its last command).
        shutdown(proxy)
        cleanup()
    return int(code)


def install_console_interrupt(window: MainWindow) -> Any:
    """Ctrl+C in the console: the window stops the strobe, ends the session and closes.

    Python runs a signal handler only between two Python steps. The Qt event loop runs Python
    code each 30 ms (the drain timer of AppProxy) and each 250 ms (the countdown), thus the
    handler runs soon. The handler only puts a call in the event loop: the window does the
    work in a normal slot. Returns the old handler (``restore_console_interrupt``).
    """

    def handler(_signum: int, _frame: object) -> None:
        QTimer.singleShot(0, lambda: window.end_and_close("Ctrl+C in the console"))

    try:
        return signal.signal(signal.SIGINT, handler)
    except ValueError:  # not the main thread (tests)
        return None


def restore_console_interrupt(old_handler: Any) -> None:
    if old_handler is not None:
        with contextlib.suppress(ValueError):
            signal.signal(signal.SIGINT, old_handler)


def shutdown(proxy: AppProxy, wait_s: float = END_WAIT_S) -> None:
    """End a session that is still open when the event loop has stopped."""
    proxy.wait_worker(wait_s)
    proxy.drain()
    if proxy.running:
        proxy.command(cmd.Stop())
    if proxy.end_session():
        proxy.wait_worker(wait_s)
        proxy.drain()
