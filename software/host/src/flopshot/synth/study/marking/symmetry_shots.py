"""The near-symmetry study with full shots (issue #305; ball-marking-pattern.md section 6.1).

Five parts:

- **records** (``run_records``): rendered shot records with ``truth.json`` (for example the
  sessions of the benchmark of Vision 8). For each ball image that has an orientation: the
  flash number that the analysis gave (step 2, associate), the flash that the image really
  shows (the true circle nearest to the observation), and the orientation error against the
  truth of each of the two. An error that is large with the first and small with the second is
  not a wrong orientation: the flash number is wrong, and the error is the rotation of the ball
  between the two flashes. For each shot also the same analysis with the sound delay of the
  microphone (``AnalysisInput.sound_delay_us``, the exact value from the truth) as evidence (the
  setting ``mic_hint``; the first analysis has the default settings, thus it does not use the
  microphone), because the associate step then knows the impact time; the errors of the other
  values (ball speed, launch angles, launch time) with and without it; and the prototype of a
  check of the symmetric orientations (below). ``known_records`` renders the cases of issue
  #305 that are not in the sets of the part ``full``.
- **delay** (``run_delay``): the same records with the sound delay and an error of it
  (``DELAY_ERRORS_US``: the delay that the analysis gets less the true one). It tells how
  accurate the distance from the ball to the microphone must be (an error of 300 us is 0.1 m).
- **mix** (``run_mix``): the fit of the spin (``spin.fit_spin``, with the selection of the
  turns) of true orientations with a scatter of ``SCATTER_DEG``, where a part of the images has
  an extra turn of the ball frame. It tells what the fit does IF a part of the images is wrong.
  The turns are assumed (an angle of ``MIX_ANGLES_DEG`` about a random axis).
- **tracker** (``run_tracker``): the real spin step (``spin.measure_spin``) on rendered ball
  images (the true circle plus an error of 0.25 px in place of the detector, the true flash
  numbers). ``natural``: as it is. ``forced1`` and ``forced2``: the search of the first or of the
  second anchor gives the best WRONG orientation of its image in place of its result; the other
  steps are the real ones. It tells whether the checks of the spin step stop a wrong anchor. The
  search of the first anchor examines all orientations. The first search of the second anchor
  examines only a region of 45 degrees around the prediction of the spin model, thus ``forced2``
  gives the best wrong orientation of that region: the analysis cannot give one far from it.
- **anchors** (``run_anchors``): the search of an anchor on many views, without a forced result:
  how often it loses the true orientation, how often the checks of the anchor accept the wrong
  one, and the result of the spin step for the whole shot of such a view.

The prototype of the check (``check_shot``; it is not in the analysis). The pixels of all used
images of the shot are put together in the ball frame that the result gives (the normal of a
pixel of image ``i`` is ``R_i^T n``). The result is right when the orientation of this one
"image" is the unit matrix; a near-symmetry is a turn ``T`` with a high score. One
``search_global`` on the common pixels examines all turns, for the marks of all images together
(the two cameras and all flashes see different parts of the ball). When its best turn is not the
unit matrix and has a higher score, each image starts again from ``R_i T``. The second variant,
``more_starts``, searches the anchor image again with ``keep`` and ``starts`` 4 times as large.

This module reads ``truth.json``; the analysis does not."""

from __future__ import annotations

import dataclasses
import json
import math
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest import mock

import numpy as np

from flopshot.analysis import analyse_record, pipeline, record_input, spin
from flopshot.analysis import orientation as ori
from flopshot.analysis.pattern import load_pattern
from flopshot.analysis.spinmodel import model_spin
from flopshot.analysis.types import (
    AnalysisInput,
    Association,
    BallImage,
    BallObservation,
    Flash,
)
from flopshot.storage.fields import FLASH_KEY
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.flight import shot_data
from flopshot.synth.objects import SceneOptions
from flopshot.synth.objects.marked import BallPattern, candidate_dotset, placed_pattern
from flopshot.synth.objects.options import record_spec
from flopshot.synth.session import item_seed, write_session
from flopshot.synth.sets import build
from flopshot.synth.sets import plan as plans
from flopshot.synth.study.marking import measure as ms
from flopshot.synth.study.marking import render as rd
from flopshot.synth.study.marking import symmetry as sy

RATE_PCT = ms.TARGET_RATE_PCT
AXIS_DEG = ms.TARGET_AXIS_DEG


def _axis_err(a: float | None, b: float | None) -> float:
    if a is None or b is None:
        return float("nan")
    return (a - b + 180.0) % 360.0 - 180.0


# ---------------------------------------------------------------- the prototype of the check


@dataclass(frozen=True, slots=True, eq=False)
class Check:
    """``score``: the score of the common pixels with the result as it is; ``best``: the best
    score of the search of all turns, at the turn ``T`` (``turn_deg``); ``second``: the best
    score more than 20 degrees from ``T``; ``time_s``: the time of the search."""

    score: float
    best: float
    T: np.ndarray
    turn_deg: float
    second: float
    time_s: float

    @property
    def changes(self) -> bool:
        return self.turn_deg > sy.TRUE_DEG and self.best > self.score


def common_pixels(items: Sequence[tuple[ori.Pixels, np.ndarray]]) -> ori.Pixels:
    """The pixels of all images of a shot in the ball frame of their orientations."""
    return ori.Pixels(
        np.concatenate([p.n_unit @ r for p, r in items]),
        np.concatenate([p.weight for p, _ in items]),
        np.concatenate([p.albedo for p, _ in items]),
        np.concatenate([p.rows for p, _ in items]),
        np.concatenate([p.cols for p, _ in items]),
        float(np.mean([p.r_px for p, _ in items])),
        max(p.saturated_share for p, _ in items),
        max(p.light_rms for p, _ in items),
    )


def check_shot(items: Sequence[tuple[ori.Pixels, np.ndarray]], pattern: Any) -> Check:
    """The prototype of the check (module text). ``items``: the pixels and the orientation of
    each used image."""
    t0 = time.perf_counter()
    lv = ori.Levels(common_pixels(items), pattern)
    here = ori.search_local(lv, np.eye(3))
    found = ori.search_global(lv)
    dt = time.perf_counter() - t0
    return Check(
        here.score,
        found.score,
        found.R_unit_ball,
        ori.angle_deg(found.R_unit_ball, np.eye(3)),
        found.second_score,
        dt,
    )


def more_starts(px: ori.Pixels, pattern: Any) -> tuple[ori.SearchResult, float]:
    """The search of the anchor image with 4 times as many starts, and its time."""
    t0 = time.perf_counter()
    res = ori.search_global(ori.Levels(px, pattern), keep=48, starts=16)
    return res, time.perf_counter() - t0


# ---------------------------------------------------------------- records


IMAGE_COLUMNS = (
    "profile",
    "set",
    "distance_m",
    "record",
    "camera",
    "flash_given",
    "flash_true",
    "centre_px",
    "err_given_deg",
    "err_true_deg",
    "err_checked_deg",
    "err_mic_deg",
    "score",
    "reason",
)
#: The values of the shot without the spin: the result of the quality step, and the value less
#: the truth (empty: no value). The marked ball of the sets without a club has no impact time in
#: the truth: the impact time is then compared with the launch time.
VALUE_COLUMNS = (
    "result",
    "ball_speed_err_mps",
    "vla_err_deg",
    "hla_err_deg",
    "club_speed_err_mps",
    "launch_err_us",
    "impact_err_us",
)
SHOT_COLUMNS = (
    "profile",
    "set",
    "distance_m",
    "record",
    "club",
    "spin_rpm",
    "turn_per_flash_deg",
    "reason",
    "images",
    "flash_shift",
    "ambiguous",
    "rest_range",
    "err_given_max_deg",
    "err_true_max_deg",
    "rate_err_pct",
    "axis_err_deg",
    "flags",
    "check_score",
    "check_best",
    "check_turn_deg",
    "check_second",
    "check_changes",
    "check_time_s",
    "starts_turn_deg",
    "starts_time_s",
    "analysis_time_s",
    "mic_flash_shift",
    "mic_ambiguous",
    "mic_reason",
    "mic_rate_err_pct",
    "mic_axis_err_deg",
    "mic_flags",
    *VALUE_COLUMNS,
    *(f"mic_{c}" for c in VALUE_COLUMNS),
)


def sessions(root: Path) -> list[Path]:
    """The session folders below ``root``, in the sequence of their names."""
    return sorted({p.parent for p in Path(root).rglob("session.json")}, key=lambda p: p.as_posix())


def _place(folder: Path) -> tuple[str, str, float]:
    """The profile, the set and the distance from ``<profile>/<set>/<distance>m/<session>``."""
    distance, name, profile = folder.parts[-2], folder.parts[-3], folder.parts[-4]
    return profile, name, float(distance.rstrip("m"))


def value_errors(res: Any, truth: dict[str, Any]) -> dict[str, Any]:
    """The fields of ``VALUE_COLUMNS`` of one analysis."""
    out: dict[str, Any] = {"result": str(res.quality.result)}
    for col, key in (
        ("ball_speed_err_mps", "ball_speed_mps"),
        ("vla_err_deg", "vla_deg"),
        ("hla_err_deg", "hla_deg"),
        ("club_speed_err_mps", "club_speed_mps"),
    ):
        v = res.quality.values[key].value
        out[col] = "" if v is None else sy._r(v - float(truth["shot"][key]), 3)
    times = truth["times"]
    launch = None if res.fit is None else res.fit.launch_us
    impact = None if res.club is None else res.club.impact_us
    out["launch_err_us"] = "" if launch is None else sy._r(launch - times["launch_us"], 1)
    out["impact_err_us"] = "" if impact is None else sy._r(impact - impact_us(truth), 1)
    return out


def impact_us(truth: dict[str, Any]) -> float:
    """The impact time of the truth (the launch time when the scene has no club)."""
    t = truth["times"]
    return float(t["launch_us"] if t["impact_us"] is None else t["impact_us"])


def compare_images(
    truth: dict[str, Any], images: Sequence[tuple[Any, int, Any, np.ndarray | None]]
) -> list[dict[str, Any]]:
    """The comparison with the truth. ``images``: the camera, the flash number that the analysis
    gave, the circle (``x``, ``y``) and the orientation of each moving ball image. ``flash_true``
    is the flash with the true circle nearest to the circle (-1: the camera sees none); the
    orientation is compared with the truth of the flash given and of ``flash_true``."""
    true_r = {
        int(f[FLASH_KEY]): np.asarray(f["R_unit_ball"], dtype=float)
        for f in truth["objects"]["marked_ball"]["flashes"]
    }
    rows = []
    for cam, given, obs, r in images:
        near = []
        for f in truth["flashes"]:
            c = f["cameras"].get(cam) or {}
            if not f["at_rest"] and c.get("x") is not None:
                near.append((math.hypot(c["x"] - obs.x, c["y"] - obs.y), int(f[FLASH_KEY])))
        dist, k_true = min(near) if near else (float("nan"), -1)

        def err(k: int, r: np.ndarray | None = r) -> Any:
            return "" if r is None or k not in true_r else sy._r(ori.angle_deg(r, true_r[k]), 3)

        rows.append(
            {
                "camera": cam,
                "flash_given": given,
                "flash_true": k_true,
                "centre_px": sy._r(dist, 3),
                "err_given_deg": err(given),
                "err_true_deg": err(k_true),
            }
        )
    return rows


def shift_text(rows: Sequence[dict[str, Any]]) -> str:
    """The flash number given less the true one, and the number of images: ``-1:8``."""
    c = Counter(r["flash_given"] - r["flash_true"] for r in rows if r["flash_true"] >= 0)
    return " ".join(f"{k:+d}:{v}" for k, v in sorted(c.items()))


def spin_images(res: Any) -> list[tuple[Any, int, Any, np.ndarray | None]]:
    """The images of the spin step for ``compare_images``."""
    m, a = res.spin_measurement, res.association
    return [
        (im.camera, im.flash, b.obs, im.R_unit_ball)
        for im in (() if m is None else m.images)
        for b in a.moving[im.camera]
        if b.flash == im.flash
    ]


def spin_errors(res: Any, truth: dict[str, Any]) -> tuple[Any, Any]:
    """The errors of the spin rate (%) and of the spin axis (degrees) of a measured spin."""
    q = res.quality.values
    rate, axis = q["spin_rate_rpm"], q["spin_axis_deg"]
    if rate.method != "pattern":
        return "", ""
    t = float(truth["shot"]["spin_rate_rpm"])
    d = _axis_err(axis.value, float(truth["shot"]["spin_axis_deg"]))
    return sy._r(100.0 * (rate.value - t) / t, 3), "" if axis.value is None else sy._r(d, 3)


def run_record(task: tuple[str, int]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The rows of the images and the row of the shot of record ``task[1]`` (an index)."""
    folder = Path(task[0])
    session = read_session(folder)
    ref = session.records[task[1]]
    record = read_shot(ref.path, load_images=True)
    inp = record_input(session, ref.path, record, SyntheticCalibrationProvider())
    seen: dict[str, Any] = {}

    def keep_inputs(
        association: Any, images: Any, detections: Any, lenses: Any, **kw: Any
    ) -> spin.SpinMeasurement:
        seen.update(images=images, lenses=lenses)
        return spin.measure_spin(association, images, detections, lenses, **kw)

    with mock.patch.object(pipeline, "measure_spin", keep_inputs):
        t0 = time.perf_counter()
        res = analyse_record(inp)
        t_analysis = time.perf_counter() - t0
    truth = json.loads((Path(ref.path) / "truth.json").read_text(encoding="utf-8"))
    delay = float((record.controller_record or {})["mic_us"]) - impact_us(truth)
    # The analysis uses the microphone time only with the setting ``mic_hint`` (issue #335).
    hint = dataclasses.replace(inp.settings, mic_hint=True)
    heard = analyse_record(dataclasses.replace(inp, sound_delay_us=delay, settings=hint))
    profile, name, distance = _place(folder)
    head = {"profile": profile, "set": name, "distance_m": distance, "record": int(ref.number)}
    true_r = {
        int(f[FLASH_KEY]): np.asarray(f["R_unit_ball"], dtype=float)
        for f in truth["objects"]["marked_ball"]["flashes"]
    }
    t_us = [float(f["t_us"]) for f in truth["flashes"]]
    omega = float(np.linalg.norm(truth["launch"]["omega_target_radps"]))
    m = res.spin_measurement
    # The error of each image in the analysis with the sound delay, by its circle.
    m2, a2 = heard.spin_measurement, heard.association
    mic_items = spin_images(heard)
    mic_rows = compare_images(truth, mic_items)
    mic_err = {
        (str(c), obs.x, obs.y): r["err_given_deg"]
        for (c, _, obs, _), r in zip(mic_items, mic_rows, strict=True)
    }
    pat = load_pattern()
    rows: list[dict[str, Any]] = []
    used: list[tuple[ori.Pixels, np.ndarray]] = []
    used_rows: list[int] = []
    anchor = None
    a = res.association
    items = spin_images(res)
    compared = compare_images(truth, items)
    for im, (_, _, obs, r), row in zip(() if m is None else m.images, items, compared, strict=True):
        rows.append(
            {
                **head,
                **row,
                "err_checked_deg": "",
                "err_mic_deg": mic_err.get((str(im.camera), obs.x, obs.y), ""),
                "score": "" if im.score is None else sy._r(im.score, 4),
                "reason": im.reason or "",
            }
        )
        if r is None:
            continue
        model, (r_uc, _) = seen["lenses"][im.camera]
        px = ori.image_pixels(
            seen["images"][(im.camera, im.frame)], (obs.x, obs.y, obs.r), model, r_uc
        )
        used.append((px, r))
        used_rows.append(len(rows) - 1)
        if anchor is None and im.search == "global":
            anchor = (px, r)
    rate_err, axis_err = spin_errors(res, truth)
    mic_rate_err, mic_axis_err = spin_errors(heard, truth)
    shot = {
        **head,
        "club": record.labels.club,
        "spin_rpm": sy._r(float(truth["shot"]["spin_rate_rpm"]), 0),
        "turn_per_flash_deg": sy._r(
            math.degrees(omega * float(np.median(np.diff(t_us))) * 1e-6) if len(t_us) > 1 else 0, 2
        ),
        "reason": "no_fit" if m is None else (m.reason or ""),
        "images": len(used),
        "flash_shift": shift_text(rows),
        "ambiguous": " ".join(a.reasons) if a is not None else "",
        "rest_range": ""
        if a is None or a.flashes_at_rest_range is None
        else "{}-{}".format(*a.flashes_at_rest_range),
        "err_given_max_deg": max(
            (r["err_given_deg"] for r in rows if r["err_given_deg"] != ""), default=""
        ),
        "err_true_max_deg": max(
            (r["err_true_deg"] for r in rows if r["err_true_deg"] != ""), default=""
        ),
        "rate_err_pct": rate_err,
        "axis_err_deg": axis_err,
        "flags": " ".join(f.name for f in res.quality.flags),
        "analysis_time_s": sy._r(t_analysis, 3),
        "mic_flash_shift": shift_text(mic_rows),
        "mic_ambiguous": " ".join(a2.reasons) if a2 is not None else "",
        "mic_reason": "no_fit" if m2 is None else (m2.reason or ""),
        "mic_rate_err_pct": mic_rate_err,
        "mic_axis_err_deg": mic_axis_err,
        "mic_flags": " ".join(f.name for f in heard.quality.flags),
        **value_errors(res, truth),
        **{f"mic_{k}": v for k, v in value_errors(heard, truth).items()},
    }
    shot.update(dict.fromkeys(c for c in SHOT_COLUMNS if c not in shot))
    if used:
        ck = check_shot(used, pat)
        for i, (px, r) in zip(used_rows, used, strict=True):
            r2 = ori.search_local(ori.Levels(px, pat), r @ ck.T).R_unit_ball if ck.changes else r
            rows[i]["err_checked_deg"] = sy._r(ori.angle_deg(r2, true_r[rows[i]["flash_true"]]), 3)
        shot.update(
            check_score=sy._r(ck.score),
            check_best=sy._r(ck.best),
            check_turn_deg=sy._r(ck.turn_deg, 2),
            check_second=sy._r(ck.second),
            check_changes=ck.changes,
            check_time_s=sy._r(ck.time_s, 3),
        )
    if anchor is not None:
        again, dt = more_starts(anchor[0], pat)
        shot.update(
            starts_turn_deg=sy._r(ori.angle_deg(again.R_unit_ball, anchor[1]), 2),
            starts_time_s=sy._r(dt, 3),
        )
    return rows, shot


def record_tasks(root: Path, limit: int | None) -> list[tuple[str, int]]:
    """The session folder and the index of each record below ``root``."""
    tasks = []
    for folder in sessions(root):
        n = len(read_session(folder).records)
        tasks += [(str(folder), i) for i in range(n if limit is None else min(n, limit))]
    return tasks


def run_records(
    root: Path, *, workers: int = 1, limit: int | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The rows of the images and of the shots of all the sessions below ``root`` (``limit``:
    the first records of each session only)."""
    tasks = record_tasks(root, limit)
    rows: list[dict[str, Any]] = []
    shots: list[dict[str, Any]] = []
    for a, b in sy.parallel(run_record, tasks, workers):
        rows += a
        shots.append(b)
    return rows, shots


# ---------------------------------------------------------------- delay: the sound delay


#: The errors of the sound delay (us): the delay that the analysis gets less the true one.
#: ``None``: the analysis gets no delay (as the benchmark and the app at the time of the study).
DELAY_ERRORS_US: tuple[float | None, ...] = (
    None,
    0.0,
    *(s * e for e in (150.0, 300.0, 600.0, 1000.0, 1200.0, 1500.0) for s in (-1.0, 1.0)),
)
DELAY_COLUMNS = (
    "profile",
    "set",
    "distance_m",
    "record",
    "club",
    "spin_rpm",
    "true_delay_us",
    "error_us",
    "result",
    "ambiguous",
    "flags",
    "flash_shift",
    "launch_err_us",
    "rate_err_pct",
    "axis_err_deg",
    "orient_err_a_deg",
    "orient_err_b_deg",
)


def with_delay_error(inp: AnalysisInput, delay_us: float, error_us: float | None) -> AnalysisInput:
    """The input of a row of the part ``delay``: the microphone is evidence (``mic_hint``), with
    the true sound delay ``delay_us`` and the error ``error_us`` of the delay (``None``: no
    delay). The error is on ``mic_us``, with the opposite sign: the impact time is the same as
    with the delay ``delay_us + error_us``. That sum can be negative (the true delay is 1.5 ms at
    0.5 m), and the analysis then uses no microphone time."""
    settings = dataclasses.replace(inp.settings, mic_hint=True)
    if error_us is None:
        return dataclasses.replace(inp, sound_delay_us=None, settings=settings)
    rec = dict(inp.record.controller_record or {})
    rec["mic_us"] = float(rec["mic_us"]) - error_us
    record = dataclasses.replace(inp.record, controller_record=rec)
    return dataclasses.replace(inp, record=record, sound_delay_us=delay_us, settings=settings)


def run_delay_one(task: tuple[str, int, tuple[float | None, ...]]) -> list[dict[str, Any]]:
    """The rows (one for each error of the sound delay) of one record. The detector runs one
    time: it does not use the sound delay. ``orient_err_*``: the orientation error of each image
    against the flash number given (the error of rule 4 of the benchmark), with spaces."""
    folder = Path(task[0])
    session = read_session(folder)
    ref = session.records[task[1]]
    record = read_shot(ref.path, load_images=True)
    inp = record_input(session, ref.path, record, SyntheticCalibrationProvider())
    truth = json.loads((Path(ref.path) / "truth.json").read_text(encoding="utf-8"))
    delay = float((record.controller_record or {})["mic_us"]) - impact_us(truth)
    profile, name, distance = _place(folder)
    real = pipeline.detect_frames
    kept: list[Any] = []

    def detect(*a: Any) -> Any:
        """``detect_frames`` one time (the last argument gets the images of the frames)."""
        if not kept:
            kept.extend((real(*a), dict(a[-1])))
        a[-1].update(kept[1])
        return kept[0]

    rows = []
    with mock.patch.object(pipeline, "detect_frames", detect):
        for error in task[2]:
            res = analyse_record(with_delay_error(inp, delay, error))
            a = res.association
            orient = {(im[0], im[1]): im[3] for im in spin_images(res)}
            compared = compare_images(
                truth,
                [
                    (cam, b.flash, b.obs, orient.get((cam, b.flash)))
                    for cam in sy.CAMERAS
                    for b in (() if a is None else a.moving[cam])
                    if b.flash is not None
                ],
            )
            errs = {
                c: " ".join(
                    f"{r['err_given_deg']:.2f}"
                    for r in compared
                    if r["camera"] == c and r["err_given_deg"] != ""
                )
                for c in sy.CAMERAS
            }
            rate_err, axis_err = spin_errors(res, truth)
            values = value_errors(res, truth)
            rows.append(
                {
                    "profile": profile,
                    "set": name,
                    "distance_m": distance,
                    "record": int(ref.number),
                    "club": record.labels.club,
                    "spin_rpm": sy._r(float(truth["shot"]["spin_rate_rpm"]), 0),
                    "true_delay_us": sy._r(delay, 1),
                    "error_us": "none" if error is None else int(error),
                    "result": values["result"],
                    "ambiguous": "" if a is None else " ".join(a.reasons),
                    "flags": " ".join(f.name for f in res.quality.flags),
                    "flash_shift": shift_text(compared),
                    "launch_err_us": values["launch_err_us"],
                    "rate_err_pct": rate_err,
                    "axis_err_deg": axis_err,
                    "orient_err_a_deg": errs["a"],
                    "orient_err_b_deg": errs["b"],
                }
            )
    return rows


def run_delay(
    root: Path,
    *,
    errors: Sequence[float | None] = DELAY_ERRORS_US,
    workers: int = 1,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """The rows of all the records below ``root`` for each error of the sound delay."""
    tasks = [(*t, tuple(errors)) for t in record_tasks(root, limit)]
    return [r for rows in sy.parallel(run_delay_one, tasks, workers) for r in rows]


# ---------------------------------------------------------------- the known cases


#: The cases of issue #305 outside the profile ``measured`` of the benchmark: (profile, set,
#: number of the record). ``full-irons`` is the case of the review of pull request #303: shot
#: index 6 (record 7), the dots of the pattern seed 33, with the club head. The text of the case
#: gives 6500 RPM, the plan of the set 7803 RPM: the case here has the spin of the text.
KNOWN_IRON_RPM = 6500.0
KNOWN_CASES = (
    ("measured-7", "spin-placed", 40),
    ("study-7", "spin-placed", 40),
    ("study", "spin-placed", 4),
    ("study", "spin-nominal", 4),
    ("measured", "full-irons", 7),
)


def known_records(out: Path, cases: Sequence[tuple[str, str, int]] = KNOWN_CASES) -> None:
    """Render the known cases at 0.5 m into ``<out>/<profile>/<set>/0.50m/``: one session with
    one record (number 1) for each case. The noise is the noise of the record in its set."""
    for profile, name, number in cases:
        if name in plans.SPIN_SETS:
            (job,) = build.jobs(sets=[name], profiles=[profile], distances=[0.5])
            spec = job.spec()
            item = spec.items[number - 1]
        else:
            sp = plans.plan_set(name, "full", count=number)[0]
            shot = dataclasses.replace(sp.shots[number - 1], spin_rate_rpm=KNOWN_IRON_RPM)
            sp = dataclasses.replace(sp, shots=(shot,))
            seed = build.session_seed(name, profile, 0.5, 0)
            spec = build.session_spec(
                name, sp, profile=profile, distance_m=0.5, scale=1.0, seed=seed
            )
            it = spec.items[0]
            options = dataclasses.replace(
                build.scene_options("club"),
                marked_ball=placed_pattern("a1", 33, sy.PLACEMENT_DEG),
            )
            assert isinstance(options, SceneOptions)
            item = record_spec(
                it.shot,
                it.pattern,
                options,
                rig=spec.rig,
                geometry=it.geometry,
                noise=True,
                club=it.club,
                player=it.player,
                ball="marked",
            )
        item = dataclasses.replace(item, seed=item_seed(spec.seed, number - 1))
        spec = dataclasses.replace(spec, items=(item,))
        folder = Path(out) / profile / name / "0.50m"
        folder.mkdir(parents=True, exist_ok=True)
        write_session(spec, folder)


# ---------------------------------------------------------------- mix: the fit


SCATTER_DEG = 1.5
MIX_ANGLES_DEG = (20.0, 33.0, 47.0, 68.0, 120.0, 180.0)
MIX_RATES_RPM = (2000.0, 4500.0, 8000.0, 10500.0)
MIX_FLASHES = (3, 4, 6, 8)
#: The parts of the images that get the turn. ``i``: the index of the image (two cameras for
#: each flash), ``f``: its flash, ``c``: its camera (0 or 1), ``n``: the number of flashes.
MIX_PARTS: dict[str, Any] = {
    "one image": lambda f, c, n: f == n - 1 and c == 1,
    "one flash (the last)": lambda f, c, n: f == n - 1,
    "one flash (the first)": lambda f, c, n: f == 0,
    "one camera": lambda f, c, n: c == 1,
    "each second flash": lambda f, c, n: f % 2 == 1,
    "the last half of the flashes": lambda f, c, n: f >= (n + 1) // 2,
    "all but the first flash": lambda f, c, n: f > 0,
    "all but one image": lambda f, c, n: not (f == 0 and c == 0),
    "all": lambda f, c, n: True,
}
MIX_COLUMNS = (
    "part",
    "flashes",
    "turned_images",
    "images",
    "turn_deg",
    "spin_rpm",
    "try",
    "rate_err_pct",
    "axis_err_deg",
    "images_used",
    "turned_used",
    "flashes_used",
    "chi2_per_dof",
    "outcome",
)


def fit_shot(
    rs: Sequence[np.ndarray],
    ts: Sequence[float],
    fl: Sequence[int],
    model_rpm: float,
    u: np.ndarray,
    back: np.ndarray,
    st: spin.SpinSettings,
) -> spin.SpinFit | None:
    """Steps 3 and 4 of the spin step for orientations that are all accepted: the start from
    the first two flashes, the base fit, the candidates of the number of turns and the
    selection by the model (the end of ``spin.measure_spin``, with its functions)."""

    def rows(idx: Sequence[int]) -> list[tuple[float, np.ndarray]]:
        per: dict[int, list[int]] = {}
        for i in idx:
            per.setdefault(fl[i], []).append(i)
        out = [(ts[v[0]], spin.mean_rotation([rs[i] for i in v])) for v in per.values()]
        return sorted(out, key=lambda x: x[0])

    def nearest(ws: Sequence[Any], key: Any) -> Any:
        return min(ws, key=lambda w: spin._model_distance(key(w), model_rpm, u, back))

    (t0, r0), (t1, r1) = rows(range(len(rs)))[:2]
    cands = spin.turn_candidates(ori.matrix_to_rotvec(r1 @ r0.T), t1 - t0, st.rate_max_rpm)
    if not cands:
        return None
    base = spin.fit_spin(rs, ts, fl, nearest(cands, lambda w: w), st)
    if base is None:
        return None
    two = rows(base.used)
    dt = two[1][0] - two[0][0]
    wrapped = ori.matrix_to_rotvec(ori.rotvec_to_matrix(base.omega * dt))
    fits = [
        f
        for w in spin.turn_candidates(wrapped, dt, st.rate_max_rpm)
        if (f := spin.fit_spin(rs, ts, fl, w, st)) is not None
        and spin.rate_rpm(f.omega, u) <= st.rate_max_rpm * 1.05
    ]
    if not fits:
        return None
    limit = min(f.chi2 for f in fits) + st.turns_chi2_margin
    return nearest([f for f in fits if f.chi2 <= limit], lambda f: f.omega)


def run_mix_one(task: tuple[str, int, float, float, int, int]) -> dict[str, Any]:
    part, n, turn_deg, rpm, k, seed = task
    rng = np.random.default_rng([seed, n, int(turn_deg), int(rpm), k, list(MIX_PARTS).index(part)])
    # The frame: the target frame (X to the target, Z up); the ball flies along u.
    vla = math.radians(12.0)
    u = np.array([math.cos(vla), 0.0, math.sin(vla)])
    back = np.cross(u, np.array([0.0, 0.0, 1.0]))
    back /= np.linalg.norm(back)
    tilt = math.radians(float(rng.uniform(-10.0, 10.0)))
    w = (back * math.cos(tilt) + np.cross(back, u) * math.sin(tilt)) * rpm * 2.0 * math.pi / 60.0
    r0 = ori.quat_to_matrix(rng.normal(size=4))
    axis = rng.normal(size=3)
    turn = ori.rotvec_to_matrix(math.radians(turn_deg) * axis / np.linalg.norm(axis))
    rs, ts, fl, wrong = [], [], [], []
    # A scatter of SCATTER_DEG (the median of the angle) is this for each axis.
    sigma = math.radians(SCATTER_DEG / 1.538)
    for f in range(n):
        t = f * rd.DT_DEFAULT_US * 1e-6
        for c in range(2):
            bad = bool(MIX_PARTS[part](f, c, n))
            r = ori.rotvec_to_matrix(w * t) @ r0
            r = r @ turn if bad else r
            rs.append(ori.rotvec_to_matrix(rng.normal(0.0, sigma, 3)) @ r)
            ts.append(t)
            fl.append(f)
            wrong.append(bad)
    model = rpm * float(rng.uniform(0.8, 1.2))
    fit = fit_shot(rs, ts, fl, model, u, back, spin.SpinSettings())
    row = {
        "part": part,
        "flashes": n,
        "turned_images": sum(wrong),
        "images": len(rs),
        "turn_deg": turn_deg,
        "spin_rpm": rpm,
        "try": k,
        "outcome": "no spin",
    }
    if fit is None:
        return {c: row.get(c, "") for c in MIX_COLUMNS}
    rate = 100.0 * (spin.rate_rpm(fit.omega, u) - rpm) / rpm
    ax = _axis_err(spin.axis_deg(fit.omega, u), spin.axis_deg(w, u))
    row.update(
        rate_err_pct=sy._r(rate, 2),
        axis_err_deg=sy._r(ax, 2),
        images_used=len(fit.used),
        turned_used=sum(wrong[i] for i in fit.used),
        flashes_used=len({fl[i] for i in fit.used}),
        chi2_per_dof=sy._r(fit.chi2 / fit.dof, 2),
        outcome="right" if abs(rate) < RATE_PCT and abs(ax) < AXIS_DEG else "wrong",
    )
    return row


def run_mix(
    *,
    tries: int,
    flashes: Sequence[int] = MIX_FLASHES,
    angles: Sequence[float] = MIX_ANGLES_DEG,
    seed: int = sy.SEED,
    workers: int = 1,
) -> list[dict[str, Any]]:
    tasks = [
        (p, n, a, r, k, seed)
        for p in MIX_PARTS
        for n in flashes
        for a in angles
        for r in MIX_RATES_RPM
        for k in range(tries)
    ]
    return sy.parallel(run_mix_one, tasks, workers)


# ---------------------------------------------------------------- tracker: the real spin step


FAMILIES: dict[str, dict[str, Any]] = {
    "low driver": {"clubs": ("DR",), "spin_rpm": (1800.0, 2600.0)},
    "all clubs": {},
}
MODES = ("natural", "forced1", "forced2")
TRACKER_COLUMNS = (
    "family",
    "kind",
    "distance_m",
    "shot",
    "mode",
    "club",
    "spin_rpm",
    "images",
    "used",
    "used_turned",
    "forced_deg",
    "forced_score",
    # Only forced2: the angle from the middle of the region, and the best score of the wrong
    # orientations that are less than the 45 degrees of the region from it (the refinement of a
    # start of the region can go out of the region, ``symmetry.REGION_MOVE_DEG``).
    "forced_from_around_deg",
    "forced_inside_score",
    "forced_used",
    "reason",
    "flashes_used",
    "rate_err_pct",
    "axis_err_deg",
    "outcome",
    "check_changes",
    "check_turn_deg",
)


def _observation(cam: Any, frame: int, c: tuple[float, float, float]) -> BallObservation:
    return BallObservation(cam, frame, *c, 1.0, 0.1, 0.1, 100.0, 0.0, 360.0, False, True)


@dataclass(frozen=True, slots=True, eq=False)
class RenderedShot:
    """The inputs of the spin step for one shot, and its truth."""

    images: dict[Any, np.ndarray]
    moving: dict[Any, tuple[BallImage, ...]]
    flashes: tuple[Flash, ...]
    truth: dict[int, np.ndarray]
    lenses: Any
    R_unit_fixture: np.ndarray
    v_unit: np.ndarray
    model_rpm: float | None
    true_rpm: float
    true_axis_deg: float | None

    def measure(self, first_flash: int = 0) -> spin.SpinMeasurement:
        """``spin.measure_spin`` with the images from the flash ``first_flash`` on."""
        moving = {c: tuple(b for b in v if b.flash >= first_flash) for c, v in self.moving.items()}
        asc = Association(
            self.flashes,
            {"a": None, "b": None},
            None,
            moving,
            (),
            {"a": (), "b": ()},
            (),
            False,
        )
        return spin.measure_spin(
            asc,
            self.images,
            (),
            self.lenses,
            R_unit_fixture=self.R_unit_fixture,
            v_unit=self.v_unit,
            level_sigma_deg=0.1,
            model_rate_rpm=self.model_rpm,
        )

    def compare(self, m: spin.SpinMeasurement) -> dict[str, Any]:
        """The used images, those with a wrong orientation, and the errors of the spin."""
        used = [im for im in m.images if im.R_unit_ball is not None]
        err = [ori.angle_deg(im.R_unit_ball, self.truth[im.flash]) for im in used]
        rate = axis = float("nan")
        outcome = "no spin"
        if m.spin is not None and m.spin.spin_rate_rpm is not None:
            rate = 100.0 * (m.spin.spin_rate_rpm - self.true_rpm) / self.true_rpm
            axis = _axis_err(m.spin.spin_axis_deg, self.true_axis_deg)
            outcome = "right" if abs(rate) < RATE_PCT and abs(axis) < AXIS_DEG else "wrong"
        return {
            "images": len(m.images),
            "used": len(used),
            "used_turned": sum(e > sy.TRUE_DEG for e in err),
            "reason": m.reason or "",
            "flashes_used": "" if m.spin is None else m.spin.flashes_used,
            "rate_err_pct": sy._r(rate, 3),
            "axis_err_deg": sy._r(axis, 3),
            "outcome": outcome,
        }


def render_shot(
    shot: ms.Shot, r0: np.ndarray, kind: str, distance: float, rng: np.random.Generator
) -> RenderedShot:
    """The ball images of one shot (each flash in a frame of its own) for the spin step."""
    su = sy.setup(distance)
    pat = sy.rendered_pattern(candidate_dotset("a1"), kind, shot.noise_seed)
    ball = rd.make_marked_ball(shot.spec, su.geometry, rd.with_r0(pat, r0))
    plan = rd.flash_pattern(shot.first_after_us, rd.PROFILE.after, rd.DT_DEFAULT_US).flashes()
    images: dict[Any, np.ndarray] = {}
    moving: dict[Any, tuple[BallImage, ...]] = {}
    truth: dict[int, np.ndarray] = {}
    for cam in sy.CAMERAS:
        seq = []
        for k, f in enumerate(plan):
            c: Any = cam
            b = rd.render_flash(su, ball, c, f, noise_seed=shot.noise_seed + 7919 * k)
            if b is None:
                continue
            images[(cam, k)] = sy.full_frame(b)
            truth[k] = b.R_unit_ball
            obs = _observation(cam, k, sy.circle_of(b, kind, rng))
            seq.append(BallImage(obs, False, k, float(f.t_us)))
        moving[cam] = tuple(seq)
    width = int(rd.PROFILE.width_us)
    true = shot_data(shot.spec.v_target_mps(), shot.spec.omega_target_radps())
    model = model_spin(shot.club, shot.spec.ball_speed_mps, shot.spec.vla_deg)
    return RenderedShot(
        images,
        moving,
        tuple(Flash(k, k, int(f.t_us), float(f.t_us), width) for k, f in enumerate(plan)),
        truth,
        {c: (su.rig.model(c), su.rig.pose(c)) for c in ("a", "b")},
        su.geometry.R_unit_fixture,
        su.geometry.dir_to_unit(shot.spec.v_target_mps()),
        model.spin_rate_rpm,
        true.spin_rate_rpm,
        true.spin_axis_deg,
    )


def run_tracker_one(task: tuple[str, str, float, int, int]) -> list[dict[str, Any]]:
    """The rows (one for each mode) of one rendered shot."""
    family, kind, distance, index, seed = task
    shot = ms.make_shot(seed + 1, index, **FAMILIES[family])
    rng = np.random.default_rng([shot.noise_seed, 11, sy.KINDS.index(kind)])
    rs = render_shot(shot, shot.r0, kind, distance, rng)
    truth = rs.truth
    pattern = load_pattern()
    rows = []
    real_search = ori.search_global
    for mode in MODES:
        forced: dict[str, Any] = {}

        def search(
            lv: ori.Levels, *, mode: str = mode, forced: dict[str, Any] = forced, **kw: Any
        ) -> ori.SearchResult:
            """The search of the analysis, or for the forced anchor the best wrong orientation
            that this search can give (for the second anchor: in the region of the search)."""
            second = kw.get("around") is not None
            res = real_search(lv, **kw)
            if forced or mode == "natural" or second != (mode == "forced2"):
                return res
            r_true = min(truth.values(), key=lambda r: ori.angle_deg(r, res.R_unit_ball))
            region = {k: kw[k] for k in ("around", "within_deg") if second and k in kw}
            wrong = sy.wrong_orientations(lv, r_true, **region)
            if not wrong:
                return res
            r, s = wrong[0]
            forced.update(deg=ori.angle_deg(r, r_true), score=s, R=r)
            if second:
                off = [ori.angle_deg(q, kw["around"]) for q, _ in wrong]
                inside = [x for (_, x), a in zip(wrong, off, strict=True) if a <= kw["within_deg"]]
                forced.update(around=off[0], inside=inside[0] if inside else None)
            return dataclasses.replace(res, R_unit_ball=r, score=s)

        with mock.patch.object(ori, "search_global", search):
            m = rs.measure()
        used = [im for im in m.images if im.R_unit_ball is not None]
        row = {
            "family": family,
            "kind": kind,
            "distance_m": distance,
            "shot": index,
            "mode": mode,
            "club": shot.club,
            "spin_rpm": sy._r(rs.true_rpm, 0),
            **rs.compare(m),
            "forced_deg": sy._r(forced["deg"], 1) if forced else "",
            "forced_score": sy._r(forced["score"], 4) if forced else "",
            "forced_from_around_deg": sy._r(forced["around"], 1) if "around" in forced else "",
            "forced_inside_score": ""
            if forced.get("inside") is None
            else sy._r(forced["inside"], 4),
            "forced_used": any(ori.angle_deg(im.R_unit_ball, forced["R"]) < 3.0 for im in used)
            if forced
            else "",
            "check_changes": "",
            "check_turn_deg": "",
        }
        if m.spin is not None and used:
            items = []
            for im in used:
                obs = next(b.obs for b in rs.moving[im.camera] if b.flash == im.flash)
                lens = rs.lenses[im.camera]
                items.append(
                    (
                        ori.image_pixels(
                            rs.images[(im.camera, im.frame)],
                            (obs.x, obs.y, obs.r),
                            lens[0],
                            lens[1][0],
                        ),
                        im.R_unit_ball,
                    )
                )
            ck = check_shot(items, pattern)
            row.update(check_changes=ck.changes, check_turn_deg=sy._r(ck.turn_deg, 1))
        rows.append(row)
    return rows


def run_tracker(
    *,
    count: int,
    distances: Sequence[float] = ms.DISTANCES_M,
    seed: int = sy.SEED,
    workers: int = 1,
) -> list[dict[str, Any]]:
    """``count`` shots for each family, kind and distance."""
    tasks = [
        (f, k, d, i, seed)
        for f in FAMILIES
        for k in sy.KINDS
        for d in distances
        for i in range(count)
    ]
    return [r for rows in sy.parallel(run_tracker_one, tasks, workers) for r in rows]


# ---------------------------------------------------------------- anchors: the search faults


ANCHOR_COLUMNS = (
    "kind",
    "distance_m",
    "view",
    "view_flash",
    "club",
    "spin_rpm",
    "coarse_px_a",
    "coarse_px_b",
    "err_a_deg",
    "err_b_deg",
    "score_a",
    "score_b",
    "first",
    "accepted",
    "err_more_starts_deg",
    "all_outcome",
    "all_turned",
    "all_flashes_used",
    "from_outcome",
    "from_turned",
    "from_flashes_used",
)


def run_anchor_one(task: tuple[int, int, int]) -> dict[str, Any] | None:
    """The anchor search on one view of the two cameras (``None``: no ball image in one of
    them). ``accepted``: the first image (the camera with more used pixels, as in the spin step)
    passes the checks of the anchor with the other camera. When an accepted anchor is wrong,
    the spin step runs on the whole shot of the view: with all its flashes (``all_...``) and
    with the flashes from the flash of the view on (``from_...``)."""
    index, count, seed = task
    kind = sy.KINDS[index % 2]
    distance = ms.DISTANCES_M[(index // 2) % 2]
    vs = sy.views(sy.dotset("a1"), kind, distance, index, count, seed)
    if len(vs) < 2:
        return None
    pat, st = load_pattern(), spin.SpinSettings()
    lvs = [ori.Levels(sy.pixels(v, distance), pat) for v in vs]
    found = [ori.search_global(lv) for lv in lvs]
    err = [ori.angle_deg(f.R_unit_ball, v.R_unit_ball) for f, v in zip(found, vs, strict=True)]
    # The spin step takes the image with more pixels (camera A when they are equal).
    i = 0 if lvs[0].px.n_unit.shape[0] >= lvs[1].px.n_unit.shape[0] else 1
    loc = ori.search_local(lvs[1 - i], found[i].R_unit_ball)
    accepted = (
        min(found[i].score, loc.score) >= st.score_min
        and ori.angle_deg(loc.R_unit_ball, found[i].R_unit_ball) <= st.agree_deg
    )
    shot = ms.make_shot(seed, index)
    px = [lv.get(ori.SIGMA_COARSE_DEG).w.size for lv in lvs]
    row: dict[str, Any] = dict.fromkeys(ANCHOR_COLUMNS, "")
    row.update(
        kind=kind,
        distance_m=distance,
        view=index,
        view_flash=vs[0].flash,
        club=shot.club,
        spin_rpm=sy._r(shot.spec.spin_rate_rpm, 0),
        coarse_px_a=px[0],
        coarse_px_b=px[1],
        err_a_deg=sy._r(err[0], 3),
        err_b_deg=sy._r(err[1], 3),
        score_a=sy._r(found[0].score, 4),
        score_b=sy._r(found[1].score, 4),
        first=vs[i].camera,
        accepted=accepted,
    )
    if err[i] > sy.TRUE_DEG:
        again, _ = more_starts(lvs[i].px, pat)
        row["err_more_starts_deg"] = sy._r(ori.angle_deg(again.R_unit_ball, vs[i].R_unit_ball), 3)
        if accepted:
            su = sy.setup(distance)
            still = rd.make_marked_ball(
                shot.spec, su.geometry, rd.with_r0(BallPattern("dots"), np.eye(3))
            )
            r0 = still.orientation(vs[i].t_us).T @ vs[i].R_unit_ball
            rng = np.random.default_rng([shot.noise_seed, 12])
            rs = render_shot(shot, r0, kind, distance, rng)
            for name, k in (("all", 0), ("from", vs[i].flash)):
                c = rs.compare(rs.measure(k))
                row[f"{name}_outcome"] = c["outcome"]
                row[f"{name}_turned"] = f"{c['used_turned']}/{c['used']}"
                row[f"{name}_flashes_used"] = c["flashes_used"]
    return row


def run_anchors(*, count: int, seed: int = sy.SEED, workers: int = 1) -> list[dict[str, Any]]:
    """``count`` views; the kind and the distance change from view to view."""
    rows = sy.parallel(run_anchor_one, [(i, count, seed) for i in range(count)], workers)
    return [r for r in rows if r is not None]
