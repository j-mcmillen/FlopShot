"""The flashes of a shot record, the impact time of the microphone and the flash numbers of the club
images (vision-design.md sections 6.3, 6.4 and 8.6.2).

Many steps use these functions: the flight fit, the club step, the radar, the labelling and the
triage. They were a part of the associate step before the flight fit replaced it (issue #627).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Collection, Mapping, Sequence
from typing import TYPE_CHECKING

from flopshot.analysis.frames import SHOT_FRAME, is_stream, shot_ball_flashes
from flopshot.analysis.types import CAMERAS, ClubImage, ClubObservation, Flash
from flopshot.storage.fields import FLASH_KEY

if TYPE_CHECKING:
    from flopshot.storage.model import ShotRecord

log = logging.getLogger(__name__)

#: The firmware default of the flash width (us), for a record without the width (section 6.3).
FLASH_WIDTH_DEFAULT_US = 12


def _number(value: object) -> float | None:
    """A finite number of a record, or None (a bool is not a number)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    v = float(value)
    return v if math.isfinite(v) else None


def _int_list(value: object) -> list[int] | None:
    """A list of flash times as int, or None if the value is not a list of finite numbers."""
    if not isinstance(value, list | tuple):
        return None
    out = []
    for v in value:
        num = _number(v)
        if num is None:
            return None
        out.append(int(num))
    return out


def flash_width_us(record: ShotRecord) -> int:
    """The width of the flashes (us): of the controller record, else of the settings."""
    rec = record.controller_record if isinstance(record.controller_record, Mapping) else {}
    info = rec.get(FLASH_KEY)
    if isinstance(info, Mapping):
        width = _number(info.get("width_us"))
        if width is not None and width > 0.0:
            return int(width)
    settings = record.controller_settings if isinstance(record.controller_settings, Mapping) else {}
    width = _number(settings.get("flash_width_us"))
    if width is not None and width > 0.0:
        return int(width)
    log.warning(
        "record %s: no flash width in the record; the firmware default %d us is used",
        record.number,
        FLASH_WIDTH_DEFAULT_US,
    )
    return FLASH_WIDTH_DEFAULT_US


def _controller_flash_us(record: ShotRecord, frame: int) -> list[int] | None:
    """The flash times of a frame in the controller record, or None (not there, or not a list
    of numbers)."""
    rec = record.controller_record if isinstance(record.controller_record, Mapping) else {}
    lists = rec.get("frame_flash_us")
    if isinstance(lists, list | tuple) and 0 <= frame < len(lists):
        return _int_list(lists[frame])
    if frame == 0 and "flash_us" in rec:
        return _int_list(rec.get("flash_us"))
    return None


def _chosen_flash_us(record: ShotRecord, frame: int, lists: Mapping[str, list[int]]) -> list[int]:
    """The flash times of one frame (section 6.3 rules)."""
    a, b = lists.get("a"), lists.get("b")
    if a is None or b is None or a == b:
        return a if a is not None else (b or [])
    controller = _controller_flash_us(record, frame)
    if controller is not None:
        log.warning(
            "record %s frame %d: the flash times of camera A and camera B differ; the list of "
            "the controller record is used",
            record.number,
            frame,
        )
        return controller
    if not a or not b:
        cam = "B" if not a else "A"
        log.warning(
            "record %s frame %d: the flash times of camera A and camera B differ, one list is "
            "empty and the record has no controller list; the list of camera %s is used",
            record.number,
            frame,
            cam,
        )
        return a or b
    log.warning(
        "record %s frame %d: the flash times of camera A and camera B differ and the record has "
        "no controller list; the frame gets no flashes (the times are not known)",
        record.number,
        frame,
    )
    return []


def record_flashes(record: ShotRecord) -> tuple[Flash, ...]:
    """The flashes of all the frames of a shot record (vision-design.md section 6.3).

    - The list ``flash_us`` of the frame of camera A; if that frame is missing, of camera B.
    - If the two lists are not equal: the list of the controller record (``frame_flash_us``, or
      ``flash_us`` for frame 0), with a warning in the log. Without a controller list: the list
      that is not empty if one is empty, else no flashes for that frame (the times are not
      known), each with a warning.
    - A list that is not a list of numbers, or that does not increase, is not used (a warning;
      no exception: the analysis runs live).
    - The width comes from ``controller_record.flash.width_us``, else from
      ``settings.controller.flash_width_us``, else the firmware default.
    - The intervals can be different: the times of ``flash_us`` are used as they are.
    - A record with a stream window (issue #512): the ball flashes that are in a frame of a
      camera or more, all with the frame number ``frames.SHOT_FRAME`` and with their numbers
      in the controller record (``flopshot.analysis.frames``).
    """
    width = flash_width_us(record)
    if is_stream(record):
        starts = [(f.flash, f.start_us) for f in shot_ball_flashes(record)]
        if any(b[1] <= a[1] for a, b in zip(starts, starts[1:], strict=False)):
            log.warning("record %s: the flash times do not increase; not used", record.number)
            return ()
        return tuple(Flash(SHOT_FRAME, n, t, t + width / 2.0, width) for n, t in starts)
    frames: dict[int, dict[str, list[int]]] = {}
    for cam in CAMERAS:
        cam_rec = record.cameras.get(cam)
        for fr in cam_rec.frames if cam_rec is not None else ():
            if fr.status != "ok":
                continue
            values = _int_list(fr.flash_us)
            if values is None:
                log.warning(
                    "record %s camera %s frame %s: flash_us is not a list of numbers; not used",
                    record.number,
                    cam,
                    fr.frame,
                )
                continue
            frames.setdefault(fr.frame, {})[cam] = values
    out: list[Flash] = []
    for frame in sorted(frames):
        chosen = _chosen_flash_us(record, frame, frames[frame])
        if any(b <= a for a, b in zip(chosen, chosen[1:], strict=False)):
            log.warning(
                "record %s frame %d: the flash times do not increase; the frame gets no flashes",
                record.number,
                frame,
            )
            chosen = []
        for k, start in enumerate(chosen):
            out.append(Flash(frame, k, int(start), int(start) + width / 2.0, width))
    return tuple(out)


def impact_from_microphone(record: ShotRecord, sound_delay_us: float | None) -> float | None:
    """The impact time (controller us) from the microphone: ``mic_us`` of the controller record
    minus the sound delay from the ball to the microphone (section 6.4, ``sound_delay_us``).
    ``None`` if one of them is not known, or if the sound delay is negative. The club step and
    the independent checks (``checks``) use it."""
    rec = record.controller_record if isinstance(record.controller_record, Mapping) else {}
    mic = _number(rec.get("mic_us"))
    delay = _number(sound_delay_us)
    if mic is None or delay is None or delay < 0.0:
        return None
    return mic - delay


def _club_images(
    clubs: Sequence[ClubObservation], flashes: Sequence[Flash]
) -> tuple[ClubImage, ...]:
    """The last club image (along the movement) gets the last flash, the one before it
    the flash before, and so on. Club images whose boxes overlap get no flash number."""
    order = sorted(clubs, key=lambda c: c.x)
    out = []
    n, nf = len(order), len(flashes)
    for k, c in enumerate(order):
        overlap = any(
            o is not c
            and c.box_x_min <= o.box_x_max
            and o.box_x_min <= c.box_x_max
            and c.box_y_min <= o.box_y_max
            and o.box_y_min <= c.box_y_max
            for o in order
        )
        j = nf - (n - k)
        if overlap or j < 0:
            out.append(ClubImage(c, None, None))
        else:
            out.append(ClubImage(c, flashes[j].flash, flashes[j].t_us))
    return tuple(out)


def club_images(
    clubs: Sequence[ClubObservation],
    flashes: Sequence[Flash],
    flash_frames: Mapping[int, Collection[int]] | None = None,
) -> tuple[ClubImage, ...]:
    """The club images of one camera with their flashes (section 8.6.2). With ``flash_frames``
    (the flash numbers of each saved frame, issue #515), each saved frame alone with its own
    flashes."""
    if flash_frames is None:
        return _club_images(clubs, flashes)
    out: list[ClubImage] = []
    for saved in sorted({c.real_frame for c in clubs}):
        own = flash_frames.get(saved, ())
        out.extend(
            _club_images(
                [c for c in clubs if c.real_frame == saved], [f for f in flashes if f.flash in own]
            )
        )
    return tuple(out)


__all__ = ["club_images", "flash_width_us", "impact_from_microphone", "record_flashes"]
