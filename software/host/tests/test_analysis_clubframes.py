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
from flopshot.analysis.club import WARNING_TEXT, club, club_part_notes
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
    ClubImage,
    ClubObservation,
    ClubResult,
    Flash,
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
    assert sum("face" in h.parts for h in heads) >= 6
    # One flash in the frame: the flash is certain.
    alone = [h for h in heads if h.frame in (1, 2)]
    assert [h.confidence for h in alone] == [cf.CONFIDENCE_SEEN] * 2
    assert all(h.flash_certain for h in alone)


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
    assert cf.find_club_heads("a", window, RADIUS) == ()  # the large discs of the ball images
    assert cf.find_club_heads("a", window, RADIUS, balls) == ()
    # All the ball images known: the heads in front of a ball image stay.
    found = cf.find_club_heads("a", scene(), RADIUS, balls)
    assert check(found, WINDOW) >= len(in_view(WINDOW)) - 1


def test_a_track_on_the_ball_images_of_the_detector_is_not_a_club() -> None:
    marks = [[cf._glint(np.arange(20) + 100 * k, np.arange(20))] for k in range(4)]
    flashes = [(k, 1.75 * k) for k in range(4)]
    for on_ball, count in ((False, 4), (True, 0)):
        found = cf._club_track(marks, [[on_ball]] * 4, flashes, RADIUS, WIDTH)
        assert len(found) == count


@pytest.mark.parametrize("dark_edge", [0.0, 0.5])
def test_a_ball_with_no_marks_is_not_a_club(dark_edge: float) -> None:
    """Issue #514, review S2: the images of a smooth ball overlap by a small part, and the narrow
    bright overlap moves as a face. No club, no ball circle of a detector."""
    for step in np.arange(1.5, 1.96, 0.05):  # the way of the ball in 1.75 ms, in radii
        window = scene(club=False, ball_speed=step * RADIUS / 1.75, dark_edge=dark_edge)
        assert cf.find_club_heads("a", window, RADIUS) == (), step


def right_or_signed(heads: Sequence[cf.ClubHead]) -> None:
    """Each head has the place of its flash, or the sign that its flash is not certain."""
    for h in heads:
        x, y = face(h.flash.t_us)
        assert math.hypot(h.x - x, h.y - y) < 0.35 * RADIUS or not h.flash_certain, h
        assert h.flash_certain or h.confidence <= cf.CONFIDENCE_SHIFT


@pytest.mark.parametrize(("step", "dark_edge"), [(1.7, 0.5), (1.8, 0.0)])
def test_a_club_behind_a_ball_with_no_marks_stays(step: float, dark_edge: float) -> None:
    window = scene(ball_speed=step * RADIUS / 1.75, dark_edge=dark_edge)
    found = cf.find_club_heads("a", window, RADIUS)
    assert len(found) >= len(in_view(WINDOW)) - 2
    right_or_signed(found)


@pytest.mark.parametrize("missing", in_view(WINDOW), ids=lambda f: f"{f.kind}{f.number}")
def test_a_missing_glint_gives_correct_flashes_or_the_sign(missing: cf.HeadFlash) -> None:
    found = cf.find_club_heads("a", scene(no_face=(missing,)), RADIUS)
    assert len(found) >= 7
    right_or_signed(found)


def test_a_run_that_can_move_by_one_flash_has_the_sign() -> None:
    """Five flashes in one frame and four images: the first or the last flash has no image."""
    flashes = [(0, 1.75 * k) for k in range(5)]
    images = {k: cf._glint(np.arange(20) + 300 + 80 * k, np.arange(20)) for k in range(5)}
    first = {k: images[k] for k in range(4)}
    assert cf._uncertain(first, flashes, RADIUS, WIDTH) == {0, 1, 2, 3}
    assert cf._uncertain(images, flashes, RADIUS, WIDTH) == set()
    # Too few images for a score.
    assert cf._uncertain({k: images[k] for k in (0, 1)}, flashes, RADIUS, WIDTH) == {0, 1}
    # One flash in each frame: the frame tells the flash.
    assert (
        cf._uncertain(first, [(k, t) for k, (_, t) in enumerate(flashes)], RADIUS, WIDTH) == set()
    )


def test_heads_do_not_go_backward(heads: tuple[cf.ClubHead, ...]) -> None:
    assert cf._forward(heads) == list(heads) and cf._forward(()) == []
    back = replace(heads[3], x=heads[1].x - 5.0)
    assert cf._forward([*heads[:3], back, *heads[4:]]) == [*heads[:3], *heads[4:]]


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


def club_result(
    heads: Sequence[cf.ClubHead],
    known: bool = True,
    images: Sequence[ClubImage] | None = None,
    flashes: Sequence[Flash] = (),
) -> ClubResult:
    """The club step with the ball at rest at its place, without a calibration and a launch.
    ``known`` False: camera A has no stream window (camera B has one, without a club), and
    ``images`` are its club images."""
    association = Association(
        flashes=tuple(flashes),
        at_rest={"a": rest_image(), "b": None},
        flashes_at_rest=len(flashes) or None,
        moving={"a": (), "b": ()},
        pairs=(),
        club={"a": cf.club_images(heads, 0) if images is None else tuple(images), "b": ()},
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
        heads={"a": heads} if known else {"b": ()},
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


def at(flash: cf.HeadFlash, **parts: tuple[float, float]) -> cf.ClubHead:
    x, y = next(iter(parts.values()))
    return cf.ClubHead(
        "a", 0, flash, x, y, (x - 20, y - 20, x + 20, y + 20), cf.CONFIDENCE_SEEN, parts
    )


def test_the_uncertainty_of_one_camera_has_the_aim_and_the_depth_of_the_part() -> None:
    """Review S1. The bench cameras are turned by 11.4 degrees: 8 % to 22 % of the speed."""
    for part in ("face", "heel"):
        heads = [at(club_flash(n), **{part: face(club_flash(n).t_us)}) for n in (1, 2, 3)]
        result = club_result(heads)
        assert result.part == part and result.warnings == ()
        assert f"on the {part} of the club" in result.text
        assert result.club_speed_mps is not None and result.club_speed_sigma_mps is not None
        assert 0.15 < result.club_speed_sigma_mps / result.club_speed_mps < 0.35


def test_a_change_of_the_part_and_two_speeds_have_a_sign() -> None:
    """Review S1, hit 3 of camera B: the glint of the face is missing in the last images."""
    flashes = [club_flash(n) for n in range(4)]
    faces = [face(f.t_us) for f in flashes]
    slow = [(x * 0.7 + 60.0, y) for x, y in faces]
    both = [at(f, heel=h, face=p) for f, h, p in zip(flashes, slow, faces, strict=True)]
    fast = club_result([at(f, face=p) for f, p in zip(flashes, faces, strict=True)])
    result = club_result([*both[1:3], at(flashes[3], heel=slow[3])])
    assert result.part == "heel" and "parts_disagree" in result.warnings
    assert result.club_speed_mps is not None and result.club_speed_sigma_mps is not None
    assert fast.club_speed_mps is not None
    assert abs(fast.club_speed_mps - result.club_speed_mps) <= result.club_speed_sigma_mps
    # The last image before the impact shows only the face: one point, no second speed.
    heels = [at(f, heel=h) for f, h in zip(flashes[:3], slow[:3], strict=True)]
    changed = club_result([*heels, at(flashes[3], face=faces[3])])
    assert changed.part == "heel" and changed.warnings == ("part_changed",)
    note = club_part_notes({"a": "x"}, changed)["a"]
    assert note.startswith("x; club: speed from the heel, uncertainty ")
    assert WARNING_TEXT["part_changed"] in note


def test_flashes_that_are_not_certain_have_a_sign_in_the_club_result() -> None:
    heads = [at(club_flash(n), face=face(club_flash(n).t_us)) for n in (1, 2, 3)]
    result = club_result([replace(h, flash_certain=False) for h in heads])
    assert result.club_speed_mps is not None and result.warnings == ("flash_shift",)


def test_the_warnings_of_all_the_positions_do_not_change_the_speed() -> None:
    """Issue #689: the speed has the last points, the curve of the attack angle has all of them."""
    flashes = [club_flash(n) for n in range(5)]
    (x0, y0), (x1, y1) = face(club_flash(1).t_us), face(club_flash(3).t_us)
    faces = [(x0 + n / 4 * (x1 - x0), y0 + n / 4 * (y1 - y0)) for n in range(5)]
    good = [at(f, face=p) for f, p in zip(flashes, faces, strict=True)]
    plain = club_result(good)
    assert len(plain.positions) == 5
    assert plain.warnings == plain.positions_warnings == ()
    first = club_result([replace(good[0], flash_certain=False), *good[1:]])
    assert first.warnings == () and first.positions_warnings == ("flash_shift",)
    assert first.club_speed_mps == plain.club_speed_mps and first.text == plain.text
    other = club_result([good[0], at(flashes[1], heel=faces[1]), *good[2:]])
    assert other.warnings == () and other.positions_warnings == ("part_changed",)
    last = club_result([*good[:-1], replace(good[-1], flash_certain=False)])
    assert last.warnings == last.positions_warnings == ("flash_shift",)


def test_a_camera_without_a_stream_window_keeps_its_club_images() -> None:
    """Camera B has a stream window without a club, camera A one frame for its trigger."""
    flashes = [
        Flash(0, n, int(club_flash(n).t_us) - 10, club_flash(n).t_us, WIDTH_US) for n in range(4)
    ]
    heads = [at(club_flash(n), face=face(club_flash(n).t_us)) for n in range(4)]
    images = [ClubImage(h.observation(0), None, None) for h in heads]
    result = club_result((), known=False, images=images, flashes=flashes)
    assert result.reason is None and result.camera == "a" and result.part is None
    assert result.club_speed_mps is not None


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
    # A light that disagrees with the flash lists, or that was not compared with them.
    for source in ("light", "session"):
        for lit, dark in ((1, 0), (0, 1), (None, None)):
            record = shot(source, frames)
            stream = record.cameras["a"].stream
            assert stream is not None
            stream.lit_without_flash, stream.flash_without_light = lit, dark
            assert lit_frames(record, "a") == [] and len(lit_frames(record, "b")) == len(frames)
            found = cf.record_club_heads(record, None, {"a": RADIUS, "b": RADIUS}, WIDTH_US)
            assert found["a"] == () and found["b"]
    assert lit_frames(shot("assumed", frames), "a") == []
    record = shot("light", frames)
    record.cameras["a"].frames[1].light = False
    assert [f.frame for f in lit_frames(record, "a")] == [0, 2, 3, 4]
    found = cf.record_club_heads(shot("assumed", frames), None, {"a": RADIUS}, WIDTH_US)
    assert found == {"a": (), "b": ()}
