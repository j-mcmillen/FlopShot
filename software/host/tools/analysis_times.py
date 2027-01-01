"""Print the time of each step of the analysis for the records of sessions (issue #418).

    uv run python tools/analysis_times.py SESSION_FOLDER [SESSION_FOLDER ...] [--records 1,4-8]
        [--calibrations FOLDER] [--repeat 1]

The analysis runs in the two worker processes of the live analysis (``flopshot.core.liveworker``),
one record after the other, after one record as a warm-up. Thus the times are those of a real
shot without the other stages of the app. The flight fit and the detect step run at the same time:
``detect`` is the time that the shot waits for the detector after the flight fit. ``--repeat``:
each record gives the smallest time of this number of runs. It only reads the sessions. Close the
other programs first."""

from __future__ import annotations

import argparse
import statistics
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

#: The step of each function of ``flopshot.analysis.pipeline`` that is measured.
STEPS = {
    "detect_frames": "detect",
    "fit_flight": "flight",
    "club_heads": "club",
    "club": "club",
    "measured_spin": "spin",
}
NAMES = ("detect", "flight", "club", "spin", "rest", "all")


def timed(calculate: Callable[[], Any]) -> tuple[Any, dict[str, float]]:
    """``run`` of the live workers: the result, and the seconds of each step."""
    from flopshot.analysis import pipeline

    times = dict.fromkeys(NAMES, 0.0)
    running: list[str] = []
    beside = [0.0]  # the time of the flight fit in the detect step

    def measured(function: Callable[..., Any], step: str) -> Callable[..., Any]:
        def call(*args: Any, **kwargs: Any) -> Any:
            inside = "detect" in running
            running.append(step)
            begin = time.perf_counter()
            try:
                return function(*args, **kwargs)
            finally:
                spent = time.perf_counter() - begin
                running.pop()
                times[step] += spent
                if inside:
                    beside[0] += spent

        return call

    real = {name: getattr(pipeline, name) for name in STEPS}
    try:
        for name, step in STEPS.items():
            setattr(pipeline, name, measured(real[name], step))
        begin = time.perf_counter()
        result = calculate()
        times["all"] = time.perf_counter() - begin
    finally:
        for name, function in real.items():
            setattr(pipeline, name, function)
    times["detect"] -= beside[0]
    times["rest"] = times["all"] - sum(times[n] for n in NAMES[:4])
    return result.quality.result, times


def line(name: str, times: dict[str, float]) -> str:
    return f"{name:40s} " + " ".join(f"{times[n]:7.2f}" for n in NAMES)


def table(rows: list[dict[str, float]]) -> list[str]:
    """The median, the largest time and the share of each step."""
    total = sum(r["all"] for r in rows)
    return [
        line("median (s)", {n: statistics.median(r[n] for r in rows) for n in NAMES}),
        line("largest (s)", {n: max(r[n] for r in rows) for n in NAMES}),
        line("share (%)", {n: 100.0 * sum(r[n] for r in rows) / total for n in NAMES}),
        f"{len(rows)} records, {sum(r['all'] > 2.0 for r in rows)} need more than 2 s",
    ]


def main() -> None:
    from flight_eval import _numbers, _provider

    from flopshot.analysis.pipeline import record_input
    from flopshot.core.liveworker import AnalysisWorkers
    from flopshot.storage.reader import read_session, read_shot

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("sessions", nargs="+")
    parser.add_argument("--records", help="for example 1,4-8 (for all the sessions)")
    parser.add_argument("--calibrations", help="the calibration folder; default: of the app")
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    wanted = _numbers(args.records)
    provider = _provider(args.calibrations)
    jobs = [
        (Path(session), folder)
        for session in args.sessions
        for folder in sorted((Path(session) / "records").glob("[0-9]*_shot"))
        if wanted is None or int(folder.name[:4]) in wanted
    ]
    if not jobs:
        parser.error("no shot records")
    workers = AnalysisWorkers()
    workers.start()
    rows = []
    try:
        print(f"{'':40s} " + " ".join(f"{n:>7s}" for n in NAMES))
        for k, (session, folder) in enumerate(jobs):
            inp = record_input(read_session(session), folder, read_shot(folder), provider)
            if k == 0:
                workers.analyse(inp)
            runs = [workers.analyse(inp, timed).extra for _ in range(max(1, args.repeat))]
            best = min(runs, key=lambda r: r["all"])
            rows.append(best)
            print(line(f"{session.name[:28]} {folder.name[:4]}", best), flush=True)
    finally:
        workers.stop()
    print("\n".join(table(rows)))


if __name__ == "__main__":
    main()
