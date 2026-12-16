"""The common code of the flash pattern study (issues #98 and #286).

The contract of the study is ``software/docs/vision-flash-pattern-study/contract.md``. This
module is section 8 of the contract. The agents of the options add their variants in their own
modules (``opt1.py``, ``opt2.py``, ``opt3.py``) and do not change this module.

What this module has:

- ``ShotContext``, ``Variant`` and ``step_table`` (a variant from a table of club speed steps).
- The timing model (contract section 2): ``first_flash_us``.
- The radar speed model (contract section 3): ``radar_error``, ``club_speed_seen``.
- The limits of a pattern (contract section 4): ``pattern_problems``, ``in_safety_2_4``.
- The sessions of a variant (``build_session``): the code of ``flopshot.synth.sets.build`` with
  the pattern of the variant in place of the pattern of the profile.
- The render and the analysis (``run``): one frame through ``flopshot.synth.session`` and
  ``flopshot.benchmark.runner``; more than one frame through the hook
  ``Variant.render_and_analyse`` (see ``FrameSession``).
- The metrics (contract section 6) and the three CSV files (contract section 7):
  ``variants.csv``, ``shots.csv``, ``summary.csv``. The same inputs give the same bytes.

Words: a **pattern** is the flashes of one shot: a tuple of frames, each frame a tuple of
offsets in us from the first flash of the shot (``Frames``). One frame: ``((0, 1750, ...),)``.
The offsets of a later frame are also from the first flash of the shot (not of the frame).

Example (an option module)::

    from flopshot.synth.study.flashpattern.common import RunSpec, Variant, equal, step_table

    VARIANTS = (
        step_table("opt1-table2", "opt1", "Two steps.",
                   [(12.0, equal(6, 4000)), (float("inf"), equal(8, 1750))]),
    )
    RUNS = (RunSpec(VARIANTS, timings=("radar",), radar_cases=("exact",),
                    sets=("chips",), distances=(0.5, 0.7)),)

Then ``uv run python -m flopshot.synth.study.flashpattern opt1 --work <folder>``.
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import math
import multiprocessing
import shutil
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.benchmark import vision4
from flopshot.benchmark.compare import RecordOutcome, compare_record
from flopshot.benchmark.targets import TARGETS
from flopshot.core.exposure import min_log2_for_us
from flopshot.synth.constants import (
    FLASH_COUNT_MAX,
    FLASH_GAP_MIN_US,
    FLASH_SEQUENCE_MAX_US,
    FLASH_WIDTH_DEFAULT_US,
)
from flopshot.synth.flash import FlashPattern
from flopshot.synth.flight import ShotSpec
from flopshot.synth.session import RecordSpec, SessionSpec, record_seed
from flopshot.synth.sets import plan as plans
from flopshot.synth.sets.build import session_seed, session_spec
from flopshot.synth.sets.plan import ShotPlan

Frames = tuple[tuple[int, ...], ...]
"""A pattern: the offsets (us, from the first flash of the shot) of each frame."""

# ---------------------------------------------------------------- constants of the contract

#: The unit of the study (contract section 1): the cameras and the placement only.
PROFILE = "measured"
#: The image scale (contract section 1).
SCALE = 1.0
#: The size of each set (contract section 1): the main set full, the control sets ci.
SET_SIZES: dict[str, str] = {"chips": "full", "full-wedges": "ci", "full-driver": "ci"}
DISTANCES_M: tuple[float, ...] = (0.5, 0.7)

#: The timing cases (contract section 2), in the order of the tables.
TIMINGS: tuple[str, ...] = ("radar", "mic", "mic-late")
#: Radar start: the lead from the image time of the first flash to the impact is
#: ``RADAR_LEAD_MAX_US - phase * RADAR_LEAD_SPAN_US`` (1850 us to 3400 us).
RADAR_LEAD_MAX_US = 3400.0
RADAR_LEAD_SPAN_US = 1550.0
#: Microphone starts: the start of the first flash after the impact.
MIC_DELAY_US: dict[str, int] = {"mic": 3200, "mic-late": 8000}

#: The radar cases (contract sections 3 and 7), in the order of the tables.
RADAR_CASES: tuple[str, ...] = (
    "exact",
    "err10",
    "err20",
    "absent-today",
    "absent-slowest",
    "absent-fixed-unequal",
    "none",
)
#: The error limit of each error case.
RADAR_ERROR_LIMIT: dict[str, float] = {"exact": 0.0, "err10": 0.10, "err20": 0.20}
#: The key of the random generator of the radar error: ``[set seed, RADAR_KEY, shot index]``.
RADAR_KEY = 286
#: The three fallbacks (owner decision 8).
FALLBACKS: tuple[str, ...] = ("today", "slowest", "fixed-unequal")

#: The pattern of today: 8 flashes, 1750 us apart (the profile ``measured``).
TODAY: Frames = (tuple(i * 1750 for i in range(8)),)

#: Exposure (contract section 6): the flash delay of the controller and the flash width.
FLASH_DELAY_US = 200
FLASH_WIDTH_US = FLASH_WIDTH_DEFAULT_US
#: The ambient factor is the exposure step / this time (2^-6 s, the step of today).
AMBIENT_REF_US = 15_625.0
#: docs/safety.md section 2.4: 8 flashes or fewer, 1500 us or more apart.
SAFETY_FLASHES_MAX = 8
SAFETY_PERIOD_MIN_US = 1500

#: The diameter of the ball (m) for the step in ball diameters.
BALL_DIAMETER_M = 0.04267
#: The speed bands of the summary (m/s): the lower limit is in the band; the last band also
#: has its upper limit.
BANDS: tuple[tuple[int, int], ...] = (
    (5, 9),
    (9, 13),
    (13, 17),
    (17, 21),
    (21, 25),
    (25, 29),
    (29, 33),
)
#: The three values of the comparison (the values of Vision 4).
KEYS: tuple[str, ...] = vision4.KEYS


# ---------------------------------------------------------------- the interface


@dataclass(frozen=True)
class ShotContext:
    """One shot of one run. ``club_speed_seen_mps`` is what the firmware knows (None: no radar
    speed). The other speeds and the spin are the truth: only for the metrics, a variant must not
    use them."""

    index: int  # shot index in the set (from 0)
    set_name: str
    distance_m: float
    timing: str  # "radar", "mic", "mic-late"
    radar_case: str  # RADAR_CASES
    club_speed_seen_mps: float | None
    ball_speed_mps: float  # truth
    club_speed_mps: float  # truth
    spin_rate_rpm: float  # truth
    phase: float  # ShotPlan.phase
    impact_us: float  # ShotSpec.impact_us (controller time)
    first_us: int  # the start of the first flash of the shot (controller time)
    frames: Frames  # the pattern of this shot


@dataclass(frozen=True)
class Variant:
    """One variant of an option.

    - ``select``: the club speed that the firmware knows (or None) to the pattern.
    - ``all_patterns``: each pattern that ``select`` can give (for the variant table).
    - ``extra_delay_us``: a fixed delay before the first flash, for each shot (0 or more).
    - ``uses_radar``: True if ``select`` uses the club speed. Such a variant runs with the radar
      cases; a variant without it runs with the case ``none`` only.
    - ``steps``: the mapping table, if the variant is a table (``step_table`` sets it): the
      upper club speed limit (m/s, ascending, the last one ``inf``) and the pattern of each
      step. The fallback ``slowest`` is the pattern of the first step.
    - ``fallbacks``: patterns of fallbacks by name (``"fixed-unequal"``, also ``"today"`` or
      ``"slowest"`` to replace the common value). ``today`` is ``TODAY`` if not given.
    - ``render_and_analyse``: the hook for patterns with more than one frame (see
      ``FrameSession``). None: one frame only.
    - ``count_limit``: the largest flash count of a pattern (``FLASH_COUNT_MAX`` of the firmware).
      Only a study variant that measures a pattern above the firmware limit sets more (``multi``).
    """

    name: str
    option: str
    description: str
    select: Callable[[float | None], Frames]
    all_patterns: tuple[Frames, ...]
    extra_delay_us: int = 0
    uses_radar: bool = False
    steps: tuple[tuple[float, Frames], ...] = ()
    fallbacks: Mapping[str, Frames] = field(default_factory=dict)
    render_and_analyse: Callable[[FrameSession], Sequence[RecordOutcome]] | None = None
    count_limit: int = FLASH_COUNT_MAX

    def __post_init__(self) -> None:
        if not self.name.startswith(self.option):
            raise ValueError(f"the variant name {self.name!r} must start with {self.option!r}")
        if self.extra_delay_us < 0:
            raise ValueError("extra_delay_us must be 0 or more")
        if not self.all_patterns:
            raise ValueError("all_patterns must have one pattern or more")
        for frames in (*self.all_patterns, *self.fallbacks.values()):
            problems = pattern_problems(frames, count_max=self.count_limit)
            if problems:
                raise ValueError(f"{self.name}: {frames}: {'; '.join(problems)}")
            if len(frames) > 1 and self.render_and_analyse is None:
                raise ValueError(f"{self.name}: more than one frame needs render_and_analyse")

    def fallback(self, name: str) -> Frames:
        """The pattern of the fallback ``name`` (``FALLBACKS``)."""
        if name in self.fallbacks:
            return self.fallbacks[name]
        if name == "today":
            return TODAY
        if name == "slowest" and self.steps:
            return self.steps[0][1]
        raise ValueError(f"{self.name}: no pattern for the fallback {name!r}")

    def pattern_text(self) -> str:
        """The column ``pattern`` of ``variants.csv`` (contract section 7)."""
        if self.steps:
            return ";".join(f"{_limit_text(lim)}:{frames_text(f)}" for lim, f in self.steps)
        return ";".join(frames_text(f) for f in self.all_patterns)


def equal(count: int, interval_us: int) -> Frames:
    """One frame of ``count`` flashes ``interval_us`` apart."""
    return (tuple(i * int(interval_us) for i in range(int(count))),)


def fixed(name: str, option: str, description: str, frames: Frames, **kw: Any) -> Variant:
    """A variant with one fixed pattern (no radar speed)."""
    return Variant(name, option, description, lambda _speed: frames, (frames,), **kw)


def step_table(
    name: str,
    option: str,
    description: str,
    steps: Sequence[tuple[float, Frames]],
    **kw: Any,
) -> Variant:
    """A variant from a mapping table (contract section 3): ``steps`` is (upper club speed limit
    in m/s, pattern), ascending; the last limit must be ``inf``. A club speed below the limit of
    a step (and not below the limit of the step before) gives the pattern of the step. A club
    speed of None gives the pattern of today; but the common code gives the fallback of the
    radar case and does not call ``select`` with None for a variant that uses the radar."""
    table = tuple((float(lim), tuple(tuple(int(v) for v in fr) for fr in f)) for lim, f in steps)
    if not table or table[-1][0] != math.inf:
        raise ValueError("the last step must have the limit inf")
    if len(table) > 4:
        raise ValueError("a table has 4 steps or fewer (contract section 3)")
    if any(a[0] >= b[0] for a, b in zip(table, table[1:], strict=False)):
        raise ValueError("the limits must increase")
    fallbacks = dict(kw.pop("fallbacks", {}))

    def select(speed: float | None) -> Frames:
        if speed is None:
            return TODAY
        for lim, frames in table:
            if speed < lim:
                return frames
        return table[-1][1]

    patterns = tuple(dict.fromkeys(f for _lim, f in table))
    return Variant(
        name,
        option,
        description,
        select,
        patterns,
        uses_radar=True,
        steps=table,
        fallbacks=fallbacks,
        **kw,
    )


@dataclass(frozen=True)
class RunSpec:
    """One call of ``run`` (the arguments other than the folders). An option module has
    ``RUNS``: a tuple of these; the command runs them in their order."""

    variants: tuple[Variant, ...]
    timings: tuple[str, ...] = ("radar",)
    radar_cases: tuple[str, ...] = ("none",)
    sets: tuple[str, ...] = ("chips",)
    distances: tuple[float, ...] = DISTANCES_M
    #: The number of shots of each set. None: the number of the size of the set (chips: 100;
    #: a control set: 2). The contract gives 10 for the control sets.
    count: int | None = None


# ---------------------------------------------------------------- timing and radar models


def first_flash_us(
    timing: str,
    impact_us: float,
    phase: float,
    *,
    extra_delay_us: int = 0,
    width_us: int = FLASH_WIDTH_US,
) -> int:
    """The start of the first flash of the shot (controller time, contract section 2).

    ``radar``: the image time of the first flash (start + width / 2) is ``lead_us`` before the
    impact, ``lead_us = 3400 - phase * 1550``. This is the arithmetic of
    ``flopshot.synth.sets.profiles.pattern`` (the image time of the first flash after the
    impact is ``100 + phase * 1550`` after the impact, 2 flashes of 1750 us before it), thus
    the reference pattern gives exactly the flash times of the profile ``measured``.
    ``mic``, ``mic-late``: the start of the first flash is 3200 us or 8000 us after the impact.
    ``extra_delay_us`` comes after these times."""
    if timing == "radar":
        first_after = 100.0 + phase * RADAR_LEAD_SPAN_US
        t = impact_us + first_after - width_us / 2.0
        start = round(t - (RADAR_LEAD_MAX_US + 100.0))
    elif timing in MIC_DELAY_US:
        start = round(impact_us + MIC_DELAY_US[timing])
    else:
        raise ValueError(f"unknown timing {timing!r}; the timings: {', '.join(TIMINGS)}")
    return int(start) + int(extra_delay_us)


def radar_error(set_name: str, index: int, radar_case: str) -> float:
    """The relative error ``e`` of the club speed of the radar (contract section 3). One uniform
    value ``u`` of ``numpy.random.default_rng([set seed, 286, index])``, ``e = limit (2u - 1)``.
    The set seed of ``chips`` is 72101, as the contract tells."""
    limit = RADAR_ERROR_LIMIT[radar_case]
    u = float(np.random.default_rng([plans.SETS[set_name].seed, RADAR_KEY, index]).uniform())
    return limit * (2.0 * u - 1.0)


def club_speed_seen(set_name: str, index: int, radar_case: str, club_mps: float) -> float | None:
    """What the firmware knows: the club speed with the error of the case; None for an absent
    case or ``none``."""
    if radar_case not in RADAR_ERROR_LIMIT:
        return None
    return club_mps * (1.0 + radar_error(set_name, index, radar_case))


def radar_cases_of(variant: Variant, timing: str, radar_cases: Sequence[str]) -> tuple[str, ...]:
    """The radar cases of one variant and timing: ``none`` for a variant without the radar; for a
    microphone start only the absent cases (the firmware has no radar speed)."""
    bad = [c for c in radar_cases if c not in RADAR_CASES]
    if bad:
        raise ValueError(f"unknown radar cases: {', '.join(bad)}")
    if not variant.uses_radar:
        return ("none",)
    out = [c for c in radar_cases if c != "none"]
    if timing != "radar":
        out = [c for c in out if c.startswith("absent-")]
    return tuple(out)


def shot_frames(variant: Variant, radar_case: str, seen: float | None) -> Frames:
    """The pattern of one shot."""
    if radar_case.startswith("absent-"):
        return variant.fallback(radar_case.removeprefix("absent-"))
    return variant.select(seen)


# ---------------------------------------------------------------- limits of a pattern


def _flat(frames: Frames) -> list[int]:
    return sorted(v for fr in frames for v in fr)


def pattern_problems(
    frames: Frames, *, width_us: int = FLASH_WIDTH_US, count_max: int = FLASH_COUNT_MAX
) -> list[str]:
    """The faults of a pattern against the firmware rules (contract section 4; controller link
    section 7.7), for all flashes of the shot together: ``count_max`` (16) flashes or fewer,
    400 us or more from the end of one flash to the start of the next, 500 ms or less from the
    first flash to the last flash, the first offset 0 and the offsets of each frame increasing.
    With more than one frame: the exposure step of each frame (``frame_exposure``) must end
    before the first flash of the next frame (the next camera trigger comes ``FLASH_DELAY_US``
    before it). An empty list: no fault."""
    out: list[str] = []
    if not frames or any(len(fr) == 0 for fr in frames):
        return ["a pattern needs one flash or more in each frame"]
    if frames[0][0] != 0:
        out.append("the first offset must be 0")
    for k, fr in enumerate(frames):
        if any(b <= a for a, b in zip(fr, fr[1:], strict=False)):
            out.append(f"the offsets of frame {k} must increase")
    for a, b in zip(frames, frames[1:], strict=False):
        if b[0] <= a[-1]:
            out.append("each frame must start after the last flash of the frame before")
    flat = _flat(frames)
    if len(flat) > count_max:
        out.append(f"{len(flat)} flashes: {count_max} or fewer")
    gaps = [b - a - width_us for a, b in zip(flat, flat[1:], strict=False)]
    if gaps and min(gaps) < FLASH_GAP_MIN_US:
        out.append(f"a gap of {min(gaps)} us: {FLASH_GAP_MIN_US} us or more")
    if flat[-1] + width_us > FLASH_SEQUENCE_MAX_US:
        out.append(
            f"{flat[-1] + width_us} us from the first flash: {FLASH_SEQUENCE_MAX_US} or less"
        )
    for k in range(len(frames) - 1):
        step = 2.0 ** frame_exposure(frames, k)[1] * 1e6
        trigger_next = frames[k + 1][0] - FLASH_DELAY_US
        trigger = frames[k][0] - FLASH_DELAY_US
        if trigger + step > trigger_next:
            out.append(f"the exposure of frame {k} ends after the trigger of frame {k + 1}")
    return out


def flash_count(frames: Frames) -> int:
    return sum(len(fr) for fr in frames)


def intervals(frames: Frames) -> list[int]:
    """The intervals (start to start, us) of consecutive flashes of the shot, all frames."""
    flat = _flat(frames)
    return [b - a for a, b in zip(flat, flat[1:], strict=False)]


def gap_min_us(frames: Frames) -> int | None:
    """The smallest interval (start to start) of the shot; None for one flash."""
    iv = intervals(frames)
    return min(iv) if iv else None


def span_us(frames: Frames) -> int:
    """The first flash to the last flash (start to start)."""
    flat = _flat(frames)
    return flat[-1] - flat[0]


def in_safety_2_4(frames: Frames) -> bool:
    """True if the pattern is in the range of docs/safety.md section 2.4 (8 flashes or fewer,
    1500 us or more apart), all flashes of the shot together."""
    g = gap_min_us(frames)
    return flash_count(frames) <= SAFETY_FLASHES_MAX and (g is None or g >= SAFETY_PERIOD_MIN_US)


def frame_exposure(frames: Frames, k: int) -> tuple[int, int]:
    """The exposure of frame ``k`` (contract section 6): ``FLASH_DELAY_US`` + the offset of the
    last flash of the frame from the first flash of the frame + the flash width; and the
    smallest integer ``log2 s`` step that contains it (#222, ``flopshot.core.exposure``)."""
    fr = frames[k]
    us = FLASH_DELAY_US + (fr[-1] - fr[0]) + FLASH_WIDTH_US
    return us, min_log2_for_us(us)


def exposure(frames: Frames) -> tuple[tuple[int, ...], tuple[int, ...], float]:
    """The exposure (us) and the ``log2 s`` step of each frame, and the ambient factor: the sum
    of the steps (us) / 15 625 us."""
    per = [frame_exposure(frames, k) for k in range(len(frames))]
    ambient = sum(2.0**lg * 1e6 for _us, lg in per) / AMBIENT_REF_US
    return tuple(us for us, _ in per), tuple(lg for _, lg in per), ambient


def longest(patterns: Iterable[Frames]) -> Frames:
    """The pattern of the largest ambient factor (then the largest exposure, then the first)."""
    best: Frames | None = None
    key: tuple[float, int] | None = None
    for p in patterns:
        us, _lg, amb = exposure(p)
        k = (amb, sum(us))
        if key is None or k > key:
            best, key = p, k
    if best is None:
        raise ValueError("no pattern")
    return best


def frames_text(frames: Frames) -> str:
    """The offsets separated by spaces, the frames separated by ``|``."""
    return "|".join(" ".join(str(v) for v in fr) for fr in frames)


def _limit_text(lim: float) -> str:
    return "inf" if math.isinf(lim) else f"{lim:.1f}"


# ---------------------------------------------------------------- step and turn of one shot


def moving_intervals(frames: Frames, first_us: int, impact_us: float) -> list[int]:
    """The intervals (us) between two consecutive flashes of one frame whose two image times
    (start + width / 2) are after the impact: the steps of the ball in flight."""
    out: list[int] = []
    for fr in frames:
        t = [first_us + v + FLASH_WIDTH_US / 2.0 for v in fr]
        out += [fr[i + 1] - fr[i] for i in range(len(fr) - 1) if t[i] > impact_us]
    return out


def step_d(ball_mps: float, interval_us: float) -> float:
    """The step of the ball between two images, in ball diameters."""
    return ball_mps * interval_us * 1e-6 / BALL_DIAMETER_M


def turn_deg(spin_rpm: float, interval_us: float) -> float:
    """The turn of the ball between two images, in degrees."""
    return spin_rpm / 60.0 * 360.0 * interval_us * 1e-6


# ---------------------------------------------------------------- sessions


@dataclass(frozen=True)
class BuiltSession:
    """The session of one variant, timing, radar case, set and distance. ``spec``: the
    one-frame session (the generator form); for more than one frame its records have the
    pattern of frame 0. ``contexts``: one for each shot, in the order of the records."""

    variant: Variant
    set_name: str
    size: str
    distance_m: float
    timing: str
    radar_case: str
    spec: SessionSpec
    contexts: tuple[ShotContext, ...]
    patterns: tuple[tuple[FlashPattern, ...], ...]  # for each shot, one FlashPattern per frame
    shot_plans: tuple[ShotPlan, ...]  # the shot plans of the set, in the same order
    scale: float = SCALE

    @property
    def frames(self) -> int:
        return max(len(c.frames) for c in self.contexts)

    def digest(self) -> str:
        """A hash of the inputs of the render (for the work folder)."""
        data = {
            "set": self.set_name,
            "size": self.size,
            "distance_m": self.distance_m,
            "seed": self.spec.seed,
            "scale": self.scale,
            "shots": [
                [p.first_us, list(p.offsets()), p.frame, p.width_us]
                for ps in self.patterns
                for p in ps
            ],
            "launch": [it.shot.launch_us for it in self.spec.items],
        }
        text = json.dumps(data, sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()[:16]


def flash_pattern(first_us: int, offsets: Sequence[int], frame: int = 0) -> FlashPattern:
    """A ``FlashPattern``: equal intervals as ``count`` and ``period_us`` (the form of a
    record of today), other intervals as ``offsets_us``. ``offsets`` from the first flash of
    this frame."""
    offs = tuple(int(v) for v in offsets)
    iv = {b - a for a, b in zip(offs, offs[1:], strict=False)}
    if len(iv) <= 1:
        period = iv.pop() if iv else 1500
        return FlashPattern(
            first_us=first_us,
            count=len(offs),
            period_us=period,
            width_us=FLASH_WIDTH_US,
            frame=frame,
        )
    return FlashPattern(first_us=first_us, offsets_us=offs, width_us=FLASH_WIDTH_US, frame=frame)


def build_session(
    variant: Variant,
    set_name: str,
    distance_m: float,
    timing: str,
    radar_case: str,
    *,
    size: str | None = None,
    count: int | None = None,
    scale: float = SCALE,
) -> BuiltSession:
    """The session of a variant: ``flopshot.synth.sets.build.session_spec`` (profile
    ``measured``, the noise seed of the contract), then the pattern of the variant in each
    record in place of the pattern of the profile. A set with objects (a club head) is refused:
    the objects of a record depend on the pattern. ``size``: None gives ``SET_SIZES``.
    ``count``, ``scale``: other values only for the tests."""
    size = size or SET_SIZES.get(set_name, "full")
    sessions = plans.plan_set(set_name, size, count)
    if len(sessions) != 1:
        raise ValueError(f"{set_name}: the study uses sets of one session")
    sp = sessions[0]
    if sp.objects != "none":
        raise ValueError(f"{set_name}: a set with objects is not supported")
    seed = session_seed(set_name, PROFILE, distance_m, 0)
    base = session_spec(
        set_name, sp, profile=PROFILE, distance_m=distance_m, scale=scale, seed=seed
    )
    items: list[RecordSpec] = []
    contexts: list[ShotContext] = []
    patterns: list[tuple[FlashPattern, ...]] = []
    for k, (item, plan) in enumerate(zip(base.items, sp.shots, strict=True)):
        shot: ShotSpec = item.shot
        seen = club_speed_seen(set_name, k, radar_case, plan.club_speed_mps)
        frames = shot_frames(variant, radar_case, seen)
        problems = pattern_problems(frames, count_max=variant.count_limit)
        if problems:
            raise ValueError(f"{variant.name}: shot {k}: {'; '.join(problems)}")
        first = first_flash_us(
            timing, shot.impact_us, plan.phase, extra_delay_us=variant.extra_delay_us
        )
        pats = tuple(
            flash_pattern(first + fr[0], [v - fr[0] for v in fr], frame=j)
            for j, fr in enumerate(frames)
        )
        patterns.append(pats)
        items.append(replace(item, pattern=pats[0]))
        contexts.append(
            ShotContext(
                index=k,
                set_name=set_name,
                distance_m=float(distance_m),
                timing=timing,
                radar_case=radar_case,
                club_speed_seen_mps=seen,
                ball_speed_mps=plan.ball_speed_mps,
                club_speed_mps=plan.club_speed_mps,
                spin_rate_rpm=plan.spin_rate_rpm,
                phase=plan.phase,
                impact_us=float(shot.impact_us),
                first_us=first,
                frames=frames,
            )
        )
    spec = replace(
        base,
        items=tuple(items),
        name=f"{base.name}-{variant.name}-{timing}-{radar_case}",
    )
    return BuiltSession(
        variant,
        set_name,
        size,
        float(distance_m),
        timing,
        radar_case,
        spec,
        tuple(contexts),
        tuple(patterns),
        tuple(sp.shots),
        float(scale),
    )


# ---------------------------------------------------------------- the hook for more frames


@dataclass(frozen=True)
class FrameShot:
    """One shot for the hook ``render_and_analyse``.

    - ``context``: the shot (``context.frames``: the pattern; ``context.first_us``: the start of
      its first flash).
    - ``plan``: the shot plan of the set (the truth, the phase).
    - ``record``: the one-frame record of the generator for this shot (``record.shot`` is the
      ``ShotSpec`` with ``launch_us`` and ``impact_us``; ``record.geometry``, the objects and
      the noise flag); its ``pattern`` is frame 0.
    - ``flashes``: one ``FlashPattern`` for each frame, with ``frame`` = 0, 1, ... and the
      absolute controller time of its first flash in ``first_us``.
    - ``noise_seed``: the noise seed of this record in the one-frame session (from the session
      seed and the position, ``flopshot.synth.session.record_seed``). Use it (for example
      ``noise_seed`` for frame 0 and another value made from it for frame 1) so that each
      variant gets the same noise.
    """

    context: ShotContext
    plan: ShotPlan
    record: RecordSpec
    flashes: tuple[FlashPattern, ...]
    noise_seed: int | None


@dataclass(frozen=True)
class FrameSession:
    """The input of the hook ``Variant.render_and_analyse`` (patterns with more than one frame,
    option 3). The hook renders the frames of each shot and does the analysis, and gives back
    one ``flopshot.benchmark.compare.RecordOutcome`` for each shot of ``shots``, in the same
    order. The common code makes the comparison with the truth (``compare_record``, the strict
    rule of ``flopshot.benchmark.vision4``), the metrics and the tables. Fill the
    ``RecordOutcome`` so:

    - ``record``: the position of the shot + 1 (1, 2, ...).
    - ``truth``: the content of ``truth.json`` of the shot (shot record format section 13). The
      comparison reads ``truth["shot"]`` (the true values of the keys of
      ``flopshot.benchmark.targets``) and ``truth["geometry"]["distance_m"]``. The truth of
      ``flopshot.synth.truth.truth_json`` has this form.
    - ``result``: the ``AnalysisResult`` of ``flopshot.analysis`` (or None when the analysis
      stopped; then ``error`` has the text of the exception).
    - ``set_name``, ``session``, ``session_id``, ``club``, ``distance_m``: free (for example
      ``session.spec.name``).

    The analysis must not read the truth. ``work_dir`` is a folder for this session only (it can
    have the files of an earlier call with the same inputs; the hook can use them again).
    ``workers``: the number of processes that the hook can use. ``spec``: the one-frame
    session of the generator (the rig, the geometry, the seed, the name; its records have the
    pattern of frame 0)."""

    variant: Variant
    set_name: str
    distance_m: float
    timing: str
    radar_case: str
    spec: SessionSpec
    shots: tuple[FrameShot, ...]
    work_dir: Path
    workers: int


def frame_session(built: BuiltSession, work_dir: Path, workers: int) -> FrameSession:
    shots = tuple(
        FrameShot(
            context=c,
            plan=p,
            record=rec,
            flashes=pats,
            noise_seed=record_seed(built.spec, k, rec),
        )
        for k, (c, p, rec, pats) in enumerate(
            zip(built.contexts, built.shot_plans, built.spec.items, built.patterns, strict=True)
        )
    )
    return FrameSession(
        built.variant,
        built.set_name,
        built.distance_m,
        built.timing,
        built.radar_case,
        built.spec,
        shots,
        work_dir,
        workers,
    )


# ---------------------------------------------------------------- render and analysis


_DONE = "study-done.json"


def _session_dir(work_dir: Path, b: BuiltSession) -> Path:
    return (
        Path(work_dir)
        / b.variant.option
        / b.variant.name
        / b.timing
        / b.radar_case
        / f"{b.set_name}-{b.size}"
        / f"{b.distance_m:.2f}m"
    )


def render(b: BuiltSession, work_dir: Path, pool: Any = None) -> Path:
    """Render the one-frame session of ``b`` into the work folder; give its session folder. A
    complete session of the same inputs (``BuiltSession.digest``) is used again."""
    from flopshot.synth.session import write_session

    root = _session_dir(work_dir, b)
    done = root / _DONE
    digest = b.digest()
    if done.is_file():
        info = json.loads(done.read_text(encoding="utf-8"))
        folder = root / str(info.get("folder", ""))
        if info.get("digest") == digest and folder.is_dir():
            return folder
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    session = write_session(b.spec, root, pool=pool)
    folder = Path(session.folder)
    done.write_text(
        json.dumps({"digest": digest, "folder": folder.relative_to(root).as_posix()}),
        encoding="utf-8",
    )
    return folder


def _analyse(folder: str, records: tuple[int, ...], set_name: str, seed: int) -> tuple[Any, Any]:
    """Analyse records of one session (runs in a process of the pool): the ``vision4.Shot`` of
    each record and the analysis versions."""
    from flopshot.benchmark.interface import resolve_analysis
    from flopshot.benchmark.runner import run_benchmark

    run = run_benchmark(
        [Path(folder)], resolve_analysis("auto"), records=frozenset(records), write_results=False
    )
    shots = [
        vision4.shot_of(o, run.rows, profile=PROFILE, set_name=set_name, seed=seed)
        for o in run.outcomes
    ]
    return shots, dict(run.versions)


def shots_of_outcomes(
    outcomes: Sequence[RecordOutcome], set_name: str, seed: int
) -> list[vision4.Shot]:
    """The ``vision4.Shot`` of each outcome (the comparison of the strict rule)."""
    out = []
    for o in outcomes:
        rows = compare_record(o)
        out.append(vision4.shot_of(o, rows, profile=PROFILE, set_name=set_name, seed=seed))
    return out


#: The number of records of one analysis task.
CHUNK = 10


def _say(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def analyse_all(
    builts: Sequence[BuiltSession], work_dir: Path, workers: int
) -> tuple[list[list[vision4.Shot | None]], dict[Any, int]]:
    """Render and analyse each session. One frame: the render in a ``RenderPool``, the analysis
    in a process pool (tasks of ``CHUNK`` records). More frames: the hook of the variant. Gives
    for each session the ``vision4.Shot`` of each shot (None: no record) and the versions."""
    from flopshot.synth.parallel import RenderPool

    results: list[list[vision4.Shot | None]] = [[None] * len(b.contexts) for b in builts]
    versions: dict[Any, int] = {}
    one = [i for i, b in enumerate(builts) if b.frames == 1]
    more = [i for i, b in enumerate(builts) if b.frames > 1]
    folders: dict[int, Path] = {}
    if one:
        t0 = time.perf_counter()
        with contextlib.ExitStack() as stack:
            pool = stack.enter_context(RenderPool(workers)) if workers > 1 else None
            for i in one:
                folders[i] = render(builts[i], work_dir, pool)
                _say(f"rendered {_session_dir(work_dir, builts[i]).relative_to(work_dir)}")
        _say(f"render: {time.perf_counter() - t0:.0f} s")
        t0 = time.perf_counter()
        tasks = []
        for i in one:
            n = len(builts[i].contexts)
            for lo in range(1, n + 1, CHUNK):
                recs = tuple(range(lo, min(n, lo + CHUNK - 1) + 1))
                tasks.append((i, recs))

        def done(i: int, shots: list[vision4.Shot], ver: dict[Any, int]) -> None:
            for s in shots:
                results[i][s.record - 1] = s
            for k, n in ver.items():
                versions[k] = versions.get(k, 0) + n

        if workers <= 1:
            for i, recs in tasks:
                done(i, *_analyse(str(folders[i]), recs, builts[i].set_name, builts[i].spec.seed))
        else:
            ctx = multiprocessing.get_context("spawn")
            with ProcessPoolExecutor(max_workers=workers, mp_context=ctx) as ex:
                futs = [
                    ex.submit(
                        _analyse,
                        str(folders[i]),
                        recs,
                        builts[i].set_name,
                        builts[i].spec.seed,
                    )
                    for i, recs in tasks
                ]
                for (i, _recs), f in zip(tasks, futs, strict=True):
                    done(i, *f.result())
        _say(f"analysis: {time.perf_counter() - t0:.0f} s")
    for i in more:
        b = builts[i]
        hook = b.variant.render_and_analyse
        if hook is None:
            raise ValueError(f"{b.variant.name}: more than one frame needs render_and_analyse")
        fs = frame_session(b, _session_dir(work_dir, b), workers)
        fs.work_dir.mkdir(parents=True, exist_ok=True)
        outcomes = list(hook(fs))
        if len(outcomes) != len(b.contexts):
            raise ValueError(f"{b.variant.name}: the hook gave {len(outcomes)} outcomes")
        for k, s in enumerate(shots_of_outcomes(outcomes, b.set_name, b.spec.seed)):
            results[i][k] = s
    return results, versions


# ---------------------------------------------------------------- one shot row


def loose_pass(s: vision4.Shot | None) -> bool:
    """The three errors inside the targets, any status, any number of cameras (contract
    section 6). An absent value fails."""
    if s is None:
        return False
    for k in KEYS:
        e = s.value(k).error
        if e is None or not abs(e) < TARGETS[k].limit:
            return False
    return True


def strict_pass(s: vision4.Shot | None) -> bool:
    """The strict rule: reading (b) of ``flopshot.benchmark.vision4`` (``Shot.all_b``)."""
    return s is not None and s.all_b


@dataclass(frozen=True)
class ShotResult:
    """One row of ``shots.csv``."""

    variant: str
    context: ShotContext
    size: str
    shot: vision4.Shot | None

    @property
    def strict(self) -> bool:
        return strict_pass(self.shot)

    @property
    def loose(self) -> bool:
        return loose_pass(self.shot)

    @property
    def true_ball_mps(self) -> float:
        v = None if self.shot is None else self.shot.value("ball_speed_mps").truth
        return self.context.ball_speed_mps if v is None else float(v)

    def moving(self) -> list[int]:
        c = self.context
        return moving_intervals(c.frames, c.first_us, c.impact_us)

    def steps(self) -> tuple[float | None, float | None]:
        m = self.moving()
        if not m:
            return None, None
        return step_d(self.true_ball_mps, min(m)), step_d(self.true_ball_mps, max(m))

    def turns(self) -> tuple[float | None, float | None]:
        m = self.moving()
        if not m:
            return None, None
        r = self.context.spin_rate_rpm
        return turn_deg(r, min(m)), turn_deg(r, max(m))


SHOT_COLUMNS: tuple[str, ...] = (
    "variant",
    "timing",
    "radar_case",
    "set",
    "distance_m",
    "record",
    "ball_speed_mps",
    "club_speed_mps",
    "spin_rate_rpm",
    "pattern",
    *(f"{k}_{f}" for k in KEYS for f in ("truth", "value", "status", "error")),
    "cameras",
    "flags",
    "strict_pass",
    "loose_pass",
    "step_d_min",
    "step_d_max",
    "turn_deg_min",
    "turn_deg_max",
    # Columns after the columns of the contract (for the failure classes of the report).
    "club_speed_seen_mps",
    "first_flash_from_impact_us",
    "causes",
    "reasons",
    "analysis_error",
)


def _f(v: float | None, digits: int = 6) -> str:
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return ""
    return f"{float(v):.{digits}g}"


def _yes(v: bool) -> str:
    return "yes" if v else "no"


def shot_row(r: ShotResult) -> dict[str, str]:
    c = r.context
    s = r.shot
    row = {
        "variant": r.variant,
        "timing": c.timing,
        "radar_case": c.radar_case,
        "set": c.set_name,
        "distance_m": f"{c.distance_m:.2f}",
        "record": str(c.index + 1),
        "ball_speed_mps": _f(c.ball_speed_mps),
        "club_speed_mps": _f(c.club_speed_mps),
        "spin_rate_rpm": _f(c.spin_rate_rpm),
        "pattern": frames_text(c.frames),
    }
    for k in KEYS:
        v = vision4.Value() if s is None else s.value(k)
        row[f"{k}_truth"] = _f(v.truth, 7)
        row[f"{k}_value"] = _f(v.value, 7)
        row[f"{k}_status"] = v.status
        row[f"{k}_error"] = _f(v.error, 4)
    smin, smax = r.steps()
    tmin, tmax = r.turns()
    row |= {
        "cameras": "" if s is None else s.cameras,
        "flags": "" if s is None else s.flags,
        "strict_pass": _yes(r.strict),
        "loose_pass": _yes(r.loose),
        "step_d_min": _f(smin, 4),
        "step_d_max": _f(smax, 4),
        "turn_deg_min": _f(tmin, 4),
        "turn_deg_max": _f(tmax, 4),
        "club_speed_seen_mps": _f(c.club_speed_seen_mps),
        "first_flash_from_impact_us": _f(c.first_us - c.impact_us, 8),
        "causes": "" if s is None else s.causes,
        "reasons": "" if s is None or s.reasons is None else s.reasons,
        "analysis_error": "no record" if s is None else s.analysis_error,
    }
    return row


# ---------------------------------------------------------------- metrics of a group


def lowest_speed_95(speeds_pass: Sequence[tuple[float, bool]]) -> float | None:
    """The lowest true ball speed S of a shot for which 95 % or more of the shots with a speed
    of S or more pass (contract section 6). None if no S exists."""
    rows = sorted(speeds_pass)
    n = len(rows)
    passes_from = [0] * (n + 1)
    for i in range(n - 1, -1, -1):
        passes_from[i] = passes_from[i + 1] + (1 if rows[i][1] else 0)
    for i, (speed, _ok) in enumerate(rows):
        if i > 0 and rows[i - 1][0] == speed:
            continue  # the same speed: the first of them counts all
        m = n - i
        if passes_from[i] >= TARGETS["ball_speed_mps"].required(m):
            return speed
    return None


def band_name(lo: int, hi: int) -> str:
    return f"band_{lo}_{hi}"


def in_band(speed: float, lo: int, hi: int) -> bool:
    last = hi == BANDS[-1][1]
    return lo <= speed < hi or (last and speed == hi)


SUMMARY_KEYS: tuple[str, ...] = ("variant", "timing", "radar_case", "set", "distance_m")
SUMMARY_COLUMNS: tuple[str, ...] = (
    *SUMMARY_KEYS,
    "shots",
    "strict_pass",
    "loose_pass",
    "strict_share",
    "loose_share",
    "lowest_speed_95_mps",
    "slowest_pass_mps",
    *(band_name(lo, hi) for lo, hi in BANDS),
    "step_d_min",
    "step_d_max",
    "half_turn_share_min",
    "half_turn_share_any",
    "exposure_us",
    "exposure_log2",
    "ambient_factor",
    "flash_count_max",
    "gap_min_us",
    "span_us",
    "in_safety_2_4",
)


def _share(n: int, m: int) -> str:
    return "" if m == 0 else f"{n / m:.4f}"


def _per_frame(values: Sequence[int]) -> str:
    return "|".join(str(v) for v in values)


def pattern_columns(patterns: Iterable[Frames]) -> dict[str, str]:
    """The exposure and flash columns for a set of patterns: the exposure of the longest
    pattern, the largest count, the smallest interval, the largest span, and ``yes`` if each
    pattern is in the range of docs/safety.md section 2.4."""
    pats = list(dict.fromkeys(patterns))
    us, lg, amb = exposure(longest(pats))
    gaps = [g for g in (gap_min_us(p) for p in pats) if g is not None]
    return {
        "exposure_us": _per_frame(us),
        "exposure_log2": _per_frame(lg),
        "ambient_factor": f"{amb:.4f}",
        "flash_count_max": str(max(flash_count(p) for p in pats)),
        "gap_min_us": str(min(gaps)) if gaps else "",
        "span_us": str(max(span_us(p) for p in pats)),
        "in_safety_2_4": _yes(all(in_safety_2_4(p) for p in pats)),
    }


def summary_row(rows: Sequence[ShotResult]) -> dict[str, str]:
    """One row of ``summary.csv`` from the shots of one (variant, timing, radar case, set,
    distance). The step and the turn: the smallest and largest of all shots. The exposure and
    flash columns: the patterns that the shots of the row used."""
    c0 = rows[0].context
    n = len(rows)
    strict = sum(r.strict for r in rows)
    loose = sum(r.loose for r in rows)
    sp = [(r.true_ball_mps, r.strict) for r in rows]
    low = lowest_speed_95(sp)
    slowest = min((s for s, ok in sp if ok), default=None)
    out = {
        "variant": rows[0].variant,
        "timing": c0.timing,
        "radar_case": c0.radar_case,
        "set": c0.set_name,
        "distance_m": f"{c0.distance_m:.2f}",
        "shots": str(n),
        "strict_pass": str(strict),
        "loose_pass": str(loose),
        "strict_share": _share(strict, n),
        "loose_share": _share(loose, n),
        "lowest_speed_95_mps": _f(low, 4),
        "slowest_pass_mps": _f(slowest, 4),
    }
    for lo, hi in BANDS:
        band = [ok for s, ok in sp if in_band(s, lo, hi)]
        out[band_name(lo, hi)] = _share(sum(band), len(band))
    steps = [r.steps() for r in rows]
    mins = [a for a, _b in steps if a is not None]
    maxs = [b for _a, b in steps if b is not None]
    out["step_d_min"] = _f(min(mins), 4) if mins else ""
    out["step_d_max"] = _f(max(maxs), 4) if maxs else ""
    turns = [r.turns() for r in rows]
    out["half_turn_share_min"] = _share(sum(1 for a, _b in turns if a is not None and a > 180), n)
    out["half_turn_share_any"] = _share(sum(1 for _a, b in turns if b is not None and b > 180), n)
    out |= pattern_columns(r.context.frames for r in rows)
    return out


VARIANT_COLUMNS: tuple[str, ...] = (
    "variant",
    "option",
    "description",
    "frames",
    "flash_count_max",
    "gap_min_us",
    "span_us",
    "in_safety_2_4",
    "exposure_us",
    "exposure_log2",
    "ambient_factor",
    "extra_delay_us",
    "pattern",
)


def variant_row(v: Variant) -> dict[str, str]:
    """One row of ``variants.csv``: the columns of the patterns of ``all_patterns`` and of the
    fallbacks of the variant (``fallbacks`` and, for a variant that uses the radar, ``today``)."""
    pats = list(v.all_patterns) + list(v.fallbacks.values())
    if v.uses_radar:
        pats.append(TODAY)
    cols = pattern_columns(pats)
    return {
        "variant": v.name,
        "option": v.option,
        "description": " ".join(v.description.split()),
        "frames": str(max(len(p) for p in pats)),
        **{k: cols[k] for k in VARIANT_COLUMNS if k in cols},
        "extra_delay_us": str(v.extra_delay_us),
        "pattern": v.pattern_text(),
    }


# ---------------------------------------------------------------- CSV files


VARIANTS_CSV = "variants.csv"
SHOTS_CSV = "shots.csv"
SUMMARY_CSV = "summary.csv"


def _order(values: Sequence[str], v: str) -> tuple[int, str]:
    return (values.index(v), "") if v in values else (len(values), v)


def _row_key(row: Mapping[str, str]) -> tuple[Any, ...]:
    return (
        row["variant"],
        _order(TIMINGS, row["timing"]),
        _order(RADAR_CASES, row["radar_case"]),
        _order(tuple(SET_SIZES), row["set"]),
        float(row["distance_m"]),
        int(row.get("record") or 0),
    )


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def csv_text(columns: Sequence[str], rows: Iterable[Mapping[str, str]]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(columns), lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({k: r.get(k, "") for k in columns})
    return buf.getvalue()


def _write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def merge_tables(
    out_dir: Path,
    variants: Sequence[Variant],
    shot_rows: Sequence[dict[str, str]],
    summary_rows: Sequence[dict[str, str]],
) -> None:
    """Write the three CSV files. The rows of earlier runs stay, except the rows of the same
    variant (``variants.csv``) or of the same (variant, timing, radar case, set, distance)
    (``shots.csv``, ``summary.csv``): the new rows replace them."""
    out_dir.mkdir(parents=True, exist_ok=True)
    names = {v.name for v in variants}
    old_v = [r for r in read_csv(out_dir / VARIANTS_CSV) if r.get("variant") not in names]
    new_v = old_v + [variant_row(v) for v in variants]
    new_v.sort(key=lambda r: r["variant"])
    _write(out_dir / VARIANTS_CSV, csv_text(VARIANT_COLUMNS, new_v))

    keys = {tuple(r[k] for k in SUMMARY_KEYS) for r in summary_rows}

    def keep(r: Mapping[str, str]) -> bool:
        return tuple(r.get(k, "") for k in SUMMARY_KEYS) not in keys

    for name, columns, new in (
        (SHOTS_CSV, SHOT_COLUMNS, shot_rows),
        (SUMMARY_CSV, SUMMARY_COLUMNS, summary_rows),
    ):
        rows = [r for r in read_csv(out_dir / name) if keep(r)] + list(new)
        rows.sort(key=_row_key)
        _write(out_dir / name, csv_text(columns, rows))


# ---------------------------------------------------------------- run


def run(
    variants: Sequence[Variant],
    *,
    option: str,
    out_dir: Path,
    work_dir: Path,
    timings: Sequence[str] = ("radar",),
    radar_cases: Sequence[str] = ("none",),
    sets: Sequence[str] = ("chips",),
    distances: Sequence[float] = DISTANCES_M,
    workers: int = 4,
    count: int | None = None,
    scale: float = SCALE,
) -> list[ShotResult]:
    """Render, analyse and write the tables (contract section 8).

    For each variant, set, distance, timing and radar case (``radar_cases_of``): the session
    of ``build_session``, rendered in ``work_dir`` (not in the repository; a complete session
    of the same inputs is used again), the analysis of ``flopshot.analysis`` (no change), the
    comparison of ``flopshot.benchmark.vision4``, then ``variants.csv``, ``shots.csv`` and
    ``summary.csv`` in ``out_dir`` (``merge_tables``: rows of other runs stay). ``workers``:
    the processes of the render and of the analysis. ``count``, ``scale``: other values only
    for the tests (the tables of the study use the default values). Gives the rows of this
    run."""
    for v in variants:
        if v.option != option:
            raise ValueError(f"{v.name}: the option is {v.option!r}, not {option!r}")
    bad = [t for t in timings if t not in TIMINGS]
    if bad:
        raise ValueError(f"unknown timings: {', '.join(bad)}")
    builts: list[BuiltSession] = []
    for v in variants:
        if not any(radar_cases_of(v, t, radar_cases) for t in timings):
            raise ValueError(f"{v.name}: no radar case for the timings {', '.join(timings)}")
        for s in sets:
            for d in distances:
                for t in timings:
                    for rc in radar_cases_of(v, t, radar_cases):
                        builts.append(build_session(v, s, d, t, rc, count=count, scale=scale))
    results, versions = analyse_all(builts, Path(work_dir), workers)
    for (ana, sett, det, detv), n in sorted(versions.items()):
        _say(f"analysis {ana}, settings {sett}, detector {det} {detv}: {n} shots")
    out: list[ShotResult] = []
    summaries: list[dict[str, str]] = []
    for b, shots in zip(builts, results, strict=True):
        rows = [
            ShotResult(b.variant.name, c, b.size, s) for c, s in zip(b.contexts, shots, strict=True)
        ]
        out += rows
        summaries.append(summary_row(rows))
        _say(
            f"{b.variant.name} {b.timing} {b.radar_case} {b.set_name} {b.distance_m:.2f} m: "
            f"strict {sum(r.strict for r in rows)}/{len(rows)}, "
            f"loose {sum(r.loose for r in rows)}/{len(rows)}"
        )
    merge_tables(Path(out_dir), variants, [shot_row(r) for r in out], summaries)
    return out


# ---------------------------------------------------------------- Markdown help


def markdown_table(rows: Sequence[Mapping[str, str]], columns: Sequence[str]) -> str:
    """A Markdown table of some columns of CSV rows (for ``report.md``)."""
    head = "| " + " | ".join(columns) + " |"
    sep = "| " + " | ".join("---" for _ in columns) + " |"
    body = ["| " + " | ".join(r.get(c, "") or "-" for c in columns) + " |" for r in rows]
    return "\n".join([head, sep, *body]) + "\n"


__all__ = [
    "BANDS",
    "DISTANCES_M",
    "FALLBACKS",
    "RADAR_CASES",
    "SET_SIZES",
    "TIMINGS",
    "TODAY",
    "BuiltSession",
    "FrameSession",
    "FrameShot",
    "Frames",
    "RunSpec",
    "ShotContext",
    "ShotResult",
    "Variant",
    "build_session",
    "club_speed_seen",
    "equal",
    "exposure",
    "first_flash_us",
    "fixed",
    "flash_pattern",
    "in_safety_2_4",
    "loose_pass",
    "lowest_speed_95",
    "markdown_table",
    "merge_tables",
    "pattern_problems",
    "radar_cases_of",
    "radar_error",
    "run",
    "shots_of_outcomes",
    "step_table",
    "strict_pass",
]
