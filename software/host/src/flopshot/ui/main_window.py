"""The main window (design 10.1 and 11; issues #32, #33, #34).

The window shows the events of the core and sends the user commands. It does no capture
work. All core events arrive through ``AppProxy.events`` in the UI thread.

Keys (design 11): they operate when the main window has the focus and no text field is
active. Exception (safety): Esc always sends ``Stop()`` in the main window, also from a text
field. Esc in a dialog of the main window also sends ``Stop()``; the dialog then gets the key
as usual (the setup preview closes, the fault window stays open). A window that sends
``Stop()`` for Esc itself (the settings window and the shot browser, ``SENDS_STOP_ON_ESC``) gets
no second one. The Stop button always operates. The Stop path never raises: a failure is shown
as a message.
"""

from __future__ import annotations

import logging
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QObject, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QCloseEvent, QDesktopServices, QKeyEvent
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from flopshot import problemreport
from flopshot.core import commands as cmd
from flopshot.output.sendstate import RecordSend, RecordSendState
from flopshot.storage.session import default_data_root
from flopshot.ui import (
    browser_window,
    calibration_window,
    firmware_view,
    preview_window,
    settings_window,
    style,
)
from flopshot.ui.bridge import AppProxy
from flopshot.ui.calibration_warning import CalibrationWarningBar, calibration_warning
from flopshot.ui.fault_window import FaultWindow
from flopshot.ui.firmware_panel import FirmwareUpdateControl
from flopshot.ui.fit import ElidedButton
from flopshot.ui.history import NO_OUTCOME_REASON, HistoryStrip, RecordSummary
from flopshot.ui.keys import Action, ActionMapper, KeyAction, action_for_key
from flopshot.ui.labels_bar import LabelsBar
from flopshot.ui.last_shot import ChecksList, ImagePair, VerdictBar
from flopshot.ui.messages import MessagePanel
from flopshot.ui.opengolfsim_panel import OpenGolfSimControl
from flopshot.ui.preferences import Preferences
from flopshot.ui.problem_report import CLOSE_TEXT, ReportSources, open_problem_report, saving_report
from flopshot.ui.radar_plot import RadarPlot
from flopshot.ui.session_dialog import SessionDialog
from flopshot.ui.shot_data_row import (
    LIVE_OFF_TEXT,
    MISSED_TEXT,
    NOT_WRITTEN_TEXT,
    PENDING,
    SESSION_ENDED_TEXT,
    ShotDataEntry,
    ShotDataRow,
    entry_of_event,
    no_data_entry,
)
from flopshot.ui.status import SessionRow, StatusRow, is_arm_not_sent
from flopshot.ui.stop_path import StopRoute, send_stop, stop_route
from flopshot.ui.tee_settings import load_remembered, save_remembered

log = logging.getLogger(__name__)

#: Records kept in memory with their images and radar data (the history keeps 10 summaries).
RECORDS_IN_MEMORY = 3
COUNTDOWN_INTERVAL_MS = 250
#: The lowest minimum height of the radar plot while the calibration warning shows (px).
RADAR_LOWEST = 30
#: The size of the window before it is maximised. The window also fits a 1366 x 768 screen.
DEFAULT_SIZE = (1500, 1000)

NO_SESSION_TEXT = "No session. Start a session first (menu Session)."
#: The shot data row for a record of the earlier part of a continued session (issue #428).
EARLIER_TEXT = "before the continue: refer to the shot browser"
ENDING_TEXT = "The session ends: only Esc (Stop) operates now."

#: The button bar of design 10.1: (action, text, tooltip). The key is first in the text.
BUTTONS: tuple[tuple[Action, str, str], ...] = (
    (Action.READY, "R  Ready", "Arm the strobe, or extend the arm time (key R)"),
    (Action.STOP, "Esc  Stop", "Disarm the strobe now (key Esc)"),
    (Action.MISSED, "M  Missed shot", "The controller did not see a shot (key M)"),
    (Action.FALSE_TRIGGER, "F  False trigger", "Toggle the false-trigger report (key F)"),
    (Action.BAD_CAPTURE, "B  Bad capture", "Toggle the bad-capture report (key B)"),
    (Action.UNDO, "Ctrl+Z  Undo", "Undo the last label change of the last record"),
)


def fault_closed_text(power_off: bool) -> str:
    """The message after the user closed the fault window (firmware: restart the controller
    before the next arm)."""
    if power_off:
        return (
            "Fault window closed. Disconnect the power supply first. Do the steps of the fault "
            "text. Restart the controller before you arm again."
        )
    return (
        "Fault window closed. Do the steps of the fault text before you arm again. If the text "
        "tells you to restart the controller, restart it first."
    )


def is_text_field(widget: QObject | None) -> bool:
    """True for a widget that takes typed text."""
    if isinstance(widget, QLineEdit | QTextEdit | QPlainTextEdit | QAbstractSpinBox):
        return not (isinstance(widget, QLineEdit) and widget.isReadOnly())
    return isinstance(widget, QComboBox) and widget.isEditable()


class MainWindow(QMainWindow):
    def __init__(
        self,
        proxy: AppProxy,
        prefs: Preferences | None = None,
        *,
        store: QSettings | None = None,
        data_root: Path | None = None,
        offer_open_sessions: bool = False,
        log_dir: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        """``offer_open_sessions``: the start-session window offers to continue a session with
        no end (issue #428). ``ui/app.py`` switches it on for a real controller only
        (``AppOptions.offer_open_sessions``)."""
        super().__init__(parent)
        self.proxy = proxy
        self.prefs = prefs or Preferences()
        self.store = store
        self.data_root = data_root
        self.offer_open_sessions = offer_open_sessions
        #: The folder of the app log (menu Help), or None: this app writes no log file.
        self.log_dir = log_dir
        #: The data of the app for the problem report. The start of the app can replace a
        #: function, for example to give the log files of this run.
        self.report_sources = ReportSources(
            log_files=self._report_log_files,
            settings=self._report_settings,
            cameras=self._report_cameras,
        )
        self.mapper = ActionMapper(proxy.now_ns, self.prefs.clubs, self.prefs.players)
        self.records: OrderedDict[int, Any] = OrderedDict()  # newest last
        self.checks_of: dict[int, dict[str, Any] | None] = {}
        self.shown_number: int | None = None
        #: The shot data of each record of the history (issue #91). It is small: the window
        #: keeps it also for the records whose images left the memory.
        self.shot_data: dict[int, ShotDataEntry] = {}
        #: The last ``LiveCalibrationStatus`` of the session and the state of the OpenGolfSim
        #: output: the warning that stays (issue #411).
        self.live_calibration: Any = None
        self.opengolfsim_on = False
        self.fault_window: FaultWindow | None = None
        self.close_after_end = False
        self.end_after_start = False
        self.setWindowTitle("FlopShot capture")
        if getattr(proxy, "remembered_tee_watch", None) is None:
            # The tee settings of an earlier session: the windows start an edit from them. The
            # app does not send them (the tee watcher starts off in each session).
            proxy.remembered_tee_watch = load_remembered(store)
        # The OpenGolfSim output of this run of the app (issue #61): off until the user pushes
        # Connect in the OpenGolfSim tab of the settings window, or the option --opengolfsim.
        self.opengolfsim = OpenGolfSimControl(proxy, store, self)
        # The firmware update of the settings window (issue #195). While it runs, the window
        # does not arm, does not end the session and does not close.
        self.firmware = FirmwareUpdateControl(proxy, store, self)
        self.close_after_update: str | None = None
        self._build()
        self._build_menus()
        self._connect_events()
        self.countdown = QTimer(self)
        self.countdown.setInterval(COUNTDOWN_INTERVAL_MS)
        self.countdown.timeout.connect(self.tick)
        self.countdown.start()
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self.update_session_state()
        self.fit_to_screen()

    # ================================================================== layout

    def fit_to_screen(self) -> None:
        """The default size, but never larger than the free area of the screen."""
        width, height = DEFAULT_SIZE
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            width = min(width, area.width())
            height = min(height, area.height())
        self.resize(width, height)

    def _build(self) -> None:
        central = QWidget()
        central.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        self.status_row = StatusRow()
        self.session_row = SessionRow()
        self.calibration_warning_bar = CalibrationWarningBar()
        self.verdict_bar = VerdictBar()
        self.shot_data_row = ShotDataRow()
        self.labels_bar = LabelsBar()
        self.labels_bar.set_lists(self.prefs.clubs, self.prefs.players)
        self.image_pair = ImagePair()
        self.checks_list = ChecksList()
        self.radar_plot = RadarPlot()
        self.radar_min_height = self.radar_plot.minimumHeight()
        self.history = HistoryStrip()
        self.messages = MessagePanel()
        top = QSplitter(Qt.Orientation.Horizontal)
        top.addWidget(self.image_pair)
        top.addWidget(self.checks_list)
        top.setStretchFactor(0, 3)
        top.setStretchFactor(1, 1)
        top.setSizes([1000, 420])
        middle = QSplitter(Qt.Orientation.Vertical)
        middle.addWidget(top)
        middle.addWidget(self.radar_plot)
        middle.setStretchFactor(0, 3)
        middle.setStretchFactor(1, 2)
        layout.addWidget(self.status_row)
        layout.addWidget(self.session_row)
        layout.addWidget(self.calibration_warning_bar)
        layout.addWidget(self.verdict_bar)
        layout.addWidget(self.shot_data_row)
        layout.addWidget(self.labels_bar)
        layout.addWidget(middle, 1)
        layout.addWidget(self.history)
        layout.addLayout(self._build_buttons())
        layout.addWidget(self.messages)
        self.messages.setMaximumHeight(140)

    def _build_buttons(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.buttons: dict[Action, ElidedButton] = {}
        for action, text, tip in BUTTONS:
            # A narrow window shows the key and the start of the function ("M  Mis..."); the
            # Stop button always shows its full text.
            key = text if action is Action.STOP else text.split("  ")[0]
            button = ElidedButton(text, min_text=key)
            button.setToolTip(tip)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Space never pushes a button
            button.setMinimumHeight(44)
            style.set_font(button, 16, bold=True)
            if action is Action.STOP:
                button.setStyleSheet(style.button_css(style.FAIL))
            elif action is Action.MISSED:
                button.setStyleSheet(style.button_css(style.MISSED))
            button.clicked.connect(lambda _=False, a=action: self.on_button(a))
            self.buttons[action] = button
            if action in (Action.STOP, Action.MISSED):
                # Stop and Missed shot get the free width. No stretch factors: they would
                # make the other buttons narrower than their text when the width is enough.
                policy = button.sizePolicy()
                policy.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
                button.setSizePolicy(policy)
            row.addWidget(button)
        return row

    def _build_menus(self) -> None:
        bar = self.menuBar()
        session = bar.addMenu("&Session")
        self.start_action = QAction("Start a session...", self)
        self.start_action.triggered.connect(self.start_session_dialog)
        self.end_action = QAction("End the session", self)
        self.end_action.triggered.connect(self.end_session_from_menu)
        self.note_action = QAction("Note for the last record (N)", self)
        self.note_action.triggered.connect(lambda: self.do_action(KeyAction(Action.NOTE)))
        quit_action = QAction("Quit", self)
        quit_action.triggered.connect(self.close)
        for action in (self.start_action, self.end_action, self.note_action):
            session.addAction(action)
        session.addSeparator()
        session.addAction(quit_action)
        tools = bar.addMenu("&Tools")
        self.settings_action = QAction("Settings...", self)
        self.settings_action.triggered.connect(self.open_settings)
        self.preview_action = QAction("Setup preview...", self)
        self.preview_action.triggered.connect(self.open_preview)
        # The shot browser opens also without a session and while a session records.
        self.browser_action = QAction("Shot browser...", self)
        self.browser_action.triggered.connect(self.open_browser)
        self.calibration_action = QAction("Calibration...", self)
        self.calibration_action.triggered.connect(self.open_calibration)
        tools.addAction(self.settings_action)
        tools.addAction(self.preview_action)
        tools.addAction(self.browser_action)
        tools.addAction(self.calibration_action)
        connection = bar.addMenu("&Connection")
        for target, text in (
            ("controller", "Connect the controller again"),
            ("a", "Connect camera A again"),
            ("b", "Connect camera B again"),
        ):
            action = QAction(text, self)
            action.triggered.connect(lambda _=False, t=target: self.reconnect(t))
            connection.addAction(action)
        connection.addSeparator()
        self.opengolfsim_action = QAction("OpenGolfSim...", self)
        self.opengolfsim_action.triggered.connect(self.open_opengolfsim)
        connection.addAction(self.opengolfsim_action)
        # The same action object as the button of the OpenGolfSim tab (issue #425).
        self.ogs_again_action = QAction("", self)
        self.ogs_again_action.triggered.connect(lambda: self.opengolfsim.again.trigger(self))
        connection.addAction(self.ogs_again_action)
        connection.setToolTipsVisible(True)  # the tooltip tells why it is not possible
        self.opengolfsim.changed.connect(self._show_ogs_again)
        self._show_ogs_again()
        help_menu = bar.addMenu("&Help")
        self.log_folder_action = QAction("Open the log folder", self)
        self.log_folder_action.setEnabled(self.log_dir is not None)
        self.log_folder_action.triggered.connect(self.open_log_folder)
        self.problem_report_action = QAction("Save a problem report...", self)
        self.problem_report_action.triggered.connect(self.open_problem_report)
        help_menu.addAction(self.log_folder_action)
        help_menu.addAction(self.problem_report_action)

    def _connect_events(self) -> None:
        ev = self.proxy.events
        ev.link_status.connect(self.on_link_status)
        ev.arm_state.connect(self.on_arm_state)
        ev.camera_status.connect(self.on_camera_status)
        ev.record_completed.connect(self.on_record_completed)
        ev.record_written.connect(self.on_record_written)
        ev.dump_progress.connect(self.verdict_bar.show_dump)
        ev.labels_changed.connect(self.on_labels_changed)
        ev.current_values.connect(self.on_current_values)
        ev.disk_status.connect(self.status_row.set_disk)
        ev.message.connect(self.on_message)
        ev.session_counts.connect(self.session_row.set_counts)
        ev.session_continued.connect(self.on_session_continued)
        ev.fault_raised.connect(self.on_fault_raised)
        ev.fault_cleared.connect(self.on_fault_cleared)
        ev.session_ended.connect(self.on_session_ended)
        ev.controller_restarted.connect(self.on_controller_restarted)
        ev.shot_started.connect(self.on_shot_started)
        ev.app_started.connect(self.on_app_started)
        ev.app_ended.connect(self.on_app_ended)
        ev.tee_event.connect(self.status_row.set_tee)
        ev.tee_watch_sent.connect(self.on_tee_watch_sent)
        ev.analysis_written.connect(self.on_analysis_written)
        ev.calibration_status.connect(self.on_calibration_status)
        ev.live_calibration_status.connect(self.on_live_calibration_status)
        ev.opengolfsim_status.connect(self.on_opengolfsim_status)
        self.opengolfsim.changed.connect(self.update_calibration_warning)
        self.status_row.reconnect.connect(self.reconnect)
        self.status_row.calibration_clicked.connect(self.open_calibration)
        self.labels_bar.current_changed.connect(self.on_current_selected)
        self.labels_bar.apply_requested.connect(
            lambda: self.on_button(Action.APPLY)  # same as key L
        )
        self.labels_bar.note_entered.connect(self.on_note_entered)
        self.history.selected.connect(self.show_record)
        self.firmware.report.connect(lambda level, text: self.messages.add(level, "firmware", text))
        self.firmware.finished.connect(self.on_firmware_finished)

    # ================================================================== keys and buttons

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt name)
        if event.type() != QEvent.Type.KeyPress or not isinstance(obj, QWidget):
            return False
        assert isinstance(event, QKeyEvent)
        route = stop_route(self, obj, event)  # the one Stop path of the windows (stop_path.py)
        if route is StopRoute.OWN:
            self.send_stop()
            focus = QApplication.focusWidget()
            if is_text_field(focus) and focus is not None and focus.window() is self:
                focus.clearFocus()
                self.centralWidget().setFocus()
            return True
        if route is StopRoute.DIALOG:
            self.send_stop()  # the dialog gets the key too (for example to close)
            return False
        if route is StopRoute.OTHER:
            return False
        key_action = action_for_key(event.key(), event.modifiers())
        if key_action is None:
            return False
        if obj.window() is not self:
            return False
        # A text field of the main window takes the key. The focus widget of another window
        # (for example the hidden start-session dialog, which the platform can report as
        # active for a short time) does not stop the key of the main window.
        focus = QApplication.focusWidget()
        if is_text_field(obj) or (
            focus is not None and focus.window() is self and is_text_field(focus)
        ):
            return False
        if event.isAutoRepeat():
            return True  # a held key sends its command one time
        self.do_action(key_action)
        return True

    def on_button(self, action: Action) -> None:
        self.do_action(KeyAction(action))
        self.centralWidget().setFocus()

    def send_stop(self) -> None:
        """Stop: only ``Stop()``, never an activity before it (keys.py). Never raises: Esc
        and the Stop button must always operate, also after an error elsewhere. The main
        window shows no text when Stop is sent: the arm state shows it."""
        result = send_stop(self.proxy)
        if result.level == "error":
            self.messages.add("error", "app", result.text)
        elif not result.sent:
            self.messages.add(result.level, "", result.text)

    def do_action(self, key_action: KeyAction) -> None:
        """The commands of a key or a button (UserActivity first, except Stop)."""
        if key_action.action is Action.STOP:
            self.send_stop()
            return
        try:
            commands = self.mapper.commands_for(key_action)
        except Exception as exc:  # for example a contract name that the core does not have
            log.exception("key action %s", key_action)
            self.messages.add("error", "app", f"The key did not operate: {exc}")
            return
        if key_action.action is Action.READY:
            if self.firmware.busy:  # the core refuses it too (the port is released)
                self.messages.add("warning", "firmware", firmware_view.BUSY_ARM_TEXT)
                return
            self.status_row.set_arm_not_sent("")  # a new request: the old reason ends
        sent = [self.proxy.command(c) for c in commands]
        if commands and not all(sent):
            self.messages.add("info", "", self._not_sent_text())
        if key_action.action is Action.NOTE:
            # SetNote goes to the last record (core): show the note of the last record.
            last = self.history.summaries[0] if self.history.summaries else None
            self.labels_bar.open_note(last.note if last and last.note else "")

    def _not_sent_text(self) -> str:
        return ENDING_TEXT if self.proxy.state == "ending" else NO_SESSION_TEXT

    def send_with_activity(self, make: Callable[[], Any]) -> None:
        """A button or a selector of the main window: ``UserActivity()``, then the command."""
        try:
            ok = self.proxy.command(cmd.UserActivity()) and self.proxy.command(make())
        except Exception as exc:  # for example a contract name that the core does not have
            log.exception("command of a button")
            self.messages.add("error", "app", f"The command did not operate: {exc}")
            return
        if not ok:
            self.messages.add("info", "", self._not_sent_text())

    def reconnect(self, target: str) -> None:
        self.send_with_activity(lambda: cmd.Reconnect(target))

    def on_current_selected(self, field: str, value: str | None) -> None:
        self.send_with_activity(lambda: cmd.SetCurrent(field, value))  # type: ignore[arg-type]

    def on_note_entered(self, text: str) -> None:
        self.send_with_activity(lambda: cmd.SetNote(text))
        self.centralWidget().setFocus()

    # ================================================================== session

    def update_session_state(self) -> None:
        state = self.proxy.state
        self.start_action.setEnabled(state == "none")
        self.end_action.setEnabled(state == "running")
        # The setup preview needs a running session: only the core can block the arm.
        self.preview_action.setEnabled(state == "running")

    def start_session_dialog(self) -> None:
        if self.proxy.state != "none":
            self.messages.add("info", "", "A session is open. End it first.")
            return
        root = None
        if self.offer_open_sessions:
            root = self.data_root if self.data_root is not None else default_data_root()
        dialog = SessionDialog(self.prefs, self.data_root, self, offer_root=root)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            params, prefs = dialog.session_params(), dialog.preferences()
        finally:
            # No hidden dialog stays with a text field that has the focus.
            dialog.deleteLater()
        self.activateWindow()
        self.centralWidget().setFocus()
        self.start_with(params, prefs)

    def start_with(self, params: Any, prefs: Preferences) -> bool:
        """Start a session with these values (the start-session window gives them)."""
        self.prefs = prefs
        self.prefs.save(self.store)
        players = list(params.players)
        if params.player is not None and params.player not in players:
            players.append(params.player)
        self.mapper.clubs = list(prefs.clubs)
        self.mapper.players = players
        self.mapper.current = {"club": params.club, "ball": params.ball, "player": params.player}
        self.labels_bar.set_lists(prefs.clubs, players)
        self.labels_bar.set_current(params.club, params.ball, params.player)
        if not self.proxy.start_session(params):
            self.messages.add("warning", "", "A session is open. End it first.")
            return False
        self.clear_records()  # before the first event of the new session
        self.session_row.set_name(params.name)
        verb = "starts" if params.continue_folder is None else "continues"
        self.messages.add("info", "", f"The session '{params.name}' {verb}. Wait.")
        self.update_session_state()
        return True

    def confirm(self, text: str) -> bool:
        """A yes/no question. Tests replace this method."""
        answer = QMessageBox.question(self, "FlopShot", text)
        return answer == QMessageBox.StandardButton.Yes

    def end_session_from_menu(self) -> None:
        if self.proxy.state != "running":
            return
        if self._firmware_refuses():
            return
        if self.confirm("End the session? The app sends stop to the controller."):
            self.end_session()

    def _firmware_refuses(self, text: str = firmware_view.BUSY_CLOSE_TEXT) -> bool:
        """True (and a message) while a firmware update runs: the session must not end and
        the app must not close (the update needs the session to take the port back)."""
        if not self.firmware.busy:
            return False
        self.messages.add("warning", "firmware", text)
        settings_window.open_settings(
            self, self.proxy, opengolfsim=self.opengolfsim, firmware=self.firmware, tab="Firmware"
        )
        return True

    def on_firmware_finished(self, _result: Any) -> None:
        """Ctrl+C in the console during the update: the app closes after it."""
        why, self.close_after_update = self.close_after_update, None
        if why is not None:
            QTimer.singleShot(0, lambda: self.end_and_close(why))

    def end_session(self) -> bool:
        if self.proxy.state != "running":
            return False
        if self._firmware_refuses():
            return False
        self.send_stop()  # disarm at once; the end of the session also sends stop last
        ok = self.proxy.end_session()
        if ok:
            self.messages.add("info", "", "The session ends. Wait: the records are written.")
        self.update_session_state()
        return ok

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt name)
        # The shot browser first: it refuses while an export runs or a label change is not
        # complete. Then the app does not close (no hidden window keeps the app running).
        browser = browser_window.find_browser(self)
        reason = None if browser is None else browser.close_refusal()
        if browser is not None and reason is not None:
            event.ignore()
            self.close_after_end = False
            self.messages.add("info", "", f"Shot browser: {reason}")
            browser.show()
            browser.raise_()
            return
        report = saving_report(self)
        if report is not None:
            event.ignore()
            self.close_after_end = False
            self.messages.add("info", "", CLOSE_TEXT)
            report.show()
            report.raise_()
            return
        if self._firmware_refuses():
            event.ignore()
            self.close_after_end = False
            return
        state = self.proxy.state
        if state == "none":
            if browser is not None:
                browser.close()
            self.countdown.stop()
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
            event.accept()
            return
        event.ignore()
        if state in ("starting", "ending"):
            self.close_after_end = state == "ending" or self.close_after_end
            text = "The session starts. Wait, then close again."
            if state == "ending":
                text = "The session ends. The app closes when the end is complete."
            self.messages.add("info", "", text)
            return
        if self.confirm("End the session and close the app?"):
            self.close_after_end = True
            self.end_session()

    def end_and_close(self, why: str) -> None:
        """Ctrl+C in the console: stop the strobe, end the session and close. No question."""
        state = self.proxy.state
        if self.firmware.busy:
            self.close_after_update = why
            self.messages.add("warning", "firmware", firmware_view.BUSY_END_TEXT)
            return
        self.messages.add("warning", "", f"{why}: the app stops the strobe and closes.")
        self.close_after_end = True
        if state == "none":
            self.close()
        elif state == "running":
            self.end_session()
        elif state == "starting":
            self.end_after_start = True
        # "ending": the window closes when the end is complete.

    def on_app_started(self, event: Any) -> None:
        self.update_session_state()
        if event.ok:
            folder = f" Folder: {event.folder}." if event.folder else ""
            self.messages.add("info", "", f"{event.text}{folder} Push R to arm the strobe.")
            if self.end_after_start:
                self.end_after_start = False
                self.end_session()
            return
        self.messages.add("error", "app", event.text)
        self.clear_calibration_warning()
        self.session_row.clear()
        self.status_row.clear(self.proxy.maybe_armed_until_s)
        self.end_after_start = False
        if self.close_after_end:
            QTimer.singleShot(0, self.close)

    def clear_records(self) -> None:
        """A new session: nothing of the last session stays in the window."""
        self.records.clear()
        self.checks_of.clear()
        self.shown_number = None
        self.shot_data.clear()
        self.shot_data_row.clear()
        self.history.clear()
        self.verdict_bar.clear()
        self.image_pair.show_text("no image")
        self.checks_list.show_checks(None, "No record yet")
        self.radar_plot.clear_plot("No record yet")
        self.session_row.set_counts(None)

    def on_session_continued(self, event: Any) -> None:
        """The last records of the earlier part go into the history (summaries only)."""
        for record in event.records:
            try:
                self.history.add(RecordSummary.from_record(record))
            except Exception:  # a record of the disk with strange values: the session continues
                log.exception("history of record %s", getattr(record, "number", None))
                continue
            text = MISSED_TEXT if record.kind == "missed" else EARLIER_TEXT
            self.shot_data[record.number] = no_data_entry(text)
        self.messages.add("info", "app", event.text)

    def on_app_ended(self, event: Any) -> None:
        self.update_session_state()
        level = "info" if event.ok else "error"
        counts = f" Counts: {event.counts}" if event.counts else ""
        self.messages.add(level, "app", f"{event.text}{counts}")
        for text in event.errors:
            self.messages.add("error", "app", text)
        self.clear_calibration_warning()
        self.session_row.clear()
        self.status_row.clear(self.proxy.maybe_armed_until_s)
        self.verdict_bar.clear_dump()
        # All the events of the session came before this one: a record that still waits for
        # its analysis gets no result.
        for number, entry in list(self.shot_data.items()):
            if entry.pending:
                self.set_shot_data(number, no_data_entry(SESSION_ENDED_TEXT))
        for summary in list(self.history.summaries):
            send = summary.send
            if send is not None and send.state is RecordSendState.PENDING:
                state = RecordSendState.NOT_SENT
                self.set_send(replace(send, state=state, reason=NO_OUTCOME_REASON))
        if self.close_after_end:
            QTimer.singleShot(0, self.close)

    # ================================================================== other windows

    def open_settings(self) -> None:
        settings_window.open_settings(
            self, self.proxy, opengolfsim=self.opengolfsim, firmware=self.firmware
        )

    def open_opengolfsim(self) -> None:
        """Menu Connection: the settings window with the OpenGolfSim tab in front."""
        settings_window.open_settings(
            self,
            self.proxy,
            opengolfsim=self.opengolfsim,
            firmware=self.firmware,
            tab="OpenGolfSim",
        )

    def open_browser(self) -> None:
        root = self.data_root if self.data_root is not None else default_data_root()
        try:
            browser_window.open_browser(self, self.proxy, root)
        except Exception as exc:  # for example a damaged data root: the capture continues
            log.exception("shot browser")
            self.messages.add("error", "app", f"The shot browser did not open: {exc}")

    def open_preview(self) -> None:
        if self.proxy.state != "running":
            self.messages.add("info", "", "The setup preview needs a running session.")
            return
        if preview_window.open_preview(self, self.proxy) is None:
            self.messages.add("info", "", "No session: the setup preview did not open.")

    def open_calibration(self) -> None:
        # The calibration store of the data root of the app (review F9 of #202).
        from flopshot.calibration.store import calibration_root_for

        calibration_window.open_calibration(
            self, self.proxy, self.store, calibration_root=calibration_root_for(self.data_root)
        )

    # ------------------------------------------------------------------ menu Help (#423)

    def open_log_folder(self) -> None:
        if self.log_dir is None:
            return
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.messages.add("error", "app", f"The log folder did not open: {exc}")
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.log_dir))):
            self.messages.add("warning", "app", f"Open this folder yourself: {self.log_dir}")

    def open_problem_report(self) -> None:
        root = self.data_root if self.data_root is not None else default_data_root()
        folder = getattr(self.proxy.session, "folder", None)
        try:
            open_problem_report(
                self,
                root,
                session_dir=Path(folder) if folder else None,
                sources=self.report_sources,
            )
        except Exception as exc:  # the capture continues
            log.exception("problem report")
            self.messages.add("error", "app", f"The problem report did not open: {exc}")

    def _report_log_files(self) -> list[Path]:
        return [] if self.log_dir is None else problemreport.select_log_files(self.log_dir)

    def _report_settings(self) -> dict[str, object]:
        store = self.store
        return {} if store is None else {key: store.value(key) for key in store.allKeys()}

    def _report_cameras(self) -> list[dict[str, object]]:
        """The cameras of the session that runs: the identification (``session.json``) and the
        settings that the camera layer reads now. Without a session the list is empty, and the
        report uses the ``session.json`` of the selected session."""
        info = getattr(self.proxy.session, "info", None)
        cameras: list[dict[str, object]] = []
        for name in ("a", "b"):
            device = (getattr(info, "cameras", None) or {}).get(name)
            settings = self.proxy.camera_settings(name)
            status = self.proxy.camera_status(name)
            if device is None and not settings and status is None:
                continue
            camera: dict[str, object] = {"camera": name}
            for field in ("name", "path", "serial"):
                camera[field] = getattr(device, field, None)
            if status is not None:
                camera |= {"connected": status.connected, "mode": status.mode}
            cameras.append({**camera, "settings": settings})
        return cameras

    def on_calibration_status(self, event: Any) -> None:
        self.status_row.set_calibration(event)

    def on_live_calibration_status(self, event: Any) -> None:
        self.live_calibration = event
        self.update_calibration_warning()

    def update_calibration_warning(self) -> None:
        """The warning stays while the output is on and the live analysis has no full
        calibration. Its tooltip follows the switch "Send estimated values" of the output."""
        self.calibration_warning_bar.show_warning(
            calibration_warning(
                self.live_calibration,
                self.opengolfsim_on,
                self.opengolfsim.settings.allow_estimated,
            )
        )
        # The minimum height of the window has no free space for the bar on a 1366 x 768
        # screen: the radar plot can be lower by the height of the bar while the bar shows.
        # On a larger screen the minimum of the plot has no effect.
        bar = self.calibration_warning_bar
        used = 0
        if bar.warning is not None:
            used = bar.minimumSizeHint().height() + self.centralWidget().layout().spacing()
        self.radar_plot.setMinimumHeight(max(RADAR_LOWEST, self.radar_min_height - used))

    def clear_calibration_warning(self) -> None:
        """The session is gone. Not at ``AppStarted``: the core can give the first states of
        a session before the start is complete."""
        self.live_calibration = None
        self.opengolfsim_on = False
        self.update_calibration_warning()

    # ================================================================== core events

    def tick(self) -> None:
        now = self.proxy.now_ns()
        self.status_row.tick(now)
        self.session_row.tick(now)

    def on_link_status(self, status: Any) -> None:
        old = self.status_row.link_status
        self.status_row.set_link(status)
        if getattr(status, "no_answer", False):
            return  # the warning of the core tells it (design 12): one entry, not two
        if getattr(status, "asked", False):
            return  # the user asked for the close: the message of the core tells it, no warning
        if old is None or (old.connected, old.ready) != (status.connected, status.ready):
            level = "info" if status.connected else "warning"
            self.messages.add(level, "controller", status.text)

    def on_camera_status(self, status: Any) -> None:
        old = self.status_row.cameras.get(status.camera)
        self.status_row.set_camera(status)
        if old is None or old.connected != status.connected:
            level = "info" if status.connected else "warning"
            self.messages.add(level, f"camera {status.camera.upper()}", status.text)

    def on_arm_state(self, arm: Any) -> None:
        self.status_row.set_arm(arm, self.proxy.maybe_armed_until_s)
        self.session_row.set_arm(arm)
        self.tick()

    def on_tee_watch_sent(self, command: Any) -> None:
        """A window sent ``SetTeeWatch``: keep it for the next sessions (not sent by itself)."""
        try:
            save_remembered(self.store, command)
        except Exception as exc:  # the capture continues without the remembered settings
            log.exception("tee watcher settings")
            self.messages.add("warning", "app", f"The tee settings were not stored: {exc}")

    def on_message(self, message: Any) -> None:
        self.messages.add(message.level, message.source, message.text)
        if is_arm_not_sent(message):
            self.status_row.set_arm_not_sent(message.text)

    def on_controller_restarted(self, event: Any) -> None:
        self.messages.add("warning", "controller", event.text)

    def on_shot_started(self, event: Any) -> None:
        self.verdict_bar.set_activity(f"Shot #{event.number:04d}: receiving the data")

    def on_session_ended(self, event: Any) -> None:
        self.messages.add("info", "app", f"Session folder: {event.folder}")

    def on_current_values(self, values: Any) -> None:
        self.mapper.current = {"club": values.club, "ball": values.ball, "player": values.player}
        self.labels_bar.set_current(values.club, values.ball, values.player)

    def on_record_completed(self, event: Any) -> None:
        summary = RecordSummary.from_completed(event)
        self.history.add(summary)
        self.update_sends(self.status_row.opengolfsim)
        self.records[event.number] = event.record
        self.checks_of[event.number] = event.checks
        while len(self.records) > RECORDS_IN_MEMORY:
            old, _ = self.records.popitem(last=False)
            self.checks_of.pop(old, None)
        # The shot data of this record, not of the record before (issue #91). A missed-shot
        # record gets no analysis. Without the live analysis, no result comes.
        if event.kind == "missed":
            entry = no_data_entry(MISSED_TEXT)
        elif not self.proxy.live_analysis:
            entry = no_data_entry(LIVE_OFF_TEXT)
        else:
            entry = PENDING
        self.shot_data[event.number] = entry
        in_history = {s.number for s in self.history.summaries}
        for old in [n for n in self.shot_data if n not in in_history]:
            del self.shot_data[old]
        if event.kind == "missed" and self.verdict_bar.dump_number == event.number:
            self.verdict_bar.clear_dump()
        self.verdict_bar.set_activity("")
        self.show_record(event.number)

    def show_record(self, number: int) -> None:
        """Show a record of the history: complete if it is in memory, else its summary."""
        summary = self.history.summary(number)
        if summary is None:
            return
        self.shown_number = number
        record = self.records.get(number)
        last = self.history.summaries[0].number if self.history.summaries else None
        self.verdict_bar.show_summary(summary, in_memory=record is not None, last_number=last)
        self.shot_data_row.show_entry(number, self.shot_data.get(number, no_data_entry("")))
        if record is None:
            self.image_pair.show_text("the record is not in memory")
            failed = [
                {"name": n, "pass": False, "required": True, "text": "failed"}
                for n in summary.failed
            ]
            self.checks_list.show_checks({"results": failed}, "No failed check")
            self.radar_plot.clear_plot("The record is not in memory.")
            return
        if summary.kind == "missed":
            self.image_pair.show_text("a missed-shot record has no images")
            self.checks_list.show_checks(
                None, f"Missed-shot record: status {summary.status or '-'}"
            )
        else:
            self.image_pair.show_record(record)
            self.checks_list.show_checks(self.checks_of.get(number))
        self.radar_plot.show_record(record)

    def on_labels_changed(self, event: Any) -> None:
        summary = self.history.update_labels(event.number, event.labels, bool(event.queued))
        if summary is not None and self.shown_number == event.number:
            self.verdict_bar.show_labels(summary)
        if event.text:
            self.messages.add("info", "labels", event.text)

    def on_record_written(self, event: Any) -> None:
        if not event.ok:
            self.messages.add("error", "storage", event.text)
        if event.number is None:
            return
        entry = self.shot_data.get(event.number)
        if not event.ok and entry is not None and entry.pending:
            self.set_shot_data(event.number, no_data_entry(NOT_WRITTEN_TEXT))  # no analysis
        summary = self.history.summary(event.number)
        if summary is not None and summary.pending:
            # The writer has the record on the disk: the queued label changes follow it.
            summary = self.history.set_pending(event.number, False)
            if summary is not None and self.shown_number == event.number:
                self.verdict_bar.show_labels(summary)

    def on_analysis_written(self, event: Any) -> None:
        """The live analysis of a record is done, or the record gets no result (issue #91).
        The event of a record that the window does not show is kept for a click on the
        history. It can come after the next record, and during the end of the session."""
        if self.history.summary(event.number) is None:
            return  # the record left the history
        self.set_shot_data(event.number, entry_of_event(event))

    def on_opengolfsim_status(self, status: Any) -> None:
        """The state of the OpenGolfSim output: the badge and the send state of each record
        (issue #425; a send state can come after the next record), and the calibration
        warning (issue #411)."""
        # The control got this status before the window: its last error is the one of the tab.
        self.status_row.set_opengolfsim(status, self.opengolfsim.last_error)
        self.update_sends(status)
        # The calibration warning of issue #411 shows only while the output is on.
        self.opengolfsim_on = bool(status.enabled)
        self.update_calibration_warning()

    def _show_ogs_again(self) -> None:
        """The menu action "Send the last shot again", at each change of the control."""
        again = self.opengolfsim.again.state()
        self.ogs_again_action.setText(again.text)
        self.ogs_again_action.setEnabled(again.enabled)
        self.ogs_again_action.setToolTip(again.tooltip)

    def update_sends(self, status: Any) -> None:
        for send in () if status is None else status.sends:
            self.set_send(send)

    def set_send(self, send: RecordSend) -> None:
        summary = self.history.set_send(send.record, send)
        if summary is not None and self.shown_number == send.record:
            self.verdict_bar.show_send(summary)

    def set_shot_data(self, number: int, entry: ShotDataEntry) -> None:
        self.shot_data[number] = entry
        if self.shown_number == number:
            self.shot_data_row.show_entry(number, entry)

    def on_fault_raised(self, event: Any) -> None:
        window = self.fault_window
        if window is None or not window.isVisible():
            window = FaultWindow(self)
            window.acknowledged.connect(self.on_fault_acknowledged)
            self.fault_window = window
        window.add_fault(event.text, bool(event.power_off))
        window.open()
        window.raise_()
        self.messages.add("error", "controller", event.text)

    def on_fault_acknowledged(self) -> None:
        window = self.fault_window
        power_off = window is not None and window.power_off
        try:
            self.proxy.command(cmd.AcknowledgeFault())
        except Exception as exc:
            log.exception("AcknowledgeFault")
            self.messages.add("error", "app", f"The acknowledgement did not operate: {exc}")
        self.fault_window = None
        self.messages.add("warning", "", fault_closed_text(power_off))

    def on_fault_cleared(self, event: Any) -> None:
        window = self.fault_window
        if window is not None and window.isVisible():
            window.close_without_acknowledge()
        self.fault_window = None
