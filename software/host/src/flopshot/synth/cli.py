"""The command ``flopshot-synth``: write synthetic sessions (task V2-T2, issue #70).

    flopshot-synth session <data root> --seed 7 --shots 5 --distance 0.6

writes one new session folder in ``<data root>`` with full-swing shots of random shot data
(from the seed). The options ``--club-head``, ``--player``, ``--player-sway``,
``--marked-ball``, ``--background`` and ``--glare`` add the objects of task V2-T3
(``flopshot.synth.objects``) to each record. ``--marked-ball`` takes a kind of the first values
(``dots``, ``line``, ``logo``) or a candidate pattern of issue #102 (``a1``, ``lines-3``, ...:
``flopshot.synth.objects.marked.candidate_names``). ``full_swing_session`` gives the
``SessionSpec`` of this command.

    flopshot-synth sets <output folder> [--set NAME] [--size full|ci] ...

makes the fixed shot sets of the benchmark (task V2-T4, ``flopshot.synth.sets.cli``).

The same arguments give the same bytes in each file (no wall clock: ``--start`` gives the start
time of the session).
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from collections.abc import Sequence
from concurrent.futures import BrokenExecutor
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from flopshot.storage.model import SessionNotes
from flopshot.synth.camera import CameraModel, StereoRig, scaled_image_size, stereo_rig
from flopshot.synth.constants import (
    DISTANCE_MAX_M,
    DISTANCE_MIN_M,
    FLASH_PERIOD_MAX_US,
    FLASH_PERIOD_MIN_US,
    FOCAL_NOMINAL_PX,
    IMAGE_WIDTH_PX,
)
from flopshot.synth.flash import pattern_around_launch
from flopshot.synth.flight import ShotSpec
from flopshot.synth.geometry import SessionGeometry, place_unit
from flopshot.synth.measured import MEASURED_SOURCE, measured_unit
from flopshot.synth.objects import (
    BackgroundOptions,
    BallPattern,
    ClubOptions,
    PlayerOptions,
    SceneOptions,
    record_spec,
)
from flopshot.synth.objects.marked import candidate_names, candidate_pattern
from flopshot.synth.parallel import check_workers, default_workers
from flopshot.synth.session import (
    DEFAULT_CONTROLLER_START_US,
    DEFAULT_START_UTC,
    SessionSpec,
    SynthRecord,
    default_notes,
    write_session,
)


@dataclass(frozen=True, slots=True)
class ClubRange:
    """The ranges of the random shot data of one club (full swings, first values)."""

    club: str
    ball_speed_mps: tuple[float, float]
    vla_deg: tuple[float, float]
    spin_rate_rpm: tuple[float, float]
    smash: tuple[float, float]


#: First values for an amateur player. Not measured: only for images with plausible data.
CLUBS: dict[str, ClubRange] = {
    "DR": ClubRange("DR", (60.0, 72.0), (9.0, 15.0), (2000.0, 3200.0), (1.42, 1.49)),
    "7i": ClubRange("7i", (44.0, 54.0), (15.0, 21.0), (5500.0, 7500.0), (1.30, 1.36)),
    "PW": ClubRange("PW", (36.0, 45.0), (22.0, 28.0), (7500.0, 9500.0), (1.20, 1.27)),
}
#: The camera units of ``flopshot-synth session --unit``: ``nominal`` (the rig of the model,
#: vision-frames.md section 14), ``study`` (the arrangement of the shot set profile ``study``
#: with the nominal lens), ``measured`` (the measured unit of the owner,
#: ``flopshot.synth.measured``: the real lenses with their distortion).
UNITS = ("nominal", "study", "measured")
#: The kinds of the first values that ``--marked-ball`` accepts by their kind name.
FIRST_PATTERN_KINDS = ("dots", "line", "logo")
#: The values of ``--marked-ball``: the kinds of the first values and the candidates of #102.
MARKED_BALL_CHOICES = FIRST_PATTERN_KINDS + candidate_names()
HLA_RANGE_DEG = (-4.0, 4.0)
SPIN_AXIS_RANGE_DEG = (-12.0, 12.0)
#: The first shot comes this time after the start of the session; then one shot each
#: ``interval_s``.
FIRST_SHOT_AFTER_S = 20.0


def random_full_swing(rng: np.random.Generator, club: ClubRange, launch_us: float) -> ShotSpec:
    """A full swing with random shot data in the ranges of ``club``."""

    def u(lo_hi: tuple[float, float]) -> float:
        return float(rng.uniform(*lo_hi))

    ball = u(club.ball_speed_mps)
    return ShotSpec(
        ball_speed_mps=ball,
        vla_deg=u(club.vla_deg),
        hla_deg=u(HLA_RANGE_DEG),
        launch_us=float(launch_us),
        spin_rate_rpm=u(club.spin_rate_rpm),
        spin_axis_deg=u(SPIN_AXIS_RANGE_DEG),
        club_speed_mps=ball / u(club.smash),
    )


def scaled_camera(scale: float) -> CameraModel:
    """The nominal lens and image size multiplied by ``scale`` (a small image for a quick
    run; the view of the camera does not change)."""
    w, h = scaled_image_size(scale)
    f = FOCAL_NOMINAL_PX * w / IMAGE_WIDTH_PX
    return CameraModel(
        fx_px=f, fy_px=f, cx_px=(w - 1) / 2, cy_px=(h - 1) / 2, width_px=w, height_px=h
    )


def session_unit(
    unit: str,
    distance_m: float,
    *,
    scale: float = 1.0,
    height_m: float = 0.10,
    baseline_m: float | None = None,
) -> tuple[StereoRig, SessionGeometry]:
    """The rig and the session geometry of a camera unit of ``UNITS``.

    - ``nominal``: the nominal lens, camera B parallel to camera A at ``baseline_m`` (None:
      0.10 m), the unit placed with ``place_unit``.
    - ``study``: the nominal lens in the arrangement of the profile ``study`` of the shot sets
      (``flopshot.synth.sets.profiles.unit``) at ``height_m``. Only the rig and the
      placement: the flash pattern of the profile is not used (``full_swing_session`` uses
      its own flash arguments for each unit).
    - ``measured``: the measured unit of the owner (``flopshot.synth.measured.measured_unit``).

    ``baseline_m`` is only for ``nominal``: the other units have their own baseline.
    """
    if unit == "nominal":
        rig = stereo_rig(0.10 if baseline_m is None else baseline_m, camera=scaled_camera(scale))
        return rig, place_unit(distance_m, height_m=height_m)
    if unit not in UNITS:
        raise ValueError(f"the unit must be one of {', '.join(UNITS)}")
    if baseline_m is not None:
        raise ValueError(f"the unit {unit} has its own baseline: do not give a baseline")
    if unit == "measured":
        return measured_unit(distance_m, scale=scale, height_m=height_m)
    # Here: the sets import this module.
    from flopshot.synth.sets.profiles import PROFILES
    from flopshot.synth.sets.profiles import unit as profile_unit

    return profile_unit(replace(PROFILES["study"], height_m=height_m), distance_m, scale)


def unit_notes(unit: str, distance_m: float, seed: int) -> SessionNotes | None:
    """``notes`` of session.json for a camera unit of ``UNITS``: the default notes of a
    synthetic session (``default_notes``) with the name of the unit in ``setup`` and in
    ``text``. For ``measured`` also the source of the values (``MEASURED_SOURCE``) in ``text``.
    ``nominal`` gives None: the default notes, as before the option ``--unit``."""
    if unit == "nominal":
        return None
    if unit not in UNITS:
        raise ValueError(f"the unit must be one of {', '.join(UNITS)}")
    notes = default_notes(distance_m, seed)
    text = f"{notes.text}. Camera unit {unit}"
    if unit == "measured":
        text += f" (source: {MEASURED_SOURCE})"
    else:
        text += " (the nominal lens in the arrangement of the shot set profile study)"
    return replace(notes, setup=f"{notes.setup}, camera unit {unit}", text=text)


def full_swing_session(
    *,
    seed: int,
    shots: int,
    distance_m: float = 0.6,
    height_m: float = 0.10,
    baseline_m: float | None = None,
    clubs: Sequence[str] = ("DR", "7i", "PW"),
    flashes_before: int = 2,
    flashes_after: int = 6,
    flash_period_us: int = 1750,
    interval_s: float = 15.0,
    name: str = "synthetic",
    start_utc: datetime = DEFAULT_START_UTC,
    scale: float = 1.0,
    noise: bool = True,
    player: str | None = "Synthetic",
    objects: SceneOptions | None = None,
    unit: str = "nominal",
) -> SessionSpec:
    """The ``SessionSpec`` of ``flopshot-synth session``: ``shots`` full swings with random
    shot data from ``seed``, the clubs in turn, one shot each ``interval_s``. ``objects``:
    the objects of task V2-T3 in each record (None: none). ``unit``: the camera unit
    (``session_unit``; ``baseline_m`` only for ``nominal``, None: 0.10 m). The shot data
    do not depend on the unit: the same seed gives the same shots for each unit."""
    if shots < 1:
        raise ValueError("give 1 shot or more")
    if interval_s < 2.0:
        raise ValueError("the interval between two shots must be 2 s or more")
    unknown = [c for c in clubs if c not in CLUBS]
    if not clubs or unknown:
        raise ValueError(f"the clubs must be some of {', '.join(CLUBS)}")
    rng = np.random.default_rng([int(seed) & 0xFFFFFFFF, 100])
    rig, geometry = session_unit(
        unit, distance_m, scale=scale, height_m=height_m, baseline_m=baseline_m
    )
    options = objects or SceneOptions()
    items = []
    for k in range(shots):
        club = CLUBS[clubs[k % len(clubs)]]
        launch = DEFAULT_CONTROLLER_START_US + round((FIRST_SHOT_AFTER_S + k * interval_s) * 1e6)
        shot = random_full_swing(rng, club, float(launch))
        pattern = pattern_around_launch(
            shot.launch_us, before=flashes_before, after=flashes_after, period_us=flash_period_us
        )
        items.append(
            record_spec(
                shot,
                pattern,
                options,
                rig=rig,
                geometry=geometry,
                noise=noise,
                club=club.club,
                player=player,
            )
        )
    return SessionSpec(
        rig=rig,
        geometry=geometry,
        items=tuple(items),
        seed=seed,
        name=name,
        start_utc=start_utc,
        notes=unit_notes(unit, geometry.distance_m, seed),
    )


def _utc(text: str) -> datetime:
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an ISO 8601 time: {text}") from exc
    if dt.tzinfo is None:
        raise argparse.ArgumentTypeError("give the time with a time zone, for example ...Z")
    return dt.astimezone(UTC)


def _distance(text: str) -> float:
    value = float(text)
    if not math.isfinite(value) or not DISTANCE_MIN_M <= value <= DISTANCE_MAX_M:
        raise argparse.ArgumentTypeError(
            f"the distance must be {DISTANCE_MIN_M} m to {DISTANCE_MAX_M} m"
        )
    return value


def _flash_period(text: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a whole number of microseconds: {text}") from exc
    if not FLASH_PERIOD_MIN_US <= value <= FLASH_PERIOD_MAX_US:
        raise argparse.ArgumentTypeError(
            f"the time between two flashes must be {FLASH_PERIOD_MIN_US} us to "
            f"{FLASH_PERIOD_MAX_US} us (the firmware range of flash_period_us)"
        )
    return value


def workers_arg(text: str) -> int:
    """The value of ``--workers``: a whole number, 1 or more, or ``auto``
    (``flopshot.synth.parallel.default_workers``)."""
    if text.strip().lower() == "auto":
        return default_workers()
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a number of workers: {text}") from exc
    try:
        return check_workers(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


#: The message when a render worker ends without a result (``BrokenExecutor``).
BROKEN_WORKER = "a render worker stopped without a result (for example: no memory)"

#: The environment variable that gives the default of ``--workers``.
WORKERS_ENV = "FLOPSHOT_SYNTH_WORKERS"

WORKERS_HELP = (
    "the number of processes that render the images: a number, or auto (the processor cores "
    "less one, at most 4); at most 32. The images are the same for each number (1: one process). "
    f"Default: auto, or the value of the environment variable {WORKERS_ENV}"
)


def workers_default() -> str:
    """The text of the default of ``--workers``: ``auto``, or the value of the
    environment variable ``FLOPSHOT_SYNTH_WORKERS`` (the tests set it to 1).
    argparse gives this text to ``workers_arg``, thus a bad value is a usage
    error of the command."""
    return os.environ.get(WORKERS_ENV, "").strip() or "auto"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="flopshot-synth",
        description="Write synthetic sessions: images of shots with known shot data, in the "
        "shot record format, with truth.json in each record.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser(
        "session",
        help="write one session of full swings with random shot data",
        description="Write one new session folder of full swings with random shot data into "
        "the data root. The same arguments give the same files.",
    )
    s.add_argument("data_root", type=Path, help="the folder of the new session folder")
    s.add_argument("--seed", type=int, default=0, help="the seed of all random values (0)")
    s.add_argument("--shots", type=int, default=5, help="the number of shots (5)")
    s.add_argument(
        "--distance",
        type=_distance,
        default=0.6,
        help="the distance from camera A to the ball, 0.5 m to 0.7 m (0.6)",
    )
    s.add_argument("--height", type=float, default=0.10, help="camera A above the mat, m (0.10)")
    s.add_argument(
        "--unit",
        choices=UNITS,
        default="nominal",
        help="the cameras: nominal (the rig of the model), study (the cameras and the "
        "placement of the profile study, nominal lens; the flashes still come from the flash "
        "options of this command) or measured (the measured unit of the owner: the real "
        "lenses with their distortion, first values). The notes of session.json tell a unit "
        "other than nominal (nominal)",
    )
    s.add_argument(
        "--baseline",
        type=float,
        default=None,
        help="camera A to camera B, m, only for --unit nominal (0.10)",
    )
    s.add_argument(
        "--clubs", default="DR,7i,PW", help="the clubs in turn, from DR, 7i, PW (DR,7i,PW)"
    )
    s.add_argument("--flashes-before", type=int, default=2, help="flashes before the launch (2)")
    s.add_argument("--flashes-after", type=int, default=6, help="flashes after the launch (6)")
    s.add_argument(
        "--flash-period",
        type=_flash_period,
        default=1750,
        help="time between two flashes, 401 us to 100000 us (1750)",
    )
    s.add_argument("--interval", type=float, default=15.0, help="seconds between shots (15)")
    s.add_argument("--name", default="synthetic", help="the session name (synthetic)")
    s.add_argument(
        "--start",
        type=_utc,
        default=DEFAULT_START_UTC,
        help="the start of the session, ISO 8601 UTC (2026-12-20T19:30:05Z)",
    )
    s.add_argument(
        "--scale",
        type=float,
        default=1.0,
        help="image size factor, more than 0 to 1, for a quick run (1: 1280 x 800)",
    )
    s.add_argument("--no-noise", action="store_true", help="frames without sensor noise")
    s.add_argument("--workers", type=workers_arg, default=workers_default(), help=WORKERS_HELP)
    o = s.add_argument_group("objects in each record (task V2-T3; all off by default)")
    o.add_argument(
        "--club-head", action="store_true", help="the club head and the shaft (shape from the club)"
    )
    o.add_argument("--player", action="store_true", help="the legs and the shoes of the player")
    o.add_argument(
        "--player-sway",
        type=float,
        default=0.0,
        metavar="MM",
        help="a slow movement of the legs along the target line, amplitude in mm (0)",
    )
    o.add_argument(
        "--marked-ball",
        choices=MARKED_BALL_CHOICES,
        default=None,
        metavar="PATTERN",
        help="a ball with a pattern that turns with the spin: " + ", ".join(MARKED_BALL_CHOICES),
    )
    o.add_argument(
        "--background",
        action="store_true",
        help="a wall, edges and round bright objects on the far side of the mat",
    )
    o.add_argument(
        "--glare", action="store_true", help="glare patches on the wall (with --background)"
    )
    from flopshot.synth.sets.cli import add_parser  # here: the sets import this module

    add_parser(sub)
    return parser


def marked_ball_pattern(name: str) -> BallPattern:
    """The pattern of a value of ``--marked-ball``: a kind of the first values with its
    default size, or a candidate pattern of issue #102."""
    if name in FIRST_PATTERN_KINDS:
        return BallPattern(name)  # type: ignore[arg-type]
    return candidate_pattern(name)


def scene_options(args: argparse.Namespace) -> SceneOptions:
    """The objects of the command line options."""
    if args.glare and not args.background:
        raise ValueError("--glare needs --background")
    if args.player_sway and not args.player:
        raise ValueError("--player-sway needs --player")
    if not math.isfinite(args.player_sway) or not 0.0 <= args.player_sway <= 100.0:
        raise ValueError("--player-sway must be 0 mm to 100 mm")
    return SceneOptions(
        club=ClubOptions() if args.club_head else None,
        player=PlayerOptions(sway_m=args.player_sway / 1000.0) if args.player else None,
        marked_ball=marked_ball_pattern(args.marked_ball) if args.marked_ball else None,
        background=BackgroundOptions(glare=args.glare) if args.background else None,
    )


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "sets":
        from flopshot.synth.sets.cli import run

        return run(args)
    try:
        spec = full_swing_session(
            seed=args.seed,
            shots=args.shots,
            distance_m=args.distance,
            height_m=args.height,
            baseline_m=args.baseline,
            clubs=[c.strip() for c in args.clubs.split(",") if c.strip()],
            flashes_before=args.flashes_before,
            flashes_after=args.flashes_after,
            flash_period_us=args.flash_period,
            interval_s=args.interval,
            unit=args.unit,
            name=args.name,
            start_utc=args.start,
            scale=args.scale,
            noise=not args.no_noise,
            objects=scene_options(args),
        )
    except ValueError as exc:
        print(f"flopshot-synth: {exc}", file=sys.stderr)
        return 2

    def progress(rec: SynthRecord) -> None:
        shot = rec.truth_json["shot"]
        print(
            f"record {rec.number:04d}: {shot['ball_speed_mps']:.1f} m/s, "
            f"VLA {shot['vla_deg']:.1f} deg, HLA {shot['hla_deg']:.1f} deg, "
            f"spin {shot['spin_rate_rpm']:.0f} rpm, checks {rec.verdict}",
            flush=True,
        )

    try:
        session = write_session(spec, args.data_root, on_record=progress, workers=args.workers)
    except (OSError, ValueError) as exc:
        print(f"flopshot-synth: the session was not written: {exc}", file=sys.stderr)
        return 1
    except BrokenExecutor as exc:
        # A worker process ended without a result (for example no memory). The session stays
        # open (end_utc null), as after another error.
        print(
            f"flopshot-synth: the session was not written: {BROKEN_WORKER} "
            f"({exc or 'broken pool'})",
            file=sys.stderr,
        )
        return 1
    print(f"Synthetic session: {session.folder}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
