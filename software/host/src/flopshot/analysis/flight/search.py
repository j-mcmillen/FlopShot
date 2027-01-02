"""The search for the first values of a path (issue #627).

The flash times are known. Thus a path tells where each ball image must be, in each picture of
each camera. The search makes many paths from the best places of the score maps, and gives each
path the sum of the scores of the places that it predicts (``Scene.score``). It does not decide
which flash made which place: each place is tried with each flash of its picture.

Two types of paths:

- ``launches``: from the ball at rest, through one place (a stereo place, or a place of one
  camera on a vertical plane through the ball at rest), for a grid of launch times.
- ``flights``: through two stereo places of two flashes, without the ball at rest: the flight
  after a bounce.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

import numpy as np

from flopshot.analysis.flight.optics import View, midpoint
from flopshot.analysis.flight.path import Path, shown
from flopshot.analysis.flight.score import ScoreMap
from flopshot.analysis.settings import AnalysisSettings

#: A flight without a ball at rest in the pictures: the tangent of the largest angle from the target
#: line (25 degrees, ``flight_side_deg``) for the starts with the best mean score.
_SIDE_AWAY = 0.47
#: Two flashes are farther apart than this (s). The controller permits 421 us or more (controller
#: link, section 7.7).
FLASH_GAP_S = 4e-4


@dataclass(frozen=True, slots=True)
class Event:
    """One flash in the pictures of one camera."""

    #: s after the time 0 of the fit.
    t: float
    kind: str
    #: The camera trigger and the number of the flash.
    group: int
    flash: int
    #: The pictures that can have its light: more than one if the flash is near the border
    #: between two exposures.
    frames: tuple[int, ...]

    @property
    def key(self) -> tuple[str, int, int]:
        return self.kind, self.group, self.flash


@dataclass(frozen=True, slots=True, eq=False)
class Rest:
    """A possible place of the ball at rest."""

    p: np.ndarray
    #: The cameras that show it.
    cameras: tuple[str, ...]
    score: float


@dataclass(frozen=True, slots=True, eq=False)
class Found:
    """One path of the search."""

    path: Path
    rest: Rest | None
    score: float


@dataclass(slots=True, eq=False)
class Scene:
    """What the search knows."""

    views: dict[str, View]
    maps: Mapping[tuple[str, int], ScoreMap]
    events: Mapping[str, Sequence[Event]]
    gravity: np.ndarray
    #: The target line and the up direction (unit vectors in the unit frame).
    ahead: np.ndarray
    up: np.ndarray
    settings: AnalysisSettings
    #: The expected rest position and how far from it the ball can be (m), or ``None``.
    tee: np.ndarray | None = None
    #: The peaks of ``maps``. Those that are not given are calculated.
    peaks: dict[tuple[str, int], np.ndarray] = field(default_factory=dict)
    #: True for a stream window (``Pictures.stream``).
    stream: bool = False

    def __post_init__(self) -> None:
        s = self.settings
        for key, m in self.maps.items():
            if key in self.peaks:
                continue
            self.peaks[key] = m.peaks(s.flight_peak_min, s.flight_peaks_max)

    def first_time(self) -> float:
        """The time of the first flash (s)."""
        return min(e.t for events in self.events.values() for e in events)

    # ------------------------------------------------------------ the scores

    def size(self, view: View, p: np.ndarray) -> np.ndarray:
        """The usual radius of the edge of a ball image (px)."""
        return view.radius(p) * (1.0 + self.settings.flight_grow_search)

    def look(self, cam: str, event: Event, xy: np.ndarray, r: np.ndarray) -> np.ndarray:
        """The best score near the places in the pictures of the event. NaN: not in the map."""
        out = None
        for frame in event.frames:
            m = self.maps.get((cam, frame))
            if m is None:
                continue
            q = m.look(xy, r)
            out = q if out is None else np.fmax(out, q)
        return np.full(np.shape(r), np.nan) if out is None else out

    def score(
        self,
        start: np.ndarray,
        v: np.ndarray,
        t0: np.ndarray,
        rest: Rest | None,
        begin: np.ndarray,
        images: np.ndarray | None = None,
    ) -> np.ndarray:
        """The scores of N paths: ``start`` (N, 3) at ``t0`` (N,) with the velocity ``v`` (N, 3).
        A flash after ``begin`` (N,) shows the ball on the path. With ``rest``, a picture with an
        earlier flash shows the ball at rest, and a picture without one does not. ``images`` (N,)
        gets the number of the ball images in flight that each path has in the pictures."""
        n = len(t0)
        zero = self.settings.flight_score_zero
        total = np.zeros(n)
        for cam, view in self.views.items():
            events = self.events.get(cam, ())
            rest_q: dict[int, float] = {}
            rest_xy = None
            if rest is not None:
                rest_xy = shown(view, rest.p, 0.0)
                rest_r = self.size(view, rest.p)
                for frame in {f for e in events for f in e.frames}:
                    m = self.maps.get((cam, frame))
                    if m is not None:
                        rest_q[frame] = float(np.nan_to_num(m.look(rest_xy, rest_r), nan=zero))
            before: dict[int, np.ndarray] = {f: np.zeros(n, dtype=bool) for f in rest_q}
            near: dict[int, np.ndarray] = {f: np.zeros(n, dtype=bool) for f in rest_q}
            for e in events:
                free = e.t > begin + 4e-4
                if rest_xy is not None:
                    for f in e.frames:
                        if f in before:
                            before[f] |= ~free
                # Only the paths that show the ball in flight at this flash.
                index = np.nonzero(free)[0]
                if not len(index):
                    continue
                d = (e.t - t0[index])[:, None]
                p = start[index] + v[index] * d + 0.5 * self.gravity * d * d
                # With one path alone, NumPy can use another product function, and the last bit of
                # ``xy`` can be another one than in a product with all the paths (before issue
                # #418). ``ScoreMap.look`` rounds to the nearest element: the score changes only
                # if the place is exactly on the border between two elements. (The limits of
                # ``away`` below are the same case.)
                xy = view.project(p)
                r = self.size(view, p)
                q = self.look(cam, e, xy, r)
                seen = np.isfinite(q)
                if rest_xy is not None:
                    away = np.hypot(*(xy - rest_xy).T)
                    # Almost at the ball at rest: the place looks like a ball in each case.
                    seen &= ~(away < self.settings.flight_still_part * r)
                    beside = index[away < 1.3 * r]
                    for f in e.frames:
                        if f in near:
                            near[f][beside] = True
                total[index[seen]] += np.maximum(q[seen], 0.0) - zero
                if images is not None:
                    images[index[seen]] += 1
            for f, q in rest_q.items():
                gone = ~before[f] & ~near[f]
                total += np.where(before[f], max(q - zero, -0.1), 0.0)
                total -= np.where(gone, 1.5 * max(0.0, q - zero - 0.1), 0.0)
        return total

    # ------------------------------------------------------------ the ball at rest

    def rest_on(self, at: Callable[[float], np.ndarray], first: float) -> tuple[float, Rest] | None:
        """The ball at rest on the line of a path, and the time when the path is there (s). Only
        for one picture with all the flashes: there the first image of the moving ball can touch
        the ball at rest, and the search then pairs the wrong places of the two cameras. ``at``:
        the place of the path at a time. ``first``: the time of its first image."""
        frames = {c: {f for e in self.events.get(c, ()) for f in e.frames} for c in self.views}
        times = sorted({e.t for c in self.views for e in self.events.get(c, ())})
        if len(times) < 2 or any(len(f) != 1 for f in frames.values()):
            return None
        s = self.settings
        ts = np.linspace(first - float(np.median(np.diff(times))), first, 121)
        p = np.array([at(float(t)) for t in ts])
        looks = []
        for cam, view in self.views.items():
            (frame,) = frames[cam]
            if (cam, frame) not in self.maps:
                return None
            looks.append(np.nan_to_num(self.maps[cam, frame].look(view.project(p), view.radius(p))))
        score = np.min(looks, axis=0)
        # The hindmost good place, then the best place beside it: the others are in flight.
        good = np.nonzero(score >= max(s.flight_rest_score_min, score.max() - s.flight_rest_behind))
        if not len(good[0]):
            return None
        near = np.nonzero(np.linalg.norm(p - p[good[0][0]], axis=1) < 0.012)[0]
        k = near[np.argmax(score[near])]
        return float(ts[k]), Rest(p[k], tuple(self.views), float(score[k]))

    def rests(self, extra: Mapping[str, np.ndarray] | None = None) -> list[Rest]:
        """The best places of a ball at rest. ``extra``: more places (n, 4) for each camera (the
        ball images of the detector)."""
        s = self.settings
        places: dict[str, np.ndarray] = {}
        frames: dict[str, list[int]] = {}
        for cam in self.views:
            events = self.events.get(cam, ())
            first = sorted({f for e in events for f in e.frames})[: s.flight_rest_frames]
            frames[cam] = [f for f in first if (cam, f) in self.maps]
            lists = [self.peaks[cam, f] for f in frames[cam]]
            if extra is not None and cam in extra and len(extra[cam]):
                lists.append(extra[cam])
            places[cam] = np.concatenate(lists) if lists else np.zeros((0, 4))
        points: list[np.ndarray] = []
        cams: list[tuple[str, ...]] = []
        if "a" in self.views and "b" in self.views and len(places["a"]) and len(places["b"]):
            p = self._stereo(places["a"], places["b"])[0]
            points.append(p)
            cams.extend([("a", "b")] * len(p))
        if self.tee is not None:
            for cam, view in self.views.items():
                # One camera: the point of the line of sight nearest to the expected place.
                d = view.rays(places[cam][:, :2]) if len(places[cam]) else np.zeros((0, 3))
                p = view.t + ((self.tee - view.t) @ d.T)[:, None] * d
                points.append(p)
                cams.extend([(cam,)] * len(p))
        p = np.concatenate(points) if points else np.zeros((0, 3))
        if not len(p):
            return []
        ok = np.ones(len(p), dtype=bool)
        if self.tee is not None:
            off = p - self.tee
            height = off @ self.up
            level = np.linalg.norm(off - height[:, None] * self.up, axis=1)
            ok = (level < s.flight_tee_reach_m) & (np.abs(height) < s.flight_tee_height_m)
        score = np.zeros(len(p))
        first = np.zeros(len(p))
        count = np.zeros(len(p))
        for cam, view in self.views.items():
            xy, r = view.project(p), self.size(view, p)
            mine = np.array([cam in c for c in cams])
            looks = [self.maps[cam, f].look(xy, r) for f in frames[cam]]
            if looks:
                each = np.nan_to_num(np.array(looks))
                q = np.sort(each, axis=0)[::-1]
                # The two best pictures: later ones show it only if the launch is late.
                top = q[:2].mean(axis=0)
                first += np.where(mine, each[0], 0.0)
                score += np.where(mine, top, 0.0)
                count += mine
        # A place that the two cameras show is more certain than a place in one picture.
        lower = 0.15 * (count < 2)
        score = np.where(count > 0, score / np.maximum(count, 1), 0.0) - lower
        first = np.where(count > 0, first / np.maximum(count, 1), 0.0) - lower
        out: list[Rest] = []
        middle = self.tee if self.tee is not None else p[int(np.argmax(np.where(ok, score, -1.0)))]
        fair = ok & (score >= s.flight_rest_score_min)
        if fair.any() and all(len(f) == 1 for f in frames.values()):
            # One picture with all the flashes shows the ball in flight also: a ball at rest is
            # behind these images. The hindmost good place is thus always one of the places.
            line = fair & (np.abs((p - middle) @ np.cross(self.ahead, self.up)) < s.flight_side_m)
            line = line if line.any() else fair
            good = np.nonzero(line & (score >= score[line].max() - s.flight_rest_behind))[0]
            k = good[np.argmin(p[good] @ self.ahead)]
            near = good[np.linalg.norm(p[good] - p[k], axis=1) < 0.012]
            k = near[np.argmax(score[near])]
            out.append(Rest(p[k], cams[k], float(score[k])))
            if score[k] >= s.flight_rest_sure:
                # The other places are balls in flight. But if the first moving image touches the
                # ball at rest, the hindmost place can be a wrong pair of the two images (camera A
                # from one, camera B from the other): the good places beside it stay.
                beside = good[np.linalg.norm(p[good] - p[k], axis=1) < s.flight_rest_beside_m]
                for i in beside[np.argsort(-score[beside], kind="stable")]:
                    if len(out) >= s.flight_rests_max:
                        break
                    if all(np.linalg.norm(p[i] - o.p) >= 0.012 for o in out):
                        out.append(Rest(p[i], cams[i], float(score[i])))
                return sorted(out, key=lambda o: -o.score)
        for i in np.argsort(-np.where(ok, score, -1.0), kind="stable"):
            if not ok[i] or score[i] < s.flight_rest_score_min or len(out) >= s.flight_rests_max:
                break
            if not any(self._one_ball(o, p[i], cams[i]) for o in out):
                out.append(Rest(p[i], cams[i], float(score[i])))
        out.sort(key=lambda o: -o.score)
        if not ok.any():
            return out
        k = int(np.argmax(np.where(ok, first, -1.0)))
        sure = s.flight_rest_sure
        early = ok[k] and first[k] > sure and (not out or out[0].score < sure)
        if early and not any(self._one_ball(o, p[k], cams[k]) for o in out):
            # The launch is possibly so early that only the first picture shows the ball at rest.
            out.append(Rest(p[k], cams[k], float(first[k])))
        return out

    def _one_ball(self, better: Rest, p: np.ndarray, cams: tuple[str, ...]) -> bool:
        """True if ``p`` explains the same ball image as a place that is better."""
        if np.linalg.norm(p - better.p) < 0.012:
            return True
        for cam in cams:
            view = self.views[cam]
            if cam in better.cameras and len(better.cameras) >= len(cams):
                away = np.hypot(*(view.project(p) - view.project(better.p)))
                if away < 0.6 * float(view.radius(p)):
                    return True
        return False

    def _stereo(self, a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The positions of the pairs of places (camera A, camera B) that can be one ball, and
        the sum of their scores."""
        s = self.settings
        va, vb = self.views["a"], self.views["b"]
        p, gap = midpoint(va.t, va.rays(a[:, :2]), vb.t, vb.rays(b[:, :2]))
        ra, rb = self.size(va, p), self.size(vb, p)
        tol = s.flight_peak_radius_px
        z = np.linalg.norm(p, axis=-1)
        ok = (
            (gap < s.flight_stereo_gap_m)
            & (np.abs(ra - a[:, None, 2]) < tol)
            & (np.abs(rb - b[None, :, 2]) < tol)
            & (z > s.position_distance_min_m)
            & (z < s.position_distance_max_m)
        )
        i, j = np.nonzero(ok)
        return p[i, j], a[i, 3] + b[j, 3]

    def can_be_away(self, rests: Sequence[Rest]) -> bool:
        """True if no camera shows a ball at rest in two pictures (stream mode, issue #692): each
        place of ``rests`` is then possibly the first image of the ball in flight. That is usual
        for a shot without a flash before the impact."""
        if not self.stream:
            return False
        for rest in rests:
            for cam in rest.cameras:
                view = self.views[cam]
                xy, r = view.project(rest.p), self.size(view, rest.p)
                frames = sorted({f for e in self.events.get(cam, ()) for f in e.frames})[:2]
                maps = [self.maps[cam, f] for f in frames if (cam, f) in self.maps]
                looks = [float(np.nan_to_num(m.look(xy, r))) for m in maps]
                if len(looks) == 2 and min(looks) >= self.settings.flight_rest_sure:
                    return False
        return True

    def stereo_places(self) -> tuple[np.ndarray, np.ndarray]:
        """The times (n,) and the positions (n, 3) of all the pairs of places of one flash."""
        if "a" not in self.views or "b" not in self.views:
            return np.zeros(0), np.zeros((0, 3))
        other = {e.key: e for e in self.events.get("b", ())}
        times, points = [], []
        for e in self.events.get("a", ()):
            f = other.get(e.key)
            if f is None:
                continue
            for fa in e.frames:
                for fb in f.frames:
                    if ("a", fa) in self.peaks and ("b", fb) in self.peaks:
                        p, _ = self._stereo(self.peaks["a", fa], self.peaks["b", fb])
                        points.append(p)
                        times.append(np.full(len(p), e.t))
        if not points:
            return np.zeros(0), np.zeros((0, 3))
        return np.concatenate(times), np.concatenate(points)

    def _forward(self, v: np.ndarray, speed: np.ndarray, side: float) -> np.ndarray:
        """True for each velocity whose direction a hit can give."""
        return v @ self.ahead > side * speed

    # ------------------------------------------------------------ the paths

    def launches(self, rests: Sequence[Rest], *, one_camera: bool) -> list[Found]:
        """The best paths from each place of the ball at rest."""
        s = self.settings
        g = self.gravity
        t_all = sorted({e.t for events in self.events.values() for e in events})
        if not t_all:
            return []
        grid = np.arange(t_all[0] - s.flight_launch_early_s, t_all[-1], s.flight_launch_step_s)
        times, points = self.stereo_places()
        side = np.cross(self.ahead, self.up)
        out: list[Found] = []
        for rest in rests:
            tt, pp = [times], [points]
            if one_camera:
                angles = np.radians(np.arange(-s.flight_side_deg, s.flight_side_deg + 0.1, 5.0))
                for cam, view in self.views.items():
                    for e in self.events.get(cam, ()):
                        for f in e.frames:
                            if (cam, f) not in self.peaks:
                                continue
                            place = self.peaks[cam, f]
                            if not len(place):
                                continue
                            d = view.rays(place[:, :2])
                            # Vertical planes through the ball at rest, with the normal n.
                            n = np.cos(angles)[:, None] * side - np.sin(angles)[:, None] * (
                                self.ahead
                            )
                            with np.errstate(divide="ignore", invalid="ignore"):
                                far = ((rest.p - view.t) @ n.T)[None, :] / (d @ n.T)
                            q = view.t + far[..., None] * d[:, None, :]
                            r = self.size(view, np.nan_to_num(q))
                            ok = (
                                np.isfinite(far)
                                & (far > s.position_distance_min_m)
                                & (far < s.position_distance_max_m)
                                & (np.abs(r - place[:, None, 2]) < s.flight_peak_radius_px)
                            )
                            pp.append(q[ok])
                            tt.append(np.full(int(ok.sum()), e.t))
            t, p = np.concatenate(tt), np.concatenate(pp)
            far = np.linalg.norm(p - rest.p, axis=1)
            t, p = t[far > 0.012], p[far > 0.012]
            if not len(t):
                continue
            i, j = np.nonzero(grid[None, :] < t[:, None] - 5e-4)
            dt = (t[i] - grid[j])[:, None]
            v = (p[i] - rest.p - 0.5 * g * dt * dt) / dt
            speed = np.linalg.norm(v, axis=1)
            ok = (
                (speed > s.fit_speed_min_mps)
                & (speed < s.fit_speed_max_mps)
                & self._forward(v, speed, 0.4)
                & (v @ self.up > -0.35 * speed)
            )
            v, t0 = v[ok], grid[j][ok]
            if not len(v):
                continue
            start = np.broadcast_to(rest.p, v.shape)
            total = self.score(start, v, t0, rest, t0)
            for k in _different(total, v, t0, s.flight_starts_max):
                path = Path(True, float(t0[k]), rest.p, v[k], rest.p, 0.0, s.flight_grow, g)
                out.append(Found(path, rest, float(total[k])))
        return _in_turn(out)

    def flights(self, rests: Sequence[Rest]) -> list[Found]:
        """The best free flights through two stereo places."""
        s = self.settings
        g = self.gravity
        t, p = self.stereo_places()
        if not len(t):
            return []
        i, j = np.nonzero(t[None, :] > t[:, None] + FLASH_GAP_S)
        pairs = [(t[i], p[i], t[j], p[j])]
        for rest in rests:
            pairs.extend(self._with_one_camera(t, p, rest))
        t0 = np.concatenate([q[0] for q in pairs])
        start = np.concatenate([q[1] for q in pairs])
        dt = (np.concatenate([q[2] for q in pairs]) - t0)[:, None]
        v = (np.concatenate([q[3] for q in pairs]) - start) / dt - 0.5 * g * dt
        speed = np.linalg.norm(v, axis=1)
        ok = (
            (speed > s.fit_speed_min_mps)
            & (speed < s.fit_speed_max_mps)
            & self._forward(v, speed, 0.3)
            & (v @ self.up > 0.05 * speed)
        )
        t0, start, v = t0[ok], start[ok], v[ok]
        if not len(v):
            return []
        out: list[Found] = []
        places: list[Rest | None] = list(rests)
        away = self.can_be_away(rests)
        if not rests or rests[0].score < s.flight_rest_sure or away:
            # The ball was possibly away before the first picture.
            places.append(None)
        for rest in places:
            floor = rest.p if rest is not None else self.tee
            if floor is None:
                # Without a mat: the ball flies before the first flash.
                begin = np.full(len(t0), min(e.t for v in self.events.values() for e in v) - 1e-3)
                ok = np.ones(len(t0), dtype=bool)
            else:
                begin, down = mat_time(start, v, t0, g, self.up, floor)
                off = down - floor
                ahead = off @ self.ahead
                across = np.abs(off @ np.cross(self.ahead, self.up))
                # A ball on a tee is higher than ``tee``: its path comes to that height behind the
                # tee.
                behind = 0.02 if rest is not None else s.flight_tee_reach_m
                ok = (
                    np.isfinite(begin)
                    & (ahead > -behind)
                    & (ahead < s.flight_bounce_reach_m)
                    & (across < 0.5 * np.maximum(ahead, 0.0) + 0.03)
                )
            if not ok.any():
                continue
            # Without the ball at rest in the score: the time of the impact is not known here.
            # An image near the mat can be before the bounce: it does not count.
            images = np.zeros(int(ok.sum()))
            late = 0.0 if away and rest is None else 1e-3
            total = self.score(start[ok], v[ok], t0[ok], None, begin[ok] + late, images)
            best = _different(total, v[ok], begin[ok], s.flight_starts_max)
            if away and rest is None:
                # The club head gives slow paths with many images that agree a little: a large sum.
                # The ball agrees well at each image of its path, also if there are only two.
                side = np.abs(v[ok] @ np.cross(self.ahead, self.up))
                straight = side < _SIDE_AWAY * (v[ok] @ self.ahead)
                for least, most in ((3, s.flight_starts_away), (2, s.flight_starts_max)):
                    fair = straight & (images >= least)
                    mean = np.where(fair, total / np.maximum(images, 1.0), -np.inf)
                    more = _different(mean, v[ok], begin[ok], most)
                    best.extend(k for k in more if fair[k] and k not in best)
            for k in best:
                path = Path(
                    False,
                    float(t0[ok][k]),
                    start[ok][k],
                    v[ok][k],
                    np.zeros(3) if rest is None else rest.p,
                    0.0,
                    s.flight_grow,
                    g,
                )
                out.append(Found(path, rest, float(total[k])))
        if away:
            free = [f for f in out if f.rest is None]
            return [*free, *_in_turn([f for f in out if f.rest is not None])]
        return _in_turn(out)

    def _with_one_camera(
        self, t: np.ndarray, p: np.ndarray, rest: Rest
    ) -> list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
        """Pairs of a stereo place and a place of one camera at a later flash. The second is on
        the vertical plane through the ball at rest and the stereo place: a bounce changes the
        horizontal direction only a little."""
        s = self.settings
        out: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
        n = np.cross(p - rest.p, self.up)
        length = np.linalg.norm(n, axis=1)
        far = length > 0.03
        t, p, n = t[far], p[far], n[far] / length[far, None]
        if not len(t):
            return out
        for cam, view in self.views.items():
            for e in self.events.get(cam, ()):
                late = t < e.t - FLASH_GAP_S
                for f in e.frames:
                    place = self.peaks.get((cam, f))
                    if place is None or not len(place) or not late.any():
                        continue
                    d = view.rays(place[:, :2])
                    with np.errstate(divide="ignore", invalid="ignore"):
                        z = ((rest.p - view.t) @ n.T)[None, :] / (d @ n.T)
                    q = view.t + z[..., None] * d[:, None, :]
                    r = self.size(view, np.nan_to_num(q))
                    ok = (
                        late[None, :]
                        & np.isfinite(z)
                        & (z > s.position_distance_min_m)
                        & (z < s.position_distance_max_m)
                        & (np.abs(r - place[:, None, 2]) < s.flight_peak_radius_px)
                    )
                    j, i = np.nonzero(ok)
                    out.append((t[i], p[i], np.full(len(i), e.t), q[j, i]))
        return out


def _in_turn(found: list[Found]) -> list[Found]:
    """The best path of each place of the ball at rest, then the second of each place, and so on:
    a wrong place must not take all the fits."""
    found = sorted(found, key=lambda f: -f.score)
    place: dict[int, int] = {}
    turn = []
    for f in found:
        turn.append(place.get(id(f.rest), 0))
        place[id(f.rest)] = turn[-1] + 1
    return [found[i] for i in sorted(range(len(found)), key=lambda i: (turn[i], i))]


def mat_time(
    start: np.ndarray,
    v: np.ndarray,
    t0: np.ndarray,
    g: np.ndarray,
    up: np.ndarray,
    floor: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """The time when each flight, backward in time, is at the height of the ball at rest, and the
    position then. NaN: never."""
    h = (start - floor) @ up
    vh, gh = v @ up, float(g @ up)
    # h + vh d + gh d^2 / 2 = 0: the solution on the way up (gh is negative).
    root = vh * vh - 2.0 * gh * h
    with np.errstate(invalid="ignore", divide="ignore"):
        d = (-vh + np.sqrt(root)) / gh if gh < 0.0 else -h / vh
        d = np.where(root >= 0.0, d, np.nan)
    at = start + v * d[:, None] + 0.5 * g * (d * d)[:, None]
    return t0 + d, at


def _different(total: np.ndarray, v: np.ndarray, t0: np.ndarray, most: int) -> list[int]:
    """The best paths that are not almost equal to a better one."""
    out: list[int] = []
    order = np.argsort(-total, kind="stable")[:400]
    for k in order:
        if all(
            np.linalg.norm(v[k] - v[o]) > 0.12 * np.linalg.norm(v[o]) or abs(t0[k] - t0[o]) > 2e-3
            for o in out
        ):
            out.append(int(k))
            if len(out) >= most:
                break
    return out
