"""The command ``flopshot-benchmark`` (task V2-T5, vision-design.md section 12.5).

    flopshot-benchmark <session folder>... [--out <report folder>] [--records 3-10]
                       [--analysis auto|empty|<module>:<function>]
                       [--write-results | --no-write-results] [--copy-to <folder>]
                       [--utc <time>]

It does the analysis on each shot record of the sessions, compares each value with
``truth.json`` and writes the report (``flopshot.benchmark.report``). Exit status: 0 when the
report is written (also if a target is not met), 1 when a session cannot be used or a file
cannot be written, 2 for a bad argument.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from flopshot.benchmark.interface import resolve_analysis
from flopshot.benchmark.report import REPORT_HTML, target_lines, write_report
from flopshot.benchmark.runner import BenchmarkError, parse_records, run_benchmark

DEFAULT_OUT = Path("benchmark-report")


def _utc(text: str) -> str:
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not an ISO 8601 time: {text}") from exc
    if dt.tzinfo is None:
        raise argparse.ArgumentTypeError("give the time with a time zone, for example ...Z")
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _records(text: str) -> frozenset[int]:
    try:
        return parse_records(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="flopshot-benchmark",
        description="Do the analysis on synthetic sessions, compare each value with "
        "truth.json and write a report (CSV and HTML). The same inputs give the same report.",
    )
    p.add_argument("sessions", nargs="+", type=Path, help="one or more session folders")
    p.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"the report folder (./{DEFAULT_OUT})",
    )
    p.add_argument(
        "--records",
        type=_records,
        default=None,
        help="only these record numbers, for example 3-10 or 1,4,7-9 (all)",
    )
    p.add_argument(
        "--analysis",
        default="auto",
        help="auto: flopshot.analysis.analyse_record if it exists, else the empty analysis; "
        "empty: no values; <module>:<function>: a function with the signature of "
        "analyse_record (auto)",
    )
    w = p.add_mutually_exclusive_group()
    w.add_argument(
        "--write-results",
        dest="write_results",
        action="store_true",
        default=None,
        help="write analysis.json (or analysis_<n>.json) with the origin benchmark into each "
        "record, also for the empty analysis (default: only for a real analysis)",
    )
    w.add_argument(
        "--no-write-results",
        dest="write_results",
        action="store_false",
        help="write no result files",
    )
    p.add_argument(
        "--copy-to",
        type=Path,
        default=None,
        help="copy each session into this folder first and use the copy (necessary for a "
        "session that is not synthetic)",
    )
    p.add_argument(
        "--utc",
        type=_utc,
        default=None,
        help="the time for the report and for created_utc of the result files, ISO 8601 "
        "(none in the report; the computer time in the result files)",
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        analysis = resolve_analysis(args.analysis)
    except ValueError as exc:
        print(f"flopshot-benchmark: {exc}", file=sys.stderr)
        return 2
    print(f"Analysis: {analysis.name}. {analysis.note}", flush=True)
    try:
        run = run_benchmark(
            args.sessions,
            analysis,
            records=args.records,
            write_results=args.write_results,
            copy_to=args.copy_to,
            created_utc=args.utc,
            progress=lambda line: print(line, flush=True),
        )
        write_report(run, args.out, created_utc=args.utc)
    except BenchmarkError as exc:
        print(f"flopshot-benchmark: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"flopshot-benchmark: a file cannot be written or read: {exc}", file=sys.stderr)
        return 1
    for line in target_lines(run):
        print(line)
    print(f"Report: {args.out / REPORT_HTML}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
