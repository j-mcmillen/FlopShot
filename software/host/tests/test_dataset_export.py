"""Export of a data set (flopshot.dataset.export)."""

from __future__ import annotations

import json
import os
import shutil
from collections import namedtuple
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from conftest import EXAMPLE
from dataset_rig import add_missed, add_shot, make_session, snapshot

import flopshot.dataset.export as export_mod
from flopshot.dataset.export import ExportError, export_manifest, read_manifest
from flopshot.dataset.index import DataIndex, Filter, RecordSummary, apply


class Cancelled(Exception):
    pass


@pytest.fixture
def data(tmp_path: Path) -> tuple[Path, list[RecordSummary]]:
    root = tmp_path / "data"
    root.mkdir()
    shutil.copytree(EXAMPLE, root / EXAMPLE.name)
    s = make_session(root, "more", "2026-12-21_100000", start_utc="2026-12-21T09:00:00.0Z")
    add_shot(s, 1, payload=True, failed=("ball_seen_b",), club="DR", note="toe")
    add_missed(s, 2)
    (s / "records" / "0001_shot" / "labels.json.1234abcd.tmp").write_text("x", encoding="utf-8")
    index = DataIndex(root)
    return root, index.records([x.folder for x in index.sessions()])


def test_copy_mode(tmp_path: Path, data: tuple[Path, list[RecordSummary]]) -> None:
    root, records = data
    before = snapshot(root)
    calls: list[tuple[int, int]] = []
    dest = tmp_path / "export"
    result = export_manifest(
        records, dest, True, lambda d, t: calls.append((d, t)), description="all records"
    )
    assert snapshot(root) == before  # the data root did not change
    assert calls == [(0, 3), (1, 3), (2, 3), (3, 3)]
    assert result.count == 3 and result.copy_files and not result.skipped
    assert sorted(p.name for p in dest.iterdir()) == [
        "2026-12-20_143005_example",
        "2026-12-21_100000_more",
        "export.json",
        "manifest.jsonl",
    ]
    # The record folders are copied without change (and without the temporary file).
    for r in records:
        copy = dest / r.session_folder.name / "records" / r.folder.name
        originals = sorted(p.name for p in r.folder.iterdir() if not p.name.endswith(".tmp"))
        assert sorted(p.name for p in copy.iterdir()) == originals
        for name in originals:
            assert (copy / name).read_bytes() == (r.folder / name).read_bytes()
        assert (dest / r.session_folder.name / "session.json").is_file()
    assert (
        result.files_copied
        == sum(len([p for p in r.folder.iterdir() if not p.name.endswith(".tmp")]) for r in records)
        + 2
    )
    info = json.loads((dest / "export.json").read_text("utf-8"))
    assert info["format"] == "flopshot-export" and info["format_version"] == 1
    assert (info["count"], info["copy_files"], info["filter"]) == (3, True, "all records")
    assert info["skipped"] == [] and info["created_utc"].endswith("Z")
    lines = read_manifest(dest / "manifest.jsonl")
    assert [(x["session"]["folder"], x["record"], x["kind"]) for x in lines] == [
        ("2026-12-20_143005_example", 1, "shot"),
        ("2026-12-21_100000_more", 1, "shot"),
        ("2026-12-21_100000_more", 2, "missed"),
    ]
    for line in lines:  # relative paths with "/" that exist in the export folder
        files = line["files"]
        for key in ("folder", "record_json", "labels_json"):
            assert not Path(files[key]).is_absolute() and (dest / files[key]).exists()
        for image in files["images"]:
            assert (dest / image["path"]).is_file()
    ex = lines[0]
    assert [i["path"] for i in ex["files"]["images"]] == [
        "2026-12-20_143005_example/records/0001_shot/cam_a_0.png",
        "2026-12-20_143005_example/records/0001_shot/cam_b_0.png",
    ]
    radar = np.load(dest / ex["files"]["radar_npy"])
    assert radar.dtype == np.dtype("<i4") and radar.shape == (ex["radar"]["n"], 2)
    assert ex["labels"] == {
        "club": "7i",
        "ball": "normal",
        "player": "Justin",
        "note": "",
        "false_trigger": False,
        "bad_capture": False,
    }
    cap = ex["capture"]
    assert (cap["verdict"], cap["trigger"], cap["failed_checks"], cap["real_shot"]) == (
        "pass",
        "radar",
        [],
        True,
    )
    assert cap["flash_us"] == [41205431, 41206931, 41208431]
    assert [f["frame_delay_ms"] for f in cap["frames"]] == [38.4, 41.9]
    assert cap["frames"][0]["flash_us"] == cap["flash_us"]
    assert cap["settings"]["controller"]["flash_count"] == 3
    assert cap["settings"]["cameras"]["a"]["width"] == 1280
    assert ex["radar"]["trigger_us"] == 41203311 and ex["radar"]["impact_us"] == 41209731
    assert ex["radar"]["fs"] == 48000
    shot = lines[1]
    assert shot["labels"]["club"] == "DR" and shot["labels"]["note"] == "toe"
    assert shot["capture"]["failed_checks"] == ["ball_seen_b"] and not shot["capture"]["real_shot"]
    missed = lines[2]
    assert missed["files"]["images"] == [] and missed["capture"]["missed_status"] == "failed"
    assert missed["capture"]["verdict"] is None and missed["radar"]["trigger_us"] is None


def test_manifest_only(tmp_path: Path, data: tuple[Path, list[RecordSummary]]) -> None:
    root, records = data
    dest = tmp_path / "empty"
    dest.mkdir()  # an empty folder is permitted without a copy
    before = snapshot(root)
    result = export_manifest(records, dest, False)
    assert snapshot(root) == before
    assert sorted(p.name for p in dest.iterdir()) == ["export.json", "manifest.jsonl"]
    assert result.files_copied == 0
    lines = read_manifest(result.manifest)
    for line, r in zip(lines, records, strict=True):
        assert Path(line["files"]["folder"]) == r.folder.absolute()
        assert Path(line["files"]["record_json"]).is_file()
        for image in line["files"]["images"]:
            assert Path(image["path"]).is_absolute() and Path(image["path"]).is_file()
    assert json.loads(result.export_json.read_text("utf-8"))["copy_files"] is False


def test_bad_destinations(tmp_path: Path, data: tuple[Path, list[RecordSummary]]) -> None:
    root, records = data
    exists = tmp_path / "exists"
    exists.mkdir()
    with pytest.raises(ExportError, match="exists"):
        export_manifest(records, exists, True)
    (exists / "file.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ExportError, match="new or empty"):
        export_manifest(records, exists, False)
    inside = records[0].session_folder / "export"
    with pytest.raises(ExportError, match="inside a session"):
        export_manifest(records, inside, False)
    with pytest.raises(ExportError, match="inside a session"):
        export_manifest(records, records[0].folder, True)
    assert not inside.exists()


def test_cancel_removes_the_export(tmp_path: Path, data: tuple[Path, list[RecordSummary]]) -> None:
    _, records = data

    def cancel(done: int, total: int) -> None:
        if done == 2:
            raise Cancelled  # the user cancelled

    dest = tmp_path / "export"
    with pytest.raises(Cancelled):
        export_manifest(records, dest, True, cancel)
    assert not dest.exists()
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(Cancelled):
        export_manifest(records, empty, False, cancel)
    assert list(empty.iterdir()) == []


def test_failed_manifest_write_leaves_no_manifest(
    tmp_path: Path, data: tuple[Path, list[RecordSummary]], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, records = data
    real = export_mod.rename_with_retry

    def fail_on_manifest(src: Path, dst: Path, **kw: Any) -> None:
        if dst.name == "manifest.jsonl":
            raise PermissionError("refused")
        real(src, dst, **kw)

    monkeypatch.setattr(export_mod, "rename_with_retry", fail_on_manifest)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(PermissionError):
        export_manifest(records, empty, False)
    assert list(empty.iterdir()) == []  # no manifest, no export.json, no temporary file


def test_record_damaged_after_the_index_is_skipped(
    tmp_path: Path, data: tuple[Path, list[RecordSummary]]
) -> None:
    _, records = data
    (records[1].folder / "labels.json").write_text("{", encoding="utf-8")
    result = export_manifest(records, tmp_path / "export", False)
    assert result.count == 2 and len(result.skipped) == 1
    assert result.skipped[0].record == records[1]
    info = json.loads(result.export_json.read_text("utf-8"))
    assert info["count"] == 2 and info["skipped"][0]["record"] == 1


def test_not_enough_free_space(
    tmp_path: Path, data: tuple[Path, list[RecordSummary]], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, records = data
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(export_mod.shutil, "disk_usage", lambda p: usage(10**9, 10**9, 1000))
    with pytest.raises(ExportError, match="not enough free space"):
        export_manifest(records, tmp_path / "export", True)
    assert not (tmp_path / "export").exists()
    export_manifest(records, tmp_path / "manifest", False)  # no copy: no space check


def test_filter_then_export(tmp_path: Path, data: tuple[Path, list[RecordSummary]]) -> None:
    _, records = data
    f = Filter(verdicts={"pass"}, clubs={"DR"})
    chosen = apply(records, f)
    result = export_manifest(chosen, tmp_path / "x", False, description=f.describe())
    assert result.count == 1
    assert json.loads(result.export_json.read_text("utf-8"))["filter"] == "verdict pass; club DR"


# ----- review of milestone 6 (data-write 3, 4, 5): destinations, free space, skips -------------


def test_a_link_into_an_exported_session_is_refused(
    tmp_path: Path, data: tuple[Path, list[RecordSummary]]
) -> None:
    """data-write 3: a symbolic link (a junction on Windows) to a session folder."""
    _root, records = data
    session = records[0].session_folder
    link = tmp_path / "link"
    try:
        os.symlink(session, link, target_is_directory=True)
    except OSError:
        pytest.skip("no symbolic links here")
    with pytest.raises(ExportError, match="inside a session"):
        export_manifest(records, link / "export", True)
    assert not (session / "export").exists()


def test_a_destination_in_another_session_of_the_data_root_is_refused(
    tmp_path: Path, data: tuple[Path, list[RecordSummary]]
) -> None:
    _root, records = data
    a, b = sorted({r.session_folder for r in records})[:2]
    only_a = [r for r in records if r.session_folder == a]
    for dest in (b / "records" / "9999_shot", b / "new" / "deep"):
        with pytest.raises(ExportError, match="inside a session"):
            export_manifest(only_a, dest, True)
        with pytest.raises(ExportError, match="inside a session"):
            export_manifest(only_a, dest, False)
    assert not (b / "records" / "9999_shot").exists() and not (b / "new").exists()


def test_the_copy_keeps_the_warning_level_free_on_the_data_disk(
    tmp_path: Path, data: tuple[Path, list[RecordSummary]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """data-write 4: a copy on the disk of the data root must leave 10 GB free (the warning
    level), so that the running session can still arm (2 GB). The default export folder
    (<data root>/exports/...) does not exist yet: its nearest existing folder counts."""
    root, records = data
    usage = namedtuple("usage", "total used free")
    free = 5 * 2**30  # 5 GB: more than 256 MiB + the copy, less than 10 GB
    monkeypatch.setattr(export_mod.shutil, "disk_usage", lambda p: usage(10**12, 0, free))
    with pytest.raises(ExportError, match="10.00 GB must stay free"):
        export_manifest(records, root / "exports" / "2026-12-22_100000_export", True)
    # Another disk (another device number): 256 MiB is enough.
    real_stat = Path.stat
    other = tmp_path / "other"
    other.mkdir()

    def stat(self: Path, *args: Any, **kwargs: Any) -> Any:
        st = real_stat(self, *args, **kwargs)
        if self == other:
            return os.stat_result((*st[:2], st.st_dev + 1, *st[3:]))
        return st

    monkeypatch.setattr(Path, "stat", stat)
    result = export_manifest(records, other / "export", True)
    assert result.count == len(records)


def test_one_unreadable_file_skips_only_its_record(
    tmp_path: Path, data: tuple[Path, list[RecordSummary]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """data-write 5: a file that another program has open (antivirus) does not stop the copy
    of the other records."""
    _root, records = data
    bad = records[0]
    real = shutil.copy2

    def copy2(src: Any, dst: Any, *args: Any, **kwargs: Any) -> Any:
        if Path(src).parent == bad.folder and Path(src).name == "labels.json":
            raise PermissionError(13, "locked by another program", str(src))
        return real(src, dst, *args, **kwargs)

    monkeypatch.setattr(export_mod.shutil, "copy2", copy2)
    dest = tmp_path / "exp"
    result = export_manifest(records, dest, True)
    assert result.count == len(records) - 1
    assert [s.record for s in result.skipped] == [bad]
    assert "not copied" in result.skipped[0].text
    copy = dest / bad.session_folder.name / "records" / bad.folder.name
    assert not copy.exists()  # no part of the record stays


def test_the_files_of_a_damaged_record_are_not_copied(
    tmp_path: Path, data: tuple[Path, list[RecordSummary]]
) -> None:
    _root, records = data
    (records[1].folder / "labels.json").write_text("{", encoding="utf-8")
    dest = tmp_path / "exp"
    result = export_manifest(records, dest, True)
    assert [s.record for s in result.skipped] == [records[1]]
    copy = dest / records[1].session_folder.name / "records" / records[1].folder.name
    assert not copy.exists()
