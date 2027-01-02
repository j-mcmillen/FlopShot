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

import itertools
import math
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace

import numpy as np

from flopshot.analysis.flight.measure import Centre, Look, blurred, measure
from flopshot.analysis.flight.optics import View
from flopshot.analysis.flight.path import Path, Prior, Seen, shown, solve
from flopshot.analysis.flight.search import Event, Found, Rest, Scene, mat_time
from flopshot.analysis.settings import AnalysisSettings

#: Gives the ``Prior`` for the images of the moving ball, those of the ball at rest, and the place
#: of the ball at rest.
PriorOf = Callable[[Sequence[Seen], Sequence[Seen], Rest | None], Prior]

#: The reach (px) of the measurement in each round of the fit.
_REACH = (14.0, 9.0, 6.0, 6.0)
#: The rounds stop if the images of the path move less than this (px).
_SAME_PX = 0.5
#: A ball image this soon after the start of the free flight (s) can still be in contact.
_CONTACT_S = 3e-4
#: Two times that differ by less than this (s) are the time of the same flash.
_SAME_TIME_S = 5e-5
#: The smallest uncertainty (s) of the launch time of a flight after a bounce.
BOUNCE_SIGMA_S = 3e-4
#: A launch time this near to a flash (s) is possibly the time of that flash (``rest_is_sure``).
_FIRST_FLASH_S = 1e-4
#: A flight through the image of the "ball at rest" is not correct if that image adds more than
#: this to the squared residuals.
_FLIES_CHI2 = 9.0
#: The first flash was during the contact with the club if it adds more than this to the squared
#: residuals (four values: two centres; 1 of 100 without a contact is higher than 13).
_CONTACT_CHI2 = 13.0
#: A ball image between two images of a path (``unused_between``): the smallest distance of the two
#: images (m, 1.4 times the diameter of the ball), and the smallest part of its outline.
_BETWEEN_M, _BETWEEN_SEEN = 0.06, 0.45
#: A ball image is fully in the picture if its centre is this far from the edge: a part of the
#: radius, and px.
FULL_MARGIN = (1.0, 2.0)
#: Two flights whose velocities differ by less than this part are the same flight.
_SAME_VELOCITY = 0.01


@dataclass(frozen=True, slots=True, eq=False)
class Expected:
    """One ball image that a path predicts."""

    view: View
    event: Event
    #: The position of the ball (unit frame, m), its place in the picture and its radius (px).
    p: np.ndarray
    xy: np.ndarray
    r: float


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
    #: True if the picture is dark at the predicted place: no ball is there. Not measured can also
    #: mean that the club or another ball image covers the ball.
    dark: bool = False


@dataclass(frozen=True, slots=True, eq=False)
class Candidate:
    """A path with the images that it explains."""

    path: Path
    #: The time of the start of the free flight: the launch or the contact with the mat (s).
    begin: float
    rest: Rest | None
    checks: tuple[Check, ...]
    #: The images of the fit, and the ball at rest in the pictures before the launch.
    seen: tuple[Seen, ...]
    seen_rest: tuple[Seen, ...]
    score: float
    #: False: the ball at rest can be one of the images in flight (issue #692, ``rest_is_sure``).
    rest_sure: bool = True
    #: The number of the pictures that do not show the ball at rest, but must (``rest_missing``).
    rest_missing: int = 0
    #: How much the velocity (m/s) changes without the first flash (``_with_contact``).
    doubt: np.ndarray | None = None

    def missing(self) -> int:
        """The number of the flashes whose ball image is in no camera, at dark places."""
        flashes: dict[tuple[str, int, int], bool] = {}
        for c in self.checks:
            flashes[c.event.key] = flashes.get(c.event.key, True) and c.dark
        return sum(flashes.values())

    def count(self, state: str) -> int:
        return sum(1 for c in self.checks if c.state == state)

    def flashes(self, views: Mapping[str, View], agree_px: float) -> tuple[float, ...]:
        """The times of the flashes whose ball images the fit used and that agree with the path.
        ``checks`` has only the images that are fully in a picture. The fit also uses an image that
        the edge of the picture cuts, if enough of its outline is visible: it shows the time of its
        flash as well. An image with a check that does not agree never counts."""
        times = {k.event.t for k in self.checks if k.state == "agrees" and k.used}
        full = {(k.camera, k.event.t) for k in self.checks}
        for x in self.seen:
            if x.t is not None and (x.camera, x.t) not in full:
                miss = shown(views[x.camera], self.path.at(x.t), self.path.down_px) - x.xy
                if float(np.hypot(*miss)) <= agree_px:
                    times.add(x.t)
        return tuple(sorted(times))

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

    def level(self, cam: str, xy: np.ndarray, r: float, frames: Sequence[int]) -> float:
        """The grey level (median) in the middle of a ball image with the radius ``r`` at ``xy``:
        the largest one of the pictures ``frames``."""
        r, (x, y) = 0.6 * r, xy
        found = 0.0
        for frame in frames:
            soft = self.picture(cam, frame)
            if soft is not None:
                part = soft[
                    max(0, int(y - r)) : int(y + r) + 1, max(0, int(x - r)) : int(x + r) + 1
                ]
                if part.size:
                    found = max(found, float(np.median(part)))
        return found

    def _look(
        self, view: View, frame: int, p: np.ndarray, path: Path, first: bool = False
    ) -> Look | None:
        soft = self.picture(view.camera, frame)
        if soft is None:
            return None
        r = float(view.radius(p))
        return Look(
            soft,
            view,
            p,
            down_px=path.down_px if view.camera == "b" else 0.0,
            grow_px=path.grow * r,
            # The size of the edge of this ball is not known before the first fit.
            grow_sigma_px=max(
                self.settings.flight_grow_px,
                self.settings.flight_grow_first * r if first else 0.0,
            ),
        )

    def balls(
        self, expected: Sequence[Expected], path: Path, reach: float, first: bool = False
    ) -> list[tuple[int, Centre] | None]:
        """The best measurement of each ball image that ``path`` predicts."""
        looks, where = [], []
        for k, x in enumerate(expected):
            for frame in x.event.frames:
                look = self._look(x.view, frame, x.p, path, first)
                if look is not None:
                    looks.append(look)
                    where.append((k, frame))
        out: list[tuple[int, Centre] | None] = [None] * len(expected)
        found = measure(looks, self.settings, reach_px=reach)
        for (k, frame), c in zip(where, found, strict=True):
            best = out[k]
            if c is not None and (best is None or c.seen > best[1].seen):
                out[k] = frame, c
        return out

    def rest_images(self, rest: Rest, path: Path, begin: float) -> list[Seen]:
        """The ball at rest in each picture with a flash before ``begin``."""
        out = []
        fixed = replace(path, straight=False, start=rest.p, v=np.zeros(3), down_px=0.0)
        keys: dict[str, list[tuple[str, int]]] = {}
        looks, new = [], []
        for cam, view in self.scene.views.items():
            frames = sorted(
                {f for e in self.scene.events.get(cam, ()) if e.t < begin for f in e.frames}
            )
            keys[cam] = [rest_key(cam, rest, frame) for frame in frames]
            for key in keys[cam]:
                if key not in self.rest_seen:
                    self.rest_seen[key] = None
                    look = self._look(view, key[1], rest.p, fixed, True)
                    if look is not None:
                        looks.append(look)
                        new.append(key)
        for key, look, c in zip(
            new, looks, measure(looks, self.settings, reach_px=9.0), strict=True
        ):
            if c is not None:
                self.rest_seen[key] = _seen(
                    look.view, None, shown(look.view, rest.p, 0.0), c, rest.p
                )
        for cam in self.scene.views:
            found = [s for s in (self.rest_seen[key] for key in keys[cam]) if s is not None]
            if found:
                # The same ball in some pictures: one image, at the median place.
                xy = np.median([s.xy for s in found], axis=0)
                near = min(found, key=lambda s: float(np.hypot(*(s.xy - xy))))
                out.append(replace(near, xy=xy, r=float(np.median([s.r for s in found]))))
        return out


def rest_key(cam: str, rest: Rest, frame: int) -> tuple[str, int]:
    """The key of ``Shot.rest_seen``."""
    return cam + str(np.round(rest.p, 4).tolist()), frame


def _seen(view: View, t: float | None, xy: np.ndarray, c: Centre, p: np.ndarray) -> Seen:
    """``xy``: the predicted place of a ball at ``p``, and ``c`` its measurement."""
    return Seen(
        view.camera,
        t,
        xy + c.move,
        c.cov,
        float(view.radius(p)) + c.grow,
        c.grow_sigma,
    )


def _predicted(
    scene: Scene, path: Path, begin: float, rest: Rest | None, margin: tuple[float, float]
) -> list[Expected]:
    """The ball images of the free flight that begins at ``begin``. ``margin``: how far from the
    edge of the picture their centres are, as a part of the radius and in px."""
    out = []
    for cam, view in scene.views.items():
        events = _events_after(scene, cam, begin)
        if not events:
            continue
        p = path.at(np.array([e.t for e in events]))
        xy = shown(view, p, path.down_px, each=True)
        r = view.radius(p)
        keep = np.all(np.isfinite(xy), axis=1) & view.inside(xy, margin[0] * r + margin[1])
        if rest is not None:
            # Almost at the image of the ball at rest: the picture does not tell if it moved.
            away = view.project_each(p) - view.project(path.rest)
            keep &= ~(np.hypot(away[:, 0], away[:, 1]) < scene.settings.flight_still_part * r)
        out.extend(Expected(view, events[k], p[k], xy[k], float(r[k])) for k in np.nonzero(keep)[0])
    return out


def not_in_picture(
    view: View, path: Path, begin: float, flashes: Sequence[tuple[int, float]]
) -> tuple[int, ...]:
    """The numbers of the ``flashes`` (number, time in s) of the free flight that begins at
    ``begin``, at which the ball is not fully in the picture of ``view`` (issue #683)."""
    mine = [(n, t) for n, t in flashes if t > begin + _CONTACT_S]
    if not mine:
        return ()
    p = path.at(np.array([t for _, t in mine]))
    xy = shown(view, p, path.down_px)
    full = view.inside(xy, FULL_MARGIN[0] * view.radius(p) + FULL_MARGIN[1])
    return tuple(n for (n, _), ok in zip(mine, full, strict=True) if not ok)


def _events_after(scene: Scene, cam: str, begin: float) -> list[Event]:
    return [e for e in scene.events.get(cam, ()) if e.t > begin + _CONTACT_S]


def _begin(scene: Scene, path: Path, sink: float = 0.0) -> float:
    """The start of the free flight (s). After a bounce: the time when the ball is at the height of
    the ball at rest, less ``sink`` (m), on its way up."""
    if path.straight:
        return path.t0
    floor = path.rest if np.any(path.rest) else scene.tee
    if floor is None:
        return -math.inf
    t, _ = mat_time(
        path.start[None],
        path.v[None],
        np.array([path.t0]),
        scene.gravity,
        scene.up,
        floor - sink * scene.up,
    )
    if math.isfinite(t[0]):
        return float(t[0])
    # Always higher than the mat: the lowest point of the path.
    return path.t0 - float(path.v @ scene.up) / float(scene.gravity @ scene.up)


def _first(scene: Scene, path: Path, checks: Sequence[tuple[float, bool]], begin: float) -> float:
    """The start of a flight after a bounce, from the images: an image near the mat that does not
    agree, before all the images that agree, is before the bounce.

    ``checks``: the time of each image, and True if it agrees."""
    if path.straight:
        return begin
    good = [t for t, ok in checks if ok]
    if not good:
        return begin
    floor = path.rest if np.any(path.rest) else scene.tee
    for t, ok in checks:
        if ok or t >= min(good) or floor is None:
            continue
        if float((path.at(t) - floor) @ scene.up) < scene.settings.flight_bounce_height_m:
            begin = max(begin, t - _CONTACT_S + 1e-6)
    return begin


def _same(scene: Scene, a: Path, b: Path) -> bool:
    """True if two paths give almost the same ball images: one result is sufficient."""
    if a.straight != b.straight:
        return False
    if a.straight and abs(a.t0 - b.t0) > 4e-4:
        return False
    if np.any(a.rest) and np.any(b.rest) and np.linalg.norm(a.rest - b.rest) > 0.012:
        return False
    first, last = sorted((_begin(scene, a), _begin(scene, b)))
    images = 0
    for cam, view in scene.views.items():
        t = np.array([e.t for e in _events_after(scene, cam, last)])
        if a.straight and len(_events_after(scene, cam, first)) != len(t):
            return False
        if not len(t):
            continue
        xa, xb = shown(view, a.at(t), a.down_px), shown(view, b.at(t), b.down_px)
        near = view.inside(xa, 0.0) | view.inside(xb, 0.0)
        if np.any(np.hypot(*(xa - xb)[near].T) > 4.0):
            return False
        images += int(np.count_nonzero(near))
    # Without an image in the view, nothing shows that they are equal.
    return images > 0


def _refine(
    shot: Shot,
    found: Found,
    prior_of: PriorOf,
    known: Sequence[Candidate],
    after: float = -math.inf,
    again: bool = False,
    away: bool = False,
) -> Candidate | None:
    """The fit from one start. ``known``: the results until now; the fit stops if it gives one of
    them again. ``after``: the ball bounces after this time (s). ``again``: the second fit with
    another ball at rest (``Scene.rest_on``). ``away``: ``Scene.can_be_away``."""
    scene, s = shot.scene, shot.settings
    path = found.path
    rest_seen: list[Seen] = []
    used: set[tuple[str, tuple[str, int, int]]] = set()
    sink = s.flight_bounce_sink_m
    for k, reach in enumerate(_REACH):
        begin = max(_begin(scene, path, sink), after)
        seen, used = [], set()
        times = []
        before = []
        expected = _predicted(scene, path, begin, found.rest, (0.25, 0.0))
        for x, got in zip(expected, shot.balls(expected, path, reach, k == 0), strict=True):
            if got is None or got[1].seen < s.flight_seen_min:
                continue
            seen.append(_seen(x.view, x.event.t, x.xy, got[1], x.p))
            used.add((x.view.camera, x.event.key))
            times.append(x.event.t)
            before.append(x.xy)
        least = 2 if path.straight else 3
        if len(seen) < least or len(set(times)) < 2 - (path.straight and len(seen) >= 2):
            return None
        # A bounce can have more images before it: only for a straight path.
        if path.straight and k > 0 and len(seen) < s.flight_seen_part * len(expected):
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
        xy = np.empty((len(seen), 2))
        for cam, view in scene.views.items():
            mine = np.array([i for i, x in enumerate(seen) if x.camera == cam], dtype=np.intp)
            xy[mine] = shown(view, path.at(np.array(times)[mine]), path.down_px, each=True)
        # A place that is not in front of the camera (NaN) does not count.
        change = float(np.fmax.reduce(np.hypot(*(xy - before).T), initial=0.0))
        miss = np.hypot(*(xy - [x.xy for x in seen]).T)
        agree = list(zip(times, (miss <= s.flight_agree_px).tolist(), strict=True))
        after = _first(scene, path, agree, after)
        # The same path without a ball at rest is no reason to stop: it tells less.
        # But if the "ball at rest" is possibly an image in flight, it tells more.
        equal = (
            c
            for c in known
            if (c.rest is None) == (found.rest is None) or (c.rest is not None and not away)
        )
        if k < 2 and any(_same(scene, path, c.path) for c in equal):
            return None
        if k >= 1 and change < _SAME_PX:
            break  # one more round measures the same edges
    left = path.t0 if path.straight else max(_begin(scene, path), after)
    if found.rest is not None and -math.inf < left < scene.first_time():
        return None  # a flash showed the ball at rest: the launch (or the bounce) is after it
    if path.straight and np.linalg.norm(path.start - path.rest) > s.flight_rest_miss_max_m:
        # The path does not come from the ball at rest: that place can be wrong.
        place = None if again else scene.rest_on(path.at, min(x.t or 0.0 for x in seen))
        if place is None:
            return None
        t0, rest = place
        start = replace(path, t0=t0, start=rest.p, rest=rest.p)
        return _refine(shot, Found(start, rest, found.score), prior_of, known, after, True, away)
    if abs(path.down_px) > s.flight_down_max_px:
        return None  # the images of the two cameras are not from the same flashes
    begin = max(_begin(scene, path, sink), after)
    checks = _examine(shot, path, begin, used, found.rest)
    first = _first(scene, path, [(c.event.t, c.state == "agrees") for c in checks], begin)
    checks = tuple(c for c in checks if c.event.t > first + _CONTACT_S)
    made = Candidate(
        path,
        max(_begin(scene, path), first),
        found.rest,
        checks,
        tuple(seen),
        tuple(rest_seen),
        found.score,
        rest_is_sure(shot, path, begin, found.rest),
    )
    return replace(made, rest_missing=rest_missing(shot, made, _first_launch(scene, made, begin)))


def before_bounce(scene: Scene, c: Candidate) -> float:
    """The time (s) from the launch to the bounce at ``c.begin``, for a ball with the horizontal
    speed that it has after the bounce. Before the bounce it was faster: the true time is less."""
    path, up = c.path, scene.up
    v, d = path.speed_at(c.begin), path.at(c.begin) - path.rest
    v, d = v - (v @ up) * up, d - (d @ up) * up
    return float(np.linalg.norm(d)) / max(float(np.linalg.norm(v)), 1.0)


def _first_launch(scene: Scene, c: Candidate, begin: float) -> float:
    """The earliest launch time (s) of a path that begins at ``begin``. Before a bounce the ball is
    away from its place at rest: a dark place there is then usual."""
    if c.path.straight or c.rest is None:
        return begin
    return c.begin - before_bounce(scene, c) - BOUNCE_SIGMA_S if math.isfinite(c.begin) else begin


def rest_is_sure(shot: Shot, path: Path, begin: float, rest: Rest | None) -> bool:
    """False if the "ball at rest" of a path can be one of its images in flight (stream mode, issue
    #692). A ball at rest is in the picture at each flash before ``begin``, a ball in flight is at
    that place at one flash only. Thus the place is not sure if one flash explains all the pictures
    that show it, and if, for a straight path, the launch time is the time of a flash: a flight
    passes the place at such a time."""
    scene = shot.scene
    if rest is None or not scene.stream:
        return True
    flashes: set[tuple[str, int, int]] | None = None
    for cam, events in scene.events.items():
        for frame in {f for e in events for f in e.frames}:
            if shot.rest_seen.get(rest_key(cam, rest, frame)) is not None:
                mine = {e.key for e in events if frame in e.frames and e.t < begin + _FIRST_FLASH_S}
                flashes = mine if flashes is None else flashes & mine
    if flashes is not None and not flashes:
        return True
    if not path.straight:
        return False
    times = np.array([e.t for events in scene.events.values() for e in events])
    return float(np.abs(times - path.t0).min()) > _FIRST_FLASH_S


def _examine(
    shot: Shot,
    path: Path,
    begin: float,
    used: set[tuple[str, tuple[str, int, int]]],
    rest: Rest | None,
) -> tuple[Check, ...]:
    """The comparison of each predicted ball image with the pictures."""
    scene, s = shot.scene, shot.settings
    out = []
    expected = _predicted(scene, path, begin, rest, FULL_MARGIN)
    balls = shot.balls(expected, path, s.flight_check_reach_px)
    for x, got in zip(expected, balls, strict=True):
        cam, e = x.view.camera, x.event
        frame = e.frames[0] if got is None else got[0]
        centre = None if got is None else got[1]
        if centre is not None and centre.seen < s.flight_seen_min:
            centre = None
        distance = None if centre is None else float(np.hypot(*centre.move))
        state = "not_measured"
        if distance is not None:
            state = "agrees" if distance <= s.flight_agree_px else "off"
        was_used = (cam, e.key) in used and state != "not_measured"
        out.append(Check(cam, e, frame, x.xy, centre, distance, state, was_used))
    out.sort(key=lambda c: (c.event.t, c.camera))
    return tuple(_dark(shot, path, out))


def _dark(shot: Shot, path: Path, checks: Sequence[Check]) -> Iterator[Check]:
    """The checks, with ``dark`` for the images that are not measured."""

    def level(c: Check) -> float:
        r = float(shot.scene.views[c.camera].radius(path.at(c.event.t)))
        return shot.level(c.camera, c.xy, r, c.event.frames)

    usual: dict[str, float] = {}
    for cam in shot.scene.views:
        levels = [level(c) for c in checks if c.camera == cam and c.state == "agrees"]
        if levels:
            usual[cam] = float(np.median(levels))
    for c in checks:
        if c.state == "not_measured" and c.camera in usual:
            c = replace(c, dark=level(c) < shot.settings.flight_dark_part * usual[c.camera])
        yield c


def value(c: Candidate, s: AnalysisSettings) -> float:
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
    total -= c.missing() + c.rest_missing
    if c.rest is None:
        total -= s.flight_no_rest_cost
    # Images of the two cameras from different flashes can agree with a wrong path, but only with
    # an unusual difference between the cameras or an unusual size of the ball.
    odd = (c.path.down_px / s.flight_down_sigma_px) ** 2
    odd += ((c.path.grow - s.flight_grow) / s.flight_grow_sigma) ** 2
    total -= s.flight_odd_cost * odd
    return total - 0.1 * max(0.0, c.path.chi2 / c.path.dof - 2.0)


def _later(shot: Shot, c: Candidate, prior_of: PriorOf) -> Iterator[Candidate]:
    """Flights that begin at a bounce between the first images of ``c``: for a path that does not
    pass its images well. The ball can touch the mat after one or more images."""
    s = shot.settings
    floor = c.path.rest if np.any(c.path.rest) else shot.scene.tee
    if floor is None:
        return
    times = sorted({k.event.t for k in c.checks})
    for t in times[:-2]:
        height = float((c.path.at(t) - floor) @ shot.scene.up)
        if height > s.flight_bounce_height_m:
            return
        start = c.path.moved(t) if not c.path.straight else c.path
        free = replace(start, straight=False, t0=t, start=c.path.at(t), v=c.path.speed_at(t))
        after = _refine(shot, Found(free, c.rest, c.score), prior_of, (), after=t)
        if after is not None:
            yield after


def quality(c: Candidate) -> float:
    """The mean squared residual of the images (in standard uncertainties)."""
    return c.path.chi2 / c.path.dof


def _enough(
    scene: Scene,
    c: Candidate,
    start: Found,
    possible: Callable[[Candidate], bool],
    s: AnalysisSettings,
) -> bool:
    """True if a path from ``start`` cannot be better than ``c``, which passes all its images: it
    has fewer images (each image adds 1 or less to ``value``)."""
    if c.count("agrees") < len(c.checks) or quality(c) > s.flight_bounce_chi2 or not possible(c):
        return False
    path = start.path
    begin = _begin(scene, path, s.flight_bounce_sink_m)
    images = 0
    for cam, view in scene.views.items():
        t = np.array([e.t for e in _events_after(scene, cam, begin)])
        if len(t):
            images += int(np.count_nonzero(view.inside(shown(view, path.at(t), path.down_px), 0.0)))
    return images <= value(c, s) - s.flight_rival_value


def _flash_gap(scene: Scene) -> float | None:
    """The time between two flashes (s) if a picture has more than one flash: only then the images
    can belong to flashes one place earlier or later. Else ``None``."""
    for events in scene.events.values():
        if len(events) > 1 and len({f for e in events for f in e.frames}) == 1:
            t = sorted(e.t for e in events)
            return float(np.median(np.diff(t)))
    return None


def _in_view(scene: Scene, path: Path, begin: float) -> int:
    """The number of the images of a path that are fully in the pictures."""
    out = 0
    for cam, view in scene.views.items():
        t = np.array([e.t for e in _events_after(scene, cam, begin)])
        if len(t):
            p = path.at(t)
            xy = shown(view, p, path.down_px)
            out += int(np.count_nonzero(view.inside(xy, view.radius(p) + 2.0)))
    return out


def launch_shifts(shot: Shot, c: Candidate) -> list[float]:
    """The other launch times (s, relative to that of ``c``) that give the same images: the ball
    is out of the view before the last flash, thus the flash of its first image is not known. The
    speed and the direction are the same for all of them."""
    scene = shot.scene
    gap = _ball_gap(scene) if scene.stream else _flash_gap(scene)
    if gap is None or not c.path.straight:
        return []
    images = _in_view(scene, c.path, c.path.t0)
    out = []
    for k in range(-8, 9):
        t0 = c.path.t0 + k * gap
        if k == 0 or t0 < scene.first_time():
            continue
        if scene.stream and not _same_pictures(shot, c, k * gap):
            continue
        if _in_view(scene, replace(c.path, t0=t0), t0) == images:
            out.append(k * gap)
    return out


def _ball_gap(scene: Scene) -> float | None:
    """The time between two ball flashes (s)."""
    t = sorted({e.t for events in scene.events.values() for e in events if e.kind == "ball"})
    return float(np.median(np.diff(t))) if len(t) > 1 else None


def _same_pictures(shot: Shot, c: Candidate, shift: float) -> bool:
    """True if the pictures of a stream window permit the launch time of ``c`` moved by ``shift``:
    each image has a flash in its picture at the moved time, and the ball at rest is in the
    pictures in which that launch time needs it, and not in the others."""
    for k in c.checks:
        if k.state == "agrees" and not any(
            abs(e.t - k.event.t - shift) < _SAME_TIME_S and k.frame in e.frames
            for e in shot.scene.events[k.camera]
        ):
            return False
    if c.rest is None:
        return True
    begin = c.path.t0 + shift
    return not rest_missing(shot, c, begin) and rest_before(shot, c, begin + _FIRST_FLASH_S)


def rest_before(shot: Shot, c: Candidate, begin: float) -> bool:
    """True if the pictures that show the ball at rest permit a launch at ``begin`` (s): each of
    them has a flash before it."""
    if c.rest is None:
        return True
    return not any(
        all(e.t > begin for e in events if f in e.frames)
        for cam, events in shot.scene.events.items()
        for f in {f for e in events for f in e.frames}
        if shot.rest_seen.get(rest_key(cam, c.rest, f)) is not None
    )


def rest_missing(shot: Shot, c: Candidate, begin: float) -> int:
    """The number of the pictures with a flash before ``begin`` (s) that are dark at the place of
    the ball at rest: the ball was not there, thus the launch was before that flash (issue #692).
    Only in stream mode."""
    if c.rest is None or not shot.scene.stream:
        return 0
    s, count = shot.settings, 0
    for cam, view in shot.scene.views.items():
        levels = [
            shot.level(cam, k.xy, float(view.radius(c.path.at(k.event.t))), (k.frame,))
            for k in c.checks
            if k.camera == cam and k.state == "agrees"
        ]
        if not levels:
            continue
        xy, r = shown(view, c.rest.p, c.path.down_px), float(view.radius(c.rest.p))
        sure = [e for e in shot.scene.events.get(cam, ()) if len(e.frames) == 1]
        for frame in {e.frames[0] for e in sure if e.t < begin - _FIRST_FLASH_S}:
            level = shot.level(cam, xy, r, (frame,))
            count += level < s.flight_dark_part * float(np.median(levels))
    return count


def at_impact(shot: Shot, c: Candidate, prior_of: PriorOf, impact_s: float) -> Candidate:
    """``c`` with the launch time nearest to ``impact_s`` of those that give the same images."""
    shift = min([0.0, *launch_shifts(shot, c)], key=lambda d: abs(c.path.t0 + d - impact_s))
    if shift == 0.0 or c.rest is None:
        return c
    start = Found(replace(c.path, t0=c.path.t0 + shift), c.rest, c.score)
    new = _refine(shot, start, prior_of, ())
    if new is None or new.count("agrees") < c.count("agrees"):
        return c
    return new


def unused_between(shot: Shot, c: Candidate) -> tuple[float, float] | None:
    """The times of two flashes of the path, one after the other, with a ball image in the middle
    between their images that the path does not use; ``None``: there are none (issue #692). The path
    then takes only each second ball image, and its speed is two times the true speed. Each camera
    that has the place fully in the picture must show the image. An image of the path that the edge
    of a picture cuts counts as well (``Candidate.flashes``). Only in stream mode, and only if the
    images are so far apart that a ball between them is visible."""
    scene, s, path = shot.scene, shot.settings, c.path
    if not scene.stream:
        return None
    for t, u in itertools.pairwise(c.flashes(scene.views, s.flight_agree_px)):
        p = 0.5 * (path.at(t) + path.at(u))
        if np.linalg.norm(path.at(u) - path.at(t)) < _BETWEEN_M:
            continue
        seen: list[bool] = []
        for cam, view in scene.views.items():
            events = [e for e in scene.events.get(cam, ()) if e.t in (t, u)]
            frames = tuple(sorted({f for e in events for f in e.frames}))
            xy = shown(view, p, path.down_px)
            if not frames or not bool(view.inside(xy, float(view.radius(p)))):
                continue
            x = Expected(view, replace(events[0], frames=frames), p, xy, float(view.radius(p)))
            (got,) = shot.balls([x], path, s.flight_check_reach_px)
            seen.append(
                got is not None
                and got[1].seen >= _BETWEEN_SEEN
                and float(np.hypot(*got[1].move)) <= s.flight_agree_px
            )
        if seen and all(seen):
            return t, u
    return None


def _slower(shot: Shot, c: Candidate) -> list[Found]:
    """The starts with half of the speed of ``c``, if a ball image is between its images."""
    times = unused_between(shot, c)
    if times is None:
        return []
    t, u = times
    p, v = c.path.at(t), 0.5 * (c.path.at(u) - c.path.at(t)) / (u - t)
    out = [Found(replace(c.path, straight=False, t0=t, start=p, v=v), None, c.score)]
    if c.rest is not None:
        t0 = t - float(np.linalg.norm(p - c.rest.p) / np.linalg.norm(v))
        path = replace(c.path, straight=True, t0=t0, start=c.rest.p, rest=c.rest.p, v=v)
        out.append(Found(path, c.rest, c.score))
    return out


def _near_by(shot: Shot, best: Candidate) -> list[Found]:
    """More starts from a good path. The same images can belong to flashes one place earlier or
    later in the series, and a flight that comes from the ball at rest can be a straight path."""
    if best.rest is None:
        return []
    scene, path = shot.scene, best.path
    t0 = path.t0
    v = path.v
    if not path.straight:
        to_rest = path.rest - path.at(best.begin)
        v = path.speed_at(best.begin)
        t0 = best.begin + float(to_rest @ v) / float(v @ v)
        if np.linalg.norm(path.at(t0) - path.rest) > shot.settings.flight_near_by_m:
            return []
    out = []
    first = replace(path, straight=True, t0=t0, start=path.rest, v=v)
    if not path.straight:
        out.append(first)
    gap = _flash_gap(scene)
    if gap is not None:
        out.extend(replace(first, t0=t0 + k * gap) for k in (-1, 1))
    return [Found(p, best.rest, best.score) for p in out]


def fit_paths(
    shot: Shot,
    prior_of: PriorOf,
    rests: Sequence[Rest],
    possible: Callable[[Candidate], bool],
) -> list[Candidate]:
    """The candidates, the best first."""
    scene, s = shot.scene, shot.settings
    out: list[Candidate] = []
    starts = scene.launches(rests, one_camera=True)[: s.flight_fits_max]
    away = scene.can_be_away(rests)
    starts.extend(scene.flights(rests)[: s.flight_fits_away if away else s.flight_fits_max])
    for f in starts:
        if any(_enough(scene, c, f, possible, s) for c in out):
            continue
        c = _refine(shot, f, prior_of, out, away=away)
        if c is not None:
            out.append(c)
    out.sort(key=lambda c: (not possible(c), -value(c, s)))
    if not out:
        return out
    if possible(out[0]):
        for f in [*_near_by(shot, out[0]), *_slower(shot, out[0])]:
            if not any(_same(scene, f.path, c.path) for c in out):
                c = _refine(shot, f, prior_of, out)
                if c is not None:
                    out.append(c)
        out.sort(key=lambda c: (not possible(c), -value(c, s)))
    best = out[0]
    if quality(best) > s.flight_bounce_chi2 or best.count("off"):
        more = list(_later(shot, best, prior_of))
        out.extend(c for c in more if quality(c) < 0.5 * quality(best))
    out = choose(out, possible, s)
    return [_with_contact(shot, out[0], prior_of), *out[1:]]


def _with_contact(shot: Shot, c: Candidate, prior_of: PriorOf) -> Candidate:
    """``c`` after the examination of its first flash (issue #692). Only for a flight without a ball
    at rest in stream mode: there the first flash can come during the contact with the club,
    when the ball is not on the line of its free flight. The fit without that flash tells it:

    - the images of that flash add much to the squared residuals: the fit without it is the result;
    - else the difference between the two velocities is ``Candidate.doubt``."""
    if c.rest is not None or not shot.scene.stream:
        return c
    times = sorted(_times(c))
    if len(times) < 3:
        return c
    start = Found(c.path.moved(times[1]), None, c.score)
    new = _refine(shot, start, prior_of, (), after=times[0])
    if new is None:
        return c
    if (
        _times(new) == set(times[1:])
        and new.count("off") <= c.count("off")
        and c.path.chi2 - new.path.chi2 > _CONTACT_CHI2
    ):
        return new
    return replace(c, doubt=new.path.speed_at(times[1]) - c.path.speed_at(times[1]))


def _times(c: Candidate) -> set[float]:
    """The times of the flashes whose images agree with the path."""
    return {k.event.t for k in c.checks if k.state == "agrees"}


def _passes(c: Candidate, rest: Rest, s: AnalysisSettings) -> bool:
    """True if the path is at the place of ``rest`` at the time of one of its images."""
    away = [float(np.linalg.norm(c.path.at(t) - rest.p)) for t in _times(c)]
    return min(away, default=math.inf) < s.flight_rest_miss_max_m


def _same_flight(a: Candidate, b: Candidate) -> bool:
    """The two paths have the same velocity at the start of the flight ``b``."""
    va, vb = (c.path.speed_at(b.begin if math.isfinite(b.begin) else b.path.t0) for c in (a, b))
    return float(np.linalg.norm(va - vb)) < _SAME_VELOCITY * float(np.linalg.norm(va))


def choose(
    found: list[Candidate], possible: Callable[[Candidate], bool], s: AnalysisSettings
) -> list[Candidate]:
    """The candidates with the selected one first. ``possible``: False for a path with a speed or
    a direction that a hit does not have.

    The straight path from the ball at rest is the simplest explanation: it is selected if it
    passes all its images, also those near the mat. Else a flight after a bounce is selected if it
    explains the images better."""
    found = sorted(found, key=lambda c: (not possible(c), -value(c, s)))
    if not possible(found[0]):
        return found
    straight = [c for c in found if c.path.straight and possible(c)]
    bounce = [c for c in found if not c.path.straight and possible(c)]
    if not straight or not bounce:
        return found
    a, b = straight[0], bounce[0]
    # A flight without a ball at rest that has the images of the straight path and more: the place
    # of the "ball at rest" is then one of the images in flight. Not if the best flight after a
    # bounce has a ball at rest that is at no image of that flight.
    flies = [
        c
        for c in bounce
        if c.rest is None
        and c.count("agrees") > a.count("agrees") + (0 if not a.rest_sure else 2)
        and not c.count("off")
        and (_same_flight(a, c) or len(_times(a)) < 2)
        and c.path.chi2 < a.path.chi2 + _FLIES_CHI2
    ]
    if flies and (b.rest is None or _passes(flies[0], b.rest, s)):
        return [flies[0], *(c for c in found if c is not flies[0])]
    va, vb = value(a, s), value(b, s)
    if (
        _same_flight(a, b)
        and len(a.seen_rest) >= len(b.seen_rest)
        and a.count("off") <= 1
        and quality(a) <= s.flight_bounce_chi2
    ):
        # The path "after a bounce" is the straight path without its first image, for example one
        # that touches the image of the ball at rest: nothing changed the flight. The pictures must
        # show the ball at rest of the straight path: else its start is only a place on the line.
        return [a, *(c for c in found if c is not a)]
    if vb <= va:
        # A bounce after the first images has fewer images: it must be much better.
        touch = [
            c
            for c in bounce
            if a.count("agrees") - c.count("agrees") <= s.flight_bounce_lost_max
            and not c.count("off")
            and c.count("agrees") > s.flight_images_min
            and np.linalg.norm(c.path.v - a.path.v) < 0.2 * np.linalg.norm(a.path.v)
            and quality(c) < 0.5 * quality(a)
            and (quality(a) > s.flight_bounce_chi2 or a.count("off"))
        ]
        first = min(touch, key=quality) if touch else a
    else:
        # Almost equal: the straight path, if it passes its images or the bounce does not pass them
        # much better.
        passes = not a.count("off") and (
            quality(a) <= s.flight_bounce_chi2 or quality(b) > 0.5 * quality(a)
        )
        first = a if passes and vb - va < s.flight_bounce_better else b
    return [first, *(c for c in found if c is not first)]
