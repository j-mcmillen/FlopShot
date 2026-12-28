"""Perfect ball observations from the synthetic truth, for the tests of the associate step
(vision-design.md section 8.2, task V4-T2). Not a test module.

The observations come from the exact image of each ball (``flopshot.synth.shot.shot_truth``):
the circle of the truth, with a normal noise of ``noise_px`` on ``x``, ``y`` and ``r``. A
moving image that overlaps the ball at rest is in one region with it. The detector 1.2.0 gives
a ``merged`` circle for each ball image of the region, with a larger uncertainty and the light
of the overlap; if the two centres are very near, one merged circle for the region (as the
detector 1.1.0 always did; ``SPLIT_RADII = None`` gives that model). The brightness of an
image is ``BRIGHTNESS`` for each flash of its light. The fuzz (``fuzz``) draws shots over the
range of the design and counts the results of the step: correct, flagged (``ambiguous``), none
(no flash number), and silent wrong (a wrong flash number without ``ambiguous``). The review
of pull request #174 gave this method (probe scripts of the reviewer).
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cache

import numpy as np

from flopshot.analysis.associate import associate
from flopshot.analysis.calibration import CameraCalibration, SessionCalibration
from flopshot.analysis.frames import SHOT_FRAME, _one_of_each
from flopshot.analysis.types import BallObservation, Circle, Flash, FrameDetections
from flopshot.synth import ShotSpec
from flopshot.synth.calibration import (
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
from flopshot.synth.sets import profiles
from flopshot.synth.sets.build import BALL_Z_M
from flopshot.synth.shot import ShotTruth, shot_truth

LAUNCH_US = 1_000_000.0
BRIGHTNESS = 60.0
#: The kinds of missed images of the fuzz: (camera A, camera B) numbers of missed moving
#: images, and the special cases.
MODES = (
    "none",
    "one-a",
    "one-b",
    "one-each",
    "two-b",
    "two-each",
    "first-both",
)
#: Detector 1.2.0 (section 7.3 step 10): the merged part of the uncertainty (relative to r),
#: and the distance (ball radii) from the ball at rest from which a moving image in its
#: region is a separate circle (rendered frames: separate at 0.45 r and more, one circle at
#: 0.40 r).
MERGED_SIGMA_FRACTION = 0.02
SPLIT_RADII = 0.45
#: The hints of the fuzz without the ball at rest.
HINTS = ("nothing", "impact", "tee-zone", "session")


@dataclass(frozen=True)
class Shot:
    profile: str
    distance_m: float
    speed_mps: float
    vla_deg: float
    hla_deg: float
    #: The image time of the first flash after the launch, from the launch (us).
    first_after_us: float
    before: int
    scale: float = 1.0
    dist: tuple[float, float, float, float, float] = (0.0, 0.0, 0.0, 0.0, 0.0)


@cache
def rig(profile: str, distance_m: float, scale: float, dist: tuple[float, ...]):
    prof = profiles.PROFILES[profile]
    r, g = profiles.unit(prof, distance_m, scale)
    if any(dist):
        r = replace(
            r,
            camera_a=replace(r.camera_a, dist=dist),
            camera_b=replace(r.camera_b, dist=dist),
        )
    return prof, r, g, synthetic_camera_calibration(r), synthetic_session_calibration(g, r)


def truth(shot: Shot) -> tuple[ShotTruth, tuple[Flash, ...], CameraCalibration, SessionCalibration]:
    prof, r, g, cal, session = rig(shot.profile, shot.distance_m, shot.scale, shot.dist)
    spec = ShotSpec(
        ball_speed_mps=shot.speed_mps,
        vla_deg=shot.vla_deg,
        hla_deg=shot.hla_deg,
        launch_us=LAUNCH_US,
        spin_rate_rpm=3000.0,
        spin_axis_deg=0.0,
        club_speed_mps=shot.speed_mps / 1.45,
        ball_fixture_m=(0.0, 0.0, BALL_Z_M),
    )
    # The flashes after the launch of the profile, fewer if more flashes are at rest: the pattern
    # stays in the range of docs/safety.md section 2.4 (``profiles.SAFETY_FLASHES_MAX``).
    after = min(prof.count - prof.before, profiles.SAFETY_FLASHES_MAX - shot.before)
    pat = profiles.pattern(prof, LAUNCH_US, shot.first_after_us, before=shot.before, after=after)
    t = shot_truth(spec, g, r, pat)
    flashes = tuple(Flash(f.frame, f.flash, f.start_us, f.t_us, f.width_us) for f in pat.flashes())
    return t, flashes, cal, session


def observation(cam, x, y, r, brightness, *, merged=False, sat=0.0, rng=None, noise=0.0):
    if rng is not None and noise > 0.0:
        x, y, r = x + rng.normal(0, noise), y + rng.normal(0, noise), r + rng.normal(0, noise)
    return BallObservation(
        camera=cam,
        frame=0,
        x=float(x),
        y=float(y),
        r=float(r),
        confidence=0.9,
        centre_sigma_px=0.25,
        r_sigma_px=0.25,
        brightness=float(brightness),
        saturated_fraction=sat,
        arc_deg=360.0,
        merged=merged,
    )


def _disc(r: float) -> float:
    return math.pi * r * r


def _lens(d: float, r1: float, r2: float) -> float:
    """The area that two circles share."""
    if d >= r1 + r2:
        return 0.0
    if d <= abs(r1 - r2):
        return _disc(min(r1, r2))
    a1 = r1 * r1 * math.acos((d * d + r1 * r1 - r2 * r2) / (2 * d * r1))
    a2 = r2 * r2 * math.acos((d * d + r2 * r2 - r1 * r1) / (2 * d * r2))
    k = (-d + r1 + r2) * (d + r1 - r2) * (d - r1 + r2) * (d + r1 + r2)
    return a1 + a2 - 0.5 * math.sqrt(max(k, 0.0))


def _as_merged(o: BallObservation, light: float) -> BallObservation:
    extra = MERGED_SIGMA_FRACTION * o.r
    return replace(
        o,
        merged=True,
        brightness=o.brightness + light,
        centre_sigma_px=math.hypot(o.centre_sigma_px, extra),
        r_sigma_px=math.hypot(o.r_sigma_px, extra),
    )


def perfect(
    t: ShotTruth,
    cal: CameraCalibration,
    *,
    rest: bool = True,
    drop: Mapping[str, set[int]] | None = None,
    rng: np.random.Generator | None = None,
    noise: float = 0.0,
    extra: Mapping[str, list[BallObservation]] | None = None,
    decline: float = 0.02,
    split_radii: float | None = SPLIT_RADII,
) -> tuple[list[FrameDetections], dict[int, object]]:
    """The observations of the two cameras and the truth of each (``id`` of the observation
    to ``"rest"``, the flash number, or ``"junk"``). ``drop``: the flash numbers of the moving
    images that the detector misses, for each camera. ``decline``: the brightness of a moving
    image falls by this fraction for each flash number (the light of the strobe changes along
    the path). ``split_radii``: a moving image that overlaps the ball at rest with its centre
    this number of radii or more from the centre of the ball at rest is a separate ``merged``
    circle (detector 1.2.0); nearer, or with ``None`` (detector 1.1.0), one merged circle for
    the region."""
    drop = drop or {}
    dets, want = [], {}
    n_rest = sum(f.at_rest for f in t.flashes)
    for cam in ("a", "b"):
        w, h = cal.cameras[cam].width_px, cal.cameras[cam].height_px
        balls = []
        rp = t.at_rest_images[cam]
        rest_obs = None
        if n_rest and rest:
            rest_obs = observation(
                cam, rp.outline_x_px, rp.outline_y_px, rp.outline_r_px, BRIGHTNESS * n_rest,
                rng=rng, noise=noise,
            )  # fmt: skip
        for f in t.flashes:
            if f.at_rest or f.flash.flash in drop.get(cam, ()):
                continue
            p = f.images[cam]
            if not (0 <= p.outline_x_px < w and 0 <= p.outline_y_px < h):
                continue
            gap = math.hypot(p.outline_x_px - rp.outline_x_px, p.outline_y_px - rp.outline_y_px)
            light = BRIGHTNESS * (1.0 - decline * f.flash.flash)
            touch = n_rest and gap < p.outline_r_px + rp.outline_r_px + 1.0
            # Without the ball at rest (the detector does not find its region), an image in its
            # region is not found either.
            one = rest_obs is None or split_radii is None or gap < split_radii * rp.outline_r_px
            if touch and one:
                # One circle for the region (detector 1.1.0, or two centres too near).
                if rest_obs is not None:
                    rest_obs = replace(
                        rest_obs, merged=True, brightness=rest_obs.brightness + BRIGHTNESS
                    )
                continue
            o = observation(
                cam, p.outline_x_px, p.outline_y_px, p.outline_r_px, light, rng=rng, noise=noise,
            )  # fmt: skip
            if touch:
                # Detector 1.2.0 (section 7.3 step 10): a circle for each ball image of the
                # region, ``merged``, with the merged part of the uncertainty (0.02 r) and the
                # light of the overlap in the brightness of each.
                part = _lens(gap, rp.outline_r_px, p.outline_r_px)
                o = _as_merged(o, light=part * BRIGHTNESS * n_rest / _disc(p.outline_r_px))
                rest_obs = _as_merged(rest_obs, light=part * light / _disc(rp.outline_r_px))
            balls.append(o)
            want[id(o)] = f.flash.flash
        if rest_obs is not None:
            balls.append(rest_obs)
            want[id(rest_obs)] = "rest"
        for e in (extra or {}).get(cam, ()):
            balls.append(e)
            want[id(e)] = "junk"
        dets.append(FrameDetections(cam, 0, "ok", tuple(balls), (), 8.0, "perfect", "0"))
    return dets, want


def split_perfect(
    t: ShotTruth,
    cal: CameraCalibration,
    groups: Mapping[str, Sequence[Sequence[int]]],
    *,
    first_frame: int = 3,
    drop: Mapping[str, set[int]] | None = None,
    extra: Mapping[str, list[BallObservation]] | None = None,
    extra_after: bool = False,
    **kw,
) -> tuple[list[FrameDetections], dict[int, object], dict[str, dict[int, tuple[int, ...]]]]:
    """``perfect`` for a stream window (issue #515): ``groups[camera]`` has the flash numbers of
    each lit frame, and a flash of no group is between two exposures. Each frame has the images
    and the light of its own flashes; the frames are joined as ``frames.join_ball_frames`` does.
    ``extra``: the observations of objects that do not move, in each frame; with ``extra_after``
    only in the frames without a flash at rest (a thing that comes after the launch).
    Also returns the flash lists for ``associate`` (``flash_frames``)."""
    dets, want, lists = [], {}, {}
    for cam in ("a", "b"):
        frames, names = [], {}
        lists[cam] = {first_frame + k: tuple(g) for k, g in enumerate(groups[cam])}
        for saved, group in lists[cam].items():
            part = replace(t, flashes=tuple(f for f in t.flashes if f.flash.flash in group))
            here = part.flashes and not (extra_after and any(f.at_rest for f in part.flashes))
            found, label = perfect(part, cal, drop=drop, extra=extra if here else None, **kw)
            balls = next(d for d in found if d.camera == cam).balls
            joined = [replace(b, image_frame=saved) for b in balls]
            names.update(
                {(b.real_frame, b.x, b.y): label[id(o)] for o, b in zip(balls, joined, strict=True)}
            )
            frames.append(joined)
        kept = _one_of_each(frames)
        for b in kept:
            all_names = [names[o.real_frame, o.x, o.y] for o in (b, *b.other_frames)]
            want[id(b)] = "rest" if "rest" in all_names else all_names[0]
        dets.append(FrameDetections(cam, SHOT_FRAME, "ok", kept, (), 8.0, "perfect", "0"))
    return dets, want, lists


def tee_zones(t: ShotTruth, rng: np.random.Generator, radius_radii: float = 1.5) -> dict:
    """Tee zones around the ball at rest: a radius of ``radius_radii`` ball radii, the centre
    anywhere within half of it from the ball (the zone is only approximate)."""
    out = {}
    for cam in ("a", "b"):
        rp = t.at_rest_images[cam]
        zr = radius_radii * rp.outline_r_px
        a, s = rng.uniform(0, 2 * math.pi), 0.5 * zr * math.sqrt(rng.uniform())
        out[cam] = Circle(rp.outline_x_px + s * math.cos(a), rp.outline_y_px + s * math.sin(a), zr)
    return out


def classify(result, dets: list[FrameDetections], want: dict[int, object]) -> tuple[str, list]:
    """``"correct"``, ``"flagged"``, ``"none"`` or ``"silent"`` (a wrong number without the
    flag), and the wrong labels. Also checks that ``flashes_at_rest_range`` holds the count."""
    k, k_range = result.flashes_at_rest, result.flashes_at_rest_range
    assert (k is None) == (k_range is None)
    assert k is None or k_range[0] <= k <= k_range[1]
    good, wrong = 0, []
    for d in dets:
        cam = d.camera
        labels = {id(i.obs): i.flash for i in result.moving[cam]}
        rest = result.at_rest[cam]
        for b in d.balls:
            got = "rest" if rest is not None and rest.obs is b else labels.get(id(b))
            if got is None:
                continue
            if got == want[id(b)]:
                good += 1
            else:
                wrong.append(f"{cam}:{want[id(b)]}->{got}")
    if result.ambiguous:
        return "flagged", wrong
    if wrong:
        return "silent", wrong
    return ("correct" if good else "none"), wrong


def draw_shot(rng: np.random.Generator, profile: str, scale: float = 1.0) -> Shot:
    """A shot over the range of the design: speed 20 to 80 m/s, VLA 0 to 40 degrees, HLA -8 to
    8 degrees, distance 0.5 to 0.7 m, 1 to 3 flashes at rest, the launch at a random time
    between two flashes (one shot in five: at the time of a flash, the last flash at rest ends
    1 us before the launch or the first flash after it starts 1 us after the launch)."""
    prof = profiles.PROFILES[profile]
    period = prof.period_us
    first_after = float(rng.uniform(7.0, period - 7.0))
    u = rng.uniform()
    if u < 0.1:
        first_after = float(period - 7.0)
    elif u < 0.2:
        first_after = 7.0
    return Shot(
        profile,
        float(rng.uniform(0.5, 0.7)),
        float(rng.uniform(20.0, 80.0)),
        float(rng.uniform(0.0, 40.0)),
        float(rng.uniform(-8.0, 8.0)),
        first_after,
        int(rng.integers(1, 4)),
        scale,
    )


def _drop(rng: np.random.Generator, mode: str, moving: list[int]) -> dict[str, set[int]]:
    def pick(k: int) -> set[int]:
        return {int(v) for v in rng.choice(moving, size=min(k, len(moving)), replace=False)}

    if mode == "one-a":
        return {"a": pick(1)}
    if mode == "one-b":
        return {"b": pick(1)}
    if mode == "one-each":
        return {"a": pick(1), "b": pick(1)}
    if mode == "two-b":
        return {"b": pick(2)}
    if mode == "two-each":
        return {"a": pick(2), "b": pick(2)}
    if mode == "first-both":
        return {"a": {moving[0]}, "b": {moving[0]}}
    return {}


def trial(
    shot: Shot, mode: str, rng: np.random.Generator, *, noise: float = 0.25, hint: str | None = None
) -> tuple[str, list, object]:
    """One shot of the fuzz. ``hint`` not None: the ball at rest is not found, and the hint is
    ``nothing``, ``impact`` (the microphone: launch - 225 us +- 300 us), ``tee-zone`` or
    ``session`` (the session calibration)."""
    t, flashes, cal, session = truth(shot)
    moving = [f.flash.flash for f in t.flashes if not f.at_rest]
    drop = _drop(rng, mode, moving)
    dets, want = perfect(
        t, cal, rest=hint is None, drop=drop, rng=rng, noise=noise, split_radii=SPLIT_RADII
    )
    sizes = {c: (cal.cameras[c].width_px, cal.cameras[c].height_px) for c in ("a", "b")}
    kw: dict[str, object] = {}
    if hint == "impact":
        kw["impact_us"] = LAUNCH_US - 225.0 + float(rng.uniform(-300.0, 300.0))
    elif hint == "tee-zone":
        kw["tee_zones"] = tee_zones(t, rng)
    elif hint == "session":
        kw["session_calibration"] = session
    result = associate(dets, flashes, cal, image_sizes=sizes, **kw)
    kind, wrong = classify(result, dets, want)
    return kind, wrong, result


def fuzz(
    trials: int, seed: int, profile: str, mode: str, *, hint: str | None = None, scale: float = 1.0
) -> tuple[Counter, list]:
    """``trials`` shots of one profile and one kind of missed images: the counts of the kinds
    of results, and the silent wrong cases (shot, wrong labels)."""
    rng = np.random.default_rng([seed, trials, len(profile), len(mode), len(hint or "")])
    counts: Counter = Counter()
    silent = []
    for _ in range(trials):
        shot = draw_shot(rng, profile, scale)
        kind, wrong, _ = trial(shot, mode, rng, hint=hint)
        counts[kind] += 1
        if kind == "silent":
            silent.append((shot, wrong))
    return counts, silent
