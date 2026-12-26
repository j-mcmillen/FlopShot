"""The shot set ``full-scene`` (issue #416): the scene of a real full swing.

The club head with the shaft, the legs and the shoes of the player and the background are in each
shot record; the unit is at its usual position. The set is the acceptance test of the issues
#414 (ball images in front of the player), #415 and #418. Thus the tests check that the ball
images after the impact are in the two images, and that the legs and the shoes are behind some
of them in each camera. The numbers come from ``truth.json`` and from the geometry of the plan.

The 14 sets that existed before this set must not change: the spec hashes and the pixel hashes
of the manifest before this set are fixed here (``OLD_SETS``).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from flopshot.synth.camera import CAMERAS
from flopshot.synth.cli import main as synth_main
from flopshot.synth.flight import ShotSpec
from flopshot.synth.objects import PlayerOptions, make_player
from flopshot.synth.sets import SETS, jobs, plan_set
from flopshot.synth.sets import plan as plans
from flopshot.synth.sets.build import INDEX_FILE, fully_inside, scene_options
from flopshot.synth.sets.clubs import MIXED_CLUBS
from flopshot.synth.sets.manifest import canonical, load_manifest, platform_key, read_json
from flopshot.synth.sets.profiles import PROFILES, unit
from flopshot.synth.shot import shot_truth

NAME = "full-scene"
#: The profile and the distances of the benchmark of Vision 4 for this set.
PROFILE = "measured"
DISTANCES = (0.5, 0.7)

#: The sets of the manifest of ``main`` at commit 5a0d6a40 (before this set). A set that came
#: later (``difficult-player`` of issue #415, this set) is not in the fixed hashes below.
OLD_SETS = (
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
)
#: The same manifest: the number of sessions, the SHA-256 of ``canonical`` of the spec hash of
#: each session, and of the Linux pixel hash of each session that has one (the size ``ci``).
#: ``--write-manifest`` cannot change these values. The hashes ``files`` are not here: the format
#: version 2 of the manifest changed them (issue #396), and it did not change the two others.
OLD_SESSIONS = 690
OLD_SPECS_SHA256 = "e82564ea094e65b12f29325f83c7a6b21d74004ddaddbc65f32f4c20881c334a"
OLD_PIXELS = 210
OLD_PIXELS_SHA256 = "54372fc4c20ba941d5d2a2f2cbe5be3b4967561a3ee1e81d3714bde4f38fb88c"


@pytest.fixture(scope="module")
def out(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The ``ci`` size with the profile ``measured`` at 0.5 m and 0.7 m, from the command."""
    folder = tmp_path_factory.mktemp("full-scene") / "out"
    args = ["sets", str(folder), "--set", NAME, "--size", "ci", "--profile", PROFILE]
    assert synth_main([*args, "--distance", ",".join(map(str, DISTANCES))]) == 0
    return folder


def _index(out: Path) -> dict[str, Any]:
    return read_json(out / INDEX_FILE)["sessions"]


# ---------------------------------------------------------------- the definition


def test_the_set_is_a_full_swing_with_all_the_objects() -> None:
    d = SETS[NAME]
    assert d.seed == 72_113 and d.objects == "scene"
    assert d.counts == {"full": 100, "ci": 2} and d.shots_per_session is None
    (session,) = plan_set(NAME, "full")
    assert session.objects == "scene" and "scene" in plans.OBJECTS
    # The usual position of the unit, the usual window of the first flash, no movement.
    assert session.along_m is None and session.move_after is None and not session.tee_in_view
    assert session.window_us == plans.DEFAULT_WINDOW_US
    for k, s in enumerate(session.shots):
        assert s.club == MIXED_CLUBS[k % len(MIXED_CLUBS)]
        assert (s.tee_x_m, s.tee_y_m) == (0.0, 0.0)
        assert not s.two_after and not s.until_out
    options = scene_options("scene").json()
    assert {k for k, on in options.items() if on} == {"club", "player", "background"}


def test_jobs_gives_one_session_for_each_profile_and_distance() -> None:
    todo = jobs(sets=[NAME], profiles=list(PROFILES), size="full")
    assert [(j.profile, j.distance_m) for j in todo] == [
        (p, d) for p in PROFILES for d in plans.DISTANCES_M
    ]
    assert all(len(j.session.shots) == 100 for j in todo)


# ---------------------------------------------------------------- the other sets do not change


def test_all_the_set_seeds_are_different() -> None:
    """The seeds of ``SETS`` and of the spin sets (``SPIN_SETS``): one seed gives the shot data
    and the noise of one set only. The names are different too (``set_def`` looks in both)."""
    assert not set(plans.SETS) & set(plans.SPIN_SETS)
    seeds = [d.seed for d in (*plans.SETS.values(), *plans.SPIN_SETS.values())]
    assert len(set(seeds)) == len(seeds)


def test_the_sessions_of_the_other_sets_do_not_change() -> None:
    """The spec hash of each session of ``OLD_SETS`` (the plan, the seed, the name) and the Linux
    pixel hash of each of their ``ci`` sessions are those of the manifest before the set
    ``full-scene``.
    ``tests/test_synth_sets.py`` compares the spec hashes with the code, and the pixels of a new
    render with the manifest."""
    manifest = load_manifest()["sessions"]
    sessions = {k: v for k, v in manifest.items() if k.split("/")[2] in OLD_SETS}
    assert {k.split("/")[2] for k in sessions} == set(OLD_SETS)
    specs = {k: v["spec"] for k, v in sessions.items()}
    assert len(specs) == OLD_SESSIONS
    assert hashlib.sha256(canonical(specs)).hexdigest() == OLD_SPECS_SHA256
    pixels = {k: v["pixels"]["linux-x86_64"] for k, v in sessions.items() if "pixels" in v}
    assert len(pixels) == OLD_PIXELS
    assert hashlib.sha256(canonical(pixels)).hexdigest() == OLD_PIXELS_SHA256


# ---------------------------------------------------------------- the ball images and the player


@dataclass(frozen=True, slots=True)
class View:
    """One ball image after the impact in one camera. ``inside``: its full outline is in the
    image. ``player``: the part (0 to 1) of the ball image and a border of 1 pixel that has the
    legs or the shoes behind it."""

    inside: bool
    player: float


def _views(item: Any, spec: Any) -> dict[str, list[View]]:
    """The ball images after the impact of one shot of the plan (no render)."""
    truth = shot_truth(item.shot, spec.geometry, spec.rig, item.pattern)
    (player,) = [o for o in item.extra if o.name == "player"]
    g = np.linspace(-1.0, 1.0, 41)
    gx, gy = np.meshgrid(g, g)
    disc = gx**2 + gy**2 <= 1.0
    out: dict[str, list[View]] = {}
    for cam in CAMERAS:
        m = spec.rig.model(cam)
        out[cam] = []
        for f in truth.moving():
            p = f.images[cam]
            if not fully_inside(p, m.width_px, m.height_px):
                out[cam].append(View(False, 0.0))
                continue
            r = p.outline_r_px + 1.0
            dirs = spec.rig.rays_unit(
                cam, p.outline_x_px + r * gx[disc], p.outline_y_px + r * gy[disc]
            )
            t = np.full(len(dirs), float(f.flash.t_us))
            hit = player.intersect(spec.rig.pose(cam)[1], dirs, t)
            out[cam].append(View(True, float(np.isfinite(hit.dist_m).mean())))
    return out


@pytest.mark.parametrize("distance_m", DISTANCES)
def test_the_player_is_behind_the_ball_images(distance_m: float) -> None:
    """The first 8 shots of the ``full`` size (each club one time), from the geometry of the
    plan. Of the 100 shots at 0.5 m and 0.7 m (25 December 2026, the seed 72113): each shot has 3
    or more ball images after the impact inside each image, and in each camera the player is
    behind one of them or more (behind 44 % to 72 % of the ball images; vision-plan.md section
    4.8.1)."""
    (job,) = jobs(sets=[NAME], profiles=[PROFILE], distances=[distance_m], count=8)
    spec = job.spec()
    assert {i.club for i in spec.items} == set(MIXED_CLUBS)
    for k, item in enumerate(spec.items):
        for cam, views in _views(item, spec).items():
            assert len(views) == PROFILES[PROFILE].after == 6
            inside = [v for v in views if v.inside]
            assert views[0].inside and len(inside) >= 3, (k, cam)
            assert any(v.player > 0.0 for v in inside), (k, cam)


# ---------------------------------------------------------------- the sessions of the command


def test_each_record_has_the_club_the_player_and_the_background(out: Path) -> None:
    index = _index(out)
    assert sorted(index) == [
        f"ci/{PROFILE}/{NAME}/{d:.2f}m/{NAME}-{d:.2f}m-{PROFILE}" for d in DISTANCES
    ]
    records = 0
    for e in index.values():
        rig, geometry = unit(PROFILES[PROFILE], e["distance_m"], plans.SCALES["ci"])
        w, h = rig.camera_a.width_px, rig.camera_a.height_px
        paths = sorted((out / e["folder"]).rglob("truth.json"))
        assert len(paths) == 2
        for path in paths:
            truth = json.loads(path.read_text(encoding="utf-8"))
            objects = truth["objects"]
            assert set(objects) == {"club", "player", "background"}
            assert objects["club"]["head"]["shaft"] is True
            assert objects["background"]["wall"] is not None
            assert objects["player"]["moves"] is False
            # A right-handed player: on the side opposite the unit.
            assert objects["player"]["hand"] == "right"
            assert all(
                foot[1] == pytest.approx(0.55) for foot in objects["player"]["feet_fixture_m"]
            )
            moving = [f for f in truth["flashes"] if not f["at_rest"]]
            assert len(moving) == 6
            for cam in CAMERAS:
                img = [f["cameras"][cam] for f in moving]
                inside = [
                    i["visible"]
                    and i["r"] <= i["x"] + 0.5 <= w - i["r"]
                    and i["r"] <= i["y"] + 0.5 <= h - i["r"]
                    for i in img
                ]
                assert inside[0] and sum(inside) >= 3, (path.parent.name, cam)
            records += 1
    assert records == 4


def test_the_player_is_in_the_pixels(out: Path) -> None:
    """In the top 30 rows of each image (the legs, the wall and some images of the shaft), the
    pixels where the geometry gives a leg are much brighter (median) than the other pixels."""
    for e in _index(out).values():
        rig, geometry = unit(PROFILES[PROFILE], e["distance_m"], plans.SCALES["ci"])
        shot = ShotSpec(
            ball_speed_mps=50.0, vla_deg=12.0, hla_deg=0.0, launch_us=0.0, spin_rate_rpm=3000.0
        )
        player = make_player(shot, geometry, PlayerOptions())
        for folder in sorted((out / e["folder"] / "records").iterdir()):
            for cam in CAMERAS:
                m = rig.model(cam)
                rows, cols = np.mgrid[0:30, 0 : m.width_px]
                dirs = rig.rays_unit(cam, cols.ravel().astype(float), rows.ravel().astype(float))
                hit = player.intersect(rig.pose(cam)[1], dirs, np.zeros(len(dirs)))
                mask = np.isfinite(hit.dist_m).reshape(rows.shape)
                assert mask.mean() > 0.10, (folder.name, cam)
                data = np.frombuffer((folder / f"cam_{cam}_0.png").read_bytes(), np.uint8)
                image = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)[:30]
                assert np.median(image[mask]) > 3.0 * np.median(image[~mask]), (folder.name, cam)


def test_the_pixels_agree_with_the_manifest(out: Path) -> None:
    manifest = load_manifest()["sessions"]
    key = platform_key()
    for k, e in _index(out).items():
        assert e["spec"] == manifest[k]["spec"]
        if key in (manifest[k].get("pixels") or {}):
            assert e["pixels"] == manifest[k]["pixels"][key], k
