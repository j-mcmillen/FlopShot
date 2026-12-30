"""The one JSON read function and the one atomic write function (issue #360): each reader keeps
its error type and its error text, also for a damaged file."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from dataset_rig import add_shot, make_session

from flopshot.dataset import export
from flopshot.dataset import index as ix
from flopshot.storage import annotations as an
from flopshot.storage import fileio
from flopshot.storage.reader import FormatError, read_labels

#: The name of a case, and the content of the file (a text, or an object with the format of
#: the file and these changes).
CASES: dict[str, Any] = {
    "not_json": "{bad",
    "not_object": "[]",
    "other_format": {"format": "other"},
    "later_version": {"format_version": 2},
    "version_true": {"format_version": True},
    "version_0": {"format_version": 0},
    "no_version": {"format_version": None},
}
JSON_ERROR = "Expecting property name enclosed in double quotes: line 1 column 2 (char 1)"
#: The text after "<file>: " of the readers of the storage. ``%s``: the format of the file.
STORAGE_TEXTS = {
    "not_json": "not valid JSON: " + JSON_ERROR,
    "not_object": "not a JSON object",
    "other_format": "format is 'other', not '%s'",
    "later_version": "format_version 2 cannot be read by this version",
    "version_true": "format_version True cannot be read by this version",
    "version_0": "format_version 0 cannot be read by this version",
    "no_version": "format_version None cannot be read by this version",
}
INDEX_TEXTS = {
    "not_json": "labels.json is not valid JSON",
    "not_object": "labels.json is not a JSON object",
    "other_format": "labels.json: format is 'other', not 'flopshot-labels'",
    "later_version": "labels.json: format_version 2 cannot be read",
    "version_true": "labels.json: format_version True cannot be read",
    "version_0": "labels.json: format_version 0 cannot be read",
    "no_version": "labels.json: format_version None cannot be read",
}


def damage(path: Path, base: dict[str, Any], case: str) -> None:
    # Only shot.json has versions 2 and 3 (a stream window, a turn of the files).
    content = {"format_version": 4} if case == "later_record_version" else CASES[case]
    text = content if isinstance(content, str) else json.dumps({**base, **content})
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def record(tmp_path: Path) -> Path:
    return add_shot(make_session(tmp_path), 1, payload=True)


@pytest.mark.parametrize("case", CASES)
def test_the_record_reader_keeps_its_errors(record: Path, case: str) -> None:
    path = record / "labels.json"
    damage(path, json.loads(path.read_text("utf-8")), case)
    text = STORAGE_TEXTS[case].replace("%s", "flopshot-labels")
    with pytest.raises(FormatError) as error:
        read_labels(record)
    assert str(error.value) == f"{path}: {text}"


@pytest.mark.parametrize("case", CASES)
def test_the_annotations_reader_keeps_its_errors(record: Path, case: str) -> None:
    damage(record / an.FILE_NAME, {"format": an.FORMAT, "format_version": 1}, case)
    text = STORAGE_TEXTS[case].replace("%s", an.FORMAT).replace("this version", "this app")
    with pytest.raises(FormatError) as error:
        an.read_annotations(record)
    assert str(error.value) == f"annotations.json: {text}"


@pytest.mark.parametrize("case", CASES)
def test_the_index_keeps_its_problem_texts(record: Path, case: str) -> None:
    path = record / "labels.json"
    damage(path, json.loads(path.read_text("utf-8")), case)
    index = ix.DataIndex(record.parents[2])
    assert index.records([record.parents[1]]) == []
    assert [p.text for p in index.problems] == [INDEX_TEXTS[case]]


def test_the_index_tells_a_missing_file_and_a_file_that_it_cannot_read_now(record: Path) -> None:
    session = record.parents[1]
    (record / "labels.json").unlink()
    index = ix.DataIndex(session.parent)
    index.records([session])
    assert [p.text for p in index.problems] == ["labels.json is missing"]
    (record / "labels.json").mkdir()  # an OSError that is not "missing"
    index.refresh(session)
    assert index.problems[0].text.startswith("labels.json cannot be read now: ")


@pytest.mark.parametrize(
    ("case", "text"),
    [
        ("not_json", f"JSONDecodeError: {JSON_ERROR}"),
        ("not_object", "ValueError: shot.json is not a JSON object"),
        ("other_format", "ValueError: not a record of the shot record format"),
        # Not checked before issue #360.
        ("later_record_version", "ValueError: shot.json: format_version 4 cannot be read"),
        ("version_true", "ValueError: shot.json: format_version True cannot be read"),
    ],
)
def test_the_export_gives_the_reason_of_a_skipped_record(
    record: Path, tmp_path: Path, case: str, text: str
) -> None:
    session = record.parents[1]
    found = ix.DataIndex(session.parent).records([session])
    path = record / "shot.json"
    damage(path, json.loads(path.read_text("utf-8")), case)
    result = export.export_manifest(found, tmp_path / "out", copy_files=False)
    assert result.count == 0
    assert [s.text for s in result.skipped] == [text]


def test_a_byte_order_mark_is_accepted_only_by_the_index_and_the_export(record: Path) -> None:
    """The readers were different before issue #360, and they stay different."""
    path = record / "labels.json"
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    session = record.parents[1]
    found = ix.DataIndex(session.parent).records([session])
    assert len(found) == 1
    assert export.manifest_entry(found[0], record, str)["labels"]["club"] == "7i"
    with pytest.raises(FormatError, match="not valid JSON"):
        read_labels(record)


def test_the_atomic_write_replaces_the_file(tmp_path: Path) -> None:
    path = tmp_path / "a.csv"
    path.write_bytes(b"old")
    fileio.write_bytes_atomic(path, b"new")
    assert path.read_bytes() == b"new"
    assert os.listdir(tmp_path) == ["a.csv"]


def test_an_atomic_write_that_fails_keeps_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    waits: list[float] = []

    def refuse(_src: Any, _dst: Any) -> None:
        raise PermissionError(13, "Access is denied (simulated)")

    monkeypatch.setattr(fileio.os, "replace", refuse)
    monkeypatch.setattr(fileio, "time", SimpleNamespace(sleep=waits.append))
    path = tmp_path / "a.csv"
    path.write_bytes(b"old")
    with pytest.raises(PermissionError):
        fileio.write_bytes_atomic(path, b"new", budget_s=5.0)
    assert sum(waits) == pytest.approx(5.0)
    assert path.read_bytes() == b"old"
    assert os.listdir(tmp_path) == ["a.csv"]
