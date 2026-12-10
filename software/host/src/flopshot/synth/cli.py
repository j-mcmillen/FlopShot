"""The command ``flopshot-synth``: write synthetic sessions (task V2-T2, issue #70).

    flopshot-synth session <data root> --seed 7 --shots 5 --distance 0.6

writes one new session folder in ``<data root>`` with full-swing shots of random shot data
(from the seed). The fixed shot sets of the benchmark are task V2-T4: they use the Python API
of ``flopshot.synth.session``. ``full_swing_session`` gives the ``SessionSpec`` of this command.

The same arguments give the same bytes in each file (no wall clock: ``--start`` gives the start
time of the session).
"""

from __future__ import annotations

import argparse
import math
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from flopshot.synth.camera import CameraModel, stereo_rig
from flopshot.synth.constants import (
    DISTANCE_MAX_M,
    DISTANCE_MIN_M,
    FOCAL_NOMINAL_PX,
    IMAGE_HEIGHT_PX,
    IMAGE_WIDTH_PX,
)
from flopshot.synth.flash import pattern_around_launch
from flopshot.synth.flight import ShotSpec
from flopshot.synth.geometry import place_unit
from flopshot.synth.session import (
    DEFAULT_CONTROLLER_START_US,
    DEFAULT_START_UTC,
    RecordSpec,
    SessionSpec,
    SynthRecord,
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
    if not 0.0 < scale <= 1.0:
        raise ValueError("the scale must be more than 0 and 1 or less")
    w = max(16, round(IMAGE_WIDTH_PX * scale))
    h = max(10, round(IMAGE_HEIGHT_PX * scale))
    f = FOCAL_NOMINAL_PX * w / IMAGE_WIDTH_PX
    return CameraModel(
        fx_px=f, fy_px=f, cx_px=(w - 1) / 2, cy_px=(h - 1) / 2, width_px=w, height_px=h
    )


def full_swing_session(
    *,
    seed: int,
    shots: int,
    distance_m: float = 0.6,
    height_m: float = 0.10,
    baseline_m: float = 0.10,
    clubs: Sequence[str] = ("DR", "7i", "PW"),
    flashes_before: int = 1,
    flashes_after: int = 2,
    interval_s: float = 15.0,
    name: str = "synthetic",
    start_utc: datetime = DEFAULT_START_UTC,
    scale: float = 1.0,
    noise: bool = True,
    player: str | None = "Synthetic",
) -> SessionSpec:
    """The ``SessionSpec`` of ``flopshot-synth session``: ``shots`` full swings with random
    shot data from ``seed``, the clubs in turn, one shot each ``interval_s``."""
    if shots < 1:
        raise ValueError("give 1 shot or more")
    if interval_s < 2.0:
        raise ValueError("the interval between two shots must be 2 s or more")
    unknown = [c for c in clubs if c not in CLUBS]
    if not clubs or unknown:
        raise ValueError(f"the clubs must be some of {', '.join(CLUBS)}")
    rng = np.random.default_rng([int(seed) & 0xFFFFFFFF, 100])
    items = []
    for k in range(shots):
        club = CLUBS[clubs[k % len(clubs)]]
        launch = DEFAULT_CONTROLLER_START_US + round((FIRST_SHOT_AFTER_S + k * interval_s) * 1e6)
        shot = random_full_swing(rng, club, float(launch))
        pattern = pattern_around_launch(shot.launch_us, before=flashes_before, after=flashes_after)
        items.append(RecordSpec(shot, pattern, noise=noise, club=club.club, player=player))
    return SessionSpec(
        rig=stereo_rig(baseline_m, camera=scaled_camera(scale)),
        geometry=place_unit(distance_m, height_m=height_m),
        items=tuple(items),
        seed=seed,
        name=name,
        start_utc=start_utc,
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
    s.add_argument("--baseline", type=float, default=0.10, help="camera A to camera B, m (0.10)")
    s.add_argument(
        "--clubs", default="DR,7i,PW", help="the clubs in turn, from DR, 7i, PW (DR,7i,PW)"
    )
    s.add_argument("--flashes-before", type=int, default=1, help="flashes before the launch (1)")
    s.add_argument("--flashes-after", type=int, default=2, help="flashes after the launch (2)")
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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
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
            interval_s=args.interval,
            name=args.name,
            start_utc=args.start,
            scale=args.scale,
            noise=not args.no_noise,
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
        session = write_session(spec, args.data_root, on_record=progress)
    except (OSError, ValueError) as exc:
        print(f"flopshot-synth: the session was not written: {exc}", file=sys.stderr)
        return 1
    print(f"Synthetic session: {session.folder}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
