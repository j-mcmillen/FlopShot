"""The frames of a shot for the steps of the analysis (issue #512; shot record format,
sections 5.4 and 5.7).

A camera gives one frame for each camera trigger (trigger mode, and all the records of format
version 1), or the frames of a time window (stream mode: ``CameraRecord.stream`` is not None).
This module is the one place that tells the steps which frame to use:

- ``ball_frames(record, camera)``: the frames with a ball flash.
- ``club_frames(record, camera)``: the frames with a club flash (stream mode only).
- ``lit_frames(record, camera)``: the frames with a flash of any type (issue #514).
- ``background_frame(record, camera)``: the last frame before the first flash of the shot.
- ``frame_flash_counts(record)``: the number of ball flashes of each frame.
- ``flashes_without_frame(record, camera, kind)``: the flashes that the camera did not record,
  with the reason.
- ``flashes_of_frames(record, camera)``: the ball flashes in the frames of the camera, also of a
  frame that is not usable.
- ``image_flashes(record, camera)``: the flash numbers that an image of each ball frame can have.
- ``frame_image(frame, record_dir)``: the pixels of a frame.

How the ball steps use a stream window. The two cameras are not synchronized: ball flash 3 can
be in frame 9 of camera A and in frame 10 of camera B. The club step and the spin step need one
list of flashes for the two cameras. Thus ``ball_record`` keeps only the ball frames for the detect
step, and ``join_ball_frames`` puts the detections of the ball frames of one camera together,
as if one exposure had all the ball flashes: its frame number is ``SHOT_FRAME``, and its flash
numbers are the indexes of ``controller_record.flash_us``. Each observation keeps the number of
the saved frame that has its image: ``BallObservation.real_frame``.

The flight fit also gets the flash lists (``image_flashes``, issue #515): an image can only
have a flash number of its own frame, and a flash without a frame gives no image. An object that
does not move keeps its observation of each frame (``BallObservation.other_frames``): the light
of the ball at rest in a frame comes from the flashes of that frame only.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, Literal

import numpy as np

from flopshot.analysis.streamflash import BORDER_FLASH, NO_LIGHT, NO_PATTERN, REASON_TEXTS
from flopshot.analysis.types import (
    CAMERAS,
    BallObservation,
    Camera,
    ClubObservation,
    FrameDetections,
)
from flopshot.calibration.camera_light import dark_cause
from flopshot.cameras.jpeg import decode_grey
from flopshot.storage.model import (
    CameraRecord,
    FrameFlash,
    FrameRecord,
    OutsideFlash,
    ShotRecord,
)
from flopshot.storage.reader import FormatError, load_frame_image

log = logging.getLogger(__name__)

#: The frame number of the ball flashes of a shot with a stream window: ``Flash.frame``.
SHOT_FRAME = 0
#: The smallest image that the analysis gives to a detector (px). A smaller image cannot show a
#: ball image of the permitted distance (section 6.2) and is treated as a missing frame.
IMAGE_MIN_PX = 16
#: Two observations of successive frames of one camera nearer than this part of the radius are
#: one object that does not move. Between two flashes, a ball at 10 m/s moves 0.8 radius.
SAME_PLACE_RADII = 0.25

#: The ``delay_source`` values that are no guess.
_RELATIONS = ("light", "session", "frame_clock")
NO_BALL_FLASH = "No saved frame of this camera has a ball flash."
AGAINST_LIGHT = (
    "The light does not agree with the flash times of the frames of this camera: "
    "the dark frames are not used."
)
#: The reasons for no flash times that a dark camera can cause (issue #680).
DARK_REASONS = (NO_PATTERN, BORDER_FLASH, NO_LIGHT)
NO_SHUTTER_TIMES = "The shutter times of this camera are not known: no frame has a flash time."


def _camera(record: object, camera: str) -> CameraRecord | None:
    cameras = getattr(record, "cameras", None)
    cam = cameras.get(camera) if isinstance(cameras, Mapping) else None
    return cam if isinstance(cam, CameraRecord) and isinstance(cam.frames, list | tuple) else None


def is_stream(record: object, camera: str | None = None) -> bool:
    """True if ``camera`` (None: a camera) of the record has the frames of a stream window."""
    names = CAMERAS if camera is None else (camera,)
    return any((c := _camera(record, n)) is not None and c.stream is not None for n in names)


def _good(cam: CameraRecord | None) -> list[FrameRecord]:
    return [] if cam is None else [f for f in cam.frames if f.status == "ok"]


def ball_frames(record: ShotRecord, camera: Camera) -> list[FrameRecord]:
    """The usable frames with a ball flash, in the sequence of the time. The flashes of a frame
    are in ``FrameRecord.ball_flashes`` (number and time; only for a stream window) and in
    ``FrameRecord.flash_us`` (the times). A camera without a stream window: all its frames.

    If the light did not confirm the relation of the frames and the flashes
    (``StreamInfo.delay_source`` is not ``"light"``), a frame that is dark while other frames of
    the window are lit (``FrameRecord.light`` False) is left out: its flashes are not in it."""
    cam = _camera(record, camera)
    if cam is None or cam.stream is None:
        return _good(cam)
    return [f for f in _good(cam) if f.ball_flashes and not _against_light(cam, f)]


def _against_light(cam: CameraRecord, frame: FrameRecord) -> bool:
    """True if the frame has a flash list from an unconfirmed relation, but no light."""
    return (
        cam.stream is not None
        and cam.stream.delay_source != "light"
        and frame.light is False
        and bool(frame.ball_flashes or frame.club_flashes)
    )


def club_frames(record: ShotRecord, camera: Camera) -> list[FrameRecord]:
    """The usable frames with a club flash (``FrameRecord.club_flashes``), in the sequence of
    the time. A frame can also have ball flashes. Empty for a camera without a stream window:
    the record does not tell which club flashes are in its frame."""
    return [f for f in _good(_camera(record, camera)) if f.club_flashes]


def lit_frames(record: ShotRecord, camera: Camera) -> list[FrameRecord]:
    """The usable frames with a flash of any type, in the sequence of the time, for a comparison
    of the frames with each other (issue #514). Empty if the flash lists are possibly wrong: the
    relation of the frames and the flashes is a guess (``delay_source`` ``"assumed"``), the light
    of a frame disagrees with its flashes, or the light was not compared with them (null). A dark
    frame is left out."""
    cam = _camera(record, camera)
    if cam is None or cam.stream is None or cam.stream.delay_source not in _RELATIONS:
        return []
    if cam.stream.light_disagrees != 0:
        return []
    return [f for f in _good(cam) if (f.ball_flashes or f.club_flashes) and f.light is not False]


def background_frame(record: ShotRecord, camera: Camera) -> FrameRecord | None:
    """The last usable frame that closed before the first flash of the shot, club or ball. None
    for a camera without a stream window, without shutter times, or without such a frame.

    It shows the scene immediately before the flashes: the ball at rest and the player. It has
    NO light of the strobe, only the light of the room through the filter of the camera."""
    cam = _camera(record, camera)
    if cam is None or cam.stream is None:
        return None
    starts = [
        f.start_us
        for source in (
            *(fr.ball_flashes for fr in cam.frames),
            *(fr.club_flashes for fr in cam.frames),
            cam.stream.ball_outside,
            cam.stream.club_outside,
        )
        for f in source
    ]
    first = min(starts, default=None)
    dark = [
        f
        for f in _good(cam)
        if f.close_us is not None and not f.lit and (first is None or f.close_us <= first)
    ]
    return max(dark, key=lambda f: f.close_us or 0, default=None)


def flashes_without_frame(
    record: ShotRecord, camera: Camera, kind: Literal["ball", "club"]
) -> list[OutsideFlash]:
    """The flashes of the shot that are in no saved frame of ``camera``, with the reason
    (``between_exposures`` or ``no_frame``). Empty without a stream window."""
    cam = _camera(record, camera)
    if cam is None or cam.stream is None:
        return []
    return list(cam.stream.ball_outside if kind == "ball" else cam.stream.club_outside)


def flashes_of_frames(record: ShotRecord, camera: Camera) -> set[int]:
    """The numbers of the ball flashes in the frames of a stream window of ``camera``, also of a
    frame that is missing or that has no usable image. Empty without a stream window."""
    cam = _camera(record, camera)
    if cam is None or cam.stream is None:
        return set()
    return {b.flash for f in cam.frames for b in f.ball_flashes}


def image_flashes(record: ShotRecord, camera: Camera) -> dict[int, tuple[int, ...]] | None:
    """The numbers of the ball flashes of each ball frame of ``camera``, by the number of the
    saved frame: an image in that frame can only have one of these numbers (issue #515).

    ``None``: the lists are not known, or they are a guess. This is a camera without a stream
    window or without shutter times, and a window in which the light did not confirm the
    relation of the frames and the flashes (``StreamInfo.delay_source`` is not ``"light"``). The
    relation of the frame clock (``"frame_clock"``) is sufficient if no light disagrees with it."""
    cam = _camera(record, camera)
    if cam is None or cam.stream is None:
        return None
    info = cam.stream
    sure = info.delay_source == "light" or (
        info.delay_source == "frame_clock" and info.light_disagrees == 0
    )
    if info.shutter_source == "none" or not sure:
        return None
    return {f.frame: tuple(b.flash for b in f.ball_flashes) for f in ball_frames(record, camera)}


def shot_ball_flashes(record: ShotRecord) -> list[FrameFlash]:
    """The ball flashes of a record with a stream window that are in a ball frame of a camera or
    more (``ball_frames``), by number. The numbers are the indexes of
    ``controller_record.flash_us``."""
    found: dict[int, FrameFlash] = {}
    for camera in CAMERAS:
        cam = _camera(record, camera)
        for frame in ball_frames(record, camera):
            if cam is not None and cam.stream is None:  # the other camera is in trigger mode
                flashes: Sequence[FrameFlash] = [
                    FrameFlash(k, t) for k, t in enumerate(frame.flash_us)
                ]
            else:
                flashes = frame.ball_flashes
            for f in flashes:
                found.setdefault(f.flash, f)
    return [found[n] for n in sorted(found)]


def frame_flash_counts(record: ShotRecord) -> dict[tuple[Camera, int], int]:
    """The number of ball flashes of each usable frame of the cameras with a stream window."""
    return {
        (camera, f.frame): len(f.ball_flashes)
        for camera in CAMERAS
        if is_stream(record, camera)
        for f in _good(_camera(record, camera))
    }


# ---------------------------------------------------------------- the pixels


def grey(payload: Any) -> np.ndarray | None:
    """A frame as a 2-D ``uint8`` array, or ``None`` if it is not a usable image. A JPEG frame
    is decoded and turned (section 7.1)."""
    if isinstance(payload, bytes | bytearray | memoryview):
        image = decode_grey(payload)  # not from plain bytes: they have no turn
    elif isinstance(payload, np.ndarray):
        image = payload
    else:
        return None
    if image is None or image.ndim != 2 or image.dtype != np.uint8:
        return None
    h, w = image.shape
    if h < IMAGE_MIN_PX or w < IMAGE_MIN_PX:
        return None
    return image


def frame_image(frame: Any, record_dir: Path | None) -> np.ndarray | None:
    """The pixels of a frame (2-D ``uint8``): from the memory, else from its file in
    ``record_dir``. ``None`` if there is no usable image. Do not change the array."""
    payload = getattr(frame, "image", None)
    if payload is None and record_dir is not None and getattr(frame, "file", None):
        try:
            payload = load_frame_image(record_dir, frame)
        except (OSError, FormatError, ValueError) as exc:
            log.warning("cannot read the frame %s: %s", getattr(frame, "file", "?"), exc)
            return None
    return grey(payload)


# ---------------------------------------------------------------- the ball steps


def _dark_camera(record: ShotRecord, camera: Camera) -> str:
    """The text that names a dark camera as the probable cause of missing flash times (issue
    #680), or "". The levels of its frames are then too small for the comparison with the
    flashes."""
    cam = _camera(record, camera)
    other = _camera(record, "b" if camera == "a" else "a")
    if cam is None or cam.stream is None or other is None or other.stream is None:
        return ""
    if cam.stream.shutter_reason not in DARK_REASONS:
        return ""
    mine, its = ([f.level for f in c.frames if f.level is not None] for c in (cam, other))
    return dark_cause(mine, its, sum(1 for f in other.frames if f.light), camera)


def ball_record(record: ShotRecord) -> tuple[ShotRecord, dict[Camera, str]]:
    """The record with only the frames that the detect step of the ball needs, and a note for
    each camera with a stream window but without such a frame. A record without a stream window
    comes back as it is."""
    if not is_stream(record):
        return record, {}
    cameras: dict[str, Any] = dict(record.cameras)
    notes: dict[Camera, str] = {}
    for camera in CAMERAS:
        cam = _camera(record, camera)
        if cam is None or cam.stream is None:
            continue
        frames = ball_frames(record, camera)
        cameras[camera] = replace(cam, frames=frames)
        if any(f.ball_flashes and _against_light(cam, f) for f in _good(cam)):
            notes[camera] = AGAINST_LIGHT
        elif not frames and cam.frames:
            notes[camera] = NO_BALL_FLASH
            if cam.stream.shutter_source == "none":
                reason = REASON_TEXTS.get(cam.stream.shutter_reason or "", "")
                notes[camera] = " ".join(
                    t for t in (NO_SHUTTER_TIMES, reason, _dark_camera(record, camera)) if t
                )
    return replace(record, cameras=cameras), notes


def join_ball_frames(
    record: ShotRecord, detections: Sequence[FrameDetections]
) -> list[FrameDetections]:
    """The joined detections: one for each camera with a stream window, with the
    frame number ``SHOT_FRAME`` and the observations of all its ball frames. The detections of
    the other cameras do not change.

    An object that does not move (a mark, a ball at rest) is in each frame. It stays one time:
    the observation with the best confidence, with the others in ``other_frames``."""
    out = [d for d in detections if not is_stream(record, d.camera)]
    for camera in CAMERAS:
        mine = sorted((d for d in detections if d.camera == camera), key=lambda d: d.frame)
        if not mine or not is_stream(record, camera):
            continue
        ok = [d for d in mine if d.status == "ok"]
        status = "ok" if ok else ("dark" if any(d.status == "dark" for d in mine) else "no_image")
        occluders = None
        if any(d.occluders is not None for d in ok):
            occluders = tuple(
                _joined(o) for d in ok for o in (d.clubs if d.occluders is None else d.occluders)
            )
        first = (ok or mine)[0]
        out.append(
            replace(
                first,
                frame=SHOT_FRAME,
                status=status,
                balls=_one_of_each([[_joined(b) for b in d.balls] for d in ok]),
                clubs=tuple(_joined(c) for d in ok for c in d.clubs),
                occluders=occluders,
            )
        )
    return out


def _joined[T: (BallObservation, ClubObservation)](obs: T) -> T:
    return replace(obs, frame=SHOT_FRAME, image_frame=obs.frame)


def _one_of_each(frames: Sequence[Sequence[BallObservation]]) -> tuple[BallObservation, ...]:
    kept: list[BallObservation] = []
    for balls in frames:
        for b in balls:
            same = [
                i
                for i, k in enumerate(kept)
                if k.real_frame != b.real_frame
                and (k.x - b.x) ** 2 + (k.y - b.y) ** 2 <= (SAME_PLACE_RADII * min(k.r, b.r)) ** 2
            ]
            if not same:
                kept.append(b)
                continue
            old = kept[same[0]]
            best, rest = (b, old) if b.confidence > old.confidence else (old, b)
            others = (*old.other_frames, replace(rest, other_frames=()))
            kept[same[0]] = replace(best, other_frames=others)
    return tuple(kept)


__all__ = [
    "IMAGE_MIN_PX",
    "SHOT_FRAME",
    "background_frame",
    "ball_frames",
    "ball_record",
    "club_frames",
    "flashes_of_frames",
    "flashes_without_frame",
    "frame_flash_counts",
    "frame_image",
    "grey",
    "image_flashes",
    "is_stream",
    "join_ball_frames",
    "lit_frames",
    "shot_ball_flashes",
]
