"""The fit of a path to the pictures of a shot: from the search to the selected path (issue #627).

1. ``Scene.rests``: the places where the ball at rest can be.
2. ``Scene.launches`` and ``Scene.flights``: the first values of straight paths and of flights
   after a bounce.
3. ``_refine``: for each of them, the centres of the ball images near the path (``measure``) and
   the fit of the path to them (``solve``), some times with a smaller reach.
4. ``_examine``: each ball image that the path predicts fully in a picture is measured again and
   compared with the path (``Check``). No image is hidden.
5. ``_choose``: a straight path if it explains the images, else the flight after a bounce.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

import numpy as np

from flopshot.analysis.flight.measure import Centre, blurred, measure
from flopshot.analysis.flight.optics import View
from flopshot.analysis.flight.path import Path, Prior, Seen, shown, solve
from flopshot.analysis.flight.search import Event, Found, Rest, Scene, mat_time
from flopshot.analysis.settings import AnalysisSettings

#: The reach (px) of the measurement in each round of the fit.
_REACH = (14.0, 9.0, 6.0, 6.0)
#: A ball image this soon after the start of the free flight (s) can still be in contact.
_CONTACT_S = 3e-4


@dataclass(frozen=True, slots=True, eq=False)
class Check:
    """One ball image that the path predicts fully in a picture."""

    camera: str
    event: Event
    frame: int
    #: The predicted centre (px).
    xy: np.ndarray
    centre: Centre | None
    #: The distance of the measured centre from the predicted centre (px).
    distance: float | None
    state: str
    used: bool


@dataclass(frozen=True, slots=True, eq=False)
class Candidate:
    """A path with the images that it explains."""

    path: Path
    #: The time of the start of the free flight: the launch or the contact with the mat (s).
    begin: float
    rest: Rest | None
    checks: tuple[Check, ...]
    seen: tuple[Seen, ...]
    score: float
    #: The images between the launch and the bounce are not in ``checks``: their number.
    before: int = 0

    def count(self, state: str) -> int:
        return sum(1 for c in self.checks if c.state == state)

    def cameras(self) -> tuple[str, ...]:
        return tuple(sorted({c.camera for c in self.checks if c.state == "agrees"}))


@dataclass(slots=True, eq=False)
class Shot:
    """The pictures of one shot, ready for the measurements."""

    scene: Scene
    images: Mapping[tuple[str, int], np.ndarray]
    settings: AnalysisSettings
    soft: dict[tuple[str, int], np.ndarray] = field(default_factory=dict)
    rest_seen: dict[tuple[str, int], Seen | None] = field(default_factory=dict)

    def picture(self, cam: str, frame: int) -> np.ndarray | None:
        key = (cam, frame)
        if key not in self.soft:
            if key not in self.images:
                return None
            self.soft[key] = blurred(self.images[key])
        return self.soft[key]

    def _centre(
        self, view: View, frame: int, p: np.ndarray, path: Path, reach: float
    ) -> Centre | None:
        soft = self.picture(view.camera, frame)
        if soft is None:
            return None
        down = path.down_px if view.camera == "b" else 0.0
        r = float(view.radius(p))
        return measure(
            soft,
            view,
            p,
            self.settings,
            down_px=down,
            reach_px=reach,
            grow_px=path.grow * r,
            grow_sigma_px=self.settings.flight_grow_px,
        )

    def ball(self, view: View, event: Event, path: Path, reach: float) -> tuple[int, Centre] | None:
        """The best measurement of the ball image of one flash."""
        p = path.at(event.t)
        best = None
        for frame in event.frames:
            c = self._centre(view, frame, p, path, reach)
            if c is not None and (best is None or c.seen > best[1].seen):
                best = frame, c
        return best

    def rest_images(self, rest: Rest, path: Path, begin: float) -> list[Seen]:
        """The ball at rest in each picture with a flash before ``begin``."""
        out = []
        for cam, view in self.scene.views.items():
            found = []
            frames = sorted(
                {f for e in self.scene.events.get(cam, ()) if e.t < begin for f in e.frames}
            )
            for frame in frames:
                key = (f"{cam}{np.round(rest.p, 4).tolist()}", frame)
                if key not in self.rest_seen:
                    fixed = replace(path, straight=False, start=rest.p, v=np.zeros(3), grow=0.0)
                    c = self._centre(view, frame, rest.p, replace(fixed, down_px=0.0), 9.0)
                    self.rest_seen[key] = None if c is None else _seen(view, None, rest.p, c, 0.0)
                s = self.rest_seen[key]
                if s is not None:
                    found.append(s)
            if found:
                # The same ball in some pictures: one image, at the median place.
                xy = np.median([s.xy for s in found], axis=0)
                near = min(found, key=lambda s: float(np.hypot(*(s.xy - xy))))
                out.append(replace(near, xy=xy, r=float(np.median([s.r for s in found]))))
        return out


def _seen(view: View, t: float | None, p: np.ndarray, c: Centre, down: float) -> Seen:
    return Seen(
        view.camera,
        t,
        shown(view, p, down) + c.move,
        c.cov,
        float(view.radius(p)) + c.grow,
        c.grow_sigma,
    )


def _events_after(scene: Scene, cam: str, begin: float) -> list[Event]:
    return [e for e in scene.events.get(cam, ()) if e.t > begin + _CONTACT_S]


def _begin(scene: Scene, path: Path) -> float:
    """The start of the free flight (s)."""
    if path.straight:
        return path.t0
    floor = path.rest if np.any(path.rest) else scene.tee
    if floor is None:
        return -math.inf
    t, _ = mat_time(
        path.start[None], path.v[None], np.array([path.t0]), scene.gravity, scene.up, floor
    )
    return float(t[0]) if math.isfinite(t[0]) else -math.inf


def _same(scene: Scene, a: Path, b: Path) -> bool:
    """True if two paths give almost the same ball images: one result is sufficient."""
    if a.straight != b.straight:
        return False
    if a.straight and abs(a.t0 - b.t0) > 4e-4:
        return False
    begin = max(_begin(scene, a), _begin(scene, b))
    for cam, view in scene.views.items():
        t = np.array([e.t for e in _events_after(scene, cam, begin)])
        if not len(t):
            continue
        xa, xb = shown(view, a.at(t), a.down_px), shown(view, b.at(t), b.down_px)
        near = view.inside(xa, 0.0) | view.inside(xb, 0.0)
        if np.any(np.hypot(*(xa - xb)[near].T) > 4.0):
            return False
    return True


def _refine(shot: Shot, found: Found, prior_of, known: Sequence[Candidate]) -> Candidate | None:
    scene, s = shot.scene, shot.settings
    path = found.path
    seen: list[Seen] = []
    used: set[tuple[str, int, str]] = set()
    for k, reach in enumerate(_REACH):
        begin = _begin(scene, path)
        seen, used = [], set()
        times = []
        for cam, view in scene.views.items():
            for e in _events_after(scene, cam, begin):
                p = path.at(e.t)
                xy = shown(view, p, path.down_px)
                r = float(view.radius(p))
                if not np.all(np.isfinite(xy)) or not view.inside(xy, 0.25 * r):
                    continue
                got = shot.ball(view, e, path, reach)
                if got is None or got[1].seen < s.flight_seen_min:
                    continue
                seen.append(_seen(view, e.t, p, got[1], path.down_px))
                used.add((cam, e.flash, e.kind))
                times.append(e.t)
        least = 2 if path.straight else 4
        if len(seen) < least or len(set(times)) < 2 - (path.straight and len(seen) >= 2):
            return None
        rest_seen = [] if found.rest is None else shot.rest_images(found.rest, path, begin)
        if not path.straight and k == 0:
            path = path.moved(float(np.mean(times)))
        prior = prior_of(seen, rest_seen, found.rest)
        first = replace(path, rest=path.rest if found.rest is None else found.rest.p)
        new = solve(scene.views, [*seen, *rest_seen], first, prior, s)
        if new is None or not np.all(np.isfinite(new.at(0.0))):
            return None
        if found.rest is None:
            new = replace(new, rest=path.rest)
        path = new
        if k < 2 and any(_same(scene, path, c.path) for c in known):
            return None
    begin = _begin(scene, path)
    checks = _examine(shot, path, begin, used)
    before = 0
    return Candidate(path, begin, found.rest, checks, tuple(seen), found.score, before)


def _examine(
    shot: Shot, path: Path, begin: float, used: set[tuple[str, int, str]]
) -> tuple[Check, ...]:
    """The comparison of each predicted ball image with the pictures."""
    scene, s = shot.scene, shot.settings
    out = []
    for cam, view in scene.views.items():
        for e in _events_after(scene, cam, begin):
            p = path.at(e.t)
            xy = shown(view, p, path.down_px)
            if not np.all(np.isfinite(xy)) or not view.inside(xy, float(view.radius(p)) + 2.0):
                continue
            got = shot.ball(view, e, path, s.flight_check_reach_px)
            frame = e.frames[0] if got is None else got[0]
            centre = None if got is None else got[1]
            if centre is not None and centre.seen < s.flight_seen_min:
                centre = None
            distance = None if centre is None else float(np.hypot(*centre.move))
            state = "not_measured"
            if distance is not None:
                state = "agrees" if distance <= s.flight_agree_px else "off"
            was_used = (cam, e.flash, e.kind) in used and state != "not_measured"
            out.append(Check(cam, e, frame, xy, centre, distance, state, was_used))
    out.sort(key=lambda c: (c.event.t, c.camera))
    return tuple(out)


def _value(c: Candidate, s: AnalysisSettings) -> float:
    """How well a path explains the pictures: more images that agree is better, and an image that
    does not agree costs more than one that cannot be measured."""
    total = 0.0
    for k in c.checks:
        if k.state == "agrees" and k.centre is not None and k.distance is not None:
            total += k.centre.seen * (1.0 - 0.5 * (k.distance / s.flight_agree_px) ** 2)
        elif k.state == "off":
            total -= 0.8
        else:
            total -= 0.5
    return total - 0.1 * max(0.0, c.path.chi2 / c.path.dof - 2.0)


def fit_paths(shot: Shot, prior_of, rests: Sequence[Rest]) -> list[Candidate]:
    """The candidates, the best first."""
    scene, s = shot.scene, shot.settings
    out: list[Candidate] = []
    starts: list[Found] = []
    straight = scene.launches(rests, one_camera=True)
    starts.extend(straight[: 2 * s.flight_starts_max])
    starts.extend(scene.flights(rests)[: 2 * s.flight_starts_max])
    for f in starts:
        c = _refine(shot, f, prior_of, out)
        if c is not None:
            out.append(c)
    out.sort(key=lambda c: -_value(c, s))
    return out
