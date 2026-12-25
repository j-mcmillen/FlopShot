"""Tests for V3-T5/T7/T10 calibration records, core ball gate, movement warnings, UI, no-Qt."""

from __future__ import annotations

import ast
import dataclasses
import json
from pathlib import Path

import core_rig
import core_set
import numpy as np
import pytest
from core_rig import S, make_hello

from flopshot.calibration.store import save_camera_calibration
from flopshot.core import commands as cmd
from flopshot.core.calibration import CalibrationManager
from flopshot.storage import names
from flopshot.storage.model import CalibrationRecord, CameraDevice, CameraRecord, FrameRecord
from flopshot.storage.reader import read_session
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter
from flopshot.synth.arrangement import Arrangement, place
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import exact_result
from flopshot.synth.flash import FlashPattern
from flopshot.synth.flight import ShotSpec
from flopshot.synth.objects import (
    BackgroundOptions,
    make_background,
    make_fixture,
    render_calibration_frames,
)
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition
from flopshot.synth.sets.build import moved_geometry
from flopshot.synth.shot import build_scene, render_frames


def test_calibration_package_does_not_import_qt() -> None:
    cal_dir = Path(__file__).resolve().parents[1] / "src" / "flopshot" / "calibration"
    for py_file in cal_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(("PySide", "PyQt")), py_file
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(("PySide", "PyQt")), py_file


def test_calibration_record_storage_and_recovery(tmp_path: Path) -> None:
    sess = Session.create(tmp_path, "cal-rec-test")
    n = sess.allocate_calibration()
    assert n == 1
    assert (sess.folder / "calibrations" / "0001_calibration.partial").is_dir()

    writer = StorageWriter(sess.folder, sess.events).start()
    img = np.full((64, 64), 120, dtype=np.uint8)
    rec = CalibrationRecord(
        number=n,
        session_calibration_id="sc-2026-12-20-1",
        session_id=sess.session_id,
        start_utc="2026-12-20T12:00:00.000000Z",
        created_utc="2026-12-20T12:00:01.000000Z",
        calibration_id="cam-0123456789abcdef",
        fixture_id="fixture-01-2026-12-20",
        level_reference="spirit_level_adjusted",
        cameras={
            "a": CameraRecord(
                "ok",
                CameraDevice("a", None, None),
                [FrameRecord(0, "ok", names.PNG_GRAY8, 64, 64, image=img)],
            ),
            "b": CameraRecord(
                "ok",
                CameraDevice("b", None, None),
                [FrameRecord(0, "ok", names.PNG_GRAY8, 64, 64, image=img)],
            ),
        },
        fixture_data=DEFAULT_FIXTURE_DEFINITION,
        link_lines=["cal_info test"],
    )
    writer.submit(rec)
    assert writer.wait_idle(5.0)
    writer.close(5.0)

    final_dir = sess.folder / "calibrations" / "0001_calibration"
    assert (final_dir / "calibration.json").is_file()
    assert (final_dir / "fixture.json").is_file()
    assert (final_dir / "link.txt").is_file()
    assert (final_dir / "cam_a_0.png").is_file()
    assert (final_dir / "cam_b_0.png").is_file()
    sess.end()

    # Older reader ignores calibrations folder & calibration events cleanly.
    sdata = read_session(sess.folder)
    assert len(sdata.records) == 0
    assert any(ev.get("type") == "calibration" for ev in sdata.events)

    cal_json = json.loads((final_dir / "calibration.json").read_text(encoding="utf-8"))
    assert cal_json["format"] == "flopshot-calibration"
    assert cal_json["calibration_number"] == 1
    assert cal_json["level_reference"] == "spirit_level_adjusted"


def test_core_session_calibration_gate_and_movement_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # core_rig does not give a calibration root (review F9 of #202): a temporary folder in
    # place of the store of the user home, so that the test never reads the real store.
    from flopshot.calibration import store

    monkeypatch.setattr(store, "default_calibration_root", lambda: tmp_path / "home_store")
    arr = Arrangement(0.25, "toed")
    p = place(arr, 0.60)
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    # The camera calibration file of task V3-T1 with the exact values of the rig.
    cam_cal = exact_result(synthetic_camera_calibration(p.rig, calibration_id="cam-exact"))
    cal_root = tmp_path / "cal_root"
    save_camera_calibration(cam_cal, cal_root, active=True)
    _write_test_fixture(cal_root)

    bg0 = make_background(p.geometry, BackgroundOptions())
    fix0 = make_fixture(p.geometry, fdef)
    fix_fr = render_calibration_frames(
        fix0, p.rig, first_us=1_000_000, frames=1, count=1, width_us=16, seed=10, extra=(bg0,)
    )[0]
    pat = FlashPattern(first_us=1_000_000, count=1, width_us=16).flashes()
    shot_obj = ShotSpec(ball_speed_mps=45.0, vla_deg=15.0, hla_deg=0.0, launch_us=1_000_000.0)
    shot_absent = render_frames(
        build_scene(shot_obj, p.geometry, extra=(bg0,)), p.rig, pat, seed=12
    )

    g_turn = moved_geometry(p.geometry, "turn", 1.0)
    bg_turn = make_background(g_turn, BackgroundOptions())
    shot_moved = render_frames(build_scene(shot_obj, g_turn, extra=(bg_turn,)), p.rig, pat, seed=13)

    rig = core_rig.Rig(tmp_path / "rig")
    rig.core.calibration = CalibrationManager(rig.core, calibration_root=cal_root)
    rig.core.handle(
        core_rig.LinkReady(rig.clock.now_ns(), make_hello(proto=3), core_rig.relation())
    )
    rig.run_jobs()

    # 1. Start session calibration -> ball gate stays locked.
    rig.core.handle(
        cmd.RunSessionCalibration(
            level_reference="spirit_level_adjusted",
            frames_a=(fix_fr.images["a"],),
            frames_b=(fix_fr.images["b"],),
        )
    )
    rig.run_jobs()
    rig.writer.flush()

    assert rig.core.calibration.session_calibration is not None
    assert rig.core.calibration.session_calibration.status != "fail"
    assert rig.core.calibration.session_cal_active is True
    assert rig.core.tee_may_open() != ""

    # 2. Fewer than 10 lit frames (short burst) does NOT clear session_cal_active.
    t0 = rig.clock.now_ns()
    rig.core.on_lit_watch_images(
        (("a", t0, shot_absent.images["a"]), ("b", t0, shot_absent.images["b"]))
    )
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is True

    # 3. 10 lit watch frames without fixture within 2s -> fixture_presence gives "absent".
    for k in range(10):
        tk = t0 + k * (S // 20)
        rig.core.on_lit_watch_images(
            (("a", tk, shot_absent.images["a"]), ("b", tk, shot_absent.images["b"]))
        )
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False

    # 4. Feed a turned watch frame -> background movement check flags "moved".
    t_mv = t0 + 2 * S
    rig.core.on_lit_watch_images(
        (("a", t_mv, shot_moved.images["a"]), ("b", t_mv, shot_moved.images["b"]))
    )
    rig.run_jobs()
    assert rig.core.calibration.movement_status.movement == "moved"

    # 5. Re-running session calibration mid-session clears movement warning without new session.
    prev_sc = rig.core.calibration.session_calibration.session_calibration_id
    rig.core.handle(
        cmd.RunSessionCalibration(
            level_reference="mat",
            frames_a=(fix_fr.images["a"],),
            frames_b=(fix_fr.images["b"],),
        )
    )
    rig.run_jobs()
    rig.writer.flush()

    assert rig.core.calibration.session_calibration.session_calibration_id != prev_sc
    assert rig.core.calibration.movement_status.movement == "not_moved"
    assert (rig.session.folder / "calibrations" / "0001_calibration" / "calibration.json").is_file()
    assert (rig.session.folder / "calibrations" / "0002_calibration" / "calibration.json").is_file()
    sess_json = json.loads((rig.session.folder / names.SESSION_JSON).read_text(encoding="utf-8"))
    assert sess_json["calibration_id"] == cam_cal.calibration_id
    assert len(sess_json["session_calibrations"]) == 2
    rig.session.end()


def _write_test_fixture(root: Path) -> Path:
    """The example definition of the spec (section 13.3) as the fixture file of a test store.
    Test data only: the app never uses the example in place of a fixture file."""
    root.mkdir(parents=True, exist_ok=True)
    path = root / "fixture.json"
    path.write_text(json.dumps(DEFAULT_FIXTURE_DEFINITION), encoding="utf-8")
    return path


def _fixture_scene() -> tuple[object, object, object]:
    """The rig, the exact camera calibration file and one fixture frame pair at 0.60 m."""
    p = place(Arrangement(0.25, "toed"), 0.60)
    cam_cal = exact_result(synthetic_camera_calibration(p.rig, calibration_id="cam-exact"))
    # The frame pair comes from the core set of frames (tests/core_set.py): the scene
    # ``fixture-room`` has this rig, this fixture, the room behind the mat and the seed 10.
    fix_fr = core_set.scene("fixture-room")
    return p, cam_cal, fix_fr


def test_no_fixture_definition_gives_the_fail_and_never_the_example(tmp_path: Path) -> None:
    """Review F1 of #202 (spec 14.3): no fixture file gives no_fixture_definition; the
    example of the spec is not used in its place."""
    from flopshot.calibration.fixture_solver import solve_fixture
    from flopshot.calibration.store import load_fixture_definition, save_fixture_definition

    p, cam_cal, fix_fr = _fixture_scene()
    res = solve_fixture(
        [fix_fr.images["a"]], [fix_fr.images["b"]], cam_cal.camera_calibration(), None
    )
    assert res.calibration.status == "fail"
    assert res.calibration.reasons == ("no_fixture_definition",)
    assert res.calibration.fixture_id == ""

    store_root = tmp_path / "store"
    assert load_fixture_definition(root=store_root) is None
    bad = tmp_path / "bad.json"
    bad.write_text('{"format": "other"}', encoding="utf-8")
    with pytest.raises(ValueError):
        save_fixture_definition(bad, store_root)
    assert load_fixture_definition(root=store_root) is None
    good = tmp_path / "my_fixture.json"
    data = dict(DEFAULT_FIXTURE_DEFINITION, fixture_id="fixture-real-1")
    good.write_text(json.dumps(data), encoding="utf-8")
    assert save_fixture_definition(good, store_root) == store_root / "fixture.json"
    fdef = load_fixture_definition(root=store_root)
    assert fdef is not None and fdef.fixture_id == "fixture-real-1"


def test_without_a_fixture_file_the_core_writes_a_failed_session_calibration(
    tmp_path: Path,
) -> None:
    """Owner decision of 13 December 2026 (spec 14.3): without a fixture file the session
    calibration writes its calibration record and the result with the fail
    no_fixture_definition, as each other fail, with a warning that names the path. The gate
    does what it does for each other fail: it stays locked until the fixture is not in the
    image, or until the user leaves the state. With the file of the store, the next record
    keeps its fixture_id."""
    p, cam_cal, fix_fr = _fixture_scene()
    store_root = tmp_path / "rig" / "calibrations"
    save_camera_calibration(cam_cal, store_root, active=True)
    rig = core_rig.Rig(tmp_path / "rig")
    rig.ready()
    run = cmd.RunSessionCalibration(
        level_reference="mat", frames_a=(fix_fr.images["a"],), frames_b=(fix_fr.images["b"],)
    )
    rig.core.handle(run)
    rig.run_jobs()
    rig.writer.flush()
    fixture_path = str(store_root / "fixture.json")
    assert any("no_fixture_definition" in m and fixture_path in m for m in rig.messages("warning"))
    sc = rig.core.calibration.session_calibration
    assert sc is not None and sc.status == "fail"
    assert sc.reasons == ("no_fixture_definition",)
    cal_dir = rig.session.folder / "calibrations"
    rec = json.loads((cal_dir / "0001_calibration" / "calibration.json").read_text("utf-8"))
    assert rec["fixture_id"] == "" and rec["session_calibration_id"] == sc.session_calibration_id
    assert not (cal_dir / "0001_calibration" / "fixture.json").exists()
    result = json.loads((cal_dir / f"{sc.session_calibration_id}.json").read_text("utf-8"))
    assert result["status"] == "fail" and result["reasons"] == ["no_fixture_definition"]
    entries = json.loads((rig.session.folder / names.SESSION_JSON).read_text("utf-8"))[
        "session_calibrations"
    ]
    assert entries[-1]["reasons"] == ["no_fixture_definition"]
    # The gate: as for each other fail, locked while the state is active.
    assert rig.core.calibration.session_cal_active is True
    assert rig.core.tee_may_open() != ""
    # A fail result gives no movement check.
    assert rig.core.calibration.movement_status.movement == "not_run"
    # The way out: 10 lit frames without the fixture in 2 s end the state.
    absent = _absent_frames(p)
    t0 = rig.clock.now_ns()
    for k in range(10):
        tk = t0 + k * 100_000_000
        rig.core.on_lit_watch_images((("a", tk, absent["a"]), ("b", tk, absent["b"])))
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False

    data = dict(DEFAULT_FIXTURE_DEFINITION, fixture_id="fixture-test-store")
    (store_root / "fixture.json").write_text(json.dumps(data), encoding="utf-8")
    rig.core.handle(run)
    rig.run_jobs()
    rig.writer.flush()
    sc = rig.core.calibration.session_calibration
    assert sc is not None and sc.fixture_id == "fixture-test-store"
    rec = json.loads((cal_dir / "0002_calibration" / "calibration.json").read_text("utf-8"))
    assert rec["fixture_id"] == "fixture-test-store"


def test_a_fixture_file_that_is_not_valid_refuses_before_the_gate_lock(tmp_path: Path) -> None:
    """A fixture file that is not valid is an error of the user's file: the session
    calibration does not start and the gate stays as it was."""
    p, cam_cal, fix_fr = _fixture_scene()
    store_root = tmp_path / "rig" / "calibrations"
    save_camera_calibration(cam_cal, store_root, active=True)
    (store_root / "fixture.json").write_text('{"format": "other"}', encoding="utf-8")
    rig = core_rig.Rig(tmp_path / "rig")
    rig.ready()
    rig.core.handle(
        cmd.RunSessionCalibration(
            level_reference="mat", frames_a=(fix_fr.images["a"],), frames_b=(fix_fr.images["b"],)
        )
    )
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False
    assert not (rig.session.folder / "calibrations" / "0001_calibration").exists()


def test_two_session_calibrations_before_the_jobs_get_two_identifiers(tmp_path: Path) -> None:
    """Review F3 of #202: two RunSessionCalibration commands before the solve jobs run give
    two identifiers, two records, two entries in session.json, and nothing is overwritten."""
    p, cam_cal, fix_fr = _fixture_scene()
    store_root = tmp_path / "rig" / "calibrations"
    save_camera_calibration(cam_cal, store_root, active=True)
    _write_test_fixture(store_root)
    rig = core_rig.Rig(tmp_path / "rig")
    rig.ready()
    run = cmd.RunSessionCalibration(
        level_reference="mat", frames_a=(fix_fr.images["a"],), frames_b=(fix_fr.images["b"],)
    )
    rig.core.handle(run)
    rig.core.handle(run)  # before the first job ran
    rig.run_jobs()
    rig.writer.flush()

    cal_dir = rig.session.folder / "calibrations"
    ids = []
    for n in (1, 2):
        rec = json.loads(
            (cal_dir / f"{n:04d}_calibration" / "calibration.json").read_text(encoding="utf-8")
        )
        assert rec["calibration_number"] == n
        ids.append(rec["session_calibration_id"])
    assert len(set(ids)) == 2
    assert all(i.endswith(f"-{n}") for i, n in zip(ids, (1, 2), strict=True))
    for sc_id, n in zip(ids, (1, 2), strict=True):
        sc_json = json.loads((cal_dir / f"{sc_id}.json").read_text(encoding="utf-8"))
        assert sc_json["session_calibration_id"] == sc_id
        assert sc_json["calibration_number"] == n
        for cam in ("a", "b"):
            assert (cal_dir / f"{sc_id}_ref_{cam}.png").is_file()
    sess_json = json.loads((rig.session.folder / names.SESSION_JSON).read_text(encoding="utf-8"))
    entries = sess_json["session_calibrations"]
    assert [e["session_calibration_id"] for e in entries] == ids
    assert [e["calibration_number"] for e in entries] == [1, 2]
    assert sess_json["session_calibration_ids"] == ids


def _calibrated_rig(tmp_path: Path) -> tuple[core_rig.Rig, object, object]:
    """A rig with the exact camera calibration and the test fixture file in its store, after
    one session calibration (the state is active). Returns the rig, the scene and the frames
    of the fixture."""
    p, cam_cal, fix_fr = _fixture_scene()
    store_root = tmp_path / "rig" / "calibrations"
    save_camera_calibration(cam_cal, store_root, active=True)
    _write_test_fixture(store_root)
    rig = core_rig.Rig(tmp_path / "rig")
    rig.ready()
    return rig, p, fix_fr


def _absent_frames(p: object) -> dict[str, np.ndarray]:
    """A lit frame pair without the fixture (a shot scene)."""
    # From the core set of frames: the scene ``room-no-fixture`` has the rig of
    # ``_fixture_scene``, the room behind the mat and a ball on the tee (seed 12).
    return dict(core_set.scene("room-no-fixture").images)


def test_a_refused_session_calibration_leaves_the_gate_as_it_was(tmp_path: Path) -> None:
    """Review F6 of #202: no lit frames, or frames of another size, refuse the session
    calibration before the ball gate is locked; no command goes to the controller."""
    rig, p, fix_fr = _calibrated_rig(tmp_path)
    sent_before = list(rig.link.commands)
    rig.core.handle(cmd.RunSessionCalibration(level_reference="mat"))  # no watch frames
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False
    assert any("no lit watch frames" in m for m in rig.messages("warning"))
    assert any("must be in the trigger mode" in m for m in rig.messages("warning"))
    small = np.zeros((100, 160), dtype=np.uint8)
    rig.core.handle(
        cmd.RunSessionCalibration(level_reference="mat", frames_a=(small,), frames_b=(small,))
    )
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False
    assert rig.core.tee_may_open() == rig.core.tee.may_open()
    assert list(rig.link.commands) == sent_before
    assert not (rig.session.folder / "calibrations").exists()


def test_the_state_ends_only_with_10_lit_frames_in_2_s(tmp_path: Path) -> None:
    """Review F6 of #202, spec 14.6: 10 lit frames without the fixture in 2.2 s keep the
    state; 10 in 1.8 s end it."""
    rig, p, fix_fr = _calibrated_rig(tmp_path)
    rig.core.handle(
        cmd.RunSessionCalibration(
            level_reference="mat", frames_a=(fix_fr.images["a"],), frames_b=(fix_fr.images["b"],)
        )
    )
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is True
    absent = _absent_frames(p)
    t0 = rig.clock.now_ns()
    for k in range(10):
        tk = t0 + k * 240_000_000  # 10 frames in 2.16 s
        rig.core.on_lit_watch_images((("a", tk, absent["a"]), ("b", tk, absent["b"])))
        rig.run_jobs()
    assert rig.core.calibration.session_cal_active is True
    t1 = t0 + 10 * S
    for k in range(10):
        tk = t1 + k * 200_000_000  # 10 frames in 1.8 s
        rig.core.on_lit_watch_images((("a", tk, absent["a"]), ("b", tk, absent["b"])))
        rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False


def test_the_calibration_record_has_the_frame_times_link_lines_and_the_result_fields(
    tmp_path: Path,
) -> None:
    """Review F4 of #202: the frames of a session calibration from the watch frames have
    their own frame times (no trigger time, no flash times), link.txt has the watch lines and
    the state line, the record has the clock relation, and the result has the fields of spec
    14.5."""
    from core_rig import dumps_record

    rig, p, fix_fr = _calibrated_rig(tmp_path)
    start = {"t": "watch", "ev": "start", "start_us": 5_000_000, "period_us": 52631}
    start.update({"flash_div": 2, "width_us": 12})
    rig.feed([dumps_record(start)])
    rig.at(30.0)
    rig.state_ready()
    t0 = rig.clock.now_ns()
    times = [t0 + k * 105_000_000 for k in range(3)]
    for t in times:
        rig.core.on_lit_watch_images((("a", t, fix_fr.images["a"]), ("b", t, fix_fr.images["b"])))
    rig.core.handle(cmd.RunSessionCalibration(level_reference="mat"))
    rig.run_jobs()
    rig.writer.flush()

    folder = rig.session.folder / "calibrations" / "0001_calibration"
    rec = json.loads((folder / "calibration.json").read_text(encoding="utf-8"))
    for cam in ("a", "b"):
        frames = rec["cameras"][cam]["frames"]
        assert [f["frame_utc"] for f in frames] == [rig.clock.utc_text(t) for t in times]
        assert all(f["trigger_utc"] is None and f["flash_us"] == [] for f in frames)
    assert rec["clock"] is not None
    assert rec["settings"]["controller"] is not None
    link = (folder / "link.txt").read_text(encoding="utf-8").splitlines()
    assert any('"ev":"start"' in ln.replace(" ", "") for ln in link)
    assert any('"state":"ready"' in ln.replace(" ", "") for ln in link)

    sc_id = rec["session_calibration_id"]
    for data in (
        json.loads((rig.session.folder / "calibrations" / f"{sc_id}.json").read_text("utf-8")),
        json.loads((rig.session.folder / names.SESSION_JSON).read_text("utf-8"))[
            "session_calibrations"
        ][0],
    ):
        assert data["solver_version"]
        assert set(data["ball_diameter_m"]) == {"B1", "B2", "B3", "B4"}
        for key in (
            "distance_sigma_m",
            "centre_sigma_px",
            "epipolar_rms_px",
            "fit_rms_px",
            "ball_residual_max_m",
        ):
            assert isinstance(data[key], float), key
        assert data["frames_used"] == {"a": 3, "b": 3}
        assert len(data["balls"]) == 8
        assert {b["camera"] for b in data["balls"]} == {"a", "b"}
        assert all(b["n_frames"] == 3 for b in data["balls"])


def test_a_shot_record_has_the_calibration_id_and_the_window_shows_the_aim(
    tmp_path: Path,
) -> None:
    """Review F12 of #202: calibration_id in each record (issue #76) when the session is
    linked; the window shows the aim and level values, not only the sigmas."""
    from flopshot.cameras.service import CameraEvent
    from flopshot.core import outputs as out
    from flopshot.ui.calibration_window import metrics_text

    rig, p, fix_fr = _calibrated_rig(tmp_path)
    for c in ("a", "b"):
        settings = {**(rig.frames.settings(c) or {}), "rotation": 0}
        detail = {"device": {"name": c, "path": c, "serial": None}, "settings": settings}
        rig.core.handle(CameraEvent(c, "connected", 5, f"Camera {c} is connected.", detail))
    rig.run_jobs()
    cid = rig.core.calibration.camera_result.calibration_id
    rig.frame("a", 5.0 + 31e-6 + 0.03)
    rig.frame("b", 5.0 + 31e-6 + 0.03)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    rig.run_jobs()
    rig.writer.flush()
    shot = json.loads(
        (rig.session.folder / "records" / "0001_shot" / "shot.json").read_text(encoding="utf-8")
    )
    assert shot["calibration_id"] == cid

    rig.core.handle(
        cmd.RunSessionCalibration(
            level_reference="mat", frames_a=(fix_fr.images["a"],), frames_b=(fix_fr.images["b"],)
        )
    )
    rig.run_jobs()
    event = rig.of(out.CalibrationStatusEvent)[-1]
    assert event.aim_deg is not None and event.level_deg is not None
    assert 0.0 < event.aim_deg < 45.0 and 0.0 <= event.level_deg < 60.0
    text = metrics_text(event)
    assert f"aim {event.aim_deg:.2f} deg" in text and f"level {event.level_deg:.2f} deg" in text


def test_the_state_survives_a_restart_of_the_app(tmp_path: Path) -> None:
    """Review F5 (b) of #202: the state is in session.json. A new CalibrationManager of the
    same session (the app opens the session again) starts with the ball gate locked."""
    from flopshot.storage.reader import read_session

    rig = core_rig.Rig(tmp_path / "rig")
    rig.ready()
    rig.core.handle(cmd.SetSessionCalibrationState(True))
    rig.run_jobs()
    rig.writer.flush()
    sess_json = json.loads((rig.session.folder / names.SESSION_JSON).read_text(encoding="utf-8"))
    assert sess_json["session_calibration_state"]["active"] is True
    assert read_session(rig.session.folder).info.extra["session_calibration_state"]["active"]

    again = CalibrationManager(rig.core)
    assert again.session_cal_active is True
    rig.core.calibration = again
    assert rig.core.tee_may_open() != ""
    rig.core.calibration.warn_at_start()
    assert any(
        "session calibration state of this session is active" in m for m in rig.messages("warning")
    )

    rig.core.handle(cmd.SetSessionCalibrationState(False))
    rig.run_jobs()
    rig.writer.flush()
    assert CalibrationManager(rig.core).session_cal_active is False


def test_a_presence_result_of_an_earlier_state_does_not_end_a_new_state(
    tmp_path: Path,
) -> None:
    """Review F5 (c) of #202: the presence job has an epoch."""
    rig, p, fix_fr = _calibrated_rig(tmp_path)
    rig.core.handle(cmd.SetSessionCalibrationState(True))
    absent = _absent_frames(p)
    t0 = rig.clock.now_ns()
    for k in range(10):
        tk = t0 + k * 100_000_000
        rig.core.on_lit_watch_images((("a", tk, absent["a"]), ("b", tk, absent["b"])))
    # The state ends and starts again before the presence job runs.
    rig.core.handle(cmd.SetSessionCalibrationState(False))
    rig.core.handle(cmd.SetSessionCalibrationState(True))
    rig.run_jobs()  # the presence job of the first state gives "absent"
    assert rig.core.calibration.session_cal_active is True
    assert rig.core.tee_may_open() != ""


@pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
def test_the_leave_button_asks_for_a_confirmation(tmp_path: Path) -> None:
    """Review F5 (a) of #202: the button ends the state only after the user confirms that the
    fixture is off the mat."""
    from ui_rig import UiRig

    from flopshot.ui.calibration_window import CalibrationWindow

    rig = UiRig(tmp_path / "ui")
    rig.start()
    win = CalibrationWindow(rig.proxy, calibration_root=tmp_path / "store")
    asked: list[str] = []
    win.confirm_leave = lambda text: asked.append(text) or False  # type: ignore[method-assign]
    rig.clear_sent()
    assert win.leave_calibration_state() is False
    assert "SetSessionCalibrationState" not in rig.sent()
    assert "off the mat" in asked[0]
    win.confirm_leave = lambda text: True  # type: ignore[method-assign]
    assert win.leave_calibration_state() is True
    assert rig.sent().count("SetSessionCalibrationState") == 1
    win.close()
    rig.close()


@pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
def test_the_window_tells_what_the_state_waits_for(tmp_path: Path) -> None:
    """Review F6 of #202: the session tab tells what ends the state and how to leave it."""
    from ui_rig import UiRig

    from flopshot.core.outputs import CalibrationStatusEvent
    from flopshot.ui.calibration_window import CalibrationWindow

    rig = UiRig(tmp_path / "ui")
    win = CalibrationWindow(rig.proxy, calibration_root=tmp_path / "store")
    win.on_calibration_status(
        CalibrationStatusEvent(
            t_ns=1,
            camera_calibration_id=None,
            session_cal_active=True,
            session_calibration_id=None,
            status=None,
        )
    )
    text = win.sess_gate_label.text()
    assert "10 lit watch frames" in text and "2 s" in text
    assert "tee watch" in text and "armed" in text and "unknown" in text
    assert "Leave calibration state" in text
    win.close()
    rig.close()


@pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
def test_the_window_shows_the_instructions_for_the_controller(tmp_path: Path) -> None:
    """Issue #79: the calibration frames and their safety text (docs/safety.md section 2.5), or
    the lit watch frames for a controller without the command."""
    from types import SimpleNamespace

    from ui_rig import UiRig

    from flopshot.core.outputs import CalibrationStatusEvent
    from flopshot.ui.calibration_window import (
        CALIBRATION_FRAMES_TEXT,
        WATCH_FRAMES_TEXT,
        CalibrationWindow,
    )

    def event(**fields: object) -> SimpleNamespace:
        base = CalibrationStatusEvent(
            t_ns=1,
            camera_calibration_id=None,
            session_cal_active=False,
            session_calibration_id=None,
            status=None,
        )
        names = [f.name for f in dataclasses.fields(base) if f.name != "calibration_frames"]
        return SimpleNamespace(**{n: getattr(base, n) for n in names}, **fields)

    rig = UiRig(tmp_path / "ui")
    win = CalibrationWindow(rig.proxy, calibration_root=tmp_path / "store")
    notice = win.session_notice
    assert notice.wordWrap()
    # Before the window knows the controller, and an event without the field.
    win.on_calibration_status(None)
    assert notice.text() == CALIBRATION_FRAMES_TEXT
    # The text follows each event.
    win.on_calibration_status(event(calibration_frames=False))
    assert notice.text() == WATCH_FRAMES_TEXT
    win.on_calibration_status(event(calibration_frames=True))
    assert notice.text() == CALIBRATION_FRAMES_TEXT
    win.on_calibration_status(event(calibration_frames=False))
    win.on_calibration_status(event())
    assert notice.text() == CALIBRATION_FRAMES_TEXT
    # None: the core has no hello yet (the controller is not known).
    win.on_calibration_status(event(calibration_frames=False))
    win.on_calibration_status(event(calibration_frames=None))
    assert notice.text() == CALIBRATION_FRAMES_TEXT
    win.close()
    rig.close()

    for part in (
        "Switch the tee watch on and arm the strobe there (Ready key in the main window).",
        "Push 'Run session calibration'. The controller gives ",
        "8 calibration frames with calibration flashes (approximately 2 s)",
        # The sentences of docs/safety.md section 2.5.
        "The calibration flashes do not change the distances: 100 mm or more between the "
        "emitters and the eyes of persons and animals, and 77 mm for the failure condition "
        "(section 2.1). ",
        "Point the fixture before you arm the strobe. Then go to the computer. Do not put your "
        "head between the unit and the fixture. ",
        "Move, point or remove the fixture only when the strobe is not armed.",
    ):
        assert part in CALIBRATION_FRAMES_TEXT
    assert "lit watch frames" in WATCH_FRAMES_TEXT and "older than 0.8.0" in WATCH_FRAMES_TEXT
    assert "no command to the controller" in WATCH_FRAMES_TEXT
    # Issue #422: the frames of the session calibration need the trigger mode; the default
    # mode gives none.
    assert "needs the lit watch frames of the trigger mode" in WATCH_FRAMES_TEXT
    assert "stream mode (the default) gives no lit watch frames" in WATCH_FRAMES_TEXT
    assert "needs the calibration frames of the trigger mode" in CALIBRATION_FRAMES_TEXT
    assert "stream mode (the default) gives no calibration frames" in CALIBRATION_FRAMES_TEXT
    for text in (CALIBRATION_FRAMES_TEXT, WATCH_FRAMES_TEXT):
        assert "only when the strobe is not armed" in text and "#" not in text


#: The sentences of the window that are in docs/safety.md, section 2.5, word for word (finding
#: S1 of pull request #471). The first one is in the CAUTION, which has capital letters.
CAUTION_SENTENCE = "Keep children and animals away from the unit during the session calibration."
SAFETY_SENTENCES = (
    "The calibration flashes do not change the distances: 100 mm or more between the emitters "
    "and the eyes of persons and animals, and 77 mm for the failure condition (section 2.1).",
    "Point the fixture before you arm the strobe.",
    "Then go to the computer.",
    "Do not put your head between the unit and the fixture.",
    "During the calibration frames, the lamp IR ON (D8) blinks approximately 4 times per second.",
    "A continuous light still shows a fault (section 2.1).",
    "Disconnect the USB-C power supply immediately.",
)
#: The safety sentence of the app (it is not in docs/safety.md).
APP_SENTENCE = "Keep hands and eyes clear of the strobe emitters."


def test_the_window_has_each_safety_sentence_of_the_safety_document() -> None:
    """Finding S1 of #471: the safety step has the sentence about children and animals, the
    sentences of docs/safety.md section 2.5 word for word, and no other sentence."""
    from flopshot.ui.calibration_window import CALIBRATION_FRAMES_TEXT, WATCH_FRAMES_TEXT

    path = Path(__file__).resolve().parents[3] / "docs" / "safety.md"
    document = path.read_text(encoding="utf-8")
    start = document.index("### 2.5 Calibration flashes of the session calibration")
    section = document[start : document.index("\n## 3. ", start)]
    caution = next(ln for ln in section.splitlines() if ln.startswith("**CAUTION:"))
    assert CAUTION_SENTENCE.lower() in caution.lower()
    for sentence in SAFETY_SENTENCES:
        assert sentence in section, sentence

    step = next(ln for ln in CALIBRATION_FRAMES_TEXT.splitlines() if ln.startswith("5. "))
    want = " ".join((CAUTION_SENTENCE, APP_SENTENCE, *SAFETY_SENTENCES))
    assert step == f"5. Safety (docs/safety.md, section 2.5): {want}"
    step = next(ln for ln in WATCH_FRAMES_TEXT.splitlines() if ln.startswith("5. "))
    assert step == f"5. Safety (docs/safety.md): {CAUTION_SENTENCE} {APP_SENTENCE}"


def test_the_instructions_have_the_safe_sequence() -> None:
    """Finding S3 of #471: the strobe is not armed while a person is at the fixture. The
    fixture, the camera mode, the arm at the computer, the button, the safety, Stop."""
    from flopshot.ui.calibration_window import CALIBRATION_FRAMES_TEXT, WATCH_FRAMES_TEXT

    for text in (CALIBRATION_FRAMES_TEXT, WATCH_FRAMES_TEXT):
        first, *steps = text.splitlines()
        assert first == "Read all the steps before you start."
        assert [ln[:3] for ln in steps] == [f"{n}. " for n in range(1, 7)]
        assert steps[0].startswith(
            "1. The strobe must not be armed while you put, point or move the fixture. If the "
            "strobe is armed, push Stop (Esc) first. Put the 4-ball calibration fixture"
        )
        assert "--camera-mode trigger" in steps[1]
        assert steps[2].startswith("3. Go to the computer. Switch the tee watch on and arm")
        assert steps[3].startswith("4. Push 'Run session calibration'.")
        assert steps[4].startswith("5. Safety (docs/safety.md")
        assert steps[5] == (
            "6. Push Stop (Esc) before you go to the fixture. Move, point or remove the fixture "
            "only when the strobe is not armed."
        )


@pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
def test_the_window_shows_the_fixture_file_and_selects_one(tmp_path: Path) -> None:
    from ui_rig import UiRig

    from flopshot.ui.calibration_window import CalibrationWindow

    rig = UiRig(tmp_path / "ui")
    store_root = tmp_path / "store"
    win = CalibrationWindow(rig.proxy, calibration_root=store_root)
    assert "no_fixture_definition" in win.fixture_label.text()
    src = tmp_path / "design.json"
    src.write_text(
        json.dumps(dict(DEFAULT_FIXTURE_DEFINITION, measured_positions_m=None, measurement=None)),
        encoding="utf-8",
    )
    assert win.select_fixture_file(src)
    assert "fixture_not_measured" in win.fixture_label.text()
    assert (store_root / "fixture.json").read_bytes() == src.read_bytes()
    win.close()
    rig.close()


def _block_default_store(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The store of the default data root (in the user home) cannot be used: each call is in
    the list that this function gives (review F9 of #202)."""
    from flopshot.calibration import store

    calls: list[str] = []

    def blocked(name: str):  # type: ignore[no-untyped-def]
        def fn(*args: object, **kwargs: object) -> Path:
            calls.append(name)
            raise AssertionError(f"{name}: a test must not use the store of the user home")

        return fn

    monkeypatch.setattr(store, "default_calibration_root", blocked("default_calibration_root"))
    monkeypatch.setattr(store, "default_data_root", blocked("default_data_root"))
    return calls


def test_the_store_follows_the_data_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Review F9 of #202: the calibration store is the folder ``calibrations`` in the data root
    of the session, for the core, the window and the analysis."""
    from flopshot.calibration.store import RealCalibrationProvider, calibration_root_for
    from flopshot.storage.reader import read_session

    calls = _block_default_store(monkeypatch)
    data_root = tmp_path / "data"
    assert calibration_root_for(data_root) == data_root / "calibrations"
    arr = Arrangement(0.25, "toed")
    cam_cal = exact_result(synthetic_camera_calibration(place(arr, 0.60).rig, calibration_id="x"))
    save_camera_calibration(cam_cal, data_root / "calibrations", active=True)

    rig = core_rig.Rig(data_root)
    assert rig.core.calibration.calibration_root == data_root / "calibrations"
    assert rig.core.calibration.camera_result is not None
    assert rig.core.calibration.camera_result.calibration_id == cam_cal.calibration_id
    # The provider of the analysis without a root: the store of the data root of the session.
    rig.session.end()
    sdata = read_session(rig.session.folder)
    assert RealCalibrationProvider().store_for(sdata.folder) == data_root / "calibrations"
    assert calls == []


@pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
def test_guard_a_core_test_never_reads_the_store_of_the_user_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Guard (review F9 of #202): ``core_rig.Rig`` and the calibration commands use only the
    store of the temporary data root. A call of the default store fails this test."""
    from ui_rig import UiRig

    from flopshot.ui.calibration_window import CalibrationWindow

    calls = _block_default_store(monkeypatch)
    p = place(Arrangement(0.25, "toed"), 0.60)
    cam_cal = exact_result(synthetic_camera_calibration(p.rig, calibration_id="x"))
    save_camera_calibration(cam_cal, tmp_path / "rig" / "calibrations", active=True)
    rig = core_rig.Rig(tmp_path / "rig")
    rig.core.start()
    lens = cam_cal.cameras["a"]
    dark = np.zeros((lens.height_px, lens.width_px), dtype=np.uint8)
    rig.core.handle(cmd.RunSessionCalibration(level_reference="mat"))
    rig.core.handle(
        cmd.RunSessionCalibration(level_reference="mat", frames_a=(dark,), frames_b=(dark,))
    )
    rig.core.handle(cmd.ReloadCameraCalibration(None))
    rig.run_jobs()
    rig.writer.flush()
    assert calls == []
    assert rig.core.calibration.calibration_root == tmp_path / "rig" / "calibrations"
    ui = UiRig(tmp_path / "ui")
    win = CalibrationWindow(ui.proxy, calibration_root=tmp_path / "ui_store")
    win.close()
    ui.close()
    assert calls == []


@pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
def test_ui_calibration_window_and_status_badge(tmp_path: Path) -> None:
    from ui_rig import UiRig

    from flopshot.core.outputs import CalibrationStatusEvent
    from flopshot.ui.calibration_window import CalibrationWindow
    from flopshot.ui.status import StatusRow, calibration_text

    text, _, _ = calibration_text(None)
    assert text == "Calibration"
    mv_evt = CalibrationStatusEvent(
        t_ns=1,
        camera_calibration_id="cam-1",
        session_cal_active=False,
        session_calibration_id="sc-1",
        status="ok",
        distance_m=0.60,
        movement="moved",
    )
    txt_mv, _, _ = calibration_text(mv_evt)
    assert "MOVED" in txt_mv

    rig = UiRig(tmp_path)
    row = StatusRow()
    row.set_calibration(mv_evt)
    assert "MOVED" in row.cal_button.text()

    win = CalibrationWindow(rig.proxy, calibration_root=tmp_path / "empty_cals")
    assert "No camera calibration exists" in win.cam_active_label.text()
    win.on_calibration_status(mv_evt)
    assert win.sess_movement_label.text() == "moved"
    # The session tab shows the state of the camera calibration (review I2, I4 of #201).
    win.on_calibration_status(dataclasses.replace(mv_evt, camera_optics="provisional"))
    assert "cam-1, optics provisional: the analysis uses it" in win.sess_camera_label.text()
    problem = "The active camera calibration cannot be read: the file was changed"
    win.on_calibration_status(dataclasses.replace(mv_evt, camera_problem=problem))
    assert win.sess_camera_label.text() == problem
    win.close()
    rig.close()
