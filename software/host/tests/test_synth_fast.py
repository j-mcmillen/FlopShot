"""Tests of the fast shots with few ball images (issue #692, ``flopshot.synth.fast``)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

from flopshot.synth.fast import FRAME_US, LAUNCH_US, FastShot, count_images, make, place, unit_v2

SHOT = FastShot(65.0, 12.0, 2.0, 2000, 1000.0, 3, seed=5)


@pytest.mark.parametrize("images", [2, 3])
def test_the_place_of_the_unit_gives_the_number_of_images(images: int) -> None:
    shot = FastShot(65.0, 12.0, 2.0, 2000, 1000.0, images)
    placed = place(shot)
    assert placed is not None
    assert min(count_images(shot, *placed).values()) == images


def test_a_number_of_images_that_is_not_possible_gives_no_shot() -> None:
    # 75 m/s and 2000 us: 0.15 m for each flash, thus 8 images need more than 1 m.
    assert make(FastShot(75.0, 12.0, 0.0, 2000, 2000.0, 8)) is None


def test_each_flash_is_in_the_picture_that_is_open() -> None:
    made = make(SHOT, scale=0.25)
    assert made is not None
    ball = made.record.controller_record["flash_us"]
    club = made.record.controller_record["club_flash_us"]
    assert len(ball) == 8 and len(club) == 4
    assert ball[0] + 6 == LAUNCH_US + 1000.0 and max(club) < LAUNCH_US
    for cam in made.record.cameras.values():
        numbers = [x.flash for f in cam.frames for x in f.ball_flashes]
        assert numbers == list(range(8))
        for frame in cam.frames:
            for x in (*frame.ball_flashes, *frame.club_flashes):
                assert frame.open_us - 1 <= x.start_us + 6 <= frame.close_us + 1
            # A picture has light only if a flash was in its exposure.
            assert (float(np.max(frame.image)) > 30) == bool(frame.lit)
        # No gap between two exposures.
        opened = [f.open_us for f in cam.frames]
        assert np.allclose(np.diff(opened), FRAME_US, atol=1.0)


def test_without_club_flashes_no_flash_is_before_the_launch() -> None:
    assert FastShot(65.0, 12.0, 2.0, 2000, 0.0, 3, club_flashes=False).before() == ()


def test_the_plan_of_the_benchmark() -> None:
    path = Path(__file__).resolve().parents[1] / "tools" / "fast_balls.py"
    spec = importlib.util.spec_from_file_location("fast_balls", path)
    assert spec is not None and spec.loader is not None
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    shots = tool.plan(1)
    assert len(shots) == 216 == len({tool.name_of(s) for s in shots})
    assert shots == tool.plan(1) and shots != tool.plan(2)
    assert sum(s.club for s in shots) == 108
    row = {"speed": 50.0, "ball_speed_mps_error": 2.0, "vla_deg_error": None, "hla_deg_error": 0.1}
    assert tool.errors(row) == [0.04, None, 0.1] and tool.wrong(row)


def test_enclosure_version_2_has_the_geometry_of_the_design() -> None:
    """software/docs/unit-geometry-study.md, section 2."""
    rig, geometry = unit_v2(0.67, 0.02)
    a = geometry.unit_origin_fixture()
    b = geometry.unit_to_fixture(rig.t_unit_cam_b)
    assert np.allclose(a, [-0.195, -0.67, 0.12]) and np.allclose(b, [0.155, -0.67, 0.12])
    axis_a = geometry.dir_to_fixture(np.array([0.0, 0.0, 1.0]))
    axis_b = geometry.dir_to_fixture(rig.R_unit_cam_b[:, 2])
    for axis, turn in ((axis_a, 15.0), (axis_b, -10.0)):
        assert np.degrees(np.arctan2(axis[0], axis[1])) == pytest.approx(turn)
        assert np.degrees(np.arcsin(axis[2])) == pytest.approx(1.0)


def test_a_driver_has_two_or_three_images_with_enclosure_version_2() -> None:
    counts = [
        count_images(FastShot(v, 14.0, 0.0, 2000, first, unit="v2"), *unit_v2())
        for v in (65.0, 75.0)
        for first in (0.0, 1000.0, 2000.0)
    ]
    assert {n for c in counts for n in c.values()} == {2, 3}
