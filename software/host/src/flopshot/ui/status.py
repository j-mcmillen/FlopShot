"""The status row and the session row of the main window (design 10.1, issue #32).

The status row: the controller (with the firmware version), camera A, camera B (with the
mode), the free disk space, the calibration, the link to OpenGolfSim (issue #425), the tee
indicator (ui/tee_status.py) and the arm state with a countdown. Each connection has a button
to connect again (``Reconnect``).

The arm indicator never says "NOT ARMED" when the strobe can be armed (design 10.1):

- ``ArmState.armed`` True: "ARMED", "STOP SENT - STILL ARMED" (state "stopped"), "FAULT -
  STOP NOT CONFIRMED" (state "fault") or "MAYBE ARMED until hh:mm:ss (not confirmed)"
  (``ArmState.unconfirmed``).
- ``ArmState.armed`` False and ``unconfirmed`` True: a new session before the controller
  confirmed the ``stop`` of the session start (design 9.1). "MAYBE ARMED until hh:mm:ss
  (stop not confirmed)" while the arm of the last session can still be on, else "MAYBE
  ARMED (stop not confirmed)". The arm state is not known.
- No session: "Arm state not known (no session)". If the last session ended while its last
  ``ArmState`` said armed, "MAYBE ARMED until hh:mm:ss (stop not confirmed)" until 2 s
  after the end of that arm time.

The controller indicator is red with the names of the parts while the controller reports a
start failure (``LinkStatus.failed``, issue #429).

The session row: the session name and the counts of critical path stage 3
(``SessionCountsEvent``): the ball images in a row (target 100), the first-trigger complete
sets in the last 100 attempts (target 95 of 100), the false triggers, the attempts and the
missed shots. It also gives the time that remains for automatic extensions and the reason
why the app cannot arm.

The countdowns use the app clock: ``tick(now_ns)`` updates them.
"""

from __future__ import annotations

import functools
import itertools
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast, get_args

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QVBoxLayout, QWidget

from flopshot.core.health import failed_text
from flopshot.core.outputs import ArmState, ArmStateName
from flopshot.core.referencing import OUTPUT_OFF_TEXT
from flopshot.output.sendstate import LinkState
from flopshot.ui import style
from flopshot.ui.bridge import ARM_END_GRACE_S
from flopshot.ui.fit import ElidedButton, ElidedLabel, PriorityRow, two_line_width
from flopshot.ui.tee_status import TeeBadge, tee_indicator

#: Critical path stage 3 (docs/critical-path.md): 100 ball images in a row, and 95 of 100
#: attempts with a complete set from the first trigger.
ROW_TARGET = 100
FIRST_TRIGGER_TARGET = 95
ATTEMPTS_WINDOW = 100

NO_SESSION_TEXT = "Arm state not known (no session)"
#: The space between two texts of the session row (pixels).
SESSION_ROW_GAP_PX = 12
#: The characters of "Session: <name>" that the session row shows at its minimum width.
SESSION_NAME_MIN_CHARS = 16

# ---------------------------------------------------------------- text (no Qt)


def seconds_left(end_ns: int | None, now_ns: int) -> int | None:
    """Whole seconds from now to ``end_ns`` (rounded up, never below 0)."""
    if end_ns is None:
        return None
    remaining = end_ns - now_ns
    if remaining <= 0:
        return 0
    return -(-remaining // 1_000_000_000)


def duration_text(seconds: int | None) -> str:
    """``287 s`` below 10 minutes, ``41 min`` from 10 minutes, ``-`` when not known."""
    if seconds is None:
        return "-"
    if seconds < 600:
        return f"{seconds} s"
    return f"{seconds // 60} min"


def clock_text(wall_s: float) -> str:
    """The local time of day ``hh:mm:ss`` of a ``time.time()`` value."""
    return time.strftime("%H:%M:%S", time.localtime(wall_s))


@dataclass(frozen=True, slots=True)
class ArmView:
    text: str
    colour: str
    detail: str  # tooltip and second line: the core text and why it cannot arm


def is_unconfirmed(arm: Any) -> bool:
    """``ArmState.unconfirmed``: the arm state is assumed, the controller did not confirm it."""
    return bool(arm.unconfirmed)


def can_be_armed(arm: Any | None) -> bool:
    """True when the ``ArmState`` says (or cannot exclude) that the strobe is armed."""
    if arm is None:
        return False
    return bool(arm.armed) or arm.state in ("armed", "bench") or is_unconfirmed(arm)


#: The mark of the core message (source "arm") when a request of the arm manager ended
#: without its command (``ArmManager.on_job`` in core/arm.py: "<what> not sent: <reason>"),
#: for example after a refused tee watcher setting (review note N13). The core keeps the text
#: of the ``ArmState`` ("Not armed. Arm requested.") until the next change of the arm state.
#: (A text that starts with the word of the arm command is not allowed here: the source scan
#: of tests/test_core_safety.py. The arm badge uses the message only while the strobe cannot
#: be armed, thus the messages of the extensions do not change it.)
ARM_NOT_SENT_MARK = " not sent: "


def is_arm_not_sent(message: Any) -> bool:
    """True for the core message that tells why a request of the arm manager did not go."""
    text = str(getattr(message, "text", ""))
    return getattr(message, "source", "") == "arm" and ARM_NOT_SENT_MARK in text


def cannot_arm_text(arm: Any | None) -> str:
    """``Cannot arm: <reason>`` when the core cannot arm and the strobe is not armed."""
    if arm is None or arm.can_arm or not arm.reason or can_be_armed(arm):
        return ""
    return f"Cannot arm: {arm.reason}"


LINK_LOST_DETAIL = (
    "The app cannot stop the strobe. The strobe stays armed until the end of the arm time."
)
MAYBE_DETAIL = (
    "The controller did not confirm the arm state. The strobe can be armed until this time. "
    "Keep away from the emitters. Push Stop (Esc) to send stop again."
)
START_DETAIL = (
    "The app sends 'stop' at the start of each session: a crashed app or an earlier session "
    "can leave the strobe armed. The controller did not confirm the stop yet. Keep away from "
    "the emitters."
)
AFTER_SESSION_DETAIL = (
    "The session ended while the strobe was armed, and the controller did not confirm a stop. "
    "The firmware disarms the strobe at the end of the arm time. Keep away from the emitters "
    "until this time."
)


def arm_view(
    arm: Any | None,
    now_ns: int,
    link_connected: bool = True,
    *,
    wall_now_s: float | None = None,
    maybe_armed_until_s: float | None = None,
    not_sent: str = "",
) -> ArmView:
    """The text of the arm indicator for an ``ArmState`` (contract section 3).

    ``arm`` None: no session. ``maybe_armed_until_s`` (wall clock): the arm of the last
    session that can still be on (``AppProxy.maybe_armed_until_s``). ``wall_now_s``: the
    wall clock now (default ``time.time()``), for the times of day. ``not_sent``: the core
    message of an arm request that did not arm, after this ``ArmState`` (``is_arm_not_sent``):
    the tooltip shows it in place of the text of the state while the strobe cannot be armed.
    """
    wall = time.time() if wall_now_s is None else wall_now_s
    last_on = maybe_armed_until_s is not None and wall < maybe_armed_until_s + ARM_END_GRACE_S
    if arm is None:
        if last_on and maybe_armed_until_s is not None:
            until = clock_text(maybe_armed_until_s)
            text = f"MAYBE ARMED until {until} (stop not confirmed)"
            return ArmView(text, style.ARMED, AFTER_SESSION_DETAIL)
        return ArmView(
            NO_SESSION_TEXT,
            style.NEUTRAL,
            "No session: the app does not know the arm state of the controller.",
        )
    state = arm.state
    armed = bool(arm.armed)
    left = duration_text(seconds_left(arm.arm_end_ns, now_ns))
    lost = "" if link_connected else " (link lost)"
    details = [arm.text] if arm.text else []
    if not_sent and not can_be_armed(arm):
        details = [not_sent]  # in place of "Not armed. Arm requested." (review note N13)
    if cannot_arm_text(arm):
        details.append(cannot_arm_text(arm))
    if armed and not link_connected:
        details.append(LINK_LOST_DETAIL)
    detail = "\n".join(details)
    if state == "fault":
        if armed or is_unconfirmed(arm):
            return ArmView(f"FAULT - STOP NOT CONFIRMED{lost}", style.FAIL, detail)
        return ArmView("FAULT - NOT ARMED", style.FAIL, detail)
    if state == "stopped" and armed:
        return ArmView(f"STOP SENT - STILL ARMED {left}{lost}", style.ARMED, detail)
    if state == "stopped" and not armed and is_unconfirmed(arm):
        # The session start: the arm state is not known until the controller confirms the
        # stop. The arm of the last session can still be on.
        detail = "\n".join([*details, START_DETAIL])
        if last_on and maybe_armed_until_s is not None:
            until = clock_text(maybe_armed_until_s)
            return ArmView(
                f"MAYBE ARMED until {until} (stop not confirmed){lost}", style.ARMED, detail
            )
        return ArmView(f"MAYBE ARMED (stop not confirmed){lost}", style.ARMED, detail)
    if is_unconfirmed(arm):
        until = ""
        end_s = None if arm.arm_end_ns is None else wall + (arm.arm_end_ns - now_ns) / 1e9
        if last_on and maybe_armed_until_s is not None:
            end_s = maybe_armed_until_s if end_s is None else max(end_s, maybe_armed_until_s)
        if end_s is not None:
            until = f" until {clock_text(end_s)}"
        detail = "\n".join([*details, MAYBE_DETAIL])
        return ArmView(f"MAYBE ARMED{until} (not confirmed){lost}", style.ARMED, detail)
    if state in ("armed", "bench") or armed:
        text = f"ARMED (bench test) {left}" if state == "bench" else f"ARMED {left}"
        return ArmView(f"{text}{lost}", style.ARMED, detail)
    if state == "stopped":
        return ArmView("NOT ARMED (stopped)", style.NEUTRAL, detail)
    return ArmView("NOT ARMED", style.NEUTRAL, detail)


@functools.cache
def arm_text_samples() -> tuple[str, ...]:
    """Each text that the arm indicator can show, with the widest times (``599 s``, ``10
    min``). The arm badge is wide enough to show each of them in two lines."""
    s = 1_000_000_000
    wall = 0.0
    texts = {arm_view(None, 0, wall_now_s=wall, maybe_armed_until_s=until) for until in (None, 1.0)}
    for state, armed, unconfirmed, end_s, connected, until in itertools.product(
        get_args(ArmStateName),
        (False, True),
        (False, True),
        (None, 599, 600),
        (False, True),
        (None, 1.0),
    ):
        arm = ArmState(
            0,
            armed,
            "",
            state,
            arm_end_ns=None if end_s is None else end_s * s,
            unconfirmed=unconfirmed,
        )
        texts.add(arm_view(arm, 0, connected, wall_now_s=wall, maybe_armed_until_s=until))
    return tuple(sorted(view.text for view in texts))


def auto_text(arm: Any | None, now_ns: int) -> str:
    """The time that remains for automatic extensions, or ``-``."""
    if arm is None or arm.state != "armed" or arm.auto_end_ns is None:
        return "-"
    return duration_text(seconds_left(arm.auto_end_ns, now_ns))


def counts_texts(counts: Any | None) -> tuple[str, str, str, str]:
    """The four count texts of the session row for a ``SessionCountsEvent`` (or None)."""
    if counts is None:
        return (
            "ball images in a row -",
            "first-trigger complete -",
            "false triggers -",
            "attempts -",
        )
    return (
        f"ball images in a row {counts.ball_images_in_a_row} / {ROW_TARGET}",
        # The tooltip gives the target (the row also has the reference data, issue #140).
        f"first-trigger complete {counts.first_trigger_complete} of {counts.attempts_in_window}",
        f"false triggers {counts.false_trigger_count}",
        f"attempts {counts.attempts}  missed {counts.missed}",
    )


def link_text(status: Any | None) -> tuple[str, str]:
    """(text, colour) of the controller indicator for a ``LinkStatus``."""
    if status is None:
        return "Controller -", style.NEUTRAL
    hello = status.hello or {}
    fw = hello.get("fw")
    version = f" fw {fw}" if fw else ""
    if status.connected and status.ready:
        failed = getattr(status, "failed", ())  # until a start-up without a failure (12)
        if failed:
            return f"Controller START FAILURE: {', '.join(failed)}", style.FAIL
        return f"Controller OK{version}", style.OK
    if status.connected:
        return f"Controller connecting{version}", style.WARNING
    if getattr(status, "released", False):  # the app closed the port itself (design 10.2)
        return "Controller RELEASED (firmware update)", style.WARNING
    if getattr(status, "no_answer", False):  # the port opens, the controller is silent (12)
        return "Controller NO ANSWER", style.FAIL
    return "Controller DISCONNECTED", style.FAIL


def link_tooltip(status: Any | None) -> str:
    """The text of the core and, for a start failure, what does not operate and what to do."""
    if status is None:
        return ""
    failure = failed_text(getattr(status, "failed", ())) if status.ready else None
    return status.text if failure is None else f"{status.text}\n{failure}"


def camera_text(camera: str, status: Any | None) -> tuple[str, str]:
    """(text, colour) of a camera indicator for a ``CameraStatus``."""
    name = f"Camera {camera.upper()}"
    if status is None:
        return f"{name}: -", style.NEUTRAL
    mode = f" {status.mode}" if status.mode else ""
    if status.connected:
        return f"{name} OK{mode}", style.OK
    return f"{name} DISCONNECTED", style.FAIL


def disk_amount(free_gb: float) -> str:
    """The free space with its unit: GB up to 999 GB, else TB (1 TB = 1024 GB, the units of
    Windows Explorer, as ``storage.disk``) with one decimal below 100 TB. The number has at
    most four characters, so that the disk badge never makes the window wider than 1366 px
    (one em for each character on the Windows runner of CI without fonts)."""
    if free_gb < 999.5:
        return f"{free_gb:.0f} GB"
    tb = free_gb / 1024.0
    return f"{tb:.1f} TB" if tb < 99.95 else f"{tb:.0f} TB"


def disk_text(status: Any | None) -> tuple[str, str]:
    if status is None:
        return "Disk -", style.NEUTRAL
    colour = {"ok": style.OK, "low": style.WARNING}.get(status.level, style.FAIL)
    return f"{disk_amount(status.free_gb)} free", colour


def disk_min_text(status: Any | None) -> str:
    """The text that the disk badge shows at its minimum width (with the ellipsis): the
    number of GB or TB, so that a narrow window never shows a part of the number."""
    if status is None:
        return "Disk"
    return disk_amount(status.free_gb).split()[0]


def calibration_text(cal: Any | None) -> tuple[str, str, str]:
    """Return ``(badge_text, colour, tooltip)`` for calibration and movement state.

    A camera calibration that cannot be read or does not apply to the cameras gives "Cam cal
    problem" (review I1, I2 of pull request #201). A provisional camera calibration adds
    "(provisional)" to the badge (review I4): the analysis uses it."""
    text, colour, tip = _calibration_badge(cal)
    provisional = cal is not None and getattr(cal, "camera_optics", None) == "provisional"
    if provisional and text.startswith(("Cal ok", "Cal warn", "Cal fail", "No sess cal")):
        text += " (provisional)"
        used = "" if getattr(cal, "camera_waiting", False) else ": the analysis uses it"
        tip += (
            "\nThe camera calibration is provisional (no IR filters or focus not locked)"
            f"{used}. Calibrate again with the IR filters and locked focus."
        )
    return text, colour, tip


def _calibration_badge(cal: Any | None) -> tuple[str, str, str]:
    if cal is None:
        return "Calibration", style.NEUTRAL, "Open camera and session calibration."
    moved = getattr(cal, "movement", "") == "moved"
    # Review R1-N6 of #202: the gate lock is the more important fact for the user, thus the
    # state "session calibration" comes first, also when the unit moved.
    if getattr(cal, "session_cal_active", False):
        tip = (
            "Session calibration state active: the ball gate is locked until the fixture is "
            "removed (or until you leave the state in the calibration window)."
        )
        if moved:
            tip += "\nThe unit moved after the last session calibration: calibrate again."
        return ("Calibrating (gate locked)", style.WARNING, tip)
    if moved:
        return (
            "UNIT MOVED",
            style.FAIL,
            "Unit moved after session calibration. Click to run session calibration again.",
        )
    problem = getattr(cal, "camera_problem", "")
    if problem:
        return "Cam cal problem", style.FAIL, problem
    cid = getattr(cal, "camera_calibration_id", None)
    if not cid:
        return (
            "No cam cal",
            style.WARNING,
            "No camera calibration exists. Click Tools -> Calibration to calibrate.",
        )
    sc_id = getattr(cal, "session_calibration_id", None)
    status = getattr(cal, "status", None)
    dist = getattr(cal, "distance_m", None)
    if not sc_id and getattr(cal, "camera_waiting", False):
        return (
            "No sess cal",
            style.NEUTRAL,
            f"The app waits for the second camera before it uses the calibration {cid}: the "
            "first camera is on the USB port that the other camera had at the calibration.",
        )
    if not sc_id:
        return (
            "No sess cal",
            style.NEUTRAL,
            f"Camera calibration {cid} active; no session calibration.",
        )
    dist_txt = f" {dist:.2f} m" if isinstance(dist, (int, float)) else ""
    if status == "ok":
        return (
            f"Cal ok{dist_txt}",
            style.OK,
            getattr(cal, "text", "") or f"Session calibration {sc_id}",
        )
    if status == "warning":
        reasons = ", ".join(getattr(cal, "reasons", ()) or ())
        return f"Cal warn{dist_txt}", style.WARNING, reasons or f"Session calibration {sc_id}"
    return "Cal fail", style.FAIL, getattr(cal, "text", "") or "Session calibration failed"


#: The badge of the link to OpenGolfSim (issue #425): the text and the colour. The texts have
#: seven characters or fewer: the badge always shows all of its text, and the window must fit
#: 1366 px also when each character is 1 em wide. The tooltip gives the state in full.
#: OFF is grey, not an alarm: a user without OpenGolfSim sees it all the time.
OPENGOLFSIM_BADGES = {
    LinkState.OFF: ("OGS OFF", style.NEUTRAL),
    LinkState.CONNECTING: ("OGS ...", style.NEUTRAL),
    LinkState.CONNECTED: ("OGS OK", style.OK),
    LinkState.DISCONNECTED: ("OGS ERR", style.WARNING),
}
OPENGOLFSIM_OFF_TIP = (
    "OpenGolfSim: OFF. The app sends no shots to OpenGolfSim. To turn the output on: menu "
    "Connection, OpenGolfSim..., Connect."
)
#: In capture mode, Connect does nothing (issue #140).
OPENGOLFSIM_CAPTURE_TIP = f"OpenGolfSim: OFF. {OUTPUT_OFF_TEXT}"


def opengolfsim_text(
    link: LinkState, status: Any | None, last_error: str | None = None
) -> tuple[str, str, str]:
    """``(text, colour, tooltip)`` of the OpenGolfSim badge for an ``OpenGolfSimStatus`` and
    its ``link``. ``status`` None (no session, or no status yet): ``link`` is OFF.

    ``last_error``: the error that the OpenGolfSim tab shows (``OpenGolfSimControl.last_error``):
    it goes when the connection is back, but ``status.last_error`` stays."""
    text, colour = OPENGOLFSIM_BADGES[link]
    if status is None or link is LinkState.OFF:
        lines = [OPENGOLFSIM_OFF_TIP]
    else:
        lines = [f"OpenGolfSim: {link.value.upper()} ({status.host}:{status.port})"]
        if status.text:
            lines.append(status.text)
        if status.device_status:
            reason = f" ({status.device_reason})" if status.device_reason else ""
            # Without a connection OpenGolfSim shows no status of the app.
            shown = "OpenGolfSim shows" if link is LinkState.CONNECTED else "At the next connect"
            lines.append(f"{shown}: {status.device_status}{reason}")
    if status is not None:
        if last_error:
            lines.append(f"Last error: {last_error}")
        if status.played_held:
            lines.append("Played session: shots held back")
    return text, colour, "\n".join(lines)


# ---------------------------------------------------------------- widgets


def _badge(point_size: int = 14, *, elide: bool = True) -> QLabel:
    """A coloured badge. A narrow window shows the start of the text of a badge that can
    elide (the tooltip gives all of it)."""
    label = ElidedLabel() if elide else QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    style.set_font(label, point_size, bold=True)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return label


class ArmBadge(QLabel):
    """The arm indicator. It can wrap its text to two lines, but it never cuts it: its
    minimum size shows each text of ``arm_text_samples`` in two lines."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        style.set_font(self, 20, bold=True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        fm = self.fontMetrics()
        contents = self.contentsRect()
        width = max(two_line_width(fm, text) for text in arm_text_samples())
        width += self.width() - contents.width() + 2 * self.margin()
        height = 2 * fm.lineSpacing() + self.height() - contents.height() + 2 * self.margin()
        return QSize(width, height)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        # Not wider: the other badges get the free width first (they can elide, this one
        # cannot).
        return self.minimumSizeHint()


def _set_badge(label: QLabel, text: str, colour: str, tooltip: str = "") -> None:
    label.setText(text)
    label.setStyleSheet(style.badge_css(colour))
    label.setToolTip(tooltip)


class StatusRow(QFrame):
    """Controller, cameras, free disk space, tee, arm state; reconnect buttons. (The session
    row gives the time for automatic extensions.)"""

    reconnect = Signal(str)  # "controller", "a" or "b"
    calibration_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.link_status: Any | None = None
        self.cameras: dict[str, Any | None] = {"a": None, "b": None}
        self.arm: Any | None = None
        self.maybe_armed_until_s: float | None = None
        self.tee: Any | None = None
        self.disk: Any | None = None
        self.cal_status: Any | None = None
        self.opengolfsim: Any | None = None
        self.opengolfsim_error: str | None = None
        #: The session is in capture mode: the output stays off (issue #140).
        self.capture_mode = False
        #: The core message of an arm request that did not arm, after the last ``ArmState``
        #: (review note N13), or "".
        self.arm_not_sent = ""
        self.wall_clock: Callable[[], float] = time.time
        self._now_ns = 0
        # Two lines: each connection with its button below it, then the tee badge and the arm
        # badge (both two lines high, so that the long texts can wrap). The free disk space
        # is in the free column between the connections and the tee badge: a badge that
        # elides to its number of GB or TB. A column of its own (and the automatic extensions,
        # which are in the session row) made the window too wide for a 1366 x 768 screen on
        # the Windows runner of CI (no fonts: each character is 1 em wide, a space too). In
        # the session row, the disk badge cut the session name and the counts (review F3).
        layout = QGridLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setHorizontalSpacing(6)
        layout.setVerticalSpacing(2)
        self.controller_label = _badge()
        self.camera_labels = {"a": _badge(), "b": _badge()}
        self.tee_label = TeeBadge()
        self.arm_label = ArmBadge()
        self.disk_label = cast(ElidedLabel, _badge(12))
        self.cal_button = ElidedButton("Calibration", min_text="Cal")
        self.cal_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.cal_button.clicked.connect(self.calibration_clicked.emit)
        self.opengolfsim_label = cast(ElidedLabel, _badge(9))
        self.reconnect_buttons: dict[str, ElidedButton] = {}
        for column, (target, label) in enumerate(
            (
                ("controller", self.controller_label),
                ("a", self.camera_labels["a"]),
                ("b", self.camera_labels["b"]),
            )
        ):
            layout.addWidget(label, 0, column)
            button = ElidedButton("Connect")
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            what = "the controller" if target == "controller" else f"camera {target.upper()}"
            button.setToolTip(f"Connect {what} again now")
            button.clicked.connect(lambda _=False, t=target: self.reconnect.emit(t))
            self.reconnect_buttons[target] = button
            layout.addWidget(button, 1, column)
        layout.setColumnStretch(3, 1)  # the free space is between the connections and the arm
        # Three small lines in the height of the tee badge: the OpenGolfSim badge (issue #425)
        # costs no height (on a 1366 x 768 screen the window has 2 px of free height with the
        # style of the app) and almost no width.
        free = QVBoxLayout()
        free.setSpacing(2)
        for widget in (self.disk_label, self.cal_button, self.opengolfsim_label):
            free.addWidget(widget, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addLayout(free, 0, 3, 2, 1)
        layout.addWidget(self.tee_label, 0, 4, 2, 1)
        layout.addWidget(self.arm_label, 0, 5, 2, 1)
        self.refresh()

    def set_link(self, status: Any) -> None:
        self.link_status = status
        self.refresh()

    def set_camera(self, status: Any) -> None:
        if status.camera in self.cameras:
            self.cameras[status.camera] = status
        self.refresh()

    def set_arm(self, arm: Any, maybe_armed_until_s: float | None = None) -> None:
        """The arm state of the session. ``maybe_armed_until_s``: the arm of the last session
        that can still be on (``AppProxy.maybe_armed_until_s``), until the controller confirms
        the stop of the session start."""
        self.arm = arm
        self.maybe_armed_until_s = maybe_armed_until_s
        self.arm_not_sent = ""  # a new arm state: the core text is current again
        self.refresh()

    def set_arm_not_sent(self, text: str) -> None:
        """The core message of an arm request that did not arm (``is_arm_not_sent``). It
        stays until the next ``ArmState`` or the next Ready of the user."""
        self.arm_not_sent = text
        self._refresh_arm()

    def set_disk(self, status: Any) -> None:
        """The last ``DiskStatusEvent`` of the core."""
        self.disk = status
        self._refresh_disk()

    def set_tee(self, event: Any) -> None:
        """The last ``TeeEvent`` of the core (tee watcher, issues #53 and #54)."""
        self.tee = event
        self._refresh_arm()

    def set_calibration(self, event: Any) -> None:
        """Update the calibration and movement indicator."""
        self.cal_status = event
        self._refresh_cal()

    def set_opengolfsim(self, status: Any | None, last_error: str | None = None) -> None:
        """The last ``OpenGolfSimStatus`` of the core (issue #425), and the last error that the
        OpenGolfSim tab shows. ``status`` None: OFF."""
        self.opengolfsim = status
        self.opengolfsim_error = last_error
        self._refresh_opengolfsim()

    def set_capture_mode(self, on: bool) -> None:
        """In capture mode the tooltip of the OpenGolfSim badge tells why the output is off."""
        self.capture_mode = on
        self._refresh_opengolfsim()

    def clear(self, maybe_armed_until_s: float | None = None) -> None:
        """No session. ``maybe_armed_until_s``: the arm of the last session that can still
        be on (``AppProxy.maybe_armed_until_s``)."""
        self.link_status, self.arm, self.tee, self.disk, self.cal_status = (
            None,
            None,
            None,
            None,
            None,
        )
        self.opengolfsim = None
        self.arm_not_sent = ""
        self.maybe_armed_until_s = maybe_armed_until_s
        self.cameras = {"a": None, "b": None}
        self.refresh()

    def tick(self, now_ns: int) -> None:
        self._now_ns = now_ns
        self._refresh_arm()

    def refresh(self) -> None:
        link = self.link_status
        text, colour = link_text(link)
        _set_badge(self.controller_label, text, colour, link_tooltip(link))
        for camera, label in self.camera_labels.items():
            status = self.cameras[camera]
            text, colour = camera_text(camera, status)
            _set_badge(label, text, colour, "" if status is None else status.text)
        self._refresh_disk()
        self._refresh_cal()
        self._refresh_opengolfsim()
        self._refresh_arm()

    def _refresh_cal(self) -> None:
        text, colour, tip = calibration_text(self.cal_status)
        self.cal_button.setText(text)
        self.cal_button.setToolTip(tip)
        self.cal_button.setStyleSheet(style.button_css(colour, padding=2))

    def _refresh_opengolfsim(self) -> None:
        # The status row reads the field itself: the scan of tests/test_core_safety.py permits
        # ``.link`` only for the own objects of a widget.
        link = LinkState.OFF if self.opengolfsim is None else self.opengolfsim.link
        text, colour, tip = opengolfsim_text(link, self.opengolfsim, self.opengolfsim_error)
        if self.capture_mode:
            tip = tip.replace(OPENGOLFSIM_OFF_TIP, OPENGOLFSIM_CAPTURE_TIP)
        self.opengolfsim_label.min_text = text  # the text is short: show all of it
        _set_badge(self.opengolfsim_label, text, colour, tip)

    def _refresh_disk(self) -> None:
        text, colour = disk_text(self.disk)
        # The minimum text first: setText updates the geometry.
        self.disk_label.min_text = disk_min_text(self.disk)
        _set_badge(self.disk_label, text, colour, "" if self.disk is None else self.disk.text)

    def _refresh_arm(self) -> None:
        link = self.link_status
        connected = link is None or bool(link.connected)
        view = arm_view(
            self.arm,
            self._now_ns,
            connected,
            wall_now_s=self.wall_clock(),
            maybe_armed_until_s=self.maybe_armed_until_s,
            not_sent=self.arm_not_sent,
        )
        _set_badge(self.arm_label, view.text, view.colour, view.detail)
        # The tee indicator depends on the arm state too (the watch flashes while armed).
        self.tee_label.show_indicator(tee_indicator(self.tee, can_be_armed(self.arm)))


MODE_TEXTS = {"capture": "Capture mode", "opengolfsim": "OpenGolfSim mode"}


def mode_text(mode: str | None) -> str:
    return "" if mode is None else MODE_TEXTS.get(mode, mode)


def reference_count_text(mode: str | None, count: Any | None) -> str:
    """``reference 12 of 41`` in capture mode, else no text."""
    if mode != "capture":
        return ""
    with_data, records = (0, 0) if count is None else (count.with_data, count.records)
    return f"reference {with_data} of {records}"


class SessionRow(QFrame):
    """Session name, the counts of critical path stage 3 (``SessionCountsEvent``), the time
    for automatic extensions and the reason why the app cannot arm."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.name = ""
        self.counts: Any | None = None
        self.arm: Any | None = None
        self._now_ns = 0
        # One line (design 10.1). A narrow window shows the start of each text; the tooltip
        # gives all of it. The width goes first to the counts and the time for automatic
        # extensions, then to the session name, the mode and the reason why the app cannot arm
        # (which also has the free width). Thus at 1366 px the counts are complete (review F3).
        layout = PriorityRow(self)
        layout.setContentsMargins(6, 2, 6, 2)
        layout.setSpacing(SESSION_ROW_GAP_PX)
        self.name_label = ElidedLabel()
        self.row_label = ElidedLabel()
        self.first_trigger_label = ElidedLabel()
        self.false_label = ElidedLabel()
        self.attempts_label = ElidedLabel()
        self.auto_label = ElidedLabel()
        #: The mode of the session, and in capture mode the records with reference data (design
        #: 10.3, issue #140).
        self.mode: str | None = None
        self.reference_count: Any | None = None
        self.mode_label = ElidedLabel(min_text="")
        self.reference_label = ElidedLabel()
        self.reference_label.setToolTip(
            "Records of the session with reference data (values or 'no reading')"
        )
        self.auto_label.setToolTip(
            "Time that remains for automatic extensions of the arm time after real shots"
        )
        self.reason_label = ElidedLabel(min_text="Cannot arm")
        self.reason_label.setStyleSheet(f"color: {style.WARNING};")
        style.set_font(self.reason_label, 13, bold=True)
        self.name_label.setMaximumWidth(320)  # a long session name does not widen the window
        self.row_label.setToolTip(
            f"Attempts in a row with a ball in the images of both cameras (target {ROW_TARGET})"
        )
        self.first_trigger_label.setToolTip(
            f"Attempts with the radar trigger and a pass, in the last {ATTEMPTS_WINDOW} "
            f"attempts (target {FIRST_TRIGGER_TARGET} of {ATTEMPTS_WINDOW})"
        )
        for label in (
            self.name_label,
            self.mode_label,
            self.reference_label,
            self.row_label,
            self.first_trigger_label,
            self.false_label,
            self.attempts_label,
            self.auto_label,
        ):
            style.set_font(label, 12, bold=label is self.name_label)
            priority = {self.name_label: 1, self.mode_label: 2}.get(label, 0)
            layout.add(label, priority=priority)
        layout.add(self.reason_label, priority=3, stretch=1)
        self.refresh()

    def set_name(self, name: str) -> None:
        self.name = name
        self.refresh()

    def set_counts(self, counts: Any) -> None:
        self.counts = counts
        self.refresh()

    def set_arm(self, arm: Any) -> None:
        self.arm = arm
        self.refresh()

    def set_mode(self, mode: str | None) -> None:
        self.mode = mode
        self.refresh()

    def set_reference_count(self, count: Any | None) -> None:
        self.reference_count = count
        self.refresh()

    def clear(self) -> None:
        """No session: no name, no counts, no arm."""
        self.name, self.counts, self.arm = "", None, None
        self.mode, self.reference_count = None, None
        self.refresh()

    def tick(self, now_ns: int) -> None:
        self._now_ns = now_ns
        self.auto_label.setText(f"auto {auto_text(self.arm, now_ns)}")

    def refresh(self) -> None:
        name = f"Session: {self.name}" if self.name else "No session"
        # At its minimum width the name shows its start (the other texts show less).
        self.name_label.min_text = name[:SESSION_NAME_MIN_CHARS]
        self.name_label.setText(name)
        text = mode_text(self.mode)
        self.mode_label.setText(text.removesuffix(" mode"))  # short: the row is full at 1366 px
        self.mode_label.setToolTip(f"{text} (menu Session, Mode)" if text else "")
        self.mode_label.setVisible(bool(text))
        text = reference_count_text(self.mode, self.reference_count)
        self.reference_label.setText(text)
        self.reference_label.setVisible(bool(text))
        row, first, false, attempts = counts_texts(self.counts)
        self.row_label.setText(row)
        self.first_trigger_label.setText(first)
        self.false_label.setText(false)
        self.attempts_label.setText(attempts)
        self.auto_label.setText(f"auto {auto_text(self.arm, self._now_ns)}")
        self.reason_label.setText(cannot_arm_text(self.arm))
