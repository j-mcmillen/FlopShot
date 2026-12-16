"""The option ``multi`` of the flash pattern study: the pattern of today in frame 0, and always
more camera frames after it, for each shot (no radar speed, no selection). Question of the
owner: do the later frames help the wedges and the chips, and do they keep the drivers and the
irons as good as today? Results ``software/docs/vision-flash-pattern-study/multi/``.

This is a study prototype, as option 3 (``opt3.py``). It uses the hook of option 3
(``opt3.render_and_analyse``): each frame is rendered as a one-frame synthetic session, the
frames of a shot are joined into one record (``opt3.join_frames``, any number of later frames)
and ``flopshot.analysis`` (no change) analyses the joined record.

Frame 0 is always ``common.TODAY`` (8 flashes, 1750 us apart). The frame period is the time
from the first flash of one frame to the first flash of the next frame. The owner relaxes the
eye-safety limits of docs/safety.md for this study (physical controls keep the eyes 100 mm or
more from the strobe), thus more than 8 flashes for each shot are permitted here. The firmware
limit of 16 flashes for each shot stays: a variant above it sets ``count_limit`` and the
report tells it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from flopshot.benchmark.compare import RecordOutcome
from flopshot.synth.constants import FLASH_COUNT_MAX
from flopshot.synth.study.flashpattern import opt3
from flopshot.synth.study.flashpattern.common import (
    TODAY,
    Frames,
    FrameSession,
    RunSpec,
    Variant,
    fixed,
    flash_count,
)

OPTION = "multi"

#: The frame period of the variants (us): the first flash of a frame to the first flash of the
#: next frame. An assumption: the minimum time between two camera triggers is not measured
#: (issue #42).
PERIOD_US = 16_000


def cache_dir(work_dir: Path) -> Path:
    """The folder that holds the cache of the rendered frames: the folder ``multi`` above
    ``work_dir`` (the session folders of ``common.run``), else ``work_dir``. All variants of
    this option share the cache (``opt3.cache_root`` of this folder): frame 0 (the pattern of
    today) and a later frame with the same flashes are rendered once."""
    for p in (work_dir, *work_dir.parents):
        if p.name == OPTION:
            return p
    return work_dir


def render_and_analyse(fs: FrameSession) -> list[RecordOutcome]:
    """The hook of the variants: ``opt3.render_and_analyse`` with the frame cache of this
    option (``cache_dir``)."""
    return opt3.render_and_analyse(replace(fs, work_dir=cache_dir(Path(fs.work_dir))))


def after_today(later: Sequence[int], frames: int, period_us: int = PERIOD_US) -> Frames:
    """The pattern of today in frame 0 and ``frames`` later frames, each with the offsets
    ``later`` from its own first flash; frame ``j`` starts ``j * period_us`` after the first
    flash of frame 0."""
    out = [tuple(int(v) for v in TODAY[0])]
    for j in range(1, int(frames) + 1):
        out.append(tuple(j * int(period_us) + int(v) for v in later))
    return tuple(out)


def multi(name: str, description: str, frames: Frames) -> Variant:
    """A fixed variant of this option (the hook of this module). A pattern above the firmware
    limit of 16 flashes gets ``count_limit`` = its count (study only)."""
    return fixed(
        name,
        OPTION,
        description,
        frames,
        render_and_analyse=render_and_analyse,
        count_limit=max(FLASH_COUNT_MAX, flash_count(frames)),
    )


#: A later frame of 4 flashes 4000 us apart (the frame of option 3; exposure 12 212 us, the step
#: 2^-6 s).
FOUR = (0, 4000, 8000, 12000)
#: A later frame of 2 flashes 6000 us apart (exposure 6212 us, the step 2^-7 s).
TWO = (0, 6000)

M_1X4 = after_today(FOUR, 1)
M_2X4 = after_today(FOUR, 2)
M_4X2 = after_today(TWO, 4)
M_3X4 = after_today(FOUR, 3)

MULTI_1X4 = multi(
    "multi-1x4",
    "Frame 0: the pattern of today (8 flashes, 1750 us). 1 later frame of 4 flashes 4000 us "
    "apart. Frame period 16 000 us. 12 flashes. No radar speed.",
    M_1X4,
)
MULTI_2X4 = multi(
    "multi-2x4",
    "Frame 0: the pattern of today. 2 later frames, each 4 flashes 4000 us apart. Frame period "
    "16 000 us. 16 flashes. No radar speed.",
    M_2X4,
)
MULTI_4X2 = multi(
    "multi-4x2",
    "Frame 0: the pattern of today. 4 later frames, each 2 flashes 6000 us apart. Frame period "
    "16 000 us. 16 flashes. No radar speed.",
    M_4X2,
)
MULTI_3X4 = multi(
    "multi-3x4",
    "Frame 0: the pattern of today. 3 later frames, each 4 flashes 4000 us apart. Frame period "
    "16 000 us. 20 flashes: above the firmware limit of 16. No radar speed.",
    M_3X4,
)

VARIANTS: tuple[Variant, ...] = (MULTI_1X4, MULTI_2X4, MULTI_4X2, MULTI_3X4)

#: The best variant (the matrix of the microphone starts), selected from the chips run.
BEST = MULTI_2X4

#: The full-swing sets and the shot count of the comparison with ``join-today``.
FULL_SETS = ("full-wedges", "full-irons", "full-driver")
FULL_COUNT = 50


def runs(variants: Sequence[Variant], best: Sequence[Variant]) -> tuple[RunSpec, ...]:
    """The runs of the option: each variant on the chips (radar start) and on the first 50 shots
    of the full-swing sets; the variants ``best`` also with the microphone starts."""
    vs = tuple(variants)
    mic: list[Variant] = []
    for v in best:
        if all(v.name != w.name for w in mic):
            mic.append(v)
    return (
        RunSpec(vs, timings=("radar",), sets=("chips",)),
        RunSpec(tuple(mic), timings=("mic", "mic-late"), sets=("chips",)),
        RunSpec(vs, timings=("radar",), sets=FULL_SETS, count=FULL_COUNT),
    )


RUNS: tuple[RunSpec, ...] = runs(VARIANTS, (BEST, MULTI_2X4))

__all__ = [
    "BEST",
    "FOUR",
    "FULL_COUNT",
    "FULL_SETS",
    "MULTI_1X4",
    "MULTI_2X4",
    "MULTI_3X4",
    "MULTI_4X2",
    "OPTION",
    "PERIOD_US",
    "RUNS",
    "TWO",
    "VARIANTS",
    "after_today",
    "cache_dir",
    "multi",
    "render_and_analyse",
]
