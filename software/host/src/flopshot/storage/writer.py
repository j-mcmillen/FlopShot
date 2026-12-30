"""The storage writer (design sections 5 and 6; shot record format sections 3, 5, 6.4, 8).

One thread with one input queue: the one ordered I/O path of the session. It encodes and
writes; it never changes the state of the app. The queue takes:

- records (``ShotRecord``, ``MissedRecord``), calibration records (``CalibrationRecord``) and
  orphan frames (``OrphanFrame``): ``submit``;
- small writes of the core, in order with the records: ``submit_task`` (any function),
  ``submit_labels`` (labels.json of a record), ``submit_annotation_command`` (one command of
  the image label store for annotations.json, format section 5.9.9),
  ``submit_reference_command`` (one command for reference.json, section 5.10.5),
  ``submit_session_update``
  (session.json), ``submit_event`` (one events.jsonl line).

For each record:

1. The session made ``records/<number>_<kind>.partial/`` (``Session.allocate_record``). The
   writer refuses a record without that folder; it never makes the session folders.
2. Encode and write each payload file on its own, in this order: the images, ``radar.npy``,
   ``detector.npy``, ``link.txt``, then ``labels.json``, then ``shot.json`` or ``missed.json``.
   Each file is flushed and fsynced. A payload that does not agree with the record (image
   size, radar or detector ``n``, 24-bit radar values, a JPEG without the SOI marker) is
   written as it is; the JSON gives the true size and ``n``, and the writer adds an ``error``
   event and a warning in the result. A payload that cannot be encoded at all is not written;
   the JSON tells why (frame ``status`` "error", ``file`` null). Thus the other files of the
   shot are kept. A float of the JSON that is not finite is written as null.
3. fsync the folder (not possible on Windows), rename it to ``<number>_<kind>/``, fsync
   ``records/``. Windows can refuse the rename while an antivirus has a file open: the rename
   is tried again for 0.2 s (``fileio.RENAME_FIRST_BUDGET_S``). If it is still refused, the
   record goes to the "rename pending" list, and the writer continues with the next item: a
   refused rename does not delay the next shots (issue #433). The result has the state
   ``RENAME_PENDING``. The writer tries the rename again, one time and with no wait, before
   each next item, and for about 20 s at ``close`` (``fileio.RENAME_BUDGET_S``). When it has
   no work, it waits 0.1 s before the next try, then two times longer each time, at most 1 s
   (``RENAME_IDLE_FIRST_S``, ``RENAME_IDLE_RETRY_S``); a new record in the list starts these
   waits again. When the rename completes, a second result with the state
   ``WRITTEN`` follows. ``Session.open`` and ``Session.end`` complete a folder that is still
   ``.partial``.
4. Add the ``record`` event and report a ``WriteResult``.

A calibration record (format section 6.5) has the same steps in the folder
``calibrations/<number>_calibration.partial/`` (``Session.allocate_calibration``), also the
"rename pending" list. Only the payload files (the images, ``fixture.json``, ``link.txt``, then
``calibration.json``) and the event (``calibration``) are different.

A crash leaves a complete record or a ``.partial`` folder. An error is reported (result and
``error`` event); the thread continues with the next item. An existing finished record is
never overwritten.

Orphan frames go to ``orphans/`` (name rule of section 6.4) with an ``orphan_frame`` event.

Do not call ``wait_idle`` or ``close`` in the result callback: the callback runs in the writer
thread (``wait_idle`` raises ``RuntimeError`` there).
"""

from __future__ import annotations

import dataclasses
import logging
import queue
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import Future
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from flopshot.cameras.jpeg import decode_grey, rotation_of
from flopshot.storage import annotations as image_labels
from flopshot.storage import fileio, names
from flopshot.storage import reference as reference_data
from flopshot.storage.events import EVENT_TYPES, EventLog
from flopshot.storage.fileio import (
    fsync_dir,
    json_text,
    rename_with_retry,
    write_bytes_durable,
    write_json_atomic,
)
from flopshot.storage.labels import rewrite_labels
from flopshot.storage.model import (
    CalibrationRecord,
    CameraRecord,
    DetectorInfo,
    Labels,
    MissedRecord,
    OrphanFrame,
    RadarInfo,
    Record,
    ShotRecord,
)
from flopshot.storage.payload import (
    PNG_COMPRESSION,
    encode_image,
    link_text,
    npy_bytes,
    prepare_detector,
    prepare_radar,
)
from flopshot.storage.payload import encode_png_gray8 as encode_png_gray8

if TYPE_CHECKING:
    from flopshot.storage.session import Session

log = logging.getLogger(__name__)

EVENT_SOURCE = "storage"
ORPHAN = "orphan"
TASK = "task"
RENAME_IDLE_FIRST_S = 0.1
"""With records in the "rename pending" list and no work: the wait before the next try. Each next
wait is two times longer, up to ``RENAME_IDLE_RETRY_S``. A new record in the list starts again."""
RENAME_IDLE_RETRY_S = 1.0
"""The longest wait between two tries of the pending renames when there is no work."""

Item = ShotRecord | MissedRecord | CalibrationRecord | OrphanFrame


class WriteState(StrEnum):
    """The state of a ``WriteResult``."""

    WRITTEN = "written"
    """The item is complete on the disk (a record: renamed, visible to the readers)."""
    RENAME_PENDING = "rename_pending"
    """All files are written and fsynced, but the record folder is still ``.partial``
    (the rename was refused). The writer tries again; a ``WRITTEN`` result follows."""
    FAILED = "failed"
    """Not written; ``error`` tells why."""


@dataclass(frozen=True, slots=True)
class WriteResult:
    """The result of one item of the writer, for the core.

    ``kind``: "shot", "missed", "calibration", "orphan" or "task". ``number``: the number of
    the record or of the calibration record (None for an orphan and a general task). ``ok``:
    the data is safe on the disk (``WRITTEN`` or ``RENAME_PENDING``). ``path``: the finished
    folder or orphan file; the ``.partial`` folder
    if the rename is pending or the write failed (or None). ``verdict``: the checks verdict of
    a shot record. ``warnings``: the problems of a record that was written all the same.
    ``name``: the name of a task; ``value``: the return value of its function.
    """

    kind: str
    number: int | None
    ok: bool
    path: Path | None
    error: str | None
    seconds: float
    verdict: str | None = None
    camera: str | None = None
    state: WriteState | None = None
    warnings: tuple[str, ...] = ()
    name: str | None = None
    value: object = field(default=None, compare=False)

    def __post_init__(self) -> None:
        if self.state is None:
            state = WriteState.WRITTEN if self.ok else WriteState.FAILED
            object.__setattr__(self, "state", state)

    @property
    def rename_pending(self) -> bool:
        return self.state is WriteState.RENAME_PENDING


@dataclass(frozen=True, slots=True)
class _Task:
    fn: Callable[[], object]
    name: str
    internal: bool = False  # fn returns the WriteResult itself


@dataclass(frozen=True, slots=True)
class _Target:
    """The folder of a record, and what is different between the kinds of a record for the
    messages and for the event of its completion."""

    number: int
    kind: str
    verdict: str | None
    partial: Path
    final: Path
    prefix: str
    """The start of each message, for example ``record 1 (shot)``."""
    allocate: str
    """The method of the session that makes the ``.partial`` folder."""
    event: tuple[object, ...]
    """The method of ``EventLog`` and its arguments, for the event of the completion."""


@dataclass(slots=True)
class _PendingRename:
    """A complete record whose folder rename was refused."""

    target: _Target
    t0: float
    warnings: tuple[str, ...]
    labels: Labels | None = None  # a labels.json change that waits for the rename
    # The commands for annotations.json and reference.json that wait for the rename, in order.
    commands: list[_CommandTask] = field(default_factory=list)

    def result(
        self, path: Path | None, state: WriteState, *more: str, error: str | None = None
    ) -> WriteResult:
        """The next result of the record. ``more``: warnings after the ones of the record."""
        return WriteResult(
            self.target.kind,
            self.target.number,
            state is not WriteState.FAILED,
            path,
            error,
            time.perf_counter() - self.t0,
            self.target.verdict,
            state=state,
            warnings=(*self.warnings, *more),
        )


@dataclass(frozen=True, slots=True)
class _CommandTask:
    """One command for a file that a finished record can get later (annotations.json or
    reference.json), and the future of its result. ``write`` reads the file of the record
    folder, applies the command, writes the file and gives the new content."""

    file: str
    write: Callable[[Path], Any]
    future: Future[Any]

    def name(self, number: int) -> str:
        return f"{self.file} of record {number}"


def _write_file(path: Path, data: bytes) -> None:
    """Write one file durably. A separate function so that the tests can make it fail."""
    write_bytes_durable(path, data)


class StorageWriter:
    """Writes the records, orphan frames and small files of one session in its own thread.

    ``on_result`` is called in the writer thread for each result. Without it, the results go
    to the queue ``results``. ``events``: the event log of the session (``record``,
    ``orphan_frame`` and ``error`` events, and ``submit_event``); None writes no events.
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
        self._renames: dict[tuple[int, str], _PendingRename] = {}
        self._renames_lock = threading.Lock()
        self._idle_wait_s = RENAME_IDLE_FIRST_S  # the wait before the next idle try

    def start(self) -> StorageWriter:
        self._thread.start()
        return self

    # ------------------------------------------------------------ input

    def submit(self, item: Item) -> None:
        """Queue a record or an orphan frame. Never blocks."""
        if not isinstance(item, ShotRecord | MissedRecord | CalibrationRecord | OrphanFrame):
            raise TypeError(f"cannot write {type(item).__name__}")
        self._put(item)

    def submit_task(self, fn: Callable[[], object], *, name: str) -> None:
        """Run ``fn`` in the writer thread, in queue order with the records. Never blocks.

        For the small writes of the core (labels.json, session.json, events.jsonl), so that
        the core thread never writes files, and a change of a record that is still in the
        queue is done after its rename. The result is a ``WriteResult`` with the kind
        ``"task"`` (``error``: the name and the exception).
        """
        self._put(_Task(fn, name))

    def submit_labels(self, number: int, kind: str, labels: Labels) -> None:
        """Replace labels.json of record ``number`` after the items queued before.

        The record must be submitted before (or be finished on the disk). If its rename is
        pending, the change waits and is written when the rename completes (result state
        ``RENAME_PENDING`` first). A record that is not finished gives a failed result.
        """
        if kind not in names.RECORD_KINDS:
            raise ValueError(f"bad record kind {kind!r}")
        if not isinstance(labels, Labels):
            raise TypeError(f"labels must be Labels, not {type(labels).__name__}")
        self._put(
            _Task(
                lambda: self._apply_labels(number, kind, labels),
                f"labels.json of record {number}",
                internal=True,
            )
        )

    def submit_annotation_command(
        self, number: int, kind: str, command: image_labels.Command
    ) -> Future[image_labels.Annotations]:
        """Apply one command of the image label store to annotations.json of record ``number``,
        in the writer thread, after the items queued before (format section 5.9.9).

        The writer reads the file, compares the states and writes it (``write_command``). The
        future gets the new content, or the exception: ``ConflictError`` (a different program
        changed the items; nothing written), ``FormatError``, ``ValueError`` or ``OSError``.
        The ``WriteResult`` (kind "task") has the same outcome; its ``value`` is the new
        content. If the rename of the record is pending, the command waits and is applied when
        the rename completes (result state ``RENAME_PENDING`` first). The file is never written
        in a ``.partial`` folder: if the folder stays ``.partial`` at ``close``, the future gets
        a ``RuntimeError``. A closed writer raises ``RuntimeError`` here.
        """
        if kind not in names.RECORD_KINDS:
            raise ValueError(f"bad record kind {kind!r}")
        if not isinstance(command, image_labels.Command):
            raise TypeError(f"command must be a Command, not {type(command).__name__}")
        return self._submit_command(
            number,
            kind,
            names.ANNOTATIONS_JSON,
            lambda folder: image_labels.write_command(folder, command),
        )

    def submit_reference_command(
        self, number: int, kind: str, command: reference_data.Command
    ) -> Future[reference_data.Reference]:
        """Apply one command to reference.json of record ``number`` (a shot or a missed shot),
        in the writer thread, after the items queued before (format section 5.10.5).

        The rules of ``submit_annotation_command``: the writer reads the file, compares and
        writes it; the future and the ``value`` of the result get the new content, or the
        future gets the exception (``ConflictError`` of ``flopshot.storage.reference``: nothing
        written); a command waits for a pending rename; the file is never written in a
        ``.partial`` folder.
        """
        if kind not in names.RECORD_KINDS:
            raise ValueError(f"bad record kind {kind!r}")
        if not isinstance(command, reference_data.Command):
            raise TypeError(f"command must be a Command, not {type(command).__name__}")
        return self._submit_command(
            number,
            kind,
            reference_data.REFERENCE_FILE,
            lambda folder: reference_data.write_command(folder, command),
        )

    def _submit_command(
        self, number: int, kind: str, file: str, write: Callable[[Path], Any]
    ) -> Future[Any]:
        task = _CommandTask(file, write, Future())
        task.future.set_running_or_notify_cancel()
        self._put(
            _Task(lambda: self._apply_command(number, kind, task), task.name(number), internal=True)
        )
        return task.future

    def submit_session_update(self, session: Session, **changes: Any) -> None:
        """``session.update(**changes)`` (session.json) in the writer thread.

        The result ``value`` is the new ``SessionInfo``.
        """
        keys = ", ".join(sorted(changes)) or "no change"
        self.submit_task(lambda: session.update(**changes), name=f"session.json ({keys})")

    def submit_event(self, type_: str, utc: str | None = None, **fields: Any) -> None:
        """One events.jsonl line (``EventLog.append``) in the writer thread.

        Give ``utc`` (the time of the event); None uses the time of the write.
        """
        events = self.events
        if events is None:
            raise RuntimeError("this storage writer has no event log")
        if type_ not in EVENT_TYPES:
            raise ValueError(f"bad event type {type_!r}")
        self.submit_task(lambda: events.append(type_, utc, **fields), name=f"event {type_}")

    def _put(self, item: Item | _Task) -> None:
        with self._idle:
            if self._closed:
                raise RuntimeError("the storage writer is closed")
            self._pending += 1
            self._queue.put(item)  # in the lock: never after the stop marker of close()

    # ------------------------------------------------------------ state

    @property
    def pending(self) -> int:
        """Items queued or in work, and complete records with a pending rename.

        Each of them still gives a result. The writer delivers the last result of an item or
        of a record before it stops to count it: with ``pending`` 0, each result is delivered.
        The session end of the core uses this. ``wait_idle`` does not wait for the renames.
        """
        # This order: a refused record is in the list before its item stops to count.
        with self._idle:
            queued = self._pending
        with self._renames_lock:
            return queued + len(self._renames)

    @property
    def pending_renames(self) -> list[Path]:
        """The ``.partial`` folders of complete records whose rename was refused."""
        with self._renames_lock:
            return [p.target.partial for p in self._renames.values()]

    def wait_idle(self, timeout: float | None = None) -> bool:
        """Wait until all queued items are done. False after the timeout. A record in the
        "rename pending" list is a done item here (not in ``pending``).

        ``RuntimeError`` in the writer thread (the result callback): it would wait for itself.
        """
        if threading.current_thread() is self._thread:
            raise RuntimeError("wait_idle in the storage writer thread would wait for itself")
        with self._idle:
            return self._idle.wait_for(lambda: self._pending == 0, timeout)

    def close(self, timeout: float | None = None) -> bool:
        """Write the queued items, then stop the thread. False if it did not stop in time.

        At the stop the writer tries the pending renames again for up to
        ``fileio.RENAME_BUDGET_S``. A record that stays ``.partial`` is completed by
        ``Session.end`` or by the next ``Session.open``.
        """
        with self._idle:
            if self._closed:
                return not self._thread.is_alive()
            self._closed = True
            self._queue.put(None)
        if threading.current_thread() is self._thread:
            return False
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
            wait = min(self._idle_wait_s, RENAME_IDLE_RETRY_S) if self._renames else None
            try:
                item = self._queue.get(timeout=wait)
            except queue.Empty:
                self._idle_wait_s = min(2 * self._idle_wait_s, RENAME_IDLE_RETRY_S)
                self._retry_renames(0.0)
                continue
            if item is None:
                self._finish_renames()
                return
            try:
                self._retry_renames(0.0)
                self._deliver(self._process(item))
            finally:
                with self._idle:
                    self._pending -= 1
                    self._idle.notify_all()

    def _process(self, item: Item | _Task) -> WriteResult:
        try:
            if isinstance(item, _Task):
                return _run_task(item)
            return self.write_now(item)
        except BaseException as exc:  # never stop the thread
            log.exception("storage writer: unexpected error")
            return WriteResult(
                _kind(item),
                getattr(item, "number", None),
                False,
                None,
                f"{type(exc).__name__}: {exc}",
                0.0,
                name=item.name if isinstance(item, _Task) else None,
            )

    def _deliver(self, result: WriteResult) -> None:
        if self._on_result is None:
            self.results.put(result)
            return
        try:
            self._on_result(result)
        except BaseException:  # a bad callback must not stop the thread
            log.exception("storage writer: the result callback failed")

    def _event(self, method: str, *args: object, **kwargs: object) -> None:
        if self.events is None:
            return
        try:
            getattr(self.events, method)(*args, **kwargs)
        except (OSError, ValueError):
            log.exception("storage writer: could not write the %s event", method)

    def _error(self, text: str) -> None:
        log.error("storage writer: %s", text)
        self._event("error", EVENT_SOURCE, text)

    # ------------------------------------------------------------ records

    def write_now(self, item: Item) -> WriteResult:
        """Write one item in the calling thread. The thread uses it; the session generator and
        the tests call it."""
        t0 = time.perf_counter()
        if isinstance(item, OrphanFrame):
            return self._write_orphan(item, t0)
        return self._write_record(item, t0)

    def _target(self, record: Record | CalibrationRecord) -> _Target:
        number, kind, verdict = record.number, record.kind, record.verdict
        if isinstance(record, CalibrationRecord):
            return _Target(
                number,
                kind,
                verdict,
                names.calibration_path(self.folder, number, partial=True),
                names.calibration_path(self.folder, number),
                f"calibration {number}",
                "Session.allocate_calibration",
                ("calibration", number, record.status),
            )
        return _Target(
            number,
            kind,
            verdict,
            names.record_path(self.folder, number, kind, partial=True),
            names.record_path(self.folder, number, kind),
            f"record {number} ({kind})",
            "Session.allocate_record",
            ("record", number, kind, verdict),
        )

    def _write_record(self, record: Record | CalibrationRecord, t0: float) -> WriteResult:
        """The steps of the module text for a record of each kind."""
        target = self._target(record)
        prefix, partial, final = target.prefix, target.partial, target.final
        warnings: list[str] = []

        def problem(text: str) -> None:
            warnings.append(text)
            self._error(f"{prefix}: {text}")

        def result(
            path: Path | None,
            error: str | None = None,
            state: WriteState = WriteState.WRITTEN,
        ) -> WriteResult:
            return WriteResult(
                target.kind,
                target.number,
                state is not WriteState.FAILED,
                path,
                error,
                time.perf_counter() - t0,
                target.verdict,
                state=state,
                warnings=tuple(warnings),
            )

        def fail(text: str) -> WriteResult:
            text = f"{prefix}: {text}"
            self._error(text)
            return result(partial if partial.exists() else None, text, WriteState.FAILED)

        if final.exists():
            return fail(f"the record {final.name} exists; it is not overwritten")
        if not partial.is_dir():
            return fail(
                f"the folder {partial.name} was not allocated ({target.allocate}); "
                "the record is not written"
            )
        try:
            main_name, main_data = self._write_payload(record, partial, problem)
            _write_file(partial / main_name, main_data)
            fsync_dir(partial)
        except Exception as exc:
            return fail(f"{type(exc).__name__}: {exc}")
        # In the thread the next shots wait for this rename: a short time, then the "rename
        # pending" list. Without the thread (``write_now``) nothing tries that list again.
        in_thread = threading.current_thread() is self._thread
        budget_s = fileio.RENAME_FIRST_BUDGET_S if in_thread else fileio.RENAME_BUDGET_S
        try:
            rename_with_retry(partial, final, budget_s=budget_s)
        except PermissionError as exc:
            cause = _cause(exc)
            problem(f"the rename to {final.name} was refused ({cause}); the writer tries again")
            with self._renames_lock:
                self._renames[(target.number, target.kind)] = _PendingRename(
                    target, t0, tuple(warnings)
                )
            self._idle_wait_s = RENAME_IDLE_FIRST_S
            return result(partial, state=WriteState.RENAME_PENDING)
        except OSError as exc:
            return fail(f"rename: {_cause(exc)}")
        self._completed(target)
        return result(final)

    def _completed(self, target: _Target) -> None:
        """After the rename of the folder: make it durable, then add the event."""
        fsync_dir(target.final.parent)
        method, *args = target.event
        self._event(str(method), *args)

    def _write_payload(
        self, record: Record | CalibrationRecord, partial: Path, problem: Callable[[str], None]
    ) -> tuple[str, bytes]:
        """Write the payload files and labels.json; return the main JSON file to write.

        The JSON comes from a copy of the record that tells the truth about the files that
        were written (the record of the core does not change). An OSError stops the record.
        """
        if isinstance(record, CalibrationRecord):
            record = dataclasses.replace(
                record, cameras=self._write_cameras(record.cameras, partial, problem)
            )
            if record.fixture_data:
                fixture = _json_bytes(dict(record.fixture_data), names.FIXTURE_JSON, problem)
                _write_file(partial / names.FIXTURE_JSON, fixture)
            self._write_link(record.link_lines, partial, problem)
            main = names.CALIBRATION_JSON
            return main, _json_bytes(record.to_json(), main, problem)

        if isinstance(record, ShotRecord):
            record = dataclasses.replace(
                record, cameras=self._write_cameras(record.cameras, partial, problem)
            )
        radar = self._write_radar(record.radar, partial, problem)
        if isinstance(record, MissedRecord):
            detector = self._write_detector(record.detector, partial, problem)
            record = dataclasses.replace(record, radar=radar, detector=detector)
        else:
            record = dataclasses.replace(record, radar=radar)
        self._write_link(record.link_lines, partial, problem)

        labels = _json_bytes(record.labels.to_json(), names.LABELS_JSON, problem)
        _write_file(partial / names.LABELS_JSON, labels)

        main = names.SHOT_JSON if isinstance(record, ShotRecord) else names.MISSED_JSON
        return main, _json_bytes(record.to_json(), main, problem)

    def _write_link(
        self, link_lines: Iterable[str], partial: Path, problem: Callable[[str], None]
    ) -> None:
        lines = [str(line) for line in link_lines]
        if any("\n" in line or "\r" in line for line in lines):
            problem("a link line contains a line end; it is written as more lines")
        text = link_text(lines)
        try:
            data = text.encode("utf-8")
        except UnicodeEncodeError as exc:
            problem(f"link.txt: {exc}; the bad characters are written as escapes")
            data = text.encode("utf-8", errors="backslashreplace")
        _write_file(partial / names.LINK_TXT, data)

    def _write_cameras(
        self,
        cameras: Mapping[str, CameraRecord | None],
        partial: Path,
        problem: Callable[[str], None],
    ) -> dict[str, CameraRecord | None]:
        written: set[str] = set()
        out = dict(cameras)
        for camera in names.CAMERAS:
            cam = cameras.get(camera)
            if cam is not None:
                out[camera] = self._write_camera(camera, cam, partial, written, problem)
        return out

    def _write_camera(
        self,
        camera: str,
        cam: CameraRecord,
        partial: Path,
        written: set[str],
        problem: Callable[[str], None],
    ) -> CameraRecord:
        frames = list(cam.frames)
        first_error: str | None = None
        for i, frame in enumerate(cam.frames):
            where = f"camera {camera} frame {frame.frame}"
            try:
                name = frame.file_name(camera)
            except ValueError as exc:
                name, error = None, f"{where}: {exc}"
            else:
                error = None
                if name is None:
                    if frame.status == "ok":
                        error = f"{where}: status ok but no image"
                elif name in written:
                    error = f"{where}: a second file with the name {name}"
                else:
                    try:
                        data, size, soft = encode_image(
                            frame.image,
                            frame.encoding,
                            frame.width,
                            frame.height,
                            self._png_compression,
                        )
                    except ValueError as exc:
                        error = f"{where}: {exc}"
                    else:
                        _write_file(partial / name, data)
                        written.add(name)
                        for text in soft:
                            problem(f"{where}: {text}")
                        if size is not None:
                            frames[i] = dataclasses.replace(frame, width=size[0], height=size[1])
                        continue
            if error is None:
                continue
            problem(f"{error}; no image file")
            first_error = first_error or error
            frames[i] = dataclasses.replace(
                frame,
                status="error",
                error=f"storage: {error}",
                image=None,
                file=None,
                file_rotation=0,
            )
        if first_error is None:
            return dataclasses.replace(cam, frames=frames)
        return dataclasses.replace(
            cam,
            frames=frames,
            status="error" if cam.status == "ok" else cam.status,
            error=cam.error or f"storage: {first_error}",
        )

    def _write_radar(
        self, radar: RadarInfo, partial: Path, problem: Callable[[str], None]
    ) -> RadarInfo:
        if radar.file_name() is None:
            return radar
        try:
            array, soft = prepare_radar(radar.samples, radar.n)
        except ValueError as exc:
            problem(f"radar: {exc}; no {names.RADAR_NPY}")
            return dataclasses.replace(radar, samples=None, file=None)
        _write_file(partial / names.RADAR_NPY, npy_bytes(array))
        for text in soft:
            problem(f"radar: {text}")
        return dataclasses.replace(radar, n=array.shape[0], file=names.RADAR_NPY)

    def _write_detector(
        self, det: DetectorInfo, partial: Path, problem: Callable[[str], None]
    ) -> DetectorInfo:
        if det.file_name() is None:
            return det
        try:
            array, soft = prepare_detector(det.values, det.n)
        except ValueError as exc:
            problem(f"detector: {exc}; no {names.DETECTOR_NPY}")
            return dataclasses.replace(det, values=None, file=None)
        _write_file(partial / names.DETECTOR_NPY, npy_bytes(array))
        for text in soft:
            problem(f"detector: {text}")
        return dataclasses.replace(det, n=array.shape[0], file=names.DETECTOR_NPY)

    # ------------------------------------------------------------ orphans

    def _upright_orphan(self, frame: OrphanFrame) -> OrphanFrame:
        """No JSON file tells the turn of an orphan frame: a picture with a turn that is not done
        yet is turned and becomes a grey PNG file."""
        if rotation_of(frame.image) == 0:
            return frame
        grey = decode_grey(frame.image)
        if grey is None:
            raise ValueError("the JPEG data cannot be decoded, thus the picture cannot be turned")
        return dataclasses.replace(frame, encoding=names.PNG_GRAY8, image=grey)

    def _write_orphan(self, frame: OrphanFrame, t0: float) -> WriteResult:
        orphans = self.folder / names.ORPHANS_DIR
        warnings: list[str] = []
        try:
            frame = self._upright_orphan(frame)
            data, _, soft = encode_image(
                frame.image, frame.encoding, None, None, self._png_compression
            )
            orphans.mkdir(exist_ok=True)  # not the parents: never make a session folder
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
            self._error(text)
            return WriteResult(
                ORPHAN, None, False, None, text, time.perf_counter() - t0, camera=frame.camera
            )
        for text in soft:
            warnings.append(text)
            self._error(f"orphan frame {path.name}: {text}")
        self._event("orphan_frame", frame.camera, path.name)
        return WriteResult(
            ORPHAN,
            None,
            True,
            path,
            None,
            time.perf_counter() - t0,
            camera=frame.camera,
            warnings=tuple(warnings),
        )

    # ------------------------------------------------------------ labels and renames

    def _apply_labels(self, number: int, kind: str, labels: Labels) -> WriteResult:
        t0 = time.perf_counter()
        name = f"labels.json of record {number}"
        with self._renames_lock:
            pending = self._renames.get((number, kind))
            if pending is not None:
                pending.labels = labels
        if pending is not None:
            return WriteResult(
                TASK,
                number,
                True,
                pending.target.partial,
                None,
                time.perf_counter() - t0,
                state=WriteState.RENAME_PENDING,
                warnings=("the record is still .partial; labels.json is written after the rename",),
                name=name,
            )
        final = names.record_path(self.folder, number, kind)
        try:
            if not final.is_dir():
                raise FileNotFoundError(f"the record {final.name} is not finished")
            rewrite_labels(final, labels)
        except Exception as exc:
            text = f"task {name}: {type(exc).__name__}: {exc}"
            log.error("storage writer: %s", text)
            return WriteResult(TASK, number, False, None, text, time.perf_counter() - t0, name=name)
        return WriteResult(TASK, number, True, final, None, time.perf_counter() - t0, name=name)

    def _apply_command(self, number: int, kind: str, task: _CommandTask) -> WriteResult:
        t0 = time.perf_counter()
        with self._renames_lock:
            pending = self._renames.get((number, kind))
            if pending is not None:
                pending.commands.append(task)
        if pending is not None:
            return WriteResult(
                TASK,
                number,
                True,
                pending.target.partial,
                None,
                time.perf_counter() - t0,
                state=WriteState.RENAME_PENDING,
                warnings=(
                    f"the record is still .partial; {task.file} is written after the rename",
                ),
                name=task.name(number),
            )
        return self._write_command(names.record_path(self.folder, number, kind), number, task)

    def _write_command(self, final: Path, number: int, task: _CommandTask) -> WriteResult:
        """Apply one command to a finished record. Sets the future; never raises."""
        t0 = time.perf_counter()
        name = task.name(number)
        try:
            new = task.write(final)
        except Exception as exc:
            task.future.set_exception(exc)
            text = f"task {name}: {type(exc).__name__}: {exc}"
            log.warning("storage writer: %s", text)
            return WriteResult(TASK, number, False, None, text, time.perf_counter() - t0, name=name)
        task.future.set_result(new)
        return WriteResult(
            TASK, number, True, final, None, time.perf_counter() - t0, name=name, value=new
        )

    def _fail_commands(self, p: _PendingRename, why: str) -> None:
        """The record stays ``.partial``: its waiting commands are not written (format sections
        5.9.9 and 5.10.5)."""
        for task in p.commands:
            name = task.name(p.target.number)
            text = f"task {name}: {why}; the change was not written"
            task.future.set_exception(RuntimeError(text))
            self._deliver(WriteResult(TASK, p.target.number, False, None, text, 0.0, name=name))
        p.commands.clear()

    def _retry_renames(self, budget_s: float) -> None:
        """Try each pending rename again (``budget_s`` 0: one try each)."""
        with self._renames_lock:
            todo = list(self._renames.values())
        for pending in todo:
            try:
                self._retry_one(pending, budget_s)
            except BaseException:  # never stop the thread
                log.exception("storage writer: error in a pending rename")

    def _retry_one(self, p: _PendingRename, budget_s: float) -> None:
        """Try one pending rename. If it ends, deliver the results, then remove the record from
        the list (``pending`` counts it until its last result is delivered)."""
        target = p.target
        partial, final = target.partial, target.final
        done_by_session = not partial.exists() and final.is_dir()
        try:
            if not done_by_session:
                rename_with_retry(partial, final, budget_s=budget_s)
        except PermissionError:
            return
        except OSError as exc:
            try:
                text = f"{target.prefix}: rename: {_cause(exc)}; the folder stays .partial"
                self._error(text)
                self._fail_commands(p, "the folder stays .partial")
                self._deliver(
                    p.result(partial if partial.exists() else None, WriteState.FAILED, error=text)
                )
            finally:
                self._drop_rename(p)
            return
        try:
            if done_by_session:  # Session.complete_partial_records wrote the event
                fsync_dir(final.parent)
            else:
                self._completed(target)
            if p.labels is not None:
                self._deliver(self._labels_after_rename(p))
            for task in p.commands:
                self._deliver(self._write_command(final, target.number, task))
            p.commands.clear()
            self._deliver(p.result(final, WriteState.WRITTEN))
        finally:  # also after an error: a rename that is done is not tried again
            self._drop_rename(p)

    def _labels_after_rename(self, p: _PendingRename) -> WriteResult:
        t0 = time.perf_counter()
        number, final = p.target.number, p.target.final
        name = f"labels.json of record {number}"
        assert p.labels is not None
        try:
            rewrite_labels(final, p.labels)
        except Exception as exc:
            text = f"task {name}: {type(exc).__name__}: {exc}"
            self._error(text)
            return WriteResult(
                TASK, number, False, final, text, time.perf_counter() - t0, name=name
            )
        return WriteResult(TASK, number, True, final, None, time.perf_counter() - t0, name=name)

    def _drop_rename(self, p: _PendingRename) -> None:
        with self._renames_lock:
            self._renames.pop((p.target.number, p.target.kind), None)

    def _finish_renames(self) -> None:
        """At close: try the pending renames for up to ``RENAME_BUDGET_S`` in all."""
        wait, waited = fileio.RENAME_FIRST_WAIT_S, 0.0
        while True:
            self._retry_renames(0.0)
            if not self._renames or waited >= fileio.RENAME_BUDGET_S:
                break
            step = min(wait, fileio.RENAME_MAX_WAIT_S, fileio.RENAME_BUDGET_S - waited)
            time.sleep(step)
            waited += step
            wait *= 2
        with self._renames_lock:
            left = list(self._renames.values())
        for p in left:
            prefix, partial = p.target.prefix, p.target.partial
            if p.labels is not None:  # the writer owns the .partial folder: keep the change
                try:
                    write_json_atomic(partial / names.LABELS_JSON, p.labels.to_json())
                except Exception as exc:
                    self._error(f"{prefix}: labels.json not written: {type(exc).__name__}: {exc}")
            text = (
                f"{prefix}: the folder stays {partial.name}; Session.end or the next "
                "Session.open completes it"
            )
            self._error(text)
            self._fail_commands(p, f"the folder stays {partial.name}")
            self._deliver(p.result(partial, WriteState.RENAME_PENDING, text))
            self._drop_rename(p)


def _json_bytes(obj: object, name: str, problem: Callable[[str], None]) -> bytes:
    """The JSON file; if a value cannot be written as JSON, its text is written (a warning)."""
    try:
        return json_text(obj).encode("utf-8")
    except (TypeError, ValueError) as exc:
        problem(f"{name}: {exc}; such values are written as text")
        return json_text(obj, lenient=True).encode("utf-8", errors="backslashreplace")


def _cause(exc: OSError) -> str:
    """The type and the text of an error of a rename, without the two paths that ``str(exc)``
    has: the message names the record folder, and a full path can show a user folder."""
    if exc.strerror is None:
        return f"{type(exc).__name__}: {exc}"
    winerror = getattr(exc, "winerror", None)  # only on Windows
    code = f"Errno {exc.errno}" if winerror is None else f"WinError {winerror}"
    return f"{type(exc).__name__}: [{code}] {exc.strerror}"


def _run_task(task: _Task) -> WriteResult:
    t0 = time.perf_counter()
    try:
        value = task.fn()
    except Exception as exc:
        text = f"task {task.name}: {type(exc).__name__}: {exc}"
        log.error("storage writer: %s", text)
        return WriteResult(TASK, None, False, None, text, time.perf_counter() - t0, name=task.name)
    if task.internal and isinstance(value, WriteResult):
        return value
    return WriteResult(
        TASK, None, True, None, None, time.perf_counter() - t0, name=task.name, value=value
    )


def _kind(item: Item | _Task) -> str:
    if isinstance(item, _Task):
        return TASK
    return ORPHAN if isinstance(item, OrphanFrame) else item.kind
