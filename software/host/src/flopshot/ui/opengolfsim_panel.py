"""The OpenGolfSim output in the UI (issue #61): the control and the section "OpenGolfSim".

- ``OpenGolfSimControl`` lives for the run of the app (the main window makes it). It keeps the
  settings of the section, the wish of the user ("connected" or not), and the last status of the
  core (``UiEvents.opengolfsim_status``). It sends ``SetOpenGolfSim`` and ``TestOpenGolfSim``
  through the app proxy, as each other window does. It never opens a socket and never reads a
  record file: the core thread and the worker of ``flopshot.output`` do the network work
  (docs/opengolfsim-output.md, section 5), and the status gives the values of the last sent
  shot (``last_sent_shot``). The only file work of the UI thread is the small preference store.
- The output belongs to a session (the core of a session holds it). The wish stays from one
  session to the next session in the same run of the app: when a session starts and the user
  turned the output on, the control sends ``SetOpenGolfSim`` again. Capture mode clears the
  wish (design 10.3): the control never turns the output on in that mode. At each start of the app
  the output is off, except with the option ``--opengolfsim`` of ``flopshot``
  (``start_from_option``).
- ``OpenGolfSimBox`` is the section "OpenGolfSim" of the page "Settings" (design 10.2). Host and
  port are locked while the output is on; the button Connect uses and stores them. The switches
  are settings: Apply of the page stores them and sends them while the output is on.
- ``OpenGolfSimControl.again`` is the action "Send the last shot again" (issue #425,
  ui/opengolfsim_again.py). The button of the section uses it.

The preference store keeps host, port and the switches when the user pushes Connect or applies
a switch (ui/opengolfsim_settings.py). It never keeps "on", and never the host and port of the
option ``--opengolfsim-host`` / ``--opengolfsim-port``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from flopshot.core import commands as cmd
from flopshot.core.referencing import OUTPUT_OFF_TEXT
from flopshot.output.integration import OpenGolfSimShotOutcome
from flopshot.output.shotvalues import MAX_SPIN_RPM, SPIN_IF_NONE_DEFAULT
from flopshot.ui import opengolfsim_settings as ogs
from flopshot.ui import style
from flopshot.ui.opengolfsim_again import SendAgainAction
from flopshot.ui.setting_editors import (
    OnOff,
    SettingRow,
    prepare_editor,
    range_text,
    set_css,
    text_label,
)
from flopshot.ui.settings_catalog import Change, SectionKey, output_when
from flopshot.ui.settings_sections import Page, change_note

log = logging.getLogger(__name__)

#: The colours of the connection badge (ui/style.py).
BADGE_COLOURS = {"off": style.MUTED, "busy": style.WARNING, "ok": style.OK, "fail": style.FAIL}
ERROR_COLOUR = style.LEVEL_COLOURS["error"]


class OpenGolfSimControl(QObject):
    """The OpenGolfSim output of the app run: settings, wish, last status (see the module)."""

    #: Emitted after each change of the state that the section shows.
    changed = Signal()
    #: Capture mode turned the output off (design 10.3): the text for the main window.
    turned_off = Signal(str)

    def __init__(self, proxy: Any, store: Any = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.proxy = proxy
        self.store = store
        #: The settings of the preference store. Only an action of the user in the section changes
        #: them (Connect, a switch); the values of the option ``--opengolfsim-host`` and
        #: ``--opengolfsim-port`` never go into them.
        self.stored = ogs.load_settings(store)
        #: The settings in use: the stored settings, or host and port of the option.
        self.settings = self.stored
        #: The user (or ``--opengolfsim``) turned the output on in this run of the app.
        self.wanted = False
        #: The user permits the shots of the played session of now (ui/opengolfsim_played.py).
        #: Never stored; off again at Disconnect and at the start and the end of a session.
        self.send_played = False
        #: ``--opengolfsim``: the output goes on at the start of each new session in OpenGolfSim
        #: mode. Disconnect ends this until the next Connect.
        self._option = self._each_session = False
        #: The last ``OpenGolfSimStatus`` of the session, or None.
        self.status: Any = None
        self._conn = ogs.OFF
        self.reason = ""
        #: The last sent shot of the session (``OpenGolfSimStatus.last_sent_shot``).
        self.last_shot: OpenGolfSimShotOutcome | None = None
        self.last_refusal: str | None = None
        self.last_error: str | None = None
        self.last_result = ""
        #: The result of the last action of the user, for example "Not sent: no session".
        self.notice = ""
        self._seen_error: str | None = None
        self._seen_test = 0
        #: The action "Send the last shot again" (the section and the main window use it).
        self.again = SendAgainAction(self, self)
        events = proxy.events
        events.opengolfsim_status.connect(self.on_status)
        events.app_started.connect(self.on_app_started)
        events.app_ended.connect(self.on_app_ended)
        events.mode_changed.connect(self.on_mode_changed)

    # ------------------------------------------------------------------ state

    @property
    def running(self) -> bool:
        return getattr(self.proxy, "state", "none") == "running"

    @property
    def capture_mode(self) -> bool:
        """The session runs in capture mode: the output stays off (the core refuses it)."""
        return self.running and getattr(self.proxy, "mode", None) == "capture"

    def connection(self) -> str:
        """The connection state of the status area (ui/opengolfsim_settings.py)."""
        if not self.running:
            return ogs.NO_SESSION if self.wanted else ogs.OFF
        if not self.wanted:
            return ogs.OFF
        if self._conn == ogs.OFF:
            return ogs.CONNECTING  # the command is sent; the status of the core comes
        return self._conn

    @property
    def connected(self) -> bool:
        return self.connection() == ogs.CONNECTED

    @property
    def output_on(self) -> bool:
        """A session operates and the user turned the output on."""
        return self.running and self.wanted

    def config(self, enabled: bool | None = None) -> Any:
        on = self.wanted if enabled is None else enabled
        return ogs.make_config(self.settings, on, send_played=self.send_played)

    # ------------------------------------------------------------------ user actions

    def turn_on(self, settings: ogs.OgsSettings, *, activity: bool = False) -> bool:
        """Connect: check the values, keep them, and send ``SetOpenGolfSim`` (enabled). A bad
        value sends nothing (``notice`` tells it). ``activity``: a button of the main window, which
        sends the user activity before its command (design 9.1)."""
        try:
            ogs.make_config(settings, True)
        except ValueError as exc:
            self.notice = f"Not sent: {exc}."
            self.changed.emit()
            return False
        self.settings = self.stored = settings
        self._save()
        if self.capture_mode:
            self.notice = OUTPUT_OFF_TEXT
            self.changed.emit()
            return False
        self.wanted, self._each_session = True, self._option
        self.notice = ""
        self._send_config(activity)
        self.changed.emit()
        return True

    def turn_off(self, *, activity: bool = False) -> None:
        """Disconnect: send ``SetOpenGolfSim`` (not enabled). ``activity``: as in ``turn_on``."""
        self.wanted = self._each_session = False
        self.send_played = False
        self.notice = ""
        self._send_config(activity)
        self.changed.emit()

    def set_options(
        self, settings: ogs.OgsSettings, send: Callable[[Any], bool] | None = None
    ) -> None:
        """New switches. Host and port stay those of the control (the page locks them while
        the output is on). While on, the new rule applies at once (no new connection). ``send``:
        the path of the page to the core (it sends the user activity first).

        The store gets the switches with the stored host and port, never the host and port of
        the option ``--opengolfsim``."""
        self.settings = replace(settings, host=self.settings.host, port=self.settings.port)
        self.stored = replace(settings, host=self.stored.host, port=self.stored.port)
        self._save()
        if self.wanted and self.running and send is not None:
            send(cmd.SetOpenGolfSim(self.config()))
        elif self.wanted:
            self._send_config()
        self.changed.emit()

    def start_from_option(self, host: str | None, port: int | None) -> None:
        """The option ``--opengolfsim``: the output is on from the start of the app. The values
        of the option are used and not stored (``stored`` keeps the values of the store)."""
        settings = replace(
            self.settings,
            host=self.settings.host if host is None else host,
            port=self.settings.port if port is None else port,
        )
        ogs.make_config(settings, True)  # the entry point checked the values
        self.settings = settings
        self.wanted = self._option = self._each_session = True
        self._send_config()
        self.changed.emit()

    def send_test_shot(self, *, activity: bool = False) -> bool:
        """``TestOpenGolfSim(TEST_SHOT)``, only while connected. The notice says "queued"; the
        outcome (sent with the answer, or the reason) comes with ``last_test_shot``."""
        if not self.connected:
            self.notice = "Test shot not sent: OpenGolfSim is not connected."
            self.changed.emit()
            return False
        if not self.send_command(cmd.TestOpenGolfSim(ogs.TEST_SHOT), activity=activity):
            self.changed.emit()
            return False
        self.notice = ogs.TEST_SHOT_QUEUED_TEXT
        self.changed.emit()
        return True

    def _send_config(self, activity: bool = False) -> bool:
        if not self.running:
            self.notice = ogs.NO_SESSION_TEXT if self.wanted else ""
            return False
        return self.send_command(cmd.SetOpenGolfSim(self.config()), activity=activity)

    def send_command(self, command: Any, *, activity: bool = False) -> bool:
        """Send a command to the core. False: not sent (``notice`` tells the reason).
        ``activity``: ``UserActivity()`` first (a button of the main window, design 9.1)."""
        try:
            if activity:
                self.proxy.command(cmd.UserActivity())
            sent = self.proxy.command(command) is not False
        except Exception as exc:  # a failure is shown; the capture continues
            log.exception("OpenGolfSim command")
            self.notice = f"Not sent: {exc}"
            return False
        if not sent:
            self.notice = "No session: not sent."
        return sent

    def _save(self) -> None:
        try:
            ogs.save_settings(self.store, self.stored)
        except Exception:  # the output works without the stored settings
            log.exception("OpenGolfSim settings not stored")

    # ------------------------------------------------------------------ core events

    def on_status(self, event: Any) -> None:
        """A status of the core. The values of "Last shot sent" come only from
        ``last_sent_shot`` (the shot that went); the control reads no file."""
        self.status = event
        previous = self._conn
        self._conn = ogs.connection_state(event, self._conn)
        if self._conn == ogs.DISCONNECTED:
            self.reason = ogs.disconnect_reason(event)
        if self._conn == ogs.CONNECTED and previous != ogs.CONNECTED:
            self.last_error = None  # the connection is back: the old error is over
        if event.last_refusal:
            self.last_refusal = event.last_refusal
        # The snapshot keeps its last error: only a new one is shown.
        if event.last_error and event.last_error != self._seen_error:
            self._seen_error = event.last_error
            self.last_error = event.last_error
        self.last_result = ogs.result_text(event.last_result)
        if event.last_sent_shot is not None:
            self.last_shot = event.last_sent_shot
        test = event.last_test_shot
        if test is not None and test.test_number != self._seen_test:
            self._seen_test = test.test_number
            self.notice = ogs.result_of_test_shot(test)
        self.again.on_status(event)
        self.changed.emit()

    def _new_session(self) -> None:
        """The texts of the status area belong to one session (the core of a session has its
        own output): a new session or the end of a session clears them."""
        self.send_played = False
        self.status = None
        self._conn = ogs.OFF
        self.reason = ""
        self.last_shot = None
        self.last_refusal = None
        self.last_error = None
        self.last_result = ""
        self.notice = ""
        self._seen_error = None
        self._seen_test = 0
        self.again.reset()

    def on_app_started(self, event: Any) -> None:
        self._new_session()
        if getattr(event, "ok", False):
            if self.capture_mode:
                self._off_in_capture_mode()
            else:
                self.wanted = self.wanted or self._each_session
                if self.wanted:
                    self._send_config()
        self.changed.emit()

    def on_mode_changed(self, _event: Any) -> None:
        """The user changed the mode of the session. The core turned the output off for capture
        mode. In OpenGolfSim mode the user pushes Connect."""
        if not self.running:
            return  # the start of the session: ``on_app_started`` follows
        if self.capture_mode:
            self._off_in_capture_mode()
        else:
            self.notice = ""
        self.changed.emit()

    def _off_in_capture_mode(self) -> None:
        """Capture mode clears the wish of the user (design 10.3), and the permission of a
        played session as Disconnect does."""
        self.send_played = False
        if self.wanted:
            self.wanted = False
            self.notice = OUTPUT_OFF_TEXT
            self.turned_off.emit(OUTPUT_OFF_TEXT)

    def on_app_ended(self, _event: Any) -> None:
        self.send_played = False
        self.status = None
        self._conn = ogs.OFF
        self.notice = ""
        self.again.reset()
        self.changed.emit()


class OpenGolfSimBox(QWidget):
    """The section "OpenGolfSim" of the page "Settings" (see the module). The switches are a part of
    the page as those of ``ui/settings_sections.py``: they wait for Apply. The buttons operate at
    once."""

    edited = Signal()

    def __init__(
        self, control: OpenGolfSimControl, page: Page, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.control = control
        self.page = page
        s = control.settings

        # ----- connection
        self.host = QLineEdit(s.host, self)
        self.host.setObjectName("ogs_host")
        self.port = QLineEdit(str(s.port), self)
        self.port.setObjectName("ogs_port")
        self.port.setMaximumWidth(90)
        self.connect_button = QPushButton("Connect", self)
        self.connect_button.setObjectName("ogs_connect")
        self.connect_button.setCheckable(True)
        self.connect_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Space pushes no button
        self.connect_button.clicked.connect(self.on_connect_clicked)
        self.field_error = QLabel("", self)
        self.field_error.setObjectName("ogs_field_error")
        self.field_error.setWordWrap(True)
        self.field_error.setStyleSheet(f"color: {ERROR_COLOUR};")
        self.remote = QLabel(ogs.REMOTE_HOST_TEXT, self)
        self.remote.setObjectName("ogs_remote")
        self.remote.setWordWrap(True)
        self.remote.setStyleSheet(f"color: {style.WARNING};")
        self.badge = QLabel("", self)
        self.badge.setObjectName("ogs_state")
        style.set_font(self.badge, 12, bold=True)
        #: The session is in capture mode: Connect does nothing (issue #140).
        self.mode_note = QLabel(OUTPUT_OFF_TEXT, self)
        self.mode_note.setObjectName("ogs_mode_note")
        self.mode_note.setWordWrap(True)
        self.mode_note.setStyleSheet(f"color: {style.WARNING};")
        self.detail = QLabel("", self)
        self.detail.setObjectName("ogs_detail")
        self.detail.setWordWrap(True)
        endpoint = QHBoxLayout()
        endpoint.addWidget(QLabel("Host", self))
        endpoint.addWidget(self.host, 1)
        endpoint.addWidget(QLabel("Port", self))
        endpoint.addWidget(self.port)
        endpoint.addWidget(self.connect_button)
        state_row = QHBoxLayout()
        state_row.addWidget(self.badge)
        state_row.addWidget(self.detail, 1)
        connection = QGroupBox("Connection", self)
        c = QVBoxLayout(connection)
        c.addLayout(endpoint)
        defaults = ogs.OgsSettings()
        c.addWidget(
            text_label(
                "The button Connect uses and stores the host and the port at once. Default "
                f"{defaults.host}, port {defaults.port} (range 1 to 65535).",
                "#c3c7ce",
            )
        )
        c.addWidget(self.field_error)
        c.addWidget(self.remote)
        c.addWidget(self.mode_note)
        c.addLayout(state_row)

        # ----- the rule of the values
        self.estimated = OnOff()
        self.estimated.setObjectName("ogs_estimated")
        self.spin = QComboBox()
        self.spin.setObjectName("ogs_spin")
        for value, text in ogs.SPIN_CHOICES:
            self.spin.addItem(text, value)
        self.spin_rpm = QSpinBox()
        self.spin_rpm.setObjectName("ogs_spin_rpm")
        self.spin_rpm.setRange(0, int(MAX_SPIN_RPM))
        self.spin_rpm.setSingleStep(100)
        for editor in (self.spin, self.spin_rpm):
            prepare_editor(editor)
        words = dict(ogs.SPIN_CHOICES)
        self.rows = {
            "allow_estimated": SettingRow(
                "Send estimated values",
                [self.estimated],
                info=f"Default {'On' if defaults.allow_estimated else 'Off'}",
                help_text=ogs.ESTIMATED_TIP,
            ),
            "spin_if_none": SettingRow(
                "When a shot has no spin",
                [self.spin],
                info=f"Default {words[defaults.spin_if_none]}",
                help_text=ogs.SPIN_TIP,
            ),
            "spin_default_rpm": SettingRow(
                "Default spin",
                [self.spin_rpm],
                unit="rpm",
                info=range_text(f"0 to {MAX_SPIN_RPM:g}", f"{defaults.spin_default_rpm:g}", "rpm"),
                help_text='Only with "Send a default spin".',
            ),
        }
        values = QGroupBox("Shot values", self)
        form = QVBoxLayout(values)
        form.setSpacing(4)
        for row in self.rows.values():
            form.addWidget(row)
        form.addWidget(text_label(ogs.HLA_HINT_TEXT, "#c3c7ce"))

        # ----- status
        self.last_shot = QLabel("", self)
        self.last_shot.setObjectName("ogs_last_shot")
        self.last_shot.setWordWrap(True)
        self.result = QLabel("", self)
        self.result.setObjectName("ogs_result")
        self.result.setWordWrap(True)
        self.again_button = QPushButton("", self)
        self.again_button.setObjectName("ogs_again")
        # A click only, as the button of the test shot.
        self.again_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.again_button.clicked.connect(self.on_again_clicked)
        self.again_text = QLabel("", self)
        self.again_text.setObjectName("ogs_again_text")
        self.again_text.setWordWrap(True)
        again_row = QHBoxLayout()
        again_row.addWidget(self.again_button)
        again_row.addWidget(self.again_text, 1)
        self.refusal = QLabel("", self)
        self.refusal.setObjectName("ogs_refusal")
        self.refusal.setWordWrap(True)
        self.error = QLabel("", self)
        self.error.setObjectName("ogs_last_error")
        self.error.setWordWrap(True)
        status = QGroupBox("Status", self)
        sf = QFormLayout(status)
        sf.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        sf.addRow("Last shot sent", self.last_shot)
        sf.addRow("OpenGolfSim result", self.result)
        sf.addRow("Last shot not sent", self.refusal)
        sf.addRow("Last error", self.error)
        sf.addRow("Last shot record", again_row)

        # ----- test shot
        self.test_button = QPushButton("Send test shot", self)
        self.test_button.setObjectName("ogs_test")
        self.test_button.setToolTip(ogs.TEST_SHOT_TIP)
        # A click only: no keyboard focus (Space cannot send a shot to OpenGolfSim).
        self.test_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.test_button.clicked.connect(lambda: self.control.send_test_shot(activity=True))
        test_text = QLabel(f"{ogs.TEST_SHOT_TEXT} {ogs.TEST_SHOT_TIP}", self)
        test_text.setObjectName("ogs_test_text")
        test_text.setWordWrap(True)
        test_row = QHBoxLayout()
        test_row.addWidget(self.test_button)
        test_row.addWidget(test_text, 1)
        self.notice = QLabel("", self)
        self.notice.setObjectName("ogs_notice")
        self.notice.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(connection)
        layout.addWidget(values)
        layout.addWidget(status)
        layout.addLayout(test_row)
        layout.addWidget(self.notice)
        layout.addStretch(1)

        #: The switches in use.
        self.present = s
        self._show_options(s)
        self.host.textChanged.connect(self._show_remote)
        self.estimated.toggled.connect(self._options_edited)
        self.spin.currentIndexChanged.connect(self._options_edited)
        self.spin_rpm.valueChanged.connect(self._options_edited)
        control.changed.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------------ user actions

    def on_connect_clicked(self) -> None:
        if self.control.wanted:
            self.control.turn_off(activity=True)
            return
        try:
            host, port = ogs.parse_endpoint(self.host.text(), self.port.text())
        except ValueError as exc:
            self.field_error.setText(f"{exc}. Nothing is sent.")
            self.refresh()
            return
        self.field_error.setText("")
        # The switches in use: a change of a switch waits for Apply.
        settings = replace(self.control.settings, host=host, port=port)
        self.control.turn_on(settings, activity=True)

    def on_again_clicked(self) -> None:
        self.control.again.trigger(self, activity=True)

    def _options(self) -> ogs.OgsSettings:
        return replace(
            self.control.settings,
            allow_estimated=self.estimated.isChecked(),
            spin_if_none=str(self.spin.currentData()),
            spin_default_rpm=float(self.spin_rpm.value()),
        )

    def _options_edited(self, *_args: object) -> None:
        self.show_state()

    def _edits(self) -> dict[str, tuple[Any, Any]]:
        """The switches that are not applied: the value in use and the new value."""
        old, new = self.present, self._options()
        names = {name: (getattr(old, name), getattr(new, name)) for name in self.rows}
        return {name: pair for name, pair in names.items() if pair[0] != pair[1]}

    def changes(self) -> list[Change]:
        when = output_when(self.page.state)
        return [
            Change(
                SectionKey.OPENGOLFSIM,
                self.rows[name].name_label.text(),
                _option_text(old),
                _option_text(new),
                when,
            )
            for name, (old, new) in self._edits().items()
        ]

    def apply(self) -> bool:
        if self._edits():
            self.present = self._options()
            self.control.set_options(self.present, self.page.send)
            self.show_state()
        return True

    def discard(self) -> None:
        self._show_options(self.present)
        self.show_state()

    def show_state(self) -> None:
        self.spin_rpm.setEnabled(self.spin.currentData() == SPIN_IF_NONE_DEFAULT)
        edits, when = self._edits(), output_when(self.page.state)
        for name, row in self.rows.items():
            changed = name in edits
            note = change_note(_option_text(edits[name][0]), when) if changed else ""
            row.set_change(changed, note)
        self.edited.emit()

    def _show_options(self, s: ogs.OgsSettings) -> None:
        for widget in (self.estimated, self.spin, self.spin_rpm):
            widget.blockSignals(True)
        self.estimated.setChecked(s.allow_estimated)
        self.estimated.setText("On" if s.allow_estimated else "Off")
        index = self.spin.findData(s.spin_if_none)
        self.spin.setCurrentIndex(max(0, index))
        self.spin_rpm.setValue(round(s.spin_default_rpm))
        self.spin_rpm.setEnabled(s.spin_if_none == SPIN_IF_NONE_DEFAULT)
        for widget in (self.estimated, self.spin, self.spin_rpm):
            widget.blockSignals(False)

    def _show_remote(self, *_args: object) -> None:
        host = self.host.text().strip()
        self.remote.setVisible(bool(host) and not ogs.is_local_host(host))

    # ------------------------------------------------------------------ display

    def refresh(self) -> None:
        control = self.control
        on = control.wanted
        self._follow_control()
        if on:
            # The fields show the values in use (also those of --opengolfsim).
            self.host.setText(control.settings.host)
            self.port.setText(str(control.settings.port))
        self.host.setReadOnly(on)
        self.port.setReadOnly(on)
        self.host.setEnabled(not on)
        self.port.setEnabled(not on)
        self.field_error.setVisible(bool(self.field_error.text()))
        self.connect_button.setChecked(on)
        self.connect_button.setText("Disconnect" if on else "Connect")
        self.connect_button.setToolTip(
            "Stop the OpenGolfSim output." if on else "Start the OpenGolfSim output."
        )
        self._show_remote()
        self.mode_note.setVisible(control.capture_mode)
        state = control.connection()
        text, colour, detail = ogs.connection_view(
            state, control.settings.host, control.settings.port, control.reason
        )
        self.badge.setText(text)
        set_css(self.badge, style.badge_css(BADGE_COLOURS[colour]))
        self.detail.setText(detail)
        self.last_shot.setText(ogs.shot_text(control.last_shot))
        self.result.setText(control.last_result or "none yet")
        self.refusal.setText(control.last_refusal or "none")
        self.error.setText(control.last_error or "none")
        again = control.again.state()
        self.again_button.setText(again.text)
        self.again_button.setEnabled(again.enabled)
        self.again_button.setToolTip(again.tooltip)
        self.again_text.setText(again.detail)
        self.test_button.setEnabled(control.connected)
        self.notice.setText(control.notice)

    def _follow_control(self) -> None:
        """The control has other switches (for example from the store): show them, but keep a
        change that is not applied."""
        used = control_options(self.control.settings)
        if used == control_options(self.present):
            return
        edits = {name: new for name, (_old, new) in self._edits().items()}
        self.present = self.control.settings
        self._show_options(replace(self.present, **edits))
        self.show_state()


def control_options(settings: ogs.OgsSettings) -> tuple[object, ...]:
    return settings.allow_estimated, settings.spin_if_none, settings.spin_default_rpm


def _option_text(value: object) -> str:
    if isinstance(value, bool):
        return "On" if value else "Off"
    if isinstance(value, float):
        return f"{value:g} rpm"
    return dict(ogs.SPIN_CHOICES).get(str(value), str(value))
