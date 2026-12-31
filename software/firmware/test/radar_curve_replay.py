"""Runs the C code of the curve fit (main/radar_curve.c) on session records (issue #546).

    python radar_curve_replay.py --test <session> [...] [--train <session> [...]] [--each] [--shift N]

Without --train: the table of the repository. With --train: a table of these sessions; a session
that is also under test is not in its own table. Do not compare results on a session that is in
the table: they are too good. --each: also a line for each shot.

The computer needs numpy and a C compiler (CC, or gcc). The records are only read. The detection is
that of the record: the blocks have the same phase as on the controller.

The columns (ms after the detection): zero: the reference of the pass (radar_curve_table.py); mic:
the microphone edge; first: the time of the first estimate; ok: the time of the first estimate
from which all estimates up to the pass are 5 ms or less from the zero; at L: the first estimate
that gives the pass L ms or less after the end of the block, and the time that is then left up to
the zero; impact: the pass plus the learned offset distance (impact_error()); fw: the
prediction of the impact in the record (club_auto 1).
"""

# ruff: noqa: E501 (long lines of text in the output)
from __future__ import annotations

import argparse
import os
import shlex
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import radar_curve_table as table

HERE = Path(__file__).resolve().parent
MAIN = HERE.parent / "main"
NOTICE = (16, 8)
OK_MS = 5.0
NONE = float("nan")


def build(folder: Path, header: Path | None) -> Path:
    text = os.environ.get("CC", "gcc").replace("\\", "/")
    program = folder / ("replay.exe" if os.name == "nt" else "replay")
    command = [
        *shlex.split(text),
        "-std=gnu17",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-ffp-contract=off",
    ]
    if shutil.which(command[0]) is None:
        raise SystemExit("no C compiler: install gcc or set CC")
    if header is not None:
        command.append(f'-DRADAR_CURVE_TABLE="{header.as_posix()}"')
    command += [
        f"-I{MAIN.as_posix()}",
        str(HERE / "radar_curve_replay.c"),
        str(MAIN / "radar_curve.c"),
    ]
    subprocess.run([*command, "-lm", "-o", str(program)], check=True)
    return program


def replay(program: Path, shot, shift: int = 0) -> np.ndarray:
    """Rows: time, valid, pass, speed, score. shift: blocks later by this number of samples."""
    end = round((shot["det_us"] - shot["first_us"]) * 0.048) + shift
    flash = [us - shot["first_us"] for us in shot["flash_us"]]
    head = struct.pack(
        "<5If", 0x56435346, len(shot["iq"]), len(flash), end % 240, end // 240 - 1, -1.0
    )
    data = head + np.array(flash, "<i8").tobytes() + shot["iq"].astype("<i4").tobytes()
    done = subprocess.run([str(program)], input=data, capture_output=True, check=True)
    rows = np.array([line.split() for line in done.stdout.decode().splitlines()], float)
    rows = rows.reshape(-1, 5)
    rows[:, 0] += shift / 48.0
    rows[rows[:, 1] == 1, 2] += shift / 48.0
    return rows


def result(rows, shot):
    valid = rows[rows[:, 1] == 1]
    zero, mic = shot["zero"] or NONE, shot["mic"] or NONE
    r = {
        "zero": zero,
        "mic": mic,
        "launch": shot["launch"] or NONE,
        "fw": shot["fw"],
        "fw_mps": shot["fw_mps"] or NONE,
        "first": valid[0, 0] if len(valid) else NONE,
        "ok": NONE,
    }
    before = valid[valid[:, 0] <= zero] if zero == zero else valid[:0]
    bad = np.where(np.abs(before[:, 2] - zero) > OK_MS)[0]
    k = bad[-1] + 1 if len(bad) else 0
    if k < len(before):
        r["ok"] = before[k, 0]
    for n in NOTICE:
        hit = valid[valid[:, 2] - valid[:, 0] <= n]
        r[f"t{n}"], r[f"p{n}"], r[f"v{n}"] = hit[0, [0, 2, 3]] if len(hit) else (NONE,) * 3
    r["last"] = valid[-1, 2] if len(valid) else NONE
    return r


def line(name, e):
    e = np.asarray(e, float)
    e = e[~np.isnan(e)]
    if len(e) < 2:
        return f"  {name}: {len(e)} shots"
    return (
        f"  {name}: n {len(e)}, mean {e.mean():+.1f}, sd {e.std(ddof=1):.1f}, rms {np.sqrt((e**2).mean()):.1f}, "
        f"largest {np.abs(e).max():.1f} ms"
    )


def impact_error(res, n):
    """The error of the predicted impact against the microphone. Impact = pass + distance / speed; the
    distance is the median of the OTHER shots of the session, as the app learns it."""
    out = []
    for k, r in enumerate(res):
        rest = [
            (o["mic"] - o[f"p{n}"]) * o[f"v{n}"]
            for i, o in enumerate(res)
            if i != k and o["session"] == r["session"]
        ]
        rest = [d for d in rest if d == d]
        out.append(r[f"p{n}"] + np.median(rest) / r[f"v{n}"] - r["mic"] if len(rest) > 2 else NONE)
    return out


def report(name, res):
    a = {k: np.array([r[k] for r in res]) for k in res[0]}
    print(f"{name}: {len(res)} shots")
    for n in NOTICE:
        print(line(f"fit at {n:2d} ms of notice - zero", a[f"p{n}"] - a["zero"]))
        e = a[f"p{n}"] - a["zero"]
        m = ~np.isnan(e) & ~np.isnan(a["fw_mps"])
        if m.sum() > 4:
            print(
                f"      time left up to the zero: smallest {np.nanmin(a['zero'] - a[f't{n}']):.1f} ms; "
                f"error against speed: {np.polyfit(a['fw_mps'][m], e[m], 1)[0]:+.2f} ms for each m/s"
            )
        print(line(f"impact at {n:2d} ms of notice of the pass - microphone", impact_error(res, n)))
    print(line("last estimate - zero", a["last"] - a["zero"]))
    print(line("firmware 0.13.0 - zero", a["fw"] - a["zero"]))
    print(line("firmware 0.13.0 - microphone", a["fw"] - a["mic"]))
    print(
        f"  first estimate before the zero: smallest {np.nanmin(a['zero'] - a['first']):.0f}, "
        f"median {np.nanmedian(a['zero'] - a['first']):.0f} ms; {OK_MS:g} ms or less from the zero from: smallest "
        f"{np.nanmin(a['zero'] - a['ok']):.0f}, median {np.nanmedian(a['zero'] - a['ok']):.0f} ms before it; "
        f"never: {int(np.isnan(a['ok']).sum())}"
    )


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--test", nargs="+", type=Path, required=True)
    ap.add_argument("--train", nargs="+", type=Path)
    ap.add_argument("--each", action="store_true")
    ap.add_argument(
        "--shift",
        type=int,
        default=0,
        help="the blocks and the detection later by N samples of 48 kHz",
    )
    args = ap.parse_args()
    data = {p.resolve(): table.load_session(p) for p in [*args.test, *(args.train or [])]}
    everything = []
    with tempfile.TemporaryDirectory() as tmp:
        for n, folder in enumerate(args.test):
            work = Path(tmp) / str(n)
            work.mkdir()
            head = None
            if args.train:
                head = work / "table.h"
                rest = [p.resolve() for p in args.train if p.resolve() != folder.resolve()]
                head.write_text(table.header([s for p in rest for s in data[p]]), encoding="utf-8")
            program = build(work, head)
            res = []
            for shot in data[folder.resolve()]:
                shot["zero"] = table.find_zero(shot)
                r = result(replay(program, shot, args.shift), shot) | {"session": n}
                res.append(r)
                if args.each:
                    print(
                        shot["name"],
                        " ".join(
                            f"{k} {r[k]:.1f}"
                            for k in (
                                "fw_mps",
                                "zero",
                                "mic",
                                "launch",
                                "fw",
                                "first",
                                "ok",
                                "t16",
                                "p16",
                                "t8",
                                "p8",
                                "v8",
                                "last",
                            )
                        ),
                    )
            report(folder.name, res)
            everything += res
    if len(args.test) > 1:
        report("all", everything)


if __name__ == "__main__":
    main()
