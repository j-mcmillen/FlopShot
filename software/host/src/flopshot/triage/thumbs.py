"""The small images of one record, with the circles of the detector (issue #420).

``record_thumbs`` gives one ``Thumb`` for each frame file of a shot record.

**The circles.** The analysis result does not keep the circles that the detector found (shot
record format, section 12.3). Thus this module gives the frame to the detector again, through
the detect step of the analysis (``flopshot.analysis.pipeline.detect_frames``). It gives no
calibration: the step then uses the default lens (vision-design.md section 11.4). An analysis
with a calibration uses other radius limits, thus its circles and its counts can be different.
Each ``Thumb.text`` with a count says that a new detector run found it.

**The drawing.** Each kind has a colour and also a different shape, so that the colour is not
the only sign (``KIND_COLOURS``, ``KIND_TEXT``):

- ``"ball"``: a circle.
- ``"rest"``: a circle with a cross at the centre. This is the place of the ball at rest from
  the analysis result, and it is drawn in each frame of the camera.
- ``"club"``: a square around the club head.

Each line has a dark border, because a frame has black parts and white parts.

**The view.** Only the full frame, no crop. A ball has a radius of approximately 48 px in a
frame of 1280 px at 0.6 m, thus 12 px in a small image of 320 px: the circles can be read.

This module only reads: it does not write into the session folder and it does not read
``truth.json``. A frame that has a problem gives a ``Thumb`` with a ``text``; it does not stop
the report. If the file cannot be read as an image, ``data_uri`` is ``""``. ``triage.sources``
opens the file and gives the reason; it refuses the name ``truth.json``.
"""

from __future__ import annotations

import base64
import logging
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from flopshot.analysis.associate import record_flashes
from flopshot.analysis.detect import ClassicDetector
from flopshot.analysis.detect.regions import background_level, bright_threshold
from flopshot.analysis.frames import frame_flash_counts
from flopshot.analysis.pipeline import detect_frames
from flopshot.analysis.types import AnalysisInput
from flopshot.storage import names
from flopshot.storage.model import (
    AppInfo,
    CameraRecord,
    ControllerInfo,
    FrameRecord,
    Labels,
    ShotRecord,
)
from flopshot.storage.reader import read_shot
from flopshot.triage.model import CameraFacts, Circle, RecordTriage, Thumb
from flopshot.triage.sources import frame_image, no_path

log = logging.getLogger(__name__)

#: The quality of the JPEG: approximately 10 KB for an image of 320 px x 200 px.
JPEG_QUALITY = 90
#: The colour of each kind of circle, for the drawing and for the legend of the report.
KIND_COLOURS: Mapping[str, str] = {"ball": "#00e5ff", "rest": "#ff4fd8", "club": "#ffa000"}
#: The text of each kind of circle for the legend of the report.
KIND_TEXT: Mapping[str, str] = {
    "ball": "circle: a ball image that the new detector run found",
    "rest": "circle with a cross: the ball at rest of the analysis result",
    "club": "square: a club head image that the new detector run found",
}
#: The colour of the border of each line (grey level).
_BORDER = (0, 0, 0)
#: Frames of one record that the detector examines at the same time.
_WORKERS = 4

_FRAME_NUMBER_RE = re.compile(r"_(\d+)\.[a-z]+$", re.IGNORECASE)


def record_thumbs(
    session_folder: Path, record: RecordTriage, *, max_width: int = 320, detect: bool = True
) -> tuple[Thumb, ...]:
    """The small images of ``record``: camera A, then camera B, in the sequence of the frames.

    A missed-shot record has no images: an empty tuple. ``max_width``: the largest width of a
    small image (px); a smaller frame keeps its size. ``detect`` false: only the ball at rest
    of the analysis result is drawn, and the detector does not run.
    """
    if max_width < 1:
        raise ValueError("max_width must be 1 or more")
    if record.kind != names.SHOT:
        return ()
    work = [
        (facts, index, file)
        for cam in names.CAMERAS
        if (facts := record.cameras.get(cam)) is not None
        for index, file in enumerate(facts.frame_files)
    ]
    if not work:
        return ()
    record_dir = Path(session_folder) / names.RECORDS_DIR / record.folder
    shot = _shot_record(record_dir, record.number)
    flashes = _flash_counts(shot)

    def one(item: tuple[CameraFacts, int, str]) -> Thumb:
        facts, index, file = item
        frame = _frame_record(shot, facts.camera, index, file)
        return _thumb(record_dir, facts, frame, shot, flashes, max_width, detect)

    with ThreadPoolExecutor(max_workers=min(_WORKERS, len(work))) as pool:
        return tuple(pool.map(one, work))


# ---------------------------------------------------------------- the record


def _shot_record(record_dir: Path, number: int) -> ShotRecord:
    """The record of the folder, for the flash times. If it cannot be read: a record without
    data, and the detector then does not know the number of the flashes."""
    try:
        return read_shot(record_dir)
    except (OSError, ValueError) as exc:  # FormatError is a ValueError
        log.warning("%s: the record cannot be read for the images: %s", record_dir.name, exc)
    return ShotRecord(
        number=number,
        session_id="",
        created_utc="",
        app=AppInfo(""),
        controller=ControllerInfo(None, None, None, None),
        trigger=None,
        clock=None,
    )


def _flash_counts(shot: ShotRecord) -> Counter[Any]:
    """The number of the flashes of each frame, for the detector. If a time in the record is not
    a possible number: no flash is known, as for a record that cannot be read."""
    try:
        counts: Counter[Any] = Counter(f.frame for f in record_flashes(shot))
        counts.update(frame_flash_counts(shot))  # a stream window: each camera has its own
        return counts
    except (ArithmeticError, TypeError, ValueError) as exc:
        log.warning("record %s: the flash times cannot be used: %s", shot.number, exc)
        return Counter()


def _frame_record(shot: ShotRecord, camera: str, index: int, file: str) -> FrameRecord:
    """The frame object of ``file``. If the record does not have it: a new object, with the
    frame number of the file name (else the place in the list)."""
    cam = shot.cameras.get(camera)
    for frame in cam.frames if cam is not None else ():
        if frame.file == file:
            return frame
    match = _FRAME_NUMBER_RE.search(file)
    return FrameRecord(frame=int(match.group(1)) if match else index, status="ok", file=file)


# ---------------------------------------------------------------- one frame


def _thumb(
    record_dir: Path,
    facts: CameraFacts,
    frame: FrameRecord,
    shot: ShotRecord,
    flashes: Mapping[Any, int],
    max_width: int,
    detect: bool,
) -> Thumb:
    file = str(frame.file)
    image, problem = frame_image(record_dir, frame)
    if image is None:
        return Thumb(facts.camera, frame.frame, file, "", 0, 0, 0.0, text=problem)
    circles: list[Circle] = []
    if facts.rest_circle is not None:
        circles.append(Circle(*facts.rest_circle, kind="rest"))
    text = "The detector did not run."
    if detect:
        found, text = _detected(facts.camera, frame, image, shot, flashes)
        circles += found
    height, width = image.shape
    scale = min(1.0, max_width / width)
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    small = image if scale == 1.0 else cv2.resize(image, size, interpolation=cv2.INTER_AREA)
    return Thumb(
        camera=facts.camera,
        frame=frame.frame,
        file=file,
        data_uri=_data_uri(draw_circles(small, circles, scale)),
        width=size[0],
        height=size[1],
        scale=scale,
        circles=tuple(circles),
        text=text,
        mean_level=float(image.mean()),
        saturated_fraction=float(np.count_nonzero(image == 255) / image.size),
    )


def _detected(
    camera: str,
    frame: FrameRecord,
    image: np.ndarray,
    shot: ShotRecord,
    flashes: Mapping[Any, int],
) -> tuple[list[Circle], str]:
    """The circles of the detector in one frame, and the note of the image.

    The input of the detect step has only this frame: thus a failure of the detector has an
    effect on this frame only.
    """
    one = replace(frame, status="ok", image=image)
    record = replace(shot, cameras={camera: CameraRecord(status="ok", frames=[one])})
    try:
        detections, _, _ = detect_frames(
            AnalysisInput(record=record, record_dir=None, labels=Labels()),
            ClassicDetector(),
            flashes,
            None,
            None,
        )
    except Exception as exc:  # a fault of the detector must not stop the report
        log.warning("the detector failed on %s", frame.file, exc_info=True)
        why = no_path(f"{type(exc).__name__}: {exc}")
        return [], f"No circles: the detector failed ({why})."
    circles: list[Circle] = []
    status = "no_image"
    for d in detections:
        status = d.status
        circles += [Circle(b.x, b.y, b.r) for b in sorted(d.balls, key=lambda b: (b.x, b.y))]
        for c in sorted(d.clubs, key=lambda c: (c.x, c.y)):
            w, h = c.box_x_max - c.box_x_min, c.box_y_max - c.box_y_min
            x, y = (c.box_x_min + c.box_x_max) / 2, (c.box_y_min + c.box_y_max) / 2
            circles.append(Circle(x, y, max(w, h) / 2, kind="club"))
    if status == "no_image":
        return circles, "No circles: the detector cannot use this image."
    if status == "dark":
        # The rule of ``records`` (``white_frame``): no pixel can be above the limit.
        if bright_threshold(background_level(image)) >= 255:
            text = "No circles: the image is too bright: nothing is brighter than the background."
            return circles, text
        text = "No circles: a new detector run found no region that is brighter than its limit."
        return circles, text
    balls = sum(c.kind == "ball" for c in circles)
    clubs = len(circles) - balls
    found = f"{_count(balls, 'ball')} and {_count(clubs, 'club')}"
    return circles, f"A new detector run found {found}."


def _count(n: int, word: str) -> str:
    return f"{n} {word} image" + ("" if n == 1 else "s")


# ---------------------------------------------------------------- the drawing


def _bgr(colour: str) -> tuple[int, int, int]:
    return int(colour[5:7], 16), int(colour[3:5], 16), int(colour[1:3], 16)


def draw_circles(small: np.ndarray, circles: Sequence[Circle], scale: float) -> np.ndarray:
    """A colour copy of the grey image ``small`` with the circles. ``scale``: pixels of
    ``small`` for each pixel of the full image (the circles are in full image pixels)."""
    out = cv2.cvtColor(small, cv2.COLOR_GRAY2BGR)
    # Pixel (0, 0) is the centre of the top-left pixel (vision-frames.md section 4.1).
    placed = [
        (
            round((c.x + 0.5) * scale - 0.5),
            round((c.y + 0.5) * scale - 0.5),
            max(1, round(c.r * scale)),
            c.kind,
        )
        for c in circles
    ]
    for x, y, r, kind in placed:
        # The dark border first, then the line in the colour of the kind.
        for colour, width in ((_BORDER, 3), (_bgr(KIND_COLOURS[kind]), 1)):
            if kind == "club":
                cv2.rectangle(out, (x - r, y - r), (x + r, y + r), colour, width)
            else:
                cv2.circle(out, (x, y), r, colour, width, cv2.LINE_AA)
    # The crosses last: the circle of the ball at rest is frequently below a ball image.
    for x, y, r, kind in placed:
        if kind == "rest":
            arm = max(2, r // 2)
            for colour, width in ((_BORDER, 3), (_bgr(KIND_COLOURS[kind]), 1)):
                cv2.line(out, (x - arm, y), (x + arm, y), colour, width)
                cv2.line(out, (x, y - arm), (x, y + arm), colour, width)
    return out


def _data_uri(image: np.ndarray) -> str:
    # Full colour resolution (4:4:4): the coloured lines are 1 px wide.
    options = [
        cv2.IMWRITE_JPEG_QUALITY,
        JPEG_QUALITY,
        cv2.IMWRITE_JPEG_SAMPLING_FACTOR,
        cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444,
        cv2.IMWRITE_JPEG_OPTIMIZE,
        1,
    ]
    ok, data = cv2.imencode(".jpg", image, options)
    if not ok:
        raise ValueError("cannot make the JPEG of the small image")
    return "data:image/jpeg;base64," + base64.b64encode(data.tobytes()).decode("ascii")


__all__ = ["JPEG_QUALITY", "KIND_COLOURS", "KIND_TEXT", "draw_circles", "record_thumbs"]
