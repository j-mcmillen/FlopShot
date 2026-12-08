"""The storage writer (design sections 5 and 6; shot record format sections 3, 5, 6.4, 8).

One thread with one input queue. It encodes and writes; it never changes the state of the app.

For each record:

1. Check the payloads (image types and sizes, radar and detector arrays, link lines).
2. Write into ``records/<number>_<kind>.partial/`` (the session may have made it already):
   the images, ``radar.npy``, ``detector.npy``, ``link.txt``, ``labels.json``, then
   ``shot.json`` or ``missed.json`` last. Each file is flushed and fsynced.
3. fsync the folder (not possible on Windows), rename it to ``<number>_<kind>/``, fsync
   ``records/``.
4. Add the ``record`` event and report a ``WriteResult``.

A crash leaves a complete record or a ``.partial`` folder. An error is reported (result and
``error`` event); the record stays ``.partial`` and the thread continues with the next item.
An existing finished record is never overwritten.

Orphan frames go to ``orphans/`` (name rule of section 6.4) with an ``orphan_frame`` event.
"""

from __future__ import annotations

import io
import logging
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from flopshot.storage import names
from flopshot.storage.events import EventLog
from flopshot.storage.fileio import (
    fsync_dir,
    json_text,
    rename_with_retry,
    write_bytes_durable,
)
from flopshot.storage.model import MissedRecord, OrphanFrame, Record, ShotRecord

log = logging.getLogger(__name__)

PNG_COMPRESSION = 1
"""zlib level of cv2.imencode for PNG (0 to 9). PNG is lossless at each level; 1 is fast."""

RADAR_MIN = -8_388_608
RADAR_MAX = 8_388_607
RADAR_DTYPE = np.dtype("<i4")
DETECTOR_DTYPE = np.dtype("<f4")
EVENT_SOURCE = "storage"
ORPHAN = "orphan"
TASK = "task"

Item = ShotRecord | MissedRecord | OrphanFrame


@dataclass(frozen=True, slots=True)
class WriteResult:
    """The result of one write, for the core.

    ``kind``: "shot", "missed" or "orphan". ``number``: the record number (None for an orphan).
    ``path``: the finished folder or orphan file; on failure the ``.partial`` folder (or None).
    ``verdict``: the checks verdict of a shot record.
    """

    kind: str
    number: int | None
    ok: bool
    path: Path | None
    error: str | None
    seconds: float
    verdict: str | None = None
    camera: str | None = None


def _write_file(path: Path, data: bytes) -> None:
    """Write one file durably. A separate function so that the tests can make it fail."""
    write_bytes_durable(path, data)


def npy_bytes(array: np.ndarray) -> bytes:
    """The .npy file (format version 1.0 for these arrays) of an array."""
    buf = io.BytesIO()
    np.save(buf, array, allow_pickle=False)
    return buf.getvalue()


def encode_png_gray8(image: np.ndarray, compression: int = PNG_COMPRESSION) -> bytes:
    ok, data = cv2.imencode(".png", image, [cv2.IMWRITE_PNG_COMPRESSION, compression])
    if not ok:
        raise ValueError("cv2.imencode could not encode the PNG image")
    return data.tobytes()


class StorageWriter:
    """Writes records and orphan frames of one session in its own thread.

    ``on_result`` is called in the writer thread for each item. Without it, the results go to
    the queue ``results``. ``events``: the event log of the session (``record``,
    ``orphan_frame`` and ``error`` events); None writes no events.
    """

    def __init__(
        self,
        session_folder: Path,
        events: EventLog | None = None,
        on_result: Callable[[WriteResult], None] | None = None,
        png_compression: int = PNG_COMPRESSION,
    ) -> None:
        self.folder = Path(session_folder)
        self.events = events
        self.results: queue.SimpleQueue[WriteResult] = queue.SimpleQueue()
        self._on_result = on_result
        self._png_compression = png_compression
        self._queue: queue.SimpleQueue[Item | _Task | None] = queue.SimpleQueue()
        self._thread = threading.Thread(target=self._run, name="storage-writer", daemon=True)
        self._pending = 0
        self._idle = threading.Condition()
        self._closed = False

    def start(self) -> StorageWriter:
        self._thread.start()
        return self

    def submit(self, item: Item) -> None:
        """Queue a record or an orphan frame. Never blocks."""
        if not isinstance(item, ShotRecord | MissedRecord | OrphanFrame):
            raise TypeError(f"cannot write {type(item).__name__}")
        with self._idle:
            if self._closed:
                raise RuntimeError("the storage writer is closed")
            self._pending += 1
        self._queue.put(item)

    def submit_task(self, fn: Callable[[], object], *, name: str) -> None:
        """Run ``fn`` in the writer thread, in queue order with the records. Never blocks.

        For the small writes of the core (labels.json, session.json, events.jsonl), so that
        the core thread never writes files, and a change of a record that is still in the
        queue is done after its rename. The result is a ``WriteResult`` with the kind
        ``"task"`` (``error``: the name and the exception).
        """
        with self._idle:
            if self._closed:
                raise RuntimeError("the storage writer is closed")
            self._pending += 1
        self._queue.put(_Task(fn, name))

    @property
    def pending(self) -> int:
        """Items queued or in work."""
        with self._idle:
            return self._pending

    def wait_idle(self, timeout: float | None = None) -> bool:
        """Wait until all queued items are written. False after the timeout."""
        with self._idle:
            return self._idle.wait_for(lambda: self._pending == 0, timeout)

    def close(self, timeout: float | None = None) -> bool:
        """Write the queued items, then stop the thread. False if it did not stop in time."""
        with self._idle:
            if self._closed:
                return not self._thread.is_alive()
            self._closed = True
        self._queue.put(None)
        if self._thread.is_alive():
            self._thread.join(timeout)
        return not self._thread.is_alive()

    def __enter__(self) -> StorageWriter:
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------ thread

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            try:
                result = _run_task(item) if isinstance(item, _Task) else self.write_now(item)
            except BaseException as exc:  # never stop the thread
                log.exception("storage writer: unexpected error")
                result = WriteResult(
                    _kind(item),
                    getattr(item, "number", None),
                    False,
                    None,
                    f"{type(exc).__name__}: {exc}",
                    0.0,
                )
            self._deliver(result)
            with self._idle:
                self._pending -= 1
                self._idle.notify_all()

    def _deliver(self, result: WriteResult) -> None:
        if self._on_result is None:
            self.results.put(result)
            return
        try:
            self._on_result(result)
        except Exception:
            log.exception("storage writer: the result callback failed")

    def _event(self, method: str, *args: object) -> None:
        if self.events is None:
            return
        try:
            getattr(self.events, method)(*args)
        except (OSError, ValueError):
            log.exception("storage writer: could not write the %s event", method)

    # ------------------------------------------------------------ writing

    def write_now(self, item: Item) -> WriteResult:
        """Write one item in the calling thread. The thread uses it; tests can call it."""
        t0 = time.perf_counter()
        if isinstance(item, OrphanFrame):
            return self._write_orphan(item, t0)
        partial = names.record_path(self.folder, item.number, item.kind, partial=True)
        final = names.record_path(self.folder, item.number, item.kind)
        try:
            if final.exists():
                raise FileExistsError(f"the record {final.name} exists; it is not overwritten")
            files = self._encode(item)
            partial.mkdir(parents=True, exist_ok=True)
            for name, data in files:
                _write_file(partial / name, data)
            fsync_dir(partial)
            rename_with_retry(partial, final)
            fsync_dir(final.parent)
        except Exception as exc:
            text = f"record {item.number} ({item.kind}): {type(exc).__name__}: {exc}"
            log.error("storage writer: %s", text)
            self._event("error", EVENT_SOURCE, text)
            return WriteResult(
                item.kind,
                item.number,
                False,
                partial if partial.exists() else None,
                text,
                time.perf_counter() - t0,
                item.verdict,
            )
        self._event("record", item.number, item.kind, item.verdict)
        return WriteResult(
            item.kind, item.number, True, final, None, time.perf_counter() - t0, item.verdict
        )

    def _encode(self, record: Record) -> list[tuple[str, bytes]]:
        """All files of the record, in the order of writing; the main JSON file is last."""
        files: list[tuple[str, bytes]] = []
        if isinstance(record, ShotRecord):
            for camera in names.CAMERAS:
                cam = record.cameras.get(camera)
                for frame in cam.frames if cam else []:
                    name = frame.file_name(camera)
                    if frame.status == "ok" and frame.image is None:
                        raise ValueError(f"camera {camera} frame {frame.frame}: ok without image")
                    if name is None:
                        continue
                    if frame.image is None:
                        raise ValueError(
                            f"camera {camera} frame {frame.frame}: no image for {name}"
                        )
                    files.append(
                        (
                            name,
                            self._encode_image(
                                frame.image, frame.encoding, frame.width, frame.height
                            ),
                        )
                    )
        radar = record.radar
        if radar.file_name() is not None:
            files.append((names.RADAR_NPY, npy_bytes(check_radar(radar.samples, radar.n))))
        if isinstance(record, MissedRecord) and record.detector.file_name() is not None:
            det = record.detector
            files.append((names.DETECTOR_NPY, npy_bytes(check_detector(det.values, det.n))))
        files.append((names.LINK_TXT, link_text(record.link_lines).encode("utf-8")))
        files.append((names.LABELS_JSON, json_text(record.labels.to_json()).encode("utf-8")))
        main = names.SHOT_JSON if isinstance(record, ShotRecord) else names.MISSED_JSON
        files.append((main, json_text(record.to_json()).encode("utf-8")))
        seen = [n for n, _ in files]
        if len(seen) != len(set(seen)):
            raise ValueError(f"two files with the same name: {seen}")
        return files

    def _encode_image(
        self, image: object, encoding: str | None, width: int | None, height: int | None
    ) -> bytes:
        if encoding == names.PNG_GRAY8:
            if not isinstance(image, np.ndarray) or image.dtype != np.uint8 or image.ndim != 2:
                raise ValueError("png-gray8 needs a uint8 2-D array")
            if (width is not None and image.shape[1] != width) or (
                height is not None and image.shape[0] != height
            ):
                raise ValueError(
                    f"image is {image.shape[1]}x{image.shape[0]}, the record says {width}x{height}"
                )
            return encode_png_gray8(image, self._png_compression)
        if encoding == names.JPEG:
            if not isinstance(image, bytes | bytearray | memoryview):
                raise ValueError("jpeg needs the JPEG bytes")
            data = bytes(image)
            if not data.startswith(b"\xff\xd8"):
                raise ValueError("the JPEG data does not start with the SOI marker")
            return data
        raise ValueError(f"bad image encoding {encoding!r}")

    def _write_orphan(self, frame: OrphanFrame, t0: float) -> WriteResult:
        orphans = self.folder / names.ORPHANS_DIR
        try:
            data = self._encode_image(frame.image, frame.encoding, None, None)
            orphans.mkdir(exist_ok=True)
            name = frame.file_name()
            path = orphans / name
            n = 2
            while path.exists():  # same microsecond and camera: keep both frames
                stem, ext = name.rsplit(".", 1)
                path = orphans / f"{stem}_{n}.{ext}"
                n += 1
            tmp = path.with_name(path.name + ".tmp")
            _write_file(tmp, data)
            rename_with_retry(tmp, path)
            fsync_dir(orphans)
        except Exception as exc:
            text = f"orphan frame {frame.camera} {frame.frame_utc}: {type(exc).__name__}: {exc}"
            log.error("storage writer: %s", text)
            self._event("error", EVENT_SOURCE, text)
            return WriteResult(
                ORPHAN, None, False, None, text, time.perf_counter() - t0, camera=frame.camera
            )
        self._event("orphan_frame", frame.camera, path.name)
        return WriteResult(
            ORPHAN, None, True, path, None, time.perf_counter() - t0, camera=frame.camera
        )


def check_radar(samples: np.ndarray | None, n: int | None) -> np.ndarray:
    """The radar array as ``<i4`` with shape (n, 2); values must be 24-bit (section 5.5)."""
    if not isinstance(samples, np.ndarray):
        raise ValueError("radar samples are missing")
    if samples.ndim != 2 or samples.shape[1] != 2:
        raise ValueError(f"radar samples must have the shape (n, 2), not {samples.shape}")
    if not np.issubdtype(samples.dtype, np.integer):
        raise ValueError(f"radar samples must be integers, not {samples.dtype}")
    if n is not None and samples.shape[0] != n:
        raise ValueError(f"radar has {samples.shape[0]} rows, the record says n = {n}")
    if samples.size and (samples.min() < RADAR_MIN or samples.max() > RADAR_MAX):
        raise ValueError("radar values outside the 24-bit range")
    return np.ascontiguousarray(samples, dtype=RADAR_DTYPE)


def check_detector(values: np.ndarray | None, n: int | None) -> np.ndarray:
    """The detector values as ``<f4``, one dimension (section 8)."""
    if not isinstance(values, np.ndarray):
        raise ValueError("detector values are missing")
    if values.ndim != 1:
        raise ValueError(f"detector values must have one dimension, not {values.shape}")
    if not np.issubdtype(values.dtype, np.number):
        raise ValueError(f"detector values must be numbers, not {values.dtype}")
    if n is not None and values.shape[0] != n:
        raise ValueError(f"detector has {values.shape[0]} values, the record says n = {n}")
    return np.ascontiguousarray(values, dtype=DETECTOR_DTYPE)


def link_text(lines: list[str]) -> str:
    """link.txt: one controller line on each text line, LF line ends (section 3)."""
    for line in lines:
        if "\n" in line or "\r" in line:
            raise ValueError("a link line contains a line end")
    return "".join(line + "\n" for line in lines)


def _kind(item: Item | _Task) -> str:
    if isinstance(item, _Task):
        return TASK
    return ORPHAN if isinstance(item, OrphanFrame) else item.kind


@dataclass(frozen=True, slots=True)
class _Task:
    fn: Callable[[], object]
    name: str


def _run_task(task: _Task) -> WriteResult:
    t0 = time.perf_counter()
    try:
        task.fn()
    except Exception as exc:
        text = f"task {task.name}: {type(exc).__name__}: {exc}"
        log.error("storage writer: %s", text)
        return WriteResult(TASK, None, False, None, text, time.perf_counter() - t0)
    return WriteResult(TASK, None, True, None, None, time.perf_counter() - t0)
