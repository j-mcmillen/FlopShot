"""The pictures of a shot and the flashes that each picture can have (issue #627).

``record_pictures`` makes the input of ``fit_flight`` from a shot record. Each flash gets the list
of the pictures that can have its light:

- trigger mode: the picture of the camera trigger;
- stream mode with known exposures: the picture whose exposure has the flash. A flash that is
  nearer to a border than the uncertainty of the border also gets the picture on the other side;
- stream mode with exposures that are not known (``StreamInfo.shutter_source`` ``"none"``): the
  pictures that the levels of the frames permit (``possible_frames``). The path selects between
  them: a wrong picture has no ball image at the place of the path.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

import numpy as np

from flopshot.analysis.flashes import flash_width_us, record_flashes
from flopshot.analysis.frames import SHOT_FRAME, frame_image, is_stream
from flopshot.analysis.streamflash import count_error
from flopshot.analysis.types import Camera, Flash
from flopshot.storage.model import CameraRecord, FrameRecord, ShotRecord

CAMERAS: tuple[Camera, Camera] = ("a", "b")

#: A frame with a level below this has no light of a flash (grey levels).
_LEVEL_MIN = 0.05
#: The uncertainty of the relation of the clocks, in addition to half of the phase window (us).
_BORDER_US = 300.0
#: The exposures that are not known: the steps of the phase, and how much larger than the smallest
#: error of the number of flashes the error of a possible phase can be (flashes).
_PHASES = 166
_ERROR_MORE = 0.35
#: The periods that the frame times of the computer permit (``streamflash.PERIOD_RANGE``).
_PERIODS = (1.0, 1.01, 1.02, 1.03)


@dataclass(frozen=True, slots=True)
class FlashFrames:
    """One flash and the pictures of one camera that can have its light."""

    kind: Literal["ball", "club"]
    #: The camera trigger of the flash (``Flash.frame``), and the number of the flash.
    group: int
    flash: int
    #: The middle of the flash (controller us).
    t_us: float
    #: The numbers of the saved frames, the most probable first.
    frames: tuple[int, ...]


@dataclass(frozen=True, slots=True, eq=False)
class Pictures:
    """The pictures of a shot with their flashes."""

    #: The grey images (height, width) of the frames that can have light.
    images: Mapping[tuple[Camera, int], np.ndarray]
    #: For each camera: its flashes, in the sequence of the time.
    flashes: Mapping[Camera, tuple[FlashFrames, ...]]
    #: True for a record with a stream window: each flash is in one picture of each camera, and
    #: ``Association`` sees all the frames as the one frame ``SHOT_FRAME``.
    stream: bool = False
    #: The cameras whose exposures are not known: more than one picture for some flashes.
    not_sure: tuple[Camera, ...] = ()
    #: The ball flashes of the record (``record_flashes``), also those without a picture.
    ball_flashes: tuple[Flash, ...] = field(default_factory=tuple)

    def with_light(self, least_dn: float) -> Pictures:
        """Without the cameras whose pictures are all dark (a covered lens, a lost flash)."""

        def lit(image: np.ndarray) -> bool:
            middle, bright = np.percentile(image[::3, ::3], (50.0, 99.9))
            return bool(bright - middle >= least_dn)

        good = {
            c for c in self.flashes if any(lit(im) for (k, _), im in self.images.items() if k == c)
        }
        return replace(
            self,
            images={key: im for key, im in self.images.items() if key[0] in good},
            flashes={c: flashes for c, flashes in self.flashes.items() if c in good},
        )


def possible_frames(
    times_us: Sequence[float], levels: Sequence[float], period_us: float
) -> list[tuple[int, ...]]:
    """For each flash (middle, increasing), the indexes of the lit frames that can have it.

    ``levels``: the levels of the lit frames, which follow each other without a gap. The border
    between two exposures is a grid with the period of the camera. Its phase is not known: each
    phase that gives every lit frame a flash, and no flash to a dark frame, is possible. The
    levels give the error of the number of flashes in each frame; the phases with an error near to
    the smallest one count. Empty tuples: nothing agrees."""
    t = np.asarray(times_us, dtype=np.float64)
    light = np.asarray(levels, dtype=np.float64)
    n = len(light)
    found: list[tuple[float, np.ndarray]] = []
    for part in _PERIODS:
        p = period_us * part
        for phase in np.linspace(0.0, p, _PHASES, endpoint=False):
            # Exposure 0 opens ``phase`` before the first flash.
            place = np.floor((t - t[0] + phase) / p).astype(int)
            if place[-1] != n - 1 or len(np.unique(place)) != n:
                continue
            count = np.bincount(place, minlength=n)
            error = count_error(count, light) if n > 1 else 0.0
            found.append((error, place))
    if not found:
        return [()] * len(t)
    best = min(e for e, _ in found)
    out = []
    for i in range(len(t)):
        votes: dict[int, float] = {}
        for error, place in found:
            if error <= best + _ERROR_MORE:
                k = int(place[i])
                votes[k] = min(votes.get(k, math.inf), error)
        out.append(tuple(sorted(votes, key=lambda k: (votes[k], k))[:2]))
    return out


def _lit(frame: FrameRecord) -> bool:
    if frame.level is not None:
        return frame.level > _LEVEL_MIN
    return frame.light is not False


def _known(cam: CameraRecord, half_us: float) -> dict[tuple[str, int], tuple[float, list[int]]]:
    """The pictures of each flash of a camera with known exposures."""
    out: dict[tuple[str, int], tuple[float, list[int]]] = {}
    frames = [f for f in cam.frames if f.status == "ok"]
    for f in frames:
        for kind, flashes in (("ball", f.ball_flashes), ("club", f.club_flashes)):
            for x in flashes:
                out[kind, x.flash] = (x.start_us + half_us, [f.frame] if _lit(f) else [])
    window = cam.stream.phase_window_us if cam.stream is not None else None
    if window is not None:
        near = window / 2.0 + _BORDER_US
        for t, mine in out.values():
            for f in frames:
                if f.frame in mine or f.open_us is None or f.close_us is None or not _lit(f):
                    continue
                if f.open_us - near <= t <= f.close_us + near:
                    mine.append(f.frame)
    return out


def _from_levels(
    cam: CameraRecord, times: Sequence[tuple[str, int, float]]
) -> dict[tuple[str, int], tuple[float, list[int]]]:
    """The pictures of each flash of a camera whose exposures are not known."""
    period = None if cam.stream is None else cam.stream.missing_period_us
    if not period or not times:
        return {}
    lit = [i for i, f in enumerate(cam.frames) if (f.level or 0.0) > _LEVEL_MIN]
    if not lit or lit[-1] - lit[0] != len(lit) - 1:
        return {}  # no light, or a dark frame between the lit frames
    frames = [cam.frames[i] for i in lit]
    if any(f.status != "ok" for f in frames):
        return {}
    order = sorted(times, key=lambda q: q[2])
    places = possible_frames([q[2] for q in order], [f.level or 0.0 for f in frames], period)
    return {
        (kind, number): (t, [frames[k].frame for k in ks])
        for (kind, number, t), ks in zip(order, places, strict=True)
    }


def _numbers(value: object) -> list[int]:
    if not isinstance(value, list | tuple):
        return []
    return [v for v in value if isinstance(v, int) and not isinstance(v, bool)]


def record_pictures(
    record: ShotRecord,
    record_dir: Path | None,
    loaded: Mapping[tuple[Camera, int], np.ndarray] | None = None,
) -> Pictures:
    """The pictures of a record. ``record``: after ``streamflash.with_flash_times``, and with the
    frames of the two cameras that have only club flashes (not ``frames.ball_record``).
    ``loaded``: images that are in the memory already."""
    half = flash_width_us(record) / 2.0
    ball = record_flashes(record)
    lists: dict[Camera, tuple[FlashFrames, ...]] = {}
    not_sure: list[Camera] = []
    controller = record.controller_record if isinstance(record.controller_record, Mapping) else {}
    for name in CAMERAS:
        cam = record.cameras.get(name)
        if not isinstance(cam, CameraRecord):
            continue
        if cam.stream is None:
            ok = {f.frame for f in cam.frames if f.status == "ok"}
            lists[name] = tuple(
                FlashFrames("ball", f.frame, f.flash, f.t_us, (f.frame,))
                for f in ball
                if f.frame in ok
            )
            continue
        if cam.stream.shutter_source == "none":
            times = [
                (kind, k, start + half)
                for kind, key in (("ball", "flash_us"), ("club", "club_flash_us"))
                for k, start in enumerate(_numbers(controller.get(key)))
            ]
            found = _from_levels(cam, times)
            if found:
                not_sure.append(name)
        else:
            found = _known(cam, half)
        lists[name] = tuple(
            FlashFrames("ball" if kind == "ball" else "club", SHOT_FRAME, k, t, tuple(frames))
            for (kind, k), (t, frames) in sorted(found.items(), key=lambda q: q[1][0])
            if frames
        )
    images: dict[tuple[Camera, int], np.ndarray] = {}
    for name, flashes in lists.items():
        wanted = {n for f in flashes for n in f.frames}
        for frame in record.cameras[name].frames:
            if frame.frame not in wanted:
                continue
            image = None if loaded is None else loaded.get((name, frame.frame))
            if image is None:
                image = frame_image(frame, record_dir)
            if image is not None:
                images[name, frame.frame] = image
    lists = {
        c: tuple(
            FlashFrames(f.kind, f.group, f.flash, f.t_us, kept)
            for f in flashes
            if (kept := tuple(n for n in f.frames if (c, n) in images))
        )
        for c, flashes in lists.items()
    }
    return Pictures(images, lists, is_stream(record), tuple(not_sure), ball)


__all__ = ["FlashFrames", "Pictures", "possible_frames", "record_pictures"]
