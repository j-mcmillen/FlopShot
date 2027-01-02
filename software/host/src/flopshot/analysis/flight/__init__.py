"""The flight fit (issue #627): one path of the ball, fitted to all the pictures of a shot.

The flash times are known. Thus a path tells where each ball image must be in each picture of each
camera. ``fit_flight`` finds the path whose predicted images agree with the pictures: a straight
flight from the ball at rest, or the flight after a bounce on the mat. It replaces the steps
associate, position and fit for the ball.

- ``pictures``: the pictures of a record and the flashes that each can have;
- ``optics``: the two cameras, and the image of a ball at a position;
- ``score``: how much each place of a picture looks like a ball, for the search;
- ``search``: the first values of the paths;
- ``measure``: the centre of a ball image, also if the club covers a part of it;
- ``path``: the least-squares fit of a path;
- ``engine``: the sequence of these steps, and the choice between the paths;
- ``spacing``: the check of a path with only two flashes;
- ``result``: the decision, the uncertainty and the data types of the analysis.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np

from flopshot.analysis.calibration import CameraCalibration, SessionCalibration
from flopshot.analysis.flight.engine import Candidate, PriorOf, Shot, at_impact, fit_paths
from flopshot.analysis.flight.measure import blurred
from flopshot.analysis.flight.optics import View
from flopshot.analysis.flight.path import Prior, Seen, solve
from flopshot.analysis.flight.pictures import CAMERAS, Pictures, record_pictures
from flopshot.analysis.flight.result import (
    Context,
    FlightResult,
    build,
    judge,
    not_a_hit,
    nothing,
    velocity_cov,
)
from flopshot.analysis.flight.score import ScoreMap, score_map
from flopshot.analysis.flight.search import Event, Rest, Scene
from flopshot.analysis.flight.shade import lamp_position
from flopshot.analysis.lenses import nominal_r_unit_fixture
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import BALL_RADIUS_M, BallObservation

log = logging.getLogger(__name__)

GRAVITY_MPS2 = 9.81
#: The threads for the score maps of the pictures. With the detector of the live analysis, which
#: runs at the same time in another process, not more than 4.
MAP_THREADS = 3


def _views(
    pictures: Pictures,
    camera: CameraCalibration,
    session: SessionCalibration | None,
    settings: AnalysisSettings,
) -> dict[str, View]:
    """The cameras that have a lens for the size of their pictures, and flashes."""
    out: dict[str, View] = {}
    t_b = np.asarray(camera.t_unit_cam_b if session is None else session.t_unit_cam_b)
    lamp = camera.strobe_unit_m
    if lamp is None:
        lamp = lamp_position(t_b, settings)
    for name in CAMERAS:
        shapes = {im.shape[::-1] for (c, _), im in pictures.images.items() if c == name}
        model = camera.cameras.get(name)
        if model is None or not pictures.flashes.get(name):
            continue
        if shapes != {(model.width_px, model.height_px)}:
            log.warning("camera %s: the calibration is for another image size: not used", name)
            continue
        if name == "a":
            out[name] = View(name, model, np.eye(3), np.zeros(3), lamp)
        else:
            out[name] = View(name, model, np.asarray(camera.R_unit_cam_b), t_b, lamp)
    return out


def _radii(views: dict[str, View], settings: AnalysisSettings) -> tuple[float, float]:
    """The radii of the ball images that are possible (px)."""
    focal = [v.model.fx_px for v in views.values()]
    part = 1.0 + settings.flight_grow_search
    small = min(focal) * BALL_RADIUS_M / settings.flight_distance_max_m * part
    large = max(focal) * BALL_RADIUS_M / settings.flight_distance_min_m * part
    return small, large


def _prepared(
    image: np.ndarray, r_min_px: float, r_max_px: float, settings: AnalysisSettings
) -> tuple[ScoreMap, np.ndarray, np.ndarray]:
    """What the fit needs of one picture: the score map, its peaks, and ``measure.blurred``."""
    made = score_map(image, r_min_px, r_max_px)
    return made, made.peaks(settings.flight_peak_min, settings.flight_peaks_max), blurred(image)


def fit_flight(
    pictures: Pictures,
    camera_calibration: CameraCalibration | None,
    session_calibration: SessionCalibration | None = None,
    *,
    detections: Sequence[BallObservation] = (),
    scale_sigma_ratio: float | None = None,
    impact_us: float | None = None,
    settings: AnalysisSettings | None = None,
) -> FlightResult:
    """The path of the ball of one shot.

    - ``pictures``: ``record_pictures`` of the record;
    - ``camera_calibration``: ``None`` gives the reason ``no_calibration``;
    - ``session_calibration``: the calibration that applies
      (``calibration.applicable_session_calibration``), or ``None``: the designed orientation then
      gives the up direction;
    - ``detections``: ball images of a detector (``BallObservation`` with the real frame), only
      more places for the ball at rest;
    - ``scale_sigma_ratio``: the relative uncertainty of the scale of stereo positions, or
      ``None``: not known;
    - ``impact_us``: the time of the impact from the microphone (controller us), or ``None``. It
      does not change the speed or the direction. In a picture with all the flashes, the ball
      images can agree with launch times one or more flashes apart: it selects one of them.
      Without it ``launch_us`` is then ``None``.
    """
    return solve_shot(
        pictures,
        camera_calibration,
        session_calibration,
        detections=detections,
        scale_sigma_ratio=scale_sigma_ratio,
        impact_us=impact_us,
        settings=settings,
    ).result


@dataclass(frozen=True, slots=True, eq=False)
class Solution:
    """The result of a shot with the values of the steps, for the evaluation and the tests."""

    result: FlightResult
    #: The candidates, the selected one first.
    candidates: tuple[Candidate, ...] = ()
    context: Context | None = None
    prior_of: PriorOf | None = None

    def halves(self) -> list[tuple[np.ndarray, np.ndarray]] | None:
        """The velocity at the start of the flight, and its covariance, from each second flash
        only (two values). The covariance has the terms of the images, not those of the calibration
        and the air. ``None``: one half has fewer than 2 flashes or cannot be solved."""
        if not self.candidates or self.context is None or self.prior_of is None:
            return None
        c, ctx = self.candidates[0], self.context
        times = sorted({x.t for x in c.seen if x.t is not None})
        out = []
        for k in (0, 1):
            part = [x for x in c.seen if x.t in times[k::2]]
            if len({x.t for x in part}) < 2:
                return None
            prior = self.prior_of(part, c.seen_rest, c.rest)
            half = solve(ctx.views, [*part, *c.seen_rest], c.path, prior, ctx.settings)
            if half is None:
                return None
            if not half.straight and np.isfinite(c.begin):
                half = half.moved(c.begin)
            out.append((half.v, velocity_cov(half, ctx.settings)))
        return out


def solve_shot(
    pictures: Pictures,
    camera_calibration: CameraCalibration | None,
    session_calibration: SessionCalibration | None = None,
    *,
    detections: Sequence[BallObservation] = (),
    scale_sigma_ratio: float | None = None,
    impact_us: float | None = None,
    settings: AnalysisSettings | None = None,
) -> Solution:
    """``fit_flight`` with the values of its steps."""
    s = settings or AnalysisSettings()
    if camera_calibration is None:
        return Solution(nothing(None, pictures, "no_calibration"))
    if any(len(flashes) > s.flight_flashes_max for flashes in pictures.flashes.values()):
        log.warning("flight fit: more than %d flashes: a damaged record", s.flight_flashes_max)
        return Solution(nothing(None, pictures, "no_path"))
    lit = pictures.with_light(s.flight_no_light_dn)
    pictures = lit if lit.images else pictures
    session = session_calibration
    views = _views(pictures, camera_calibration, session, s)
    if not views:
        return Solution(nothing(None, pictures, "no_calibration" if pictures.images else "no_path"))
    if session is not None:
        r_fix = np.asarray(session.R_unit_fixture, dtype=np.float64)
        up = r_fix[:, 2]
        tee = np.asarray(session.t_unit_fixture, dtype=np.float64) + BALL_RADIUS_M * up
    else:
        r_fix = nominal_r_unit_fixture(
            camera_calibration.R_unit_cam_b, camera_calibration.t_unit_cam_b
        )
        up, tee = r_fix[:, 2], None
    zero = min(f.t_us for name in views for f in pictures.flashes[name])
    events = {
        name: tuple(
            Event((f.t_us - zero) * 1e-6, f.kind, f.group, f.flash, f.frames)
            for f in pictures.flashes[name]
        )
        for name in views
    }
    small, large = _radii(views, s)
    keys = [key for key in pictures.images if key[0] in views]
    # OpenCV and NumPy do most of the work without the lock of Python: threads make it faster.
    with ThreadPoolExecutor(MAP_THREADS) as pool:
        made = list(pool.map(lambda key: _prepared(pictures.images[key], small, large, s), keys))
    maps = {key: m for key, (m, _, _) in zip(keys, made, strict=True)}
    peaks = {key: p for key, (_, p, _) in zip(keys, made, strict=True)}
    soft = {key: b for key, (_, _, b) in zip(keys, made, strict=True)}
    scene = Scene(
        views, maps, events, -GRAVITY_MPS2 * up, r_fix[:, 0], up, s, tee, peaks, pictures.stream
    )
    shot = Shot(scene, pictures.images, s, soft)
    impact_s = None if impact_us is None else (impact_us - zero) * 1e-6
    ctx = Context(shot, pictures, zero, r_fix, session, scale_sigma_ratio, s, impact_s)
    rests = scene.rests(_places(detections, views))

    across = np.cross(scene.ahead, up)
    tee_cov = r_fix @ np.diag([0.10, 0.04, 0.012]) ** 2 @ r_fix.T
    here_cov = np.eye(3) * 0.006**2

    def prior_of(seen: Sequence[Seen], still: Sequence[Seen], rest: Rest | None) -> Prior:
        one = len({x.camera for x in seen}) < 2
        place = cov = None
        if rest is not None and not still:
            place, cov = rest.p, here_cov
        elif rest is not None and len(still) < 2 and tee is not None:
            place, cov = tee, tee_cov
        return Prior(
            scene.gravity,
            place,
            cov,
            across if one else None,
            scene.ahead,
            np.radians(s.flight_side_sigma_deg),
        )

    found = fit_paths(shot, prior_of, rests, lambda c: not_a_hit(c, ctx) is None)
    if not found:
        return Solution(nothing(ctx, pictures, "no_path", rests[0] if rests else None), (), ctx)
    if impact_s is not None:
        found[0] = at_impact(shot, found[0], prior_of, impact_s)
    result = build(found[0], judge(found[0], found[1:], ctx), ctx)
    return Solution(result, tuple(found), ctx, prior_of)


def _places(detections: Sequence[BallObservation], views: dict[str, View]) -> dict[str, np.ndarray]:
    out = {}
    for name in views:
        rows = [(d.x, d.y, d.r, d.confidence) for d in detections if d.camera == name]
        if rows:
            out[name] = np.array(rows, dtype=np.float64)
    return out


__all__ = ["FlightResult", "Pictures", "Solution", "fit_flight", "record_pictures", "solve_shot"]
