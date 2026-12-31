"""``flopshot-record``: record a session without the user interface (milestone 3).

THIS PROGRAM NEVER ARMS THE STROBE. It sends only the commands of core/safety.py: ``stop``
(at the end), ``get``/``set`` (after a controller restart), ``dump`` (missed shot) and, with
``--sim`` only, ``trig``.

- ``--sim``: the simulated controller in this process and two test cameras in trigger mode
  (synthetic balls). The runner sends ``trig`` each ``--every`` seconds, so records appear.
- ``--sim --play <session folder>`` (task V2-T7): the simulated controller plays the records of
  a synthetic session as live shots (``flopshot.sim.play``). The runner sends no ``trig``: the
  player gives the next shot when it is due (the spacing of the source session, ``--speed``,
  or each ``--every`` seconds). After the last record is written, the runner tells the user
  and ends the session. ``--play`` without ``--sim`` is refused: a session is never played
  to a real controller. With ``--opengolfsim`` the played shots are not sent, except with
  ``--opengolfsim-send-played`` (issue #425).
- Real mode: ``--port COM5`` and the OpenCV cameras in stream mode (``--camera-mode trigger``:
  in trigger mode, for the cameras with the hardware trigger; camera probe #26).

Keys: m missed shot, f false trigger, b bad capture, u undo, q quit (ends the session).

The core gives its events to a queue; the main thread prints them. Thus a console that waits
(for example a QuickEdit selection in a Windows console) never stops the core. Ctrl+C ends
the session; a second Ctrl+C during the end does not stop the end. The exit code is 1 if the
session did not start or its end had an error.
"""

from __future__ import annotations

import argparse
import queue
import signal
import sys
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

# No OpenCV import: prepare_environment() must run before anything loads cv2.
from flopshot.cameras import prepare_environment
from flopshot.sim.play import PLAY_SIM_ONLY

#: The ball types for --ball: equal to ``flopshot.storage.model.BALL_TYPES`` (a test checks it).
#: Written here because the storage model loads OpenCV (see the import above).
BALL_CHOICES = ("normal", "radar", "marked", "radar-marked")
KEYS_TEXT = "Keys: m missed shot, f false trigger, b bad capture, u undo, q quit."
NO_ARM_TEXT = "This program does not arm the strobe."
ENDING_TEXT = "The session ends. Wait: the records are written. Ctrl+C does not stop this."
OPENCV_LATE_TEXT = (
    "WARNING OpenCV was loaded before the app set its environment: the cameras can open slowly."
)
DEFAULT_EVERY_S = 15.0
#: After the lines of the last played record: the longest wait for its record.
PLAY_END_WAIT_S = 30.0
PLAY_END_TEXT = "The played session has no more records: {n} records were played. The session ends."
#: ``--play`` with ``--opengolfsim`` (issue #425; docs/opengolfsim-output.md, section 13).
PLAYED_NOT_SENT_TEXT = (
    "WARNING OpenGolfSim: this session is played, its shots are synthetic. THE SHOTS ARE NOT "
    "SENT to OpenGolfSim. To send them, add the option --opengolfsim-send-played: then "
    "OpenGolfSim plays each shot as a real shot (its shot list, the score of a round)."
)
PLAYED_SENT_TEXT = (
    "WARNING OpenGolfSim: this session is played, its shots are synthetic. Each shot goes to "
    "{host}:{port} as a real shot (the shot list, the score of a round). Use the practice range."
)
SEND_PLAYED_ALONE_TEXT = "--opengolfsim-send-played works only with --opengolfsim"
IN_USE_TEXT = (
    "ERROR   The session folder is in use by another FlopShot program. Close it, then try again."
)


def build_parser() -> argparse.ArgumentParser:
    from flopshot.cameras.backend import BACKENDS, OPTION_HELP

    p = argparse.ArgumentParser(
        prog="flopshot-record",
        description="Record a FlopShot session without windows. It never arms the strobe.",
    )
    where = p.add_mutually_exclusive_group(required=True)
    where.add_argument("--sim", action="store_true", help="simulated controller and cameras")
    where.add_argument("--port", help="serial port of the controller, e.g. COM5")
    where.add_argument("--tcp", metavar="HOST:PORT", help="a flopshot-sim on a TCP port")
    p.add_argument(
        "--every",
        type=float,
        help="--sim: send 'trig' each S seconds (default 15); with --play: a shot each S "
        "seconds (default: the spacing of the session)",
    )
    p.add_argument(
        "--play",
        type=Path,
        metavar="SESSION",
        help="--sim only: play the records of this synthetic session folder as live shots",
    )
    p.add_argument(
        "--speed",
        type=float,
        default=1.0,
        help="--play: divide the time between two shots of the session by this (default 1)",
    )
    p.add_argument("--seed", type=int, help="--sim: random seed of the simulator")
    p.add_argument(
        "--data-root", type=Path, help="data root (default %%USERPROFILE%%\\FlopShot\\data)"
    )
    p.add_argument("--name", default="record", help="session name (default: record)")
    p.add_argument(
        "--continue",
        dest="continue_folder",
        type=Path,
        metavar="SESSION",
        help="continue the session in this folder that has no end (after a crash); a session "
        "that has an end is refused; --name and --data-root are not used",
    )
    p.add_argument("--club", help="current club, e.g. 7i")
    p.add_argument("--ball", choices=BALL_CHOICES, help="current ball type")
    p.add_argument("--player", help="current player")
    p.add_argument("--camera-a", help="camera A: USB serial number or device path")
    p.add_argument("--camera-b", help="camera B: USB serial number or device path")
    p.add_argument("--no-cameras", action="store_true", help="real mode: do not open cameras")
    p.add_argument(
        "--camera-mode",
        choices=("stream", "trigger"),
        default="stream",
        help="real mode: the mode of the cameras (default stream; trigger needs the hardware "
        "trigger of the controller)",
    )
    p.add_argument("--camera-backend", choices=BACKENDS, help=f"real mode: {OPTION_HELP}")
    p.add_argument(
        "--camera-stream-focus",
        choices=("auto", "manual"),
        help="real mode: the flag of the UVC control Focus that gives the stream mode, only "
        "for a camera of a model that the app does not know. A camera of a known model uses "
        "the table of camera models: another value is refused",
    )
    for camera in ("a", "b"):
        p.add_argument(
            f"--rotation-{camera}",
            type=int,
            choices=(0, 180),
            default=None,
            help=f"real mode: turn the frames of camera {camera.upper()} by 0 or 180 degrees "
            "(180 for a camera that is mounted upside down; default: the rotation that the "
            "capture app stored on this computer, Cameras tab of the settings window, else 0)",
        )
    p.add_argument("--seconds", type=float, help="end the session after S seconds")
    p.add_argument(
        "--opengolfsim",
        action="store_true",
        help="turn on the live OpenGolfSim output. It sends the live analysis result of each "
        "shot (analysis.json, origin live), after the result is on the disk. With "
        "--no-live-analysis nothing is sent and each shot record tells 'not sent: no live "
        "analysis result'. To send recorded shots use flopshot-opengolfsim-send",
    )
    p.add_argument("--opengolfsim-host", default="127.0.0.1", help="OpenGolfSim host")
    p.add_argument("--opengolfsim-port", type=int, default=3111, help="OpenGolfSim TCP port")
    p.add_argument(
        "--opengolfsim-send-played",
        action="store_true",
        help="--play with --opengolfsim: also send the shots of the played session. "
        "OpenGolfSim plays each synthetic shot as a real shot (use the practice range). "
        "Without this option the played shots are not sent",
    )
    p.add_argument(
        "--no-live-analysis",
        dest="live_analysis",
        action="store_false",
        help="no analysis of the shots during the session (default: each shot record that is "
        "written gets its analysis.json with the origin live, issue #90)",
    )
    return p


def opengolfsim_config(args: argparse.Namespace) -> Any:
    """The ``OpenGolfSimConfig`` of the options, or None without ``--opengolfsim``."""
    if not args.opengolfsim:
        return None
    from flopshot.output.integration import OpenGolfSimConfig

    return OpenGolfSimConfig(
        enabled=True,
        host=args.opengolfsim_host,
        port=args.opengolfsim_port,
        send_played=args.opengolfsim_send_played,
    )


def played_output_text(args: argparse.Namespace) -> str | None:
    """The warning at the start for a played session with the OpenGolfSim output, or None."""
    if args.play is None or not args.opengolfsim:
        return None
    if not args.opengolfsim_send_played:
        return PLAYED_NOT_SENT_TEXT
    return PLAYED_SENT_TEXT.format(host=args.opengolfsim_host, port=args.opengolfsim_port)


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
    if isinstance(event, out.SessionContinued):
        return f"session {event.text}"
    if isinstance(event, out.SessionEnded):
        return f"session ended: {event.counts}"
    if isinstance(event, out.OpenGolfSimStatus):
        return f"ogs     {event.text}"
    return None


def print_event(event: Any) -> None:
    text = describe(event)
    if text is not None:
        print(f"{_clock_text()} {text}", flush=True)


class EventQueue(queue.SimpleQueue[Any]):
    """The events of the core for ``print_queued``. ``ogs_text``: the last printed text of the
    OpenGolfSim output."""

    ogs_text: str | None = None

    def is_repeated(self, event: Any) -> bool:
        """A status of the OpenGolfSim output with the same text as the one before. Many changes
        of the status do not change the text (for example the device status): the same line
        again looks as if a shot went two times."""
        from flopshot.core import outputs as out

        if not isinstance(event, out.OpenGolfSimStatus):
            return False
        before, self.ogs_text = self.ogs_text, event.text
        return event.text == before


def print_queued(events: EventQueue) -> None:
    """Print the events that the core put in the queue (in the main thread)."""
    while True:
        try:
            event = events.get_nowait()
        except queue.Empty:
            return
        if not events.is_repeated(event):
            print_event(event)


def rotation_store() -> Any:
    """The preference store of the capture app (ui/preferences.py ``settings_store``): the
    rotation of each camera that the user set in the Cameras tab (review F7). The tests
    replace this function: they never read the real file."""
    from flopshot.ui.preferences import settings_store

    return settings_store()


def rotations_of(args: argparse.Namespace) -> dict[str, int]:
    """The rotation of each camera: the option, else the stored value of the capture app,
    else 0. A store that cannot be read gives 0 (with a warning in the log)."""
    from flopshot.cameras.rotation import load_rotation

    out: dict[str, int] = {}
    store: Any = None
    for c in ("a", "b"):
        given = getattr(args, f"rotation_{c}", None)
        if given is not None:
            out[c] = int(given)
            continue
        if store is None:
            try:
                store = rotation_store()
            except Exception as exc:
                print(f"WARNING the stored camera rotation cannot be read: {exc}", flush=True)
                store = False
        out[c] = load_rotation(store or None, c)
    return out


def backend_of(args: argparse.Namespace) -> str:
    """The camera backend: the option, else the stored value of the capture app, else auto."""
    from flopshot.cameras.backend import DEFAULT_BACKEND, load_backend

    given = getattr(args, "camera_backend", None)
    if given is not None:
        return str(given)
    try:
        return load_backend(rotation_store())
    except Exception as exc:
        print(f"WARNING the stored camera backend cannot be read: {exc}", flush=True)
        return DEFAULT_BACKEND


def _cameras_real(args: argparse.Namespace) -> dict[str, Any]:
    if args.no_cameras:
        return {}
    from flopshot.cameras.assignment import CameraSelection, make_locators
    from flopshot.cameras.backend import make_layers
    from flopshot.core.app import CameraSetup

    locators = make_locators(CameraSelection(args.camera_a, args.camera_b))
    mode = getattr(args, "camera_mode", "stream")
    focus = getattr(args, "camera_stream_focus", None)
    rotations = rotations_of(args)
    for c in ("a", "b"):
        print(f"camera {c.upper()}: rotation {rotations[c]} degrees", flush=True)
    notes: list[str] = []
    layers = make_layers(
        locators,
        mode,
        backend=backend_of(args),
        stream_focus=focus,
        rotations=rotations,
        tell=notes.append,
    )
    return {c: CameraSetup(layers[c], mode, note="".join(notes)) for c in ("a", "b")}


def main(argv: list[str] | None = None, keys: Any = None) -> int:
    # First: the OpenCV environment, before anything imports cv2 (camera probe, issue #26).
    environment_ok = prepare_environment()
    parser = build_parser()
    args = parser.parse_args(argv)
    from flopshot.buildinfo import start_commit_search

    start_commit_search()  # the commit of the start, not of the first session
    if args.play is not None and not args.sim:
        parser.error(PLAY_SIM_ONLY)  # never a played session to a real controller
    if args.every is not None and args.every <= 0:
        parser.error("--every must be more than 0")
    if args.play is not None and args.continue_folder is not None:
        parser.error("--play needs a new session: not with --continue")
    if args.speed <= 0:
        parser.error("--speed must be more than 0")
    if args.tcp is not None:  # an empty text is refused by the rule
        from flopshot.link.transport import parse_host_port

        try:
            parse_host_port(args.tcp)
        except ValueError as exc:
            parser.error(f"--tcp: {exc}")
    if args.opengolfsim_send_played and not args.opengolfsim:
        parser.error(SEND_PLAYED_ALONE_TEXT)
    if args.opengolfsim:
        # Standard library only (flopshot.output imports its modules lazily): no cv2 here.
        from flopshot.output.opengolfsim import validate_endpoint

        try:
            validate_endpoint(args.opengolfsim_host, args.opengolfsim_port)
        except ValueError as exc:
            parser.error(f"--opengolfsim-host/--opengolfsim-port: {exc}")
    if not environment_ok:
        print(OPENCV_LATE_TEXT, flush=True)

    from flopshot.core import commands as cmd
    from flopshot.core.app import CaptureApp, SessionParams
    from flopshot.link.transport import SerialTransport, TcpTransport
    from flopshot.runner.keys import KeyReader
    from flopshot.storage.session import SessionInUseError

    sim = None
    player = None
    truth_writer = None
    if args.play is not None:
        from flopshot.runner.play import PlayError, TruthWriter, load_player

        try:
            player = load_player(
                args.play,
                every_s=args.every,
                speed=args.speed,
                progress=lambda text: print(f"play    {text}", flush=True),
            )
        except PlayError as exc:
            print(f"ERROR   The session cannot be played: {exc}", flush=True)
            return 1
        truth_writer = TruthWriter(player)
        print(
            f"Play: {player.count} records of the synthetic session {player.source.name}.",
            flush=True,
        )
        played_text = played_output_text(args)
        if played_text is not None:
            print(played_text, flush=True)
    if args.sim:
        from flopshot.runner.simulate import make_sim_setup

        sim = make_sim_setup(seed=args.seed, player=player)
        transport: Any = TcpTransport("127.0.0.1", sim.server.port)
    elif args.tcp is not None:
        transport = TcpTransport(*parse_host_port(args.tcp))
    else:
        transport = SerialTransport(args.port)
    from flopshot.cameras.backend import CameraBackendError

    try:
        cameras: dict[str, Any] = _cameras_real(args) if sim is None else sim.cameras
    except CameraBackendError as exc:
        print(f"ERROR   {exc}", flush=True)
        return 1

    params = SessionParams(
        args.name,
        args.data_root,
        players=[args.player] if args.player else [],
        club=args.club,
        ball=args.ball,
        player=args.player,
        continue_folder=args.continue_folder,
        mode="opengolfsim" if args.opengolfsim else None,  # the output needs this mode
        # As the kept settings of the unit: this tool has no switch and shows no learned value.
        learn_offset=False,
    )
    # The listener runs in the core thread: it only puts the event in the queue.
    events = EventQueue()
    listeners: list[Any] = [events.put]
    completed: list[int] = []  # shot records that the core completed (play: the end)
    if player is not None and truth_writer is not None:
        from flopshot.core import outputs as out
        from flopshot.runner.play import played_params

        params = played_params(params, player)

        def count_shot(event: Any) -> None:
            if isinstance(event, out.RecordCompleted) and event.kind == "shot":
                completed.append(event.number)

        listeners += [truth_writer, count_shot]
    app = CaptureApp(
        params,
        transport,
        cameras,
        listeners=listeners,
        opengolfsim=opengolfsim_config(args),
        live_analysis=args.live_analysis,
    )
    if truth_writer is not None:
        truth_writer.bind(app)
    try:
        app.start()
    except SessionInUseError:
        print_queued(events)
        print(IN_USE_TEXT, flush=True)
        if sim is not None:
            sim.close()
        return 1
    except Exception as exc:
        print_queued(events)
        print(f"ERROR   The session did not start: {type(exc).__name__}: {exc}", flush=True)
        if sim is not None:
            sim.close()
        return 1
    assert app.session is not None
    print(f"Session folder: {app.session.folder}", flush=True)
    print(NO_ARM_TEXT, flush=True)
    print(KEYS_TEXT, flush=True)
    reader = keys if keys is not None else KeyReader()
    start = time.monotonic()
    every = args.every if args.every is not None else DEFAULT_EVERY_S
    next_trig = start + every if sim is not None and player is None else None
    done_at: float | None = None
    actions = {
        "m": cmd.MissedShot,
        "f": lambda: cmd.ToggleReport("false_trigger"),
        "b": lambda: cmd.ToggleReport("bad_capture"),
        "u": cmd.UndoLabel,
    }
    info = None
    try:
        while True:
            print_queued(events)
            key = reader.get(0.1)
            if key == "q" or (key == "\x04" and args.seconds is None):
                break
            if key in actions:
                app.command(actions[key]())
            now = time.monotonic()
            if args.seconds is not None and now - start >= args.seconds:
                break
            if sim is not None and player is not None:
                sim.server.controller.test_ready()  # simulator only: see sim/controller.py
                if player.done.is_set() and done_at is None:
                    done_at = now
                if done_at is not None and (
                    len(completed) >= player.sent or now - done_at > PLAY_END_WAIT_S
                ):
                    print_queued(events)
                    print(PLAY_END_TEXT.format(n=player.sent), flush=True)
                    break
            if sim is not None and next_trig is not None and now >= next_trig:
                next_trig = now + every
                sim.server.controller.test_ready()  # simulator only: see sim/controller.py
                app.command(cmd.ManualTrigger())
    except KeyboardInterrupt:
        print("Ctrl+C: the session ends.", flush=True)
    finally:
        with sigint_ignored(lambda: print(ENDING_TEXT, flush=True)):
            print(ENDING_TEXT, flush=True)
            info = app.end()
            print_queued(events)
            if sim is not None:
                sim.close()
    if info is not None:
        print(f"Counts: {info.counts.to_json()}", flush=True)
    if info is None or app.end_errors:
        for text in app.end_errors:
            print(f"ERROR   {text}", flush=True)
        return 1
    return 0


class sigint_ignored:  # noqa: N801 (a context manager used as a statement)
    """During the session end, Ctrl+C only prints a text: a second Ctrl+C must not leave the
    session without its end (review core-runtime 4)."""

    def __init__(self, on_sigint: Callable[[], None]) -> None:
        self._on_sigint = on_sigint
        self._old: Any = None
        self._set = False

    def __enter__(self) -> None:
        try:
            self._old = signal.signal(signal.SIGINT, lambda signum, frame: self._on_sigint())
            self._set = True
        except ValueError:  # not the main thread: no signal handler possible
            self._set = False

    def __exit__(self, *exc: object) -> None:
        if self._set:
            signal.signal(signal.SIGINT, self._old)


if __name__ == "__main__":
    sys.exit(main())
