"""The light for the pictures of the step pages "Camera pictures" and "Tee zones" (issues #613 and
#623, design 7.3).

With the 850 nm filters, the cameras see only a flash. Without a tee zone there are no watch
flashes, thus no picture. The core has the setup light for that (``core/watch_light.py``): the next
arm of the user makes watch flashes, and the ball gate stays closed, thus a trigger starts no shot.
It is only possible while the setup preview is open (``SetPreview``), and that stops the strobe.

``SetupLight`` keeps what the page asked for. The two pages share one object: only one of them shows
at a time, and a page that hides gives everything back. The rules:

- Nothing goes to the core before the user pushes the button. Its text tells before the click that
  it stops the strobe.
- The app never arms: the user pushes R. One request is for one arm. After the end of the light, the
  user asks again. The app never asks again by itself.
- The request goes to the core only when the strobe is not armed. The user activity of the click can
  extend the arm time, and the core refuses the light while such a command is on its way. Thus after
  a click in an armed state, the request waits for the confirmed stop.
- ``release`` gives everything back with one ``SetPreview(False)``: the core then ends the request
  and stops the strobe if it is armed for the light. The page calls it each time it hides, and the
  main window calls it each time another window of the app opens: the light is on only while the
  page is what the user looks at.
- ``look`` is for other light, for example a lamp: only ``SetPreview(True)``. It stops the strobe
  and puts the cameras in stream mode. It asks for no flash, and nothing can arm. It also operates
  with a lost link: the app then cannot stop the strobe, and the text tells it.
- When the light or the pictures end because the user started to leave the page or another window
  opened, R is a normal arm again. ``gone`` keeps this, and the page tells it, until the user asks
  again or leaves (``forget_end``).

``light_view`` is a pure function: the words of the page for the last events.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import Any

from PySide6.QtCore import QObject, Signal

from flopshot.core import commands as cmd
from flopshot.ui import style
from flopshot.ui.status import can_be_armed, is_unconfirmed

log = logging.getLogger(__name__)

USER = "preview"  # ``commands.SetWatchLight``: the user of the light in the core

POSSIBLY_ON_WORD = "possibly on"
ASK_BUTTON = "Stop the strobe, prepare the light"
AGAIN_BUTTON = "Ask for the light again"
END_BUTTON = "End the light"
#: The warning of docs/safety.md, section 2.3, "The setup light". Do not make it shorter.
EYES_TEXT = (
    "A person is at the unit while the strobe is armed. Keep 100 mm or more between the emitters "
    "and the eyes of persons and animals, also when you turn a lens. You cannot see the flashes. "
    "Keep children and animals away."
)
BEFORE_TEXT = (
    "The cameras see only a flash. This button stops the strobe, also a shot that is in work. Then "
    "push R: the strobe flashes only for the pictures (approximately 10 times each second). The "
    "ball gate stays closed: no shot. When you leave this page, the app stops the strobe again."
)
ARMED_NOW_TEXT = "The strobe is armed now. "
DOUBT_NOW_TEXT = "The app does not know if the strobe is armed. "
LOOK_BUTTON = "Stop the strobe, use a lamp"
LOOK_END_BUTTON = "End the pictures"
#: What the button does, before the click. The button itself tells that it stops the strobe.
LOOK_TIP = (
    "For other light at 850 nm, for example a lamp. This button stops the strobe, also a shot that "
    "is in work, and puts the cameras in stream mode. There is no flash, and R does not arm while "
    'this page has the cameras. This ends when you push "End the pictures", when you leave this '
    "page, when another window of the app opens, when the app window is made small, and at the end "
    "of the session. After it, R can arm for a shot."
)
#: Beside the button, and after the click, while the link is lost.
LOOK_LOST_TEXT = (
    "The controller is not connected: the app cannot stop the strobe now. The strobe possibly "
    "flashes until the link is back or the arm time ends."
)
GONE_TEXTS = {
    "light": "The light ended. R now arms for a shot.",
    "look": "The pictures ended. R now arms for a shot.",
}
LOOK_WORD = "lamp"
LOOK_NO_ARM_TEXT = "R does not arm now."
LOOK_TEXT = (
    "The strobe does not flash. The cameras see only other light at 850 nm, for example a lamp. "
    f"{LOOK_NO_ARM_TEXT}"
)
LOOK_STOPS_TEXT = "The app stops the strobe. Wait."
NO_SESSION_TEXT = "Start a session first."
NO_LINK_TEXT = "The controller is not connected: no light is possible."
FIRMWARE_TEXT = "A firmware update uses the controller. Wait until it is complete."
ASKED_TEXT = "The app stops the strobe and asks for the light. Wait."
ON_TEXT = "Push Stop (Esc) or leave this page to end it."
ENDED_TEXT = 'R does not arm now. Push "Ask for the light again", or leave this page.'


@dataclass(frozen=True, slots=True)
class LightInputs:
    """The state for the words. ``event``: the last ``WatchLightEvent`` of the session."""

    session: str = "none"
    connected: bool = False
    firmware_busy: bool = False
    looking: bool = False  # ``SetupLight.looking``
    held: bool = False
    event: Any | None = None
    armed: bool = False
    unconfirmed: bool = False
    gone: str = ""  # ``SetupLight.gone``


@dataclass(frozen=True, slots=True)
class LightView:
    word: str  # never "off" or "ended" alone while the strobe possibly flashes
    colour: str
    text: str
    ask: str = ""  # the text of the button that asks, or "": no button
    ask_enabled: bool = True
    end: str = ""  # the text of the button that ends it, or "": no button
    problem: bool = False
    look_enabled: bool = False  # the button for other light
    look_note: str = ""  # beside that button
    gone: str = ""  # the light or the pictures ended, and R is a normal arm again


def light_view(i: LightInputs) -> LightView:
    running = i.session == "running"
    note = LOOK_LOST_TEXT if running and not i.connected else ""
    view = replace(_light_view(i), look_enabled=running, look_note=note)
    # The end of the light is not always the end of the flashes (a stop without an answer).
    possibly = bool(getattr(i.event, "possibly_on", False))
    return replace(view, word=POSSIBLY_ON_WORD, colour=style.WARNING) if possibly else view


def _light_view(i: LightInputs) -> LightView:
    grey = "#a4a9b2"
    if not i.held:
        blocked = (
            NO_SESSION_TEXT
            if i.session != "running"
            else FIRMWARE_TEXT
            if i.firmware_busy
            else ""
            if i.connected
            else NO_LINK_TEXT
        )
        now = DOUBT_NOW_TEXT if i.unconfirmed else ARMED_NOW_TEXT if i.armed else ""
        possibly = bool(getattr(i.event, "possibly_on", False))
        ends = getattr(i.event, "state", "off") != "off"  # the core did not tell the end yet
        gone = "" if blocked or possibly or ends else GONE_TEXTS.get(i.gone, "")
        now = f"{gone} {now}" if gone else now
        text = i.event.text if possibly and i.event is not None else blocked or now + BEFORE_TEXT
        # Without a session the app does not know the strobe: the safety block tells what it knows.
        word = "off" if i.session == "running" else "no session"
        return LightView(word, grey, text, ASK_BUTTON, not blocked, problem=possibly, gone=gone)
    if i.looking:
        wait = i.armed or i.unconfirmed
        if not i.connected:
            word, colour = (POSSIBLY_ON_WORD, style.WARNING) if wait else (LOOK_WORD, grey)
            return LightView(
                word,
                colour,
                f"{LOOK_LOST_TEXT} {LOOK_NO_ARM_TEXT}",
                ASK_BUTTON,
                False,
                end=LOOK_END_BUTTON,
                problem=True,
            )
        text = LOOK_STOPS_TEXT if wait else LOOK_TEXT
        return LightView(LOOK_WORD, grey, text, ASK_BUTTON, i.connected, end=LOOK_END_BUTTON)
    event = i.event
    if event is None:
        text = ASKED_TEXT if i.connected else NO_LINK_TEXT
        return LightView("asked", grey, text, end=END_BUTTON, problem=not i.connected)
    if event.refused == USER:
        # The reason of the core, for example "armed without the watch flashes: a trigger starts a
        # shot now".
        return LightView(
            "refused",
            "#ff6a63",
            event.text,
            AGAIN_BUTTON,
            i.connected,
            end=END_BUTTON,
            problem=True,
        )
    if event.state == "on":
        return LightView("on", "#4cd27a", f"{event.text} {ON_TEXT}", end=END_BUTTON)
    if event.state == "waiting":
        return LightView("push R", "#f0a03c", event.text, end=END_BUTTON)
    return LightView(
        "ended",
        style.MISSED,
        f"{event.text} {ENDED_TEXT}",
        AGAIN_BUTTON,
        i.connected,
        end=END_BUTTON,
        problem=bool(event.possibly_on),
    )


class SetupLight(QObject):
    """The commands of the page. ``held``: the page has the setup preview of the core open."""

    changed = Signal()

    def __init__(self, proxy: Any, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.proxy = proxy
        self.held = False
        self.event: Any | None = None
        #: "light" or "look": it ended by ``release``, and the user did not ask again.
        self.gone = ""
        self._asked = False  # for the light, not only for the pictures
        self._due = False  # the request of the last click waits for the confirmed stop
        #: The start of the last light (its request) and its end, or None: it goes on.
        self._since_ns: int | None = None
        self._until_ns: int | None = None
        proxy.events.watch_light.connect(self._on_event)
        proxy.events.arm_state.connect(lambda _arm: self._send_request())

    def _on_event(self, event: Any) -> None:
        self.event = event
        if event.state != "off":
            if self._since_ns is None or self._until_ns is not None:
                self._since_ns, self._until_ns = event.t_ns, None
        elif self._until_ns is None:
            self._until_ns = event.t_ns
        self.changed.emit()

    @property
    def on(self) -> bool:
        """The page has the light, and the core tells "on"."""
        return self.held and getattr(self.event, "state", "") == "on"

    @property
    def looking(self) -> bool:
        """The page has the cameras for other light (``look``), and did not ask for the flashes."""
        return self.held and not self._asked

    def was_there(self, since_ns: int, until_ns: int) -> bool:
        """The light was asked for or on at a time between the two: a trigger of that time started
        no shot because of the light."""
        start, end = self._since_ns, self._until_ns
        return start is not None and start <= until_ns and (end is None or end >= since_ns)

    def ask(self) -> None:
        """The button. The user activity first (design 9.1). ``SetPreview`` stops the strobe."""
        if self._open():
            self._asked = self._due = True
            self._send_request()
        self.changed.emit()

    def look(self) -> None:
        """The button for other light: the pictures of the cameras, and no flash."""
        if not self.held:
            event = self.event
            self._open()
            if getattr(event, "possibly_on", False):
                self.event = event  # a lost link: the doubt about the light stays
            self.changed.emit()

    def _open(self) -> bool:
        commands: list[object] = [cmd.UserActivity()]
        if not self.held:
            commands.append(cmd.SetPreview(True))
        self.event = None
        if any(self.proxy.command(command) is False for command in commands):
            return False
        self.held, self.gone = True, ""
        return True

    def _send_request(self) -> None:
        arm = self.proxy.arm_state
        if self._due and not (arm is not None and (can_be_armed(arm) or is_unconfirmed(arm))):
            self._due = False
            self.proxy.command(cmd.SetWatchLight(USER, True))

    def end(self) -> None:
        """The button "End the light" or "End the pictures"."""
        if self.held:
            self.proxy.command(cmd.UserActivity())
            self.release()
            self.forget_end()

    def forget_end(self) -> None:
        """The user ended it, or left the page: there is nothing to tell."""
        if self.gone:
            self.gone = ""
            self.changed.emit()

    def release(self) -> None:
        """Give the light and the cameras back. Never raises: a page that hides must hide."""
        if not self.held:
            return
        self.gone = "light" if self._asked else "look"
        self.held = self._asked = self._due = False
        try:
            self.proxy.command(cmd.SetPreview(False))
        except Exception:
            log.exception("the end of the setup light")
        self.changed.emit()

    def session_gone(self) -> None:
        """The session ended or starts: the core has no request any more."""
        self.held = self._asked = self._due = False
        self.event = self._since_ns = self._until_ns = None
        self.gone = ""
        self.changed.emit()
