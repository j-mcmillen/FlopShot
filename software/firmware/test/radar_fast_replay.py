"""Plays recorded swings faster and tells when the ball flashes would start (issue #690).

    python radar_fast_replay.py --test <session> [...] [--train <session> [...]] [--factor 1 1.5 2 3]
        [--place-mm 0 155] [--offset-mm 45 -110] [--margin-us 5000] [--mic-early-us 7000]
        [--early-edge-ms MS] [--each]

NO FULL SWING IS RECORDED. This tool makes a model of one: the I and Q data of a recorded swing, with
the time divided by the factor. The radar speeds are then multiplied by the factor. This is exactly
the signal of the same movement at a higher speed, but a person who swings harder does not make the
same movement. The sound of the impact keeps its delay (TRAVEL_MS).

Three parts of the C code of the firmware operate on the samples: the detector v1, the curve fit
(radar_curve.c) and the plan of the shot (club_logic.c, with the loop of
software/host/tests/club_plan_loop.c). The tool only reads the records.

- The true impact is the microphone edge of the record minus TRAVEL_MS. Only the records with a
  microphone edge and with 300 ms or more of radar data before the trigger count. An edge that is
  MIC_FALSE_MS or more before the pass is a false one (radar-detector-bench.md, section 11.2): the
  shot does not count.
- --place-mm: the ball is this distance against the flight from its real place, in the scale of the
  radar speed. The club then hits it earlier: by distance / radar speed. 155 is the moved place (0.25 m,
  1.7 m of the club for 1 m of the radar). The samples do not change: in a real swing at this place the
  club is slower after the impact, and the radar also sees the ball. The model does not have this.
- --offset-mm: impact_offset_mm, one for each place. --mic-early-us and --margin-us: one for all the
  places, or one for each place.
- --early-edge-ms: one false microphone edge more, this time before the impact (divided by the factor).

For each factor, each place, and for the shots with and with no edge at the impact: the shots with a
detection, the shots with an estimate, the error of the pass time and the speed of the estimate that
the flashes used, the source of the start, and the time from the true impact to the first ball flash.
"""

# ruff: noqa: E501 (long lines of text in the output)
from __future__ import annotations

import argparse
import shlex
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

import numpy as np
import radar_curve_replay as fit
import radar_curve_table as table

if str(table.HOST_SRC) not in sys.path:
    sys.path.insert(0, str(table.HOST_SRC))

from flopshot.radarbench.replay import Replayer, Run  # noqa: E402

LOOP = table.HOST_SRC.parent / "tests" / "club_plan_loop.c"
SOURCES = ("club_logic", "radar_speed", "strobe_logic", "settings_logic", "watch_logic", "jsonw")
TRAVEL_MS = 1.4  # the edge after the launch in the pictures: 1.2 ms to 1.6 ms (issue #546)
MIC_FALSE_MS = 5.0
#: The estimate is known this time after the end of its block: the step time of the radar task.
KNOWN_US = 2000
#: The command `set` of each value that is not a default: the names of club_plan_loop.c in sequence.
PLAN = {
    "flash_count": 8, "flash_width_us": 12, "flash_period_us": 4400, "mic_enable": 1,
    "mic_wait_ms": 200, "club_flash_count": 4, "club_flash_period_us": 5000, "club_delay_us": 30000,
    "ball_predict_us": 62000, "club_auto": 2, "impact_margin_us": 5000, "impact_offset_mm": 50,
    "mic_early_us": 7000, "radar_detector": 1,
}  # fmt: skip
SOURCE = {"0": "none", "1": "mic", "2": "pred"}


def faster(iq: np.ndarray, factor: float) -> np.ndarray:
    """table.faster() for samples of the radar (Q, I)."""
    if factor == 1:
        return iq
    out = table.faster(iq[:, 0].astype(float) + 1j * iq[:, 1], factor)
    return np.rint(np.column_stack([out.real, out.imag])).astype(np.int32)


def build_plan(folder: Path) -> Path:
    program = folder / "plan.exe"
    compiler = shlex.split(fit.os.environ.get("CC", "gcc").replace("\\", "/"))
    main = fit.MAIN
    command = [*compiler, "-std=gnu17", "-O1", f"-I{(fit.HERE / 'stubs').as_posix()}", f"-I{main.as_posix()}"]
    command += [str(LOOP), *(str(main / f"{name}.c") for name in SOURCES), "-lm", "-o", str(program)]
    subprocess.run(command, check=True)
    return program


def plans(program: Path, cases) -> list[list[str]]:
    """The results of club_plan_loop.c. A case: the settings, the estimates, the edges (ms)."""
    lines = []
    for settings, rows, edges in cases:
        values = [*settings.values(), 1000, 31000, 0.0, len(rows)]
        for t, _, passed, mps, _ in rows:
            values += [round(t * 1000) + KNOWN_US, round(passed * 1000), f"{mps:.6f}"]
        edges = [round(e * 1000) for e in sorted(edges) if e > 0]
        lines.append(" ".join(map(str, [*values, len(edges), *edges])))
    path = program.with_suffix(".txt")
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    done = subprocess.run([str(program), str(path)], capture_output=True, text=True, check=True)
    return [line.split() for line in done.stdout.splitlines()]


class Detector:
    def __init__(self, min_hz: float) -> None:
        self.replayer = Replayer()
        v1 = self.replayer.detector("v1")
        extra = {"min_hz": min_hz, "max_hz": 10000, "direction": -1}
        self.run = lambda phase: Run(v1, v1.params(6, 3, extra), phase)

    def first_ms(self, iq, phase, latest_ms, window_ms):
        """The first detection of the last window_ms before latest_ms, or None."""
        found = self.replayer.run(iq, [self.run(phase)])[0].detection_us / 1000
        found = found[(found < latest_ms) & (found > latest_ms - window_ms)]
        return float(found[0]) if len(found) else None


def load(folder: Path, min_hz: float):
    """The shots that count, with the times in ms from sample 0."""
    out = []
    for shot in table.load_session(folder, min_hz):
        zero = table.find_zero(shot)
        before = shot["first_ms"]
        if zero is None or shot["mic"] is None or -before < table.LONG_PRE_MS / 2:
            continue
        if shot["mic"] < zero - MIC_FALSE_MS:
            continue
        z = table.repaired(shot)
        mps = np.sort(table.bands())
        out.append(
            {
                "name": f"{folder.name[11:17]}/{shot['name']}",
                "iq": np.rint(np.column_stack([z.real, z.imag])).astype(np.int32),
                "zero": zero - before,
                "impact": shot["mic"] - TRAVEL_MS - before,
                "mps": table.shot_speed(shot, zero, z, mps) * 0.92,
            }
        )
    return out


def stats(x) -> str:
    x = np.asarray(x, float)
    if not len(x):
        return "-"
    return f"{np.median(x):+.1f} ({x.min():+.1f} to {x.max():+.1f})"


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--test", nargs="+", type=Path, required=True)
    ap.add_argument("--train", nargs="+", type=Path, help="as radar_curve_replay.py")
    ap.add_argument("--factor", nargs="+", type=float, default=[1.0, 1.3, 1.5, 2.0, 2.5, 3.0])
    ap.add_argument("--place-mm", nargs="+", type=float, default=[0.0, 155.0])
    ap.add_argument("--offset-mm", nargs="+", type=int, default=[45, -110])
    ap.add_argument("--phase", nargs="+", type=int, default=[0, 120])
    ap.add_argument("--min-hz", type=float, default=1050)
    ap.add_argument("--margin-us", nargs="+", type=int, default=[5000])
    ap.add_argument("--mic-early-us", nargs="+", type=int, default=[7000])
    ap.add_argument("--early-edge-ms", type=float)
    ap.add_argument("--each", action="store_true")
    args = ap.parse_args()
    detector = Detector(args.min_hz)
    if args.train:
        train = {p.resolve(): table.load_session(p, args.min_hz) for p in args.train}
    print(
        "factor place offset mic_early margin edge | swings det est | radar m/s true, used | error of the pass used: rms, largest"
        " | mic pred none | first flash - impact: median (range) | before the impact, > 2 ms, > 4 ms | period of the ball flashes: shots"
    )
    with tempfile.TemporaryDirectory() as tmp:
        plan = build_plan(Path(tmp))
        shots = []
        for n, folder in enumerate(args.test):
            work = Path(tmp) / str(n)
            work.mkdir()
            head = None
            if args.train:
                head = work / "table.h"
                rest = [s for p, data in train.items() if p != folder.resolve() for s in data]
                head.write_text(table.header(rest), encoding="utf-8")
            program = fit.build(work, head)
            shots += [s | {"program": program} for s in load(folder, args.min_hz)]
        for factor in args.factor:
            runs = []
            for shot in shots:
                iq = faster(shot["iq"], factor)
                zero, impact = shot["zero"] / factor, shot["impact"] / factor
                for phase in args.phase:
                    det = detector.first_ms(iq, phase, zero, table.DETECTION_MS / factor)
                    run = shot | {"phase": phase, "det": det, "rows": []}
                    if det is not None:
                        one = {"iq": iq, "first_us": 0, "det_us": det * 1000, "flash_us": []}
                        rows = fit.replay(shot["program"], one)
                        run |= {"rows": [r for r in rows if r[1] == 1], "zero": zero - det, "impact": impact - det}
                    runs.append(run)
            n = len(args.place_mm)
            for place, offset, early, margin in zip(args.place_mm, args.offset_mm, args.mic_early_us * n, args.margin_us * n):
                for edge in (True, False):
                    found = [r for r in runs if r["det"] is not None]
                    settings = PLAN | {"impact_offset_mm": offset, "mic_early_us": early, "impact_margin_us": margin}
                    cases, hits = [], []
                    for r in found:
                        hit = r["impact"] - place / (r["mps"] * factor)
                        edges = [hit + TRAVEL_MS] if edge else []
                        if args.early_edge_ms:
                            edges.append(hit - args.early_edge_ms / factor)
                        cases.append((settings, r["rows"], edges))
                        hits.append(hit)
                    done = plans(plan, cases)
                    start = [SOURCE[d[0]] for d in done]
                    used = [(float(d[5]) / 1000 - r["zero"], float(d[4])) for d, r in zip(done, found) if d[5] != "-"]
                    error = np.array([u[0] for u in used] or [np.nan])
                    first = np.array([float(d[1]) / 1000 - h for d, h in zip(done, hits) if d[1] != "-"])
                    print(
                        f"{factor:4.1f} {place:5.0f} {offset:5d} {early:5d} {margin:5d} {'yes' if edge else 'no ':3} | {len(runs)} {len(found)} "
                        f"{sum(len(r['rows']) > 0 for r in found)} | {np.median([r['mps'] for r in runs]) * factor:.1f} "
                        f"{np.median([u[1] for u in used] or [np.nan]):.1f} | {np.sqrt((error**2).mean()):.1f} {np.abs(error).max():.1f} | "
                        f"{start.count('mic')} {start.count('pred')} {start.count('none')} | {stats(first)} | "
                        f"{(first < 0).sum()} {(first > 2).sum()} {(first > 4).sum()} | "
                        + " ".join(f"{p}:{n}" for p, n in sorted(Counter(int(d[8]) for d in done if d[0] != "0").items()))
                    )
                    if args.each:
                        for r, d, h in zip(found, done, hits):
                            print(
                                f"    {r['name']} phase {r['phase']:3d} {r['mps'] * factor:5.1f} m/s, zero {r['zero']:.1f}, impact {h:.1f}:"
                                f" {SOURCE[d[0]]} {d[1]}, early edges {d[3]}, {d[4]} m/s, pass {d[5]}, "
                                f"estimates {' '.join(f'{x[0]:.0f}:{x[2]:.0f}/{x[3]:.0f}' for x in r['rows'])}"
                            )


if __name__ == "__main__":
    main()
