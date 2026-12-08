"""The status row and the session row of the main window (design 10.1, issue #32).

The status row: the controller (with the firmware version), camera A, camera B (with the
mode), ARMED or NOT ARMED with a countdown, the time that remains for automatic extensions,
and the free disk space. Each connection has a button to connect again (``Reconnect``).

The session row: the session name, the passes in a row, the radar start percentage, the
false triggers, the shots and missed shots, and the time that remains for automatic
extensions.

The countdowns use the app clock: ``tick(now_ns)`` updates them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from flopshot.ui import style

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


@dataclass(frozen=True, slots=True)
class ArmView:
    text: str
    colour: str
    detail: str  # tooltip and second line: the core text and why it cannot arm


def cannot_arm_text(arm: Any | None) -> str:
    """``Cannot arm: <reason>`` when the core cannot arm and the strobe is not armed."""
    if arm is None or arm.can_arm or not arm.reason or arm.state in ("armed", "bench"):
        return ""
    return f"Cannot arm: {arm.reason}"


def arm_view(arm: Any | None, now_ns: int, link_connected: bool = True) -> ArmView:
    """The text of the arm indicator for an ``ArmState`` (contract section 3)."""
    if arm is None:
        return ArmView("NOT ARMED", style.NEUTRAL, "")
    state = arm.state
    left = duration_text(seconds_left(arm.arm_end_ns, now_ns))
    details = [arm.text] if arm.text else []
    if cannot_arm_text(arm):
        details.append(cannot_arm_text(arm))
    if state in ("armed", "bench"):
        text = f"ARMED {left}" if state == "armed" else f"ARMED (bench test) {left}"
        if not link_connected:
            text += " (link lost)"
            details.append(
                "The app cannot stop the strobe. The strobe stays armed until the end of "
                "the arm time."
            )
        return ArmView(text, style.ARMED, "\n".join(details))
    if state == "fault":
        return ArmView("FAULT - NOT ARMED", style.FAIL, "\n".join(details))
    if state == "stopped":
        return ArmView("NOT ARMED (stopped)", style.NEUTRAL, "\n".join(details))
    return ArmView("NOT ARMED", style.NEUTRAL, "\n".join(details))


def auto_text(arm: Any | None, now_ns: int) -> str:
    """The time that remains for automatic extensions, or ``-``."""
    if arm is None or arm.state != "armed" or arm.auto_end_ns is None:
        return "-"
    return duration_text(seconds_left(arm.auto_end_ns, now_ns))


def link_text(status: Any | None) -> tuple[str, str]:
    """(text, colour) of the controller indicator for a ``LinkStatus``."""
    if status is None:
        return "Controller -", style.NEUTRAL
    hello = status.hello or {}
    fw = hello.get("fw")
    version = f" fw {fw}" if fw else ""
    if status.connected and status.ready:
        return f"Controller OK{version}", style.OK
    if status.connected:
        return f"Controller connecting{version}", style.WARNING
    return "Controller DISCONNECTED", style.FAIL


def camera_text(camera: str, status: Any | None) -> tuple[str, str]:
    """(text, colour) of a camera indicator for a ``CameraStatus``."""
    name = f"Camera {camera.upper()}"
    if status is None:
        return f"{name}: -", style.NEUTRAL
    mode = f" {status.mode}" if status.mode else ""
    if status.connected:
        return f"{name} OK{mode}", style.OK
    return f"{name} DISCONNECTED", style.FAIL


def disk_text(status: Any | None) -> tuple[str, str]:
    if status is None:
        return "Disk -", style.NEUTRAL
    colour = {"ok": style.OK, "low": style.WARNING}.get(status.level, style.FAIL)
    return f"{status.free_gb:.0f} GB free", colour


# ---------------------------------------------------------------- widgets


def _badge(point_size: int = 14) -> QLabel:
    label = QLabel()
    style.set_font(label, point_size, bold=True)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setTextFormat(Qt.TextFormat.PlainText)
    return label


def _set_badge(label: QLabel, text: str, colour: str, tooltip: str = "") -> None:
    label.setText(text)
    label.setStyleSheet(style.badge_css(colour))
    label.setToolTip(tooltip)


class StatusRow(QFrame):
    """Controller, cameras, arm state, automatic extensions, disk; reconnect buttons."""

    reconnect = Signal(str)  # "controller", "a" or "b"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.link: Any | None = None
        self.cameras: dict[str, Any | None] = {"a": None, "b": None}
        self.arm: Any | None = None
        self.disk: Any | None = None
        self._now_ns = 0
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        self.controller_label = _badge()
        self.camera_labels = {"a": _badge(), "b": _badge()}
        self.arm_label = _badge(20)
        self.arm_label.setMinimumWidth(260)
        self.auto_label = _badge()
        self.disk_label = _badge()
        self.reconnect_buttons: dict[str, QPushButton] = {}
        for target, label in (
            ("controller", self.controller_label),
            ("a", self.camera_labels["a"]),
            ("b", self.camera_labels["b"]),
        ):
            layout.addWidget(label)
            button = QPushButton("Connect")
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            what = "the controller" if target == "controller" else f"camera {target.upper()}"
            button.setToolTip(f"Connect {what} again now")
            button.clicked.connect(lambda _=False, t=target: self.reconnect.emit(t))
            self.reconnect_buttons[target] = button
            layout.addWidget(button)
        layout.addStretch(1)
        layout.addWidget(self.arm_label)
        layout.addWidget(self.auto_label)
        layout.addWidget(self.disk_label)
        self.refresh()

    def set_link(self, status: Any) -> None:
        self.link = status
        self.refresh()

    def set_camera(self, status: Any) -> None:
        if status.camera in self.cameras:
            self.cameras[status.camera] = status
        self.refresh()

    def set_arm(self, arm: Any) -> None:
        self.arm = arm
        self.refresh()

    def set_disk(self, status: Any) -> None:
        self.disk = status
        self.refresh()

    def clear(self) -> None:
        self.link, self.arm, self.disk = None, None, None
        self.cameras = {"a": None, "b": None}
        self.refresh()

    def tick(self, now_ns: int) -> None:
        self._now_ns = now_ns
        self._refresh_arm()

    def refresh(self) -> None:
        text, colour = link_text(self.link)
        _set_badge(self.controller_label, text, colour, "" if self.link is None else self.link.text)
        for camera, label in self.camera_labels.items():
            status = self.cameras[camera]
            text, colour = camera_text(camera, status)
            _set_badge(label, text, colour, "" if status is None else status.text)
        text, colour = disk_text(self.disk)
        _set_badge(self.disk_label, text, colour, "" if self.disk is None else self.disk.text)
        self._refresh_arm()

    def _refresh_arm(self) -> None:
        connected = self.link is None or bool(self.link.connected)
        view = arm_view(self.arm, self._now_ns, connected)
        _set_badge(self.arm_label, view.text, view.colour, view.detail)
        _set_badge(self.auto_label, f"auto {auto_text(self.arm, self._now_ns)}", style.NEUTRAL)
        self.auto_label.setToolTip(
            "Time that remains for automatic extensions of the arm time after real shots"
        )


class SessionRow(QFrame):
    """Session name and the counts of critical path stage 3 (``SessionCountsEvent``)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.name = ""
        self.counts: Any | None = None
        self.arm: Any | None = None
        self._now_ns = 0
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 2, 6, 2)
        self.name_label = QLabel()
        self.passes_label = QLabel()
        self.radar_label = QLabel()
        self.false_label = QLabel()
        self.shots_label = QLabel()
        self.auto_label = QLabel()
        self.reason_label = QLabel()
        self.reason_label.setStyleSheet(f"color: {style.WARNING};")
        for label in (
            self.name_label,
            self.passes_label,
            self.radar_label,
            self.false_label,
            self.shots_label,
            self.auto_label,
        ):
            style.set_font(label, 14, bold=label is self.name_label)
            layout.addWidget(label)
            layout.addSpacing(18)
        layout.addStretch(1)
        layout.addWidget(self.reason_label)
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

    def tick(self, now_ns: int) -> None:
        self._now_ns = now_ns
        self.auto_label.setText(f"auto {auto_text(self.arm, now_ns)}")

    def refresh(self) -> None:
        c = self.counts
        self.name_label.setText(f"Session: {self.name}" if self.name else "No session")
        if c is None:
            self.passes_label.setText("passes in a row -")
            self.radar_label.setText("radar start -")
            self.false_label.setText("false triggers -")
            self.shots_label.setText("shots -")
        else:
            radar = "-" if c.radar_start_percent is None else f"{c.radar_start_percent:.0f} %"
            self.passes_label.setText(f"passes in a row {c.passes_in_a_row}")
            self.radar_label.setText(f"radar start {radar}")
            self.false_label.setText(f"false triggers {c.false_trigger_count}")
            self.shots_label.setText(f"shots {c.shots}  missed {c.missed}")
        self.auto_label.setText(f"auto {auto_text(self.arm, self._now_ns)}")
        self.reason_label.setText(cannot_arm_text(self.arm))
