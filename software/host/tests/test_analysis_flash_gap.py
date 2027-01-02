"""The analysis with the flash list of each frame of a stream window (issue #515,
vision-design.md sections 6.3 and 8.2): an image gets only a flash number of its own frame, and a
flash that a camera did not expose has no image in that camera."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from stream_split import FlashPictures, split_record

from flopshot.analysis import analyse_record, pipeline, record_input
from flopshot.analysis import frames as fr
from flopshot.analysis.detect import ClassicDetector
from flopshot.analysis.quality import (
    BALL_BOUNCED,
    FLAG_NAMES,
    IMAGES_DISAGREE,
    LEFT_PICTURE_FLAG,
    NOT_EXPOSED_FLAG,
    number_list,
)
from flopshot.analysis.result import to_json
from flopshot.analysis.types import Flash
from flopshot.storage.model import AppInfo
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.sets.build import jobs, write_job

#: The flags of a result with a path of a stream window without a lost flash.
PATH_FLAGS = (*FLAG_NAMES, BALL_BOUNCED, IMAGES_DISAGREE, LEFT_PICTURE_FLAG)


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


def foreign(result: Any, lists: Any) -> list[tuple[str, int]]:
    """The images with a flash number that is not in the list of their frame."""
    return [
        (cam, im.flash)
        for cam in ("a", "b")
        for im in result.moving[cam]
        if im.flash not in lists[cam][im.obs.real_frame]
    ]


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
    assert res.fit.model == "straight" and shot[3].quality.examined == PATH_FLAGS
    assert res.quality.examined == (
        *FLAG_NAMES,
        NOT_EXPOSED_FLAG,
        BALL_BOUNCED,
        IMAGES_DISAGREE,
        LEFT_PICTURE_FLAG,
    )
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


def test_two_positions_with_the_flash_lists_give_a_ball_speed(driver: Any) -> None:
    """Issue #562: the cameras exposed only the flashes 0 to 3, and the ball moves at 2 and 3. The
    2 images are in one frame of 2 flashes, thus the time between them is certain."""
    inp, truth, detector, _, pictures = driver
    groups = [(0, 1), (2, 3)]
    record = split_record(inp.record, truth, {"a": groups, "b": groups}, pictures=pictures)
    res = analyse_record(replace(inp, record=record), detector)
    value = res.quality.values["ball_speed_mps"]
    assert res.fit.n_positions == 2 and value.status != "none"
    assert value.value == pytest.approx(truth["shot"]["ball_speed_mps"], rel=0.01)


@pytest.mark.parametrize("radii", [-2.0, 0.0])
def test_a_rendered_object_that_stays_after_the_launch(driver: Any, radii: float) -> None:
    """Finding 1 of the review of pull request #519: before the correction, no ball was found."""
    data = (*driver[:-1], driver[-1].with_object(radii))
    res = check(data, cut(3, 4, 1), cut(3, 4, 1), same_status=radii != 0.0)
    if radii == 0.0:
        assert res.association.flashes_at_rest == 2
    # KNOWN LIMIT of the flight fit (issue #627): the object 2 radii behind the ball is taken as
    # the ball at rest. The values are correct (``check``), but the launch time is 0.8 ms early.
    assert all(len(res.association.moving[cam]) >= 3 for cam in ("a", "b"))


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
    (place,) = [p for p in res.positions.moving if p.flash == 4]
    assert place.method == "radius" and set(place.images) == {"b"}
    assert res.fit.method == "stereo"
    assert 4 in [im.flash for im in res.association.moving["b"]]
    assert 4 not in [im.flash for im in res.association.moving["a"]]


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
    assert res.quality.examined == PATH_FLAGS
    # One camera with a confirmed relation: its lists only.
    record.cameras["b"].stream.delay_source = "light"
    mixed = analyse_record(replace(inp, record=record), detector)
    assert mixed.association.not_exposed == {"b": ()}
    for im in mixed.association.moving["b"]:
        assert im.flash in groups["b"][im.obs.real_frame - 3]


def test_one_frame_has_no_lists(shot: Any) -> None:
    inp, _, _, one, _ = shot
    assert fr.image_flashes(inp.record, "a") is None
    assert one.association.not_exposed == {} and one.quality.examined == PATH_FLAGS
    assert not any("No frame has" in t for t in one.camera_text.values())
    for cam in ("a", "b"):
        assert all(im.obs.other_frames == () for im in one.association.moving[cam])


# ---------------------------------------------------------------- the ball left the picture (#683)


def flags(res: Any) -> dict[str, Any]:
    return {f.name: f for f in res.quality.flags}


def set_light(record: Any, camera: str, flash: int, light: bool | None) -> None:
    (frame,) = [
        f for f in record.cameras[camera].frames if flash in [b.flash for b in f.ball_flashes]
    ]
    frame.light = light


def test_a_ball_that_leaves_the_picture(driver: Any) -> None:
    """The ball of this shot is outside the two pictures at the flashes 6 and 7. Their frames have
    the light of the strobe on the scene, and the detector finds nothing bright in them."""
    inp, truth, detector, _, pictures = driver
    groups = cut(3, 2, 1, 1, 1)
    record = split_record(inp.record, truth, {"a": groups, "b": groups}, pictures=pictures)
    res = analyse_record(replace(inp, record=record), detector)
    dark = {(d.camera, d.frame) for d in res.detections if d.status == "dark"}
    assert len(dark) == 4  # the cause of "not usable" before issue #683
    assert res.association.not_exposed == {"a": (), "b": ()}
    assert res.association.left_picture == {"a": (6, 7), "b": (6, 7)}
    found = flags(res)
    assert NOT_EXPOSED_FLAG not in found and LEFT_PICTURE_FLAG in res.quality.examined
    assert found[LEFT_PICTURE_FLAG].value == 4
    assert "camera A: 6, 7; camera B: 6, 7" in found[LEFT_PICTURE_FLAG].text
    for cam in ("a", "b"):
        text = res.camera_text[cam]
        assert "The ball left the picture after ball flash 5 (flashes 6, 7 are outside)." in text
        assert "No usable frame" not in text and "No ball image at" not in text
    # The flag limits no value and changes no confidence.
    for key in ("ball_speed_mps", "vla_deg", "hla_deg"):
        assert res.quality.values[key].status == "measured"


def test_a_rejected_fit_tells_no_ball_that_left(
    driver: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The path of a rejected fit is possibly wrong: it does not tell where the ball is."""
    inp, truth, detector, _, pictures = driver
    groups = cut(3, 2, 1, 1, 1)
    record = split_record(inp.record, truth, {"a": groups, "b": groups}, pictures=pictures)
    checks, paths = pipeline.with_checks, []

    def rejected(*args: Any) -> Any:
        paths.append(checks(*args))
        return replace(paths[-1], status="rejected", reason="image_mismatch")

    monkeypatch.setattr(pipeline, "with_checks", rejected)
    res = analyse_record(replace(inp, record=record), detector)
    assert paths[0].ok and paths[0].outside == {"a": (6, 7), "b": (6, 7)}
    assert res.association.left_picture == {}
    assert LEFT_PICTURE_FLAG not in flags(res)
    assert LEFT_PICTURE_FLAG not in res.quality.examined
    assert not any("The ball" in t and "outside" in t for t in res.camera_text.values())


def test_a_ball_outside_and_a_flash_in_no_frame(driver: Any) -> None:
    """A flash that is in no frame, or in a missing frame, stays ``flash_not_exposed``."""
    inp, truth, detector, _, pictures = driver
    groups = {"a": [(0, 1, 2), (3, 4), (5,), (7,)], "b": cut(3, 2, 1, 1, 1)}
    record = split_record(inp.record, truth, groups, pictures=pictures)
    (frame,) = [f for f in record.cameras["b"].frames if [b.flash for b in f.ball_flashes] == [7]]
    frame.status, frame.image = "missing", None
    res = analyse_record(replace(inp, record=record), detector)
    assert res.association.not_exposed == {"a": (6,), "b": (7,)}
    assert res.association.left_picture == {"a": (7,), "b": (6,)}
    assert {NOT_EXPOSED_FLAG, LEFT_PICTURE_FLAG} <= set(flags(res))
    assert "No frame has ball flash 6." in res.camera_text["a"]
    assert "No usable frame has ball flash 7." in res.camera_text["b"]


@pytest.mark.parametrize("light", [True, False])
def test_a_frame_without_a_ball_image_inside_the_path(shot: Any, light: bool) -> None:
    """The path is in the picture at flash 7, but nothing is bright there. A frame with light is a
    good frame; a dark one is not usable."""
    inp, truth, detector, _, pictures = shot
    groups = {"a": cut(3, 4, 1), "b": cut(3, 4, 1)}
    record = split_record(inp.record, truth, groups, pictures=pictures)
    frame = record.cameras["a"].frames[5]
    frame.image = np.full_like(frame.image, 2)
    set_light(record, "a", 7, light)
    res = analyse_record(replace(inp, record=record), detector)
    assert res.association.not_exposed == {"a": () if light else (7,), "b": ()}
    assert (NOT_EXPOSED_FLAG in flags(res)) is not light
    assert ("No ball image at ball flash 7" in res.camera_text["a"]) is light
    assert ("No usable frame has ball flash 7" in res.camera_text["a"]) is not light
    assert LEFT_PICTURE_FLAG not in flags(res)


def test_the_note_of_a_ball_that_is_outside() -> None:
    flashes = [Flash(0, n, n * 100, n * 100.0, 10) for n in range(8)]
    text = pipeline._left_text
    assert text((4, 5, 6, 7), flashes) == (
        "The ball left the picture after ball flash 3 (flashes 4 to 7 are outside)."
    )
    assert text((7,), flashes) == (
        "The ball left the picture after ball flash 6 (flash 7 is outside)."
    )
    assert text((2, 3), flashes) == "The ball is outside the picture at ball flashes 2, 3."
    assert text(tuple(range(8)), flashes) == (
        "The ball is outside the picture at ball flashes 0 to 7."
    )
    assert number_list((1, 4, 5, 6, 8)) == "1, 4 to 6, 8"
