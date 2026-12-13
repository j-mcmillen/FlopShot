"""The core set of frames (``core_set.py``, ``tests/data/core``; issue #254).

- Fast tests: the files agree with the hashes of the manifest, the size of all the data files
  is below the limit of the owner (40 MB), the frames are 8-bit grey PNG files, a test gets
  read-only arrays.
- Full tier only (``test_a_new_render_agrees_with_the_stored_frames``): each scene is rendered
  again and compared with its stored files, within a tolerance (``core_set.compare_scene``).
  It runs when all tests run (``uv run pytest`` with no test file and no ``-m``), or with the
  environment variable ``FLOPSHOT_TESTS_TIER=full`` (the workflow of the full run sets it).
"""

from __future__ import annotations

import json
import os

import core_set
import cv2
import numpy as np
import pytest
import tee_scenes
import tiers

SHOTS = core_set.names("shot")
#: The scenes of the ray tracer: the comparison with a new render is for these.
RENDERED = [n for n in core_set.names() if n not in core_set.names("tee")]
TEES = core_set.names("tee")


def full_tier(config: pytest.Config) -> bool:
    """True when this run is the full tier (README, section "The tiers of the tests")."""
    tier = os.environ.get("FLOPSHOT_TESTS_TIER", "").strip().lower()
    if tier:
        return tier == "full"
    no_files = config.args_source == pytest.Config.ArgsSource.TESTPATHS
    return no_files and not config.option.markexpr and not config.option.keyword


# --------------------------------------------------------------------------- the files


def test_the_files_agree_with_the_hashes_of_the_manifest() -> None:
    assert core_set.check_files() == []


def test_all_the_data_files_together_are_below_the_limit() -> None:
    # Decision of the owner (issue #254): 40 MB for all files of tests/data, plain git.
    assert core_set.LIMIT_BYTES == 40_000_000
    files = core_set.data_files()
    size = sum(p.stat().st_size for p in files)
    assert size <= core_set.LIMIT_BYTES, f"{size / 1e6:.1f} MB in {len(files)} files"
    # Each data file is a file of the core set: a new folder needs a decision.
    assert all(p.parent == core_set.CORE for p in files)


def test_the_manifest_has_the_parameters_the_truth_and_the_files_of_each_scene() -> None:
    data = json.loads(core_set.MANIFEST.read_text(encoding="utf-8"))
    assert data["format"] == 1
    assert len(SHOTS) >= 30 and len(TEES) >= 8
    seen: set[str] = set()
    for name, entry in data["scenes"].items():
        assert set(entry) == {"kind", "params", "truth", "files"}, name
        assert entry["kind"] in core_set.BUILDERS
        keys = set(entry["files"])
        if entry["kind"] == "tee":
            assert keys == {"frame"}
            assert set(entry["truth"]) == {"balls", "radius_px", "zone"}
        elif entry["kind"] == "fixture":
            assert keys == {"a", "b"}
            for cam in ("a", "b"):
                assert len(entry["truth"]["cameras"][cam]) == 4, name
        elif entry["kind"] == "room":
            assert keys == {"a", "b"} and entry["truth"]["fixture"] is False
        else:
            blur = entry["params"].get("lens_blur_px") is not None
            assert keys == ({"a", "b", "a_blur", "b_blur"} if blur else {"a", "b"})
            truth = entry["truth"]
            assert truth["flashes"] >= 2 and truth["ball_speed_mps"] > 0.0
            for cam in ("a", "b"):
                assert truth["cameras"][cam]["moving"], name
        for f in entry["files"].values():
            assert f["name"].startswith(name + "_") and f["name"].endswith(".png")
            assert len(f["sha256"]) == 64
            assert f["name"] not in seen
            seen.add(f["name"])
    # The kinds of pictures that the issue names.
    params = [data["scenes"][n]["params"] for n in SHOTS]
    assert {p["distance_m"] for p in params} == {0.5, 0.7}
    assert len({(p["speed_mps"], p["vla_deg"]) for p in params}) >= 8
    assert any(p.get("marked") for p in params)
    assert any(p.get("objects") == "club" for p in params)
    assert any(p.get("objects") == "glare" for p in params)
    # The calibration fixture and the room (the tests of the calibration).
    assert len(core_set.names("fixture")) >= 6 and core_set.names("room")


def test_the_manifest_is_not_a_part_of_the_app() -> None:
    # Only tests read the truth: the folder is in tests/, and the app has no path to it.
    assert core_set.CORE.is_relative_to(tiers.TESTS)
    for path in tiers.SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "core_set" not in text and "tests/data" not in text, path.name


@pytest.mark.parametrize("name", [SHOTS[0], SHOTS[-1], TEES[0]])
def test_a_frame_is_an_8_bit_grey_image_that_a_test_cannot_change(name: str) -> None:
    scene = core_set.scene(name)
    assert scene is core_set.scene(name)
    for image in scene.images.values():
        assert image.dtype == np.uint8 and image.shape == (800, 1280)
        assert not image.flags.writeable
        with pytest.raises(ValueError):
            image[0, 0] = 1


def test_each_file_is_a_lossless_8_bit_grey_png() -> None:
    for name in core_set.names():
        for f in core_set.manifest()["scenes"][name]["files"].values():
            data = (core_set.CORE / f["name"]).read_bytes()
            assert data[:8] == b"\x89PNG\r\n\x1a\n"
            # The header: width 1280, height 800, bit depth 8, colour type 0 (grey).
            assert data[12:16] == b"IHDR"
            assert int.from_bytes(data[16:20]) == 1280 and int.from_bytes(data[20:24]) == 800
            assert (data[24], data[25]) == (8, 0)


def test_the_truth_of_a_shot_gives_the_circles_of_the_ball_images() -> None:
    scene = core_set.scene("flight-d05-0")
    assert scene.truth["flashes"] == 3
    for cam in ("a", "b"):
        rest = scene.at_rest(cam)
        assert rest is not None and rest.visible and 40.0 < rest.outline_r_px < 70.0
        moving = scene.moving(cam)
        assert len(moving) == 2
        # The ball moves to the target: to the right in the image of the default rig.
        assert rest.outline_x_px < moving[0].outline_x_px < moving[1].outline_x_px
        # The ball image is bright at the place of the truth.
        image = scene.images[cam]
        m = moving[0]
        assert image[round(m.outline_y_px), round(m.outline_x_px)] > 60


# --------------------------------------------------------------------------- the tee scenes


def test_the_tee_scenes_of_the_core_set_are_the_scenes_of_the_tee_watcher_tests() -> None:
    # No ball and one ball in the zone, not lit and lit, the 4 noise fields.
    assert len(TEES) == 16
    for seed in range(4):
        for lit in (False, True):
            assert core_set.tee_image((), lit, seed=seed) is not None
            assert core_set.tee_image([tee_scenes.IN_ZONE], lit, seed=seed) is not None
    # A scene with different values is not in the set.
    assert core_set.tee_image([tee_scenes.IN_ZONE], True, seed=0, strobe=99) is None
    assert core_set.tee_image([(100.0, 100.0)], True, seed=0) is None
    assert core_set.tee_image((), True, seed=4) is None


@pytest.mark.parametrize("name", TEES)
def test_a_stored_tee_scene_is_the_scene_that_the_helper_draws(name: str) -> None:
    # Fast (a drawn frame, no render): thus not only in the full tier.
    assert core_set.compare_scene(name) == []


#: The fixture ``cached_tee_scenes`` of conftest.py takes the stored frames through this name.
STORED_TEE_SCENES = core_set.tee_image


def test_the_fixture_of_the_tee_scenes_gives_the_stored_frames(cached_tee_scenes) -> None:
    image = tee_scenes.scene([tee_scenes.IN_ZONE], lit=True, seed=6)
    assert image is core_set.scene("tee-ball-lit-2").images["frame"]
    assert not image.flags.writeable
    # A scene that is not in the set is drawn, and it is also read-only.
    other = tee_scenes.scene([tee_scenes.IN_ZONE], lit=True, seed=6, strobe=120)
    assert not other.flags.writeable and not np.array_equal(other, image)


def test_each_test_file_of_the_tee_watcher_with_kept_scenes_uses_the_stored_frames() -> None:
    for path in sorted(tiers.TESTS.glob("test_*.py")):
        text = path.read_text(encoding="utf-8")
        if 'usefixtures("cached_tee_scenes")' in text:
            assert "STORED_TEE_SCENES = core_set.tee_image" in text, path.name


# --------------------------------------------------------------------------- the comparison


def test_the_comparison_finds_a_frame_that_is_not_the_scene() -> None:
    # The statistic of the comparison on frames that are drawn here (no render): noise alone
    # stays below the limit; a disc that moves by 0.15 px or gets 2 % brighter does not.
    from flopshot.synth import expose
    from flopshot.synth.camera import SensorModel

    sensor = SensorModel()

    def signal(x: float, level: float) -> np.ndarray:
        image = np.full((200, 320), 300.0)
        centre = (round(x * 16), 100 * 16)
        cv2.circle(image, centre, 30 * 16, level, thickness=-1, lineType=cv2.LINE_AA, shift=4)
        return image

    base = signal(160.0, 6000.0)
    stored = expose(base, sensor, np.random.default_rng(1))
    assert core_set.shot_difference(stored, base, sensor) < 0.75 * core_set.COMPARE_LIMIT_DN
    assert core_set.shot_difference(stored, signal(160.15, 6000.0), sensor) > (
        core_set.COMPARE_LIMIT_DN
    )
    assert core_set.shot_difference(stored, signal(160.0, 6120.0), sensor) > (
        core_set.COMPARE_LIMIT_DN
    )


@pytest.mark.parametrize("name", RENDERED)
def test_a_new_render_agrees_with_the_stored_frames(name: str, request) -> None:
    if not full_tier(request.config):
        pytest.skip("only in the full tier (all tests, or FLOPSHOT_TESTS_TIER=full)")
    assert core_set.compare_scene(name) == []


def test_the_rule_of_the_full_tier(monkeypatch: pytest.MonkeyPatch, request) -> None:
    monkeypatch.setenv("FLOPSHOT_TESTS_TIER", "full")
    assert full_tier(request.config)
    monkeypatch.setenv("FLOPSHOT_TESTS_TIER", "changed")
    assert not full_tier(request.config)
