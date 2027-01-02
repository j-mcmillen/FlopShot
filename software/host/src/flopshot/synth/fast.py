"""Fast shots with few ball images, as records of the stream mode (issue #692).

A ball of 40 m/s to 75 m/s is in the pictures for 2 to 4 flashes only. ``FastShot`` tells one such
shot: the ball, the time between the flashes, the time from the launch to the first flash and the
unit. ``make`` renders the shot and gives a ``ShotRecord`` with a stream window, as the app does.

- ``unit`` ``"v2"``: enclosure version 2 (``unit_v2``, section 2 of
  software/docs/unit-geometry-study.md), with the ball in front of its middle: the main case. The
  number of the ball images is a result.
- ``unit`` ``"v1"``: the measured unit with 250 mm between the cameras: the hard case. ``images`` is
  the number of the ball images: ``place`` moves the unit along the target line until the camera
  with fewer images has that number.

The records:

- each camera takes pictures all the time (the exposure is one period of the camera, without a gap),
  and the two cameras are not synchronized: each flash is in the picture that is open at its time;
- the eight ball flashes start at or after the launch (``first_us``);
- ``club_flashes``: four flashes before the impact. They light the ball at rest. Without them (the
  radar gave no estimate, issue #690) NO picture shows the ball at rest;
- ``club``: the club head and its shaft are in the pictures;
- the lamp is between the cameras, as in the real unit.

The pattern does not use ``sets.profiles.pattern``: the study has periods below the limit of
docs/safety.md section 2.4. These times are for the calculation only, not for a real strobe.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Literal

import numpy as np

from flopshot.analysis.calibration import CameraCalibration, SessionCalibration
from flopshot.storage.fields import FLASH_KEY
from flopshot.storage.model import (
    AppInfo,
    CameraRecord,
    ControllerInfo,
    FrameFlash,
    FrameRecord,
    Labels,
    ShotRecord,
    StreamInfo,
)
from flopshot.synth.calibration import (
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
from flopshot.synth.camera import CAMERAS, Cam, StereoRig
from flopshot.synth.flash import Flash
from flopshot.synth.flight import DragModel, ShotSpec
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.measured import measured_rig
from flopshot.synth.objects.club import ClubOptions, club_shot, make_club
from flopshot.synth.projection import project_ball
from flopshot.synth.render import Renderer, camera_rng, expose
from flopshot.synth.scene import Strobe
from flopshot.synth.sets import profiles
from flopshot.synth.sets.build import BALL_Z_M, fully_inside
from flopshot.synth.shot import build_scene

LAUNCH_US = 20_000_000.0
FLASHES = 8
WIDTH_US = 12
CLUB_FLASHES = 4
CLUB_PERIOD_US = 2000
#: The period of the camera in stream mode, and the exposure: there is no gap.
FRAME_US = 8290.0
#: The width of the range in which the opening of a shutter can be (``StreamInfo``).
PHASE_WINDOW_US = 200
#: Enclosure version 2 (software/docs/unit-geometry-study.md section 2): the distance between the
#: cameras, the turn of camera A toward the target and of camera B back toward the ball, the tilt
#: up, and the height of the lenses above the mat.
V2_BASELINE_M, V2_HEIGHT_M = 0.350, 0.120
V2_TURN_A_DEG, V2_TURN_B_DEG, V2_TILT_DEG = 15.0, 10.0, 1.0
#: The steps of the place of the unit along the target line (m).
_PLACES = np.round(np.arange(-0.60, 0.45, 0.01), 2)


@dataclass(frozen=True, slots=True)
class FastShot:
    """One shot of the study (see the module text)."""

    ball_speed_mps: float
    vla_deg: float
    hla_deg: float
    period_us: int
    first_us: float
    #: ``unit`` ``"v1"``: the ball images of the camera with fewer images, completely in the
    #: picture. Not used for ``"v2"``.
    images: int = 0
    distance_m: float = 0.65
    club: bool = False
    club_flashes: bool = True
    seed: int = 0
    unit: Literal["v1", "v2"] = "v1"
    #: ``"v2"``: the ball is this far from the middle of the unit, toward the target (m).
    along_m: float = 0.0
    #: The numbers of the ball flashes that give no light. The record has them as usual flashes.
    lost: tuple[int, ...] = ()
    #: The ball is this much higher than a ball on the mat (m). Not with ``club``.
    tee_m: float = 0.0

    def spec(self) -> ShotSpec:
        club_mps = self.ball_speed_mps / 1.4
        shot = ShotSpec(
            ball_speed_mps=self.ball_speed_mps,
            vla_deg=self.vla_deg,
            hla_deg=self.hla_deg,
            launch_us=LAUNCH_US,
            spin_rate_rpm=4000.0,
            spin_axis_deg=0.0,
            club_speed_mps=club_mps,
            ball_fixture_m=(0.0, 0.0, BALL_Z_M + self.tee_m),
            drag=DragModel(),
        )
        return club_shot(shot, ClubOptions(), self.club_label) if self.club else shot

    @property
    def club_label(self) -> str:
        return "DR" if self.vla_deg < 14.0 else "7i"

    def ball_flashes(self) -> tuple[Flash, ...]:
        """The ball flashes: the middle of the first one is ``first_us`` after the launch."""
        start = round(LAUNCH_US + self.first_us - WIDTH_US / 2)
        return _flashes(start + k * self.period_us for k in range(FLASHES))

    def before(self) -> tuple[Flash, ...]:
        """The club flashes: the last one is up to one period before the impact."""
        if not self.club_flashes:
            return ()
        part = float(np.random.default_rng([self.seed, 3]).uniform(0.3, 1.0))
        last = round(self.spec().impact_us - part * CLUB_PERIOD_US)
        return _flashes(last - k * CLUB_PERIOD_US for k in reversed(range(CLUB_FLASHES)))


def _flashes(starts: Any) -> tuple[Flash, ...]:
    return tuple(Flash(0, k, s, s + WIDTH_US / 2.0, WIDTH_US) for k, s in enumerate(starts))


def _inside(
    rig: StereoRig, geometry: SessionGeometry, spec: ShotSpec, times_us: np.ndarray
) -> dict[Cam, list[bool]]:
    """For each camera and each time: True if the ball is completely in the picture."""
    places = spec.flight(geometry).position_unit(times_us)
    out: dict[Cam, list[bool]] = {}
    for cam in CAMERAS:
        m = rig.model(cam)
        size = m.width_px, m.height_px
        out[cam] = [
            fully_inside(project_ball(rig, cam, p, spec.ball_radius_m), *size) for p in places
        ]
    return out


def count_images(shot: FastShot, rig: StereoRig, geometry: SessionGeometry) -> dict[Cam, int]:
    """The number of the ball flashes with the ball completely in the picture of each camera."""
    times = np.array([f.t_us for f in shot.ball_flashes()])
    return {c: sum(x) for c, x in _inside(rig, geometry, shot.spec(), times).items()}


def unit_v2(distance_m: float = 0.67, along_m: float = 0.0) -> tuple[StereoRig, SessionGeometry]:
    """Enclosure version 2 with the measured lenses. The ball is ``distance_m`` in front of the line
    through the two lenses, and ``along_m`` from its middle toward the target. The turns are those
    of the design: the calibration of the real unit gives the real ones."""
    up = np.array([0.0, 0.0, 1.0])
    axes = []
    for turn in (V2_TURN_A_DEG, -V2_TURN_B_DEG):
        t, e = math.radians(turn), math.radians(V2_TILT_DEG)
        z = np.array([math.sin(t) * math.cos(e), math.cos(t) * math.cos(e), math.sin(e)])
        x = np.cross(z, up)
        x /= np.linalg.norm(x)
        axes.append(np.stack([x, np.cross(z, x), z], axis=1))
    half = 0.5 * V2_BASELINE_M
    a, b = (np.array([s * half - along_m, -distance_m, V2_HEIGHT_M]) for s in (-1.0, 1.0))
    lenses = measured_rig()
    rig = replace(lenses, R_unit_cam_b=axes[0].T @ axes[1], t_unit_cam_b=axes[0].T @ (b - a))
    return rig, SessionGeometry(axes[0].T, -axes[0].T @ a)


def place(shot: FastShot) -> tuple[StereoRig, SessionGeometry] | None:
    """The unit with ``shot.images`` ball images in the camera with fewer, and the smallest number
    in the other camera. ``None``: no place has the ball at rest and that number of images."""
    if shot.unit == "v2":
        return unit_v2(shot.distance_m, shot.along_m)
    prof = profiles.PROFILES["measured"]
    spec = shot.spec()
    # The first time is long before the launch: the ball at rest.
    times = np.array([LAUNCH_US - 1e5, *(f.t_us for f in shot.ball_flashes())])
    good: list[tuple[int, float]] = []
    for along in _PLACES:
        try:
            rig, geometry = profiles.unit(prof, shot.distance_m, along_m=float(along))
        except ValueError:
            continue  # the unit is too far along the target line for this distance
        seen = _inside(rig, geometry, spec, times).values()
        counts = [sum(x[1:]) for x in seen]
        if all(x[0] for x in seen) and min(counts) == shot.images:
            good.append((max(counts), float(along)))
    if not good:
        return None
    fewest = min(n for n, _ in good)
    places = [along for n, along in good if n == fewest]
    return profiles.unit(prof, shot.distance_m, along_m=places[len(places) // 2])


@dataclass(frozen=True, slots=True, eq=False)
class MadeShot:
    """A rendered shot: the record and the calibrations for the analysis. ``shot`` and ``count``
    are the truth: only for the comparison."""

    shot: FastShot
    record: ShotRecord
    cameras: CameraCalibration
    session: SessionCalibration
    count: Mapping[Cam, int] = field(default_factory=dict)


def make(shot: FastShot, *, scale: float = 1.0) -> MadeShot | None:
    """The record of the shot, or ``None`` (``place``). ``scale``: a smaller image (tests)."""
    placed = place(shot)
    if placed is None:
        return None
    rig, geometry = placed
    if scale != 1.0:
        small = measured_rig(scale)
        rig = replace(small, R_unit_cam_b=rig.R_unit_cam_b, t_unit_cam_b=rig.t_unit_cam_b)
    strobe = Strobe(position_unit_m=0.5 * np.asarray(rig.t_unit_cam_b, dtype=np.float64))
    spec = shot.spec()
    extra = (make_club(spec, geometry, ClubOptions(), shot.club_label),) if shot.club else ()
    scene = build_scene(spec, geometry, strobe=strobe, extra=extra)
    renderer = Renderer(rig)
    ball, club = shot.ball_flashes(), shot.before()
    rng = np.random.default_rng([shot.seed, 1])
    first = min(f.t_us for f in (*ball, *club))
    cameras: dict[str, CameraRecord] = {}
    for cam in CAMERAS:
        # The first picture of the window is dark, and so is the last one.
        opened = first - FRAME_US * (1.0 + float(rng.uniform()))
        last = math.floor((ball[-1].t_us - opened) / FRAME_US) + 1
        frames = []
        for k in range(last + 1):
            start = opened + k * FRAME_US
            mine = [f for f in ball if start <= f.t_us < start + FRAME_US]
            clubs = [f for f in club if start <= f.t_us < start + FRAME_US]
            lit = [f for f in mine if f.flash not in shot.lost]
            light = renderer.render_electrons(
                scene, cam, tuple(replace(f, frame=0) for f in (*clubs, *lit))
            )
            image = expose(light, rig.sensor(cam), camera_rng(1000 * shot.seed + k, cam))
            frames.append(
                FrameRecord(
                    frame=k,
                    status="ok",
                    encoding="png-gray8",
                    width=image.shape[1],
                    height=image.shape[0],
                    flash_us=[f.start_us for f in mine],
                    image=image,
                    open_us=round(start),
                    close_us=round(start + FRAME_US),
                    ball_flashes=[FrameFlash(f.flash, f.start_us) for f in mine],
                    club_flashes=[FrameFlash(f.flash, f.start_us) for f in clubs],
                    level=round(float(image.mean()), 2),
                    light=bool(mine or clubs),
                )
            )
        info = StreamInfo(
            from_us=round(opened),
            to_us=round(opened + len(frames) * FRAME_US),
            reference="trigger_us",
            reference_us=ball[0].start_us,
            shutter_source="flashes",
            first_open_us=round(opened),
            period_us=FRAME_US,
            exposure_us=FRAME_US,
            open_rule="levels",
            phase_window_us=PHASE_WINDOW_US,
            frame_delay_us=14_000,
            delay_source="light",
            frames_missing=0,
            lit_without_flash=0,
            flash_without_light=0,
        )
        cameras[cam] = CameraRecord("ok", None, frames, None, info)
    record = ShotRecord(
        number=1,
        session_id="synthetic-fast",
        created_utc="2027-01-02T10:00:00Z",
        app=AppInfo("synthetic"),
        controller=ControllerInfo(None, None, None, None),
        trigger="radar",
        clock=None,
        controller_record={
            "flash_us": [f.start_us for f in ball],
            "club_flash_us": [f.start_us for f in club],
            FLASH_KEY: {"width_us": WIDTH_US},
        },
        cameras=cameras,
        labels=Labels(),
    )
    return MadeShot(
        shot,
        record,
        synthetic_camera_calibration(rig, strobe=strobe),
        synthetic_session_calibration(geometry, rig),
        count_images(shot, rig, geometry),
    )


__all__ = ["FastShot", "MadeShot", "count_images", "make", "place", "unit_v2"]
