"""Collect the per-shot data of the HLA uncertainty study (issue #232).

This script is a measurement script of the report `vision-hla-uncertainty-study.md`. It is not
analysis code: it reads `truth.json` (as the benchmark does) to compare the positions and the
values with the truth. It does not change the analysis and it does not write into the
sessions.

For each shot record of the given session folders it:

1. runs `flopshot.analysis.analyse_record` with the input of the benchmark (the synthetic
   calibration provider, `flopshot.benchmark.interface.resolve_analysis("auto")`);
2. writes the terms of the uncertainty of the HLA (the fit, the aim, the level), the fit
   (positions, time span, chi-square), the geometry of each position (depth, angle between the
   two lines of sight) and the errors of the positions and of the ball centres against the truth;
3. runs the steps 3 to 5 again (position, fit, reference) on the same association with other
   values of `centre_sigma_floor_px` (a calculation, the analysis itself is not changed).

Usage (from `software/host`, with `PYTHONPATH=src`):

    python ../docs/vision-hla-uncertainty-study/collect.py --out <file.jsonl> --jobs 3 <session folder> ...

One line of JSON for each shot. The order of the lines is not fixed.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import replace
from multiprocessing import Pool
from pathlib import Path
from typing import Any

import numpy as np

#: The floors of the centre uncertainty (px) of the calculation of step 3. 0.25 is the value
#: of the analysis (settings 0.7.0): its row must give the same HLA uncertainty as the run.
FLOORS = (0.25, 0.15, 0.10, 0.05, 0.0)
#: The fixed centre and radius uncertainties (px) of the calculation (floor 0): the uncertainty
#: of the detector is replaced by this value for each moving ball image.
SIGMAS = (0.10, 0.05)

_SESSIONS: dict[str, Any] = {}


def _session(folder: str) -> Any:
    from flopshot.storage.reader import read_session

    if folder not in _SESSIONS:
        _SESSIONS[folder] = read_session(Path(folder))
    return _SESSIONS[folder]


def _f(v: Any) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _with_sigma(association: Any, sigma: float) -> Any:
    """The association with the uncertainty of each moving ball image (centre and radius) set
    to ``sigma`` (px). The ball at rest keeps its values."""

    def im(image: Any) -> Any:
        return replace(image, obs=replace(image.obs, centre_sigma_px=sigma, r_sigma_px=sigma))

    moving = {c: tuple(im(i) for i in imgs) for c, imgs in association.moving.items()}
    pairs = tuple(replace(p, a=im(p.a), b=im(p.b)) for p in association.pairs)
    return replace(association, moving=moving, pairs=pairs)


def _again(res: Any, inp: Any, floor: float, sigma: float | None = None) -> dict[str, Any]:
    """Steps 3 to 5 again with another floor of the centre uncertainty (same association).
    ``sigma``: also set the uncertainty that the detector reports for each moving image to this
    value (with the floor 0 the uncertainty is then exactly ``sigma``)."""
    from flopshot.analysis import pipeline
    from flopshot.analysis.calibration import applicable_session_calibration
    from flopshot.analysis.fit import fit, nominal_r_unit_fixture
    from flopshot.analysis.position import position
    from flopshot.analysis.quality import quality
    from flopshot.analysis.reference import reference

    settings = replace(inp.settings, centre_sigma_floor_px=floor)
    cam = inp.camera_calibration
    ses = applicable_session_calibration(cam, inp.session_calibration)
    sizes = {"a": (1280, 800), "b": (1280, 800)}
    association = res.association if sigma is None else _with_sigma(res.association, sigma)
    pos = position(association, cam, ses, image_sizes=sizes, settings=settings)
    level = None if ses is None else ses.R_unit_fixture[:, 2]
    nominal = nominal_r_unit_fixture(cam.R_unit_cam_b, cam.t_unit_cam_b)
    record = inp.record
    impact = pipeline.impact_from_microphone(record, inp.sound_delay_us)
    # As ``analyse_record``: the microphone is evidence only with the setting ``mic_hint``.
    late = pipeline.mic_possibly_late(record)
    evidence = impact if settings.mic_hint and not late else None
    bf = fit(
        pos,
        level,
        R_unit_fixture=nominal if ses is None else ses.R_unit_fixture,
        flashes=res.association.flashes,
        mic_impact_us=evidence,
        radar=pipeline._radar(inp),
        settings=settings,
        scale_sigma_ratio=pipeline._scale_sigma(ses, pos.method),
        rest_count_is_lower_limit=pipeline._rest_count_is_lower_limit(res.association, settings),
        rest_count_range=res.association.flashes_at_rest_range,
    )
    ang = reference(bf, ses, settings, nominal=nominal)
    # The status of the first part of the quality step (section 10.3 with the causes of
    # section 8.8). The flags of the run (`with_flags`) give the same best status as the causes
    # for these three values; the causes can change with the floor (`radius_contradiction`
    # uses the uncertainty of the radius, `launch_outside_window` the launch uncertainty).
    q = quality(res.association, pos, bf, ang)
    out: dict[str, Any] = {
        "status": {k: q.values[k].status for k in ("ball_speed_mps", "vla_deg", "hla_deg")},
        "causes": [c.name for c in q.causes],
        "floor_px": floor,
        "sigma_px": sigma,
        "method": pos.method,
        "n_moving": len(pos.moving),
        "fit_status": bf.status,
        "n_positions": bf.n_positions,
        "chi2_per_dof": _f(bf.chi2_per_dof),
    }
    if ang is not None:
        out.update(
            hla=_f(ang.hla_deg),
            hla_sigma=_f(ang.hla_sigma_deg),
            hla_fit=_f(ang.hla_fit_sigma_deg),
            vla=_f(ang.vla_deg),
            vla_sigma=_f(ang.vla_sigma_deg),
            vla_fit=_f(ang.vla_fit_sigma_deg),
            speed=_f(bf.ball_speed_mps),
            speed_sigma=_f(bf.ball_speed_sigma_mps),
            speed_fit=_f(bf.ball_speed_fit_sigma_mps),
        )
    return out


def _value(q: Any, key: str) -> dict[str, Any]:
    v = q.values.get(key)
    if v is None:
        return {}
    return {"value": _f(v.value), "sigma": _f(v.uncertainty), "status": v.status}


def one(task: tuple[str, int]) -> dict[str, Any]:
    from flopshot.analysis.pipeline import analyse_record
    from flopshot.benchmark.interface import resolve_analysis
    from flopshot.storage.reader import read_shot

    folder, number = task
    data = _session(folder)
    ref = next(r for r in data.records if r.number == number)
    truth = json.loads((Path(ref.path) / "truth.json").read_text(encoding="utf-8"))
    record = read_shot(ref.path, load_images=True)
    inp = resolve_analysis("auto").make_input(data, ref.path, record)
    res = analyse_record(inp)
    q = res.quality
    tf = {(int(f["frame"]), int(f["flash"])): f for f in truth.get("flashes", [])}
    cam = inp.camera_calibration
    t_b = np.asarray(cam.t_unit_cam_b, dtype=float).reshape(3)

    out: dict[str, Any] = {
        "folder": Path(folder).name,
        "set": (data.info.synthetic or {}).get("set"),
        "record": number,
        "club": record.labels.club if record.labels is not None else None,
        "distance_m": truth["geometry"]["distance_m"],
        "truth": {k: _f(truth["shot"][k]) for k in ("ball_speed_mps", "vla_deg", "hla_deg")},
        "flashes_after": sum(1 for f in truth["flashes"] if not f.get("at_rest")),
        "flashes_after_both": sum(
            1
            for f in truth["flashes"]
            if not f.get("at_rest")
            and all((f.get("cameras") or {}).get(c, {}).get("visible") for c in ("a", "b"))
        ),
        "values": {k: _value(q, k) for k in ("ball_speed_mps", "vla_deg", "hla_deg")},
        "flags": [f.name for f in q.flags],
        "causes": [c.name for c in q.causes],
        "cameras_used": list(res.cameras_used),
    }
    a = res.angles
    if a is not None:
        ses = inp.session_calibration
        aim = _f(getattr(ses, "aim_sigma_deg", None))
        level = _f(getattr(ses, "level_sigma_deg", None))
        out["terms"] = {
            "hla_fit": _f(a.hla_fit_sigma_deg),
            "vla_fit": _f(a.vla_fit_sigma_deg),
            "aim": aim,
            "level": level,
            "tilt": None if level is None else level * abs(math.tan(math.radians(a.vla_deg))),
            "hla_sigma": _f(a.hla_sigma_deg),
        }
    bf = res.fit
    if bf is not None:
        out["fit"] = {
            "status": bf.status,
            "reason": bf.reason,
            "method": bf.method,
            "n_positions": bf.n_positions,
            "removed": list(bf.removed),
            "chi2_per_dof": _f(bf.chi2_per_dof),
            "speed_fit": _f(bf.ball_speed_fit_sigma_mps),
            "speed_sigma": _f(bf.ball_speed_sigma_mps),
        }
    used = set()
    if bf is not None:
        used = {(int(r.frame), r.flash) for r in bf.residuals}
    pos_out = []
    for p in res.positions.moving:
        p_m = np.asarray(p.p_unit_m, dtype=float)
        cov = np.asarray(p.p_unit_cov, dtype=float)
        a_dir = p_m / np.linalg.norm(p_m)
        b_vec = p_m - t_b
        b_dir = b_vec / np.linalg.norm(b_vec)
        gamma = math.degrees(math.acos(max(-1.0, min(1.0, float(a_dir @ b_dir)))))
        tr = tf.get((int(p.frame), int(p.flash))) if p.flash is not None else None
        err = None
        if tr is not None and tr.get("p_unit_m") is not None:
            err = (p_m - np.asarray(tr["p_unit_m"], dtype=float)).tolist()
        imgs = {}
        for c, im in (p.images or {}).items():
            o = im.obs
            tc = ((tr or {}).get("cameras") or {}).get(c) or {}
            imgs[c] = {
                "x": o.x,
                "y": o.y,
                "r": o.r,
                "csig": _f(o.centre_sigma_px),
                "rsig": _f(o.r_sigma_px),
                "sat": _f(getattr(o, "saturated_fraction", None)),
                "dx": None if tc.get("x") is None else o.x - tc["x"],
                "dy": None if tc.get("y") is None else o.y - tc["y"],
                "dr": None if tc.get("r") is None else o.r - tc["r"],
            }
        pos_out.append(
            {
                "flash": p.flash,
                "t_us": p.t_us,
                "p_mm": (p_m * 1000).tolist(),
                "sd_mm": (np.sqrt(np.clip(np.diag(cov), 0, None)) * 1000).tolist(),
                "cov_mm2": (cov * 1e6).tolist(),
                "range_m": float(np.linalg.norm(p_m)),
                "gamma_deg": gamma,
                "err_mm": None if err is None else [e * 1000 for e in err],
                "in_fit": (int(p.frame), p.flash) in used,
                "radius_contradiction": bool(p.radius_contradiction),
                "images": imgs,
            }
        )
    out["positions"] = pos_out
    out["again"] = []
    if bf is not None:
        out["again"] = [_again(res, inp, fl) for fl in FLOORS]
        out["again"] += [_again(res, inp, 0.0, sg) for sg in SIGMAS]
    return out


def _init() -> None:
    """One thread of OpenCV in each process (the computer is shared; the results are the same,
    `make_tables.py` compares the status of each value with `shots.csv`)."""
    import cv2

    cv2.setNumThreads(1)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--every", type=int, default=1, help="only the records 1, 1 + k, 1 + 2k, ...")
    ap.add_argument("sessions", nargs="+")
    args = ap.parse_args(argv)
    from flopshot.storage.reader import read_session

    tasks = []
    for s in args.sessions:
        d = read_session(Path(s))
        tasks += [(str(Path(s)), r.number) for r in d.records if (r.number - 1) % args.every == 0]
    out = Path(args.out)
    done = 0
    with out.open("w", encoding="utf-8") as fh, Pool(args.jobs, initializer=_init) as pool:
        for row in pool.imap_unordered(one, tasks, chunksize=4):
            fh.write(json.dumps(row) + "\n")
            fh.flush()
            done += 1
            if done % 50 == 0:
                print(f"{done} of {len(tasks)}", file=sys.stderr, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
