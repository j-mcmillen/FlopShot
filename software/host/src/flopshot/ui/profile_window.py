"""The window of the unit profiles (issue #427; capture app design, section 10.2).

``ProfileControl`` belongs to the main window. At each session start with an active profile it
reads the controller settings (``get``) and compares them, and each camera when it is open. If
there are differences, it shows the window. It sends no value by itself: only "Apply the
differences...", with the answer "Yes" of the confirmation, sends values.

- The controller values go with ONE command to the core, ``ApplySettings``. The core refuses it
  while the strobe is armed or the arm state is not confirmed. The control examines this too,
  before the question and after it.
- The camera controls go after that, with ``SetCameraControls``, as in the page Settings:
  thus the core examines the exposure with the new flash sequence. A profile is not given to
  the cameras when they open (``CameraSetup.controls``): that is before the confirmation.
- This module sends nothing that arms. A profile has only names of settings (ui/profiles.py).

The window is not modal. Esc in it sends ``Stop()`` (through the main window, stop_path.py) and
closes it, as each dialog of the main window.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping
from typing import Any

import shiboken6
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from flopshot.core import commands as cmd
from flopshot.core.offset_learning import SETTING as LEARNED
from flopshot.core.outputs import AppSetting
from flopshot.core.settings_rules import SettingValue, as_setting, same_value
from flopshot.ui import profiles as pr
from flopshot.ui.bench_arm import run_confirm_box
from flopshot.ui.preferences import load_learn_offset
from flopshot.ui.style import LEVEL_COLOURS

#: The time for the answer of 'get' before a save, and for the cameras to take their controls.
SAVE_WAIT_MS = 5000
CAMERA_WAIT_MS = 3000

NO_PROFILE_TEXT = "(no profile)"
NO_SESSION_TEXT = "No session. Start a session to compare or save the values."
NOT_READ_TEXT = (
    "The controller settings are not known. The app reads them again when the link is ready. "
    'You can also push "Compare again".'
)
SHOWS_DEFAULTS_TEXT = (
    'The window shows the firmware defaults now: push "Compare again" to see these differences.'
)
#: The results of the core (``SettingOutcome.state``) in the notes of the window.
STATE_TEXTS = {"refused": "refused", "not_sent": "not sent", "not_known": "not known"}
NO_STORE_TEXT = "No preference store: the app cannot keep unit profiles here."
ARMED_TEXT = "The strobe is armed. Push Stop, then apply the differences. Nothing is sent."
UNCONFIRMED_TEXT = (
    "The controller did not confirm its arm state yet. Wait, then apply the differences. "
    "Nothing is sent."
)
CONFIRM_TEXT = "This does not arm the strobe. Send these values?"
GROUP_TITLES = {
    pr.STROBE_GROUP: "STROBE",
    pr.CONTROLLER_GROUP: "Other controller settings",
    pr.CAMERA_GROUPS["a"]: "Camera A",
    pr.CAMERA_GROUPS["b"]: "Camera B",
}


def apply_refusal(proxy: Any) -> str:
    """Why the app must not send the values now (empty: it can). The core examines the arm
    state again before each ``set``."""
    if not proxy.running:
        return NO_SESSION_TEXT
    arm = proxy.arm_state
    if arm is None:
        return UNCONFIRMED_TEXT
    if arm.armed or arm.state in ("armed", "bench"):
        return ARMED_TEXT
    if arm.unconfirmed or arm.state == "stopped":
        return UNCONFIRMED_TEXT
    return ""


def _count(number: int, what: str = "difference") -> str:
    return f"{number} {what}" + ("" if number == 1 else "s")


class ProfileControl(QObject):
    """The unit profiles of the run of the app (see the module text)."""

    #: Level and text for the message area of the main window.
    report = Signal(str, str)
    #: Something that the window shows changed.
    changed = Signal()

    def __init__(self, proxy: Any, store: pr.ProfileStore | None, parent: QWidget) -> None:
        super().__init__(parent)
        self.proxy = proxy
        self.store = store
        self._parent = parent
        self.window: ProfileWindow | None = None
        #: The values that the window compares: the active profile, or the defaults.
        self.reference: pr.UnitProfile | None = None
        #: The active profile. The session start compares this one, also while the window shows
        #: the defaults.
        self.active: pr.UnitProfile | None = None
        self.reference_error = ""
        #: The last ``ControllerSettings`` of the session.
        self.values: dict[str, Any] | None = None
        self.ranges: dict[str, Any] = {}
        #: The settings that the app sets for the session, with the reason (``camera_sync`` with
        #: cameras in stream mode): not compared, not saved.
        self.app_settings: dict[str, AppSetting] = {}
        #: The last apply had no final ``get``: the present values are not those of ``values``.
        self.values_lost = False
        self.applying = False
        #: Why a value of the last apply did not go: (group, name) -> text.
        self.failures: dict[tuple[str, str], str] = {}
        self._not_known: set[tuple[str, str]] = set()  # the failures with an unknown result
        self._to_compare: set[str] = set()  # the parts that this session start did not compare
        self._read_sent = False
        self._request = 0  # the number of the last ReadSettings
        self._save_name: str | None = None
        self._save_request = 0  # the ReadSettings of the save: only its answer is saved
        self._cameras_next: dict[str, dict[str, float]] = {}  # after the controller values
        self._cameras_sent: dict[str, dict[str, float]] = {}
        self._save_timer = self._timer(SAVE_WAIT_MS, self._save_not_done)
        self._camera_timer = self._timer(CAMERA_WAIT_MS, self._check_cameras)
        ev = proxy.events
        ev.app_started.connect(self._on_app_started)
        ev.app_ended.connect(self._on_app_ended)
        ev.link_status.connect(self._on_link_status)
        ev.arm_state.connect(lambda _state: self.changed.emit())
        ev.controller_settings.connect(self._on_controller_settings)
        ev.camera_status.connect(self._on_camera_status)
        ev.settings_applied.connect(self._on_settings_applied)
        self.use_active()

    def _timer(self, interval_ms: int, slot: Callable[[], None]) -> QTimer:
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(interval_ms)
        timer.timeout.connect(slot)
        return timer

    # ----- the reference ----------------------------------------------------------------------

    def use_active(self) -> None:
        """Compare with the active profile of the store."""
        self.active, self.reference_error = None, ""
        self._clear_failures()
        name = pr.active_name(self.store)
        if name is not None:
            try:
                self.active = pr.load_profile(self.store, name)
            except pr.ProfileError as exc:
                self.reference_error = str(exc)
        self.reference = self.active
        self.changed.emit()

    @property
    def shows_defaults(self) -> bool:
        """The reference is the defaults of the firmware, not the active profile."""
        return self.reference is not None and self.reference is not self.active

    def _clear_failures(self) -> None:
        self.failures.clear()
        self._not_known.clear()

    def select(self, name: str | None) -> None:
        """Make this profile the active one (None: no profile)."""
        try:
            pr.set_active(self.store, name)
        except pr.ProfileError as exc:
            self.report.emit("error", str(exc))
        self.use_active()

    def use_defaults(self) -> None:
        """Compare with the defaults of the firmware of the controller. The active profile in
        the store does not change."""
        status = self.proxy.link_status
        hello = getattr(status, "hello", None)
        if not hello:
            self.report.emit("warning", "The controller is not connected.")
            return
        self._clear_failures()
        try:
            self.reference = pr.defaults_profile(hello.get("fw"))
            self.reference_error = ""
        except pr.ProfileError as exc:
            self.report.emit("warning", str(exc))
        self.changed.emit()

    def delete(self, name: str) -> None:
        pr.delete_profile(self.store, name)
        self.report.emit("info", f"The unit profile '{name}' is deleted.")
        self.use_active()

    # ----- the differences --------------------------------------------------------------------

    def refusal(self) -> str:
        """Why the control must not apply values now (empty: it can)."""
        return apply_refusal(self.proxy) or (NOT_READ_TEXT if self.values_lost else "")

    def differences(self, profile: pr.UnitProfile | None = None) -> list[pr.Difference]:
        """All the differences that are known now, the strobe values first. ``profile``: compare
        this one, not the reference of the window."""
        profile = profile or self.reference
        if profile is None:
            return []
        found: list[pr.Difference] = []
        after: dict[str, Any] | None = None
        if self.values is not None:
            found = pr.controller_differences(profile, self.values, self.ranges)
            found = [d for d in found if d.name not in self.app_settings]
            after = {**self.values, **{d.name: d.wanted for d in found if not d.problem}}
            if self.values_lost:  # the old values only tell which settings the apply had
                found = [dataclasses.replace(d, present=None) for d in found]
        for camera in pr.CAMERAS:
            settings = self.camera_settings(camera)
            if settings:
                found += pr.camera_differences(profile, camera, settings, after)
        return found

    def app_setting_texts(self) -> list[str]:
        """The values of the profile that this session does not use, with the reason."""
        profile = self.reference
        if profile is None:
            return []
        return [
            f"{name} '{profile.controller[name]}' of the profile is not used in this session. "
            f"{own.reason}"
            for name, own in self.app_settings.items()
            if name in profile.controller and not same_value(profile.controller[name], own.value)
        ]

    def camera_settings(self, camera: str) -> dict[str, Any]:
        """The settings of an open camera, else nothing."""
        status = self.proxy.camera_status(camera)
        if status is None or not status.connected:
            return {}
        return self.proxy.camera_settings(camera)

    def not_compared(self) -> list[str]:
        """The parts of the profile that the app cannot compare now."""
        profile = self.reference
        if profile is None:
            return []
        no_values = self.values is None or self.values_lost
        parts = ["the controller"] if no_values and profile.controller else []
        return parts + [
            f"camera {c.upper()}"
            for c in pr.CAMERAS
            if profile.cameras[c] and not self.camera_settings(c)
        ]

    def read(self) -> bool:
        """Read the controller settings again. The answer is a ``ControllerSettings`` with the
        number of this request."""
        self._request += 1
        return bool(self.proxy.command(cmd.ReadSettings(self._request)))

    # ----- the session start ------------------------------------------------------------------

    def _on_app_started(self, event: Any) -> None:
        self._forget_session()
        if event.ok:
            self.use_active()
            if self.reference_error:
                self.report.emit("error", self.reference_error)
            if self.reference is not None:
                self._to_compare = {"controller", *pr.CAMERAS}
                self._read_at_start()
        self.changed.emit()

    def _on_app_ended(self, _event: Any) -> None:
        self._forget_session()
        self.changed.emit()

    def _forget_session(self) -> None:
        self.values, self.ranges = None, {}
        self.app_settings = {}
        self.values_lost = False
        self.applying = False
        self._clear_failures()
        self._to_compare = set()
        self._read_sent = False
        self._save_name = None
        self._cameras_next, self._cameras_sent = {}, {}
        self._save_timer.stop()
        self._camera_timer.stop()

    def _on_link_status(self, status: Any) -> None:
        if not status.ready:
            self._read_sent = False  # a 'get' on its way is lost: again with the next link
        self._read_at_start()

    def _read_at_start(self) -> None:
        """Read when the link is ready: at the session start, and when an apply had no final
        ``get``."""
        status = self.proxy.link_status
        necessary = "controller" in self._to_compare or self.values_lost
        if necessary and not self._read_sent and status and status.ready:
            self._read_sent = self.read()

    def _on_controller_settings(self, event: Any) -> None:
        self.values, self.ranges = dict(event.values), dict(event.ranges)
        self.app_settings = dict(event.app_settings)
        if self.values_lost:
            self.values_lost = False
            for key in self._not_known:  # now the present value tells the result
                self.failures[key] = "not applied"
            self._not_known.clear()
        if self._save_name is not None and event.request == self._save_request:
            self._save_now()
        self._compare_at_start()
        self.changed.emit()

    def _on_camera_status(self, _status: Any) -> None:
        if self._cameras_sent and all(self._camera_done(c) for c in self._cameras_sent):
            self._check_cameras()
        self._compare_at_start()
        self.changed.emit()

    def _compare_at_start(self) -> None:
        """Compare each part one time for each session start: a change that the user makes later
        in the page Settings does not open this window."""
        profile = self.active  # also while the window shows the defaults
        if not self._to_compare or profile is None or self.values is None or self.values_lost:
            return  # the cameras wait for the controller: their exposure needs its values
        now = {c for c in pr.CAMERAS if c in self._to_compare and self.camera_settings(c)}
        now |= self._to_compare & {"controller"}
        if not now:
            return
        self._to_compare -= now
        groups = {pr.CAMERA_GROUPS[c] for c in now if c in pr.CAMERA_GROUPS}
        if "controller" in now:
            groups |= {pr.STROBE_GROUP, pr.CONTROLLER_GROUP}
        found = self.differences(profile)
        # The app learns this distance (issue #546): a learned value does not open the window.
        learned = [d for d in found if d.name == LEARNED and load_learn_offset(self.store)]
        if any(d.group in groups for d in found if d not in learned):
            self.report.emit(
                "warning",
                f"{_count(len(found))} between the unit profile '{profile.name}' and the present "
                "values. Nothing is sent before you apply them in the unit profile window."
                + (f" {SHOWS_DEFAULTS_TEXT}" if self.shows_defaults else ""),
            )
            self.show_window(by_user=False)
        elif "controller" in now:
            text = f"The controller has the values of the unit profile '{profile.name}'."
            texts = [
                f"The app learns {d.name}: the present value is {d.present}, and the profile has "
                f"{d.wanted}."
                for d in learned
            ]
            self.report.emit("info", " ".join([text, *texts, *self.app_setting_texts()]))

    # ----- save -------------------------------------------------------------------------------

    def save_present(self, name: str) -> bool:
        """Save the present values as this profile and make it the active one. The control
        first reads the controller settings again (the core can have changed them)."""
        try:
            pr.check_name(name)
        except pr.ProfileError as exc:
            self.report.emit("error", str(exc))
            return False
        if self.store is None:
            self.report.emit("error", NO_STORE_TEXT)
            return False
        if not self.read():
            self.report.emit("warning", NO_SESSION_TEXT)
            return False
        self._save_name, self._save_request = name, self._request
        self._save_timer.start()
        return True

    def _save_not_done(self) -> None:
        name, self._save_name = self._save_name, None
        if name is not None:
            self.report.emit(
                "error",
                f"The unit profile '{name}' is not saved: the controller gave no settings.",
            )

    def _save_now(self) -> None:
        name, self._save_name = self._save_name, None
        self._save_timer.stop()
        assert name is not None and self.values is not None
        try:
            old = pr.load_profile(self.store, name)
        except pr.ProfileError:
            old = None  # a new name, or a damaged text that this save replaces
        cameras: dict[str, Mapping[str, float]] = {}
        notes: list[str] = []
        for camera in pr.CAMERAS:
            settings = self.camera_settings(camera)
            if settings:
                cameras[camera] = pr.camera_values(settings)
                if settings.get("exposure_auto") is True:
                    notes.append(
                        f"Camera {camera.upper()} has an automatic exposure: the exposure is not "
                        "in the profile."
                    )
            elif old is not None and old.cameras[camera]:
                cameras[camera] = old.cameras[camera]
                notes.append(f"Camera {camera.upper()} is not connected: its old values stay.")
            else:
                notes.append(f"Camera {camera.upper()} is not connected: it is not saved.")
        unknown = [n for n in self.values if n not in pr.PROFILE_SETTINGS]
        if unknown:
            notes.append(f"Not known by this app and not saved: {', '.join(unknown)}.")
        values = pr.controller_values(self.values)
        for setting in self.app_settings:  # the app set it only for this session
            values.pop(setting, None)
            if old is not None and setting in old.controller:
                values[setting] = old.controller[setting]
                notes.append(f"{setting} is set by the app in this session: its old value stays.")
            else:
                notes.append(f"{setting} is set by the app in this session: it is not saved.")
        try:
            pr.save_profile(self.store, pr.UnitProfile(name, values, cameras))
        except pr.ProfileError as exc:
            self.report.emit("error", f"The unit profile '{name}' is not saved. {exc}")
            return
        self.select(name)
        text = f"The present values are saved as the unit profile '{name}'."
        self.report.emit("info", " ".join([text, *notes]))

    # ----- apply ------------------------------------------------------------------------------

    def apply(self, found: list[pr.Difference]) -> bool:
        """Send the values of ``found`` that have no problem. The caller has the confirmation
        of the user. False: nothing was sent (a message gives the reason)."""
        reason = self.refusal()
        if self.applying:
            reason = "The app sends values now. Wait for the result."
        if reason:
            self.report.emit("warning", reason)
            return False
        controller: dict[str, SettingValue] = {}
        cameras: dict[str, dict[str, float]] = {}
        for d in found:
            if d.problem:
                continue
            if d.group in (pr.STROBE_GROUP, pr.CONTROLLER_GROUP):
                controller[d.name] = as_setting(d.wanted)
            else:
                camera = next(c for c, group in pr.CAMERA_GROUPS.items() if group == d.group)
                cameras.setdefault(camera, {})[d.name] = float(d.wanted)
        if not controller and not cameras:
            self.report.emit("info", "There is no value that the app can send.")
            return False
        self._clear_failures()
        self._cameras_next = cameras
        if not controller:
            self._send_cameras()
        elif self.proxy.command(cmd.ApplySettings(controller)):
            self.applying = True
        else:
            self._cameras_next = {}
            self.report.emit("warning", NO_SESSION_TEXT)
            return False
        self.changed.emit()
        return True

    def _on_settings_applied(self, event: Any) -> None:
        if not self.applying:
            return
        self.applying = False
        failed = [o for o in event.outcomes if o.state != "set"]
        for o in failed:
            group = pr.STROBE_GROUP if o.name in pr.STROBE_SETTINGS else pr.CONTROLLER_GROUP
            self.failures[group, o.name] = f"{STATE_TEXTS[o.state]}: {o.text}"
            if o.state == "not_known":
                self._not_known.add((group, o.name))
        done = len(event.outcomes) - len(failed)
        text = f"{_count(done, 'controller setting')} applied."
        if failed:
            names = ", ".join(o.name for o in failed)
            text += f" {len(failed)} not applied: {names}. {event.text or failed[0].text}"
        self.report.emit("warning" if failed or event.text else "info", text)
        if event.text:  # the core stopped (for example the strobe is armed): no camera change
            for camera, controls in self._cameras_next.items():
                for name in controls:
                    self.failures[pr.CAMERA_GROUPS[camera], name] = "not sent"
            self._cameras_next = {}
        self._send_cameras()
        if not event.values_known:
            self.values_lost = True
            self._read_sent = False
            self._read_at_start()  # at once, or when the link is ready again
        self.changed.emit()

    def _send_cameras(self) -> None:
        cameras, self._cameras_next = self._cameras_next, {}
        if not cameras:
            return
        reason = apply_refusal(self.proxy)
        if reason:
            self.report.emit("warning", f"The camera controls are not sent. {reason}")
            return
        for camera, controls in cameras.items():
            if self.proxy.command(cmd.SetCameraControls(camera, controls)):  # type: ignore[arg-type]
                self._cameras_sent[camera] = controls
        self._camera_timer.start()

    def _camera_wrong(self, camera: str) -> dict[str, object]:
        """The controls of the last apply that the camera does not have, with their value."""
        settings = self.camera_settings(camera)
        return {
            name: pr.control_value(settings, name)
            for name, wanted in self._cameras_sent[camera].items()
            if not same_value(wanted, pr.control_value(settings, name))
            or (name == "exposure" and settings.get("exposure_auto") is True)
        }

    def _camera_done(self, camera: str) -> bool:
        return not self._camera_wrong(camera)

    def _check_cameras(self) -> None:
        """All the cameras have their controls, or the time for them ended."""
        self._camera_timer.stop()
        for camera in list(self._cameras_sent):
            wrong = self._camera_wrong(camera)
            names = ", ".join(self._cameras_sent[camera])
            if not wrong:
                self.report.emit("info", f"Camera {camera.upper()} has the new values: {names}.")
            for name, value in wrong.items():
                shown = "no value" if value is None else value
                text = f"the camera gives {shown} after the change"
                self.failures[pr.CAMERA_GROUPS[camera], name] = text
                self.report.emit("warning", f"Camera {camera.upper()}, {name}: {text}.")
        self._cameras_sent = {}
        self.changed.emit()

    # ----- the window -------------------------------------------------------------------------

    def show_window(self, *, by_user: bool = True) -> None:
        """Open the window, or bring the open one to the front.

        ``by_user`` False: the app opens it at the session start. Then it does not become the
        active window: the keys (for example R) stay with the window that had them."""
        window = self.window
        if window is None or not shiboken6.isValid(window):
            window = self.window = ProfileWindow(self, self._parent)
        window.refresh()
        if not window.isVisible():
            window.tree.setFocus()  # not the profile list: there a letter selects a profile
        window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, not by_user)
        if by_user:
            window.show()
            window.raise_()
            window.activateWindow()
            return
        before = QApplication.activeWindow()
        active = QApplication.applicationState() == Qt.ApplicationState.ApplicationActive
        if active and (before is None or not before.isVisible()):
            # The start-session window is just closed, and the main window is not active yet.
            # When the user is in another app, no window of this app takes the keys.
            before = self._parent.window()
        window.show()
        if before is not None and before is not window:
            # For a platform that does not use the attribute. No effect if it is still active.
            before.activateWindow()


class ProfileWindow(QDialog):
    """The profiles, the differences and the button that applies them."""

    def __init__(self, control: ProfileControl, parent: QWidget | None) -> None:
        super().__init__(parent)
        self.control = control
        self.setWindowTitle("FlopShot: unit profile")
        self.setModal(False)
        self.resize(820, 560)

        self.combo = QComboBox(self)
        self.combo.setObjectName("profile_combo")
        self.combo.setToolTip("Each session start compares this profile with the present values.")
        self.combo.activated.connect(self._selected)
        self.save_button = QPushButton("Save the present values as...", self)
        self.save_button.clicked.connect(self.save_as)
        self.delete_button = QPushButton("Delete...", self)
        self.delete_button.clicked.connect(self.delete)
        top = QHBoxLayout()
        top.addWidget(QLabel("Active profile", self))
        top.addWidget(self.combo, 1)
        top.addWidget(self.save_button)
        top.addWidget(self.delete_button)

        self.summary = QLabel("", self)
        self.summary.setObjectName("profile_summary")
        self.summary.setWordWrap(True)
        self.tree = QTreeWidget(self)
        self.tree.setObjectName("profile_differences")
        self.tree.setHeaderLabels(["Setting", "Present value", "New value", "Note"])
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.NoSelection)
        self.tree.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.status = QLabel("", self)
        self.status.setObjectName("profile_status")
        self.status.setWordWrap(True)

        self.read_button = QPushButton("Compare again", self)
        self.read_button.clicked.connect(self.compare_again)
        self.defaults_button = QPushButton("Compare with the firmware defaults", self)
        self.defaults_button.setToolTip(
            "Shows the differences from the settings that this firmware has after a restart. "
            'Then "Apply the differences..." sets the controller back to them.'
        )
        self.defaults_button.clicked.connect(self._defaults)
        self.apply_button = QPushButton("Apply the differences...", self)
        self.apply_button.clicked.connect(self.ask_apply)
        self.close_button = QPushButton("Close", self)
        self.close_button.clicked.connect(self.close)
        bottom = QHBoxLayout()
        bottom.addWidget(self.read_button)
        bottom.addWidget(self.defaults_button)
        bottom.addStretch(1)
        bottom.addWidget(self.apply_button)
        bottom.addWidget(self.close_button)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.summary)
        layout.addWidget(self.tree, 1)
        layout.addWidget(self.status)
        layout.addLayout(bottom)
        for button in self.findChildren(QPushButton):  # Enter operates no button
            button.setAutoDefault(False)
            button.setDefault(False)
        control.changed.connect(self.refresh)
        control.report.connect(self.show_status)
        self.refresh()

    # ----- show -------------------------------------------------------------------------------

    def show_status(self, level: str, text: str) -> None:
        self.status.setStyleSheet(f"color: {LEVEL_COLOURS.get(level, '')};")
        self.status.setText(text)

    def refresh(self) -> None:
        control = self.control
        names, active = pr.profile_names(control.store), pr.active_name(control.store)
        self.combo.clear()
        self.combo.addItem(NO_PROFILE_TEXT, None)
        for name in names:
            self.combo.addItem(name, name)
        self.combo.setCurrentIndex(max(0, self.combo.findData(active)))
        running = bool(control.proxy.running)
        has_store = control.store is not None
        self.combo.setEnabled(has_store)
        self.save_button.setEnabled(running and has_store)
        self.delete_button.setEnabled(active in names)
        self.read_button.setEnabled(running)
        self.defaults_button.setEnabled(running)
        found = control.differences()
        self._show_differences(found)
        self.summary.setText(self._summary(found))
        reason = control.refusal()
        self.apply_button.setEnabled(
            not reason and not control.applying and any(not d.problem for d in found)
        )
        self.apply_button.setToolTip(reason)

    def _summary(self, found: list[pr.Difference]) -> str:
        control = self.control
        if control.store is None:
            return NO_STORE_TEXT
        if control.reference is None:
            return control.reference_error or (
                "No profile is selected. Select one, or save the present values as a profile."
            )
        name = control.reference.name
        if not control.proxy.running:
            return f"{name}: {NO_SESSION_TEXT}"
        text = f"{name}: {_count(len(found))}." if found else f"{name}: no differences."
        left = control.not_compared()
        if left:
            text += f" Not compared, no values yet: {', '.join(left)}."
        text = " ".join([text, *control.app_setting_texts()])
        reason = control.refusal()
        return f"{text} {reason}" if reason and found else text

    def _show_differences(self, found: list[pr.Difference]) -> None:
        self.tree.clear()
        for group, title in GROUP_TITLES.items():
            rows = [d for d in found if d.group == group]
            if not rows:
                continue
            top = QTreeWidgetItem([title])
            font = top.font(0)
            font.setBold(True)
            top.setFont(0, font)
            self.tree.addTopLevelItem(top)
            for d in rows:
                present = "not known" if d.present is None else str(d.present)
                failure = self.control.failures.get((d.group, d.name), "")
                problem = f"not sent: {d.problem}" if d.problem else failure
                note = "; ".join(t for t in (problem, d.note) if t)
                item = QTreeWidgetItem([d.name, present, str(d.wanted), note])
                item.setToolTip(3, note)
                if problem:
                    item.setForeground(3, Qt.GlobalColor.red)
                top.addChild(item)
            top.setExpanded(True)

    # ----- actions ----------------------------------------------------------------------------

    def _selected(self, index: int) -> None:
        self.status.clear()
        self.control.select(self.combo.itemData(index))

    def compare_again(self) -> None:
        self.status.clear()
        self.control.use_active()
        self.control.read()

    def _defaults(self) -> None:
        self.status.clear()
        self.control.use_defaults()
        self.control.read()

    def ask_name(self) -> str:
        """The name of the profile to save (empty: cancelled). The tests replace this."""
        name, ok = QInputDialog.getText(
            self,
            "Save the present values",
            f"Name of the unit profile. {pr.NAME_RULE}",
            text=pr.active_name(self.control.store) or "",
        )
        return name.strip() if ok else ""

    def save_as(self) -> None:
        self.status.clear()
        name = self.ask_name()
        if not name or not self._valid():
            return
        if name in pr.profile_names(self.control.store) and not self._confirm(
            "Replace the profile", f"Replace the unit profile '{name}' with the present values?"
        ):
            return
        self.control.save_present(name)

    def delete(self) -> None:
        name = pr.active_name(self.control.store)
        if name and self._confirm("Delete the profile", f"Delete the unit profile '{name}'?"):
            self.control.delete(name)

    def confirm_text(self, found: list[pr.Difference]) -> str:
        """The text of the confirmation: the profile, then the values. The strobe values are
        first, in their own group."""
        control = self.control
        lines: list[str] = []
        if control.reference is not None:
            name = control.reference.name
            kind = "The firmware defaults" if control.shows_defaults else "The unit profile"
            lines += [f"{kind}: {name}", ""]
        for group, title in GROUP_TITLES.items():
            rows = [d for d in found if d.group == group and not d.problem]
            if rows:
                lines += [f"{title}:"]
                lines += [
                    f"    {d.name}: {'not known' if d.present is None else d.present} -> {d.wanted}"
                    for d in rows
                ]
                lines.append("")
        blocked = [d.name for d in found if d.problem]
        if blocked:
            lines += [f"Not sent (refer to the notes): {', '.join(blocked)}.", ""]
        return "\n".join([*lines, CONFIRM_TEXT])

    def ask_apply(self) -> None:
        """The confirmation, then the apply. Nothing goes without the answer "Yes"."""
        self.status.clear()
        reason = self.control.refusal()
        if reason:
            self.show_status("warning", reason)
            return
        found = self.control.differences()
        if not self._confirm("Apply the differences", self.confirm_text(found)):
            if self._valid():
                self.show_status("info", "Cancelled. Nothing is sent.")
            return
        if self.control.differences() != found:
            self.show_status("warning", "The values changed. Examine them again. Nothing is sent.")
            return
        self.control.apply(found)  # it examines the arm state again

    def _confirm(self, title: str, text: str) -> bool:
        """A question with the default answer "No" and no key for "Yes" (as the bench arm)."""
        buttons = QMessageBox.StandardButton
        box = QMessageBox(QMessageBox.Icon.Question, title, text, buttons.Yes | buttons.No, self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setDefaultButton(buttons.No)
        box.setEscapeButton(buttons.No)
        box.button(buttons.Yes).setText("Yes")
        box.button(buttons.No).setText("No")
        yes = run_confirm_box(box)
        if shiboken6.isValid(box):
            box.deleteLater()
        return yes and self._valid()

    def _valid(self) -> bool:
        """The window still exists (the app can close it while a question is open)."""
        return shiboken6.isValid(self)
