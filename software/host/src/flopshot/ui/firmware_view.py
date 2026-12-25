"""The texts and the rules of the Firmware tab of the settings window (capture app design
10.2, issue #195). No Qt: ui/firmware_panel.py shows them, and the tests read them.

- ``controller_now``: what the app knows of the controller, from the last ``LinkStatus`` of
  the session (the ``hello`` record and the port). The tab never opens the port for it.
- ``block_reasons``: each reason that the Update button does not operate now. The control
  checks them again when the update starts (not only the button state).
- ``version_change`` and ``confirm_text``: the text of the confirmation window.
- ``outcome_view``, ``recovery_text``, ``app_text`` and ``details_text``: the result of an
  update.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from flopshot.core.health import summary
from flopshot.firmware import FirmwareImage, Outcome, Progress, Stage, UpdateResult
from flopshot.firmware.flasher import BOOT_BUTTON_STEPS, FAILURE_TEXT, FlashFailure
from flopshot.firmware.update import (
    ESPRESSIF_USB_JTAG_ID,
    SAFE_SHUNT_TEXT,
    STROBE_FREE,
    PortIdentity,
)
from flopshot.link.protocol import Hello, record_from_dict

#: The largest file that the tab reads: the flash of the controller module (16 MB). The merged
#: file of the firmware is less than 1 MB. A larger file is refused before it is read.
MAX_FILE_BYTES = 16 * 1024 * 1024
#: The time that the tab waits for the core to release the port.
RELEASE_TIMEOUT_S = 5.0

#: Owner decision 2 of 11 December 2026: shown in the tab as plain text (no confirmation). The
#: hold of FLASH_CMD and ARM by the pull-down resistors during the reset is not measured on
#: the board: the text tells the user to fit the SAFE shunt (module ``SAFE_SHUNT_TEXT``).
NOTICE_TEXT = (
    "NOTICE: The strobe rules of the firmware do not operate while the chip is in reset and "
    f"in the ROM download mode. {SAFE_SHUNT_TEXT} Fit it for every firmware update until "
    "FLASH_CMD and ARM are measured on the board. Park it again (J10 pins 2-3) after the "
    "update."
)
#: The line of the NOTICE in the confirmation window.
SHUNT_CONFIRM_TEXT = (
    "Fit the SAFE shunt (J10 pins 1-2) now. Park it again (J10 pins 2-3) after the update."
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
#: The BOOT and RESET steps without "Then try again." (the tab says what to do then).
BOOT_STEPS = BOOT_BUTTON_STEPS.removesuffix(" Then try again.")
#: The same steps inside a sentence: "hold the BOOT button, ... the BOOT button".
_BOOT_STEPS_IN_TEXT = BOOT_STEPS[:1].lower() + BOOT_STEPS[1:].removesuffix(".")
#: ``download_mode_likely`` True: the chip is probably still in the ROM download mode.
RECOVERY_TEXT = (
    "Recovery: the chip is probably still in the ROM download mode. Keep the SAFE shunt "
    "fitted (J10 pins 1-2) and push Update again: the ROM download mode does not need the "
    "firmware."
)
#: ... and the BOOT steps if the outcome text does not have them.
RECOVERY_BOOT_TEXT = (
    f"If the update cannot connect to the chip: {_BOOT_STEPS_IN_TEXT}. Then push Update again."
)
#: ``download_mode_likely`` None after a failure in the write: the state is not known.
UNKNOWN_STATE_TEXT = (
    "The state of the chip is not known. If the controller then sends no hello record (the "
    "tab shows PORT OPEN or NOT CONNECTED): fit the SAFE shunt (J10 pins 1-2), {steps}, then "
    "push Update again."
)
#: The texts after an update in the app (the module texts are for the command).
NEW_SESSION_TEXT = (
    "The controller has new firmware. End this session and start a new session before you "
    "record shots."
)
APP_PORT_BUSY_TEXT = (
    "In the app: the app released the port for the update, so another program holds the "
    "port. Close serial terminals and the esptool-js page, then push Update again."
)
APP_STROBE_TEXT = (
    "In the app: push Stop and wait for the controller to confirm the stop, then push Update "
    "again. The session of the app does not need to end."
)
NOT_USB_TEXT = (
    "The port is not the USB connector of the controller (USB {usb}, not "
    f"{ESPRESSIF_USB_JTAG_ID}): without a hello record the update refuses it."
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

    ``state``: NO SESSION, NOT CONNECTED, PORT OPEN (no ``hello`` yet), NO ANSWER
    (the port opens, but the controller is silent), CONNECTED, RELEASED.
    ``port``: the port of the link, or None. ``serial``: the port is a serial port (not the
    TCP link of the simulated controller). ``identity``: the USB identity of the port of a
    PORT OPEN or NO ANSWER state (``lookup_port_identity``), or None if it is not known."""

    state: str
    firmware: str
    port: str | None
    detail: str
    fw: str | None = None
    proto: int | None = None
    simulated: bool = False
    identity: PortIdentity | None = None

    @property
    def serial(self) -> bool:
        return self.port is not None and not self.port.startswith("tcp:")

    @property
    def version_text(self) -> str:
        if self.fw is None:
            return "not known"
        return f"{self.fw} (protocol {self.proto})" if self.proto is not None else self.fw


#: The states of a port without a controller that answers: the USB identity counts.
NO_HELLO_STATES = ("PORT OPEN", "NO ANSWER")


def port_open(running: bool, status: Any) -> bool:
    """The state PORT OPEN (the port is open and no ``hello`` record arrived) or NO ANSWER."""
    return controller_now(running, status).state in NO_HELLO_STATES


def identity_text(identity: PortIdentity | None) -> str:
    """The USB identity of a port in words."""
    if identity is None:
        return "The system does not give the USB numbers of this port."
    if identity.usb_id is None:
        name = f" ({identity.description})" if identity.description else ""
        return f"The port{name} has no USB numbers."
    name = f", {identity.description}" if identity.description else ""
    return f"The port is USB {identity.usb_id}{name}."


NO_HELLO_RULE = (
    "Without a hello record the update "
    "loads a file only if the port is the USB connector of the controller (USB Serial/JTAG, "
    f"USB {ESPRESSIF_USB_JTAG_ID}) and the port sends nothing. Else it refuses the update."
)
PORT_OPEN_TEXT = (
    "The port is open, but the controller sent no hello record (an empty board, a damaged "
    f"firmware, an old firmware or the ROM download mode). {NO_HELLO_RULE}"
)
NO_ANSWER_TEXT = (
    "The controller does not answer. The app closes the port and opens it again after 2 s, "
    "until the controller answers (one try takes approximately 10 s). "
    f"{NO_HELLO_RULE}"
)


def controller_now(
    running: bool, status: Any, identity: PortIdentity | None = None
) -> ControllerNow:
    """The controller from the last ``LinkStatus`` of the session (None: none yet).
    ``identity``: the USB identity of the port, for the states of
    ``NO_HELLO_STATES`` (None: not known)."""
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
        record = record_from_dict({**hello, "t": "hello"})
        health = summary(record) if isinstance(record, Hello) else ""
        detail = f"SIMULATED CONTROLLER. {SIM_TEXT}" if simulated else ""
        detail = " ".join(t for t in (health, detail) if t)
        return ControllerNow("CONNECTED", version, port, detail, fw, proto, simulated)
    if status.connected:
        return ControllerNow(
            "PORT OPEN",
            "not known",
            port,
            f"{PORT_OPEN_TEXT} {identity_text(identity)}",
            identity=identity,
        )
    if getattr(status, "no_answer", False):
        detail = f"{NO_ANSWER_TEXT} {identity_text(identity)}"
        return ControllerNow("NO ANSWER", "not known", port, detail, identity=identity)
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
    if state == "stopped" and getattr(arm_state, "armed", False):
        return "The strobe is possibly still armed: wait for the controller to confirm the stop."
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
    tool_missing: str | None = None,
) -> list[str]:
    """Each reason that the Update button does not operate now, in words. Empty: it operates.
    ``tool_missing``: the reason that the flasher cannot operate (``Flasher.unavailable``)."""
    reasons: list[str] = []
    if busy:
        reasons.append("A firmware update runs.")
    if tool_missing:
        reasons.append(f"The update cannot start: {tool_missing}")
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
    elif controller.state in NO_HELLO_STATES and controller.identity is not None:
        usb = controller.identity.usb_id
        if usb != ESPRESSIF_USB_JTAG_ID:  # the update would refuse it (no hello record)
            reasons.append(NOT_USB_TEXT.format(usb=usb or "numbers not known"))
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
            SHUNT_CONFIRM_TEXT,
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


def recovery_text(result: UpdateResult) -> str:
    """The recovery text of a failure, or "". ``download_mode_likely`` (the module):

    - True: the chip is probably still in the ROM download mode: ``RECOVERY_TEXT``.
    - False: esptool reset the chip (after a failure of the write or of the verification the
      board has a part of the file and sends no hello record). The outcome text tells what
      to do: no recovery text.
    - None after a failure in the write: the state of the chip is not known:
      ``UNKNOWN_STATE_TEXT``. A failure before the write did not touch the chip: no text.

    The text does not repeat the BOOT and RESET steps if the outcome text has them."""
    if result.outcome is not Outcome.FAILED:
        return ""
    steps_in_text = BOOT_STEPS in result.text
    if result.download_mode_likely is True:
        return RECOVERY_TEXT if steps_in_text else f"{RECOVERY_TEXT} {RECOVERY_BOOT_TEXT}"
    if result.download_mode_likely is None and result.stage is Stage.WRITE:
        steps = "do the BOOT and RESET steps above" if steps_in_text else _BOOT_STEPS_IN_TEXT
        return UNKNOWN_STATE_TEXT.format(steps=steps)
    return ""


def needs_recovery_text(result: UpdateResult) -> bool:
    return bool(recovery_text(result))


def app_text(result: UpdateResult) -> str:
    """The lines that the tab adds after a result: what the result means in the app. The
    texts of the module are also for the command (they say, for example, "Close the FlopShot
    app"). The tab finds these cases from the values of the result and from the texts of the
    module (the constants), not from other words."""
    lines: list[str] = []
    before = result.before
    if result.outcome is Outcome.UPDATED:
        lines.append(NEW_SESSION_TEXT)
    port_busy = FAILURE_TEXT[FlashFailure.PORT_BUSY] in result.text
    if (before is not None and before.open_error is not None) or port_busy:
        lines.append(APP_PORT_BUSY_TEXT)
    elif (
        result.outcome is Outcome.REFUSED
        and before is not None
        and before.answered
        and before.strobe is not None
        and before.sequencer is not None
        and (before.strobe not in STROBE_FREE or before.sequencer != "idle")
    ):
        lines.append(APP_STROBE_TEXT)
    return "\n".join(lines)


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
