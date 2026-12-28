"""The club heads of a stream window (issue #514, ``flopshot.analysis.clubframes``): the lit
frames of synthetic scenes are compared with each other."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import numpy as np
import pytest
from lit_scene import (
    HEIGHT,
    IMPACT_US,
    RADIUS,
    REST,
    WIDTH,
    WIDTH_US,
    ball_flash,
    ball_place,
    club_flash,
    face,
    lit_frame,
    stream_camera,
    stream_record,
)

from flopshot.analysis import analyse_record
from flopshot.analysis import clubframes as cf
from flopshot.analysis.club import club
from flopshot.analysis.default_lens import default_camera_model
from flopshot.analysis.detect import DetectContext
from flopshot.analysis.frames import lit_frames
from flopshot.analysis.geometry import rays_cam
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    BALL_RADIUS_M,
    AnalysisInput,
    Association,
    BallAtRest,
    BallImage,
    BallObservation,
    ClubObservation,
    ClubResult,
    FrameDetections,
)
from flopshot.storage.model import AppInfo, ControllerInfo, Labels, RadarInfo, ShotRecord

#: The flashes of each frame: different numbers, club flashes and ball flashes.
WINDOW = [
    (club_flash(0), club_flash(1)),
    (club_flash(2),),
    (club_flash(3),),
    (ball_flash(0), ball_flash(1), ball_flash(2)),
    (ball_flash(3), ball_flash(4), ball_flash(5), ball_flash(6), ball_flash(7)),
]


def scene(window: Sequence[Sequence[cf.HeadFlash]] = WINDOW, **options: Any) -> list[cf.LitFrame]:
    return [lit_frame(k, flashes, **options) for k, flashes in enumerate(window)]


@pytest.fixture(scope="module")
def frames() -> list[cf.LitFrame]:
    return scene()


@pytest.fixture(scope="module")
def heads(frames: list[cf.LitFrame]) -> tuple[cf.ClubHead, ...]:
    return cf.find_club_heads("a", frames, RADIUS)


def in_view(window: Sequence[Sequence[cf.HeadFlash]]) -> list[cf.HeadFlash]:
    """The flashes with the whole head in the image."""
    return [f for flashes in window for f in flashes if 40 < face(f.t_us)[0] < WIDTH - 40]


def check(heads: Sequence[cf.ClubHead], window: Sequence[Sequence[cf.HeadFlash]]) -> int:
    """Each head has the place of its flash. The number of the flashes in view with a head."""
    for h in heads:
        x, y = face(h.flash.t_us)
        assert math.hypot(h.x - x, h.y - y) < 0.35 * RADIUS, h
        assert h.flash in window[h.frame]
    found = [h.flash for h in heads]
    assert len(found) == len(set(found))
    return len(set(found) & set(in_view(window)))


def test_the_scene_has_objects_brighter_than_the_limit(frames: list[cf.LitFrame]) -> None:
    for f in frames:
        still = f.image[100:300, 320:440]
        assert np.median(still) > 3 * cf.GLINT_GREY


def test_the_heads_are_found_at_their_flashes(heads: tuple[cf.ClubHead, ...]) -> None:
    assert check(heads, WINDOW) >= len(in_view(WINDOW)) - 1
    assert [h.flash.t_us for h in heads] == sorted(h.flash.t_us for h in heads)
    seen = [h for h in heads if h.confidence == cf.CONFIDENCE_SEEN and "face" in h.parts]
    assert len(seen) >= 6


@pytest.mark.parametrize("legs", [(0, 0, 0, 0, 0), (0, 1, 2, 3, 4)])
def test_a_scene_without_a_club_gives_no_head(legs: tuple[int, ...]) -> None:
    window = [
        lit_frame(k, flashes, club=False, legs_px=x)
        for k, (flashes, x) in enumerate(zip(WINDOW, legs, strict=True))
    ]
    assert cf.find_club_heads("a", window, RADIUS) == ()


def test_legs_that_move_do_not_change_the_heads() -> None:
    window = [lit_frame(k, flashes, legs_px=k) for k, flashes in enumerate(WINDOW)]
    found = cf.find_club_heads("a", window, RADIUS)
    assert check(found, WINDOW) >= len(in_view(WINDOW)) - 1


def test_the_marks_of_a_ball_in_flight_are_not_a_club() -> None:
    """The bright line on a marked ball moves as a face. The ball images of the detector tell
    that it is the ball; the club of the same shot stays."""
    balls = {
        k: [(*ball_place(f.t_us), RADIUS) for f in flashes] for k, flashes in enumerate(WINDOW)
    }
    window = scene(club=False, marks=True)
    assert cf.find_club_heads("a", window, RADIUS)  # without the ball images: a wrong club
    assert cf.find_club_heads("a", window, RADIUS, balls) == ()
    # All the ball images known: the heads in front of a ball image stay.
    found = cf.find_club_heads("a", scene(), RADIUS, balls)
    assert check(found, WINDOW) >= len(in_view(WINDOW)) - 1


def test_all_the_club_flashes_in_one_frame() -> None:
    """The other frame has only ball flashes: the ball images stay in the difference."""
    window = [tuple(club_flash(n) for n in range(4)), WINDOW[3]]
    found = cf.find_club_heads("a", scene(window), RADIUS)
    assert check(found, window) >= 4
    assert {h.flash.kind for h in found} == {"club", "ball"}


def test_the_grey_scale_comes_from_the_still_scene(frames: list[cf.LitFrame]) -> None:
    """The number of the flashes is only the start value: a wrong number gives the same heads."""
    one, five = frames[1], frames[4]
    table = cf.transfer(five.image, one.image, 1.0)
    for grey in (30, 70, 75):
        assert table[grey] == pytest.approx(grey * 5**0.58, abs=6)
    assert (np.diff(table.astype(int)) >= 0).all()
    assert cf.flash_grey(1) == 1.0 and cf.flash_grey(5) == 2.55
    assert 2.55 < cf.flash_grey(6) < cf.flash_grey(8) < 4.0


@pytest.mark.parametrize("count", [0, 1])
def test_one_frame_cannot_be_compared(frames: list[cf.LitFrame], count: int) -> None:
    assert cf.find_club_heads("a", frames[:count], RADIUS) == ()


def test_bad_input_gives_no_head(frames: list[cf.LitFrame]) -> None:
    small = replace(frames[0], image=frames[0].image[:400])
    assert cf.find_club_heads("a", [small, frames[1]], RADIUS) == ()
    assert cf.find_club_heads("a", frames, 0.0) == ()
    empty = [replace(f, flashes=()) for f in frames]
    assert cf.find_club_heads("a", empty, RADIUS) == ()


# ---------------------------------------------------------------- the club speed


def rest_image() -> BallImage:
    obs = BallObservation("a", 0, *REST, RADIUS, 0.9, 0.5, 0.5, 200.0, 0.0, 360.0, False)
    return BallImage(obs, True, None, None)


def club_result(heads: Sequence[cf.ClubHead]) -> ClubResult:
    """The club step with the ball at rest at its place, without a calibration and a launch."""
    association = Association(
        flashes=(),
        at_rest={"a": rest_image(), "b": None},
        flashes_at_rest=None,
        moving={"a": (), "b": ()},
        pairs=(),
        club={"a": cf.club_images(heads, 0), "b": ()},
        rejected=(),
        ambiguous=False,
    )
    model = default_camera_model("a", WIDTH, HEIGHT)
    ray = [float(v[0]) for v in rays_cam(model, np.array([REST[0]]), np.array([REST[1]]))]
    place = np.array(ray) / ray[2] * model.fx_px * BALL_RADIUS_M / RADIUS
    rest = BallAtRest(place, np.eye(3) * 1e-6, None, "estimated", "radius", {}, None)
    return club(
        association,
        None,
        rest,
        None,
        None,
        image_sizes={"a": (WIDTH, HEIGHT)},
        mic_impact_us=None,
        radar=None,
        settings=AnalysisSettings(),
        heads={"a": heads},
    )


def test_the_club_speed_from_the_heads(heads: tuple[cf.ClubHead, ...]) -> None:
    result = club_result(heads)
    assert result.reason is None and result.method == "ball_depth" and result.camera == "a"
    # Only the flashes before the impact, with no launch time.
    assert all(p.t_us < IMPACT_US for p in result.positions) and len(result.positions) >= 2
    exact = club_result([replace(h, parts={"face": face(h.flash.t_us)}) for h in heads])
    assert exact.club_speed_mps is not None and 10.0 < exact.club_speed_mps < 25.0
    assert result.club_speed_mps == pytest.approx(exact.club_speed_mps, rel=0.05)
    none = club_result(())
    assert none.club_speed_mps is None and none.reason == "few_club_images"


# ---------------------------------------------------------------- the record


def shot(source: str, frames: Sequence[cf.LitFrame]) -> ShotRecord:
    base = ShotRecord(
        number=1,
        session_id="s",
        created_utc="2026-12-27T00:00:00.000000Z",
        app=AppInfo("0.1.0", None),
        controller=ControllerInfo("0.12.0", 8, 1, None, 1),
        trigger="radar",
        clock=None,
        controller_record={},
        controller_settings={},
        cameras={},
        radar=RadarInfo("none"),
    )
    return stream_record(base, {c: stream_camera(frames, source) for c in ("a", "b")})


class BoxDetector:
    """A detector that gives a club box on the trousers and no ball, as in issue #514."""

    name = "box"
    version = "1"

    def detect(self, image: np.ndarray, context: DetectContext) -> FrameDetections:
        box = ClubObservation(
            context.camera, context.frame, 380.0, 200.0, 300.0, 50.0, 460.0, 380.0, 0.6
        )
        return FrameDetections(
            context.camera, context.frame, "ok", (), (box,), 0.0, self.name, self.version
        )


def test_the_analysis_uses_the_heads_in_place_of_the_boxes(
    frames: list[cf.LitFrame], heads: tuple[cf.ClubHead, ...]
) -> None:
    record = shot("light", frames)
    result = analyse_record(AnalysisInput(record, None, Labels()), BoxDetector())
    assert result.association is not None
    for camera in ("a", "b"):
        images = result.association.club[camera]
        assert [round(i.t_us or 0) for i in images] == [round(h.flash.t_us) for h in heads]
        assert [i.flash for i in images] == [
            h.flash.number if h.flash.kind == "ball" else None for h in heads
        ]
    for d in result.detections:
        assert all(c.box_y_min > 380.0 for c in d.clubs)
        assert len(d.clubs) == sum(h.frame == d.frame for h in heads)
        assert d.occluders is not None and len(d.occluders) == 1


def test_only_frames_with_a_known_relation_are_compared(frames: list[cf.LitFrame]) -> None:
    assert len(lit_frames(shot("light", frames), "a")) == len(frames)
    assert len(lit_frames(shot("session", frames), "a")) == len(frames)
    assert lit_frames(shot("assumed", frames), "a") == []
    record = shot("session", frames)
    record.cameras["a"].stream.lit_without_flash = 1
    assert lit_frames(record, "a") == [] and len(lit_frames(record, "b")) == len(frames)
    record = shot("light", frames)
    record.cameras["a"].frames[1].light = False
    assert [f.frame for f in lit_frames(record, "a")] == [0, 2, 3, 4]
    found = cf.record_club_heads(shot("assumed", frames), None, {"a": RADIUS}, WIDTH_US)
    assert found == {"a": (), "b": ()}
