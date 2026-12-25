"""Tests of the club head detector (vision-design.md section 7.3.2, task V6-T1, issue #94).

- Drawn frames: the rules of the steps (the shaft is not in the club point, two heads with two
  shafts are one merged observation, a head at the edge of the frame, the mat).
- Rendered full-size records of the sets ``club-cover`` and ``two-images`` (``flopshot.synth``),
  profiles ``study`` and ``study-7``, 0.5 m and 0.7 m. The club cannot be measured at the ``ci``
  size. The number of shots of each session is ``FLOPSHOT_CLUB_SHOTS`` (default 1: the render
  takes approximately 15 s to 35 s for each shot). The report of the pull request uses 30.
  ``FLOPSHOT_CLUB_SESSIONS``: a folder with these sessions written before (``write_job`` into
  that folder, the same count); then the test does not render them.
- The metric of the contract (section 7.3.2): for each record and camera, the last 2 flashes
  before the impact (``k - 1``, ``k``) with the reference point of the club in the image. The
  detected heads (confidence 0.3 or more, the value that the club step uses) behind the ball at
  rest, ordered by their distance from it against the direction of motion: the nearest is
  ``k``, the next ``k - 1``. ``e = (det_k - det_k-1) - (truth_k - truth_k-1)`` in px,
  ``sigma_p = RMS(|e|) / sqrt(2)``. Only the test reads ``truth.json``.
- The ball observations of ``ClassicDetector.detect`` are compared with the ball loop of
  detector 1.2.0 (``balls_in_region`` for each region of ``find_regions``) run with the
  functions of this tree, on each rendered frame and on frames of sets without a club. Thus the
  test shows that the club step does not change the balls; it does not run the code of the 1.2.0
  tree. The review of pull request #213 compared with the real 1.2.0 tree: 971 observations on
  512 frames, 0 differences.
- Frames without a club (full size: ``chips`` and ``difficult-round``, study profile, 0.6 m, 2
  records each; ``ci`` size: 4 sets without a club): no club observation of confidence 0.3 or
  more, thus no club speed (review of pull request #213, finding A1).
"""

from __future__ import annotations

import json
import math
import os
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
import pytest

from flopshot.analysis import club as club_step
from flopshot.analysis.associate import record_flashes
from flopshot.analysis.calibration import applicable_session_calibration, ball_radius_range_px
from flopshot.analysis.detect import ClassicDetector, DetectContext, clublight
from flopshot.analysis.detect import club as club_module
from flopshot.analysis.detect.classic import DETECTOR_VERSION, balls_in_region
from flopshot.analysis.detect.club import (
    CLUB_CONFIDENCE_EDGE,
    CLUB_CONFIDENCE_MERGED,
    CLUB_CONFIDENCE_NO_SHAFT,
    CLUB_CONFIDENCE_SINGLE,
    find_clubs,
)
from flopshot.analysis.detect.regions import find_regions
from flopshot.analysis.pipeline import record_input
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import IMAGE_WIDTH_PX, Association, BallImage, ClubImage
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.sets.build import jobs, write_job

SETS = ["club-cover", "two-images"]
PROFILES = ["study", "study-7"]
DISTANCES = [0.5, 0.7]
SHOTS = int(os.environ.get("FLOPSHOT_CLUB_SHOTS", "1"))
CONFIDENCE_USED = 0.3
CONFIDENCES = {
    CLUB_CONFIDENCE_SINGLE,
    CLUB_CONFIDENCE_NO_SHAFT,
    CLUB_CONFIDENCE_EDGE,
    CLUB_CONFIDENCE_MERGED,
}
H, W = 400, 640


def context(r_min: float = 30.0, r_max: float = 50.0, camera: str = "a") -> DetectContext:
    return DetectContext(camera, 0, 3, r_min, r_max)  # type: ignore[arg-type]


def detect(img: np.ndarray, ctx: DetectContext):
    search = find_regions(img, ctx)
    return find_clubs(img, search, ctx, (), [r for r in search.regions if not r.piece])


# ---------------------------------------------------------------- drawn frames


def head_and_shaft(img: np.ndarray, x0: int, x1: int, y0: int, y1: int, level: int = 160) -> None:
    """A head (a rectangle) and its shaft: a line 12 px wide from the top of the head up to
    the top of the frame, a little to the right."""
    img[y0:y1, x0:x1] = level
    cv2.line(img, ((x0 + x1) // 2, y0), ((x0 + x1) // 2 + 40, 0), 90, 12)


def test_the_club_point_of_a_head_with_its_shaft_is_the_centre_of_the_head() -> None:
    img = np.full((H, W), 6, np.uint8)
    head_and_shaft(img, 260, 360, 250, 330)
    (club,) = detect(img, context())
    # The opening (a disc of 0.8 x 40 = 32 px) removes the shaft (12 px) and rounds the
    # corners of the head symmetrically; where the shaft joins the head, a stub of it stays
    # (5 px here): it moves the club point by less than 1 px.
    assert (club.x, club.y) == pytest.approx((309.5, 289.5), abs=1.0)
    assert (club.box_x_min, club.box_x_max) == (259.5, 359.5)
    assert club.box_y_max == 329.5 and 249.5 - 8.0 <= club.box_y_min <= 249.5
    assert club.confidence == CLUB_CONFIDENCE_SINGLE


def test_two_heads_with_their_shafts_give_two_heads() -> None:
    img = np.full((H, W), 6, np.uint8)
    head_and_shaft(img, 130, 190, 250, 330)  # 60 x 80 px: not round (not a ball)
    head_and_shaft(img, 370, 430, 250, 330)
    clubs = detect(img, context())
    assert [c.confidence for c in clubs] == [CLUB_CONFIDENCE_SINGLE] * 2
    assert [round(c.x) for c in clubs] == [160, 400]


def test_two_heads_that_overlap_give_one_merged_observation() -> None:
    # Two driver heads of the long sequence: one region with the lower ends of two shafts.
    img = np.full((H, W), 6, np.uint8)
    head_and_shaft(img, 150, 330, 250, 330)
    head_and_shaft(img, 260, 440, 250, 330)
    clubs = detect(img, context())
    assert len(clubs) == 1 and clubs[0].confidence == CLUB_CONFIDENCE_MERGED
    assert (clubs[0].box_x_min, clubs[0].box_x_max) == (149.5, 439.5)


def test_a_head_at_the_edge_of_the_frame_is_not_used() -> None:
    img = np.full((H, W), 6, np.uint8)
    head_and_shaft(img, 0, 60, 250, 330)
    (club,) = detect(img, context())
    assert club.confidence == CLUB_CONFIDENCE_EDGE < CONFIDENCE_USED


def test_a_head_without_a_shaft_is_not_used_by_the_club_step() -> None:
    img = np.full((H, W), 6, np.uint8)
    img[250:330, 260:360] = 160
    (club,) = detect(img, context())
    assert club.confidence == CLUB_CONFIDENCE_NO_SHAFT < CONFIDENCE_USED
    assert (club.x, club.y) == pytest.approx((309.5, 289.5), abs=1e-9)


def test_a_small_part_or_a_round_part_without_a_shaft_is_not_a_head() -> None:
    img = np.full((H, W), 6, np.uint8)
    img[100:140, 100:180] = 160  # 3200 px: less than 1 ball image (5027 px)
    cv2.circle(img, (400, 250), 45, 170, -1)  # a disc that the ball stage did not find
    assert detect(img, context()) == ()


def test_a_bright_mat_at_the_lower_edge_is_not_a_club_head() -> None:
    # The mat of the study profile: a grey level that rises to the lower edge (a convex curve),
    # 200 grey levels at the edge, above the threshold of the region stage.
    img = np.full((H, W), 4, np.uint8)
    rows = np.arange(H, dtype=float)
    ramp = 4.0 + 196.0 * np.clip((rows - 150.0) / (H - 150.0), 0.0, 1.0) ** 2
    img[:, :] = np.rint(ramp)[:, None].astype(np.uint8)
    assert detect(img, context()) == ()
    # With a head in front of it: one head, at the centre of the head.
    head_and_shaft(img, 260, 360, 200, 280, level=230)
    (club,) = detect(img, context())
    assert club.confidence == CLUB_CONFIDENCE_SINGLE
    assert (club.x, club.y) == pytest.approx((309.5, 239.5), abs=1.0)


def test_the_balls_are_removed_from_the_club_pixels() -> None:
    img = np.full((H, W), 6, np.uint8)
    head_and_shaft(img, 260, 360, 250, 330)
    cv2.circle(img, (420, 290), 40, 200, -1)  # a ball that touches the head
    ctx = context()
    out = ClassicDetector().detect(img, ctx)
    assert len(out.balls) == 1
    (club,) = out.clubs
    assert club.box_x_max <= 420 - 40 + 1 and club.confidence == CLUB_CONFIDENCE_SINGLE


def test_the_background_is_the_lower_convex_hull_of_each_column() -> None:
    # Each value is one pixel of the reduced image: the bump of 50 is removed, and the convex
    # rise to the lower edge (the mat) stays.
    step = club_module.CLUB_BACKGROUND_STEP
    col = np.array([3, 3, 50, 3, 4, 9, 20, 40], np.uint8)
    img = np.repeat(np.repeat(col[:, None], 4, axis=1), step, axis=0).repeat(step, axis=1)
    background = club_module.club_background(img, 0.0)
    assert background.shape == img.shape
    assert background[: 3 * step + step // 2] == pytest.approx(3.0)
    assert np.all(background[-1] == 40.0)
    assert np.all(np.diff(background[:, 0]) >= 0.0)
    # Not below the background level of the region stage.
    assert club_module.club_background(img, 10.0).min() == 10.0


# ---------------------------------------------------------------- rendered records


@pytest.fixture(scope="module")
def sessions(tmp_path_factory) -> list[tuple[object, Path]]:
    """The rendered sessions: (job, session folder)."""
    given = os.environ.get("FLOPSHOT_CLUB_SESSIONS")
    root = Path(given) if given else tmp_path_factory.mktemp("club")
    out = []
    for job in jobs(sets=SETS, profiles=PROFILES, distances=DISTANCES, size="full", count=SHOTS):
        found = sorted(job.folder(root).glob("*/session.json"))
        if not found:
            write_job(job, root)
            found = sorted(job.folder(root).glob("*/session.json"))
        out.append((job, found[0].parent))
    return out


@pytest.fixture(scope="module")
def frames(sessions) -> list[dict]:
    """Each rendered frame with its context (the context of the pipeline, as
    ``test_analysis_associate_synth.py``), its detections, and the truth."""
    provider = SyntheticCalibrationProvider()
    det = ClassicDetector()
    out = []
    for job, folder in sessions:
        session = read_session(folder)
        for ref in session.records:
            record = read_shot(ref.path, load_images=True)
            inp = record_input(session, ref.path, record, provider)
            truth = json.loads((ref.path / "truth.json").read_text(encoding="utf-8"))
            for cam in ("a", "b"):
                img = record.cameras[cam].frames[0].image
                ctx = pipeline_context(inp, record, cam, img)
                out.append(
                    {
                        "job": job,
                        "record": ref.path.name,
                        "camera": cam,
                        "image": img,
                        "context": ctx,
                        "detections": det.detect(img, ctx),
                        "truth": truth,
                    }
                )
    return out


def pipeline_context(inp, record, cam: str, img: np.ndarray) -> DetectContext:
    """The context that ``pipeline.detect_frames`` gives the detector for this frame."""
    cal = inp.camera_calibration
    scal = applicable_session_calibration(cal, inp.session_calibration)
    h, w = img.shape
    model = None if cal is None else cal.cameras.get(cam)
    if model is not None and (model.width_px, model.height_px) == (w, h):
        lo, hi = ball_radius_range_px(scal, cal, cam)
    else:
        model = None
        lo, hi = ball_radius_range_px(scal, None, cam)
        lo, hi = lo * w / IMAGE_WIDTH_PX, hi * w / IMAGE_WIDTH_PX
    count = sum(1 for f in record_flashes(record) if f.frame == 0)
    return DetectContext(cam, 0, count, lo, hi, camera_model=model)  # type: ignore[arg-type]


def ball_loop(img: np.ndarray, ctx: DetectContext) -> tuple:
    """The ball observations of detector 1.2.0: ``balls_in_region`` for each region."""
    search = find_regions(img, ctx)
    balls = []
    for region in search.regions:
        balls.extend(balls_in_region(img, region, ctx, search))
    return tuple(balls)


def not_selected(c, ball, size: tuple[int, int]) -> bool:
    """True if the selection of the club step (``analysis.club._candidates``, section 8.6
    step 3) does not take the club observation ``c`` as an image before the impact when
    ``ball`` is the ball at rest, for every direction of the movement in the image."""
    cam = c.camera
    association = Association(
        flashes=(),
        at_rest={cam: BallImage(ball, True, None, None)},
        flashes_at_rest=None,
        moving={},
        pairs=(),
        club={cam: (ClubImage(c, None, None),)},
        rejected=(),
        ambiguous=False,
    )
    for a in np.linspace(0.0, 2.0 * math.pi, 16, endpoint=False):
        u = np.array([math.cos(a), math.sin(a)])
        cands, _ = club_step._candidates(association, cam, c.frame, u, size, AnalysisSettings())
        if cands:
            return False
    return True


def test_the_rendered_frames_give_well_formed_club_observations(frames) -> None:
    for f in frames:
        d = f["detections"]
        assert d.status == "ok" and d.detector_version == DETECTOR_VERSION == "1.10.0"
        h, w = f["image"].shape
        for c in d.clubs:
            assert c.confidence in CONFIDENCES
            # Step 3: the ball pixels are not club pixels, thus no club point is in a ball of
            # the ball loop. A ball at rest of step 11 (version 1.4.0) is in a region with
            # head exposures: a head part around it can have its centroid inside the circle
            # (3 of the 480 frames of the 30-shot sessions, integration of Vision 6).
            inside = [b for b in d.balls if math.hypot(c.x - b.x, c.y - b.y) <= b.r]
            if inside:
                loop = ball_loop(f["image"], f["context"])
                assert all(b.merged and b not in loop for b in inside)
                # Review J6: such a club observation is below the floor of the club step, or
                # the club step does not select it with that ball as the ball at rest.
                for b in inside:
                    assert c.confidence < CONFIDENCE_USED or not_selected(c, b, (w, h))
            assert -0.5 <= c.box_x_min < c.x < c.box_x_max <= w - 0.5
            assert -0.5 <= c.box_y_min < c.y < c.box_y_max <= h - 0.5


def same_balls_and_step_11(balls: tuple, loop: tuple) -> None:
    """Detector 1.2.0 gave the balls of balls_in_region for each region of find_regions, in
    the order of the regions. Version 1.3.0 gave the same tuple (byte for byte). Version 1.4.0
    gives the same tuple and then the balls of step 11 (the saturated core of a lost region):
    each is ``merged`` and not inside a ball of the loop. Version 1.10.0 also gives the balls of
    step 13 (the light of the club head): each is ``refined``. Such a ball is not near a ball of
    the loop, or it replaces one that is ``merged`` or not refined and has a larger
    uncertainty."""
    kept = [b for b in loop if b in balls]
    assert list(balls[: len(kept)]) == kept
    extras = balls[len(kept) :]
    for b in loop:
        if b not in kept:
            near = [
                x
                for x in extras
                if math.hypot(x.x - b.x, x.y - b.y) < clublight.KNOWN_FRACTION * b.r
            ]
            assert b.merged or not b.refined
            assert any(x.refined and x.centre_sigma_px < b.centre_sigma_px for x in near)
    for extra in extras:
        assert extra.merged or extra.refined
        part = clublight.KNOWN_FRACTION if extra.refined else 1.0
        assert all(math.hypot(extra.x - b.x, extra.y - b.y) >= part * b.r for b in kept)


def test_the_ball_observations_are_the_same_as_before_the_club_step(frames) -> None:
    for f in frames:
        same_balls_and_step_11(f["detections"].balls, ball_loop(f["image"], f["context"]))


@pytest.mark.parametrize(
    ("size", "sets", "count"),
    [
        # Full size: approximately 1 minute for the render of the 4 shots.
        ("full", ["chips", "difficult-round"], 2),
        ("ci", ["full-driver", "chips", "difficult-glare", "difficult-round"], 2),
    ],
)
def test_frames_without_a_club_give_no_club_that_the_club_step_uses(tmp_path, size, sets, count):
    # Review of #213, finding A1: before the fix, 17 observations of confidence 0.5 on 8 of 8
    # full-size frames (and 35 on 22 of 32 ci frames of the study and default profiles).
    frames = 0
    for job in jobs(sets=sets, profiles=["study"], distances=[0.6], size=size, count=count):
        session = read_session(write_job(job, tmp_path).folder)
        for ref in session.records:
            record = read_shot(ref.path, load_images=True)
            inp = record_input(session, ref.path, record, SyntheticCalibrationProvider())
            for cam in ("a", "b"):
                img = record.cameras[cam].frames[0].image
                ctx = pipeline_context(inp, record, cam, img)
                out = ClassicDetector().detect(img, ctx)
                frames += 1
                assert out.status == "ok"
                assert [c for c in out.clubs if c.confidence >= CONFIDENCE_USED] == []
                same_balls_and_step_11(out.balls, ball_loop(img, ctx))
    assert frames == 2 * count * len(sets)


def pair_errors(f: dict) -> dict | None:
    """The metric of the contract for one frame (module text), or None if the frame is not a
    case (fewer than 2 flashes before the impact with the reference point in the image)."""
    cam = f["camera"]
    club = f["truth"]["objects"]["club"]
    before = [x for x in club["flashes"] if x["before_impact"]]
    if len(before) < 2 or not all(x["cameras"][cam]["in_image"] for x in before[-2:]):
        return None
    t1, t2 = (np.array([x["cameras"][cam]["x_px"], x["cameras"][cam]["y_px"]]) for x in before[-2:])
    dt = t2 - t1
    u = dt / np.linalg.norm(dt)
    rest = f["truth"]["ball_at_rest"]["cameras"][cam]
    restp = np.array([rest["x"], rest["y"]])
    behind = []
    for c in f["detections"].clubs:
        p = np.array([c.x, c.y])
        s = float((p - restp) @ u)
        if c.confidence >= CONFIDENCE_USED and s < 0.0:
            behind.append((s, p))
    behind.sort(key=lambda t: -t[0])
    out = {"kind": club["kind"], "u": u, "spacing": float(np.linalg.norm(dt))}
    if len(behind) >= 2:
        out["e"] = (behind[0][1] - behind[1][1]) - dt
    return out


def metric_table(frames) -> dict:
    groups: dict = defaultdict(list)
    for f in frames:
        r = pair_errors(f)
        job = f["job"]
        key = (job.set_name, job.profile, job.distance_m, f["camera"])
        groups[key].append(r)
    table = {}
    for key, rs in sorted(groups.items()):
        cases = [r for r in rs if r is not None]
        found = [r for r in cases if "e" in r]
        row = {"frames": len(rs), "cases": len(cases), "found": len(found)}
        if found:
            e = np.array([r["e"] for r in found])
            along = np.array([r["e"] @ r["u"] for r in found])
            across = np.array([r["e"] @ np.array([-r["u"][1], r["u"][0]]) for r in found])
            row["sigma_p"] = math.sqrt(float(np.mean(np.sum(e**2, axis=1))) / 2.0)
            row["along_mean"], row["along_rms"] = (
                float(along.mean()),
                float(np.sqrt(np.mean(along**2))),
            )
            row["across_mean"], row["across_rms"] = (
                float(across.mean()),
                float(np.sqrt(np.mean(across**2))),
            )
        table[key] = row
    return table


def test_the_metric_of_the_contract_on_the_rendered_records(frames) -> None:
    """Prints the table of the metric (the report of the pull request runs it with
    ``FLOPSHOT_CLUB_SHOTS=30``). The acceptance numbers of the contract are not reached by this
    first version (section 7.3.2): the test asserts only that the table is complete."""
    table = metric_table(frames)
    print()
    print("set, profile, distance, camera: frames, cases, found, sigma_p, along, across (px)")
    for key, row in table.items():
        extra = ""
        if "sigma_p" in row:
            extra = (
                f" sigma_p {row['sigma_p']:.2f}"
                f" along {row['along_mean']:+.2f}/{row['along_rms']:.2f}"
                f" across {row['across_mean']:+.2f}/{row['across_rms']:.2f}"
            )
        print(f"  {key}: {row['frames']} {row['cases']} {row['found']}{extra}")
    assert len(table) == len(SETS) * len(PROFILES) * len(DISTANCES) * 2
    assert all(row["frames"] == SHOTS for row in table.values())
