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
from stream_split import split_record

from flopshot.analysis import analyse_record, record_input
from flopshot.analysis import frames as fr
from flopshot.analysis.associate import _same_ball_range, associate
from flopshot.analysis.detect import ClassicDetector
from flopshot.analysis.quality import FLAG_NAMES, NOT_EXPOSED_FLAG
from flopshot.analysis.result import to_json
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


CASES: dict[str, tuple[list[tuple[int, ...]], list[tuple[int, ...]]]] = {
    "4+4": (cut(4, 4), cut(4, 4)),
    "1+7": (cut(1, 7), cut(1, 7)),
    "2+6": (cut(2, 6), cut(2, 6)),
    "3+4+1": (cut(3, 4, 1), cut(3, 4, 1)),
    "different": (cut(1, 7), cut(5, 3)),
    "missing-a": (cut(4, 4, lost=(3,)), cut(3, 4, 1)),
    "missing-b": (cut(3, 4, 1), cut(4, 4, lost=(4,))),
    "missing-both": (cut(4, 4, lost=(4,)), cut(3, 5, lost=(4,))),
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
    _, _, result, _ = run(shot, cut(1, 7), cut(1, 7))
    assert len(result.at_rest["a"].obs.other_frames) == 1
    assert result.flashes_at_rest_range == (2, 2) and result.flashes_at_rest_independent
    _, _, old, _ = run(shot, cut(1, 7), cut(1, 7), lists=False)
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
) -> tuple[Any, dict[str, Any], Any, Any]:
    (job,) = jobs(
        sets=[name], profiles=["study"], distances=[distance], size="full", count=index + 1
    )
    session = read_session(write_job(job, root).folder)
    ref = session.records[index]
    record = read_shot(ref.path, load_images=True)
    inp = record_input(session, ref.path, record, SyntheticCalibrationProvider())
    detector = Cached()
    truth = json.loads((ref.path / "truth.json").read_text("utf-8"))
    return inp, truth, detector, analyse_record(inp, detector)


@pytest.fixture(scope="module")
def shot(tmp_path_factory: pytest.TempPathFactory) -> Any:
    """An iron shot at 0.7 m, its truth, a detector and the result of one frame."""
    return _shot(tmp_path_factory.mktemp("gap"), 0.7, 0)


@pytest.fixture(scope="module")
def reviewed(tmp_path_factory: pytest.TempPathFactory) -> Any:
    """The shot of finding 5 of the review of pull request #517."""
    return _shot(tmp_path_factory.mktemp("review"), 0.5, 1)


RANK = {"none": 0, "estimated": 1, "measured": 2}


def check(data: Any, a: Any, b: Any) -> Any:
    """The divided shot against the shot with one frame."""
    inp, truth, detector, one = data
    record = split_record(inp.record, truth, {"a": a, "b": b})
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
        assert RANK[after.status] >= RANK[before.status], key
    return res


@pytest.mark.parametrize("name", CASES)
def test_a_divided_shot_gives_the_values_of_one_frame(shot: Any, name: str) -> None:
    a, b = CASES[name]
    res = check(shot, a, b)
    lost = {c: set(range(8)) - {n for g in own for n in g} for c, own in (("a", a), ("b", b))}
    assert {c: set(v) for c, v in res.association.not_exposed.items()} == lost
    flag = next((f for f in res.quality.flags if f.name == NOT_EXPOSED_FLAG), None)
    assert res.quality.examined == (*FLAG_NAMES, NOT_EXPOSED_FLAG)
    if not (lost["a"] or lost["b"]):
        assert flag is None
        return
    assert flag is not None and flag.value == len(lost["a"]) + len(lost["b"])
    for cam in ("a", "b"):
        assert ("No frame has ball flash" in res.camera_text[cam]) == bool(lost[cam])


@pytest.mark.parametrize("a", [cut(4, 4), cut(4, 4, lost=(3,))], ids=["all", "flash-3-missing"])
def test_the_shot_of_the_review(reviewed: Any, a: Any) -> None:
    check(reviewed, a, cut(3, 4, 1))


def test_a_saturated_ball_at_rest_alone_in_a_frame(tmp_path: Path) -> None:
    """One flash saturates the ball at rest of this shot, and not the moving images. The frame
    with flash 0 alone tells the light of one flash: in the next frame, one more is at rest."""
    data = _shot(tmp_path, 0.5, 0, "full-driver")
    res = check(data, cut(1, 7), cut(1, 7))
    assert res.association.at_rest["a"].obs.saturated_fraction > 0.5
    assert res.association.flashes_at_rest_range == (2, 2) and not res.association.ambiguous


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
    _, _, result, _ = run(SHOT, cut(1, 7), cut(1, 7))
    rest = result.at_rest["a"].obs
    level = 100.0 if saturated == 0.0 else 230.0
    before = replace(rest, brightness=level, saturated_fraction=0.7 if saturated else 0.0)
    after = replace(rest, brightness=now, saturated_fraction=saturated)
    lo, hi = _same_ball_range(after, before, 1)
    assert int(np.ceil(lo)) == want[0]
    assert (None if hi == np.inf else int(np.floor(hi))) == want[1]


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
    inp, truth, detector, _ = shot
    groups = {"a": cut(4, 4), "b": cut(3, 4, 1)}
    record = split_record(inp.record, truth, groups)
    for cam in record.cameras.values():
        cam.stream.delay_source = source
    assert fr.image_flashes(record, "a") is None
    res = analyse_record(replace(inp, record=record), detector)
    assert res.association.not_exposed == {} and res.quality.examined == FLAG_NAMES
    # One camera with a confirmed relation: its lists only.
    record.cameras["b"].stream.delay_source = "light"
    mixed = analyse_record(replace(inp, record=record), detector)
    assert mixed.association.not_exposed == {"b": ()}
    for im in mixed.association.moving["b"]:
        assert im.flash in groups["b"][im.obs.real_frame - 3]


def test_one_frame_has_no_lists(shot: Any) -> None:
    inp, _, _, one = shot
    assert fr.image_flashes(inp.record, "a") is None
    assert one.association.not_exposed == {} and one.quality.examined == FLAG_NAMES
    assert not any("No frame has" in t for t in one.camera_text.values())
    for cam in ("a", "b"):
        assert all(im.obs.other_frames == () for im in one.association.moving[cam])
