"""The firmware update sequence (issue #195). No Qt: the command ``flopshot-firmware-update``
and the settings tab of the app (a worker thread) use it.

Sequence of ``update_firmware``:

1. ``prepare``: the file content is the content that ``inspect_image`` checked; the flasher
   (esptool) is available.
2. ``controller``: open the port and read the ``hello`` record. If the firmware answers: read
   its state (``status``, and ``shot`` for the sequencer state). Refuse the update while the
   strobe is armed or the sequencer is not IDLE (a session runs): owner decision 2 of
   11 December 2026, "not armed only". Then send ``stop`` (it always operates).

   If no ``hello`` arrives, the strobe state is not known. The update continues (the recovery
   case: an empty board, a damaged firmware, a board in the ROM download mode; the ROM download
   mode does not need the firmware) only if BOTH are true:

   a. The port is the USB Serial/JTAG port of an Espressif chip: USB VID:PID 303A:1001. The
      tool reads this with ``serial.tools.list_ports``, without an open
      (``lookup_port_identity``). The UART connector of the board and other devices have
      other numbers. A port of a ``transport_factory`` (the tests, the simulator) has no
      known identity unless the caller gives ``port_identity``: then no recovery.
   b. The port was silent: not one byte arrived in the hello time.

   Else the update is refused (``ControllerInfo.refusal``): text without a ``hello`` comes
   from an old or unknown firmware (firmware 0.2.0 has the arm command and no ``hello``), and
   a silent port that is not 303A:1001 is possibly the UART connector of a board that is armed
   on its USB connector. The tool never sends ``stop`` to a port that sent no ``hello``.

   What goes to a port before its ``hello``: only the console line ``info`` of the handshake
   of the link client, three times or less in the hello time (``hello_s`` divided by
   ``HELLO_TRIES``). A firmware sends its ``hello`` record only as the answer to ``info`` (or
   at its start).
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

The timing and strobe board (rev N) holds the flash command and ARM low with its 10 k
pull-down resistors R31 (FLASH_CMD) and R32 (ARM) while the chip is in reset and in the ROM
download mode. The strobe rules of the firmware do not run in that time. This is not measured
on the board: the documents tell the user to fit the SAFE shunt (J10 pins 1-2) for each
update.

The settings of the firmware are in RAM only (``main/settings.c`` has no NVS): an update loses
nothing that a reset does not lose. The app sends its settings again after each restart of the
controller.

The caller must release the port before the update: the capture app ends its link first.
All callbacks (``progress``, ``cancel``) are called in the thread of the caller.
"""

from __future__ import annotations

import hashlib
import os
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
from flopshot.link.client import HELLO_TRIES, LineReceived, LinkClient, LinkConnected, LinkError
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
#: The USB VID:PID of the USB Serial/JTAG port of the Espressif chips (the controller's
#: connector marked USB). Only such a port can be a recovery.
ESPRESSIF_USB_JTAG_ID = "303A:1001"
#: The instruction for each update until the reset is measured on the board (firmware README,
#: NOTICE).
SAFE_SHUNT_TEXT = (
    "Fit the SAFE shunt (J10 pins 1-2) of the timing and strobe board for the update: the "
    "hold of FLASH_CMD and ARM during the reset is not measured yet."
)
#: The warning before a recovery update.
RECOVERY_WARNING = (
    "The tool cannot read the strobe state: the port is the USB Serial/JTAG port of an "
    f"Espressif chip (USB {ESPRESSIF_USB_JTAG_ID}) and it sends nothing (an empty board, a "
    "damaged firmware or the ROM download mode). The reset by esptool takes the firmware off "
    "the pins. " + SAFE_SHUNT_TEXT
)
#: How to load the firmware when the tool refuses a port that does not answer correctly.
OTHER_WAY_TEXT = (
    "Load the firmware in another way: fit the SAFE shunt (J10 pins 1-2), push the BOOT button "
    "and hold it, push and release the RESET button, release the BOOT button, then use the "
    'esptool-js page (firmware README, section "Load the firmware without ESP-IDF").'
)
#: The port to use.
USB_PORT_TEXT = (
    "Select the port of the USB connector of the controller (the connector marked USB, not "
    "UART). Windows shows it as 'USB JTAG/serial debug unit'."
)

TransportFactory = Callable[[], Transport]


@dataclass(frozen=True, slots=True)
class PortIdentity:
    """What the system tells about a serial port without an open of it
    (``serial.tools.list_ports``). ``description``: for example "USB JTAG/serial debug unit
    (COM5)"."""

    vid: int | None = None
    pid: int | None = None
    description: str | None = None

    @property
    def usb_id(self) -> str | None:
        """The USB numbers as "303A:1001", or None for a port without USB numbers."""
        if self.vid is None or self.pid is None:
            return None
        return f"{self.vid:04X}:{self.pid:04X}"


#: Gives the identity of a port name, or None if it is not known.
PortLookup = Callable[[str], PortIdentity | None]


def _same_port(listed: str, port: str) -> bool:
    if os.name == "nt":

        def name(p: str) -> str:
            return p.strip().upper().removeprefix("\\\\.\\")

        return name(listed) == name(port)
    return os.path.realpath(listed) == os.path.realpath(port)


def lookup_port_identity(port: str) -> PortIdentity | None:
    """The identity of ``port`` from ``serial.tools.list_ports.comports()``. Opens no port.
    None if the system does not list the port."""
    try:
        from serial.tools import list_ports

        listed = list_ports.comports()
    except Exception:  # the list is a help only: no identity, so no recovery
        return None
    for info in listed:
        if info.device and _same_port(info.device, port):
            return PortIdentity(info.vid, info.pid, info.description)
    return None


def _port_identity(
    port: str, transport_factory: TransportFactory | None, port_identity: PortLookup | None
) -> PortIdentity | None:
    """The identity of the port: from ``port_identity`` if given; not known for a
    ``transport_factory`` (a test or the simulator); else from the system."""
    if port_identity is not None:
        return port_identity(port)
    if transport_factory is not None:
        return None
    return lookup_port_identity(port)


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

    Without a ``hello`` (see the module text, step 2): ``silent`` is True if not one byte
    arrived in the hello time, False if bytes arrived, None if not known. ``first_text``: the
    first line that arrived (shortened), or None. ``usb_id`` ("303A:1001") and
    ``port_description``: the identity of the port from the system, None if not known.
    ``recovery_possible``: the update may load the file without a read of the state.
    """

    port: str
    answered: bool
    fw: str | None = None
    proto: int | None = None
    simulated: bool = False
    strobe: str | None = None
    sequencer: str | None = None
    open_error: str | None = None
    silent: bool | None = None
    first_text: str | None = None
    usb_id: str | None = None
    port_description: str | None = None

    @property
    def recovery_possible(self) -> bool:
        """No ``hello``, a silent port, and the port is the USB Serial/JTAG port of an
        Espressif chip (303A:1001)."""
        return (
            not self.answered
            and self.open_error is None
            and self.silent is True
            and self.usb_id == ESPRESSIF_USB_JTAG_ID
        )

    def _port_text(self) -> str:
        if self.usb_id is None:
            return f"the port {self.port} (the system does not give its USB numbers)"
        name = self.port_description or self.port
        return f"the port {self.port} ({name}, USB {self.usb_id})"

    def _no_hello_refusal(self) -> str:
        if self.silent is False:
            seen = f" It sent: '{self.first_text}'." if self.first_text else ""
            text = (
                f"The device on {self.port} sends text, but no hello record.{seen} An old "
                "firmware (one without the hello record) or an unknown program answers. The "
                "strobe state is not known, so the tool does not load the firmware. "
                + OTHER_WAY_TEXT
            )
            if self.usb_id is not None and self.usb_id != ESPRESSIF_USB_JTAG_ID:
                text += f" Also examine the port name: {self._port_text()} is not the USB "
                text += "Serial/JTAG port of the controller."
            return text
        return (
            f"No answer from {self._port_text()}. It is not known to be the USB Serial/JTAG "
            f"port of the controller (USB {ESPRESSIF_USB_JTAG_ID}), so the tool cannot see "
            "that the strobe is disarmed (a controller that is armed on its USB connector is "
            "silent on its UART connector). " + USB_PORT_TEXT
        )

    def refusal(self) -> str | None:
        """The reason not to update now, or None. A controller without a ``hello`` gives None
        only if ``recovery_possible``."""
        if self.open_error is not None:
            return (
                f"Cannot open the port {self.port}: {self.open_error}. Close the FlopShot app, "
                "a serial terminal or the esptool-js page, and examine the port name."
            )
        if not self.answered:
            return None if self.recovery_possible else self._no_hello_refusal()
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
    download mode (``flasher.download_mode_likely``), False if probably not, None if not
    known. ``recovery``: the update ran without a ``hello`` (``ControllerInfo
    .recovery_possible``). ``stop_sent``: the tool sent ``stop`` (only after a ``hello``).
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


def _open_client(
    factory: TransportFactory, timing: UpdateTiming, hello_try_s: float | None = None
) -> LinkClient:
    client = LinkClient(
        UpdateTransport(factory()),
        min_proto=1,
        clock_interval_s=None,
        reconnect_s=timing.reopen_s,
        hello_timeout_s=hello_try_s or timing.hello_try_s,
    )
    client.start()
    return client


def _drain(client: LinkClient) -> tuple[bool, list[str]]:
    """Empty the queue. True if the port opened at least once (a ``LinkConnected`` item), and
    the lines that arrived."""
    found = client.connected
    lines: list[str] = []
    while True:
        try:
            item = client.items.get_nowait()
        except queue.Empty:
            return found, lines
        found = found or isinstance(item, LinkConnected)
        if isinstance(item, LineReceived):
            lines.append(item.line)


def _was_connected(client: LinkClient) -> bool:
    """True if the port opened at least once (a ``LinkConnected`` item)."""
    return _drain(client)[0]


def _shorten(lines: list[str], limit: int = 60) -> str | None:
    """The first line with printable characters only, shortened, or None."""
    for line in lines:
        text = "".join(c if c.isprintable() else "?" for c in line.strip())
        if text:
            return text if len(text) <= limit else text[: limit - 3] + "..."
    return None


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


def _send_stop(client: LinkClient, hello: Hello, timing: UpdateTiming) -> bool:
    """Send ``stop`` (only after a ``hello``). True if the firmware confirmed it (protocol 2
    ack) or the line went out (protocol 1)."""
    try:
        if (hello.proto or 0) >= 2:
            return client.request("stop", timeout=timing.request_s).ok
        client.send_console("stop")
        return True
    except LinkError:
        return False


def _controller_step(
    port: str,
    factory: TransportFactory,
    timing: UpdateTiming,
    identity: PortIdentity | None,
    *,
    stop_if_free: bool,
    cancel: Callable[[], bool] | None = None,
) -> tuple[ControllerInfo, bool]:
    """Read the controller. With ``stop_if_free``, send ``stop`` if a ``hello`` arrived and
    the update may start. Returns the information and True if ``stop`` was sent."""
    # Three 'info' lines or less in the hello time (see the module text, step 2).
    client = _open_client(factory, timing, max(timing.hello_try_s, timing.hello_s / HELLO_TRIES))
    try:
        client.wait_ready(timing.hello_s)
        hello = client.hello
        if hello is None:
            received = client.transport.bytes_received
            connected, lines = _drain(client)
            ident = {
                "usb_id": identity.usb_id if identity else None,
                "port_description": identity.description if identity else None,
            }
            if not connected:
                reason = client.last_open_error or "the port did not open"
                return ControllerInfo(port, answered=False, open_error=reason, **ident), False
            info = ControllerInfo(
                port,
                answered=False,
                silent=received == 0 and not lines,
                first_text=_shorten(lines),
                **ident,  # type: ignore[arg-type]
            )
            return info, False  # never 'stop' to a port without a hello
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
            silent=False,
            usb_id=identity.usb_id if identity else None,
            port_description=identity.description if identity else None,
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
    port_identity: PortLookup | None = None,
) -> ControllerInfo:
    """Open the port, read the ``hello`` record and the state, close the port. Sends only
    ``info``, ``clock``, ``status`` and ``shot``: no ``stop``. For the confirmation text before
    the update ("0.6.0 to 0.7.0"). ``update_firmware`` reads the state again.

    ``port_identity``: gives the USB identity of the port (default: the system list of the
    ports for a serial port; not known with a ``transport_factory``)."""
    timing = timing or UpdateTiming()
    factory = transport_factory or _serial_factory(port, dtr, rts)
    identity = _port_identity(port, transport_factory, port_identity)
    return _controller_step(port, factory, timing, identity, stop_if_free=False)[0]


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
    port_identity: PortLookup | None = None,
) -> UpdateResult:
    """Write ``image`` (from ``inspect_image``) to the controller at ``port`` (see the module
    text). Blocks for the whole update (some 30 s to 1 min): call it from a worker thread.

    ``progress`` gets a ``Progress`` at each step and during the write; an exception of it
    during the write does not stop the write. ``cancel`` is asked before each step up to the
    write; True cancels. ``flasher``: default ``EsptoolFlasher``. ``transport_factory``:
    default a serial port with the ``dtr`` and ``rts`` states of ``flopshot-link-check``.
    ``port_identity``: as for ``read_controller``. Never raises for a failure of the update:
    see ``UpdateResult``.
    """
    timing = timing or UpdateTiming()
    flasher = flasher or EsptoolFlasher()
    factory = transport_factory or _serial_factory(port, dtr, rts)
    notes: list[str] = []

    def emit(stage: Stage, fraction: float | None, text: str) -> None:
        if progress is not None:
            progress(Progress(stage, fraction, text))

    def emit_write(fraction: float) -> None:
        """The write cannot stop: an exception of the display is only a note."""
        try:
            emit(Stage.WRITE, fraction, f"Write {round(fraction * 100)} %.")
        except Exception as exc:
            text = f"The progress display failed during the write: {type(exc).__name__}: {exc}"
            if text not in notes:
                notes.append(text)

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
    identity = _port_identity(port, transport_factory, port_identity)
    before, stopped = _controller_step(
        port, factory, timing, identity, stop_if_free=True, cancel=cancel
    )
    refusal = before.refusal()
    if refusal is not None:
        return result(Outcome.REFUSED, Stage.CONTROLLER, refusal, before=before)
    recovery = before.recovery_possible
    if recovery:
        text = (
            "No firmware answers. The update continues: the ROM download mode of the chip does "
            "not need the firmware (recovery). The tool sent nothing but 'info'. "
            + RECOVERY_WARNING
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
    def no_file(exc: OSError) -> UpdateResult:
        text = (
            f"Cannot write the temporary copy of the file for esptool: {exc}. Nothing was "
            "written to the controller."
        )
        if stopped:
            text += " The tool sent 'stop' before: the controller is disarmed and IDLE."
        return result(Outcome.FAILED, Stage.WRITE, text, write_started=False, **common)

    emit(Stage.WRITE, 0.0, "Write the firmware. Do not disconnect the controller.")
    try:
        temporary = tempfile.TemporaryDirectory(
            prefix="flopshot-firmware-", ignore_cleanup_errors=True
        )
    except OSError as exc:
        return no_file(exc)
    with temporary as folder:
        path = Path(folder) / f"flopshot-firmware-{image.version}.bin"
        try:
            path.write_bytes(image.data)
        except OSError as exc:
            return no_file(exc)
        try:
            report = flasher.write(port, path, emit_write)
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
