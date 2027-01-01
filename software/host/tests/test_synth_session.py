"""The session writer of the synthetic shots (task V2-T2, issue #70).

A synthetic session must open as a real session does: the storage reader, the dataset index,
the statistics, the export and the checks of the example session. The truth agrees with
``shot_truth``; the same inputs give the same bytes; the session lock is held while the
writer works.
"""

from __future__ import annotations

import base64
import csv
import fnmatch
import json
import logging
import shutil
import warnings
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest
from helpers import ANALYSIS_FILE_PATTERNS, EXAMPLE

from flopshot.core.checks import run_checks
from flopshot.dataset import (
    DataIndex,
    Filter,
    apply,
    export_manifest,
    session_stats,
    stats_by_session,
    write_csv,
)
from flopshot.dataset.report import build_report
from flopshot.storage import Session, SessionInUseError, read_record, read_session
from flopshot.storage.model import SessionInfo, synthetic_mark
from flopshot.storage.reader import read_session_info
from flopshot.storage.tee import _recent_settings
from flopshot.synth import (
    CameraModel,
    FlashPattern,
    ShotSpec,
    pattern_around_launch,
    place_unit,
    shot_truth,
    stereo_rig,
)
from flopshot.synth import cli as synth_cli
from flopshot.synth.session import RecordSpec, SessionSpec, SynthSession, write_session
from flopshot.synth.truth import (
    FORMAT_TRUTH,
    TRUTH_FORMAT_VERSION,
    TRUTH_JSON,
    read_truth,
    truth_json,
)

#: A small camera (320 x 200) with the view of the nominal camera: the tests stay fast.
SMALL = CameraModel(
    fx_px=1333.3 / 4, fy_px=1333.3 / 4, cx_px=159.5, cy_px=99.5, width_px=320, height_px=200
)
START = datetime(2026, 12, 20, 19, 30, 5, tzinfo=UTC)
CLUB_TRUTH = {"club_head": {"speed_mps": 44.0, "path_deg": 1.5, "visible": [True, False]}}


def small_spec(seed: int = 3, *, noise: bool = True) -> SessionSpec:
    """Three shots: equal intervals; flash offsets and a club truth; a unit that moved."""
    rig = stereo_rig(0.10, camera=SMALL)
    geometry = place_unit(0.6)
    moved = place_unit(0.55, height_m=0.12, along_m=0.02)
    s1 = ShotSpec(60.0, 12.0, 2.5, 20_000_000.0, spin_rate_rpm=3000, spin_axis_deg=5.0)
    s2 = ShotSpec(
        48.0, 18.0, -1.5, 35_000_000.0, spin_rate_rpm=6500, spin_axis_deg=-8.0, club_speed_mps=36.5
    )
    s3 = ShotSpec(66.0, 10.0, 0.5, 50_000_000.0, spin_rate_rpm=2500, spin_axis_deg=0.0)
    offsets = FlashPattern(first_us=34_998_800, offsets_us=(0, 1500, 2700, 4200), width_us=12)
    items = (
        RecordSpec(
            s1,
            pattern_around_launch(s1.launch_us, before=1, after=2),
            club="DR",
            player="Synth",
            noise=noise,
        ),
        RecordSpec(s2, offsets, club="7i", player="Synth", objects_truth=CLUB_TRUTH, noise=noise),
        RecordSpec(
            s3,
            pattern_around_launch(s3.launch_us, before=2, after=3),
            geometry=moved,
            club="DR",
            noise=noise,
        ),
    )
    return SessionSpec(rig, geometry, items, seed=seed, name="synth-test", start_utc=START)


@pytest.fixture(scope="module")
def written(tmp_path_factory: pytest.TempPathFactory) -> SynthSession:
    root = tmp_path_factory.mktemp("synth") / "data"
    return write_session(small_spec(), root)


# ---------------------------------------------------------------- the storage reader


def test_the_storage_reader_reads_the_session_without_warnings(
    written: SynthSession, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        data = read_session(written.folder)
        records = [read_record(ref.path, load_images=True) for ref in data.records]
    assert not caplog.records, [r.getMessage() for r in caplog.records]
    assert data.partial == [] and data.bad_event_lines == 0 and data.orphans == []
    assert [r.number for r in data.records] == [1, 2, 3]
    assert data.info.end_utc is not None
    assert data.info.counts.shots == 3 and data.info.counts.passed == 3
    assert [e["type"] for e in data.events] == [
        "session_start",
        "controller",
        "record",
        "record",
        "record",
        "session_end",
    ]
    assert not any(e["type"] == "error" for e in data.events)
    for rec in records:
        assert rec.session_id == data.info.session_id == written.session_id
        assert rec.verdict == "pass", rec.checks
        assert rec.radar.status == "ok" and rec.radar.samples is not None
        for cam in ("a", "b"):
            camera = rec.cameras[cam]
            assert camera.status == "ok"
            (frame,) = camera.frames
            assert frame.encoding == "png-gray8" and frame.file == f"cam_{cam}_0.png"
            image = frame.image
            assert isinstance(image, np.ndarray) and image.dtype == np.uint8
            assert image.shape == (200, 320) == (frame.height, frame.width)
            assert rec.camera_settings[cam]["mode"] == "trigger"
        assert rec.labels.history and rec.labels.history[0].source == "capture"


def test_session_json_has_the_synthetic_mark(written: SynthSession) -> None:
    info = read_session_info(written.folder)
    assert info.synthetic == {"generator": "flopshot-synth", "version": info.app.version, "seed": 3}
    raw = json.loads((written.folder / "session.json").read_text(encoding="utf-8"))
    assert synthetic_mark(raw) == info.synthetic
    # An older session (no field) and a session with another value are real sessions.
    example = read_session_info(EXAMPLE)
    assert example.synthetic is None
    assert synthetic_mark({"synthetic": None}) is None
    assert synthetic_mark({"synthetic": True}) is None
    assert SessionInfo.from_json(raw).to_json() == raw


def test_a_rewrite_of_session_json_keeps_the_mark(tmp_path: Path, written: SynthSession) -> None:
    folder = tmp_path / written.folder.name
    shutil.copytree(written.folder, folder)
    session = Session.open(folder)
    session.set_players(["Someone"])
    session.end()
    info = read_session_info(folder)
    assert info.synthetic is not None and info.players == ["Someone"]


# ---------------------------------------------------------------- the record files


def _s24(text: str) -> np.ndarray:
    raw = np.frombuffer(base64.b64decode(text), dtype=np.uint8).reshape(-1, 3).astype(np.int32)
    value = raw[:, 0] | (raw[:, 1] << 8) | (raw[:, 2] << 16)
    return np.where(value >= 1 << 23, value - (1 << 24), value)


def validate_record(record_dir: Path, session: dict) -> None:
    """The checks of the example session (test_basics.py) on one record."""
    lines = (record_dir / "link.txt").read_text(encoding="utf-8").splitlines()
    records = [json.loads(line[1:]) for line in lines if line.startswith("@")]
    shot, chunks, end = records[0], [r for r in records if r["t"] == "radar"], records[-1]
    assert shot["t"] == "shot" and end["t"] == "shot_end"
    assert len(chunks) == shot["radar"]["chunks"] == end["chunks"]
    dets = [r for r in records if r["t"] == "shot_det"]
    assert len(dets) == shot["radar"]["det_chunks"] == end["det_chunks"]
    assert all(0 <= v <= 9999.99 for d in dets for v in d["v"])
    assert [c["seq"] for c in chunks] == list(range(len(chunks)))
    q = np.concatenate([_s24(c["q"]) for c in chunks])
    i = np.concatenate([_s24(c["i"]) for c in chunks])
    radar = np.load(record_dir / "radar.npy")
    assert radar.dtype == np.dtype("<i4") and radar.shape == (shot["radar"]["n"], 2)
    np.testing.assert_array_equal(radar[:, 0], q)
    np.testing.assert_array_equal(radar[:, 1], i)

    data = json.loads((record_dir / "shot.json").read_text(encoding="utf-8"))
    labels = json.loads((record_dir / "labels.json").read_text(encoding="utf-8"))
    assert data["format"] == "flopshot-record" and data["format_version"] == 1
    assert labels["format"] == "flopshot-labels" and labels["format_version"] == 1
    assert data["session_id"] == session["session_id"]
    assert data["controller_record"] == shot
    for cam in ("a", "b"):
        frames = data["cameras"][cam]["frames"]
        triggers = data["controller_record"]["camera_trigger_us"]
        assert [f["frame"] for f in frames] == list(range(len(triggers)))
        for frame, trigger in zip(frames, triggers, strict=True):
            assert frame["trigger_us"] == trigger
            assert (record_dir / frame["file"]).is_file()
    required = [r for r in data["checks"]["results"] if r["required"]]
    verdict = "pass" if all(r["pass"] for r in required) else "fail"
    assert data["checks"]["verdict"] == verdict == "pass"


def test_each_record_has_the_files_of_a_real_record(written: SynthSession) -> None:
    session = json.loads((written.folder / "session.json").read_text(encoding="utf-8"))
    example = sorted(p.name for p in (EXAMPLE / "records/0001_shot").iterdir())
    record_files = [
        n for n in example if not any(fnmatch.fnmatch(n, p) for p in ANALYSIS_FILE_PATTERNS)
    ]
    for rec in written.records:
        names = sorted(p.name for p in rec.path.iterdir())
        assert names == sorted([*record_files, TRUTH_JSON])
        validate_record(rec.path, session)
    # link.log: the hello record and all shot lines, in time order (format section 6.3).
    rows = [
        line.split("\t")
        for line in (written.folder / "link.log").read_text(encoding="utf-8").splitlines()
    ]
    assert all(len(row) == 3 and row[1] in ("<", ">") for row in rows)
    times = [row[0] for row in rows]
    assert times == sorted(times)
    shot_lines = [
        ln
        for rec in written.records
        for ln in (rec.path / "link.txt").read_text(encoding="utf-8").splitlines()
    ]
    assert [row[2] for row in rows[1:]] == shot_lines
    assert json.loads(rows[0][2][1:])["t"] == "hello"


def test_the_checks_of_the_app_agree_with_the_record(written: SynthSession) -> None:
    """The checks come from the app code: run them again on the files."""
    from flopshot.core.checks import ChecksInput, FrameInput

    for rec in written.records:
        r = read_record(rec.path, load_images=True)
        again = run_checks(
            ChecksInput(
                controller_record=r.controller_record,
                frames_a=[FrameInput("ok", f.image) for f in r.cameras["a"].frames],
                frames_b=[FrameInput("ok", f.image) for f in r.cameras["b"].frames],
                radar_status=r.radar.status,
                radar_missing=r.radar.missing,
                mic_distance_m=1.0,
                radar_chunks_expected=r.radar.chunks_expected,
                radar_chunks_received=r.radar.chunks_received,
            )
        )
        assert dict(again) == r.checks


def test_the_text_of_the_detection_check_does_not_change(written: SynthSession) -> None:
    """The ``files`` hashes of ``synth/sets/manifest.json`` are of the exact bytes of each
    ``shot.json``: another text makes them wrong (issue #498). Do not correct the texts here
    without new hashes in the manifest."""
    texts = [
        r["text"]
        for rec in written.records
        for r in (read_record(rec.path).checks or {})["results"]
        if r["name"] == "detection_before_impact"
    ]
    assert texts == [
        "The radar detected the shot 2.2 ms before the impact.",
        "The radar detected the shot 2.2 ms before the impact.",
        "The radar detected the shot 3.5 ms before the impact.",
    ]


def test_the_flash_times_are_the_times_of_the_renderer(written: SynthSession) -> None:
    spec = small_spec()
    for rec, item in zip(written.records, spec.items, strict=True):
        flashes = item.pattern.flashes()
        starts = [f.start_us for f in flashes]
        data = json.loads((rec.path / "shot.json").read_text(encoding="utf-8"))
        ctrl = data["controller_record"]
        assert ctrl["flash_us"] == starts == list(rec.flash_us)
        assert ctrl["frame_flash_us"] == [starts]
        assert ctrl["flash"]["width_us"] == item.pattern.width_us
        assert ctrl["flags"]["flashes_in_exposure"] is True
        for cam in ("a", "b"):
            assert data["cameras"][cam]["frames"][0]["flash_us"] == starts
        truth = read_truth(rec.path)
        assert truth["times"]["flash_us"] == starts
        assert [f["start_us"] for f in truth["flashes"]] == starts
        assert [f["t_us"] for f in truth["flashes"]] == [f.t_us for f in flashes]
        assert data["settings"]["controller"]["flash_count"] == len(starts)
    # The pattern with offsets (controller-link.md section 7.7, flash_offsets_us).
    data = json.loads((written.records[1].path / "shot.json").read_text(encoding="utf-8"))
    assert data["controller_record"]["flash"]["offsets_us"] == [0, 1500, 2700, 4200]
    assert data["settings"]["controller"]["flash_offsets_us"] == [0, 1500, 2700, 4200]


# ---------------------------------------------------------------- truth.json


def test_truth_json_agrees_with_shot_truth(written: SynthSession) -> None:
    spec = small_spec()
    for rec, item in zip(written.records, spec.items, strict=True):
        geometry = item.geometry or spec.geometry
        expected = shot_truth(item.shot, geometry, spec.rig, item.pattern)
        t = read_truth(rec.path)
        assert t["format"] == FORMAT_TRUTH and t["format_version"] == TRUTH_FORMAT_VERSION
        assert t["record"] == rec.number and t["session_id"] == written.session_id
        d = expected.data
        assert t["shot"]["ball_speed_mps"] == d.ball_speed_mps
        assert t["shot"]["vla_deg"] == d.vla_deg and t["shot"]["hla_deg"] == d.hla_deg
        assert t["shot"]["spin_rate_rpm"] == d.spin_rate_rpm
        assert t["shot"]["spin_axis_deg"] == d.spin_axis_deg
        assert t["shot"]["club_speed_mps"] == item.shot.club_speed_mps
        assert t["shot"]["ball_speed_mps"] == pytest.approx(item.shot.ball_speed_mps, abs=1e-9)
        assert t["shot"]["vla_deg"] == pytest.approx(item.shot.vla_deg, abs=1e-9)
        assert t["shot"]["hla_deg"] == pytest.approx(item.shot.hla_deg, abs=1e-9)
        assert t["shot"]["spin_rate_rpm"] == pytest.approx(item.shot.spin_rate_rpm, abs=1e-6)
        assert t["times"]["launch_us"] == item.shot.launch_us
        assert t["ball_at_rest"]["position_unit_m"] == expected.p0_unit_m.tolist()
        assert t["ball_at_rest"]["position_fixture_m"] == list(item.shot.ball_fixture_m)
        assert t["geometry"]["R_unit_fixture"] == geometry.R_unit_fixture.tolist()
        assert t["geometry"]["t_unit_fixture"] == geometry.t_unit_fixture.tolist()
        assert t["geometry"]["distance_m"] == geometry.distance_m
        assert t["rig"]["R_unit_cam_b"] == spec.rig.R_unit_cam_b.tolist()
        assert t["rig"]["t_unit_cam_b"] == spec.rig.t_unit_cam_b.tolist()
        assert t["rig"]["cameras"]["a"]["fx_px"] == SMALL.fx_px
        assert t["launch"]["v_target_mps"] == expected.v_target_mps.tolist()
        assert t["launch"]["omega_target_radps"] == expected.omega_target_radps.tolist()
        assert len(t["flashes"]) == len(expected.flashes)
        for f, e in zip(t["flashes"], expected.flashes, strict=True):
            assert f["at_rest"] == e.at_rest
            assert f["p_unit_m"] == e.p_unit_m.tolist()
            assert f["p_target_m"] == e.p_target_m.tolist()
            for cam in ("a", "b"):
                img, ref = f["cameras"][cam], e.images[cam]
                assert img["centre_x_px"] == ref.x_px and img["centre_y_px"] == ref.y_px
                assert img["x"] == ref.outline_x_px and img["r"] == ref.outline_r_px
                assert img["ellipse"]["semi_major_px"] == ref.ellipse.semi_major_px
                assert img["visible"] is ref.visible is True
        for cam in ("a", "b"):
            ref = expected.at_rest_images[cam]
            assert t["ball_at_rest"]["cameras"][cam]["centre_x_px"] == ref.x_px
        assert t["objects"] == (item.objects_truth or {})
        assert t["scene"]["noise_seed"] is not None


def test_truth_json_keys_are_the_keys_of_analysis_json() -> None:
    """Section 12.5 keys in ``shot``; section 12.6 keys in ``times`` and ``ball_at_rest``."""
    example = json.loads((EXAMPLE / "records/0001_shot/analysis.json").read_text(encoding="utf-8"))
    spec = small_spec()
    item = spec.items[0]
    truth = shot_truth(item.shot, spec.geometry, spec.rig, item.pattern)
    t = truth_json(truth, record=1, session_id="x", generator_version="0", seed=None)
    assert list(t["shot"]) == list(example["shot"])
    assert set(t["times"]) <= set(example["times"])
    assert set(t["ball_at_rest"]) <= set(example["ball_at_rest"])
    for cam in ("a", "b"):
        assert set(example["ball_at_rest"]["cameras"][cam]) <= set(
            t["ball_at_rest"]["cameras"][cam]
        )


def test_the_objects_of_truth_json_must_be_json_ready() -> None:
    spec = small_spec()
    item = spec.items[0]
    truth = shot_truth(item.shot, spec.geometry, spec.rig, item.pattern)
    with pytest.raises(TypeError, match="JSON-ready"):
        truth_json(
            truth,
            record=1,
            session_id="x",
            generator_version="0",
            seed=1,
            objects={"club": {"p": np.zeros(3)}},
        )
    ok = truth_json(
        truth,
        record=1,
        session_id="x",
        generator_version="0",
        seed=1,
        objects={"club": {"p": [0.0, 1.0], "hidden": None}},
    )
    assert ok["objects"] == {"club": {"p": [0.0, 1.0], "hidden": None}}


def test_a_later_truth_version_is_refused(tmp_path: Path, written: SynthSession) -> None:
    data = read_truth(written.records[0].path)
    data["format_version"] = TRUTH_FORMAT_VERSION + 1
    (tmp_path / TRUTH_JSON).write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="cannot be read"):
        read_truth(tmp_path)


# ---------------------------------------------------------------- same input, same bytes


def _files(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file() and p.name != "session.lock"
    }


def test_the_same_inputs_give_the_same_bytes(tmp_path: Path, written: SynthSession) -> None:
    again = write_session(small_spec(), tmp_path / "again")
    assert again.folder.name == written.folder.name
    first, second = _files(written.folder), _files(again.folder)
    assert list(first) == list(second)
    for name in first:
        assert first[name] == second[name], name
    other = write_session(small_spec(seed=4), tmp_path / "other")
    third = _files(other.folder)
    assert third["records/0001_shot/cam_a_0.png"] != first["records/0001_shot/cam_a_0.png"]
    assert json.loads(third["session.json"])["session_id"] != written.session_id


def test_frames_without_noise(tmp_path: Path) -> None:
    session = write_session(small_spec(noise=False), tmp_path / "data")
    truth = read_truth(session.records[0].path)
    assert truth["scene"]["noise_seed"] is None


# ---------------------------------------------------------------- the session lock


def test_the_session_lock_is_held_while_the_writer_works(tmp_path: Path) -> None:
    root = tmp_path / "data"
    seen: list[str] = []

    def during(rec) -> None:  # noqa: ANN001
        folder = rec.path.parents[1]
        with pytest.raises(SessionInUseError):
            Session.open(folder)
        summary = DataIndex(root).session(folder)
        assert summary is not None and summary.is_running
        assert not list((folder / "records").glob("*.partial"))
        seen.append(rec.path.name)

    session = write_session(small_spec(), root, on_record=during)
    assert seen == ["0001_shot", "0002_shot", "0003_shot"]
    reopened = Session.open(session.folder)  # the lock is free after the end
    reopened.close()
    assert DataIndex(root).session(session.folder).is_running is False


def test_an_error_leaves_an_open_session_without_the_lock(tmp_path: Path) -> None:
    spec = small_spec()
    late = spec.items[1]
    too_close = RecordSpec(  # its trigger is before the lock-out of the first shot ends
        ShotSpec(50.0, 12.0, 0.0, spec.items[0].shot.launch_us + 300_000.0),
        pattern_around_launch(spec.items[0].shot.launch_us + 300_000.0),
    )
    bad = SessionSpec(
        spec.rig, spec.geometry, (spec.items[0], too_close, late), seed=1, start_utc=START
    )
    root = tmp_path / "data"
    with pytest.raises(ValueError, match="lock-out"):
        write_session(bad, root)
    (folder,) = list(root.iterdir())
    info = read_session_info(folder)
    assert info.end_utc is None and info.synthetic is not None
    Session.open(folder).close()  # not locked


# ---------------------------------------------------------------- the dataset tools


@pytest.fixture
def mixed_root(tmp_path: Path, written: SynthSession) -> Path:
    """A data root with the real example session and the synthetic session."""
    root = tmp_path / "data"
    shutil.copytree(EXAMPLE, root / EXAMPLE.name)
    shutil.copytree(written.folder, root / written.folder.name)
    return root


def test_the_dataset_index_includes_and_marks_the_synthetic_session(mixed_root: Path) -> None:
    index = DataIndex(mixed_root)
    sessions = {s.name: s for s in index.sessions()}
    assert set(sessions) == {"example", "synth-test"}
    assert sessions["synth-test"].synthetic is True and sessions["example"].synthetic is False
    assert sessions["synth-test"].records == 3 and sessions["synth-test"].problems == 0
    assert not sessions["synth-test"].is_running
    records = index.records(s.folder for s in sessions.values())
    assert index.problems == []
    synth = [r for r in records if r.synthetic]
    assert [r.number for r in synth] == [1, 2, 3]
    assert all(r.verdict == "pass" and r.real_shot for r in synth)
    assert [r.club for r in synth] == ["DR", "7i", "DR"]
    real = [r for r in records if not r.synthetic]
    assert [r.session_name for r in real] == ["example"]
    assert apply(records, Filter(synthetic=False)) == real
    assert apply(records, Filter(synthetic=True)) == synth
    assert Filter(synthetic=True).describe() == "synthetic sessions only"


def test_the_statistics_keep_synthetic_sessions_apart(mixed_root: Path, tmp_path: Path) -> None:
    index = DataIndex(mixed_root)
    records = index.records(s.folder for s in index.sessions())
    total = session_stats(records)
    assert total.records == 1 and total.synthetic_excluded == 3 and total.synthetic is False
    assert total.session_name == "example"
    both = session_stats(records, include_synthetic=True)
    assert both.records == 4 and both.synthetic_excluded == 0
    only = session_stats([r for r in records if r.synthetic])
    assert only.records == 3 and only.synthetic is True and only.synthetic_excluded == 0
    per = {s.session_name: s for s in stats_by_session(records)}
    assert per["synth-test"].synthetic and per["synth-test"].shots == 3
    assert not per["example"].synthetic and per["example"].shots == 1
    path = write_csv(list(per.values()), tmp_path / "stats.csv")
    rows = list(csv.DictReader(path.read_text(encoding="utf-8-sig").splitlines()))
    assert {r["session"]: r["synthetic"] for r in rows} == {"example": "no", "synth-test": "yes"}
    html = build_report([*per.values(), total], records)
    assert "synth-test (synthetic)" in html
    assert "3 records of synthetic sessions are not in the statistics" in html


def test_the_export_marks_synthetic_records(mixed_root: Path, tmp_path: Path) -> None:
    index = DataIndex(mixed_root)
    records = index.records(s.folder for s in index.sessions())
    result = export_manifest(records, tmp_path / "export", copy_files=True)
    lines = [json.loads(x) for x in result.manifest.read_text(encoding="utf-8").splitlines()]
    marks = {(x["session"]["folder"], x["record"]): x["session"]["synthetic"] for x in lines}
    assert sum(marks.values()) == 3 and len(marks) == 4
    for x in lines:
        truth = x["files"]["truth_json"]
        assert (truth is not None) == x["session"]["synthetic"]
        if truth is not None:
            assert (tmp_path / "export" / truth).is_file()
    info = json.loads(result.export_json.read_text(encoding="utf-8"))
    assert info["synthetic"] == 3 and info["count"] == 4


def test_the_tee_delay_search_skips_synthetic_sessions(
    mixed_root: Path, written: SynthSession
) -> None:
    """A synthetic session does not take the place of a real session in the search."""
    from flopshot.storage import tee

    for k in range(tee.DELAY_SEARCH_SESSIONS + 2):
        shutil.copytree(written.folder, mixed_root / f"2099-01-01_0000{k:02d}_synth")
    real = mixed_root / EXAMPLE.name / "session.json"
    data = json.loads(real.read_text(encoding="utf-8"))
    data["settings"] = {"tee_watch_camera_delay_ms": {"a": 30.0}}
    real.write_text(json.dumps(data), encoding="utf-8")
    assert _recent_settings(mixed_root, None) == [data["settings"]]


# ---------------------------------------------------------------- the command


def test_the_command_writes_a_session(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "data"
    args = [
        "session",
        str(root),
        "--seed",
        "5",
        "--shots",
        "2",
        "--distance",
        "0.55",
        "--scale",
        "0.25",
        "--clubs",
        "7i",
    ]
    assert synth_cli.main(args) == 0
    out = capsys.readouterr().out
    assert "record 0001" in out and "record 0002" in out and "Synthetic session" in out
    (folder,) = list(root.iterdir())
    data = read_session(folder)
    assert len(data.records) == 2 and data.info.synthetic["seed"] == 5
    truth = read_truth(data.records[0].path)
    assert truth["geometry"]["distance_m"] == pytest.approx(0.55)
    assert truth["rig"]["cameras"]["a"]["width_px"] == 320
    with pytest.raises(SystemExit):
        synth_cli.main(["session", str(root), "--distance", "0.8"])
    assert synth_cli.main(["session", str(root), "--clubs", "XX"]) == 2


@pytest.mark.parametrize(
    "extra",
    [
        ["--flash-period", "0"],
        ["--flash-period=-5"],
        ["--flash-period", "400"],
        ["--flash-period", "100001"],
        ["--flashes-before", "1", "--flashes-after", "1", "--flash-period", "150000"],
    ],
)
def test_the_command_refuses_a_flash_period_outside_the_firmware_range(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: list[str]
) -> None:
    # The firmware range of flash_period_us is 401 us to 100000 us (firmware README, "Settings").
    root = tmp_path / "data"
    with pytest.raises(SystemExit) as exc:
        synth_cli.main(["session", str(root), *extra])
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "--flash-period" in err and "401 us to 100000 us" in err
    assert not root.exists()


def test_the_command_accepts_a_flash_period_in_the_firmware_range(
    capsys: pytest.CaptureFixture[str],
) -> None:
    for period, before, after in ((1750, 2, 6), (2000, 2, 5), (100_000, 1, 1)):
        args = synth_cli.build_parser().parse_args(
            ["session", "x", "--flash-period", str(period)]
            + ["--flashes-before", str(before), "--flashes-after", str(after)]
        )
        assert args.flash_period == period
        spec = synth_cli.full_swing_session(
            seed=1,
            shots=1,
            flashes_before=before,
            flashes_after=after,
            flash_period_us=args.flash_period,
            scale=0.25,
        )
        (pattern,) = {item.pattern for item in spec.items}
        assert pattern.count == before + after and pattern.period_us == period
    # 401 us is in the range, but the width rule of the firmware (the width + 400 us or more)
    # refuses it with the width of 12 us: the command gives its own error, not the range.
    assert synth_cli.main(["session", "unused", "--flash-period", "401"]) == 2
    err = capsys.readouterr().err
    assert "400 us or more" in err and "401 us to 100000 us" not in err


def test_the_command_is_installed() -> None:
    from importlib.metadata import entry_points

    scripts = {e.name: e.value for e in entry_points(group="console_scripts")}
    assert scripts.get("flopshot-synth") == "flopshot.synth.cli:main"
