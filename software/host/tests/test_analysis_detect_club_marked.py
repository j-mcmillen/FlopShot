"""Step 13 of the detector: the ball images in the light of the club head (issue #327;
vision-design.md section 7.3).

- Drawn frames: the parts of the step (``flopshot.analysis.detect.clublight``) and its gate (the
  image of a long club shaft, ``club.long_shaft``).
- Rendered records (full size, the images as they are): one shot of ``spin-placed`` (a 5-iron,
  profile ``measured``, 0.5 m) with the club head, the first flash 450 us to 650 us after the
  impact, with the marked ball and with a plain ball. Detector 1.9.0 gave 6 of the 10 moving
  images of the marked ball that are not on the ball at rest. The spin step gives
  the image reason ``club`` for one of the images that step 13 finds: a rendered scene, no injected
  club observation (issue #327; before, the reason had only the test with injected inputs,
  ``tests/test_analysis_spin_records.py``).

Only the tests read ``truth.json``. The measurement with more shots is
``tests/bench_detect_club_marked.py``.
"""

from __future__ import annotations

import dataclasses
import json
import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from flopshot.analysis import analyse_record, record_input
from flopshot.analysis.detect import ClassicDetector, DetectContext, classic, clublight
from flopshot.analysis.detect.club import long_shaft
from flopshot.analysis.detect.regions import find_regions
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.session import write_session
from flopshot.synth.sets import build
from flopshot.synth.sets import plan as plans

H, W = 400, 640
BACKGROUND = 8
BALL = (330.0, 230.0, 40.0)
CONTEXT = DetectContext("a", 0, 3, 32.0, 50.0)

# ---------------------------------------------------------------- drawn frames


def _ball_light(x: float, y: float, r: float, level: float = 150.0) -> np.ndarray:
    """The light of a lit sphere (Lambert, far light from the upper left of the camera)."""
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float64)
    u, v = (xx - x) / r, (yy - y) / r
    rr = u * u + v * v
    light = np.array([-0.35, -0.25, 0.9])
    light /= np.linalg.norm(light)
    shade = light[0] * u + light[1] * v + light[2] * np.sqrt(np.maximum(1.0 - rr, 0.0))
    edge = np.clip((1.0 - np.sqrt(rr)) * r + 0.5, 0.0, 1.0)
    return level * np.maximum(shade, 0.0) * edge


def _head(x0: int, x1: int, y0: int, y1: int, level: float) -> np.ndarray:
    """The light of a club head (a box) and its shaft (up to the top of the frame)."""
    out = np.zeros((H, W))
    out[y0:y1, x0:x1] = level
    cv2.line(out, (x0 + 15, y0), (x0 + 45, 0), level, 12)
    return out


def _frame(*lights: np.ndarray) -> np.ndarray:
    """The sum of the lights on the background, with noise, limited to 255."""
    noise = np.random.default_rng(1).normal(0.0, 1.5, (H, W))
    return np.clip(np.rint(BACKGROUND + sum(lights) + noise), 0, 255).astype(np.uint8)


def _error(b: Any) -> float:
    return math.hypot(b.x - BALL[0], b.y - BALL[1])


def test_the_edge_pixels_point_to_the_bright_side() -> None:
    img = _frame(_ball_light(*BALL))
    e = clublight.edge_pixels(img, np.ones(img.shape, dtype=bool))
    d = np.hypot(e.x - BALL[0], e.y - BALL[1])
    outline = np.abs(d - BALL[2]) < 3.0
    assert np.count_nonzero(outline) > 100
    along = e.dx * (BALL[0] - e.x) + e.dy * (BALL[1] - e.y)
    assert np.median(along[outline] / d[outline]) > 0.99


def test_a_circle_is_found_in_the_light_of_a_club_head() -> None:
    # The head covers the lower half of the ball image: its own outline is not a circle.
    img = _frame(_ball_light(*BALL), _head(250, 420, 235, 330, 60.0))
    edges = clublight.edge_pixels(img, find_regions(img, CONTEXT).labels != 0)
    first = clublight.circle_candidates(edges, img.shape, 32.0, 50.0)[0]
    # The gradient is inside the outline of a ball lit from the side (step 5): less than 0.1 r.
    assert _error(first) < 4.0 and abs(first.r - BALL[2]) < 4.0
    assert first.arc > 0.6


def test_the_pixels_of_the_sphere_are_not_the_pixels_of_the_club_head_or_of_a_mark() -> None:
    ball = _ball_light(*BALL)
    cv2.circle(ball, (320, 215), 6, 5.0, -1)  # a dark mark
    img = _frame(ball, _head(250, 420, 235, 330, 60.0))
    got = clublight.sphere_pixels(img, *BALL, BACKGROUND)
    assert got is not None
    full = np.zeros(img.shape, dtype=bool)
    h, w = got.mask.shape
    full[got.y0 : got.y0 + h, got.x0 : got.x0 + w] = got.mask
    assert full[200:230, 326:345].mean() > 0.95  # the ball alone
    assert full[240:260, 310:350].mean() < 0.05  # the ball and the head
    assert not full[213:218, 318:323].any()  # the mark
    # The mean light of the ball image without the light of the head.
    plain = _frame(_ball_light(*BALL))
    disc = np.hypot(*(np.mgrid[0:H, 0:W] - np.array(BALL[1::-1])[:, None, None])) < 37.0
    assert got.brightness == pytest.approx(plain[disc].mean(), abs=4.0)


def test_step_13_finds_the_ball_image_that_the_club_head_joins() -> None:
    img = _frame(_ball_light(*BALL), _head(250, 420, 240, 330, 60.0))
    search = find_regions(img, CONTEXT)
    before = [b for r in search.regions for b in classic.balls_in_region(img, r, CONTEXT, search)]
    assert before == []
    (ball,) = ClassicDetector().detect(img, CONTEXT).balls
    assert ball.refined and not ball.merged
    assert _error(ball) < 0.5 and _error(ball) < 3.0 * ball.centre_sigma_px
    assert abs(ball.r - BALL[2]) < 3.0 * ball.r_sigma_px


def test_step_13_gives_no_ball_for_a_club_head_alone() -> None:
    head = _head(250, 420, 240, 330, 60.0)
    cv2.ellipse(head, (330, 240), (62, 38), 0.0, 0.0, 360.0, 90.0, -1)  # a wood head
    assert ClassicDetector().detect(_frame(head), CONTEXT).balls == ()


def test_step_13_runs_only_with_a_long_club_shaft(monkeypatch: pytest.MonkeyPatch) -> None:
    ball = _ball_light(*BALL)
    with_club = _frame(ball, _head(250, 420, 240, 330, 60.0))
    no_shaft = np.zeros((H, W))
    no_shaft[240:330, 250:420] = 60.0
    # Two ball images that overlap and a tee: narrow parts, but not a shaft.
    chain = _frame(ball, _ball_light(385.0, 215.0, 40.0), _tee())
    without_club = [_frame(ball, no_shaft), chain, _frame(ball, _tee())]
    assert long_shaft(with_club, find_regions(with_club, CONTEXT), CONTEXT, ())
    for img in without_club:
        assert not long_shaft(img, find_regions(img, CONTEXT), CONTEXT, ())
    calls = []
    monkeypatch.setattr(classic, "balls_in_club_light", lambda *a: calls.append(1) or list(a[3]))
    for img in without_club:
        ClassicDetector().detect(img, CONTEXT)
    assert not calls
    ClassicDetector().detect(with_club, CONTEXT)
    assert calls


def _tee() -> np.ndarray:
    out = np.zeros((H, W))
    out[270:300, 324:336] = 200.0
    return out


# ---------------------------------------------------------------- rendered records


def _render(root: Path, *, marked: bool) -> Path:
    """The fourth shot of ``spin-placed`` (5i) with the club head; the plain ball: the same shot,
    flashes and noise seed."""
    sp = plans.plan_set("spin-placed", "full", count=4)[0]
    sp = dataclasses.replace(sp, shots=(sp.shots[3],), objects="club", window_us=(450.0, 650.0))
    sp = dataclasses.replace(sp, ball_seed=sp.ball_seed + 3)
    if not marked:
        sp = dataclasses.replace(sp, marked=None)
    seed = build.session_seed("spin-placed", "measured", 0.5, 0)
    spec = build.session_spec(
        "spin-placed", sp, profile="measured", distance_m=0.5, scale=1.0, seed=seed
    )
    root.mkdir()
    return write_session(spec, root).folder


def _analyse(folder: Path) -> tuple[Any, dict[str, Any]]:
    session = read_session(folder)
    (ref,) = session.records
    record = read_shot(ref.path, load_images=True)
    res = analyse_record(record_input(session, ref.path, record, SyntheticCalibrationProvider()))
    return res, json.loads((ref.path / "truth.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def folders(tmp_path_factory: pytest.TempPathFactory) -> dict[bool, Path]:
    root = tmp_path_factory.mktemp("club-marked")
    return {marked: _render(root / str(marked), marked=marked) for marked in (True, False)}


@pytest.fixture(scope="module")
def results(folders: dict[bool, Path]) -> dict[bool, tuple[Any, dict[str, Any]]]:
    return {marked: _analyse(folder) for marked, folder in folders.items()}


def _moving(res: Any, truth: dict[str, Any]) -> list[tuple[Any, float]]:
    """For each true moving ball image wholly inside the frame that is not on the ball at rest:
    the nearest observation within 0.25 r (or None) and its error (px)."""
    out: list[tuple[Any, float]] = []
    rest = truth["flashes"][0]
    for d in res.detections:
        w, h = 1280, 800
        r0 = rest["cameras"][d.camera]
        for f in truth["flashes"]:
            t = f["cameras"][d.camera]
            x, y, r = t["x"], t["y"], t["r"]
            if f["at_rest"] or math.hypot(x - r0["x"], y - r0["y"]) < 0.8 * r:
                continue
            if not (x - r >= -0.5 and x + r <= w - 0.5 and y - r >= -0.5 and y + r <= h - 0.5):
                continue
            near = [(math.hypot(b.x - x, b.y - y), b) for b in d.balls]
            near = [n for n in near if n[0] <= 0.25 * r]
            e, b = min(near, key=lambda n: n[0], default=(math.inf, None))
            out.append((b, e))
    return out


@pytest.mark.parametrize("marked", [True, False])
def test_the_moving_ball_images_with_the_club_head_are_found(results, marked: bool) -> None:
    res, truth = results[marked]
    images = _moving(res, truth)
    found = [(b, e) for b, e in images if b is not None]
    assert len(images) >= 10
    assert len(found) >= len(images) - 1
    for b, e in found:
        assert e <= 0.5 and e <= 3.0 * max(b.centre_sigma_px, 0.25)
    # No observation away from the true ball images.
    for d in res.detections:
        true = [f["cameras"][d.camera] for f in truth["flashes"]]
        for b in d.balls:
            assert any(math.hypot(b.x - t["x"], b.y - t["y"]) < 0.25 * t["r"] for t in true)


@pytest.mark.parametrize("marked", [True, False])
def test_the_ball_values_with_the_club_head_are_right(results, marked: bool) -> None:
    res, truth = results[marked]
    v = res.quality.values
    speed = truth["shot"]["ball_speed_mps"]
    assert v["ball_speed_mps"].value == pytest.approx(speed, rel=0.01)
    assert v["vla_deg"].value == pytest.approx(truth["shot"]["vla_deg"], abs=0.5)
    assert v["hla_deg"].value == pytest.approx(truth["shot"]["hla_deg"], abs=0.5)


def test_a_rendered_scene_gives_the_image_reason_club(results) -> None:
    res, truth = results[True]
    m = res.spin_measurement
    images = [im for im in m.images if im.reason == "club"]
    assert images
    for im in images:
        # The fit does not use the image.
        assert im.residual_deg is None and im.sigma_deg is None
    # The other images give a correct spin.
    assert sum(im.reason is None for im in m.images) >= 3
    rate, axis = res.quality.values["spin_rate_rpm"], res.quality.values["spin_axis_deg"]
    assert rate.method == "pattern"
    assert rate.value == pytest.approx(truth["shot"]["spin_rate_rpm"], rel=0.1)
    assert axis.value == pytest.approx(truth["shot"]["spin_axis_deg"], abs=3.0)


def test_without_step_13_the_scene_loses_images_and_has_no_reason_club(
    folders, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The detector before the correction (1.9.0): the test above needs step 13.
    monkeypatch.setattr(classic, "balls_in_club_light", lambda *a: list(a[3]))
    res, truth = _analyse(folders[True])
    images = _moving(res, truth)
    assert sum(b is None for b, _ in images) >= 3
    assert res.spin_measurement is None or all(
        im.reason != "club" for im in res.spin_measurement.images
    )
