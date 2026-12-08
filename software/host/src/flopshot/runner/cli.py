"""``flopshot-record``: record a session without the user interface (milestone 3).

THIS PROGRAM NEVER ARMS THE STROBE. It sends only the commands of core/safety.py: ``stop``
(at the end), ``get``/``set`` (after a controller restart), ``dump`` (missed shot) and, with
``--sim`` only, ``trig``.

- ``--sim``: the simulated controller in this process and two test cameras in trigger mode
  (synthetic balls). The runner sends ``trig`` each ``--every`` seconds, so records appear.
- Real mode: ``--port COM5`` and the OpenCV cameras in stream mode.

Keys: m missed shot, f false trigger, b bad capture, u undo, q quit (ends the session).
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from flopshot.core.startup import set_opencv_environment

KEYS_TEXT = "Keys: m missed shot, f false trigger, b bad capture, u undo, q quit."
NO_ARM_TEXT = "This program does not arm the strobe."


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="flopshot-record",
        description="Record a FlopShot session without windows. It never arms the strobe.",
    )
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--sim", action="store_true", help="simulated controller and cameras")
    where.add_argument("--port", help="serial port of the controller, e.g. COM5")
    where.add_argument("--tcp", metavar="HOST:PORT", help="a flopshot-sim on a TCP port")
    p.add_argument(
        "--every", type=float, default=15.0, help="--sim: send 'trig' each S seconds (default 15)"
    )
    p.add_argument("--seed", type=int, help="--sim: random seed of the simulator")
    p.add_argument(
        "--data-root", type=Path, help="data root (default %%USERPROFILE%%\\FlopShot\\data)"
    )
    p.add_argument("--name", default="record", help="session name (default: record)")
    p.add_argument("--club", help="current club, e.g. 7i")
    p.add_argument("--ball", choices=("normal", "radar"), help="current ball type")
    p.add_argument("--player", help="current player")
    p.add_argument("--camera-a", help="camera A: USB serial number or device path")
    p.add_argument("--camera-b", help="camera B: USB serial number or device path")
    p.add_argument("--no-cameras", action="store_true", help="real mode: do not open cameras")
    p.add_argument("--seconds", type=float, help="end the session after S seconds")
    return p


def _clock_text() -> str:
    return datetime.now().strftime("%H:%M:%S")


def describe(event: Any) -> str | None:
    """One line for a core event, or None for events that the runner does not print."""
    from flopshot.core import outputs as out

    if isinstance(event, out.RecordCompleted):
        if event.kind == "missed":
            return f"#{event.number:04d} MISSED  status {event.status}"
        verdict = (event.verdict or "?").upper()
        failed = f"  failed: {', '.join(event.failed)}" if event.failed else ""
        return f"#{event.number:04d} {verdict}  shot{failed}"
    if isinstance(event, out.DumpProgress):
        radar = f"{event.radar_received}/{event.radar_expected or '?'}"
        det = f"{event.det_received}/{event.det_expected or '?'}"
        return f"#{event.number:04d} {event.text}: radar {radar}, detector {det}"
    if isinstance(event, out.ShotStarted):
        return f"#{event.number:04d} shot {event.shot_id} ..."
    if isinstance(event, out.RecordWritten):
        return None if event.ok else f"ERROR   {event.text}"
    if isinstance(event, out.Message):
        return f"{event.level.upper():7} {event.source}: {event.text}"
    if isinstance(event, out.LinkStatus | out.CameraStatus | out.ArmState):
        return f"status  {event.text}"
    if isinstance(event, out.ControllerRestarted):
        return f"WARNING controller start-up {event.boot}: {event.text}"
    if isinstance(event, out.LabelsChanged):
        lab = event.labels
        flags = [
            n
            for n, v in (("false trigger", lab.false_trigger), ("bad capture", lab.bad_capture))
            if v
        ]
        state = ", ".join(flags) if flags else "no report"
        queued = " (queued)" if event.queued else ""
        return f"#{event.number:04d} labels: {state}{queued}"
    if isinstance(event, out.DiskStatusEvent):
        return f"disk    {event.text}"
    if isinstance(event, out.SessionEnded):
        return f"session ended: {event.counts}"
    return None


def print_event(event: Any) -> None:
    text = describe(event)
    if text is not None:
        print(f"{_clock_text()} {text}", flush=True)


def _cameras_real(args: argparse.Namespace) -> dict[str, Any]:
    if args.no_cameras:
        return {}
    from flopshot.cameras.assignment import CameraSelection, make_locators
    from flopshot.cameras.opencv_layer import OpenCvCameraLayer
    from flopshot.core.app import CameraSetup

    locators = make_locators(CameraSelection(args.camera_a, args.camera_b))
    return {c: CameraSetup(OpenCvCameraLayer(locators[c]), "stream") for c in ("a", "b")}


def main(argv: list[str] | None = None, keys: Any = None) -> int:
    args = build_parser().parse_args(argv)
    set_opencv_environment()  # before the first OpenCV call (camera probe, issue #26)

    from flopshot.core import commands as cmd
    from flopshot.core.app import CaptureApp, SessionParams
    from flopshot.link.transport import SerialTransport, TcpTransport
    from flopshot.runner.keys import KeyReader

    sim = None
    if args.sim:
        from flopshot.runner.simulate import make_sim_setup

        sim = make_sim_setup(seed=args.seed)
        transport: Any = TcpTransport("127.0.0.1", sim.server.port)
        cameras: dict[str, Any] = sim.cameras
    elif args.tcp:
        host, _, port = args.tcp.rpartition(":")
        transport = TcpTransport(host or "127.0.0.1", int(port))
        cameras = _cameras_real(args)
    else:
        transport = SerialTransport(args.port)
        cameras = _cameras_real(args)

    params = SessionParams(
        args.name,
        args.data_root,
        players=[args.player] if args.player else [],
        club=args.club,
        ball=args.ball,
        player=args.player,
    )
    app = CaptureApp(params, transport, cameras, listeners=[print_event])
    app.start()
    assert app.session is not None
    print(f"Session folder: {app.session.folder}", flush=True)
    print(NO_ARM_TEXT, flush=True)
    print(KEYS_TEXT, flush=True)
    reader = keys if keys is not None else KeyReader()
    start = time.monotonic()
    next_trig = start + args.every if sim is not None else None
    actions = {
        "m": cmd.MissedShot,
        "f": lambda: cmd.ToggleReport("false_trigger"),
        "b": lambda: cmd.ToggleReport("bad_capture"),
        "u": cmd.UndoLabel,
    }
    try:
        while True:
            key = reader.get(0.1)
            if key == "q" or (key == "\x04" and args.seconds is None):
                break
            if key in actions:
                app.command(actions[key]())
            now = time.monotonic()
            if args.seconds is not None and now - start >= args.seconds:
                break
            if sim is not None and next_trig is not None and now >= next_trig:
                next_trig = now + args.every
                sim.server.controller.test_ready()  # simulator only: see sim/controller.py
                app.command(cmd.ManualTrigger())
    except KeyboardInterrupt:
        print("Ctrl+C: the session ends.", flush=True)
    finally:
        info = app.end()
        if sim is not None:
            sim.close()
    if info is not None:
        print(f"Counts: {info.counts.to_json()}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
