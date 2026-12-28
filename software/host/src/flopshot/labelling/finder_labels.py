"""First image labels from the detector (task V9-T3, issue #108).

The labelling tool runs a detector of the analysis (the first detector ``classic`` by default,
vision design section 7.3) on the frames of a record and writes its result as image labels
with the source ``"finder"`` (shot record format section 5.9.4). The person then confirms or
corrects them in the labelling view.

Rules (vision design section 7.4, "Image labels from the detector"; format section 5.9.3):

- One examination of the kind ``"ball"`` and one of the kind ``"club"`` for each frame that the
  detector examined (status ``"ok"`` or ``"dark"``), with ``source_version`` =
  ``"<detector> <version>"``, for example ``"classic 1.3.0"``. A frame without a usable image
  (status ``"no_image"``) gets no examination.
- A ball observation gives a ball circle with its ``x``, ``y``, ``r`` and ``confidence``. The
  detector does not know the flash and ``at_rest``: they are ``null``.
- A ball observation with ``merged`` true is not a ball circle. It gives the image tag
  ``balls_overlap`` (one tag for the frame, with the highest confidence of these
  observations).
- A club observation gives a club box with its club point and its confidence. The geometry of
  the detector is the geometry of the file: no conversion.
- ``partial``: true if the circle or the box goes out of the frame (the detector does not
  know a hidden part).
- A new examination of the same detector and version outdates the older items of that source
  version (the store does this, format section 5.9.6). The items of the other sources and of
  the other versions do not change.

The detector gets the camera calibration and the session calibration of the session if the
host has them (``flopshot.calibration.store``), else the default lens (vision design section
11.4). It never uses the synthetic calibration: that reads ``truth.json``.

The writes go through ``AnnotationEditor`` (task V9-T1) only. This module has no Qt.
"""

from __future__ import annotations

import importlib
import logging
import threading
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from flopshot.analysis.associate import record_flashes
from flopshot.analysis.detect.interface import Detector
from flopshot.analysis.frames import frame_flash_counts
from flopshot.analysis.pipeline import detect_frames, record_input
from flopshot.analysis.types import FrameDetections
from flopshot.storage import annotations as store
from flopshot.storage import names
from flopshot.storage.annotations import Annotations, Command, NewBall, NewClub, NewTag
from flopshot.storage.events import utc_now
from flopshot.storage.reader import read_session, read_shot

log = logging.getLogger(__name__)

SOURCE = "finder"
KINDS = ("ball", "club")
MERGED_TAG = "balls_overlap"
#: The statuses of ``FrameDetections`` that are an examination of the frame.
EXAMINED_STATUSES = ("ok", "dark")

FrameKey = tuple[str, int]


def default_detector() -> Detector:
    from flopshot.analysis.detect.classic import ClassicDetector

    return ClassicDetector()


def source_version(detector: Any) -> str:
    """``"<name> <version>"`` (format section 5.9.4), for example ``"classic 1.3.0"``."""
    return f"{detector.name} {detector.version}"


# ---------------------------------------------------------------- observations to items


def frame_items(
    detections: FrameDetections, size: tuple[int, int] | None = None
) -> list[store.NewGeometry]:
    """The items of one frame from the observations of the detector (see the module text).
    ``size``: (width, height) of the frame, for ``partial``."""
    items: list[store.NewGeometry] = []
    merged: list[float] = []
    for ball in sorted(detections.balls, key=lambda b: (b.x, b.y)):
        if ball.merged:
            merged.append(float(ball.confidence))
            continue
        items.append(
            NewBall(
                float(ball.x),
                float(ball.y),
                float(ball.r),
                flash=None,
                at_rest=None,
                partial=_circle_out(ball.x, ball.y, ball.r, size),
                confidence=float(ball.confidence),
            )
        )
    for club in sorted(detections.clubs, key=lambda c: (c.box_x_min, c.box_y_min)):
        items.append(
            NewClub(
                float(club.box_x_min),
                float(club.box_y_min),
                float(club.box_x_max),
                float(club.box_y_max),
                float(club.x),
                float(club.y),
                flash=None,
                partial=_box_out(club, size),
                confidence=float(club.confidence),
            )
        )
    if merged:
        items.append(NewTag(MERGED_TAG, confidence=max(merged)))
    return items


def _circle_out(x: float, y: float, r: float, size: tuple[int, int] | None) -> bool:
    if size is None:
        return False
    width, height = size
    return x - r < -0.5 or y - r < -0.5 or x + r > width - 0.5 or y + r > height - 0.5


def _box_out(club: Any, size: tuple[int, int] | None) -> bool:
    """True if the box touches the edge of the frame (the head is cut)."""
    if size is None:
        return False
    width, height = size
    return (
        club.box_x_min <= -0.5
        or club.box_y_min <= -0.5
        or club.box_x_max >= width - 0.5
        or club.box_y_max >= height - 0.5
    )


def frame_command(
    annotations: Annotations,
    detections: FrameDetections,
    version: str,
    utc: str,
    size: tuple[int, int] | None = None,
) -> Command | None:
    """The examination command of one frame, or None (no usable image)."""
    if detections.status not in EXAMINED_STATUSES:
        return None
    return store.examine(
        annotations,
        source=SOURCE,
        source_version=version,
        camera=detections.camera,
        frame=int(detections.frame),
        kinds=KINDS,
        items=frame_items(detections, size),
        utc=utc,
    )


def examined_by(annotations: Annotations, camera: str, frame: int, version: str) -> bool:
    """True if the frame has a current examination of this source version for each kind."""
    exams = annotations.current_items(
        camera=camera, frame=frame, type="examination", source=SOURCE, source_version=version
    )
    return {e.kind for e in exams} >= set(KINDS)


# ---------------------------------------------------------------- the detector on a record


def calibration_provider(session: Any) -> Any:
    """The real calibration of the session if the host has one, else None (default lens).
    Never the synthetic calibration (it reads truth.json)."""
    try:
        cal = importlib.import_module("flopshot.calibration.store")
        if cal.read_session_calibration_id(session.info.extra) or cal.load_session_calibrations(
            session.folder
        ):
            return cal.RealCalibrationProvider()
    except Exception as exc:  # the labels do not need a calibration
        log.warning("finder labels: no calibration (%s)", exc)
    return None


@dataclass(frozen=True)
class SessionContext:
    """The data of a session that the detector needs: ``read_session`` and the calibration."""

    session: Any
    calibration: Any


def session_context(session_folder: Path) -> SessionContext:
    session = read_session(session_folder)
    return SessionContext(session, calibration_provider(session))


class SessionCache:
    """The result of ``read_session`` for the session folder of the last record, for a batch.

    ``get`` reads the session again if a file or a folder that ``read_session`` reads changed.
    It makes a new calibration provider for each call: a calibration file that could not be read
    is read again for the next record, and a calibration that arrives during the batch (in the
    session folder or in the calibration store) is used from the next record. An error of
    ``read_session`` goes to the caller and is not kept.
    """

    def __init__(self) -> None:
        self._key: tuple[Any, ...] | None = None
        self._session: Any = None

    def get(self, session_folder: Path) -> SessionContext:
        # The signature is made before the read: a later change gives a different signature.
        key = (Path(session_folder), _signature(session_folder))
        if self._session is None or key != self._key:
            self._session = None
            self._session = read_session(session_folder)
            self._key = key
        return SessionContext(self._session, calibration_provider(self._session))


def _signature(session_folder: Path) -> tuple[Any, ...]:
    """The size and the time of the files and of the folders that ``read_session`` reads."""
    folder = Path(session_folder)
    out: list[Any] = []
    for name in (names.SESSION_JSON, names.EVENTS_JSONL, names.RECORDS_DIR, names.ORPHANS_DIR):
        try:
            st = (folder / name).stat()
        except OSError:
            continue
        out.append((name, st.st_mtime_ns, st.st_size, st.st_ino))
    return tuple(out)


def detect_record(
    record_dir: Path,
    record: Any,
    detector: Detector,
    frames: Iterable[FrameKey] | None = None,
    session: Any = None,
    context: SessionContext | None = None,
) -> list[tuple[FrameDetections, tuple[int, int] | None]]:
    """Run the detector on the frames of a shot record (with its images, or it reads them).
    ``frames``: only these (camera, frame); None: all. ``session``: the session if the caller
    has it. ``context``: the session and its calibration if the caller has them. Gives each
    result with the frame size."""
    record_dir = Path(record_dir)
    wanted = None if frames is None else set(frames)
    if wanted is not None:
        cameras = {}
        for camera, data in record.cameras.items():
            kept = [f for f in data.frames if (camera, f.frame) in wanted]
            cameras[camera] = replace(data, frames=kept)
        record = replace(record, cameras=cameras)
    if context is None:
        if session is None:
            context = session_context(record_dir.parent.parent)
        else:
            context = SessionContext(session, calibration_provider(session))
    inp = record_input(context.session, record_dir, record, context.calibration)
    counts: dict[Any, int] = {}
    for flash in record_flashes(inp.record):
        counts[flash.frame] = counts.get(flash.frame, 0) + 1
    counts.update(frame_flash_counts(inp.record))  # a stream window: each camera has its own
    detections, _sizes, _notes = detect_frames(
        inp, detector, counts, inp.camera_calibration, inp.session_calibration
    )
    sizes = {
        (camera, f.frame): (f.width, f.height)
        for camera, data in record.cameras.items()
        for f in data.frames
        if f.width and f.height
    }
    return [(d, sizes.get((d.camera, d.frame))) for d in detections]


# ---------------------------------------------------------------- write


@dataclass
class RecordOutcome:
    """The result of the finder labels for one record."""

    folder: Path
    number: int
    examined: int = 0  # frames written
    skipped: int = 0  # frames that this version examined before
    no_image: int = 0
    balls: int = 0
    clubs: int = 0
    tags: int = 0
    error: str = ""
    submitted: bool = False  # the core writes it (the running session)

    @property
    def text(self) -> str:
        if self.error:
            return f"#{self.number:04d}: {self.error}"
        parts = [f"{self.examined} frames labelled"]
        if self.skipped:
            parts.append(f"{self.skipped} done before")
        if self.no_image:
            parts.append(f"{self.no_image} without image")
        parts.append(f"{self.balls} balls, {self.clubs} clubs, {self.tags} overlap tags")
        return f"#{self.number:04d}: " + ", ".join(parts)


def label_record(
    editor: Any,
    summary: Any,
    *,
    detector: Detector | None = None,
    record: Any = None,
    frames: Iterable[FrameKey] | None = None,
    again: bool = False,
    stop: threading.Event | None = None,
    sessions: SessionCache | None = None,
) -> RecordOutcome:
    """Run the detector on a record and write its items (worker thread).

    ``summary``: the record (``folder``, ``session_folder``, ``number``, ``kind``).
    ``record``: the record with its images if the caller has it, else it is read.
    ``frames``: only these frames (None: all, and of a stream window only the frames with a
    flash). ``again``: also the frames that this detector version
    examined before (else they are skipped). ``stop``: stop between two frames. ``sessions``:
    the cache of ``read_session`` of a batch; without it the function reads the session.
    """
    detector = detector or default_detector()
    version = source_version(detector)
    folder = Path(summary.folder)
    outcome = RecordOutcome(folder, int(summary.number))
    if getattr(summary, "kind", "shot") != "shot":
        outcome.error = "a missed-shot record has no frames"
        return outcome
    try:
        annotations = editor.read(folder).annotations
        if record is None:
            record = read_shot(folder, load_images=True)
        wanted = None if frames is None else set(frames)
        candidates = [
            (camera, f.frame)
            for camera, data in sorted(record.cameras.items())
            for f in (data.frames_to_examine() if wanted is None else data.frames)
            if wanted is None or (camera, f.frame) in wanted
        ]
        if not again:
            done = {k for k in candidates if examined_by(annotations, k[0], k[1], version)}
            outcome.skipped = len(done)
            candidates = [k for k in candidates if k not in done]
        if not candidates:
            return outcome
        context = None if sessions is None else sessions.get(folder.parent.parent)
        results = detect_record(folder, record, detector, candidates, context=context)
        for detections, size in results:
            if stop is not None and stop.is_set():
                break
            command = frame_command(annotations, detections, version, utc_now(), size)
            if command is None:
                outcome.no_image += 1
                continue
            annotations = store.apply_command(annotations, command)
            result = editor.submit(
                Path(summary.session_folder), int(summary.number), summary.kind, folder, command
            )
            errors = tuple(getattr(result, "errors", ()) or ())
            if errors:
                outcome.error = "; ".join(str(getattr(e, "text", e)) for e in errors)
                return outcome
            outcome.submitted = outcome.submitted or bool(getattr(result, "submitted", ()))
            outcome.examined += 1
            for item in command.new_items:
                kind = item.get("type")
                outcome.balls += kind == "ball"
                outcome.clubs += kind == "club"
                outcome.tags += kind == "tag"
    except store.ConflictError as exc:
        outcome.error = f"a different program changed the image labels: {exc}"
    except Exception as exc:
        log.warning("finder labels of %s failed", folder, exc_info=True)
        outcome.error = f"{type(exc).__name__}: {exc}"
    return outcome


@dataclass
class BatchOutcome:
    records: list[RecordOutcome] = field(default_factory=list)
    stopped: bool = False

    @property
    def text(self) -> str:
        examined = sum(r.examined for r in self.records)
        errors = [r for r in self.records if r.error]
        text = f"Finder labels: {examined} frames in {len(self.records)} records."
        if self.stopped:
            text += " Stopped."
        if errors:
            text += f" {len(errors)} records not done: " + "; ".join(r.text for r in errors[:3])
        return text


def label_records(
    editor: Any,
    summaries: Sequence[Any],
    *,
    detector: Detector | None = None,
    again: bool = False,
    stop: threading.Event | None = None,
    progress: Callable[[int, int, RecordOutcome], None] | None = None,
) -> BatchOutcome:
    """``label_record`` for each record, in order (worker thread). The session is read one
    time for the records of a session folder; its calibration is read for each record
    (``SessionCache``)."""
    detector = detector or default_detector()
    sessions = SessionCache()
    batch = BatchOutcome()
    for n, summary in enumerate(summaries):
        if stop is not None and stop.is_set():
            batch.stopped = True
            break
        if getattr(summary, "kind", "shot") != "shot":
            continue
        outcome = label_record(
            editor, summary, detector=detector, again=again, stop=stop, sessions=sessions
        )
        batch.records.append(outcome)
        if progress is not None:
            progress(n + 1, len(summaries), outcome)
    return batch
