"""The time between the only two ball images of a shot (issues #415 and #627, vision-design.md
section 8.4).

The images do not show their flash numbers. With three or more flashes on the path, the distances
between the images show the numbers. With two, another pair of flashes can explain the same images
with another speed, if a ball image between them is lost. In a picture with all the flashes, the
light of the ball at rest can exclude the other pairs: it tells how many flashes came before the
launch. In stream mode only the pictures exclude them: on the real records of 30 December 2026 the
light gave a wrong number of flashes for about half of the balls at rest.

In stream mode, the pictures that show the ball at rest also exclude pairs (issue #692): if all the
flashes of such a picture come after the launch that a pair needs, the pair is not possible. A dark
place between the two images excludes nothing: a lost ball image also gives a dark place, and the
speed is then double the true speed.

A flight after a bounce has no known start, thus two flashes are never sufficient.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from flopshot.analysis.flight.engine import Candidate, Check, Shot, rest_before
from flopshot.analysis.flight.pictures import CAMERAS, FlashFrames, Pictures
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import BallImage, BallObservation, Camera

#: The possible error of the launch time that another pair of flashes gives (s).
_LAUNCH_ERROR_S = 5e-4


def _count_range(
    rest: BallObservation, moving: BallObservation, s: AnalysisSettings
) -> tuple[float, float]:
    """The number of the flashes with the ball at rest that its light permits: the brightness of
    the ball at rest / the brightness of a moving ball, +-0.5. A saturated ball at rest gives only
    the lower limit."""
    if not moving.brightness > 0.0:
        return 0.0, math.inf
    ratio = rest.brightness / moving.brightness
    full = rest.saturated_fraction > s.flight_rest_full_part
    return ratio - 0.5, math.inf if full else ratio + 0.5


def spacing_is_certain(
    c: Candidate,
    shot: Shot,
    launches: Sequence[float],
    at_rest: Mapping[Camera, BallImage | None],
    moving: Mapping[Camera, tuple[BallImage, ...]],
    pictures: Pictures,
    zero_us: float,
    s: AnalysisSettings,
    flashes: int,
) -> bool:
    """False if the path has only two flashes and it is a flight after a bounce, or another pair of
    flashes, with another time between them, can explain the images. ``launches``: the launch
    times of the path (s) that the images permit. ``flashes``: the number of the flashes of the
    path, also with the images that the edge of a picture cuts (``Candidate.flashes``)."""
    if flashes > 2:
        return True
    used = [k for k in c.checks if k.state == "agrees" and k.used]
    times = sorted({k.event.t for k in used})
    if len(times) != 2:
        return True
    if c.rest is not None and not c.path.straight:
        return False
    images: tuple[list[Check], list[Check]] = (
        [k for k in used if k.event.t == times[0]],
        [k for k in used if k.event.t == times[1]],
    )
    gap = times[1] - times[0]
    lists = {cam: pictures.flashes.get(cam, ()) for cam in CAMERAS}
    # The flashes of a camera that saw the ball, and those of its pictures of each image.
    cams = sorted({k.camera for k in used})
    every: dict[tuple[str, int, int], FlashFrames] = {
        (f.kind, f.group, f.flash): f for cam in cams for f in lists[cam]
    }

    def can_be(f: FlashFrames, checks: list[Check]) -> bool:
        return all(
            any(
                (f.kind, f.group, f.flash) == (g.kind, g.group, g.flash) and k.frame in g.frames
                for g in lists[k.camera]
            )
            for k in checks
        )

    first = [f for f in every.values() if can_be(f, images[0])]
    second = [f for f in every.values() if can_be(f, images[1])]
    limits = {}
    for cam in CAMERAS:
        rest = at_rest.get(cam)
        if rest is not None and moving[cam] and not pictures.stream:
            ball = min(moving[cam], key=lambda im: im.t_us or 0.0)
            limits[cam] = _count_range(rest.obs, ball.obs, s)

    def light_permits(launch_s: float) -> bool:
        for cam, (low, high) in limits.items():
            rest = at_rest[cam]
            assert rest is not None
            frame = rest.obs.real_frame
            count = sum(
                1 for f in lists[cam] if frame in f.frames and (f.t_us - zero_us) * 1e-6 < launch_s
            )
            if not low <= count <= high:
                return False
        return True

    # One picture with all the flashes shows the ball at rest: a flash was before the launch.
    seen = c.rest is not None and not pictures.stream
    first_flash = min((f.t_us for f in every.values()), default=zero_us)
    # In a stream window, each picture that shows the ball at rest has such a flash.
    shown = pictures.stream and c.rest is not None and c.rest_sure

    if limits and launches and not any(light_permits(t) for t in launches):
        return False
    for f in first:
        for g in second:
            other = (g.t_us - f.t_us) * 1e-6
            if other <= 0.0 or abs(other / gap - 1.0) < s.flight_spacing_same:
                continue
            if not launches or not (limits or seen or shown):
                return False
            start = (f.t_us - zero_us) * 1e-6 - (times[0] - launches[0]) * other / gap
            if shown and not rest_before(shot, c, start + _LAUNCH_ERROR_S):
                continue
            if seen and start < (first_flash - zero_us) * 1e-6:
                continue
            if light_permits(start):
                return False
    return True


__all__ = ["spacing_is_certain"]
