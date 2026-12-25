"""From a set plan to synthetic sessions on the disk (task V2-T4, issue #72).

``session_spec`` makes the ``SessionSpec`` of one ``SessionPlan`` for a profile, a distance
and an image scale. ``write_sets`` writes the sessions into the output folder:

    <output>/<profile>/<set>/<distance>/<session folder>

(for example ``out/default/chips/0.50m/2026-12-20_193005_chips-0.50m``; the folder name has the
local time of the computer, as a real session). ``<output>/sets.json`` (the index) lists each
written session with its key, its parameters and its hashes (``flopshot.synth.sets.manifest``).

Each session has the set name in the synthetic mark of ``session.json`` (shot record format
section 6.1): the name of the set, with ``-<profile>`` for a profile that is not ``default``.
The benchmark (task V2-T5) groups the records by this name.
"""

from __future__ import annotations

import contextlib
import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.blasthreads import one_blas_thread
from flopshot.synth.arrangement import common_view_x
from flopshot.synth.camera import CAMERAS, StereoRig
from flopshot.synth.cli import FIRST_SHOT_AFTER_S, unit_notes
from flopshot.synth.flash import FlashPattern
from flopshot.synth.flight import ShotSpec
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.objects import (
    BackgroundOptions,
    ClubOptions,
    PlayerOptions,
    SceneOptions,
    club_shot,
    record_spec,
)
from flopshot.synth.objects.marked import placed_pattern
from flopshot.synth.parallel import RenderPool, check_workers
from flopshot.synth.projection import BallProjection
from flopshot.synth.session import (
    DEFAULT_CONTROLLER_START_US,
    SessionRenders,
    SessionSpec,
    SynthSession,
    write_session,
)
from flopshot.synth.sets import plan as plans
from flopshot.synth.sets.profiles import (
    DEFAULT_PROFILE,
    PLAIN_NAME_PROFILE,
    PROFILES,
    SAFETY_FLASHES_MAX,
    Profile,
    pattern,
    unit,
)
from flopshot.synth.shot import shot_truth

#: Seconds between two shots of a session.
INTERVAL_S = 15.0
#: The height of the centre of the ball at rest (on a tee; ``ShotSpec`` default).
BALL_Z_M = 0.030
#: The name of the index file in the output folder.
INDEX_FILE = "sets.json"

Progress = Callable[[str], None]


def set_label(set_name: str, profile: str) -> str:
    """The ``set`` text of the synthetic mark: the set name, with ``-<profile>`` for a profile
    that is not the profile ``default``."""
    return set_name if profile == PLAIN_NAME_PROFILE else f"{set_name}-{profile}"


def distance_text(distance_m: float) -> str:
    return f"{distance_m:.2f}m"


def session_name(set_name: str, plan: plans.SessionPlan, profile: str, distance_m: float) -> str:
    parts = [set_name, distance_text(distance_m)]
    if plan.label:
        parts.append(plan.label)
    if profile != PLAIN_NAME_PROFILE:
        parts.append(profile)
    return "-".join(parts)


def session_seed(set_name: str, profile: str, distance_m: float, index: int) -> int:
    """The seed of a session: different for each set, profile, distance and session."""
    d = plans.set_def(set_name)
    p = list(PROFILES).index(profile)
    k = min(range(len(plans.DISTANCES_M)), key=lambda i: abs(plans.DISTANCES_M[i] - distance_m))
    if not math.isclose(plans.DISTANCES_M[k], distance_m, abs_tol=1e-9):
        k = 9  # a distance that is not a set distance
    if index >= 100:
        raise ValueError("a set has 100 sessions or fewer for one profile and distance")
    return d.seed * 10_000 + p * 1_000 + k * 100 + index


# ---------------------------------------------------------------- geometry of a moved unit


def moved_geometry(geometry: SessionGeometry, kind: str, deg: float) -> SessionGeometry:
    """The geometry after a movement of the unit about camera A (the optical centre of camera A
    does not move, thus the distance does not change).

    - ``turn``: about the vertical (fixture Z) through camera A, positive counterclockwise seen
      from above: ``R_fixture_unit' = Rz(deg) R_fixture_unit``.
    - ``tilt``: about the X axis of camera A, positive turns the optical axis down (toward
      camera +Y).
    """
    if kind == "none" or deg == 0.0:
        return geometry
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    centre = geometry.unit_origin_fixture()
    if kind == "turn":
        rz = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])
        r = geometry.R_unit_fixture @ rz.T
    elif kind == "tilt":
        # The new axes of the unit in the old unit frame (columns): z goes to (0, sin, cos).
        m = np.array([[1.0, 0.0, 0.0], [0.0, c, s], [0.0, -s, c]])
        r = m.T @ geometry.R_unit_fixture
    else:
        raise ValueError(f"unknown movement: {kind}")
    return SessionGeometry(r, -r @ centre)


# ---------------------------------------------------------------- objects and flashes


def scene_options(objects: str) -> SceneOptions:
    """The objects of a set (``plan.OBJECTS``)."""
    if objects == "none":
        return SceneOptions()
    if objects == "club":
        return SceneOptions(club=ClubOptions())
    if objects == "background":
        return SceneOptions(background=BackgroundOptions())
    if objects == "glare":
        return SceneOptions(background=BackgroundOptions(glare=True))
    if objects == "round":
        base = BackgroundOptions()
        return SceneOptions(
            background=BackgroundOptions(
                round_objects=base.round_objects + plans.NEAR_ROUND_OBJECTS
            )
        )
    if objects == "player":
        return SceneOptions(player=PlayerOptions(), background=BackgroundOptions())
    if objects == "scene":
        # The player: the default stance (the ball in the middle of the stance, the feet 0.55 m
        # from the target line, 0.42 m apart), thus the legs and the shoes are behind the flight
        # of the ball in the two images. No sway: the movement is 0.1 mm or less in one frame, and
        # the time between two shots (``INTERVAL_S``, 15 s) is 6 full periods of the default sway
        # (0.4 Hz), thus a sway would only move the player by the same distance in each shot.
        return SceneOptions(
            club=ClubOptions(), player=PlayerOptions(), background=BackgroundOptions()
        )
    raise ValueError(f"unknown objects: {objects}")


def fully_inside(p: BallProjection, width_px: int, height_px: int) -> bool:
    """True if the full outline of the ball image is inside the image."""
    if not p.visible:
        return False
    x, y, r = p.outline_x_px, p.outline_y_px, p.outline_r_px
    return x - r >= -0.5 and x + r <= width_px - 0.5 and y - r >= -0.5 and y + r <= height_px - 0.5


def leaves_image(
    shot: ShotSpec, geometry: SessionGeometry, rig: StereoRig, pat: FlashPattern
) -> bool:
    """True if a moving ball image of the pattern is not fully inside the image of a camera:
    the edge of the image cuts it, or it is outside the image."""
    truth = shot_truth(shot, geometry, rig, pat)
    for f in truth.moving():
        for cam in CAMERAS:
            m = rig.model(cam)
            if not fully_inside(f.images[cam], m.width_px, m.height_px):
                return True
    return False


def tee_x_in_view(sp: plans.ShotPlan, rig: StereoRig, geometry: SessionGeometry) -> float:
    """The X position of a ball of the tee-offset set: the plan value moved linearly from the
    range ``plan.TEE_X_RANGE_M`` into the part of it where the full ball at rest is in the two
    images (``flopshot.synth.arrangement.common_view_x``). ``rig``: the full-size rig."""
    x0, x1 = plans.TEE_X_RANGE_M
    a, b = common_view_x(rig, geometry, z_m=BALL_Z_M, y_m=sp.tee_y_m)
    lo, hi = max(x0, a), min(x1, b)
    if not (math.isfinite(lo) and math.isfinite(hi)) or hi < lo:
        raise ValueError("the tee-offset range is not in the view of the two cameras")
    return lo + (sp.tee_x_m - x0) / (x1 - x0) * (hi - lo)


def shot_pattern(
    sp: plans.ShotPlan,
    shot: ShotSpec,
    session: plans.SessionPlan,
    profile: Profile,
    rig: StereoRig,
    geometry: SessionGeometry,
) -> FlashPattern:
    """The flashes of one shot: the profile pattern, the impact at the phase of the shot in the
    window of the set (the window is from the impact: ``ShotSpec.impact_us``, the start of the
    contact phase of the club model, or ``launch_us`` without it), and the changes of
    ``two_after`` and ``until_out`` (more flashes after the impact until a ball image leaves the
    image of a camera, 8 flashes at most; then a longer time between the flashes: the range of
    docs/safety.md section 2.4 is 8 flashes or fewer, 1500 us or more apart)."""
    lo, hi = session.window_us
    top = float(profile.period_us - 100) if hi is None else float(hi)
    first_after = lo + sp.phase * (top - lo)
    impact = shot.impact_us
    if sp.two_after:
        return pattern(profile, impact, first_after, before=profile.count - 2, after=2)
    pat = pattern(profile, impact, first_after)
    if not sp.until_out:
        return pat
    after = profile.after
    while (
        not leaves_image(shot, geometry, rig, pat) and profile.before + after < SAFETY_FLASHES_MAX
    ):
        after += 1
        pat = pattern(profile, impact, first_after, after=after)
    # 8 flashes: a longer time between the flashes (also in the range of section 2.4).
    period = profile.period_us
    while not leaves_image(shot, geometry, rig, pat) and period < plans.OUT_PERIOD_MAX_US:
        period += plans.OUT_PERIOD_STEP_US
        pat = pattern(profile, impact, first_after, after=after, period_us=period)
    return pat


# ---------------------------------------------------------------- sessions


def launch_us(index: int) -> float:
    return float(
        DEFAULT_CONTROLLER_START_US + round((FIRST_SHOT_AFTER_S + index * INTERVAL_S) * 1e6)
    )


def session_spec(
    set_name: str,
    session: plans.SessionPlan,
    *,
    profile: str,
    distance_m: float,
    scale: float,
    seed: int,
) -> SessionSpec:
    """The ``SessionSpec`` of one session of a set."""
    prof = PROFILES[profile]
    rig, base = unit(prof, distance_m, scale, session.along_m)
    moved = moved_geometry(base, *session.move)
    full_rig = unit(prof, distance_m, 1.0, session.along_m)[0] if session.tee_in_view else rig
    options = scene_options(session.objects)
    items = []
    for k, sp in enumerate(session.shots):
        geometry = moved if session.move_after is not None and k >= session.move_after else base
        shot = ShotSpec(
            ball_speed_mps=sp.ball_speed_mps,
            vla_deg=sp.vla_deg,
            hla_deg=sp.hla_deg,
            launch_us=launch_us(k),
            spin_rate_rpm=sp.spin_rate_rpm,
            spin_axis_deg=sp.spin_axis_deg,
            club_speed_mps=sp.club_speed_mps,
            ball_fixture_m=(sp.tee_x_m, sp.tee_y_m, BALL_Z_M),
        )
        if session.tee_in_view:
            x = tee_x_in_view(sp, full_rig, geometry)
            shot = replace(shot, ball_fixture_m=(x, sp.tee_y_m, BALL_Z_M))
        if options.club is not None:
            # The contact phase of the club model: the flashes are placed from the impact.
            shot = club_shot(shot, options.club, sp.club)
        pat = shot_pattern(sp, shot, session, prof, rig, geometry)
        shot_options = options
        if session.marked is not None:
            # A marked ball (the spin sets): its own orientation at rest and placement error.
            ball = placed_pattern(session.marked, session.ball_seed + k, session.placement_deg)
            shot_options = replace(options, marked_ball=ball)
        items.append(
            record_spec(
                shot,
                pat,
                shot_options,
                rig=rig,
                geometry=geometry,
                noise=True,
                club=sp.club,
                player="Synthetic",
            )
        )
    return SessionSpec(
        rig=rig,
        geometry=base,
        items=tuple(items),
        seed=seed,
        name=session_name(set_name, session, profile, distance_m),
        set_name=set_label(set_name, profile),
        # A measured profile: the notes of session.json tell the camera unit and the source of
        # its values (as ``flopshot-synth session --unit measured``). Other profiles: the
        # default notes, as before.
        notes=unit_notes("measured", base.distance_m, seed) if prof.measured else None,
    )


@dataclass(frozen=True, slots=True)
class Job:
    """One session to write: the key in the index and in the manifest, and its inputs."""

    key: str
    size: str
    profile: str
    set_name: str
    distance_m: float
    index: int
    count: int
    scale: float
    session: plans.SessionPlan

    @property
    def seed(self) -> int:
        return session_seed(self.set_name, self.profile, self.distance_m, self.index)

    @property
    def name(self) -> str:
        return session_name(self.set_name, self.session, self.profile, self.distance_m)

    def spec_json(self) -> dict[str, Any]:
        return plans.spec_json(
            self.set_name,
            self.session,
            profile=self.profile,
            distance_m=self.distance_m,
            scale=self.scale,
            seed=self.seed,
            name=self.name,
        )

    def folder(self, out: Path) -> Path:
        """The data root of the session in the output folder."""
        return Path(out) / self.profile / self.set_name / distance_text(self.distance_m)

    def spec(self) -> SessionSpec:
        return session_spec(
            self.set_name,
            self.session,
            profile=self.profile,
            distance_m=self.distance_m,
            scale=self.scale,
            seed=self.seed,
        )


def size_label(size: str, count: int | None, scale: float | None) -> str:
    """The size part of a key: ``full`` or ``ci``, or ``custom`` with another count or scale."""
    if (count is not None) or (scale is not None and scale != plans.SCALES[size]):
        return "custom"
    return size


def jobs(
    *,
    sets: Sequence[str] | None = None,
    profiles: Sequence[str] = (DEFAULT_PROFILE,),
    distances: Sequence[float] = plans.DISTANCES_M,
    size: str = "full",
    count: int | None = None,
    scale: float | None = None,
) -> list[Job]:
    """The sessions of the sets, in the order profile, set, distance, session."""
    if size not in plans.SIZES:
        raise ValueError(f"the size must be one of {', '.join(plans.SIZES)}")
    names = list(plans.SETS) if not sets else list(sets)
    known = {**plans.SETS, **plans.SPIN_SETS}
    unknown = [n for n in names if n not in known]
    if unknown:
        raise ValueError(f"unknown sets: {', '.join(unknown)}; the sets: {', '.join(known)}")
    bad = [p for p in profiles if p not in PROFILES]
    if bad:
        raise ValueError(f"unknown profiles: {', '.join(bad)}")
    sc = plans.SCALES[size] if scale is None else float(scale)
    label = size_label(size, count, scale)
    out = []
    for profile in profiles:
        for name in names:
            sessions = plans.plan_set(name, size, count)
            n = plans.set_def(name).counts[size] if count is None else int(count)
            for d in distances:
                for i, s in enumerate(sessions):
                    sname = session_name(name, s, profile, float(d))
                    key = "/".join((label, profile, name, distance_text(d), sname))
                    out.append(Job(key, label, profile, name, float(d), i, n, sc, s))
    return out


def write_job(
    job: Job, out: Path, *, pool: RenderPool | None = None, renders: SessionRenders | None = None
) -> SynthSession:
    """Write the session of ``job``. ``pool``: render the records in these worker processes
    (``flopshot.synth.parallel``; None: in this process). ``renders``: the renders of the jobs
    of a run (``render_ahead``); ``job`` must be the next job of it. The files are the same."""
    root = job.folder(out)
    root.mkdir(parents=True, exist_ok=True)
    # One BLAS thread also for the specification: the same calculation on each path.
    with one_blas_thread():
        if renders is None:
            return write_session(job.spec(), root, pool=pool)
        spec, frames = renders.next_session()
        if spec.seed != job.seed or spec.name != job.name:
            raise RuntimeError(f"the next session of the renders is {spec.name}, not {job.name}")
        return write_session(spec, root, frames=frames)


def render_ahead(
    todo: Sequence[Job], pool: RenderPool | None
) -> contextlib.AbstractContextManager[SessionRenders | None]:
    """The renders of the jobs of a run for ``write_job(..., renders=...)``: the workers get the
    tasks of the next sessions while a session is written (``SessionRenders``). ``todo``: the
    jobs that are written, in their order. None without a pool: no look-ahead."""
    if pool is None:
        return contextlib.nullcontext()
    return SessionRenders(pool, (job.spec for job in todo))


def write_sets(
    out: Path,
    todo: Sequence[Job],
    *,
    progress: Progress | None = None,
    on_session: Callable[[Job, SynthSession, float], None] | None = None,
    workers: int = 1,
) -> list[tuple[Job, SynthSession, float]]:
    """Write the sessions of ``todo``. ``on_session`` is called after each session with the
    time in seconds. ``workers``: the number of render processes (1: all in this process; more:
    one ``RenderPool`` for all the sessions). The files are the same for each number. With
    workers, a part of the renders of a session is made during the sessions before it
    (``render_ahead``): the time is then from the end of the session before it."""
    check_workers(workers)
    if workers == 1:
        return _write_all(out, todo, progress, on_session, None)
    with RenderPool(workers) as pool:
        return _write_all(out, todo, progress, on_session, pool)


def _write_all(
    out: Path,
    todo: Sequence[Job],
    progress: Progress | None,
    on_session: Callable[[Job, SynthSession, float], None] | None,
    pool: RenderPool | None,
) -> list[tuple[Job, SynthSession, float]]:
    say = progress or (lambda _t: None)
    done = []
    with render_ahead(todo, pool) as renders:
        for job in todo:
            t0 = time.perf_counter()
            session = write_job(job, out, pool=pool, renders=renders)
            dt = time.perf_counter() - t0
            say(f"{job.key}: {len(session.records)} shots, {dt:.1f} s")
            if on_session is not None:
                on_session(job, session, dt)
            done.append((job, session, dt))
    return done
