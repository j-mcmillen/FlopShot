"""The fixed shot sets of the benchmark (task V2-T4, issue #72).

"Complete when: the sets are made from fixed seeds, so that each run gives the same images."
The tests make the ``ci`` size of each set (320 x 200 images) with the command, make it again
and compare the bytes, check the hashes against the manifest, check the content of each set
from ``truth.json`` (the club cover, two ball images, a ball out of the frame, the tee positions,
the movement of the unit), and run the benchmark with the empty analysis on the sets.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from flopshot.benchmark.cli import main as benchmark_main
from flopshot.synth.cli import main as synth_main
from flopshot.synth.geometry import place_unit
from flopshot.synth.sets import DISTANCES_M, PROFILES, SETS, jobs, plan_set
from flopshot.synth.sets import plan as plans
from flopshot.synth.sets.build import INDEX_FILE, moved_geometry, session_spec, set_label, write_job
from flopshot.synth.sets.clubs import CLUB_DATA, CLUB_GROUPS
from flopshot.synth.sets.manifest import (
    TRUTH_DECIMALS,
    bytes_digest,
    canonical,
    environment,
    files_digest,
    load_manifest,
    manifest_base,
    platform_key,
    read_json,
    spec_digest,
    update_manifest,
    verify,
)
from flopshot.synth.sets.profiles import (
    DEFAULT_PROFILE,
    SAFETY_FLASHES_MAX,
    SAFETY_PERIOD_MIN_US,
    Profile,
    unit,
)

#: The sets of the issue bullets (each bullet is one set or more).
ISSUE_SETS = {
    "full-driver",
    "full-woods",
    "full-hybrids",
    "full-irons",
    "full-wedges",
    "chips",
    "tee-offset",
    "moved-background",
    "moved-plain",
    "difficult-glare",
    "difficult-round",
    "difficult-out",
    "club-cover",
    "two-images",
}
#: All the sets: the sets of the issue, then the sets that came later.
ALL_SETS = ISSUE_SETS | {"difficult-player"}
#: The sets without ``files`` hashes in the manifest. The bytes of ``truth.json`` depend on the
#: processor (the last digits of a matrix product), and the computer that made ``difficult-player``
#: does not give the ``files`` hashes of the other sets. Its ``pixels`` hashes agree with them.
#: ``--write-manifest`` on a computer where ``--verify`` passes for the other sets adds them.
NO_FILES_HASH = {"difficult-player"}


@pytest.fixture(scope="module")
def ci_out(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The ``ci`` size of all the sets, the profile of the command without ``--profile``
    (``study``), three distances, from the command."""
    out = tmp_path_factory.mktemp("sets") / "out"
    assert synth_main(["sets", str(out), "--size", "ci"]) == 0
    return out


@pytest.fixture(scope="module")
def ci_default_out(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The ``ci`` size of one set of the profile ``default`` (3 flashes, 1500 us apart), three
    distances, from the command: the suite still checks this profile against the manifest."""
    out = tmp_path_factory.mktemp("sets-default") / "out"
    args = ["sets", str(out), "--size", "ci", "--profile", "default", "--set", "difficult-out"]
    assert synth_main(args) == 0
    return out


def _index(out: Path) -> dict[str, Any]:
    return read_json(out / INDEX_FILE)["sessions"]


def _truths(out: Path, entry: dict[str, Any]) -> list[dict[str, Any]]:
    folder = out / entry["folder"]
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.rglob("truth.json"))]


def _entries(out: Path, set_name: str) -> list[dict[str, Any]]:
    return [e for e in _index(out).values() if e["set"] == set_name]


# ---------------------------------------------------------------- definitions


def test_each_issue_bullet_has_a_set_with_a_fixed_seed() -> None:
    assert set(SETS) == ALL_SETS
    seeds = [d.seed for d in SETS.values()]
    assert len(set(seeds)) == len(seeds)
    assert DISTANCES_M == (0.5, 0.6, 0.7)
    for d in SETS.values():
        assert d.counts["full"] >= 10 and 1 <= d.counts["ci"] <= 3
    # Vision 4: "95 of 100 shots" for each club group and distance.
    for group in CLUB_GROUPS:
        assert SETS[f"full-{group}"].counts["full"] == 100


def test_the_clubs_are_the_clubs_of_the_record_format() -> None:
    """Shot record format section 7, without the putter."""
    names = (
        ["DR", "3W", "5W", "7W"]
        + [f"{n}H" for n in range(2, 7)]
        + [f"{n}i" for n in range(2, 10)]
        + ["PW", "GW", "SW", "LW"]
    )
    assert sorted(CLUB_DATA) == sorted(names)
    assert sorted(c for g in CLUB_GROUPS.values() for c in g) == sorted(names)
    for c in CLUB_DATA.values():
        for lo, hi in (c.ball_speed_mps, c.vla_deg, c.spin_rate_rpm, c.smash):
            assert lo < hi
        assert c.smash[0] > 1.0


def test_full_swings_are_in_the_ranges_of_their_club() -> None:
    for group, clubs in CLUB_GROUPS.items():
        (session,) = plan_set(f"full-{group}", "full")
        assert len(session.shots) == 100
        assert {s.club for s in session.shots} == set(clubs)
        for s in session.shots:
            c = CLUB_DATA[s.club]
            assert c.ball_speed_mps[0] <= s.ball_speed_mps <= c.ball_speed_mps[1]
            assert c.vla_deg[0] <= s.vla_deg <= c.vla_deg[1]
            assert c.spin_rate_rpm[0] <= s.spin_rate_rpm <= c.spin_rate_rpm[1]
            smash = s.ball_speed_mps / s.club_speed_mps
            assert c.smash[0] - 1e-12 <= smash <= c.smash[1] + 1e-12
    # Study item O11: shots with a VLA above 24 degrees.
    (wedges,) = plan_set("full-wedges", "full")
    assert sum(s.vla_deg > 24.0 for s in wedges.shots) > 30


def test_the_plan_is_fixed_and_the_ci_shots_are_the_first_full_shots() -> None:
    for name in SETS:
        a = [s.json() for s in plan_set(name, "full")]
        b = [s.json() for s in plan_set(name, "full")]
        assert a == b
        ci = plan_set(name, "ci")
        # Not the chips (the speeds are stratified over the count) and not the moved sets.
        if SETS[name].shots_per_session is None and name != "chips":
            assert ci[0].shots == plan_set(name, "full")[0].shots[: len(ci[0].shots)]


def test_chips_cover_5_to_33_mps_with_overlapping_images() -> None:
    (session,) = plan_set("chips", "full")
    speeds = sorted(s.ball_speed_mps for s in session.shots)
    assert 5.0 <= speeds[0] < 5.3 and 32.7 < speeds[-1] <= 33.0
    # Stratified: one shot in each 0.28 m/s part of the range.
    parts = [math.floor((v - 5.0) / 0.28) for v in speeds]
    assert parts == list(range(100))
    # With 1500 us between flashes, the ball images overlap below 2 r / 1500 us = 28.4 m/s.
    overlap = [v for v in speeds if v * 1500e-6 < 2 * 0.021335]
    assert len(overlap) > 75
    assert {s.club for s in session.shots} == {"PW", "GW", "SW", "LW"}


def test_the_spec_hashes_are_the_hashes_of_the_manifest() -> None:
    """The spec hash is the same on each platform: the manifest has one for each session."""
    manifest = load_manifest()
    base = manifest_base()
    assert manifest["sets"] == base["sets"]
    assert manifest["profiles"] == base["profiles"]
    assert {k: v["spec"] for k, v in manifest["sessions"].items()} == {
        k: v["spec"] for k, v in base["sessions"].items()
    }


#: The profiles that were in ``PROFILES`` before the measured profiles (issue #219), in their
#: sequence. The index of a profile is in the seed of its sessions.
FIRST_PROFILES = ("default", "study", "study-7")
#: SHA-256 of ``canonical`` of the entry ``profiles`` of the manifest for ``FIRST_PROFILES``,
#: and of the spec hash of each of their sessions (414 sessions, the sizes ``full`` and
#: ``ci``), from the manifest of ``main`` at commit 8e52878 (13 December 2026).
FIRST_PROFILES_JSON_SHA256 = "05573c70aa44f97b28badd338ba8ab17e475f82ad26c78eb732ce7dd551a59ce"
FIRST_PROFILES_SPECS_SHA256 = "e6be78f1decd26c5da5a111a57f66168f7fa046f4d519981d6b1a8c2c9aac005"


def test_the_first_three_profiles_do_not_change() -> None:
    """Owner decision of 13 December 2026 (issue #219): a new profile does not change the
    profiles ``default``, ``study`` and ``study-7``. Their place in ``PROFILES`` (thus their
    seeds), their manifest entry and the spec hash of each of their sessions are those of the
    manifest before the new profiles (the sets ``ISSUE_SETS``; a set that came later is not in
    that manifest). The fixed hashes of this test do not come from the
    code: ``--write-manifest`` cannot change them."""
    assert tuple(PROFILES)[: len(FIRST_PROFILES)] == FIRST_PROFILES
    assert DEFAULT_PROFILE == "study"
    manifest = load_manifest()
    profiles = {name: PROFILES[name].json() for name in FIRST_PROFILES}
    assert profiles == {name: manifest["profiles"][name] for name in FIRST_PROFILES}
    assert hashlib.sha256(canonical(profiles)).hexdigest() == FIRST_PROFILES_JSON_SHA256
    for p in profiles.values():
        assert sorted(p) == [
            "baseline_m",
            "cameras",
            "flash_count",
            "flash_period_us",
            "flash_width_us",
            "flashes_before_impact",
            "height_m",
            "note",
        ]
    specs = {}
    for size in plans.SIZES:
        first_sets = [name for name in SETS if name in ISSUE_SETS]
        for job in jobs(sets=first_sets, profiles=list(FIRST_PROFILES), size=size):
            # The seed: the seed of the set, then the index of the profile, of the distance
            # and of the session.
            index = FIRST_PROFILES.index(job.profile)
            assert job.seed // 1000 == SETS[job.set_name].seed * 10 + index, job.key
            specs[job.key] = spec_digest(job)
            assert specs[job.key] == manifest["sessions"][job.key]["spec"], job.key
    assert len(specs) == 414
    assert hashlib.sha256(canonical(specs)).hexdigest() == FIRST_PROFILES_SPECS_SHA256
    assert jobs(sets=["chips"], profiles=["study-7"], size="ci", distances=[0.6])[0].seed == (
        721012100
    )


# ---------------------------------------------------------------- the same bytes


def test_each_ci_set_twice_gives_the_same_bytes(ci_out: Path, tmp_path: Path) -> None:
    index = _index(ci_out)
    assert {e["set"] for e in index.values()} == ALL_SETS
    assert {e["distance_m"] for e in index.values()} == set(DISTANCES_M)
    again = tmp_path / "again"
    for job in jobs(size="ci", distances=[0.5]):
        session = write_job(job, again)
        first = ci_out / index[job.key]["folder"]
        assert files_digest(session.folder) == index[job.key]["files"]
        assert bytes_digest(session.folder) == index[job.key]["bytes"]
        for p in sorted(first.rglob("*")):
            if p.is_file() and p.name != "session.lock":
                assert (session.folder / p.relative_to(first)).read_bytes() == p.read_bytes()


def _hashes_agree_with_the_manifest(out: Path) -> int:
    """Checks the spec hash of each session of ``out`` against the manifest, and the pixel and
    file hashes if the manifest has them for this platform. Returns the number of sessions
    with pixel hashes."""
    manifest = load_manifest()
    key = platform_key()
    found = 0
    for k, e in _index(out).items():
        m = manifest["sessions"][k]
        assert e["spec"] == m["spec"]
        if key in (m.get("pixels") or {}):
            found += 1
            assert e["pixels"] == m["pixels"][key], k
            env = manifest["platforms"][key]
            if key not in (m.get("files") or {}):
                assert e["set"] in NO_FILES_HASH, k
            elif env["generator_version"] == environment()["generator_version"]:
                assert e["files"] == m["files"][key], k
    return found


def test_the_hashes_agree_with_the_manifest_of_this_platform(ci_out: Path) -> None:
    if not _hashes_agree_with_the_manifest(ci_out):
        pytest.skip(f"the manifest has no pixel hashes for {platform_key()}")


def test_a_ci_set_of_the_profile_default_agrees_with_the_manifest(ci_default_out: Path) -> None:
    """The profile ``default`` keeps the names without a profile text (the manifest keys, the
    session names and the set of the synthetic mark), and its spec hashes are in the manifest."""
    index = _index(ci_default_out)
    assert {e["profile"] for e in index.values()} == {"default"}
    assert sorted(index) == [
        f"ci/default/difficult-out/{d:.2f}m/difficult-out-{d:.2f}m" for d in DISTANCES_M
    ]
    for e in index.values():
        assert e["name"] == f"difficult-out-{e['distance_m']:.2f}m"
        (session_json,) = (ci_default_out / e["folder"]).glob("session.json")
        mark = json.loads(session_json.read_text(encoding="utf-8"))["synthetic"]
        assert mark["set"] == "difficult-out" == set_label("difficult-out", "default")
    # The spec hashes always; the pixel and file hashes on a platform of the manifest (CI).
    _hashes_agree_with_the_manifest(ci_default_out)


def test_verify_passes_and_finds_a_changed_file(ci_out: Path, tmp_path: Path, capsys) -> None:
    out = tmp_path / "copy"
    shutil.copytree(ci_out / "study" / "chips", out / "study" / "chips")
    index = read_json(ci_out / INDEX_FILE)
    index["sessions"] = {k: v for k, v in index["sessions"].items() if v["set"] == "chips"}
    (out / INDEX_FILE).write_text(json.dumps(index), encoding="utf-8")
    assert synth_main(["sets", str(out), "--verify"]) == 0
    assert "3 of 3 sessions pass." in capsys.readouterr().out
    truth = next((out / "study" / "chips" / "0.60m").rglob("truth.json"))
    truth.write_bytes(truth.read_bytes().replace(b'"record": 1', b'"record": 1 '))
    assert synth_main(["sets", str(out), "--verify"]) == 1
    text = capsys.readouterr().out
    assert "FAIL ci/study/chips/0.60m/chips-0.60m-study" in text
    assert "the files changed after the run" in text


def _hash_folder(root: Path, truth: Any, *, image: bytes = b"PNG") -> Path:
    """A folder with one record: a ``truth.json`` (JSON data, or bytes) and one other file."""
    folder = root / "0001"
    folder.mkdir(parents=True)
    raw = truth if isinstance(truth, bytes) else json.dumps(truth, indent=1).encode()
    (folder / "truth.json").write_bytes(raw)
    (folder / "a.png").write_bytes(image)
    return root


def test_the_files_hash_uses_the_rounded_floats_of_truth_json(tmp_path: Path) -> None:
    """Issue #396: the last digits of the floats of ``truth.json`` depend on the processor.
    ``files`` does not change for them, and it changes for each true difference."""
    assert TRUTH_DECIMALS == 6

    def truth(d: float = 0.0, zero: float = 0.0, count: int = 3) -> dict[str, Any]:
        return {"count": count, "none": None, "m": [[0.123456789 + d, zero], [1.5 - d, 1280.25]]}

    first = _hash_folder(tmp_path / "first", truth())
    files = files_digest(first)
    small = _hash_folder(tmp_path / "small", truth(1e-12))
    assert (small / "0001/truth.json").read_bytes() != (first / "0001/truth.json").read_bytes()
    assert files_digest(small) == files and bytes_digest(small) != bytes_digest(first)
    minus = _hash_folder(tmp_path / "minus", truth(zero=-0.0))
    assert b"-0.0" in (minus / "0001/truth.json").read_bytes()
    assert files_digest(minus) == files
    # A very small negative value also becomes 0.
    assert files_digest(_hash_folder(tmp_path / "tiny", truth(zero=-1e-12))) == files

    others = {
        "float": _hash_folder(tmp_path / "float", truth(1e-5)),
        "integer": _hash_folder(tmp_path / "integer", truth(count=4)),
        "image": _hash_folder(tmp_path / "image", truth(), image=b"PNH"),
    }
    # Only truth.json is rounded: the same small difference in another JSON file counts.
    for name, d in (("shot", 0.0), ("shot-small", 1e-12)):
        others[name] = _hash_folder(tmp_path / name, truth())
        (others[name] / "0001" / "shot.json").write_text(json.dumps(truth(d)), encoding="utf-8")
    hashes = {files, *(files_digest(p) for p in others.values())}
    assert len(hashes) == len(others) + 1


@pytest.mark.parametrize("raw", [b"{", b"\xff\xfe\xff", b'{"a": NaN}', b""])
def test_a_truth_json_that_is_not_valid_gives_a_clear_message(tmp_path: Path, raw: bytes) -> None:
    folder = _hash_folder(tmp_path / "bad", raw)
    with pytest.raises(ValueError, match=r"0001/truth\.json is not valid JSON"):
        files_digest(folder)


def _one_session(ci_out: Path, out: Path) -> tuple[str, dict[str, Any], Path]:
    """A copy of one session of ``ci_out`` with its index: the key, the entry and the folder."""
    key = "ci/study/chips/0.60m/chips-0.60m-study"
    entry = dict(_index(ci_out)[key])
    shutil.copytree(ci_out / entry["folder"], out / entry["folder"])
    _write_index(out, key, entry)
    return key, entry, out / entry["folder"]


def _write_index(out: Path, key: str, entry: dict[str, Any]) -> None:
    (out / INDEX_FILE).write_text(json.dumps({"sessions": {key: entry}}), encoding="utf-8")


def test_verify_continues_after_a_truth_json_that_is_not_valid(
    ci_out: Path, tmp_path: Path
) -> None:
    _, _, folder = _one_session(ci_out, tmp_path)
    next(folder.rglob("truth.json")).write_bytes(b"{")
    (check,) = verify(tmp_path, load_manifest())
    assert not check.ok
    assert "the files changed after the run (index)" in check.lines
    assert "truth.json is not valid JSON" in check.lines[-1]


def test_an_index_of_an_older_program(ci_out: Path, tmp_path: Path) -> None:
    """An entry without ``bytes`` has the exact bytes in ``files``: ``--verify`` can check it,
    and its hashes do not go into the manifest."""
    key, entry, folder = _one_session(ci_out, tmp_path)
    entry["files"] = entry.pop("bytes")
    _write_index(tmp_path, key, entry)
    assert [c.ok for c in verify(tmp_path, load_manifest())] == [True]
    # The message tells the steps: the same command alone does not make the session again.
    steps = f"remove the session folder {re.escape(entry['folder'])} .* same command again"
    with pytest.raises(ValueError, match=f"older program.*{steps}"):
        update_manifest(tmp_path / "manifest.json", {key: entry})
    with pytest.raises(ValueError, match=f"spec hash differs.*{steps}"):
        update_manifest(tmp_path / "manifest.json", {key: {**entry, "spec": "0"}})
    truth = next(folder.rglob("truth.json"))
    truth.write_bytes(truth.read_bytes() + b" ")
    (check,) = verify(tmp_path, load_manifest())
    assert not check.ok and "the files changed after the run (index)" in check.lines


def test_a_manifest_of_format_version_1_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({**load_manifest(), "format_version": 1}), encoding="utf-8")
    with pytest.raises(ValueError, match="flopshot-shot-sets 1"):
        load_manifest(path)


def test_a_second_run_does_not_write_the_sessions_again(ci_out: Path, capsys) -> None:
    before = sorted(p.name for p in (ci_out / "study" / "chips" / "0.50m").iterdir())
    assert synth_main(["sets", str(ci_out), "--size", "ci", "--set", "chips"]) == 0
    assert "in the index, not written again" in capsys.readouterr().out
    assert sorted(p.name for p in (ci_out / "study" / "chips" / "0.50m").iterdir()) == before


def test_bad_arguments(tmp_path: Path) -> None:
    assert synth_main(["sets", str(tmp_path), "--set", "nothing"]) == 2
    with pytest.raises(SystemExit):
        synth_main(["sets", str(tmp_path), "--distance", "0.8"])


# ---------------------------------------------------------------- content of the sets


def test_the_set_name_is_in_the_synthetic_mark(ci_out: Path) -> None:
    for e in _index(ci_out).values():
        (session_json,) = (ci_out / e["folder"]).glob("session.json")
        mark = json.loads(session_json.read_text(encoding="utf-8"))["synthetic"]
        assert mark["set"] == set_label(e["set"], e["profile"])
        assert mark["generator"] == "flopshot-synth"


def test_the_study_profile_has_its_own_set_name_and_pattern() -> None:
    """``study``: the decided arrangement and the selected pattern (8 flashes, 1750 us, 2 + 6);
    ``study-7``: the alternative (7 flashes, 2000 us, 2 + 5)."""
    for profile, count, period in (("study", 8, 1750), ("study-7", 7, 2000)):
        job = jobs(sets=["two-images"], profiles=[profile], size="ci", distances=[0.6])[0]
        spec = job.spec()
        assert spec.set_name == f"two-images-{profile}"
        (item,) = spec.items
        assert item.pattern.count == count and item.pattern.period_us == period
        rest = [f for f in item.pattern.flashes() if f.end_us <= item.shot.impact_us]
        assert len(rest) == count - 2  # two-images: only 2 flashes after the impact
        rig, _ = unit(PROFILES[profile], 0.6)
        assert np.linalg.norm(rig.t_unit_cam_b) == pytest.approx(0.25)
        toe = math.degrees(math.acos(rig.R_unit_cam_b[2, 2]))
        assert toe == pytest.approx(2 * math.degrees(math.atan(0.125 / 0.60)), abs=1e-6)
        assert toe / 2 == pytest.approx(11.8, abs=0.05)
        job = jobs(sets=["full-driver"], profiles=[profile], size="ci", distances=[0.6])[0]
        item = job.spec().items[0]
        rest = [f for f in item.pattern.flashes() if f.end_us <= item.shot.impact_us]
        assert item.pattern.count == count and len(rest) == 2


def test_the_patterns_are_in_the_range_of_the_safety_calculation() -> None:
    """docs/safety.md section 2.4: 8 flashes or fewer, 1500 us or more apart. Each profile and
    each pattern of each set (``ci`` plans of all the sets; the full plan of difficult-out,
    which adds flashes)."""
    for p in PROFILES.values():
        assert p.count <= SAFETY_FLASHES_MAX and p.period_us >= SAFETY_PERIOD_MIN_US
    with pytest.raises(ValueError, match="safety"):
        Profile("x", 0.25, True, count=9, period_us=1750, before=2)
    with pytest.raises(ValueError, match="safety"):
        Profile("x", 0.25, True, count=8, period_us=1400, before=2)
    todo = jobs(profiles=list(PROFILES), size="ci", distances=[0.5])
    todo += jobs(sets=["difficult-out"], profiles=list(PROFILES), size="full", distances=[0.7])
    for job in todo:
        for item in job.spec().items:
            offsets = item.pattern.offsets()
            assert len(offsets) <= SAFETY_FLASHES_MAX, job.key
            assert min(np.diff(offsets), default=SAFETY_PERIOD_MIN_US) >= SAFETY_PERIOD_MIN_US


def test_the_default_profile_is_the_pattern_of_8_flashes(ci_out: Path) -> None:
    """``flopshot-synth sets`` without ``--profile``: the profile ``study`` (8 flashes, 1750 us
    apart, 2 before the impact and 6 after it, the decided arrangement)."""
    assert DEFAULT_PROFILE == "study"
    for e in _entries(ci_out, "full-driver"):
        assert e["profile"] == "study"
        for t in _truths(ci_out, e):
            starts = t["times"]["flash_us"]
            assert len(starts) == 8 and np.diff(starts).tolist() == [1750] * 7
            assert [f["width_us"] for f in t["flashes"]] == [12] * 8
            assert [f["at_rest"] for f in t["flashes"]] == [True, True, *[False] * 6]
            assert t["rig"]["baseline_m"] == pytest.approx(0.25)


def test_the_profile_default_is_the_firmware_default_pattern() -> None:
    """The profile with the name ``default`` stays: the model rig and 3 flashes, 1500 us apart,
    1 before the impact. Its set names have no profile text."""
    job = jobs(sets=["full-driver"], profiles=["default"], size="ci", distances=[0.6])[0]
    spec = job.spec()
    assert spec.set_name == "full-driver"
    for item in spec.items:
        assert item.pattern.count == 3 and item.pattern.period_us == 1500
        rest = [f for f in item.pattern.flashes() if f.end_us <= item.shot.impact_us]
        assert len(rest) == 1
    rig, _ = unit(PROFILES["default"], 0.6)
    assert np.linalg.norm(rig.t_unit_cam_b) == pytest.approx(0.10)


def test_club_cover_reaches_the_ball_image(ci_out: Path) -> None:
    """The club head covers a part of the first ball image after the impact in camera A, with
    the unit behind the ball (camera A 0.20 m behind the reference point, the placement
    limit). The first flash is in the contact phase or soon after it. Never the full image
    (issue #166)."""
    covers: dict[float, list[float]] = {}
    for e in _entries(ci_out, "club-cover"):
        for t in _truths(ci_out, e):
            r = np.array(t["geometry"]["R_unit_fixture"])
            tt = np.array(t["geometry"]["t_unit_fixture"])
            assert -(tt @ r)[0] == pytest.approx(-0.20)
            club = t["objects"]["club"]
            assert t["times"]["impact_us"] == pytest.approx(club["contact_us"])
            after = [f for f in club["flashes"] if not f["before_impact"]]
            assert 20.0 <= after[0]["t_us"] - club["contact_us"] <= 700.0
            covers.setdefault(e["distance_m"], []).append(after[0]["cameras"]["a"]["ball_covered"])
    assert set(covers) == set(DISTANCES_M)
    for values in covers.values():
        assert all(0.05 < v < 0.8 for v in values)
    assert max(covers[0.7]) < max(covers[0.5])


def test_club_cover_of_the_full_size_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    """The covered fraction for each tenth shot of the full set at each distance, from the object
    truth of the plan (no render). The pull request of issue #166 gives the numbers of all the
    shots: camera A covers a part of each first image after the impact (up to approximately
    0.7 at 0.5 m), never the full image; camera B of the decided arrangement (in front of the
    face) covers only the part that the face cuts from the compressed ball.

    The spec is made only for the shots 0, 10, ..., 90 of the full plan (the object truth of
    each shot costs time). ``launch_us`` gives each of these shots the launch time of its index
    in the full plan, so the items are the same as ``items[::10]`` of the full spec. The object
    truth is the truth of the items (``record_spec`` makes it with ``record_objects``): it is the
    truth that the set writes to ``truth.json``."""
    from dataclasses import replace

    from flopshot.synth.sets import build

    (session,) = plan_set("club-cover", "full")
    assert len(session.shots) == 100 and session.move_after is None
    tenth = replace(session, shots=session.shots[::10])
    full_launch_us = build.launch_us
    monkeypatch.setattr(build, "launch_us", lambda k: full_launch_us(10 * k))
    for profile in ("default", "study"):
        for d in DISTANCES_M:
            spec = session_spec(
                "club-cover", tenth, profile=profile, distance_m=d, scale=0.25, seed=1
            )
            assert len(spec.items) == 10
            a_values, b_values = [], []
            for item in spec.items:
                flashes = item.objects_truth["club"]["flashes"]
                after = [f for f in flashes if not f["before_impact"]]
                a_values.append(max(f["cameras"]["a"]["ball_covered"] for f in after))
                b_values.append(max(f["cameras"]["b"]["ball_covered"] for f in after))
            assert min(a_values) > 0.0 and max(a_values) < 0.8
            if profile == "study":
                assert max(b_values) < 0.1


def test_two_images_have_two_flashes_after_the_impact(ci_out: Path) -> None:
    for e in _entries(ci_out, "two-images"):
        for t in _truths(ci_out, e):
            assert sum(not f["at_rest"] for f in t["flashes"]) == 2
            assert "club" in t["objects"]


def _inside(img: dict[str, Any], w: int, h: int) -> bool:
    """The full outline of the ball image is in the image (``x``, ``y``, ``r``: the circle)."""
    x, y, r = img["x"], img["y"], img["r"]
    return (
        bool(img["visible"])
        and x - r >= -0.5
        and x + r <= w - 0.5
        and y - r >= -0.5
        and (y + r <= h - 0.5)
    )


@pytest.mark.parametrize("profile", ["study", "default"])
def test_a_ball_goes_out_of_the_frame(profile: str, ci_out: Path, ci_default_out: Path) -> None:
    out = ci_out if profile == "study" else ci_default_out
    entries = _entries(out, "difficult-out")
    assert {e["profile"] for e in entries} == {profile} and len(entries) == len(DISTANCES_M)
    for e in entries:
        for t in _truths(out, e):
            w, h = t["rig"]["cameras"]["a"]["width_px"], t["rig"]["cameras"]["a"]["height_px"]
            moving = [f for f in t["flashes"] if not f["at_rest"]]
            assert len(moving) > 2
            assert not all(_inside(moving[-1]["cameras"][c], w, h) for c in "ab")
            # The profile study has 6 flashes after the impact: a fast ball can go out before
            # the last flash. In each camera the first ball image after the impact is inside,
            # and after the first image that is not fully inside, no later image is inside
            # (once out, the ball stays out).
            for c in "ab":
                inside = [_inside(f["cameras"][c], w, h) for f in moving]
                assert inside[0], (e["name"], c)
                first_out = inside.index(False) if False in inside else len(inside)
                assert not any(inside[first_out:]), (e["name"], c, inside)


def test_tee_positions_are_away_from_the_centre_and_in_view(ci_out: Path) -> None:
    for e in _entries(ci_out, "tee-offset"):
        for t in _truths(ci_out, e):
            x, y, _ = t["ball_at_rest"]["position_fixture_m"]
            assert (x, y) != (0.0, 0.0)
            assert plans.TEE_X_RANGE_M[0] <= x <= plans.TEE_X_RANGE_M[1]
            assert plans.TEE_Y_RANGE_M[0] <= y <= plans.TEE_Y_RANGE_M[1]
            w = t["rig"]["cameras"]["a"]["width_px"]
            for c in "ab":
                img = t["ball_at_rest"]["cameras"][c]
                assert img["r"] <= img["x"] <= w - img["r"]


def test_the_unit_moves_between_two_shots(ci_out: Path) -> None:
    for name, background in (("moved-background", True), ("moved-plain", False)):
        for e in _entries(ci_out, name):
            t0, t1 = _truths(ci_out, e)
            assert ("background" in t0["objects"]) is background
            r0 = np.array(t0["geometry"]["R_unit_fixture"])
            r1 = np.array(t1["geometry"]["R_unit_fixture"])
            angle = math.degrees(math.acos(min(1.0, (np.trace(r0.T @ r1) - 1.0) / 2.0)))
            assert angle == pytest.approx(0.5, abs=1e-6)  # ci: the first movement, 0.5 deg
            assert t0["geometry"]["distance_m"] == pytest.approx(t1["geometry"]["distance_m"])


def test_moved_geometry_turns_and_tilts_about_camera_a() -> None:
    g = place_unit(0.6)
    turned = moved_geometry(g, "turn", 0.5)
    np.testing.assert_allclose(turned.unit_origin_fixture(), g.unit_origin_fixture(), atol=1e-12)
    # The optical axis (row 3 of R_unit_fixture: camera Z in the fixture frame) turns 0.5
    # degrees counterclockwise about fixture Z.
    z0, z1 = g.R_unit_fixture[2], turned.R_unit_fixture[2]
    turn = math.degrees(math.atan2(z1[1], z1[0]) - math.atan2(z0[1], z0[0]))
    assert turn == pytest.approx(0.5)
    tilted = moved_geometry(g, "tilt", 0.5)
    z2 = tilted.R_unit_fixture[2]
    assert math.degrees(math.asin(z0[2]) - math.asin(z2[2])) == pytest.approx(0.5, abs=1e-3)
    assert moved_geometry(g, "none", 0.0) is g
    full = plan_set("moved-background", "full")
    assert len(full) == 10 and all(len(s.shots) == 6 for s in full)
    assert {s.move for s in full} == set(plans.MOVES)


def test_difficult_images_have_their_objects(ci_out: Path) -> None:
    (e,) = [e for e in _entries(ci_out, "difficult-glare") if e["distance_m"] == 0.5]
    (t,) = _truths(ci_out, e)
    assert len(t["objects"]["background"]["glare_patches"]) == 2
    for e in _entries(ci_out, "difficult-round"):
        (t,) = _truths(ci_out, e)
        rounds = t["objects"]["background"]["round_objects"]
        assert len(rounds) == 5
        assert all(o["cameras"][c]["visible"] for o in rounds[2:] for c in "ab")
    for e in _entries(ci_out, "difficult-player"):
        for t in _truths(ci_out, e):
            assert set(t["objects"]) == {"player", "background"}


# ---------------------------------------------------------------- the benchmark


def test_the_ci_sets_run_through_the_benchmark(ci_out: Path, tmp_path: Path) -> None:
    sessions = sorted(str(ci_out / e["folder"]) for e in _index(ci_out).values())
    report = tmp_path / "report"
    code = benchmark_main(
        [*sessions, "--out", str(report), "--analysis", "empty", "--no-write-results"]
    )
    assert code == 0
    with (report / "summary.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    groups = {(r["group_kind"], r["group"]) for r in rows}
    assert {g for k, g in groups if k == "set"} == {f"{s}-study" for s in ALL_SETS}
    assert {g for k, g in groups if k == "distance"} == {"0.50 m", "0.60 m", "0.70 m"}
    shots = sum(len(_truths(ci_out, e)) for e in _index(ci_out).values())
    total = [r for r in rows if r["group_kind"] == "all" and r["key"] == "ball_speed_mps"]
    assert int(total[0]["shots"]) == shots


def test_an_empty_set_name_is_refused(tmp_path: Path) -> None:
    from dataclasses import replace

    from flopshot.synth.session import write_session

    spec = jobs(sets=["chips"], size="ci", distances=[0.5])[0].spec()
    with pytest.raises(ValueError, match="set name"):
        write_session(replace(spec, set_name=" "), tmp_path)
    assert not any(tmp_path.iterdir())
