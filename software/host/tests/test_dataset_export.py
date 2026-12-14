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
from dataset_rig import (
    ONE_CAMERA_RESULT,
    add_analysis,
    add_missed,
    add_shot,
    analysis_json,
    make_session,
    snapshot,
    value_object,
    write_json,
)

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


# ---------------------------------------------------------------- shot data (issue #92)

ANALYSIS_KEYS = [
    "file",
    "result",
    "run",
    "origin",
    "analysis_version",
    "cameras_used",
    "error",
    "flags",
    "shot",
]
SHOT_KEYS = [
    "ball_speed_mps",
    "vla_deg",
    "hla_deg",
    "club_speed_mps",
    "spin_rate_rpm",
    "spin_axis_deg",
]


@pytest.fixture
def results(tmp_path: Path) -> tuple[Path, list[RecordSummary]]:
    """One session: record 1 with two results (the second is the best one), record 2 with a
    result from one camera, record 3 with a failed result, record 4 without a result, record
    5 with a damaged result file, record 6 a missed-shot record."""
    root = tmp_path / "data"
    root.mkdir()
    s = make_session(root, "results")
    one = add_shot(s, 1, payload=True)
    add_analysis(one, 1, analysis_version="0.5.0")
    add_analysis(one, 2, analysis_version="0.6.0", origin="replay")
    (one / "analysis_3.json.1234abcd.tmp").write_text("x", encoding="utf-8")
    add_analysis(add_shot(s, 2), **ONE_CAMERA_RESULT)
    add_analysis(add_shot(s, 3), result="failed")
    add_shot(s, 4)
    (add_shot(s, 5) / "analysis.json").write_text("{not json", encoding="utf-8")
    add_missed(s, 6)
    return root, DataIndex(root).records([s])


def _check_lines(lines: list[dict[str, Any]], path: Any) -> None:
    """The shot data of the six records of ``results``. ``path(text)``: the path of a file of
    the manifest on the disk."""
    assert [x["record"] for x in lines] == [1, 2, 3, 4, 5, 6]
    one, two, three, four, five, missed = lines
    a = one["analysis"]
    assert list(a) == ANALYSIS_KEYS and list(a["shot"]) == SHOT_KEYS
    assert (a["file"], a["result"], a["run"], a["origin"], a["analysis_version"]) == (
        "analysis_2.json",
        "ok",
        2,
        "replay",
        "0.6.0",
    )
    assert a["cameras_used"] == ["a", "b"] and a["error"] is None
    assert a["flags"] == ["movement_not_known", "level_not_confirmed"]
    assert a["shot"]["ball_speed_mps"] == {"value": 52.3, "status": "measured", "confidence": 1.0}
    assert a["shot"]["hla_deg"] == {"value": -1.6, "status": "estimated", "confidence": 0.87}
    assert a["shot"]["spin_axis_deg"] == {"value": None, "status": "none", "confidence": None}
    files = one["files"]
    assert Path(files["analysis_json"]).name == "analysis_2.json"
    assert [Path(p).name for p in files["analysis_files"]] == ["analysis.json", "analysis_2.json"]
    assert files["analysis_json"] == files["analysis_files"][1]
    for text in files["analysis_files"]:  # the files are there, and the best one has the data
        assert path(text).is_file()
    best = json.loads(path(files["analysis_json"]).read_text("utf-8"))
    assert best["run"] == 2 and best["shot"]["ball_speed_mps"]["value"] == 52.3
    b = two["analysis"]
    assert (b["result"], b["cameras_used"]) == ("partial", ["a"])
    assert b["shot"]["ball_speed_mps"] == {"value": 51.7, "status": "estimated", "confidence": 0.58}
    c = three["analysis"]
    assert (c["result"], c["error"], c["cameras_used"]) == ("failed", "No moving ball image.", [])
    assert all(
        v == {"value": None, "status": "none", "confidence": None} for v in c["shot"].values()
    )
    assert Path(three["files"]["analysis_json"]).name == "analysis.json"
    # No result: null and an empty list. A damaged file is in the list, with no shot data.
    assert four["analysis"] is None and four["files"]["analysis_json"] is None
    assert four["files"]["analysis_files"] == []
    assert five["analysis"] is None and five["files"]["analysis_json"] is None
    assert [Path(p).name for p in five["files"]["analysis_files"]] == ["analysis.json"]
    assert missed["analysis"] is None and missed["files"]["analysis_json"] is None
    assert missed["files"]["analysis_files"] == []


def test_manifest_only_has_the_shot_data(
    tmp_path: Path, results: tuple[Path, list[RecordSummary]]
) -> None:
    root, records = results
    before = snapshot(root)
    result = export_manifest(records, tmp_path / "export", False)
    assert snapshot(root) == before
    assert result.count == 6 and result.with_analysis == 3 and not result.skipped
    lines = read_manifest(result.manifest)
    _check_lines(lines, Path)
    assert Path(lines[0]["files"]["analysis_json"]).is_absolute()
    info = json.loads(result.export_json.read_text("utf-8"))
    assert info["format_version"] == 1 and info["with_analysis"] == 3


def test_copy_mode_has_the_shot_data_and_the_result_files(
    tmp_path: Path, results: tuple[Path, list[RecordSummary]]
) -> None:
    root, records = results
    dest = tmp_path / "export"
    result = export_manifest(records, dest, True)
    assert result.count == 6 and result.with_analysis == 3 and not result.skipped
    lines = read_manifest(result.manifest)
    _check_lines(lines, lambda text: dest / text)
    assert lines[0]["files"]["analysis_json"] == (
        "2026-12-20_143005_results/records/0001_shot/analysis_2.json"
    )
    # Each analysis result file of each record is in the copy, without change. The temporary
    # file of a write that stopped is not.
    copied = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("analysis*"))
    originals = sorted(
        p.relative_to(root).as_posix() for p in root.rglob("analysis*") if p.suffix != ".tmp"
    )
    assert copied == originals and len(copied) == 5
    for name in copied:
        assert (dest / name).read_bytes() == (root / name).read_bytes()


def test_the_export_has_a_result_that_arrived_after_the_index(
    tmp_path: Path, results: tuple[Path, list[RecordSummary]]
) -> None:
    """The index read record 4 without a result. The analysis then wrote one. The export reads
    the files of the record, thus the line has the shot data."""
    root, records = results
    assert records[3].shot_data.result is None
    add_analysis(records[3].folder, 1)
    for copy in (False, True):
        result = export_manifest(records, tmp_path / f"export-{copy}", copy)
        line = read_manifest(result.manifest)[3]
        assert line["record"] == 4 and line["analysis"]["result"] == "ok"
        assert result.with_analysis == 4


def test_the_export_of_a_session_contains_the_shot_data_of_each_record(tmp_path: Path) -> None:
    """Complete when (issue #92): the export of a session contains the shot data of each
    record."""
    root = tmp_path / "data"
    root.mkdir()
    s = make_session(root, "all")
    speeds = {n: 40.0 + n for n in range(1, 13)}
    for n, speed in speeds.items():
        folder = add_shot(s, n)
        add_analysis(folder, shot={"ball_speed_mps": {"value": speed, "status": "measured"}})
    records = DataIndex(root).records([s])
    for copy in (False, True):
        result = export_manifest(records, tmp_path / f"export-{copy}", copy)
        lines = read_manifest(result.manifest)
        assert result.with_analysis == len(lines) == 12
        assert {x["record"]: x["analysis"]["shot"]["ball_speed_mps"]["value"] for x in lines} == (
            speeds
        )
        for x in lines:
            assert x["analysis"]["shot"]["ball_speed_mps"]["confidence"] is None  # not in the file
            assert list(x["analysis"]["shot"]) == SHOT_KEYS


@pytest.mark.parametrize("copy", [False, True])
def test_a_result_file_with_a_content_that_gives_an_error_keeps_the_record(
    tmp_path: Path,
    results: tuple[Path, list[RecordSummary]],
    copy: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R1: such a file is as a damaged file. The record stays, and ``analysis`` is null."""
    import flopshot.dataset.analysis_index as ai

    real_key = ai.version_key

    def key(text: object) -> object:
        # ``int`` refuses such a text only while the digit limit of the interpreter is on (a
        # library can change it for the process): the test gives the error itself.
        if isinstance(text, str) and len(text) > 4300:
            raise ValueError("Exceeds the limit (4300 digits) for integer string conversion")
        return real_key(text)

    monkeypatch.setattr(ai, "version_key", key)
    root, records = results
    (session,) = (p for p in root.iterdir() if p.is_dir())
    write_json(
        add_shot(session, 7) / "analysis.json", analysis_json(7, analysis_version="1" * 5000)
    )
    (add_shot(session, 8) / "analysis.json").write_text("[" * 200_000, encoding="utf-8")
    records = DataIndex(root).records([session])
    assert [r.number for r in records] == [1, 2, 3, 4, 5, 6, 7, 8]
    result = export_manifest(records, tmp_path / "export", copy)
    assert result.count == 8 and result.with_analysis == 3 and not result.skipped
    lines = read_manifest(result.manifest)
    for line in lines[6:]:
        assert line["analysis"] is None and line["files"]["analysis_json"] is None
        assert [Path(p).name for p in line["files"]["analysis_files"]] == ["analysis.json"]
    if copy:
        copied = tmp_path / "export" / session.name / "records" / "0008_shot" / "analysis.json"
        assert copied.read_text("utf-8") == "[" * 200_000


@pytest.mark.parametrize("copy", [False, True])
def test_the_manifest_has_the_numbers_of_the_file_and_no_path_without_a_result(
    tmp_path: Path, copy: bool
) -> None:
    """R3 (data set export, sections 6.2 and 6.6)."""
    root = tmp_path / "data"
    root.mkdir()
    s = make_session(root, "numbers")
    add_analysis(add_shot(s, 1), **ONE_CAMERA_RESULT)  # the spin rate is ``7300`` in the file
    shot = {
        "ball_speed_mps": value_object(51.70000000000001, confidence=1),
        "vla_deg": value_object(float("nan")),
        "hla_deg": value_object(True),
        "club_speed_mps": value_object("fast"),
    }
    add_analysis(add_shot(s, 2), shot=shot, cameras_used="ab")
    add_analysis(add_shot(s, 3), result="great")  # not a result word of the format
    records = DataIndex(root).records([s])
    dest = tmp_path / "export"
    result = export_manifest(records, dest, copy)
    assert result.count == 3 and result.with_analysis == 2 and not result.skipped
    text = result.manifest.read_text("utf-8").splitlines()
    assert '"spin_rate_rpm":{"value":7300,"status":"estimated","confidence":0.65}' in (
        text[0].replace(" ", "")
    )
    one, two, three = read_manifest(result.manifest)
    assert type(one["analysis"]["shot"]["spin_rate_rpm"]["value"]) is int
    assert type(one["analysis"]["shot"]["ball_speed_mps"]["value"]) is float
    ball = two["analysis"]["shot"]["ball_speed_mps"]
    assert ball == {"value": 51.70000000000001, "status": "measured", "confidence": 1}
    assert type(ball["confidence"]) is int and repr(ball["value"]) == "51.70000000000001"
    none = {"value": None, "status": "none", "confidence": None}
    assert [two["analysis"]["shot"][k] for k in ("vla_deg", "hla_deg", "club_speed_mps")] == (
        [none] * 3
    )
    assert two["analysis"]["cameras_used"] is None  # the file gives no list
    assert one["analysis"]["cameras_used"] == ["a"]
    # No result that the app can read: no path of a best result, but the file is listed.
    assert three["analysis"] is None and three["files"]["analysis_json"] is None
    assert [Path(p).name for p in three["files"]["analysis_files"]] == ["analysis.json"]
    for line in (one, two):
        assert Path(line["files"]["analysis_json"]).name == "analysis.json"
        assert line["files"]["analysis_files"] == [line["files"]["analysis_json"]]
    if copy:
        assert (dest / three["files"]["analysis_files"][0]).is_file()


@pytest.mark.parametrize(
    ("copy", "where"), [(False, "original"), (True, "original"), (True, "copy")]
)
def test_a_result_file_that_cannot_be_read_now_skips_the_record(
    tmp_path: Path,
    results: tuple[Path, list[RecordSummary]],
    monkeypatch: pytest.MonkeyPatch,
    copy: bool,
    where: str,
) -> None:
    """R5 (data set export, section 3): another program has the result file of record 2 open
    (``where``: the file of the data root, or the file of the copy). The export does not write
    ``analysis: null`` for a result that is there: it skips the record."""
    root, records = results
    dest = tmp_path / "export"
    locked_root = root if where == "original" else dest
    real_text = Path.read_text
    reads: list[Path] = []

    def read_text(self: Path, *a: Any, **k: Any) -> str:
        if (
            self.name == "analysis.json"
            and self.parent.name == "0002_shot"
            and self.is_relative_to(locked_root)
        ):
            reads.append(self)
            raise PermissionError(32, "The process cannot access the file (sharing violation)")
        return real_text(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", read_text)
    result = export_manifest(records, dest, copy)
    monkeypatch.undo()
    assert reads  # the test did lock the file
    assert [(s.record.number, s.text) for s in result.skipped] == [
        (2, "OSError: an analysis result file cannot be read now")
    ]
    assert result.count == 5 and result.with_analysis == 2
    lines = read_manifest(result.manifest)
    assert [x["record"] for x in lines] == [1, 3, 4, 5, 6]  # the other records are exported
    assert [x["analysis"] is not None for x in lines] == [True, True, False, False, False]
    info = json.loads(result.export_json.read_text("utf-8"))
    assert (info["count"], info["with_analysis"]) == (5, 2)
    assert info["skipped"] == [
        {
            "session": records[1].session_folder.name,
            "record": 2,
            "kind": "shot",
            "reason": "OSError: an analysis result file cannot be read now",
        }
    ]
    if copy:
        copied = dest / records[1].session_folder.name / "records"
        assert sorted(p.name for p in copied.iterdir()) == [
            "0001_shot",
            "0003_shot",
            "0004_shot",
            "0005_shot",
            "0006_missed",
        ]
    assert (records[1].folder / "analysis.json").is_file()  # the data root did not change
