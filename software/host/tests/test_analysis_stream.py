"""The analysis of a record with a stream window (issue #512, ``flopshot.analysis.frames``):
the same synthetic shot, as one frame and divided over frames, gives the same result."""

from __future__ import annotations

import dataclasses
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from stream_split import split_record

from flopshot.analysis import analyse_record, record_input
from flopshot.analysis import frames as fr
from flopshot.analysis.detect import ClassicDetector, classic
from flopshot.analysis.flashes import record_flashes
from flopshot.analysis.result import to_json
from flopshot.storage.model import AppInfo, ShotRecord
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.sets.build import jobs, write_job

#: The two cameras are not synchronized: the flashes are divided at different places.
GROUPS = {"a": [(0, 1, 2, 3), (4, 5, 6, 7)], "b": [(0, 1, 2), (3, 4, 5, 6), (7,)]}


@pytest.fixture(scope="module")
def shot(tmp_path_factory: pytest.TempPathFactory) -> tuple[Any, dict[str, Any], Path]:
    """The input of an iron shot with 8 flashes, its truth and its folder."""
    root = tmp_path_factory.mktemp("stream")
    (job,) = jobs(sets=["full-irons"], profiles=["study"], distances=[0.7], size="full", count=1)
    session = read_session(write_job(job, root).folder)
    ref = session.records[0]
    record = read_shot(ref.path, load_images=True)
    inp = record_input(session, ref.path, record, SyntheticCalibrationProvider())
    return inp, json.loads((ref.path / "truth.json").read_text("utf-8")), ref.path


class Spy(ClassicDetector):
    """The detector, and the frames that it got."""

    def __init__(self) -> None:
        super().__init__()
        self.seen: list[tuple[str, int, int]] = []

    def detect(self, image: Any, ctx: Any) -> Any:
        self.seen.append((ctx.camera, ctx.frame, ctx.flash_count))
        return super().detect(image, ctx)


def test_the_split_shot_gives_the_values_of_the_one_frame_shot(shot: Any) -> None:
    inp, truth, _ = shot
    one = analyse_record(inp)
    spy = Spy()
    record = split_record(inp.record, truth, GROUPS)
    many = analyse_record(replace(inp, record=record), spy)
    # Only the frames with a ball flash, each with the number of its own flashes.
    assert sorted(spy.seen) == [
        ("a", 3, 4),
        ("a", 4, 4),
        ("b", 3, 3),
        ("b", 4, 4),
        ("b", 5, 1),
    ]
    assert one.cameras_used == many.cameras_used == ("a", "b")
    for key, limit in (("ball_speed_mps", 0.3), ("vla_deg", 0.3), ("hla_deg", 0.5)):
        a, b = one.quality.values[key], many.quality.values[key]
        assert a.value is not None and b.value is not None
        assert abs(a.value - b.value) < limit, key
        assert abs(b.value - truth["shot"][key]) < 2 * limit, key
    # Each image keeps its real frame, and the flash number is that of the controller record.
    for camera, groups in GROUPS.items():
        assert many.association is not None
        for image in many.association.moving[camera]:
            assert image.flash in groups[image.obs.real_frame - 3]


def test_the_result_file_has_the_frames_of_the_window(shot: Any) -> None:
    inp, truth, _ = shot
    record = split_record(inp.record, truth, GROUPS)
    res = analyse_record(replace(inp, record=record))
    obj = to_json(
        res,
        1,
        "replay",
        record_number=1,
        session_id="s",
        created_utc="2026-12-27T00:00:00.000000Z",
        app=AppInfo("0.1.0", None),
    )
    assert obj["cameras"]["a"]["frames"] == [3, 4]
    assert obj["cameras"]["b"]["frames"] == [3, 4, 5]
    times = record.controller_record["flash_us"]
    assert len(obj["times"]["flash_us"]) >= 4 and set(obj["times"]["flash_us"]) <= set(times)
    json.dumps(obj, allow_nan=False)


def test_the_images_can_come_from_the_files(shot: Any, tmp_path: Path) -> None:
    """``frame_image``: from the memory, else from the record folder."""
    inp, _, folder = shot
    frame = read_shot(folder).cameras["a"].frames[0]
    assert frame.image is None
    image = fr.frame_image(frame, folder)
    assert image is not None and (image == inp.record.cameras["a"].frames[0].image).all()
    assert fr.frame_image(frame, None) is None and fr.frame_image(frame, tmp_path) is None


def test_one_camera_in_trigger_mode(shot: Any) -> None:
    inp, truth, _ = shot
    record = split_record(inp.record, truth, {"a": GROUPS["a"]})
    res = analyse_record(replace(inp, record=record))
    assert res.cameras_used == ("a", "b")
    speed = res.quality.values["ball_speed_mps"].value
    assert speed == pytest.approx(truth["shot"]["ball_speed_mps"], abs=0.6)


def test_dark_frames_only_give_a_note(shot: Any) -> None:
    inp, truth, _ = shot
    record = split_record(inp.record, truth, GROUPS)
    cameras = {
        c: dataclasses.replace(cam, frames=[f for f in cam.frames if not f.lit])
        for c, cam in record.cameras.items()
    }
    spy = Spy()
    res = analyse_record(replace(inp, record=replace(record, cameras=cameras)), spy)
    assert not spy.seen and res.quality.values["ball_speed_mps"].value is None
    assert res.camera_text["a"].startswith(fr.NO_BALL_FLASH)


def test_unknown_shutter_times_give_a_note(shot: Any) -> None:
    inp, truth, _ = shot
    record = split_record(inp.record, truth, GROUPS)
    for cam in record.cameras.values():
        cam.stream.shutter_source = "none"
        for f in cam.frames:
            f.ball_flashes, f.flash_us, f.open_us, f.close_us = [], [], None, None
    res = analyse_record(replace(inp, record=record))
    assert res.camera_text["b"].startswith(fr.NO_SHUTTER_TIMES)
    assert fr.background_frame(record, "a") is None


def test_a_dark_frame_with_a_guessed_flash_list_is_not_a_ball_frame(shot: Any) -> None:
    """The light did not confirm the relation, and it disagrees in one frame."""
    inp, truth, _ = shot
    record = split_record(inp.record, truth, GROUPS)
    cam = record.cameras["a"]
    for f in cam.frames:
        f.light = f.frame in (4, 5)  # frame 3 has the flashes 0 to 3 in its list, but no light
    assert [f.frame for f in fr.ball_frames(record, "a")] == [3, 4]  # confirmed: no change
    for source in ("assumed", "session"):
        cam.stream.delay_source = source
        assert [f.frame for f in fr.ball_frames(record, "a")] == [4]
    assert [f.flash for f in fr.shot_ball_flashes(record)] == list(range(8))  # from camera B
    spy = Spy()
    res = analyse_record(replace(inp, record=record), spy)
    assert ("a", 3, 4) not in spy.seen and ("a", 4, 4) in spy.seen
    assert res.camera_text["a"].startswith(fr.AGAINST_LIGHT)
    # No frame of the window is lit: nothing disagrees, the lists are used.
    for f in cam.frames:
        f.light = None
    assert [f.frame for f in fr.ball_frames(record, "a")] == [3, 4]


# ---------------------------------------------------------------- the frame functions


def test_the_frames_of_each_purpose(shot: Any) -> None:
    inp, truth, _ = shot
    record = split_record(inp.record, truth, {"a": [(0, 1), (3, 4)], "b": GROUPS["b"]})
    assert [f.frame for f in fr.ball_frames(record, "a")] == [3, 4]
    assert fr.club_frames(record, "a") == []
    background = fr.background_frame(record, "a")
    assert background is not None and background.frame == 2
    assert background.close_us < record.controller_record["flash_us"][0]
    assert [f.flash for f in fr.flashes_without_frame(record, "a", "ball")] == [2, 5, 6, 7]
    assert fr.flashes_without_frame(record, "a", "club") == []
    # Camera B has the flashes that camera A does not have.
    assert [f.flash for f in record_flashes(record)] == list(range(8))
    assert {f.frame for f in record_flashes(record)} == {fr.SHOT_FRAME}


def test_a_flash_in_no_frame_of_the_two_cameras_is_left_out(shot: Any) -> None:
    inp, truth, _ = shot
    record = split_record(inp.record, truth, {"a": [(0, 1), (3, 4)], "b": [(0, 1), (3, 4, 5)]})
    flashes = record_flashes(record)
    assert [f.flash for f in flashes] == [0, 1, 3, 4, 5]
    assert [f.start_us for f in flashes] == [
        record.controller_record["flash_us"][n] for n in (0, 1, 3, 4, 5)
    ]


def test_a_record_with_one_frame_does_not_change(shot: Any) -> None:
    record: ShotRecord = shot[0].record
    assert not fr.is_stream(record) and fr.ball_record(record) == (record, {})
    assert fr.ball_frames(record, "a") == record.cameras["a"].frames
    assert fr.background_frame(record, "a") is None and fr.club_frames(record, "a") == []
    assert fr.frame_flash_counts(record) == {}
    assert fr.flashes_without_frame(record, "a", "ball") == []


# ---------------------------------------------------------------- the dim ball images (#562)


class ContextSpy(ClassicDetector):
    """The detector, and the number of all the flashes in the context of each frame."""

    def __init__(self) -> None:
        super().__init__()
        self.flashes: dict[tuple[str, int], int] = {}

    def detect(self, image: Any, ctx: Any) -> Any:
        self.flashes[ctx.camera, ctx.frame] = ctx.stream_flashes
        return super().detect(image, ctx)


def test_only_a_stream_window_has_the_step_for_dim_images(shot: Any) -> None:
    inp, truth, _ = shot
    spy = ContextSpy()
    analyse_record(inp, spy)
    assert spy.flashes and set(spy.flashes.values()) == {0}
    # Camera A has a stream window, camera B has one frame for the trigger.
    spy = ContextSpy()
    record = split_record(inp.record, truth, {"a": GROUPS["a"]})
    analyse_record(replace(inp, record=record), spy)
    assert {n for (cam, _), n in spy.flashes.items() if cam == "a"} == {4}
    assert {n for (cam, _), n in spy.flashes.items() if cam == "b"} == {0}


def test_the_club_flashes_count_as_flashes_of_the_frame(shot: Any) -> None:
    """The finder stops at one ball image for each flash: a club flash lights the ball too."""
    from types import SimpleNamespace as Frame

    from flopshot.analysis.pipeline import _stream_flashes

    for ball, club, count in (
        ((1, 2), (1, 2, 3), 5),
        ((1,), None, 1),
        (None, (1, 2), 2),
        ((), (), 1),
    ):
        frame: Any = Frame(ball_flashes=ball, club_flashes=club)
        assert _stream_flashes(frame) == count


def test_a_shot_with_dim_images_gives_the_ball_values(
    shot: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    inp, truth, _ = shot
    record = split_record(inp.record, truth, GROUPS)
    cameras = {}
    for name, cam in record.cameras.items():
        frames = []
        for f in cam.frames:
            image = f.image
            if f.ball_flashes:
                # The level of the balls: 30 grey levels, after the black level of 7.
                scale = 37.0 / float(np.percentile(image, 99.5))
                image = np.clip(np.rint(image * scale - 7.0), 0, 255).astype(np.uint8)
            frames.append(replace(f, image=image))
        cameras[name] = replace(cam, frames=frames)
    dim = replace(inp, record=replace(record, cameras=cameras))
    out = analyse_record(dim)
    for key, limit in (("ball_speed_mps", 0.5), ("vla_deg", 1.0), ("hla_deg", 2.5)):
        value = out.quality.values[key].value
        assert value is not None and abs(value - truth["shot"][key]) < limit, key
    # Without step 14 the detector gives no ball image at all. The flight fit does not need one.
    monkeypatch.setattr(classic, "with_dim_balls", lambda image, context, found: found)
    without = analyse_record(dim)
    assert without.quality.values["ball_speed_mps"].value == pytest.approx(
        out.quality.values["ball_speed_mps"].value, rel=0.005
    )


# ---------------------------------------------------------------- the marked ball


def test_the_measured_spin_uses_the_frame_of_each_image(tmp_path: Path) -> None:
    from test_analysis_spin_records import _analyse, _marked_pattern

    from flopshot.synth.objects import SceneOptions
    from flopshot.synth.objects.options import record_spec
    from flopshot.synth.sets import build
    from flopshot.synth.sets import plan as plans

    sessions = plans.plan_set("full-irons", "full", count=3)
    sp = dataclasses.replace(sessions[0], shots=sessions[0].shots[2:3])
    seed = build.session_seed("full-irons", "measured", 0.5, 0)
    spec = build.session_spec(
        "full-irons", sp, profile="measured", distance_m=0.5, scale=1.0, seed=seed
    )
    it = spec.items[0]
    item = record_spec(
        it.shot,
        it.pattern,
        SceneOptions(marked_ball=_marked_pattern(seed, 1.5)),
        rig=spec.rig,
        geometry=it.geometry,
        noise=True,
        club=it.club,
        player=it.player,
        ball="marked",
    )
    ((inp, one, truth),) = _analyse(dataclasses.replace(spec, items=(item,)), tmp_path)
    record = split_record(inp.record, truth, GROUPS)
    many = analyse_record(replace(inp, record=record))
    assert one.spin is not None and one.spin.method == "pattern"
    assert many.spin is not None and many.spin.method == "pattern"
    a, b = (r.quality.values["spin_rate_rpm"].value for r in (one, many))
    assert b == pytest.approx(a, rel=0.02)
