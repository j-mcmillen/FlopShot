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
  shot at 0.7 m.

The reference is the circle of the outline of the truth (``outline_x_px``, ``outline_y_px``,
``outline_r_px``: the ball circle of ``truth.json``), as the benchmark check of
vision-design.md section 12.5 uses. An error is the RMS over all the measured images (the
bias and the spread together). The calibration of the detect context comes from the provider
for synthetic images (``flopshot.synth.calibration``), not from the truth.

These tests need FULL-SIZE frames (1280 x 800): the accuracy depends on the size of the ball
image in pixels. They render 8 shots (16 frames) and 1 calibration frame (approximately 25 s).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np
import pytest

from flopshot.analysis.calibration import ball_radius_range_px
from flopshot.analysis.detect import ClassicDetector, DetectContext
from flopshot.analysis.types import BallObservation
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
from flopshot.synth.projection import BallProjection, project_ball
from flopshot.synth.sets import profiles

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
DETECTOR = ClassicDetector()


@dataclass(frozen=True, slots=True, eq=False)
class Frame:
    """One rendered frame of one camera and the truth of its ball images."""

    camera: str
    image: np.ndarray
    blurred: np.ndarray
    moving: tuple[BallProjection, ...]
    at_rest: BallProjection | None
    context: DetectContext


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


_FRAMES: dict[float, list[Frame]] = {}


def shot_frames(distance_m: float) -> list[Frame]:
    """The frames of ``SHOTS`` (default profile: 1 flash before the impact, 2 after it)."""
    if distance_m in _FRAMES:
        return _FRAMES[distance_m]
    prof = profiles.PROFILES["default"]
    rig, geometry = profiles.unit(prof, distance_m)
    renderer = Renderer(rig)
    out: list[Frame] = []
    for k, (speed, vla, hla, phase) in enumerate(SHOTS[distance_m]):
        shot = ShotSpec(ball_speed_mps=speed, vla_deg=vla, hla_deg=hla, launch_us=LAUNCH_US)
        pattern = profiles.pattern(prof, LAUNCH_US, phase * prof.period_us)
        seed = 1000 + k + int(100 * distance_m)
        frames = render_shot(shot, geometry, rig, pattern, seed=seed, renderer=renderer)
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
                )
            )
    _FRAMES[distance_m] = out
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
        out = DETECTOR.detect(image, frame.context)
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
        out = DETECTOR.detect(frame.image, frame.context)
        pairs.append((_match(out.balls, frame.at_rest), frame.at_rest))
    err = _errors(pairs)
    print(f"\nat rest, 0.7 m: {len(pairs)} images, RMS x/y {_rms(err[:, :2]):.3f} px")
    assert _rms(err[:, :2]) <= FX1_LIMIT_PX


def test_the_centre_error_of_a_fixture_ball_at_0_7_m_obeys_requirement_fx_1() -> None:
    rig, geometry = profiles.unit(profiles.PROFILES["default"], 0.7)
    fixture = make_fixture(geometry)
    (frame,) = render_calibration_frames(fixture, rig, first_us=1_000_000, frames=1, seed=5)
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
