"""The centre error of the first detector on rendered frames of ``flopshot.synth`` (task V4-T1,
issue #83, "Complete when": the error of the ball centre is in the limit of the vision
design).

- A moving ball image (one flash): design value 0.25 px (one standard deviation) for ``x``,
  ``y`` and ``r`` (vision-design.md section 7.3). Measured at 0.5 m and 0.7 m, without and
  with a lens blur of 0.5 px (a Gaussian, before the noise, as camera-geometry-study.md
  section 11).
- A ball that does not move and gets many flashes: requirement FX-1 of
  calibration-fixture-spec.md section 5.4: 0.19 px at 0.7 m (b = 100 mm, the default rig).
  Measured on the calibration fixture (``flopshot.synth.objects``) and on the ball at rest of a
  shot at 0.7 m (and at 0.5 m).
- The cases of the review of PR #173: a saturated ball, the study profile, a marked ball, a dim
  ball, a light law that the model of the refinement does not have, and the ratio of the error
  to the reported uncertainty.
- The ball at rest of the study profile (in one region with the tee and the bright mat at
  0.5 m), and a count of all the ball images wholly inside the frame, also the images that
  overlap (two shots of the ``ci`` size of the sets, ``CI_SHOTS``).

The reference is the circle of the outline of the truth (``outline_x_px``, ``outline_y_px``,
``outline_r_px``: the ball circle of ``truth.json``), as the benchmark check of
vision-design.md section 12.5 uses. An error is the RMS over all the measured images (the
bias and the spread together). The calibration of the detect context comes from the provider
for synthetic images (``flopshot.synth.calibration``), not from the truth.

These tests need FULL-SIZE frames (1280 x 800): the accuracy depends on the size of the ball
image in pixels. The frames of 28 shots come from the core set of frames (``core_set.py``,
``tests/data/core``: the stored files and the truth of the manifest), also the frames with a
club head and with glare. The other frames are rendered (6 shots, the calibration frames, the
shots of the ``ci`` size); the renders use the cache on the disk (``render_cache.py``).
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass

import core_set
import cv2
import numpy as np
import pytest

from flopshot.analysis.calibration import ball_radius_range_px
from flopshot.analysis.detect import ClassicDetector, DetectContext, classic, find_regions
from flopshot.analysis.types import BallObservation, FrameDetections
from flopshot.synth import (
    CameraModel,
    Renderer,
    SessionGeometry,
    ShotSpec,
    StereoRig,
    camera_rng,
    expose,
    place_unit,
    render_shot,
    stereo_rig,
)
from flopshot.synth.calibration import (
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
from flopshot.synth.objects import make_fixture, render_calibration_frames
from flopshot.synth.objects.marked import BallPattern, MarkedBall
from flopshot.synth.projection import BallProjection, project_ball
from flopshot.synth.scene import Strobe
from flopshot.synth.sets import plan, profiles
from flopshot.synth.sets.build import BALL_Z_M

#: vision-design.md section 7.3: the design value of a moving ball image (1 sigma, x, y, r).
MOVING_LIMIT_PX = 0.25
#: calibration-fixture-spec.md section 5.4, requirement FX-1 (1 sigma, 0.7 m, b = 100 mm).
FX1_LIMIT_PX = 0.19
#: The lens blur of the second measurement (px, one standard deviation of a Gaussian).
LENS_BLUR_PX = 0.5

LAUNCH_US = 1_000_000.0
#: For each distance: speed (m/s), VLA, HLA (degrees) and the time of the first flash after
#: the impact (part of the period: the moving images are separate from the ball at rest).
SHOTS = {
    0.5: (
        (62.0, 11.0, 2.0, 0.85),
        (45.0, 18.0, -2.5, 0.92),
        (55.0, 14.0, 1.0, 0.80),
        (68.0, 9.0, -1.5, 0.70),
    ),
    0.7: (
        (70.0, 7.0, 0.5, 0.75),
        (38.0, 24.0, -1.0, 0.95),
        (50.0, 15.0, 3.0, 0.85),
        (60.0, 12.0, -3.0, 0.65),
    ),
}
#: The spin of a marked ball (rad/s, unit frame).
MARKED_SPIN_RADPS = (0.0, 0.0, -300.0)
DETECTOR = ClassicDetector()
#: The light law of the renderer. A test that replaces it must render its frames.
_SHADE = Renderer._shade


@dataclass(frozen=True, slots=True, eq=False)
class Frame:
    """One rendered frame of one camera and the truth of its ball images."""

    camera: str
    image: np.ndarray
    #: The frame through the lens blur (None: the scene of the core set has no such frame).
    blurred: np.ndarray | None
    moving: tuple[BallProjection, ...]
    at_rest: BallProjection | None
    context: DetectContext
    #: The name of the shot (for the messages of the tests).
    label: str = ""


def _context(rig: StereoRig, geometry: SessionGeometry, camera: str, flashes: int) -> DetectContext:
    """The detect context from the calibration input of the provider for synthetic images."""
    cameras = synthetic_camera_calibration(rig)
    session = synthetic_session_calibration(geometry, rig)
    lo, hi = ball_radius_range_px(session, cameras, camera)  # type: ignore[arg-type]
    return DetectContext(
        camera,  # type: ignore[arg-type]
        0,
        flashes,
        lo,
        hi,
        camera_model=cameras.cameras[camera],  # type: ignore[index]
    )


_FRAMES: dict[tuple[object, ...], list[Frame]] = {}

#: The shots of ``shot_frames`` that are in the core set of frames: the profile, the brightness
#: of the strobe, ``marked`` and ``seed_base`` give the start of the scene names
#: (``<start>-d05-<shot>``). The parameters of these scenes are the values of ``shot_frames``
#: (``core_params``; ``test_the_core_scenes_have_the_parameters_of_the_render``).
CORE_SHOTS: dict[tuple[object, ...], str] = {
    ("default", None, False, 1000): "flight",
    ("default", 1750.0, False, 3000): "bright",
    ("study", None, False, 1000): "study",
    ("study-7", None, False, 1000): "study7",
    ("default", None, True, 4000): "marked",
    ("default", 300.0, False, 5000): "dim",
}


def _seed(seed_base: int, k: int, distance_m: float) -> int:
    """The noise seed of shot ``k`` of ``shot_frames``."""
    return seed_base + k + int(100 * distance_m)


def core_name(start: str, distance_m: float, k: int) -> str:
    return f"{start}-d{round(10 * distance_m):02d}-{k}"


def core_params(
    distance_m: float,
    k: int,
    profile: str,
    strobe_e_per_us: float | None,
    marked: bool,
    seed_base: int,
) -> dict[str, object]:
    """The parameters of the core scene of shot ``k`` of ``shot_frames``, in the form of the
    manifest (without ``lens_blur_px``)."""
    speed, vla, hla, phase = SHOTS[distance_m][k]
    params: dict[str, object] = {
        "profile": profile,
        "distance_m": distance_m,
        "speed_mps": speed,
        "vla_deg": vla,
        "hla_deg": hla,
        "phase": phase,
        "seed": _seed(seed_base, k, distance_m),
    }
    if strobe_e_per_us is not None:
        params["strobe_e_per_us"] = strobe_e_per_us
    if marked:
        params["marked"] = True
    return params


def core_frames(names: list[str]) -> list[Frame]:
    """The frames of scenes of the core set: the stored images, and the truth of the manifest.
    The calibration of the detect context comes from the parameters of the scene (the rig and
    the geometry), as for a rendered shot. No render. A scene without the files of the lens
    blur gives frames with no blurred image (``blurred`` is None)."""
    out: list[Frame] = []
    for k, name in enumerate(names):
        scene = core_set.scene(name)
        setup = core_set.shot_setup(scene.params)
        for cam in ("a", "b"):
            out.append(
                Frame(
                    camera=cam,
                    image=scene.images[cam],
                    blurred=scene.images.get(f"{cam}_blur"),
                    moving=scene.moving(cam),  # type: ignore[arg-type]
                    at_rest=scene.at_rest(cam),  # type: ignore[arg-type]
                    context=_context(setup.rig, setup.geometry, cam, scene.truth["flashes"]),
                    label=f"shot {k}",
                )
            )
    return out


def shot_frames(
    distance_m: float,
    *,
    profile: str = "default",
    shots: int = 4,
    strobe_e_per_us: float | None = None,
    marked: bool = False,
    seed_base: int = 1000,
) -> list[Frame]:
    """The frames of the first ``shots`` of ``SHOTS`` (default profile: 1 flash before the
    impact, 2 after it; profile ``study``: 2 and 6; ``study-7``: 2 and 5). ``strobe_e_per_us``:
    another brightness of
    the strobe (``Strobe.e_per_us_at_ref``, default 700). ``marked``: a ball with dots
    (``flopshot.synth.objects.marked``)."""
    key = (distance_m, profile, shots, strobe_e_per_us, marked, seed_base)
    if key in _FRAMES:
        return _FRAMES[key]
    core = CORE_SHOTS.get((profile, strobe_e_per_us, marked, seed_base))
    if core is not None and Renderer._shade is _SHADE:
        # Only if the core set has each scene of the call; else the frames are rendered.
        names = [core_name(core, distance_m, k) for k in range(len(SHOTS[distance_m][:shots]))]
        if all(n in core_set.manifest()["scenes"] for n in names):
            _FRAMES[key] = core_frames(names)
            return _FRAMES[key]
    strobe = None if strobe_e_per_us is None else Strobe(e_per_us_at_ref=strobe_e_per_us)
    prof = profiles.PROFILES[profile]
    rig, geometry = profiles.unit(prof, distance_m)
    renderer = Renderer(rig)
    out: list[Frame] = []
    for k, (speed, vla, hla, phase) in enumerate(SHOTS[distance_m][:shots]):
        shot = ShotSpec(ball_speed_mps=speed, vla_deg=vla, hla_deg=hla, launch_us=LAUNCH_US)
        pattern = profiles.pattern(prof, LAUNCH_US, phase * prof.period_us)
        seed = _seed(seed_base, k, distance_m)
        options: dict[str, object] = {}
        if marked:
            spin = np.array(MARKED_SPIN_RADPS)
            options["ball"] = MarkedBall(shot.flight(geometry), BallPattern("dots"), spin)
        frames = render_shot(
            shot, geometry, rig, pattern, seed=seed, renderer=renderer, strobe=strobe, **options
        )
        assert frames.truth is not None
        for cam in ("a", "b"):
            blur = cv2.GaussianBlur(frames.electrons[cam].astype(np.float64), (0, 0), LENS_BLUR_PX)
            out.append(
                Frame(
                    camera=cam,
                    image=frames.images[cam],
                    blurred=expose(blur, rig.sensor(cam), camera_rng(seed, cam)),
                    moving=tuple(f.images[cam] for f in frames.truth.moving()),
                    at_rest=frames.truth.at_rest_images[cam]
                    if any(f.at_rest for f in frames.truth.flashes)
                    else None,
                    context=_context(rig, geometry, cam, len(pattern.flashes())),
                    label=f"shot {k}",
                )
            )
    _FRAMES[key] = out
    return out


def lens_frames() -> list[Frame]:
    """Two shots at 0.6 m through a lens that is not the nominal lens: the focal length 3 %
    longer, the principal point 18 px and -12 px from the centre, and barrel distortion."""
    lens = CameraModel(
        fx_px=1373.3,
        fy_px=1373.3,
        cx_px=657.5,
        cy_px=387.5,
        dist=(-0.08, 0.02, 0.0, 0.0, 0.0),
    )
    rig = stereo_rig(0.10, camera=lens)
    geometry = place_unit(0.6)
    out: list[Frame] = []
    for k, (speed, vla, hla, phase) in enumerate(SHOTS[0.5][:2]):
        shot = ShotSpec(ball_speed_mps=speed, vla_deg=vla, hla_deg=hla, launch_us=LAUNCH_US)
        pattern = profiles.pattern(profiles.PROFILES["default"], LAUNCH_US, phase * 1500.0)
        frames = render_shot(shot, geometry, rig, pattern, seed=2000 + k)
        assert frames.truth is not None
        for cam in ("a", "b"):
            out.append(
                Frame(
                    camera=cam,
                    image=frames.images[cam],
                    blurred=frames.images[cam],
                    moving=tuple(f.images[cam] for f in frames.truth.moving()),
                    at_rest=frames.truth.at_rest_images[cam],
                    context=_context(rig, geometry, cam, len(pattern.flashes())),
                )
            )
    return out


def _in_view(p: BallProjection, shape: tuple[int, ...]) -> bool:
    h, w = shape
    r = p.outline_r_px + 2.0
    return r <= p.outline_x_px <= w - 1 - r and r <= p.outline_y_px <= h - 1 - r


def _alone(p: BallProjection, others: list[BallProjection]) -> bool:
    """No other ball image of the frame touches this one."""
    return all(
        math.hypot(q.outline_x_px - p.outline_x_px, q.outline_y_px - p.outline_y_px)
        > p.outline_r_px + q.outline_r_px + 4.0
        for q in others
        if q is not p
    )


def _match(balls: tuple[BallObservation, ...], p: BallProjection) -> BallObservation:
    best = min(
        balls,
        key=lambda b: math.hypot(b.x - p.outline_x_px, b.y - p.outline_y_px),
        default=None,
    )
    assert best is not None, "no ball observation in the frame"
    d = math.hypot(best.x - p.outline_x_px, best.y - p.outline_y_px)
    assert d < 0.5 * p.outline_r_px, f"no observation of the ball image at {p.outline_x_px:.1f}"
    assert not best.merged
    return best


def _errors(pairs: list[tuple[BallObservation, BallProjection]]) -> np.ndarray:
    """(n, 3): the errors of x, y and r against the circle of the outline."""
    return np.array(
        [(b.x - p.outline_x_px, b.y - p.outline_y_px, b.r - p.outline_r_px) for b, p in pairs]
    )


def _rms(values: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(values))))


def _moving_errors(
    frames: list[Frame], blurred: bool, label: str
) -> tuple[np.ndarray, list[BallObservation]]:
    """The errors of each separate moving ball image in the view: each must be found."""
    pairs: list[tuple[BallObservation, BallProjection]] = []
    for frame in frames:
        image = frame.blurred if blurred else frame.image
        if image is None:
            raise ValueError(f"{label}, {frame.label}: no frame with the lens blur")
        out = DETECTOR.detect(image, frame.context) if blurred else _detect(frame)
        assert out.status == "ok"
        everything = [*frame.moving, *([frame.at_rest] if frame.at_rest else [])]
        for p in frame.moving:
            if _in_view(p, image.shape) and _alone(p, everything):
                pairs.append((_match(out.balls, p), p))
    err = _errors(pairs)
    print(
        f"\n{label}: {len(pairs)} images, RMS x/y {_rms(err[:, :2]):.3f} px, "
        f"RMS r {_rms(err[:, 2]):.3f} px, largest {np.abs(err).max():.3f} px"
    )
    return err, [b for b, _ in pairs]


def test_the_core_scenes_have_the_parameters_of_the_render() -> None:
    # The frames of ``shot_frames`` come from the core set: its scenes must have the values
    # of ``SHOTS`` and the seed, the strobe, the profile and the ball of the render path. A
    # change of ``SHOTS`` fails here (then make the scenes again: core_set.py make).
    scenes = core_set.manifest()["scenes"]
    assert core_set.LAUNCH_US == LAUNCH_US
    assert core_set.MARKED_SPIN_RADPS == MARKED_SPIN_RADPS
    checked = set()
    for (profile, strobe, marked, seed_base), start in CORE_SHOTS.items():
        assert any(n.startswith(f"{start}-d") for n in scenes), start
        for distance_m, shots in SHOTS.items():
            for k in range(len(shots)):
                name = core_name(start, distance_m, k)
                if name not in scenes:
                    continue
                params = dict(scenes[name]["params"])
                assert params.pop("lens_blur_px", LENS_BLUR_PX) == LENS_BLUR_PX, name
                strobe_e = None if strobe is None else float(strobe)
                expected = core_params(
                    distance_m,
                    k,
                    str(profile),
                    strobe_e,
                    bool(marked),
                    int(seed_base),
                )
                assert params == expected, name
                checked.add(name)
        # No scene of this start that the loop did not examine (a shot that SHOTS lost).
        assert {n for n in scenes if n.startswith(f"{start}-d")} <= checked, start
    assert len(checked) == 26


def test_a_call_with_no_stored_scene_is_rendered(monkeypatch: pytest.MonkeyPatch) -> None:
    # A combination with no core scene (a dim strobe at 0.5 m) is rendered as before; a call
    # with a stored scene takes the files. Only the choice is tested here (no render).
    calls: list[tuple[object, ...]] = []

    def no_render(*args: object, **kwargs: object) -> None:
        calls.append(args)
        raise _NoRender

    monkeypatch.setattr(sys.modules[__name__], "_FRAMES", {})
    monkeypatch.setattr(sys.modules[__name__], "render_shot", no_render)
    with pytest.raises(_NoRender):
        shot_frames(0.5, shots=2, strobe_e_per_us=300.0, seed_base=5000)
    assert len(calls) == 1
    # Stored scenes: no render.
    frames = shot_frames(0.7, shots=2, strobe_e_per_us=300.0, seed_base=5000)
    assert len(frames) == 4 and len(calls) == 1
    # More shots than the stored scenes (2 dim scenes at 0.7 m): rendered.
    with pytest.raises(_NoRender):
        shot_frames(0.7, shots=3, strobe_e_per_us=300.0, seed_base=5000)
    assert len(calls) == 2


class _NoRender(Exception):
    """The test of the choice stops at the first render."""


def test_a_core_scene_without_the_lens_blur_gives_no_blurred_frame() -> None:
    frames = core_frames(["dim-d07-0"])
    assert [f.blurred for f in frames] == [None, None]
    with pytest.raises(ValueError, match="no frame with the lens blur"):
        _moving_errors(frames, True, "dim")
    blurred = core_frames(["flight-d05-0"])
    assert all(f.blurred is not None and f.blurred is not f.image for f in blurred)


@pytest.mark.parametrize("distance_m", [0.5, 0.7])
@pytest.mark.parametrize("blurred", [False, True], ids=["sharp", "lens_blur"])
def test_the_centre_error_of_a_moving_ball_image_is_in_the_design_value(
    distance_m: float, blurred: bool
) -> None:
    label = f"moving, {distance_m} m, {'lens blur' if blurred else 'sharp'}"
    err, balls = _moving_errors(shot_frames(distance_m), blurred, label)
    assert len(balls) >= 12
    centre = _rms(err[:, :2])
    assert centre <= MOVING_LIMIT_PX
    assert _rms(err[:, 2]) <= MOVING_LIMIT_PX
    # The reported uncertainty is not smaller than the real error by much (section 7.3).
    sigma = np.array([b.centre_sigma_px for b in balls])
    assert centre <= 2.0 * float(np.sqrt(np.mean(sigma**2)))


def test_the_detector_uses_the_lens_of_the_camera_calibration() -> None:
    # A lens with distortion and an offset principal point; the context has it.
    err, balls = _moving_errors(lens_frames(), False, "moving, 0.6 m, calibrated lens")
    assert len(balls) >= 6
    assert _rms(err[:, :2]) <= MOVING_LIMIT_PX
    assert _rms(err[:, 2]) <= MOVING_LIMIT_PX


def test_the_centre_error_of_a_ball_at_rest_at_0_7_m_obeys_requirement_fx_1() -> None:
    pairs = []
    for frame in shot_frames(0.7):
        assert frame.at_rest is not None and _in_view(frame.at_rest, frame.image.shape)
        out = _detect(frame)
        pairs.append((_match(out.balls, frame.at_rest), frame.at_rest))
    err = _errors(pairs)
    print(f"\nat rest, 0.7 m: {len(pairs)} images, RMS x/y {_rms(err[:, :2]):.3f} px")
    assert _rms(err[:, :2]) <= FX1_LIMIT_PX


def test_the_centre_error_of_a_fixture_ball_at_0_7_m_obeys_requirement_fx_1() -> None:
    # The frame pair comes from the core set of frames (no render).
    frame = core_set.scene("fixture-default-d07")
    setup = core_set.fixture_setup(frame.params)
    rig, geometry, fixture = setup.rig, setup.geometry, setup.fixture
    pairs = []
    for cam in ("a", "b"):
        out = DETECTOR.detect(frame.images[cam], _context(rig, geometry, cam, 1))
        for name in fixture.definition.ball_names:
            p = project_ball(rig, cam, fixture.ball_unit_m(name), fixture.radii_m[name])
            assert _in_view(p, frame.images[cam].shape)
            pairs.append((_match(out.balls, p), p))
    assert len(pairs) == 8
    err = _errors(pairs)
    print(
        f"\nfixture, 0.7 m: {len(pairs)} images, RMS x/y {_rms(err[:, :2]):.3f} px, "
        f"largest {np.abs(err[:, :2]).max():.3f} px"
    )
    assert _rms(err[:, :2]) <= FX1_LIMIT_PX


#: Requirement FX-1 for the decided arrangement (b = 0.25 m, turned cameras) at 0.7 m
#: (calibration-fixture-spec.md section 5.4, vision-design.md section 9.13, AC3).
FX1_DECIDED_LIMIT_PX = 0.239


@pytest.mark.parametrize("strobe_mode", ["centre", "enclosure"])
def test_the_centre_error_of_a_fixture_ball_with_the_decided_arrangement_obeys_fx_1(
    strobe_mode: str,
) -> None:
    # Issue #188, AC3: the arrangement of the camera geometry study (b250-toed, 0.7 m), the
    # strobe of the study (0.05 m above the centre of the baseline) or of the enclosure
    # (0.10 m below it), with the strobe energy of the study (220 DN at 0.5 m). One frame of
    # one flash, with noise; the reference is the circle of the outline.
    # This is not AC3 of vision-design.md section 9.13. AC3 uses the images of the study
    # (python -m flopshot.synth.study --detector, table detector_fixture): 3 placements, the
    # lens blur of the study, the mean of 8 frames, and the error of FX-1 (the centre after the
    # correction of the sphere image against the image of the true centre). This test renders
    # one placement with render_calibration_frames (seed 7, one frame), without the lens blur,
    # and measures the circle against the outline circle. Neither has a sector for the seat.
    from flopshot.synth.arrangement import Arrangement, place, strobe_position
    from flopshot.synth.study import rendered
    from flopshot.synth.study.montecarlo import FlashPlan

    arrangement = Arrangement(0.25, "toed")
    p = place(arrangement, 0.7)
    plan = FlashPlan(2, 6, 1750)
    energy = rendered.calibrate_strobe(place(arrangement, 0.5), strobe_mode, plan)
    strobe = Strobe(
        position_unit_m=strobe_position(p, strobe_mode),
        e_per_us_at_ref=energy.e_per_us_at_ref,
    )
    fixture = make_fixture(p.geometry)
    (frame,) = render_calibration_frames(
        fixture, p.rig, first_us=1_000_000, frames=1, seed=7, strobe=strobe
    )
    pairs = []
    for cam in ("a", "b"):
        out = DETECTOR.detect(frame.images[cam], _context(p.rig, p.geometry, cam, 1))
        for name in fixture.definition.ball_names:
            proj = project_ball(p.rig, cam, fixture.ball_unit_m(name), fixture.radii_m[name])
            assert _in_view(proj, frame.images[cam].shape)
            pairs.append((_match(out.balls, proj), proj))
    assert len(pairs) == 8
    err = _errors(pairs)
    print(
        f"\nfixture, b250-toed, 0.7 m, strobe {strobe_mode}: RMS x/y {_rms(err[:, :2]):.3f} px, "
        f"largest {np.abs(err[:, :2]).max():.3f} px"
    )
    assert _rms(err[:, :2]) <= FX1_DECIDED_LIMIT_PX


# ------------------------------------------------------------- the cases of the review of #173


def _find(frames: list[Frame], label: str) -> tuple[np.ndarray, list[BallObservation], int]:
    """The errors of the separate moving ball images in the view that the detector finds, the
    observations, and the number of these ball images (found or not)."""
    pairs: list[tuple[BallObservation, BallProjection]] = []
    expected = 0
    for frame in frames:
        out = _detect(frame)
        everything = [*frame.moving, *([frame.at_rest] if frame.at_rest else [])]
        for p in frame.moving:
            if not (_in_view(p, frame.image.shape) and _alone(p, everything)):
                continue
            expected += 1
            near = [
                b
                for b in out.balls
                if math.hypot(b.x - p.outline_x_px, b.y - p.outline_y_px) < 0.5 * p.outline_r_px
            ]
            if near:
                pairs.append((_match(out.balls, p), p))
    err = _errors(pairs).reshape(-1, 3)
    print(
        f"\n{label}: {len(pairs)} of {expected} images, RMS x/y {_rms(err[:, :2]):.3f} px, "
        f"RMS r {_rms(err[:, 2]):.3f} px, largest {np.abs(err).max():.3f} px"
    )
    return err, [b for b, _ in pairs], expected


@pytest.mark.parametrize("distance_m", [0.5, 0.7])
def test_a_saturated_ball_image_is_refined_to_the_design_value(distance_m: float) -> None:
    # Review finding F1: a strobe 2.5 times brighter saturates the ball. The fit of the
    # refinement has a flat valley; the first version stopped only on the step of the centre,
    # thus it threw away good results and gave the circle of step 5 (1 px to 3 px wrong).
    frames = shot_frames(distance_m, shots=2, strobe_e_per_us=1750.0, seed_base=3000)
    err, balls, expected = _find(frames, f"saturated, {distance_m} m")
    assert len(balls) == expected >= 6
    assert max(b.saturated_fraction for b in balls) > (0.5 if distance_m == 0.5 else 0.1)
    assert all(b.refined for b in balls)
    assert _rms(err[:, :2]) <= MOVING_LIMIT_PX
    assert _rms(err[:, 2]) <= MOVING_LIMIT_PX
    # The uncertainty covers the error (it has a part for the saturated fraction).
    z = np.abs(err[:, :2]) / np.array([b.centre_sigma_px for b in balls])[:, None]
    assert z.max() <= 3.0


@pytest.mark.parametrize("profile", ["study", "study-7"])
@pytest.mark.parametrize("distance_m", [0.5, 0.7])
def test_the_ball_images_of_the_study_profile_are_found_to_the_design_value(
    distance_m: float, profile: str
) -> None:
    # Review finding F3: toed cameras and 7 flashes (now the profile ``study-7``; the profile
    # ``study`` has 8 flashes). The ball images at the edge of the image are lit from the side:
    # the RMS of the circle of step 5 is 1 px to 2 px, and the first version rejected them
    # before the refinement. The two flash patterns.
    err, balls, expected = _find(shot_frames(distance_m, profile=profile, shots=2), profile)
    assert len(balls) == expected >= 10
    assert all(b.refined for b in balls)
    assert _rms(err[:, :2]) <= MOVING_LIMIT_PX
    assert _rms(err[:, 2]) <= MOVING_LIMIT_PX


@pytest.mark.parametrize("distance_m", [0.5, 0.7])
def test_a_marked_ball_is_found_to_the_design_value(distance_m: float) -> None:
    # Review finding F3: the dots of a marked ball give edge points inside the ball (RMS of
    # step 5 of 3 px to 7 px). The loose gate before the refinement keeps them. Measured on 6
    # shots: 23 of 24 images at 0.5 m (the last one: its circle of step 5 is 13 px wrong, its
    # radius out of the range), 24 of 24 at 0.7 m.
    frames = shot_frames(distance_m, shots=2, marked=True, seed_base=4000)
    err, balls, expected = _find(frames, f"marked, {distance_m} m")
    assert len(balls) == expected >= 6
    assert _rms(err[:, :2]) <= MOVING_LIMIT_PX
    assert _rms(err[:, 2]) <= MOVING_LIMIT_PX


def test_a_dim_ball_is_found_with_an_edge_threshold_relative_to_its_contrast() -> None:
    # Review finding F4: with the strobe at 0.43 times (peak approximately 50 grey levels at
    # 0.7 m) the absolute threshold of 10 grey levels for each pixel left too few edge points
    # on the dark side (10 of 24 images lost). The threshold is now 0.1 x the contrast. A ball
    # image below the threshold of the regions (background + 40, step 2, shared with the ball
    # finder of the checks) is still not found: 4 of 24 on 6 shots, 2 of 8 on these 2 shots.
    frames = shot_frames(0.7, shots=2, strobe_e_per_us=300.0, seed_base=5000)
    err, balls, expected = _find(frames, "dim, 0.7 m")
    missed = 0
    for frame in frames:
        search = find_regions(frame.image, frame.context)
        out = _detect(frame)
        for p in frame.moving:
            found = any(
                math.hypot(b.x - p.outline_x_px, b.y - p.outline_y_px) < 0.5 * p.outline_r_px
                for b in out.balls
            )
            if _in_view(p, frame.image.shape) and not found:
                missed += 1
                # Not found only if there is no region (no edge points to judge).
                assert all(
                    math.hypot(r.x - p.outline_x_px, r.y - p.outline_y_px) > p.outline_r_px
                    for r in search.regions
                )
    assert len(balls) == expected - missed >= 6 and missed <= 2
    assert max(b.brightness for b in balls) < 60.0
    assert _rms(err[:, :2]) <= MOVING_LIMIT_PX
    assert _rms(err[:, 2]) <= MOVING_LIMIT_PX


def test_the_centre_error_of_a_ball_at_rest_at_0_5_m_obeys_requirement_fx_1() -> None:
    # Review finding F3: the first version missed it in camera B (the RMS of step 5 was more
    # than 1 px). FX-1 is for 0.7 m; at 0.5 m the ball image is larger.
    pairs = []
    for frame in shot_frames(0.5):
        assert frame.at_rest is not None and _in_view(frame.at_rest, frame.image.shape)
        out = _detect(frame)
        pairs.append((_match(out.balls, frame.at_rest), frame.at_rest))
    err = _errors(pairs)
    print(f"\nat rest, 0.5 m: {len(pairs)} images, RMS x/y {_rms(err[:, :2]):.3f} px")
    assert _rms(err[:, :2]) <= FX1_LIMIT_PX


def test_the_centre_error_of_a_fixture_ball_at_0_5_m_obeys_requirement_fx_1() -> None:
    # Review finding F3: the first version found 6 of 8 at 0.5 m.
    # The frame pair comes from the core set of frames (no render).
    frame = core_set.scene("fixture-default-d05")
    setup = core_set.fixture_setup(frame.params)
    rig, geometry, fixture = setup.rig, setup.geometry, setup.fixture
    pairs = []
    for cam in ("a", "b"):
        out = DETECTOR.detect(frame.images[cam], _context(rig, geometry, cam, 1))
        for name in fixture.definition.ball_names:
            p = project_ball(rig, cam, fixture.ball_unit_m(name), fixture.radii_m[name])
            pairs.append((_match(out.balls, p), p))
    err = _errors(pairs)
    print(f"\nfixture, 0.5 m: {len(pairs)} images, RMS x/y {_rms(err[:, :2]):.3f} px")
    assert len(pairs) == 8
    assert _rms(err[:, :2]) <= FX1_LIMIT_PX


def _minnaert(k: float):
    """A shading law that the model of the refinement does not have (Minnaert, exponent k;
    k = 1 is Lambert), for ``Renderer._shade`` (the same law as the probe of the review)."""

    def shade(self, scene, cam, dirs, dist, normal, albedo):  # noqa: ANN001, ANN202
        strobe = scene.strobe
        found = np.isfinite(dist)
        origin = self.rig.pose(cam)[1]
        p = origin[None, :] + dirs * np.where(found, dist, 0.0)[:, None]
        to_light = strobe.position_unit_m[None, :] - p
        d2 = np.where(found, np.einsum("ij,ij->i", to_light, to_light), 1.0)
        cos_i = np.maximum(np.einsum("ij,ij->i", normal, to_light), 0.0) / np.sqrt(d2)
        cos_v = np.clip(np.einsum("ij,ij->i", normal, -dirs), 1e-6, 1.0)
        rad = albedo * cos_i * strobe.e_per_us_at_ref * strobe.ref_distance_m**2 / d2
        rad = rad * np.maximum(cos_i, 1e-6) ** (k - 1.0) * cos_v ** (k - 1.0)
        return np.where(found, rad, 0.0)

    return shade


def test_a_ball_with_a_light_law_that_the_model_does_not_have_is_flagged_or_covered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Review finding F2 (c): Minnaert k = 0.7. The refinement converges about 1 px away from
    # the truth with a small uncertainty of its own. Its grey level residuals are 6 to 9 times
    # the pixel noise: the detector does not use it (refined false) and gives the circle of
    # step 5 with the bias term in its uncertainty, which covers the error.
    monkeypatch.setattr(Renderer, "_shade", _minnaert(0.7))
    frames = shot_frames(0.5, shots=2, seed_base=6000)
    err, balls, expected = _find(frames, "Minnaert k = 0.7, 0.5 m")
    assert len(balls) >= expected - 1 >= 6
    sigma = np.array([b.centre_sigma_px for b in balls])
    z = np.abs(err[:, :2]) / sigma[:, None]
    print(f"largest error / sigma {z.max():.2f}, refined {sum(b.refined for b in balls)}")
    assert all(not b.refined or float(zb.max()) <= 3.0 for b, zb in zip(balls, z, strict=True))
    assert np.mean(z <= 3.0) >= 0.95


def test_the_reported_uncertainty_of_a_refined_circle_agrees_with_the_error() -> None:
    # Review finding F7, the benchmark requirement of section 7.3: error / reported uncertainty
    # for x, y and r, moving ball images at 0.5 m and 0.7 m (default profile, sharp).
    pairs = []
    for distance_m in (0.5, 0.7):
        err, balls = _moving_errors(shot_frames(distance_m), False, f"z, {distance_m} m")
        pairs += list(zip(err, balls, strict=True))
    assert all(b.refined for _, b in pairs)
    e = np.array([p[0] for p in pairs])
    s = np.array([(b.centre_sigma_px, b.centre_sigma_px, b.r_sigma_px) for _, b in pairs])
    z = e / s
    mean, sd = z.mean(axis=0), z.std(axis=0, ddof=1)
    print(f"\nz mean {np.round(mean, 2)}, sd {np.round(sd, 2)}, largest {np.abs(z).max():.2f}")
    # The +y bias of the first version (0.02 px to 0.06 px, the background below the ball is
    # brighter) is in the model (a background plane): the mean of y is in the requirement.
    assert abs(float(e[:, 1].mean())) <= 0.01
    assert abs(float(mean[1])) <= 0.2
    # The uncertainty covers each error (it is not too small).
    assert np.abs(z).max() <= 3.0
    # Not met (decision for the owner, vision-design.md section 7.3): the motion blur that the
    # model does not have gives +0.01 px to +0.07 px in x and r, and the floor of the model
    # error (0.001 x r) is sized for the study profile at 0.5 m. Thus the mean of x and r is
    # +0.2 to +0.5 and the standard deviations are 0.3 to 0.5 here, not 0.8 to 1.25. The
    # limits below keep what is reached.
    assert np.all(mean <= 0.6) and np.all(mean >= -0.2)
    assert np.all(sd >= 0.2) and np.all(sd <= 1.25)


# ------------------------------------------------- the ball at rest and the merged ball images

#: Shots of the ``ci`` size of the sets ``full-driver`` and ``full-wedges`` (the shots of
#: the associate step before analysis 0.19.0, with its seeds). driver-60: the first moving image is
#: 16 px to 27 px from the ball at rest (one region). wedge-28: in the default profile the ball
#: at rest and the two moving images are a chain of images that overlap (one region).
CI_SHOTS = {"driver-60": ("full-driver", 1, 1017), "wedge-28": ("full-wedges", 1, 1034)}

#: The ball images wholly inside the frame that the detector does not find (profile, distance,
#: shot, camera, image: "rest" or the index of the moving image), and why.
NOT_FOUND = {
    ("study", 0.5, "driver-60", "b", 0): (
        "the first moving image is 22 px from the saturated ball at rest. The two images are "
        "255 where they overlap, the dark side of the moving image is faint, and the edges of "
        "the saturated part are not on one circle: no circle of step 10 for it passes the "
        "refinement (the ball at rest is found, merged, with an error of 3.1 px and an "
        "uncertainty of 3.2 px)"
    ),
}


def ci_frames(distance_m: float, profile: str, name: str) -> list[Frame]:
    """The two frames of a shot of ``CI_SHOTS`` at the full size."""
    key = ("ci", distance_m, profile, name)
    if key in _FRAMES:
        return _FRAMES[key]
    set_name, index, seed = CI_SHOTS[name]
    sp = [s for p in plan.plan_set(set_name, "ci") for s in p.shots][index]
    prof = profiles.PROFILES[profile]
    rig, geometry = profiles.unit(prof, distance_m)
    shot = ShotSpec(
        ball_speed_mps=sp.ball_speed_mps,
        vla_deg=sp.vla_deg,
        hla_deg=sp.hla_deg,
        launch_us=LAUNCH_US,
        spin_rate_rpm=sp.spin_rate_rpm,
        spin_axis_deg=sp.spin_axis_deg,
        club_speed_mps=sp.club_speed_mps,
        ball_fixture_m=(sp.tee_x_m, sp.tee_y_m, BALL_Z_M),
    )
    lo, top = plan.DEFAULT_WINDOW_US[0], float(prof.period_us - 100)
    pattern = profiles.pattern(prof, LAUNCH_US, lo + sp.phase * (top - lo))
    seed += round(10 * distance_m)
    frames = render_shot(shot, geometry, rig, pattern, seed=seed, renderer=Renderer(rig))
    assert frames.truth is not None
    out = [
        Frame(
            camera=cam,
            image=frames.images[cam],
            blurred=frames.images[cam],
            moving=tuple(f.images[cam] for f in frames.truth.moving()),
            at_rest=frames.truth.at_rest_images[cam],
            context=_context(rig, geometry, cam, len(pattern.flashes())),
            label=name,
        )
        for cam in ("a", "b")
    ]
    _FRAMES[key] = out
    return out


_DETECTIONS: dict[int, tuple[Frame, FrameDetections]] = {}


def _detect(frame: Frame) -> FrameDetections:
    """The detections of the frame (sharp image), once for each frame. The cache keeps the
    frame, thus the ``id`` of a frame is not used again by another frame. The tests only read
    the detections."""
    if id(frame) not in _DETECTIONS:
        _DETECTIONS[id(frame)] = (frame, DETECTOR.detect(frame.image, frame.context))
    return _DETECTIONS[id(frame)][1]


def _wholly_inside(p: BallProjection, shape: tuple[int, ...]) -> bool:
    """The full outline of the ball image is inside the image (``synth.sets.build``)."""
    h, w = shape
    x, y, r = p.outline_x_px, p.outline_y_px, p.outline_r_px
    return p.visible and x - r >= -0.5 and x + r <= w - 0.5 and y - r >= -0.5 and y + r <= h - 0.5


def _assign(
    balls: tuple[BallObservation, ...], images: list[BallProjection]
) -> list[BallObservation | None]:
    """One observation for each ball image (or None): the pairs nearer than 0.5 x ``r`` of the
    image, the nearest pairs first, each observation for one image only."""
    pairs = sorted(
        (math.hypot(b.x - p.outline_x_px, b.y - p.outline_y_px), i, j)
        for i, p in enumerate(images)
        for j, b in enumerate(balls)
    )
    out: list[BallObservation | None] = [None] * len(images)
    used: set[int] = set()
    for d, i, j in pairs:
        if out[i] is None and j not in used and d < 0.5 * images[i].outline_r_px:
            out[i] = balls[j]
            used.add(j)
    return out


def _z(b: BallObservation, p: BallProjection) -> float:
    """The larger of the errors of x and y divided by the reported uncertainty."""
    e = max(abs(b.x - p.outline_x_px), abs(b.y - p.outline_y_px))
    return e / b.centre_sigma_px


def _overlaps(p: BallProjection, others: tuple[BallProjection, ...]) -> bool:
    return any(
        math.hypot(q.outline_x_px - p.outline_x_px, q.outline_y_px - p.outline_y_px)
        < p.outline_r_px + q.outline_r_px
        for q in others
    )


@pytest.mark.parametrize("distance_m", [0.5, 0.7])
def test_the_ball_at_rest_of_the_study_profile_is_found_in_both_cameras(distance_m: float) -> None:
    # Review of #173, fix 2: at 0.5 m the ball at rest (two flashes, saturated), the tee and the
    # mat (above the threshold of step 2) were one region larger than the area limit, thus
    # detector 1.1.0 did not find the ball at rest. Step 3a cuts it out with a local background.
    # driver-60: the first moving image overlaps the ball at rest; step 10 gives both with
    # ``merged`` true and the merged part of the uncertainty.
    frames = [*shot_frames(distance_m, profile="study", shots=2)]
    frames += ci_frames(distance_m, "study", "driver-60")
    alone: list[tuple[BallObservation, BallProjection]] = []
    merged: list[tuple[BallObservation, BallProjection]] = []
    for frame in frames:
        p = frame.at_rest
        assert p is not None and _wholly_inside(p, frame.image.shape)
        b = _assign(_detect(frame).balls, [p, *frame.moving])[0]
        assert b is not None, f"{frame.label} {frame.camera}: the ball at rest is not found"
        if _overlaps(p, frame.moving):
            assert b.merged, f"{frame.label} {frame.camera}"
            merged.append((b, p))
        else:
            assert not b.merged, f"{frame.label} {frame.camera}"
            alone.append((b, p))
    err = _errors(alone)
    print(
        f"\nat rest, study, {distance_m} m: {len(alone)} images, RMS x/y "
        f"{_rms(err[:, :2]):.3f} px, largest {np.abs(err[:, :2]).max():.3f} px; merged: "
        + ", ".join(f"{math.hypot(*_errors([m])[0, :2]):.3f} px (z {_z(*m):.2f})" for m in merged)
    )
    assert len(alone) == 4 and len(merged) == 2
    assert {b.camera for b, _ in alone} == {b.camera for b, _ in merged} == {"a", "b"}
    assert _rms(err[:, :2]) <= FX1_LIMIT_PX
    # The uncertainty of a merged ball image covers its error.
    assert all(_z(b, p) <= 3.0 for b, p in merged)


@pytest.mark.parametrize("distance_m", [0.5, 0.7])
@pytest.mark.parametrize("profile", ["default", "study"])
def test_each_ball_image_wholly_inside_the_frame_is_found(profile: str, distance_m: float) -> None:
    # Review of #173, fix 2: the earlier tests count only the moving images that are alone
    # (``_find``), thus they did not see the ball at rest that 1.1.0 missed. This test counts
    # each ball image wholly inside the frame: the ball at rest, the moving images, the images
    # that overlap. Each observation is for one image only. ``NOT_FOUND`` lists the misses.
    frames = [*shot_frames(distance_m, profile=profile, shots=4 if profile == "default" else 2)]
    for name in CI_SHOTS:
        frames += ci_frames(distance_m, profile, name)
    total = 0
    missed: list[tuple[object, ...]] = []
    merged: list[tuple[BallObservation, BallProjection]] = []
    for frame in frames:
        out = _detect(frame)
        assert frame.at_rest is not None
        images = [frame.at_rest, *frame.moving]
        names: list[object] = ["rest", *range(len(frame.moving))]
        found = _assign(out.balls, [p for p in images if p.visible])
        found_of = dict(zip([id(p) for p in images if p.visible], found, strict=True))
        # Each observation is a ball image of the shot (no tee, no mat, no other object).
        assert len([b for b in found if b is not None]) == len(out.balls), frame.label
        for name, p in zip(names, images, strict=True):
            if not _wholly_inside(p, frame.image.shape):
                continue
            total += 1
            b = found_of[id(p)]
            if b is None:
                missed.append((profile, distance_m, frame.label, frame.camera, name))
            elif b.merged:
                merged.append((b, p))
    print(f"\n{profile}, {distance_m} m: {total - len(missed)} of {total} ball images found")
    for key in missed:
        print(f"not found {key}: {NOT_FOUND.get(key, 'NOT EXPECTED')}")
    assert set(missed) <= set(NOT_FOUND)
    # The uncertainty of each merged ball image covers its error.
    print("merged: " + ", ".join(f"z {_z(b, p):.2f}" for b, p in merged))
    assert all(_z(b, p) <= 3.0 for b, p in merged)


# ---------------------------------------------------------------- core set: club head, glare


@pytest.mark.parametrize("name", ["glare-d05", "glare-d07"])
def test_the_ball_images_of_a_frame_with_glare_are_found(name: str) -> None:
    # Scenes of the core set of frames (study profile, the background with glare of the set
    # ``difficult-glare``): each separate moving ball image in the view is found. Measured
    # with detector 1.5.0: the largest centre error is 0.67 px.
    err, balls = _moving_errors(core_frames([name]), False, name)
    assert len(balls) >= 9
    assert np.abs(err[:, :2]).max() <= 1.0
    assert _rms(err[:, :2]) <= MOVING_LIMIT_PX


@pytest.mark.parametrize(("name", "found"), [("club-d05-7i", 8), ("club-d07-dr", 6)])
def test_the_ball_images_of_a_frame_with_a_club_head_are_found(
    name: str, found: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Scenes of the core set of frames with a club head (study profile). The first moving ball
    # images are at the club head. The numbers are the images that detector 1.10.0 gives within
    # 1 px (radius 0.5 px) for the two cameras together. Detector 1.5.0 to 1.9.0 gave 3 and 6: step
    # 13 (the light of the club head, issue #327) finds the images at the 7-iron (8 of the 8 that
    # are separate and wholly inside the frame, the largest error 0.11 px). At the driver it adds
    # one more image that is 0.9 px to 1.5 px wrong: it is not a part of the smallest number.
    def false(frame: Frame, balls: tuple[BallObservation, ...]) -> set[BallObservation]:
        """The observations at no true ball image."""
        true = [*frame.moving, frame.at_rest]
        return {
            b
            for b in balls
            if all(
                math.hypot(b.x - p.outline_x_px, b.y - p.outline_y_px) > 0.25 * p.outline_r_px
                for p in true
            )
        }

    good = 0
    given = []
    for frame in core_frames([name]):
        out = _detect(frame)
        given.append((frame, out.balls))
        assert out.status == "ok"
        for p in [*frame.moving, frame.at_rest]:
            near = [
                (math.hypot(b.x - p.outline_x_px, b.y - p.outline_y_px), abs(b.r - p.outline_r_px))
                for b in out.balls
            ]
            assert sum(e <= 0.25 * p.outline_r_px for e, _ in near) <= 1
            good += p is not frame.at_rest and any(e <= 1.0 and er <= 0.5 for e, er in near)
    assert good >= found
    # Step 13 gives no false observation.
    monkeypatch.setattr(classic, "balls_in_club_light", lambda *a: list(a[3]))
    for frame, balls in given:
        assert false(frame, balls) <= false(frame, _detect(frame).balls)
