"""The Qt app: ``flopshot`` (contract section 6).

- ``--sim``: the simulated controller (NOT THE FIRMWARE) in this process and two test
  cameras in trigger mode with synthetic balls (runner/simulate.py). The simulated
  controller gives a shot each ``--every`` seconds while it is armed.
- ``--sim --play <session folder>`` (task V2-T7): the simulated controller plays the records
  of a synthetic session as live shots while it is armed (``flopshot.sim.play``). After the
  last record the window tells the user. The new session has the synthetic mark.
- ``--port COM5`` or ``--tcp HOST:PORT``: the controller; the OpenCV cameras in stream mode
  (as ``flopshot-record``), or no cameras with ``--no-cameras``. ``--camera-mode trigger``
  opens them in trigger mode (the cameras need the hardware trigger, camera probe #26). The tee
  watcher operates in the two modes, the session calibration only in stream mode (#527).
- Without ``--sim``, ``--port`` and ``--tcp`` (issue #422): the connection page asks for the
  controller and the cameras, with the stored connection selected (ui/connection.py). The
  result is stored. A camera option of the command line fixes its field of the page. The start
  never arms the strobe.
- ``--opengolfsim`` (issue #61): the OpenGolfSim output is on from the start
  (``--opengolfsim-host``, ``--opengolfsim-port``), and the start-session window shows
  OpenGolfSim mode (issue #140). Without it the output is off until the
  user pushes Connect in the page Settings.
- With ``--play`` and the OpenGolfSim output on, the app asks before the played shots go
  (issue #425, ``flopshot.ui.opengolfsim_played``).

The entry point (``flopshot/__main__.py``) calls ``flopshot.cameras.prepare_environment()``
before this module is imported.
"""

from __future__ import annotations

import contextlib
import dataclasses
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
from flopshot.core.app import SessionParams
from flopshot.sim.play import PlayError
from flopshot.ui import opengolfsim_settings as ogs
from flopshot.ui.bridge import AppFactory, AppProxy, Listener
from flopshot.ui.connection import (
    CAMERA_MODES,
    SAME_CAMERA_TEXT,
    Connection,
    apply_connection,
    load_connection,
    same_camera,
    save_connection,
)
from flopshot.ui.main_window import MainWindow
from flopshot.ui.opengolfsim_played import PlayedQuestion
from flopshot.ui.preferences import (
    ARM_TIME_KEY,
    LEARN_OFFSET_KEY,
    Preferences,
    load_arm_time,
    load_learn_offset,
    settings_store,
)
from flopshot.ui.qtlog import install_qt_message_handler
from flopshot.ui.style import apply_dark_style
from flopshot.ui.tee_settings import STORE_KEY, load_remembered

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
    #: The mode of the real cameras: "stream" (default) or "trigger".
    camera_mode: str = "stream"
    #: ``--camera-mode`` is on the command line: it has priority over the stored connection.
    camera_mode_given: bool = False
    #: ``--camera-backend``: "auto", "mf" or "dshow". None: the stored value (cameras/backend.py).
    camera_backend: str | None = None
    #: ``--camera-stream-focus``: "auto" or "manual" for a camera of an unknown model only (the
    #: flag of the UVC control Focus that gives the stream mode), else None. A camera of a known
    #: model uses the table; another value is refused (cameras/models.py).
    camera_stream_focus: str | None = None
    #: ``--play``: the synthetic session that the simulated controller plays (with ``sim``).
    play: Path | None = None
    #: ``--every`` with ``--play``: the time between two shots (None: as in the session).
    play_every: float | None = None
    speed: float = 1.0
    #: ``--opengolfsim``: the OpenGolfSim output is on from the start (issue #61). Host and
    #: port: the options, else the values of the page Settings (default 127.0.0.1:3111).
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

    @property
    def offer_open_sessions(self) -> bool:
        """The start-session window offers to continue a session with no end (issue #428). Not
        with the simulated controller: its shots must not go into a session of real shots, and
        a played session is always a new session."""
        return not self.sim and self.play is None


def real_cameras(options: AppOptions, rotations: dict[str, int] | None = None) -> dict[str, Any]:
    """The cameras (cameras/backend.py) in the mode of ``camera_mode`` (default stream, as
    ``flopshot-record``), or none. ``rotations``: the rotation of each camera (0 or 180,
    the page Settings; default 0)."""
    if options.no_cameras:
        return {}
    if options.camera_mode not in CAMERA_MODES:
        raise ValueError(f"camera mode must be stream or trigger, not {options.camera_mode!r}")
    from flopshot.cameras.assignment import CameraSelection, make_locators
    from flopshot.cameras.backend import DEFAULT_BACKEND, make_layers
    from flopshot.core.app import CameraSetup

    locators = make_locators(CameraSelection(options.camera_a, options.camera_b))
    mode = options.camera_mode
    notes: list[str] = []
    layers = make_layers(
        locators,
        mode,
        backend=options.camera_backend or DEFAULT_BACKEND,
        stream_focus=options.camera_stream_focus,
        rotations=rotations,
        tell=notes.append,
    )
    return {c: CameraSetup(layers[c], mode, note="".join(notes)) for c in ("a", "b")}


def with_stored_backend(options: AppOptions, store: Any) -> AppOptions:
    """``options`` with the stored camera backend, if the command line does not give one."""
    from flopshot.cameras.backend import DEFAULT_BACKEND, load_backend

    if options.camera_backend is not None:
        return options
    stored = load_backend(store)
    if stored == DEFAULT_BACKEND:  # None has the same effect
        return options
    return dataclasses.replace(options, camera_backend=stored)


def make_factory(options: AppOptions, store: Any = None) -> tuple[AppFactory, Callable[[], None]]:
    """The factory of the ``CaptureApp`` of each session, and a function for the app end.

    ``store``: the preference store. The factory reads the rotation of each camera from it at
    the start of each session (cameras/rotation.py), and the kept tee watcher settings and the
    kept arm time (``with_kept_settings``). A simulated or played session does not use the kept
    settings: they belong to the real unit, and its zones are not right for the test cameras. Its
    windows keep their settings apart (``SimStore``)."""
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

        cameras = real_cameras(with_stored_backend(options, store), load_rotations(store))
        return CaptureApp(
            with_kept_settings(params, store),
            transport,
            cameras,
            listeners=listeners,
            live_analysis=options.live_analysis,
        )

    return factory, lambda: None


def with_kept_settings(params: SessionParams, store: Any) -> SessionParams:
    """``params`` with the kept settings of the unit (issue #555): the tee watcher settings, the
    arm time and the switch of the learned distance that the user set last. The core examines and
    applies them; they do not arm. The factory calls this in the UI thread
    (``AppProxy.start_session``), as the other uses of the store."""
    return dataclasses.replace(
        params,
        tee_watch=load_remembered(store),
        arm_time_s=load_arm_time(store),
        learn_offset=load_learn_offset(store),
    )


class SimStore:
    """The preference store of a simulated or played session (issue #555). The tee watcher
    settings, the arm time and the switch of the learned distance have their own keys
    (``sim/...``): the next session of the real unit starts with the values of the real unit. All
    other values are common."""

    OWN_KEYS = frozenset({STORE_KEY, ARM_TIME_KEY, LEARN_OFFSET_KEY})

    def __init__(self, store: Any) -> None:
        self._store = store

    def _key(self, key: str) -> str:
        return f"sim/{key}" if key in self.OWN_KEYS else key

    def value(self, key: str, *args: Any) -> Any:
        return self._store.value(self._key(key), *args)

    def setValue(self, key: str, value: Any) -> None:  # noqa: N802 (Qt name)
        self._store.setValue(self._key(key), value)

    def __getattr__(self, name: str) -> Any:  # sync, allKeys, contains, remove ...
        return getattr(self._store, name)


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


def tcp_error(text: str) -> str | None:
    """The text for the user if ``text`` is not a good ``HOST:PORT``, else None. The connection
    page uses it before it gives a TCP connection."""
    from flopshot.link.transport import parse_host_port

    try:
        parse_host_port(text)
    except ValueError as exc:
        return str(exc)
    return None


def stored_connection(store: Any) -> Connection | None:
    """The stored connection, or None if there is none or if it is damaged (a warning goes to
    the log)."""
    stored = load_connection(store)
    if stored is not None and stored.controller == "tcp":
        error = tcp_error(stored.tcp or "")
        if error is not None:
            log.warning("the stored connection is damaged and is not used: %s", error)
            return None
    return stored


def connection_fault(options: AppOptions) -> str | None:
    """The text for the user if the options with the connection in them are not valid, else
    None. ``Connection`` examines only the selection of the page, but a camera option of the
    command line replaces a part of it. The simulator uses no camera option."""
    if options.sim:
        return None
    if options.tcp is not None:
        error = tcp_error(options.tcp)
        if error is not None:
            return error
    elif not options.port:
        return "there is no controller"
    if options.no_cameras:
        return None
    if options.camera_mode not in CAMERA_MODES:
        return f"camera mode must be stream or trigger, not {options.camera_mode!r}"
    if same_camera(options.camera_a, options.camera_b):
        return SAME_CAMERA_TEXT
    return None


#: Shows the connection page with the stored connection selected and with the fields that the
#: options of the command line fix. Returns the connection that the user selected, or None: the
#: user closed the page.
AskConnection = Callable[[Connection | None, AppOptions], Connection | None]


def ask_on_page(stored: Connection | None, options: AppOptions) -> Connection | None:
    """The default ``ask`` of ``run_app``: the connection page (``ui/connection_page.py``)."""
    # Imported here: a start with a controller option does not need the page.
    from flopshot.ui.connection_page import ask_connection

    return ask_connection(stored, options)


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


def run_app(
    options: AppOptions,
    qt_args: Sequence[str] | None = None,
    ask: AskConnection = ask_on_page,
) -> int:
    """Start the log, the window and the Qt event loop. Returns the exit code.

    ``ask`` is called only if the options give no controller. If it gives None, the app ends
    with 0 and nothing starts. If the connection with the camera options in it has a fault, the
    app shows the text and ends with 1: nothing starts and nothing is stored."""
    with app_log(options):
        return _run_window(options, qt_args, ask)


def _run_window(options: AppOptions, qt_args: Sequence[str] | None, ask: AskConnection) -> int:
    app = QApplication.instance() or QApplication([sys.argv[0], *(qt_args or [])])
    assert isinstance(app, QApplication)
    app.setApplicationName("FlopShot capture")
    apply_dark_style(app)
    store = settings_store()
    if not options.sim and options.port is None and options.tcp is None:
        connection = ask(stored_connection(store), with_stored_backend(options, store))
        if connection is None:
            return 0
        options = apply_connection(options, connection)
        # The first lines of the log have the options before the page: here is the selection.
        log.info(
            "The connection of the start page: controller %s, camera mode %s",
            connection.controller,
            connection.camera_mode,
        )
        fault = connection_fault(options)
        if fault is not None:  # flopshot-app shows this text in a message window
            log.error("The connection cannot be used: %s", fault)
            print(f"ERROR   The connection cannot be used: {fault}", flush=True)
            return 1
        save_connection(store, connection)
    factory, cleanup = make_factory(options, store)
    proxy = AppProxy(factory)
    run = applog.current()
    window_store: Any = SimStore(store) if options.sim else store
    window = MainWindow(
        proxy,
        Preferences.load(store),
        store=window_store,
        data_root=options.data_root,
        offer_open_sessions=options.offer_open_sessions,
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
    ask_before_played_shots(window)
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


def ask_before_played_shots(
    window: MainWindow, ask: Callable[[str], bool] | None = None
) -> PlayedQuestion:
    """The question before the shots of a played session go to OpenGolfSim (issue #425), for
    ``--opengolfsim`` and for Connect in the page Settings. ``ask``: for the tests."""
    return PlayedQuestion(window.opengolfsim, window.messages.add, ask=ask, parent=window)


def start_opengolfsim(window: MainWindow, options: AppOptions) -> None:
    """``--opengolfsim``: the OpenGolfSim output is on from the start of the app (it connects
    when the session starts). Without the option the output is off until the user pushes
    Connect in the page Settings."""
    if not options.opengolfsim:
        return
    window.new_session_mode = "opengolfsim"  # the output needs this mode (design 10.3)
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

    return set_console_interrupt(
        lambda: QTimer.singleShot(0, lambda: window.end_and_close("Ctrl+C in the console"))
    )


def set_console_interrupt(handler: Callable[[], None]) -> Any:
    """Ctrl+C in the console calls ``handler`` (in the main thread, between two Python steps).
    Returns the old handler (``restore_console_interrupt``)."""
    try:
        return signal.signal(signal.SIGINT, lambda _signum, _frame: handler())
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
