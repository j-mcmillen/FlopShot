"""The main window (design 10.1 and 11; issues #32, #33, #34).

The window shows the events of the core and sends the user commands. It does no capture
work. All core events arrive through ``AppProxy.events`` in the UI thread.

Keys (design 11): they operate when the main window has the focus and no text field is
active. Exception (safety): Esc always sends ``Stop()`` in the main window, also from a text
field. Esc in a dialog of the main window also sends ``Stop()``; the dialog then gets the key
as usual (the shot browser closes, the fault window stays open). A window that sends
``Stop()`` for Esc itself (the shot browser, ``SENDS_STOP_ON_ESC``) gets no second one. The Stop
button always operates. The Stop path never raises: a failure is shown as a message.
"""

from __future__ import annotations

import itertools
import logging
import re
import time
from collections import OrderedDict
from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from PySide6.QtCore import QEvent, QObject, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QDesktopServices,
    QKeyEvent,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSlider,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from flopshot import problemreport
from flopshot.cameras.rotation import load_rotations
from flopshot.core import commands as cmd
from flopshot.core.referencing import CAPTURE_ONLY_TEXT, NO_RECORD_TEXT
from flopshot.dataset.reference_entry import range_warning, reading_text
from flopshot.output.sendstate import RecordSend, RecordSendState
from flopshot.storage.reference import (
    EMPTY,
    FIELDS,
    MODES,
    VALUES,
    Reference,
    ReferenceSettings,
    State,
)
from flopshot.storage.session import default_data_root
from flopshot.ui import (
    browser_window,
    firmware_view,
    style,
)
from flopshot.ui.board_live_view import MIRROR_NOTE, user_side
from flopshot.ui.bridge import AppProxy
from flopshot.ui.calibration_step import BoardStep, CalibrationStepPage
from flopshot.ui.calibration_warning import CalibrationWarningBar, calibration_warning
from flopshot.ui.camera_step import CameraStepPage
from flopshot.ui.connection_step import ConnectionInputs, ConnectionStepPage
from flopshot.ui.fault_window import FaultWindow
from flopshot.ui.firmware_panel import FirmwareUpdateControl
from flopshot.ui.fit import ElidedButton
from flopshot.ui.focus_step import FocusStep, FocusStepPage, goes_on
from flopshot.ui.history import NO_OUTCOME_REASON, PRESS_SLACK_S, BlockedRow, RecordSummary
from flopshot.ui.hit_state import (
    AFTER_FAULT_TEXT,
    AFTER_POWER_OFF_TEXT,
    RESULT_S,
    S_NS,
    SHOT_WAIT_S,
    BlockedHit,
    HitInputs,
    HitKind,
    LastResult,
    LightPage,
    ShotInWork,
    first_failed_check,
    follow_tee,
    hit_state,
    page_words,
    shows_blocked,
)
from flopshot.ui.keys import VIEW_ACTIONS, Action, ActionMapper, KeyAction, action_for_key
from flopshot.ui.labels_bar import LabelsBar
from flopshot.ui.last_shot import ChecksList, ImagePair
from flopshot.ui.messages import MessagePanel
from flopshot.ui.opengolfsim_panel import OpenGolfSimControl
from flopshot.ui.page_frame import (
    PAGE_OF_ACTION,
    PAGE_TITLES,
    PLAY_ONLY_TEXT,
    SETUP_ACTIONS,
    Page,
    TabBar,
)
from flopshot.ui.page_names import page_names
from flopshot.ui.play_screen import CaptureChecks, ShotColumn
from flopshot.ui.preferences import Preferences, load_arm_time
from flopshot.ui.problem_report import CLOSE_TEXT, ReportSources, open_problem_report, saving_report
from flopshot.ui.profile_window import ProfileControl
from flopshot.ui.radar_plot import RadarPlot
from flopshot.ui.reference_panel import NOTHING_TYPED_TEXT, ReferencePanel
from flopshot.ui.reference_settings import with_changes
from flopshot.ui.session_dialog import SessionDialog, params_of
from flopshot.ui.session_end import SAME_TEXT, SAME_TIP, SessionEndBar, counts_sentence
from flopshot.ui.session_step import SessionStep, SessionStepPage
from flopshot.ui.settings_catalog import SectionKey
from flopshot.ui.settings_page import SettingsPage
from flopshot.ui.setup_light import LightInputs, LightView, SetupLight, light_view
from flopshot.ui.setup_page import SetupPage
from flopshot.ui.setup_steps import (
    TITLES,
    OutputView,
    SetupInputs,
    StepKey,
    StepState,
    setup_mark,
    setup_steps,
)
from flopshot.ui.shot_entry import (
    EARLIER_TEXT,
    LIVE_OFF_TEXT,
    MISSED_TEXT,
    NOT_WRITTEN_TEXT,
    PENDING,
    SESSION_ENDED_TEXT,
    ShotDataEntry,
    calibration_reasons,
    entry_of_event,
    no_data_entry,
)
from flopshot.ui.status import (
    MODE_TEXTS,
    can_be_armed,
    is_arm_not_sent,
    is_unconfirmed,
    seconds_left,
)
from flopshot.ui.step_page import StepPage
from flopshot.ui.stop_path import StopRoute, is_stop_key, send_stop, stop_route
from flopshot.ui.tee_panel import TeePanel
from flopshot.ui.tee_settings import (
    apply_options,
    arm_uses_tee_watcher,
    base_tee_watch,
    event_tee_watch,
    load_remembered,
    only_still_time,
    save_remembered,
)
from flopshot.ui.tee_status import GATE_OPEN_TEXT, tee_indicator
from flopshot.ui.tee_step import TeeStepPage
from flopshot.ui.top_bar import TopBar

log = logging.getLogger(__name__)

#: Records kept in memory with their images and radar data (the history keeps 10 summaries).
RECORDS_IN_MEMORY = 3
COUNTDOWN_INTERVAL_MS = 250
#: The size of the window before it is maximised. The window also fits a 1366 x 768 screen.
DEFAULT_SIZE = (1500, 1000)
#: The space between the rows: the window fits a 1366 x 768 screen (design 10.1).
ROW_SPACING_PX = 3
#: The width of the left column (shot data and history), in parts of 100, and the space between
#: the two columns.
LEFT_PART, COLUMN_SPACING_PX = 58, 8
#: The width of the tee panel in its row, in parts of 100. The capture checks have the rest.
TEE_PART = 50

#: A text of the core about the tee zone of one camera (core/tee.py): the page Setup shows it while
#: the core does not use the zone.
ZONE_MESSAGE = re.compile(r"tee zone of camera ([AB])\b|^Camera ([AB]) does not tell its rotation")

NO_SESSION_TEXT = "No session. Start a session first (menu Session)."
END_TEXT = "End the session? The app sends stop to the controller."
LIGHT_BLOCKED_TEXT = "the light for the pictures was on, thus no shot."
ENDING_TEXT = "The session ends: only Esc (Stop) operates now."

#: After the next ball closed the reference panel under the hands of the user, the keys of the main
#: window rest until no key came for this time (s): an "R" for a side letter must not be the key
#: Ready, and no text goes into another field. Esc always operates.
KEYS_REST_S = 1.0
KEY_AFTER_CLOSE_TEXT = (
    "The keys do not operate: the next ball closed the reference panel while you typed. Wait "
    "1 second, then push the key again."
)

FIELDS_CHANGED_TEXT = (
    "The fields are now the 7 default fields. Type all to get each field. (Page Settings, "
    "section Reference device, Fields.)"
)

#: The minimum height of the buttons (px).
BUTTON_PX = 36

#: The buttons of design 10.1: (action, text, tooltip). The key is first in the text. Ready and
#: Stop are in the safety block of the top bar, the others are in the button bar.
BUTTONS: tuple[tuple[Action, str, str], ...] = (
    (Action.READY, "R  Ready", "Arm the strobe, or extend the arm time (key R)"),
    (Action.STOP, "Esc  Stop", "Disarm the strobe now (key Esc)"),
    (Action.MISSED, "M  Missed shot", "The controller did not see a shot (key M)"),
    (Action.FALSE_TRIGGER, "F  False trigger", "Toggle the false-trigger report (key F)"),
    (Action.BAD_CAPTURE, "B  Bad capture", "Toggle the bad-capture report (key B)"),
    (Action.UNDO, "Ctrl+Z  Undo", "Undo the last label change of the last record"),
)


@dataclass(frozen=True, slots=True)
class _Entry:
    """One entry of the reference panel: the texts of its fields, the units of the typed texts,
    and all its values in a short text."""

    number: int
    texts: dict[str, str]
    units: dict[str, str | None]
    text: str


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


def field_key_text(letter: str, page: str = "Settings") -> str:
    """The message for key R or M while a control of the page Settings or of a step page has the
    focus."""
    text = (
        f"Key {letter} did not operate: a field of the page {page} has the focus. Click beside "
        f"the field, then push {letter} again. (Esc also leaves the field, but it sends Stop.)"
    )
    return f"{text} The button Ready always operates." if letter == "R" else text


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
        #: For the hit state (ui/hit_state.py): the open fault (text, power off), what to do
        #: after a closed fault, the shots in progress and the last result.
        self.open_fault: tuple[str, bool] | None = None
        self.after_fault = ""
        #: The shots and the missed-shot transfers that are not complete, by record number: a shot
        #: can occur during a transfer (docs/controller-link.md, section 7.6).
        self.shots_in_work: dict[int, ShotInWork] = {}
        self.last_result: LastResult | None = None
        #: The last trigger that the closed ball gate blocked, until something newer, and the time
        #: of the last key M that went to the core.
        self.blocked_hit: BlockedHit | None = None
        self.missed_press_ns: int | None = None
        self._last_push_ns: int | None = None  # also a push that the core refused
        #: The text of the problem of the tee watcher until the next arm, or "" (it is no fault).
        self.tee_problem = ""
        #: For the page Setup: the last text of the core about the tee zone of each camera, and if
        #: tee watcher settings wait for the next arm.
        self.zone_texts: dict[str, str] = {}
        self.tee_waits_for_arm = False
        self.close_after_end = False
        self.end_after_start = False
        self.setWindowTitle("FlopShot capture")
        if getattr(proxy, "remembered_tee_watch", None) is None:
            # The tee settings of an earlier session: the windows start an edit from them. A
            # session of the real unit starts with them (``with_kept_settings`` of ui/app.py).
            proxy.remembered_tee_watch = load_remembered(store)
        # The OpenGolfSim output of this run of the app (issue #61): off until the user pushes
        # Connect in the section "OpenGolfSim" of the page Settings, or the option --opengolfsim.
        self.opengolfsim = OpenGolfSimControl(proxy, store, self)
        # The firmware update of the page Settings (issue #195). While it runs, the window
        # does not arm, does not end the session and does not close.
        self.firmware = FirmwareUpdateControl(proxy, store, self)
        self.close_after_update: str | None = None
        # The unit profiles (issue #427): at each session start the control compares the
        # active profile. It sends nothing without a confirmation, and it never arms.
        self.profiles = ProfileControl(proxy, store, self)
        #: The mode that the start-session window shows first (``--opengolfsim``: OpenGolfSim
        #: mode; design 10.3). None: the mode of the last session (issue #593).
        self.new_session_mode: str | None = None
        #: The name of the session that runs or that ended last.
        self.session_name = ""
        #: The page Play showed the end of a session before the start that runs now.
        self._end_shown = False
        #: The newest record number of the session (a shot that starts counts), as the core has it.
        self.last_number: int | None = None
        #: The reference data of the records that changed in this run (issue #140).
        self.references: dict[int, Reference] = {}
        self._reference_requests = itertools.count(1)
        self._undo_requests: set[int] = set()
        #: Request -> the texts of an entry of the panel, until the result of its write.
        self._entries: dict[int, _Entry] = {}
        #: Request -> the record and its state before the change, until its result.
        self._references_before: dict[int, tuple[int, Reference]] = {}
        #: ``auto_open``: a record that waits until the user is done with a text field.
        self._waiting_record: int | None = None
        #: The newest record at the last Stop: it does not open the panel automatically.
        self._no_open_until = 0
        #: The ball gate is open, as the last ``TeeEvent`` that knows it told.
        self._gate_open = False
        #: The keys do not operate until this time (``time.monotonic``): the next ball closed the
        #: reference panel while the user typed. Each key starts the time again.
        self._keys_rest_until = 0.0
        self._keys_rest_told = False
        self._build()
        self._build_menus()
        self._connect_events()
        self.countdown = QTimer(self)
        self.countdown.setInterval(COUNTDOWN_INTERVAL_MS)
        self.countdown.timeout.connect(self.tick)
        self.countdown.start()
        self._leave_timer = QTimer(self)
        self._leave_timer.setSingleShot(True)
        self._leave_timer.timeout.connect(self._leave_control)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self._clear_session_box()
        self.update_session_state()
        self.fit_to_screen()
        if self.prefs.fields_changed:
            self.messages.add("warning", "reference", FIELDS_CHANGED_TEXT)
            self.prefs.fields_changed = False
            self.prefs.save(self.store)  # the change, and its message, come one time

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

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self.messages.window_height_changed(self.height())
        self.tab_bar.set_window_size(self.width(), self.height())

    def _build(self) -> None:
        central = QWidget()
        central.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(ROW_SPACING_PX)
        self.top_bar = TopBar()
        self.tab_bar = TabBar()
        self.calibration_warning_bar = CalibrationWarningBar()
        #: The left column: the header, the shot data panel and the history table.
        self.shot_column = ShotColumn()
        self.shot_header = self.shot_column.header
        self.shot_panel = self.shot_column.panel
        self.history = self.shot_column.history
        self.labels_bar = LabelsBar()
        self.labels_bar.set_lists(self.prefs.clubs, self.prefs.players)
        self.reference_panel = ReferencePanel()
        self.reference_panel.hide()  # until key D (or auto_open) opens it
        self.image_pair = ImagePair()
        self.checks_list = ChecksList()
        self.capture_checks = CaptureChecks(self.checks_list)
        self.radar_plot = RadarPlot()
        self.messages = MessagePanel()
        # One row: the tee panel at the left, the capture checks at the right.
        self.tee_panel = TeePanel()
        self.tee_row = QWidget()
        tee_row = QHBoxLayout(self.tee_row)
        tee_row.setContentsMargins(0, 0, 0, 0)
        tee_row.setSpacing(COLUMN_SPACING_PX)
        tee_row.addWidget(self.tee_panel, TEE_PART)
        tee_row.addWidget(self.capture_checks, 100 - TEE_PART)
        # The right column: the images, this row and the radar plot. The user can move the borders
        # between them.
        self.right_column = QSplitter(Qt.Orientation.Vertical)
        for widget, stretch in (
            (self.image_pair, 36),
            (self.tee_row, 28),
            (self.radar_plot, 36),
        ):
            self.right_column.addWidget(widget)
            self.right_column.setStretchFactor(self.right_column.count() - 1, stretch)
        self.right_column.setSizes([360, 280, 360])
        self.right_column.setChildrenCollapsible(False)
        columns = QHBoxLayout()
        columns.setSpacing(COLUMN_SPACING_PX)
        columns.addWidget(self.shot_column, LEFT_PART)
        columns.addWidget(self.right_column, 100 - LEFT_PART)
        self.play_page = QWidget()
        play = QVBoxLayout(self.play_page)
        play.setContentsMargins(0, 0, 0, 0)
        play.setSpacing(ROW_SPACING_PX)
        play.addLayout(columns, 1)
        # After the end of a session, its bar takes the place of the labels bar.
        self.end_bar = SessionEndBar()
        self.labels_place = QStackedWidget()
        self.labels_place.addWidget(self.labels_bar)
        self.labels_place.addWidget(self.end_bar)
        self.labels_place.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        play.addWidget(self.labels_place)
        play.addWidget(self.reference_panel)
        play.addLayout(self._build_buttons())
        self.setup_page = SetupPage(self.proxy)
        self.session_box = self.setup_page.session_box
        #: The pages (``Page``). The top bar, the calibration warning and the messages are outside:
        #: they are the same on each page.
        self.pages = QStackedWidget()
        self.pages.addWidget(self.play_page)
        #: The list of the steps, and the pages of single steps (issue #613), in one place.
        self.setup_stack = QStackedWidget()
        self.setup_stack.addWidget(self.setup_page)
        self.pages.addWidget(self.setup_stack)
        self.settings_page = SettingsPage(
            self.proxy,
            self.store,
            opengolfsim=self.opengolfsim,
            firmware=self.firmware,
            reference=lambda: self.reference_settings,
            keep_reference=self.keep_reference_settings,
        )
        self.pages.addWidget(self.settings_page)
        self.connection_page = ConnectionStepPage(self.proxy)
        self.setup_light = SetupLight(self.proxy, self)  # one for the step pages with pictures
        self.camera_page = CameraStepPage(self.proxy, self.settings_page, self.setup_light)
        self.tee_page = TeeStepPage(self.proxy, self.setup_light)
        self.focus_step = FocusStep(self.proxy, self)
        self.focus_page = FocusStepPage(self.proxy, self.focus_step, self.store)
        self.board_step = BoardStep(self.proxy, self.focus_step, self)
        self.focus_step.taken = lambda: self.board_step.asked
        self.calibration_page = CalibrationStepPage(
            self.proxy, self.board_step, self.store, self.calibration_root
        )
        self.session_step = SessionStep(self.proxy, self.focus_step, self.board_step, self)
        self.session_page = SessionStepPage(self.proxy, self.session_step, self.calibration_root)
        self.step_pages: dict[StepKey, StepPage] = {
            StepKey.CONNECTION: self.connection_page,
            StepKey.PICTURES: self.camera_page,
            StepKey.FOCUS: self.focus_page,
            StepKey.CAMERA_CALIBRATION: self.calibration_page,
            StepKey.TEE_ZONES: self.tee_page,
            StepKey.SESSION_CALIBRATION: self.session_page,
        }
        for step_page in self.step_pages.values():
            self.setup_stack.addWidget(step_page)
        layout.addWidget(self.top_bar)
        layout.addWidget(self.tab_bar)
        layout.addWidget(self.calibration_warning_bar)
        layout.addWidget(self.pages, 1)
        layout.addWidget(self.messages)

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
            button.setMinimumHeight(BUTTON_PX)
            style.set_font(button, 16, bold=True)
            if action is Action.STOP:
                button.setStyleSheet(style.button_css(style.FAIL))
            elif action is Action.MISSED:
                button.setStyleSheet(style.button_css(style.MISSED))
            button.clicked.connect(lambda _=False, a=action: self.on_button(a))
            self.buttons[action] = button
            if action in (Action.READY, Action.STOP):
                continue  # in the safety block of the top bar
            if action is Action.MISSED:
                # Missed shot gets the free width. No stretch factors: they would make the
                # other buttons narrower than their text when the width is enough.
                policy = button.sizePolicy()
                policy.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
                button.setSizePolicy(policy)
            row.addWidget(button)
        self.top_bar.safety.add_buttons(self.buttons[Action.READY], self.buttons[Action.STOP])
        return row

    def _build_menus(self) -> None:
        bar = self.menuBar()
        session = bar.addMenu("&Session")
        self.start_action = QAction("Start a session...", self)
        self.start_action.triggered.connect(self.start_session_dialog)
        self.same_action = QAction(SAME_TEXT, self)
        self.same_action.setToolTip(SAME_TIP)
        self.same_action.triggered.connect(self.start_same_session)
        self.end_action = QAction("End the session", self)
        self.end_action.triggered.connect(self.end_session_from_menu)
        self.note_action = QAction("Note for the last record (N)", self)
        self.note_action.triggered.connect(self.open_note)
        quit_action = QAction("Quit", self)
        quit_action.triggered.connect(self.close)
        for action in (self.start_action, self.same_action, self.end_action, self.note_action):
            session.addAction(action)
        self._build_reference_menu(session)
        session.addSeparator()
        session.addAction(quit_action)
        # The same actions in the button "Session" of the tab bar.
        self.session_menu = QMenu(self)
        self.session_menu.addAction(self.start_action)
        self.session_menu.addAction(self.end_action)
        self.session_menu.addAction(self.same_action)
        self.session_menu.addMenu(self.mode_menu)
        self.tab_bar.set_menu(self.session_menu)
        tools = bar.addMenu("&Tools")
        self.settings_action = QAction("Settings...", self)
        self.settings_action.triggered.connect(lambda: self.open_settings())
        self.tee_zones_action = QAction("Tee zones...", self)
        self.tee_zones_action.triggered.connect(lambda: self.show_step(StepKey.TEE_ZONES))
        self.focus_action = QAction("Focus of the lenses...", self)
        self.focus_action.triggered.connect(lambda: self.show_step(StepKey.FOCUS))
        # The shot browser opens also without a session and while a session records.
        self.browser_action = QAction("Shot browser...", self)
        self.browser_action.triggered.connect(self.open_browser)
        self.camera_calibration_action = QAction("Camera calibration...", self)
        self.camera_calibration_action.triggered.connect(
            lambda: self.show_step(StepKey.CAMERA_CALIBRATION)
        )
        self.calibration_action = QAction("Session calibration...", self)
        self.calibration_action.triggered.connect(
            lambda: self.show_step(StepKey.SESSION_CALIBRATION)
        )
        tools.addAction(self.settings_action)
        self.profile_action = QAction("Unit profile...", self)
        self.profile_action.triggered.connect(self.open_profiles)
        tools.addAction(self.profile_action)
        tools.addAction(self.tee_zones_action)
        tools.addAction(self.focus_action)
        tools.addAction(self.camera_calibration_action)
        tools.addAction(self.calibration_action)
        tools.addAction(self.browser_action)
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
        # The same action object as the button of the OpenGolfSim section (issue #425).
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

    def _build_reference_menu(self, session: Any) -> None:
        """Menu Session: the mode and the settings of the reference data (issue #140)."""
        self.mode_menu = session.addMenu("Mode")
        group = QActionGroup(self)
        self.mode_actions: dict[str, QAction] = {}
        for mode in MODES:
            action = QAction(MODE_TEXTS[mode], self)
            action.setCheckable(True)
            action.triggered.connect(lambda _=False, m=mode: self.on_mode_selected(m))
            group.addAction(action)
            self.mode_menu.addAction(action)
            self.mode_actions[mode] = action
        self.reference_settings_action = QAction("Reference data settings...", self)
        self.reference_settings_action.triggered.connect(
            lambda: self.open_settings(SectionKey.REFERENCE)
        )
        session.addAction(self.reference_settings_action)

    def _connect_events(self) -> None:
        ev = self.proxy.events
        ev.link_status.connect(self.on_link_status)
        ev.arm_state.connect(self.on_arm_state)
        ev.camera_status.connect(self.on_camera_status)
        ev.record_completed.connect(self.on_record_completed)
        ev.record_written.connect(self.on_record_written)
        ev.dump_progress.connect(self.shot_header.show_dump)
        ev.labels_changed.connect(self.on_labels_changed)
        ev.current_values.connect(self.on_current_values)
        ev.disk_status.connect(self.top_bar.set_disk)
        ev.message.connect(self.on_message)
        ev.session_counts.connect(self.session_box.set_counts)
        ev.session_continued.connect(self.on_session_continued)
        ev.fault_raised.connect(self.on_fault_raised)
        ev.fault_cleared.connect(self.on_fault_cleared)
        ev.session_ended.connect(self.on_session_ended)
        ev.controller_restarted.connect(self.on_controller_restarted)
        ev.shot_started.connect(self.on_shot_started)
        ev.app_started.connect(self.on_app_started)
        ev.app_ended.connect(self.on_app_ended)
        ev.tee_event.connect(self.on_tee_event)
        ev.tee_watch_sent.connect(self.on_tee_watch_sent)
        ev.tee_watch_problem.connect(self.on_tee_watch_problem)
        ev.trigger_blocked.connect(self.on_trigger_blocked)
        ev.analysis_written.connect(self.on_analysis_written)
        ev.calibration_status.connect(self.on_calibration_status)
        ev.live_calibration_status.connect(self.on_live_calibration_status)
        ev.opengolfsim_status.connect(self.on_opengolfsim_status)
        self.opengolfsim.changed.connect(self.update_calibration_warning)
        ev.mode_changed.connect(self.on_mode_changed)
        ev.reference_settings_changed.connect(self.on_reference_settings)
        ev.reference_changed.connect(self.on_reference_changed)
        ev.reference_loaded.connect(self.on_reference_loaded)
        ev.reference_count.connect(self.session_box.set_reference_count)
        ev.dump_progress.connect(self.on_dump_progress)
        panel = self.reference_panel
        panel.save_requested.connect(self.save_reference)
        panel.no_reading_requested.connect(self.send_no_reading)
        panel.undo_requested.connect(self.undo_reference)
        panel.leave_requested.connect(self.on_reference_leave)
        panel.clicked.connect(self.on_reference_clicked)
        panel.left.connect(self.settle_reference_panel)
        self.opengolfsim.turned_off.connect(
            lambda text: self.messages.add("warning", "opengolfsim", text)
        )
        self.tab_bar.page_requested.connect(lambda page: self.show_page(Page(page)))
        self.setup_page.action_requested.connect(self.on_setup_action)
        for step_page in self.step_pages.values():
            step_page.action_requested.connect(self.on_setup_action)
            step_page.back_requested.connect(lambda: self.show_page(Page.SETUP))
        self.settings_page.reported.connect(
            lambda level, text: self.messages.add(level, "settings", text)
        )
        self.tee_page.reported.connect(
            lambda level, text: self.messages.add(level, "tee zones", text)
        )
        self.settings_page.question_asked.connect(lambda: self._switch_page(Page.SETTINGS))
        self.settings_page.counted.connect(self.tab_bar.show_changes)
        self.settings_page.profiles_requested.connect(self.open_profiles)
        self.opengolfsim.changed.connect(self.update_setup)
        self.setup_light.changed.connect(self.update_hit_state)
        self.focus_step.changed.connect(self.update_setup)
        self.board_step.changed.connect(self.update_setup)
        self.session_step.changed.connect(self.update_setup)
        for page in (self.focus_page, self.calibration_page, self.session_page):
            page.reported.connect(lambda text: self.messages.add("info", "calibration", text))
        self.top_bar.reconnect.connect(self.reconnect)
        self.top_bar.calibration_clicked.connect(self.on_calibration_mark)
        self.top_bar.banner.action_requested.connect(self.on_banner_action)
        self.end_bar.same_requested.connect(self.start_same_session)
        self.end_bar.start_requested.connect(self.start_session_dialog)
        self.labels_bar.current_changed.connect(self.on_current_selected)
        self.labels_bar.apply_requested.connect(
            lambda: self.on_button(Action.APPLY)  # same as key L
        )
        self.labels_bar.note_entered.connect(self.on_note_entered)
        self.history.selected.connect(self.show_record)
        self.firmware.report.connect(lambda level, text: self.messages.add(level, "firmware", text))
        self.firmware.finished.connect(self.on_firmware_finished)
        self.profiles.report.connect(
            lambda level, text: self.messages.add(level, "unit profile", text)
        )

    # ================================================================== the pages (#593)

    @property
    def page(self) -> Page:
        return Page(self.pages.currentIndex())

    def show_page(
        self, page: Page, then: Callable[[], None] | None = None, *, step: StepKey | None = None
    ) -> None:
        """Show a page, then run ``then``. This is only a change of the view: no command goes to the
        core. With changes on the page Settings that are not applied, or tee zones that are not
        saved, the page asks first: the other page shows after the answer (issues #599, #623).
        ``step``: the page of this step in the page Setup, else the list of the steps."""

        def go() -> None:
            self._switch_page(page)
            self._show_step_page(step)
            if then is not None:
                then()

        if self.step_page is StepKey.TEE_ZONES and step is not StepKey.TEE_ZONES:
            what = "go to another page of the setup"
            if page is not Page.SETUP:
                what = f"go to the page {PAGE_TITLES[page]}"
            if not self.tee_page.leave(what, lambda: self.show_page(page, then, step=step)):
                return
        leaves = self.page is Page.SETTINGS and page is not Page.SETTINGS
        if not leaves or self.settings_page.leave(f"go to the page {PAGE_TITLES[page]}", go):
            go()

    @property
    def step_page(self) -> StepKey | None:
        """The step whose page is in the place of the list of the page Setup, or None: the list."""
        shown = self.setup_stack.currentWidget()
        return next((key for key, page in self.step_pages.items() if page is shown), None)

    def show_step(self, key: StepKey) -> None:
        """The page of one step (issue #613), inside the page Setup. It sends nothing."""
        self.show_page(Page.SETUP, step=key)

    def _show_step_page(self, key: StepKey | None) -> None:
        if key is not self.step_page:
            page = self.setup_page if key is None else self.step_pages[key]
            self.setup_stack.setCurrentWidget(page)
            self.centralWidget().setFocus()  # no hidden field keeps the keys
            self.update_setup()

    def _switch_page(self, page: Page) -> None:
        """The focus goes to the window: the keys operate, and no hidden field takes them."""
        if page is not self.page:
            self.pages.setCurrentIndex(int(page))
            self.tab_bar.show_page(page)
            self.centralWidget().setFocus()
            self.update_setup()  # the page shows values that the page Play does not need
            if page is Page.PLAY:
                self.setup_page.mark(None)
                self.open_waiting_record()

    def open_note(self) -> None:
        """Menu Session: the note field is on the page Play."""
        self.show_page(Page.PLAY, lambda: self.do_action(KeyAction(Action.NOTE)))

    # ================================================================== the page Setup (#593)

    def update_setup(self) -> None:
        """Calculate the steps from the last events (ui/setup_steps.py), and show them and the
        mark of the tab. This only reads: no command goes to the core."""
        bar, proxy, output = self.top_bar, self.proxy, self.opengolfsim
        shows = self.page is Page.SETUP
        base, source = base_tee_watch(proxy)
        steps = setup_steps(
            SetupInputs(
                proxy.state,
                bar.link_status,
                bar.cameras,
                {c: proxy.camera_settings(c) for c in ("a", "b")} if shows else {},
                load_rotations(self.store) if shows else {},
                bar.cal_status,
                self.live_calibration,
                bar.tee,
                source == "remembered" and bool(base.config.zones),
                self.zone_texts,
                self.tee_waits_for_arm,
                OutputView(
                    output.wanted,
                    output.connection(),
                    output.settings.host,
                    output.settings.port,
                    output.reason,
                    output.capture_mode,
                ),
                bar.arm,
                self.camera_page.changes() if shows else 0,
                getattr(self.setup_light.event, "state", "") == "on",
                self.focus_step.done,
            )
        )
        self.setup_page.show_steps(steps)
        self.setup_page.pictures.set_tee(bar.tee, can_be_armed(bar.arm))
        if self.step_page is StepKey.CONNECTION:
            self._update_connection()
        elif self.step_page is StepKey.PICTURES:
            self._update_camera_page()
        elif self.step_page is StepKey.TEE_ZONES:
            self._update_tee_page()
        elif self.step_page is StepKey.FOCUS:
            state, connected = self._arm_page_state()
            self.focus_page.show_state(self.focus_page.inputs(state), connected)
        elif self.step_page is StepKey.CAMERA_CALIBRATION:
            state, _ = self._arm_page_state()
            self.calibration_page.show_state(self.calibration_page.inputs(state))
        elif self.step_page is StepKey.SESSION_CALIBRATION:
            state, _ = self._arm_page_state()
            trigger = "trigger" in self._camera_modes()
            self.session_page.show_state(self.session_page.inputs(state, trigger))
        mark = setup_mark(proxy.state, steps)
        self.tab_bar.show_mark(mark.text, mark.colour, mark.tooltip)

    def _update_connection(self) -> None:
        bar, page = self.top_bar, self.connection_page
        info = getattr(self.proxy.session, "info", None)
        devices = getattr(info, "cameras", None) or {}
        page.show_state(
            ConnectionInputs(
                self.proxy.state,
                bar.link_status,
                bar.cameras,
                devices,
                page.errors,
                can_be_armed(bar.arm),
            )
        )

    def _light_view(self) -> LightView:
        """The words of the light, for the step page that shows."""
        bar, link, light = self.top_bar, self.top_bar.link_status, self.setup_light
        unconfirmed = bar.arm is not None and is_unconfirmed(bar.arm)
        return light_view(
            LightInputs(
                self.proxy.state,
                link is not None and link.connected and link.ready,
                self.firmware.busy,
                light.looking,
                light.held,
                light.event,
                can_be_armed(bar.arm) and not unconfirmed,
                unconfirmed,
                light.gone,
            )
        )

    def _update_tee_page(self) -> None:
        light = self.setup_light
        self.tee_page.show_light(
            self._light_view(),
            live=light.on or light.looking,
            lit=light.on,
            trigger="trigger" in self._camera_modes(),
            running=self.proxy.state == "running",
        )

    def _camera_modes(self) -> list[Any]:
        return [getattr(status, "mode", None) for status in self.top_bar.cameras.values()]

    def _arm_page_state(self) -> tuple[dict[str, Any], dict[str, bool]]:
        """For the three pages with a button that arms (``FocusInputs``), and the cameras that are
        connected."""
        bar, link, arm = self.top_bar, self.top_bar.link_status, self.top_bar.arm
        connected = {c: bool(getattr(s, "connected", False)) for c, s in bar.cameras.items()}
        lost = [c.upper() for c, there in connected.items() if not there]
        state = {
            "session": self.proxy.state,
            "connected": link is not None and link.connected and link.ready,
            "firmware_busy": self.firmware.busy,
            "camera_problem": f"Camera {' and '.join(lost)}: not connected." if lost else "",
            "armed": can_be_armed(arm),
            "unconfirmed": arm is not None and (is_unconfirmed(arm) or arm.state == "stopped"),
            "seconds": None if arm is None else seconds_left(arm.arm_end_ns, self.proxy.now_ns()),
            "can_arm": arm is not None and arm.can_arm,
            "no_arm": "" if arm is None else arm.reason,
            "tee_arm": goes_on(arm, bar.tee),
            "gate_closed": arm is not None and arm.step is not None,
            "session_busy": self.session_step.busy,
            "session_active": self.session_step.active,
        }
        return state, connected

    def end_page_light(self, fault: bool = False) -> None:
        """The user does not look at the step page any more: its light, its cameras, its focus step,
        its pictures of the board and its session calibration end. Each of them sends its end one
        time, and nothing without a start. The last three send their end again if the core did not
        confirm the first one. The state "session calibration" of the core stays (issue #655).
        In a pause and after a refused result, the core keeps the pictures of the board. ``fault``:
        the window of a fault opened by itself: it also keeps the pictures of a cycle that runs."""
        self.setup_light.release()
        self.focus_step.release()
        if fault:
            self.board_step.fault()
            self.session_step.fault()
        else:
            self.board_step.leave()
            self.session_step.leave()

    def light_page(self) -> LightPage | None:
        """The step page that has the cameras for its pictures."""
        key = self.step_page
        if not self.setup_light.held or key is None:
            return None
        return LightPage(TITLES[key], self.setup_light.looking)

    def _update_camera_page(self) -> None:
        bar = self.top_bar
        self.camera_page.pictures.set_tee(bar.tee, can_be_armed(bar.arm))
        self.camera_page.pictures.set_live(self.setup_light.on)
        self.camera_page.show_light(self._light_view())

    def on_setup_action(self, _key: StepKey, action: str) -> None:
        """The button of a step: the same functions as the menus and the page Settings. None of
        them arms or triggers. "Switch off" of the tee watcher makes the core stop the strobe when
        the present arm uses it. A button that sends a command sends the
        user activity first, as the other buttons of the window (design 9.1)."""
        if action.startswith("reconnect:"):
            self.reconnect(action.partition(":")[2])
            return
        does: dict[str, Callable[[], Any]] = {
            "start_session": self.start_session_dialog,
            "connection": lambda: self.show_step(StepKey.CONNECTION),
            "controller": lambda: self.open_settings(SectionKey.TRIGGER),
            "cameras": lambda: self.open_settings(SectionKey.CAMERAS),
            "pictures": lambda: self.show_step(StepKey.PICTURES),
            "camera_calibration": lambda: self.show_step(StepKey.CAMERA_CALIBRATION),
            "session_calibration": lambda: self.show_step(StepKey.SESSION_CALIBRATION),
            "focus": lambda: self.show_step(StepKey.FOCUS),
            "tee_zones": lambda: self.show_step(StepKey.TEE_ZONES),
            "tee_on": lambda: self.switch_tee_watcher(True),
            "tee_off": lambda: self.switch_tee_watcher(False),
            "output": self.switch_output,
        }
        does[action]()
        self.update_setup()

    def switch_tee_watcher(self, on: bool) -> None:
        """The switch of the step "Tee watcher": the path of "Tee watcher on" in the page
        Settings (``tee_settings.apply_options``), with the values in use now."""
        config = base_tee_watch(self.proxy)[0].config
        result = apply_options(
            self.proxy,
            self.store,
            self._send_after_activity,
            on,
            config.lit,
            config.still_s,
            armed=can_be_armed(self.top_bar.arm),
        )
        self.messages.add("info" if result.done else "warning", "tee watcher", result.text)

    def _send_after_activity(self, command: Any) -> bool:
        """``UserActivity()``, then the command. False: no session."""
        return all(self.proxy.command(c) is not False for c in (cmd.UserActivity(), command))

    def switch_output(self) -> None:
        """The button of the step "OpenGolfSim": the path of the button "Connect" of the page
        Settings, with the stored values."""
        if self.opengolfsim.wanted:
            self.opengolfsim.turn_off(activity=True)
        else:
            self.opengolfsim.turn_on(self.opengolfsim.settings, activity=True)
        if self.opengolfsim.notice:
            self.messages.add("info", "opengolfsim", self.opengolfsim.notice)

    # ================================================================== keys and buttons

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt name)
        kind = event.type()
        if kind in (QEvent.Type.Show, QEvent.Type.WindowActivate) and self._is_other_window(obj):
            # The user looks at that window now, not at the pictures: it opens, or it was open and
            # comes to the front. A window that does not show is not in front.
            if isinstance(obj, FaultWindow):  # it opens without a click of the user
                self.end_page_light(fault=True)
            elif kind == QEvent.Type.Show or (isinstance(obj, QWidget) and obj.isVisible()):
                self.end_page_light()
            return False
        if kind == QEvent.Type.MouseButtonRelease and isinstance(obj, QWidget):
            if self.control_of(obj) is not None:
                self._leave_timer.start(0)  # after the control had its click
            return False
        if kind == QEvent.Type.MouseButtonPress and isinstance(obj, QWidget):
            if obj.window() is self:
                self._keys_rest_until = 0.0  # the user looks at the window: the keys operate
            return False
        if kind == QEvent.Type.ShortcutOverride and isinstance(obj, QWidget):
            if self._key_rests(obj, event):
                event.accept()  # no shortcut of a menu: the key press comes next
                return True
            return False
        if kind != QEvent.Type.KeyPress or not isinstance(obj, QWidget):
            return False
        assert isinstance(event, QKeyEvent)
        route = stop_route(self, obj, event)  # the one Stop path of the windows (stop_path.py)
        if route is StopRoute.OWN:
            self.send_stop()
            self._no_automatic_open()
            self.settings_page.stay()  # the question of the page: the changes stay
            if self.tee_page.asking:
                self.tee_page.stay()
            focus = QApplication.focusWidget()
            in_field = is_text_field(focus) or self.control_of(focus) is not None
            if in_field and focus is not None and focus.window() is self:
                focus.clearFocus()
                self.centralWidget().setFocus()
            return True
        if route is StopRoute.DIALOG:
            self.send_stop()  # the dialog gets the key too (for example to close)
            self._no_automatic_open()
            if self.control_of(obj) is not None:
                self._leave_timer.start(0)  # an open list of the page: it closes now
            return False
        if route is StopRoute.OTHER:
            return False
        if self._key_rests(obj, event):
            self._rest_keys()
            if not self._keys_rest_told:
                self._keys_rest_told = True
                self.messages.add("info", "reference", KEY_AFTER_CLOSE_TEXT)
            return True
        key_action = action_for_key(event.key(), event.modifiers())
        if key_action is None:
            return False
        focus = QApplication.focusWidget()
        in_page = self.control_of(obj) is not None
        if in_page or (obj.window() is self and self.control_of(focus) is not None):
            # Safety: while a control of the page Settings or of a step page has the focus, only Esc
            # operates (design 11). The rule is the place of the control, not its kind: a letter
            # that selects an entry of a choice must not arm.
            popup = QApplication.activePopupWidget()
            first = focus if popup is None else popup.focusWidget() or popup
            if obj is first and not event.isAutoRepeat():  # not again at each parent
                self._tell_field_has_the_key(key_action.action)
            return False
        if obj.window() is not self:
            return False
        # A text field of the main window takes the key. The focus widget of another window
        # (for example the hidden start-session dialog, which the platform can report as
        # active for a short time) does not stop the key of the main window.
        if is_text_field(obj) or (
            focus is not None and focus.window() is self and is_text_field(focus)
        ):
            return False
        if event.isAutoRepeat():
            return True  # a held key sends its command one time
        self.do_action(key_action)
        return True

    def _key_rests(self, obj: QWidget, event: QEvent) -> bool:
        """A key of this window that must do nothing: the next ball closed the reference panel, and
        the user did not stop to type. Esc is never such a key."""
        return (
            time.monotonic() < self._keys_rest_until
            and obj.window() is self
            and not is_stop_key(event)
        )

    def _rest_keys(self) -> None:
        self._keys_rest_until = time.monotonic() + KEYS_REST_S

    def _is_other_window(self, obj: QObject) -> bool:
        """A window or a dialog of the app that is not this one. A menu, the list of a choice and a
        tooltip are none."""
        kinds = (Qt.WindowType.Window, Qt.WindowType.Dialog, Qt.WindowType.Sheet)
        return (
            isinstance(obj, QWidget)
            and obj is not self
            and obj.isWindow()
            and obj.windowType() in kinds
        )

    def control_of(self, widget: QWidget | None) -> QWidget | None:
        """``widget`` if it is a control of the page Settings or of a step page, else None."""
        for page in (self.settings_page, *self.step_pages.values()):
            if (control := page.control_of(widget)) is not None:
                return control
        return None

    def _tell_field_has_the_key(self, action: Action) -> None:
        """The user possibly wanted to arm or to record a missed shot: tell why it did not occur.
        The same message does not come again while it is the newest one."""
        letter = {Action.READY: "R", Action.MISSED: "M"}.get(action)
        if letter is not None:
            step = self.step_page if self.page is Page.SETUP else None
            text = field_key_text(letter, "Settings" if step is None else TITLES[step])
            if not self.messages.line.text().endswith(text):
                self.messages.add("warning", "", text)

    def _leave_control(self) -> None:
        """After a click on a control of the page Settings or of a step page: a choice, a check box
        or a button needs no focus any more, thus the keys (R) operate again. Each other control
        keeps it."""
        if QApplication.activePopupWidget() is not None:  # the list of the choice is open
            self._leave_timer.start(20)
            return
        focus = QApplication.focusWidget()
        control = self.control_of(focus)
        if isinstance(control, QAbstractButton | QAbstractSlider) or (
            isinstance(control, QComboBox) and not control.isEditable()
        ):
            self.centralWidget().setFocus()

    def on_button(self, action: Action) -> None:
        self.do_action(KeyAction(action))
        self.centralWidget().setFocus()

    def send_stop(self) -> None:
        """Stop: only ``Stop()``, never an activity before it (keys.py). Never raises: Esc
        and the Stop button must always operate, also after an error elsewhere. The main
        window shows no text when Stop is sent: the arm state shows it."""
        result = send_stop(self.proxy)
        try:
            self.board_step.user_stop()  # after it: a start that waits does not go on
            self.session_step.user_stop()
        except Exception:
            log.exception("Stop: the calibration steps")
        if result.level == "error":
            self.messages.add("error", "app", result.text)
        elif not result.sent:
            self.messages.add(result.level, "", result.text)

    def do_action(self, key_action: KeyAction) -> None:
        """The commands of a key or a button (UserActivity first, except Stop)."""
        if key_action.action is Action.STOP:
            self.send_stop()
            self._no_automatic_open()
            return
        if key_action.action in VIEW_ACTIONS:
            self.show_page(PAGE_OF_ACTION[key_action.action])
            return
        if self.page is not Page.PLAY and key_action.action not in SETUP_ACTIONS:
            self.messages.add("info", "", PLAY_ONLY_TEXT)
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
            self.top_bar.set_arm_not_sent("")  # a new request: the old reason ends
            self.update_hit_state()
        sent = [self.proxy.command(c) for c in commands]
        if commands and not all(sent):
            self.messages.add("info", "", self._not_sent_text())
        if key_action.action is Action.MISSED and commands and all(sent):
            self._last_push_ns = self.proxy.now_ns()
            # The core refuses a push while a transfer runs: it is for no hit.
            if not self._transfer_runs():
                self.missed_press_ns = self._last_push_ns
        if key_action.action is Action.NOTE:
            # SetNote goes to the last record (core): show the note of that record. A record that
            # is not complete is not in the history: the field starts empty.
            last = None if self.last_number is None else self.history.summary(self.last_number)
            self.labels_bar.open_note(last.note if last and last.note else "")
        elif key_action.action is Action.REFERENCE and all(sent):
            self.open_reference_panel()
        elif key_action.action is Action.NO_READING and all(sent):
            self.send_no_reading(self.reference_number(), activity=False)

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
        self.open_waiting_record()

    # ================================================================== reference data (#140)

    @property
    def capture_mode(self) -> bool:
        return self.proxy.mode == "capture"

    @property
    def reference_settings(self) -> ReferenceSettings:
        return self.proxy.reference_settings or self.prefs.reference

    def reference_number(self) -> int | None:
        """The record of key D and of key Ctrl+D: the record that the title of the panel shows.
        This is the last record, but a typed text that is not saved keeps the panel at its
        record. Without the panel: the last record."""
        panel = self.reference_panel
        if panel.isHidden() or panel.number is None:
            return self.last_number
        return panel.number

    def _show_reference_row(self, on: bool) -> None:
        """Show or hide the panel. Its height comes from the list of the messages."""
        panel = self.reference_panel
        # ``setVisible`` does the layout at once: the window must not become higher for a moment.
        if on:
            self.messages.give_height(panel.minimumSizeHint().height() + ROW_SPACING_PX)
        panel.setVisible(on)
        if not on:
            self.messages.give_height(0)

    def open_reference_panel(self, key: str | None = None, *, asks: bool = False) -> None:
        """Key D: the panel for ``reference_number()``, with the focus in a field. ``asks``: the
        app opens it for a new record (``auto_open``)."""
        if not self.capture_mode:
            self.messages.add("info", "reference", CAPTURE_ONLY_TEXT)
            return
        number = self.reference_number()
        if number is None:
            self.messages.add("info", "reference", NO_RECORD_TEXT)
            return
        if number == self.last_number:
            self._waiting_record = None
        self.show_reference(number)
        self._show_reference_row(True)
        panel = self.reference_panel
        panel.open(key, asks=asks)
        self._show_closes(self.top_bar.tee)

    def _show_closes(self, tee: Any) -> None:
        """The text "Closes at the next ball." is true only while the tee watcher operates and the
        ball gate is closed and known: then the next ball opens it."""
        closed = tee is not None and tee.enabled and tee.gate == "closed" and tee.gate_known
        self.reference_panel.show_closes(closed and self.reference_settings.auto_open)

    def show_reference(
        self, number: int, *, keep_typed: bool = True, texts: dict[str, str] | None = None
    ) -> None:
        reference = self.references.get(number)
        state = None if reference is None else reference.state
        self.reference_panel.show_record(
            number, state, self.reference_settings, keep_typed=keep_typed, texts=texts
        )

    def settle_reference_panel(self) -> None:
        """A panel without a typed text goes to the last record at once: thus its title, key D
        and key Ctrl+D always agree."""
        panel, last = self.reference_panel, self.last_number
        if panel.isHidden() or panel.typed or last is None or panel.number in (None, last):
            return
        active = panel.active
        self.show_reference(last)
        if active:
            panel.open()

    def unsaved_reference_text(self) -> str:
        """The typed text of the panel that is not saved, for the end of the session, or ``""``."""
        panel = self.reference_panel
        if panel.number is None or not panel.typed:
            return ""
        return f"record #{panel.number:04d}: {panel.fields.typed_text()}"

    def hide_reference_panel(self) -> None:
        """No session, or not in capture mode: no text stays in the panel."""
        unsaved = self.unsaved_reference_text()
        if unsaved:
            self.messages.add("warning", "reference", f"The typed text was not saved, {unsaved}")
        if self.reference_panel.active:
            self.centralWidget().setFocus()
        self.reference_panel.reset()
        self._show_reference_row(False)
        self._waiting_record = None

    def _no_automatic_open(self) -> None:
        """After Stop: the record that waits, and the record of a shot that is in work, do not
        take the focus. The keys of the main window operate."""
        self._waiting_record = None
        self._no_open_until = self.last_number or 0

    def on_reference_clicked(self, key: str) -> None:
        """A click on a field: as key D, but the clicked field gets the focus."""
        if self.proxy.state != "running":
            self.messages.add("info", "", self._not_sent_text())
            self.centralWidget().setFocus()
            return
        self.proxy.command(cmd.UserActivity())
        self.open_reference_panel(key=key)

    def _send_reference(self, command: Any, *, activity: bool = True) -> bool:
        """``UserActivity()``, then the command. False: not sent (the panel keeps its texts)."""
        try:
            ok = not activity or self.proxy.command(cmd.UserActivity())
            ok = bool(ok) and bool(self.proxy.command(command))
        except Exception as exc:
            log.exception("reference data")
            self.messages.add("error", "app", f"The command did not operate: {exc}")
            return False
        if not ok:
            self.messages.add("info", "", self._not_sent_text())
            self.reference_panel.set_status(f"Not saved. {self._not_sent_text()}", "error")
        return ok

    def save_reference(self, number: int, values: Any) -> None:
        """Enter in the panel: the values go to the record that the title of the panel shows."""
        if self._enter_reference(number, values):
            self.leave_reference_panel()

    def _enter_reference(self, number: int, values: Any, *, activity: bool = True) -> bool:
        """Send the values of the panel. False: not sent (the panel keeps its texts)."""
        request, fields = next(self._reference_requests), self.reference_panel.fields
        if not self._send_reference(cmd.EnterReference(values, request, number), activity=activity):
            return False
        text = reading_text(State(VALUES, values=values), limit=len(FIELDS))
        self._entries[request] = _Entry(number, fields.texts(), fields.typed_units(), text)
        fields.mark_sent()
        return True

    def _follow_gate(self, event: Any) -> None:
        """Find each opening of the ball gate. Only ``ball present`` of the core opens it, and the
        core sends it only when the tee watcher found a ball at rest in the zones (design 7.3).
        Thus each opening is a detected ball. A doubt about the gate (``gate_known``) is no
        opening."""
        if event.gate != "open":
            self._gate_open = False
        elif event.gate_known and not self._gate_open:
            self._gate_open = True
            self.on_ball_detected()

    def on_ball_detected(self) -> None:
        """The next ball is on the tee. With ``auto_open`` the reference panel closes, and the app
        saves the valid values (owner decision, issue #691). Then it opens for a record that waited.
        This is no action of the user: it sends no ``UserActivity``, thus it does not extend the
        arm time."""
        if not (self.reference_settings.auto_open and self.capture_mode):
            return
        if self.proxy.state != "running":
            return
        panel = self.reference_panel
        if not panel.isHidden() and panel.number is not None:
            if panel.typed and not self._save_valid_reference(panel.number):
                return  # not sent: the panel keeps the texts
            panel.reset_texts()
            if panel.active:
                self._keys_rest_told = False
                self._rest_keys()
                self.centralWidget().setFocus()
            self._show_reference_row(False)
        if not is_text_field(self.focusWidget()):  # else it opens after the note
            self.open_waiting_record()

    def _save_valid_reference(self, number: int) -> bool:
        """Save the typed values that are correct, and tell each text that is not saved. False: the
        command was not sent."""
        part, name = self.reference_panel.fields.collect_valid(), f"#{number:04d}"
        if part.values is not None:
            if not self._enter_reference(number, part.values, activity=False):
                return False
            if part.warnings:
                text = f"{name}: {' '.join(part.warnings.values())}"
                self.messages.add("warning", "reference", text)
        if part.refused:
            texts = ", ".join(f"{FIELDS[k].title.lower()} {t!r}" for k, t in part.refused.items())
            # Key D opens the last record: it is right only for this one, and only until a new one.
            again = (
                "To type it again, push D before the next shot. After it, use the shot browser."
                if number == self.last_number
                else "Use the shot browser to type it again."
            )
            text = f"Not saved for record {name}, not a value: {texts}. {again}"
            self.messages.add("warning", "reference", text)
        elif part.values is None:
            text = f"{name}: the fields have no new value. The stored data did not change."
            self.messages.add("info", "reference", text)
        return True

    def send_no_reading(self, number: int | None, *, activity: bool = True) -> None:
        """Ctrl+D, or the button of the panel: "no reading" for the record."""
        if not self.capture_mode and self.proxy.state == "running":
            self.messages.add("info", "reference", CAPTURE_ONLY_TEXT)
            return
        request = next(self._reference_requests)
        command = cmd.EnterReference(None, request, number)
        if self._send_reference(command, activity=activity) and number is not None:
            if number == self.reference_panel.number:  # the typed texts are not for this record
                self.reference_panel.reset_texts()
            self.leave_reference_panel()

    def undo_reference(self) -> None:
        """Ctrl+Z in a field of the panel (the focus stays in the field), or its button: for the
        record that the title of the panel shows."""
        request = next(self._reference_requests)
        self._undo_requests.add(request)
        self._send_reference(cmd.UndoReference(request, self.reference_panel.number))

    def on_reference_leave(self) -> None:
        """Enter with all the fields empty: nothing is written, and the panel hides."""
        self.reference_panel.reset_texts()
        self.reference_panel.set_status(NOTHING_TYPED_TEXT)
        self.messages.add("info", "reference", NOTHING_TYPED_TEXT)
        self.centralWidget().setFocus()
        self._show_reference_row(False)
        self.open_waiting_record()

    def leave_reference_panel(self) -> None:
        """The focus goes back to the main window: the letter keys operate again. The panel goes
        to the last record, and opens for it if a record waited (``auto_open``)."""
        self.centralWidget().setFocus()
        self.settle_reference_panel()
        self.open_waiting_record()

    def open_waiting_record(self) -> None:
        if self.reference_panel.typed or self.page is not Page.PLAY:
            return  # the record waits until the typed text is saved, or the page Play shows
        number, self._waiting_record = self._waiting_record, None
        if number is not None and self.capture_mode and self.proxy.state == "running":
            self.open_reference_panel(asks=True)

    def record_seen(self, number: int) -> None:
        """A record has its number. A panel without a typed text goes to the newest record, so
        that its title and its empty fields are for the shot that the user sees. A typed text
        that is not saved keeps the panel at the record of its title, also without the focus."""
        if self.last_number is not None and number <= self.last_number:
            return
        self._set_last_number(number)
        panel = self.reference_panel
        if panel.isHidden() or panel.number is None or not panel.typed:
            self.settle_reference_panel()
        elif panel.active:
            panel.set_status(
                f"New record #{number:04d}. Enter saves #{panel.number:04d}.", "warning"
            )
        else:
            text = (
                f"New record #{number:04d}. The typed text of #{panel.number:04d} is not saved: "
                "push D, then Enter."
            )
            panel.set_status(text, "warning")
            self.messages.add("warning", "reference", text)

    def _set_last_number(self, number: int | None) -> None:
        """The last record of the core (``LabelBook.last``): the highest number, from the moment
        when the record opens. The keys F, B, L and N change it."""
        self.last_number = number
        self.labels_bar.set_last(number)

    def auto_open_reference(self, number: int) -> None:
        """``settings.reference.auto_open``: a record is complete."""
        if not (self.reference_settings.auto_open and self.capture_mode):
            return
        if self.proxy.state != "running" or number <= self._no_open_until:
            return
        panel, focus = self.reference_panel, self.focusWidget()
        types = panel.typed or (is_text_field(focus) and not panel.active)
        if types or self.page is not Page.PLAY:
            self._waiting_record = number  # do not take the focus of the text or of the page
        elif not panel.active:  # else it is at the last record already
            self.open_reference_panel(asks=True)

    def on_mode_selected(self, mode: str) -> None:
        self.send_with_activity(lambda: cmd.SetMode(mode))
        self._show_mode()  # the check mark follows the core, not the click

    def on_mode_changed(self, event: Any) -> None:
        self._show_mode()
        if event.mode in MODES and event.mode != self.prefs.mode:
            # The next start begins with the mode of the last session (issue #593).
            self.prefs.mode = event.mode
            self.prefs.save(self.store)
        if not self.capture_mode:
            self.hide_reference_panel()

    def _show_mode(self) -> None:
        mode = self.proxy.mode
        self.session_box.set_mode(mode)
        self.tab_bar.show_session(self.session_box.name, mode)
        self.top_bar.set_capture_mode(self.capture_mode)
        for name, action in self.mode_actions.items():
            action.setChecked(name == mode)

    def keep_reference_settings(self, settings: ReferenceSettings, keys: Collection[str]) -> None:
        """The page Settings sent new settings of the reference data: the next sessions use the
        fields ``keys`` too, which the user changed."""
        self.prefs.reference = with_changes(self.prefs.reference, settings, keys)
        self.prefs.save(self.store)

    def on_reference_settings(self, _event: Any) -> None:
        """The texts that the user typed stay, but not those of a field that is not there any
        more. A message tells it, and tells the user to check the texts after a change of the
        units."""
        number, fields = self.reference_panel.number, self.reference_panel.fields
        if number is None:
            return
        typed, texts = fields.typed_units(), fields.texts()
        self.show_reference(number)
        gone = [
            f"{FIELDS[k].title.lower()} {texts[k].strip()}"
            for k in typed
            if k not in fields.edits and texts[k].strip()
        ]
        name = f"#{number:04d}"
        if gone:
            text = f"These typed values of {name} are not in the fields now: {', '.join(gone)}."
            self.messages.add("warning", "reference", text)
        self._check_units(number, typed)
        self.settle_reference_panel()

    def _check_units(self, number: int, before: dict[str, str | None]) -> None:
        """``before``: the units of the typed texts when the user typed them."""
        now = self.reference_panel.fields.typed_units()
        if any(k in now and now[k] != unit for k, unit in before.items()):
            text = f"The units changed: check the typed values of #{number:04d} before you save."
            self.reference_panel.set_status(text, "warning")
            self.messages.add("warning", "reference", text)

    def on_reference_loaded(self, event: Any) -> None:
        """A continued session: key D opens the last record of its earlier part, with the stored
        values, until a new shot comes (as the report keys, which change this record)."""
        if event.reference is not None:
            self.references[event.number] = event.reference
        self.record_seen(event.number)

    def on_reference_changed(self, event: Any) -> None:
        """The answer of the core to a change of the reference data (also of the browser)."""
        number, panel = event.number, self.reference_panel
        undo = event.request in self._undo_requests
        if number is None or not event.ok:
            self._undo_requests.discard(event.request)
            self._on_reference_failed(event)
            return
        if event.queued:
            state = self.references.get(number, EMPTY)
            self._references_before[event.request] = (number, state)
        else:
            self._references_before.pop(event.request, None)
            self._entries.pop(event.request, None)
        if event.reference is not None:
            self.references[number] = event.reference
            if number == panel.number:
                # An undo replaces the typed texts, but not a text that came after it.
                self.show_reference(number, keep_typed=not (undo and event.queued))
                self.settle_reference_panel()
        reading = reading_text(self.references[number].state) if number in self.references else ""
        what = "undone, now" if undo else "saved"
        text = f"#{number:04d} {what}: {reading}"
        if event.queued:
            if event.text:  # the record is still open
                panel.set_status(f"#{number:04d} waits for its record: {reading}")
            return
        self._undo_requests.discard(event.request)
        if not panel.typed:
            warnings = "" if event.reference is None else self._range_warnings(event.reference)
            panel.set_status(f"{text}. {warnings}".rstrip(". "), "warning" if warnings else "info")
        self.messages.add("info", "reference", text)

    def _range_warnings(self, reference: Reference) -> str:
        """The range warnings of the values that the panel has fields for."""
        values = reference.state.values
        texts = [
            range_warning(k, values[k]) for k in self.reference_panel.fields.edits if k in values
        ]
        return " ".join(text for text in texts if text)

    def _on_reference_failed(self, event: Any) -> None:
        """A change was refused, or its write failed (the core told the reason in a message). The
        user gets the typed values back: the panel shows them again for their record, or, when it
        has a typed text of another record, a message names them."""
        number, panel = event.number, self.reference_panel
        entry = self._entries.pop(event.request, None)
        if event.request in self._references_before:
            # The state before the change is on the disk.
            _, before = self._references_before.pop(event.request)
            self.references[number] = before
            for request, (other, _) in self._references_before.items():
                if other == number:  # made from the state that was not written
                    self._references_before[request] = (number, before)
        later = any(e.number == number for e in self._entries.values())
        if entry is not None and not later:  # else the texts of the later entry are newer
            if self.capture_mode and (panel.number == number or not panel.typed):
                self.show_reference(number, texts=entry.texts)
                self._show_reference_row(True)
                self._check_units(number, entry.units)
                lost = any(
                    t.strip() and k not in panel.fields.edits for k, t in entry.texts.items()
                )
            else:
                lost = True
            if lost:
                text = f"Not written for record #{number:04d}: {entry.text}. Use the shot browser."
                self.messages.add("warning", "reference", text)
        elif number is not None and number == panel.number:
            self.show_reference(number)
        panel.set_status(event.text, "error")

    # ================================================================== session

    def update_session_state(self) -> None:
        state = self.proxy.state
        self.start_action.setEnabled(state == "none")
        self.same_action.setEnabled(state == "none" and self.prefs.from_start)
        self.end_bar.same_button.setVisible(self.prefs.from_start)
        self.end_action.setEnabled(state == "running")
        self.mode_menu.setEnabled(state == "running")
        self._show_mode()
        self.update_hit_state()

    def start_session_dialog(self) -> None:
        if self.proxy.state != "none":
            self.messages.add("info", "", "A session is open. End it first.")
            return
        root = None
        if self.offer_open_sessions:
            root = self.data_root if self.data_root is not None else default_data_root()
        dialog = SessionDialog(
            self.prefs, self.data_root, self, offer_root=root, mode=self.new_session_mode
        )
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

    def start_same_session(self) -> None:
        """ "New session with the same values" (issue #593): the values of the last start and the
        mode of the last session (the option ``--opengolfsim`` comes first), after one question.
        The path is that of the window."""
        if self.proxy.state != "none":
            self.messages.add("info", "", "A session is open. End it first.")
            return
        if not self.prefs.from_start:
            return  # no new start gave the values: the menu entry and the button do not show it
        params = params_of(self.prefs, self.data_root)
        if self.new_session_mode is not None:  # --opengolfsim: as in the start-session window
            params = replace(params, mode=self.new_session_mode)
        values = [
            params.player or "no player",
            f"club {params.club}" if params.club else "no club",
            f"ball type {params.ball}",
            MODE_TEXTS[params.mode or "capture"],
        ]
        question = f'Start a new session "{params.name}"?\n\nValues: {", ".join(values)}.'
        # A second look at the state: something can start a session while the question is open.
        if self.confirm(question) and self.proxy.state == "none":
            self.start_with(params, self.prefs)

    def start_with(self, params: Any, prefs: Preferences) -> bool:
        """Start a session with these values (the start-session window gives them)."""
        self.prefs = prefs
        if params.mode in MODES:
            self.prefs.mode = params.mode
        if params.continue_folder is None:
            self.prefs.from_start = True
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
        self.session_name = params.name
        self._end_shown = self.labels_place.currentWidget() is self.end_bar
        self.labels_place.setCurrentWidget(self.labels_bar)
        self.clear_records()  # before the first event of the new session
        self.connection_page.clear_errors()
        self.session_box.set_name(params.name)
        verb = "starts" if params.continue_folder is None else "continues"
        self.messages.add("info", "", f"The session '{params.name}' {verb}. Wait.")
        self.update_session_state()
        return True

    def confirm(self, text: str) -> bool:
        """A yes/no question. Tests replace this method."""
        self.end_page_light()  # also for a question that the system itself draws
        answer = QMessageBox.question(self, "FlopShot", text)
        return answer == QMessageBox.StandardButton.Yes

    def end_session_from_menu(self) -> None:
        if self.proxy.state != "running":
            return
        if self._firmware_refuses():
            return
        if not self._leave_pages("end the session", self.end_session_from_menu):
            return
        if self.confirm(self._end_question(END_TEXT)):
            self.end_session()

    def _leave_pages(self, what: str, then: Callable[[], None]) -> bool:
        """The two pages that keep edits ask before the session or the app ends. One after the
        other: ``then`` comes here again."""
        if self.step_page is StepKey.TEE_ZONES and not self.tee_page.leave(what, then):
            return False
        return self.settings_page.leave(what, then)

    def _end_question(self, question: str) -> str:
        unsaved = self.unsaved_reference_text()
        if not unsaved:
            return question
        return f"{question}\n\nThe typed reference text is not saved, {unsaved}"

    def _firmware_refuses(self, text: str = firmware_view.BUSY_CLOSE_TEXT) -> bool:
        """True (and a message) while a firmware update runs: the session must not end and
        the app must not close (the update needs the session to take the port back)."""
        if not self.firmware.busy:
            return False
        self.messages.add("warning", "firmware", text)
        self.open_settings(SectionKey.FIRMWARE)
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
        self.end_page_light()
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
        # Not for the end that the user confirmed before, and not for Ctrl+C in the console.
        if not self.close_after_end and not self._leave_pages("close the app", self.close):
            event.ignore()
            return
        state = self.proxy.state
        if state == "none":
            if browser is not None:
                browser.close()
            self.countdown.stop()
            self.calibration_page.folder.close_jobs()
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
        if self.confirm(self._end_question("End the session and close the app?")):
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
            self.session_box.set_folder(str(event.folder or ""))
            self.messages.add("info", "", f"{event.text}{folder} Push R to arm the strobe.")
            kept = self.settings_page.kept_changes_text()
            if kept:
                self.messages.add("warning", "", kept)
            if self.end_after_start:
                self.end_after_start = False
                self.end_session()
            return
        self.messages.add("error", "app", event.text)
        if self._end_shown:  # the start failed: the buttons for the next session come back
            self.labels_place.setCurrentWidget(self.end_bar)
        self.clear_calibration_warning()
        self._clear_session_box()
        self.top_bar.clear(self.proxy.maybe_armed_until_s)
        self._clear_hit_events()
        self.update_hit_state()
        self.end_after_start = False
        if self.close_after_end:
            QTimer.singleShot(0, self.close)

    def _clear_session_box(self) -> None:
        """No session: the box "Session" and the tab bar tell it. The box also gives the arm time
        that the next session starts with (owner decision D7)."""
        self.session_box.clear()
        self.session_box.set_kept_arm_time(load_arm_time(self.store))
        self._show_mode()

    def clear_records(self) -> None:
        """A new session: nothing of the last session stays in the window."""
        self.records.clear()
        self.checks_of.clear()
        self.shown_number = None
        self.shot_data.clear()
        self.shot_panel.clear()
        self.history.clear_records()
        self.shot_header.clear()
        self.capture_checks.show_verdict(None)
        self.image_pair.show_text("no image")
        self.checks_list.show_checks(None, "No record yet")
        self.radar_plot.clear_plot("No record yet")
        self.session_box.set_counts(None)
        self._set_last_number(None)
        self._clear_hit_events()
        self.after_fault = ""
        self.references.clear()
        self._undo_requests.clear()
        self._references_before.clear()
        self._entries.clear()
        self._no_open_until = 0
        self._gate_open = False
        self._keys_rest_until = 0.0
        self.hide_reference_panel()

    def _clear_hit_events(self) -> None:
        """The end or the start of a session: the hit state keeps no event of the old one."""
        self.shots_in_work.clear()
        self.last_result = self.blocked_hit = self.missed_press_ns = self._last_push_ns = None
        self.tee_problem = ""
        self.setup_light.session_gone()
        self.tee_page.session_gone()
        self.focus_step.session_gone()
        self.board_step.session_gone()
        self.session_step.session_gone()
        self.zone_texts.clear()
        self.tee_waits_for_arm = False

    def on_session_continued(self, event: Any) -> None:
        """The last records of the earlier part go into the history (summaries only)."""
        for record in event.records:
            try:
                summary = RecordSummary.from_record(record)
            except Exception:  # a record of the disk with strange values: the session continues
                log.exception("history of record %s", getattr(record, "number", None))
                continue
            text = MISSED_TEXT if record.kind == "missed" else EARLIER_TEXT
            self.shot_data[record.number] = no_data_entry(text)
            self.history.add(summary, self.shot_data[record.number])
            self.record_seen(record.number)  # the keys F, B, L and N change the last one
        self.messages.add("info", "app", event.text)

    def on_app_ended(self, event: Any) -> None:
        self.update_session_state()
        level = "info" if event.ok else "error"
        self.messages.add(level, "app", f"{event.text} {counts_sentence(event.counts)}".strip())
        self.end_bar.show_end(self.session_name, event.ok, event.counts)
        self.labels_place.setCurrentWidget(self.end_bar)
        for text in event.errors:
            self.messages.add("error", "app", text)
        self.clear_calibration_warning()
        self._clear_session_box()
        self.top_bar.clear(self.proxy.maybe_armed_until_s)
        self._clear_hit_events()
        # A shot that never got its record: no key changes it any more.
        if self.last_number is not None and self.history.summary(self.last_number) is None:
            newest = self.history.summaries[0].number if self.history.summaries else None
            self._set_last_number(newest)
        self.update_hit_state()
        self.shot_header.clear_dump()
        self.hide_reference_panel()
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

    def open_settings(self, section: SectionKey | None = None) -> None:
        """The page Settings, with this section. It sends nothing."""
        if section is not None:
            self.settings_page.show_section(section)
        self.show_page(Page.SETTINGS)

    def open_opengolfsim(self) -> None:
        """Menu Connection: the page Settings with the section "OpenGolfSim"."""
        self.open_settings(SectionKey.OPENGOLFSIM)

    def open_browser(self) -> None:
        self.end_page_light()  # an open browser comes to the front without a new window
        root = self.data_root if self.data_root is not None else default_data_root()
        try:
            browser_window.open_browser(self, self.proxy, root)
        except Exception as exc:  # for example a damaged data root: the capture continues
            log.exception("shot browser")
            self.messages.add("error", "app", f"The shot browser did not open: {exc}")

    def calibration_root(self) -> Path:
        """The calibration store of the data root of the app (review F9 of #202)."""
        from flopshot.calibration.store import calibration_root_for

        return calibration_root_for(self.data_root)

    def on_calibration_mark(self) -> None:
        """The mark of the calibration in the top bar: the step that is missing."""
        status = self.top_bar.cal_status
        there = getattr(status, "camera_calibration_id", None) and not status.camera_problem
        if there or getattr(status, "session_cal_active", False):
            self.show_step(StepKey.SESSION_CALIBRATION)
        else:
            self.show_step(StepKey.CAMERA_CALIBRATION)

    # ------------------------------------------------------------------ menu Help (#423)

    def open_log_folder(self) -> None:
        if self.log_dir is None:
            return
        self.end_page_light()  # the window of another program covers the page
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.messages.add("error", "app", f"The log folder did not open: {exc}")
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.log_dir))):
            self.messages.add("warning", "app", f"Open this folder yourself: {self.log_dir}")

    def open_profiles(self) -> None:
        self.end_page_light()  # as for the shot browser
        self.profiles.show_window()

    def open_problem_report(self) -> None:
        self.end_page_light()  # as for the shot browser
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
        self.top_bar.set_calibration(event)
        self.update_hit_state()

    def on_live_calibration_status(self, event: Any) -> None:
        self.live_calibration = event
        self.update_hit_state()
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
        # The tile CARRY has the same condition: the output is on.
        self.shot_panel.set_carry(self.opengolfsim_on)

    def clear_calibration_warning(self) -> None:
        """The session is gone. Not at ``AppStarted``: the core can give the first states of
        a session before the start is complete."""
        self.live_calibration = None
        self.opengolfsim_on = False
        self.update_calibration_warning()

    # ================================================================== core events

    def tick(self) -> None:
        now = self.proxy.now_ns()
        self.top_bar.tick(now)
        self.update_hit_state()

    def update_hit_state(self) -> None:
        """Calculate the hit state from the last events (ui/hit_state.py) and show it."""
        bar, now = self.top_bar, self.proxy.now_ns()
        self.tee_panel.show_tee(bar.tee, tee_indicator(bar.tee, can_be_armed(bar.arm)), now)
        self.last_result = follow_tee(self.last_result, self.tee_panel.state_text)
        fault, power_off = self.open_fault or (None, False)
        state = hit_state(
            HitInputs(
                now,
                self.proxy.state,
                bar.link_status,
                bar.cameras,
                bar.arm,
                bar.tee,
                bar.cal_status,
                self.live_calibration,
                fault,
                power_off,
                self.after_fault,
                bar.arm_not_sent,
                self._shot_for_hit_state(),
                self.last_result,
                self.blocked_hit,
                self.tee_problem,
                self.setup_light.event,
                self.light_page(),
            )
        )
        gate_open = self.tee_panel.state_text == GATE_OPEN_TEXT  # also while a result shows
        if gate_open or state.kind is HitKind.ARMED_NOT_WATCHED:
            self.blocked_hit = None  # the gate is open: the next hit is recorded
        bar.banner.show_state(state)
        self.update_reason()
        self._show_shot_in_work()
        self.update_setup()

    def update_reason(self) -> None:
        """The box "Session" does not repeat "Cannot arm: ..." when the banner shows all of the
        reason. In each other case (another state, an ellipsis) the box keeps it."""
        reason = " ".join(page_names(getattr(self.top_bar.arm, "reason", "")).split()).lower()
        shown = self.top_bar.banner.shown_texts().lower()
        self.session_box.set_reason_shown(bool(reason) and reason in shown)

    def on_banner_action(self, action: str) -> None:
        """The button of the hit state. "calibration" shows the page Setup and marks the step: the
        user pushes the button of the step (issue #593). "tee_zones" shows the page of the step
        (issue #623), and "calibration" too while the calibration state is active (issue #655):
        that page tells how to end the state. It never arms, stops or triggers."""
        if action == "missed":
            self.on_button(Action.MISSED)  # the same path as the button "M  Missed shot"
            return
        if action == "start_session":
            self.start_session_dialog()
            return
        if action == "tee_zones":
            self.show_step(StepKey.TEE_ZONES)
            return
        if self.session_step.active:
            self.show_step(StepKey.SESSION_CALIBRATION)
            return
        step = self.step_of_action()
        self.show_page(Page.SETUP, lambda: self.setup_page.mark(step))

    def step_of_action(self) -> StepKey:
        """The step for the button "Setup: calibration" of the hit state: the session
        calibration, except when the camera calibration, which comes first, is to do or has a
        problem."""
        states = {step.key: step.state for step in self.setup_page.steps}
        if states.get(StepKey.CAMERA_CALIBRATION) in (StepState.TO_DO, StepState.PROBLEM):
            return StepKey.CAMERA_CALIBRATION
        return StepKey.SESSION_CALIBRATION

    def on_tee_event(self, event: Any) -> None:
        self.top_bar.set_tee(event)
        self.history.set_gate(event.gate == "open", self.proxy.utc_s(event.t_ns))
        if event.flash_ok is not False:  # the next arm of the user ended the problem
            self.tee_problem = ""
        self.update_hit_state()
        self._follow_gate(event)
        self._show_closes(event)

    def on_tee_watch_problem(self, event: Any) -> None:
        """The health check of the tee watcher failed (owner decision D13). It is not a fault: no
        fault window. The core also sends the text as an error message."""
        self.tee_problem = event.text
        self.update_hit_state()

    def on_trigger_blocked(self, event: Any) -> None:
        """The closed ball gate blocked a trigger (owner decision D12; the rules are in
        ui/hit_state.py). The event comes up to 1 s after the trigger: the user can be faster with
        key M, and then the missed-shot record tells the hit."""
        hit = BlockedHit(event.t_ns, event.reason, event.source, event.text)
        if not shows_blocked(event):
            if event.reason == "after_shot" and event.source != "manual":
                text = f"{hit.heard} directly after a shot, and not recorded: {hit.why}."
                self.messages.add("info", "tee", text)
            return
        if self.setup_light.was_there(event.since_ns, event.t_ns):
            # As for a calibration: a person is at the unit. No row and no blocked hit: the
            # page tells "no shot". The triggers can come each second: the same line comes one time.
            text = f"{hit.heard}: {LIGHT_BLOCKED_TEXT}"
            if not self.messages.line.text().endswith(text):
                self.messages.add("info", "tee", text)
            return
        row = BlockedRow(
            self.proxy.utc_s(event.since_ns),
            self.proxy.utc_s(event.t_ns),
            hit.why,
            self.mapper.current.get("club"),
            f"{hit.heard}, but no shot recorded. {event.text}\nThis is not a record. Push M to "
            "record a missed shot.",
            ball=event.reason != "no_ball",
        )
        press = self.missed_press_ns
        slack = round(PRESS_SLACK_S * S_NS)
        pushed = press is not None and event.since_ns - slack <= press <= event.t_ns
        if self.history.add_blocked(row) and not pushed:
            self.blocked_hit = hit
            self.update_hit_state()

    def _transfer_runs(self) -> bool:
        """The data of a missed shot come now."""
        now = self.proxy.now_ns()
        return any(
            shot.phase == "missed" and now - shot.t_ns <= SHOT_WAIT_S * S_NS
            for shot in self.shots_in_work.values()
        )

    def on_dump_progress(self, event: Any) -> None:
        if event.number not in self.shots_in_work:  # a new transfer: the core accepted the push
            self.missed_press_ns = self._last_push_ns
        self._shot_comes(event.number, "missed")

    def _shot_comes(self, number: int, phase: Literal["receiving", "missed"]) -> None:
        """A record is open and its data come. Its number is the last record from now."""
        self.record_seen(number)
        if number not in self.shots_in_work:  # not at each progress of a transfer
            self.blocked_hit = None
        self.shots_in_work[number] = ShotInWork(number, self.proxy.now_ns(), phase)
        if number == self.last_number:  # a transfer does not end the result of a newer shot
            self.last_result = None
        self.update_hit_state()

    def _shot_for_hit_state(self) -> ShotInWork | None:
        """The one shot that the hit state gets (its rules are for one shot): the newest one that is
        in work. The analysis of an older record does not count. While the result of a newer shot
        shows, a transfer that still runs does not hide it."""
        now = self.proxy.now_ns()
        shots = [
            shot
            for shot in self.shots_in_work.values()
            if now - shot.t_ns <= SHOT_WAIT_S * S_NS
            and (shot.phase != "analysis" or shot.number == self.last_number)
        ]
        shot = max(shots, key=lambda s: s.number, default=None)
        result = self.last_result
        if shot is None or result is None or shot.number > result.number:
            return shot
        return None if now - result.t_ns < RESULT_S * S_NS else shot

    def show_result(self, number: int, entry: ShotDataEntry) -> None:
        """A shot is complete. The hit state shows its result only when it is the last record: the
        result of an older one must not hide the newer shot."""
        self.shots_in_work.pop(number, None)
        if number != self.last_number:
            self.update_hit_state()
            return
        missed = entry.data is not None and entry.data.error == MISSED_TEXT
        summary = self.history.summary(number)
        failed = summary is not None and bool(summary.failed)
        self.last_result = LastResult(
            number,
            self.proxy.now_ns(),
            None if missed else entry.data,
            first_failed_check(self.checks_of.get(number)) if failed else None,
            self.tee_panel.state_text,
        )
        self.update_hit_state()

    def on_link_status(self, status: Any) -> None:
        old = self.top_bar.link_status
        self.top_bar.set_link(status)
        self.update_hit_state()
        if getattr(status, "no_answer", False):
            return  # the warning of the core tells it (design 12): one entry, not two
        if getattr(status, "asked", False):
            return  # the user asked for the close: the message of the core tells it, no warning
        if old is None or (old.connected, old.ready) != (status.connected, status.ready):
            level = "info" if status.connected else "warning"
            self.messages.add(level, "controller", status.text)

    def on_camera_status(self, status: Any) -> None:
        old = self.top_bar.cameras.get(status.camera)
        self.top_bar.set_camera(status)
        self.update_hit_state()
        if old is None or old.connected != status.connected:
            level = "info" if status.connected else "warning"
            self.messages.add(level, f"camera {status.camera.upper()}", status.text)

    def on_arm_state(self, arm: Any) -> None:
        self.top_bar.set_arm(arm, self.proxy.maybe_armed_until_s)
        self.session_box.set_arm(arm)
        if not can_be_armed(arm):
            self.tee_waits_for_arm = False
        if arm.state == "armed" and arm.armed and not is_unconfirmed(arm):
            self.after_fault = ""  # the user armed again after the fault
        self.tick()

    def on_tee_watch_sent(self, command: Any) -> None:
        """``SetTeeWatch`` went to the core: keep it. The next session starts with it (issue
        #555)."""
        arm = self.top_bar.arm
        if not only_still_time(event_tee_watch(self.top_bar.tee), command):
            # The still time operates at once. For the other values: the core stops the strobe now,
            # or the firmware settings wait for the next arm.
            stops = not command.enabled and arm_uses_tee_watcher(arm, self.top_bar.tee)
            self.tee_waits_for_arm = can_be_armed(arm) and not stops
        try:
            save_remembered(self.store, command)
        except Exception as exc:  # the capture continues without the remembered settings
            log.exception("tee watcher settings")
            self.messages.add("warning", "app", f"The tee settings were not stored: {exc}")

    def on_message(self, message: Any) -> None:
        text = message.text
        if message.source == "arm":  # a refused arm or extension: who has the cameras
            text = page_words(text, self.light_page())
        if message.source == "calibration":  # the same side as the page "Camera calibration"
            text = user_side(text, MIRROR_NOTE)
        text = page_names(text)
        self.messages.add(message.level, message.source, text)
        zone = ZONE_MESSAGE.search(message.text) if message.source == "tee" else None
        if zone is not None:
            self.zone_texts[(zone[1] or zone[2]).lower()] = message.text
            self.update_setup()
        if is_arm_not_sent(message):
            self.top_bar.set_arm_not_sent(text)
            self.update_hit_state()

    def on_controller_restarted(self, event: Any) -> None:
        self.messages.add("warning", "controller", event.text)
        self.after_fault = ""
        self.update_hit_state()

    def on_shot_started(self, event: Any) -> None:
        self._shot_comes(event.number, "receiving")

    def on_session_ended(self, event: Any) -> None:
        self.messages.add("info", "app", f"Session folder: {event.folder}")

    def on_current_values(self, values: Any) -> None:
        self.mapper.current = {"club": values.club, "ball": values.ball, "player": values.player}
        self.labels_bar.set_current(values.club, values.ball, values.player)

    def on_record_completed(self, event: Any) -> None:
        """A record is complete. It shows in the window, but not when a newer record is complete
        already: then it only goes into the history (a missed-shot transfer can take longer than
        the shot that came after it)."""
        summary = RecordSummary.from_completed(event)
        newest = all(s.number <= event.number for s in self.history.summaries)
        self.record_seen(event.number)
        self.history.add(summary)
        self.update_sends(self.top_bar.opengolfsim)
        self.records[event.number] = event.record
        self.checks_of[event.number] = event.checks
        while len(self.records) > RECORDS_IN_MEMORY:
            old = min(self.records)
            del self.records[old]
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
        self.history.set_entry(event.number, entry)
        in_history = {s.number for s in self.history.summaries}
        for old in [n for n in self.shot_data if n not in in_history]:
            del self.shot_data[old]
        if event.kind == "missed" and self.shot_header.dump_number == event.number:
            self.shot_header.clear_dump()
        self.shots_in_work.pop(event.number, None)
        if newest:
            self.show_record(event.number)
        self.auto_open_reference(event.number)
        if entry.pending:
            now = self.proxy.now_ns()
            self.shots_in_work[event.number] = ShotInWork(event.number, now, "analysis")
            self.update_hit_state()
        else:
            self.show_result(event.number, entry)

    def show_record(self, number: int) -> None:
        """Show a record of the history: complete if it is in memory, else its summary."""
        summary = self.history.summary(number)
        if summary is None:
            return
        self.shown_number = number
        record = self.records.get(number)
        name = f"#{number:04d}"
        self.shot_header.show_summary(summary, in_memory=record is not None)
        self.capture_checks.show_verdict(summary)
        self.history.set_shown(number)
        self._show_entry(number)
        self._show_shot_in_work()
        if record is None:
            self.image_pair.show_text("the record is not in memory", name)
            failed = [
                {"name": n, "pass": False, "required": True, "text": "failed"}
                for n in summary.failed
            ]
            self.checks_list.show_checks({"results": failed}, "No failed check")
            self.radar_plot.clear_plot("The record is not in memory.", name)
            return
        if summary.kind == "missed":
            self.image_pair.show_text("a missed-shot record has no images", name)
            self.checks_list.show_checks(
                None, f"Missed-shot record: status {summary.status or '-'}"
            )
        else:
            self.image_pair.show_record(record, name)
            self.checks_list.show_checks(self.checks_of.get(number))
        self.radar_plot.show_record(record, name)

    def _show_entry(self, number: int) -> None:
        """The shot data of the shown record in the panel and in the header."""
        entry = self.shot_data.get(number, no_data_entry(""))
        summary = self.history.summary(number)
        self.shot_panel.show_entry(number, entry, None if summary is None else summary.ball)
        self.shot_header.show_entry(entry)

    def _show_shot_in_work(self) -> None:
        """What the app does now, and which record the keys change. While a newer shot than the
        shown record is in work (it has no record yet), all the parts of the shown record are dim
        and tell "previous shot": nobody must read them as the data of the new shot."""
        shown, last, header = self.shown_number, self.last_number, self.shot_header
        coming = {n: s.phase for n, s in self.shots_in_work.items() if s.phase != "analysis"}
        newer = shown is not None and any(n > shown for n in coming)
        newest = self.history.summaries[0].number if self.history.summaries else None
        phase = None if last is None else coming.get(last)
        name = "" if phase is None else "Missed shot" if phase == "missed" else "Shot"
        header.set_last(last, name, newer and shown == newest)
        receiving = max((n for n, p in coming.items() if p == "receiving"), default=None)
        text = "" if receiving is None else f"Shot #{receiving:04d}: receiving the data"
        header.set_activity(text)
        for part in (self.shot_panel, self.image_pair, self.capture_checks, self.radar_plot):
            part.set_dimmed(newer)

    def on_labels_changed(self, event: Any) -> None:
        summary = self.history.update_labels(event.number, event.labels, bool(event.queued))
        if summary is not None and self.shown_number == event.number:
            self.shot_header.show_labels(summary)
            self._show_entry(event.number)  # the ball type can tell why the spin axis is missing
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
                self.shot_header.show_labels(summary)

    def on_analysis_written(self, event: Any) -> None:
        """The live analysis of a record is done, or the record gets no result (issue #91).
        The event of a record that the window does not show is kept for a click on the
        history. It can come after the next record, and during the end of the session."""
        if self.history.summary(event.number) is None:
            return  # the record left the history
        # The core gives the calibration state of this result before the result.
        entry = calibration_reasons(
            entry_of_event(event), self.live_calibration, event.calibration_id
        )
        self.set_shot_data(event.number, entry)

    def on_opengolfsim_status(self, status: Any) -> None:
        """The state of the OpenGolfSim output: the badge and the send state of each record
        (issue #425; a send state can come after the next record), and the calibration
        warning (issue #411)."""
        # The control got this status before the window: its last error is the one of the section.
        self.top_bar.set_opengolfsim(status, self.opengolfsim.last_error)
        self.update_sends(status)
        # The calibration warning of issue #411 shows only while the output is on.
        self.opengolfsim_on = bool(status.enabled)
        self.shot_panel.set_sends(status.sends)  # the tile CARRY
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
            self.shot_header.show_send(summary)

    def set_shot_data(self, number: int, entry: ShotDataEntry) -> None:
        self.shot_data[number] = entry
        self.history.set_entry(number, entry)
        if self.shown_number == number:
            self._show_entry(number)
        if number in self.shots_in_work and not entry.pending:
            self.show_result(number, entry)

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
        # An earlier fault that tells to disconnect the power supply stays the important one.
        off = self.open_fault is not None and self.open_fault[1]
        if not off or event.power_off:
            self.open_fault = (event.text, bool(event.power_off))
        self.update_hit_state()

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
        self.open_fault = None
        self.after_fault = AFTER_POWER_OFF_TEXT if power_off else AFTER_FAULT_TEXT
        self.update_hit_state()

    def on_fault_cleared(self, event: Any) -> None:
        window = self.fault_window
        if window is not None and window.isVisible():
            window.close_without_acknowledge()
        self.fault_window = None
        self.open_fault = None
        self.update_hit_state()
