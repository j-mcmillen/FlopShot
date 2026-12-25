"""The command ``flopshot-radar-bench``: the test bench of the radar club detectors (issue #413).

    flopshot-radar-bench detectors
    flopshot-radar-bench replay <set | file.npy | record folder | session folder> [--out <folder>]
    flopshot-radar-bench report <set> [--detector v0] [--out <folder>]

``software/docs/radar-detector-bench.md`` is the specification. The commands compile the C code of
the detectors on the computer. They need no board, open no port and read no ``truth.json``.

Exit status: 0 normal, 2 a bad argument, 3 an input that cannot be read, no C compiler, or an
error of the C code.
"""

from __future__ import annotations

import argparse
import math
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.radarbench import generate, replay_grid, report
from flopshot.radarbench.format import FS_HZ, BenchSetError, read_set
from flopshot.radarbench.replay import (
    ParameterError,
    Replayer,
    ReplayError,
    Run,
    RunResult,
    block_phases,
)
from flopshot.radarbench.replay_inputs import InputError, ReplayInput, load
from flopshot.radarbench.report_markdown import markdown

#: The blocks in ``blocks.csv``: from this time before the reference time to this time after it.
WINDOW_MS = (100.0, 50.0)

DETECTION_COLUMNS = (
    "input", "detector", "params", "phase", "detection", "block", "time_us", "before_reference_ms",
)  # fmt: skip
BLOCK_COLUMNS = (
    "input", "detector", "params", "phase", "block", "end_us", "before_reference_ms", "blanked",
    "detected", "value", "freq_hz", "aux",
)  # fmt: skip


def _say(text: str) -> None:
    print(text, file=sys.stderr)


def _add_grid(parser: argparse.ArgumentParser, phases: int, default: str) -> None:
    parser.add_argument(
        "--detector",
        action="append",
        metavar="NAME",
        help="a detector (give the option again for more); default: all detectors of the C code",
    )
    parser.add_argument(
        "--threshold",
        action="append",
        default=[],
        metavar="[DET:]V1,V2",
        help=f"thresholds; default: {default}",
    )
    parser.add_argument(
        "--blocks",
        action="append",
        default=[],
        metavar="[DET:]N1,N2",
        help=f"numbers of consecutive blocks; default: {default}",
    )
    parser.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="[DET:]NAME=V1,V2",
        help="values of an extra parameter; default: the default of the detector",
    )
    parser.add_argument(
        "--phases",
        type=int,
        default=phases,
        metavar="N",
        help="the number of block phases, with equal distances in one block (default: %(default)s)",
    )


def _grid(args: argparse.Namespace, replayer: Replayer, default_grid: bool) -> dict[str, Any]:
    names = dict.fromkeys(args.detector or [d.name for d in replayer.detectors])
    options = replay_grid.GridOptions(args.threshold, args.blocks, args.param)
    detectors = [replayer.detector(name) for name in names]
    return replay_grid.points(detectors, options, default_grid=default_grid)


# ---------------------------------------------------------------- detectors


def _detectors_arguments(parser: argparse.ArgumentParser) -> None:
    del parser


def _detectors(args: argparse.Namespace) -> int:
    del args
    for d in Replayer().detectors:
        print(f"{d.name}: threshold {d.threshold:g}, blocks {d.blocks}, state {d.state_size} bytes")
        print(f"  warm-up: {d.warmup_blocks} blocks after a reset with no detection")
        if d.aux_name:
            print(f"  aux: {d.aux_name}")
        for x in d.extra:
            unit = f" {x.unit}" if x.unit else ""
            print(f"  {x.name}: {x.default:g}{unit} ({x.min:g} to {x.max:g}): {x.help}")
    return 0


# ---------------------------------------------------------------- replay


def _replay_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "input", type=Path, help="a set, a .npy file, a record folder or a session folder"
    )
    _add_grid(parser, 1, "the default of the detector")
    parser.add_argument(
        "--window-ms",
        type=float,
        nargs=2,
        default=WINDOW_MS,
        metavar=("BEFORE", "AFTER"),
        help="the blocks in blocks.csv, relative to the reference time (default: 100 50)",
    )
    parser.add_argument(
        "--out", type=Path, help="write detections.csv, blocks.csv and replay.json in this folder"
    )


def _before(item: ReplayInput, time_us: float) -> float | None:
    if item.reference_us is None:
        return None
    return round((item.reference_us - time_us) / 1000.0, 4)


def _too_short(item: ReplayInput, runs: Sequence[Run], block_frames: int) -> list[str]:
    """A message for each detector that cannot detect before the reference time, because the data
    starts too late: the warm-up of the detector and ``blocks`` blocks do not fit before it."""
    if item.reference_us is None:
        return []
    have_ms = (item.reference_us - item.first_us) / 1000.0
    need: dict[tuple[str, int], list[tuple[float, Run]]] = {}
    for r in runs:
        count = r.detector.warmup_blocks + r.params.blocks
        ms = (r.phase + count * block_frames) * 1000.0 / FS_HZ
        need.setdefault((r.detector.name, r.params.blocks), []).append((ms, r))
    out = []
    for (name, blocks), pairs in need.items():
        phases = sorted({r.phase for ms, r in pairs if have_ms < ms})
        if not phases:
            continue
        ms, first = min(((ms, r) for ms, r in pairs if have_ms < ms), key=lambda p: p[0])
        where = ""
        if len(phases) < len({r.phase for _, r in pairs}):
            where = f" at the block phases {', '.join(map(str, phases))}"
        out.append(
            f"{item.name}: {name} cannot detect before the reference time ({item.reference}) in "
            f"this data{where}: it needs {ms:.1f} ms of data before that time (a warm-up of "
            f"{first.detector.warmup_blocks} blocks, then {blocks} blocks, at block phase "
            f"{first.phase}), and the data has {have_ms:.1f} ms"
        )
    return out


def _line(item: ReplayInput, r: RunResult) -> str:
    head = f"{item.name}: {r.run.detector.name} ({r.run.params.text()}), phase {r.run.phase}: "
    if r.first_us is None:
        return head + "no detection"
    text = head + f"first detection at {r.first_us:.0f} us"
    before = _before(item, r.first_us)
    if before is not None:
        side = "before" if before >= 0 else "after"
        text += f", {abs(before):.2f} ms {side} the reference time ({item.reference})"
    return text + f"; {r.detection_us.size} detections"


def _block_rows(item: ReplayInput, r: RunResult, window_ms: Sequence[float]) -> list[Any]:
    ends = r.block_end_us
    keep = np.ones(r.n_blocks, bool)
    if item.reference_us is not None:
        rel = (ends - item.reference_us) / 1000.0
        keep = (rel >= -window_ms[0]) & (rel <= window_ms[1])
    return [
        {
            **_run_columns(item, r),
            "block": int(k),
            "end_us": round(float(ends[k]), 1),
            "before_reference_ms": _before(item, float(ends[k])),
            "blanked": int(r.blanked[k]),
            "detected": int(r.detected[k]),
            "value": f"{r.value[k]:.6g}",
            "freq_hz": f"{r.freq_hz[k]:.6g}",
            "aux": f"{r.aux[k]:.6g}",
        }
        for k in np.flatnonzero(keep)
    ]


def _run_columns(item: ReplayInput, r: RunResult) -> dict[str, Any]:
    return {
        "input": item.name,
        "detector": r.run.detector.name,
        "params": r.run.params.text(),
        "phase": r.run.phase,
    }


def _replay(args: argparse.Namespace) -> int:
    replayer = Replayer()
    grid = _grid(args, replayer, default_grid=False)
    phases = block_phases(args.phases, replayer.block_frames)
    runs = [
        Run(replayer.detector(name), p, phase)
        for name, params in grid.items()
        for p in params
        for phase in phases
    ]
    messages: list[str] = []

    def message(text: str) -> None:
        messages.append(text)
        _say(text)

    detections: list[Any] = []
    blocks: list[Any] = []
    inputs: list[Any] = []
    for item in load(args.input, message):
        results = replayer.run(
            item.samples,
            runs,
            first_us=item.first_us,
            blank_us=item.blank_us,
            per_block=args.out is not None,
        )
        for text in _too_short(item, runs, replayer.block_frames):
            message(text)
        for r in results:
            print(_line(item, r))
        inputs.append(
            {
                "name": item.name,
                "n": int(item.samples.shape[0]),
                "first_us": item.first_us,
                "blank_us": [list(b) for b in item.blank_us],
                "reference_us": item.reference_us,
                "reference": item.reference,
                "runs": [
                    {
                        "detector": r.run.detector.name,
                        "params": r.run.params.to_json(),
                        "phase": r.run.phase,
                        "blocks": r.n_blocks,
                        "detection_us": [round(float(t), 1) for t in r.detection_us],
                    }
                    for r in results
                ],
            }
        )
        if args.out is not None:
            for r in results:
                detections += [
                    {
                        **_run_columns(item, r),
                        "detection": k + 1,
                        "block": int(r.detection_blocks[k]),
                        "time_us": round(float(t), 1),
                        "before_reference_ms": _before(item, float(t)),
                    }
                    for k, t in enumerate(r.detection_us)
                ]
                blocks += _block_rows(item, r, args.window_ms)
    if not inputs:
        raise InputError(f"{args.input.name}: no radar data was found")
    if args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        report.write_csv(args.out / "detections.csv", detections, DETECTION_COLUMNS)
        report.write_csv(args.out / "blocks.csv", blocks, BLOCK_COLUMNS)
        report.write_json(
            args.out / "replay.json",
            {
                "format": "flopshot-radar-bench-replay",
                "version": 1,
                "c_source_sha256": replayer.source_hash,
                "messages": messages,
                "inputs": inputs,
            },
        )
        _say(f"detections.csv, blocks.csv and replay.json are in {args.out}")
    return 0


# ---------------------------------------------------------------- report


def _numbers(text: str) -> tuple[float, ...]:
    try:
        values = tuple(float(v) for v in text.split(","))
    except ValueError:
        values = (math.nan,)
    if not all(map(math.isfinite, values)):
        raise argparse.ArgumentTypeError(f"{text!r} is not a list of numbers")
    return values


def _report_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("set", type=Path, help="the folder of a radar bench set")
    _add_grid(parser, report.PHASES, "a grid around the default of the detector")
    parser.add_argument(
        "--defaults-only", action="store_true", help="no grid: only the defaults of the detectors"
    )
    parser.add_argument("--lead-min-ms", type=float, default=report.LEAD_MIN_MS, metavar="MS")
    parser.add_argument("--lead-max-ms", type=float, default=report.LEAD_MAX_MS, metavar="MS")
    parser.add_argument(
        "--group-by", metavar="KEY", help="also groups of the swings by this value of params"
    )
    parser.add_argument(
        "--bins", type=_numbers, default=(), metavar="E1,E2", help="the limits of the groups"
    )
    parser.add_argument("--jobs", type=int, help="processes at the same time (default: all cores)")
    parser.add_argument(
        "--out",
        type=Path,
        help="write report.md and report.json in this folder; default: print the text",
    )
    parser.add_argument("--csv", action="store_true", help="also write grid.csv and runs.csv")


def _report(args: argparse.Namespace) -> int:
    if args.csv and args.out is None:
        raise ParameterError("--csv needs --out")
    if args.bins and not args.group_by:
        raise ParameterError("--bins needs --group-by")
    if args.jobs is not None and args.jobs < 1:
        raise ParameterError("--jobs must be 1 or more")
    if args.defaults_only and (args.threshold or args.blocks or args.param):
        raise ParameterError("--defaults-only does not go with --threshold, --blocks and --param")
    bench = read_set(args.set)
    if args.group_by and not any(args.group_by in c.params for c in bench.cases if c.swing):
        raise ParameterError(f"--group-by: no swing of the set has the value {args.group_by!r}")
    replayer = Replayer()
    grid = _grid(args, replayer, default_grid=not args.defaults_only)
    result = report.evaluate(
        replayer,
        bench,
        grid,
        block_phases(args.phases, replayer.block_frames),
        lead_min_ms=args.lead_min_ms,
        lead_max_ms=args.lead_max_ms,
        group_by=report.GroupBy(args.group_by, args.bins) if args.group_by else None,
        jobs=args.jobs,
    )
    text = markdown(result.data)
    if args.out is None:
        print(text, end="")
        return 0
    files = report.write_report(args.out, result, text, with_csv=args.csv)
    _say(f"{', '.join(files)} are in {args.out}")
    return 0


# ---------------------------------------------------------------- the command


@dataclass(frozen=True, slots=True)
class Command:
    """One subcommand. ``run`` gives the exit status (``None`` is 0)."""

    name: str
    help: str
    add_arguments: Callable[[argparse.ArgumentParser], None]
    run: Callable[[argparse.Namespace], int | None]


#: The subcommands. A new one is one line here.
COMMANDS = (
    Command("generate", "make a set of synthetic radar data", generate.add_arguments, generate.run),
    Command(
        "detectors", "list the detectors and their parameters", _detectors_arguments, _detectors
    ),
    Command("replay", "run detectors on a set, a file or records", _replay_arguments, _replay),
    Command("report", "evaluate detectors on a set", _report_arguments, _report),
)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="flopshot-radar-bench", description="Test bench of the radar club detectors."
    )
    commands = parser.add_subparsers(required=True, metavar="command")
    for command in COMMANDS:
        sub = commands.add_parser(command.name, help=command.help, description=command.help)
        command.add_arguments(sub)
        sub.set_defaults(run=command.run)
    args = parser.parse_args(argv)
    try:
        return args.run(args) or 0
    except ParameterError as exc:
        _say(f"error: {exc}")
        return 2
    except (ReplayError, InputError, BenchSetError, OSError) as exc:
        _say(f"error: {exc}")
        return 3


if __name__ == "__main__":
    sys.exit(main())
