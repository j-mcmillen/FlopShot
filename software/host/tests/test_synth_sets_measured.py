"""The profiles ``measured`` and ``measured-7`` of the fixed shot sets (issue #219).

The two profiles use the measured unit of the owner (``flopshot.synth.measured``: the lens of
each camera with its distortion and the measured position of camera B) with the flash patterns
of ``study`` and ``study-7``. The tests check the profiles and their manifest entry, the rig and
the placement (also with ``along_m``), the names, the seeds, and sessions of the ``ci`` size
from the command: the truth, the notes, the hashes of the manifest and the analysis against the
truth. The test compares with ``truth.json``; the analysis does not read it.

``tests/test_synth_sets.py`` has the test that the profiles before them do not change.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from flopshot.analysis.pipeline import analyse_record, record_input
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.arrangement import TEE_MARGIN_M, common_view_x, place_rig
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.cli import main as synth_main
from flopshot.synth.measured import (
    MEASURED_BASELINE_M,
    MEASURED_CAMERA_A,
    MEASURED_CAMERA_B,
    MEASURED_SOURCE,
    measured_rig,
    measured_unit,
)
from flopshot.synth.session import default_notes
from flopshot.synth.sets import DISTANCES_M, PROFILES, SETS, jobs, plan_set
from flopshot.synth.sets import plan as plans
from flopshot.synth.sets.build import INDEX_FILE, session_spec, set_label, write_job
from flopshot.synth.sets.manifest import (
    environment,
    load_manifest,
    manifest_base,
    platform_key,
    read_json,
    spec_digest,
)
from flopshot.synth.sets.profiles import (
    SAFETY_FLASHES_MAX,
    SAFETY_PERIOD_MIN_US,
    Profile,
    unit,
)
from flopshot.synth.truth import read_truth, rig_from_json

#: The new profiles and the profile with the same flash pattern.
MEASURED = {"measured": "study", "measured-7": "study-7"}
#: The sets and the distance of the rendered sessions of the tests (``ci`` size).
RENDER_SETS = ("full-driver", "full-wedges", "tee-offset")
RENDER_DISTANCE_M = 0.6


# ---------------------------------------------------------------- the profiles


def test_the_measured_profiles_are_after_the_first_profiles() -> None:
    """A new profile goes at the end of ``PROFILES``: the index of a profile is in the seed of
    its sessions."""
    assert list(PROFILES) == ["default", "study", "study-7", "measured", "measured-7"]
    for name in MEASURED:
        assert PROFILES[name].name == name and PROFILES[name].measured
    for name in ("default", "study", "study-7"):
        assert not PROFILES[name].measured
    # The default of the field: a profile without it has the nominal lens.
    assert not Profile("x", 0.25, True, count=8, period_us=1750, before=2).measured


@pytest.mark.parametrize(("name", "like"), list(MEASURED.items()))
def test_a_measured_profile_has_the_flash_pattern_of_its_study_profile(
    name: str, like: str
) -> None:
    p, q = PROFILES[name], PROFILES[like]
    assert (p.count, p.period_us, p.before, p.width_us) == (
        q.count,
        q.period_us,
        q.before,
        q.width_us,
    )
    assert p.height_m == q.height_m == 0.10
    assert (p.count, p.period_us, p.before) == {
        "measured": (8, 1750, 2),
        "measured-7": (7, 2000, 2),
    }[name]
    # The same flashes for the same shot: the pattern does not depend on the cameras.
    for set_name in ("full-driver", "two-images"):
        a = jobs(sets=[set_name], profiles=[name], size="ci", distances=[0.6])[0].spec()
        b = jobs(sets=[set_name], profiles=[like], size="ci", distances=[0.6])[0].spec()
        for x, y in zip(a.items, b.items, strict=True):
            assert x.shot == y.shot
            assert x.pattern.offsets() == y.pattern.offsets()
            assert x.pattern.first_us == y.pattern.first_us


@pytest.mark.parametrize(("name", "like"), list(MEASURED.items()))
def test_a_set_of_full_swings_has_the_shots_and_patterns_of_the_study_profile(
    name: str, like: str
) -> None:
    """All the shots of ``full-irons`` (size ``full``, 100 shots, the three distances; the plan
    only, no render): the shot data and the flashes are those of the profile with the same
    pattern. The cameras do not change them."""
    for d in DISTANCES_M:
        (a,) = jobs(sets=["full-irons"], profiles=[name], size="full", distances=[d])
        (b,) = jobs(sets=["full-irons"], profiles=[like], size="full", distances=[d])
        items, others = a.spec().items, b.spec().items
        assert len(items) == SETS["full-irons"].counts["full"]
        for x, y in zip(items, others, strict=True):
            assert x.shot == y.shot
            assert x.pattern.offsets() == y.pattern.offsets()
            assert x.pattern.first_us == y.pattern.first_us
            assert x.pattern.width_us == y.pattern.width_us


@pytest.mark.parametrize("name", list(MEASURED))
def test_the_patterns_of_difficult_out_are_in_the_safety_range(name: str) -> None:
    """The set ``difficult-out`` depends on the view of the cameras (more flashes, then a
    longer time between the flashes, until a ball image leaves an image). Thus its patterns
    with the measured unit are not exactly those of the study profile. Each pattern (size
    ``full``, the three distances; the plan only) must be in the range of docs/safety.md
    section 2.4: 8 flashes or fewer, 1500 us or more between two flashes."""
    prof = PROFILES[name]
    for d in DISTANCES_M:
        todo = jobs(sets=["difficult-out"], profiles=[name], size="full", distances=[d])
        shots = 0
        for job in todo:
            for item in job.spec().items:
                offsets = item.pattern.offsets()
                where = (job.key, shots)
                assert prof.count <= len(offsets) <= SAFETY_FLASHES_MAX, where
                assert min(np.diff(offsets)) >= SAFETY_PERIOD_MIN_US, where
                assert min(np.diff(offsets)) >= prof.period_us, where
                shots += 1
        assert shots == SETS["difficult-out"].counts["full"]


def test_the_manifest_entry_tells_the_unit_and_the_source() -> None:
    manifest = load_manifest()
    for name, like in MEASURED.items():
        data = PROFILES[name].json()
        assert data["cameras"] == "measured" and data["unit"] == "measured"
        assert data["unit_source"] == MEASURED_SOURCE
        assert "850 nm filters" in data["unit_source"] and "#219" in data["unit_source"]
        assert data["baseline_m"] == MEASURED_BASELINE_M == pytest.approx(0.24543, abs=5e-6)
        # The other entries are those of the profile with the same pattern (not the note).
        other = PROFILES[like].json()
        assert set(data) == set(other) | {"unit", "unit_source"}
        for key in ("flash_count", "flash_period_us", "flash_width_us", "flashes_before_impact"):
            assert data[key] == other[key]
        assert "measured unit" in data["note"]
        json.dumps(data, allow_nan=False)
        assert manifest["profiles"][name] == data
    # A profile with the nominal lens has no entry for the unit.
    for name in ("default", "study", "study-7"):
        assert "unit" not in PROFILES[name].json() and "unit_source" not in PROFILES[name].json()


# ---------------------------------------------------------------- the rig and the placement


@pytest.mark.parametrize("scale", [1.0, 0.25])
def test_the_unit_of_a_measured_profile_is_the_measured_unit(scale: float) -> None:
    """Each camera has its own measured lens with the distortion, camera B is at its measured
    position, and the placement is that of ``measured_unit`` (``place_rig``)."""
    expected = measured_rig(scale)
    for name in MEASURED:
        for d in DISTANCES_M:
            rig, geometry = unit(PROFILES[name], d, scale)
            assert rig.camera_a == expected.camera_a and rig.camera_b == expected.camera_b
            assert np.array_equal(rig.R_unit_cam_b, expected.R_unit_cam_b)
            assert np.array_equal(rig.t_unit_cam_b, expected.t_unit_cam_b)
            ref_rig, ref = measured_unit(d, scale=scale)
            assert ref_rig.camera_b == rig.camera_b
            assert np.array_equal(geometry.R_unit_fixture, ref.R_unit_fixture)
            assert np.array_equal(geometry.t_unit_fixture, ref.t_unit_fixture)
            assert geometry.distance_m == pytest.approx(d, abs=1e-12)
    rig, _ = unit(PROFILES["measured"], 0.6, scale)
    assert rig.camera_a != rig.camera_b
    assert rig.camera_a.dist == MEASURED_CAMERA_A.dist != (0.0,) * 5
    assert rig.camera_b.dist == MEASURED_CAMERA_B.dist != rig.camera_a.dist
    assert (rig.camera_a.width_px, rig.camera_a.height_px) == (
        round(1280 * scale),
        round(800 * scale),
    )
    # The nominal lens of the profile study has no distortion and one lens for the two cameras.
    study, _ = unit(PROFILES["study"], 0.6, scale)
    assert study.camera_a == study.camera_b and not any(study.camera_a.dist)


def test_the_lens_of_a_measured_profile_moves_the_image_points() -> None:
    """The distortion is in the projection: a point near the edge of the image is many pixels
    from its position with the same lens without the distortion."""
    rig, _ = unit(PROFILES["measured"], 0.6)
    for cam, source in (("a", MEASURED_CAMERA_A), ("b", MEASURED_CAMERA_B)):
        m = rig.model(cam)
        assert m == source
        # A ray to the corner region: normalised coordinates (0.45, 0.25).
        p = np.array([[0.45, 0.25, 1.0]])
        with_lens = m.project_cam(p)[0]
        pinhole = np.array([m.fx_px * 0.45 + m.cx_px, m.fy_px * 0.25 + m.cy_px])
        shift = float(np.linalg.norm(with_lens - pinhole))
        assert 40.0 < shift < 80.0, (cam, shift)


def test_the_placement_without_along_m_does_not_change() -> None:
    """``measured_unit`` without ``along_m`` gives the geometry of before the option: the
    placement of ``place_rig`` with the left edge of the common view 0.08 m behind the tee."""
    for d in DISTANCES_M:
        _, g = measured_unit(d)
        old = place_rig(measured_rig(), d, height_m=0.10)
        assert np.array_equal(g.R_unit_fixture, old.R_unit_fixture)
        assert np.array_equal(g.t_unit_fixture, old.t_unit_fixture)
        lo, _hi = common_view_x(measured_rig(), g)
        assert lo == pytest.approx(-TEE_MARGIN_M, abs=1e-3)


@pytest.mark.parametrize("along_m", [-0.20, 0.0, 0.15])
def test_along_m_puts_camera_a_at_the_position_along_the_target_line(along_m: float) -> None:
    """``along_m`` (the club-cover set: camera A behind the ball): the optical centre of camera
    A is at this fixture X, at the height of the profile and at the session distance. The
    orientation of the unit is that of the placement without ``along_m``."""
    for name in MEASURED:
        prof = PROFILES[name]
        for d in DISTANCES_M:
            rig, g = unit(prof, d, 0.25, along_m)
            a = g.unit_origin_fixture()
            assert a[0] == pytest.approx(along_m, abs=1e-12)
            assert a[2] == pytest.approx(prof.height_m, abs=1e-12)
            assert a[1] < 0.0
            assert float(np.linalg.norm(a)) == pytest.approx(d, abs=1e-12)
            assert g.distance_m == pytest.approx(d, abs=1e-12)
            _, free = unit(prof, d, 0.25)
            np.testing.assert_allclose(g.R_unit_fixture, free.R_unit_fixture, atol=1e-15)
            # Camera B: one baseline toward the target, the baseline level and along X.
            b = g.unit_to_fixture(rig.t_unit_cam_b[None, :])[0]
            np.testing.assert_allclose(b - a, [MEASURED_BASELINE_M, 0.0, 0.0], atol=1e-12)
            # The same rule as the profile study: camera A at the same position.
            _, gs = unit(PROFILES["study"], d, 0.25, along_m)
            np.testing.assert_allclose(gs.unit_origin_fixture(), a, atol=1e-12)
    with pytest.raises(ValueError, match="too small"):
        unit(PROFILES["measured"], 0.5, 1.0, 0.6)


def test_club_cover_of_a_measured_profile_reaches_the_ball_image() -> None:
    """The set ``club-cover`` with the measured unit (camera A 0.20 m behind the reference
    point): the club head covers a part of the first ball image after the impact in camera A,
    never the full image; camera B is in front of the face. From the object truth of the plan
    (no render), 4 shots of the full plan at each distance."""
    (session,) = plan_set("club-cover", "full")
    assert session.along_m == pytest.approx(-0.20)
    from dataclasses import replace

    few = replace(session, shots=session.shots[:4])
    for d in DISTANCES_M:
        spec = session_spec("club-cover", few, profile="measured", distance_m=d, scale=0.25, seed=1)
        assert spec.geometry.unit_origin_fixture()[0] == pytest.approx(-0.20)
        for item in spec.items:
            after = [f for f in item.objects_truth["club"]["flashes"] if not f["before_impact"]]
            assert 0.0 < max(f["cameras"]["a"]["ball_covered"] for f in after) < 0.8
            assert max(f["cameras"]["b"]["ball_covered"] for f in after) < 0.1


# ---------------------------------------------------------------- names, seeds, the manifest


def test_the_names_have_the_profile_at_the_end() -> None:
    for name in MEASURED:
        assert set_label("chips", name) == f"chips-{name}"
        (job,) = jobs(sets=["chips"], profiles=[name], size="ci", distances=[0.5])
        assert job.name == f"chips-0.50m-{name}"
        assert job.key == f"ci/{name}/chips/0.50m/chips-0.50m-{name}"
        assert job.spec().set_name == f"chips-{name}"
        moved = jobs(sets=["moved-plain"], profiles=[name], size="ci", distances=[0.7])[0]
        assert moved.name == f"moved-plain-0.70m-01-turn-{name}"
    # No name of a profile is the name of another profile: the keys and the session names of
    # all the profiles are different (``measured-7`` has ``measured`` in it).
    for size in plans.SIZES:
        todo = jobs(profiles=list(PROFILES), size=size)
        assert len({j.key for j in todo}) == len(todo)
        assert len({j.name for j in todo}) == len(todo)
        for j in todo:
            assert j.key.split("/")[1] == j.profile


def test_the_seeds_of_all_the_sessions_are_different() -> None:
    """The seed has the index of the profile (3 and 4 for the new profiles)."""
    seeds: dict[int, str] = {}
    for size in plans.SIZES:
        for job in jobs(profiles=list(PROFILES), size=size):
            index = list(PROFILES).index(job.profile)
            assert job.seed // 1000 == SETS[job.set_name].seed * 10 + index, job.key
            other = seeds.setdefault(job.seed, job.key.split("/", 1)[1])
            assert other == job.key.split("/", 1)[1], (job.key, other)
    assert jobs(sets=["chips"], profiles=["measured"], size="ci", distances=[0.6])[0].seed == (
        721013100
    )
    assert jobs(sets=["chips"], profiles=["measured-7"], size="ci", distances=[0.6])[0].seed == (
        721014100
    )


def test_the_manifest_has_the_sessions_of_the_measured_profiles() -> None:
    """The spec hash of each session of the new profiles (the sizes ``full`` and ``ci``), and
    the pixel and file hashes of the ``ci`` size on Linux, as for the other profiles."""
    manifest = load_manifest()
    base = manifest_base()
    for name in MEASURED:
        for size, count in (("ci", 48), ("full", 102)):
            todo = jobs(profiles=[name], size=size)
            assert len(todo) == count
            for job in todo:
                entry = manifest["sessions"][job.key]
                assert entry["spec"] == spec_digest(job) == base["sessions"][job.key]["spec"]
                linux = "linux-x86_64"
                assert (linux in (entry.get("pixels") or {})) == (size == "ci"), job.key
                assert (linux in (entry.get("files") or {})) == (size == "ci"), job.key


# ---------------------------------------------------------------- sessions from the command


@pytest.fixture(scope="module")
def measured_out(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The ``ci`` size of ``RENDER_SETS`` at 0.6 m of the two measured profiles, from the
    command (320 x 200 images; 5 shots for each profile)."""
    out = tmp_path_factory.mktemp("sets-measured") / "out"
    for name in MEASURED:
        args = ["sets", str(out), "--size", "ci", "--profile", name]
        args += ["--set", ",".join(RENDER_SETS), "--distance", str(RENDER_DISTANCE_M)]
        assert synth_main(args) == 0
    return out


def _index(out: Path) -> dict[str, Any]:
    return read_json(out / INDEX_FILE)["sessions"]


def test_the_command_writes_the_sessions_of_the_measured_profiles(measured_out: Path) -> None:
    index = _index(measured_out)
    assert sorted(index) == sorted(
        f"ci/{p}/{s}/0.60m/{s}-0.60m-{p}" for p in MEASURED for s in RENDER_SETS
    )
    expected = measured_rig(plans.SCALES["ci"])
    for e in index.values():
        folder = measured_out / e["folder"]
        assert folder.parent == measured_out / e["profile"] / e["set"] / "0.60m"
        doc = json.loads((folder / "session.json").read_text(encoding="utf-8"))
        assert doc["name"] == e["name"] == f"{e['set']}-0.60m-{e['profile']}"
        assert doc["synthetic"]["set"] == f"{e['set']}-{e['profile']}"
        # The notes tell the camera unit and the source of its values.
        seed = doc["synthetic"]["seed"]
        base = default_notes(RENDER_DISTANCE_M, seed)
        assert doc["notes"]["setup"] == f"{base.setup}, camera unit measured"
        assert doc["notes"]["text"] == f"{base.text}. Camera unit measured (source: " + (
            f"{MEASURED_SOURCE})"
        )
        prof = PROFILES[e["profile"]]
        session = read_session(folder)
        assert len(session.records) == SETS[e["set"]].counts["ci"]
        for ref in session.records:
            truth = read_truth(ref.path)
            rig = rig_from_json(truth["rig"])
            assert rig.camera_a == expected.camera_a and rig.camera_b == expected.camera_b
            assert np.array_equal(rig.R_unit_cam_b, expected.R_unit_cam_b)
            assert truth["rig"]["baseline_m"] == pytest.approx(MEASURED_BASELINE_M)
            assert truth["geometry"]["distance_m"] == pytest.approx(RENDER_DISTANCE_M)
            starts = truth["times"]["flash_us"]
            assert len(starts) == prof.count
            assert np.diff(starts).tolist() == [prof.period_us] * (prof.count - 1)
            at_rest = [f["at_rest"] for f in truth["flashes"]]
            assert at_rest == [True] * prof.before + [False] * prof.after
            # The ball at rest is in the two images.
            for cam in "ab":
                img = truth["ball_at_rest"]["cameras"][cam]
                assert img["visible"] and img["r"] <= img["x"] <= rig.model(cam).width_px - img["r"]


def test_the_hashes_of_the_measured_sessions_agree_with_the_manifest(
    measured_out: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The spec hash on each platform; the pixel and file hashes on a platform of the manifest
    (Linux). The file hash uses the rounded floats of ``truth.json``: it does not depend on the
    type of the processor (issue #396)."""
    manifest = load_manifest()
    key = platform_key()
    found = 0
    for k, e in _index(measured_out).items():
        m = manifest["sessions"][k]
        assert e["spec"] == m["spec"], k
        assert e["environment"] == environment()
        if key in (m.get("pixels") or {}):
            found += 1
            assert e["pixels"] == m["pixels"][key], k
    code = synth_main(["sets", str(measured_out), "--verify"])
    text = capsys.readouterr().out
    assert text.count("spec: same as the manifest") == len(_index(measured_out))
    assert "spec: differs" not in text and "pixels: differ" not in text
    if not found:
        pytest.skip(f"the manifest has no pixel hashes for {key}")
    assert code == 0 and "files: differ" not in text


def _errors(values: Any, truth: Any) -> list[float]:
    """The errors of the speed (a part of 1), the VLA and the HLA (degrees)."""
    return [
        abs(values["ball_speed_mps"].value / truth["ball_speed_mps"] - 1.0),
        *(abs(values[k].value - truth[k]) for k in ("vla_deg", "hla_deg")),
    ]


def test_the_analysis_of_the_measured_sessions_gives_the_truth(tmp_path: Path) -> None:
    """The analysis with the synthetic calibration (the measured lens with its distortion, the
    exact geometry) on images of the full size: the three values of each shot come from the two
    cameras and are near the truth. The limits are a part of the targets (1 %, 0.5 degrees).
    Measured on 31 December 2026, the two profiles at the three distances: the largest errors were
    0.06 %, 0.01 degrees and 0.04 degrees.

    Before analysis 0.19.0 this test used the ``ci`` images of 320 x 200 px. The limits of the
    flight fit in pixels are for the full size: on the small images its speed errors were up to
    1.0 % (issue #627)."""
    provider = SyntheticCalibrationProvider()
    worst = [0.0, 0.0, 0.0]
    # Each distance with one profile: the render of the full size is slow.
    todo = [
        job
        for profile, distances in (("measured", [0.5, 0.6, 0.7]), ("measured-7", [0.6]))
        for job in jobs(
            sets=list(RENDER_SETS), profiles=[profile], size="full", distances=distances, count=1
        )
    ]
    assert len(todo) == 4 * len(RENDER_SETS)
    for job in todo:
        session = read_session(write_job(job, tmp_path).folder)
        for ref in session.records:
            truth = read_truth(ref.path)["shot"]
            shot = read_shot(ref.path, load_images=True)
            cal = provider.calibration(session, ref.path, shot)
            assert cal.camera_calibration.cameras["a"].dist == MEASURED_CAMERA_A.dist
            assert cal.camera_calibration.cameras["b"].dist == MEASURED_CAMERA_B.dist
            res = analyse_record(record_input(session, ref.path, shot, provider))
            where = (job.key, ref.number)
            assert res.cameras_used == ("a", "b"), where
            v = res.quality.values
            for key in ("ball_speed_mps", "vla_deg", "hla_deg"):
                assert v[key].status in ("measured", "estimated"), (where, key)
            assert abs(v["ball_speed_mps"].value / truth["ball_speed_mps"] - 1.0) < 0.0025, where
            assert abs(v["vla_deg"].value - truth["vla_deg"]) < 0.1, where
            assert abs(v["hla_deg"].value - truth["hla_deg"]) < 0.25, where
            worst = [max(w, e) for w, e in zip(worst, _errors(v, truth), strict=True)]
    print(f"largest errors: {100 * worst[0]:.3f} %, {worst[1]:.3f} and {worst[2]:.3f} degrees")
