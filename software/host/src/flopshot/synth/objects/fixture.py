"""The calibration fixture with its balls, and the frames of the session calibration (task
V2-T3, issue #71).

Geometry from calibration-fixture-spec.md:

- The fixture frame is the fixture frame of the session geometry (section 4; vision-frames.md
  section 6): the reference point is the origin, +X is the sight line, +Z is up.
- The object is built FROM a fixture definition (section 13). ``DEFAULT_FIXTURE_DEFINITION``
  is the example of section 13.3. The ball centres are ``measured_positions_m`` if they are
  not null, else ``design_positions_m`` (section 13.2). The ball radius is half of
  ``measurement.ball_diameter_m`` if it is there, else ``BALL_RADIUS_M``.
- ``position_errors_m`` moves the real balls away from the positions of the definition (a
  fixture that does not agree with its definition, for the tests of the fixture solver).
- Seats (section 8.1): each ball sits on a post or a pedestal (a cylinder of 22.0 mm diameter
  from the top of the base at Z = 8 mm). The top face is ``sqrt(R^2 - rc^2)`` below the ball
  centre (rc = 9.3 mm), thus 12.80 mm for B1 at 32 mm (section 8.1). The hole of the seat is
  under the ball: the top face is drawn as a full disc (the ball closes the hole, section 8.2).
- Base (section 11.1): X -40 mm to +170 mm, Y -30 mm to +110 mm, 8 mm thick (no corner
  radius). Sights (section 9.1): the rear plate at X = -36 mm to Z = 66 mm, the front plate at
  X = 166 mm to Z = 56 mm and its blade (1.6 mm wide) to Z = 62 mm. No notches, no spirit
  level, no engraved marks.
- Material (section 7): the body is dark at 850 nm (albedo 0.03, first value), the balls are
  white (albedo 0.90).

A calibration frame (vision-plan.md section 4.4, issues #132 and #133) has its own flashes:
calibration flashes, not the flash pattern of a shot. The firmware permits 40 us or less for
one flash and 16 flashes or less in one sequence (issue #132). The pattern of the calibration
flashes is not designed yet (task V3-T9): ``calibration_pattern`` gives 1 flash of 16 us by
default (more light than a watch flash of 12 us). The fixture does not move, thus one long
flash and more short flashes with the same total width give the same image (issue #132).
"""

from __future__ import annotations

import copy
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from flopshot.synth.camera import CAMERAS, Cam, StereoRig
from flopshot.synth.constants import BALL_RADIUS_M, FLASH_COUNT_MAX
from flopshot.synth.flash import Flash, FlashPattern
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.objects.common import vec
from flopshot.synth.objects.frames import Exposure, flashes_in_exposure
from flopshot.synth.objects.shapes import Box, Composite, Cylinder, Shape, sphere
from flopshot.synth.projection import project_ball
from flopshot.synth.render import Renderer, RenderSettings
from flopshot.synth.scene import Mat, Scene, SceneObject, Strobe
from flopshot.synth.shot import render_frames
from flopshot.synth.truth import camera_image_json

FORMAT_FIXTURE = "flopshot-fixture-definition"
#: Contact circle of the seat (calibration-fixture-spec.md section 8.1).
SEAT_CONTACT_RADIUS_M = 0.0093
SEAT_OUTER_RADIUS_M = 0.011
BASE_TOP_M = 0.008
#: The permitted values of ``print_scale`` (calibration-fixture-spec.md section 13.2).
PRINT_SCALE_MIN, PRINT_SCALE_MAX = 0.98, 1.02
#: The firmware limit of one calibration flash (issue #132, vision-plan.md section 4.4).
CALIBRATION_FLASH_WIDTH_MAX_US = 40
#: First value of the calibration flash (task V3-T9 selects the pattern).
CALIBRATION_FLASH_WIDTH_DEFAULT_US = 16

#: The example of calibration-fixture-spec.md section 13.3. Only for the tests and the
#: synthetic data: the app never uses it in place of the fixture file of the user, and the
#: fixture solver never corrects the scale against it (section 13.1; review F1 of #202).
DEFAULT_FIXTURE_DEFINITION: dict[str, Any] = {
    "format": FORMAT_FIXTURE,
    "format_version": 1,
    "fixture_id": "fixture-01-2026-12-20",
    "design": "four-ball-v1",
    "spirit_level": True,
    "ball_names": ["B1", "B2", "B3", "B4"],
    "design_positions_m": {
        "B1": [0.0, 0.0, 0.032],
        "B2": [0.13, 0.0, 0.032],
        "B3": [0.035, 0.08, 0.09],
        "B4": [0.095, 0.08, 0.115],
    },
    "measured_positions_m": {
        "B1": [0.0, 0.0, 0.03201],
        "B2": [0.130024, 0.0, 0.032155],
        "B3": [0.035286, 0.080039, 0.089865],
        "B4": [0.095352, 0.079746, 0.115],
    },
    "measurement": {
        "date": "2026-12-20",
        "temperature_degc": 20.5,
        "ball_diameter_m": {"B1": 0.04268, "B2": 0.04271, "B3": 0.04269, "B4": 0.0427},
        "ball_top_height_m": {"B1": 0.05335, "B2": 0.05351, "B3": 0.11121, "B4": 0.13635},
        "pair_span_m": {
            "B1-B2": 0.17272,
            "B1-B3": 0.14756,
            "B1-B4": 0.19215,
            "B2-B3": 0.17949,
            "B2-B4": 0.16281,
            "B3-B4": 0.10781,
        },
        "fit_rms_m": 0.000001,
    },
    "aim_offset_deg": 0.0,
    "notes": "Example values from a simulated part. Not a real measurement.",
}


def _xyz(value: Any, where: str) -> np.ndarray:
    a = np.asarray(value, dtype=np.float64)
    if a.shape != (3,) or not np.all(np.isfinite(a)):
        raise ValueError(f"{where} must be [X, Y, Z] in metres")
    return a


def check_print_scale(value: Any) -> float:
    """``value`` as the scale factor of the print, or ``ValueError``."""
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not PRINT_SCALE_MIN <= value <= PRINT_SCALE_MAX
    ):
        raise ValueError(
            f"print_scale must be a number from {PRINT_SCALE_MIN} to {PRINT_SCALE_MAX}"
        )
    return float(value)


@dataclass(frozen=True, slots=True, eq=False)
class FixtureDefinition:
    """The fields of calibration-fixture-spec.md section 13.2 that the image needs."""

    fixture_id: str
    design: str
    ball_names: tuple[str, ...]
    design_positions_m: Mapping[str, np.ndarray]
    measured_positions_m: Mapping[str, np.ndarray] | None
    ball_diameter_m: Mapping[str, float] | None
    data: Mapping[str, Any] = field(default_factory=dict)
    #: The size of the printed part / the size of the design (issue #681). It applies only when
    #: there are no measured positions.
    print_scale: float = 1.0

    @staticmethod
    def from_json(data: Mapping[str, Any]) -> FixtureDefinition:
        if data.get("format") != FORMAT_FIXTURE:
            raise ValueError(f"not a {FORMAT_FIXTURE} object")
        if data.get("format_version") != 1:
            raise ValueError(f"format_version {data.get('format_version')!r} is not 1")
        names = tuple(str(n) for n in data["ball_names"])
        if len(names) < 3 or len(set(names)) != len(names):
            raise ValueError("ball_names must have 3 or more different names")
        design = {n: _xyz(data["design_positions_m"][n], f"design_positions_m.{n}") for n in names}
        meas_raw = data.get("measured_positions_m")
        measured = (
            None
            if meas_raw is None
            else {n: _xyz(meas_raw[n], f"measured_positions_m.{n}") for n in names}
        )
        m = data.get("measurement")
        diam = None
        if isinstance(m, Mapping) and isinstance(m.get("ball_diameter_m"), Mapping):
            diam = {n: float(m["ball_diameter_m"][n]) for n in names}
            if any(not 0.03 < d < 0.06 for d in diam.values()):
                raise ValueError("ball_diameter_m must be golf ball diameters in metres")
        return FixtureDefinition(
            fixture_id=str(data["fixture_id"]),
            design=str(data.get("design", "")),
            ball_names=names,
            design_positions_m=design,
            measured_positions_m=measured,
            ball_diameter_m=diam,
            data=copy.deepcopy(dict(data)),
            print_scale=check_print_scale(data.get("print_scale", 1.0)),
        )

    def positions_m(self) -> dict[str, np.ndarray]:
        """The ball centres that the app uses (section 13.2): measured, else design with the
        scale factor of the print (about the origin of the fixture frame)."""
        if self.measured_positions_m is not None:
            return {n: self.measured_positions_m[n].copy() for n in self.ball_names}
        return {n: self.design_positions_m[n] * self.print_scale for n in self.ball_names}

    def radius_m(self, name: str) -> float:
        if self.ball_diameter_m is None:
            return BALL_RADIUS_M
        return self.ball_diameter_m[name] / 2.0


def default_fixture_definition() -> FixtureDefinition:
    return FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)


@dataclass(frozen=True, slots=True, eq=False)
class CalibrationFixture:
    """The fixture: a static ``SceneObject`` (a ``Composite`` of simple shapes) and the true
    ball centres."""

    geometry: SessionGeometry
    definition: FixtureDefinition
    balls_fixture_m: Mapping[str, np.ndarray]
    radii_m: Mapping[str, float]
    errors_m: Mapping[str, np.ndarray]
    body_albedo: float
    ball_albedo: float
    obj: Composite

    @property
    def name(self) -> str:
        return self.obj.name

    def ball_unit_m(self, name: str) -> np.ndarray:
        return self.geometry.fixture_to_unit(self.balls_fixture_m[name])


def _fixture_shapes(
    balls: Mapping[str, np.ndarray],
    radii: Mapping[str, float],
    body_albedo: float,
    ball_albedo: float,
) -> tuple[Shape, ...]:
    # The far row is on +Y (right-handed design); a mirror fixture (section 18) has it on -Y.
    ys = [float(p[1]) for p in balls.values()]
    side = 1.0 if max(ys) >= -min(ys) else -1.0
    y0, y1 = sorted((side * -0.030, side * 0.110))
    shapes: list[Shape] = [
        Box(
            np.array([0.065, (y0 + y1) / 2.0, BASE_TOP_M / 2.0]),
            (0.105, (y1 - y0) / 2.0, BASE_TOP_M / 2.0),
            albedo=body_albedo,
        ),
        # Rear sight plate and front sight plate with its blade (section 9.1).
        Box(np.array([-0.036, 0.0, 0.037]), (0.0015, 0.005, 0.029), albedo=body_albedo),
        Box(np.array([0.166, 0.0, 0.032]), (0.0015, 0.005, 0.024), albedo=body_albedo),
        Box(np.array([0.166, 0.0, 0.059]), (0.0015, 0.0008, 0.003), albedo=body_albedo),
    ]
    up = np.array([0.0, 0.0, 1.0])
    for name, p in balls.items():
        r = radii[name]
        top = float(p[2]) - math.sqrt(r * r - SEAT_CONTACT_RADIUS_M**2)
        if top > BASE_TOP_M:
            shapes.append(
                Cylinder(
                    np.array([p[0], p[1], BASE_TOP_M]),
                    up,
                    SEAT_OUTER_RADIUS_M,
                    top - BASE_TOP_M,
                    body_albedo,
                )
            )
        shapes.append(sphere(p, r, ball_albedo))
    return tuple(shapes)


def make_fixture(
    geometry: SessionGeometry,
    definition: FixtureDefinition | Mapping[str, Any] | None = None,
    *,
    position_errors_m: Mapping[str, Sequence[float]] | None = None,
    body_albedo: float = 0.03,
    ball_albedo: float = 0.90,
) -> CalibrationFixture:
    """The fixture on the mat, from a fixture definition (None: the example of section
    13.3). ``position_errors_m``: ball name to ``[dX, dY, dZ]`` (fixture frame, metres) from
    the position of the definition to the real ball."""
    if definition is None:
        definition = default_fixture_definition()
    elif not isinstance(definition, FixtureDefinition):
        definition = FixtureDefinition.from_json(definition)
    errors = {n: np.zeros(3) for n in definition.ball_names}
    for n, e in (position_errors_m or {}).items():
        if n not in errors:
            raise ValueError(f"no ball {n!r} in the fixture definition")
        errors[n] = _xyz(e, f"position_errors_m.{n}")
    pos = definition.positions_m()
    balls = {n: pos[n] + errors[n] for n in definition.ball_names}
    radii = {n: definition.radius_m(n) for n in definition.ball_names}
    obj = Composite(geometry, _fixture_shapes(balls, radii, body_albedo, ball_albedo), "fixture")
    return CalibrationFixture(
        geometry, definition, balls, radii, errors, body_albedo, ball_albedo, obj
    )


def fixture_truth(fixture: CalibrationFixture, rig: StereoRig) -> dict[str, Any]:
    """The truth of the fixture: for each ball the position of the definition, the real
    centre in the fixture frame and in the unit frame, and its image in each camera (the
    fields of the image of a ball, shot record format section 13.2)."""
    d = fixture.definition
    defined = d.positions_m()
    balls = []
    for n in d.ball_names:
        p_u = fixture.ball_unit_m(n)
        r = fixture.radii_m[n]
        balls.append(
            {
                "name": n,
                "definition_fixture_m": vec(defined[n]),
                "position_fixture_m": vec(fixture.balls_fixture_m[n]),
                "error_fixture_m": vec(fixture.errors_m[n]),
                "position_unit_m": vec(p_u),
                "radius_m": float(r),
                "cameras": {c: camera_image_json(project_ball(rig, c, p_u, r)) for c in CAMERAS},
            }
        )
    return {
        "fixture_id": d.fixture_id,
        "design": d.design,
        "positions_source": "measured" if d.measured_positions_m is not None else "design",
        "body_albedo": float(fixture.body_albedo),
        "ball_albedo": float(fixture.ball_albedo),
        "balls": balls,
    }


# ---------------------------------------------------------------- calibration frames


def calibration_pattern(
    first_us: int,
    *,
    count: int = 1,
    width_us: int = CALIBRATION_FLASH_WIDTH_DEFAULT_US,
    period_us: int = 1000,
    frame: int = 0,
) -> FlashPattern:
    """The calibration flashes of one calibration frame: 1 to 16 flashes of 40 us or less
    (issue #132). The gap rules of a shot also apply (``FlashPattern``)."""
    if not 1 <= width_us <= CALIBRATION_FLASH_WIDTH_MAX_US:
        raise ValueError(
            f"a calibration flash must be 1 us to {CALIBRATION_FLASH_WIDTH_MAX_US} us (#132)"
        )
    if not 1 <= count <= FLASH_COUNT_MAX:
        raise ValueError(f"a calibration frame has 1 to {FLASH_COUNT_MAX} flashes (#132)")
    return FlashPattern(
        first_us=int(first_us), count=count, period_us=period_us, width_us=width_us, frame=frame
    )


@dataclass(frozen=True, slots=True, eq=False)
class CalibrationFrame:
    """One calibration frame of the two cameras: its flashes, its exposure, the 8-bit images,
    the signal without noise, and the truth (``truth``: JSON-ready)."""

    index: int
    flashes: tuple[Flash, ...]
    exposure: Exposure
    images: dict[Cam, np.ndarray]
    electrons: dict[Cam, np.ndarray]
    truth: dict[str, Any]


def calibration_scene(
    fixture: CalibrationFixture,
    *,
    mat: bool = True,
    extra: Sequence[SceneObject] = (),
    strobe: Strobe | None = None,
) -> Scene:
    """The scene of the session calibration: the fixture on the mat (no tee and no ball of a
    shot: section 4 tells the user to remove the tee), plus ``extra`` (for example a
    background)."""
    objects: list[SceneObject] = [fixture.obj]
    if mat:
        objects.append(Mat(fixture.geometry))
    objects.extend(extra)
    return Scene(tuple(objects), strobe or Strobe())


def render_calibration_frames(
    fixture: CalibrationFixture,
    rig: StereoRig,
    *,
    first_us: int,
    frames: int = 1,
    frame_interval_us: int = 250_000,
    count: int = 1,
    width_us: int = CALIBRATION_FLASH_WIDTH_DEFAULT_US,
    period_us: int = 1000,
    exposure_margin_us: int = 100,
    seed: int | None,
    mat: bool = True,
    extra: Sequence[SceneObject] = (),
    strobe: Strobe | None = None,
    settings: RenderSettings | None = None,
    renderer: Renderer | None = None,
) -> tuple[CalibrationFrame, ...]:
    """``frames`` calibration frames, ``frame_interval_us`` apart. Each frame has ``count``
    calibration flashes; its exposure starts ``exposure_margin_us`` before the first flash
    and ends that time after the last flash. Frame ``k`` has the noise seed ``seed + k``.

    The frames are not written into a session: the shot record format does not define the
    calibration record yet (issue #133). This is the Python interface for the fixture solver
    tests (task V3-T4) and the calibration record (task V3-T10).
    """
    if frames < 1:
        raise ValueError("give 1 calibration frame or more")
    scene = calibration_scene(fixture, mat=mat, extra=extra, strobe=strobe)
    r = renderer or Renderer(rig, settings or RenderSettings())
    base_truth = fixture_truth(fixture, rig)
    out = []
    for k in range(frames):
        pattern = calibration_pattern(
            first_us + k * frame_interval_us,
            count=count,
            width_us=width_us,
            period_us=period_us,
            frame=k,
        )
        flashes = pattern.flashes()
        exposure = Exposure(
            flashes[0].start_us - exposure_margin_us, flashes[-1].end_us + exposure_margin_us
        )
        lit = flashes_in_exposure(flashes, exposure)
        fr = render_frames(scene, rig, lit, seed=None if seed is None else seed + k, renderer=r)
        truth = {
            "frame": k,
            "flash_us": [int(f.start_us) for f in flashes],
            "flash_width_us": int(width_us),
            "exposure_us": [int(exposure.open_us), int(exposure.close_us)],
            "noise_seed": None if seed is None else seed + k,
            "fixture": base_truth,
        }
        out.append(CalibrationFrame(k, flashes, exposure, fr.images, fr.electrons, truth))
    return tuple(out)
