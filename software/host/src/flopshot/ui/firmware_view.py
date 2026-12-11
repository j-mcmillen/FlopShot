"""The texts and the rules of the Firmware tab of the settings window (capture app design
10.2, issue #195). No Qt: ui/firmware_panel.py shows them, and the tests read them.

- ``controller_now``: what the app knows of the controller, from the last ``LinkStatus`` of
  the session (the ``hello`` record and the port). The tab never opens the port for it.
- ``block_reasons``: each reason that the Update button does not operate now. The control
  checks them again when the update starts (not only the button state).
- ``version_change`` and ``confirm_text``: the text of the confirmation window.
- ``outcome_view``, ``needs_recovery_text`` and ``details_text``: the result of an update.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from flopshot.firmware import FirmwareImage, Outcome, Progress, Stage, UpdateResult
from flopshot.firmware.flasher import BOOT_BUTTON_STEPS

#: The largest file that the tab reads: the flash of the controller module (16 MB). The merged
#: file of the firmware is less than 1 MB. A larger file is refused before it is read.
MAX_FILE_BYTES = 16 * 1024 * 1024
#: The time that the tab waits for the core to release the port.
RELEASE_TIMEOUT_S = 5.0

#: Owner decision 2 of 11 December 2026: shown in the tab as plain text (no confirmation).
NOTICE_TEXT = (
    "NOTICE: The strobe rules of the firmware do not operate while the chip is in reset and "
    "in the ROM download mode. In this time, the 10 k pull-down resistors of the timing and "
    "strobe board hold the flash command (GPIO8) and ARM (GPIO9) low."
)
SOURCE_TEXT = (
    "Select the merged firmware file of 'idf.py merge-bin' (the file of the CI build). The "
    "tab refuses all other files. Nothing comes from the network."
)
SIM_TEXT = "The simulated controller has no firmware to load."
BUSY_TEXT = (
    "The firmware update runs. The app does not arm, and the app and this window do not close "
    "until the update ends."
)
BUSY_CLOSE_TEXT = "The firmware update runs. Wait for its end, then close the window."
BUSY_ARM_TEXT = "Not sent: the firmware update runs. The app does not arm until it ends."
BUSY_END_TEXT = "The firmware update runs. The session ends after the update."
NOT_SENT_TEXT = "No session: not sent."
CANCELLED_TEXT = "Cancelled. Nothing was written."
RESTART_TEXT = (
    "The controller restarts during the update. The app disconnects from the controller during "
    "the update and connects again after it."
)
RECOVERY_TEXT = (
    "Recovery: the chip is probably still in the ROM download mode. Do the update again: the "
    "ROM download mode does not need the firmware. If the update cannot connect to the chip: "
    f"{BOOT_BUTTON_STEPS}"
)

#: The title and the message level of each outcome (the message area of the main window).
OUTCOME_TITLES: dict[Outcome, tuple[str, str]] = {
    Outcome.UPDATED: ("UPDATED", "info"),
    Outcome.NOT_CONFIRMED: ("WRITTEN, NOT CONFIRMED", "warning"),
    Outcome.PROTOCOL_NOT_SUPPORTED: ("WRITTEN, PROTOCOL NOT SUPPORTED", "error"),
    Outcome.FAILED: ("FAILED", "error"),
    Outcome.REFUSED: ("REFUSED: NOTHING WAS WRITTEN", "warning"),
    Outcome.CANCELLED: ("CANCELLED: NOTHING WAS WRITTEN", "info"),
}

#: The share of the progress bar of each stage (start, end), in percent.
STAGE_SPANS: dict[Stage, tuple[int, int]] = {
    Stage.PREPARE: (0, 2),
    Stage.CONTROLLER: (2, 8),
    Stage.RELEASE: (8, 10),
    Stage.WRITE: (10, 90),
    Stage.RECONNECT: (90, 98),
    Stage.CONFIRM: (98, 100),
}
STAGE_NUMBERS = {stage: i + 1 for i, stage in enumerate(Stage)}
#: The stages in which the write started: a cancel is not possible.
WRITE_STAGES = frozenset({Stage.WRITE, Stage.RECONNECT, Stage.CONFIRM})


# ----- the controller ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ControllerNow:
    """What the tab shows in "Controller now".

    ``state``: NO SESSION, NOT CONNECTED, PORT OPEN (no ``hello`` yet), CONNECTED, RELEASED.
    ``port``: the port of the link, or None. ``serial``: the port is a serial port (not the
    TCP link of the simulated controller)."""

    state: str
    firmware: str
    port: str | None
    detail: str
    fw: str | None = None
    proto: int | None = None
    simulated: bool = False

    @property
    def serial(self) -> bool:
        return self.port is not None and not self.port.startswith("tcp:")

    @property
    def version_text(self) -> str:
        if self.fw is None:
            return "not known"
        return f"{self.fw} (protocol {self.proto})" if self.proto is not None else self.fw


def controller_now(running: bool, status: Any) -> ControllerNow:
    """The controller from the last ``LinkStatus`` of the session (None: none yet)."""
    if not running:
        return ControllerNow(
            "NO SESSION",
            "not known",
            None,
            "Start a session: the app then connects to the controller and shows its firmware.",
        )
    port = getattr(status, "port", None)
    hello = getattr(status, "hello", None) or {}
    fw = hello.get("fw") if isinstance(hello.get("fw"), str) else None
    proto = hello.get("proto") if isinstance(hello.get("proto"), int) else None
    simulated = bool(hello.get("sim"))
    if status is None:
        return ControllerNow("NOT CONNECTED", "not known", None, "Waiting for the controller.")
    if getattr(status, "released", False):
        return ControllerNow(
            "RELEASED", "not known", port, "The port is released for the firmware update."
        )
    if status.ready and fw is not None:
        version = f"{fw} (protocol {proto})" if proto is not None else fw
        detail = f"SIMULATED CONTROLLER. {SIM_TEXT}" if simulated else ""
        return ControllerNow("CONNECTED", version, port, detail, fw, proto, simulated)
    if status.connected:
        return ControllerNow(
            "PORT OPEN",
            "not known",
            port,
            "The port is open, but the firmware did not answer (an empty board, a damaged "
            "firmware or the ROM download mode). The update can load a file (recovery).",
        )
    return ControllerNow("NOT CONNECTED", "not known", port, getattr(status, "text", "") or "")


# ----- the rules of the Update button ----------------------------------------------------------


def arm_reason(arm_state: Any) -> str:
    """The reason in words that the strobe state stops an update, or "". The rule "not armed
    only" (owner decision 2): armed, bench arm, or a stop of an arm that the controller did not
    confirm. The state "stopped" without a known arm (the session start, a controller without
    an answer) does not stop it: the update reads the state of the firmware again."""
    if arm_state is None:
        return ""
    state = getattr(arm_state, "state", "")
    if state in ("armed", "bench") or getattr(arm_state, "armed", False):
        return "The strobe is armed (a session of the controller runs): push Stop first."
    return ""


def block_reasons(
    *,
    image: FirmwareImage | None,
    session_state: str,
    controller: ControllerNow,
    arm_state: Any,
    busy: bool,
) -> list[str]:
    """Each reason that the Update button does not operate now, in words. Empty: it operates."""
    reasons: list[str] = []
    if busy:
        reasons.append("A firmware update runs.")
    if image is None:
        reasons.append("Select a valid firmware file.")
    if session_state != "running":
        if session_state in ("starting", "ending"):
            reasons.append("The session starts or ends: wait.")
        else:
            reasons.append("No session: start a session first.")
        return reasons
    if controller.simulated:
        reasons.append(SIM_TEXT)
    elif controller.port is None:
        reasons.append("The port of the controller is not known: connect the controller.")
    elif not controller.serial:
        reasons.append(f"The link {controller.port} is not a serial port.")
    armed = arm_reason(arm_state)
    if armed:
        reasons.append(armed)
    return reasons


# ----- the versions -----------------------------------------------------------------------------

_NUMBERS = re.compile(r"^(\d+)\.(\d+)\.(\d+)")


def _numbers(version: str | None) -> tuple[int, int, int] | None:
    m = _NUMBERS.match(version or "")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def version_change(current: str | None, new: str) -> tuple[str, str]:
    """The kind of the change ("newer", "same", "older", "other build", "unknown") and a
    plain text for the confirmation window. A downgrade and the same version are permitted,
    but named."""
    old, now = _numbers(current), _numbers(new)
    if current is None or old is None or now is None:
        return "unknown", "The version of the controller is not known."
    if now > old:
        return "newer", "The file is a newer version."
    if now < old:
        return "older", f"DOWNGRADE: the file ({new}) is OLDER than the controller ({current})."
    if current == new:
        return "same", f"SAME VERSION: the controller has {current} already."
    return "other build", f"OTHER BUILD of the same version: {current} to {new}."


def confirm_text(controller: ControllerNow, image: FirmwareImage, port: str) -> str:
    """The text of the confirmation window before the write."""
    _kind, change = version_change(controller.fw, image.version)
    return "\n\n".join(
        [
            f"Controller: {controller.version_text} -> file: {image.version}",
            change,
            f"Port: {port}",
            RESTART_TEXT,
            "Do not disconnect the controller during the update.",
        ]
    )


# ----- the file -----------------------------------------------------------------------------------


def image_report(image: FirmwareImage) -> list[tuple[str, str]]:
    """The report of a good file: (title, value) for each row."""
    checked = (
        f"agrees with {image.sha256_file}"
        if image.sha256_file
        else "no .sha256 file next to the file"
    )
    return [
        ("Project", image.project_name),
        ("Version", image.version),
        ("Built", f"{image.build_date} {image.build_time}".strip()),
        ("ESP-IDF", image.idf_version),
        ("Size", f"{image.size} bytes"),
        ("SHA-256", image.sha256),
        ("SHA-256 file", checked),
    ]


# ----- the progress and the result ----------------------------------------------------------------


def progress_percent(progress: Progress | None) -> int:
    """The progress of the whole update in percent, from one progress report."""
    if progress is None:
        return 0
    start, end = STAGE_SPANS[progress.stage]
    fraction = progress.fraction if progress.fraction is not None else 0.0
    return round(start + (end - start) * max(0.0, min(1.0, fraction)))


def progress_text(progress: Progress | None) -> str:
    if progress is None:
        return "Waiting for the core to release the port."
    number = STAGE_NUMBERS[progress.stage]
    return f"Step {number} of {len(STAGE_NUMBERS)} ({progress.stage}): {progress.text}"


def outcome_view(result: UpdateResult) -> tuple[str, str, str]:
    """(title, message level, text) of a result."""
    title, level = OUTCOME_TITLES[result.outcome]
    return title, level, result.text


def needs_recovery_text(result: UpdateResult) -> bool:
    """The recovery text (BOOT and RESET) goes with a failure after which the chip is probably
    in the ROM download mode, and with a failure in the write whose state is not known (an
    error of the flasher)."""
    if result.outcome is not Outcome.FAILED:
        return False
    if result.download_mode_likely is True:
        return True
    return result.download_mode_likely is None and result.stage is Stage.WRITE


def details_text(result: UpdateResult) -> str:
    """The notes and the output lines of esptool, for "Show details"."""
    lines = [f"Outcome: {result.outcome} (stage {result.stage})", result.text]
    if result.before is not None:
        before = result.before
        lines.append(
            f"Before: firmware {before.fw or 'not known'}, protocol {before.proto}, strobe "
            f"{before.strobe or 'not known'}, sequencer {before.sequencer or 'not known'}"
        )
    if result.after_fw is not None:
        lines.append(f"After: firmware {result.after_fw}, protocol {result.after_proto}")
    if result.notes:
        lines.append("")
        lines.append("Notes:")
        lines += [f"  {n}" for n in result.notes]
    lines.append("")
    if result.flash_log:
        lines.append("esptool:")
        lines += [f"  {line}" for line in result.flash_log]
    else:
        lines.append("esptool: no output.")
    return "\n".join(lines)
