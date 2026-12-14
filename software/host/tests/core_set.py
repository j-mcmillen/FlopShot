"""The core set: a small fixed set of frames with known truth, kept in the repository
(``tests/data/core``; issue #254; README, section "The core set of frames").

A test that asks "does the algorithm give the correct answer on this picture" does not need a
new render: it needs a known picture and the truth of that picture. The core set gives both.
The frames are lossless 8-bit grey PNG files (the bit depth of the cameras). ``manifest.json``
has, for each scene: the kind, the parameters, the truth values that the tests need, and the
SHA-256 of each file.

Kinds of scenes:

``shot``
    The two frames of a shot of ``flopshot.synth`` (cameras ``a`` and ``b``): a ball in flight,
    with or without a marked ball, a club head or glare. With the parameter ``lens_blur_px``
    there are two more files (``a_blur``, ``b_blur``): the same frames through a lens blur.
``fixture``
    One calibration frame pair of the calibration fixture on the mat, with or without the
    room behind the mat, at the first place or at a second place of the fixture.
``room``
    The same view without the fixture: the room and a ball on the tee.
``tee``
    One frame of ``tee_scenes.scene`` (the pictures of the tee watcher tests).

Only tests read the manifest. The analysis code gets the frames, never the truth.

Commands (run them in ``software/host``)::

    uv run python tests/core_set.py make           makes each file again from the manifest
    uv run python tests/core_set.py make <name>    only these scenes
    uv run python tests/core_set.py check          compares the files with the manifest
    uv run python tests/core_set.py compare        renders each scene and compares (slow)

``make`` reads the parameters of each scene from the manifest, renders the scene, and writes the
files, the truth and the hashes. To add a scene, add its name, kind and parameters to the
manifest (``files`` and ``truth`` can be empty) and run ``make <name>``. Make the set on Linux:
the last bits of a render are not the same on Windows, and the hashes are for the stored files.

The test of the full tier (``test_core_set.py``) renders each scene again and compares it with
the stored file (``compare_scene``), so that a change of the renderer that moves the pictures
is found. The comparison is not bit for bit; the text of ``compare_scene`` gives the tolerance
and its reason.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import json
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

import cv2
import numpy as np

TESTS = Path(__file__).resolve().parent
#: All the data files of the tests. The limit of the owner is for all of them together.
DATA = TESTS / "data"
CORE = DATA / "core"
MANIFEST = CORE / "manifest.json"
#: The largest size of all the files of ``tests/data`` (decision of the owner, issue #254).
LIMIT_BYTES = 40 * 1000 * 1000

LAUNCH_US = 1_000_000.0
#: The spin of a marked ball of the core set (rad/s, unit frame), as the detector tests use.
MARKED_SPIN_RADPS = (0.0, 0.0, -300.0)

#: ``compare_scene``, kind ``shot``: the standard deviation of the Gaussian that is applied to
#: the stored frame and to the expected frame before the comparison (px).
COMPARE_BLUR_PX = 3.0
#: The number of noise samples for the expected frame.
COMPARE_SAMPLES = 8
#: The largest difference between the two blurred frames (grey levels).
COMPARE_LIMIT_DN = 2.5
#: Kind ``tee``: the largest difference of one pixel (grey levels).
TEE_LIMIT_DN = 1


# --------------------------------------------------------------------------- the manifest


@functools.cache
def manifest() -> dict[str, Any]:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def names(kind: str | None = None, prefix: str = "") -> list[str]:
    """The names of the scenes (of one kind, with a prefix), in the order of the manifest."""
    return [
        n
        for n, s in manifest()["scenes"].items()
        if (kind is None or s["kind"] == kind) and n.startswith(prefix)
    ]


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def data_files() -> list[Path]:
    """Each file of ``tests/data``."""
    return sorted(p for p in DATA.rglob("*") if p.is_file())


@dataclass(frozen=True, slots=True)
class CoreBall:
    """The truth of one ball image: the circle of its outline (the names of
    ``flopshot.synth.projection.BallProjection``)."""

    outline_x_px: float
    outline_y_px: float
    outline_r_px: float
    visible: bool


@dataclass(frozen=True, slots=True, eq=False)
class CoreScene:
    """One scene of the core set. The arrays, the parameters and the truth are read-only (a
    dict of the manifest is a read-only view, a list is a tuple): a test cannot change the
    input of another test."""

    name: str
    kind: str
    params: Mapping[str, Any]
    truth: Mapping[str, Any]
    images: dict[str, np.ndarray]

    def moving(self, cam: str) -> tuple[CoreBall, ...]:
        """Kind ``shot``: the truth of the moving ball images of one camera."""
        return tuple(_ball(b) for b in self.truth["cameras"][cam]["moving"])

    def at_rest(self, cam: str) -> CoreBall | None:
        """Kind ``shot``: the truth of the ball at rest (None: no flash before the impact)."""
        b = self.truth["cameras"][cam]["at_rest"]
        return None if b is None else _ball(b)


def _ball(b: dict[str, Any]) -> CoreBall:
    return CoreBall(float(b["x"]), float(b["y"]), float(b["r"]), bool(b["visible"]))


def _read_only(value: Any) -> Any:
    """A read-only copy of a value of the manifest: a dict becomes a read-only view, a list a
    tuple."""
    if isinstance(value, dict):
        return MappingProxyType({k: _read_only(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(_read_only(v) for v in value)
    return value


def read_png(path: Path) -> np.ndarray:
    image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED)
    if image is None or image.dtype != np.uint8 or image.ndim != 2:
        raise ValueError(f"{path.name} is not an 8-bit grey PNG file")
    return image


@functools.lru_cache(maxsize=48)
def scene(name: str) -> CoreScene:
    """The scene with its frames from the files (kept in memory, read-only)."""
    entry = manifest()["scenes"][name]
    images = {}
    for key, f in entry["files"].items():
        image = read_png(CORE / f["name"])
        image.flags.writeable = False
        images[key] = image
    return CoreScene(
        name,
        entry["kind"],
        _read_only(entry["params"]),
        _read_only(entry["truth"]),
        images,
    )


# --------------------------------------------------------------------------- kind "shot"


@dataclass(frozen=True, slots=True, eq=False)
class ShotSetup:
    """The objects of a scene of the kind ``shot``, from its parameters (no render)."""

    profile: Any
    rig: Any
    geometry: Any
    shot: Any
    pattern: Any
    strobe: Any
    extra: tuple[Any, ...]
    ball: Any


def shot_setup(params: dict[str, Any]) -> ShotSetup:
    """Parameters of a ``shot`` scene: ``profile`` (a name of ``flopshot.synth.sets.profiles``),
    ``distance_m``, ``speed_mps``, ``vla_deg``, ``hla_deg``, ``phase`` (the image time of the
    first flash after the impact, as a part of the flash period), ``seed`` (the noise). Optional:
    ``strobe_e_per_us`` (the brightness of the strobe), ``marked`` (a ball with dots),
    ``objects`` (``club`` or ``glare``: the objects of the sets, with ``club`` and
    ``club_speed_mps``), ``lens_blur_px``."""
    from flopshot.synth import ShotSpec
    from flopshot.synth.objects import record_objects
    from flopshot.synth.objects.marked import BallPattern, MarkedBall
    from flopshot.synth.scene import Strobe
    from flopshot.synth.sets import profiles
    from flopshot.synth.sets.build import scene_options

    prof = profiles.PROFILES[params["profile"]]
    rig, geometry = profiles.unit(prof, float(params["distance_m"]))
    shot = ShotSpec(
        ball_speed_mps=float(params["speed_mps"]),
        vla_deg=float(params["vla_deg"]),
        hla_deg=float(params["hla_deg"]),
        launch_us=LAUNCH_US,
        club_speed_mps=params.get("club_speed_mps"),
    )
    strobe = None
    if params.get("strobe_e_per_us") is not None:
        strobe = Strobe(e_per_us_at_ref=float(params["strobe_e_per_us"]))
    extra: tuple[Any, ...] = ()
    ball = None
    objects = params.get("objects", "none")
    first_after_us = float(params["phase"]) * prof.period_us
    if objects != "none":
        # The objects of the sets. With a club head the shot gets the contact time of the
        # club model, and the flashes are placed around the start of the contact.
        from flopshot.synth.objects.club import club_shot

        options = scene_options(objects)
        if options.club is not None:
            shot = club_shot(shot, options.club, params.get("club"))
        pattern = profiles.pattern(prof, shot.impact_us, first_after_us)
        objs = record_objects(options, shot, geometry, rig, pattern, club_label=params.get("club"))
        extra, ball = objs.extra, objs.ball
    else:
        pattern = profiles.pattern(prof, LAUNCH_US, first_after_us)
    if params.get("marked"):
        spin = np.array(MARKED_SPIN_RADPS)
        ball = MarkedBall(shot.flight(geometry), BallPattern("dots"), spin)
    return ShotSetup(prof, rig, geometry, shot, pattern, strobe, extra, ball)


def _shot_truth(setup: ShotSetup) -> dict[str, Any]:
    from flopshot.synth import shot_truth

    truth = shot_truth(setup.shot, setup.geometry, setup.rig, setup.pattern)

    def circle(p: Any) -> dict[str, Any]:
        return {
            "x": p.outline_x_px,
            "y": p.outline_y_px,
            "r": p.outline_r_px,
            "visible": bool(p.visible),
        }

    rest = any(f.at_rest for f in truth.flashes)
    cameras = {}
    for cam in ("a", "b"):
        cameras[cam] = {
            "at_rest": circle(truth.at_rest_images[cam]) if rest else None,
            "moving": [circle(f.images[cam]) | {"t_us": f.flash.t_us} for f in truth.moving()],
        }
    return {
        "flashes": len(setup.pattern.flashes()),
        "ball_speed_mps": truth.data.ball_speed_mps,
        "vla_deg": truth.data.vla_deg,
        "hla_deg": truth.data.hla_deg,
        "cameras": cameras,
    }


@dataclass(frozen=True, slots=True, eq=False)
class Built:
    """A scene made again: the frames, the truth, and for the kind ``shot`` the signal in
    electrons of each camera with its sensor (for ``compare_scene``)."""

    images: dict[str, np.ndarray]
    truth: dict[str, Any]
    electrons: dict[str, np.ndarray]
    sensors: dict[str, Any]


def _lens_blur(electrons: np.ndarray, sigma_px: float) -> np.ndarray:
    return cv2.GaussianBlur(electrons.astype(np.float64), (0, 0), sigma_px)


def _build_shot(params: dict[str, Any]) -> Built:
    from flopshot.synth import camera_rng, expose, render_shot

    s = shot_setup(params)
    seed = int(params["seed"])
    frames = render_shot(
        s.shot,
        s.geometry,
        s.rig,
        s.pattern,
        seed=seed,
        strobe=s.strobe,
        extra=s.extra,
        ball=s.ball,
    )
    images = dict(frames.images)
    electrons = {cam: frames.electrons[cam].astype(np.float64) for cam in ("a", "b")}
    sensors = {cam: s.rig.sensor(cam) for cam in ("a", "b")}
    blur = params.get("lens_blur_px")
    if blur is not None:
        for cam in ("a", "b"):
            key = f"{cam}_blur"
            electrons[key] = _lens_blur(frames.electrons[cam], float(blur))
            sensors[key] = sensors[cam]
            images[key] = expose(electrons[key], sensors[cam], camera_rng(seed, cam))
    return Built(images, _shot_truth(s), electrons, sensors)


# ------------------------------------------------------------- kinds "fixture" and "room"

#: The shot of a ``room`` scene (the room with a ball on the tee, no fixture), as the
#: calibration tests use it: speed (m/s), VLA and HLA (degrees).
ROOM_SHOT = (45.0, 15.0, 0.0)
POSES = ("turn5", "shift6", "shift10")


@dataclass(frozen=True, slots=True, eq=False)
class FixtureSetup:
    """The objects of a scene of the kind ``fixture`` or ``room`` (no render). ``fixture`` is
    None for a ``room`` scene."""

    rig: Any
    geometry: Any
    fixture: Any
    extra: tuple[Any, ...]


def fixture_setup(params: dict[str, Any]) -> FixtureSetup:
    """Parameters of a ``fixture`` scene (one calibration frame pair of the calibration
    fixture) and of a ``room`` scene (the same view without the fixture, with a ball on the
    tee): ``rig`` (``{"profile", "distance_m"}`` of the sets, or ``{"baseline_m", "mode",
    "distance_m"}`` of ``flopshot.synth.study.arrangement``), ``seed`` (the noise). Optional:
    ``background`` (the room behind the mat), ``pose`` (the fixture at a second place:
    ``turn5``, ``shift6`` or ``shift10``, as ``test_calibration_presence_state.py``)."""
    from flopshot.synth.geometry import SessionGeometry
    from flopshot.synth.objects import BackgroundOptions, make_background, make_fixture
    from flopshot.synth.sets import profiles
    from flopshot.synth.sets.build import moved_geometry
    from flopshot.synth.study.arrangement import Arrangement, place

    r = params["rig"]
    if "profile" in r:
        rig, geometry = profiles.unit(profiles.PROFILES[r["profile"]], float(r["distance_m"]))
    else:
        p = place(Arrangement(float(r["baseline_m"]), r["mode"]), float(r["distance_m"]))
        rig, geometry = p.rig, p.geometry
    pose = params.get("pose")
    if pose == "turn5":
        geometry = moved_geometry(geometry, "turn", 5.0)
    elif pose is not None:
        shift = {"shift6": 0.06, "shift10": 0.10}[pose]
        geometry = SessionGeometry(
            geometry.R_unit_fixture,
            geometry.t_unit_fixture + geometry.R_unit_fixture[:, 0] * shift,
        )
    extra: tuple[Any, ...] = ()
    if params.get("background"):
        extra = (make_background(geometry, BackgroundOptions()),)
    return FixtureSetup(rig, geometry, make_fixture(geometry), extra)


def _build_fixture(params: dict[str, Any]) -> Built:
    from flopshot.synth import project_ball
    from flopshot.synth.objects import render_calibration_frames

    s = fixture_setup(params)
    (frame,) = render_calibration_frames(
        s.fixture,
        s.rig,
        first_us=int(LAUNCH_US),
        frames=1,
        count=1,
        width_us=16,
        seed=int(params["seed"]),
        extra=s.extra,
    )
    balls = {}
    for cam in ("a", "b"):
        balls[cam] = {}
        for name in s.fixture.definition.ball_names:
            p = project_ball(s.rig, cam, s.fixture.ball_unit_m(name), s.fixture.radii_m[name])
            balls[cam][name] = {
                "x": p.outline_x_px,
                "y": p.outline_y_px,
                "r": p.outline_r_px,
                "visible": bool(p.visible),
            }
    electrons = {cam: frame.electrons[cam].astype(np.float64) for cam in ("a", "b")}
    sensors = {cam: s.rig.sensor(cam) for cam in ("a", "b")}
    return Built(dict(frame.images), {"flashes": 1, "cameras": balls}, electrons, sensors)


def _build_room(params: dict[str, Any]) -> Built:
    from flopshot.synth import FlashPattern, ShotSpec, build_scene, render_frames

    s = fixture_setup(params)
    speed, vla, hla = ROOM_SHOT
    shot = ShotSpec(ball_speed_mps=speed, vla_deg=vla, hla_deg=hla, launch_us=LAUNCH_US)
    flashes = FlashPattern(first_us=int(LAUNCH_US), count=1, width_us=16).flashes()
    frames = render_frames(
        build_scene(shot, s.geometry, extra=s.extra), s.rig, flashes, seed=int(params["seed"])
    )
    electrons = {cam: frames.electrons[cam].astype(np.float64) for cam in ("a", "b")}
    sensors = {cam: s.rig.sensor(cam) for cam in ("a", "b")}
    return Built(dict(frames.images), {"flashes": 1, "fixture": False}, electrons, sensors)


# --------------------------------------------------------------------------- kind "tee"


def _plain(value: Any) -> Any:
    """A value of the manifest form: a NumPy scalar becomes the Python value, a tuple a list."""
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, tuple | list):
        return [_plain(v) for v in value]
    return value


def tee_params(balls: Any, lit: bool, **changes: Any) -> dict[str, Any]:
    """The parameters of a ``tee`` scene in the form of the manifest (``tee_scenes.scene``).
    NumPy scalars are permitted (for example ``strobe=np.int64(120)``)."""
    return {
        "balls": [[float(x), float(y)] for x, y in balls],
        "lit": bool(lit),
        **{k: _plain(v) for k, v in sorted(changes.items())},
    }


def _build_tee(params: dict[str, Any]) -> Built:
    import tee_scenes

    changes = {k: v for k, v in params.items() if k not in ("balls", "lit")}
    if changes.get("lamp") is not None:
        changes["lamp"] = tuple(changes["lamp"])
    balls = [tuple(b) for b in params["balls"]]
    image = tee_scenes.scene(balls, lit=params["lit"], **changes)
    truth = {
        "balls": params["balls"],
        "radius_px": changes.get("radius", tee_scenes.BALL_R),
        "zone": [tee_scenes.ZONE.cx, tee_scenes.ZONE.cy, tee_scenes.ZONE.r],
    }
    return Built({"frame": image}, truth, {}, {})


@functools.cache
def _tee_index() -> dict[str, str]:
    return {
        json.dumps(s["params"], sort_keys=True): n
        for n, s in manifest()["scenes"].items()
        if s["kind"] == "tee"
    }


def tee_image(balls: Any, lit: bool, **changes: Any) -> np.ndarray | None:
    """The stored frame of ``tee_scenes.scene(balls, lit=lit, **changes)`` (read-only), or
    None if the core set does not have this scene."""
    name = _tee_index().get(json.dumps(tee_params(balls, lit, **changes), sort_keys=True))
    return None if name is None else scene(name).images["frame"]


# --------------------------------------------------------------------------- make and compare

BUILDERS = {
    "shot": _build_shot,
    "fixture": _build_fixture,
    "room": _build_room,
    "tee": _build_tee,
}


def build(kind: str, params: dict[str, Any]) -> Built:
    """Make the frames and the truth of a scene from its parameters."""
    return BUILDERS[kind](params)


def compare_scene(name: str) -> list[str]:
    """Render the scene again and compare it with the stored files. It gives the problems (an
    empty list: the stored files agree with the renderer).

    Not bit for bit: the last bits of a render are not the same on Windows and Linux, and one
    different bit of the signal can change the sequence of the random numbers of the noise
    (the Poisson generator of NumPy uses a different number of them for each value). Then all
    the noise of a frame is different, with the same statistics.

    Kinds ``shot``, ``fixture`` and ``room``. The expected frame is the mean of
    ``COMPARE_SAMPLES`` frames with different noise from the new signal. The stored frame and
    the expected frame are blurred with a Gaussian of ``COMPARE_BLUR_PX``; the largest
    difference must be ``COMPARE_LIMIT_DN`` (2.5 grey levels) or less. Reason: the blur makes
    the noise of a pixel approximately 10 times smaller (a standard deviation of 0.27 grey
    levels or less after the blur). The largest value in a full frame of noise alone was
    measured as 1.50 (see below): the limit is 1.7 times that value.

    Measured on Linux on all 37 rendered scenes (90 frames; the stored frame and 3 other
    noise seeds for each frame): noise alone gives 0.40 to 1.50. A real move of the scene of
    approximately 0.15 px gives 3.8 to 17.2 for 8 of 9 scenes tried, but 2.3 to 2.5 for a dim
    scene (``dim-d07-0``): the limit does not find that move. The comparison of the truth
    finds each change of the geometry. A renderer that is 3 % brighter is found by all 37
    scenes (2.6 to 8.1), 2 % brighter by 35 of 37 scenes, 1 % brighter by 27 of 37 scenes.

    Kind ``tee``: the largest difference of a pixel is ``TEE_LIMIT_DN`` (the frame is drawn
    with integer operations of OpenCV; only the rounding of the noise can differ).

    The truth of the manifest must be equal to the new truth (relative 1e-9)."""
    entry = manifest()["scenes"][name]
    built = build(entry["kind"], entry["params"])
    stored = scene(name)
    problems: list[str] = []
    if set(built.images) != set(stored.images):
        return [f"{name}: the files {sorted(stored.images)} are not {sorted(built.images)}"]
    if not _truth_equal(built.truth, stored.truth):
        problems.append(f"{name}: the truth of the manifest is not the truth of the scene")
    for key, image in built.images.items():
        kept = stored.images[key]
        if kept.shape != image.shape:
            problems.append(f"{name}/{key}: the size is {kept.shape}, not {image.shape}")
            continue
        if np.array_equal(kept, image):
            continue
        if entry["kind"] == "tee":
            worst = float(np.abs(kept.astype(np.int16) - image.astype(np.int16)).max())
            limit = float(TEE_LIMIT_DN)
        else:
            worst = shot_difference(kept, built.electrons[key], built.sensors[key])
            limit = COMPARE_LIMIT_DN
        if worst > limit:
            problems.append(
                f"{name}/{key}: the difference to a new render is {worst:.2f} grey levels "
                f"(limit {limit})"
            )
    return problems


def shot_difference(stored: np.ndarray, electrons: np.ndarray, sensor: Any, seed: int = 0) -> float:
    """The statistic of ``compare_scene`` for one rendered frame (grey levels)."""
    from flopshot.synth import expose

    rng = np.random.default_rng([20261213, seed])
    total = np.zeros(stored.shape, np.float64)
    for _ in range(COMPARE_SAMPLES):
        total += expose(electrons, sensor, rng)
    expected = total / COMPARE_SAMPLES
    a = cv2.GaussianBlur(stored.astype(np.float64), (0, 0), COMPARE_BLUR_PX)
    b = cv2.GaussianBlur(expected, (0, 0), COMPARE_BLUR_PX)
    return float(np.abs(a - b).max())


def _truth_equal(a: Any, b: Any) -> bool:
    if isinstance(a, Mapping) and isinstance(b, Mapping):
        return a.keys() == b.keys() and all(_truth_equal(a[k], b[k]) for k in a)
    if isinstance(a, list | tuple) and isinstance(b, list | tuple):
        return len(a) == len(b) and all(_truth_equal(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, float) or isinstance(b, float):
        if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None:
            return False
        return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))
    return a == b


def check_files() -> list[str]:
    """Compare the files of the core set with the manifest (names and SHA-256). It gives the
    problems."""
    problems = []
    listed = {"manifest.json"}
    for name, entry in manifest()["scenes"].items():
        for key, f in entry["files"].items():
            listed.add(f["name"])
            path = CORE / f["name"]
            if not path.is_file():
                problems.append(f"{name}/{key}: the file {f['name']} is absent")
            elif file_sha256(path) != f["sha256"]:
                problems.append(f"{name}/{key}: the file {f['name']} has a different SHA-256")
    for path in sorted(CORE.iterdir()):
        if path.name not in listed:
            problems.append(f"the file {path.name} is not in the manifest")
    return problems


def make(only: list[str] | None = None) -> None:
    """Make the files, the truth and the hashes of each scene (or of ``only``) again from the
    parameters of the manifest."""
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    unknown = sorted(set(only or ()) - set(data["scenes"]))
    if unknown:
        raise SystemExit(f"not a scene of the manifest: {', '.join(unknown)}")
    for name, entry in data["scenes"].items():
        if only and name not in only:
            continue
        built = build(entry["kind"], entry["params"])
        for old in entry.get("files", {}).values():
            (CORE / old["name"]).unlink(missing_ok=True)
        files = {}
        for key, image in built.images.items():
            ok, png = cv2.imencode(".png", image, [cv2.IMWRITE_PNG_COMPRESSION, 9])
            if not ok or image.dtype != np.uint8:
                raise RuntimeError(f"cannot write the frame {key} of {name}")
            file_name = f"{name}_{key}.png"
            (CORE / file_name).write_bytes(png.tobytes())
            files[key] = {"name": file_name, "sha256": hashlib.sha256(png.tobytes()).hexdigest()}
        entry["truth"] = built.truth
        entry["files"] = files
        print(f"{name}: {', '.join(f['name'] for f in files.values())}")
    MANIFEST.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")
    manifest.cache_clear()
    scene.cache_clear()
    _tee_index.cache_clear()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("command", choices=("make", "check", "compare"))
    parser.add_argument("names", nargs="*", help="only these scenes (make, compare)")
    args = parser.parse_args(argv)
    if args.command == "make":
        make(args.names or None)
    if args.command == "compare":
        problems = [p for n in (args.names or names()) for p in compare_scene(n)]
    else:
        problems = check_files()
    for p in problems:
        print(p)
    size = sum(p.stat().st_size for p in data_files())
    print(f"{len(names())} scenes, {size / 1e6:.1f} MB of {LIMIT_BYTES / 1e6:.0f} MB")
    return 1 if problems or size > LIMIT_BYTES else 0


if __name__ == "__main__":
    sys.exit(main())
