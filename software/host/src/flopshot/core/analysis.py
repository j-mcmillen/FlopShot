"""The live analysis of the capture app (task V5-T1, issue #90; capture app design section 16).

The analysis gets each shot record that the storage writer finished on the disk, and adds the
file ``analysis.json`` with the origin ``"live"`` to the record folder (shot record format,
sections 12.1 to 12.3). It does not change the raw files of the record.

The flow of one shot record:

1. The core gets the ``WriteResult`` ``WRITTEN`` of a shot record (core thread) and calls
   ``LiveAnalysis.submit``. ``submit`` only puts the job in the queue. It never waits.
2. The analysis thread reads the record from the disk (``flopshot.storage.reader``), does the
   analysis (``flopshot.analysis.pipeline``) and makes the JSON object of the result
   (``flopshot.analysis.result``). An analysis that stops with an exception, or a record that
   cannot be read, gives a ``"failed"`` result with the reason (section 12.1), as the replay
   tool ``flopshot-analyse`` does.
3. The analysis thread gives the write to the storage writer (``submit_task``). The writer
   writes the file (``flopshot.storage.results.write_analysis_file``: temporary file, then a
   name operation that does not replace a file). Thus the storage writer of the app, which has
   the session lock, is the only writer of the session folder (``storage/results.py``).
4. The writer gives the ``WriteResult`` of the task to the core. Its ``value`` is a
   ``LiveWrite``. Only after this the core gives the result to the user interface (the event
   ``AnalysisWritten``) and to the outputs (``OpenGolfSimBridge.on_analysis_written``): the
   owner decision "an output gets a result only when its ``analysis.json`` is on the disk".

Rules (owner decisions of 11 December 2026):

- **Calibration.** A session with the synthetic mark (a played session) uses the synthetic
  calibration, as ``flopshot-analyse --calibration auto``. Each other session uses the
  nominal calibration: the live analysis does not use the camera calibration and the session
  calibration of Vision 3 yet (``flopshot-analyse`` does, after the capture). The nominal
  calibration is no camera calibration and no session calibration: the default lens (the
  measured lens of one unit, not of this unit) and one camera (vision design section 11.4).
  Then the values are "estimated" and ``calibration_id`` is ``null``. The app tells this one
  time for each session (a message).
- **Each shot gets an analysis, in sequence.** The jobs wait in a queue. The capture never
  waits for the analysis. When ``warn_at`` or more jobs wait, the core gives a warning (one
  time until the queue is short again). The queue has a limit (``max_queue``): a job above the
  limit is refused with a message, and the record keeps no live result (the replay tool can do
  it later). The limit is a guard of the memory and of the time at the session end.
- **The session end.** The core handles the last results itself until the writer is idle and
  no job waits, with a time limit (``Core._finish_live_analysis``). Then ``close`` refuses new
  jobs and drops the jobs that did not start. The job in work can still end: if the writer is
  open then, its file is written; after the writer closed, the writer refuses the task and no
  file is written.
- **An error outside the analysis** (the detector cannot be made, the writer refuses the task)
  gives ``LiveFailed`` to the core: the core tells it and gives the record to the outputs.

The warm-up of the spin step (issue #306). The spin step of a marked ball needs data that is
the same for each shot (the mark fields of the pattern and the grid of the search, approximately
0.7 s on the development PC; ``flopshot.analysis.spin.warm_up``). The core gives the ball type
of the session to ``ball_type`` at the start of the session and at each change. When it is a
marked ball type (``MARKED_BALL_TYPES``) for the first time in the session, ``ball_type``
starts the warm-up in its own thread (``core-spin-warm-up``), and returns at once. Thus:

- a session with a plain ball does not make the data of the spin step and does not run the
  warm-up (the module of the spin step is loaded with the pipeline, but that costs no data);
- the warm-up does not wait in the queue of the analysis thread: a shot in the queue does not
  wait for it;
- a marked shot that comes during the warm-up waits for the end of the warm-up in the spin step
  (the lock of ``spin.warm_up``) and does not make the same data a second time. Its time is then
  at most the time without the warm-up.

The data stays in the process: a later session of the same process does not make it again.

This module does not import Qt.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flopshot.storage.events import utc_now
from flopshot.storage.model import MARKED_BALL_TYPES, AppInfo
from flopshot.storage.reader import SessionData, list_records, read_session_info, read_shot
from flopshot.storage.results import ORIGIN_LIVE, write_analysis_file

log = logging.getLogger(__name__)

#: The core gives a warning when this number of jobs (or more) wait (owner decision: a warning
#: when the queue is long).
LIVE_QUEUE_WARN = 5

#: The largest number of jobs that wait. A job above it is refused (no live result).
LIVE_QUEUE_LIMIT = 50

#: The longest wait of ``close`` at the session end (seconds).
LIVE_CLOSE_WAIT_S = 10.0

#: The start of the name of the writer task (the core finds its results by the name).
TASK_PREFIX = "analysis.json of record "

#: The calibration choices (the same names as ``flopshot-analyse --calibration``).
CALIBRATION_AUTO = "auto"
CALIBRATION_NONE = "none"
#: The real calibration also for a session with the synthetic mark (the tests; issue #411).
CALIBRATION_REAL = "real"

#: The values of ``LiveCalibration.mode`` (issue #411).
MODE_SYNTHETIC = "synthetic"  # the synthetic calibration of a played session
MODE_FULL = "full"  # a camera calibration and a session calibration apply
MODE_NO_SESSION = "no_session"  # a camera calibration applies, no session calibration
MODE_NOMINAL = "nominal"  # no camera calibration: the default lens and one camera

#: The values of ``LiveCalibration.reason_code``. Empty for the modes "full" and "synthetic".
REASON_NO_CAMERA_CALIBRATION = "no_camera_calibration"  # the session names none
REASON_CAMERA_CALIBRATION_MISSING = "camera_calibration_missing"  # its file is not in the store
REASON_CAMERA_CALIBRATION_FILE = "camera_calibration_file"  # ``CalibrationFileError``
REASON_CAMERA_CALIBRATION_MISMATCH = "camera_calibration_mismatch"  # ``CalibrationMismatch``
REASON_CALIBRATION_OFF = "calibration_off"  # ``calibration="none"``
REASON_NO_SESSION_CALIBRATION = "no_session_calibration"  # none before the record
REASON_SESSION_CALIBRATION_FAILED = "session_calibration_failed"  # the newest has "fail"
REASON_SESSION_CALIBRATION_OTHER = "session_calibration_other_camera"  # another calibration_id

#: The text of the message for a session that uses the nominal calibration.
NOMINAL_TEXT = (
    "Live analysis: no camera calibration. The analysis uses the nominal calibration with the "
    "lens values of one measured unit, not of this unit: the shot data is estimated "
    "(calibration_id is null in analysis.json)."
)

Put = Callable[[object], None]
SubmitWrite = Callable[..., None]


def task_name(number: int) -> str:
    """The name of the writer task that writes the live result of record ``number``."""
    return f"{TASK_PREFIX}{number}"


def task_number(name: str | None) -> int | None:
    """The record number of a live analysis task name, else None."""
    if not name or not name.startswith(TASK_PREFIX):
        return None
    text = name[len(TASK_PREFIX) :]
    return int(text) if text.isdigit() else None


@dataclass(frozen=True, slots=True)
class LiveSummary:
    """The main values of a live result, for the user interface and the messages.

    ``result``: ``"ok"``, ``"partial"`` or ``"failed"``. ``shot``: the ``shot`` object of the
    file (each key: ``value``, ``status``, ``method``). ``error``: the reason of a failed
    result. ``duration_ms``: the time of the calculation. ``calibration_id``: ``None`` for the
    nominal calibration. ``cameras_used``: the ``cameras_used`` of the file, or None.
    """

    result: str
    shot: Mapping[str, Any]
    error: str | None
    duration_ms: int | None
    calibration_id: str | None
    cameras_used: tuple[str, ...] | None = None

    def text(self) -> str:
        """One line for the user: the result word, then each value with its status."""
        if self.result == "failed":
            return f"failed: {self.error or 'no reason'}"
        parts = []
        for key, label, unit, digits in _TEXT_KEYS:
            obj = self.shot.get(key)
            if not isinstance(obj, Mapping):
                continue
            value, status = obj.get("value"), obj.get("status")
            if status == "none" or not isinstance(value, (int, float)):
                continue
            mark = "" if status == "measured" else f" ({status})"
            parts.append(f"{label} {value:.{digits}f}{unit}{mark}")
        values = ", ".join(parts) if parts else "no values"
        return f"{self.result}: {values}"


_TEXT_KEYS = (
    ("ball_speed_mps", "ball", " m/s", 1),
    ("vla_deg", "VLA", " deg", 1),
    ("hla_deg", "HLA", " deg", 1),
    ("club_speed_mps", "club", " m/s", 1),
    ("spin_rate_rpm", "spin", " rpm", 0),
    ("spin_axis_deg", "axis", " deg", 1),
)


@dataclass(frozen=True, slots=True)
class LiveCalibration:
    """The calibration that the live analysis used for one shot record, or that it expects
    for the next one (issue #411).

    ``mode``: ``MODE_SYNTHETIC``, ``MODE_FULL``, ``MODE_NO_SESSION`` or ``MODE_NOMINAL``.
    ``reason_code``: one of the ``REASON_`` values, empty for "full" and "synthetic".
    ``text``: one or two sentences for the user that tell the reason and the effect on the
    shot data, empty for "full" and "synthetic". ``calibration_id``,
    ``session_calibration_id``: the identifiers that apply (None: none applies).
    """

    mode: str
    reason_code: str = ""
    text: str = ""
    calibration_id: str | None = None
    session_calibration_id: str | None = None


@dataclass(frozen=True, slots=True)
class LiveCalibrationState:
    """The answer of the analysis thread to ``LiveAnalysis.check_calibration`` (through
    ``put``): the calibration that the next shot record gets, as far as the files of the
    session and of the store tell it without a record (the rotation and the image size of the
    frames are not known then)."""

    calibration: LiveCalibration


@dataclass(frozen=True, slots=True)
class LiveWrite:
    """The value of the writer task of a live result (``WriteResult.value``).
    ``calibration``: the calibration that the analysis used for the record; None for a record
    without an analysis (a record that cannot be read)."""

    number: int
    record_dir: Path
    run: int
    path: Path
    summary: LiveSummary
    calibration: LiveCalibration | None = None


@dataclass(frozen=True, slots=True)
class LiveMessage:
    """A message of the analysis thread for the core (the core gives it to the user)."""

    level: str
    text: str


@dataclass(frozen=True, slots=True)
class LiveFailed:
    """The analysis thread could not give a result to the writer for record ``number`` (an
    error outside the analysis itself). The core tells it and gives the record to the outputs,
    which tell that it has no live result."""

    number: int
    text: str


@dataclass(frozen=True, slots=True)
class _Job:
    number: int
    record_dir: Path


_STOP = object()


def summary_of(obj: Mapping[str, Any]) -> LiveSummary:
    """The ``LiveSummary`` of a result object (``to_json`` or ``failed_json``)."""
    times = obj.get("times")
    duration = times.get("duration_ms") if isinstance(times, Mapping) else None
    shot = obj.get("shot")
    used = obj.get("cameras_used")
    return LiveSummary(
        result=str(obj.get("result")),
        shot=dict(shot) if isinstance(shot, Mapping) else {},
        error=obj.get("error") if isinstance(obj.get("error"), str) else None,
        duration_ms=duration if isinstance(duration, int) else None,
        calibration_id=(
            str(obj["calibration_id"]) if obj.get("calibration_id") is not None else None
        ),
        cameras_used=tuple(str(c) for c in used) if isinstance(used, (list, tuple)) else None,
    )


class LiveAnalysis:
    """The analysis thread of one session (see the module text).

    ``session_folder``: the folder of the session. ``app``: the ``app`` of the result files.
    ``session_id``: the identifier of the session (for a failed result of a record that cannot
    be read).
    ``submit_write(fn, name=...)``: the ``submit_task`` of the storage writer. ``put``: gives a
    ``LiveMessage`` to the core (any thread). ``detector_factory``: makes the detector (the
    tests can give a fake); default ``flopshot.analysis.detect.ClassicDetector``.
    ``calibration``: ``"auto"`` (default) or ``"none"``. ``analyse``: replaces the analysis of
    one record (the tests); it gets ``(session, record_dir, record)`` and gives the JSON object
    builder ``build(run) -> dict``. ``warm_up``: replaces the warm-up of the spin step (the
    tests); default ``flopshot.analysis.spin.warm_up``.
    """

    def __init__(
        self,
        session_folder: Path,
        *,
        app: AppInfo,
        session_id: str = "",
        submit_write: SubmitWrite,
        put: Put,
        detector_factory: Callable[[], Any] | None = None,
        calibration: str = CALIBRATION_AUTO,
        max_queue: int = LIVE_QUEUE_LIMIT,
        warn_at: int = LIVE_QUEUE_WARN,
        analyse: Callable[[SessionData, Path, Any], Callable[[int], dict[str, Any]]] | None = None,
        warm_up: Callable[[], object] | None = None,
    ) -> None:
        if calibration not in (CALIBRATION_AUTO, CALIBRATION_NONE):
            raise ValueError(f"unknown calibration {calibration!r}: give auto or none")
        if max_queue < 1 or warn_at < 1:
            raise ValueError("max_queue and warn_at must be 1 or more")
        self.session_folder = Path(session_folder)
        self._app = app
        self._session_id = session_id
        self._submit_write = submit_write
        self._put = put
        self._detector_factory = detector_factory
        self._calibration_name = calibration
        self.max_queue = max_queue
        self.warn_at = warn_at
        self._analyse = analyse
        self._queue: queue.Queue[object] = queue.Queue()
        self._lock = threading.Lock()
        #: Jobs in the queue or in work.
        self._waiting = 0
        self._closed = False
        self._warned = False
        self._nominal_told = False
        self._thread = threading.Thread(target=self._run, name="core-live-analysis", daemon=True)
        self._started = False
        # Made in the analysis thread (the first job): the detector, the versions, the
        # calibration choice. The import of the analysis packages takes time: not in the core.
        self._detector: Any = None
        self._versions: dict[str, str] | None = None
        self._provider: Any = None
        self._provider_made = False
        self._warm_up = warm_up
        #: The thread of the warm-up of the spin step (``ball_type``), or None.
        self.warm_up_thread: threading.Thread | None = None
        #: The seconds of the warm-up thread (the load of the spin step and its data; less
        #: when the process had them), else None.
        self.warm_up_s: float | None = None

    # ------------------------------------------------------------------ core thread

    def ball_type(self, ball: str | None) -> bool:
        """The ball type of the session is ``ball`` (the start of the session, or a change).
        For a marked ball type, the first time in the session: start the warm-up of the spin
        step in its own thread (module text). Never waits. Returns True when this call started
        the warm-up."""
        if ball not in MARKED_BALL_TYPES or self.warm_up_thread is not None:
            return False
        with self._lock:
            if self._closed:
                return False
        self.warm_up_thread = threading.Thread(
            target=self._warm, name="core-spin-warm-up", daemon=True
        )
        self.warm_up_thread.start()
        return True

    def _warm(self) -> None:
        t0 = time.perf_counter()
        try:
            if self._warm_up is not None:
                self._warm_up()
            else:
                from flopshot.analysis.spin import warm_up

                warm_up()
        except Exception:  # the spin step makes the data at the first marked shot
            log.exception("live analysis: the warm-up of the spin step failed")
            return
        self.warm_up_s = time.perf_counter() - t0

    def start(self) -> None:
        if not self._started:
            self._started = True
            self._thread.start()

    @property
    def waiting(self) -> int:
        """Jobs in the queue or in work."""
        with self._lock:
            return self._waiting

    def submit(self, number: int, record_dir: Path) -> tuple[bool, str | None]:
        """Put the analysis of record ``number`` (its finished folder) in the queue. Never
        waits. Returns ``(accepted, text)``: ``text`` is a warning for the user (a long queue,
        or the refusal of a job above the limit), else None."""
        with self._lock:
            if self._closed:
                return False, f"record {number}: no live analysis (the session ends)"
            if self._waiting >= self.max_queue:
                return False, (
                    f"record {number}: no live analysis: {self._waiting} shot records wait for "
                    f"the analysis (limit {self.max_queue}). Use flopshot-analyse on the session "
                    "later."
                )
            self._waiting += 1
            waiting = self._waiting
            text = None
            if waiting >= self.warn_at and not self._warned:
                self._warned = True
                text = (
                    f"the live analysis is slower than the shots: {waiting} shot records wait. "
                    "Each shot record gets its analysis in sequence."
                )
        self.start()
        self._queue.put(_Job(number, Path(record_dir)))
        return True, text

    def close(self, timeout: float = LIVE_CLOSE_WAIT_S) -> int:
        """Refuse new jobs, then wait at most ``timeout`` seconds for the jobs in the queue.
        Returns the number of jobs that did not end (they give no file: see the module text).
        """
        with self._lock:
            self._closed = True
        self._queue.put(_STOP)
        if not self._started:
            return 0
        self._thread.join(max(0.0, timeout))
        if self._thread.is_alive():
            # Drop the jobs that did not start; the stop marker goes back, so that the thread
            # ends after the job in work. That job can still end: it is counted as not done
            # (the writer closes after this, so its result gives no file).
            dropped = 0
            while True:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if isinstance(item, _Job):
                    dropped += 1
            self._queue.put(_STOP)
            with self._lock:
                self._waiting -= dropped
                return dropped + self._waiting
        return 0

    # ------------------------------------------------------------------ analysis thread

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is _STOP:
                return
            assert isinstance(item, _Job)
            try:
                self._one(item)
            except Exception as exc:  # never stop the thread
                log.exception("live analysis: record %s", item.number)
                self._put(LiveFailed(item.number, f"{type(exc).__name__}: {exc}"))
            finally:
                with self._lock:
                    self._waiting -= 1
                    if self._waiting < self.warn_at:
                        self._warned = False

    def _prepare(self) -> None:
        if self._versions is not None:
            return
        from flopshot.analysis.result import current_versions

        if self._detector_factory is not None:
            self._detector = self._detector_factory()
        else:
            from flopshot.analysis.detect import ClassicDetector

            self._detector = ClassicDetector()
        self._versions = current_versions(self._detector)

    def _session(self) -> SessionData:
        """The session as the analysis needs it: ``session.json`` (the tee zones, the
        synthetic mark) and the finished records (the synthetic calibration reads the first
        record). Read again for each job: ``session.json`` changes during the session."""
        folder = self.session_folder
        return SessionData(
            folder=folder,
            info=read_session_info(folder),
            events=[],
            records=list_records(folder),
        )

    def _calibration(self, session: SessionData) -> Any:
        """The calibration provider (None: nominal). Decided one time for the session."""
        if self._provider_made:
            return self._provider
        self._provider_made = True
        if self._calibration_name == CALIBRATION_AUTO and session.info.synthetic is not None:
            from flopshot.synth.calibration import SyntheticCalibrationProvider

            self._provider = SyntheticCalibrationProvider()
        else:
            self._provider = None
        if self._provider is None and not self._nominal_told:
            self._nominal_told = True
            self._put(LiveMessage("info", NOMINAL_TEXT))
        return self._provider

    def _one(self, job: _Job) -> None:
        self._prepare()
        assert self._versions is not None
        versions = self._versions
        record_dir = job.record_dir
        build: Callable[[int], dict[str, Any]]
        session: SessionData | None = None
        record: Any = None
        error = ""
        try:
            session = self._session()
        except Exception as exc:
            error = f"session.json cannot be read: {type(exc).__name__}: {exc}"
        if not error:
            try:
                record = read_shot(record_dir)
            except Exception as exc:
                error = f"The record cannot be read: {type(exc).__name__}: {exc}"
        if error:
            build = self._failed(job.number, error, versions, None, None)
        elif self._analyse is not None:
            build = self._analyse(session, record_dir, record)  # type: ignore[arg-type]
        else:
            assert session is not None
            build = self._analysis(session, record_dir, record, versions)
        self._write(job, build)

    def _analysis(
        self, session: SessionData, record_dir: Path, record: Any, versions: dict[str, str]
    ) -> Callable[[int], dict[str, Any]]:
        from flopshot.analysis.pipeline import analyse_record, record_input
        from flopshot.analysis.result import to_json

        start = time.perf_counter()
        try:
            provider = self._calibration(session)
            inp = record_input(session, record_dir, record, provider)
            result = analyse_record(inp, self._detector)
        except Exception as exc:  # section 12.1: a failed result with the reason
            log.debug("live analysis of record %s stopped", record.number, exc_info=True)
            duration_ms = round((time.perf_counter() - start) * 1000)
            return self._failed(
                record.number,
                f"The analysis stopped with an error: {type(exc).__name__}: {exc}",
                versions,
                record.session_id,
                duration_ms,
            )
        duration_ms = round((time.perf_counter() - start) * 1000)
        when = utc_now()
        app = self._app

        def build(run: int) -> dict[str, Any]:
            return to_json(
                result,
                run,
                ORIGIN_LIVE,
                record_number=record.number,
                session_id=record.session_id,
                created_utc=when,
                app=app,
                clock=record.clock,
                radar=inp.radar,
                duration_ms=duration_ms,
            )

        return build

    def _failed(
        self,
        number: int,
        error: str,
        versions: dict[str, str],
        session_id: str | None,
        duration_ms: int | None,
    ) -> Callable[[int], dict[str, Any]]:
        from flopshot.analysis.result import failed_json

        when = utc_now()
        app = self._app
        if session_id is None:
            session_id = self._session_id

        def build(run: int) -> dict[str, Any]:
            return failed_json(
                error,
                run,
                ORIGIN_LIVE,
                record_number=number,
                session_id=session_id or "",
                created_utc=when,
                app=app,
                versions=versions,
                duration_ms=duration_ms,
            )

        return build

    def _write(self, job: _Job, build: Callable[[int], dict[str, Any]]) -> None:
        """Give the write of the result to the storage writer (see the module text)."""
        record_dir = job.record_dir

        def write() -> LiveWrite:
            run, path = write_analysis_file(record_dir, build, check=True)
            return LiveWrite(job.number, record_dir, run, path, summary_of(build(run)))

        try:
            self._submit_write(write, name=task_name(job.number))
        except Exception as exc:  # the writer is closed (the session ended)
            log.info("live analysis: record %s not written: %s", job.number, exc)
            self._put(LiveFailed(job.number, f"the storage writer refused the result: {exc}"))
