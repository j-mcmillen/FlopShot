"""The firmware update sequence (issue #195). No Qt: the command ``flopshot-firmware-update``
and the settings tab of the app (a worker thread) use it.

Sequence of ``update_firmware``:

1. ``prepare``: the file content is the content that ``inspect_image`` checked; the flasher
   (esptool) is available.
2. ``controller``: open the port and read the ``hello`` record. If the firmware answers: read
   its state (``status``, and ``shot`` for the sequencer state). Refuse the update while the
   strobe is armed or the sequencer is not IDLE (a session runs): owner decision 2 of
   11 December 2026, "not armed only". Then send ``stop`` (it always operates). If the firmware
   does not answer at all (an empty board, a damaged firmware, a board in the ROM download
   mode), the update continues with a clear message: this is the recovery case. The ROM
   download mode does not need the firmware. The tool also sends ``stop`` as a console line in
   this case (no effect without the firmware).
3. ``release``: close the port, so that the flasher can open it.
4. ``write``: the flasher resets the chip into the ROM download mode, checks the chip, writes
   the file at 0x0, verifies it and resets the chip (``flasher.py``).
5. ``reconnect``: the USB Serial/JTAG port disappears at the reset and comes back. Open it again
   and wait for the ``hello`` record.
6. ``confirm``: compare the firmware version of ``hello`` with the version of the file, and
   check that the protocol version is one that the app supports.

The tool sends only the commands of ``UPDATE_COMMANDS`` (``info``, ``clock``, ``status``,
``shot``, ``stop``). ``UpdateTransport`` enforces this on each line that goes to the port. It
never arms the strobe and never gives a flash.

A cancel request is honoured only before the write starts (before step 4). The write itself
cannot be cancelled: a cut write leaves a controller that does not start.

The timing and strobe board holds the flash command and ARM low with its 10 k pull-down
resistors while the chip is in reset and in the ROM download mode. The strobe rules of the
firmware do not run in that time.

The settings of the firmware are in RAM only (``main/settings.c`` has no NVS): an update loses
nothing that a reset does not lose. The app sends its settings again after each restart of the
controller.

The caller must release the port before the update: the capture app ends its link first.
All callbacks (``progress``, ``cancel``) are called in the thread of the caller.
"""

from __future__ import annotations

import hashlib
import queue
import re
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from flopshot.firmware.esptool_flasher import EsptoolFlasher
from flopshot.firmware.flasher import BOOT_BUTTON_STEPS, Flasher, FlashError, FlashFailure
from flopshot.firmware.image import FirmwareImage
from flopshot.link.check import SafeTransport, UnsafeCommand
from flopshot.link.client import LineReceived, LinkClient, LinkConnected, LinkError
from flopshot.link.protocol import KNOWN_PROTOCOLS, ConsoleText, Hello, parse_request
from flopshot.link.transport import SerialTransport, Transport

#: The only commands that the update sends. They do not arm and do not flash. ``clock`` is a
#: part of the handshake of the link client (protocol 2 and later).
UPDATE_COMMANDS = frozenset({"info", "clock", "status", "shot", "stop"})
#: The lowest protocol version that the app accepts (``LinkClient`` default).
APP_MIN_PROTO = 2
#: The protocol versions that this app supports.
SUPPORTED_PROTOCOLS = tuple(p for p in KNOWN_PROTOCOLS if p >= APP_MIN_PROTO)
#: The strobe states of the firmware (``strobe_get_status``) in which an update may start.
#: "fault": the monitor disarmed the strobe. "not started": the strobe module did not start.
STROBE_FREE = frozenset({"disarmed", "fault", "not started"})

TransportFactory = Callable[[], Transport]


class Stage(StrEnum):
    PREPARE = "prepare"
    CONTROLLER = "controller"
    RELEASE = "release"
    WRITE = "write"
    RECONNECT = "reconnect"
    CONFIRM = "confirm"


class Outcome(StrEnum):
    #: Written, verified, and the controller reports the version of the file.
    UPDATED = "updated"
    #: Written and verified by the flasher, but the version could not be confirmed: no
    #: ``hello`` after the reset, or a different version.
    NOT_CONFIRMED = "not_confirmed"
    #: Written, and the controller reports the version of the file, but its protocol version
    #: is not one that this app supports.
    PROTOCOL_NOT_SUPPORTED = "protocol_not_supported"
    #: The update failed. ``stage`` and ``text`` tell where and why.
    FAILED = "failed"
    #: The update did not start: nothing was written (the strobe is armed, a session runs, the
    #: port does not open, esptool is missing ...).
    REFUSED = "refused"
    #: The user cancelled before the write. Nothing was written.
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class Progress:
    """One progress report. ``fraction``: 0 to 1 within the stage, or None (no fraction)."""

    stage: Stage
    fraction: float | None
    text: str


ProgressCallback = Callable[[Progress], None]


@dataclass(frozen=True, slots=True)
class UpdateTiming:
    """Times in seconds. The tests make them short."""

    hello_s: float = 5.0  # the handshake: the hello record (and the clock relation)
    hello_try_s: float = 1.0  # the wait for the hello after one 'info'
    request_s: float = 1.0  # the ack of 'status', 'shot', 'stop'
    console_s: float = 1.0  # the console answer of a protocol 1 firmware
    release_s: float = 0.5  # after the close of the port, before the flasher opens it
    reconnect_s: float = 30.0  # after the reset: the port and the hello record
    reopen_s: float = 0.5  # between two tries to open the port


@dataclass(frozen=True, slots=True)
class ControllerInfo:
    """What the controller told before the update.

    ``answered``: a ``hello`` arrived. ``open_error``: the port did not open (then nothing
    else is known). ``strobe``: the strobe state of ``status`` ("disarmed", "armed",
    "self test", "fault"). ``sequencer``: the sequencer state in lower case ("idle", "ready",
    ...). None: not known.
    """

    port: str
    answered: bool
    fw: str | None = None
    proto: int | None = None
    simulated: bool = False
    strobe: str | None = None
    sequencer: str | None = None
    open_error: str | None = None

    def refusal(self) -> str | None:
        """The reason not to update now, or None. A controller that does not answer gives
        None: the recovery case."""
        if self.open_error is not None:
            return (
                f"Cannot open the port {self.port}: {self.open_error}. Close the FlopShot app, "
                "a serial terminal or the esptool-js page, and examine the port name."
            )
        if not self.answered:
            return None
        if self.proto is None:
            return "The controller sent a hello record without a protocol version."
        if self.strobe is None or self.sequencer is None:
            return (
                "The controller did not report its state, so the tool cannot see that the "
                "strobe is disarmed. Restart the controller and try again."
            )
        if self.strobe not in STROBE_FREE:
            return (
                f"The strobe is {self.strobe}. The update starts only while the strobe is "
                "disarmed. End the session (or type 'stop'), then try again."
            )
        if self.sequencer != "idle":
            return (
                f"The sequencer is {self.sequencer.upper()}: a session runs. End it, then try "
                "again."
            )
        return None


@dataclass(frozen=True, slots=True)
class UpdateResult:
    """The result of ``update_firmware``.

    ``stage``: the last stage that started (for ``FAILED``, the stage of the failure).
    ``download_mode_likely``: after a failure, True if the chip is probably still in the ROM
    download mode (the flasher connected and did not reset it), False if probably not, None if
    not known. ``recovery``: the firmware did not answer before the update.
    """

    outcome: Outcome
    stage: Stage
    text: str
    image_version: str
    before: ControllerInfo | None = None
    after_fw: str | None = None
    after_proto: int | None = None
    recovery: bool = False
    stop_sent: bool = False
    verified: bool | None = None
    download_mode_likely: bool | None = None
    write_started: bool = False
    notes: tuple[str, ...] = ()
    flash_log: tuple[str, ...] = field(default=(), repr=False)


# --- The guard of the port --------------------------------------------------------------------


def check_update_line(line: str) -> str:
    """Check a line before it goes to the port: one word of ``UPDATE_COMMANDS``, as a console
    line or as a request ``@<n> <command>``. Raises ``UnsafeCommand``."""
    if "\r" in line or "\n" in line:
        raise UnsafeCommand("the firmware update sends one line at a time")
    command = line
    if line.startswith("@"):
        parsed = parse_request(line)
        if parsed is None:
            raise UnsafeCommand(f"the firmware update does not send '{line}'")
        command = parsed[1]
    words = command.split()
    if len(words) != 1 or words[0] not in UPDATE_COMMANDS:
        raise UnsafeCommand(f"the firmware update does not send '{command}'")
    return line


class UpdateTransport(SafeTransport):
    """A transport that refuses each line that ``check_update_line`` does not accept."""

    def write_line(self, line: str) -> None:
        self.inner.write_line(check_update_line(line))

    def _write_bytes(self, data: bytes) -> None:
        for line in data.decode("utf-8").split("\n"):
            if line:
                check_update_line(line)
        self.inner._write_bytes(data)


# --- The state of the controller ----------------------------------------------------------------

_FW_STROBE = re.compile(r"^State\s+(\S.*?)\s*$", re.M)  # firmware 'status'
_FW_SEQUENCER = re.compile(r"^Sequencer state\s+(\S+)", re.M)  # firmware 'shot'
_SIM_STATE = re.compile(r"^state (\w+), arm (\w+)")  # simulated controller 'status'


def parse_state(status_text: str | None, shot_text: str | None) -> tuple[str | None, str | None]:
    """The strobe state and the sequencer state (lower case) from the answers of ``status``
    and ``shot``. Firmware (main.c ``cmd_status``, shot.c ``cmd_shot``): "State  armed",
    "Sequencer state  IDLE". The simulated controller: "state idle, arm none, ..."."""
    strobe = sequencer = None
    if status_text:
        m = _FW_STROBE.search(status_text)
        if m:
            strobe = m.group(1).lower()
        m = _SIM_STATE.search(status_text)
        if m:
            sequencer = m.group(1).lower()
            strobe = "disarmed" if m.group(2) == "none" else "armed"
    if shot_text:
        m = _FW_SEQUENCER.search(shot_text)
        if m:
            sequencer = m.group(1).lower()
    return strobe, sequencer


def _open_client(factory: TransportFactory, timing: UpdateTiming) -> LinkClient:
    client = LinkClient(
        UpdateTransport(factory()),
        min_proto=1,
        clock_interval_s=None,
        reconnect_s=timing.reopen_s,
        hello_timeout_s=timing.hello_try_s,
    )
    client.start()
    return client


def _was_connected(client: LinkClient) -> bool:
    """True if the port opened at least once (a ``LinkConnected`` item)."""
    found = client.connected
    while True:
        try:
            item = client.items.get_nowait()
        except queue.Empty:
            return found
        found = found or isinstance(item, LinkConnected)


def _console_answer(client: LinkClient, command: str, wait_s: float) -> str | None:
    """Protocol 1: send a console line and collect the console text for ``wait_s``."""
    _was_connected(client)  # empty the queue
    client.send_console(command)
    texts: list[str] = []
    deadline = time.monotonic() + wait_s
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            item = client.items.get(timeout=remaining)
        except queue.Empty:
            break
        if isinstance(item, LineReceived) and isinstance(item.item, ConsoleText):
            texts.append(item.item.text)
    return "\n".join(texts) or None


def _ask(client: LinkClient, hello: Hello, command: str, timing: UpdateTiming) -> str | None:
    try:
        if (hello.proto or 0) >= 2:
            reply = client.request(command, timeout=timing.request_s)
            return reply.text if reply.ok else None
        return _console_answer(client, command, timing.console_s)
    except LinkError:
        return None


def _send_stop(client: LinkClient, hello: Hello | None, timing: UpdateTiming) -> bool:
    """Send ``stop``. True if the firmware confirmed it (protocol 2 ack) or the line went out."""
    try:
        if hello is not None and (hello.proto or 0) >= 2:
            return client.request("stop", timeout=timing.request_s).ok
        client.send_console("stop")
        return True
    except LinkError:
        return False


def _controller_step(
    port: str,
    factory: TransportFactory,
    timing: UpdateTiming,
    *,
    stop_if_free: bool,
    cancel: Callable[[], bool] | None = None,
) -> tuple[ControllerInfo, bool]:
    """Read the controller. With ``stop_if_free``, send ``stop`` if the update may start.
    Returns the information and True if ``stop`` was sent."""
    client = _open_client(factory, timing)
    try:
        client.wait_ready(timing.hello_s)
        hello = client.hello
        if hello is None:
            if not _was_connected(client):
                reason = client.last_open_error or "the port did not open"
                return ControllerInfo(port, answered=False, open_error=reason), False
            info = ControllerInfo(port, answered=False)
            stopped = False
            if stop_if_free and not (cancel and cancel()) and client.connected:
                stopped = _send_stop(client, None, timing)
            return info, stopped
        strobe = sequencer = None
        if hello.proto is not None and not client.refused:
            strobe, sequencer = parse_state(
                _ask(client, hello, "status", timing), _ask(client, hello, "shot", timing)
            )
        info = ControllerInfo(
            port,
            answered=True,
            fw=hello.fw,
            proto=hello.proto,
            simulated=bool(hello.raw.get("sim")),
            strobe=strobe,
            sequencer=sequencer,
        )
        stopped = False
        if stop_if_free and info.refusal() is None and not (cancel and cancel()):
            stopped = _send_stop(client, hello, timing)
        return info, stopped
    finally:
        client.stop()


def read_controller(
    port: str,
    *,
    transport_factory: TransportFactory | None = None,
    timing: UpdateTiming | None = None,
    dtr: bool = False,
    rts: bool = False,
) -> ControllerInfo:
    """Open the port, read the ``hello`` record and the state, close the port. Sends only
    ``info``, ``clock``, ``status`` and ``shot``: no ``stop``. For the confirmation text before
    the update ("0.6.0 to 0.7.0"). ``update_firmware`` reads the state again."""
    timing = timing or UpdateTiming()
    factory = transport_factory or _serial_factory(port, dtr, rts)
    return _controller_step(port, factory, timing, stop_if_free=False)[0]


def _serial_factory(port: str, dtr: bool, rts: bool) -> TransportFactory:
    return lambda: SerialTransport(port, dtr=dtr, rts=rts)


def _wait_hello(factory: TransportFactory, timing: UpdateTiming) -> Hello | None:
    """After the reset: open the port again (it comes back after the USB re-enumeration) and
    wait for the hello record and the handshake."""
    client = _open_client(factory, timing)
    try:
        client.wait_ready(timing.reconnect_s)
        return client.hello
    finally:
        client.stop()


# --- The update ---------------------------------------------------------------------------------


def update_firmware(
    port: str,
    image: FirmwareImage,
    *,
    progress: ProgressCallback | None = None,
    cancel: Callable[[], bool] | None = None,
    flasher: Flasher | None = None,
    transport_factory: TransportFactory | None = None,
    timing: UpdateTiming | None = None,
    dtr: bool = False,
    rts: bool = False,
) -> UpdateResult:
    """Write ``image`` (from ``inspect_image``) to the controller at ``port`` (see the module
    text). Blocks for the whole update (some 30 s to 1 min): call it from a worker thread.

    ``progress`` gets a ``Progress`` at each step and during the write. ``cancel`` is asked
    before each step up to the write; True cancels. ``flasher``: default ``EsptoolFlasher``.
    ``transport_factory``: default a serial port with the ``dtr`` and ``rts`` states of
    ``flopshot-link-check``. Never raises for a failure of the update: see ``UpdateResult``.
    """
    timing = timing or UpdateTiming()
    flasher = flasher or EsptoolFlasher()
    factory = transport_factory or _serial_factory(port, dtr, rts)
    notes: list[str] = []

    def emit(stage: Stage, fraction: float | None, text: str) -> None:
        if progress is not None:
            progress(Progress(stage, fraction, text))

    def result(outcome: Outcome, stage: Stage, text: str, **kw: object) -> UpdateResult:
        return UpdateResult(
            outcome,
            stage,
            text,
            image.version,
            notes=tuple(notes),
            **kw,  # type: ignore[arg-type]
        )

    def cancelled() -> bool:
        return cancel is not None and bool(cancel())

    # 1. Prepare.
    emit(Stage.PREPARE, None, f"Check the file (firmware {image.version}) and esptool.")
    if hashlib.sha256(image.data).hexdigest() != image.sha256:
        return result(Outcome.REFUSED, Stage.PREPARE, "The file content changed after the check.")
    missing = flasher.unavailable()
    if missing is not None:
        return result(Outcome.REFUSED, Stage.PREPARE, missing)
    if cancelled():
        return result(Outcome.CANCELLED, Stage.PREPARE, "Cancelled. Nothing was written.")

    # 2. Controller.
    emit(Stage.CONTROLLER, None, f"Read the controller on {port}.")
    before, stopped = _controller_step(port, factory, timing, stop_if_free=True, cancel=cancel)
    refusal = before.refusal()
    if refusal is not None:
        return result(Outcome.REFUSED, Stage.CONTROLLER, refusal, before=before)
    recovery = not before.answered
    if recovery:
        text = (
            "The firmware does not answer. The update continues: the ROM download mode of the "
            "chip does not need the firmware (recovery)."
        )
        notes.append(text)
        emit(Stage.CONTROLLER, None, text)
    else:
        emit(Stage.CONTROLLER, None, f"Controller firmware {before.fw}, strobe disarmed, IDLE.")
        if stopped:
            notes.append("The tool sent 'stop' to the controller.")
    common = {"before": before, "recovery": recovery, "stop_sent": stopped}
    if cancelled():
        return result(
            Outcome.CANCELLED, Stage.CONTROLLER, "Cancelled. Nothing was written.", **common
        )

    # 3. Release the port.
    emit(Stage.RELEASE, None, f"Release {port} for esptool.")
    time.sleep(timing.release_s)
    if cancelled():
        return result(Outcome.CANCELLED, Stage.RELEASE, "Cancelled. Nothing was written.", **common)

    # 4. Write (no cancel from here).
    emit(Stage.WRITE, 0.0, "Write the firmware. Do not disconnect the controller.")
    with tempfile.TemporaryDirectory(prefix="flopshot-firmware-") as folder:
        path = Path(folder) / f"flopshot-firmware-{image.version}.bin"
        path.write_bytes(image.data)
        try:
            report = flasher.write(
                port, path, lambda f: emit(Stage.WRITE, f, f"Write {round(f * 100)} %.")
            )
        except FlashError as exc:
            return result(
                Outcome.FAILED,
                Stage.WRITE,
                _failure_text(exc),
                download_mode_likely=exc.download_mode_likely,
                write_started=exc.write_started,
                flash_log=exc.log,
                **common,
            )
        except Exception as exc:  # a bug of the flasher: report it, do not stop the app
            return result(
                Outcome.FAILED,
                Stage.WRITE,
                f"The write failed: {type(exc).__name__}: {exc}",
                **common,
            )
    if not report.verified:
        notes.append("esptool did not report 'Hash of data verified'.")
    done = {**common, "verified": report.verified, "flash_log": report.log}

    # 5. Reconnect.
    emit(Stage.RECONNECT, None, "The controller restarts. Wait for its hello record.")
    hello = _wait_hello(factory, timing)
    if hello is None:
        return result(
            Outcome.NOT_CONFIRMED,
            Stage.RECONNECT,
            f"The file was written and verified, but the controller did not answer in "
            f"{timing.reconnect_s:.0f} s after the reset. Push the RESET button and look at the "
            "link status. If the controller does not answer, do the update again.",
            **done,
        )

    # 6. Confirm.
    emit(Stage.CONFIRM, None, f"The controller reports firmware {hello.fw}.")
    after = {"after_fw": hello.fw, "after_proto": hello.proto}
    if hello.fw != image.version:
        return result(
            Outcome.NOT_CONFIRMED,
            Stage.CONFIRM,
            f"The file was written and verified, but the controller reports firmware "
            f"{hello.fw}, not {image.version}.",
            **done,
            **after,
        )
    if hello.proto not in SUPPORTED_PROTOCOLS:
        supported = ", ".join(str(p) for p in SUPPORTED_PROTOCOLS)
        return result(
            Outcome.PROTOCOL_NOT_SUPPORTED,
            Stage.CONFIRM,
            f"The controller runs firmware {hello.fw} with protocol version {hello.proto}. "
            f"This app supports protocol versions {supported}. Update the app, or load a "
            "firmware for this app.",
            **done,
            **after,
        )
    return result(
        Outcome.UPDATED,
        Stage.CONFIRM,
        f"The controller runs firmware {hello.fw} (protocol version {hello.proto}).",
        **done,
        **after,
    )


def _failure_text(exc: FlashError) -> str:
    """The text of a failed write. esptool 5 resets the chip after an error of the write or
    of the verification (``flasher.download_mode_likely``): then the bootloader refuses the
    damaged application and the controller sends no ``hello``."""
    text = exc.text
    likely = exc.download_mode_likely
    if exc.write_started:
        text += (
            " The flash possibly holds only a part of the file. Then the controller does not "
            "start its firmware and sends no hello record. Do the update again."
        )
    if likely is True:
        text += (
            " The chip is probably still in the ROM download mode: do the update again, or "
            "push the RESET button."
        )
    elif exc.kind is not FlashFailure.NO_CHIP_ANSWER:  # that text has the BOOT button steps
        text += (
            " If the tool then refuses the update (no hello record) or esptool cannot connect: "
            + BOOT_BUTTON_STEPS
        )
    return text
