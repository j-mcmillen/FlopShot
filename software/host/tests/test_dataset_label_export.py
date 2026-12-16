"""Image labels in the dataset index and in the export (task V9-T5; dataset export section 7).

The index reads a summary of annotations.json; the export writes ``files.annotations_json``,
the summary ``image_labels`` and, on request, the COCO file of the image labels.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest
from dataset_rig import add_missed, add_shot, make_session
from test_storage_annotations import build_example

from flopshot.dataset.export import export_manifest, read_manifest
from flopshot.dataset.index import DataIndex
from flopshot.dataset.label_export import COCO_FILE, ImageLabelOptions
from flopshot.storage import annotations as an
from flopshot.storage.annotations import NewTag


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "data"
    root.mkdir()
    session = make_session(root)
    build_example(add_shot(session, 1, payload=True))
    add_shot(session, 2, payload=True)  # no image labels
    add_missed(session, 3)
    return root


def records(root: Path) -> list[Any]:
    index = DataIndex(root)
    return index.records([s.folder for s in index.sessions()])


def coco(dest: Path) -> dict[str, Any]:
    return json.loads((dest / COCO_FILE).read_text("utf-8"))


def test_the_index_has_a_summary_of_the_image_labels(root: Path) -> None:
    index = DataIndex(root)
    session = index.sessions()[0].folder
    first, second, missed = index.records([session])
    labels = first.image_labels
    assert labels.present and labels.error is None and labels.items == 19
    a, b = labels.frames
    assert (a.camera, a.ball, a.club, a.human, a.finder, a.vlm, a.tags) == (
        "a",
        "human_with_labels",
        "not_examined",
        4,
        0,
        0,
        ("glare",),
    )
    assert (b.camera, b.ball, b.finder) == ("b", "source_only", 3)
    assert labels.needs_person and labels.human_items == 4
    assert not second.image_labels.present and not missed.image_labels.present
    # A change of annotations.json is seen by refresh.
    a_ = an.read_annotations(first.folder).annotations
    an.write_command(
        first.folder,
        an.complete_frame(
            a_,
            "b",
            0,
            ["ball"],
            [an.Resolution("remove", (i,)) for i in (6, 7, 8)],
            "2026-12-21T12:00:00.000000Z",
        ),
    )
    index.refresh(session)
    first = index.record(session, 1, "shot")
    assert first is not None
    assert first.image_labels.frame("b", 0).ball == "human_no_object"
    assert not first.image_labels.needs_person


def test_a_damaged_file_does_not_skip_the_record(root: Path) -> None:
    folder = next(r.folder for r in records(root) if r.number == 2)
    (folder / an.FILE_NAME).write_text("{", encoding="utf-8")
    second = next(r for r in records(root) if r.number == 2)
    assert second.image_labels.present and "FormatError" in (second.image_labels.error or "")
    dest = root.parent / "export"
    result = export_manifest(records(root), dest, False, image_labels={})
    assert result.count == 3
    lines = {line["record"]: line for line in read_manifest(result.manifest)}
    assert "FormatError" in lines[2]["image_labels"]["error"]
    info = coco(dest)["info"]["flopshot"]
    assert any("record 2" in p and "not used" in p for p in info["problems"])


def test_the_manifest_has_the_file_and_the_summary(root: Path, tmp_path: Path) -> None:
    result = export_manifest(records(root), tmp_path / "m", False)
    assert result.image_labels_file is None
    assert not (tmp_path / "m" / COCO_FILE).exists()
    lines = {line["record"]: line for line in read_manifest(result.manifest)}
    assert lines[1]["files"]["annotations_json"].endswith("annotations.json")
    assert lines[1]["image_labels"]["frames"][0]["current"] == {"human": 4, "finder": 0, "vlm": 0}
    assert lines[2]["files"]["annotations_json"] is None and lines[2]["image_labels"] is None
    assert lines[3]["files"]["annotations_json"] is None and lines[3]["image_labels"] is None
    info = json.loads(result.export_json.read_text("utf-8"))
    assert info["image_labels"] is None


def test_the_default_coco_file_has_the_current_human_labels(root: Path, tmp_path: Path) -> None:
    dest = tmp_path / "copy"
    result = export_manifest(records(root), dest, True, image_labels=ImageLabelOptions())
    data = coco(dest)
    assert result.image_labels_file == dest / COCO_FILE
    assert [c["name"] for c in data["categories"]] == ["ball", "club_head"]
    # Only frame A of record 1: a person examined it. Frame B: the finder only.
    (image,) = data["images"]
    assert image["file_name"] == "2026-12-20_143005_tests/records/0001_shot/cam_a_0.png"
    assert (dest / image["file_name"]).is_file()
    meta = image["flopshot"]
    assert meta["examined"] == {"ball": ["human"], "club": []}
    assert meta["complete"] == {"ball": True, "club": False}
    assert [t["tag"] for t in meta["tags"]] == ["glare"]
    assert data["info"]["flopshot"]["left_out"]["not_examined"] == 3  # 1b, 2a, 2b
    anns = {a["flopshot"]["item_id"]: a for a in data["annotations"]}
    assert sorted(anns) == [14, 16, 17, 18]
    ball = anns[14]
    assert ball["category_id"] == 1 and ball["image_id"] == image["id"]
    assert ball["bbox"] == pytest.approx([766.9 - 47.3 + 0.5, 477.8 - 47.3 + 0.5, 94.6, 94.6])
    assert ball["area"] == pytest.approx(math.pi * 47.3**2)
    assert ball["flopshot"]["circle"] == [766.9, 477.8, 47.3]
    assert [r["item_id"] for r in ball["flopshot"]["replaced"]] == [4, 11]
    assert ball["flopshot"]["replaced"][1]["source"] == "vlm"
    club = anns[16]
    assert club["category_id"] == 2
    assert club["bbox"] == pytest.approx([161.0, 521.0, 89.0, 100.0])
    assert club["keypoints"] == pytest.approx([205.8, 572.3, 2])
    assert club["flopshot"]["confirmed_from"] == 13
    info = json.loads(result.export_json.read_text("utf-8"))
    assert info["image_labels"] == {
        "file": COCO_FILE,
        "format": "coco",
        "images": 1,
        "annotations": 4,
        "options": ImageLabelOptions().to_json(),
    }
    assert (result.image_label_images, result.image_label_annotations) == (1, 4)
    # The COCO file is consistent: each annotation has an image, each box has a size.
    ids = {i["id"] for i in data["images"]}
    for ann in data["annotations"]:
        assert ann["image_id"] in ids and ann["bbox"][2] > 0 and ann["bbox"][3] > 0


def test_all_sources_and_all_states_for_a_comparison(root: Path, tmp_path: Path) -> None:
    options = {
        "sources": ["human", "finder", "vlm"],
        "states": "all",
        "frames": "labelled",
    }
    export_manifest(records(root), tmp_path / "all", False, image_labels=options)
    data = coco(tmp_path / "all")
    assert [(i["flopshot"]["record"], i["flopshot"]["camera"]) for i in data["images"]] == [
        (1, "a"),
        (1, "b"),
    ]
    by_id = {a["flopshot"]["item_id"]: a["flopshot"] for a in data["annotations"]}
    # All ball and club items of record 1 (the examinations and the tag are not boxes).
    assert sorted(by_id) == [2, 3, 4, 6, 7, 8, 10, 11, 12, 13, 14, 16, 17, 18]
    assert by_id[4]["state"] == "replaced" and by_id[10]["prompt_version"] == "1"
    # Only one version of the VLM, and the frames of all records.
    only = {"sources": ["vlm"], "source_versions": ["other-model"], "frames": "all"}
    export_manifest(records(root), tmp_path / "v", False, image_labels=only)
    data = coco(tmp_path / "v")
    assert len(data["images"]) == 4 and data["annotations"] == []


def test_a_frame_with_an_excluded_tag_is_left_out(root: Path, tmp_path: Path) -> None:
    folder = next(r.folder for r in records(root) if r.number == 1)
    a = an.read_annotations(folder).annotations
    an.write_command(
        folder,
        an.add_items(
            a,
            source="human",
            source_version=None,
            camera="a",
            frame=0,
            items=[NewTag("not_usable", "motion blur")],
            utc="2026-12-21T12:00:00.000000Z",
        ),
    )
    export_manifest(records(root), tmp_path / "x", False, image_labels={})
    data = coco(tmp_path / "x")
    assert data["images"] == [] and data["annotations"] == []
    assert data["info"]["flopshot"]["left_out"]["tag"] == 1
    keep = {"exclude_tags": []}
    export_manifest(records(root), tmp_path / "y", False, image_labels=keep)
    assert len(coco(tmp_path / "y")["images"]) == 1


def test_bad_options_are_refused_before_the_export(root: Path, tmp_path: Path) -> None:
    for bad in ({"sources": ["person"]}, {"states": "old"}, {"frames": "some"}, {"colour": 1}):
        with pytest.raises(ValueError):
            export_manifest(records(root), tmp_path / "bad", False, image_labels=bad)
        assert not (tmp_path / "bad").exists()
