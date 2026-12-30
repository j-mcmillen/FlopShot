"""The associate step with the flash list of each frame of a stream window (issue #515,
vision-design.md sections 6.3 and 8.2): an image gets only a flash number of its own frame, and a
flash that a camera did not expose has no image in that camera."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import associate_rig as rig
import numpy as np
import pytest
from stream_split import FlashPictures, split_record

from flopshot.analysis import analyse_record, record_input
from flopshot.analysis import frames as fr
from flopshot.analysis.associate import (
    _rest_candidates,
    _rest_count_range,
    _same_ball_range,
    associate,
)
from flopshot.analysis.detect import ClassicDetector
from flopshot.analysis.quality import FLAG_NAMES, NOT_EXPOSED_FLAG, PATH_MISSES_REST
from flopshot.analysis.result import to_json
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import ClubObservation
from flopshot.storage.model import AppInfo
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.sets.build import jobs, write_job


def cut(*sizes: int, lost: tuple[int, ...] = ()) -> list[tuple[int, ...]]:
    """The flash numbers of each frame: ``sizes`` flashes in each, without the ``lost`` ones."""
    ends = np.cumsum(sizes).tolist()
    frames = [range(end - n, end) for n, end in zip(sizes, ends, strict=True)]
    groups = [tuple(j for j in f if j not in lost) for f in frames]
    return [g for g in groups if g]


#: The most flashes that fit in the exposure of the helper (7831 us) are 5.
CASES: dict[str, tuple[list[tuple[int, ...]], list[tuple[int, ...]]]] = {
    "4+4": (cut(4, 4), cut(4, 4)),
    "1+4+3": (cut(1, 4, 3), cut(1, 4, 3)),
    "2+4+2": (cut(2, 4, 2), cut(2, 4, 2)),
    "3+4+1": (cut(3, 4, 1), cut(3, 4, 1)),
    "1+5+2": (cut(1, 5, 2), cut(1, 5, 2)),
    "different": (cut(1, 4, 3), cut(5, 3)),
    "missing-a": (cut(4, 4, lost=(3,)), cut(3, 4, 1)),
    "missing-b": (cut(3, 4, 1), cut(4, 4, lost=(4,))),
    "missing-both": (cut(4, 4, lost=(4,)), cut(4, 4, lost=(4,))),
    "first-missing": (cut(4, 4, lost=(0,)), cut(3, 4, 1)),
    "first-missing-both": (cut(4, 4, lost=(0,)), cut(3, 4, 1, lost=(0,))),
    "last-missing": (cut(4, 4, lost=(7,)), cut(3, 4, 1)),
    "two-missing": (cut(3, 4, 1, lost=(3, 6)), cut(5, 3)),
}


# ---------------------------------------------------------------- perfect observations


def run(shot: rig.Shot, a: Any, b: Any, *, lists: bool = True, **kw: Any) -> tuple[Any, ...]:
    """The associate step on perfect observations. Returns the kind of the result, the wrong
    labels, the association and the flash lists."""
    t, flashes, cal, _ = rig.truth(shot)
    dets, want, own = rig.split_perfect(t, cal, {"a": a, "b": b}, **kw)
    seen = {n for g in (*a, *b) for n in g}
    sizes = {c: (cal.cameras[c].width_px, cal.cameras[c].height_px) for c in ("a", "b")}
    result = associate(
        dets,
        [f for f in flashes if f.flash in seen],
        cal,
        image_sizes=sizes,
        flash_frames=own if lists else None,
    )
    return (*rig.classify(result, dets, want), result, own)


def foreign(result: Any, lists: Any) -> list[tuple[str, int]]:
    """The images with a flash number that is not in the list of their frame."""
    return [
        (cam, im.flash)
        for cam in ("a", "b")
        for im in result.moving[cam]
        if im.flash not in lists[cam][im.obs.real_frame]
    ]


SHOT = rig.Shot("study", 0.6, 45.0, 18.0, 2.0, 900.0, 2)


@pytest.mark.parametrize("name", CASES)
def test_the_numbers_are_correct_for_each_split(name: str) -> None:
    kind, wrong, result, lists = run(SHOT, *CASES[name])
    assert (kind, wrong) == ("correct", [])
    assert foreign(result, lists) == []
    # The two first flashes of the shot are at rest. The list has no flash that is in no frame.
    assert result.flashes_at_rest == sum(f.flash < 2 for f in result.flashes)
    # Each flash after the launch that a camera exposed has its image: no number is shifted.
    for cam, own in lists.items():
        exposed = {n for group in own.values() for n in group if n >= 2}
        labels = {im.flash for im in result.moving[cam]}
        assert labels <= exposed and len(exposed - labels) <= 1


def test_an_image_never_gets_a_number_of_another_frame() -> None:
    """Shots over the range of the design, with random frames and lost flashes."""
    rng = np.random.default_rng(515)
    names = list(CASES)
    for k in range(24):
        shot = rig.draw_shot(rng, "study")
        a, b = CASES[names[k % len(names)]]
        kind, wrong, result, lists = run(shot, a, b, rng=rng, noise=0.25)
        assert foreign(result, lists) == []
        assert kind != "silent", (names[k % len(names)], shot, wrong)


@pytest.mark.parametrize(
    "shot",
    [
        rig.Shot("study", 0.6844892, 32.08970, 29.309364, -3.981925, 483.268, 2),
        rig.Shot("study", 0.6573487, 78.72842, 33.892321, -1.109116, 125.956, 2),
    ],
)
def test_the_ball_at_rest_of_two_frames_is_not_the_image_beside_it(shot: rig.Shot) -> None:
    """Flash 0 is alone in a frame. In the next frame, the image of flash 2 is beside the ball at
    rest: the object that is in the two frames is the ball at rest."""
    kind, wrong, _, _ = run(shot, cut(1, 5, 2), cut(1, 5, 2))
    assert kind != "silent" and wrong == []


def test_the_ball_at_rest_has_the_light_of_its_own_frame() -> None:
    """Flash 0 and flash 1 are at rest, in two frames: the brightness in each frame is that of
    one flash, and the count is still 2."""
    shot = replace(SHOT, first_after_us=1500.0)  # no moving image overlaps the ball at rest
    _, _, result, _ = run(shot, cut(1, 4, 3), cut(1, 4, 3))
    assert len(result.at_rest["a"].obs.other_frames) == 1
    assert result.flashes_at_rest_range == (2, 2) and result.flashes_at_rest_independent
    _, _, old, _ = run(shot, cut(1, 4, 3), cut(1, 4, 3), lists=False)
    assert old.flashes_at_rest == 1


def test_a_lost_flash_after_the_ball_at_rest_leaves_the_count_open() -> None:
    """Camera A does not have flash 2: it cannot tell if the ball was at rest then."""
    a = [(0, 1), (3, 4, 5, 6, 7)]
    kind, wrong, result, _ = run(SHOT, a, cut(4, 4))
    assert (kind, wrong) == ("correct", [])
    assert result.flashes_at_rest_range == (2, 2)  # camera B tells it
    b = [(1,), (3, 4, 5, 6, 7)]  # the ball at rest of camera B is before the gap too
    t, flashes, cal, _ = rig.truth(SHOT)
    dets, _, own = rig.split_perfect(t, cal, {"a": a, "b": b})
    sizes = {c: (cal.cameras[c].width_px, cal.cameras[c].height_px) for c in ("a", "b")}
    both = associate(dets, flashes, cal, image_sizes=sizes, flash_frames=own)
    assert both.flashes_at_rest_range == (2, 3)


def test_a_lost_flash_in_the_frame_of_the_ball_at_rest() -> None:
    """Camera A does not have flash 1, between flash 0 (at rest) and flash 2 (moving): its light
    tells one flash, and the count of the shot is 1 or 2. Camera B tells that it is 2."""
    shot = replace(SHOT, first_after_us=1500.0)
    a = cut(4, 4, lost=(1,))
    kind, wrong, result, _ = run(shot, a, cut(4, 4))
    assert (kind, wrong) == ("correct", []) and result.flashes_at_rest_range == (2, 2)
    _, _, both, _ = run(shot, a, a)  # the list of the flashes then does not have flash 1
    assert both.flashes_at_rest == 1


@pytest.mark.parametrize("name", ["4+4", "3+4+1", "different", "missing-b"])
def test_the_light_that_falls_along_the_path(name: str) -> None:
    """Issue #562: the light of the last image is one fifth of the light of the first one. The
    first moving image has more than 1.5 times the median, but it is not the ball at rest."""
    shot = replace(SHOT, first_after_us=1500.0)  # no image overlaps the ball at rest
    kind, wrong, result, lists = run(shot, *CASES[name], decline=0.115)
    assert (kind, wrong) == ("correct", [])
    for cam, own in lists.items():
        exposed = {n for group in own.values() for n in group if n >= 2}
        labels = {im.flash for im in result.moving[cam]}
        assert exposed - {7} <= labels <= exposed  # camera B does not see the image of flash 7
        assert result.at_rest[cam] is not None


def _bright(levels: list[float], lists: bool, *, merged: int | None = None) -> list[bool]:
    """``bright`` of each image: ``levels`` is their light, from the left to the right."""
    balls = [
        rig.observation("a", 200.0 + 150.0 * k, 400.0, 45.0, level, merged=k == merged)
        for k, level in enumerate(levels)
    ]
    found = _rest_candidates(balls, None, AnalysisSettings(), lists)
    # The candidates for the ball at rest are the same in the two modes.
    assert [c for c, _ in found] == [
        c for c, _ in _rest_candidates(balls, None, AnalysisSettings(), not lists)
    ]
    return [b for _, b in found]


def test_the_first_moving_image_is_not_too_bright_in_stream_mode() -> None:
    # The ball at rest with the light of 2 flashes, then 4 images with less and less light.
    levels = [48.0, 24.0, 18.0, 12.0, 5.0]
    assert _bright(levels, True) == [True, False, False, False, False]
    assert _bright([48.0, 32.0, 17.0, 10.0], True) == [True, False, False, False]
    # Without the ball at rest, the first moving image is the brightest one.
    assert _bright([22.0, 20.0, 6.0], True) == [False, False, False]
    # Trigger mode (and a camera without flash lists): the median, as before.
    assert _bright([48.0, 32.0, 17.0, 10.0], False) == [True, True, False, False]
    assert _bright([22.0, 20.0, 6.0], False) == [True, False, False]


#: The brightness of an image in the light of ``n`` flashes in stream mode: the light minus the
#: black level that the camera subtracts (vision-design.md section 8.2 step 5).
def _pixels(brightness: float, light: float = 25.0, black: float = 7.0) -> float:
    return light * brightness / rig.BRIGHTNESS - black


def _with_club_flashes(shot: rig.Shot, club: tuple[int, ...], tell: bool = True) -> tuple[Any, ...]:
    """The associate step on ``shot`` (flashes 0 and 1 at rest) if the flashes ``club`` are club
    flashes: they light the ball at rest, but they are in no list of the ball flashes."""
    t, flashes, cal, _ = rig.truth(shot)
    dets, want, own = rig.split_perfect(t, cal, {"a": cut(3, 3, 2), "b": cut(3, 3, 2)})
    label = {(d.camera, b.x, b.y): want[id(b)] for d in dets for b in d.balls}
    dets = [
        replace(d, balls=tuple(replace(b, brightness=_pixels(b.brightness)) for b in d.balls))
        for d in dets
    ]
    want = {id(b): label[d.camera, b.x, b.y] for d in dets for b in d.balls}
    times = {c: {3: tuple(flashes[k].t_us for k in club)} for c in ("a", "b")}
    result = associate(
        dets,
        [f for f in flashes if f.flash not in club],
        cal,
        flash_frames={
            c: {n: tuple(k for k in g if k not in club) for n, g in v.items()}
            for c, v in own.items()
        },
        club_flash_us=times if tell else None,
    )
    return (*rig.classify(result, dets, want), result)


@pytest.mark.parametrize("club", [(), (0,), (0, 1)])
@pytest.mark.parametrize("first_after_us", [300.0, 900.0, 1500.0])
def test_the_club_flashes_light_the_ball_at_rest_too(
    club: tuple[int, ...], first_after_us: float
) -> None:
    """Issue #562, finding 3 of the review of pull request #570. With the club flashes 0 and 1, no
    ball flash lit the ball at rest (shot 11): the launch is before the first ball flash."""
    shot = replace(SHOT, first_after_us=first_after_us)
    kind, wrong, result = _with_club_flashes(shot, club)
    assert (kind, wrong) == ("correct", [])
    assert all(result.at_rest[c] is not None for c in ("a", "b"))
    lo, hi = result.flashes_at_rest_range
    assert result.flashes_at_rest == 2 - len(club) and lo <= 2 - len(club) <= hi


def test_without_the_club_flashes_the_light_of_the_ball_at_rest_is_too_large() -> None:
    kind, wrong, _ = _with_club_flashes(replace(SHOT, first_after_us=1500.0), (0, 1), tell=False)
    assert kind != "correct" or wrong


def test_the_light_ratio_includes_the_black_level_of_the_camera() -> None:
    """A real shot: the ball at rest in 2 flashes has 47.6 grey levels, the moving image 18.5."""
    settings = AnalysisSettings()
    rest = rig.observation("a", 720.0, 530.0, 47.0, 47.6)
    first = rig.observation("a", 935.0, 480.0, 46.0, 18.5)
    lo, hi = _rest_count_range(rest, first, settings, 0.0, settings.stream_black_dn)
    assert lo <= 2.0 <= hi < 3.0
    # The ratio of the grey levels gives 3 flashes.
    lo, hi = _rest_count_range(rest, first, settings, 0.0, 0.0)
    assert lo > 2.0 and hi > 3.0


def test_the_first_moving_image_is_not_the_ball_at_rest_before_a_bounce() -> None:
    """Shot 14 of issue #562: the ball touches the mat after flash 2. The line of the later images
    passes the image of flash 2 and not the ball at rest: that one is still the ball at rest."""
    t, flashes, cal, _ = rig.truth(SHOT)
    dets, want, own = rig.split_perfect(t, cal, {"a": cut(3, 3, 2), "b": cut(3, 3, 2)})
    moved = []
    for d in dets:
        rest = next(b for b in d.balls if want[id(b)] == "rest")
        balls = [
            replace(b, x=rest.x + 0.9 * rest.r, y=rest.y + 0.2 * rest.r) if want[id(b)] == 2 else b
            for b in d.balls
        ]
        moved.append(replace(d, balls=tuple(replace(b, merged=b.image_frame == 3) for b in balls)))
    result = associate(moved, flashes, cal, flash_frames=own)
    for d in moved:
        assert result.at_rest[d.camera].obs.x == min(b.x for b in d.balls)
        assert len(result.moving[d.camera]) >= 4


def still(shot: rig.Shot, radii: float, light: float = 0.8) -> dict[str, list[Any]]:
    """A round object that does not move, ``radii`` ball radii from the ball at rest along the
    path (negative: behind it), with ``light`` of the light of a ball in a frame of 4 flashes."""
    t, _, _, _ = rig.truth(shot)
    first = next(f for f in t.flashes if not f.at_rest)
    out = {}
    for cam in ("a", "b"):
        p, m = t.at_rest_images[cam], first.images[cam]
        d = np.array([m.outline_x_px - p.outline_x_px, m.outline_y_px - p.outline_y_px])
        x, y = (p.outline_x_px, p.outline_y_px) + d / np.hypot(*d) * radii * p.outline_r_px
        out[cam] = [rig.observation(cam, x, y, 0.97 * p.outline_r_px, 4 * light * rig.BRIGHTNESS)]
    return out


@pytest.mark.parametrize("name", ["4+4", "2+4+2", "3+4+1", "1+5+2", "different"])
@pytest.mark.parametrize("radii", [-4.0, -3.0, -2.0, -1.0, 0.0, 1.5, 3.0, 4.5, 6.0])
def test_an_object_that_stays_after_the_launch(name: str, radii: float) -> None:
    """Finding 1 of the review of pull request #519. At 0 radii: the object is at the place of the
    ball, in the frames after the launch. The numbers of the images stay correct, with a result.
    There the flag is possible: the ball can also be at rest in a later frame. An object that
    overlaps the ball (1.5 radii) can be taken as the ball at rest, with the flag."""
    kind, wrong, result, _ = run(
        SHOT, *CASES[name], extra=still(SHOT, radii), extra_after=radii == 0.0
    )
    assert kind == "correct" or (kind == "flagged" and radii in (0.0, 1.5))
    assert wrong == [] or radii == 1.5
    assert [w for w in wrong if not w.endswith("->rest")] == []
    assert all(len(result.moving[cam]) >= 4 for cam in ("a", "b"))


def test_an_object_in_front_of_the_ball_is_not_the_ball_at_rest() -> None:
    """The two frames of each camera show an object 7 radii in front of the ball. The first image
    in the second frame is after it, thus the object can be the ball at rest of the line. The
    ball is then an image behind it without an explanation: the score of the line decides."""
    groups = [(0, 1), (3, 4, 5, 6)]
    lost = {"a": {3, 6}, "b": {3}}
    kind, wrong, result, _ = run(SHOT, groups, groups, extra=still(SHOT, 7.0, 0.3), drop=lost)
    assert (kind, wrong) == ("correct", [])
    assert result.flashes_at_rest_range[0] == 2


@pytest.mark.parametrize(("low", "high"), [(-4.0, -1.0), (1.0, 6.0), (0.0, 0.0)])
def test_shots_with_an_object_that_stays(low: float, high: float) -> None:
    """Shots over the range of the design: always numbers, and no wrong one without the flag."""
    rng = np.random.default_rng(519)
    names = list(CASES)
    for k in range(16):
        shot = replace(rig.draw_shot(rng, "study"), first_after_us=float(rng.uniform(150, 1650)))
        extra = still(shot, rng.uniform(low, high), rng.uniform(0.5, 1.0))
        a, b = CASES[names[k % len(names)]]
        kind, wrong, _, _ = run(
            shot, a, b, rng=rng, noise=0.25, extra=extra, extra_after=low == high
        )
        assert kind in ("correct", "flagged"), (names[k % len(names)], shot, wrong)


def test_a_missed_last_image_in_the_two_cameras() -> None:
    """The present limit (issue #494): the detector misses the last image of the two cameras. The
    numbers can then be one too high inside the frames, also without the flag. An image never
    gets a number of another frame, and all the numbers move together."""
    kind, wrong, result, lists = run(SHOT, *CASES["4+4"], drop={"a": {7}, "b": {7}})
    assert foreign(result, lists) == []
    assert (kind, wrong) == ("correct", [])  # the ball at rest is in the frame before
    shot = rig.Shot("study", 0.5588633, 31.095678, 28.702348, -3.062759, 445.172, 2)
    a, b = [(0, 1), (3, 4, 5, 6)], [(0, 1), (4, 5, 6)]
    kind, wrong, result, lists = run(shot, a, b, drop={"a": {6}, "b": {6}})
    assert foreign(result, lists) == []
    shifts = {int(w.split("->")[1]) - int(w[2:].split("->")[0]) for w in wrong}
    assert kind == "silent" and shifts == {1}


def test_the_club_images_get_the_flashes_of_their_frame() -> None:
    t, flashes, cal, _ = rig.truth(SHOT)
    dets, _, own = rig.split_perfect(t, cal, {"a": cut(4, 4), "b": cut(4, 4)})
    fields = {f: 0.0 for f in ClubObservation.__dataclass_fields__}
    clubs = tuple(
        ClubObservation(
            **{
                **fields,
                "camera": "a",
                "frame": 0,
                "x": x,
                "y": 700.0,
                "box_x_min": x - 5.0,
                "box_x_max": x + 5.0,
                "box_y_min": 690.0,
                "box_y_max": 710.0,
                "confidence": 0.9,
                "image_frame": 3,
            }
        )
        for x in (20.0, 60.0)
    )
    dets = [replace(d, clubs=clubs) if d.camera == "a" else d for d in dets]
    result = associate(dets, flashes, cal, flash_frames=own)
    assert [c.flash for c in result.club["a"]] == [2, 3]  # not 6 and 7


# ---------------------------------------------------------------- rendered shots


class Cached(ClassicDetector):
    """The detector, one time for each picture: the cases have many equal pictures."""

    def __init__(self) -> None:
        super().__init__()
        self.found: dict[Any, Any] = {}

    def detect(self, image: Any, ctx: Any) -> Any:
        key = (ctx.camera, ctx.flash_count, image.tobytes())
        if key not in self.found:
            self.found[key] = super().detect(image, ctx)
        found = self.found[key]
        return replace(
            found,
            frame=ctx.frame,
            balls=tuple(replace(b, frame=ctx.frame) for b in found.balls),
            clubs=tuple(replace(c, frame=ctx.frame) for c in found.clubs),
            occluders=None
            if found.occluders is None
            else tuple(replace(c, frame=ctx.frame) for c in found.occluders),
        )


def _shot(
    root: Path, distance: float, index: int, name: str = "full-irons"
) -> tuple[Any, dict[str, Any], Any, Any, FlashPictures]:
    """The input, the truth, a detector, the result of one frame and the light of each flash."""
    (job,) = jobs(
        sets=[name], profiles=["study"], distances=[distance], size="full", count=index + 1
    )
    session = read_session(write_job(job, root).folder)
    ref = session.records[index]
    record = read_shot(ref.path, load_images=True)
    inp = record_input(session, ref.path, record, SyntheticCalibrationProvider())
    detector = Cached()
    truth = json.loads((ref.path / "truth.json").read_text("utf-8"))
    pictures = FlashPictures(job.spec(), index)
    return inp, truth, detector, analyse_record(inp, detector), pictures


@pytest.fixture(scope="module")
def shot(tmp_path_factory: pytest.TempPathFactory) -> Any:
    """An iron shot at 0.7 m, its truth, a detector and the result of one frame."""
    return _shot(tmp_path_factory.mktemp("gap"), 0.7, 0)


@pytest.fixture(scope="module")
def reviewed(tmp_path_factory: pytest.TempPathFactory) -> Any:
    """The shot of finding 5 of the review of pull request #517."""
    return _shot(tmp_path_factory.mktemp("review"), 0.5, 1)


RANK = {"none": 0, "estimated": 1, "measured": 2}


def check(data: Any, a: Any, b: Any, same_status: bool = True) -> Any:
    """The divided shot against the shot with one frame. Each frame has only its own flashes."""
    inp, truth, detector, one, pictures = data
    record = split_record(inp.record, truth, {"a": a, "b": b}, pictures=pictures)
    res = analyse_record(replace(inp, record=record), detector)
    lists = {c: fr.image_flashes(record, c) for c in ("a", "b")}
    assert foreign(res.association, lists) == []
    for cam in ("a", "b"):
        places = {f["flash"]: f["cameras"][cam] for f in truth["flashes"]}
        for im in res.association.moving[cam]:
            c = places[im.flash]
            assert np.hypot(c["x"] - im.obs.x, c["y"] - im.obs.y) < 0.2 * c["r"]
    for key, limit in (("ball_speed_mps", 0.3), ("vla_deg", 0.3), ("hla_deg", 0.5)):
        before, after = one.quality.values[key], res.quality.values[key]
        assert abs(after.value - before.value) < limit, key
        assert RANK[after.status] >= (RANK[before.status] if same_status else 1), key
    return res


def test_the_light_of_the_frames_is_the_light_of_the_shot(shot: Any) -> None:
    """The light of a frame is a sum of flashes: the frames together have the light of the shot."""
    pictures = shot[-1]
    for cam in ("a", "b"):
        parts = np.sum(pictures.light[cam], axis=0, dtype=np.float64)
        assert np.abs(parts - pictures.electrons(cam, range(8))).max() < 0.003
    with pytest.raises(ValueError, match="do not fit"):
        split_record(shot[0].record, shot[1], {"a": cut(2, 6)}, pictures=pictures)


@pytest.mark.parametrize("name", CASES)
def test_a_divided_shot_gives_the_values_of_one_frame(shot: Any, name: str) -> None:
    a, b = CASES[name]
    res = check(shot, a, b)
    lost = {c: set(range(8)) - {n for g in own for n in g} for c, own in (("a", a), ("b", b))}
    assert {c: set(v) for c, v in res.association.not_exposed.items()} == lost
    flag = next((f for f in res.quality.flags if f.name == NOT_EXPOSED_FLAG), None)
    # The ball at rest is on the path (issue #562). A record with one frame does not examine it.
    assert res.fit.checks.path_misses_rest is False
    assert shot[3].fit.checks.path_misses_rest is None and shot[3].quality.examined == FLAG_NAMES
    assert res.quality.examined == (*FLAG_NAMES, PATH_MISSES_REST, NOT_EXPOSED_FLAG)
    if not (lost["a"] or lost["b"]):
        assert flag is None
        return
    assert flag is not None and flag.value == len(lost["a"]) + len(lost["b"])
    for cam in ("a", "b"):
        assert ("No frame has ball flash" in res.camera_text[cam]) == bool(lost[cam])


@pytest.mark.parametrize("a", [cut(4, 4), cut(4, 4, lost=(3,))], ids=["all", "flash-3-missing"])
def test_the_shot_of_the_review(reviewed: Any, a: Any) -> None:
    check(reviewed, a, cut(3, 4, 1))


@pytest.fixture(scope="module")
def driver(tmp_path_factory: pytest.TempPathFactory) -> Any:
    """A driver shot at 0.5 m."""
    return _shot(tmp_path_factory.mktemp("driver"), 0.5, 0, "full-driver")


def test_a_ball_at_rest_alone_in_a_frame(driver: Any) -> None:
    """The frame with flash 0 alone tells the light of one flash: in the next frame, the ball at
    rest has the same light, thus one more flash is at rest."""
    res = check(driver, cut(1, 4, 3), cut(1, 4, 3))
    rest = res.association.at_rest["a"].obs
    (other,) = rest.other_frames
    assert other.brightness == pytest.approx(rest.brightness, rel=0.1)
    assert res.association.flashes_at_rest_range == (2, 2) and not res.association.ambiguous


def test_two_positions_with_the_flash_lists_give_a_ball_speed(driver: Any) -> None:
    """Issue #562: the cameras exposed only the flashes 0 to 3, and the ball moves at 2 and 3. The
    2 images are in one frame of 2 flashes, thus the time between them is certain."""
    inp, truth, detector, _, pictures = driver
    groups = [(0, 1), (2, 3)]
    record = split_record(inp.record, truth, {"a": groups, "b": groups}, pictures=pictures)
    res = analyse_record(replace(inp, record=record), detector)
    checks = res.fit.checks
    assert res.fit.n_positions == 2 and "flash_lists" in checks.spacing_evidence
    assert checks.spacing_ambiguous is False and "spacing" not in res.ambiguous_reasons


@pytest.mark.parametrize("radii", [-2.0, 0.0])
def test_a_rendered_object_that_stays_after_the_launch(driver: Any, radii: float) -> None:
    """Finding 1 of the review of pull request #519: before the correction, no ball was found."""
    data = (*driver[:-1], driver[-1].with_object(radii))
    res = check(data, cut(3, 4, 1), cut(3, 4, 1), same_status=radii != 0.0)
    assert res.association.flashes_at_rest_range == (2, 2)
    assert all(len(res.association.moving[cam]) >= 3 for cam in ("a", "b"))


@pytest.mark.parametrize(
    ("now", "saturated", "want"),
    [
        (100.0, 0.0, (1, 1)),
        (200.0, 0.0, (2, 2)),
        (230.0, 0.7, (1, 1)),  # the same light
        (252.0, 0.95, (2, None)),  # more light: the count has no upper limit
    ],
)
def test_the_light_of_the_same_ball_in_two_frames(now: float, saturated: float, want: Any) -> None:
    _, _, result, _ = run(SHOT, cut(1, 4, 3), cut(1, 4, 3))
    rest = result.at_rest["a"].obs
    level = 100.0 if saturated == 0.0 else 230.0
    before = replace(rest, brightness=level, saturated_fraction=0.7 if saturated else 0.0)
    after = replace(rest, brightness=now, saturated_fraction=saturated)
    lo, hi = _same_ball_range(after, before, 1)
    assert int(np.ceil(lo)) == want[0]
    assert (None if hi == np.inf else int(np.floor(hi))) == want[1]


@pytest.mark.parametrize("image", ["missing", "small", "dark"])
def test_a_frame_that_is_not_usable(shot: Any, image: str) -> None:
    """Its flashes give no image: they are in the flag and in the text of the camera."""
    inp, truth, detector, one, pictures = shot
    groups = {"a": cut(3, 4, 1), "b": cut(4, 4, lost=(3,))}
    record = split_record(inp.record, truth, groups, pictures=pictures)
    frame = record.cameras["a"].frames[5]
    assert [f.flash for f in frame.ball_flashes] == [7]
    if image == "missing":
        frame.status, frame.image = "missing", None
    else:
        frame.image = np.full((8, 8) if image == "small" else frame.image.shape, 2, np.uint8)
    res = analyse_record(replace(inp, record=record), detector)
    assert res.association.not_exposed == {"a": (7,), "b": (3,)}
    assert "No usable frame has ball flash 7." in res.camera_text["a"]
    assert "No frame has ball flash 3." in res.camera_text["b"]
    (flag,) = [f for f in res.quality.flags if f.name == NOT_EXPOSED_FLAG]
    assert flag.value == 2 and "camera A: 7; camera B: 3" in flag.text
    speed = [r.quality.values["ball_speed_mps"].value for r in (one, res)]
    assert speed[1] == pytest.approx(speed[0], abs=0.3)


def test_a_flash_of_one_camera_gives_a_position_of_one_camera(shot: Any) -> None:
    res = check(shot, cut(4, 4, lost=(4,)), cut(3, 4, 1))
    assert all(p.flash != 4 for p in res.positions.moving)
    (single,) = [p for p in res.positions.unused if p.flash == 4]
    assert single.method == "radius" and set(single.images) == {"b"}


def test_the_result_file_tells_the_lost_flash(shot: Any) -> None:
    res = check(shot, cut(4, 4, lost=(4,)), cut(3, 4, 1))
    obj = to_json(
        res,
        1,
        "replay",
        record_number=1,
        session_id="s",
        created_utc="2026-12-27T00:00:00.000000Z",
        app=AppInfo("0.1.0", None),
    )
    (flag,) = [f for f in obj["quality"]["flags"] if f["name"] == NOT_EXPOSED_FLAG]
    assert flag["value"] == 1 and "camera A: 4" in flag["text"]
    assert flag["keys"] == ["ball_speed_mps", "vla_deg", "hla_deg"]
    assert "No frame has ball flash 4." in obj["cameras"]["a"]["text"]


@pytest.mark.parametrize("source", ["session", "assumed"])
def test_a_relation_that_is_not_confirmed_uses_no_lists(shot: Any, source: str) -> None:
    """The lists are a guess: the step works as if one exposure had all the flashes."""
    inp, truth, detector, _, pictures = shot
    groups = {"a": cut(4, 4), "b": cut(3, 4, 1)}
    record = split_record(inp.record, truth, groups, pictures=pictures)
    for cam in record.cameras.values():
        cam.stream.delay_source = source
    assert fr.image_flashes(record, "a") is None
    res = analyse_record(replace(inp, record=record), detector)
    assert res.association.not_exposed == {}
    assert res.quality.examined == (*FLAG_NAMES, PATH_MISSES_REST)
    # One camera with a confirmed relation: its lists only.
    record.cameras["b"].stream.delay_source = "light"
    mixed = analyse_record(replace(inp, record=record), detector)
    assert mixed.association.not_exposed == {"b": ()}
    for im in mixed.association.moving["b"]:
        assert im.flash in groups["b"][im.obs.real_frame - 3]


def test_one_frame_has_no_lists(shot: Any) -> None:
    inp, _, _, one, _ = shot
    assert fr.image_flashes(inp.record, "a") is None
    assert one.association.not_exposed == {} and one.quality.examined == FLAG_NAMES
    assert not any("No frame has" in t for t in one.camera_text.values())
    for cam in ("a", "b"):
        assert all(im.obs.other_frames == () for im in one.association.moving[cam])
