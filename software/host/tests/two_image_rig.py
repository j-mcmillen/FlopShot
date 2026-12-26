"""Shots where only two moving ball images are visible (issue #415). Not a test module.

With two moving ball images, the time between them comes only from their flash numbers. If the
numbers are wrong, the ball speed is wrong by the ratio of two flash spacings. The rig makes such
shots without a dependence on the faults of the detector, at two levels:

- **The observations** (``Case``, ``analyse_case``): the detector of ``analyse_record`` is
  ``GivenDetector``, which gives the perfect observations of the synthetic truth
  (``associate_rig.perfect``) of the images that the case keeps. No image is rendered (the frames
  of the record are black). All the other steps are those of ``analyse_record``, thus the rig does
  not repeat their sequence.
- **The rendered record** (``KeepTwo``): the real detector on a rendered frame, and then only the
  ball images at the places that the test gives (from the truth of the record).

``outcome`` gives the values that a test compares: the ball speed of the result, its status, the
ambiguity reasons, and the decision of the OpenGolfSim output (``decide_shot``) on the object of
``analysis.json``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import associate_rig
import numpy as np

from flopshot.analysis import AnalysisResult, analyse_record, record_input
from flopshot.analysis.detect import ClassicDetector, DetectContext
from flopshot.analysis.result import to_json
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import AnalysisInput, FrameDetections, RadarValues
from flopshot.output.shotvalues import ShotDecision, decide_shot
from flopshot.storage.model import (
    AppInfo,
    CameraRecord,
    ControllerInfo,
    FrameRecord,
    Labels,
    ShotRecord,
)
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.flight import ShotSpec
from flopshot.synth.objects import BackgroundOptions, SceneOptions, record_spec
from flopshot.synth.objects.player import PlayerOptions
from flopshot.synth.session import SessionSpec, write_session
from flopshot.synth.sets.build import launch_us
from flopshot.synth.sets.profiles import PROFILES, pattern, unit
from flopshot.synth.truth import read_truth

#: The shot of the issue: a 3-iron, 34.4 m/s, VLA 12 degrees, 0.7 m, the profile ``study`` (8
#: flashes, 1750 us apart: the flashes 0 and 1 at rest, 2 to 7 moving).
PROFILE = "study"
DISTANCE_M = 0.7
SPEED_MPS = 34.4
VLA_DEG = 12.0
#: The smallest factor between two flash spacings of 8 flashes is 7/6; an error of the ball speed
#: of more than this is an error of the flash spacing.
SPACING_ERROR_MIN = 0.12
#: The largest error of a ball speed with the true flash spacing.
CORRECT_ERROR_MAX = 0.03
#: The uncertainty of the radar ball speed of the cases with a radar value (m/s).
RADAR_SIGMA_MPS = 1.0
UTC = "2026-12-24T00:00:00.000Z"

#: The ball at rest of a case:
#: ``apart``: its image is not merged, and it is not saturated (an exact, independent count).
#: ``touching``: a moving image near it is a separate ``merged`` circle, and the ball at rest is
#: ``merged`` too (as in the issue).
#: ``touching-saturated``: as ``touching``, and both merged circles are saturated (the observations
#: of the issue: a saturated part of 0.45 for both).
#: ``one-region``: a moving image near it is in one ``merged`` circle with it.
#: ``saturated``: not merged, and saturated (its brightness gives a lower limit of the count).
RESTS = ("apart", "touching", "touching-saturated", "one-region", "saturated")
_TOUCHING = ("touching", "touching-saturated")


@dataclass(frozen=True)
class Case:
    """One shot with two visible moving images. ``keep``: their true flash numbers.
    ``cameras``: the cameras that see them (the other camera has no ball image). ``phase``: the
    time of the first flash after the launch, 0 to 1 between 100 us and the flash period less
    100 us (as in the shot sets)."""

    keep: tuple[int, int]
    cameras: str = "a"
    rest: str = "apart"
    phase: float = 0.5
    #: The number of flashes before the launch (``study``: of 8 flashes; ``default``: of 3).
    before: int = 2
    profile: str = PROFILE
    speed_mps: float = SPEED_MPS

    @property
    def id(self) -> str:
        """The name in the test: the images, the cameras, the ball at rest and the phase."""
        return f"{self.keep[0]}+{self.keep[1]}-{self.cameras}-{self.rest}-{self.phase:g}"


@dataclass(frozen=True)
class Outcome:
    """What a test compares. ``ratio``: the ball speed of the fit / the true ball speed, also if
    the quality step gives the status ``none`` (``None`` without a fit)."""

    status: str
    speed_mps: float | None
    confidence: float | None
    ratio: float | None
    reasons: tuple[str, ...]
    ambiguous: bool
    flags: tuple[str, ...]
    decision: ShotDecision
    result: AnalysisResult

    @property
    def given(self) -> bool:
        """True if the result has a ball speed (a status other than ``none``)."""
        return self.status != "none"

    def error(self, truth_mps: float) -> float:
        """The relative error of the ball speed that the result gives."""
        assert self.speed_mps is not None
        return abs(self.speed_mps / truth_mps - 1.0)


class GivenDetector:
    """A detector that gives the detections that it got, not those of the image."""

    name = "given"
    version = "0"

    def __init__(self, detections: Sequence[FrameDetections]) -> None:
        self._found = {(d.camera, d.frame): d for d in detections}

    def detect(self, image: np.ndarray, context: DetectContext) -> FrameDetections:
        return self._found[(context.camera, context.frame)]


class KeepTwo:
    """The real detector, but of the moving ball images only those at the places ``keep`` (for
    each camera: ``(x, y)`` in pixels). ``rest``: the place of the ball at rest, always kept. An
    observation is at a place if it is the nearest one, within half of its radius. The places
    come from the truth of the record: the test reads it, the analysis does not."""

    name = "keep-two"

    def __init__(
        self,
        keep: Mapping[str, Sequence[tuple[float, float]]],
        rest: Mapping[str, tuple[float, float]],
    ) -> None:
        self._detector = ClassicDetector()
        self.version = self._detector.version
        self._keep = {c: [rest[c], *places] for c, places in keep.items()}
        #: The number of the given moving places without an observation, for each camera.
        self.not_found: dict[str, int] = {}

    def detect(self, image: np.ndarray, context: DetectContext) -> FrameDetections:
        found = self._detector.detect(image, context)
        kept = []
        places = self._keep.get(context.camera, [])
        for x, y in places:
            near = min(found.balls, key=lambda b: math.hypot(b.x - x, b.y - y), default=None)
            if near is None or math.hypot(near.x - x, near.y - y) > 0.5 * near.r:
                continue
            if all(near is not b for b in kept):
                kept.append(near)
        self.not_found[context.camera] = len(places) - len(kept)
        return replace(found, balls=tuple(kept))


def _camera(size: tuple[int, int], flash_us: list[int]) -> CameraRecord:
    frame = FrameRecord(0, "ok", flash_us=flash_us, image=np.zeros(size[::-1], dtype=np.uint8))
    return CameraRecord("ok", None, [frame])


def case_input(case: Case) -> tuple[AnalysisInput, GivenDetector]:
    """The input of ``analyse_record`` for a case, without a radar value and without an impact
    time, and its detector."""
    prof = PROFILES[case.profile]
    first_after = 100.0 + case.phase * (prof.period_us - 200.0)
    shot = associate_rig.Shot(
        case.profile, DISTANCE_M, case.speed_mps, VLA_DEG, 0.0, first_after, case.before
    )
    t, flashes, cal, session = associate_rig.truth(shot)
    moving = {f.flash.flash for f in t.flashes if not f.at_rest}
    assert set(case.keep) <= moving
    seen = set(case.keep)
    if case.rest == "one-region":
        seen.add(min(moving))  # in the circle of the ball at rest: not a moving image
    split = 0.0 if case.rest in _TOUCHING else 10.0 if case.rest == "one-region" else 0.45
    dets, want = associate_rig.perfect(
        t, cal, drop={c: moving - seen for c in "ab"}, split_radii=split
    )
    out = []
    for d in dets:
        balls = []
        for b in d.balls if d.camera in case.cameras else ():
            if want[id(b)] == "rest":
                assert b.merged == (case.rest in (*_TOUCHING, "one-region")), case
                if case.rest == "saturated":
                    b = replace(b, saturated_fraction=0.3)
            if case.rest == "touching-saturated" and b.merged:
                b = replace(b, saturated_fraction=0.45)
            balls.append(b)
        moving_seen = [b for b in d.balls if want[id(b)] != "rest"]
        assert len(moving_seen) == 2, case
        out.append(replace(d, balls=tuple(balls)))
    starts = [int(f.start_us) for f in flashes]
    record = ShotRecord(
        number=1,
        session_id="two-images",
        created_utc=UTC,
        app=AppInfo("test"),
        controller=ControllerInfo(None, None, None, None),
        trigger="radar",
        clock=None,
        controller_record={"flash": {"width_us": flashes[0].width_us}},
        cameras={
            c: _camera((cal.cameras[c].width_px, cal.cameras[c].height_px), starts) for c in "ab"
        },
    )
    inp = AnalysisInput(
        record=record,
        record_dir=None,
        labels=Labels(club="3i"),
        camera_calibration=cal,
        session_calibration=session,
        settings=AnalysisSettings(),
        radar=RadarValues(),
    )
    return inp, GivenDetector(out)


def with_radar(inp: AnalysisInput, speed_mps: float, sigma_mps: float = RADAR_SIGMA_MPS):
    """The input with a radar ball speed and its uncertainty."""
    return replace(inp, radar=RadarValues(ball_speed_mps=speed_mps, ball_speed_sigma_mps=sigma_mps))


def with_microphone(inp: AnalysisInput, launch_us: float):
    """The input with an impact time of the microphone that agrees with the launch time
    ``launch_us`` (the analysis adds half of the contact time)."""
    impact = launch_us - inp.settings.contact_half_us
    record = replace(
        inp.record, controller_record={**(inp.record.controller_record or {}), "mic_us": impact}
    )
    return replace(inp, record=record, sound_delay_us=0.0)


def outcome(inp: AnalysisInput, detector: Any, truth_mps: float) -> Outcome:
    """The result of ``analyse_record`` and the decision of the live output on it."""
    result = analyse_record(inp, detector=detector)
    data = to_json(
        result,
        1,
        "live",
        record_number=inp.record.number,
        session_id=inp.record.session_id,
        created_utc=UTC,
        app=AppInfo("test"),
    )
    value = result.quality.values["ball_speed_mps"]
    speed = result.fit.ball_speed_mps if result.fit.ok else None
    return Outcome(
        status=value.status,
        speed_mps=value.value,
        confidence=value.confidence,
        ratio=None if speed is None else speed / truth_mps,
        reasons=tuple(result.ambiguous_reasons),
        ambiguous=result.ambiguous,
        flags=tuple(f.name for f in result.quality.flags),
        decision=decide_shot(data),
        result=result,
    )


def analyse_case(case: Case, *, radar: bool = False, microphone: bool = False) -> Outcome:
    """The outcome of a case. ``radar``: with the true ball speed as the radar value.
    ``microphone``: with the true impact time."""
    inp, detector = case_input(case)
    if radar:
        inp = with_radar(inp, case.speed_mps)
    if microphone:
        inp = with_microphone(inp, associate_rig.LAUNCH_US)
    return outcome(inp, detector, case.speed_mps)


def rendered_input(
    root: Path, *, keep: tuple[int, int] = (2, 7), scale: float = 0.25
) -> tuple[AnalysisInput, KeepTwo]:
    """The shot of the issue as a rendered record (player and background, no club; 320 x 200 for
    the default ``scale``), and the detector that keeps two moving ball images of camera A
    (camera B gives no ball image).
    The first flash is 255 us after the launch, as in the issue: the ball at rest and the image
    of the flash 2 are in one region."""
    prof = PROFILES[PROFILE]
    rig, geometry = unit(prof, DISTANCE_M, scale)
    shot = ShotSpec(
        ball_speed_mps=SPEED_MPS,
        vla_deg=VLA_DEG,
        hla_deg=0.0,
        launch_us=launch_us(0),
        spin_rate_rpm=4500.0,
    )
    item = record_spec(
        shot,
        pattern(prof, shot.impact_us, 100.0 + 0.1 * (prof.period_us - 200)),
        SceneOptions(player=PlayerOptions(), background=BackgroundOptions()),
        rig=rig,
        geometry=geometry,
        noise=True,
        club="3i",
        player="Synthetic",
    )
    spec = SessionSpec(rig=rig, geometry=geometry, items=(item,), seed=415, name="two-images-415")
    session = read_session(write_session(spec, root).folder)
    (ref,) = session.records
    record = read_shot(ref.path, load_images=True)
    truth = read_truth(ref.path)
    rest = {"a": _place(truth["ball_at_rest"]["cameras"]["a"])}
    places = {"a": [_place(f["cameras"]["a"]) for f in truth["flashes"] if f["flash"] in keep]}
    inp = record_input(session, ref.path, record, SyntheticCalibrationProvider())
    # As ``case_input``: no impact time. Since analysis version 0.13.0 (issue #335),
    # ``record_input`` gives the sound delay of the session calibration.
    return replace(inp, sound_delay_us=None), KeepTwo(places, rest)


def _place(circle: Mapping[str, Any]) -> tuple[float, float]:
    return float(circle["x"]), float(circle["y"])
