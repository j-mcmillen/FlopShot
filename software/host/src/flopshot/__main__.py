"""Start point of the FlopShot capture app: ``flopshot`` starts the window (milestone 4)."""

from __future__ import annotations

import argparse
import platform
import sys
import time
from pathlib import Path
from typing import Any

from flopshot import __version__, applog
from flopshot.buildinfo import git_commit

DEFAULT_EVERY_S = 15.0


def environment_report() -> str:
    """Text with the versions and the clock resolution. Use it in bug reports."""
    from flopshot import native
    from flopshot.cameras import capture_lib

    clock = time.get_clock_info("time")
    return "\n".join(
        [
            f"FlopShot capture app {__version__}",
            f"Commit {git_commit() or 'not known'}",
            f"Python {platform.python_version()} on {platform.platform()}",
            f"time.time(): {clock.implementation}, resolution {clock.resolution:.9f} s",
            f"Kernels of the analysis: {native.status().text}",
            f"Reader of the stream cameras: {capture_lib.library_state().text}",
        ]
    )


class _StoreCameraMode(argparse.Action):
    """``--camera-mode``. It also records that the option was given: a given option has
    priority over the stored connection, the default has not."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: Any,
        option_string: str | None = None,
    ) -> None:
        namespace.camera_mode = values
        namespace.camera_mode_given = True


def build_parser() -> argparse.ArgumentParser:
    from flopshot.cameras.backend import BACKENDS, OPTION_HELP

    p = argparse.ArgumentParser(
        prog="flopshot",
        description="FlopShot capture app. Without --sim, --port and --tcp, the connection page "
        "asks for the controller and the cameras. It shows the last selection.",
    )
    p.set_defaults(camera_mode_given=False)
    p.add_argument("--version", action="version", version=f"flopshot {__version__}")
    p.add_argument("--env", action="store_true", help="show the versions and the clock resolution")
    where = p.add_mutually_exclusive_group()
    where.add_argument(
        "--sim", action="store_true", help="simulated controller (not the firmware) and cameras"
    )
    where.add_argument("--port", help="serial port of the controller, e.g. COM5")
    where.add_argument("--tcp", metavar="HOST:PORT", help="a flopshot-sim on a TCP port")
    p.add_argument(
        "--every",
        type=float,
        help="--sim: a shot each S seconds while the simulated controller is armed (default "
        "15; with --play: the spacing of the session)",
    )
    p.add_argument(
        "--play",
        type=Path,
        metavar="SESSION",
        help="--sim only: the simulated controller plays the records of this synthetic "
        "session folder as live shots",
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
    p.add_argument("--camera-a", help="camera A: USB serial number or device path")
    p.add_argument("--camera-b", help="camera B: USB serial number or device path")
    p.add_argument("--no-cameras", action="store_true", help="do not open the cameras")
    p.add_argument(
        "--camera-mode",
        action=_StoreCameraMode,
        choices=("stream", "trigger"),
        default="stream",
        help="mode of the real cameras (default stream). stream: the cameras make frames all the "
        "time, and the session calibration operates. trigger: the controller triggers the cameras "
        "(they need the hardware trigger). The watch flashes of the tee watcher operate in the two "
        "modes",
    )
    p.add_argument("--camera-backend", choices=BACKENDS, help=OPTION_HELP)
    p.add_argument(
        "--camera-stream-focus",
        choices=("auto", "manual"),
        help="the flag of the UVC control Focus that gives the stream mode, only for a camera "
        "of a model that the app does not know (the camera probe measures it). A camera of a "
        "known model uses the table of camera models: another value is refused",
    )
    p.add_argument(
        "--opengolfsim",
        action="store_true",
        help="each new session starts in OpenGolfSim mode (you can change it), with the "
        "OpenGolfSim output on from the start (without the option: off until Connect in "
        "the OpenGolfSim tab of the settings window). It sends the live analysis result of "
        "each shot after the result is on the disk; the tab also sends a test shot",
    )
    p.add_argument(
        "--opengolfsim-host",
        help="--opengolfsim: OpenGolfSim host (default: the value of the OpenGolfSim tab, "
        "first 127.0.0.1)",
    )
    p.add_argument(
        "--opengolfsim-port",
        type=int,
        help="--opengolfsim: OpenGolfSim TCP port (default: the value of the OpenGolfSim tab, "
        "first 3111)",
    )
    p.add_argument(
        "--no-live-analysis",
        dest="live_analysis",
        action="store_false",
        help="no analysis of the shots during the session (default: each shot record that is "
        "written gets its analysis.json with the origin live, issue #90)",
    )
    p.add_argument(
        "--log-level",
        choices=applog.LEVELS,
        default=applog.DEFAULT_LEVEL,
        help="level of the log file and of the console lines (default info)",
    )
    p.add_argument(
        "--log-dir", type=Path, help="folder of the log (default %%USERPROFILE%%\\FlopShot\\logs)"
    )
    return p


def ignored_options(args: argparse.Namespace) -> list[str]:
    """Warnings for the options that the selected mode does not use."""
    out: list[str] = []
    if args.sim:
        unused = [
            name
            for name, given in (
                ("--no-cameras", args.no_cameras),
                ("--camera-a", args.camera_a is not None),
                ("--camera-b", args.camera_b is not None),
                ("--camera-mode", args.camera_mode != "stream"),
                ("--camera-backend", getattr(args, "camera_backend", None) is not None),
                ("--camera-stream-focus", getattr(args, "camera_stream_focus", None) is not None),
            )
            if given
        ]
        if unused:
            out.append(f"--sim uses the test cameras: {', '.join(unused)} is ignored.")
        if args.play is None and args.speed != 1.0:
            out.append("--speed is ignored without --play.")
    elif args.port is not None or args.tcp is not None:
        unused = [
            name
            for name, given in (
                ("--every", args.every is not None),
                ("--seed", args.seed is not None),
            )
            if given
        ]
        if unused:
            out.append(f"{', '.join(unused)} is ignored without --sim.")
    else:  # the connection page selects the controller later
        for condition, options in (
            (
                "is used only if you select the simulated controller",
                (("--every", args.every is not None), ("--seed", args.seed is not None)),
            ),
            (
                "is ignored if you select the simulated controller",
                (
                    ("--no-cameras", args.no_cameras),
                    ("--camera-a", args.camera_a is not None),
                    ("--camera-b", args.camera_b is not None),
                    ("--camera-mode", args.camera_mode_given),
                    ("--camera-backend", args.camera_backend is not None),
                    ("--camera-stream-focus", args.camera_stream_focus is not None),
                ),
            ),
            (
                "is ignored without --play",
                (("--speed", args.speed != 1.0),),
            ),
        ):
            unused = [name for name, given in options if given]
            if unused:
                out.append(f"{', '.join(unused)} {condition}.")
    if not getattr(args, "opengolfsim", False):
        unused = [
            name
            for name, given in (
                ("--opengolfsim-host", getattr(args, "opengolfsim_host", None) is not None),
                ("--opengolfsim-port", getattr(args, "opengolfsim_port", None) is not None),
            )
            if given
        ]
        if unused:
            out.append(f"{', '.join(unused)} is ignored without --opengolfsim.")
    return out


def main(argv: list[str] | None = None) -> int:
    # First: the OpenCV environment, before anything imports cv2 (camera probe, issue #26).
    from flopshot.cameras import prepare_environment

    environment_ok = prepare_environment()
    parser = build_parser()
    args = parser.parse_args(argv)
    from flopshot.buildinfo import start_commit_search

    start_commit_search()  # the commit of the start, not of the first session
    if args.env:
        print(environment_report())
        return 0
    if args.port is not None and not args.port.strip():
        parser.error("--port needs the name of a serial port, for example COM5")
    if args.play is not None and not args.sim:
        from flopshot.sim.play import PLAY_SIM_ONLY

        parser.error(PLAY_SIM_ONLY)  # never a played session to a real controller
    if args.every is not None and args.every <= 0:
        parser.error("--every must be more than 0")
    if args.speed <= 0:
        parser.error("--speed must be more than 0")
    if args.tcp is not None:  # an empty text is refused by the rule
        from flopshot.link.transport import parse_host_port

        try:
            parse_host_port(args.tcp)
        except ValueError as exc:
            parser.error(f"--tcp: {exc}")
    if args.opengolfsim:
        from flopshot.output.opengolfsim import DEFAULT_HOST, DEFAULT_PORT, validate_endpoint

        host = DEFAULT_HOST if args.opengolfsim_host is None else args.opengolfsim_host
        port = DEFAULT_PORT if args.opengolfsim_port is None else args.opengolfsim_port
        try:
            validate_endpoint(host, port)
        except ValueError as exc:
            parser.error(f"--opengolfsim-host/--opengolfsim-port: {exc}")
    for text in ignored_options(args):
        print(f"WARNING {text}", flush=True)
    if not environment_ok:
        print("WARNING OpenCV was loaded before the app set its environment.", flush=True)

    from flopshot.ui.app import AppOptions, run_app

    options = AppOptions(
        sim=args.sim,
        port=args.port,
        tcp=args.tcp,
        camera_a=args.camera_a,
        camera_b=args.camera_b,
        no_cameras=args.no_cameras,
        data_root=args.data_root,
        every=DEFAULT_EVERY_S if args.every is None else args.every,
        seed=args.seed,
        camera_mode=args.camera_mode,
        camera_mode_given=args.camera_mode_given,
        camera_backend=args.camera_backend,
        camera_stream_focus=args.camera_stream_focus,
        play=args.play,
        play_every=args.every,
        speed=args.speed,
        opengolfsim=args.opengolfsim,
        opengolfsim_host=args.opengolfsim_host,
        opengolfsim_port=args.opengolfsim_port,
        live_analysis=args.live_analysis,
        log_level=args.log_level,
        log_dir=args.log_dir,
    )
    from flopshot.sim.play import PlayError

    try:
        return run_app(options)
    except PlayError as exc:
        print(f"ERROR   The session cannot be played: {exc}", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
