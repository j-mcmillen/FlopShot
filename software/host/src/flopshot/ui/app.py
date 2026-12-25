"""The Qt app: ``flopshot`` (contract section 6).

- ``--sim``: the simulated controller (NOT THE FIRMWARE) in this process and two test
  cameras in trigger mode with synthetic balls (runner/simulate.py). The simulated
  controller gives a shot each ``--every`` seconds while it is armed.
- ``--sim --play <session folder>`` (task V2-T7): the simulated controller plays the records
  of a synthetic session as live shots while it is armed (``flopshot.sim.play``). After the
  last record the window tells the user. The new session has the synthetic mark.
- ``--port COM5`` or ``--tcp HOST:PORT``: the controller; the OpenCV cameras in stream mode
  (as ``flopshot-record``), or no cameras with ``--no-cameras``. ``--camera-mode trigger``
  opens them in trigger mode (the cameras need the hardware trigger, camera probe #26): only
  trigger mode gives the watch frames and the watch flashes of the tee watcher.
- ``--opengolfsim`` (issue #61): the OpenGolfSim output is on from the start
  (``--opengolfsim-host``, ``--opengolfsim-port``). Without it the output is off until the
  user pushes Connect in the OpenGolfSim tab of the settings window.

The entry point (``flopshot/__main__.py``) calls ``flopshot.cameras.prepare_environment()``
before this module is imported.
"""

from __future__ import annotations

import contextlib
import logging
import signal
import sys
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from flopshot import applog, problemreport
from flopshot.core import commands as cmd
from flopshot.sim.play import PlayError
from flopshot.ui import opengolfsim_settings as ogs
from flopshot.ui.bridge import AppFactory, AppProxy, Listener
from flopshot.ui.main_window import MainWindow
from flopshot.ui.preferences import Preferences, settings_store
from flopshot.ui.qtlog import install_qt_message_handler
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
    #: ``--camera-stream-focus``: "auto" or "manual" for a camera of an unknown model only (the
    #: flag of the UVC control Focus that gives the stream mode), else None. A camera of a known
    #: model uses the table; another value is refused (cameras/models.py).
    camera_stream_focus: str | None = None
    #: ``--play``: the synthetic session that the simulated controller plays (with ``sim``).
    play: Path | None = None
    #: ``--every`` with ``--play``: the time between two shots (None: as in the session).
    play_every: float | None = None
    speed: float = 1.0
    play_calibration: int = 0
    #: ``--opengolfsim``: the OpenGolfSim output is on from the start (issue #61). Host and
    #: port: the options, else the values of the OpenGolfSim tab (default 127.0.0.1:3111).
    opengolfsim: bool = False
    opengolfsim_host: str | None = None
    opengolfsim_port: int | None = None
    #: ``--no-live-analysis`` gives False: no analysis of the shots during the session. Default:
    #: each shot record that is written gets its ``analysis.json`` (issue #90).
    live_analysis: bool = True
    #: ``--log-level`` and ``--log-dir``: the log file of the app (applog.py, issue #423).
    #: ``log_dir`` None: the folder ``FlopShot/logs`` of the user.
    log_level: str = applog.DEFAULT_LEVEL
    log_dir: Path | None = None


#: The modes of the real cameras (``--camera-mode``).
CAMERA_MODES = ("stream", "trigger")


def real_cameras(options: AppOptions, rotations: dict[str, int] | None = None) -> dict[str, Any]:
    """The OpenCV cameras in the mode of ``camera_mode`` (default stream, as
    ``flopshot-record``), or none. ``rotations``: the rotation of each camera (0 or 180,
    the Cameras tab of the settings window; default 0)."""
    if options.no_cameras:
        return {}
    if options.camera_mode not in CAMERA_MODES:
        raise ValueError(f"camera mode must be stream or trigger, not {options.camera_mode!r}")
    from flopshot.cameras.assignment import CameraSelection, make_locators
    from flopshot.cameras.opencv_layer import OpenCvCameraLayer, OpenCvConfig
    from flopshot.core.app import CameraSetup

    locators = make_locators(CameraSelection(options.camera_a, options.camera_b))
    mode = options.camera_mode
    rotations = rotations or {}
    return {
        c: CameraSetup(
            OpenCvCameraLayer(
                locators[c],
                OpenCvConfig(
                    stream_focus=options.camera_stream_focus, rotation=rotations.get(c, 0)
                ),
            ),
            mode,
        )
        for c in ("a", "b")
    }


def make_factory(options: AppOptions, store: Any = None) -> tuple[AppFactory, Callable[[], None]]:
    """The factory of the ``CaptureApp`` of each session, and a function for the app end.

    ``store``: the preference store. The factory reads the rotation of each camera from it at
    the start of each session (cameras/rotation.py)."""
    from flopshot.core.app import CaptureApp
    from flopshot.link.transport import SerialTransport, TcpTransport, parse_host_port

    if options.play is not None and not options.sim:
        from flopshot.sim.play import PLAY_SIM_ONLY

        raise ValueError(PLAY_SIM_ONLY)
    if options.sim:
        from flopshot.runner.simulate import make_sim_setup

        player = None
        if options.play is not None:
            from flopshot.runner.play import load_player

            player = load_player(
                options.play,
                every_s=options.play_every,
                speed=options.speed,
                calibration_frames=options.play_calibration,
            )
        sim = make_sim_setup(seed=options.seed, shot_every_s=options.every, player=player)

        def sim_factory(params: Any, listeners: Sequence[Listener]) -> Any:
            transport = TcpTransport("127.0.0.1", sim.server.port)
            if player is None:
                return CaptureApp(
                    params,
                    transport,
                    sim.cameras,
                    listeners=listeners,
                    live_analysis=options.live_analysis,
                )
            from flopshot.runner.play import TruthWriter, played_params

            writer = TruthWriter(player)
            app = CaptureApp(
                played_params(params, player),
                transport,
                sim.cameras,
                listeners=[*listeners, writer],
                live_analysis=options.live_analysis,
            )
            writer.bind(app)
            return app

        sim_factory.sim = sim  # type: ignore[attr-defined]  # the tests reach the simulator
        return sim_factory, sim.close

    def factory(params: Any, listeners: Sequence[Listener]) -> Any:
        if options.tcp:
            # The entry point checks the text; an error here is shown as a failed start.
            transport: Any = TcpTransport(*parse_host_port(options.tcp))
        else:
            assert options.port is not None
            transport = SerialTransport(options.port)
        from flopshot.cameras.rotation import load_rotations

        cameras = real_cameras(options, load_rotations(store))
        return CaptureApp(
            params, transport, cameras, listeners=listeners, live_analysis=options.live_analysis
        )

    return factory, lambda: None


#: The text of the window after the last played record.
PLAY_END_TEXT = (
    "The played session has no more records: {n} records were played. No more shots come. "
    "End the session."
)


def watch_play_end(factory: Any, window: MainWindow, interval_ms: int = 500) -> QTimer | None:
    """A timer that tells the user when the player sent the last record (once)."""
    sim = getattr(factory, "sim", None)
    player = None if sim is None else sim.player
    if player is None:
        return None
    timer = QTimer(window)
    timer.setInterval(interval_ms)

    def check() -> None:
        if player.done.is_set():
            timer.stop()
            window.messages.add("info", "", PLAY_END_TEXT.format(n=player.sent))

    timer.timeout.connect(check)
    timer.start()
    return timer


@contextlib.contextmanager
def app_log(options: AppOptions) -> Iterator[applog.AppLog]:
    """The log of the app while the app operates (design 12.1). An error that stops the app is in
    the log file too: here the hook of ``applog`` does not see it."""
    store = settings_store()
    header = {"options": vars(options), "settings": {k: store.value(k) for k in store.allKeys()}}
    run = applog.setup(options.log_dir, options.log_level, header=header)
    restore_qt = install_qt_message_handler()
    try:
        yield run
    except PlayError as exc:
        log.error("The session cannot be played: %s", exc)  # __main__ tells it on the console
        raise
    except Exception:
        logging.getLogger(applog.UNEXPECTED).critical("The app stops", exc_info=True)
        raise
    finally:
        restore_qt()
        run.close()


def run_app(options: AppOptions, qt_args: Sequence[str] | None = None) -> int:
    """Start the log, the window and the Qt event loop. Returns the exit code."""
    with app_log(options):
        return _run_window(options, qt_args)


def _run_window(options: AppOptions, qt_args: Sequence[str] | None) -> int:
    app = QApplication.instance() or QApplication([sys.argv[0], *(qt_args or [])])
    assert isinstance(app, QApplication)
    app.setApplicationName("FlopShot capture")
    apply_dark_style(app)
    store = settings_store()
    factory, cleanup = make_factory(options, store)
    proxy = AppProxy(factory)
    run = applog.current()
    window = MainWindow(
        proxy,
        Preferences.load(store),
        store=store,
        data_root=options.data_root,
        log_dir=None if run is None else run.log_dir,
    )
    if run is not None:
        # The problem report gets the log of this run and of the 2 runs before it. A second
        # app that started later does not count (design 12.2).
        window.report_sources.log_files = lambda: problemreport.select_log_files(
            run.log_dir, current=run.path
        )
    window.showMaximized()  # the window fits a 1366 x 768 screen too
    play_timer = None
    if options.sim and options.play is not None:
        window.messages.add(
            "warning",
            "",
            "Simulated controller (not the firmware) and test cameras. After R, the simulated "
            f"controller plays the records of the synthetic session {options.play.name}.",
        )
        play_timer = watch_play_end(factory, window)
    elif options.sim:
        window.messages.add(
            "warning",
            "",
            "Simulated controller (not the firmware) and test cameras. After R, the simulated "
            f"controller gives a shot each {options.every:g} s.",
        )
    start_opengolfsim(window, options)
    if options.start_dialog:
        QTimer.singleShot(0, window.start_session_dialog)
    old_handler = install_console_interrupt(window)
    try:
        code = app.exec()
    finally:
        if play_timer is not None:
            play_timer.stop()
        restore_console_interrupt(old_handler)
        # The window closes only without a session; this is a last guard: end the session
        # (stop is its last command).
        shutdown(proxy)
        cleanup()
    return int(code)


def start_opengolfsim(window: MainWindow, options: AppOptions) -> None:
    """``--opengolfsim``: the OpenGolfSim output is on from the start of the app (it connects
    when the session starts). Without the option the output is off until the user pushes
    Connect in the OpenGolfSim tab."""
    if not options.opengolfsim:
        return
    control = window.opengolfsim
    control.start_from_option(options.opengolfsim_host, options.opengolfsim_port)
    where = f"{control.settings.host}:{control.settings.port}"
    window.messages.add(
        "info",
        "opengolfsim",
        f"OpenGolfSim output on (--opengolfsim): {where}. It connects when the session starts. "
        "Menu Connection, OpenGolfSim shows the state.",
    )
    if not ogs.is_local_host(control.settings.host):
        # The host of the option or of the store: the shot data goes on the network.
        window.messages.add(
            "warning", "opengolfsim", f"OpenGolfSim {where}: {ogs.REMOTE_HOST_TEXT}"
        )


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
