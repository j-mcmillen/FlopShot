"""Tests of the parts of the flight fit (issue #627), and of a record with a stream window."""

from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path as FilePath
from typing import Any

import cv2
import numpy as np
import pytest
from stream_split import FlashPictures, split_record

from flopshot.analysis.flight import fit_flight, record_pictures
from flopshot.analysis.flight.measure import blurred, measure
from flopshot.analysis.flight.optics import View
from flopshot.analysis.flight.path import Path, Prior, Seen, shown, solve
from flopshot.analysis.flight.pictures import possible_frames
from flopshot.analysis.flight.score import score_map
from flopshot.analysis.reference import angles_of
from flopshot.analysis.settings import AnalysisSettings
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import (
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
from flopshot.synth.sets import profiles
from flopshot.synth.sets.build import jobs, write_job

SETTINGS = AnalysisSettings()


@pytest.fixture(scope="module")
def views() -> dict[str, View]:
    rig, _ = profiles.unit(profiles.PROFILES["study"], 0.7)
    cal = synthetic_camera_calibration(rig)
    return {
        "a": View("a", cal.cameras["a"], np.eye(3), np.zeros(3)),
        "b": View(
            "b",
            cal.cameras["b"],
            np.asarray(cal.R_unit_cam_b, dtype=np.float64),
            np.asarray(cal.t_unit_cam_b, dtype=np.float64),
        ),
    }


def ball_picture(view: View, p: np.ndarray, level: float = 150.0) -> np.ndarray:
    """A bright ball at ``p`` on a dark background (its outline, filled)."""
    big = np.zeros((view.size[1], view.size[0]), np.uint8)
    points = np.round(view.outline(p)[0] * 16).astype(np.int32)
    cv2.fillPoly(big, [points], level, lineType=cv2.LINE_AA, shift=4)
    return big


P = np.array([0.05, 0.03, 0.7])


def test_the_centre_of_a_ball_image(views: dict[str, View]) -> None:
    for view in views.values():
        soft = blurred(ball_picture(view, P))
        near = P + np.array([0.006, -0.004, 0.0])
        got = measure(soft, view, near, SETTINGS, reach_px=14.0)
        assert got is not None
        want = view.project(P) - view.project(near)
        assert got.move == pytest.approx(want, abs=0.5)
        assert got.seen > 0.8


def test_a_covered_ball_still_has_a_centre(views: dict[str, View]) -> None:
    """A bright thing (the club) covers the left half of the ball."""
    view = views["a"]
    image = ball_picture(view, P)
    x, y = view.project(P)
    image[round(y) - 60 : round(y) + 60, round(x) - 80 : round(x) - 5] = 255
    got = measure(blurred(image), view, P, SETTINGS, reach_px=9.0)
    assert got is not None
    assert float(np.hypot(*got.move)) < 1.0
    assert 0.35 < got.seen < 0.8


def test_an_empty_place_has_no_centre(views: dict[str, View]) -> None:
    view = views["a"]
    empty = blurred(np.zeros((view.size[1], view.size[0]), np.uint8))
    assert measure(empty, view, P, SETTINGS, reach_px=9.0) is None


def test_the_score_is_largest_at_the_ball(views: dict[str, View]) -> None:
    view = views["a"]
    r = float(view.radius(P))
    peaks = score_map(ball_picture(view, P), 0.7 * r, 1.3 * r).peaks(0.3, 5)
    assert peaks[0, :2] == pytest.approx(view.project(P), abs=5.0)
    assert peaks[0, 2] == pytest.approx(r, abs=6.0)


def test_the_fit_of_exact_images(views: dict[str, View]) -> None:
    gravity = np.array([0.0, 9.81, 0.0])
    rest, v, t0, down = np.array([-0.1, 0.05, 0.7]), np.array([25.0, -6.0, 1.5]), 0.004, 0.8
    true = Path(True, t0, rest, v, rest, down, SETTINGS.flight_grow, gravity)
    seen = [
        Seen(
            view.camera,
            t,
            shown(view, true.at(t), down),
            np.eye(2) * 0.1,
            float(view.radius(true.at(t))) * (1.0 + SETTINGS.flight_grow),
            0.5,
        )
        for view in views.values()
        for t in (0.0055, 0.0075, 0.0095)
    ]
    still = [
        Seen(view.camera, None, shown(view, rest, 0.0), np.eye(2) * 0.1, 40.0, 1.0)
        for view in views.values()
    ]
    ahead = np.array([1.0, 0.0, 0.0])
    prior = Prior(gravity, None, None, None, ahead, 0.1)
    start = replace(true, v=v * 1.1 + 0.5, t0=t0 + 4e-4, down_px=0.0)
    got = solve(views, [*seen, *still], start, prior, SETTINGS)
    assert got is not None and got.cov is not None
    assert got.v == pytest.approx(v, abs=0.35)
    assert got.t0 == pytest.approx(t0, abs=1e-4)
    assert np.all(np.linalg.eigvalsh(got.cov[3:6, 3:6]) > 0.0)


def test_the_possible_frames_of_the_flashes() -> None:
    period = 8300.0
    times = [1000.0 * k for k in (0, 4, 8, 12, 16, 20)]
    # The exposures start 1000 us before the first flash: 2, 2 and 2 flashes.
    places = possible_frames(times, [20.0, 20.0, 20.0], period)
    assert [p[0] for p in places][::2] == [0, 1, 2]
    assert all(1 <= len(p) <= 2 for p in places)
    # More frames with light than the flashes can give.
    assert possible_frames(times, [20.0] * 6, period) == [()] * 6


def test_a_record_with_a_stream_window(tmp_path: FilePath) -> None:
    """The flashes of the two cameras are divided over the frames at different places.
    ``truth.json`` is only for the split and the comparison."""
    (job,) = jobs(sets=["full-irons"], profiles=["study"], distances=[0.7], size="full", count=1)
    ref = read_session(write_job(job, tmp_path).folder).records[0]
    record = read_shot(ref.path, load_images=True)
    truth: dict[str, Any] = json.loads((ref.path / "truth.json").read_text("utf-8"))
    groups = {"a": [(0, 1, 2, 3), (4, 5, 6, 7)], "b": [(0, 1, 2), (3, 4, 5, 6), (7,)]}
    spec = job.spec()
    split = split_record(record, truth, groups, pictures=FlashPictures(spec, 0))
    pictures = record_pictures(split, None)
    assert pictures.stream and not pictures.not_sure
    rig = spec.rig
    session = synthetic_session_calibration(spec.geometry, rig)
    result = fit_flight(pictures, synthetic_camera_calibration(rig), session)
    fit = result.fit
    assert (fit.status, fit.model) == ("ok", "straight"), fit.reason
    speed, vla, hla = angles_of(session.R_unit_fixture.T @ fit.v_unit_mps)
    assert speed == pytest.approx(truth["shot"]["ball_speed_mps"], rel=0.01)
    assert vla == pytest.approx(truth["shot"]["vla_deg"], abs=0.4)
    assert hla == pytest.approx(truth["shot"]["hla_deg"], abs=1.5)
    assert fit.launch_us == pytest.approx(truth["times"]["launch_us"], abs=150.0)
    # Each image has its real frame, and the frame has the flash.
    for camera, lit in groups.items():
        for image in result.association.moving[camera]:
            assert image.flash in lit[image.obs.image_frame - 3]
    assert math.isfinite(fit.ball_speed_sigma_mps)
