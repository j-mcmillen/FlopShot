"""The OpenGolfSim output in the UI (issue #61): the control and the OpenGolfSim tab.

- ``OpenGolfSimControl`` lives for the run of the app (the main window makes it). It keeps the
  settings of the tab, the wish of the user ("connected" or not), and the last status of the
  core (``UiEvents.opengolfsim_status``). It sends ``SetOpenGolfSim`` and ``TestOpenGolfSim``
  through the app proxy, as each other window does. It never opens a socket: the core thread
  and the worker of ``flopshot.output`` do the network work (docs/opengolfsim-output.md,
  section 5). Thus no control of the tab waits.
- The output belongs to a session (the core of a session holds it). The wish stays from one
  session to the next session in the same run of the app: when a session starts and the user
  turned the output on, the control sends ``SetOpenGolfSim`` again. At each start of the app
  the output is off, except with the option ``--opengolfsim`` of ``flopshot``
  (``start_from_option``).
- ``OpenGolfSimTab`` is the tab "OpenGolfSim" of the settings window (design 10.2). Host and
  port are locked while the output is on; the switches apply at once.

The preference store keeps host, port and the switches when the user pushes Connect or changes
a switch (ui/opengolfsim_settings.py). It never keeps "on".
"""

from __future__ import annotations

import contextlib
import logging
from dataclasses import replace
from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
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
from flopshot.output.integration import load_live_analysis
from flopshot.output.shotvalues import MAX_SPIN_RPM, SPIN_IF_NONE_DEFAULT
from flopshot.storage.names import record_path
from flopshot.ui import opengolfsim_settings as ogs
from flopshot.ui import style

log = logging.getLogger(__name__)

#: The colours of the connection badge (ui/style.py).
BADGE_COLOURS = {"off": style.MUTED, "busy": style.WARNING, "ok": style.OK, "fail": style.FAIL}
ERROR_COLOUR = "#ff5a52"


class OpenGolfSimControl(QObject):
    """The OpenGolfSim output of the app run: settings, wish, last status (see the module)."""

    #: Emitted after each change of the state that the tab shows.
    changed = Signal()

    def __init__(self, proxy: Any, store: Any = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.proxy = proxy
        self.store = store
        self.settings = ogs.load_settings(store)
        #: The user (or ``--opengolfsim``) turned the output on in this run of the app.
        self.wanted = False
        #: The last ``OpenGolfSimStatus`` of the session, or None.
        self.status: Any = None
        self._conn = ogs.OFF
        self.reason = ""
        self.last_shot: ogs.SentShot | None = None
        self.last_refusal: str | None = None
        self.last_error: str | None = None
        self.last_result = ""
        #: The result of the last action of the user, for example "Not sent: no session".
        self.notice = ""
        self._last_record: int | None = None
        events = proxy.events
        events.opengolfsim_status.connect(self.on_status)
        events.app_started.connect(self.on_app_started)
        events.app_ended.connect(self.on_app_ended)

    # ------------------------------------------------------------------ state

    @property
    def running(self) -> bool:
        return getattr(self.proxy, "state", "none") == "running"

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

    def config(self, enabled: bool | None = None) -> Any:
        return ogs.make_config(self.settings, self.wanted if enabled is None else enabled)

    # ------------------------------------------------------------------ user actions

    def turn_on(self, settings: ogs.OgsSettings) -> bool:
        """Connect: check the values, keep them, and send ``SetOpenGolfSim`` (enabled). A bad
        value sends nothing (``notice`` tells it)."""
        try:
            ogs.make_config(settings, True)
        except ValueError as exc:
            self.notice = f"Not sent: {exc}."
            self.changed.emit()
            return False
        self.settings = settings
        self._save()
        self.wanted = True
        self.notice = ""
        self._send_config()
        self.changed.emit()
        return True

    def turn_off(self) -> None:
        """Disconnect: send ``SetOpenGolfSim`` (not enabled)."""
        self.wanted = False
        self.notice = ""
        self._send_config()
        self.changed.emit()

    def set_options(self, settings: ogs.OgsSettings) -> None:
        """A switch changed. Host and port stay those of the control (the tab locks them while
        the output is on). While on, the new rule applies at once (no new connection)."""
        self.settings = replace(settings, host=self.settings.host, port=self.settings.port)
        self._save()
        if self.wanted:
            self._send_config()
        self.changed.emit()

    def start_from_option(self, host: str | None, port: int | None) -> None:
        """The option ``--opengolfsim``: the output is on from the start of the app. The values
        of the option are used and not stored."""
        settings = replace(
            self.settings,
            host=self.settings.host if host is None else host,
            port=self.settings.port if port is None else port,
        )
        ogs.make_config(settings, True)  # the entry point checked the values
        self.settings = settings
        self.wanted = True
        self._send_config()
        self.changed.emit()

    def send_test_shot(self) -> bool:
        """``TestOpenGolfSim(TEST_SHOT)``, only while connected."""
        if not self.connected:
            self.notice = "Test shot not sent: OpenGolfSim is not connected."
            self.changed.emit()
            return False
        if not self._command(cmd.TestOpenGolfSim(ogs.TEST_SHOT)):
            self.changed.emit()
            return False
        self.notice = (
            "Test shot sent. OpenGolfSim plays it as a real shot in its session "
            f"({ogs.shot_values_text(ogs.TEST_SHOT)})."
        )
        self.changed.emit()
        return True

    def _send_config(self) -> bool:
        if not self.running:
            self.notice = ogs.NO_SESSION_TEXT if self.wanted else ""
            return False
        return self._command(cmd.SetOpenGolfSim(self.config()))

    def _command(self, command: Any) -> bool:
        try:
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
            ogs.save_settings(self.store, self.settings)
        except Exception:  # the output works without the stored settings
            log.exception("OpenGolfSim settings not stored")

    # ------------------------------------------------------------------ core events

    def on_status(self, event: Any) -> None:
        self.status = event
        self._conn = ogs.connection_state(event, self._conn)
        if self._conn == ogs.DISCONNECTED:
            self.reason = ogs.disconnect_reason(event)
        if event.last_refusal:
            self.last_refusal = event.last_refusal
        if event.last_error:
            self.last_error = event.last_error
        self.last_result = ogs.result_text(event.last_result)
        number = event.last_sent_record
        if number is not None and number != self._last_record:
            self._last_record = number
            self.last_shot = ogs.SentShot(
                number, self._record_shot(number), tuple(event.notes), ogs.answer_of(event)
            )
        elif ogs.is_test_shot_sent(event):
            self.last_shot = ogs.SentShot(
                None, ogs.TEST_SHOT, tuple(event.notes), ogs.answer_of(event)
            )
        self.changed.emit()

    def _record_shot(self, number: int) -> Any:
        """The values that the output sent for a record: the rule of the values on its
        ``analysis.json`` (the same function as the output). None if not known."""
        folder = getattr(getattr(self.proxy, "session", None), "folder", None)
        if folder is None:
            return None
        try:
            decision = load_live_analysis(
                record_path(folder, number, "shot"),
                self.config(True).value_rules(),
                record_number=number,
            )
        except Exception:  # only the display of the values is lost
            log.exception("OpenGolfSim: values of record %s", number)
            return None
        return None if decision.result is None else decision.result.to_opengolfsim()

    def on_app_started(self, event: Any) -> None:
        self.status = None
        self._conn = ogs.OFF
        self._last_record = None
        if getattr(event, "ok", False) and self.wanted:
            self.notice = ""
            self._send_config()
        self.changed.emit()

    def on_app_ended(self, _event: Any) -> None:
        self.status = None
        self._conn = ogs.OFF
        self.changed.emit()


class OpenGolfSimTab(QWidget):
    """The tab "OpenGolfSim" of the settings window (see the module)."""

    def __init__(self, control: OpenGolfSimControl, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.control = control
        s = control.settings

        live = QLabel(ogs.LIVE_NOT_SENT_YET_TEXT, self)
        live.setObjectName("ogs_live_note")
        live.setWordWrap(True)
        live.setStyleSheet(f"color: {style.WARNING};")

        # ----- connection
        self.host = QLineEdit(s.host, self)
        self.host.setObjectName("ogs_host")
        self.port = QLineEdit(str(s.port), self)
        self.port.setObjectName("ogs_port")
        self.port.setMaximumWidth(90)
        self.connect_button = QPushButton("Connect", self)
        self.connect_button.setObjectName("ogs_connect")
        self.connect_button.setCheckable(True)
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
        c.addWidget(self.field_error)
        c.addWidget(self.remote)
        c.addLayout(state_row)

        # ----- the rule of the values
        self.estimated = QCheckBox("Send estimated values", self)
        self.estimated.setObjectName("ogs_estimated")
        self.estimated.setToolTip(ogs.ESTIMATED_TIP)
        self.spin = QComboBox(self)
        self.spin.setObjectName("ogs_spin")
        self.spin.setToolTip(ogs.SPIN_TIP)
        for value, text in ogs.SPIN_CHOICES:
            self.spin.addItem(text, value)
        self.spin_rpm = QSpinBox(self)
        self.spin_rpm.setObjectName("ogs_spin_rpm")
        self.spin_rpm.setRange(0, int(MAX_SPIN_RPM))
        self.spin_rpm.setSingleStep(100)
        self.spin_rpm.setSuffix(" rpm")
        spin_row = QHBoxLayout()
        spin_row.addWidget(self.spin)
        spin_row.addWidget(self.spin_rpm)
        spin_row.addStretch(1)
        spin_hint = QLabel(ogs.SPIN_HINT_TEXT, self)
        spin_hint.setObjectName("ogs_spin_hint")
        spin_hint.setWordWrap(True)
        hla_hint = QLabel(ogs.HLA_HINT_TEXT, self)
        hla_hint.setWordWrap(True)
        values = QGroupBox("Shot values", self)
        form = QFormLayout(values)
        form.addRow("", self.estimated)
        form.addRow("When a shot has no spin", spin_row)
        form.addRow("", spin_hint)
        form.addRow("", hla_hint)

        # ----- status
        self.last_shot = QLabel("", self)
        self.last_shot.setObjectName("ogs_last_shot")
        self.last_shot.setWordWrap(True)
        self.result = QLabel("", self)
        self.result.setObjectName("ogs_result")
        self.result.setWordWrap(True)
        self.refusal = QLabel("", self)
        self.refusal.setObjectName("ogs_refusal")
        self.refusal.setWordWrap(True)
        self.error = QLabel("", self)
        self.error.setObjectName("ogs_last_error")
        self.error.setWordWrap(True)
        status = QGroupBox("Status", self)
        sf = QFormLayout(status)
        sf.addRow("Last shot sent", self.last_shot)
        sf.addRow("OpenGolfSim result", self.result)
        sf.addRow("Last shot not sent", self.refusal)
        sf.addRow("Last error", self.error)

        # ----- test shot
        self.test_button = QPushButton("Send test shot", self)
        self.test_button.setObjectName("ogs_test")
        self.test_button.setToolTip(ogs.TEST_SHOT_TIP)
        # A click only: no keyboard focus (Space cannot send a shot to OpenGolfSim).
        self.test_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.test_button.clicked.connect(self.control.send_test_shot)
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
        layout.addWidget(live)
        layout.addWidget(connection)
        layout.addWidget(values)
        layout.addWidget(status)
        layout.addLayout(test_row)
        layout.addWidget(self.notice)
        layout.addStretch(1)

        self._show_options(s)
        self.host.textChanged.connect(self._show_remote)
        self.estimated.toggled.connect(self._options_changed)
        self.spin.currentIndexChanged.connect(self._options_changed)
        self.spin_rpm.valueChanged.connect(self._options_changed)
        control.changed.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------------ user actions

    def on_connect_clicked(self) -> None:
        if self.control.wanted:
            self.control.turn_off()
            return
        try:
            host, port = ogs.parse_endpoint(self.host.text(), self.port.text())
        except ValueError as exc:
            self.field_error.setText(f"{exc}. Nothing is sent.")
            self.refresh()
            return
        self.field_error.setText("")
        self.control.turn_on(replace(self._options(), host=host, port=port))

    def _options(self) -> ogs.OgsSettings:
        return replace(
            self.control.settings,
            allow_estimated=self.estimated.isChecked(),
            spin_if_none=str(self.spin.currentData()),
            spin_default_rpm=float(self.spin_rpm.value()),
        )

    def _options_changed(self, *_args: object) -> None:
        self.spin_rpm.setEnabled(self.spin.currentData() == SPIN_IF_NONE_DEFAULT)
        self.control.set_options(self._options())

    def _show_options(self, s: ogs.OgsSettings) -> None:
        for widget in (self.estimated, self.spin, self.spin_rpm):
            widget.blockSignals(True)
        self.estimated.setChecked(s.allow_estimated)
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
        state = control.connection()
        text, colour, detail = ogs.connection_view(
            state, control.settings.host, control.settings.port, control.reason
        )
        self.badge.setText(text)
        self.badge.setStyleSheet(style.badge_css(BADGE_COLOURS[colour]))
        self.detail.setText(detail)
        self.last_shot.setText(ogs.shot_text(control.last_shot))
        self.result.setText(control.last_result or "none yet")
        self.refusal.setText(control.last_refusal or "none")
        self.error.setText(control.last_error or "none")
        self.test_button.setEnabled(control.connected)
        self.notice.setText(control.notice)

    def detach(self) -> None:
        """The settings window closes: no more updates from the control."""
        with contextlib.suppress(RuntimeError, TypeError):
            self.control.changed.disconnect(self.refresh)
