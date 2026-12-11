"""The sequence of the steps of the analysis, ``analyse_record`` and ``record_input``
(vision-design.md sections 4.2, 6.4 and 12.2).

Task V4-T4 (issue #86). ``analyse_record(inp, detector=None)`` runs the steps on one record:

1. Detect (section 8.1): each frame of each camera with the detector (default: the first
   detector ``classic``). The radius range comes from the calibrations (section 11.2).
2. Associate (section 8.2), with the hints of the input: the tee zones, the impact time of the
   microphone and the radar ball speed.
3. Position (section 8.3).
4. Fit (section 8.4), with gravity along the level of the session calibration.
5. Reference (section 8.5).
6. Club (task V6-T1) and 7. spin (task V4-T8, Vision 8): not yet; ``None``.
8. Quality, first version (``flopshot.analysis.quality``): the values and their status. Task
   V4-T5 adds the flags.

A failure is a result (section 4.3): a missing or bad frame, a record without flashes, no ball
image, no position or no fit gives the status ``none`` for the values and a note in
``AnalysisResult.camera_text``. ``analyse_record`` does not catch exceptions (section 12.1: an
exception is an error in the code; the caller writes a failed result). The tests give it
damaged and hostile records and examine that no exception comes out.

``analyse_record`` does not write files. It reads a frame from ``record_dir`` only if the
record does not have its image in the memory (read only, section 4.3).

``record_input(session, record_dir, record, calibration=None)`` makes the input of one record
for the command ``flopshot-analyse`` (task V4-T6) and the benchmark (section 12.5). The
calibration values come from a ``CalibrationProvider`` (``flopshot.analysis.calibration``).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from flopshot.analysis.associate import associate, impact_from_microphone, record_flashes
from flopshot.analysis.calibration import (
    CalibrationProvider,
    CameraCalibration,
    RecordCalibration,
    SessionCalibration,
    applicable_session_calibration,
    ball_radius_range_px,
)
from flopshot.analysis.detect import ClassicDetector, DetectContext, Detector
from flopshot.analysis.fit import fit
from flopshot.analysis.position import position
from flopshot.analysis.quality import quality
from flopshot.analysis.reference import reference
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    CAMERAS,
    IMAGE_WIDTH_PX,
    AnalysisInput,
    AnalysisResult,
    Association,
    BallFit,
    BallPositions,
    Camera,
    Circle,
    FrameDetections,
    RadarValues,
)
from flopshot.storage.model import Labels, ShotRecord
from flopshot.storage.reader import FormatError, SessionData, load_frame_image

log = logging.getLogger(__name__)

#: The version of the analysis (shot record format, section 12.3). It changes when a step
#: changes its result. 0.1.0: the first full chain (tasks V4-T1 to V4-T4).
ANALYSIS_VERSION = "0.1.0"

#: The smallest image that the analysis gives to a detector (px). A smaller image cannot show a
#: ball image of the permitted distance (section 6.2) and is treated as a missing frame.
_IMAGE_MIN_PX = 16


# ---------------------------------------------------------------- the input


def _tee_zones(session: SessionData) -> dict[Camera, Circle]:
    """The tee zones of ``settings.tee_watch.zones`` of the session (shot record format section
    6.1: ``cx``, ``cy``, ``r`` in pixels). A zone with bad values is not used."""
    settings = (
        session.info.extra.get("settings") if isinstance(session.info.extra, Mapping) else None
    )
    tee = settings.get("tee_watch") if isinstance(settings, Mapping) else None
    zones = tee.get("zones") if isinstance(tee, Mapping) else None
    out: dict[Camera, Circle] = {}
    if not isinstance(zones, Mapping):
        return out
    for cam in CAMERAS:
        z = zones.get(cam)
        if not isinstance(z, Mapping):
            continue
        try:
            circle = _circle(Circle(*(float(z[k]) for k in ("cx", "cy", "r"))))
        except (KeyError, TypeError, ValueError):
            continue
        if circle is not None:
            out[cam] = circle
    return out


def _circle(c: object) -> Circle | None:
    """A tee zone with finite values and a positive radius, else ``None`` (not used)."""
    if not isinstance(c, Circle):
        return None
    try:
        values = (float(c.x), float(c.y), float(c.r))
    except (TypeError, ValueError):
        return None
    return c if all(math.isfinite(v) for v in values) and values[2] > 0.0 else None


def record_input(
    session: SessionData,
    record_dir: Path | None,
    record: ShotRecord,
    calibration: CalibrationProvider | None = None,
    *,
    settings: AnalysisSettings | None = None,
) -> AnalysisInput:
    """The input of one recorded record (vision-design.md sections 6.4 and 12.5).

    ``calibration``: the provider of the calibration values. ``None``: no camera calibration,
    no session calibration and the movement status ``"not_run"`` (the analysis then uses the
    nominal lens and one camera, section 11.4). The radar values and the sound delay are not
    known yet (tasks V6-T3 and V5-T1): ``None``.
    """
    cal = RecordCalibration()
    if calibration is not None and record_dir is not None:
        cal = calibration.calibration(session, Path(record_dir), record)
    return AnalysisInput(
        record=record,
        record_dir=None if record_dir is None else Path(record_dir),
        labels=record.labels if isinstance(record.labels, Labels) else Labels(),
        camera_calibration=cal.camera_calibration,
        session_calibration=cal.session_calibration,
        movement=cal.movement,
        tee_zones=_tee_zones(session),
        settings=settings or AnalysisSettings(),
    )


# ---------------------------------------------------------------- step 1: detect


def _grey(payload: Any) -> np.ndarray | None:
    """A frame as a 2-D ``uint8`` array, or ``None`` if it is not a usable image. A JPEG frame
    is decoded (section 7.1)."""
    if isinstance(payload, bytes | bytearray | memoryview):
        try:
            data = np.frombuffer(bytes(payload), dtype=np.uint8)
            image = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE) if data.size else None
        except cv2.error:
            return None
    elif isinstance(payload, np.ndarray):
        image = payload
    else:
        return None
    if image is None or image.ndim != 2 or image.dtype != np.uint8:
        return None
    h, w = image.shape
    if h < _IMAGE_MIN_PX or w < _IMAGE_MIN_PX:
        return None
    return image


def _frame_image(frame: Any, record_dir: Path | None) -> np.ndarray | None:
    payload = getattr(frame, "image", None)
    if payload is None and record_dir is not None and getattr(frame, "file", None):
        try:
            payload = load_frame_image(record_dir, frame)
        except (OSError, FormatError, ValueError) as exc:
            log.warning("cannot read the frame %s: %s", getattr(frame, "file", "?"), exc)
            return None
    return _grey(payload)


def _camera_model(calibration: CameraCalibration | None, cam: Camera, size: tuple[int, int]):
    if calibration is None:
        return None
    model = calibration.cameras.get(cam)
    if model is None or (model.width_px, model.height_px) != size:
        return None
    return model


def _frames(record: ShotRecord) -> list[tuple[Camera, Any]]:
    out: list[tuple[Camera, Any]] = []
    cameras = record.cameras if isinstance(record.cameras, Mapping) else {}
    for cam in CAMERAS:
        rec = cameras.get(cam)
        frames = getattr(rec, "frames", None)
        if not isinstance(frames, list | tuple):
            continue
        seen: set[int] = set()
        for fr in frames:
            number = getattr(fr, "frame", None)
            if isinstance(number, bool) or not isinstance(number, int) or number in seen:
                continue
            seen.add(number)
            out.append((cam, fr))
    return out


def detect_frames(
    inp: AnalysisInput,
    detector: Detector,
    flash_count: Mapping[int, int],
    camera_calibration: CameraCalibration | None,
    session_calibration: SessionCalibration | None,
) -> tuple[list[FrameDetections], dict[Camera, tuple[int, int]], dict[Camera, str]]:
    """Step 1: the detections of each frame, the image size of each camera and a note for each
    camera without a usable frame."""
    detections: list[FrameDetections] = []
    sizes: dict[Camera, tuple[int, int]] = {}
    notes: dict[Camera, str] = {}
    zones = _zones(inp)
    for cam, fr in _frames(inp.record):
        image = None if getattr(fr, "status", None) != "ok" else _frame_image(fr, inp.record_dir)
        if image is None:
            notes.setdefault(cam, "No usable frame.")
            detections.append(
                FrameDetections(
                    cam, fr.frame, "no_image", (), (), 0.0, detector.name, detector.version
                )
            )
            continue
        h, w = image.shape
        sizes.setdefault(cam, (w, h))
        model = _camera_model(camera_calibration, cam, (w, h))
        if model is not None:
            lo, hi = ball_radius_range_px(session_calibration, camera_calibration, cam)
        else:
            # The nominal lens of the frame size (section 11.4): the focal length in proportion
            # to the width (``geometry.nominal_camera_model``).
            lo, hi = ball_radius_range_px(session_calibration, None, cam)
            lo, hi = lo * w / IMAGE_WIDTH_PX, hi * w / IMAGE_WIDTH_PX
        ctx = DetectContext(
            camera=cam,
            frame=fr.frame,
            flash_count=int(flash_count.get(fr.frame, 0)),
            ball_r_min_px=lo,
            ball_r_max_px=hi,
            tee_zone=zones.get(cam),
            camera_model=model,
        )
        detections.append(detector.detect(image, ctx))
    for cam in CAMERAS:
        if cam not in sizes:
            notes.setdefault(cam, "No frame of this camera.")
    return detections, sizes, notes


# ---------------------------------------------------------------- the main function


def _zones(inp: AnalysisInput) -> dict[Camera, Circle]:
    """The tee zones of the input with finite values and a positive radius."""
    zones = inp.tee_zones if isinstance(inp.tee_zones, Mapping) else {}
    out = {cam: _circle(zones.get(cam)) for cam in CAMERAS}
    return {cam: c for cam, c in out.items() if c is not None}


def _radar(inp: AnalysisInput) -> RadarValues | None:
    return inp.radar if isinstance(inp.radar, RadarValues) else None


def _notes(
    notes: dict[Camera, str],
    detections: list[FrameDetections],
    association: Association | None,
    positions: BallPositions | None,
    ball_fit: BallFit | None,
) -> dict[Camera, str]:
    """``cameras.<x>.text`` of ``analysis.json``: why a camera gave no position."""
    out = dict(notes)
    for cam in CAMERAS:
        if cam in out:
            continue
        balls = sum(len(d.balls) for d in detections if d.camera == cam)
        moving = len(association.moving.get(cam, ())) if association is not None else 0
        if balls == 0:
            out[cam] = "No ball image in the frame."
        elif moving < 2:
            out[cam] = f"{moving} moving ball image(s) with a flash number; 2 are necessary."
        elif positions is not None and positions.method == "radius":
            if positions.radius_camera == cam:
                out[cam] = "Fewer than 2 stereo positions: the positions of this camera only."
            else:
                out[cam] = "Fewer than 2 stereo positions: the other camera gave the positions."
        else:
            out[cam] = ""
    if ball_fit is not None and ball_fit.status != "ok" and ball_fit.reason is not None:
        text = {
            "few_positions": "Fewer than 2 usable positions: no fit.",
            "singular": "The fit is not defined (the positions are at one time).",
            "speed": "The fit gave a speed that is not possible: no value.",
            "direction": "The fit gave a direction that is not possible: no value.",
            "chi2": "The positions do not agree with one path: no value.",
        }[ball_fit.reason]
        for cam in CAMERAS:
            out[cam] = (out[cam] + " " + text).strip()
    return out


def analyse_record(inp: AnalysisInput, detector: Detector | None = None) -> AnalysisResult:
    """The analysis of one shot record (vision-design.md section 12.2).

    ``detector``: the detector of step 1; ``None`` gives the first detector (``classic``).
    """
    detector = detector or ClassicDetector()
    settings = inp.settings if isinstance(inp.settings, AnalysisSettings) else AnalysisSettings()
    camera_cal = (
        inp.camera_calibration if isinstance(inp.camera_calibration, CameraCalibration) else None
    )
    session_given = (
        inp.session_calibration if isinstance(inp.session_calibration, SessionCalibration) else None
    )
    session_cal = applicable_session_calibration(camera_cal, session_given)

    flashes = record_flashes(inp.record)
    counts: dict[int, int] = {}
    for f in flashes:
        counts[f.frame] = counts.get(f.frame, 0) + 1
    detections, sizes, notes = detect_frames(inp, detector, counts, camera_cal, session_cal)

    radar = _radar(inp)
    impact = impact_from_microphone(inp.record, inp.sound_delay_us)
    radar_speed = radar.ball_speed_mps if radar is not None else None
    radar_sigma = radar.ball_speed_sigma_mps if radar is not None else None
    association = associate(
        detections,
        flashes,
        camera_cal,
        tee_zones=_zones(inp),
        radar_ball_speed_mps=radar_speed,
        impact_us=impact,
        image_sizes=sizes,
        settings=settings,
        radar_ball_speed_sigma_mps=radar_sigma,
        session_calibration=session_cal,
    )
    positions = position(association, camera_cal, session_cal, image_sizes=sizes, settings=settings)
    level = None if session_cal is None else session_cal.R_unit_fixture[:, 2]
    ball_fit = fit(
        positions,
        level,
        R_unit_fixture=None if session_cal is None else session_cal.R_unit_fixture,
        flashes=association.flashes,
        mic_impact_us=impact,
        radar=radar,
        settings=settings,
    )
    angles = reference(ball_fit, session_cal, settings)
    q = quality(association, positions, ball_fit, angles)

    cameras_used: tuple[Camera, ...] = ()
    if positions.method == "stereo":
        cameras_used = CAMERAS
    elif positions.method == "radius" and positions.radius_camera is not None:
        cameras_used = (positions.radius_camera,)
    used_calibration = camera_cal if not positions.nominal_lens else None
    return AnalysisResult(
        analysis_version=ANALYSIS_VERSION,
        settings_version=settings.version,
        detector=str(detector.name),
        detector_version=str(detector.version),
        calibration_id=None if used_calibration is None else used_calibration.calibration_id,
        session_calibration_id=None if session_cal is None else session_cal.session_calibration_id,
        level_reference=None if session_cal is None else session_cal.level_reference,
        pointing_sigma_deg=None if session_cal is None else session_cal.pointing_sigma_deg,
        quality=q,
        ball_at_rest=positions.at_rest,
        detections=tuple(detections),
        association=association,
        positions=positions,
        fit=ball_fit,
        angles=angles,
        cameras_used=cameras_used,
        camera_text=_notes(notes, detections, association, positions, ball_fit),
        ambiguous=association.ambiguous,
        ambiguous_reasons=tuple(association.reasons),
    )


__all__ = [
    "ANALYSIS_VERSION",
    "analyse_record",
    "detect_frames",
    "record_input",
]
