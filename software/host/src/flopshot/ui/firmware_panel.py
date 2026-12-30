"""The firmware update in the UI (issue #195): the control and the section "Firmware".

- ``FirmwareUpdateControl`` lives for the run of the app (the main window makes it, as the
  OpenGolfSim control). It keeps the selected file, the state of the update and its result.
  The main window asks it before it arms, ends the session or closes (``busy``).
- ``FirmwareBox`` is the section "Firmware" of the page "Settings" (design 10.2).

The sequence of an update (design 10.2):

1. The user selects a file. A worker thread reads and checks it (``inspect_image``): the
   merged file is less than 1 MB, but a file on a slow drive must not stop the window. A file
   of more than 16 MB is refused before it is read.
2. Update: the control checks the rules again (``firmware_view.block_reasons``), the section asks
   for a confirmation, then the control sends ``ReleaseController(True)``. The core closes the
   port and answers with ``ControllerReleased``. The control waits for this answer (5 s at
   most) before it starts the update: the core's link client does not open the port and
   sends no line until the port is taken back.
3. A worker thread runs ``update_firmware`` (it opens the port itself, refuses while the
   strobe is armed or the sequencer is not IDLE, sends ``stop``, then esptool writes the file).
   The progress goes to the UI thread through a queue (a timer reads it). Cancel operates only
   before the write starts.
4. At the end (also after an error of the worker) the control sends
   ``ReleaseController(False)``: the core connects again, as the menu "Connect the controller
   again" does. The section shows the result; the message area of the main window gets one line.

The UI sends only ``ReleaseController`` for the update. It never sends an arm command.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import shiboken6
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from flopshot.core import commands as cmd
from flopshot.firmware import (
    FirmwareImage,
    ImageError,
    Outcome,
    PortIdentity,
    Progress,
    Stage,
    UpdateResult,
    UpdateTiming,
    inspect_image,
    lookup_port_identity,
    update_firmware,
)
from flopshot.firmware.esptool_flasher import EsptoolFlasher
from flopshot.firmware.flasher import Flasher
from flopshot.firmware.update import PortLookup
from flopshot.ui import firmware_view as fv
from flopshot.ui import style

log = logging.getLogger(__name__)

#: The key of the last folder of the file window in the preference store.
LAST_FOLDER_KEY = "firmware/last_folder"
POLL_MS = 50
ERROR_COLOUR = style.LEVEL_COLOURS["error"]
OUTCOME_COLOURS = {"info": style.OK, "warning": style.WARNING, "error": ERROR_COLOUR}

IDLE = "idle"
RELEASING = "releasing"
RUNNING = "running"


@dataclass(frozen=True, slots=True)
class _Checked:
    """The result of the check of a file (worker thread)."""

    number: int
    image: FirmwareImage | None
    error: str | None


@dataclass(frozen=True, slots=True)
class _Done:
    """The result of the update (worker thread)."""

    result: UpdateResult


class FirmwareUpdateControl(QObject):
    """The firmware update of the app run: the file, the state and the result (see the module).

    ``flasher``, ``transport_factory`` and ``timing`` go to ``update_firmware`` (the tests
    give fakes; the app gives None: esptool and the serial port). ``port_lookup`` gives the
    USB identity of a port without an open (default ``lookup_port_identity``); the control
    calls it once each time the state becomes PORT OPEN, not for each status event."""

    #: After each change of the state that the section shows.
    changed = Signal()
    #: (level, text): one line for the message area of the main window.
    report = Signal(str, str)
    #: The update ended (its ``UpdateResult``).
    finished = Signal(object)

    def __init__(
        self,
        proxy: Any,
        store: Any = None,
        parent: QObject | None = None,
        *,
        flasher: Flasher | None = None,
        transport_factory: Callable[[], Any] | None = None,
        timing: UpdateTiming | None = None,
        release_timeout_s: float = fv.RELEASE_TIMEOUT_S,
        port_lookup: PortLookup | None = None,
    ) -> None:
        super().__init__(parent)
        self.proxy = proxy
        self.store = store
        self.flasher = flasher
        self.transport_factory = transport_factory
        self.timing = timing
        self.port_lookup: PortLookup = port_lookup or lookup_port_identity
        #: The USB identity of the port of the state PORT OPEN: (port, identity) or None.
        self._identity: tuple[str, PortIdentity | None] | None = None
        #: The result of ``Flasher.unavailable`` for one flasher: (flasher, reason).
        self._tool_check: tuple[Flasher | None, str | None] | None = None
        self._default_flasher: Flasher | None = None
        self._release_timeout_s = release_timeout_s
        self.state = IDLE
        self.file_path: str | None = None
        self.image: FirmwareImage | None = None
        self.image_error: str | None = None
        self.checking = False
        self.progress: Progress | None = None
        self.write_started = False
        self.cancel_requested = False
        self.result: UpdateResult | None = None
        #: The result of the last action of the user (for example "Not started: ...").
        self.notice = ""
        #: The port and the controller of the running update.
        self.port: str | None = None
        self.before: fv.ControllerNow | None = None
        self._queue: queue.SimpleQueue[object] = queue.SimpleQueue()
        self._cancel = threading.Event()
        self._worker: threading.Thread | None = None
        self._check_number = 0
        self._release_deadline: float | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self.poll)
        events = proxy.events
        events.link_status.connect(self._on_link_status)
        events.arm_state.connect(self._on_change)
        events.app_started.connect(self._on_change)
        events.app_ended.connect(self.on_app_ended)
        events.controller_released.connect(self.on_released)

    # ------------------------------------------------------------------ state

    @property
    def busy(self) -> bool:
        """An update runs: from the release request to the end of the worker."""
        return self.state != IDLE

    @property
    def session_state(self) -> str:
        return str(getattr(self.proxy, "state", "none"))

    def controller(self) -> fv.ControllerNow:
        status = getattr(self.proxy, "link_status", None)
        port = getattr(status, "port", None)
        known = self._identity
        identity = known[1] if known is not None and known[0] == port else None
        return fv.controller_now(self.session_state == "running", status, identity)

    def tool_missing(self) -> str | None:
        """``Flasher.unavailable()`` of the flasher of the update (default esptool): a packed
        app or no esptool. Kept for each flasher object: the check does not run for each
        refresh of the section."""
        flasher = self.flasher
        check = self._tool_check
        if check is not None and check[0] is flasher:
            return check[1]
        if flasher is None:
            if self._default_flasher is None:
                self._default_flasher = EsptoolFlasher()
            used: Flasher = self._default_flasher
        else:
            used = flasher
        try:
            reason = used.unavailable()
        except Exception:  # the update itself shows this error (FAILED)
            log.exception("firmware: the check of the flasher")
            reason = None
        self._tool_check = (flasher, reason)
        return reason

    def block_reasons(self) -> list[str]:
        return fv.block_reasons(
            image=self.image,
            session_state=self.session_state,
            controller=self.controller(),
            arm_state=getattr(self.proxy, "arm_state", None),
            busy=self.busy,
            tool_missing=self.tool_missing(),
        )

    def can_start(self) -> bool:
        return not self.block_reasons() and not self.checking

    @property
    def can_cancel(self) -> bool:
        return self.state == RELEASING or (self.state == RUNNING and not self.write_started)

    # ------------------------------------------------------------------ the file

    def last_folder(self) -> str:
        if self.store is None:
            return ""
        value = self.store.value(LAST_FOLDER_KEY, "")
        return str(value) if value else ""

    def select_file(self, path: str | Path) -> None:
        """Check the file in a worker thread. The result comes with ``changed``."""
        if self.busy:
            self.notice = "A firmware update runs: the file does not change now."
            self.changed.emit()
            return
        path = Path(path)
        self.file_path = str(path)
        self.image = None
        self.image_error = None
        self.notice = ""
        self._check_number += 1
        number = self._check_number
        if self.store is not None:
            try:
                self.store.setValue(LAST_FOLDER_KEY, str(path.parent))
            except Exception:  # the section works without the stored folder
                log.exception("firmware: the last folder is not stored")
        try:
            size = path.stat().st_size
        except OSError as exc:
            self.image_error = f"Cannot read {path}: {exc}"
            self.changed.emit()
            return
        if size > fv.MAX_FILE_BYTES:
            self.image_error = (
                f"The file has {size} bytes. That is more than 16 MB, the flash of the "
                "controller. This is not a FlopShot firmware file."
            )
            self.changed.emit()
            return
        self.checking = True
        threading.Thread(
            target=self._check, args=(number, path), name="firmware-check", daemon=True
        ).start()
        self._timer.start()
        self.changed.emit()

    def _check(self, number: int, path: Path) -> None:
        try:
            image = inspect_image(path)
        except ImageError as exc:
            self._queue.put(_Checked(number, None, exc.text))
        except Exception as exc:  # a bug of the check: show it, the app continues
            log.exception("firmware: check of %s", path)
            self._queue.put(_Checked(number, None, f"Cannot check the file: {exc}"))
        else:
            self._queue.put(_Checked(number, image, None))

    # ------------------------------------------------------------------ the update

    def start(self) -> bool:
        """Start the update (after the confirmation of the user). Checks the rules again:
        False (and nothing sent) if a rule stops it; ``notice`` tells why."""
        reasons = self.block_reasons()
        if self.checking:
            reasons.append("The file is still being checked.")
        if reasons:
            self.notice = "Not started: " + " ".join(reasons)
            self.changed.emit()
            return False
        controller = self.controller()
        assert self.image is not None and controller.port is not None
        self.state = RELEASING
        self.port = controller.port
        self.before = controller
        self.progress = None
        self.write_started = False
        self.cancel_requested = False
        self.result = None
        self.notice = ""
        self._cancel.clear()
        if not self._command(cmd.ReleaseController(True)):
            self.state = IDLE
            self.notice = fv.NOT_SENT_TEXT
            self.changed.emit()
            return False
        self._release_deadline = time.monotonic() + self._release_timeout_s
        self._timer.start()
        self.changed.emit()
        return True

    def cancel(self) -> bool:
        """Cancel: only before the write. True if the cancel is taken."""
        if self.state == RELEASING:
            self._finish(self._synthetic(Outcome.CANCELLED, Stage.PREPARE, fv.CANCELLED_TEXT))
            return True
        if self.state == RUNNING and not self.write_started:
            self.cancel_requested = True
            self._cancel.set()
            self.notice = "Cancel requested. The update stops before the write."
            self.changed.emit()
            return True
        if self.state == RUNNING:
            self.notice = "The write started: it cannot be cancelled. Wait for its end."
            self.changed.emit()
        return False

    def on_released(self, event: Any) -> None:
        """The answer of the core to ``ReleaseController``."""
        if self.state != RELEASING:
            return
        if not event.ok:
            text = f"The app did not release the port: {event.text} Nothing was written."
            self._finish(self._synthetic(Outcome.REFUSED, Stage.PREPARE, text), take_back=False)
            return
        if not event.released:
            return  # the answer to an earlier take-back
        if event.port and event.port != self.port:
            self.port = event.port
        self._start_worker()

    def _start_worker(self) -> None:
        assert self.image is not None and self.port is not None
        self.state = RUNNING
        self._release_deadline = None
        port, image = self.port, self.image
        self._worker = threading.Thread(
            target=self._run, args=(port, image), name="firmware-update", daemon=True
        )
        self._worker.start()
        self.changed.emit()

    def _run(self, port: str, image: FirmwareImage) -> None:
        """The worker thread: the update. Never raises: an error is a FAILED result."""
        last = [Stage.PREPARE]

        def progress(p: Progress) -> None:
            last[0] = p.stage
            self._queue.put(p)

        try:
            result = update_firmware(
                port,
                image,
                progress=progress,
                cancel=self._cancel.is_set,
                flasher=self.flasher,
                transport_factory=self.transport_factory,
                timing=self.timing,
            )
        except Exception as exc:  # a bug of the update or of the flasher
            log.exception("firmware update")
            # The state of the chip is not known (None). The section shows a recovery text only
            # for an error in the write stage (fv.recovery_text): before the write the
            # flasher did not touch the chip, after it the write was complete.
            result = UpdateResult(
                Outcome.FAILED,
                last[0],
                f"The update stopped with an error: {type(exc).__name__}: {exc}",
                image.version,
                download_mode_likely=None,
                write_started=last[0] in fv.WRITE_STAGES,
            )
        self._queue.put(_Done(result))

    def poll(self) -> None:
        """The timer: the results of the worker threads, and the time limit of the release."""
        changed = False
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            changed = True
            if isinstance(item, Progress):
                self.progress = item
                if item.stage in fv.WRITE_STAGES:
                    self.write_started = True
            elif isinstance(item, _Done):
                self._finish(item.result)
            elif isinstance(item, _Checked) and item.number == self._check_number:
                self.checking = False
                self.image, self.image_error = item.image, item.error
        if (
            self.state == RELEASING
            and self._release_deadline is not None
            and time.monotonic() > self._release_deadline
        ):
            text = (
                f"The app did not release the port in {self._release_timeout_s:g} s. "
                "Nothing was written."
            )
            self._finish(self._synthetic(Outcome.REFUSED, Stage.PREPARE, text))
            return
        if not self.busy and not self.checking:
            self._timer.stop()
        if changed:
            self.changed.emit()

    def wait_worker(self, timeout: float) -> bool:
        """For the tests and the screenshots: wait for the update thread."""
        worker = self._worker
        if worker is None:
            return True
        worker.join(timeout)
        return not worker.is_alive()

    def _synthetic(self, outcome: Outcome, stage: Stage, text: str) -> UpdateResult:
        version = self.image.version if self.image is not None else ""
        return UpdateResult(outcome, stage, text, version)

    def _finish(self, result: UpdateResult, *, take_back: bool = True) -> None:
        self.state = IDLE
        self._release_deadline = None
        self.result = result
        self.notice = ""
        if take_back and not self._command(cmd.ReleaseController(False)):
            self.notice = (
                "The app could not take the port back (no session). Start a session to "
                "connect to the controller."
            )
        title, level, text = fv.outcome_view(result)
        self.report.emit(level, f"Firmware update: {title}. {text}")
        if not self.checking:
            self._timer.stop()
        self.changed.emit()
        self.finished.emit(result)

    def _command(self, command: Any) -> bool:
        try:
            return self.proxy.command(command) is not False
        except Exception as exc:  # a failure is shown; the app continues
            log.exception("firmware: command")
            self.notice = f"Not sent: {exc}"
            return False

    # ------------------------------------------------------------------ core events

    def _on_change(self, *_args: object) -> None:
        self.changed.emit()

    def _on_link_status(self, status: Any) -> None:
        """A ``LinkStatus``: look up the USB identity of the port once when the state becomes
        PORT OPEN or NO ANSWER (``port_lookup`` opens no port)."""
        port = getattr(status, "port", None)
        running = self.session_state == "running"
        if not fv.port_open(running, status):
            self._identity = None  # the next PORT OPEN looks again
        elif (
            port is not None
            and not port.startswith("tcp:")
            and (self._identity is None or self._identity[0] != port)
        ):
            try:
                identity = self.port_lookup(port)
            except Exception:  # a help only: not known
                log.exception("firmware: the identity of the port %s", port)
                identity = None
            self._identity = (port, identity)
        self.changed.emit()

    def on_app_ended(self, _event: Any) -> None:
        if self.state == RELEASING:
            text = "The session ended before the port was released. Nothing was written."
            self._finish(self._synthetic(Outcome.REFUSED, Stage.PREPARE, text), take_back=False)
            return
        self.changed.emit()


# ----- the section ------------------------------------------------------------------------------


def choose_file(parent: QWidget, folder: str) -> str | None:
    """The file window. The tests replace this function."""
    path, _filter = QFileDialog.getOpenFileName(
        parent,
        "Select the firmware file",
        folder,
        "Firmware files (*.bin);;All files (*)",
    )
    return path or None


def confirm_box(parent: QWidget, text: str) -> tuple[QMessageBox, QPushButton]:
    """The confirmation window: default answer Cancel (Enter, Space and Esc give Cancel)."""
    box = QMessageBox(QMessageBox.Icon.Warning, "Confirm the firmware update", text, parent=parent)
    update = box.addButton("Update", QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    return box, update


def run_confirm_box(box: QMessageBox, update: QPushButton) -> bool:
    """Show the confirmation window and wait. True only for a click on "Update". The tests
    replace this function."""
    box.exec()
    if not shiboken6.isValid(box):
        return False
    return box.clickedButton() is update


class FirmwareBox(QWidget):
    """The section "Firmware" of the page "Settings" (see the module). ``activity`` sends the user
    activity before the command of the button "Update" (design 9.1)."""

    def __init__(
        self,
        control: FirmwareUpdateControl,
        activity: Callable[[], object] = lambda: None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.control = control
        self.activity = activity

        # ----- the controller now
        self.state = QLabel("", self)
        self.state.setObjectName("fw_state")
        style.set_font(self.state, 12, bold=True)
        self.version = QLabel("", self)
        self.version.setObjectName("fw_version")
        self.port = QLabel("", self)
        self.port.setObjectName("fw_port")
        self.detail = QLabel("", self)
        self.detail.setObjectName("fw_detail")
        self.detail.setWordWrap(True)
        now = QGroupBox("Controller now", self)
        nf = QFormLayout(now)
        nf.addRow("State", self.state)
        nf.addRow("Firmware", self.version)
        nf.addRow("Port", self.port)
        nf.addRow("", self.detail)

        # ----- the file
        self.select_button = QPushButton("Select file...", self)
        self.select_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.select_button.setObjectName("fw_select")
        self.select_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.select_button.clicked.connect(self.ask_file)
        self.path = QLabel("No file selected.", self)
        self.path.setObjectName("fw_path")
        self.path.setWordWrap(True)
        self.path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        file_row = QHBoxLayout()
        file_row.addWidget(self.select_button)
        file_row.addWidget(self.path, 1)
        self.file_error = QLabel("", self)
        self.file_error.setObjectName("fw_file_error")
        self.file_error.setWordWrap(True)
        self.file_error.setStyleSheet(f"color: {ERROR_COLOUR};")
        self.report_host = QWidget(self)
        self.report_form = QFormLayout(self.report_host)
        self.report_form.setContentsMargins(0, 0, 0, 0)
        self.report_values: dict[str, QLabel] = {}
        for title in ("Project", "Version", "Built", "ESP-IDF", "Size", "SHA-256", "SHA-256 file"):
            value = QLabel("", self.report_host)
            value.setObjectName(f"fw_report_{title}")
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            value.setWordWrap(True)
            self.report_values[title] = value
            self.report_form.addRow(title, value)
        source = QLabel(fv.SOURCE_TEXT, self)
        source.setWordWrap(True)
        file_box = QGroupBox("Firmware file", self)
        ff = QVBoxLayout(file_box)
        ff.addWidget(source)
        ff.addLayout(file_row)
        ff.addWidget(self.file_error)
        ff.addWidget(self.report_host)

        # ----- the update
        notice = QLabel(fv.NOTICE_TEXT, self)
        notice.setObjectName("fw_notice")
        notice.setWordWrap(True)
        self.update_button = QPushButton("Update...", self)
        self.update_button.setObjectName("fw_update")
        # A click only: no keyboard focus (Space cannot start an update).
        self.update_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.update_button.clicked.connect(self.ask_update)
        self.reasons = QLabel("", self)
        self.reasons.setObjectName("fw_reasons")
        self.reasons.setWordWrap(True)
        self.reasons.setStyleSheet(f"color: {style.WARNING};")
        update_row = QHBoxLayout()
        update_row.addWidget(self.update_button)
        update_row.addWidget(self.reasons, 1)
        update_row.addStretch(0)
        self.update_button.setMinimumWidth(140)
        self.update_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.busy_label = QLabel(fv.BUSY_TEXT, self)
        self.busy_label.setObjectName("fw_busy")
        self.busy_label.setWordWrap(True)
        self.busy_label.setStyleSheet(f"color: {style.WARNING}; font-weight: bold;")
        self.progress = QProgressBar(self)
        self.progress.setObjectName("fw_progress")
        self.progress.setRange(0, 100)
        self.stage = QLabel("", self)
        self.stage.setObjectName("fw_stage")
        self.stage.setWordWrap(True)
        self.cancel_button = QPushButton("Cancel", self)
        self.cancel_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.cancel_button.setObjectName("fw_cancel")
        self.cancel_button.clicked.connect(self.control.cancel)
        progress_row = QHBoxLayout()
        progress_row.addWidget(self.progress, 1)
        progress_row.addWidget(self.cancel_button)
        self.notice = QLabel("", self)
        self.notice.setObjectName("fw_notice_text")
        self.notice.setWordWrap(True)
        self.outcome = QLabel("", self)
        self.outcome.setObjectName("fw_outcome")
        style.set_font(self.outcome, 12, bold=True)
        self.outcome_text = QLabel("", self)
        self.outcome_text.setObjectName("fw_outcome_text")
        self.outcome_text.setWordWrap(True)
        self.recovery = QLabel("", self)
        self.recovery.setObjectName("fw_recovery")
        self.recovery.setWordWrap(True)
        self.recovery.setStyleSheet(f"color: {style.WARNING}; font-weight: bold;")
        self.app_note = QLabel("", self)
        self.app_note.setObjectName("fw_app_note")
        self.app_note.setWordWrap(True)
        self.app_note.setStyleSheet("font-weight: bold;")
        self.details_button = QPushButton("Show details", self)
        self.details_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.details_button.setObjectName("fw_details_button")
        self.details_button.setCheckable(True)
        self.details_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.details_button.toggled.connect(self._show_details)
        self.details = QPlainTextEdit(self)
        self.details.setObjectName("fw_details")
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(160)
        update_box = QGroupBox("Update", self)
        uf = QVBoxLayout(update_box)
        uf.addWidget(notice)
        uf.addLayout(update_row)
        uf.addWidget(self.busy_label)
        uf.addLayout(progress_row)
        uf.addWidget(self.stage)
        uf.addWidget(self.notice)
        uf.addWidget(self.outcome)
        uf.addWidget(self.outcome_text)
        uf.addWidget(self.app_note)
        uf.addWidget(self.recovery)
        uf.addWidget(self.details_button)
        uf.addWidget(self.details)

        layout = QVBoxLayout(self)
        layout.addWidget(now)
        layout.addWidget(file_box)
        layout.addWidget(update_box)
        layout.addStretch(1)

        control.changed.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------------ user actions

    def ask_file(self) -> None:
        path = choose_file(self, self.control.last_folder())
        if path:
            self.control.select_file(path)

    def ask_update(self) -> bool:
        """The Update button: check the rules, ask, check the rules again, start. True if the
        update started."""
        control = self.control
        if not control.can_start():
            control.start()  # sends nothing: it puts the reasons into the notice
            return False
        controller = control.controller()
        assert control.image is not None and controller.port is not None
        box, update = confirm_box(self, fv.confirm_text(controller, control.image, controller.port))
        yes = run_confirm_box(box, update)
        if not shiboken6.isValid(self):
            return False
        if shiboken6.isValid(box):
            box.deleteLater()
        if not yes:
            control.notice = fv.CANCELLED_TEXT
            self.refresh()
            return False
        if control.can_start():  # the rules again: the state can change while the box is open
            self.activity()
        return control.start()

    # ------------------------------------------------------------------ display

    def refresh(self) -> None:
        control = self.control
        now = control.controller()
        self.state.setText(now.state)
        self.version.setText(now.firmware)
        self.port.setText(now.port or "not known")
        self.detail.setText(now.detail)
        self.detail.setVisible(bool(now.detail))

        self.select_button.setEnabled(not control.busy)
        self.path.setText(control.file_path or "No file selected.")
        if control.checking:
            self.file_error.setText("")
            self.file_error.setVisible(False)
            self.report_host.setVisible(False)
            self.path.setText(f"{control.file_path} (checking...)")
        elif control.image_error:
            self.file_error.setText(f"REFUSED: {control.image_error}")
            self.file_error.setVisible(True)
            self.report_host.setVisible(False)
        elif control.image is not None:
            self.file_error.setVisible(False)
            for title, value in fv.image_report(control.image):
                self.report_values[title].setText(value)
            self.report_host.setVisible(True)
        else:
            self.file_error.setVisible(False)
            self.report_host.setVisible(False)

        reasons = control.block_reasons()
        self.update_button.setEnabled(control.can_start())
        self.reasons.setText(" ".join(reasons))
        self.reasons.setVisible(bool(reasons) and not control.busy)

        busy = control.busy
        self.busy_label.setVisible(busy)
        self.progress.setVisible(busy)
        self.stage.setVisible(busy)
        self.cancel_button.setVisible(busy)
        self.cancel_button.setEnabled(control.can_cancel)
        if busy:
            self.progress.setValue(fv.progress_percent(control.progress))
            self.stage.setText(fv.progress_text(control.progress))
        self.notice.setText(control.notice)
        self.notice.setVisible(bool(control.notice))

        result = control.result
        shown = result is not None and not busy
        for widget in (self.outcome, self.outcome_text, self.details_button):
            widget.setVisible(shown)
        if result is not None and shown:
            title, level, text = fv.outcome_view(result)
            self.outcome.setText(title)
            self.outcome.setStyleSheet(f"color: {OUTCOME_COLOURS[level]};")
            self.outcome_text.setText(text)
            self.details.setPlainText(fv.details_text(result))
        recovery = fv.recovery_text(result) if result is not None and shown else ""
        self.recovery.setText(recovery)
        self.recovery.setVisible(bool(recovery))
        note = fv.app_text(result) if result is not None and shown else ""
        self.app_note.setText(note)
        self.app_note.setVisible(bool(note))
        self.details.setVisible(shown and self.details_button.isChecked())

    def _show_details(self, on: bool) -> None:
        self.details_button.setText("Hide details" if on else "Show details")
        self.refresh()
