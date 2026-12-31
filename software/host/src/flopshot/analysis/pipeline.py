"""The sequence of the steps of the analysis, ``analyse_record`` and ``record_input``
(vision-design.md sections 4.2, 6.4 and 12.2).

Task V4-T4 (issue #86). ``analyse_record(inp, detector=None)`` runs the steps on one record:

1. Detect (section 8.1): each frame of each camera (of a stream window: each frame with a ball
   flash, ``flopshot.analysis.frames``) with the detector (default: the first
   detector ``classic``). The radius range comes from the calibrations (section 11.2).
2. Associate (section 8.2), with the hints of the input: the tee zones, the impact time of the
   microphone and the radar ball speed, and with the flash list of each frame of a stream window
   (``_flash_frames``, issue #515). As the boxes that can hide a ball image it gets the
   ``occluders`` of the detector (the rule of detector 1.2.0, ``_associate_input``); its club
   images are the club observations of ``club_confidence_min`` or more (``_with_club_images``).
3. Position (section 8.3).
4. Fit (section 8.4), with gravity along the level of the session calibration.
5. Reference (section 8.5).
6. Club (section 8.6, task V6-T2, ``flopshot.analysis.club``): the club speed from the club
   images before the impact, the impact time, and the differences to the microphone and the
   radar. Its status comes after the spin (``with_club``), then ``club_differences`` applies
   the null rules of the comparison values. When the frame has a club observation and the
   step gives no club speed, the cameras get a note in ``AnalysisResult.camera_text``.
7. Spin (section 8.7): the spin model (``flopshot.analysis.spinmodel``, task V4-T8) from the
   club label, the ball speed and the VLA. The model runs only if the ball speed and the VLA
   do not have the status ``none`` (section 8.7.2), thus after the first part of step 8. For a
   marked ball (``labels.ball`` ``marked`` or ``radar-marked``) the measured spin of Vision 8
   (``measured_spin``, ``flopshot.analysis.spin``) takes its place when it gives a spin rate;
   the model rate selects the number of turns. The measured spin needs the images of the
   frames, thus step 1 keeps them for a marked ball.
8. Quality (``flopshot.analysis.quality``): the values and their status, then the spin values
   (``with_spin``), the club speed (``with_club``) and the flags of section 10.1 with their
   best status and their factors of the confidence (``flags_of``, ``with_flags``; task V4-T5).

A failure is a result (section 4.3): a missing or bad frame, a record without flashes, no ball
image, no position or no fit gives the status ``none`` for the values and a note in
``AnalysisResult.camera_text``. ``analyse_record`` does not catch exceptions (section 12.1: an
exception is an error in the code; the caller writes a failed result). The tests give it
damaged and hostile records and examine that no exception comes out.

The input boundary (review of task V4-T4): a record that is not a ``ShotRecord``, ``cameras``
that is not a mapping and ``frames`` that is not a list are an empty record (a failed result,
``AnalysisResult.input_problems``). A camera calibration with a lens value or a pose that is
not a finite number, or a focal length or an image size that is not positive, is not used
(``camera_calibration_not_valid``): the analysis then has no camera calibration (section
11.4).

``analyse_record`` does not write files. It reads a frame from ``record_dir`` only if the
record does not have its image in the memory (read only, section 4.3).

``record_input(session, record_dir, record, calibration=None)`` makes the input of one record
for the command ``flopshot-analyse`` (task V4-T6) and the benchmark (section 12.5). The
calibration values come from a ``CalibrationProvider`` (``flopshot.analysis.calibration``).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.acoustics import SPEED_OF_SOUND_M_S
from flopshot.analysis.associate import _flash_width_us as flash_width_us
from flopshot.analysis.associate import (
    associate,
    club_images,
    impact_from_microphone,
    record_flashes,
)
from flopshot.analysis.calibration import (
    CalibrationProvider,
    CameraCalibration,
    CameraModel,
    RecordCalibration,
    SessionCalibration,
    applicable_session_calibration,
    ball_radius_range_px,
)
from flopshot.analysis.club import club, club_differences, club_part_notes
from flopshot.analysis.clubframes import ClubHead, record_club_heads, with_club_heads
from flopshot.analysis.clubframes import club_images as club_head_images
from flopshot.analysis.default_lens import default_camera_model
from flopshot.analysis.detect import ClassicDetector, DetectContext, Detector
from flopshot.analysis.fit import fit, nominal_r_unit_fixture
from flopshot.analysis.frames import (
    SHOT_FRAME,
    ball_record,
    flashes_of_frames,
    flashes_without_frame,
    frame_flash_counts,
    frame_image,
    image_flashes,
    is_stream,
    join_ball_frames,
)
from flopshot.analysis.position import camera_lenses, position
from flopshot.analysis.quality import (
    BOUNCE_TEXT,
    FLIGHT_REASON_TEXT,
    ambiguity_reasons,
    club_cause_applies,
    club_overlap_flashes,
    examined_flags,
    flags_of,
    quality,
    rival_check,
    with_club,
    with_flags,
    with_spin,
)
from flopshot.analysis.radar import radar_input
from flopshot.analysis.reference import reference
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.spin import SpinMeasurement, is_marked, measure_spin
from flopshot.analysis.spinmodel import model_spin, select_spin
from flopshot.analysis.streamflash import with_flash_times
from flopshot.analysis.types import (
    CAMERAS,
    FOCAL_NOMINAL_PX,
    AnalysisInput,
    AnalysisResult,
    Association,
    BallFit,
    BallPositions,
    Camera,
    Circle,
    ClubImage,
    ClubResult,
    Flash,
    FrameDetections,
    Quality,
    RadarValues,
    SpinResult,
)
from flopshot.storage.model import FrameRecord, Labels, ShotRecord
from flopshot.storage.reader import SessionData
from flopshot.storage.tee_zones import zones_for_record

log = logging.getLogger(__name__)

#: The version of the analysis (shot record format, section 12.3). It changes when a step
#: changes its result. 0.1.0: the first full chain (tasks V4-T1 to V4-T4). 0.2.0: the spin
#: rate from the model (task V4-T8). 0.3.0: the club step and the impact time (task V6-T2).
#: 0.3.1: the spin rate model with the amateur numbers (issue #194).
#: 0.4.0: the quality flags and the confidence factors (task V4-T5). 0.5.0: the check of the
#: rival assignments of the flash numbers (issue #231, section 8.8). 0.6.0: detector 1.5.0, the
#: fit of ball images that overlap (issue #100). 0.7.0: detector 1.6.0, a ball image that the
#: edge of the frame cuts and the circles of one ball image in step 10 (issue #241).
#: 0.7.1: without a camera calibration the default lens is the measured lens of one unit
#: (issue #230).
#: 0.7.2: detector 1.6.1 and parallel frame detection for ClassicDetector (issue #253).
#: 0.8.0: detector 1.7.0, a ball with dark marks (issue #295).
#: 0.9.0: the measured spin of a marked ball (Vision 8, issues #103 and #104; spin step
#: ``spin.SPIN_VERSION`` 1.0.0). A ball that is not marked gives the results of 0.8.0.
#: 0.9.1: detector 1.8.0, the saturated ball (issue #302).
#: 0.10.0: the status of a measured spin (issue #307): the flag ``saturated`` does not limit a
#: spin of the method ``pattern``; the flag ``spin_few_flashes`` (spin step 1.1.0, settings
#: 0.9.0). A ball that is not marked gives the results of 0.9.1.
#: 0.10.1: detector 1.9.0, less time in step 12 (issue #370).
#: 0.10.2: spin step 1.2.0, the levels of the orientation search of a marked ball (issue #324).
#: 0.11.0: a fit of 2 positions examines the other flash spacings; an ambiguous spacing gives
#: no ball speed and the reason ``spacing`` (issue #415, settings 0.10.0).
#: 0.12.0: detector 1.10.0, the ball images in the light of the club head (issue #327).
#: 0.13.0: ``record_input`` gives the sound delay of the microphone from the session calibration
#: (issue #335), for ``mic_difference_us`` only: the setting ``mic_hint`` is off (settings
#: 0.11.0). The other values are those of 0.12.0.
#: 0.14.0: the frames of a stream window (issue #512, ``flopshot.analysis.frames``). A record
#: with one frame for each camera trigger gives the results of 0.13.0.
#: 0.15.0: detector 1.11.1, a real ball image with a noise estimate that is too small (0.5 grey
#: levels or less), and no refined circle with an uncertainty larger than its radius (issue #513).
#: 0.15.0: the club heads of a stream window from the comparison of its lit frames (issue #514,
#: ``flopshot.analysis.clubframes``). The other records give the results of 0.14.0.
#: 0.15.0: the associate step uses the flash list of each frame of a stream window and accepts a
#: flash that a camera did not expose; the flag ``flash_not_exposed`` (issue #515). A record
#: with one frame for each camera trigger gives the results of 0.14.0.
#: 0.16.0: the flash times of a stream window without shutter edges, from the flash times of the
#: controller and the levels of the frames (issue #533, ``flopshot.analysis.streamflash``). The
#: other records give the results of 0.15.0.
#: 0.17.0: detector 1.12.0, the dim ball images of a stream window (issue #562). A record with one
#: frame for each camera trigger gives the results of 0.16.0.
#: 0.18.0 (issue #562, review of pull request #570): detector 1.13.0; for a stream window, the light
#: of the club flashes on the ball at rest, a launch shortly before the last frame of the ball at
#: rest, and the flag ``path_misses_rest``. A record with one frame for each camera trigger gives
#: the same values.
#: 0.18.1: detector 1.13.1, less time in step 14 (issue #587).
ANALYSIS_VERSION = "0.18.1"

#: The most worker threads for parallel frame detection (issue #253; owner limit <= 4).
_DETECT_WORKERS_MAX = 4


# ---------------------------------------------------------------- the input


def _tee_zones(session: SessionData, record: ShotRecord) -> dict[Camera, Circle]:
    """The tee zones of ``settings.tee_watch.zones`` of the session (shot record format section
    6.1: ``cx``, ``cy``, ``r`` in pixels). A zone with bad values is not used, and a zone of
    another camera rotation than that of the record is not used (issue #556)."""
    settings = (
        session.info.extra.get("settings") if isinstance(session.info.extra, Mapping) else None
    )
    tee = settings.get("tee_watch") if isinstance(settings, Mapping) else None
    zones = zones_for_record(tee, record.camera_settings) if isinstance(tee, Mapping) else {}
    out: dict[Camera, Circle] = {}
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


def sound_delay_us(
    camera_calibration: CameraCalibration | None,
    session_calibration: SessionCalibration | None,
) -> float | None:
    """The sound delay from the ball to the microphone (us): ``distance_m`` of the session
    calibration divided by the speed of sound (issue #335). ``None`` if no session calibration
    applies (``applicable_session_calibration``: for example none, or the status ``"fail"``).

    An approximation. ``distance_m`` is the distance from the optical centre of camera A to the
    reference point of the fixture (vision-frames.md section 6.3), not from the microphone to the
    ball. The microphone is on the board, 0.08 m from camera A, and the ball is above the
    reference point. The calculated error is approximately 0.07 ms or less for the usual
    placement and 0.11 ms or less in the full placement range (vision-design.md section 6.4).
    This is less than ``AnalysisSettings.impact_sigma_us`` (0.3 ms).
    """
    # No warning here: ``analyse_record`` gives it, one time for each record.
    session_cal = applicable_session_calibration(
        camera_calibration, session_calibration, warn=False
    )
    if session_cal is None:
        return None
    return session_cal.distance_m / SPEED_OF_SOUND_M_S * 1e6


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
    default lens and one camera, section 11.4).

    The radar values come from the radar samples of the record (``radar_input``, section 8.10,
    task V6-T3): ``None`` if the record has no usable radar data (status not ``"ok"``, missing
    rows, no samples), else a ``RadarValues`` whose rejected values are ``None``. The toy
    signal of the simulated controller gives ``RadarValues()`` (all ``None``). The sound delay
    comes from the distance of the session calibration (``sound_delay_us``, issue #335):
    ``None`` without a session calibration that applies.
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
        tee_zones=_tee_zones(session, record),
        settings=settings or AnalysisSettings(),
        radar=radar_input(record),
        sound_delay_us=sound_delay_us(cal.camera_calibration, cal.session_calibration),
    )


# ---------------------------------------------------------------- step 1: detect


def _ball_radius(
    cam: Camera,
    size: tuple[int, int],
    model: CameraModel | None,
    camera_calibration: CameraCalibration | None,
    session_calibration: SessionCalibration | None,
) -> tuple[float, float, CameraModel]:
    """The range of the radius of a ball image (px) and the lens of the camera (``model``, or the
    default lens of the frame size: section 11.4)."""
    if model is not None:
        lo, hi = ball_radius_range_px(session_calibration, camera_calibration, cam)
        return lo, hi, model
    model = default_camera_model(cam, *size)
    lo, hi = ball_radius_range_px(session_calibration, None, cam)
    return lo * model.fx_px / FOCAL_NOMINAL_PX, hi * model.fx_px / FOCAL_NOMINAL_PX, model


def _camera_model(calibration: CameraCalibration | None, cam: Camera, size: tuple[int, int]):
    if calibration is None:
        return None
    model = calibration.cameras.get(cam)
    if model is None or (model.width_px, model.height_px) != size:
        return None
    return model


def _frames(record: ShotRecord) -> list[tuple[Camera, Any]]:
    out: list[tuple[Camera, Any]] = []
    cameras = getattr(record, "cameras", None)
    cameras = cameras if isinstance(cameras, Mapping) else {}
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


def _stream_flashes(frame: FrameRecord) -> int:
    """The number of all the flashes of a frame of a stream window; 1 if they are not known."""
    return max(1, len(frame.ball_flashes or ()) + len(frame.club_flashes or ()))


def detect_frames(
    inp: AnalysisInput,
    detector: Detector,
    flash_count: Mapping[Any, int],
    camera_calibration: CameraCalibration | None,
    session_calibration: SessionCalibration | None,
    images: dict[tuple[Camera, int], np.ndarray] | None = None,
) -> tuple[list[FrameDetections], dict[Camera, tuple[int, int]], dict[Camera, str]]:
    """Step 1: the detections of each frame, the image size of each camera and a note for each
    camera without a usable frame. ``images``: if given, it gets the image of each frame that
    the detector got, by camera and frame (for the spin step of a marked ball).

    ``flash_count``: the number of flashes, by frame number, or by ``(camera, frame)`` for a
    camera with a stream window (``frame_flash_counts``): there the two cameras differ."""
    raw_frames = _frames(inp.record)
    detections: list[FrameDetections | None] = [None] * len(raw_frames)
    sizes: dict[Camera, tuple[int, int]] = {}
    notes: dict[Camera, str] = {}
    zones = _zones(inp)
    # Only the frames of a stream window get the search for dim ball images (issue #562).
    stream = {cam: is_stream(inp.record, cam) for cam in CAMERAS}
    work: list[tuple[int, np.ndarray, DetectContext]] = []
    for idx, (cam, fr) in enumerate(raw_frames):
        image = None if getattr(fr, "status", None) != "ok" else frame_image(fr, inp.record_dir)
        if image is None:
            notes.setdefault(cam, "No usable frame.")
            detections[idx] = FrameDetections(
                cam, fr.frame, "no_image", (), (), 0.0, detector.name, detector.version
            )
            continue
        h, w = image.shape
        sizes.setdefault(cam, (w, h))
        model = _camera_model(camera_calibration, cam, (w, h))
        # Without a camera calibration that applies: the default lens of the frame size (section
        # 11.4, ``default_lens``). The detector gets it, and the radius range uses its focal length.
        lo, hi, model = _ball_radius(cam, (w, h), model, camera_calibration, session_calibration)
        ctx = DetectContext(
            camera=cam,
            frame=fr.frame,
            flash_count=int(flash_count.get((cam, fr.frame), flash_count.get(fr.frame, 0))),
            ball_r_min_px=lo,
            ball_r_max_px=hi,
            tee_zone=zones.get(cam),
            camera_model=model,
            stream_flashes=_stream_flashes(fr) if stream[cam] else 0,
        )
        work.append((idx, image, ctx))
        if images is not None:
            images[(cam, fr.frame)] = image
    # ``ClassicDetector`` is stateless; run up to 4 frames in parallel without altering custom
    # or recording test detectors that may rely on sequential calls. A detector with
    # ``detect_all`` divides the frames itself (``flopshot.core.liveworker``, two processes).
    detect_all = getattr(detector, "detect_all", None)
    if detect_all is not None:
        found = detect_all([(image, ctx) for _, image, ctx in work])
        for (idx, _, _), one in zip(work, found, strict=True):
            detections[idx] = one
    elif type(detector) is ClassicDetector and len(work) >= 2:
        workers = min(_DETECT_WORKERS_MAX, len(work))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [(idx, pool.submit(detector.detect, image, ctx)) for idx, image, ctx in work]
            for idx, fut in futures:
                detections[idx] = fut.result()
    else:
        for idx, image, ctx in work:
            detections[idx] = detector.detect(image, ctx)
    for cam in CAMERAS:
        if cam not in sizes:
            notes.setdefault(cam, "No frame of this camera.")
    out = [d for d in detections if d is not None]
    return out, sizes, notes


def club_heads(
    record: ShotRecord,
    record_dir: Path | None,
    camera_calibration: CameraCalibration | None,
    session_calibration: SessionCalibration | None,
    detections: Sequence[FrameDetections] = (),
) -> dict[Camera, tuple[ClubHead, ...]]:
    """The club heads of the cameras with a stream window (section 8.6.1, issue #514). Empty for a
    record with one frame for each camera trigger."""
    radius: dict[Camera, float] = {}
    for cam in CAMERAS:
        if not is_stream(record, cam):
            continue
        for fr in record.cameras[cam].frames:
            if fr.width and fr.height:
                size = (int(fr.width), int(fr.height))
                model = _camera_model(camera_calibration, cam, size)
                lo, hi, _ = _ball_radius(cam, size, model, camera_calibration, session_calibration)
                radius[cam] = 0.5 * (lo + hi)
                break
    return record_club_heads(record, record_dir, radius, flash_width_us(record), detections)


# ---------------------------------------------------------------- the main function


def _zones(inp: AnalysisInput) -> dict[Camera, Circle]:
    """The tee zones of the input with finite values and a positive radius."""
    zones = inp.tee_zones if isinstance(inp.tee_zones, Mapping) else {}
    out = {cam: _circle(zones.get(cam)) for cam in CAMERAS}
    return {cam: c for cam, c in out.items() if c is not None}


def _associate_input(detections: list[FrameDetections]) -> list[FrameDetections]:
    """The detections that the associate step gets: in ``clubs`` the boxes that can hide a
    ball image (``FrameDetections.occluders``; section 8.2 step 5), not the club observations.

    The first detector gives the boxes of the regions without a ball by the rule of detector
    1.2.0, independent of the club head detector (section 7.3.2). Thus the ball values do not
    depend on the club observations: with the club observations of detector 1.3.0 the associate
    step gave other ball values on frames without a club (a leg of the player: a box of
    confidence 0.25) and wrong ball values on frames with a club (integration of Vision 6,
    review J4). A detector without ``occluders`` gives its club observations, as before. The
    club images of the association come from ``_with_club_images``."""
    out: list[FrameDetections] = []
    for d in detections:
        boxes = d.occluders
        out.append(d if boxes is None or boxes == d.clubs else replace(d, clubs=tuple(boxes)))
    return out


def _flash_frames(
    record: ShotRecord, detections: list[FrameDetections]
) -> dict[Camera, dict[int, tuple[int, ...]]]:
    """The flash lists for the associate step (``frames.image_flashes``, issue #515), for each
    camera with confirmed lists. Only the frames that the detector could examine: a flash in an
    unusable or dark frame has no image."""
    usable = {(d.camera, d.frame) for d in detections if d.status == "ok"}
    out: dict[Camera, dict[int, tuple[int, ...]]] = {}
    for cam in CAMERAS:
        lists = image_flashes(record, cam)
        if lists is not None:
            out[cam] = {n: flashes for n, flashes in lists.items() if (cam, n) in usable}
    return out


def _club_flash_us(record: ShotRecord) -> dict[Camera, dict[int, tuple[float, ...]]]:
    """The times (the middle, controller us, as ``Flash.t_us``) of the club flashes of each frame of
    a stream window: they light the ball at rest too (issue #562)."""
    half = flash_width_us(record) / 2.0
    return {
        cam: {
            f.frame: tuple(c.start_us + half for c in f.club_flashes)
            for f in record.cameras[cam].frames
            if f.club_flashes
        }
        for cam in CAMERAS
        if is_stream(record, cam)
    }


def _not_exposed(
    record: ShotRecord, cam: Camera, lists: Mapping[int, tuple[int, ...]]
) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """The numbers of the ball flashes that give no image in ``cam``: the flashes that are in no
    saved frame, and the flashes of the frames that the detector could not examine (``lists``: the
    flash lists of the frames that it could, ``_flash_frames``)."""
    outside = {f.flash for f in flashes_without_frame(record, cam, "ball")}
    unusable = flashes_of_frames(record, cam) - outside - {n for g in lists.values() for n in g}
    return tuple(sorted(outside)), tuple(sorted(unusable))


def _not_exposed_notes(
    notes: dict[Camera, str],
    not_exposed: Mapping[Camera, tuple[tuple[int, ...], tuple[int, ...]]],
) -> dict[Camera, str]:
    """The notes of each camera with ball flashes that are in none of its frames, or in a frame
    that is not usable (``_not_exposed``)."""
    out = dict(notes)
    for cam, lost in not_exposed.items():
        for start, numbers in zip(("No frame has", "No usable frame has"), lost, strict=True):
            if numbers:
                text = f"{start} ball flash {', '.join(str(n) for n in numbers)}."
                out[cam] = f"{out[cam]} {text}" if out.get(cam) else text
    return out


def _with_club_images(
    association: Association,
    detections: list[FrameDetections],
    flashes: tuple[Flash, ...],
    settings: AnalysisSettings,
    flash_frames: Mapping[Camera, Mapping[int, tuple[int, ...]]],
) -> Association:
    """The association with its club images (section 8.2 step 8) made from the club
    observations of the detector with a confidence of ``club_confidence_min`` or more (the
    club step uses no other; section 7.3.2 step 6), in the sequence of the associate step:
    the frames with flashes in their sequence, camera A then camera B."""
    floor = settings.club_confidence_min
    by_frame: dict[int, list[Flash]] = {}
    for f in sorted(flashes, key=lambda f: (f.frame, f.flash)):
        by_frame.setdefault(f.frame, []).append(f)
    dets = {(d.camera, d.frame): d for d in detections}
    club: dict[Camera, list[ClubImage]] = {c: [] for c in CAMERAS}
    for frame_no in sorted({f for _, f in dets} | set(by_frame)):
        frame_flashes = by_frame.get(frame_no, [])
        if not frame_flashes:
            continue
        for cam in CAMERAS:
            det = dets.get((cam, frame_no))
            if det is None or det.status != "ok":
                continue
            clubs = [c for c in det.clubs if _finite_number(c.confidence) and c.confidence >= floor]
            club[cam].extend(club_images(clubs, frame_flashes, flash_frames.get(cam)))
    return replace(association, club={c: tuple(club[c]) for c in CAMERAS})


def _radar(inp: AnalysisInput) -> RadarValues | None:
    return inp.radar if isinstance(inp.radar, RadarValues) else None


def _finite_number(value: object, positive: bool = False) -> bool:
    if isinstance(value, bool) or not isinstance(value, int | float | np.floating | np.integer):
        return False
    v = float(value)
    return math.isfinite(v) and (v > 0.0 if positive else True)


def _valid_lens(model: object) -> bool:
    """A lens of the camera calibration with finite values, positive focal lengths and a
    positive image size (section 6.5)."""
    if not isinstance(model, CameraModel):
        return False
    try:
        dist = [float(v) for v in model.dist]
    except (TypeError, ValueError):
        return False
    return (
        _finite_number(model.fx_px, True)
        and _finite_number(model.fy_px, True)
        and _finite_number(model.cx_px)
        and _finite_number(model.cy_px)
        and _finite_number(model.width_px, True)
        and _finite_number(model.height_px, True)
        and len(dist) == 5
        and all(math.isfinite(v) for v in dist)
    )


def _valid_camera_calibration(calibration: object) -> bool:
    """True if every lens and the pose of camera B have usable values. A calibration with a
    bad value is not used at all: the lens of one camera and the pose belong together."""
    if not isinstance(calibration, CameraCalibration):
        return False
    cameras = calibration.cameras if isinstance(calibration.cameras, Mapping) else None
    if cameras is None or not all(_valid_lens(m) for m in cameras.values()):
        return False
    try:
        r = np.asarray(calibration.R_unit_cam_b, dtype=np.float64).reshape(3, 3)
        t = np.asarray(calibration.t_unit_cam_b, dtype=np.float64).reshape(3)
    except (TypeError, ValueError):
        return False
    return bool(np.all(np.isfinite(r)) and np.all(np.isfinite(t)))


def _clean_record(record: object) -> tuple[ShotRecord | None, tuple[str, ...]]:
    """The record with the parts that the steps can read (the input boundary, see the module
    text), and the problems found. ``None``: no usable record."""
    if not isinstance(record, ShotRecord):
        return None, ("no_record",)
    problems: list[str] = []
    cameras = record.cameras
    if not isinstance(cameras, Mapping):
        return replace(record, cameras={}), ("no_cameras",)
    clean: dict[str, Any] = {}
    for cam, rec in cameras.items():
        if rec is None:
            clean[cam] = rec
            continue
        frames = getattr(rec, "frames", None)
        if not isinstance(frames, list | tuple):
            problems.append(f"no_frames_{cam}")
            try:
                rec = replace(rec, frames=[])
            except TypeError:
                rec = None
        clean[cam] = rec
    if not problems:
        return record, ()
    return replace(record, cameras=clean), tuple(problems)


def _scale_sigma(session_calibration: SessionCalibration | None, method: str) -> float | None:
    """The relative scale uncertainty of the positions (section 8.4): for stereo positions
    ``scale_error_ratio_sigma`` of the session calibration that applies. ``None`` (not known)
    without it, and for the radius method (the scale comes from the focal length; no field of
    the calibration gives its uncertainty)."""
    if method != "stereo" or session_calibration is None:
        return None
    value = getattr(session_calibration, "scale_error_ratio_sigma", None)
    if not _finite_number(value) or float(value) < 0.0:  # type: ignore[arg-type]
        return None
    return float(value)  # type: ignore[arg-type]


def _rest_usable(rest: object) -> bool:
    """True if the fit can use this ball at rest for the launch point (``fit``: a status that
    is not ``"none"``, a position and its covariance)."""
    return (
        rest is not None
        and getattr(rest, "status", "none") != "none"
        and getattr(rest, "p_unit_m", None) is not None
        and getattr(rest, "p_unit_cov", None) is not None
    )


def rival_positions(rival: BallPositions, selected: BallPositions) -> BallPositions:
    """The positions of a rival assignment for its fit (section 8.8, issue #231): its moving
    positions with the ball at rest of the selected positions, if that one is usable.

    The values of a rival are compared at the same point as the selected values: the point of
    its path nearest to the selected ball at rest. Without this, a rival without a ball at rest
    gives its values at its first position, and a rival with another image at rest at another
    point of the path: the difference is then the turn by gravity between the two points, not a
    dependence on the flash numbers (review of pull request #235, F2)."""
    if _rest_usable(selected.at_rest):
        return replace(rival, at_rest=selected.at_rest)
    return rival


def _rest_count_is_lower_limit(association: Association, settings: AnalysisSettings) -> bool:
    """True if the image of the ball at rest that gave ``flashes_at_rest`` (camera A, else
    camera B, as the associate step) is saturated: the count is then a lower limit only
    (section 8.2 step 6)."""
    for cam in CAMERAS:
        image = association.at_rest.get(cam) if isinstance(association.at_rest, Mapping) else None
        if image is not None:
            obs = getattr(image, "obs", None)
            fraction = getattr(obs, "saturated_fraction", 0.0)
            return _finite_number(fraction) and float(fraction) > settings.rest_saturated_limit
    return False


def _notes(
    notes: dict[Camera, str],
    detections: list[FrameDetections],
    association: Association | None,
    positions: BallPositions | None,
    ball_fit: BallFit | None,
) -> dict[Camera, str]:
    """``cameras.<x>.text`` of ``analysis.json``: why a camera gave no position, why the fit gave no
    value, and that the ball touched the mat (issue #627)."""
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
            **FLIGHT_REASON_TEXT,
        }[ball_fit.reason]
        for cam in CAMERAS:
            out[cam] = (out[cam] + " " + text).strip()
    elif ball_fit is not None and ball_fit.ok and ball_fit.model == "bounce":
        for cam in CAMERAS:
            out[cam] = (out[cam] + " " + BOUNCE_TEXT).strip()
    return out


def _club_notes(notes: dict[Camera, str], club_result: ClubResult) -> dict[Camera, str]:
    """The club note of each camera when the club step gives no club speed (section 8.6,
    cases that fail), after the text of ``_notes`` with "; ". Only if the frame has a club
    observation: a shot without a club gets no note. ``few_club_images`` and ``ambiguous``:
    a note for each camera with fewer than 2 club images with a certain flash number; the
    other reasons: ``ClubResult.text`` for each camera. A speed from the heads of a stream window
    (``ClubResult.part``) has a note with the part, the uncertainty and the warnings."""
    if club_result.part is not None:
        return club_part_notes(notes, club_result)
    if club_result.method != "none" or club_result.reason is None:
        return notes
    if not club_cause_applies(club_result):
        return notes
    out = dict(notes)
    for cam in CAMERAS:
        if club_result.reason == "few_club_images":
            n = int(club_result.images_before.get(cam, 0))
            if n >= 2:
                continue
            note = f"club: {n} club head image(s) before the impact (2 needed)"
        elif club_result.reason == "ambiguous":
            n = int(club_result.images_before.get(cam, 0))
            if n < 2:
                continue
            note = f"club: {n} club head image(s) before the impact, flash numbers not certain"
        else:
            note = f"club: {club_result.text}"
        out[cam] = f"{out[cam]}; {note}" if out.get(cam) else note
    return out


def mic_possibly_late(record: object) -> bool:
    """True if the impact time from the microphone is possibly late (vision-design.md section
    8.6 and open item 8 of section 14, task V4-T5): ``mic_blank_us`` of the controller record
    is a number and ``mic_us`` is later. Firmware 0.6.0 ignored an edge of the microphone near
    a flash before ``mic_us``: the impact sound possibly started in a blanked interval."""
    rec = getattr(record, "controller_record", None)
    if not isinstance(rec, Mapping):
        return False
    mic, blank = rec.get("mic_us"), rec.get("mic_blank_us")
    if not (_finite_number(mic) and _finite_number(blank)):
        return False
    return float(mic) > float(blank)  # type: ignore[arg-type]


def _r_unit_fixture(session_cal: SessionCalibration | None, nominal: np.ndarray) -> np.ndarray:
    """The orientation of the reference step (section 8.5)."""
    if session_cal is not None and session_cal.status != "fail":
        return np.asarray(session_cal.R_unit_fixture, dtype=np.float64)
    return nominal


def _level_sigma(
    session_cal: SessionCalibration | None, settings: AnalysisSettings
) -> float | None:
    """The level uncertainty of the reference step (section 8.5), or ``None``."""
    value = (
        session_cal.level_sigma_deg
        if session_cal is not None and session_cal.status != "fail"
        else settings.nominal_level_sigma_deg
    )
    return float(value) if _finite_number(value) and float(value) >= 0.0 else None  # type: ignore[arg-type]


def measured_spin(
    inp: AnalysisInput,
    *,
    association: Association,
    detections: list[FrameDetections],
    images: Mapping[tuple[Camera, int], np.ndarray],
    lenses: Mapping[Camera, Any],
    ball_fit: BallFit,
    R_unit_fixture: np.ndarray,
    level_sigma_deg: float | None,
    model: SpinResult | None,
) -> SpinMeasurement | None:
    """Step 7 from a marked ball (section 8.7.1, Vision 8 tasks V8-T2 and V8-T3,
    ``flopshot.analysis.spin``). ``None`` for a ball type without the marking pattern or a fit
    without a velocity: the spin model of section 8.7.2 then gives the spin as before.

    The seam of Vision 8: when the result has a spin rate, ``select_spin`` takes it in place of
    the model.

    An exception of the spin step does not fail the shot: this function logs it and gives a
    measurement without a spin with the reason ``error`` (the text of the exception in
    ``SpinMeasurement.detail``). The spin model then gives the spin as for each other failed
    measurement."""
    labels = inp.labels if isinstance(inp.labels, Labels) else None
    if labels is None or not is_marked(labels.ball):
        return None
    if not ball_fit.ok or ball_fit.v_unit_mps is None:
        return None
    rate = None if model is None else model.spin_rate_rpm
    try:
        return measure_spin(
            association,
            images,
            detections,
            lenses,
            R_unit_fixture=R_unit_fixture,
            v_unit=np.asarray(ball_fit.v_unit_mps, dtype=np.float64),
            level_sigma_deg=level_sigma_deg,
            model_rate_rpm=rate,
        )
    except Exception as exc:  # A fault of the spin step must not fail the shot.
        log.exception("The spin step failed; the spin model gives the spin.")
        return SpinMeasurement(
            None,
            reason="error",
            model_rate_rpm=rate,
            detail=f"{type(exc).__name__}: {exc}",
        )


def _model_spin(inp: AnalysisInput, q: Quality) -> SpinResult | None:
    """Step 7 from the spin model (section 8.7.2, task V4-T8). It runs only if the ball speed
    and the VLA do not have the status ``none``; an ``estimated`` value is used."""
    speed = q.values["ball_speed_mps"]
    vla = q.values["vla_deg"]
    if speed.status == "none" or vla.status == "none":
        return None
    club = inp.labels.club if isinstance(inp.labels, Labels) else None
    return model_spin(club, speed.value, vla.value)


def analyse_record(inp: AnalysisInput, detector: Detector | None = None) -> AnalysisResult:
    """The analysis of one shot record (vision-design.md section 12.2).

    ``detector``: the detector of step 1; ``None`` gives the first detector (``classic``).
    """
    detector = detector or ClassicDetector()
    settings = inp.settings if isinstance(inp.settings, AnalysisSettings) else AnalysisSettings()
    problems: list[str] = []
    camera_cal = (
        inp.camera_calibration if isinstance(inp.camera_calibration, CameraCalibration) else None
    )
    if camera_cal is not None and not _valid_camera_calibration(camera_cal):
        log.warning(
            "the camera calibration %s has a value that is not usable: it is not used",
            camera_cal.calibration_id,
        )
        camera_cal = None
        problems.append("camera_calibration_not_valid")
    session_given = (
        inp.session_calibration if isinstance(inp.session_calibration, SessionCalibration) else None
    )
    session_cal = applicable_session_calibration(camera_cal, session_given)

    record, record_problems = _clean_record(inp.record)
    problems.extend(record_problems)
    if record is not None:
        record = with_flash_times(record)
    if record is not inp.record:
        inp = replace(inp, record=record)
    flashes = record_flashes(record) if record is not None else ()
    counts: dict[Any, int] = {}
    for f in flashes:
        counts[f.frame] = counts.get(f.frame, 0) + 1
    stream_notes: dict[Camera, str] = {}
    if record is not None:
        # A stream window: the detect step gets the frames with a ball flash, not the dark ones.
        counts.update(frame_flash_counts(record))
        ball_only, stream_notes = ball_record(record)
        inp = replace(inp, record=ball_only)
    marked = isinstance(inp.labels, Labels) and is_marked(inp.labels.ball)
    frame_images: dict[tuple[Camera, int], np.ndarray] | None = {} if marked else None
    detections, sizes, notes = detect_frames(
        inp, detector, counts, camera_cal, session_cal, frame_images
    )
    notes.update(stream_notes)
    heads: dict[Camera, tuple[ClubHead, ...]] = {}
    if record is not None and is_stream(record):
        heads = club_heads(record, inp.record_dir, camera_cal, session_cal, detections)
        detections = with_club_heads(detections, heads)
    # The detections for the steps that need one flash list for the two cameras.
    joined = detections if record is None else join_ball_frames(record, detections)
    flash_frames = {} if record is None else _flash_frames(record, detections)
    not_exposed = (
        {} if record is None else {c: _not_exposed(record, c, v) for c, v in flash_frames.items()}
    )

    radar = _radar(inp)
    impact = impact_from_microphone(record, inp.sound_delay_us) if record is not None else None
    # The microphone time is evidence only with the setting ``mic_hint`` (off by default, issue
    # #335), and not if it is possibly late (open item 8, task V4-T5). Else the associate step
    # and the fit do not get it. The club step always gets it for the comparison
    # ``mic_difference_us``.
    evidence = impact if settings.mic_hint and not mic_possibly_late(record) else None
    radar_speed = radar.ball_speed_mps if radar is not None else None
    radar_sigma = radar.ball_speed_sigma_mps if radar is not None else None
    association = associate(
        _associate_input(joined),
        flashes,
        camera_cal,
        tee_zones=_zones(inp),
        radar_ball_speed_mps=radar_speed,
        impact_us=evidence,
        image_sizes=sizes,
        settings=settings,
        radar_ball_speed_sigma_mps=radar_sigma,
        session_calibration=session_cal,
        flash_frames=flash_frames,
        club_flash_us=None if record is None else _club_flash_us(record),
    )
    association = _with_club_images(association, joined, flashes, settings, flash_frames)
    association = replace(
        association, not_exposed={c: tuple(sorted((*a, *b))) for c, (a, b) in not_exposed.items()}
    )
    if heads:
        # The comparison of the frames knows the flash of each head, also of the club flashes.
        club_of = {c: club_head_images(h, SHOT_FRAME) for c, h in heads.items()}
        association = replace(association, club={**association.club, **club_of})
    positions = position(association, camera_cal, session_cal, image_sizes=sizes, settings=settings)
    level = None if session_cal is None else session_cal.R_unit_fixture[:, 2]
    # Without a session calibration: the designed mounting of the unit from the pose of camera
    # B of the camera calibration (section 8.5).
    nominal = (
        nominal_r_unit_fixture(camera_cal.R_unit_cam_b, camera_cal.t_unit_cam_b)
        if camera_cal is not None
        else nominal_r_unit_fixture()
    )
    ball_fit = fit(
        positions,
        level,
        R_unit_fixture=nominal if session_cal is None else session_cal.R_unit_fixture,
        flashes=association.flashes,
        mic_impact_us=evidence,
        radar=radar,
        settings=settings,
        scale_sigma_ratio=_scale_sigma(session_cal, positions.method),
        rest_count_is_lower_limit=_rest_count_is_lower_limit(association, settings),
        rest_count_range=association.flashes_at_rest_range,
        rest_count_independent=association.flashes_at_rest_independent,
        association=association,
        flash_frames=flash_frames,
        stream=record is not None and is_stream(record),
    )
    angles = reference(ball_fit, session_cal, settings, nominal=nominal)
    # Issue #231 (section 8.8): the rival assignments of the flash numbers, fitted as the
    # selected one. If their values agree, the flash numbers do not limit the values.
    rivals = None
    if association.rivals and ball_fit.ok:
        fitted = []
        for alt in association.rivals:
            alt_positions = position(
                alt, camera_cal, session_cal, image_sizes=sizes, settings=settings
            )
            alt_positions = rival_positions(alt_positions, positions)
            alt_fit = fit(
                alt_positions,
                level,
                R_unit_fixture=nominal if session_cal is None else session_cal.R_unit_fixture,
                flashes=alt.flashes,
                settings=settings,
                scale_sigma_ratio=_scale_sigma(session_cal, alt_positions.method),
            )
            fitted.append((alt_fit, reference(alt_fit, session_cal, settings, nominal=nominal)))
        rivals = rival_check(ball_fit, angles, fitted, settings)
    club_result = club(
        association,
        ball_fit,
        positions.at_rest,
        camera_cal,
        session_cal,
        image_sizes=sizes,
        mic_impact_us=impact,
        radar=radar,
        settings=settings,
        heads=heads,
    )
    q = quality(association, positions, ball_fit, angles, rivals)
    # Issue #415: the reasons of the association and the reason of an ambiguous flash spacing.
    reasons = ambiguity_reasons(association, ball_fit)
    model = _model_spin(inp, q)
    measurement = None
    if marked and frame_images is not None:
        measurement = measured_spin(
            inp,
            association=association,
            detections=detections,
            images=frame_images,
            lenses=camera_lenses(camera_cal, session_cal, sizes),
            ball_fit=ball_fit,
            R_unit_fixture=_r_unit_fixture(session_cal, nominal),
            level_sigma_deg=_level_sigma(session_cal, settings),
            model=model,
        )
    spin = select_spin(None if measurement is None else measurement.spin, model)
    q = with_spin(q, spin)
    club_scale_known = _scale_sigma(session_cal, club_result.method) is not None
    q = with_club(
        q,
        club_result,
        nominal_lens=positions.nominal_lens,
        scale_known=club_scale_known,
        settings=settings,
        radar=radar,
    )
    overlap = club_overlap_flashes(
        ball_fit,
        association.flashes,
        joined,
        camera_lenses(camera_cal, session_cal, sizes),
        settings,
    )
    flags = flags_of(
        association=association,
        positions=positions,
        fit=ball_fit,
        angles=angles,
        club=club_result,
        session_calibration=session_cal,
        movement=inp.movement,
        radar=radar,
        settings=settings,
        club_overlap=overlap,
        club_scale_known=club_scale_known,
        rival_check=rivals,
        spin=spin,
    )
    q = with_flags(q, flags, examined_flags(association, ball_fit))
    club_result = club_differences(club_result, q, ball_fit, radar)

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
        club=club_result,
        spin=spin,
        cameras_used=cameras_used,
        camera_text=_not_exposed_notes(
            _club_notes(_notes(notes, detections, association, positions, ball_fit), club_result),
            not_exposed,
        ),
        ambiguous=association.ambiguous or bool(reasons),
        ambiguous_reasons=reasons,
        rival_check=rivals,
        input_problems=tuple(problems),
        spin_measurement=measurement,
    )


__all__ = [
    "ANALYSIS_VERSION",
    "analyse_record",
    "detect_frames",
    "measured_spin",
    "mic_possibly_late",
    "record_input",
    "rival_positions",
]
