"""Run the flight fit (``flopshot.analysis.flight``) on the records of sessions, print a table.

    uv run python tools/flight_eval.py SESSION_FOLDER [SESSION_FOLDER ...] [--records 1,4-8]
        [--calibrations FOLDER] [--overlays FOLDER] [--jobs 4]

It only reads the sessions. ``--overlays`` writes one picture for each record with the predicted
ball images (yellow: agrees, red: off, magenta: not measured; green: the ball at rest) into a local
folder: do not put these pictures into the repository. The columns ``half`` are the difference
between the two halves of the flashes (speed in %, angles in degrees). The last lines compare them
with the uncertainty of the halves: a ratio (RMS) of 1 is an honest uncertainty."""

from __future__ import annotations

import argparse
import json
import math
import os
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import cv2
import numpy as np

from flopshot.analysis.calibration import applicable_session_calibration
from flopshot.analysis.flight import record_pictures, solve_shot
from flopshot.analysis.pipeline import record_input
from flopshot.analysis.reference import angles_of
from flopshot.analysis.streamflash import with_flash_times

COLOURS = {"agrees": (0, 255, 255), "off": (0, 0, 255), "not_measured": (255, 0, 255)}


def _provider(calibrations: str | None):
    from flopshot.calibration.store import RealCalibrationProvider

    return (
        RealCalibrationProvider(Path(calibrations)) if calibrations else (RealCalibrationProvider())
    )


def run(job: tuple[str, str, str | None, str | None]) -> dict:
    from flopshot.storage.reader import read_session, read_shot

    session_dir, record_dir, calibrations, overlays = job
    folder = Path(record_dir)
    session, record = read_session(Path(session_dir)), read_shot(folder)
    inp = record_input(session, folder, record, _provider(calibrations))
    record = with_flash_times(record)
    pictures = record_pictures(record, folder)
    camera = inp.camera_calibration
    fixed = applicable_session_calibration(camera, inp.session_calibration)
    cv2.setNumThreads(1)
    begin, cpu = time.perf_counter(), time.process_time()
    found = solve_shot(
        pictures,
        camera,
        fixed,
        scale_sigma_ratio=None if fixed is None else fixed.scale_error_ratio_sigma,
    )
    row = {
        "session": Path(session_dir).name,
        "record": folder.name,
        "wall_s": time.perf_counter() - begin,
        "cpu_s": time.process_time() - cpu,
        "status": found.result.fit.status,
        "reason": found.result.fit.reason,
        "session_calibration": fixed is not None,
    }
    fit = found.result.fit
    if fit.v_unit_mps is not None and found.context is not None:
        r = found.context.r_unit_fixture
        speed, vla, hla = angles_of(r.T @ fit.v_unit_mps)
        cov = r.T @ fit.v_unit_cov @ r
        v = r.T @ fit.v_unit_mps
        flat = math.hypot(v[0], v[1])
        up = np.array([-v[0] * v[2] / flat, -v[1] * v[2] / flat, flat]) / speed**2
        across = np.array([v[1], -v[0], 0.0]) / flat**2
        states = [c.state for c in fit.image_checks]
        row |= {
            "model": fit.model,
            "speed": speed,
            "speed_sigma": fit.ball_speed_sigma_mps,
            "vla": vla,
            "vla_sigma": math.degrees(math.sqrt(up @ cov @ up)),
            "hla": hla,
            "hla_sigma": math.degrees(math.sqrt(across @ cov @ across)),
            "launch_us": fit.launch_us,
            "method": fit.method,
            "chi2": fit.chi2_per_dof,
            **{s: states.count(s) for s in COLOURS},
        }
        halves = found.halves()
        if halves is not None:
            (va, ca), (vb, cb) = halves
            diff, cov = r.T @ (va - vb), r.T @ (ca + cb) @ r
            along = v / speed
            for key, axis in (("speed", along), ("vla", up), ("hla", across)):
                unit = 100.0 / speed if key == "speed" else math.degrees(1.0)
                row[f"half_{key}"] = unit * float(axis @ diff)
                row[f"pull_{key}"] = float(axis @ diff) / math.sqrt(axis @ cov @ axis)
    if overlays:
        _overlay(Path(overlays) / f"{row['session']}_{row['record']}.jpg", found, pictures, row)
    return row


def _text(row: dict) -> str:
    head = f"{row['session'][:28]:28s} {row['record'][:4]} {row['status']:8s}"
    if "speed" not in row:
        return f"{head} {row['reason']}"
    text = (
        f"{head} {row['model'][:1].upper()} {row['method'][:1]} "
        f"{row['speed']:5.1f}+-{row['speed_sigma']:4.2f} "
        f"{row['vla']:5.1f}+-{row['vla_sigma']:4.2f} {row['hla']:6.1f}+-{row['hla_sigma']:4.2f} "
        f"images {row['agrees']:2d}/{row['off']}/{row['not_measured']} chi2 {row['chi2']:4.1f}"
    )
    if "half_speed" in row:
        text += f" half {row['half_speed']:5.2f}% {row['half_vla']:5.2f} {row['half_hla']:5.2f}"
    return f"{text} {row['cpu_s']:.1f}s {row['reason'] or ''}"


def _overlay(path: Path, found, pictures, row: dict) -> None:
    parts = []
    for cam in ("a", "b"):
        frames = [im for (c, _), im in sorted(pictures.images.items()) if c == cam]
        if not frames:
            continue
        grey = np.max(frames, axis=0) / 255.0
        image = cv2.cvtColor((255.0 * np.sqrt(grey)).astype(np.uint8), cv2.COLOR_GRAY2BGR)
        rest = found.result.association.at_rest.get(cam)
        if rest is not None:
            at = round(rest.obs.x), round(rest.obs.y)
            cv2.circle(image, at, round(rest.obs.r), (0, 255, 0), 1)
        for c in found.result.fit.image_checks:
            if c.camera == cam:
                at = round(c.x), round(c.y)
                cv2.circle(image, at, round(0.9 * c.r), COLOURS[c.state], 1)
                name = "c" if c.flash is None else str(c.flash)
                cv2.putText(image, name, at, 0, 0.6, COLOURS[c.state], 1)
        parts.append(image)
    if not parts:
        return
    out = np.hstack(parts)
    out = cv2.resize(out, None, fx=0.6, fy=0.6, interpolation=cv2.INTER_AREA)
    cv2.putText(out, _text(row), (6, 18), 0, 0.5, (255, 255, 255), 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), out)


def _numbers(text: str | None) -> set[int] | None:
    if not text:
        return None
    out: set[int] = set()
    for part in text.split(","):
        low, _, high = part.partition("-")
        out |= set(range(int(low), int(high or low) + 1))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("sessions", nargs="+")
    parser.add_argument("--records", help="for example 1,4-8 (for all the sessions)")
    parser.add_argument("--calibrations", help="the calibration folder; default: of the app")
    parser.add_argument("--overlays", help="a local folder for the pictures")
    parser.add_argument("--json", help="write the rows to this file")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    wanted = _numbers(args.records)
    jobs = [
        (session, str(folder), args.calibrations, args.overlays)
        for session in args.sessions
        for folder in sorted((Path(session) / "records").glob("[0-9]*_shot"))
        if wanted is None or int(folder.name[:4]) in wanted
    ]
    rows = []
    with ProcessPoolExecutor(max(1, args.jobs)) as pool:
        for row in pool.map(run, jobs):
            rows.append(row)
            print(_text(row), flush=True)
    good = [r for r in rows if r["status"] == "ok"]
    clean = [r for r in good if not r["off"] and not r["not_measured"]]
    print(f"{len(rows)} records, {len(good)} ball speeds, {len(clean)} with all the images")
    for key, name in (("speed", "speed"), ("vla", "vla"), ("hla", "hla")):
        d = np.array([r[f"half_{key}"] for r in good if f"half_{key}" in r])
        p = np.array([r[f"pull_{key}"] for r in good if f"half_{key}" in r])
        if len(d):
            print(
                f"{name}: difference of the halves {np.sqrt(np.mean(d**2)):.2f} (RMS), "
                f"ratio to its uncertainty {np.sqrt(np.mean(p**2)):.2f} (RMS), "
                f"{np.max(np.abs(p)):.1f} (largest), {len(d)} shots"
            )
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
