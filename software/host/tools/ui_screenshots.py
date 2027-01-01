"""Makes screenshots of the windows of the capture app (issue #542).

The script operates the real windows on the offscreen platform of Qt and writes one PNG file for
each state. It uses the simulated controller, the test cameras and synthetic pictures. It opens no
serial port and no real camera, it sends nothing to OpenGolfSim (a simulated server on a free port
takes its place), and it does not read or write the settings file of the app: each scene has its
own settings file in the work folder.

Run it in the folder ``software/host``::

    uv run python tools/ui_screenshots.py                    all the scenes
    uv run python tools/ui_screenshots.py --only main,fault  the scenes with these words
    uv run python tools/ui_screenshots.py --list             the names of the scenes
    uv run python tools/ui_screenshots.py <folder>           another output folder

How it is made:

- ``Stage`` has the output folder, the waits and ``grab`` (one PNG and one row of the table that
  the script prints at the end).
- ``App`` is the main window on the real core (``CaptureApp``) with a simulated set-up, as
  ``flopshot --sim`` makes it.
- A scene is a function with the decorator ``@scene``. It makes its own app and closes it. A scene
  that fails does not stop the other scenes. The exit code is then 1.

A new screen needs a new scene, or a new ``grab`` in a scene. The helpers of the tests (folder
``tests``) give the simulated OpenGolfSim, the fake flasher and the fake ports.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import sys
import time
import traceback
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from unittest import mock

HOST_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOST_DIR / "tests"))

SCREEN = (1920, 1080)
SMALL_SCREEN = (1366, 768)
#: A neutral folder: some windows show the path of the data, and a path must not have a user name.
DEFAULT_WORK = Path("C:/flopshot-demo" if os.name == "nt" else "/tmp/flopshot-demo")
DEFAULT_OUTPUT = HOST_DIR.parent / "docs" / "ui-redesign" / "present"
#: The windows of the redesign (issue #554 and the next parts), not of the analysis.
BUILD_OUTPUT = HOST_DIR.parent / "docs" / "ui-redesign" / "build"
#: Only a folder with this file is emptied.
MARK = "made-by-ui_screenshots.txt"


def prepare_qt(work: Path) -> None:
    """The offscreen platform with a screen of ``SCREEN``. Before the import of Qt."""
    config = work / "screen.json"
    screen = {"name": "demo", "x": 0, "y": 0, "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}
    screen |= {"width": SCREEN[0], "height": SCREEN[1]}
    config.write_text(json.dumps({"screens": [screen]}), encoding="utf-8")
    # A relative path: the ":" of a Windows drive is the separator of the options.
    os.chdir(work)
    os.environ["QT_QPA_PLATFORM"] = f"offscreen:configfile={config.name}"


# ------------------------------------------------------------------------ the stage


class SceneError(Exception):
    """A state of a scene did not come."""


@dataclass
class Stage:
    work: Path
    out: Path
    rows: list[tuple[str, str, str]] = field(default_factory=list)
    _folders: int = 0

    def folder(self, name: str) -> Path:
        """A new empty folder for the data of one scene."""
        self._folders += 1
        path = self.work / "run" / f"{self._folders:02d}-{name}"
        path.mkdir(parents=True)
        return path

    def pump(self, seconds: float = 0.1) -> None:
        """Run the event loop of Qt for this time."""
        from PySide6.QtWidgets import QApplication

        end = time.monotonic() + seconds
        while True:
            QApplication.processEvents()
            if time.monotonic() >= end:
                return
            time.sleep(0.005)

    def wait(self, condition: Callable[[], Any], what: str, timeout: float = 30.0) -> None:
        end = time.monotonic() + timeout
        while not condition():
            if time.monotonic() > end:
                raise SceneError(f"this did not come in {timeout:g} s: {what}")
            self.pump(0.02)

    def grab(self, name: str, widget: Any, state: str) -> None:
        """Write ``<name>.png``. ``state``: the text of the table."""
        self.pump(0.05)
        self.save(name, widget.grab(), state)

    def save(self, name: str, pixmap: Any, state: str) -> None:
        self.out.mkdir(parents=True, exist_ok=True)
        path = self.out / f"{name}.png"
        if not pixmap.toImage().save(str(path), "PNG", 20):
            raise SceneError(f"{path} was not written")
        self.rows.append((path.name, f"{pixmap.width()} x {pixmap.height()}", state))
        print(f"  {path.name}", flush=True)

    def modal(
        self,
        trigger: Callable[[], Any],
        show: Callable[[Any], Any],
        timeout: float = 20.0,
    ) -> None:
        """``trigger`` opens a modal dialog and waits for its end. ``show`` gets the dialog; it
        makes the screenshots. Then the dialog is rejected, if ``show`` did not close it."""
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication

        errors: list[BaseException] = []
        seen: list[Any] = []
        end = time.monotonic() + timeout

        def look() -> None:
            dialog = QApplication.activeModalWidget()
            if dialog is None:
                if time.monotonic() <= end:
                    QTimer.singleShot(30, look)
                return
            seen.append(dialog)
            try:
                show(dialog)
            except BaseException as exc:  # it must not go into the event loop of Qt
                errors.append(exc)
            import shiboken6

            if shiboken6.isValid(dialog) and dialog.isVisible():
                dialog.reject()

        QTimer.singleShot(0, look)
        trigger()
        # A dialog that ``open`` shows does not wait in ``trigger``.
        self.wait(lambda: seen or time.monotonic() > end, "a dialog", timeout + 5.0)
        if errors:
            raise errors[0]
        if not seen:
            raise SceneError("no dialog opened")

    def modal_grab(self, name: str, trigger: Callable[[], Any], state: str) -> None:
        self.modal(trigger, lambda dialog: self.grab(name, dialog, state))


@dataclass(frozen=True)
class Scene:
    name: str
    run: Callable[[Stage], None]
    folder: Path = DEFAULT_OUTPUT


SCENES: list[Scene] = []


def scene(
    name: str, folder: Path = DEFAULT_OUTPUT
) -> Callable[[Callable[[Stage], None]], Callable[[Stage], None]]:
    """Puts the function in the list of the scenes. ``folder``: the output folder of the scene
    when the command gives no folder."""

    def add(function: Callable[[Stage], None]) -> Callable[[Stage], None]:
        SCENES.append(Scene(name, function, folder))
        return function

    return add


# ------------------------------------------------------------------------ the synthetic data


def synthetic_session(stage: Stage, name: str, count: int) -> Path:
    """A synthetic session of ``flopshot-synth sets`` at the full size of the pictures. It stays
    in the work folder for the next run of the script."""
    from flopshot.synth.cli import main as synth_main

    out = stage.work / "source"
    args = ["sets", str(out), "--set", name, "--distance", "0.6", "--count", str(count)]
    if synth_main([*args, "--workers", "auto"]) != 0:
        raise SceneError(f"flopshot-synth did not make the set {name}")
    (folder,) = (out / "study" / name / "0.60m").iterdir()
    return folder


def tee_zones(source: Path) -> dict[str, Any]:
    """The tee zones around the ball of the first record of a synthetic session."""
    from flopshot.synth.truth import read_truth
    from flopshot.teewatch.types import TeeZone

    ball = read_truth(source / "records" / "0001_shot")["ball_at_rest"]["cameras"]
    return {c: TeeZone(ball[c]["x"], ball[c]["y"], 45.0) for c in ("a", "b")}


# ------------------------------------------------------------------------ the app


class App:
    """The main window on the real core with a simulated set-up (``runner/simulate.py``)."""

    def __init__(
        self,
        stage: Stage,
        name: str,
        *,
        play: Path | None = None,
        play_every: float = 1.0,
        setup: Any = None,
        offer: bool = False,
        live: bool = False,
        size: tuple[int, int] = SCREEN,
        data_root: Path | None = None,
    ) -> None:
        """``play``: the synthetic session that the simulated controller plays. ``setup``: another
        ``SimSetup``. Without the two: the test cameras of ``flopshot --sim``, no automatic
        shots. ``live``: with the live analysis (a played session always has it)."""
        from PySide6.QtCore import QSettings

        from flopshot.core.app import CaptureApp
        from flopshot.link.transport import TcpTransport
        from flopshot.ui import app as ui_app
        from flopshot.ui.bridge import AppProxy
        from flopshot.ui.main_window import MainWindow
        from flopshot.ui.preferences import Preferences

        self.stage = stage
        folder = stage.folder(name)
        self.root = folder if data_root is None else data_root
        self.store = QSettings(str(folder / "ui.ini"), QSettings.Format.IniFormat)
        if play is not None:
            options = ui_app.AppOptions(
                sim=True, play=play, play_every=play_every, data_root=self.root
            )
            factory, self._cleanup = ui_app.make_factory(options)
            self.sim = factory.sim  # type: ignore[attr-defined]
        else:
            from flopshot.runner.simulate import make_sim_setup

            self.sim = sim = make_sim_setup(seed=11) if setup is None else setup
            self._cleanup = sim.close

            def factory(params: Any, listeners: Any) -> Any:
                transport = TcpTransport("127.0.0.1", sim.server.port)
                return CaptureApp(
                    params,
                    transport,
                    sim.cameras,
                    listeners=listeners,
                    link_options={"reconnect_s": 0.2},
                    live_analysis=live,
                )

        self.ctl = self.sim.server.controller
        self.ctl.settings["lockout_ms"] = 100
        self.proxy = AppProxy(factory)
        self.prefs = Preferences(name="session-demo", players=["Player 1", "Player 2"], club="7i")
        self.prefs.player = "Player 1"
        self.window = MainWindow(
            self.proxy,
            self.prefs,
            store=self.store,
            data_root=self.root,
            offer_open_sessions=offer,
            log_dir=folder / "logs",
        )
        self.window.resize(*size)
        self.window.show()
        self.window.activateWindow()
        self.window.centralWidget().setFocus()
        stage.pump()

    def __enter__(self) -> App:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ---- the session

    def start(self, *, club: str = "7i", mode: str | None = None, ready: bool = True) -> None:
        from flopshot.core.app import SessionParams

        params = SessionParams(
            "session-demo",
            self.root,
            players=["Player 1", "Player 2"],
            club=club,
            ball="normal",
            player="Player 1",
            mode=mode,
        )
        if not self.window.start_with(params, self.prefs):
            raise SceneError("the session did not start")
        self.stage.wait(lambda: self.proxy.state != "starting", "the start of the session")
        if not self.proxy.running:
            raise SceneError(f"no session: {self.messages()[:3]}")
        if ready:
            self.wait_can_arm()

    def wait_can_arm(self) -> None:
        def can() -> bool:
            state = self.proxy.arm_state
            return state is not None and state.can_arm and state.state == "idle"

        self.stage.wait(can, "the app can arm")

    def messages(self) -> list[str]:
        return list(self.window.messages.entries())

    def key(self, key: Any, *, control: bool = False) -> None:
        """A key of the main window, as the user pushes it."""
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        self.window.activateWindow()
        self.window.centralWidget().setFocus()
        modifier = Qt.KeyboardModifier
        used = modifier.ControlModifier if control else modifier.NoModifier
        QTest.keyClick(self.window.centralWidget(), key, used)
        self.stage.pump(0.05)

    def arm(self) -> None:
        from PySide6.QtCore import Qt

        self.key(Qt.Key.Key_R)
        self.stage.wait(lambda: self.ctl.armed and self.proxy.arm_state.state == "armed", "the arm")

    def stop(self) -> None:
        from PySide6.QtCore import Qt

        self.key(Qt.Key.Key_Escape)
        self.stage.wait(lambda: not self.ctl.armed, "the stop")
        self.wait_can_arm()

    def shot_shown(self, number: int, *, data: bool = True) -> None:
        """Wait for a record in the window (``data``: also for its shot data)."""

        def shown() -> bool:
            if self.window.shown_number != number:
                return False
            entry = self.window.shot_data.get(number)
            return not data or (entry is not None and not entry.pending)

        self.stage.wait(shown, f"record {number}", 60.0)

    def tee_text(self) -> str:
        return self.window.tee_panel.state_text

    def watch_the_tee(self, zones: dict[str, Any], *, still_s: float = 1.0) -> None:
        from flopshot.core import commands as cmd
        from flopshot.teewatch.types import TeeWatchConfig

        self.proxy.command(cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones, still_s=still_s)))
        self.stage.wait(
            lambda: self.proxy.tee_event is not None and self.proxy.tee_event.enabled,
            "the tee watcher",
        )

    def grab(self, name: str, state: str) -> None:
        self.stage.grab(name, self.window, state)

    # ---- the end

    def close(self) -> None:
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QApplication, QDialog

        self.window.tee_page.discard()  # else the close asks about zones that are not saved
        for dialog in self.window.findChildren(QDialog):
            with contextlib.suppress(RuntimeError):
                dialog.close()
        self.proxy.wait_worker(30.0)
        self.stage.pump()
        if self.proxy.running:
            self.window.end_session()
            self.proxy.wait_worker(60.0)
            self.stage.pump()
        self.window.close_after_end = False
        self.window.close()
        QApplication.instance().removeEventFilter(self.window)  # type: ignore[union-attr]
        self.window.deleteLater()
        self.stage.pump()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self._cleanup()


# ------------------------------------------------------------------------ the start


@scene("connection")
def connection_scene(stage: Stage) -> None:
    from test_ui_connection_page import CAMERAS as DEVICES
    from test_ui_connection_page import COM5, COM7, STORED

    from flopshot.cameras.test_layer import SyntheticImages, TestCameraLayer
    from flopshot.ui.connection import CameraList
    from flopshot.ui.connection_page import ConnectionPage

    def layers(_selection: Any) -> dict[str, Any]:
        return {
            c: TestCameraLayer(SyntheticImages(blobs=[(420, y), (560, y), (700, y)], radius=14))
            for c, y in (("a", 380), ("b", 420))
        }

    def page(stored: Any, ports: list[Any], devices: list[Any]) -> Any:
        made = ConnectionPage(
            stored, ports=lambda: ports, cameras=lambda: CameraList(devices, ()), layers=layers
        )
        made.show()
        stage.wait(lambda: not made.searching, "the list of the cameras")
        return made

    def close(made: Any) -> None:
        made.release_cameras()
        made.deleteLater()

    first = page(None, [COM5, COM7], DEVICES)
    stage.grab("01-connection-first-start", first, "Connection page, first start")
    first.connect_button.click()
    stage.grab("02-connection-no-port", first, "Connection page, Connect without a port")
    close(first)
    live = page(replace(STORED, camera_mode="stream"), [COM5, COM7], DEVICES)
    live.live_check.click()
    stage.wait(lambda: all(v.has_image for v in live.views.values()), "the live images")
    stage.grab("03-connection-live-images", live, "Connection page, live images on")
    close(live)
    gone = page(STORED, [COM7], [])
    stage.grab("04-connection-devices-gone", gone, "Connection page, stored devices not there")
    close(gone)


# ------------------------------------------------------------------------ the shots


@scene("main-shots")
def main_shots_scene(stage: Stage) -> None:
    """Played synthetic shots: ready, PASS with shot data, the small screen, an older record."""
    from PySide6.QtCore import Qt

    source = synthetic_session(stage, "full-scene", 3)
    with App(stage, "shots", play=source, play_every=2.0) as app:
        app.grab("10-main-no-session", "Main window, no session")
        app.start(club="DR")
        app.grab("20-main-session-started", "Main window, session started, not armed")
        app.arm()
        app.grab("21-main-armed", "Main window, armed, tee watcher off")
        app.shot_shown(1, data=False)
        app.shot_shown(3)
        stage.pump(0.5)
        app.stop()
        app.grab("22-main-pass", "Main window, PASS with shot data")
        app.window.resize(*SMALL_SCREEN)
        app.grab("23-main-pass-1366x768", "Main window, PASS, small screen")
        app.window.resize(*SCREEN)
        app.window.show_record(1)
        app.grab("24-main-older-record", "Main window, an older record of the history")
        app.key(Qt.Key.Key_N)
        app.grab("25-main-note", "Main window, note field open (key N)")


@scene("main-menus")
def menus_scene(stage: Stage) -> None:
    """The four menus side by side, at the place where they open."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QColor, QPainter, QPixmap

    with App(stage, "menus") as app:
        app.start()
        bar = app.window.menuBar()
        menus = [action.menu() for action in bar.actions()]
        pictures = []
        for menu in menus:
            menu.popup(bar.mapToGlobal(QPoint(0, bar.height())))
            stage.pump(0.05)
            pictures.append((menu.title().replace("&", ""), menu.grab()))
            menu.close()
        width = sum(p.width() + 20 for _, p in pictures) + 20
        whole = QPixmap(width, max(p.height() for _, p in pictures) + 60)
        whole.fill(QColor("#30343c"))
        painter = QPainter(whole)
        painter.setPen(QColor("#e8e8e8"))
        painter.setFont(app.window.font())
        x = 20
        for title, picture in pictures:
            painter.drawText(x, 25, title)
            painter.drawPixmap(x, 40, picture)
            x += picture.width() + 20
        painter.end()
        stage.save("11-main-menus", whole, "The four menus of the main window, side by side")


@scene("session-dialog")
def session_dialog_scene(stage: Stage) -> None:
    from PySide6.QtWidgets import QApplication
    from test_ui_continue import crashed

    with App(stage, "dialog") as app:

        def show(dialog: Any) -> None:
            stage.grab("12-session-dialog", dialog, "Start a session")
            dialog.name_edit.setText("")
            dialog._on_ok()
            stage.grab("13-session-dialog-no-name", dialog, "Start a session, OK without a name")

        stage.modal(app.window.start_action.trigger, show)

    root = stage.folder("open-sessions")
    crashed(root, "driver-tests", 20, records=2, players=["Player 1"])
    crashed(root, "wedges", 21, records=1)
    with App(stage, "continue", offer=True, data_root=root) as app:

        def show_offer(dialog: Any) -> None:
            stage.wait(lambda: not dialog.offer.isHidden(), "the offer to continue")
            stage.pump(0.3)
            stage.grab(
                "14-session-dialog-continue", dialog, "Start a session, sessions with no end"
            )
            stage.modal(
                dialog.offer.end_button.click,
                lambda box: stage.grab("15-end-old-session-question", box, "End an old session"),
            )

        stage.modal(app.window.start_action.trigger, show_offer)
        assert QApplication.activeModalWidget() is None


@scene("main-faults")
def main_faults_scene(stage: Stage) -> None:
    """FAIL, missed shot, reasons that block the arm, the fault window, the lost link."""
    from PySide6.QtCore import Qt

    from flopshot.ui.page_frame import Page
    from flopshot.ui.setup_steps import StepKey

    with App(stage, "faults") as app:
        app.start()
        layer = app.sim.layers["b"]
        app.arm()
        app.ctl.inject_shot("radar")
        app.shot_shown(1, data=False)
        layer.trigger_drop = 1.0
        stage.wait(lambda: app.proxy.arm_state.state == "armed", "ready for the next shot")
        stage.pump(0.3)
        app.ctl.inject_shot("radar")
        app.shot_shown(2, data=False)
        stage.pump(0.5)
        app.grab("30-main-fail", "Main window, FAIL (no frame of camera B), armed")
        layer.trigger_drop = 0.0
        faults = app.sim.server.faults
        faults.rate_bytes_per_s = 60_000.0
        app.key(Qt.Key.Key_M)
        stage.pump(0.6)
        app.grab("31-main-missed-receiving", "Main window, key M, the data come")
        faults.rate_bytes_per_s = 0.0
        app.shot_shown(3, data=False)
        stage.pump(0.5)
        app.grab("32-main-missed", "Main window, record of a missed shot")
        app.stop()

        layer.unplug()
        stage.wait(lambda: any("Camera B is disc" in m for m in app.messages()), "camera B gone")
        app.key(Qt.Key.Key_R)
        stage.pump(0.4)
        app.grab("33-main-camera-disconnected", "Main window, camera B disconnected, after key R")
        app.stop()
        layer.plug()
        app.window.reconnect("b")
        app.wait_can_arm()

        app.window.show_step(StepKey.TEE_ZONES)
        app.window.tee_page.look_button.click()
        stage.wait(lambda: not app.proxy.arm_state.can_arm, "the block of the arm")
        app.key(Qt.Key.Key_R)
        stage.pump(0.4)
        app.grab("38-main-cannot-arm", "The page Tee zones has the cameras: key R is refused")
        app.window.show_page(Page.PLAY)
        app.wait_can_arm()

        app.arm()
        faults.silent = True
        stage.wait(lambda: not app.proxy.arm_state.can_arm, "the lost link", 40.0)
        stage.pump(0.3)
        app.grab("34-main-link-silent", "Main window, armed, then no answer of the controller")
        faults.silent = False
        stage.wait(lambda: app.proxy.arm_state.can_arm, "the link again", 40.0)
        app.stop()

        app.arm()
        app.ctl.inject_fault()
        stage.wait(lambda: app.window.fault_window is not None, "the fault window")
        stage.grab("40-fault-window", app.window.fault_window, "Fault window")
        app.window.fault_window.close()
        stage.pump(0.3)
        app.grab("41-main-fault", "Main window, fault of the controller after the fault window")

    with App(stage, "disconnected") as app:
        app.start()
        app.arm()
        app.sim.server.close()
        stage.wait(lambda: not app.proxy.arm_state.can_arm, "the lost link")
        stage.pump(0.6)
        app.grab("35-main-controller-disconnected", "Main window, controller disconnected")


@scene("main-tee")
def main_tee_scene(stage: Stage) -> None:
    """The states of the tee watcher with the synthetic tee scene."""
    from PySide6.QtCore import Qt

    from flopshot.runner.simulate import TEE_BALL, make_sim_setup
    from flopshot.teewatch.types import TeeZone

    setup = make_sim_setup(seed=11, tee_scene=True)
    with App(stage, "tee", setup=setup) as app:
        app.start()
        zones = {c: TeeZone(*TEE_BALL[c], 45.0) for c in ("a", "b")}
        for tee in setup.scenes.values():
            tee.remove()
        app.watch_the_tee(zones, still_s=2.0)
        app.arm()

        def shown(text: str) -> None:
            stage.wait(lambda: app.tee_text() == text, f"the tee state {text}")

        shown("NO BALL")
        stage.pump(0.4)
        app.grab("26-main-armed-no-ball", "Main window, armed, tee watcher on, no ball")
        for c, tee in setup.scenes.items():
            tee.place(*TEE_BALL[c])
        shown("KEEP STILL")
        app.grab("27-main-armed-keep-still", "Main window, armed, the ball is not still yet")
        shown("TEE READY")
        stage.pump(0.3)
        app.grab("28-main-armed-tee-ready", "Main window, armed, ball ready, gate open")
        app.stop()
        app.grab("29-main-tee-not-armed", "Main window, ball on the tee, not armed")
        for tee in setup.scenes.values():
            tee.flash_lights = False
        app.key(Qt.Key.Key_R)
        stage.wait(lambda: app.window.fault_window is not None, "the fault window")
        stage.pump(0.3)
        name = "43-fault-window-watch-flash"
        stage.grab(name, app.window.fault_window, "Fault window, watch flash not seen")
        app.window.fault_window.close()


@scene("reference")
def reference_scene(stage: Stage) -> None:
    """The capture mode: the panel of the reference values (key D) and its settings."""
    from PySide6.QtCore import Qt

    with App(stage, "reference") as app:
        app.start(mode="capture")
        app.arm()
        app.ctl.inject_shot("radar")
        app.shot_shown(1, data=False)
        stage.pump(0.5)
        app.stop()
        app.key(Qt.Key.Key_D)
        app.grab("36-main-reference-panel", "Main window, capture mode, reference panel (key D)")
        app.window.reference_settings_action.trigger()
        app.grab("37-reference-settings", "Page Settings, section Reference device")


@scene("settings")
def settings_scene(stage: Stage) -> None:
    """The page Settings: a changed value, a refused value, the bench arm."""
    from flopshot.ui.settings_catalog import SectionKey

    with App(stage, "settings") as app:
        page = app.window.settings_page
        app.window.settings_action.trigger()
        app.grab("50-settings-no-session", "Page Settings, no session")
        app.start()
        editors = page.controller.editors
        stage.wait(lambda: editors, "the settings of the controller")
        app.window.open_settings(SectionKey.FLASHES)
        stage.pump(0.3)
        app.grab("51-settings-controller", "Page Settings, the flashes")
        editors["flash_count"].widget.setValue(6)
        app.grab("52-settings-controller-changed", "Page Settings, value changed, not applied")
        page.discard()
        # A rule between two settings: the controller refuses the value.
        editors["flash_period_us"].widget.setValue(401)
        page.apply()
        problem = page.controller.rows["flash_period_us"].problem_label
        stage.wait(lambda: "Refused" in problem.text(), "the refusal")
        app.grab("53-settings-controller-refused", "Page Settings, value refused")
        page.discard()

        app.window.open_settings(SectionKey.CAMERAS)
        app.grab("54-settings-cameras", "Page Settings, the cameras")
        rotation = page.cameras.boxes["b"].rotation
        rotation.setCurrentIndex((rotation.currentIndex() + 1) % rotation.count())
        stage.pump(0.3)
        app.grab("55-settings-camera-rotation", "Page Settings, rotation of camera B changed")
        page.discard()
        app.window.open_settings(SectionKey.SESSION)
        app.grab("56-settings-session", "Page Settings, the session")
        app.window.open_settings(SectionKey.TEE)
        page.tee_box.enabled.setChecked(True)
        page.apply()
        stage.pump(0.4)
        app.grab("57-settings-tee-no-zones", "Page Settings, tee watcher on without zones")
        page.discard()
        app.window.open_settings(SectionKey.BENCH)
        app.grab("58-settings-strobe", "Page Settings, the first power of the strobe")
        stage.modal_grab("59-bench-arm-question", page.bench.bench_button.click, "Bench question")


@scene("profiles")
def profiles_scene(stage: Stage) -> None:
    """The window of the unit profiles: without a profile, and at the start of a session."""
    from flopshot.sim import settings as sim_settings
    from flopshot.ui import profiles

    with App(stage, "profiles") as app:
        app.start()
        app.window.profile_action.trigger()
        window = app.window.profiles.window
        stage.pump(0.5)
        stage.grab("63-profile-none", window, "Unit profile, no stored profile")
        window.close()
    with App(stage, "profile-differs") as app:
        values = {**sim_settings.default_settings(), "flash_count": 6, "lockout_ms": 700}
        cameras = {"a": {"gain": 3}, "b": {"gain": 0}}
        profiles.save_profile(app.store, profiles.UnitProfile("Unit 1", values, cameras))
        profiles.set_active(app.store, "Unit 1")
        app.start()
        stage.wait(lambda: app.window.profiles.window is not None, "the profile window")
        window = app.window.profiles.window
        stage.pump(0.8)
        stage.grab("64-profile-differences", window, "Unit profile, differences at the start")
        stage.modal_grab("65-profile-apply", window.apply_button.click, "Unit profile, Apply")


@scene("firmware")
def firmware_scene(stage: Stage) -> None:
    """The section Firmware. The controller is a fake (no port is opened, no update starts)."""
    import test_ui_firmware as fw
    from firmware_images import ImageSpec
    from ui_rig import UiRig

    folder = stage.folder("firmware")
    rig = UiRig(folder)
    try:
        rig.window.firmware.port_lookup = lambda _port: None
        fw.connect(rig)
        tab = fw.open_tab(rig)
        window = rig.window
        stage.grab("66-settings-firmware", window, "Page Settings, Firmware, no file")
        other = folder / "other.bin"
        other.write_bytes(fw.merged_image(ImageSpec(project="other")))
        fw.select(rig, other)
        stage.grab("67-settings-firmware-refused", window, "Settings, Firmware, file refused")
        fw.select(rig, fw.write_file(folder))
        stage.grab("68-settings-firmware-file", window, "Settings, Firmware, good file")
        if tab.update_button.isEnabled():
            stage.modal_grab("69-firmware-question", tab.ask_update, "Firmware update question")
    finally:
        rig.close()


@scene("opengolfsim")
def opengolfsim_scene(stage: Stage) -> None:
    """The OpenGolfSim output with the simulated server of the tests (a free port of this
    computer, never the port of the real program)."""
    from ogs_server import SimOpenGolfSim

    from flopshot.core import commands as cmd
    from flopshot.ui import app as ui_app

    source = synthetic_session(stage, "full-scene", 3)
    with (
        SimOpenGolfSim() as server,
        App(stage, "opengolfsim", play=source, play_every=2.0) as app,
    ):
        app.start(club="DR", mode="opengolfsim")
        app.window.opengolfsim_action.trigger()
        window = app.window
        stage.pump(0.3)
        stage.grab("70-settings-opengolfsim-off", window, "Settings, OpenGolfSim, not connected")
        control = app.window.opengolfsim
        settings = replace(control.settings, host=server.host, port=server.port)
        texts: list[str] = []

        def answer(text: str) -> bool:
            # The real question box; the scene then answers Yes.
            from flopshot.ui.opengolfsim_played import ask_box

            texts.append(text)
            stage.modal_grab(
                "71-opengolfsim-played-question",
                lambda: ask_box(app.window, text),
                "Question before played shots go to OpenGolfSim",
            )
            return True

        question = ui_app.ask_before_played_shots(app.window, ask=answer)
        control.turn_on(settings)
        stage.wait(lambda: control.connected and texts, "the connection and the question")
        stage.pump(0.5)
        stage.grab("72-settings-opengolfsim-connected", window, "Settings, OpenGolfSim connected")
        app.arm()
        app.shot_shown(1)
        stage.wait(lambda: server.shots, "the shot in the simulated OpenGolfSim")
        app.stop()
        stage.pump(0.5)
        app.grab("74-main-opengolfsim-shot", "Main window, OpenGolfSim mode, after a shot")
        stage.modal_grab(
            "75-opengolfsim-again-question",
            app.window.ogs_again_action.trigger,
            "Send the last shot again",
        )
        app.proxy.command(cmd.SetOpenGolfSim(control.config(False)))
        question.deleteLater()


@scene("browser")
def browser_scene(stage: Stage) -> None:
    """The shot browser on a synthetic session, the export, the VLM question, the report."""
    from flopshot.ui.browser_window import find_browser

    source = synthetic_session(stage, "full-scene", 3)
    root = stage.folder("browser-data")
    shutil.copytree(source, root / source.name)
    with App(stage, "browser", data_root=root) as app:
        app.window.browser_action.trigger()
        window = find_browser(app.window)
        stage.wait(lambda: window.session_list.count() > 0, "the sessions")
        stage.pump(0.5)
        if not window.model.records:
            window.session_list.setCurrentRow(window.session_list.count() - 1)
        stage.wait(lambda: window.model.records, "the records")
        window.table.selectRow(0)
        stage.pump(1.5)
        for i in range(window.tabs.count()):
            title = window.tabs.tabText(i)
            window.tabs.setCurrentIndex(i)
            stage.pump(0.8)
            name = title.lower().replace(" ", "-")
            stage.grab(f"{80 + i}-browser-{name}", window, f"Shot browser, tab {title}")
        window.tabs.setCurrentIndex(0)
        window.side_tabs.setCurrentIndex(1)
        stage.pump(0.3)
        stage.grab("84-browser-reference", window, "Shot browser, side tab Reference")
        window.export_button.click()
        stage.pump(0.2)
        stage.grab("85-browser-export", window.export_dialog, "Shot browser, export")
        window.export_dialog.close()
        window.tabs.setCurrentIndex(1)
        stage.pump(0.5)
        stage.modal_grab(
            "86-vlm-dialog", window.label_panel.vlm_records_button.click, "Label with a VLM"
        )
        window.close()

        from flopshot.ui.problem_report import ProblemReportDialog

        app.window.problem_report_action.trigger()
        stage.pump(1.5)
        dialog = app.window.findChild(ProblemReportDialog)
        stage.grab("87-problem-report", dialog, "Save a problem report")
        dialog.close()


# ------------------------------------------------------------------------ the calibration


def fixture_source(stage: Stage) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    """A synthetic scene, the ball zones, and the pictures of the fixture at the place of its
    ball."""
    from flopshot.sim.play import load_source
    from flopshot.synth.replay import calibration_frames, replay_scene

    source = synthetic_session(stage, "full-scene", 3)
    truth = load_source(source).records[0].truth
    scene = replay_scene(truth)
    (frame,) = calibration_frames(scene)
    return scene, tee_zones(source), dict(frame.images)


@scene("calibration-warning")
def calibration_warning_scene(stage: Stage) -> None:
    """The bar of the main window: OpenGolfSim is on and there is no camera calibration."""
    from ogs_server import SimOpenGolfSim

    with SimOpenGolfSim() as server, App(stage, "warning", live=True) as app:
        app.start(mode="opengolfsim")
        control = app.window.opengolfsim
        control.turn_on(replace(control.settings, host=server.host, port=server.port))
        bar = app.window.calibration_warning_bar
        stage.wait(lambda: control.connected and bar.isVisible(), "the warning bar")
        stage.pump(0.3)
        app.grab("73-main-calibration-warning", "Main window, OpenGolfSim on, no calibration (bar)")


@scene("end-of-session")
def end_scene(stage: Stage) -> None:
    with App(stage, "end") as app:
        app.start()
        stage.modal_grab(
            "90-end-session-question", app.window.end_action.trigger, "Session, End the session"
        )
        stage.modal_grab("91-close-app-question", app.window.close, "Close the app in a session")
        app.window.end_session()
        stage.wait(lambda: app.proxy.state == "none", "the end of the session")
        stage.pump(0.3)
        app.grab("92-main-session-ended", "Main window, after the end of the session")


# ------------------------------------------------------------------------ the redesign


@scene("new-top-bar", BUILD_OUTPUT / "part-1")
def new_top_bar_scene(stage: Stage) -> None:
    """The hit state, the connections and the safety block (issue #554)."""
    from PySide6.QtCore import Qt

    from flopshot.runner.simulate import TEE_BALL, make_sim_setup
    from flopshot.teewatch.types import TeeZone
    from flopshot.ui.hit_state import HitKind
    from flopshot.ui.page_frame import Page
    from flopshot.ui.setup_steps import StepKey

    def kind(app: App, wanted: HitKind) -> None:
        stage.wait(lambda: app.window.top_bar.banner.state.kind is wanted, f"the state {wanted}")

    setup = make_sim_setup(seed=11, tee_scene=True)
    with App(stage, "top-bar", setup=setup, live=True) as app:
        app.grab("01-no-session", "No session")
        app.start()
        app.grab("02-session-started", "Session started, no calibration, not armed")
        app.arm()
        app.grab("03-armed-not-watched", "Armed, tee watcher off")
        app.stop()
        app.window.show_step(StepKey.TEE_ZONES)
        app.window.tee_page.look_button.click()
        stage.wait(lambda: not app.proxy.arm_state.can_arm, "the block of the arm")
        app.grab(
            "04-page-has-the-cameras", "The page Tee zones has the cameras: the app cannot arm"
        )
        app.window.show_page(Page.PLAY)
        app.wait_can_arm()
        for tee in setup.scenes.values():
            tee.remove()
        zones = {c: TeeZone(*TEE_BALL[c], 45.0) for c in ("a", "b")}
        app.watch_the_tee(zones, still_s=2.0)
        app.arm()

        def shown(text: str) -> None:
            stage.wait(lambda: app.tee_text() == text, f"the tee state {text}")

        shown("NO BALL")
        app.grab("05-no-ball", "Armed, no ball")
        for camera, tee in setup.scenes.items():
            tee.place(*TEE_BALL[camera])
        shown("KEEP STILL")
        app.grab("06-keep-still", "Armed, the ball is not still for the necessary time")
        kind(app, HitKind.READY)
        app.grab("07-tee-ready", "Armed, the ball gate is open")
        app.window.resize(*SMALL_SCREEN)
        app.grab("07-tee-ready-1366x768", "Armed, the ball gate is open, small screen")
        app.window.resize(*SCREEN)
        app.ctl.inject_shot("radar")
        kind(app, HitKind.SHOT)
        app.grab("08-shot", "A shot, the data come")
        app.shot_shown(1)
        stage.wait(lambda: app.proxy.arm_state.state == "armed", "the next arm")
        layer = app.sim.layers["b"]
        kind(app, HitKind.READY)
        layer.trigger_drop = 1.0  # only now: the watch frames need the camera
        app.ctl.inject_shot("radar")
        app.shot_shown(2)
        kind(app, HitKind.RESULT)
        app.grab("10-no-result", "A shot without a frame of camera B")
        layer.trigger_drop = 0.0
        app.key(Qt.Key.Key_M)
        app.shot_shown(3)
        kind(app, HitKind.RESULT)
        app.grab("11-missed", "A missed-shot record (key M)")
        app.stop()

    with App(stage, "top-bar-lost") as app:
        app.start()
        app.arm()
        app.sim.server.faults.silent = True
        stage.wait(lambda: app.window.top_bar.safety.lost_label.isVisible(), "the lost link", 40.0)
        app.grab("12-link-lost", "Armed, then no answer of the controller")
        app.window.resize(*SMALL_SCREEN)
        app.grab("12-link-lost-1366x768", "Armed, then no answer, small screen")
        app.sim.server.faults.silent = False

    with App(stage, "top-bar-fault") as app:
        app.start()
        app.arm()
        app.ctl.inject_fault()
        stage.wait(lambda: app.window.fault_window is not None, "the fault window")
        app.grab("13-fault", "A fault of the controller (behind the fault window)")
        app.window.fault_window.close()

    source = synthetic_session(stage, "full-scene", 3)
    with App(stage, "top-bar-values", play=source, play_every=2.0) as app:
        app.start(club="DR")
        app.arm()
        app.shot_shown(1)
        kind(app, HitKind.RESULT)
        app.grab("09-result", "A shot with values")


@scene("new-play-screen", BUILD_OUTPUT / "part-2")
def new_play_screen_scene(stage: Stage) -> None:
    """The shot data panel, the history table and the capture checks (issue #576)."""
    from PySide6.QtCore import Qt

    source = synthetic_session(stage, "full-driver", 3)
    with App(stage, "play-screen", play=source, play_every=6.0) as app:
        window = app.window
        app.start(club="DR")
        app.arm()
        app.grab("01-no-record", "Armed, no record yet")
        app.shot_shown(1)
        # The next shot is in work: the values of the last shot are dim. A slow link gives the time
        # for the screenshot.
        faults = app.sim.server.faults
        faults.rate_bytes_per_s = 150_000
        stage.wait(lambda: window.shot_panel.dimmed, "the next shot", 60.0)
        app.grab("02-shot-in-work", "The data of shot 2 come, the values of shot 1 are dim")
        faults.rate_bytes_per_s = 0.0
        app.shot_shown(2, data=False)
        if window.shot_panel.pending:  # the analysis can be faster than this script
            app.grab("03-analysis", "The record is complete, the analysis runs")
        app.shot_shown(3)
        app.stop()
        app.grab("04-values", "A result with values")
        app.window.resize(*SMALL_SCREEN)
        app.grab("04-values-1366x768", "A result with values, small screen")
        app.window.resize(*SCREEN)
        app.key(Qt.Key.Key_M)
        app.shot_shown(4)
        app.grab("08-missed", "A missed-shot record (key M)")
        window.history.click(3)
        app.grab("09-older-record", "Shot 1 is selected in the history table")

    scene_source = synthetic_session(stage, "full-scene", 3)
    with App(stage, "play-screen-estimated", play=scene_source, play_every=8.0) as app:
        app.start(club="DR")
        app.arm()
        app.shot_shown(1)
        app.stop()
        app.grab("05-estimated-and-missing", "Estimated values and missing values")

    # The test cameras make no picture of a ball: the analysis gives no value.
    with App(stage, "play-screen-fail", live=True) as app:
        app.start()
        app.arm()
        app.ctl.inject_shot("radar")
        app.shot_shown(1)
        app.grab("06-no-result", "All checks pass, but the analysis found no ball")
        stage.wait(lambda: app.proxy.arm_state.state == "armed", "the next arm")
        app.sim.layers["b"].trigger_drop = 1.0
        app.ctl.inject_shot("radar")
        app.shot_shown(2)
        app.grab("07-fail", "A shot without a frame of camera B")
        app.sim.layers["b"].trigger_drop = 0.0
        app.stop()

    with App(stage, "play-screen-reference", play=source, play_every=3.0) as app:
        app.start(club="DR", mode="capture")
        app.arm()
        app.shot_shown(3)
        app.stop()
        app.key(Qt.Key.Key_D)
        app.grab("10-reference-panel", "Capture mode, the reference panel is open (key D)")
        app.window.resize(*SMALL_SCREEN)
        app.grab("10-reference-panel-1366x768", "Capture mode, reference panel, small screen")


@scene("new-tee-panel", BUILD_OUTPUT / "part-3")
def new_tee_panel_scene(stage: Stage) -> None:
    """The tee panel, a trigger that the closed gate blocks, and a problem of the tee watcher
    (issue #588)."""
    from PySide6.QtCore import Qt

    from flopshot.runner.simulate import TEE_BALL, make_sim_setup
    from flopshot.teewatch.types import TeeZone

    setup = make_sim_setup(seed=11, tee_scene=True)
    with App(stage, "tee-panel", setup=setup, live=True) as app:
        window, scenes = app.window, setup.scenes

        def shown(text: str) -> None:
            stage.wait(lambda: app.tee_text() == text, f"the tee state {text}", 30.0)

        def both(name: str, text: str) -> None:
            """The large screen, then the small one."""
            app.grab(name, text)
            window.resize(*SMALL_SCREEN)
            stage.pump(0.3)
            app.grab(f"{name}-1366x768", f"{text}, small screen")
            window.resize(*SCREEN)
            stage.pump(0.3)

        def place(dx: float = 0.0, dy: float = 0.0) -> None:
            for c, tee in scenes.items():
                x, y = TEE_BALL[c]
                tee.place(x + dx, y + dy)

        app.start()
        app.arm()
        app.grab("04-tee-not-watched", "Armed, the tee watcher is off")
        app.stop()
        zones = {c: TeeZone(*TEE_BALL[c], 45.0) for c in ("a", "b")}
        app.watch_the_tee({})
        app.arm()
        stage.wait(lambda: "zone" in app.proxy.tee_event.reason, "the missing tee zone")
        app.grab("05-no-tee-zone", "Armed, no camera has a tee zone")
        app.stop()
        for tee in scenes.values():
            tee.remove()
        app.watch_the_tee(zones, still_s=2.5)
        app.arm()
        shown("NO BALL")
        stage.pump(0.4)
        app.grab("02-no-ball", "Armed, no ball on the tee")
        place(27.0, -16.0)
        shown("KEEP STILL")
        stage.pump(0.3)
        app.grab("03-keep-still", "The ball is in the zone and not still: no arrow")
        place(3.0, -2.0)
        shown("TEE READY")
        stage.pump(0.3)
        both("01-tee-ready", "The ball is still and the ball gate is open")
        stage.wait(lambda: window.tee_panel.held, "the ball of the opening")
        both("09-tee-ready-later", "The same, some seconds after the ball gate opened")
        app.ctl.inject_shot("radar")
        for tee in scenes.values():
            tee.remove()
        app.shot_shown(1)
        # The result of the shot before keeps its time.
        stage.wait(lambda: window.top_bar.banner.state.word == "NOT READY", "the end of a result")
        shown("NO BALL")
        app.ctl.inject_shot("radar")  # the gate is closed: the controller blocks it
        stage.wait(lambda: window.blocked_hit is not None, "the blocked trigger")
        both("06-hit-heard-no-record", "A hit while the ball gate is closed")
        app.key(Qt.Key.Key_M)
        app.shot_shown(2)
        app.grab("07-missed-record", "Key M after it: the record takes the place of the row")
        app.stop()
        for tee in scenes.values():
            tee.flash_lights = False
        app.key(Qt.Key.Key_R)
        stage.wait(lambda: bool(window.tee_problem), "the problem of the tee watcher")
        app.wait_can_arm()
        stage.wait(lambda: window.top_bar.banner.state.word == "NOT READY", "the hit state")
        stage.pump(0.3)
        app.grab("08-tee-watcher-problem", "The strobe did not light the watch frames: no fault")


@scene("new-setup-page", BUILD_OUTPUT / "part-4")
def new_setup_page_scene(stage: Stage) -> None:
    """The page Setup, the short start of a session, and the state after the end of a session (issue
    #593)."""
    import numpy as np
    from test_calibration_calframes_e2e import SHUTTERS
    from test_calibration_integration import _write_test_fixture
    from test_ui_continue import crashed

    from flopshot.calibration.store import save_camera_calibration
    from flopshot.core import commands as cmd
    from flopshot.runner.simulate import TEE_BALL, make_sim_setup
    from flopshot.synth.calibration import synthetic_camera_calibration
    from flopshot.synth.camcal import exact_result
    from flopshot.teewatch.types import TeeWatchConfig, TeeZone
    from flopshot.ui.page_frame import Page
    from flopshot.ui.setup_steps import StepKey, StepState

    def both(app: App, name: str, text: str) -> None:
        """The large screen, then the small one."""
        app.grab(name, text)
        app.window.resize(*SMALL_SCREEN)
        stage.pump(0.4)
        app.grab(f"{name}-1366x768", f"{text}, small screen")
        app.window.resize(*SCREEN)
        stage.pump(0.4)

    def state(app: App, key: StepKey) -> StepState:
        return app.window.setup_page.steps[list(StepKey).index(key)].state

    def wait_for(app: App, key: StepKey, wanted: StepState) -> None:
        stage.wait(lambda: state(app, key) is wanted, f"the step {key.value} is {wanted.value}")
        stage.pump(0.3)

    # The first start: no zone, no calibration. Then a camera that is not connected.
    with App(stage, "setup-first", setup=make_sim_setup(seed=11, tee_scene=True)) as app:
        app.window.show_page(Page.SETUP)
        app.grab("01-no-session", "The page Setup, no session")
        app.start()
        wait_for(app, StepKey.TEE_ZONES, StepState.TO_DO)
        both(app, "02-steps-to-do", "The first session: four necessary steps to do")
        app.window.on_banner_action("calibration")
        stage.pump(0.3)
        app.grab("03-step-marked", "After the button of the hit state: the step is marked")
        app.window.show_page(Page.PLAY)
        app.window.show_page(Page.SETUP)
        layer = app.sim.layers["b"]
        layer.unplug()
        wait_for(app, StepKey.CONNECTION, StepState.PROBLEM)
        app.grab("04-problem", "Camera B is not connected")
        layer.plug()

    # The next session: the core gets the kept values (issue #555).
    zones = {c: TeeZone(*TEE_BALL[c], 120.0) for c in ("a", "b")}
    sizes = {c: (1280, 800) for c in ("a", "b")}
    kept = cmd.SetTeeWatch(
        True, TeeWatchConfig(zones=zones, rotations={"a": 0, "b": 0}, image_sizes=sizes)
    )
    with App(stage, "setup-kept", setup=make_sim_setup(seed=11, tee_scene=True)) as app:
        make = app.proxy._factory
        app.proxy._factory = lambda params, listeners: make(  # type: ignore[method-assign]
            replace(params, tee_watch=kept, arm_time_s=90), listeners
        )
        app.window.show_page(Page.SETUP)
        app.start()
        wait_for(app, StepKey.TEE_WATCHER, StepState.DONE)
        app.grab("05-kept-zones", "The tee zones of the last session: the user must check them")

    # All the necessary steps are done. Stream mode: the page shows the frames with a flash.
    scene_, ball_zones, images = fixture_source(stage)
    setup = make_sim_setup(seed=13, stream=SHUTTERS, calibration_images=images, proto=9)
    root = stage.folder("setup-data")
    store = root / "calibrations"
    camera = synthetic_camera_calibration(scene_.rig, calibration_id="cam-demo")
    save_camera_calibration(exact_result(camera), store, active=True)
    _write_test_fixture(store)
    with App(stage, "setup-done", setup=setup, data_root=root) as app:
        window = app.window
        window.show_page(Page.SETUP)
        app.start()
        app.watch_the_tee(ball_zones)
        for c, item in setup.stream_scenes.items():
            item.watch = (images[c] * 0.7).astype(np.uint8)
        app.proxy.command(
            cmd.RunSessionCalibration(frames_a=(images["a"],), frames_b=(images["b"],))
        )
        stage.wait(
            lambda: window.top_bar.cal_status.session_calibration_id is not None, "the result"
        )
        app.proxy.command(cmd.SetSessionCalibrationState(False))
        wait_for(app, StepKey.SESSION_CALIBRATION, StepState.DONE)
        app.grab("06-steps-done", "All the necessary steps are done, the strobe is not armed")
        app.arm()
        pictures = window.setup_page.pictures.views.values()
        stage.wait(lambda: all(v.shows_picture for v in pictures), "the pictures of the cameras")
        both(app, "07-armed", "The strobe is armed: the pictures of the watch flashes")
        app.stop()

    source = synthetic_session(stage, "full-driver", 3)
    with App(stage, "setup-play", play=source, play_every=3.0) as app:
        app.start(club="DR")
        app.arm()
        app.shot_shown(3)
        app.stop()
        both(app, "08-page-play", "The page Play with the tab bar")
        app.window.end_session()
        stage.wait(lambda: app.proxy.state == "none", "the end of the session")
        stage.pump(0.3)
        both(app, "09-session-ended", "The page Play after the end of the session")
        app.window.show_page(Page.PLAY)

        def show(dialog: Any) -> None:
            stage.pump(0.3)
            stage.grab("10-start-dialog", dialog, "The short start of a session")
            dialog.name_edit.setText("")
            dialog._on_ok()
            stage.pump(0.3)
            stage.grab("11-start-dialog-error", dialog, "The problem shows at its field")
            dialog.name_edit.setText("session-demo")
            dialog.more_button.click()
            stage.pump(0.3)
            stage.grab("12-start-dialog-more", dialog, "The same window with More open")

        stage.modal(app.window.start_action.trigger, show)

    old = stage.folder("setup-open-sessions")
    crashed(old, "driver-tests", 20, records=2, players=["Player 1"])
    with App(stage, "setup-continue", offer=True, data_root=old) as app:

        def show_offer(dialog: Any) -> None:
            stage.wait(lambda: not dialog.offer.isHidden(), "the offer to continue")
            stage.pump(0.3)
            stage.grab("13-start-dialog-continue", dialog, "A session with no end: the offer")

        stage.modal(app.window.start_action.trigger, show_offer)


@scene("new-settings-page", BUILD_OUTPUT / "part-5")
def new_settings_page_scene(stage: Stage) -> None:
    """The page Settings (issue #599): each section, the pending changes, the question at the way
    out of the page, a refusal, and the page while the strobe is armed."""
    from flopshot.ui.page_frame import Page
    from flopshot.ui.settings_catalog import SectionKey

    with App(stage, "settings-page") as app:
        window = app.window
        page = window.settings_page

        def small(name: str, text: str) -> None:
            window.resize(*SMALL_SCREEN)
            stage.pump(0.4)
            app.grab(f"{name}-1366x768", f"{text}, small screen")
            window.resize(*SCREEN)
            stage.pump(0.4)

        def show(section: SectionKey) -> None:
            window.open_settings(section)
            stage.pump(0.3)

        show(SectionKey.TRIGGER)
        app.grab("01-no-session", "No session: what the user can change and what not")
        app.start(club="DR")
        editors = page.controller.editors
        stage.wait(lambda: editors, "the settings of the controller")
        for number, section in enumerate(SectionKey, start=2):
            show(section)
            app.grab(f"{number:02d}-{section.name.lower()}", f"Section {section.value}")
        for section in (SectionKey.TRIGGER, SectionKey.CAMERAS):
            show(section)
            small(f"12-{section.name.lower()}", f"Section {section.value}")
        show(SectionKey.FLASHES)
        page.views[SectionKey.FLASHES].more.set_open(True)
        stage.pump(0.2)
        app.grab("13-more-open", "The section of the flashes with More open")
        page.views[SectionKey.FLASHES].more.set_open(False)

        editors["flash_count"].widget.setValue(5)
        editors["flash_period_us"].widget.setValue(401)
        page.arm_time.arm_time.setValue(200)
        app.grab("14-pending", "Three changes that wait for Apply")
        small("14-pending", "Three changes that wait for Apply")
        window.show_page(Page.PLAY)
        stage.pump(0.3)
        app.grab("15-question", "The question when the user leaves the page")
        small("15-question", "The question when the user leaves the page")
        page.stay()
        page.apply()
        problem = page.controller.rows["flash_period_us"].problem_label
        stage.wait(lambda: "Refused" in problem.text(), "the refusal")
        stage.pump(0.3)
        app.grab("16-refused", "The controller refused one of the changes")
        window.show_page(Page.SETUP)  # nothing else than the question
        page.question.apply_button.click()
        stage.wait(lambda: page.question.apply_button.isEnabled(), "the answers")
        stage.pump(0.3)
        app.grab("18-not-continued", "Apply in the question, and the controller refused the change")
        page.discard()
        page.stay()

        show(SectionKey.CAMERAS)
        box = page.cameras.boxes["b"]
        app.sim.layers["b"].unplug()
        stage.wait(lambda: not box.connected, "the lost camera")
        box.editors["gain"].setValue(box.editors["gain"].value() + 3)
        page.apply()
        stage.wait(lambda: "Waits for" in box.rows["gain"].note_label.text(), "the note")
        stage.pump(0.3)
        app.grab("19-waits-for-the-camera", "A control that waits for its camera")
        app.sim.layers["b"].plug()
        stage.wait(lambda: box.connected, "camera B")

        app.arm()
        show(SectionKey.TRIGGER)
        page.views[SectionKey.TRIGGER].more.set_open(True)
        editors["radar_threshold"].widget.setValue(7.5)
        editors["radar_max_hz"].widget.setValue(editors["radar_max_hz"].value() - 100)
        stage.pump(0.3)
        app.grab("17-armed", "The strobe is armed: one change is possible, one is not")
        small("17-armed", "The strobe is armed: one change is possible, one is not")
        page.discard()
        app.stop()


@scene("new-connection-cameras", BUILD_OUTPUT / "part-6")
def new_connection_cameras_scene(stage: Stage) -> None:
    """The steps Connection and Camera pictures as pages (issue #613)."""
    import numpy as np
    from test_calibration_calframes_e2e import SHUTTERS
    from test_calibration_integration import _write_test_fixture

    from flopshot.calibration.store import save_camera_calibration
    from flopshot.core import commands as cmd
    from flopshot.runner.simulate import make_sim_setup
    from flopshot.synth.calibration import synthetic_camera_calibration
    from flopshot.synth.camcal import exact_result
    from flopshot.ui.setup_steps import StepKey

    def both(app: App, name: str, text: str) -> None:
        """The large screen, then the small one."""
        app.grab(name, text)
        app.window.resize(*SMALL_SCREEN)
        stage.pump(0.4)
        app.grab(f"{name}-1366x768", f"{text}, small screen")
        app.window.resize(*SCREEN)
        stage.pump(0.4)

    def light(app: App, state: str) -> None:
        stage.wait(
            lambda: getattr(app.window.setup_light.event, "state", "") == state, f"light {state}"
        )
        stage.pump(0.3)

    # No tee zone and no calibration, trigger mode, as at the first start.
    with App(stage, "steps-first", setup=make_sim_setup(seed=11, tee_scene=True)) as app:
        window = app.window
        window.show_step(StepKey.CONNECTION)
        stage.pump(0.3)
        app.grab("01-connection-no-session", "The step Connection, no session")
        app.start()
        stage.pump(0.3)
        both(app, "02-connection", "The controller and the cameras are connected")
        app.sim.layers["b"].unplug()
        cards = window.connection_page.cards
        stage.wait(lambda: cards["b"].connect_button.isVisible(), "the lost camera")
        stage.pump(0.3)
        both(app, "03-camera-lost", "Camera B is not connected")
        app.sim.layers["b"].plug()
        stage.wait(lambda: not cards["b"].connect_button.isVisible(), "camera B")
        app.sim.server.close()
        stage.wait(lambda: cards["controller"].connect_button.isVisible(), "the lost controller")
        stage.pump(0.3)
        both(app, "04-controller-lost", "The controller is not connected")

    with App(stage, "steps-light", setup=make_sim_setup(seed=11, tee_scene=True)) as app:
        window = app.window
        page = window.camera_page
        app.start()
        window.show_step(StepKey.PICTURES)
        stage.pump(0.5)
        both(app, "05-no-picture", "Camera pictures before the light: what the button does")
        page.ask_button.click()
        light(app, "waiting")
        app.grab("06-light-push-r", "The light is prepared: the user pushes R")
        app.arm()
        light(app, "on")
        views = page.pictures.views.values()
        stage.wait(lambda: all(v.shows_picture for v in views), "the pictures")
        both(app, "07-light-on", "The strobe flashes only for the pictures")
        page.values["a"].rotation.setCurrentIndex(1)
        page.values["a"].exposure.setValue(page.values["a"].exposure.value() + 1)
        stage.pump(0.3)
        both(app, "08-rotation-armed", "While the strobe is armed: the rotation is not possible")
        app.key(_escape())
        stage.wait(lambda: not app.ctl.armed, "the stop")
        light(app, "off")
        page.bar.apply_button.click()
        problem = page.values["a"].rotation_row.problem_label
        stage.wait(lambda: "Not changed" in problem.text(), "the refusal")
        stage.pump(0.3)
        app.grab("09-refused", "Directly after the stop: the app refuses the rotation")

    # A tee zone and the two calibrations: the warning before a change of the rotation.
    scene_, ball_zones, images = fixture_source(stage)
    setup = make_sim_setup(seed=13, stream=SHUTTERS, calibration_images=images, proto=9)
    root = stage.folder("steps-data")
    store = root / "calibrations"
    camera = synthetic_camera_calibration(scene_.rig, calibration_id="cam-demo")
    save_camera_calibration(exact_result(camera), store, active=True)
    _write_test_fixture(store)
    with App(stage, "steps-rotation", setup=setup, data_root=root) as app:
        window = app.window
        app.start()
        app.watch_the_tee(ball_zones)
        for c, item in setup.stream_scenes.items():
            item.watch = (images[c] * 0.7).astype(np.uint8)
        app.proxy.command(
            cmd.RunSessionCalibration(frames_a=(images["a"],), frames_b=(images["b"],))
        )
        stage.wait(
            lambda: window.top_bar.cal_status.session_calibration_id is not None, "the result"
        )
        app.proxy.command(cmd.SetSessionCalibrationState(False))
        app.wait_can_arm()
        window.show_step(StepKey.PICTURES)
        page = window.camera_page
        page.values["a"].rotation.setCurrentIndex(1)
        stage.pump(0.4)
        both(app, "10-rotation-warning", "What the new rotation makes necessary again")
        page.bar.apply_button.click()
        box = page.values["a"].box
        stage.wait(lambda: box.rotation_in_use() == 180, "the rotation")
        stage.pump(0.4)
        app.grab("11-rotation-changed", "Camera A is turned: the two rotations differ")


@scene("new-tee-zones", BUILD_OUTPUT / "part-7")
def new_tee_zones_scene(stage: Stage) -> None:
    """The step Tee zones as a page (issue #623). The pictures are from the synthetic tee scene."""
    from flopshot.core import commands as cmd
    from flopshot.runner.simulate import TEE_BALL, make_sim_setup
    from flopshot.teewatch.types import TeeWatchConfig, TeeZone
    from flopshot.ui.page_frame import Page
    from flopshot.ui.setup_steps import StepKey

    def both(app: App, name: str, text: str) -> None:
        """The large screen, then the small one."""
        app.grab(name, text)
        app.window.resize(*SMALL_SCREEN)
        stage.pump(0.5)
        app.grab(f"{name}-1366x768", f"{text}, small screen")
        app.window.resize(*SCREEN)
        stage.pump(0.4)

    def light_on(app: App) -> None:
        page = app.window.tee_page
        page.ask_button.click()
        stage.wait(
            lambda: getattr(app.window.setup_light.event, "state", "") == "waiting",
            "the light waits",
        )
        app.arm()
        stage.wait(lambda: app.window.setup_light.on, "the light")
        stage.wait(lambda: all(v.shows_picture for v in page.views.values()), "the pictures")

    def balls(app: App) -> None:
        views = app.window.tee_page.views.values()
        stage.wait(
            lambda: all(v.tee_view is not None and v.tee_view.ball is not None for v in views),
            "the balls",
        )
        stage.pump(1.0)

    # The first start: no zone. The light, the zones, the question, Save.
    with App(stage, "tee-first", setup=make_sim_setup(seed=11, tee_scene=True)) as app:
        window, page = app.window, app.window.tee_page
        window.show_step(StepKey.TEE_ZONES)
        app.grab("01-no-session", "The step Tee zones, no session")
        app.start()
        stage.pump(0.5)
        both(app, "02-no-zone-no-light", "No zone and no light: the page sent nothing")
        page.ask_button.click()
        stage.wait(
            lambda: getattr(app.window.setup_light.event, "state", "") == "waiting",
            "the light waits",
        )
        stage.pump(0.3)
        app.grab("03-light-push-r", "The light is prepared: the user pushes R")
        app.arm()
        stage.wait(lambda: window.setup_light.on, "the light")
        stage.wait(lambda: all(v.shows_picture for v in page.views.values()), "the pictures")
        for camera, view in page.views.items():
            view.zone_drawn(camera, TeeZone(*TEE_BALL[camera], 60.0))
        balls(app)
        both(app, "04-zones-not-saved", "The light is on, the zones are drawn, not saved")
        page.save_button.click()
        stage.wait(lambda: page.zones_saved, "the answer of the core")
        balls(app)
        both(app, "05-light-on-saved", "The light is on, the zones are saved, the balls are found")
        page.zone_rows["a"].spins["r"].setValue(75.0)
        window.show_page(Page.PLAY)
        stage.wait(lambda: not app.ctl.armed, "the light ends")
        stage.pump(0.5)
        both(app, "06-question", "To leave with a zone that is not saved: the light ended at once")
        page.stay()
        app.wait_can_arm()
        send = app.proxy.command
        app.proxy.command = lambda command: True  # type: ignore[method-assign]
        page.save_button.click()
        stage.wait(lambda: bool(page._problem), "the time limit of the answer")
        app.proxy.command = send  # type: ignore[method-assign]
        both(app, "07-save-no-answer", "Save without an answer (made for the picture)")
        page.discard()
        app.arm()
        page.zone_rows["b"].spins["r"].setValue(70.0)
        stage.pump(0.5)
        both(app, "08-armed", "The strobe is armed: what Save does to this arm")

    # The next session: the core gets the kept zones (issue #555).
    zones = {c: TeeZone(*TEE_BALL[c], 60.0) for c in ("a", "b")}
    sizes = {c: (1280, 800) for c in ("a", "b")}
    kept = cmd.SetTeeWatch(
        True, TeeWatchConfig(zones=zones, rotations={"a": 0, "b": 0}, image_sizes=sizes)
    )
    with App(stage, "tee-kept", setup=make_sim_setup(seed=11, tee_scene=True)) as app:
        make = app.proxy._factory
        app.proxy._factory = lambda params, listeners: make(  # type: ignore[method-assign]
            replace(params, tee_watch=kept), listeners
        )
        app.start()
        window, page = app.window, app.window.tee_page
        window.show_step(StepKey.TEE_ZONES)
        stage.pump(0.5)
        both(app, "09-kept-no-light", "Zones of the last session: a picture is necessary")
        light_on(app)
        balls(app)
        both(app, "10-kept-to-check", "Zones of the last session: the user checks the circles")
        page.correct_button.click()
        stage.wait(lambda: page.zones_saved, "the answer of the core")
        balls(app)
        app.grab("11-kept-checked", "After the button: The zones are correct")


@scene("new-focus", BUILD_OUTPUT / "part-8")
def new_focus_scene(stage: Stage) -> None:
    """The step Focus of the lenses as a page (issue #630). Synthetic pictures of the board: a
    blurred one shows a lens that is not in focus."""
    import cv2
    import numpy as np
    from test_calibration_calframes_e2e import SHUTTERS

    from flopshot.calibration.board import DEFAULT_BOARD, write_board
    from flopshot.runner.simulate import make_sim_setup
    from flopshot.synth.camcal import FastBoardRenderer, board_poses, calibration_rig
    from flopshot.ui.board_settings import BoardValues, save_board_values
    from flopshot.ui.setup_steps import StepKey

    def both(app: App, name: str, text: str) -> None:
        """The large screen, then the small one."""
        app.grab(name, text)
        app.window.resize(*SMALL_SCREEN)
        stage.pump(0.5)
        app.grab(f"{name}-1366x768", f"{text}, small screen")
        app.window.resize(*SCREEN)
        stage.pump(0.4)

    renderer = FastBoardRenderer(calibration_rig())
    (images,) = (found for _, found in renderer.pictures(board_poses(1, seed=3), seed=1))
    setup = make_sim_setup(seed=13, stream=SHUTTERS, calibration_images=images, proto=9)
    scenes = setup.stream_scenes

    def lens(blur: dict[str, float]) -> None:
        for c, item in scenes.items():
            image = images[c]
            if blur[c]:
                image = cv2.GaussianBlur(image, (0, 0), blur[c])
            item.watch = (image * 0.3).astype(np.uint8)

    lens({"a": 0.0, "b": 0.0})
    folder = stage.folder("focus-board")
    write_board(DEFAULT_BOARD, folder)
    with App(stage, "focus", setup=setup) as app:
        window = app.window
        page, step = window.focus_page, window.focus_step
        word = page.card.word_label

        def begin() -> None:
            stage.wait(page.start_button.isEnabled, "the button")
            page.start_button.click()

        def values() -> None:
            stage.wait(lambda: word.text() == "on", "the light")
            stage.wait(
                lambda: all(p.picture.isVisible() for p in page.panels.values()), "the values"
            )

        window.show_step(StepKey.FOCUS)
        both(app, "01-no-session", "The step Focus, no session and no board")
        app.start()
        save_board_values(window.store, BoardValues(str(folder / "board.json"), 18.02, 13.01))
        stage.pump(0.5)
        both(app, "02-before-the-start", "Before the click: the warning and the button that arms")

        # The light waits: the controller does not answer the arm command yet.
        server, real = setup.server, setup.server._on_line
        held: list[str] = []

        def hold(line: str) -> None:
            if line.split(" ", 1)[-1].startswith("ready"):
                held.append(line)
            else:
                real(line)

        server._on_line = hold
        begin()
        stage.wait(lambda: bool(held), "the arm command")
        stage.pump(0.2)
        app.grab("03-waiting", "After the click: the light is not on yet")
        server._on_line = real
        for line in held:
            real(line)
        values()
        stage.pump(1.5)
        both(app, "04-light-on", "The light is on, the board is found")
        lens({"a": 1.2, "b": 0.0})
        stage.pump(2.0)
        both(app, "05-worse", "The lens of camera A was turned past its best value")

        scenes["b"].watch = np.zeros_like(images["b"])
        stage.wait(lambda: page.panels["b"].reason.text().startswith("No light"), "the dark one")
        stage.pump(0.3)
        both(app, "06-dark-picture", "Camera B gives a dark picture, with its reason")
        app.key(_escape())
        stage.wait(lambda: not app.ctl.armed and step.state == "idle", "the end")
        stage.pump(0.5)
        both(app, "07-light-ended", "Stop ended the light: R arms for a shot again")

        lens({"a": 0.0, "b": 0.0})
        begin()
        values()
        app.key(_escape())
        begin()  # directly after Stop: the core refuses it
        stage.wait(lambda: word.text() == "refused", "the refusal")
        stage.wait(lambda: step.state == "idle", "the end of the refused step")
        both(app, "08-refused", "The core refuses the start, with its reason")
        stage.pump(1.2)
        begin()
        values()
        page.done_button.click()
        stage.wait(lambda: step.state == "idle" and not app.ctl.armed, "the end")
        stage.pump(0.5)
        app.grab("09-focus-is-set", "After the button: The focus is set")
        window.show_page(window.page.SETUP)
        stage.pump(0.4)
        app.grab("10-row-done", "The row of the page Setup")


@scene("new-camera-calibration", BUILD_OUTPUT / "part-9")
def new_camera_calibration_scene(stage: Stage) -> None:
    """The step Camera calibration as a page (issue #637). The test cameras in stream mode show
    synthetic pictures of the board, one for each pose."""
    import numpy as np
    from test_calibration_calframes_e2e import SHUTTERS

    from flopshot.calibration.board import DEFAULT_BOARD, write_board
    from flopshot.runner.simulate import make_sim_setup
    from flopshot.synth.camcal import FastBoardRenderer, board_poses, calibration_rig
    from flopshot.ui.setup_steps import StepKey

    def both(app: App, name: str, text: str) -> None:
        """The large screen, then the small one."""
        app.grab(name, text)
        app.window.resize(*SMALL_SCREEN)
        stage.pump(0.4)
        app.grab(f"{name}-1366x768", f"{text}, small screen")
        app.window.resize(*SCREEN)
        stage.pump(0.4)

    renderer = FastBoardRenderer(calibration_rig())
    pictures = [images for _, images in renderer.pictures(board_poses(18, seed=3), seed=1)]
    setup = make_sim_setup(seed=13, stream=SHUTTERS, calibration_images=pictures[0], proto=9)
    scenes = setup.stream_scenes
    for c, item in scenes.items():
        item.watch = (pictures[0][c] * 0.3).astype(np.uint8)
    folder = stage.folder("new-board")
    write_board(DEFAULT_BOARD, folder)
    with App(stage, "camera-calibration", setup=setup) as app:
        window = app.window
        page, step = window.calibration_page, window.board_step
        values = page.values
        events: list[Any] = []
        app.proxy.events.board_capture.connect(events.append)
        window.show_step(StepKey.CAMERA_CALIBRATION)
        both(app, "01-no-session", "The step Camera calibration, no session and no board")
        app.start()
        values.board_edit.setText(str(folder / "board.json"))
        values.commit()
        values.square_spin.setValue(18.02)
        values.marker_spin.setValue(13.01)
        values.commit()
        values.pose_spin.setValue(8.0)
        values.mode.combo.setCurrentIndex(1)  # by the time: this scene was made before part 10
        stage.wait(page.start_button.isEnabled, "the button")
        both(app, "02-before-the-start", "Before the click: the warning and the button that arms")
        bar = page.scroll.verticalScrollBar()
        for size, end in ((SCREEN, ""), (SMALL_SCREEN, "-1366x768")):
            window.resize(*size)
            stage.pump(0.4)
            bar.setValue(bar.maximum())
            stage.pump(0.2)
            app.grab(f"03-lower-part{end}", "The lower part: the stored ones and a folder")
            bar.setValue(0)
        window.resize(*SCREEN)
        stage.pump(0.4)

        # The light waits: the controller does not answer the arm command yet.
        server, real = setup.server, setup.server._on_line
        held: list[str] = []

        def hold(line: str) -> None:
            if line.split(" ", 1)[-1].startswith("ready"):
                held.append(line)
            else:
                real(line)

        server._on_line = hold
        page.start_button.click()
        stage.wait(lambda: bool(held), "the arm command")
        stage.pump(0.05)  # the core waits only 0.5 s for the answer
        app.grab("04-waiting", "After the click: the light is not on yet")
        server._on_line = real
        for line in held:
            real(line)
        stage.wait(lambda: bool(events) and events[-1].phase == "start", "the pictures")
        stage.pump(0.3)
        both(app, "05-go-to-the-unit", "The strobe is armed and the pictures start")

        def pose(number: int, images: dict[str, Any], grabs: tuple[str, str] = ("", "")) -> None:
            def still() -> bool:
                last = events[-1]
                if last.phase == "paused" and page.start_button.isEnabled():
                    page.start_button.click()  # the arm time ended (300 s): continue, as a user
                return last.phase == "still" and last.poses == number - 1

            stage.wait(still, f"hold still, pose {number}", 40.0)
            for c, item in scenes.items():
                item.calibration = images[c]
            if grabs[0]:
                stage.pump(0.2)
                both(app, grabs[0], "Hold the board still")
            stage.wait(
                lambda: events[-1].poses == number and events[-1].phase == "move",
                f"the result of pose {number}",
                40.0,
            )
            if grabs[1]:
                stage.pump(0.3)
                both(app, grabs[1], "The result of the last pose")

        pose(1, pictures[0], ("06-hold-still", "07-pose-accepted"))
        dark = {c: np.zeros_like(image) for c, image in pictures[0].items()}
        pose(2, dark, ("", "08-pose-not-used"))
        pose(3, pictures[1])
        pose(4, pictures[2])
        app.key(_escape())
        stage.wait(lambda: events[-1].phase == "paused", "the pause")
        stage.wait(page.start_button.isEnabled, "the button")
        stage.pump(0.3)
        both(app, "09-paused", "Stop paused the pictures: the core keeps them")
        page.calculate_button.click()
        stage.wait(lambda: events[-1].phase == "failed", "the refused result", 90.0)
        stage.pump(0.4)
        both(app, "10-refused", "The app refuses the result: the reasons, and Continue")

        stage.wait(page.start_button.isEnabled, "the button")
        done = events[-1].poses
        page.start_button.click()
        for images in pictures[3:]:
            for _ in range(4):  # a slow computer can lose the pictures of a pose
                done += 1
                pose(done, images)
                if events[-1].pose_good:
                    break
        page.calculate_button.click()
        stage.wait(lambda: events[-1].phase == "calculating", "the calculation")
        stage.pump(0.05)
        app.grab("11-calculating", "The app calculates")
        stage.wait(lambda: events[-1].phase in ("done", "failed"), "the result", 120.0)
        stage.pump(0.4)
        both(app, "12-result", f"The result: {events[-1].status}")

        # A lost link while the strobe is armed: never "off".
        page.end_button.click()
        stage.wait(lambda: step.state == "idle" and events[-1].phase == "off", "the end")
        app.wait_can_arm()
        stage.wait(page.start_button.isEnabled, "the button")
        page.start_button.click()
        stage.wait(lambda: events[-1].phase == "start", "the pictures")
        setup.server._on_line = lambda _line: None
        window.show_step(StepKey.CAMERA_CALIBRATION)
        app.key(_escape())
        stage.pump(3.5)
        both(app, "13-possibly-on", "Stop without an answer of the controller: possibly on")
        setup.server._on_line = real
        app.key(_escape())
        stage.wait(lambda: not app.ctl.armed, "the second stop")


@scene("new-live-view", BUILD_OUTPUT / "part-10")
def new_live_view_scene(stage: Stage) -> None:
    """The live view and the target box of the step Camera calibration (issue #665). A synthetic
    board goes where the target of the core tells it, as a user who obeys the page.

    The usual 6 s between two automatic pictures are a multiple of the period of the test cameras:
    a burst that the closed shutter cuts is then cut each time. 1 s is not."""
    import dataclasses

    import numpy as np
    from board_user import user_pose
    from test_calibration_calframes_e2e import SHUTTERS

    from flopshot.calibration.board import DEFAULT_BOARD, write_board
    from flopshot.core import board_capture
    from flopshot.runner.simulate import make_sim_setup
    from flopshot.synth.camcal import FastBoardRenderer, board_poses, calibration_rig
    from flopshot.ui.setup_steps import StepKey

    def both(app: App, name: str, text: str, state: Any = None) -> None:
        """The large screen, then the small one. ``state``: this word must show in each of them."""
        for size, end, more in ((SCREEN, "", ""), (SMALL_SCREEN, "-1366x768", ", small screen")):
            app.window.resize(*size)
            stage.pump(0.4)
            if state is not None:
                stage.wait(state, f"the state of {name}{end}", 60.0)
            app.grab(f"{name}{end}", f"{text}{more}")
        app.window.resize(*SCREEN)
        stage.pump(0.2)

    renderer = FastBoardRenderer(calibration_rig())

    def images_of(pose: Any) -> dict[str, Any]:
        return next(images for _, images in renderer.pictures([pose], seed=1))

    first = images_of(board_poses(1, seed=3)[0])
    setup = make_sim_setup(seed=13, stream=SHUTTERS, calibration_images=first, proto=9)
    scenes = setup.stream_scenes

    def show(images: dict[str, Any]) -> None:
        for c, item in scenes.items():
            item.watch = (images[c] * 0.3).astype(np.uint8)
            item.calibration = images[c]

    folder = stage.folder("live-view-board")
    write_board(DEFAULT_BOARD, folder)
    with (
        mock.patch.object(board_capture, "AUTO_MIN_S", 1.0),
        App(stage, "live-view", setup=setup) as app,
    ):
        window = app.window
        page, step = window.calibration_page, window.board_step
        display, values = page.display, page.values
        lives: list[Any] = []
        app.proxy.events.board_live.connect(lives.append)
        window.show_step(StepKey.CAMERA_CALIBRATION)
        app.start()
        values.board_edit.setText(str(folder / "board.json"))
        values.commit()
        stage.wait(page.start_button.isEnabled, "the button")
        both(app, "01-before-the-start", "Before the click: the board starts each picture")
        values.mode.combo.setCurrentIndex(1)
        both(app, "02-mode-by-the-time", "Before the click: the clock starts each picture")
        values.mode.combo.setCurrentIndex(0)

        def word(text: str) -> bool:
            return display.word.text().startswith(text) and page.step.last.target is not None

        show({c: np.zeros_like(image) + 20 for c, image in first.items()})  # no board
        page.start_button.click()
        stage.wait(lambda: step.phase == "start" and bool(lives), "the live view")
        both(app, "03-go-to-the-unit", "The pictures start, the live view operates")
        both(app, "04-waits-for-the-board", "No board: the box", lambda: word("SHOW THE BOARD"))

        def away(goal: Any) -> Any:
            """Not in the box, and nearer to the middle of the picture."""
            pose = user_pose(goal)
            return dataclasses.replace(
                pose, u=0.5 + 0.1 * (pose.u - 0.5), v=0.5 + 0.1 * (pose.v - 0.5), tilt_y_deg=8.0
            )

        def wander(goal: Any, k: int) -> None:
            """The board moves a little, thus it is not still for the other place (3 s)."""
            pose = away(goal)
            show(images_of(dataclasses.replace(pose, u=pose.u + 0.05 * (k % 2))))

        def moving(name: str, text: str) -> None:
            """The board is not in the box."""
            for size, end in ((SCREEN, ""), (SMALL_SCREEN, "-1366x768")):
                window.resize(*size)
                for k in range(40):
                    if step.last.target is not None:
                        wander(step.last.target, k)
                    stage.pump(0.6)
                    if word("MOVE TO THE BOX") or word("TILT"):
                        break
                app.grab(f"{name}{end}", text)
            window.resize(*SCREEN)

        moving("05-move-to-the-box", "The board is found: the arrow to the box")

        def in_the_box(name: str, text: str) -> None:
            for size, end in ((SCREEN, ""), (SMALL_SCREEN, "-1366x768")):
                window.resize(*size)
                stage.wait(lambda: step.last.target is not None, "a target", 40.0)
                goal, before = step.last.target, step.last.pairs
                show(images_of(user_pose(goal)))
                stage.wait(
                    lambda g=goal: (
                        display.panels[g.camera]._sight.in_target is True and word("HOLD STILL")
                    ),
                    "hold still",
                    40.0,
                )
                app.grab(f"{name}{end}", text)
                stage.wait(lambda n=before: step.last.pairs > n, "the pose", 60.0)
            window.resize(*SCREEN)

        in_the_box("06-hold-still-in-the-box", "The board is in the box and still")
        moving("07-half-of-the-areas", "After some poses: the areas with corners")
        app.key(_escape())
        stage.wait(lambda: step.phase == "paused", "the pause")
        stage.wait(page.start_button.isEnabled, "the button")
        both(app, "08-paused", "Stop paused the pictures: the last pose, and the mode again")

        values.mode.combo.setCurrentIndex(1)
        page.start_button.click()
        stage.wait(lambda: step.phase == "move", "the pictures by the time", 40.0)
        page.pose_row.more_button.click()
        stage.wait(lambda: step.last.pose_s == 9.0, "the time of the core")
        both(
            app,
            "09-by-the-time",
            "By the time: the time of a pose can change",
            lambda: display.word.text().startswith("MOVE") and bool(display.panels["a"]._sight),
        )
        page.end_button.click()
        stage.wait(lambda: step.phase == "off" and not app.ctl.armed, "the end")


@scene("new-session-calibration", BUILD_OUTPUT / "part-11")
def new_session_calibration_scene(stage: Stage) -> None:
    """The step Session calibration as a page (issue #655), with the synthetic pictures of the ball
    fixture."""
    import numpy as np
    from test_calibration_calframes_e2e import SHUTTERS
    from test_calibration_integration import _write_test_fixture

    from flopshot.calibration.store import default_fixture_file, save_camera_calibration
    from flopshot.runner.simulate import make_sim_setup
    from flopshot.synth.calibration import synthetic_camera_calibration
    from flopshot.synth.camcal import exact_result
    from flopshot.synth.objects.watch import WatchSettings
    from flopshot.synth.replay import watch_images
    from flopshot.ui.page_frame import Page
    from flopshot.ui.setup_steps import StepKey

    def both(app: App, name: str, text: str) -> None:
        """The large screen, then the small one."""
        app.grab(name, text)
        app.window.resize(*SMALL_SCREEN)
        stage.pump(0.4)
        app.grab(f"{name}-1366x768", f"{text}, small screen")
        app.window.resize(*SCREEN)
        stage.pump(0.4)

    with App(stage, "session-none") as app:
        app.window.show_step(StepKey.SESSION_CALIBRATION)
        both(app, "01-no-session", "The step Session calibration, no session")
        app.start()
        stage.pump(0.5)
        both(app, "02-something-missing", "No camera calibration and no fixture file")

    scene_, zones, images = fixture_source(stage)
    setup = make_sim_setup(seed=13, stream=SHUTTERS, calibration_images=images, proto=9)
    cameras = setup.stream_scenes
    root = stage.folder("session-data")
    store = root / "calibrations"
    camera = synthetic_camera_calibration(scene_.rig, calibration_id="cam-demo")
    save_camera_calibration(exact_result(camera), store, active=True)
    _write_test_fixture(store)
    with App(stage, "session", setup=setup, data_root=root) as app:
        window = app.window
        page, step = window.session_page, window.session_step
        page.confirm = lambda _text: True
        app.start()
        app.watch_the_tee(zones)
        for c, item in cameras.items():
            item.watch = (images[c] * 0.7).astype(np.uint8)
        window.show_step(StepKey.SESSION_CALIBRATION)

        def again() -> None:
            app.wait_can_arm()
            stage.wait(page.start_button.isEnabled, "the button")
            page.start_button.click()

        app.wait_can_arm()
        stage.wait(page.start_button.isEnabled, "the button")
        both(app, "03-before-the-start", "Before the click: the warnings and the button that arms")

        # The light waits: the controller does not answer the arm command yet.
        server, real = setup.server, setup.server._on_line
        held: list[str] = []

        def hold(line: str) -> None:
            if line.split(" ", 1)[-1].startswith("ready"):
                held.append(line)
            else:
                real(line)

        server._on_line = hold
        page.start_button.click()
        stage.wait(lambda: bool(held), "the arm command")
        stage.pump(0.05)  # the core waits only 0.5 s for the answer
        app.grab("04-waiting", "After the click: the light is not on yet")
        server._on_line = real
        for line in held:
            real(line)
        stage.wait(lambda: step.state == "running", "the calibration frames")
        stage.pump(0.2)
        both(app, "05-frames", "The strobe gives the calibration frames")
        stage.wait(lambda: step.solving, "the end of the frames")
        app.grab("06-calculating", "The strobe goes off, and the app calculates")
        stage.wait(lambda: step.has_new and step.state == "idle", "the result")
        stage.pump(0.4)
        both(app, "07-result", f"The result: {step.status.status}")
        bar = page.scroll.verticalScrollBar()
        for size, end in ((SCREEN, ""), (SMALL_SCREEN, "-1366x768")):
            window.resize(*size)
            stage.pump(0.4)
            bar.setValue(bar.maximum())
            stage.pump(0.2)
            app.grab(f"08-lower-part{end}", "The lower part: the fixture file and the mat")
            bar.setValue(0)
        window.resize(*SCREEN)
        del page.confirm
        stage.modal_grab("09-leave-question", page.leave_button.click, "The question")
        page.confirm = lambda _text: True
        window.show_page(Page.PLAY)
        stage.pump(0.3)
        both(app, "10-play-remove-the-fixture", "The page Play while the state is active")

        # The user removed the fixture and arms with R: the app never saw it in the watch flashes.
        empty = watch_images(scene_, "absent", watch=WatchSettings(watch_flash_width_us=40))[True]
        for c, item in cameras.items():
            item.watch = empty[c]
        app.arm()
        window.show_step(StepKey.SESSION_CALIBRATION)
        note = page.steps_card.note_label
        stage.wait(lambda: "did not see" in note.text(), "the text of the core")
        both(app, "11-fixture-not-seen", "Armed with R: the state does not end by itself")
        app.key(_escape())
        stage.wait(lambda: not app.ctl.armed, "the stop")
        app.wait_can_arm()
        page.leave_button.click()
        stage.wait(lambda: not step.active, "the end of the state")
        stage.pump(0.3)
        both(app, "12-state-ended", "The calibration state ended")

        # A movement of the unit: the event of the core, with the result of before.
        good = step.status
        window.proxy.queue.put(replace(good, movement="moved", text="Unit moved."))
        stage.wait(lambda: step.status.movement == "moved", "the movement")
        stage.pump(0.3)
        both(app, "17-unit-moved", "The unit moved after the calibration: the result is not valid")
        window.proxy.queue.put(good)
        stage.wait(lambda: step.status is good, "the usual state")

        # Camera A does not see the last ball of the fixture at the right.
        usual = {c: item.calibration for c, item in cameras.items()}
        cut = usual["a"].copy()
        columns = np.flatnonzero(cut.max(axis=0) > 100)
        gaps = np.flatnonzero(np.diff(columns) > 1)
        cut[:, columns[gaps[-1] + 1 if len(gaps) else len(columns) * 3 // 4] :] = 0
        cameras["a"].calibration = np.maximum(cut, 6)  # as much light as the app needs
        again()
        stage.wait(lambda: step.has_new and step.state == "idle", "the failed result")
        stage.pump(0.4)
        both(app, "13-failed", f"A failed result: {', '.join(step.status.reasons)}")

        # Without the fixture file. The controller permits 16 calibration frames in each 60 s.
        stage.pump(61.0)
        cameras["a"].calibration = usual["a"]
        default_fixture_file(store).unlink()
        page.refresh_fixture()
        stage.pump(0.2)
        again()
        stage.wait(lambda: step.has_new and step.state == "idle", "the failed result")
        stage.pump(0.4)
        both(app, "14-no-fixture-file", "Without a fixture file")
        _write_test_fixture(store)
        page.refresh_fixture()

        # The cameras give no light: the core has no result.
        light = {c: item.LIGHT for c, item in cameras.items()}
        for item in cameras.values():
            item.LIGHT, item.calibration = 0, np.zeros_like(item.calibration)
        again()
        stage.wait(lambda: step.failed and step.state == "idle", "the end without a result")
        stage.pump(0.4)
        both(app, "15-not-done", "The pictures have no light: no new result")
        for c, item in cameras.items():
            item.LIGHT, item.calibration = light[c], usual[c]

        # A lost link while the strobe is armed: never "off".
        stage.pump(61.0)
        again()
        stage.wait(lambda: step.state == "running", "the calibration frames")
        server._on_line = lambda _line: None
        app.key(_escape())
        stage.pump(3.5)
        both(app, "16-possibly-on", "Stop without an answer of the controller: possibly on")
        server._on_line = real
        app.key(_escape())
        stage.wait(lambda: not app.ctl.armed, "the second stop")


def _escape() -> Any:
    from PySide6.QtCore import Qt

    return Qt.Key.Key_Escape


# ------------------------------------------------------------------------ the program


def selected_scenes(only: str | None) -> list[Scene]:
    if only is None:
        return SCENES
    words = [w.strip() for w in only.split(",") if w.strip()]
    return [s for s in SCENES if any(w in s.name for w in words)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Screenshots of the capture app (simulated).")
    parser.add_argument("output", nargs="?", type=Path, help="default: the folder of each scene")
    parser.add_argument("--only", help="words of the names of the scenes, with commas")
    parser.add_argument("--list", action="store_true", help="show the names of the scenes")
    parser.add_argument(
        "--work", type=Path, default=DEFAULT_WORK, help=f"the work folder (default {DEFAULT_WORK})"
    )
    args = parser.parse_args(argv)
    if args.list:
        print("\n".join(s.name for s in SCENES))
        return 0
    work = args.work.absolute()
    out = None if args.output is None else args.output.resolve()
    if work.exists() and any(work.iterdir()) and not (work / MARK).exists():
        parser.error(f"the work folder {work} has other files: give another one with --work")
    work.mkdir(parents=True, exist_ok=True)
    (work / MARK).write_text("ui_screenshots.py deletes the folder 'run' here.\n", encoding="utf-8")
    shutil.rmtree(work / "run", ignore_errors=True)
    prepare_qt(work)
    return run_scenes(Stage(work, out or DEFAULT_OUTPUT), selected_scenes(args.only), out is None)


@contextlib.contextmanager
def simulated_computer() -> Iterator[None]:
    """No request to the system to stay awake, and the usual switch interval of Python (the core
    makes it very short in stream mode, for real cameras)."""
    from sleep_fake import SimulatedSleepSystem

    from flopshot.core import app as core_app
    from flopshot.core import power

    old = power.session_sleep_block, core_app.STREAM_SWITCH_S
    power.session_sleep_block = lambda: power.SleepBlock(SimulatedSleepSystem())  # type: ignore
    core_app.STREAM_SWITCH_S = sys.getswitchinterval()
    try:
        yield
    finally:
        power.session_sleep_block, core_app.STREAM_SWITCH_S = old


def run_scenes(stage: Stage, scenes: list[Scene], own_folders: bool = False) -> int:
    """``own_folders``: each scene writes to its own folder."""
    from PySide6.QtWidgets import QApplication

    from flopshot.ui.style import apply_dark_style

    app = QApplication(["flopshot-screenshots"])
    app.setQuitOnLastWindowClosed(False)
    apply_dark_style(app)
    failed: list[str] = []
    begin = time.monotonic()
    with simulated_computer():
        for item in scenes:
            start = time.monotonic()
            print(f"{item.name}", flush=True)
            if own_folders:
                stage.out = item.folder
            try:
                item.run(stage)
            except Exception:
                failed.append(item.name)
                traceback.print_exc()
            print(f"  {time.monotonic() - start:.1f} s", flush=True)
    print("\n| File | Size | State |\n| --- | --- | --- |")
    for name, size, state in stage.rows:
        print(f"| `{name}` | {size} | {state} |")
    total = time.monotonic() - begin
    print(f"\n{len(stage.rows)} screenshots in {total:.0f} s. Failed scenes: {failed or 'none'}.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
