"""From the selected path to the data types of the analysis (issue #627).

The decision if the path is a result (``judge``), the uncertainty of the velocity, and the objects
``Association``, ``BallPositions`` and ``BallFit`` for the other steps.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from flopshot.analysis.calibration import SessionCalibration
from flopshot.analysis.flight.engine import (
    Candidate,
    Check,
    Shot,
    launch_shifts,
    not_in_picture,
    quality,
    unused_between,
    value,
)
from flopshot.analysis.flight.optics import View
from flopshot.analysis.flight.path import Path, Seen
from flopshot.analysis.flight.pictures import CAMERAS, Pictures
from flopshot.analysis.flight.search import Rest
from flopshot.analysis.flight.spacing import spacing_evidence
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    Association,
    BallAtRest,
    BallFit,
    BallImage,
    BallObservation,
    BallPosition,
    BallPositions,
    Camera,
    Circle,
    FitChecks,
    FitReason,
    FitResidual,
    ImageCheck,
    StereoPair,
)


@dataclass(frozen=True, slots=True, eq=False)
class FlightResult:
    """The output of ``fit_flight``."""

    association: Association
    positions: BallPositions
    fit: BallFit


@dataclass(frozen=True, slots=True, eq=False)
class Context:
    """What the build of the result needs, in addition to the path."""

    shot: Shot
    pictures: Pictures
    #: The controller time of the time 0 of the fit (us).
    zero_us: float
    r_unit_fixture: np.ndarray
    session: SessionCalibration | None
    scale_sigma: float | None
    settings: AnalysisSettings
    #: The time of the impact from the microphone (s), or ``None``.
    impact_s: float | None = None

    @property
    def views(self) -> dict[str, View]:
        return self.shot.scene.views


# ---------------------------------------------------------------- the decision


def velocity(c: Candidate) -> np.ndarray:
    """The velocity at the start of the free flight."""
    return c.path.speed_at(c.begin) if math.isfinite(c.begin) else c.path.v


def _speed_sigma(path: Path, v: np.ndarray, s: AnalysisSettings) -> float:
    u = v / max(float(np.linalg.norm(v)), 1e-9)
    return math.sqrt(max(float(u @ velocity_cov(path, s) @ u), 0.0))


def velocity_cov(path: Path, s: AnalysisSettings) -> np.ndarray:
    """The covariance of the velocity from the images. The residuals show if the uncertainty of
    the centres is too small for this shot; ``flight_sigma_factor`` is the rest that the two halves
    of the images show."""
    assert path.cov is not None
    more = max(1.0, path.chi2 / path.dof) * s.flight_sigma_factor**2
    return path.cov[3:6, 3:6] * more


def not_a_hit(c: Candidate, ctx: Context) -> FitReason | None:
    """The reason if the speed or the direction is not possible for a hit."""
    s = ctx.settings
    v = ctx.r_unit_fixture.T @ velocity(c)
    if not s.fit_speed_min_mps <= float(np.linalg.norm(v)) <= s.fit_speed_max_mps:
        return "speed"
    if math.degrees(abs(math.atan2(v[1], v[0]))) > s.fit_side_max_deg:
        return "direction"
    return None


def judge(c: Candidate, others: Sequence[Candidate], ctx: Context) -> FitReason | None:
    """Why the path is not a result, or ``None``: it is one."""
    s = ctx.settings
    agree, off = c.count("agrees"), c.count("off")
    lost = c.count("not_measured")
    v = velocity(c)
    speed = float(np.linalg.norm(v))
    if (reason := not_a_hit(c, ctx)) is not None:
        return reason
    if len(c.flashes(ctx.views, s.flight_agree_px)) <= 2:
        # Two flashes cannot show that an unusual direction is wrong: a wrong place of the ball at
        # rest or the club in one image gives such a path.
        side = ctx.r_unit_fixture.T @ v
        if math.degrees(abs(math.atan2(side[1], side[0]))) > s.flight_side_deg:
            return "direction"
    if agree < s.flight_images_min or len({k.event.t for k in c.checks if k.used}) < 2:
        return "left_view" if len(c.checks) <= s.flight_images_min else "few_images"
    if off > max(s.flight_off_max, s.flight_off_part * len(c.checks)):
        return "image_mismatch"
    few = len(c.flashes(ctx.views, s.flight_agree_px)) <= s.flight_few_flashes
    if few and ctx.pictures.stream and quality(c) > s.flight_bounce_chi2:
        return "image_mismatch"  # few images must agree well: a wrong flash can also give a path
    if unused_between(ctx.shot, c) is not None:
        return "image_mismatch"
    if off + lost > s.flight_lost_part * len(c.checks) or quality(c) > s.flight_chi2_max:
        return "image_mismatch"
    if c.missing() or c.rest_missing:
        return "image_mismatch"
    if c.rest is not None and not c.path.straight:
        # The images of a flight after a bounce are after the bounce. Images of the club head can
        # give a flat "flight" that is at the mat only after most of them (issue #692).
        after = [k for k in c.checks if k.state == "agrees" and k.event.t > c.begin - 1e-3]
        if len(after) < s.flight_images_min:
            return "few_images"
    if _speed_sigma(c.path, v, s) > s.flight_speed_sigma_max * speed:
        return "few_images"
    best = value(c, s)
    for other in others:
        if value(other, s) < best - s.flight_rival_value or other.count("agrees") < agree:
            continue
        if not_a_hit(other, ctx) is not None:
            continue  # for example the ball at rest, "seen" at each flash
        w = velocity(other)
        if float(np.linalg.norm(w - v)) > s.flight_rival_speed * speed:
            return "few_images"  # two different paths explain the images almost equally well
    return None


# ---------------------------------------------------------------- the images


def _observation(
    view: View, p: np.ndarray, move: np.ndarray, frame: int, ctx: Context, cen, seen: float
) -> BallObservation:
    """The ball circle of an image: the circle of a ball at ``p``, moved by ``move`` (px)."""
    s = ctx.settings
    x, y, r = view.circles(p[None])[0]
    x, y = float(x + move[0]), float(y + move[1])
    image = ctx.pictures.images.get((view.camera, frame))
    grey, full = 0.0, 0.0
    if image is not None:
        h, w = image.shape
        x0, x1 = max(0, math.ceil(x - r)), min(w, math.floor(x + r) + 1)
        y0, y1 = max(0, math.ceil(y - r)), min(h, math.floor(y + r) + 1)
        if x1 > x0 and y1 > y0:
            yy, xx = np.ogrid[y0:y1, x0:x1]
            part = image[y0:y1, x0:x1][(xx - x) ** 2 + (yy - y) ** 2 <= r * r]
            if part.size:
                grey, full = float(part.mean()), float((part >= 255).mean())
    sigma = math.sqrt(float(np.trace(cen)) / 2.0 + s.flight_centre_sigma_px**2)
    return BallObservation(
        camera=view.camera,
        frame=0 if ctx.pictures.stream else frame,
        x=x,
        y=y,
        r=float(r),
        confidence=min(1.0, seen),
        centre_sigma_px=sigma,
        r_sigma_px=s.flight_radius_sigma_px,
        brightness=grey,
        saturated_fraction=full,
        arc_deg=360.0 * min(1.0, seen),
        merged=False,
        refined=True,
        image_frame=frame if ctx.pictures.stream else None,
    )


def _ball_image(k: Check, path: Path, ctx: Context) -> BallImage:
    assert k.centre is not None
    view = ctx.views[k.camera]
    move = k.centre.move + np.array([0.0, path.down_px if k.camera == "b" else 0.0])
    obs = _observation(view, path.at(k.event.t), move, k.frame, ctx, k.centre.cov, k.centre.seen)
    return BallImage(obs, False, k.event.flash, ctx.zero_us + 1e6 * k.event.t)


def _place(
    ctx: Context, path: Path, p: np.ndarray, seen: Sequence[Seen], spread_m: float
) -> tuple[np.ndarray, np.ndarray, float]:
    """The position of a ball from its images alone (centre and radius), its covariance and the
    RMS reprojection error (px). ``p``: the position on the path. ``spread_m``: how far from the
    path the ball can be; only for a direction that the images do not fix."""
    s = ctx.settings
    info = np.eye(3) / spread_m**2
    rhs = np.zeros(3)
    rows = []
    for x in seen:
        view = ctx.views[x.camera]
        down = np.array([0.0, path.down_px if x.camera == "b" else 0.0])
        h = 1e-5
        j = np.stack(
            [(view.project(p + h * e) - view.project(p - h * e)) / (2 * h) for e in np.eye(3)], 1
        )
        miss = x.xy - view.project(p) - down
        w = np.linalg.inv(x.cov + s.flight_centre_sigma_px**2 * np.eye(2))
        info += j.T @ w @ j
        rhs += j.T @ w @ miss
        grown = 1.0 + path.grow
        jr = grown * np.array(
            [(view.radius(p + h * e) - view.radius(p - h * e)) / (2 * h) for e in np.eye(3)]
        )
        wr = 1.0 / (x.r_sigma**2 + s.flight_radius_sigma_px**2)
        info += wr * np.outer(jr, jr)
        rhs += wr * jr * (x.r - grown * float(view.radius(p)))
        rows.append((j, miss))
    cov = np.linalg.inv(info)
    move = cov @ rhs
    rms = math.sqrt(float(np.mean([np.sum((m - j @ move) ** 2) for j, m in rows])))
    return p + move, cov, rms


def _as_seen(k: Check, path: Path, ctx: Context) -> Seen:
    assert k.centre is not None
    view = ctx.views[k.camera]
    return Seen(
        k.camera,
        k.event.t,
        k.xy + k.centre.move,
        k.centre.cov,
        float(view.radius(path.at(k.event.t))) + k.centre.grow,
        k.centre.grow_sigma,
    )


# ---------------------------------------------------------------- the ball at rest


def _rest(
    ctx: Context, rest: Rest | None, path: Path | None, seen: Sequence[Seen], before: int | None
) -> tuple[dict[Camera, BallImage | None], BallAtRest | None]:
    images: dict[Camera, BallImage | None] = dict.fromkeys(CAMERAS)
    if rest is None or not seen:
        return images, None
    s = ctx.settings
    if path is None:
        path = Path(
            True,
            0.0,
            rest.p,
            np.zeros(3),
            rest.p,
            0.0,
            s.flight_grow,
            np.zeros(3),
        )
    p, cov, rms = _place(ctx, path, path.rest, seen, 0.05)
    circles: dict[Camera, Circle | None] = dict.fromkeys(CAMERAS)
    for x in seen:
        view = ctx.views[x.camera]
        frames = [
            f for e in ctx.shot.scene.events.get(x.camera, ()) for f in e.frames if e.t >= 0.0
        ]
        obs = _observation(view, p, x.xy - view.project(p), frames[0], ctx, x.cov, 1.0)
        images[x.camera] = BallImage(obs, True, None, None)
        circles[x.camera] = Circle(obs.x, obs.y, obs.r)
    session = ctx.session
    fixture = None
    if session is not None:
        fixture = session.R_unit_fixture.T @ (p - session.t_unit_fixture)
    stereo = len({x.camera for x in seen}) == 2
    return images, BallAtRest(
        p_unit_m=p,
        p_unit_cov=cov,
        p_fixture_m=fixture,
        status="measured" if stereo else "estimated",
        method="stereo" if stereo else "radius",
        circles=circles,
        flashes_at_rest=before,
        reprojection_px=rms if stereo else None,
    )


# ---------------------------------------------------------------- the result


def _association(
    ctx: Context,
    at_rest: Mapping[Camera, BallImage | None],
    moving: Mapping[Camera, tuple[BallImage, ...]],
    pairs: tuple[StereoPair, ...],
    before: int | None,
) -> Association:
    return Association(
        flashes=ctx.pictures.ball_flashes,
        at_rest=at_rest,
        flashes_at_rest=before,
        moving=moving,
        pairs=pairs,
        club={c: () for c in CAMERAS},
    )


def nothing(ctx: Context | None, pictures: Pictures, reason: FitReason, rest: Rest | None = None):
    """The result without a path."""
    images: dict[Camera, BallImage | None] = dict.fromkeys(CAMERAS)
    at_rest = None
    if ctx is not None and rest is not None:
        still = Path(
            True,
            math.inf,
            rest.p,
            np.zeros(3),
            rest.p,
            0.0,
            ctx.settings.flight_grow,
            np.zeros(3),
        )
        first = [e.t for v in ctx.shot.scene.events.values() for e in v]
        seen = ctx.shot.rest_images(rest, still, min(first, default=0.0) + 1e-4)
        images, at_rest = _rest(ctx, rest, still, seen, None)
    empty: dict[Camera, tuple[BallImage, ...]] = {c: () for c in CAMERAS}
    association = Association(
        pictures.ball_flashes, images, None, empty, (), {c: () for c in CAMERAS}
    )
    positions = BallPositions((), at_rest, "none", None, nominal_lens=ctx is None)
    fit = BallFit(
        None, None, None, None, None, None, None, None, 0, (), None, False, "none", reason
    )
    return FlightResult(association, positions, fit)


def _launch(c: Candidate, ctx: Context) -> tuple[float | None, float | None]:
    """The time of the impact of the club (s) and its uncertainty. ``None``: not known, also if the
    images agree with launch times that are one or more flashes apart and the time of the impact
    does not select one of them. The club step must not take a club image after the impact."""
    path, s = c.path, ctx.settings
    assert path.cov is not None
    if c.rest is None:
        return None, None
    if path.straight:
        more = max(1.0, path.chi2 / path.dof) * s.flight_sigma_factor**2
        # The images can agree with more than one launch time (one picture with all the flashes).
        # The time of the impact, if it is known, selected one of them. And if the ball at rest is
        # possibly an image in flight, the launch was before it.
        if not c.rest_sure:
            return None, None
        if ctx.impact_s is None and launch_shifts(ctx.shot, c):
            return None, None
        return path.t0, math.sqrt(max(float(path.cov[6, 6]) * more, 0.0))
    if not math.isfinite(c.begin):
        return None, None
    # Before the bounce the ball had a larger horizontal speed: a bounce takes a part of it.
    up = ctx.shot.scene.up
    v = path.speed_at(c.begin)
    v = v - (v @ up) * up
    d = path.at(c.begin) - path.rest
    d = d - (d @ up) * up
    time = float(np.linalg.norm(d)) / max(float(np.linalg.norm(v)), 1.0)
    kept = s.flight_bounce_speed_kept
    return c.begin - time * kept, math.hypot(time * (1.0 - kept), 3e-4)


def build(c: Candidate, reason: FitReason | None, ctx: Context) -> FlightResult:
    """The result of a path. With a ``reason``: ``rejected``."""
    path, s = c.path, ctx.settings
    assert path.cov is not None
    launch, launch_sigma = _launch(c, ctx)
    before = None
    if c.rest is not None and launch is not None:
        before = sum(1 for f in ctx.pictures.ball_flashes if f.t_us < ctx.zero_us + 1e6 * launch)
    at_rest, rest_ball = _rest(ctx, c.rest, path, c.seen_rest, before)

    good = [k for k in c.checks if k.state == "agrees" and k.used and k.event.kind == "ball"]
    moving: dict[Camera, tuple[BallImage, ...]] = {
        cam: tuple(_ball_image(k, path, ctx) for k in good if k.camera == cam) for cam in CAMERAS
    }
    spacing = None
    if reason is None:
        launches = [] if launch is None else [launch]
        if path.straight and c.rest is not None:
            launches = [path.t0, *(path.t0 + d for d in launch_shifts(ctx.shot, c))]
        flashes = len(c.flashes(ctx.views, s.flight_agree_px))
        spacing = spacing_evidence(
            c, ctx.shot, launches, at_rest, moving, ctx.pictures, ctx.zero_us, s, flashes
        )
        if spacing is None:
            reason = "few_images"
    by_flash: dict[tuple[str, int, int], list[Check]] = {}
    for k in good:
        by_flash.setdefault(k.event.key, []).append(k)
    images = {
        (cam, 0 if ctx.pictures.stream else im.obs.frame, im.flash): im
        for cam in CAMERAS
        for im in moving[cam]
    }
    places: list[BallPosition] = []
    residuals: list[FitResidual] = []
    pairs: list[StereoPair] = []
    for (_, group, flash), checks in by_flash.items():
        t = checks[0].event.t
        t_us = ctx.zero_us + 1e6 * t
        on_path = path.at(t)
        p, cov, rms = _place(
            ctx, path, on_path, [_as_seen(k, path, ctx) for k in checks], s.flight_spread_m
        )
        mine = {k.camera: images[k.camera, group, flash] for k in checks}
        stereo = len(mine) == 2
        places.append(
            BallPosition(
                flash=flash,
                t_us=t_us,
                p_unit_m=p,
                p_unit_cov=cov,
                method="stereo" if stereo else "radius",
                reprojection_px=rms if stereo else None,
                frame=group,
                images=mine,
            )
        )
        miss = p - on_path
        residuals.append(
            FitResidual(group, flash, t_us, miss, float(miss @ np.linalg.solve(cov, miss)))
        )
        if stereo:
            gap = [k.centre.move[1] for k in checks if k.centre is not None]
            pairs.append(
                StereoPair(group, flash, t_us, mine["a"], mine["b"], float(gap[1] - gap[0]))
            )
    cameras = {k.camera for k in c.checks if k.state == "agrees" and k.used}
    method = "stereo" if len(cameras) == 2 else "radius"
    one = next(iter(cameras)) if len(cameras) == 1 else None
    positions = BallPositions(
        moving=tuple(places),
        at_rest=rest_ball,
        method=method if places else "none",
        radius_camera=one,
    )

    # The velocity at the start of the free flight, and its uncertainty.
    t0 = c.begin if math.isfinite(c.begin) else path.t0
    start = path if path.straight else path.moved(t0)
    assert start.cov is not None
    v0 = start.v
    speed = float(np.linalg.norm(v0))
    cov_fit = velocity_cov(start, s)
    # A turn of the cameras relative to each other (about the vertical axis) turns the path in the
    # horizontal plane. The vertical turn shows its usual size.
    if c.doubt is not None:
        cov_fit = cov_fit + np.outer(c.doubt, c.doubt)
    side = np.cross(v0, ctx.shot.scene.up)
    cov_fit = cov_fit + math.radians(s.flight_turn_sigma_deg) ** 2 * np.outer(side, side)
    mean = float(np.mean([k.event.t for k in good])) if good else t0
    drag = s.drag_k_per_m * speed * max(mean - t0, 0.0)
    scale = ctx.scale_sigma if method == "stereo" else None
    cov_v = cov_fit + ((scale or 0.0) ** 2 + drag**2) * np.outer(v0, v0)
    unit = v0 / speed

    def along(cov: np.ndarray) -> float:
        return math.sqrt(max(float(unit @ cov @ unit), 0.0))

    first = min((p.t_us for p in places if p.t_us is not None), default=None)
    launch_us = None if launch is None else ctx.zero_us + 1e6 * launch
    checks_out = FitChecks(
        rest_miss_m=(
            float(np.linalg.norm(path.start - path.rest))
            if path.straight and c.rest is not None
            else None
        ),
        flashes_before_launch=before,
        flashes_skipped=(
            None
            if launch_us is None or first is None
            else sum(1 for f in ctx.pictures.ball_flashes if launch_us < f.t_us < first)
        ),
        launch_lead_us=None if launch_us is None or first is None else first - launch_us,
        spacing_from_dark=spacing == "dark",
        contact_possible=ctx.pictures.stream
        and c.rest is None
        and len(c.flashes(ctx.views, s.flight_agree_px)) <= 2,
    )
    fit = BallFit(
        t0_us=ctx.zero_us + 1e6 * t0,
        p_unit_m=start.start,
        v_unit_mps=v0,
        v_unit_cov=cov_v,
        ball_speed_mps=speed,
        ball_speed_sigma_mps=along(cov_v),
        launch_us=launch_us,
        launch_sigma_us=None if launch_sigma is None else 1e6 * launch_sigma,
        n_positions=len(places),
        removed=tuple(
            sorted({k.event.flash for k in c.checks if k.state == "off" and k.event.kind == "ball"})
        ),
        chi2_per_dof=quality(c),
        gravity=True,
        status="ok" if reason is None else "rejected",
        reason=reason,
        method=method,
        radius_camera=one,
        p_unit_cov=start.cov[:3, :3],
        residuals=tuple(residuals),
        checks=checks_out,
        ball_speed_fit_sigma_mps=along(cov_fit),
        scale_sigma_ratio=scale,
        drag_sigma_ratio=drag,
        model="straight" if path.straight or c.rest is None else "bounce",
        bounce_us=(
            ctx.zero_us + 1e6 * c.begin
            if not path.straight and c.rest is not None and math.isfinite(c.begin)
            else None
        ),
        image_checks=tuple(_image_check(k, path, ctx) for k in c.checks),
        outside={} if path.straight and launch is None else _outside(c, t0, ctx),
    )
    return FlightResult(_association(ctx, at_rest, moving, tuple(pairs), before), positions, fit)


def _outside(c: Candidate, begin: float, ctx: Context) -> dict[Camera, tuple[int, ...]]:
    """``BallFit.outside``. An image that the edge of the picture cuts is not in it if the fit
    used the image."""
    flashes = [(f.flash, (f.t_us - ctx.zero_us) * 1e-6) for f in ctx.pictures.ball_flashes]
    out: dict[Camera, tuple[int, ...]] = {}
    for cam, view in ctx.views.items():
        times = {x.t for x in c.seen if x.camera == cam}
        events = ctx.shot.scene.events.get(cam, ())
        used = {e.flash for e in events if e.kind == "ball" and e.t in times}
        lost = not_in_picture(view, c.path, begin, flashes)
        out[view.camera] = tuple(n for n in lost if n not in used)
    return out


def _image_check(k: Check, path: Path, ctx: Context) -> ImageCheck:
    return ImageCheck(
        camera=k.camera,
        frame=k.frame,
        flash=k.event.flash if k.event.kind == "ball" else None,
        t_us=ctx.zero_us + 1e6 * k.event.t,
        x=float(k.xy[0]),
        y=float(k.xy[1]),
        r=float(ctx.views[k.camera].radius(path.at(k.event.t))),
        state=k.state,  # type: ignore[arg-type]
        distance_px=k.distance,
        used=k.used,
    )


__all__ = [
    "Context",
    "FlightResult",
    "build",
    "judge",
    "not_a_hit",
    "nothing",
    "velocity",
    "velocity_cov",
]
