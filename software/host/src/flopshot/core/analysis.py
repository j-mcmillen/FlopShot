"""The live analysis of the capture app (task V5-T1, issue #90; capture app design section 16).

The analysis gets each shot record that the storage writer finished on the disk, and adds the
file ``analysis.json`` with the origin ``"live"`` to the record folder (shot record format,
sections 12.1 to 12.3). It does not change the raw files of the record.

The flow of one shot record:

1. The core gets the ``WriteResult`` ``WRITTEN`` of a shot record (core thread) and calls
   ``LiveAnalysis.submit``. ``submit`` only puts the job in the queue. It never waits.
2. The analysis thread reads the record from the disk (``flopshot.storage.reader``), gives the
   calculation (``flopshot.analysis.pipeline``) to the worker processes and makes the JSON
   object of the result (``flopshot.analysis.result``). An analysis that stops with an
   exception, or a record that cannot be read, gives a ``"failed"`` result with the reason
   (section 12.1), as the replay tool ``flopshot-analyse`` does.
3. The analysis thread gives the write to the storage writer (``submit_task``). The writer
   writes the file (``flopshot.storage.results.write_analysis_file``: temporary file, then a
   name operation that does not replace a file). Thus the storage writer of the app, which has
   the session lock, is the only writer of the session folder (``storage/results.py``).
4. The writer gives the ``WriteResult`` of the task to the core. Its ``value`` is a
   ``LiveWrite``. Only after this the core gives the result to the user interface (the event
   ``AnalysisWritten``) and to the outputs (``OpenGolfSimBridge.on_analysis_written``): the
   owner decision "an output gets a result only when its ``analysis.json`` is on the disk".

Rules (owner decisions of 11 December 2026):

- **Calibration** (issue #411). A session with the synthetic mark (a played session) uses the
  synthetic calibration, as ``flopshot-analyse --calibration auto``. Each other session uses
  the stored calibrations (``RealCalibrationProvider``): the camera calibration, and the newest
  session calibration before the shot (vision design section 11.1). The files are read again
  for each shot: a calibration that is made during the session applies to the next shot.
- **The nominal calibration.** When no camera calibration can be used for a shot (the session
  names none, its file is not in the store or is damaged, or it is for another rotation or
  image size), that shot uses no calibration at all, and ``calibration_id`` is ``null``. It has
  no ball speed and no launch angle (vision design section 11.4): the path of the ball needs the
  calibration of the two cameras. It has no club speed: the club step needs the ball at rest of
  that path. The result is ``"failed"`` with this reason, and nothing goes to OpenGolfSim (owner
  decision of 31 December 2026). ``flopshot-analyse`` stops the analysis of a record with a
  calibration that does not agree with the frames or is damaged.
- **The user knows it.** Each analysed record tells its calibration (``LiveCalibration`` in
  ``LiveWrite``). A message tells each change of the mode or of the reason. The core can ask for
  the calibration of the next shot (``check_calibration``). The core gives what the files do not
  tell (``CameraState``): the rotation and the image size of the cameras, and why the active
  camera calibration is not used.
- **Another camera calibration than that of the session calibration.** The analysis uses the
  camera calibration of the session calibration. When ``session.json`` names another one, the
  core solves the session calibration again (core/calibration.py). If it cannot, the mode stays
  "full" with the reason ``REASON_SESSION_CALIBRATION_OLD_CAMERA``.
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

The worker processes (issue #571, ``flopshot.core.liveworker``). The calculation of a shot runs in
two processes that stay for the session, not in the process of the app: it does not compete with
the camera threads for the lock of the interpreter. The analysis thread starts them when it starts
(the start of the session: the first shot does not wait for the load of the code), waits for
their answer, and ends them at the session end.

- When the workers do not start, stop or give no answer in the time limit, the analysis thread
  does the calculation of that shot itself, in the process of the app: no result is lost. The
  result is the same, but its last bits can be different on some computers: a worker has one BLAS
  thread, the process of the app has more (``flopshot.blasthreads``). It does the same after an
  error of the app in the exchange with the workers. A log line tells each such case, one message
  in a session tells the user.
  Then new workers start for the next shot, at most ``WORKER_RESTARTS`` times in a session.
- An error in the analysis itself gives the ``"failed"`` result, with the same text on the two
  paths. It is not a lost worker.
- The session end does not wait for a job that is above the time limit: ``close`` stops the
  workers, and that record gets no file (``LiveFailed``, and one information line in the log).
- The calculation stays in the process of the app with ``worker_processes=False``, with the
  environment variable ``FLOPSHOT_LIVE_WORKERS=0`` (for a search of a fault, and for the tests),
  and when a test gives its own detector, analysis or warm-up.

The warm-up of the spin step (issue #306). The spin step of a marked ball needs data that is
the same for each shot (the mark fields of the pattern and the grid of the search, approximately
0.7 s on the development PC; ``flopshot.analysis.spin.warm_up``). The core gives the ball type
of the session to ``ball_type`` at the start of the session and at each change. When it is a
marked ball type (``MARKED_BALL_TYPES``) for the first time in the session, ``ball_type``
starts the warm-up in its own thread (``core-spin-warm-up``), and returns at once. Thus:

- a session with a plain ball does not make the data of the spin step and does not run the
  warm-up (the module of the spin step is loaded with the pipeline, but that costs no data);
- the warm-up does not wait in the queue of the analysis thread: a shot in the queue does not
  wait for it. With the worker processes it runs in a thread of the main worker, which does the
  spin step; the thread of the app only waits for its end. Workers that replace lost ones make
  the warm-up again;
- a marked shot that comes during the warm-up waits for the end of the warm-up in the spin step
  (the lock of ``spin.warm_up``) and does not make the same data a second time. Its time is then
  at most the time without the warm-up.

The data stays in the process that made it: without the worker processes, a later session of the
same process does not make it again. The workers of the next session are new processes: they make
it again.

This module does not import Qt.
"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from flopshot.core.liveworker import AnalysisFailed, AnalysisWorkers, Answer, Run, WorkerLost
from flopshot.storage.events import utc_now
from flopshot.storage.model import MARKED_BALL_TYPES, AppInfo
from flopshot.storage.reader import SessionData, list_records, read_session_info, read_shot
from flopshot.storage.results import ORIGIN_LIVE, write_analysis_file

if TYPE_CHECKING:
    from flopshot.analysis.calibration import (
        CalibrationProvider,
        CameraCalibration,
        RecordCalibration,
        SessionCalibration,
    )
    from flopshot.analysis.types import AnalysisResult

log = logging.getLogger(__name__)

#: The core gives a warning when this number of jobs (or more) wait (owner decision: a warning
#: when the queue is long).
LIVE_QUEUE_WARN = 5

#: The largest number of jobs that wait. A job above it is refused (no live result).
LIVE_QUEUE_LIMIT = 50

#: The longest wait of ``close`` at the session end (seconds).
LIVE_CLOSE_WAIT_S = 10.0

#: The environment variable that switches the worker processes off with the value ``0``.
WORKERS_VARIABLE = "FLOPSHOT_LIVE_WORKERS"

#: The largest number of times that new worker processes replace lost ones in a session. After
#: that the calculation stays in the process of the app.
WORKER_RESTARTS = 3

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
MODE_NOMINAL = "nominal"  # no camera calibration: no ball values

#: The values of ``LiveCalibration.reason_code``. Empty for the mode "synthetic", and for "full"
#: but for ``REASON_SESSION_CALIBRATION_OLD_CAMERA``.
REASON_NO_CAMERA_CALIBRATION = "no_camera_calibration"  # the session names none
REASON_CAMERA_CALIBRATION_MISSING = "camera_calibration_missing"  # its file is not in the store
REASON_CAMERA_CALIBRATION_FILE = "camera_calibration_file"  # ``CalibrationFileError``
REASON_CAMERA_CALIBRATION_MISMATCH = "camera_calibration_mismatch"  # ``CalibrationMismatch``
REASON_CALIBRATION_OFF = "calibration_off"  # ``calibration="none"``
REASON_NO_SESSION_CALIBRATION = "no_session_calibration"  # none before the record
REASON_SESSION_CALIBRATION_FAILED = "session_calibration_failed"  # the newest has "fail"
REASON_SESSION_CALIBRATION_OTHER = "session_calibration_other_camera"  # another calibration_id
#: Only with the mode "full": the session calibration that applies names another camera
#: calibration than the active one of the session. The analysis uses that of the session
#: calibration.
REASON_SESSION_CALIBRATION_OLD_CAMERA = "session_calibration_old_camera"

#: The longest ``LiveCalibration.text`` (the main window shows it on one line).
CALIBRATION_TEXT_MAX = 180

#: The effect of the nominal calibration on the shot data (the messages).
_NOMINAL_EFFECT = (
    "The shots have no ball speed and no launch angles, and no shot goes to OpenGolfSim. "
    "Calibrate the cameras"
)
_NO_HLA = "there is no horizontal launch angle"

#: The start of each message about the calibration.
_MESSAGE_START = "Live analysis: "

#: The text of the message for a shot of a session without a camera calibration.
NOMINAL_TEXT = f"{_MESSAGE_START}No camera calibration. {_NOMINAL_EFFECT}."

#: The message for the user when the worker processes are lost for the first time.
WORKERS_LOST_TEXT = (
    f"{_MESSAGE_START}The analysis process had a problem ({{reason}}). The app calculates the shot "
    "itself: the shot data is the same, but it can come later."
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
    nominal calibration. ``cameras_used``: the ``cameras_used`` of the file, or None. ``flags``,
    ``path_reason``, ``remarks``: as ``flopshot.dataset.shotdata.ShotData``.
    """

    result: str
    shot: Mapping[str, Any]
    error: str | None
    duration_ms: int | None
    calibration_id: str | None
    cameras_used: tuple[str, ...] | None = None
    #: The launch time of a result that did not fail (controller us, ``times.launch_us``), or None.
    launch_us: float | None = None
    flags: tuple[str, ...] = ()
    path_reason: str | None = None
    remarks: tuple[str, ...] = ()
    #: True if the values are those after a bounce on the mat (the flag ``ball_bounced``).
    bounced: bool = False
    #: The ``club`` object of the file (issue #689), or None.
    club: Mapping[str, Any] | None = None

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
        return "; ".join((f"{self.result}: {values}", *self.remarks))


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
    ``reason_code``: one of the ``REASON_`` values, empty for "synthetic". For "full" it is empty
    or ``REASON_SESSION_CALIBRATION_OLD_CAMERA`` (the user must do the session calibration again).
    ``text``: one or two sentences for the user that tell the reason, at most
    ``CALIBRATION_TEXT_MAX`` characters, empty without a reason. The effect on the shot data
    follows from the mode; the ``LiveMessage`` of a change tells it too.
    ``calibration_id``, ``session_calibration_id``: the identifiers that apply (None: none applies).
    """

    mode: str
    reason_code: str = ""
    text: str = ""
    calibration_id: str | None = None
    session_calibration_id: str | None = None


@dataclass(frozen=True, slots=True)
class CameraState:
    """What the core knows about the cameras and the active camera calibration, and what the
    files of the session do not tell (issue #411; ``LiveAnalysis.camera_state``).

    ``rotations``, ``sizes`` (width, height): of the frames of each camera, as far as the core
    knows them. ``problem_code``, ``problem``: why the core does not use the active camera
    calibration (a ``REASON_`` value and its text; empty: no problem). ``problem_id``: the
    identifier of that calibration, None when it cannot be read. ``solving``: a session
    calibration is in work, thus the state changes soon.
    """

    rotations: Mapping[str, int] = field(default_factory=dict)
    sizes: Mapping[str, tuple[int, int]] = field(default_factory=dict)
    problem_code: str = ""
    problem: str = ""
    problem_id: str | None = None
    solving: bool = False


def _sentence(reason: str) -> str:
    """The reason as ``LiveCalibration.text``: one line with a full stop and the limit of the
    length."""
    text = f"{' '.join(reason.split()).rstrip('. ')}."
    if len(text) <= CALIBRATION_TEXT_MAX:
        return text
    return f"{text[: CALIBRATION_TEXT_MAX - 3].rstrip()}..."


def _nominal(reason_code: str, reason: str) -> LiveCalibration:
    """The nominal calibration (no session calibration applies either)."""
    return LiveCalibration(MODE_NOMINAL, reason_code, _sentence(reason))


def _effect(live: LiveCalibration) -> str:
    """The effect on the shot data of a mode that is not complete (the messages)."""
    if live.mode == MODE_NO_SESSION:
        return f"The direction of the aim is not known: {_NO_HLA}."
    if live.mode == MODE_FULL:
        return f"The shots use the camera calibration {live.calibration_id}."
    return f"{_NOMINAL_EFFECT}."


def _of_values(cal: RecordCalibration) -> LiveCalibration:
    """The ``LiveCalibration`` of values with a camera calibration, by the rule of the analysis
    (``applicable_session_calibration``, vision design section 11.1)."""
    from flopshot.analysis.calibration import applicable_session_calibration

    camera, given = cal.camera_calibration, cal.session_calibration
    assert camera is not None
    applies = applicable_session_calibration(camera, given)
    if applies is not None:
        return LiveCalibration(
            MODE_FULL,
            calibration_id=camera.calibration_id,
            session_calibration_id=applies.session_calibration_id,
        )
    if given is None:
        code = REASON_NO_SESSION_CALIBRATION
        reason = "No session calibration was made before the shot"
    elif given.status == "fail":
        code = REASON_SESSION_CALIBRATION_FAILED
        reason = (
            f"The newest session calibration ({given.session_calibration_id}) failed: do "
            "the session calibration again"
        )
    else:
        code = REASON_SESSION_CALIBRATION_OTHER
        reason = (
            f"The newest session calibration ({given.session_calibration_id}) is for another "
            f"camera calibration ({given.calibration_id})"
        )
    return LiveCalibration(
        MODE_NO_SESSION, code, _sentence(reason), calibration_id=camera.calibration_id
    )


def _old_camera(
    live: LiveCalibration, newest: SessionCalibration, session: SessionData, known: CameraState
) -> LiveCalibration:
    """``live`` (mode "full"), with a reason when the camera calibration of the session
    calibration is not the active one: ``session.json`` names another one, or the core knows that
    the active one cannot be used. No reason while the core solves a session calibration, and
    for a late record that has an older session calibration than ``newest``."""
    from flopshot.calibration.store import read_session_calibration_id

    if known.solving or newest.session_calibration_id != live.session_calibration_id:
        return live
    linked = read_session_calibration_id(session.info.extra)
    if linked is not None and linked != live.calibration_id:
        reason = (
            "The session calibration was made with another camera calibration: do the session "
            "calibration again"
        )
    elif known.problem_code and known.problem_id != live.calibration_id:
        reason = (
            "The shots use the camera calibration of the session calibration. The active one is "
            f"not used: {known.problem}"
        )
    else:
        return live
    return replace(live, reason_code=REASON_SESSION_CALIBRATION_OLD_CAMERA, text=_sentence(reason))


def _as_used(live: LiveCalibration, result: AnalysisResult) -> LiveCalibration:
    """``live``, corrected with what the analysis used: the analysis itself can refuse a camera
    calibration (a value that is not usable, or images of another size than the record tells).
    It then uses the default lens (``calibration_id`` None), and a session calibration can
    still apply."""
    if live.mode == MODE_NOMINAL or result.calibration_id is not None:
        return live
    if "camera_calibration_not_valid" in result.input_problems:
        code, reason = REASON_CAMERA_CALIBRATION_FILE, "has a value that is not usable"
    else:
        code, reason = REASON_CAMERA_CALIBRATION_MISMATCH, "is not for images of this size"
    return LiveCalibration(
        MODE_NOMINAL,
        code,
        _sentence(f"The camera calibration {live.calibration_id} {reason}"),
        session_calibration_id=result.session_calibration_id,
    )


@dataclass(frozen=True, slots=True)
class _GivenCalibration:
    """A ``CalibrationProvider`` that gives values that are already known."""

    values: RecordCalibration

    def calibration(self, session: object, record_dir: object, record: object) -> RecordCalibration:
        return self.values


@dataclass(frozen=True, slots=True)
class LiveCalibrationState:
    """The answer of the analysis thread to ``LiveAnalysis.check_calibration`` (through
    ``put``): the calibration that the next shot record gets, as far as the files of the
    session and of the store and the ``CameraState`` of the core tell it without a record."""

    calibration: LiveCalibration


@dataclass(frozen=True, slots=True)
class LiveWrite:
    """The value of the writer task of a live result (``WriteResult.value``).
    ``calibration``: the calibration that the analysis used for the record; None for a record
    without an analysis (a record that cannot be read). For an analysis that stopped with an
    error (a failed result, which has no identifiers): the calibration that it got."""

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


class _SessionEnded(Exception):
    """``close`` stopped the workers during the calculation: the record gets no result."""


_STOP = object()
#: The queue item of ``check_calibration``. It is not a job: it does not count as waiting.
_CHECK = object()


def summary_of(obj: Mapping[str, Any]) -> LiveSummary:
    """The ``LiveSummary`` of a result object (``to_json`` or ``failed_json``)."""
    times = obj.get("times")
    duration = times.get("duration_ms") if isinstance(times, Mapping) else None
    shot = obj.get("shot")
    used = obj.get("cameras_used")
    launch = times.get("launch_us") if isinstance(times, Mapping) else None
    club = obj.get("club")
    if obj.get("result") == "failed" or isinstance(launch, bool):
        launch = None
    from flopshot.dataset.shotdata import BALL_BOUNCED, shot_data_from_result

    data = shot_data_from_result(obj)
    return LiveSummary(
        result=str(obj.get("result")),
        shot=dict(shot) if isinstance(shot, Mapping) else {},
        error=obj.get("error") if isinstance(obj.get("error"), str) else None,
        duration_ms=duration if isinstance(duration, int) else None,
        calibration_id=(
            str(obj["calibration_id"]) if obj.get("calibration_id") is not None else None
        ),
        cameras_used=tuple(str(c) for c in used) if isinstance(used, (list, tuple)) else None,
        launch_us=float(launch) if isinstance(launch, (int, float)) else None,
        flags=data.flags,
        path_reason=data.path_reason,
        remarks=data.remarks,
        bounced=BALL_BOUNCED in data.flags,
        club=dict(club) if isinstance(club, Mapping) else None,
    )


class LiveAnalysis:
    """The analysis thread of one session (see the module text).

    ``session_folder``: the folder of the session. ``app``: the ``app`` of the result files.
    ``session_id``: the identifier of the session (for a failed result of a record that cannot
    be read).
    ``submit_write(fn, name=...)``: the ``submit_task`` of the storage writer. ``put``: gives a
    ``LiveMessage`` to the core (any thread). ``detector_factory``: makes the detector (the
    tests can give a fake); default ``flopshot.analysis.detect.ClassicDetector``.
    ``calibration``: ``"auto"`` (default: synthetic for a session with the synthetic mark, else
    real), ``"real"`` (real also with the synthetic mark; the tests) or ``"none"`` (nominal).
    ``calibration_root``: the calibration store; None: the store of the data root of the
    session. ``analyse``: replaces the analysis of one record (the tests); it gets ``(session,
    record_dir, record)`` and gives the JSON object builder ``build(run) -> dict`` (such a
    record has no ``LiveWrite.calibration``). ``warm_up``: replaces the warm-up of the spin step
    (the tests); default ``flopshot.analysis.spin.warm_up``. ``worker_processes``: False: the
    calculation stays in the process of the app; None: the workers, if ``FLOPSHOT_LIVE_WORKERS``
    is not ``0`` (module text). ``make_workers``: makes a pair of workers (the tests).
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
        calibration_root: Path | None = None,
        max_queue: int = LIVE_QUEUE_LIMIT,
        warn_at: int = LIVE_QUEUE_WARN,
        analyse: Callable[[SessionData, Path, Any], Callable[[int], dict[str, Any]]] | None = None,
        warm_up: Callable[[], object] | None = None,
        worker_processes: bool | None = None,
        make_workers: Callable[[], AnalysisWorkers] = AnalysisWorkers,
    ) -> None:
        if calibration not in (CALIBRATION_AUTO, CALIBRATION_REAL, CALIBRATION_NONE):
            raise ValueError(f"unknown calibration {calibration!r}: give auto, real or none")
        if max_queue < 1 or warn_at < 1:
            raise ValueError("max_queue and warn_at must be 1 or more")
        self.session_folder = Path(session_folder)
        self._app = app
        self._session_id = session_id
        self._submit_write = submit_write
        self._put = put
        self._detector_factory = detector_factory
        self._calibration_name = calibration
        self._calibration_root = calibration_root
        self.max_queue = max_queue
        self.warn_at = warn_at
        self._analyse = analyse
        self._queue: queue.Queue[object] = queue.Queue()
        self._lock = threading.Lock()
        #: Jobs in the queue or in work.
        self._waiting = 0
        self._closed = False
        self._warned = False
        self._thread = threading.Thread(target=self._run, name="core-live-analysis", daemon=True)
        self._started = False
        # Made in the analysis thread (the first job): the detector, the versions, the
        # calibration provider. The import of the analysis packages takes time: not in the core.
        self._detector: Any = None
        self._versions: dict[str, str] | None = None
        self._provider: CalibrationProvider | None = None
        #: The calibration of the last analysed record (the message of a change).
        self._last_calibration: LiveCalibration | None = None
        #: The last ``CameraState`` of the core (one assignment: no lock is necessary).
        self._camera_state = CameraState()
        self._warm_up = warm_up
        #: The thread of the warm-up of the spin step (``ball_type``), or None.
        self.warm_up_thread: threading.Thread | None = None
        #: The seconds of the warm-up thread (the load of the spin step and its data; less
        #: when the process had them), else None.
        self.warm_up_s: float | None = None
        if worker_processes is None:
            worker_processes = os.environ.get(WORKERS_VARIABLE) != "0"
        if detector_factory is not None or analyse is not None or warm_up is not None:
            worker_processes = False  # an object of a test stays in this process
        self._make_workers = make_workers
        #: The worker processes (module text), None: the calculation is in this process. Only
        #: the analysis thread changes it after the start.
        self._workers: AnalysisWorkers | None = make_workers() if worker_processes else None
        #: The number of pairs of workers that were lost in this session.
        self.workers_lost = 0
        #: ``close`` stopped the workers: no calculation starts in this process.
        self._abandoned = False
        #: New workers must start after this job.
        self._renew = False
        #: The processor time of the workers for all the calculations until now (seconds).
        self.workers_cpu_s = 0.0
        #: For the time test and the tests (``flopshot.core.liveworker.Run``): it runs in the
        #: main worker around each calculation. ``worker_answer`` gets each answer.
        self.worker_run: Run | None = None
        self.worker_answer: Callable[[Answer], None] | None = None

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
        workers = self._workers
        try:
            if workers is not None:
                try:
                    self.warm_up_s = workers.warm_up()
                except WorkerLost as exc:  # the next workers make it at their start
                    log.info("live analysis: no warm-up of the spin step: %s", exc)
                return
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

    def camera_state(self, state: CameraState) -> None:
        """What the core knows now, for the next records and checks (``CameraState``)."""
        self._camera_state = state

    def check_calibration(self) -> None:
        """Ask for the calibration that the next shot record gets. Never waits. The analysis
        thread answers after the jobs that are in the queue now, with
        ``put(LiveCalibrationState)``. No answer after ``close``, or after an error: a log line
        with the traceback, and a message for an error that is not of the file system. A check
        is not a waiting shot record (``waiting``, ``max_queue``, ``warn_at``)."""
        with self._lock:
            if self._closed:
                return
        self.start()
        self._queue.put(_CHECK)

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
                left = self._waiting
            workers = self._workers
            if left and workers is not None:
                # The job in work: its result has no writer. Do not wait for the workers.
                self._abandoned = True
                workers.kill()
            return dropped + left
        return 0

    # ------------------------------------------------------------------ analysis thread

    def _run(self) -> None:
        self._start_workers()
        try:
            self._jobs()
        finally:
            workers, self._workers = self._workers, None
            if workers is not None:
                workers.stop()

    def _start_workers(self) -> None:
        """Start the pair ``_workers``, which is new. If that is not possible: the calculation
        stays in this process."""
        workers = self._workers
        if workers is None:
            return
        try:
            workers.start()
        except Exception as exc:
            log.warning("live analysis: the worker processes do not start", exc_info=True)
            self._lost_workers(f"it does not start: {type(exc).__name__}")

    def _lost_workers(self, reason: str) -> None:
        """The pair ``_workers`` is at its end: a log line, one message in a session."""
        workers, self._workers = self._workers, None
        self.workers_lost += 1
        more = self.workers_lost <= WORKER_RESTARTS
        log.warning(
            "live analysis: the worker processes are lost (%s), number %s: %s",
            reason,
            self.workers_lost,
            "new workers start for the next shot"
            if more
            else "the calculation stays in the process of the app until the session end",
        )
        if self.workers_lost == 1:
            self._put(LiveMessage("warning", WORKERS_LOST_TEXT.format(reason=reason)))
        self._renew = more
        if workers is not None:
            workers.stop()

    def _new_workers(self) -> None:
        """After a job: start the pair that replaces a lost one."""
        if not self._renew or self._closed:
            return
        self._renew = False
        try:
            self._workers = self._make_workers()
            self._start_workers()
            if self._workers is not None and self.warm_up_thread is not None:
                threading.Thread(target=self._warm, name="core-spin-warm-up", daemon=True).start()
        except Exception:  # never stop the thread: without a pair, the app calculates
            log.exception("live analysis: the start of new worker processes failed")

    def _calculate(self, inp: Any) -> Any:
        """``analyse_record`` in the workers, or in this process (module text)."""
        workers = self._workers
        if workers is not None:
            try:
                answer = workers.analyse(inp, self.worker_run)
            except WorkerLost as exc:
                if self._abandoned:
                    raise _SessionEnded(
                        "the session ended before the end of the calculation"
                    ) from exc
                self._lost_workers(str(exc))
            else:
                self.workers_cpu_s += answer.cpu_s
                if self.worker_answer is not None:
                    self.worker_answer(answer)
                return answer.result
        from flopshot.analysis.pipeline import analyse_record

        return analyse_record(inp, self._detector)

    def _jobs(self) -> None:
        while True:
            item = self._queue.get()
            if item is _STOP:
                return
            if item is _CHECK:
                try:
                    self._put(LiveCalibrationState(self._next_calibration()))
                except Exception as exc:  # never stop the thread
                    log.exception("live analysis: the check of the calibration failed")
                    if not isinstance(exc, OSError):  # the state that the user sees can be old
                        self._put(
                            LiveMessage(
                                "error",
                                f"{_MESSAGE_START}The check of the calibration stopped with an "
                                f"error: {type(exc).__name__}: {exc}",
                            )
                        )
                continue
            assert isinstance(item, _Job)
            try:
                self._one(item)
            except _SessionEnded as exc:  # a usual session end at its time limit: no fault
                log.info("live analysis: record %s: %s", item.number, exc)
                self._put(LiveFailed(item.number, str(exc)))
            except Exception as exc:  # never stop the thread
                log.exception("live analysis: record %s", item.number)
                self._put(LiveFailed(item.number, f"{type(exc).__name__}: {exc}"))
            finally:
                with self._lock:
                    self._waiting -= 1
                    if self._waiting < self.warn_at:
                        self._warned = False
                self._new_workers()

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

    def _calibration_source(self, session: SessionData) -> str:
        """``CALIBRATION_NONE``, ``CALIBRATION_REAL`` or ``MODE_SYNTHETIC`` for the session."""
        if self._calibration_name != CALIBRATION_AUTO:
            return self._calibration_name
        return CALIBRATION_REAL if session.info.synthetic is None else MODE_SYNTHETIC

    def _record_calibration(
        self, session: SessionData, record_dir: Path, record: Any
    ) -> tuple[RecordCalibration, LiveCalibration]:
        """The calibration values of one record, and what they are for the user. This is the
        one place where the calibration of a record comes into the live analysis."""
        from flopshot.analysis.calibration import RecordCalibration

        source = self._calibration_source(session)
        if source == CALIBRATION_NONE:
            live = _nominal(REASON_CALIBRATION_OFF, "The calibration is off")
            return RecordCalibration(), live
        if source == CALIBRATION_REAL:
            return self._real_calibration(session, record_dir, record)
        if self._provider is None:
            from flopshot.synth.calibration import SyntheticCalibrationProvider

            self._provider = SyntheticCalibrationProvider()
        values = self._provider.calibration(session, record_dir, record)
        camera, scal = values.camera_calibration, values.session_calibration
        if camera is None:
            reason = "The played record has no synthetic calibration"
            return values, _nominal(REASON_NO_CAMERA_CALIBRATION, reason)
        return values, LiveCalibration(
            MODE_SYNTHETIC,
            calibration_id=camera.calibration_id,
            session_calibration_id=None if scal is None else scal.session_calibration_id,
        )

    def _real_calibration(
        self, session: SessionData, record_dir: Path | None, record: Any
    ) -> tuple[RecordCalibration, LiveCalibration]:
        """``_record_calibration`` with the stored calibrations. A camera calibration that
        cannot be used gives the nominal calibration: no camera calibration and no session
        calibration. ``record`` None: the next record (its frames are not known)."""
        from flopshot.analysis.calibration import RecordCalibration
        from flopshot.calibration.result import (
            CalibrationFileError,
            CalibrationFileMissing,
            CalibrationMismatch,
        )
        from flopshot.calibration.store import RealCalibrationProvider

        # A new provider for each record: the app makes calibrations during the session.
        # ``cache=False`` has no effect with it. It is a guard for a later change that keeps
        # the provider.
        known = self._camera_state
        provider = RealCalibrationProvider(self._calibration_root, cache=False)
        scal, cid = provider.selection(session, record)
        if cid is None and known.problem_code:
            # The user has a camera calibration, but the core did not link the session to it.
            return RecordCalibration(), _nominal(
                known.problem_code, f"Camera calibration not used: {known.problem}"
            )
        if cid is None:
            return RecordCalibration(), _nominal(
                REASON_NO_CAMERA_CALIBRATION, "No camera calibration"
            )
        code, error = REASON_CAMERA_CALIBRATION_MISSING, ""
        try:
            if record is None or record_dir is None:
                camera: CameraCalibration | None = provider.stored_camera_calibration(
                    session, cid, known.rotations, known.sizes
                )
                values = RecordCalibration(camera, scal)
            else:
                values = provider.selected_calibration(session, record_dir, record, scal, cid)
            if values.camera_calibration is not None:
                live = _of_values(values)
                newest = provider.selection(session, None)[0]
                if live.mode == MODE_FULL and newest is not None:
                    live = _old_camera(live, newest, session, known)
                return values, live
        except CalibrationMismatch as exc:
            code, error = REASON_CAMERA_CALIBRATION_MISMATCH, str(exc)
        except CalibrationFileMissing:  # removed between the check and the read
            pass
        except (CalibrationFileError, OSError) as exc:
            # Only these: another exception is an error of the program. It gives a failed
            # result with the reason (``_analysis``), not the nominal calibration.
            code, error = REASON_CAMERA_CALIBRATION_FILE, str(exc) or type(exc).__name__
        if code == REASON_CAMERA_CALIBRATION_MISSING:
            reason = f"The camera calibration {cid} is not in the calibration store"
        else:
            # The user sees the name of the file, not the path of the store.
            store = f"{provider.store_for(session.folder)}{os.sep}"
            reason = f"Camera calibration not used: {error.replace(store, '')}"
        if record is not None:  # the full text: ``LiveCalibration.text`` has a limit
            log.warning("live analysis: record %s: %s", record.number, reason)
        return RecordCalibration(), _nominal(code, reason)

    def _next_calibration(self) -> LiveCalibration:
        """The calibration of the next record, from the files and the ``CameraState``
        (``check_calibration``)."""
        folder = self.session_folder
        session = SessionData(folder=folder, info=read_session_info(folder), events=[], records=[])
        source = self._calibration_source(session)
        if source == CALIBRATION_NONE:
            return _nominal(REASON_CALIBRATION_OFF, "The calibration is off")
        if source == CALIBRATION_REAL:
            return self._real_calibration(session, None, None)[1]
        from flopshot.synth.calibration import (
            SYNTHETIC_CALIBRATION_ID,
            SYNTHETIC_SESSION_CALIBRATION_ID,
        )

        return LiveCalibration(
            MODE_SYNTHETIC,
            calibration_id=SYNTHETIC_CALIBRATION_ID,
            session_calibration_id=SYNTHETIC_SESSION_CALIBRATION_ID,
        )

    def _tell_calibration(self, number: int, live: LiveCalibration) -> None:
        """A message when the mode or the reason is not that of the shot before. The first
        shot gives a message only for a calibration that is not complete."""
        last, self._last_calibration = self._last_calibration, live
        if last is not None and (last.mode, last.reason_code) == (live.mode, live.reason_code):
            return
        if live.reason_code:
            self._put(LiveMessage("warning", f"{_MESSAGE_START}{live.text} {_effect(live)}"))
        elif last is not None:
            self._put(
                LiveMessage(
                    "info",
                    f"{_MESSAGE_START}The camera calibration {live.calibration_id} and the "
                    f"session calibration {live.session_calibration_id} apply from record "
                    f"{number}.",
                )
            )

    def _one(self, job: _Job) -> None:
        self._prepare()
        assert self._versions is not None
        versions = self._versions
        record_dir = job.record_dir
        build: Callable[[int], dict[str, Any]]
        calibration: LiveCalibration | None = None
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
            build, calibration = self._analysis(session, record_dir, record, versions)
        if calibration is not None:
            self._tell_calibration(job.number, calibration)
        self._write(job, build, calibration)

    def _analysis(
        self, session: SessionData, record_dir: Path, record: Any, versions: dict[str, str]
    ) -> tuple[Callable[[int], dict[str, Any]], LiveCalibration | None]:
        """The builder of the result, and the calibration that the analysis used (None: an
        error before it was known)."""
        from flopshot.analysis.pipeline import record_input
        from flopshot.analysis.result import to_json

        start = time.perf_counter()
        calibration: LiveCalibration | None = None
        try:
            values, calibration = self._record_calibration(session, record_dir, record)
            inp = record_input(session, record_dir, record, _GivenCalibration(values))
            result = self._calculate(inp)
            calibration = _as_used(calibration, result)
        except _SessionEnded:
            raise
        except Exception as exc:  # section 12.1: a failed result with the reason
            log.warning("live analysis of record %s stopped", record.number, exc_info=True)
            name = type(exc).__name__
            if isinstance(exc, AnalysisFailed):  # the error of a worker process
                name = exc.name
                log.warning("the error in the worker process:\n%s", exc.trace)
            duration_ms = round((time.perf_counter() - start) * 1000)
            failed = self._failed(
                record.number,
                f"The analysis stopped with an error: {name}: {exc}",
                versions,
                record.session_id,
                duration_ms,
            )
            return failed, calibration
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
                duration_ms=duration_ms,
            )

        return build, calibration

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

    def _write(
        self,
        job: _Job,
        build: Callable[[int], dict[str, Any]],
        calibration: LiveCalibration | None = None,
    ) -> None:
        """Give the write of the result to the storage writer (see the module text)."""
        record_dir = job.record_dir

        def write() -> LiveWrite:
            run, path = write_analysis_file(record_dir, build, check=True)
            summary = summary_of(build(run))
            return LiveWrite(job.number, record_dir, run, path, summary, calibration)

        try:
            self._submit_write(write, name=task_name(job.number))
        except Exception as exc:  # the writer is closed (the session ended)
            log.info("live analysis: record %s not written: %s", job.number, exc)
            self._put(LiveFailed(job.number, f"the storage writer refused the result: {exc}"))
