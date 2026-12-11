"""``flopshot-firmware-update``: load a firmware file into the controller (issue #195).

    flopshot-firmware-update <file> --port COM5 [--dtr 0|1] [--rts 0|1] [--yes]
    flopshot-firmware-update <file> --inspect

``--inspect`` prints the report of the file and stops: no port. Without ``--yes`` the command
reads the controller, shows the change (current version to new version) and asks for a
confirmation on the console. A run without a console (input not a terminal) needs ``--yes``.

The update sends only ``info``, ``clock``, ``status``, ``shot`` and ``stop`` to the firmware,
then esptool writes the file (``flopshot.firmware.update``). It never arms the strobe.

During the write, Ctrl+C has no effect (the command says so on the screen): a cut write leaves
a controller that does not start. The handler of Ctrl+C comes back after the write.

Exit codes: see ``EXIT_CODES`` (also in the README).
"""

from __future__ import annotations

import argparse
import signal
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from flopshot.firmware.esptool_flasher import EsptoolFlasher
from flopshot.firmware.flasher import Flasher
from flopshot.firmware.image import ImageError, inspect_image
from flopshot.firmware.update import (
    RECOVERY_WARNING,
    SAFE_SHUNT_TEXT,
    Outcome,
    PortLookup,
    Progress,
    Stage,
    TransportFactory,
    UpdateTiming,
    read_controller,
    update_firmware,
)

#: The exit code of each outcome. 2 is a wrong argument (argparse).
EXIT_CODES = {
    Outcome.UPDATED: 0,
    Outcome.FAILED: 1,
    Outcome.REFUSED: 3,
    Outcome.NOT_CONFIRMED: 4,
    Outcome.PROTOCOL_NOT_SUPPORTED: 5,
    Outcome.CANCELLED: 6,
}
EXIT_OK = 0
EXIT_REFUSED = EXIT_CODES[Outcome.REFUSED]
EXIT_CANCELLED = EXIT_CODES[Outcome.CANCELLED]

PROG = "flopshot-firmware-update"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog=PROG,
        description="Load a FlopShot firmware file (the merged file of 'idf.py merge-bin') "
        "into the controller with esptool. The tool never arms the strobe; it refuses the "
        "update while the strobe is armed or a session runs.",
    )
    p.add_argument("file", type=Path, help="the merged firmware file (.bin)")
    p.add_argument("--port", help="serial port of the controller, e.g. COM5")
    p.add_argument(
        "--dtr", type=int, choices=(0, 1), default=0, help="DTR state at the open (default 0)"
    )
    p.add_argument(
        "--rts", type=int, choices=(0, 1), default=0, help="RTS state at the open (default 0)"
    )
    p.add_argument("--yes", action="store_true", help="do not ask for a confirmation")
    p.add_argument("--inspect", action="store_true", help="only print the report of the file")
    return p


class _InterruptGuard:
    """Ignores Ctrl+C (SIGINT) from the start of the write to its end. Only in the main
    thread (the only thread that can set a signal handler)."""

    def __init__(self, out: Callable[[str], None]) -> None:
        self._out = out
        self._old: Any = None
        self.active = False

    def start(self) -> None:
        if self.active or threading.current_thread() is not threading.main_thread():
            return
        self._old = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        self.active = True
        self._out("The write cannot be stopped: Ctrl+C has no effect until the write ends.")

    def restore(self) -> None:
        if not self.active:
            return
        signal.signal(signal.SIGINT, self._old if self._old is not None else signal.SIG_DFL)
        self.active = False


class _ProgressPrinter:
    """Prints each new stage text, and the write progress in steps of 10 %. Ignores Ctrl+C
    during the write stage (``guard``)."""

    def __init__(self, out: Callable[[str], None], guard: _InterruptGuard | None = None) -> None:
        self._out = out
        self._guard = guard
        self._last_text = ""
        self._last_step = -1

    def __call__(self, p: Progress) -> None:
        if self._guard is not None:
            if p.stage is Stage.WRITE:
                self._guard.start()
            else:
                self._guard.restore()
        if p.stage is Stage.WRITE and p.fraction is not None:
            step = int(p.fraction * 10)
            if step != self._last_step:
                self._last_step = step
                self._out(f"  write {step * 10} %")
            if p.fraction > 0:
                return
        if p.text != self._last_text:
            self._last_text = p.text
            self._out(f"[{p.stage}] {p.text}")


def run(
    args: argparse.Namespace,
    *,
    flasher: Flasher | None = None,
    transport_factory: TransportFactory | None = None,
    timing: UpdateTiming | None = None,
    ask: Callable[[str], str] = input,
    interactive: bool | None = None,
    out: Callable[[str], None] = print,
    port_identity: PortLookup | None = None,
) -> int:
    """The command without the argument parse. The keyword arguments are for the tests."""
    try:
        image = inspect_image(args.file)
    except ImageError as exc:
        out(f"REFUSED: {exc.text}")
        return EXIT_REFUSED
    for line in image.report_lines():
        out(line)
    out(f"NOTICE: {SAFE_SHUNT_TEXT}")
    if args.inspect:
        return EXIT_OK
    if not args.port:
        out("REFUSED: give the port of the controller (--port COM5), or --inspect.")
        return EXIT_REFUSED
    flasher = flasher or EsptoolFlasher()
    missing = flasher.unavailable()
    if missing is not None:
        out(f"REFUSED: {missing}")
        return EXIT_REFUSED
    dtr, rts = bool(args.dtr), bool(args.rts)
    if not args.yes:
        if interactive is None:
            interactive = sys.stdin is not None and sys.stdin.isatty()
        if not interactive:
            out("REFUSED: no console for the confirmation. Add --yes to update without it.")
            return EXIT_REFUSED
        info = read_controller(
            args.port, transport_factory=transport_factory, timing=timing, dtr=dtr, rts=rts,
            port_identity=port_identity,
        )  # fmt: skip
        refusal = info.refusal()
        if refusal is not None:
            out(f"REFUSED: {refusal}")
            return EXIT_REFUSED
        if info.answered:
            sim = " (SIMULATED CONTROLLER)" if info.simulated else ""
            out(f"Controller on {args.port}: firmware {info.fw}, protocol {info.proto}{sim}.")
            out(f"Change: firmware {info.fw} to firmware {image.version}.")
        else:
            out(
                f"The controller on {args.port} does not answer (an empty board, a damaged "
                "firmware or the ROM download mode). The update can load the file (recovery)."
            )
            out(f"WARNING: {RECOVERY_WARNING}")
            out(f"Change: unknown firmware to firmware {image.version}.")
        try:
            answer = ask(
                f"Load firmware {image.version} into the controller on {args.port}? [y/N] "
            )
        except EOFError:
            answer = ""
        if answer.strip().lower() not in ("y", "yes"):
            out("Cancelled. Nothing was written.")
            return EXIT_CANCELLED
    guard = _InterruptGuard(out)
    try:
        result = update_firmware(
            args.port,
            image,
            progress=_ProgressPrinter(out, guard),
            flasher=flasher,
            transport_factory=transport_factory,
            timing=timing,
            dtr=dtr,
            rts=rts,
            port_identity=port_identity,
        )
    finally:
        guard.restore()
    for note in result.notes:
        out(f"NOTE: {note}")
    out(f"{result.outcome.upper()} ({result.stage}): {result.text}")
    if result.outcome is Outcome.FAILED and result.flash_log:
        out("Last lines of esptool:")
        for line in result.flash_log[-8:]:
            out(f"  {line}")
    return EXIT_CODES[result.outcome]


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
