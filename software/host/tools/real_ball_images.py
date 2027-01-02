"""The ball images of stored stream records that the detector finds and misses (issue #694).

    python tools/real_ball_images.py SESSION_FOLDER [SESSION_FOLDER ...] [--jobs 4]
        [--calibrations FOLDER] [--json FILE] [--list] [--rest]

It only reads the sessions. It prints numbers, no pictures. ``--json`` writes the numbers of each
image to a local file, ``--list`` prints one line for each missed image and for each detector ball
without a place, and ``--rest`` adds the repeatability of the ball at rest (issue #320).

**The places of the ball** do not come from the detector:

- ``rest``: the ball at rest of the flight fit, for the flashes before the launch;
- ``path``: the place that the fitted path predicts for a flash (``BallFit.image_checks``; only
  images that are fully in the picture, and only a fit that is ``ok``). The flight fit does not use
  the detector;
- ``search``: a disc in the difference between the frame and the other lit frames of the camera
  (``search_places``), for the images without a place of the first two types: a shot without a
  fit, an image before the bounce, an image at the edge of the picture.

**Visible**: at the place, ``SHARE_MIN`` of the disc or more is ``EXCESS_DN`` or more brighter than
the other lit frames (``excess``). The difference has the light of one flash more, or less: each
frame is divided by the number of its flashes first.

**Limits of this estimate.** There is no truth. A path that is wrong gives wrong places. The
search can take a shoe or a club head as a ball, and it does not see an image that the club hides
for more than approximately a half. A ball at rest that is in almost all the lit frames has a small
difference: for the type ``rest`` the background is the ring around the disc.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import cv2
import numpy as np

from flopshot.analysis import result as result_module
from flopshot.analysis.detect import dimball
from flopshot.analysis.detect.classic import ClassicDetector
from flopshot.analysis.detect.interface import DetectContext
from flopshot.analysis.flight.score import score_map
from flopshot.analysis.frames import frame_image
from flopshot.analysis.pipeline import analyse_record, record_input
from flopshot.analysis.streamflash import with_flash_times
from flopshot.analysis.types import FrameDetections

#: A pixel of a ball image is this much brighter than the same pixel of the other frames (grey
#: levels), and this part of the disc must have such pixels.
EXCESS_DN = 5.0
SHARE_MIN = 0.4
#: The search: the smallest score of the ring (``flight.score``), the smallest part of the disc, the
#: largest part of a ring outside the disc with an excess, the smallest median excess (grey levels),
#: the largest 95th percentile relative to it (a glint of the club is much brighter than its
#: surroundings) and the smallest radius relative to the range of the detector.
SEARCH_SCORE = 0.45
SEARCH_SHARE = 0.55
SEARCH_RING = 0.45
SEARCH_LEVEL_DN = 8.0
SEARCH_GLINT = 3.0
SEARCH_RADIUS = 0.85
#: A detector ball nearer than this part of the radius to a place is the image of that place.
MATCH_FRACTION = 0.5
#: ``--rest``: an image with this radius uncertainty or more (px) is mostly one of step 14.
REST_SPLIT_PX = 1.3


@dataclass
class Place:
    """One ball image that can be in a frame."""

    kind: str
    flash: int | None
    x: float
    y: float
    r: float
    share: float = 0.0
    level: float = 0.0
    visible: bool = False
    found: bool = False
    error_px: float | None = None
    sigma_px: float | None = None
    #: For a visible image that is not found: the step of the detector that loses it.
    lost: str = ""


@dataclass
class FrameReport:
    camera: str
    frame: int
    flashes: int
    status: str
    places: list[Place] = field(default_factory=list)
    #: The detector balls without a place: x, y, r, level.
    extra: list[tuple[float, float, float, float]] = field(default_factory=list)
    balls: list[dict[str, float]] = field(default_factory=list)
    #: The largest grey level of the frame, and the number of its pixels of 255.
    largest: int = 0
    full_pixels: int = 0


class Recorder:
    """The detector, with a list of its calls."""

    name = ClassicDetector.name
    version = ClassicDetector.version

    def __init__(self) -> None:
        self.calls: list[tuple[np.ndarray, DetectContext, FrameDetections]] = []
        self.detector = ClassicDetector()

    def detect(self, image: np.ndarray, context: DetectContext) -> FrameDetections:
        out = self.detector.detect(image, context)
        self.calls.append((image, context, out))
        return out


def excess(
    image: np.ndarray, flashes: int, others: Sequence[tuple[np.ndarray, int]], *, dark: bool
) -> np.ndarray:
    """The light of ``image`` minus the light of the other lit frames (image, number of flashes)
    for the same number of flashes. ``dark``: of the other frames, the darkest one at each pixel
    counts, or the second darkest one of 4 or more: a ball image of another frame is then not a
    background. Else the brightest one counts, or the second brightest one of 4 or more: an object
    that does not move then has no excess, also if its light is not the same in each flash."""
    light = dimball.light_of(image)
    if not others:
        return np.zeros(image.shape)
    stack = np.sort(np.stack([dimball.light_of(im) / n for im, n in others]), axis=0)
    k = 1 if len(others) >= 4 else 0
    return light - flashes * stack[k if dark else -1 - k]


def disc_share(diff: np.ndarray, x: float, y: float, r: float) -> tuple[float, float, float]:
    """The part of the disc with an excess, the median excess of these pixels, and the part of a
    ring outside the disc with an excess. Pixels outside the picture have no excess."""
    h, w = diff.shape
    q = 1.5 * r
    x0, x1 = max(0, math.floor(x - q)), min(w, math.ceil(x + q) + 1)
    y0, y1 = max(0, math.floor(y - q)), min(h, math.ceil(y + q) + 1)
    if x1 <= x0 or y1 <= y0:
        return 0.0, 0.0, 0.0
    d = np.hypot(np.arange(x0, x1)[None, :] - x, np.arange(y0, y1)[:, None] - y)
    part = diff[y0:y1, x0:x1]
    disc, ring = d < 0.8 * r, (d > 1.2 * r) & (d < 1.4 * r)
    lit = part[disc] >= EXCESS_DN
    share = float(np.count_nonzero(lit)) / (math.pi * (0.8 * r) ** 2)
    level = float(np.median(part[disc][lit])) if lit.any() else 0.0
    return min(share, 1.0), level, float(np.mean(part[ring] >= EXCESS_DN)) if ring.any() else 0.0


def search_places(
    diff: np.ndarray, r_min: float, r_max: float, most: int
) -> list[tuple[float, float, float]]:
    """The discs of the difference, the best first: x, y, r (px, steps of 4 px)."""
    image = np.clip(np.rint(4.0 * diff), 0, 255).astype(np.uint8)
    out: list[tuple[float, float, float]] = []
    rows, columns = np.mgrid[: diff.shape[0], : diff.shape[1]]
    for x, y, r, _ in score_map(image, 0.8 * r_min, r_max).peaks(SEARCH_SCORE, 40).tolist():
        r = r / 0.95  # the ring of the largest change is inside the outline
        share, level, ring = disc_share(diff, x, y, r)
        if share < SEARCH_SHARE or ring > SEARCH_RING or level < SEARCH_LEVEL_DN:
            continue
        disc = diff[np.hypot(columns - x, rows - y) < 0.8 * r]
        if r < SEARCH_RADIUS * r_min or np.percentile(disc, 95.0) > SEARCH_GLINT * level:
            continue
        if all(math.hypot(x - a, y - b) > 0.6 * c for a, b, c in out):
            out.append((x, y, r))
    return out[:most]


def lost_step(
    image: np.ndarray, context: DetectContext, place: Place, found: FrameDetections
) -> str:
    """The step of ``dimball.find_dim_balls`` that loses the image at ``place``: the name of the
    gate that the best fit near the place does not pass, with its value."""
    r_min, r_max = context.ball_r_min_px, context.ball_r_max_px

    def near(x: float, y: float) -> bool:
        return math.hypot(x - place.x, y - place.y) < MATCH_FRACTION * place.r

    starts = [c for c in dimball.start_circles(image, r_min, r_max) if near(c[0], c[1])]
    if not starts:
        return "no start circle" + (" (radius below the range)" if place.r < r_min else "")
    fits: list[dimball.DimBall] = []
    names = [n for n in ("fit_balls", "fit_hidden") if hasattr(dimball, n)]
    real = {n: getattr(dimball, n) for n in names}

    def spy(name: str) -> Any:
        def call(*args: Any, **more: Any) -> Any:
            got = real[name](*args, **more)
            fits.extend(b for b in (got or [])[:1] if near(b.x, b.y))
            return got

        return call

    for n in names:
        setattr(dimball, n, spy(n))
    try:
        known = [(b.x, b.y, b.r) for b in found.balls if not b.refined or b.brightness > 40]
        dimball.find_dim_balls(
            image, r_min, r_max, context.stream_flashes, context.camera_model, known
        )
    finally:
        for n in names:
            setattr(dimball, n, real[n])
    if not fits:
        return "no fit"
    b = min(fits, key=lambda q: q.noise_dn / q.level)
    if not r_min <= b.r <= r_max:
        return f"radius ({b.r:.1f} px, range {r_min:.1f} to {r_max:.1f})"
    if b.level < dimball.LEVEL_MIN_DN:
        return f"level ({b.level:.1f})"
    if not dimball.passes(b, r_min, r_max):
        return (
            f"passes (noise {b.noise_dn / b.level:.3f}, share {b.share:.2f}, sectors"
            f" {b.sectors:.2f}, sigma {b.centre_sigma_px:.1f} px)"
        )
    if not dimball.like_a_ball(b):
        return f"like_a_ball (noise {b.noise_dn / b.level:.3f}, share {b.share:.2f})"
    return "sequence, number of flashes or overlap"


def report_record(job: tuple[str, str, str | None, bool]) -> dict[str, Any]:
    from flopshot.calibration.store import RealCalibrationProvider
    from flopshot.storage.reader import read_session, read_shot

    session_dir, record_dir, calibrations, steps = job
    cv2.setNumThreads(1)
    folder = Path(record_dir)
    provider = RealCalibrationProvider(Path(calibrations)) if calibrations else None
    inp = record_input(
        read_session(Path(session_dir)),
        folder,
        read_shot(folder),
        provider or RealCalibrationProvider(),
    )
    recorder = Recorder()
    result = analyse_record(inp, recorder)
    record = with_flash_times(inp.record)
    frames = []
    for image, context, found in sorted(recorder.calls, key=lambda c: (c[1].camera, c[1].frame)):
        frames.append(_report_frame(record, folder, result, image, context, found, steps))
    fit = result.fit
    return {
        "session": Path(session_dir).name,
        "record": folder.name,
        "frames": [asdict(f) for f in frames],
        "rest": {
            c: None if v is None else [v.x, v.y, v.r]
            for c, v in (result.ball_at_rest.circles.items() if result.ball_at_rest else ())
        },
        "fit": fit.status,
        "launch_us": fit.launch_us,
        "values": _values(result),
    }


def _values(result: Any) -> dict[str, Any]:
    """The values of the shot and the numbers of the images, as ``analysis.json`` has them."""
    shot, cameras = result_module._shot(result), result_module._cameras(result)
    return {
        "shot": {k: [v["value"], v["status"]] for k, v in shot.items()},
        "ball_images": {c: v["ball_images"] for c, v in cameras.items()},
        "club_images": {c: v["club_images"] for c, v in cameras.items()},
        "path_images": sum(1 for k in result.fit.image_checks if k.used),
        "flags": sorted(f.name for f in result.quality.flags),
    }


def _report_frame(
    record: Any,
    folder: Path,
    result: Any,
    image: np.ndarray,
    context: DetectContext,
    found: FrameDetections,
    steps: bool,
) -> FrameReport:
    cam, number = context.camera, context.frame
    lit = [f for f in record.cameras[cam].frames if f.ball_flashes or f.club_flashes]
    this = next(f for f in lit if f.frame == number)
    others = []
    for f in lit:
        other = frame_image(f, folder) if f.frame != number else None
        if other is not None and other.shape == image.shape:
            others.append((other, len(f.ball_flashes or ()) + len(f.club_flashes or ())))
    diff = excess(image, context.stream_flashes, others, dark=True)
    bright = excess(image, context.stream_flashes, others, dark=False)
    fit = result.fit
    places = []
    rest = result.ball_at_rest.circles.get(cam) if result.ball_at_rest else None
    flashes = [*(this.ball_flashes or ()), *(this.club_flashes or ())]
    if rest is not None and (
        fit.launch_us is None or any(f.start_us < fit.launch_us for f in flashes)
    ):
        place = Place("rest", None, rest.x, rest.y, rest.r)
        contrast = dimball._contrast(image, rest.x, rest.y, rest.r)
        place.share = place.level = contrast
        # Without a launch time the ball at rest is in the frame only if it has light there.
        place.visible = contrast >= 2.0 * EXCESS_DN
        if fit.launch_us is not None or place.visible:
            places.append(place)
    for c in fit.image_checks:
        if c.camera == cam and c.frame == number:
            place = Place("path", c.flash, float(c.x), float(c.y), float(c.r))
            place.share, place.level, _ = disc_share(diff, place.x, place.y, place.r)
            place.visible = place.share >= SHARE_MIN
            places.append(place)
    most = context.stream_flashes - len(places)
    for x, y, r in search_places(bright, context.ball_r_min_px, context.ball_r_max_px, 40):
        if most > 0 and all(math.hypot(x - p.x, y - p.y) > MATCH_FRACTION * p.r for p in places):
            share, level, _ = disc_share(bright, x, y, r)
            places.append(Place("search", None, x, y, r, share, level, True))
            most -= 1
    out = FrameReport(cam, number, context.flash_count, found.status, places)
    free = list(found.balls)
    for p in places:
        near = min(free, key=lambda b: math.hypot(b.x - p.x, b.y - p.y), default=None)
        if near is not None and math.hypot(near.x - p.x, near.y - p.y) < MATCH_FRACTION * p.r:
            p.found, p.error_px = True, math.hypot(near.x - p.x, near.y - p.y)
            p.sigma_px = near.centre_sigma_px
            free.remove(near)
        elif p.visible and steps:
            p.lost = lost_step(image, context, p, found)
    out.extra = [(b.x, b.y, b.r, b.brightness) for b in free]
    keys = ("x", "y", "r", "centre_sigma_px", "r_sigma_px", "brightness", "confidence")
    keys += ("saturated_fraction",)
    out.balls = [{k: float(getattr(b, k)) for k in keys} for b in found.balls]
    out.largest, out.full_pixels = int(image.max()), int(np.count_nonzero(image == 255))
    return out


def table(reports: Sequence[dict[str, Any]]) -> list[str]:
    """One line for each session, camera and type of place."""
    count: dict[tuple[str, str, str], Counter[str]] = {}
    for rep in reports:
        for f in rep["frames"]:
            total = count.setdefault((rep["session"][:17], f["camera"], "all"), Counter())
            total["frames"] += 1
            total["dark"] += f["status"] == "dark"
            total["flashes"] += f["flashes"]
            total["extra"] += len(f["extra"])
            for p in f["places"]:
                row = count.setdefault((rep["session"][:17], f["camera"], p["kind"]), Counter())
                for c in (total, row):
                    c["in picture"] += 1
                    c["visible"] += p["visible"]
                    c["found"] += p["found"]
                    c["visible, found"] += p["visible"] and p["found"]
    names = (
        "frames",
        "dark",
        "flashes",
        "in picture",
        "visible",
        "visible, found",
        "found",
        "extra",
    )
    lines = [f"{'session':18s} cam {'type':7s}" + "".join(f"{n:>15s}" for n in names)]
    for key in sorted(count):
        row = count[key]
        lines.append(
            f"{key[0]:18s} {key[1]:3s} {key[2]:7s}" + "".join(f"{row[n]:15d}" for n in names)
        )
    for cam in "ab":
        for kind in ("all", "rest", "path", "search"):
            row = sum((v for k, v in count.items() if k[1:] == (cam, kind)), Counter())
            lines.append(
                f"{'TOTAL':18s} {cam:3s} {kind:7s}" + "".join(f"{row[n]:15d}" for n in names)
            )
    return lines


def rest_repeat(reports: Sequence[dict[str, Any]]) -> list[str]:
    """The ball at rest in 2 or more frames of one camera: the spread of the centre and of the
    radius against the stated uncertainty (issue #320). Each deviation is from the mean of the
    record, with the factor ``sqrt(n / (n - 1))`` for the lost degree of freedom. One line for all
    the images, and one line for each side of ``REST_SPLIT_PX``."""
    lines = []
    for cam in "ab":
        #: The radius uncertainty of the image, the deviation (px), the deviation / uncertainty.
        centre: list[tuple[float, float, float]] = []
        radius: list[tuple[float, float, float]] = []
        groups = 0
        for rep in reports:
            rest = rep["rest"].get(cam)
            if rest is None:
                continue
            seen = [
                b
                for f in rep["frames"]
                if f["camera"] == cam
                for b in f["balls"]
                if math.hypot(b["x"] - rest[0], b["y"] - rest[1]) < 0.25 * rest[2]
            ]
            if len(seen) < 2:
                continue
            groups += 1
            k = math.sqrt(len(seen) / (len(seen) - 1))
            for name, sigma, rows in (
                ("x", "centre_sigma_px", centre),
                ("y", "centre_sigma_px", centre),
                ("r", "r_sigma_px", radius),
            ):
                mean = float(np.mean([b[name] for b in seen]))
                rows += [
                    (b["r_sigma_px"], k * (b[name] - mean), k * (b[name] - mean) / b[sigma])
                    for b in seen
                ]
        for name, rows in (("centre (each axis)", centre), ("radius", radius)):
            if not rows:
                lines.append(f"rest, camera {cam}, {name}: no record with 2 frames or more")
                continue
            for text, part in (
                (f"{groups} records", rows),
                (f"radius sigma {REST_SPLIT_PX} px or more", [q for q in rows if _dim(q)]),
                (f"radius sigma below {REST_SPLIT_PX} px", [q for q in rows if not _dim(q)]),
            ):
                if not part:
                    continue
                _, d, z = np.array(part).T
                lines.append(
                    f"rest, camera {cam}, {name}: {text}, {len(part)} values, RMS"
                    f" {math.sqrt(np.mean(d * d)):.2f} px, RMS / sigma"
                    f" {math.sqrt(np.mean(z * z)):.2f}, above 2 sigma"
                    f" {100 * np.mean(np.abs(z) > 2):.1f} %"
                )
    return lines


def _dim(row: tuple[float, float, float]) -> bool:
    return row[0] >= REST_SPLIT_PX


def saturation(reports: Sequence[dict[str, Any]]) -> str:
    """How near the lit frames are to the limit of the pixels (issue #318)."""
    frames = [f for rep in reports for f in rep["frames"]]
    balls = [b for f in frames for b in f["balls"]]
    largest = max((f["largest"] for f in frames), default=0)
    return (
        f"{len(frames)} lit frames, largest grey level {largest},"
        f" pixels of 255: {sum(f['full_pixels'] for f in frames)}; {len(balls)} detector balls,"
        f" largest saturated_fraction {max((b['saturated_fraction'] for b in balls), default=0.0)}"
    )


def fit_states(reports: Sequence[dict[str, Any]]) -> str:
    """The records with each status of the flight fit. Only a fit with the status ``ok`` has places
    of the type ``path``."""
    return f"status of the flight fit: {dict(Counter(rep['fit'] for rep in reports).most_common())}"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("sessions", nargs="+", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--calibrations")
    parser.add_argument("--json", type=Path)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--rest", action="store_true")
    args = parser.parse_args(argv)
    jobs = [
        (str(s), str(r), args.calibrations, True)
        for s in args.sessions
        for r in sorted((s / "records").glob("*_shot"))
    ]
    if args.jobs <= 1:
        reports = [report_record(job) for job in jobs]
    else:
        with ProcessPoolExecutor(args.jobs) as pool:
            reports = list(pool.map(report_record, jobs))
    print(f"detector {ClassicDetector.version}, {len(reports)} records")
    print("\n".join(table(reports)))
    print(fit_states(reports))
    print(saturation(reports))
    lost = Counter(
        p["lost"].split(" (")[0]
        for rep in reports
        for f in rep["frames"]
        for p in f["places"]
        if p["visible"] and not p["found"]
    )
    print("the step that loses a visible image:", dict(lost.most_common()))
    if args.list:
        for rep in reports:
            for f in rep["frames"]:
                head = f"{rep['session'][:17]} {rep['record']} {f['camera']}{f['frame']}"
                for p in f["places"]:
                    if p["visible"] and not p["found"]:
                        at = f"({p['x']:.0f}, {p['y']:.0f}, {p['r']:.0f})"
                        print(f"{head} missed {p['kind']} {at} level {p['level']:.0f}: {p['lost']}")
                for x, y, r, level in f["extra"]:
                    print(f"{head} no place ({x:.0f}, {y:.0f}, {r:.0f}) level {level:.0f}")
    if args.rest:
        print("\n".join(rest_repeat(reports)))
    if args.json:
        args.json.write_text(json.dumps(reports, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
