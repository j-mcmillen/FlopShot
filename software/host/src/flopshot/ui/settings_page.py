"""The page "Settings" of the main window (design 10.2, issue #599).

At the left: the list of the sections. At the right: the section on show; it scrolls when it is too
long. At the bottom: the bar of the changes, with one Apply and one Discard for the page.

One rule for each setting: an edit is only a change on the page until the user pushes Apply. Its row
has a blue bar and tells, before the click, when the change takes effect, if it stops the strobe, or
why it is not possible now. Apply sends the changes that are possible now, with the commands of
``ui/settings_sections.py``. The others stay. A change that the core refuses stays too, with the
reason. The buttons that do an action (Connect, Send test shot, Read again, the bench arm, the
firmware update) are no settings: they operate at once and do not wait for Apply.

When the user leaves the page, ends the session or closes the app with changes that are not applied,
the page asks one question at its top: Apply, Discard or Stay. After "Apply", the page waits for the
answers of the core, ``ANSWER_LIMIT_S`` after the last one or less, and then the app goes on. If a
change is refused, the page stays and tells it. The question is a part of the page and not a window,
and the wait is only a timer: Ready, Stop, R and Esc operate while it shows, and never wait for it.
Esc is Stop, as on each page; it also answers "Stay", and the changes stay.

Safety: to show the page or a section does nothing to the strobe and sends no user activity. The
page only reads the settings of the controller each time it shows (``ReadSettings``: the core gives
them only to a request). A click that sends a command sends the user activity first, one time
(design 9.1). No button takes the keyboard focus. While a control of the page has the focus, only
Esc operates (``control_of``, ``ui/main_window.py``).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Collection
from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from flopshot.core import commands as cmd
from flopshot.storage.reference import ReferenceSettings
from flopshot.ui import style
from flopshot.ui.bench_arm import BenchArmBox
from flopshot.ui.firmware_panel import FirmwareBox, FirmwareUpdateControl
from flopshot.ui.fit import ElidedButton, ElidedLabel, text_width
from flopshot.ui.opengolfsim_panel import OpenGolfSimBox, OpenGolfSimControl
from flopshot.ui.profiles import active_name
from flopshot.ui.rotation_notes import GENERAL_TEXT, rotation_effects
from flopshot.ui.setting_editors import MoreBox, SettingRow, set_bold, set_css, text_label
from flopshot.ui.settings_catalog import (
    SECTION_INTROS,
    Change,
    SectionKey,
    SettingsState,
)
from flopshot.ui.settings_sections import (
    STEP_VALUES,
    ArmTime,
    CamerasBox,
    ControllerValues,
    OffsetLearningBox,
    ReferenceValues,
    TeeWatchBox,
    read_button,
)
from flopshot.ui.status import can_be_armed, is_unconfirmed
from flopshot.ui.step_page import control_in
from flopshot.ui.tee_settings import NOT_SENT_TEXT
from flopshot.ui.top_bar import SMALL_WIDTH, scaled

log = logging.getLogger(__name__)

#: (small, large): the letters (px).
TEXT_PX, TITLE_PX, LIST_PX = (13, 16), (17, 21), (14, 17)
#: The space of a button of the list for its border and its number of changes.
LIST_SPACE_PX = 30

NO_CHANGES_TEXT = "No changes. A setting that you change operates only after Apply."
NO_VALUES_TEXT = "The app reads these settings from the controller when a session starts."
READ_TIP = "Read the settings of the controller again. It changes nothing."
PROFILE_BUTTON_TEXT = "Open the unit profiles..."
#: The core tells with these words that a read of the settings failed.
READ_FAILED = ("the controller settings were not read", "'get' gave no settings")
#: "Apply" in the question: the longest wait after the last answer. The core waits 1.7 s for the
#: answer to ``set`` and the same time for the read after it (``flopshot.link.client``).
ANSWER_LIMIT_S = 5.0
#: A read of the settings without an answer after this time does not prevent the next one.
READ_LIMIT_S = 10.0


def changes_text(count: int) -> str:
    return "1 change is not applied" if count == 1 else f"{count} changes are not applied"


class SectionView(QScrollArea):
    """One section: its title, a short text, its rows, and "More settings"."""

    def __init__(self, key: SectionKey) -> None:
        super().__init__()
        self.key = key
        content = QWidget()
        self.title = text_label(key.value)
        self.intro = text_label(SECTION_INTROS[key], "#c3c7ce")
        self.head = QHBoxLayout()
        self.head.addWidget(self.title, 1)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(4)
        self.more = MoreBox()
        lines = QVBoxLayout(content)
        lines.setContentsMargins(4, 2, 10, 6)
        lines.setSpacing(4)
        lines.addLayout(self.head)
        lines.addWidget(self.intro)
        lines.addLayout(self.rows)
        lines.addWidget(self.more)
        lines.addStretch(1)
        self.setWidget(content)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def add(self, widget: QWidget, *, more: bool = False) -> None:
        if more:
            self.more.add(widget)
        else:
            self.rows.addWidget(widget)

    def move_below(self, widget: QWidget, row: QWidget | None) -> None:
        """Put ``widget`` of "More settings" below ``row``, or at the end."""
        rows = self.more.rows
        rows.removeWidget(widget)
        at = -1 if row is None else rows.indexOf(row)
        rows.insertWidget(-1 if at < 0 else at + 1, widget)

    def set_window_width(self, width: int) -> None:
        for widget, sizes, bold in (
            (self.widget(), TEXT_PX, False),
            (self.title, TITLE_PX, True),
        ):
            font = widget.font()
            font.setPixelSize(scaled(sizes, width))
            font.setBold(bold)
            widget.setFont(font)


class ChangesBar(QFrame):
    """The changes that are not applied, Discard and Apply. ``no_changes``: the text without
    one."""

    def __init__(self, no_changes: str = NO_CHANGES_TEXT) -> None:
        super().__init__()
        self.no_changes = no_changes
        self.setObjectName("changesBar")
        self.count_label = ElidedLabel(min_text=changes_text(99))
        set_bold(self.count_label, True)
        self.detail = ElidedLabel()
        self.discard_button = ElidedButton("Discard", min_text="Discard")
        self.apply_button = ElidedButton("Apply", min_text="Apply")
        self.discard_button.setToolTip("Show the values in use again. It sends nothing.")
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(0)
        texts.addWidget(self.count_label)
        texts.addWidget(self.detail)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 4, 8, 4)
        row.addLayout(texts, 1)
        for button in (self.discard_button, self.apply_button):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Enter and Space apply nothing
            button.setMinimumHeight(30)
            row.addWidget(button)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def show_changes(self, changes: list[Change]) -> None:
        count = len(changes)
        self.count_label.setText(changes_text(count) if count else self.no_changes)
        parts = []
        if any(c.when.stops for c in changes):
            parts.append("Apply stops the strobe")
        blocked = sum(c.when.blocked for c in changes)
        if blocked:
            parts.append(f"{blocked} not possible now")
        parts += [c.text() for c in changes]
        self.detail.setText(" · ".join(parts))
        self.detail.setToolTip("\n".join(f"{c.text()}. {c.when.text}" for c in changes))
        self.detail.setVisible(bool(count))
        possible = any(not c.when.blocked for c in changes)
        self.discard_button.setEnabled(bool(count))
        self.apply_button.setEnabled(possible)
        self.apply_button.setToolTip(
            "Send the changes. The others stay on the page."
            if possible or not count
            else "No change is possible now: the rows tell why."
        )
        set_css(self.apply_button, style.button_css(style.SHOT, padding=4) if possible else "")
        colour = style.SHOT if count else "#343842"
        set_css(
            self,
            f"#changesBar {{ background-color: {style.PANEL}; border: 1px solid {colour}; "
            "border-radius: 4px; }",
        )


class LeaveQuestion(QFrame):
    """The question at the top of the page: Apply, Discard or Stay. ``apply``: the text of the first
    button, for another page."""

    def __init__(self, apply: str = "Apply") -> None:
        super().__init__()
        self.setObjectName("leaveQuestion")
        self.setStyleSheet(
            f"#leaveQuestion {{ background-color: #4a3410; border: 2px solid {style.WARNING}; "
            "border-radius: 4px; }"
        )
        self.label = text_label(name="leave_text")
        set_bold(self.label, True)
        self.apply_button = ElidedButton(apply, min_text=apply)
        self.discard_button = ElidedButton("Discard", min_text="Discard")
        self.stay_button = ElidedButton("Stay", min_text="Stay")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 4, 8, 4)
        row.addWidget(self.label, 1)
        for button in (self.apply_button, self.discard_button, self.stay_button):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setMinimumHeight(32)
            row.addWidget(button)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.hide()


class SettingsPage(QWidget):
    """The page. The main window gives it the controls of the OpenGolfSim output and of the firmware
    update, and connects its signals."""

    reported = Signal(str, str)  # a level and a text for the messages of the main window
    question_asked = Signal()  # the main window shows the page: the question is on it
    profiles_requested = Signal()
    counted = Signal(int)  # the number of the changes that are not applied, when it changes

    def __init__(
        self,
        proxy: Any,
        store: Any = None,
        *,
        opengolfsim: OpenGolfSimControl | None = None,
        firmware: FirmwareUpdateControl | None = None,
        reference: Callable[[], ReferenceSettings] | None = None,
        keep_reference: Callable[[ReferenceSettings, Collection[str]], None] | None = None,
        clock: Callable[[], int] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.proxy = proxy
        self.store = store
        self.firmware = firmware
        self.output = opengolfsim
        self._activity_sent = False
        self._read_due = False  # the page shows: read the settings when it is possible
        self._read_since: float | None = None  # a read of the page is on its way
        self._ready = False  # the parts report their changes while the page is made
        self._after: Callable[[], None] | None = None  # what the question waits for
        self._what = ""
        self._waiting = False  # "Apply" in the question: the answers are not complete
        self._answers_left = 0
        self._limit = QTimer(self)
        self._limit.setSingleShot(True)
        self._limit.setInterval(round(ANSWER_LIMIT_S * 1000))
        self._limit.timeout.connect(self._give_up)
        # The next step can open a window: it must not come inside an event of the core.
        self._look = QTimer(self)
        self._look.setSingleShot(True)
        self._look.setInterval(0)
        self._look.timeout.connect(self._look_at_the_answers)
        self._count = 0
        self._zones: tuple[object, object] = (None, None)
        self.views = {key: SectionView(key) for key in SectionKey}
        self.controller = ControllerValues(self, self._place, self)
        self.arm_time = ArmTime(self)
        self.offset_box = OffsetLearningBox(self)
        self.tee_box = TeeWatchBox(self)
        self.cameras = CamerasBox(self)
        self.reference = ReferenceValues(
            self, reference or ReferenceSettings, keep_reference or (lambda _settings, _keys: None)
        )
        self.bench = BenchArmBox(self, clock, self.firmware_busy)
        self.opengolfsim = None if opengolfsim is None else OpenGolfSimBox(opengolfsim, self)
        self.firmware_box = None if firmware is None else FirmwareBox(firmware, self.send_activity)
        self._fill_sections()

        #: The parts with values, in the order in which Apply uses them. The controller comes
        #: before the cameras: the core compares an exposure with the flash sequence.
        self.parts: list[Any] = [
            self.controller,
            self.cameras,
            self.arm_time,
            self.offset_box,
            self.tee_box,
        ]
        if self.opengolfsim is not None:
            self.parts.append(self.opengolfsim)
        self.parts.append(self.reference)
        #: The parts whose changes the core answers. The others are accepted at once.
        self.answering = (self.controller, *self.cameras.boxes.values(), self.arm_time)

        self.question = LeaveQuestion()
        self.question.apply_button.clicked.connect(self._answer_apply)
        self.question.discard_button.clicked.connect(self._answer_discard)
        self.question.stay_button.clicked.connect(self.stay)
        self.bar = ChangesBar()
        self.bar.apply_button.clicked.connect(self.apply)
        self.bar.discard_button.clicked.connect(self.discard)
        self.stack = QStackedWidget()
        self.list_buttons: dict[SectionKey, ElidedButton] = {}
        self.list_box = QWidget()
        names = QVBoxLayout(self.list_box)
        names.setContentsMargins(0, 0, 0, 0)
        names.setSpacing(2)
        for key, view in self.views.items():
            self.stack.addWidget(view)
            button = ElidedButton(key.value, min_text=key.value)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda _=False, k=key: self.show_section(k))
            self.list_buttons[key] = button
            names.addWidget(button)
        names.addStretch(1)
        self.list_scroll = QScrollArea()
        self.list_scroll.setWidget(self.list_box)
        self.list_scroll.setWidgetResizable(True)
        self.list_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.list_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        middle = QHBoxLayout()
        middle.setSpacing(8)
        middle.addWidget(self.list_scroll)
        middle.addWidget(self.stack, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.question)
        layout.addLayout(middle, 1)
        layout.addWidget(self.bar)
        self._width = 0
        self._set_width(SMALL_WIDTH)
        self.section = SectionKey.SESSION
        self.show_section(SectionKey.SESSION)

        for part in self.parts:
            (part.edited if part is self.opengolfsim else part.changed).connect(self.update_changes)
        self._ready = True
        self._connect_events()
        last = getattr(proxy, "arm_state", None)
        if last is not None:
            self.on_arm_state(last)
        self.show_state()

    def _fill_sections(self) -> None:
        views = self.views
        views[SectionKey.SESSION].add(self.arm_time)
        views[SectionKey.TEE].add(self.tee_box)
        views[SectionKey.CAMERAS].add(self.cameras)
        views[SectionKey.CAMERAS].head.addWidget(
            read_button(self.cameras.refresh, "Read the values of the cameras again.")
        )
        self.no_values = {}
        for key in (SectionKey.TRIGGER, SectionKey.FLASHES):
            self.no_values[key] = text_label(NO_VALUES_TEXT, style.WARNING)
            views[key].add(self.no_values[key])
        views[SectionKey.FLASHES].add(self.offset_box, more=True)
        # Each section with values of the controller.
        for key in (SectionKey.SESSION, SectionKey.TEE, SectionKey.TRIGGER, SectionKey.FLASHES):
            views[key].head.addWidget(read_button(self.read_settings, READ_TIP))
        if self.opengolfsim is not None:
            views[SectionKey.OPENGOLFSIM].add(self.opengolfsim)
        views[SectionKey.REFERENCE].add(self.reference)
        if self.firmware_box is not None:
            views[SectionKey.FIRMWARE].add(self.firmware_box)
        views[SectionKey.BENCH].add(self.bench)
        self.profile_label = text_label(name="active_profile")
        self.profile_button = ElidedButton(PROFILE_BUTTON_TEXT, min_text="Open")
        self.profile_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.profile_button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.profile_button.clicked.connect(self.profiles_requested)
        views[SectionKey.PROFILE].add(self.profile_label)
        views[SectionKey.PROFILE].add(self.profile_button)

    def _place(self, key: SectionKey, more: bool, row: QWidget) -> None:
        self.views[key].add(row, more=more)

    def _connect_events(self) -> None:
        events = self.proxy.events
        # A proxy of a test can have fewer signals.
        for name, slot in (
            ("controller_settings", self.on_controller_settings),
            ("arm_state", self.on_arm_state),
            ("camera_status", self.on_camera_status),
            ("camera_rotation_changed", self.on_rotation_changed),
            ("calibration_status", self.on_calibration_status),
            ("link_status", self.on_link_status),
            ("message", self.on_message),
            ("tee_event", self.on_tee_event),
            ("impact_offset", self.offset_box.on_status),
            ("tee_watch_sent", self.on_tee_watch_sent),
            ("reference_settings_changed", self.on_reference_settings),
            ("opengolfsim_status", self.on_output_changed),
            ("mode_changed", self.on_output_changed),
            ("app_started", self.on_app_started),
            ("app_ended", self.on_session_ended),
        ):
            signal = getattr(events, name, None)
            if signal is not None:
                signal.connect(slot)
        if self.output is not None:
            self.output.changed.connect(self.show_state)
        if self.firmware is not None:
            self.firmware.changed.connect(self.show_state)

    # ------------------------------------------------------------------ state

    @property
    def state(self) -> SettingsState:
        proxy, arm = self.proxy, getattr(self.proxy, "arm_state", None)
        link = getattr(proxy, "link_status", None)
        unconfirmed = arm is not None and is_unconfirmed(arm)
        proto = (getattr(link, "hello", None) or {}).get("proto")
        return SettingsState(
            running=getattr(proxy, "state", "running") == "running",
            connected=link is None or bool(link.connected and link.ready),
            armed=can_be_armed(arm) and not unconfirmed,
            unconfirmed=unconfirmed,
            firmware_busy=self.firmware_busy(),
            proto=proto if isinstance(proto, int) else None,
            output_on=self.output is not None and self.output.wanted,
        )

    def firmware_busy(self) -> bool:
        return self.firmware is not None and self.firmware.busy

    def changes(self) -> list[Change]:
        """The changes that are not applied. A change that waits for its answer is not here."""
        return [change for part in self.parts for change in part.changes()]

    def show_state(self, *_args: object) -> None:
        """The state of the session changed: the rows tell again when their change operates."""
        self._ready, ready = False, self._ready
        try:
            for part in self.parts:
                part.show_state()
        finally:
            self._ready = ready
        empty = not self.controller.rows
        for label in self.no_values.values():
            label.setVisible(empty)
        name = active_name(self.store)
        self.profile_label.setText(
            f"The active unit profile: {name}." if name else "No unit profile is active."
        )
        self.read_once()
        self.update_changes()

    def read_once(self) -> None:
        """One read each time the page shows: the app itself changes values (the watch settings
        before an arm). No second read while one is on its way. No user activity: the user pushed no
        button for it, and the arm time does not start again."""
        link = getattr(self.proxy, "link_status", None)
        if not self._read_due or not self.isVisible() or link is None:
            return
        since = self._read_since
        if since is not None and time.monotonic() - since < READ_LIMIT_S:
            self._read_due = False  # its answer comes now, thus the values are new
            return
        state = self.state
        if state.running and state.connected and not state.firmware_busy:
            self._read_due = False
            if self.proxy.command(cmd.ReadSettings()) is not False:
                self._read_since = time.monotonic()

    def _read_again_when_possible(self) -> None:
        """Another connection or session: the controller can have other values."""
        self._read_due, self._read_since = True, None

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt name)
        super().showEvent(event)
        if not event.spontaneous():  # not when the user makes the window large again
            self._read_due = True
            self.read_once()

    def update_changes(self) -> None:
        if not self._ready:
            return
        changes = self.changes()
        self.bar.show_changes(changes)
        for key, button in self.list_buttons.items():
            count = sum(change.section is key for change in changes)
            text = f"{key.value} ({count})" if count else key.value
            button.min_text = text
            button.setText(text)
            self._style_list_button(key)
        if len(changes) != self._count:
            self._count = len(changes)
            self.counted.emit(self._count)
        if self._waiting:
            self._show_waiting()
            self._look.start()
        elif self._after is not None:
            if changes:
                self._show_question(changes)
            else:
                self.stay()  # nothing is left to ask: the user stays on the page

    # ------------------------------------------------------------------ the keys

    def control_of(self, widget: QWidget | None) -> QWidget | None:
        """``widget`` if it is a control of the page, else None: while it has the focus, the main
        window takes no key other than Esc (design 11, ``step_page.control_in``)."""
        return control_in(self, widget)

    # ------------------------------------------------------------------ the sections

    def show_section(self, key: SectionKey) -> None:
        """Show a section. It sends nothing and asks nothing: the bar has the changes of all the
        sections."""
        self.section = key
        self.stack.setCurrentWidget(self.views[key])
        for other in self.list_buttons:
            self._style_list_button(other)

    def _style_list_button(self, key: SectionKey) -> None:
        shown = key is self.section
        changed = "(" in self.list_buttons[key].text()
        background = "#2a3346" if shown else "transparent"
        colour = "#9dc0ff" if changed else "#ffffff" if shown else "#c3c7ce"
        line = "#4f8cf0" if shown else "transparent"
        set_css(
            self.list_buttons[key],
            f"QPushButton {{ background-color: {background}; color: {colour}; border: none; "
            f"border-left: 4px solid {line}; padding: 5px 8px; text-align: left; }}"
            "QPushButton:hover { color: #ffffff; }",
        )

    # ------------------------------------------------------------------ commands

    def send(self, command: object) -> bool:
        """The path of all the commands of the page: ``UserActivity()`` one time for each click,
        then the command (design 9.1). False: no session."""
        if not self._activity_sent:
            self._activity_sent = True
            if self.proxy.command(cmd.UserActivity()) is False:
                return False
        return self.proxy.command(command) is not False

    def send_activity(self) -> None:
        self.proxy.command(cmd.UserActivity())

    def report(self, level: str, text: str) -> None:
        self.reported.emit(level, text)

    def one_click(self, action: Callable[[], object]) -> None:
        """Run the action of one click: ``send`` gives its commands one user activity."""
        self._activity_sent = False
        try:
            action()
        except Exception as exc:  # the click must not stop the window
            log.exception("page Settings")
            self.report("error", f"The button did not operate: {exc}")
        finally:
            self._activity_sent = False

    def read_settings(self) -> None:
        """The button "Read again"."""

        def read() -> None:
            if not self.send(cmd.ReadSettings()):
                self.report("info", NOT_SENT_TEXT)

        self.one_click(read)

    def apply(self) -> None:
        """Send each change that is possible now. The others stay on the page."""

        def send() -> None:
            for part in self.parts:
                if not part.apply():
                    break

        focus = self.focusWidget()
        if focus is not None:
            focus.clearFocus()  # a number that the user typed becomes the value of its field
        self.one_click(send)
        self.update_changes()

    def discard(self) -> None:
        for part in self.parts:
            part.discard()
        self.update_changes()

    def rotation_effects(self, camera: str, now: int, new: int) -> str:
        if not self.state.running:
            return GENERAL_TEXT if now != new else ""
        tee = getattr(self.proxy, "tee_event", None)
        calibration = getattr(self.proxy, "calibration_status", None)
        return " ".join(rotation_effects(camera, now, new, tee, calibration))

    # ---- the step page "Camera pictures" shows two values of each camera (``STEP_VALUES``)

    def apply_step_values(self) -> None:
        """Apply of the step page: only the values that it shows. The same path as ``apply``."""
        self.one_click(lambda: self.cameras.apply(STEP_VALUES))
        self.update_changes()

    def discard_step_values(self) -> None:
        self.cameras.discard(STEP_VALUES)
        self.update_changes()

    # ------------------------------------------------------------------ the question

    def leave(self, what: str, then: Callable[[], None]) -> bool:
        """The user wants to leave the page (``what``, for example "go to the page Play"). True: no
        change, go on. False: the page asks; ``then`` runs after Apply or Discard."""
        focus = self.focusWidget()
        if focus is not None:
            focus.clearFocus()  # as in ``apply``
        changes = self.changes()
        if not changes and not self._waiting:
            self._after = None
            self.question.hide()
            return True
        self._what, self._after = what, then
        if self._waiting:
            self._show_waiting()  # the answers still come: only the target is new
        else:
            self._show_question(changes)
        self.question_asked.emit()
        return False

    def _show_question(self, changes: list[Change]) -> None:
        text = f"{changes_text(len(changes))}. Apply or discard before you {self._what}?"
        blocked = sum(c.when.blocked for c in changes)
        if any(c.when.stops for c in changes):
            text += " Apply stops the strobe."
        if blocked:
            text += f" Not possible now: {blocked} (the rows tell why)."
        self.question.label.setText(text)
        # With a change that is not possible now, Apply cannot end the question.
        self.question.apply_button.setEnabled(blocked < len(changes))
        self.question.discard_button.setEnabled(True)
        self._question_in_place_of_the_bar()

    def _show_waiting(self) -> None:
        self.question.label.setText(
            f"The app waits for the answers to your changes before you {self._what}."
        )
        self.question.apply_button.setEnabled(False)
        self.question.discard_button.setEnabled(False)
        self._question_in_place_of_the_bar()

    def _question_in_place_of_the_bar(self) -> None:
        self.question.show()
        # One place to answer: the question. The bar still names the changes.
        self.bar.apply_button.setEnabled(False)
        set_css(self.bar.apply_button, "")
        self.bar.discard_button.setEnabled(False)

    @property
    def asking(self) -> bool:
        return self._after is not None

    def stay(self) -> None:
        """Stay on the page. The changes stay. Esc does this too, after Stop. During the wait for
        the answers: the changes are sent, but the app does not go on."""
        self._after = None
        self._end_wait()
        self.question.hide()
        self.bar.show_changes(self.changes())

    def _answer_apply(self) -> None:
        then, what = self._after, self._what
        self._after = None
        self.apply()
        self._what, self._after = what, then
        self._waiting, self._answers_left = True, self._answers()
        self._limit.start()
        self._look_at_the_answers()

    def _answers(self) -> int:
        """The number of the answers that did not come yet."""
        return sum(part.waiting() for part in self.answering)

    def _end_wait(self) -> None:
        self._waiting = False
        self._limit.stop()
        self._look.stop()

    def _look_at_the_answers(self) -> None:
        """Go on when each change is applied. Stay when one is not."""
        if not self._waiting:
            return
        left = self._answers()
        if left:
            if left < self._answers_left:
                self._limit.start()  # an answer came: the time starts again
            self._answers_left = left
            self._show_waiting()
            return
        self._end_wait()
        changes = self.changes()
        if not changes:
            self._go_on(self._after)
            return
        self._show_question(changes)
        self._show_first_problem()
        self.report(
            "warning",
            f"The app did not {self._what}: {changes_text(len(changes))}. The page Settings tells "
            "why.",
        )

    def _give_up(self) -> None:
        """The time limit: a value without an answer is a change again."""
        for part in self.answering:
            part.give_up()
        self._look_at_the_answers()

    def _show_first_problem(self) -> None:
        """Show the row that tells why a change is not applied."""
        rows = [row for row in self.findChildren(SettingRow) if row.changed]
        rows.sort(key=lambda row: not row.problem_label.text())  # a reason in red first
        if not rows:
            return
        row = rows[0]
        key, view = next((k, v) for k, v in self.views.items() if v.isAncestorOf(row))
        self.show_section(key)
        parent = row.parentWidget()
        while parent is not None and parent is not self:
            if isinstance(parent, MoreBox):
                parent.set_open(True)
            parent = parent.parentWidget()
        # After the layout: the place of the row is not known before it.
        QTimer.singleShot(0, row, lambda: view.ensureWidgetVisible(row))

    def _answer_discard(self) -> None:
        then, self._after = self._after, None
        self.discard()
        self._go_on(then)

    def _go_on(self, then: Callable[[], None] | None) -> None:
        self._after = None
        self._end_wait()
        self.question.hide()
        if then is not None:
            then()

    # ------------------------------------------------------------------ core events

    def on_controller_settings(self, event: Any) -> None:
        if not getattr(event, "text", ""):  # with a text, it is the answer to a change
            self._read_since = None
        values = dict(getattr(event, "values", {}) or {})
        ranges = dict(getattr(event, "ranges", {}) or {})
        text = getattr(event, "text", "") or ""
        self.controller.show_settings(values, ranges, getattr(event, "app_settings", None), text)
        # Below the distance itself. The last one if the controller does not have the distance.
        row = self.controller.rows.get("impact_offset_mm")
        self.views[SectionKey.FLASHES].move_below(self.offset_box, row)
        self.cameras.set_controller_settings(values)
        self.show_state()

    def on_arm_state(self, state: Any) -> None:
        self.bench.on_arm_state(state)
        self.arm_time.on_arm_state(state)
        self.show_state()

    def on_link_status(self, status: Any) -> None:
        if not (status.connected and status.ready):
            self._read_again_when_possible()
            self.controller.link_lost()
        self.show_state()

    def on_camera_status(self, status: Any) -> None:
        box = self.cameras.boxes.get(status.camera)
        if box is not None:
            box.on_status(status)

    def on_rotation_changed(self, event: Any) -> None:
        box = self.cameras.boxes.get(event.camera)
        if box is not None:
            box.on_rotation_changed(event)

    def on_calibration_status(self, _event: object) -> None:
        self.cameras.show_state()  # what a new rotation makes necessary again

    def on_message(self, message: Any) -> None:
        if message.level == "error" and message.text.startswith(READ_FAILED):
            self._read_since = None  # no values follow
        self.controller.on_message(message)
        for box in self.cameras.boxes.values():
            box.on_message(message)

    def on_tee_event(self, event: Any) -> None:
        self.tee_box.on_tee_event(event)
        zones = (event.config, getattr(event, "saved_config", None))
        if zones != self._zones:  # the event comes with each status: not each time
            self._zones = zones
            self.cameras.show_state()

    def on_tee_watch_sent(self, _command: object) -> None:
        """A window (this page, the page Setup or the page Tee zones) sent ``SetTeeWatch``."""
        self.tee_box.load()

    def on_reference_settings(self, _event: object) -> None:
        self.reference.refresh()

    def on_output_changed(self, _event: object) -> None:
        self.show_state()

    def on_app_started(self, _event: object) -> None:
        self._read_again_when_possible()
        self.arm_time.refresh()
        self.tee_box.load()
        self.cameras.refresh()
        self.reference.refresh()
        self.show_state()

    def kept_changes_text(self) -> str:
        """The message at the start of a session while changes of an earlier time are not applied,
        or an empty text."""
        changes = self.changes()
        if not changes:
            return ""
        names = ", ".join(dict.fromkeys(change.section.value for change in changes))
        return (
            f"{changes_text(len(changes))} on the page Settings ({names}). This session does not "
            "use a change before you push Apply."
        )

    def on_session_ended(self, _event: object = None) -> None:
        """The values of the session are gone. A change that is not applied stays."""
        self._read_again_when_possible()
        if self._waiting:
            self.stay()  # no answer comes any more: the app does not go on alone
        for part in (self.controller, *self.cameras.boxes.values(), self.arm_time, self.tee_box):
            part.session_ended()
        self.offset_box.session_ended()
        self.cameras.set_controller_settings(None)
        self.reference.session_ended()
        self.bench.session_ended()
        self.arm_time.refresh()
        self.show_state()

    # ------------------------------------------------------------------ size

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        """Small: the page Play sets the minimum size of the window."""
        return QSize(500, 150)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 (Qt name)
        """No: the wrapped text of the question would make the top bar with Stop lower. The
        section scrolls, thus it gives the space."""
        return False

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._set_width(self.window().width())

    def _set_width(self, width: int) -> None:
        if width == self._width:
            return
        self._width = width
        for view in self.views.values():
            view.set_window_width(width)
        for button in self.list_buttons.values():
            font = button.font()
            font.setPixelSize(scaled(LIST_PX, width))
            button.setFont(font)
        fm = self.list_buttons[SectionKey.SESSION].fontMetrics()
        widest = max(text_width(fm, f"{key.value} (9)") for key in SectionKey)
        self.list_scroll.setFixedWidth(widest + LIST_SPACE_PX)
