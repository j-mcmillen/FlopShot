"""Option 3 of the flash pattern study: two camera triggers (frames) for each shot (issue #42),
and the hybrid of the owner (a second frame only for a slow club). Contract
``software/docs/vision-flash-pattern-study/contract.md``; results
``software/docs/vision-flash-pattern-study/opt3/``.

This is a study prototype, not product support. The generator, the record writer and the app
have one frame for each shot. The hook ``render_and_analyse`` makes the two-frame record from
outside:

1. Render. For each frame ``j`` of the pattern, one one-frame synthetic session with the same
   shots, the same unit and the flashes of frame ``j`` (``flopshot.synth.session``, no change).
   Frame 0 has the noise seed of the one-frame session; frame 1 a seed made from it
   (``frame_seed``). The ball at rest is in a frame only if a flash of that frame comes before
   the launch (the render does this itself).
2. Join. For each shot: the record of frame 0, with a second ``FrameRecord`` (``frame`` = 1)
   in each camera: the image and ``flash_us`` of the record of frame 1. The controller record
   gets ``camera_trigger_us`` and ``frame_flash_us`` with two values (controller link section
   7.7). This is the form of shot record format section 5.4 for two camera triggers.
3. Analysis. ``flopshot.analysis.analyse_record`` (no change) on the joined record, with the
   input of the benchmark (``resolve_analysis("auto")``: the calibration provider of the
   synthetic sessions). The analysis already reads more than one frame: it detects each frame,
   associates each frame alone with its own flashes (section 8.2) and gives all positions with
   their flash times to the fit (section 8.4).

What is not the real product: the generator has no ambient light, thus the longer total
exposure of two frames is not in the images; the second frame comes from a second session (the
controller records of the two sessions are the same except the flashes).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import multiprocessing
import shutil
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.benchmark.compare import RecordOutcome
from flopshot.synth.session import RecordSpec, SessionSpec
from flopshot.synth.study.flashpattern.common import (
    TODAY,
    Frames,
    FrameSession,
    RunSpec,
    Variant,
    fixed,
    step_table,
)
from flopshot.synth.study.flashpattern.opt2 import FIXED_UNEQUAL

OPTION = "opt3"

#: The key of the noise seed of a later frame: ``[noise seed of frame 0, FRAME_KEY, frame]``.
FRAME_KEY = 42

_INDEX = "index.json"


# ---------------------------------------------------------------- the frames of a session


def frame_seed(noise_seed: int | None, frame: int) -> int | None:
    """The noise seed of frame ``frame`` of a shot: the seed of the one-frame session for frame
    0, a seed made from it for a later frame. None: no noise."""
    if noise_seed is None or frame == 0:
        return noise_seed
    rng = np.random.default_rng([int(noise_seed) & 0xFFFFFFFF, FRAME_KEY, int(frame)])
    return int(rng.integers(0, 2**31))


def frame_spec(fs: FrameSession, frame: int) -> tuple[SessionSpec, tuple[int, ...]]:
    """The one-frame session of frame ``frame``: the shots that have this frame, each with the
    flashes of the frame (as frame 0 of the generator) and the noise seed of ``frame_seed``.
    Also the position of each of its records in ``fs.shots``."""
    items: list[RecordSpec] = []
    where: list[int] = []
    for k, shot in enumerate(fs.shots):
        if frame >= len(shot.flashes):
            continue
        pattern = replace(shot.flashes[frame], frame=0)
        seed = frame_seed(shot.noise_seed, frame)
        rec = shot.record
        items.append(replace(rec, pattern=pattern, seed=seed, noise=seed is not None))
        where.append(k)
    spec = replace(fs.spec, items=tuple(items), name=f"{fs.spec.name}-f{frame}")
    return spec, tuple(where)


def record_key(fs: FrameSession, item: RecordSpec) -> str:
    """The key of one rendered frame record: the inputs of its render (the set, the distance,
    the image size, the session seed, the shot, the flashes and the noise seed). Two frames
    with the same key have the same images, in any session (the noise seed of each record is
    explicit)."""
    p = item.pattern
    data = [
        fs.set_name,
        round(float(fs.distance_m), 4),
        [[fs.spec.rig.model(c).width_px, fs.spec.rig.model(c).height_px] for c in ("a", "b")],  # type: ignore[arg-type]
        int(fs.spec.seed),
        float(item.shot.launch_us),
        int(p.first_us),
        list(p.offsets()),
        int(p.width_us),
        item.seed,
        bool(item.noise),
    ]
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()[:24]


def cache_root(work_dir: Path) -> Path:
    """The folder of the rendered frame records of the option: the folder ``opt3`` above
    ``work_dir`` (the session folders of ``common.run``), else ``work_dir``. The variants share
    it: a frame with the same inputs (for example frame 0 of the pattern of today in a hybrid)
    is rendered once."""
    for p in (work_dir, *work_dir.parents):
        if p.name == OPTION:
            return p / "_frames"
    return work_dir / "_frames"


def render_frames(fs: FrameSession, pool: Any = None) -> list[list[tuple[str, int]]]:
    """Render the frames of each shot of ``fs`` that are not in the cache (one one-frame
    session for each frame number, with the missing records only); give for each shot the
    (session folder, record number) of each of its frames."""
    from flopshot.synth.session import write_session

    root = cache_root(Path(fs.work_dir))
    root.mkdir(parents=True, exist_ok=True)
    index_path = root / _INDEX
    index: dict[str, list[Any]] = (
        json.loads(index_path.read_text(encoding="utf-8")) if index_path.is_file() else {}
    )
    n = max(len(s.flashes) for s in fs.shots)
    keys: list[list[str]] = [[] for _ in fs.shots]
    for j in range(n):
        spec, where = frame_spec(fs, j)
        missing: list[RecordSpec] = []
        missing_keys: list[str] = []
        for item, k in zip(spec.items, where, strict=True):
            key = record_key(fs, item)
            keys[k].append(key)
            known = index.get(key)
            if known is not None and (root / known[0]).is_dir():
                continue
            if key not in missing_keys:
                missing.append(item)
                missing_keys.append(key)
        if not missing:
            continue
        batch = replace(spec, items=tuple(missing))
        name = hashlib.sha256("".join(missing_keys).encode()).hexdigest()[:16]
        folder = root / name
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
        session = write_session(batch, folder, pool=pool)
        rel = Path(session.folder).relative_to(root).as_posix()
        for number, key in enumerate(missing_keys, start=1):
            index[key] = [rel, number]
        tmp = index_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(index, sort_keys=True), encoding="utf-8")
        tmp.replace(index_path)
    return [[(str(root / index[key][0]), int(index[key][1])) for key in ks] for ks in keys]


# ---------------------------------------------------------------- the joined record


def join_frames(record0: Any, later: Sequence[Any]) -> Any:
    """The record of frame 0 with the frames of the later records (one frame each, read with
    their images) as frames 1, 2, ... of each camera, and ``camera_trigger_us`` and
    ``frame_flash_us`` of all frames in the controller record."""
    cameras = {}
    for cam, crec in record0.cameras.items():
        frames = list(crec.frames)
        for j, rec in enumerate(later, start=1):
            other = rec.cameras.get(cam)
            for fr in other.frames if other is not None else ():
                if fr.frame == 0:
                    frames.append(replace(fr, frame=j, file=None))
        cameras[cam] = replace(crec, frames=frames)
    ctrl = dict(record0.controller_record or {})
    triggers = [ctrl.get("camera_us")]
    flash_lists = [list(ctrl.get("flash_us") or [])]
    for rec in later:
        c = rec.controller_record or {}
        triggers.append(c.get("camera_us"))
        flash_lists.append(list(c.get("flash_us") or []))
    ctrl["camera_trigger_us"] = triggers
    ctrl["frame_flash_us"] = flash_lists
    ctrl["flash_us"] = [v for fl in flash_lists for v in fl]
    return replace(record0, cameras=cameras, controller_record=ctrl)


def analyse_shot(
    folder0: str, number0: int, later: Sequence[tuple[str, int]], set_name: str
) -> RecordOutcome:
    """The analysis of one shot (runs in a process of the pool): the record ``number0`` of the
    frame 0 session, joined with the records of the later frames, through
    ``flopshot.analysis.analyse_record`` with the input of the benchmark."""
    from flopshot.benchmark.interface import centre_floor, resolve_analysis
    from flopshot.storage import names
    from flopshot.storage.reader import read_session, read_shot
    from flopshot.synth.truth import read_truth

    analysis = resolve_analysis("auto")
    data = read_session(Path(folder0))
    ref = next(r for r in data.records if r.number == number0 and r.kind == names.SHOT)
    truth = read_truth(ref.path)
    record = read_shot(ref.path, load_images=True)
    others = []
    for folder, number in later:
        d = read_session(Path(folder))
        r = next(x for x in d.records if x.number == number and x.kind == names.SHOT)
        others.append(read_shot(r.path, load_images=True))
    joined = join_frames(record, others) if others else record
    inp = analysis.make_input(data, ref.path, joined)
    error = None
    result = None
    try:
        result = analysis.analyse(inp, None)
    except Exception as exc:  # the benchmark catches it too (vision-design.md section 4.3)
        error = f"{type(exc).__name__}: {exc}"
    distance = (truth.get("geometry") or {}).get("distance_m")
    return RecordOutcome(
        set_name=set_name,
        session=data.info.name,
        session_id=data.info.session_id,
        record=number0,
        club=record.labels.club if record.labels is not None else None,
        distance_m=float(distance) if isinstance(distance, int | float) else None,
        truth=truth,
        result=result,
        error=error,
        floor_px=centre_floor(inp),
    )


def render_and_analyse(fs: FrameSession) -> list[RecordOutcome]:
    """The hook of the two-frame variants (``common.FrameSession``): render each frame as a
    one-frame session (``render_frames``), join the frames of each shot, and analyse the joined
    record."""
    from flopshot.synth.parallel import RenderPool

    with contextlib.ExitStack() as stack:
        pool = stack.enter_context(RenderPool(fs.workers)) if fs.workers > 1 else None
        where = render_frames(fs, pool)
    tasks = [(f[0][0], f[0][1], tuple(f[1:]), fs.set_name) for f in where]
    if fs.workers <= 1:
        return [analyse_shot(*t) for t in tasks]
    ctx = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max_workers=fs.workers, mp_context=ctx) as ex:
        return list(ex.map(analyse_shot, *zip(*tasks, strict=True), chunksize=4))


# ---------------------------------------------------------------- the variants


def two(frame0: Sequence[int], frame1: Sequence[int], period_us: int) -> Frames:
    """A two-frame pattern: the offsets of each frame from its own first flash, and the frame
    period (first flash of frame 0 to first flash of frame 1)."""
    f0 = tuple(int(v) for v in frame0)
    f1 = tuple(int(period_us) + int(v) for v in frame1)
    return (f0, f1)


#: The flashes of one frame: 4 flashes, 4000 us apart. Exposure 200 + 12000 + 12 = 12 212 us:
#: the step 2^-6 s (15 625 us), as today. Screened against 3 x 7000, 5 x 3000, 6 x 2500 and
#: 8 x 1750 + 4 x 4000 (report.md section 1).
FRAME = (0, 4000, 8000, 12000)

ALWAYS_16 = two(FRAME, FRAME, 16_000)
ALWAYS_20 = two(FRAME, FRAME, 20_000)

#: The upper club speed limit (m/s) of the two-frame step of the hybrid. Faster: one frame with
#: the pattern of today. Selected from the shots of the ``always`` run (report.md section 1).
HYBRID_LIMIT_MPS = 24.0

#: The fallback ``fixed-unequal``: the pattern of option 2 (join step). The case
#: ``absent-fixed-unequal`` gives the same one-frame pattern to each shot, thus its rows are the
#: rows of ``opt2-mix8`` in the tables of option 2. It is not run again here.

ALWAYS_16_VARIANT = fixed(
    "opt3-always-p16",
    OPTION,
    "Two frames for each shot, each 4 flashes 4000 us apart; frame period 16 000 us. "
    "No radar speed.",
    ALWAYS_16,
    render_and_analyse=render_and_analyse,
)
ALWAYS_20_VARIANT = fixed(
    "opt3-always-p20",
    OPTION,
    "Two frames for each shot, each 4 flashes 4000 us apart; frame period 20 000 us. "
    "No radar speed.",
    ALWAYS_20,
    render_and_analyse=render_and_analyse,
)
HYBRID_VARIANT = step_table(
    "opt3-hybrid-p16",
    OPTION,
    f"The hybrid of the owner: club speed below {HYBRID_LIMIT_MPS:g} m/s gives two frames "
    "(each 4 flashes 4000 us apart, frame period 16 000 us); a faster club gives one frame "
    "with the pattern of today (8 flashes, 1750 us). Fallback slowest: two frames for each "
    "shot (= opt3-always-p16). Fallback fixed-unequal: the pattern opt2-mix8 in one frame.",
    [(HYBRID_LIMIT_MPS, ALWAYS_16), (math.inf, TODAY)],
    fallbacks={"fixed-unequal": FIXED_UNEQUAL},
    render_and_analyse=render_and_analyse,
)

#: A control, not an option: the 8 flashes of ``opt3-always-p16`` (4000 us apart) in ONE
#: exposure (one camera trigger, 28 212 us, the step 2^-5 s). It tells what the second camera
#: trigger adds to the same flash times. It goes through the one-frame path of the common code.
ONE_FRAME_CONTROL = fixed(
    "opt3-oneframe-8x4000",
    OPTION,
    "Control: the flash times of opt3-always-p16 (8 flashes, 4000 us apart) in one frame "
    "(one camera trigger). No radar speed.",
    ((0, 4000, 8000, 12000, 16000, 20000, 24000, 28000),),
)

VARIANTS: tuple[Variant, ...] = (
    ALWAYS_16_VARIANT,
    ALWAYS_20_VARIANT,
    HYBRID_VARIANT,
    ONE_FRAME_CONTROL,
)

#: The best ``always`` variant (the matrix of the microphone starts and the control sets).
BEST_ALWAYS = ALWAYS_16_VARIANT

RUNS: tuple[RunSpec, ...] = (
    # 1. Both frame periods, chips, radar start.
    RunSpec((ALWAYS_16_VARIANT, ALWAYS_20_VARIANT), timings=("radar",), sets=("chips",)),
    # 1b. The control: the same flash times in one frame.
    RunSpec((ONE_FRAME_CONTROL,), timings=("radar",), sets=("chips",)),
    # 2. The microphone starts (all flashes after the impact), the best always variant.
    RunSpec((BEST_ALWAYS,), timings=("mic", "mic-late"), sets=("chips",)),
    # 3. The hybrid with the radar speed. absent-today is the reference row, absent-slowest is
    # opt3-always-p16, absent-fixed-unequal comes from option 2: not run here.
    RunSpec(
        (HYBRID_VARIANT,),
        timings=("radar",),
        radar_cases=("exact", "err10", "err20"),
        sets=("chips",),
    ),
    # 4. The control sets.
    RunSpec((BEST_ALWAYS,), sets=("full-wedges", "full-driver"), count=10),
    RunSpec(
        (HYBRID_VARIANT,),
        radar_cases=("exact", "err20"),
        sets=("full-wedges", "full-driver"),
        count=10,
    ),
)

__all__ = [
    "ALWAYS_16",
    "ALWAYS_20",
    "BEST_ALWAYS",
    "FRAME",
    "FRAME_KEY",
    "HYBRID_LIMIT_MPS",
    "ONE_FRAME_CONTROL",
    "OPTION",
    "RUNS",
    "VARIANTS",
    "analyse_shot",
    "cache_root",
    "frame_seed",
    "frame_spec",
    "join_frames",
    "record_key",
    "render_and_analyse",
    "render_frames",
    "two",
]
