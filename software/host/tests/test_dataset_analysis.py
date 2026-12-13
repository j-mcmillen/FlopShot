"""The shot data in the data set index (flopshot.dataset.analysis_index and index; issue #92;
shot record format, sections 12.2 and 12.10)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from conftest import EXAMPLE
from dataset_rig import (
    add_analysis,
    add_missed,
    add_shot,
    analysis_json,
    make_session,
    snapshot,
    value_object,
    write_json,
)

from flopshot.dataset import analysis_index as ai
from flopshot.dataset.analysis_index import (
    NO_ANALYSIS,
    analysis_signature,
    manifest_analysis,
    mean_and_sd,
    read_record_analysis,
    shot_data_stats,
)
from flopshot.dataset.index import DataIndex
from flopshot.dataset.shotdata import KEY_NAMES
from flopshot.storage.results import best_result, write_analysis_file

ONE_CAMERA = {
    "result": "partial",
    "cameras_used": ["a"],
    "shot": {
        "ball_speed_mps": value_object(51.7, "estimated", 0.58, "radius"),
        "vla_deg": value_object(18.4, "estimated", 0.65, "radius"),
        "hla_deg": value_object(2.9, "estimated", 0.49, "radius"),
        "club_speed_mps": value_object(37.6, "estimated", 0.54, "ball_depth"),
    },
}


# ---------------------------------------------------------------- one record


def test_example_record_has_its_shot_data() -> None:
    index = DataIndex(EXAMPLE.parent)
    (s,) = index.sessions()
    (r,) = index.records([s.folder])
    a = r.analysis
    assert a.files == ("analysis.json",) and a.notes == () and a.has_result
    d = r.shot_data
    assert (d.result, d.run, d.origin, d.analysis_version, d.file) == (
        "ok",
        1,
        "live",
        "0.5.0",
        "analysis.json",
    )
    assert d.cameras_used == ("a", "b") and not d.one_camera
    assert d.flags == ("movement_not_known", "level_not_confirmed")
    assert a.flag_texts[1] == "The fixture was on the mat. Nobody confirmed that the mat is level."
    ball = d.value("ball_speed_mps")
    assert (ball.value, ball.status, ball.confidence) == (52.3, "measured", 1.0)
    spin = d.value("spin_rate_rpm")
    assert (spin.status, spin.confidence, spin.low_confidence) == ("estimated", 0.72, True)
    assert d.value("spin_axis_deg").status == "none"
    assert index.problems == []


def test_no_result_file_is_normal(tmp_path: Path) -> None:
    s = make_session(tmp_path)
    add_shot(s, 1)
    add_missed(s, 2)
    index = DataIndex(tmp_path)
    shot, missed = index.records([s])
    for r in (shot, missed):
        assert r.analysis is NO_ANALYSIS
        assert r.shot_data.result is None and r.shot_data.headline == "No shot data"
        assert r.analysis.files == () and r.analysis.result_word == "none"
    assert index.problems == []


def test_a_missed_record_never_reads_a_result(tmp_path: Path) -> None:
    """The analysis writes a result only for a shot record (section 12.1)."""
    s = make_session(tmp_path)
    m = add_missed(s, 1)
    write_json(m / "analysis.json", analysis_json(1))
    (r,) = DataIndex(tmp_path).records([s])
    assert r.kind == "missed" and r.analysis is NO_ANALYSIS


def test_the_best_result_is_the_highest_version_then_the_highest_run(tmp_path: Path) -> None:
    s = make_session(tmp_path)
    one = add_shot(s, 1)
    add_analysis(one, 1, analysis_version="0.5.0")
    add_analysis(one, 2, analysis_version="0.7.0", result="partial")
    add_analysis(one, 3, analysis_version="0.6.0")
    two = add_shot(s, 2)
    add_analysis(two, 1, analysis_version="0.5.0")
    add_analysis(two, 2, analysis_version="0.5.0", origin="replay")
    r1, r2 = DataIndex(tmp_path).records([s])
    assert (r1.shot_data.file, r1.shot_data.run, r1.shot_data.result) == (
        "analysis_2.json",
        2,
        "partial",
    )
    assert r1.analysis.files == ("analysis.json", "analysis_2.json", "analysis_3.json")
    assert (r2.shot_data.file, r2.shot_data.origin) == ("analysis_2.json", "replay")
    for folder, r in ((one, r1), (two, r2)):  # the same choice as the rule of the storage
        best = best_result(folder).file
        assert best is not None and best.path.name == r.shot_data.file


def test_a_damaged_result_file_does_not_skip_the_record(tmp_path: Path) -> None:
    s = make_session(tmp_path)
    bad = add_shot(s, 1)
    (bad / "analysis.json").write_text("{not json", encoding="utf-8")
    other = add_shot(s, 2)
    write_json(other / "analysis.json", {"format": "other"})
    later = add_shot(s, 3)
    add_analysis(later, 1)
    add_analysis(later, 2, format_version=99)
    no_version = add_shot(s, 4)
    add_analysis(no_version, 1, analysis_version="")
    odd = add_shot(s, 5)
    odd_fields = {"shot": "text", "quality": None, "cameras_used": 7, "run": "x"}
    write_json(odd / "analysis.json", analysis_json(5) | odd_fields)
    index = DataIndex(tmp_path)
    recs = index.records([s])
    assert [r.number for r in recs] == [1, 2, 3, 4, 5]
    assert index.problems == []  # a damaged result is not a damaged record
    r1, r2, r3, r4, r5 = recs
    assert r1.shot_data.result is None and r1.analysis.files == ("analysis.json",)
    assert r1.analysis.notes == ("analysis.json cannot be read (JSONDecodeError)",)
    assert r1.shot_data.headline == "No shot data: analysis.json cannot be read (JSONDecodeError)"
    assert r2.shot_data.result is None and "cannot be read (ValueError)" in r2.analysis.notes[0]
    assert r3.shot_data.result == "ok" and r3.shot_data.file == "analysis.json"
    assert r3.analysis.notes[0].startswith("later format: analysis_2.json")
    assert r4.shot_data.result is None and "not a version number" in r4.analysis.notes[0]
    assert r5.shot_data.result == "ok" and r5.shot_data.run is None
    assert all(v.status == "none" for v in r5.shot_data.values)
    assert str(tmp_path) not in " ".join(n for r in recs for n in r.analysis.notes)


def test_the_index_does_not_read_truth_json_or_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = make_session(tmp_path)
    one = add_shot(s, 1)
    add_analysis(one)
    write_json(one / "truth.json", {"shot": {"ball_speed_mps": 99.0}})
    before = snapshot(tmp_path)
    opened: list[str] = []
    real_bytes, real_text = Path.read_bytes, Path.read_text
    monkeypatch.setattr(Path, "read_bytes", lambda p: opened.append(p.name) or real_bytes(p))
    monkeypatch.setattr(
        Path, "read_text", lambda p, *a, **k: opened.append(p.name) or real_text(p, *a, **k)
    )
    (r,) = DataIndex(tmp_path).records([s])
    assert r.shot_data.value("ball_speed_mps").value == 52.3
    assert sorted(set(opened)) == ["analysis.json", "labels.json", "session.json", "shot.json"]
    monkeypatch.undo()
    assert snapshot(tmp_path) == before


# ---------------------------------------------------------------- a result that arrives later


def test_refresh_finds_a_result_that_arrives_after_the_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The live analysis writes analysis.json after the record folder is complete; the replay
    tool adds analysis_<n>.json later. Only the record that got a file is read again."""
    s = make_session(tmp_path)
    one, two = add_shot(s, 1), add_shot(s, 2)
    add_missed(s, 3)
    index = DataIndex(tmp_path)
    assert [r.shot_data.result for r in index.records([s])] == [None, None, None]

    import flopshot.dataset.index as ix

    calls: list[int] = []
    real = ix._summarise
    monkeypatch.setattr(ix, "_summarise", lambda *a: calls.append(a[2]) or real(*a))
    index.refresh(s)
    assert calls == []  # nothing changed

    # The live analysis, with the write rule of the format (a temporary file, then a link).
    write_analysis_file(two, lambda run: analysis_json(2, run, origin="live"))
    assert [r.shot_data.result for r in index.records([s])] == [None, None, None]  # the cache
    index.refresh(s)
    assert calls == [2]
    assert [r.shot_data.result for r in index.records([s])] == [None, "ok", None]
    assert index.record(s, 2, "shot").shot_data.file == "analysis.json"

    # The replay tool adds a newer result later.
    write_analysis_file(
        two, lambda run: analysis_json(2, run, origin="replay", analysis_version="0.6.0")
    )
    add_analysis(one, 1, result="failed")
    index.refresh(s)
    assert sorted(calls) == [1, 2, 2]
    r1, r2, _ = index.records([s])
    assert (r1.shot_data.result, r1.shot_data.error) == ("failed", "No moving ball image.")
    assert (r2.shot_data.file, r2.shot_data.origin, r2.shot_data.analysis_version) == (
        "analysis_2.json",
        "replay",
        "0.6.0",
    )
    index.refresh(s)
    assert sorted(calls) == [1, 2, 2]  # stable again


def test_a_new_index_and_read_threads_give_the_same_shot_data(tmp_path: Path) -> None:
    s = make_session(tmp_path)
    for n in range(1, 81):
        folder = add_shot(s, n)
        if n % 3:
            add_analysis(folder, 1, **(ONE_CAMERA if n % 2 else {}))
    one = DataIndex(tmp_path).records([s])
    four = DataIndex(tmp_path, read_threads=4).records([s])
    assert one == four
    assert sum(1 for r in one if r.shot_data.result is None) == 26
    assert sum(1 for r in one if r.shot_data.one_camera) == 27


def test_a_result_file_that_cannot_be_opened_now_is_read_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Windows: a sharing violation on analysis.json. The record is in the list at once (no
    shot data), and the next read has the shot data although no file changed."""
    s = make_session(tmp_path)
    add_analysis(add_shot(s, 1))
    index = DataIndex(tmp_path)
    real_text, real_open = Path.read_text, Path.open
    state = {"locked": True}

    def locked() -> PermissionError:
        return PermissionError(32, "The process cannot access the file (sharing violation)")

    def read_text(self: Path, *a: object, **k: object) -> str:
        if state["locked"] and self.name == "analysis.json":
            raise locked()
        return real_text(self, *a, **k)

    def open_(self: Path, *a: object, **k: object) -> object:
        if state["locked"] and self.name == "analysis.json":
            raise locked()
        return real_open(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", read_text)
    monkeypatch.setattr(Path, "open", open_)
    (r,) = index.records([s])
    assert r.shot_data.result is None and r.analysis.transient
    assert "cannot be read" in (r.shot_data.error or "")
    state["locked"] = False
    (r,) = index.records([s])  # no refresh: the index reads the session again by itself
    assert r.shot_data.result == "ok" and not r.analysis.transient


def test_analysis_signature(tmp_path: Path) -> None:
    s = make_session(tmp_path)
    one = add_shot(s, 1)
    assert analysis_signature(one) == ()
    assert analysis_signature(one / "none") is None
    add_analysis(one)
    (one / "analysis_1.json").write_text("{}", encoding="utf-8")  # not a result file name
    (one / "analysis.json.1234abcd.tmp").write_text("{}", encoding="utf-8")
    sig = analysis_signature(one)
    assert sig is not None and [item[0] for item in sig] == ["analysis.json"]
    add_analysis(one, 2)
    sig2 = analysis_signature(one)
    assert sig2 is not None and [item[0] for item in sig2] == ["analysis.json", "analysis_2.json"]
    assert sig2[0] == sig[0]


def test_read_record_analysis_of_a_folder_that_is_gone(tmp_path: Path) -> None:
    assert read_record_analysis(tmp_path / "0001_shot") is NO_ANALYSIS


# ---------------------------------------------------------------- manifest object


def test_manifest_analysis() -> None:
    a = read_record_analysis(EXAMPLE / "records" / "0001_shot")
    m = manifest_analysis(a)
    assert m is not None
    assert list(m) == [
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
    assert (m["file"], m["result"], m["run"], m["origin"], m["analysis_version"]) == (
        "analysis.json",
        "ok",
        1,
        "live",
        "0.5.0",
    )
    assert m["cameras_used"] == ["a", "b"] and m["error"] is None
    assert m["flags"] == ["movement_not_known", "level_not_confirmed"]
    assert tuple(m["shot"]) == KEY_NAMES
    assert m["shot"]["ball_speed_mps"] == {"value": 52.3, "status": "measured", "confidence": 1.0}
    assert m["shot"]["spin_axis_deg"] == {"value": None, "status": "none", "confidence": None}
    json.dumps(m, allow_nan=False)
    assert manifest_analysis(NO_ANALYSIS) is None


# ---------------------------------------------------------------- statistics


def test_mean_and_sd() -> None:
    assert mean_and_sd([]) == (None, None)
    assert mean_and_sd([4.0]) == (4.0, None)
    mean, sd = mean_and_sd([2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0])
    assert mean == 5.0 and sd == pytest.approx(2.13809, abs=1e-5)  # divisor n - 1


def test_shot_data_stats(tmp_path: Path) -> None:
    s = make_session(tmp_path)
    for n, speed in ((1, 50.0), (2, 52.0), (3, 54.0)):
        add_analysis(add_shot(s, n), shot={"ball_speed_mps": value_object(speed)})
    add_analysis(add_shot(s, 4), **ONE_CAMERA)
    add_analysis(add_shot(s, 5), result="failed")
    add_shot(s, 6)
    damaged = add_shot(s, 7)
    (damaged / "analysis.json").write_text("[]", encoding="utf-8")
    recs = DataIndex(tmp_path).records([s])
    st = shot_data_stats(recs)
    assert (st.results_ok, st.results_partial, st.results_failed, st.results_none) == (3, 1, 1, 2)
    assert st.one_camera == 1
    ball = st.key("ball_speed_mps")
    assert (ball.measured, ball.estimated, ball.mean, ball.sd) == (3, 1, 52.0, 2.0)
    hla = st.key("hla_deg")  # estimated in each result of the example
    assert (hla.measured, hla.estimated, hla.mean, hla.sd) == (0, 4, None, None)
    axis = st.key("spin_axis_deg")
    assert (axis.measured, axis.estimated, axis.mean, axis.sd) == (0, 0, None, None)
    club = st.key("club_speed_mps")
    assert (club.measured, club.estimated, club.sd) == (3, 1, 0.0)
    assert [k.key for k in st.keys] == list(KEY_NAMES)
    empty = shot_data_stats([])
    assert empty == ai.ShotDataStats() and empty.key("vla_deg").mean is None


def test_copy_of_a_record_keeps_the_shot_data(tmp_path: Path) -> None:
    """A copy of a session folder gives the same shot data (the index keeps no path of it)."""
    s = make_session(tmp_path / "a")
    add_analysis(add_shot(s, 1))
    copy = tmp_path / "b" / s.name
    shutil.copytree(s, copy)
    (r1,) = DataIndex(tmp_path / "a").records([s])
    (r2,) = DataIndex(tmp_path / "b").records([copy])
    assert r1.analysis == r2.analysis
