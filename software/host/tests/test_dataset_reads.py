"""The index and the export read each file of a record one time (issue #357), and the shorter
check of the image files gives the same result as the full check."""

from __future__ import annotations

import json
import os
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from dataset_rig import add_shot, make_session
from label_rig import BALLS, CLUB, TAG, seed_finder

from flopshot.dataset import DataIndex, export_manifest
from flopshot.dataset.annotation_index import read_label_file
from flopshot.storage import annotations as an

MAIN_FILES = ("shot.json", "annotations.json")


@pytest.fixture
def record(tmp_path: Path) -> Path:
    folder = add_shot(make_session(tmp_path / "data"), 1, payload=True)
    seed_finder(folder, items=(*BALLS, CLUB, TAG))
    return folder


@pytest.fixture
def reads(monkeypatch: pytest.MonkeyPatch) -> Counter[str]:
    """The number of reads of each file name."""
    count: Counter[str] = Counter()
    real = Path.open

    def spy(self: Path, *args: Any, **kwargs: Any) -> Any:
        count[self.name] += 1
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", spy)
    return count


def counts(reads: Counter[str]) -> list[int]:
    return [reads[name] for name in MAIN_FILES]


def test_the_index_and_the_export_read_each_file_one_time(
    record: Path, tmp_path: Path, reads: Counter[str]
) -> None:
    session = record.parents[1]
    found = DataIndex(session.parent).records([session])
    assert found[0].image_labels.items == 7
    assert counts(reads) == [1, 1]

    options = {"sources": ["finder"]}
    reads.clear()
    result = export_manifest(found, tmp_path / "list", False, image_labels=options)
    assert (result.count, result.image_label_annotations) == (1, 4)
    assert counts(reads) == [1, 1]

    # The copy: the original files, then the copied files.
    reads.clear()
    result = export_manifest(found, tmp_path / "copy", True, image_labels=options)
    assert (result.count, result.image_label_annotations) == (1, 4)
    assert counts(reads) == [2, 2]


def set_file(record: Path, name: Any) -> None:
    path = record / "shot.json"
    data = json.loads(path.read_text("utf-8"))
    data["cameras"]["a"]["frames"][0]["file"] = name
    path.write_text(json.dumps(data), encoding="utf-8")


def link(path: Path, target: Path) -> None:
    try:
        path.symlink_to(target)
    except OSError:  # Windows without the right to make links
        pytest.skip("cannot make a link")


@pytest.mark.parametrize(
    ("case", "used"),
    [
        ("file", True),
        ("no_file", False),
        ("path", False),
        ("not_text", False),
        ("folder", False),
        ("link_inside", True),
        ("link_outside", False),
    ],
)
def test_the_index_uses_the_same_frames_as_the_full_check(
    record: Path, case: str, used: bool
) -> None:
    image = record / "cam_a_0.png"
    if case == "no_file":
        image.unlink()
    elif case == "path":
        set_file(record, f"..{os.sep}0001_shot{os.sep}cam_a_0.png")
    elif case == "not_text":
        set_file(record, ["cam_a_0.png"])
    elif case == "folder":
        image.unlink()
        image.mkdir()
    elif case == "link_inside":
        image.unlink()
        link(image, record / "cam_b_0.png")
    elif case == "link_outside":
        image.unlink()
        link(image, record.parents[1] / "session.json")
    shot = json.loads((record / "shot.json").read_text("utf-8"))
    full = an.read_annotations(record)
    assert read_label_file(record, shot).result == full
    assert bool(full.annotations.items) is used
    assert len(full.problems) == (0 if used else 7)


@pytest.mark.parametrize("name", ["s\\x.png", "C:cam_a_0.png"])
def test_a_name_with_a_separator_or_a_drive_is_ignored_with_and_without_the_list(
    record: Path, tmp_path: Path, name: str
) -> None:
    """Linux and macOS permit a file with such a name in the folder. The format does not
    (shot-record-format.md section 5.4)."""
    if os.name == "nt":
        pytest.skip("Windows does not permit such a file name")
    (record / "cam_a_0.png").rename(record / name)
    set_file(record, name)
    listed = frozenset(p.name for p in record.iterdir())
    assert name in listed
    full = an.read_annotations(record)
    assert full.annotations.items == ()
    assert len(full.problems) == 7
    assert an.read_annotations(record, plain_files=listed) == full

    session = record.parents[1]
    found = DataIndex(session.parent).records([session])
    assert (found[0].image_labels.items, found[0].image_labels.problems) == (0, 7)
    for copy in (False, True):
        dest = tmp_path / f"export-{copy}"
        options = {"sources": ["finder"]}
        result = export_manifest(found, dest, copy, image_labels=options)
        assert (result.count, result.image_label_annotations) == (1, 0)
        (line,) = (dest / "manifest.jsonl").read_text("utf-8").splitlines()
        assert json.loads(line)["image_labels"] == found[0].image_labels.to_json()


NOT_PLAIN = ["utf-8-sig", "utf-16", "utf-16-le", "utf-32", "surrogate"]


@pytest.mark.parametrize("encoding", NOT_PLAIN)
def test_a_shot_json_that_is_not_plain_utf8_gives_no_image_labels(
    record: Path, tmp_path: Path, encoding: str
) -> None:
    """The index and the export read such a file (``json.loads`` finds the encoding), but the
    reader of the image labels does not: the index and the labelling view must agree."""
    path = record / "shot.json"
    data = json.loads(path.read_text("utf-8"))
    if encoding == "surrogate":  # bytes that json.loads accepts and strict UTF-8 does not
        data["extra"] = "\ud800"
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8", "surrogatepass")
    else:
        raw = json.dumps(data).encode(encoding)
    path.write_bytes(raw)
    assert json.loads(raw) == data
    full = an.read_annotations(record)
    assert full.annotations.items == ()
    assert full.problems[0] == "the record has no readable shot.json: each item is ignored"

    session = record.parents[1]
    found = DataIndex(session.parent).records([session])
    summary = found[0].image_labels
    assert (summary.items, summary.problems) == (0, len(full.problems))
    for copy in (False, True):
        dest = tmp_path / f"export-{copy}"
        options = {"sources": ["finder"]}
        result = export_manifest(found, dest, copy, image_labels=options)
        assert (result.count, result.image_label_annotations) == (1, 0)
        (line,) = (dest / "manifest.jsonl").read_text("utf-8").splitlines()
        assert json.loads(line)["image_labels"] == summary.to_json()
