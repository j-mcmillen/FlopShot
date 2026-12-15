"""Accuracy report of the VLM labels (flopshot/labelling/vlm_accuracy.py, V10-T3, issue #113).
Synthetic fake data only: the VLM items and the human decisions are made with the builders of
the image label store. No model and no network."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest
from label_rig import copy_session

from flopshot.labelling import vlm_accuracy as va
from flopshot.storage import annotations as store
from flopshot.storage.annotations import Annotations, NewBall, NewClub, NewTag, Resolution

T0 = "2026-12-21T09:00:00.000000Z"
T1 = "2026-12-21T09:05:00.000000Z"
T2 = "2026-12-21T09:10:00.000000Z"
T3 = "2026-12-21T09:15:00.000000Z"


def vlm(
    a: Annotations,
    items: tuple,
    camera: str = "a",
    frame: int = 0,
    model: str = "m1",
    prompt: str = "1",
    utc: str = T0,
    kinds: tuple = ("ball", "club"),
) -> Annotations:
    command = store.examine(
        a,
        source="vlm",
        source_version=model,
        prompt_version=prompt,
        camera=camera,
        frame=frame,
        kinds=kinds,
        items=items,
        utc=utc,
    )
    return store.apply_command(a, command)


def ids(a: Annotations, type_: str, camera: str = "a", frame: int = 0) -> list[int]:
    return [i.id for i in a.current_items(camera=camera, frame=frame, type=type_, source="vlm")]


def complete(
    a: Annotations,
    resolutions: list[Resolution],
    camera: str = "a",
    frame: int = 0,
    utc: str = T1,
    kinds: tuple = ("ball", "club"),
) -> Annotations:
    command = store.complete_frame(a, camera, frame, kinds, resolutions, utc)
    return store.apply_command(a, command)


def add_human(a: Annotations, items: tuple, utc: str = T1, camera: str = "a") -> Annotations:
    command = store.add_items(
        a, source="human", source_version=None, camera=camera, frame=0, items=items, utc=utc
    )
    return store.apply_command(a, command)


def report_of(a: Annotations, images: str = "synthetic") -> dict:
    groups: dict = {}
    va.add_record(groups, a, images=images, session="s1", record="0001_shot")
    return {f"{k[0]}|{k[1]}|{k[2]}": g.to_json() for k, g in groups.items()}


def scenario() -> Annotations:
    """Frame a0: the VLM gives 2 balls, 1 club, the tags glare and balls_overlap. The person
    confirms ball 1, moves ball 2 by (3, 4) and its radius by 1, moves each club edge, keeps
    glare, removes balls_overlap, adds a third ball and the tag dark. Frame b0: not reviewed."""
    a = Annotations()
    a = vlm(
        a,
        (
            NewBall(300.0, 500.0, 45.0, confidence=0.9),
            NewBall(500.0, 480.0, 44.0, confidence=0.8),
            NewClub(150.0, 600.0, 240.0, 700.0, 195.0, 650.0, confidence=0.6),
            NewTag("glare", confidence=0.7),
            NewTag("balls_overlap", confidence=0.4),
        ),
    )
    a = vlm(a, (NewBall(10.0, 10.0, 5.0),), camera="b")
    b1, b2 = ids(a, "ball")
    (c1,) = ids(a, "club")
    tags = {i.tag: i.id for i in a.current_items(type="tag", source="vlm")}
    a = add_human(a, (NewBall(700.0, 450.0, 40.0), NewTag("dark")))
    a = complete(
        a,
        [
            Resolution("confirm", (b1,), selected=b1),
            Resolution("correct", (b2,), geometry=NewBall(503.0, 484.0, 45.0)),
            Resolution(
                "correct", (c1,), geometry=NewClub(152.0, 601.0, 238.0, 706.0, 195.0, 652.0)
            ),
        ],
    )
    command = store.confirm(a, [tags["glare"]], tags["glare"], T1)
    a = store.apply_command(a, command)
    a = store.apply_command(a, store.remove(a, [tags["balls_overlap"]], T1))
    return a


def test_counts_and_errors_of_one_frame() -> None:
    g = report_of(scenario())["m1|1|synthetic"]
    assert g["frames_reviewed"] == 1 and g["frames_not_reviewed"] == 1
    ball = g["ball"]
    assert (ball["matched"], ball["confirmed"], ball["missed"], ball["false"]) == (2, 1, 1, 0)
    assert ball["errors_px"]["centre"]["n"] == 2
    assert ball["errors_px"]["centre"]["median"] == pytest.approx(2.5)  # 0 and 5
    assert ball["errors_px"]["centre"]["max"] == pytest.approx(5.0)
    assert ball["errors_px"]["radius"]["max"] == pytest.approx(1.0)
    club = g["club"]
    assert (club["matched"], club["confirmed"], club["missed"], club["false"]) == (1, 0, 0, 0)
    assert club["errors_px"]["box_edge_max"]["max"] == pytest.approx(6.0)
    assert club["errors_px"]["club_point"]["max"] == pytest.approx(2.0)
    tags = g["tags"]
    assert tags["glare"]["confirmed"] == 1 and tags["balls_overlap"]["false"] == 1
    assert tags["dark"]["missed"] == 1
    assert tags["all"]["agreement"] == pytest.approx(1 / 3, abs=1e-3)


def test_a_removed_item_is_false_and_a_new_run_is_not_reviewed() -> None:
    a = vlm(
        Annotations(), (NewBall(300.0, 500.0, 45.0), NewBall(900.0, 100.0, 30.0)), kinds=("ball",)
    )
    b1, b2 = ids(a, "ball")
    a = complete(
        a,
        [Resolution("confirm", (b1,), selected=b1), Resolution("remove", (b2,))],
        kinds=("ball",),
    )
    g = report_of(a)["m1|1|synthetic"]
    assert (g["ball"]["matched"], g["ball"]["false"], g["ball"]["missed"]) == (1, 1, 0)
    # A later run of another prompt version of the same model: not reviewed, and the first
    # run keeps its result (the person examined it before it was outdated).
    a = vlm(a, (NewBall(301.0, 500.0, 45.0),), prompt="2", utc=T2, kinds=("ball",))
    out = report_of(a)
    assert out["m1|1|synthetic"]["ball"]["matched"] == 1
    assert out["m1|2|synthetic"]["frames_reviewed"] == 0
    assert out["m1|2|synthetic"]["frames_not_reviewed"] == 1


def test_a_run_outdated_before_the_review_is_not_reviewed() -> None:
    a = vlm(Annotations(), (NewBall(300.0, 500.0, 45.0),), prompt="1", kinds=("ball",))
    a = vlm(a, (NewBall(302.0, 500.0, 45.0),), prompt="2", utc=T1, kinds=("ball",))
    (b,) = ids(a, "ball")
    a = complete(a, [Resolution("confirm", (b,), selected=b)], utc=T2, kinds=("ball",))
    out = report_of(a)
    assert out["m1|1|synthetic"]["frames_reviewed"] == 0
    assert out["m1|2|synthetic"]["ball"]["confirmed"] == 1


def test_a_chain_of_human_items_uses_the_last_one() -> None:
    a = vlm(Annotations(), (NewBall(300.0, 500.0, 45.0),), kinds=("ball",))
    (b,) = ids(a, "ball")
    a = complete(a, [Resolution("confirm", (b,), selected=b)], kinds=("ball",))
    (h,) = [i.id for i in a.current_items(type="ball", source="human")]
    a = store.apply_command(a, store.correct(a, [h], NewBall(306.0, 508.0, 45.0), T3))
    ball = report_of(a)["m1|1|synthetic"]["ball"]
    assert ball["matched"] == 1 and ball["confirmed"] == 0
    assert ball["errors_px"]["centre"]["max"] == pytest.approx(10.0)


def test_two_hundred_synthetic_frames() -> None:
    """The first target of the milestone: a report for 200 images (fake data)."""
    rng = random.Random(7)
    groups: dict = {}
    errors = []
    for n in range(100):
        a = Annotations()
        for camera in ("a", "b"):
            a = vlm(a, (NewBall(400.0, 400.0, 45.0),), camera=camera, kinds=("ball",))
            (b,) = ids(a, "ball", camera=camera)
            dx = rng.uniform(0.0, 6.0)
            errors.append(dx)
            res = Resolution("correct", (b,), geometry=NewBall(400.0 + dx, 400.0, 45.0))
            a = complete(a, [res], camera=camera, kinds=("ball",))
        va.add_record(groups, a, images="synthetic", session="s", record=f"{n:04d}_shot")
    report = va.Report(groups=groups, sessions={"s": "synthetic"}).to_json()
    assert report["frames_reviewed"] == 200 and report["target_met"]
    assert report["images"] == "synthetic"
    centre = report["groups"][0]["ball"]["errors_px"]["centre"]
    assert centre["n"] == 200
    assert centre["median"] == pytest.approx(va.percentile(errors, 50), abs=1e-3)
    assert centre["p90"] == pytest.approx(va.percentile(errors, 90), abs=1e-3)
    assert "| ball | 200 |" in va.report_text(report)


def test_percentile() -> None:
    assert va.percentile([], 50) is None
    assert va.percentile([1.0, 2.0, 3.0, 4.0], 50) == pytest.approx(2.5)
    assert va.percentile([0.0, 10.0], 90) == pytest.approx(9.0)


# ---------------------------------------------------------------- folders and the command


def test_command_on_session_folders(tmp_path: Path) -> None:
    synthetic = copy_session(tmp_path / "s", numbers=(1,))
    data = json.loads((synthetic / "session.json").read_text(encoding="utf-8"))
    data["synthetic"] = {"generator": "flopshot-synth", "version": "0.1.0", "seed": 7}
    (synthetic / "session.json").write_text(json.dumps(data), encoding="utf-8")
    real = copy_session(tmp_path / "r", numbers=(1,))
    data.pop("synthetic")
    (real / "session.json").write_text(json.dumps(data), encoding="utf-8")
    for session in (synthetic, real):
        record = session / "records" / "0001_shot"
        a = store.read_annotations(record).annotations
        command = store.examine(
            a,
            source="vlm",
            source_version="m1",
            prompt_version="1",
            camera="a",
            frame=0,
            kinds=("ball",),
            items=(NewBall(300.0, 500.0, 45.0),),
            utc=T0,
        )
        a = store.write_command(record, command)
        (b,) = ids(a, "ball")
        done = [Resolution("confirm", (b,), selected=b)]
        store.write_command(record, store.complete_frame(a, "a", 0, ("ball",), done, T1))
    assert va.session_images(synthetic) == "synthetic" and va.session_images(real) == "real"
    out_json, out_text = tmp_path / "r.json", tmp_path / "r.md"
    assert (
        va.main([str(tmp_path / "s"), str(real), "--json", str(out_json), "--text", str(out_text)])
        == 0
    )
    report = json.loads(out_json.read_text(encoding="utf-8"))
    assert report["images"] == "mixed"
    assert report["sessions"] == {"synthetic": 1, "real": 1}
    assert {g["images"] for g in report["groups"]} == {"synthetic", "real"}
    assert all(g["ball"]["confirmed"] == 1 for g in report["groups"])
    assert not report["target_met"]
    text = out_text.read_text(encoding="utf-8")
    assert "synthetic images" in text and "real images" in text and "truth.json is not read" in text


def test_no_vlm_labels(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    session = copy_session(tmp_path, numbers=(1,))
    assert va.main([str(session)]) == 0
    assert "No VLM examination found" in capsys.readouterr().out


def test_a_tag_of_an_earlier_run_counts_for_the_second_run() -> None:
    """Fix of finding 5 (report part): the second run does not write the glare tag again (the
    store keeps the current tag of the same model); the tag still counts as given by it."""
    a = vlm(Annotations(), (NewTag("glare"),), kinds=("ball",))
    a = vlm(a, (NewTag("glare"),), utc=T1, kinds=("ball",))
    (glare,) = [i.id for i in a.current_items(type="tag", source="vlm")]
    a = complete(a, [], utc=T2, kinds=("ball",))
    a = store.apply_command(a, store.confirm(a, [glare], glare, T2))
    tags = report_of(a)["m1|1|synthetic"]["tags"]
    assert (tags["glare"]["confirmed"], tags["glare"]["missed"], tags["glare"]["false"]) == (
        1,
        0,
        0,
    )
    # A tag that was removed before the second run does not count for it.
    a = vlm(Annotations(), (NewTag("glare"),), kinds=("ball",))
    (glare,) = [i.id for i in a.current_items(type="tag", source="vlm")]
    a = store.apply_command(a, store.remove(a, [glare], T0))
    a = vlm(a, (NewTag("dark"),), utc=T1, kinds=("ball",))
    a = complete(a, [], utc=T2, kinds=("ball",))
    tags = report_of(a)["m1|1|synthetic"]["tags"]
    assert "glare" not in tags and tags["dark"]["open"] == 1
