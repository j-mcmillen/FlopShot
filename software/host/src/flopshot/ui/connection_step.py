"""The step "Connection" as a page (design 10.1, issue #613).

One card for the controller and one for each camera: the state in one word, the values, the cause of
a problem in words, and what to do. A device with a problem has one button, "Connect again". It
sends what the row of the page Setup sends (``Reconnect``, after the user activity). A device that
operates has no button: for the controller, ``Reconnect`` closes its port and opens it again, and
the core refuses that while the strobe is armed. The menu Connection still has it.

The port and the cameras of a session cannot change: the page tells to start the app again.

(``ui/connection_page.py`` is another thing: the first-start window, before the main window.)

``device_views`` is a pure function of the last events. Safety: to show the page sends nothing.
"""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QBoxLayout, QFormLayout, QHBoxLayout, QWidget

from flopshot.core.health import failed_text
from flopshot.ui import style
from flopshot.ui.fit import ElidedButton
from flopshot.ui.hit_state import KEEP_AWAY_TEXT, TRIES_AGAIN_TEXT, USUAL_LOST_TEXTS, sentence
from flopshot.ui.setting_editors import set_css, text_label
from flopshot.ui.setup_steps import (
    CONNECT_AGAIN,
    OTHER_DEVICE_TEXT,
    START,
    StepKey,
    StepState,
)
from flopshot.ui.step_page import STATE_COLOURS, Card, StepPage, push_button
from flopshot.ui.top_bar import SMALL_WIDTH

DEVICES = ("controller", "a", "b")
NAMES = {"controller": "Controller", "a": "Camera A", "b": "Camera B"}
INTRO_TEXT = (
    "The controller and the two cameras of this session. The app connects to them when a session "
    f"starts. {OTHER_DEVICE_TEXT}"
)
SETTINGS_TEXT = "Controller settings..."
NOT_KNOWN = "not known"
NO_ERROR_TEXT = "none in this session"
NO_SESSION_TEXT = "Start a session: the app then connects to it."
STARTING_TEXT = "The session starts. Wait."
ENDING_TEXT = "The session ends. Wait."
RELEASED_TEXT = "A firmware update uses the controller. Wait until it is complete."
CONNECTS_TEXT = "The app connects to the controller. Wait."
NO_STATE_TEXT = "The app has no state of this camera yet. Wait."
CONTROLLER_CABLE_TEXT = "Examine the USB cable and the power supply."
CAMERA_CABLE_TEXT = "Examine its USB cable, then push Connect again."
STOP_FIRST_TEXT = "Push Stop (Esc) first: the strobe can be armed."
CONNECT_TEXT = "Then push Connect again."
#: A page that is narrower than this puts the two cameras one below the other.
WIDE_PX = 760


@dataclass(frozen=True, slots=True)
class ConnectionInputs:
    """The last events and values that the main window has."""

    session: str = "none"  # ``AppProxy.state``
    link_status: Any | None = None
    cameras: Mapping[str, Any | None] = field(default_factory=dict)
    #: ``SessionInfo.cameras``: the device of each camera (name, serial, path).
    devices: Mapping[str, Any | None] = field(default_factory=dict)
    #: The time and the last text of a device that was lost in this session.
    errors: Mapping[str, tuple[str, str]] = field(default_factory=dict)
    #: The strobe is or can be armed: nobody goes to the unit.
    can_be_armed: bool = False


@dataclass(frozen=True, slots=True)
class DeviceView:
    """What the card of one device shows."""

    state: StepState
    word: str
    facts: tuple[tuple[str, str], ...] = ()
    cause: str = ""
    connect: bool = False


def device_views(i: ConnectionInputs) -> dict[str, DeviceView]:
    return {
        "controller": _controller(i),
        "a": _camera(i, "a"),
        "b": _camera(i, "b"),
    }


def _no_session(i: ConnectionInputs) -> DeviceView | None:
    text = {"none": NO_SESSION_TEXT, "starting": STARTING_TEXT, "ending": ENDING_TEXT}.get(
        i.session
    )
    word = "no session" if i.session == "none" else "wait"
    return None if text is None else DeviceView(StepState.NOT_KNOWN, word, cause=text)


def _last_error(i: ConnectionInputs, target: str, status: Any | None) -> str:
    """The time and the text. While the device is lost, the cause below has the text."""
    if target not in i.errors:
        return NO_ERROR_TEXT
    when, text = i.errors[target]
    lost = status is not None and not status.connected
    return f"{when}, see below" if lost else f"{when}  {text}"


def _controller(i: ConnectionInputs) -> DeviceView:
    if (view := _no_session(i)) is not None:
        return view
    link = i.link_status
    hello = getattr(link, "hello", None) or {}
    facts = (
        ("Port", str(getattr(link, "port", None) or NOT_KNOWN)),
        ("Firmware", str(hello.get("fw") or NOT_KNOWN)),
        ("Protocol version", str(hello.get("proto") or NOT_KNOWN)),
        ("Last error", _last_error(i, "controller", link)),
    )
    if link is not None and getattr(link, "released", False):
        return DeviceView(StepState.NOT_KNOWN, "released", facts, RELEASED_TEXT)
    if link is None or (link.connected and not link.ready):
        return DeviceView(StepState.NOT_KNOWN, "connects", facts, CONNECTS_TEXT)
    if link.connected:
        failure = failed_text(getattr(link, "failed", ()))
        if failure:
            return DeviceView(StepState.PROBLEM, "connected, start failure", facts, failure)
        return DeviceView(StepState.DONE, "connected", facts)
    away = f"{KEEP_AWAY_TEXT} " if i.can_be_armed else ""
    text = sentence(link.text) or "The controller is disconnected."
    # Without the app's own second try, the text of the core tells the cause.
    usual = getattr(link, "no_answer", False) or text.startswith(USUAL_LOST_TEXTS)
    tries = "" if "tries to connect again" in text else f" {TRIES_AGAIN_TEXT}"
    then = f"{CONTROLLER_CABLE_TEXT}{tries}" if usual else CONNECT_TEXT
    word = "no answer" if getattr(link, "no_answer", False) else "not connected"
    return DeviceView(StepState.PROBLEM, word, facts, f"{away}{text} {then}", connect=True)


def _camera(i: ConnectionInputs, camera: str) -> DeviceView:
    if (view := _no_session(i)) is not None:
        return view
    device, status = i.devices.get(camera), i.cameras.get(camera)
    mode = getattr(status, "mode", None)
    facts = (
        ("Name", str(getattr(device, "name", None) or NOT_KNOWN)),
        # A camera without a serial number has its USB path (cameras/identity.py).
        ("Serial number", str(getattr(device, "serial", None) or NOT_KNOWN)),
        ("Mode", f"{mode} mode" if mode else NOT_KNOWN),
        ("Last error", _last_error(i, camera, status)),
    )
    if status is None:
        return DeviceView(StepState.NOT_KNOWN, "wait", facts, NO_STATE_TEXT)
    if status.connected:
        return DeviceView(StepState.DONE, "connected", facts)
    # With the link, the user can end the arm: the cable is at the unit.
    link = i.link_status
    linked = link is not None and link.connected and link.ready
    away = f"{STOP_FIRST_TEXT if linked else KEEP_AWAY_TEXT} " if i.can_be_armed else ""
    text = sentence(status.text) or "The camera is disconnected."
    return DeviceView(
        StepState.PROBLEM, "not connected", facts, f"{away}{text} {CAMERA_CABLE_TEXT}", connect=True
    )


class DeviceCard(Card):
    """One device."""

    def __init__(self, target: str) -> None:
        super().__init__(NAMES[target])
        self.target = target
        self.view: DeviceView | None = None
        self.values = QWidget()
        self.form = QFormLayout(self.values)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.fact_labels: dict[str, Any] = {}
        self.cause_label = text_label(name=f"cause_{target}")
        what = "the controller" if target == "controller" else NAMES[target].lower()
        self.connect_button = push_button(CONNECT_AGAIN, f"Connect {what} again now")
        self.rows.addWidget(self.values)
        self.rows.addWidget(self.cause_label)
        line = QHBoxLayout()
        line.addWidget(self.connect_button)
        line.addStretch(1)
        self.buttons = line
        self.rows.addLayout(line)
        self.rows.addStretch(1)

    def show_view(self, view: DeviceView) -> None:
        if view == self.view:
            return
        self.view = view
        self.show_word(view.word, STATE_COLOURS[view.state])
        for name, value in view.facts:
            label = self.fact_labels.get(name)
            if label is None:
                label = self.fact_labels[name] = text_label()
                self.form.addRow(f"{name}:", label)
            label.setText(value)
        self.values.setVisible(bool(view.facts))
        self.cause_label.setText(view.cause)
        self.cause_label.setVisible(bool(view.cause))
        problem = view.state is StepState.PROBLEM
        set_css(self.cause_label, f"color: {'#ffb0ab' if problem else '#c3c7ce'};")
        self.connect_button.setVisible(view.connect)
        set_css(
            self.connect_button,
            style.button_css(style.MISSED, style.BACKGROUND, 4) if view.connect else "",
        )


class ConnectionStepPage(StepPage):
    """The page. The main window gives it the last events (``show_state``)."""

    def __init__(self, proxy: Any, parent: QWidget | None = None) -> None:
        super().__init__(StepKey.CONNECTION, INTRO_TEXT, parent)
        self.proxy = proxy
        #: The time of day and the last text of each device that was lost in this session.
        self.errors: dict[str, tuple[str, str]] = {}
        self._labels = 0
        self.cards = {target: DeviceCard(target) for target in DEVICES}
        for target, card in self.cards.items():
            card.connect_button.clicked.connect(
                lambda _=False, t=target: self.ask_main_window(f"reconnect:{t}")
            )
        self.settings_button = push_button(
            SETTINGS_TEXT, "Open the page Settings, section Trigger", min_text="Controller"
        )
        self.settings_button.clicked.connect(lambda: self.ask_main_window("controller"))
        self.cards["controller"].buttons.insertWidget(1, self.settings_button)
        self.start_button: ElidedButton = push_button(START, "Open the window for a new session")
        self.start_button.clicked.connect(lambda: self.ask_main_window("start_session"))
        start = QHBoxLayout()
        start.addWidget(self.start_button)
        start.addStretch(1)
        self.body.addLayout(start)
        self.body.addWidget(self.cards["controller"])
        self.cameras = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.cameras.setSpacing(6)
        self.cameras.addWidget(self.cards["a"], 1)
        self.cameras.addWidget(self.cards["b"], 1)
        self.body.addLayout(self.cameras)
        self.body.addStretch(1)
        events = proxy.events
        events.link_status.connect(self._on_link)
        events.camera_status.connect(self._on_camera)
        self.show_state(ConnectionInputs())

    def _on_link(self, status: Any) -> None:
        # The user asked for the close, or the firmware update did: no error.
        wanted = getattr(status, "asked", False) or getattr(status, "released", False)
        if not status.connected and not wanted:
            self._keep_error("controller", status)

    def _on_camera(self, status: Any) -> None:
        if not status.connected and status.camera in self.cards:
            self._keep_error(status.camera, status)

    def _keep_error(self, target: str, status: Any) -> None:
        when = time.strftime("%H:%M:%S", time.localtime(self.proxy.utc_s(status.t_ns)))
        self.errors[target] = (when, sentence(status.text) or "Disconnected.")

    def clear_errors(self) -> None:
        """A new session, or the end of one."""
        self.errors.clear()

    def show_state(self, inputs: ConnectionInputs) -> None:
        for target, view in device_views(inputs).items():
            self.cards[target].show_view(view)
        self.start_button.setVisible(inputs.session == "none")
        labels = sum(len(card.fact_labels) for card in self.cards.values())
        if labels != self._labels:  # new labels get the size of the others
            self._labels = labels
            self.set_window_width(self._width or SMALL_WIDTH)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        wide = self.width() >= WIDE_PX
        direction = QBoxLayout.Direction
        self.cameras.setDirection(direction.LeftToRight if wide else direction.TopToBottom)
