"""The time test of the live analysis (task V5-T4, issue #93).

    python -m flopshot.runner.livetime [--set NAME[:COUNT]] [--count N] [--distance 0.5,0.7]
                                       [--profile study] [--size full|ci] [--sets FOLDER]
                                       [--sessions FOLDER] [--every S | --speed F]
                                       [--output FOLDER] [--note TEXT] [--slow-speed V]
                                       [--target S] [--opengolfsim-send HOST:PORT]
    python -m flopshot.runner.livetime --compare [--rounds N] [--variants NAMES] [--every S] ...

The tool measures the time from the impact of a shot to the moment when the app has the shot
data. It plays synthetic sessions as live shots through the path of
``flopshot-record --sim --play``: the simulated controller (NOT THE FIRMWARE), the session
player, the test cameras, the real core, the real storage writer and the real live analysis
(``flopshot.core.analysis.LiveAnalysis``). It never opens a serial port and never a real
camera, and it never arms a strobe (``flopshot.runner.cli``, module text).

**The clock.** Each time of the tool is ``time.perf_counter_ns()`` of the computer. The app
clock (``flopshot.core.clock``) and the clock of the simulated controller
(``flopshot.sim.controller.SimClock``) use the same counter.

**The impact time.** The player moves each controller time of the source record by
``offset_us`` (``flopshot.sim.play``). The impact of a played shot in controller time is
``times.impact_us`` of ``truth.json`` of the source record plus ``offset_us``. If
``impact_us`` is null (a shot without the contact phase of the club: the sets of full swings
without the club head), the tool uses ``times.launch_us``: the time when the ball starts.
``SimClock.to_perf_ns`` changes this controller time to computer time. The tool is not
analysis code: it can read the truth. The analysis does not read it.

**The stages of one shot** (each stage ends where the next one starts; the sum is the total):

1. ``capture``: the impact to the event ``RecordCompleted`` (the radar window of the
   controller, the lines of the shot, the frames, the checks).
2. ``record``: to the event ``RecordWritten`` (the storage writer finished the record).
3. ``queue``: to the start of the analysis job in the analysis thread (the wait for the
   analysis of the shot before).
4. ``read``: to the start of the calculation (the analysis thread reads the record from the
   disk; for the first shot it also loads the analysis code and makes the detector).
5. ``analysis``: the calculation (``times.duration_ms`` of ``analysis.json``). It runs in the
   worker processes of the live analysis (issue #571): the time contains the transfer of the
   data to them and back, and for the first shot the wait until they are ready.
6. ``result``: to the end of the write of ``analysis.json`` in the storage writer.
7. ``event``: to the event ``AnalysisWritten`` at a listener of the app. This is the moment
   "the shot data is available". The user interface gets its events from a queue that a timer
   reads each ``UI_DRAIN_MS`` (``flopshot.ui.bridge.DRAIN_INTERVAL_MS``): the screen shows the
   data at most that time later, plus the time to draw. This time is not in the total.

**Shot data.** A shot has shot data only if the result word of its analysis is ``ok`` or
``partial`` (``DATA_RESULTS``). A shot with the result ``failed``, with a result that was not
written or without a result event has no shot data: it never passes, also when it was fast.

The events of stages 1, 2 and 7 are public events of ``CaptureApp``; the tool takes the time
in its listener (it runs in the core thread). The live analysis has no public event for the
start of a job and for the write of the file. Thus the tool puts a wrapper around two
functions of the ``LiveAnalysis`` object of its own app (``_one``: one job; ``_submit_write``:
the write task). The wrappers take times. The wrapper around ``_one`` also makes the loop of the
simulated controller slower during the job (``quiet_sim``, see "The loop of the simulated
controller"). The product code does not change.

**Not in the time:** the time from a real camera to the computer (the test cameras give the
frame 30 ms and 34 ms after the camera trigger; task V12-T6 measures the full time with the
board), and the time from the event to the screen (see stage 7). Stage 1 is the simulated
controller: the real firmware sends the records later (``REAL_CAPTURE_S``), and the report
tells how much longer the total is probably with the board. The tool also has no user
interface, no tee watcher, no stored calibration and no movement check of the unit (the
report names them).

**The group "slow wedge shots".** A shot is in this group if the club of the source record
is a wedge (``WEDGE_CLUBS``) and the ball speed is below ``SLOW_MARGIN`` (1.05) times the
speed at which two ball images of consecutive flashes touch: the ball diameter divided by the
flash interval of the record (24.4 m/s with 1750 us; with the margin 25.6 m/s). The margin:
the path of the ball is not parallel to the image, and the blur joins ball images that almost
touch. The ball speed is that of the analysis result if it has one (not the speed after a
bounce on the mat), else that of the truth of the synthetic shot. The analysis result does not
tell if the overlap fit ran. The detector
fits such ball images with the overlap fit (vision design, section 7.3, step 12), which takes
more time. The owner accepted this time for now (issue #253): the group is in the report, but
it does not count for the target.

**A marked ball (issue #306).** A source session whose first record has the ball label
``marked`` or ``radar-marked`` (``labels.json``; for example the spin sets ``spin-placed`` and
``spin-nominal`` of ``flopshot-synth sets``) is played as a marked session: the app starts the
session with that ball label and the club of the first record, and before each next shot the
tool sets the club of the next source record (``SetCurrent``, as a person does in the app).
Thus the live analysis runs the spin step with the spin model of the club, as for a real marked
shot. The app makes the warm-up of the spin step itself when the ball label is marked
(``LiveAnalysis.ball_type``, capture app design section 16.1): the tool does not do it. The
mark fields stay in the memory of the worker processes of one session: each marked session
pays the warm-up (``spin_warm_up_s`` of each session; the report also gives the time of the warm-up
in a new process). A plain session is played as before (no ball label, no club label). The
column ``ball`` of each shot and of each session tells ``marked`` or ``plain``; the groups are
the sets, thus a marked set is a group of its own.

**The loop of the simulated controller (issue #325).** The simulated controller runs in the
process of the tool, and its loop runs each 2 ms. Each turn needs the lock of the Python
interpreter that a calculation in the process of the app also uses (the calculation in the worker
processes does not use it). The real app has no simulated controller in its
process. Thus the loop runs each 20 ms while a calculation runs (``quiet_sim``). The measured
effect (a cloud container with Linux and 4 cores, no other work, 22 shots for each number):
the fast loop makes the calculation of a marked shot approximately 60 ms to 150 ms longer. For
a plain shot the measure is not conclusive (its two rounds do not agree). This does not explain
the 0.4 s to 0.8 s of issue #325. A report from before this change contains the effect: the
report has a line that tells the slower loop.

**OpenGolfSim.** The owner starts OpenGolfSim himself as a load on the computer. The tool
sends nothing to it. Only with ``--opengolfsim-send HOST:PORT`` (the host and the port are
mandatory: no default) the OpenGolfSim output of the app is on during the measure: then
OpenGolfSim plays each synthetic shot as a real shot.

**Live against offline (issue #325).** With ``--compare`` the tool does not make the report of
issue #93. It measures the calculation of the same played records live and offline, in turn, in
some variants (``VARIANTS``: the calculation in the process of the app and not in the worker
processes, a pause between two shots, the threads of the app, one BLAS thread, one thread in the
pool of the spin step). Each variant of each round is a new Python
process, thus no variant gets the caches or the threads of another one. The offline variants
use the records that the first live run of the session wrote, and the same functions of
``LiveAnalysis``; they write no file into the session. Each of these processes, also one without an
app, first does the start step of the app that gives OpenCV one thread
(``flopshot.core.startup.warm_up_opencv``, issue #604). The report (``live-compare.md`` and
``live-compare.json``) has the time of the calculation, the times of its parts
(``CalcTimer``), the processor time of the threads of the app and the number of BLAS threads. In
a variant with the worker processes, ``CalcTimer`` runs in the main worker (``WorkerTimer``), and
the processor time of the calculation is that of the two workers.
This mode sends nothing to OpenGolfSim.

This module does not import Qt.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import dataclasses
import json
import math
import os
import platform
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# No OpenCV import here: prepare_environment() must run before anything loads cv2.
from flopshot.cameras import prepare_environment

FORMAT = "flopshot-live-time"
FORMAT_VERSION = 1
#: The first target of issue #93: the shot data less than this time after the impact.
TARGET_S = 2.0
#: The period of the event drain of the user interface (``flopshot.ui.bridge
#: .DRAIN_INTERVAL_MS``; a test compares the two values). Not in the measured time.
UI_DRAIN_MS = 30
#: The default sets, and the default number of shots of each set and distance.
DEFAULT_SETS = ("full-driver", "full-irons", "full-wedges")
DEFAULT_COUNT = 12
DEFAULT_DISTANCES_M = (0.5, 0.7)
#: The clubs of the group "slow wedge shots".
WEDGE_CLUBS = frozenset({"PW", "GW", "SW", "LW"})
BALL_DIAMETER_M = 0.04267
#: The margin of the speed limit of the group "slow wedge shots" (module text).
SLOW_MARGIN = 1.05
SLOW_GROUP = "slow wedge shots"
#: The port of OpenGolfSim. The tool never uses it for its simulated controller.
OPENGOLFSIM_PORT = 3111
#: The stages, in sequence (module text).
STAGES = ("capture", "record", "queue", "read", "analysis", "result", "event")
STAGE_TEXT = {
    "capture": "impact to record complete",
    "record": "record complete to record written",
    "queue": "record written to analysis start (wait)",
    "read": "read the record from the disk",
    "analysis": "calculation (duration_ms)",
    "result": "calculation end to analysis.json written",
    "event": "analysis.json written to the event AnalysisWritten",
}
#: The longest wait for the results of the last shots after the player ended (seconds).
END_WAIT_S = 120.0
REPORT_MD = "live-time.md"
REPORT_JSON = "live-time.json"
REPORT_CSV = "live-time.csv"
#: The result words of an analysis that has values: the shot has shot data.
DATA_RESULTS = frozenset({"ok", "partial"})
#: The result word of the tool for a result that the app did not write.
NOT_WRITTEN = "not written"
#: The verdict words of a group and of the report (the legend of the report explains them).
PASS = "PASS"
ABOVE_TARGET = "ABOVE TARGET"
WITHOUT_DATA = "SHOTS WITHOUT SHOT DATA"
NO_DATA = "NO SHOT DATA"
NO_COUNTED = "NO COUNTED SHOT"
#: The time from the impact to the ``shot_end`` record with the real controller, seconds
#: (an estimate: capture app design, section 7.1; a test compares it with the document).
REAL_CAPTURE_S = (0.2, 0.5)
#: The longest error text of one shot in the report (characters).
ERROR_TEXT_MAX = 160

Say = Callable[[str], None]


class LiveTimeError(Exception):
    """The time test cannot run. The text tells why."""


# ---------------------------------------------------------------- one shot


@dataclass(slots=True)
class ShotTimes:
    """The times of one played shot (``time.perf_counter_ns()``; None: not seen)."""

    session: str
    set_name: str
    distance_m: float | None
    number: int
    source_record: int
    club: str | None
    flashes: int
    flash_interval_us: int | None
    truth_speed_mps: float | None
    impact_from: str
    first_of_session: bool
    impact_ns: int
    trigger_ns: int
    started_ns: int
    complete_ns: int | None = None
    written_ns: int | None = None
    #: Jobs of the live analysis that waited or ran when this record was written.
    jobs_before: int | None = None
    job_ns: int | None = None
    submit_ns: int | None = None
    file_ns: int | None = None
    event_ns: int | None = None
    verdict: str | None = None
    result: str | None = None
    duration_ms: int | None = None
    ball_speed_mps: float | None = None
    speed_from: str | None = None
    #: ``created_utc`` minus ``times.impact_utc`` of ``analysis.json`` (ms), else None.
    file_ms: float | None = None
    versions: dict[str, Any] = field(default_factory=dict)
    #: Why the shot has no values: ``error`` of ``analysis.json``, or the text of the app
    #: for a result that was not written.
    error: str | None = None
    #: The cause of a halt of the played shot (the strobe was stopped or not armed), else None.
    halt: str | None = None
    #: ``marked`` (a marked session: module text) or ``plain``.
    ball: str = "plain"

    @property
    def complete(self) -> bool:
        """True if each stage was seen."""
        return None not in (
            self.complete_ns,
            self.written_ns,
            self.job_ns,
            self.submit_ns,
            self.file_ns,
            self.event_ns,
        )

    def marks_ns(self) -> list[int] | None:
        """The 8 times that limit the 7 stages, or None if a stage was not seen."""
        if not self.complete:
            return None
        assert self.job_ns is not None and self.submit_ns is not None
        duration_ns = (self.duration_ms or 0) * 1_000_000
        # duration_ms is rounded to 1 ms: the start of the calculation is not before the job.
        calc_ns = max(self.job_ns, self.submit_ns - duration_ns)
        return [
            self.impact_ns,
            self.complete_ns,  # type: ignore[list-item]
            self.written_ns,  # type: ignore[list-item]
            self.job_ns,
            calc_ns,
            self.submit_ns,
            self.file_ns,  # type: ignore[list-item]
            self.event_ns,  # type: ignore[list-item]
        ]

    def stages_ms(self) -> dict[str, float] | None:
        marks = self.marks_ns()
        if marks is None:
            return None
        return {
            name: (b - a) / 1e6 for name, a, b in zip(STAGES, marks[:-1], marks[1:], strict=True)
        }

    def total_ns(self) -> int | None:
        return None if self.event_ns is None else self.event_ns - self.impact_ns

    def total_ms(self) -> float | None:
        total = self.total_ns()
        return None if total is None else total / 1e6

    def no_data_reason(self) -> str | None:
        """Why the shot has no shot data (module text), or None if it has shot data."""
        if self.event_ns is None:
            return "no result event"
        if self.result == NOT_WRITTEN:
            return "the result was not written"
        if self.result == "failed":
            return "the analysis failed"
        if self.result not in DATA_RESULTS:
            return f"the result word is {self.result}"
        return None


def at_or_above_target(total_ns: int | None, target_s: float) -> bool:
    """True if a total time is the target or more. The target of the issue is "less than":
    exactly the target does not pass. The time is not rounded. This is the only comparison
    with the target: the group count and the list of the report use it through the field
    ``above_target`` of the shot row."""
    return total_ns is not None and total_ns >= round(target_s * 1e9)


def overlap_speed_mps(flash_interval_us: int | None) -> float | None:
    """The ball speed below which two ball images of consecutive flashes touch."""
    if not flash_interval_us or flash_interval_us <= 0:
        return None
    return BALL_DIAMETER_M / (flash_interval_us * 1e-6)


def is_slow_wedge(
    club: str | None,
    speed_mps: float | None,
    flash_interval_us: int | None,
    slow_speed_mps: float | None = None,
) -> bool:
    """The rule of the group "slow wedge shots" (module text). ``slow_speed_mps``: another
    speed limit (the option ``--slow-speed``)."""
    limit = slow_speed_mps
    if limit is None:
        touch = overlap_speed_mps(flash_interval_us)
        limit = None if touch is None else SLOW_MARGIN * touch
    if club not in WEDGE_CLUBS or speed_mps is None or limit is None:
        return False
    return speed_mps < limit


def group_of(shot: ShotTimes, slow_speed_mps: float | None = None) -> str:
    """The group of a shot in the report: "slow wedge shots", else the name of its set."""
    if is_slow_wedge(shot.club, shot.ball_speed_mps, shot.flash_interval_us, slow_speed_mps):
        return SLOW_GROUP
    return shot.set_name


def percentile(values: Sequence[float], q: float) -> float:
    """The percentile ``q`` (0 to 100) with linear interpolation between the sorted values."""
    if not values:
        raise ValueError("no values")
    data = sorted(values)
    pos = (len(data) - 1) * q / 100.0
    low = math.floor(pos)
    high = min(low + 1, len(data) - 1)
    return data[low] + (data[high] - data[low]) * (pos - low)


def _stats(values: Sequence[float]) -> dict[str, float | int] | None:
    if not values:
        return None
    return {
        "n": len(values),
        "median_ms": round(percentile(values, 50), 1),
        "p90_ms": round(percentile(values, 90), 1),
        "largest_ms": round(max(values), 1),
    }


# ---------------------------------------------------------------- the simulated controller


#: The period of the loop of the simulated controller during a calculation, seconds
#: (``quiet_sim``). The usual period is 2 ms (``flopshot.sim.controller``).
QUIET_TICK_S = 0.02


@contextlib.contextmanager
def quiet_sim(controller: Any) -> Iterator[None]:
    """In the ``with`` block (a calculation) the loop of the simulated controller runs each
    ``QUIET_TICK_S``. Its usual loop needs the lock of the Python interpreter each 2 ms and
    makes the calculation of a marked shot a little longer (module text: the measured size). The
    real app has no simulated controller in its process, thus this time must not be in the
    result. A shot that starts
    during the calculation of the shot before can start up to ``QUIET_TICK_S`` later; its impact
    time moves with it. ``controller``: None: nothing to do."""
    if controller is None:
        yield
        return
    before = controller._tick_s
    controller._tick_s = max(before, QUIET_TICK_S)
    try:
        yield
    finally:
        controller._tick_s = before


# ---------------------------------------------------------------- the probe of one session


class Probe:
    """The listener of the core and the wrappers of the live analysis for one played
    session. The listener runs in the core thread: it only takes times."""

    def __init__(self, session: str, set_name: str, distance_m: float | None) -> None:
        self.session = session
        self.set_name = set_name
        self.distance_m = distance_m
        self.shots: dict[int, ShotTimes] = {}
        self.messages: list[tuple[str, str, str]] = []  # warnings and errors of the app
        self.shot_ids: dict[int, int] = {}  # record number -> shot_id of the controller
        self.player: Any = None
        self.sim_clock: Any = None
        self.analysis: Any = None
        self.ball = "plain"  # "marked" for a marked session (module text)
        #: The simulated controller whose loop is slower during a calculation (``quiet_sim``).
        self.controller: Any = None

    # --- set-up

    def bind(self, app: Any, player: Any, sim_clock: Any) -> None:
        """After ``app.start()``: the player, the clock of the simulated controller, and the
        wrappers of the live analysis of this app object (module text)."""
        self.player = player
        self.sim_clock = sim_clock
        analysis = app.core.analysis if app.core is not None else None
        if analysis is None:
            raise LiveTimeError("the app has no live analysis")
        for name in ("_one", "_submit_write"):
            if not callable(getattr(analysis, name, None)):
                raise LiveTimeError(
                    f"LiveAnalysis has no function {name}: the time test must change with "
                    "flopshot.core.analysis"
                )
        self.analysis = analysis
        one, submit_write = analysis._one, analysis._submit_write

        def timed_one(job: Any) -> None:
            shot = self.shots.get(job.number)
            if shot is not None:
                shot.job_ns = time.perf_counter_ns()
            with quiet_sim(self.controller):
                one(job)

        def timed_submit(fn: Callable[[], Any], *, name: str) -> None:
            from flopshot.core.analysis import task_number

            shot = self.shots.get(task_number(name) or -1)
            if shot is None:
                submit_write(fn, name=name)
                return
            shot.submit_ns = time.perf_counter_ns()

            def timed_write() -> Any:
                try:
                    return fn()
                finally:
                    shot.file_ns = time.perf_counter_ns()

            submit_write(timed_write, name=name)

        analysis._one = timed_one
        analysis._submit_write = timed_submit

    # --- the listener (core thread)

    def __call__(self, event: object) -> None:
        from flopshot.core import outputs as out
        from flopshot.dataset.shotdata import BALL_BOUNCED

        now = time.perf_counter_ns()
        if isinstance(event, out.ShotStarted):
            self._started(event, now)
        elif isinstance(event, out.RecordCompleted):
            shot = self.shots.get(event.number) if event.kind == "shot" else None
            if shot is not None:
                shot.complete_ns = now
                shot.verdict = event.verdict
        elif isinstance(event, out.RecordWritten):
            shot = self.shots.get(event.number if event.number is not None else -1)
            if shot is not None and event.ok and event.kind == "shot":
                shot.written_ns = now
                # The core gives the record to the analysis after this event: the number of
                # the jobs before it tells if this shot must wait.
                shot.jobs_before = self.analysis.waiting if self.analysis is not None else None
        elif isinstance(event, out.AnalysisWritten):
            shot = self.shots.get(event.number)
            if shot is not None and shot.event_ns is None:
                shot.event_ns = now
                shot.result = event.result if event.ok else NOT_WRITTEN
                if not event.ok:
                    shot.error = event.text
                shot.duration_ms = event.duration_ms
                speed = event.shot.get("ball_speed_mps") if event.ok else None
                if BALL_BOUNCED in event.flags:
                    speed = None  # the speed after the bounce, not that of the shot
                if isinstance(speed, Mapping) and speed.get("status") != "none":
                    value = speed.get("value")
                    if isinstance(value, int | float) and not isinstance(value, bool):
                        shot.ball_speed_mps = float(value)
                        shot.speed_from = "analysis"
                if shot.ball_speed_mps is None and shot.truth_speed_mps is not None:
                    shot.ball_speed_mps = shot.truth_speed_mps
                    shot.speed_from = "truth"
        elif isinstance(event, out.Message) and event.level in ("warning", "error"):
            self.messages.append((event.level, event.source, event.text))

    def _started(self, event: Any, now: int) -> None:
        if event.shot_id is None or self.player is None:
            return
        played = self.player.played_shot(event.shot_id)
        if played is None:
            return
        truth = played.source.truth or {}
        times = truth.get("times") or {}
        impact_us, impact_from = times.get("impact_us"), "impact_us"
        if impact_us is None:
            impact_us, impact_from = times.get("launch_us"), "launch_us"
        if impact_us is None:  # no time of the ball in the truth: the trigger of the controller
            impact_us, impact_from = played.source.trigger_us, "trigger_us"
        to_ns = self.sim_clock.to_perf_ns
        flash = [int(v) for v in played.records[0].get("flash_us") or ()]
        gaps = [b - a for a, b in zip(flash, flash[1:], strict=False) if b > a]
        speed = (truth.get("shot") or {}).get("ball_speed_mps")
        self.shot_ids[event.number] = event.shot_id
        self.shots[event.number] = ShotTimes(
            session=self.session,
            set_name=self.set_name,
            distance_m=self.distance_m,
            number=event.number,
            source_record=played.source.number,
            club=_source_club(played.source.path),
            flashes=len(flash),
            flash_interval_us=min(gaps) if gaps else None,
            truth_speed_mps=float(speed) if isinstance(speed, int | float) else None,
            impact_from=impact_from,
            first_of_session=not self.shots,
            ball=self.ball,
            impact_ns=to_ns(round(float(impact_us)) + played.offset_us),
            trigger_ns=to_ns(played.trigger_us),
            started_ns=now,
        )

    # --- after the session

    def results_open(self) -> int:
        """Shots that the core completed and whose event ``AnalysisWritten`` did not come."""
        return sum(1 for s in self.shots.values() if s.event_ns is None)

    def read_halts(self) -> None:
        """Ask the player for each played shot that the controller halted (a ``stop`` or a
        ``disarm`` of the app, for example because the strobe was not armed)."""
        if self.player is None:
            return
        for number, shot in self.shots.items():
            played = self.player.played_shot(self.shot_ids.get(number, -1))
            halt = getattr(played, "halt", None)
            if halt is not None:
                fired = bool(getattr(played, "flashes_fired", True))
                shot.halt = f"{halt.cause}" + ("" if fired else ", before the first flash")

    def read_files(self, folder: Path) -> None:
        """Read ``analysis.json`` of each record: the time check of the file, the versions
        and the error text of a failed result."""
        from flopshot.storage.names import SHOT, record_path

        for shot in self.shots.values():
            path = record_path(folder, shot.number, SHOT) / "analysis.json"
            try:
                obj = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            times = obj.get("times") if isinstance(obj.get("times"), Mapping) else {}
            created, impact = _utc(obj.get("created_utc")), _utc(times.get("impact_utc"))
            if created is not None and impact is not None:
                shot.file_ms = round((created - impact).total_seconds() * 1000.0, 3)
            if obj.get("result") == "failed" and isinstance(obj.get("error"), str):
                shot.error = obj["error"]
            shot.versions = {
                key: obj.get(key)
                for key in (
                    "analysis_version",
                    "settings_version",
                    "detector",
                    "detector_version",
                    "calibration_id",
                )
            }


def _utc(text: Any) -> datetime | None:
    if not isinstance(text, str):
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _source_label(record_dir: Path, name: str) -> str | None:
    """The label ``name`` of the source record (``labels.json``), else None."""
    try:
        obj = json.loads((Path(record_dir) / "labels.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = obj.get(name) if isinstance(obj, dict) else None
    return value if isinstance(value, str) else None


def _source_club(record_dir: Path) -> str | None:
    """The club label of the source record (``labels.json``), else None."""
    return _source_label(record_dir, "club")


def marked_ball(records: Sequence[Any]) -> str | None:
    """The ball label of a marked source session (module text): the label of its first
    record if it is a marked ball type, else None (a plain session)."""
    from flopshot.storage.model import MARKED_BALL_TYPES

    if not records:
        return None
    ball = _source_label(records[0].path, "ball")
    return ball if ball in MARKED_BALL_TYPES else None


class ClubFeeder:
    """A listener of the core for a marked session (module text): at the start of a shot it
    sets the club of the next source record as the current club of the app (``SetCurrent``).
    It runs in the core thread and only queues a command; the clubs are read before the
    session starts."""

    def __init__(self, player: Any, clubs: Sequence[str | None]) -> None:
        self.player = player
        self.clubs = list(clubs)
        self.index = {r.number: k for k, r in enumerate(player.source.records)}
        self.app: Any = None
        self.sent: list[str | None] = []  # the clubs that were set (tests)

    def bind(self, app: Any) -> None:
        self.app = app

    def __call__(self, event: object) -> None:
        from flopshot.core import commands as cmd
        from flopshot.core import outputs as out

        if not isinstance(event, out.ShotStarted) or event.shot_id is None or self.app is None:
            return
        played = self.player.played_shot(event.shot_id)
        k = None if played is None else self.index.get(played.source.number)
        if k is None or k + 1 >= len(self.clubs):
            return
        club = self.clubs[k + 1]
        self.app.command(cmd.SetCurrent("club", club))
        self.sent.append(club)


# ---------------------------------------------------------------- the computer


def _processor_name() -> str:
    try:
        if sys.platform == "win32":
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
            )
            with key:
                return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
        if sys.platform.startswith("linux"):
            for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
                if line.lower().startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return platform.processor() or platform.machine() or "not known"


def _memory_gb() -> float | None:
    try:
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = Status()
            status.dwLength = ctypes.sizeof(Status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
                return round(status.ullTotalPhys / 2**30, 1)
            return None
        if sys.platform.startswith("linux"):
            for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                if line.startswith("MemTotal:"):
                    return round(int(line.split()[1]) / 2**20, 1)
    except Exception:
        pass
    return None


def cpu_times() -> tuple[float, float] | None:
    """The processor time of the computer since its start: (idle, total), in any unit. None
    if the platform does not give it. Two calls give the load between them."""
    try:
        if sys.platform == "win32":
            import ctypes

            idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
            ok = ctypes.windll.kernel32.GetSystemTimes(  # type: ignore[attr-defined]
                ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
            )
            if not ok:
                return None
            # The kernel time of Windows includes the idle time.
            return float(idle.value), float(kernel.value + user.value)
        if sys.platform.startswith("linux"):
            parts = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0].split()[1:]
            values = [float(v) for v in parts]
            return values[3] + (values[4] if len(values) > 4 else 0.0), sum(values[:8])
    except Exception:
        pass
    return None


def cpu_load_percent(before: tuple[float, float] | None, after: tuple[float, float] | None) -> Any:
    """The load of all the processor cores between two ``cpu_times`` values, in percent."""
    if before is None or after is None or after[1] <= before[1]:
        return None
    busy = 1.0 - (after[0] - before[0]) / (after[1] - before[1])
    return round(100.0 * min(1.0, max(0.0, busy)), 1)


def _commit() -> str | None:
    """The git commit of the code (with "+changes" if files are changed), else None."""
    here = Path(__file__).resolve().parent
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=here, capture_output=True, text=True, timeout=10
        )
        if head.returncode != 0:
            return None
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=here,
            capture_output=True,
            text=True,
            timeout=10,
        )
        changed = dirty.returncode == 0 and bool(dirty.stdout.strip())
        return head.stdout.strip() + (" +changes" if changed else "")
    except (OSError, subprocess.SubprocessError):
        return None


def computer_info() -> dict[str, Any]:
    """The computer, without a user name, a host name or a path."""
    return {
        "processor": _processor_name(),
        "cores": os.cpu_count(),
        "memory_gb": _memory_gb(),
        "system": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "python": platform.python_version(),
    }


#: The modules that the live analysis loads at the start of a session.
ANALYSIS_MODULES = (
    "flopshot.analysis.detect",
    "flopshot.analysis.pipeline",
    "flopshot.analysis.result",
    "flopshot.synth.calibration",
)


def spin_warm_up_s() -> float | None:
    """The time of the warm-up of the spin step of a marked ball in a new Python process
    (``flopshot.analysis.spin.warm_up``: the mark fields and the grid; seconds), else None. It
    does not contain the time to load the code."""
    code = "from flopshot.analysis.spin import warm_up; print(warm_up())"
    try:
        done = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, timeout=300
        )
        return round(float(done.stdout.strip().splitlines()[-1]), 2)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def analysis_load_s() -> float | None:
    """The time to load the analysis code in a new Python process (seconds), else None.

    The app and its worker processes load this code at the start of a session. A shot that comes
    before they are ready waits for them (stage 5 of the first shot)."""
    code = (
        "import time; t = time.perf_counter(); import "
        + ", ".join(ANALYSIS_MODULES)
        + "; print(time.perf_counter() - t)"
    )
    try:
        done = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, timeout=120
        )
        return round(float(done.stdout.strip().splitlines()[-1]), 2)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


# ---------------------------------------------------------------- the sessions to play


@dataclass(frozen=True, slots=True)
class PlaySource:
    """One synthetic session to play."""

    folder: Path
    set_name: str | None = None
    distance_m: float | None = None


def parse_sets(values: Sequence[str] | None, count: int) -> list[tuple[str, int]]:
    """``--set NAME[:COUNT]`` (more than one: the option again, or with commas)."""
    names = [n.strip() for v in values or DEFAULT_SETS for n in v.split(",") if n.strip()]
    out: list[tuple[str, int]] = []
    for text in names:
        name, _, number = text.partition(":")
        try:
            n = int(number) if number else count
        except ValueError:
            raise LiveTimeError(f"--set {text}: the count is not a number") from None
        if n < 1:
            raise LiveTimeError(f"--set {text}: the count must be 1 or more")
        out.append((name, n))
    return out


def make_sets(
    cache: Path,
    sets: Sequence[tuple[str, int]],
    *,
    distances: Sequence[float],
    profile: str,
    size: str,
    workers: int,
    say: Say,
) -> list[PlaySource]:
    """The sessions of the sets, made with the code of ``flopshot-synth sets``. A session
    that the index of the cache folder has is not made again. The folder of a count ``N`` is
    ``<cache>/<size>-<N>``: the same layout as ``flopshot-synth sets <folder> --count N``."""
    from flopshot.storage.names import sanitise_name
    from flopshot.synth.parallel import RenderPool
    from flopshot.synth.sets.build import INDEX_FILE, jobs, write_job
    from flopshot.synth.sets.manifest import add_to_index, index_entry, read_json

    out: list[PlaySource] = []
    pool = RenderPool(workers) if workers > 1 else None
    try:
        for name, count in sets:
            root = Path(cache) / f"{size}-{count}"
            try:
                todo = jobs(
                    sets=[name], profiles=[profile], distances=distances, size=size, count=count
                )
            except ValueError as exc:
                raise LiveTimeError(str(exc)) from exc
            for job in todo:
                index = read_json(root / INDEX_FILE).get("sessions") or {}
                old = index.get(job.key)
                folder = root / str(old.get("folder", "")) if old is not None else None
                if folder is None or not folder.is_dir() or old.get("count") != count:
                    # The storage makes the folder name of a session from its name
                    # (``<date>_<time>_<sanitise_name(name)>``).
                    tail = "_" + sanitise_name(job.name)
                    parent = job.folder(root)
                    stale = sorted(
                        p
                        for p in (parent.iterdir() if parent.is_dir() else ())
                        if p.is_dir() and p.name.endswith(tail)
                    )
                    if stale:
                        where = (parent / stale[0].name).relative_to(Path(cache)).as_posix()
                        raise LiveTimeError(
                            f"the folder of the sets has a session {job.name} that is not in "
                            "its index (a stopped run?). Remove that session folder (in the "
                            f"folder of the sets: {where}), then start again."
                        )
                    say(f"Render {job.name}: {count} shots ...")
                    t0 = time.perf_counter()
                    session = write_job(job, root, pool=pool)
                    dt = time.perf_counter() - t0
                    add_to_index(root, job.key, index_entry(job, root, session.folder, dt))
                    folder = Path(session.folder)
                    say(f"Render {job.name}: done in {dt:.0f} s.")
                else:
                    say(f"{job.name}: {count} shots, from the folder of the sets.")
                out.append(PlaySource(folder, name, float(job.distance_m)))
    finally:
        if pool is not None:
            pool.close()
    return out


def find_sessions(folders: Iterable[Path]) -> list[PlaySource]:
    """The session folders in ``folders`` (a session folder, or a folder with session
    folders at any depth), sorted by path."""
    found: list[Path] = []
    for folder in folders:
        folder = Path(folder)
        if (folder / "session.json").is_file():
            found.append(folder)
        elif folder.is_dir():
            found.extend(sorted(p.parent for p in folder.rglob("session.json")))
        else:
            raise LiveTimeError(f"--sessions: {folder.name} is not a folder")
    if not found:
        raise LiveTimeError("--sessions: no session folder (session.json) was found")
    return [PlaySource(p) for p in found]


def _records_of(folder: Path) -> list[Any]:
    """The shot record folders of a session, sorted (objects with ``path``), for
    ``marked_ball``."""
    from types import SimpleNamespace

    try:
        names = sorted(p for p in (Path(folder) / "records").iterdir() if p.is_dir())
    except OSError:
        return []
    return [SimpleNamespace(path=p) for p in names if (p / "labels.json").is_file()]


def planned_shots(source: PlaySource) -> int:
    """The shot records of a session to play (the folders of its ``records`` folder)."""
    from flopshot.storage.names import SHOT, parse_record_folder

    try:
        names = [p.name for p in (Path(source.folder) / "records").iterdir()]
    except OSError:
        return 0
    parsed = [parse_record_folder(name) for name in names]
    return sum(1 for r in parsed if r is not None and r.kind == SHOT and not r.partial)


def check_output_disk(output: Path, usage: Any = None) -> None:
    """Stop if the disk of the output folder (the played sessions are written there) has less
    free space than the limit under which the app does not arm the strobe
    (``flopshot.storage.disk``): the app then halts each played shot, and no shot has shot
    data. ``usage``: a function like ``shutil.disk_usage`` (tests)."""
    from flopshot.storage.disk import GB, NO_ARM_FREE_BYTES, check_free_space

    try:
        status = check_free_space(Path(output), usage)
    except OSError as exc:
        raise LiveTimeError(
            f"the free space of the disk of the output folder is not known: {type(exc).__name__}"
        ) from exc
    if not status.can_arm:
        raise LiveTimeError(
            f"the disk of the output folder has {status.free_gb:.1f} GB free. The app does not "
            f"arm the strobe with less than {NO_ARM_FREE_BYTES / GB:g} GB: each played shot "
            "would be halted and would have no shot data. Make space on the disk, or give "
            "another folder with --output."
        )


def check_sim_port(port: int) -> int:
    """The port of the simulated controller (the system gave it). The tool never connects to
    the port of OpenGolfSim on its own: that port is refused."""
    if int(port) == OPENGOLFSIM_PORT:
        raise LiveTimeError("the simulated controller got the port of OpenGolfSim: start again")
    return int(port)


# ---------------------------------------------------------------- play one session


def play_session(
    source: PlaySource,
    data_root: Path,
    *,
    every_s: float | None,
    speed: float,
    opengolfsim: tuple[str, int] | None,
    say: Say,
    end_wait_s: float = END_WAIT_S,
    quiet: bool = True,
    workers: bool | None = None,
    on_analysis: Callable[[Any], None] | None = None,
) -> tuple[Probe, dict[str, Any]]:
    """Play one synthetic session as live shots and measure each shot. The path is that of
    ``flopshot-record --sim --play`` (``flopshot.runner.cli``), with the live analysis on.

    ``quiet``: the loop of the simulated controller is slower during a calculation
    (``quiet_sim``). ``workers``: the live analysis calculates in its worker processes (None: as
    the app). ``on_analysis`` gets the ``LiveAnalysis`` object before the first shot.

    Ctrl+C or an error during the play does not lose the shots: the function ends the session
    of the app, stops the simulated controller and returns the shots that it has. Then
    ``stopped`` of the information tells the cause (None for a complete session)."""
    from flopshot.core.app import CaptureApp, SessionParams
    from flopshot.core.config import CoreConfig
    from flopshot.link.transport import TcpTransport
    from flopshot.runner.play import PlayError, TruthWriter, load_player, played_params
    from flopshot.runner.simulate import make_sim_setup

    try:
        player = load_player(source.folder, every_s=every_s, speed=speed)
    except PlayError as exc:
        raise LiveTimeError(f"the session cannot be played: {exc}") from exc
    mark_set = str(player.source.mark.get("set") or player.source.name)
    set_name = source.set_name or mark_set
    distance = source.distance_m
    if distance is None:
        truth = player.source.records[0].truth or {}
        value = (truth.get("geometry") or {}).get("distance_m")
        distance = float(value) if isinstance(value, int | float) else None
    first = player.source.records[0].images["a"]
    info: dict[str, Any] = {
        "session": player.source.name,
        "set": mark_set,
        "distance_m": distance,
        "records": player.count,
        "width": int(first[2]),
        "height": int(first[3]),
    }
    probe = Probe(player.source.name, set_name, distance)
    truth_writer = TruthWriter(player)
    ball = marked_ball(player.source.records)
    feeder = None
    if ball is not None:
        probe.ball = "marked"
        feeder = ClubFeeder(player, [_source_club(r.path) for r in player.source.records])
    info["ball"] = probe.ball
    sim = make_sim_setup(player=player)
    app = None
    folder: Path | None = None
    stopped: str | None = None
    said = 0
    load_before = cpu_times()
    process_before = time.process_time()
    wall_before = time.perf_counter()
    try:
        port = check_sim_port(sim.server.port)
        ogs_config = None
        if opengolfsim is not None:
            from flopshot.output.integration import OpenGolfSimConfig
            from flopshot.output.shotvalues import SPIN_IF_NONE_DEFAULT

            # The played records have no club label: send the default spin, so that
            # OpenGolfSim gets each shot. The option --opengolfsim-send is the permission of
            # the user to send the played shots (issue #425).
            ogs_config = OpenGolfSimConfig(
                enabled=True,
                host=opengolfsim[0],
                port=opengolfsim[1],
                spin_if_none=SPIN_IF_NONE_DEFAULT,
                send_played=True,
            )
        params = played_params(SessionParams(f"live-time-{player.source.name}", data_root), player)
        if ogs_config is not None:  # the output needs OpenGolfSim mode (issue #140)
            params = dataclasses.replace(params, mode="opengolfsim")
        if feeder is not None:
            params = dataclasses.replace(params, club=feeder.clubs[0], ball=ball)
        app = CaptureApp(
            params,
            TcpTransport("127.0.0.1", port),
            sim.cameras,
            config=CoreConfig(live_analysis_workers=workers),
            listeners=[probe, truth_writer] + ([feeder] if feeder is not None else []),
            opengolfsim=ogs_config,
            live_analysis=True,
        )
        truth_writer.bind(app)
        if feeder is not None:
            feeder.bind(app)
        app.start()
        assert app.session is not None
        folder = Path(app.session.folder)
        probe.controller = sim.server.controller if quiet else None
        probe.bind(app, player, sim.server.controller.clock)
        if on_analysis is not None:
            on_analysis(probe.analysis)
        done_at: float | None = None
        while True:
            time.sleep(0.05)
            sim.server.controller.test_ready()  # simulator only: see sim/controller.py
            for shot in list(probe.shots.values())[said:]:
                if shot.event_ns is None:
                    break  # the lines stay in the sequence of the shots
                said += 1
                say(_shot_line(shot))
            now = time.monotonic()
            if player.done.is_set() and done_at is None:
                done_at = now
            if done_at is None:
                continue
            all_seen = len(probe.shots) >= player.sent and probe.results_open() == 0
            if all_seen or now - done_at > end_wait_s:
                break
    except KeyboardInterrupt:
        # The shots that were measured go into the report: end the session, then return.
        stopped = "Ctrl+C"
    except LiveTimeError as exc:
        stopped = f"error: {_one_line(str(exc))}"
    except Exception as exc:
        stopped = f"error: {_one_line(f'{type(exc).__name__}: {exc}')}"
    finally:
        try:
            if app is not None and app.core is not None:
                app.end()
        except KeyboardInterrupt:
            stopped = stopped or "Ctrl+C at the end of the session"
        finally:
            sim.close()
    for shot in list(probe.shots.values())[said:]:
        say(_shot_line(shot))
    probe.read_halts()
    if folder is not None:
        probe.read_files(folder)
    wall = max(time.perf_counter() - wall_before, 1e-9)
    halted = sum(1 for shot in probe.shots.values() if shot.halt is not None)
    messages = [f"{level} {source}: {text}" for level, source, text in probe.messages]
    if halted:
        messages.append(
            f"error live-time: the app halted {halted} of {len(probe.shots)} played shots (a "
            "stop or a disarm: the strobe was not armed, or the app stopped it). A shot that "
            "is halted before its last flash does not have each ball image."
        )
    analysis = probe.analysis
    warm = getattr(analysis, "warm_up_thread", None)
    if warm is not None:
        warm.join(timeout=60.0)  # it ends long before the session (module text)
    info.update(
        {
            "spin_warm_up_s": None
            if getattr(analysis, "warm_up_s", None) is None
            else round(float(analysis.warm_up_s), 2),
            "played": len(probe.shots),
            "halted": halted,
            "stopped": stopped,
            "seconds": round(wall, 1),
            "computer_load_percent": cpu_load_percent(load_before, cpu_times()),
            # The processor time of this process, as a part of one core.
            "process_cores": round((time.process_time() - process_before) / wall, 2),
            # The same for the calculations in the worker processes of the live analysis.
            "workers_cores": round(getattr(analysis, "workers_cpu_s", 0.0) / wall, 2),
            "end_errors": list(app.end_errors) if app is not None else [],
            "messages": messages,
        }
    )
    return probe, info


def _one_line(text: str, limit: int = 300) -> str:
    """A text on one line, with a limit of its length."""
    line = " ".join(str(text).split())
    return line if len(line) <= limit else line[: limit - 3] + "..."


def _shot_line(shot: ShotTimes) -> str:
    total = shot.total_ms()
    speed = f"{shot.ball_speed_mps:.1f} m/s" if shot.ball_speed_mps is not None else "- m/s"
    time_text = (
        f"{total / 1000:.2f} s (analysis {(shot.duration_ms or 0) / 1000:.2f} s)"
        if total is not None
        else "no result"
    )
    return (
        f"  #{shot.number:04d} {shot.club or '-':3} {speed:>9}  {shot.result or '-':8} {time_text}"
    )


# ---------------------------------------------------------------- the report


def shot_row(
    shot: ShotTimes, slow_speed_mps: float | None, target_s: float = TARGET_S
) -> dict[str, Any]:
    """One row of the JSON and CSV output. Times are milliseconds after the impact."""
    stages = shot.stages_ms()
    total = shot.total_ms()
    reason = shot.no_data_reason()

    def after(ns: int | None) -> float | None:
        return None if ns is None else round((ns - shot.impact_ns) / 1e6, 3)

    row: dict[str, Any] = {
        "group": group_of(shot, slow_speed_mps),
        "set": shot.set_name,
        "distance_m": shot.distance_m,
        "session": shot.session,
        "record": shot.number,
        "source_record": shot.source_record,
        "club": shot.club,
        "ball_speed_mps": None if shot.ball_speed_mps is None else round(shot.ball_speed_mps, 2),
        "speed_from": shot.speed_from,
        "flashes": shot.flashes,
        "flash_interval_us": shot.flash_interval_us,
        "result": shot.result,
        "shot_data": reason is None,
        "no_data_reason": reason,
        "error": None if shot.error is None else _one_line(shot.error, ERROR_TEXT_MAX),
        "halt": shot.halt,
        "verdict": shot.verdict,
        "first_of_session": shot.first_of_session,
        "ball": shot.ball,
        "jobs_before": shot.jobs_before,
        "impact_from": shot.impact_from,
        "total_ms": None if total is None else round(total, 3),
        # From the time that is not rounded (None: the shot has no result event).
        "above_target": None if total is None else at_or_above_target(shot.total_ns(), target_s),
    }
    for name in STAGES:
        row[f"{name}_ms"] = None if stages is None else round(stages[name], 3)
    row.update(
        {
            "duration_ms": shot.duration_ms,
            "trigger_at_ms": after(shot.trigger_ns),
            "shot_record_at_ms": after(shot.started_ns),
            "complete_at_ms": after(shot.complete_ns),
            "written_at_ms": after(shot.written_ns),
            "job_at_ms": after(shot.job_ns),
            "calculation_end_at_ms": after(shot.submit_ns),
            "file_at_ms": after(shot.file_ns),
            "event_at_ms": after(shot.event_ns),
            "file_created_minus_impact_utc_ms": shot.file_ms,
        }
    )
    return row


def group_summary(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The numbers of one group: each stage and the total of the shots with shot data, the
    result words, the shots without shot data, the shots at the target or more, and the
    verdict. A group passes only if each of its shots has shot data below the target."""
    data = [r for r in rows if r["shot_data"]]
    no_data = [r for r in rows if not r["shot_data"]]
    measured = [r for r in data if r["capture_ms"] is not None]
    above = [r for r in rows if r["above_target"]]
    words: dict[str, int] = {}
    for r in rows:
        word = str(r["result"] or "no result")
        words[word] = words.get(word, 0) + 1
    if not data:
        verdict = NO_DATA
    elif no_data:
        verdict = WITHOUT_DATA
    elif above:
        verdict = ABOVE_TARGET
    else:
        verdict = PASS
    return {
        "shots": len(rows),
        "shot_data": len(data),
        "no_shot_data": len(no_data),
        "measured": len(measured),
        "results": dict(sorted(words.items())),
        "stages": {name: _stats([r[f"{name}_ms"] for r in measured]) for name in STAGES},
        "total": _stats([r["total_ms"] for r in data]),
        "above_target": len(above),
        "verdict": verdict,
    }


def report_verdict(groups: Mapping[str, Mapping[str, Any]]) -> str:
    """The result word of the report, from the groups that count (not the slow wedge
    shots)."""
    counted = [g for n, g in groups.items() if n != SLOW_GROUP]
    if not counted:
        return NO_COUNTED
    if all(g["verdict"] == NO_DATA for g in counted):
        return NO_DATA
    if any(g["no_shot_data"] for g in counted):
        return WITHOUT_DATA
    if any(g["above_target"] for g in counted):
        return ABOVE_TARGET
    return PASS


def exit_code(report: Mapping[str, Any]) -> int:
    """The exit code that the report gives: 1 if the run was stopped, or if a shot that
    counts has no shot data (or no shot counts). A time above the target does not change the
    exit code: the report tells it."""
    if report.get("stopped") is not None:
        return 1
    return 1 if report["verdict"] in (NO_DATA, WITHOUT_DATA, NO_COUNTED) else 0


def real_controller(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Stage 1 of this run (simulated controller) against the estimate for the real
    controller (``REAL_CAPTURE_S``): how much longer the total is probably with the board."""
    # Only the shots with shot data: a halted shot has other times.
    values = [r["capture_ms"] for r in rows if r["shot_data"] and r["capture_ms"] is not None]
    median = round(percentile(values, 50), 1) if values else None
    low, high = REAL_CAPTURE_S
    longer = None
    if median is not None:
        longer = [round(max(0.0, limit - median / 1000.0), 2) for limit in (low, high)]
    return {"capture_s": [low, high], "sim_capture_median_ms": median, "longer_s": longer}


#: One path separator in a text: ``/``, ``\\``, or ``\\\\`` (the ``repr`` of a text).
_SEP = r"(?:\\{1,2}|/)"
#: After a folder: not a character that continues its name.
_NAME_END = r"(?![\w-])"
#: The rest of a path after a folder: separators and names without a space, a quote or a
#: bracket.
_PATH_REST = r"((?:" + _SEP + r"[^\s\\/:*?\"'<>|()\[\]{},;]+)*)"


def folder_names(
    pairs: Mapping[str, Path | str | None], ignore_case: bool | None = None
) -> list[tuple[re.Pattern[str], str]]:
    """The patterns that find the folders of the computer in a text. ``pairs``: the short
    name (for example ``<output>``) and its folder. Each folder is found with ``/`` and with
    ``\\`` (also doubled, as in the ``repr`` of a text), on Windows in upper or lower case.
    A pattern also takes the rest of the path after the folder (to the first space, quote or
    bracket), so that ``hide_folders`` can write it with ``/``. A folder is not found in a
    longer name (``/home/user`` is not in ``/home/username``). The longest folder is first:
    the output folder is usually in the home folder."""
    found: dict[str, str] = {}
    for short, folder in pairs.items():
        if folder is None:
            continue
        path = Path(folder)
        forms = {str(path.absolute())}
        # The text as given only if it is a full path (also a Windows path): a relative
        # name such as "out" is a usual word.
        if re.match(r"^(?:[A-Za-z]:)?[/\\]", str(folder)):
            forms.add(str(folder))
        with contextlib.suppress(OSError):
            forms.add(str(path.resolve()))
        for text in forms:
            text = text.rstrip("/\\")
            # Not a root folder ("/" or "C:"): too short to be the name of a user folder.
            if len(text) > 3:
                found.setdefault(text, short)
    if ignore_case is None:
        ignore_case = os.name == "nt"  # Windows gives a folder in upper or lower case
    flags = re.IGNORECASE if ignore_case else 0
    out: list[tuple[re.Pattern[str], str]] = []
    for text in sorted(found, key=len, reverse=True):
        parts = [re.escape(part) for part in re.split(r"[/\\]+", text)]
        out.append((re.compile(_SEP.join(parts) + _NAME_END + _PATH_REST, flags), found[text]))
    return out


def hide_folders(obj: Any, patterns: Sequence[tuple[re.Pattern[str], str]]) -> Any:
    """``obj`` (the report object) with each folder of ``patterns`` replaced by its short
    name in each text. The rest of a path after a replaced folder gets ``/`` as its separator:
    the texts of the report are the same on each system. A text without such a folder does
    not change. The report must not have a folder of the computer: the default output folder
    is in the user folder, which has the name of the user."""
    if isinstance(obj, str):
        for pattern, short in patterns:
            obj = pattern.sub(
                lambda m, short=short: short + re.sub(r"\\{1,2}", "/", m.group(1)), obj
            )
        return obj
    if isinstance(obj, Mapping):
        return {key: hide_folders(value, patterns) for key, value in obj.items()}
    if isinstance(obj, list | tuple):
        return [hide_folders(value, patterns) for value in obj]
    return obj


def build_report(
    shots: Sequence[ShotTimes],
    sessions: Sequence[Mapping[str, Any]],
    *,
    target_s: float = TARGET_S,
    slow_speed_mps: float | None = None,
    note: str = "",
    options: Mapping[str, Any] | None = None,
    load_percent: float | None = None,
    opengolfsim_output: bool = False,
    load_s: float | None = None,
    stopped: str | None = None,
    planned: int | None = None,
    folders: Mapping[str, Path | str | None] | None = None,
    warm_up_s: float | None = None,
) -> dict[str, Any]:
    """The report object (the JSON output).

    ``warm_up_s``: the warm-up of the spin step in a new process (``spin_warm_up_s``; only for
    a run with a marked session). ``stopped``: why the run was stopped before its end (None: a
    complete run); ``planned``: the shots of all the sessions of the run. ``folders``: the
    folders of the computer that the texts of the report must not have (``folder_names``)."""
    rows = [shot_row(s, slow_speed_mps, target_s) for s in shots]
    names: list[str] = []
    for r in rows:
        if r["group"] not in names and r["group"] != SLOW_GROUP:
            names.append(r["group"])
    if any(r["group"] == SLOW_GROUP for r in rows):
        names.append(SLOW_GROUP)
    groups = {n: group_summary([r for r in rows if r["group"] == n]) for n in names}
    for n, g in groups.items():
        g["ball"] = " / ".join(
            sorted({str(r.get("ball") or "plain") for r in rows if r["group"] == n})
        )
    without = [r for r in rows if not r["shot_data"]]
    versions: dict[str, list[Any]] = {}
    for s in shots:
        for key, value in s.versions.items():
            if value not in versions.setdefault(key, []):
                versions[key].append(value)
    from flopshot import __version__

    report = {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "created_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "target_s": target_s,
        "verdict": report_verdict(groups),
        "shot_data": {
            "shots": len(rows),
            "without": len(without),
            "without_slow_group": sum(1 for r in without if r["group"] == SLOW_GROUP),
        },
        "stopped": None
        if stopped is None
        else {
            "reason": _one_line(stopped),
            "measured": sum(1 for r in rows if r["total_ms"] is not None),
            "started": len(rows),
            "planned": planned,
        },
        "note": note,
        "opengolfsim_output": opengolfsim_output,
        # The loop of the simulated controller during a calculation (since issue #325; a
        # report without this field is from before).
        "sim_loop_in_calculation_ms": round(QUIET_TICK_S * 1000),
        "computer": computer_info(),
        "computer_load_percent": load_percent,
        "app_version": __version__,
        "commit": _commit(),
        "versions": versions,
        "ui_drain_ms": UI_DRAIN_MS,
        "analysis_load_s": load_s,
        "spin_warm_up_s": warm_up_s,
        "real_controller": real_controller(rows),
        "slow_group": {
            "name": SLOW_GROUP,
            "clubs": sorted(WEDGE_CLUBS),
            "slow_speed_mps": slow_speed_mps,
            "rule": "the club of the source record is a wedge, and the ball speed is below "
            + (
                f"{slow_speed_mps:g} m/s (the option --slow-speed)"
                if slow_speed_mps is not None
                else f"{SLOW_MARGIN:g} x the ball diameter (42.67 mm) / the flash interval of "
                "the record (25.6 m/s with 1750 us)"
            ),
        },
        "options": dict(options or {}),
        "sessions": [dict(s) for s in sessions],
        "groups": groups,
        "shots": rows,
    }
    if folders:
        report = hide_folders(report, folder_names(folders))
    return report


def _ms(value: Any) -> str:
    return "-" if value is None else f"{value:.0f}"


def _s(value: Any) -> str:
    return "-" if value is None else f"{value / 1000.0:.2f}"


def _cell(value: Any) -> str:
    """A text for a table cell of the markdown report."""
    return "-" if value in (None, "") else str(value).replace("|", "/")


def _real_controller_text(real: Mapping[str, Any] | None) -> str:
    low, high = (real or {}).get("capture_s") or REAL_CAPTURE_S
    median = (real or {}).get("sim_capture_median_ms")
    longer = (real or {}).get("longer_s")
    text = (
        'Stage 1 "capture" is the simulated controller, not the firmware'
        + ("" if median is None else f": its median in this run is {median / 1000.0:.2f} s")
        + ". With the real controller the time from the impact to the `shot_end` record is "
        f"estimated at {low:g} s to {high:g} s (capture app design, section 7.1)."
    )
    if longer is not None:
        text += (
            " Thus the total with the board is probably "
            + (f"{longer[0]:.2f} s to " if longer[0] > 0 else "up to approximately ")
            + f"{longer[1]:.2f} s longer than the total of this report."
        )
    return text + " Task V12-T6 measures it."


def _sim_loop_text(period_ms: int | None) -> list[str]:
    if period_ms is None:
        return []
    return [
        f"- The loop of the simulated controller runs each {period_ms} ms during a calculation "
        "(usual: each 2 ms), since issue #325. A report without this line is from before that "
        "change: its calculation (stage 5) and its total contain the fast loop (approximately "
        "60 ms to 150 ms for a marked shot, measured on one computer with Linux and 4 cores). Do "
        "not compare the two reports without this difference."
    ]


def markdown(report: Mapping[str, Any]) -> str:
    """The report as markdown text (for the issue)."""
    target = report["target_s"]
    comp = report["computer"]
    out: list[str] = ["# Time test of the live analysis (issue #93)", ""]
    load = report["computer_load_percent"]
    memory = comp["memory_gb"]
    versions = ", ".join(
        f"{key} {' / '.join(str(v) for v in values)}" for key, values in report["versions"].items()
    )
    rows = report["shots"]
    data = report["shot_data"]
    result = (
        f"- Result: **{report['verdict']}** (target: the shot data less than {target:g} s after "
        f'the impact; the group "{SLOW_GROUP}" is shown apart and does not count for the time).'
    )
    if data["without"]:
        result += (
            f" **{data['without']} of {data['shots']} shots have no shot data**"
            + (
                f' ({data["without_slow_group"]} of them in the group "{SLOW_GROUP}")'
                if data["without_slow_group"]
                else ""
            )
            + ': see "Shots without shot data".'
        )
    out.append(result)
    stopped = report.get("stopped")
    if stopped is not None:
        planned = stopped["planned"]
        out.append(
            f"- **The run was stopped before its end ({stopped['reason']}).** "
            f"{stopped['measured']} of "
            + ("the" if planned is None else str(planned))
            + f" shots of the run were measured ({stopped['started']} shots were started). The "
            "result is for these shots only."
        )
    out += [
        f"- Computer: {comp['processor']}, {comp['cores']} cores, "
        f"{'memory not known' if memory is None else f'{memory:g} GB memory'}, {comp['system']}, "
        f"Python {comp['python']}.",
        "- Load of all the processor cores during the run (this tool and all other programs): "
        f"{'not known' if load is None else f'{load:g} %'}.",
        f"- Other programs: {report['note'].rstrip('. ') or 'no note (option --note)'}.",
        "- OpenGolfSim output of the app during the measure: "
        f"{'ON (each shot was sent)' if report['opengolfsim_output'] else 'off (nothing sent)'}.",
        *_sim_loop_text(report.get("sim_loop_in_calculation_ms")),
        f"- Commit: {report['commit'] or 'not known'}. App {report['app_version']}. "
        f"{versions or 'No analysis result was read'}.",
        f"- Made: {report['created_utc']}.",
        "",
        "The time is from the impact of the played shot (the truth of the synthetic shot, in "
        "the clock of the simulated controller) to the event `AnalysisWritten` of the app. One "
        "clock: `time.perf_counter_ns()`. A shot has shot data only if the result word of its "
        "analysis is `ok` or `partial`.",
        "",
        f"Result words. `{PASS}`: each shot has its shot data less than {target:g} s after the "
        f"impact. `{ABOVE_TARGET}`: each shot has shot data, but one shot or more at {target:g} s "
        f"or more. `{WITHOUT_DATA}`: one shot or more has no shot data (the analysis failed, the "
        "result was not written, or no result event came); such a shot never passes, also when "
        f"it was fast. `{NO_DATA}`: no shot has shot data. `{NO_COUNTED}`: each shot is in the "
        f'group "{SLOW_GROUP}".',
        "",
        "**Not in the time.** " + _real_controller_text(report.get("real_controller")) + " The "
        "time from a real camera to the computer (the test cameras give the frame 30 ms to "
        "34 ms after the camera trigger) and the time of the lines on a real serial link are "
        f"not in the time. The user interface reads its events each {report['ui_drain_ms']} ms, "
        "then it draws: not in the time. The real app also has these parts, and this tool does "
        "not: the user interface in the same process as the analysis thread (it draws the "
        "images of each record); the tee watcher (the played records have no watch frames); "
        "the calibration of a real session (a played synthetic session uses the synthetic "
        "calibration with two cameras; a real session uses the stored camera calibration and "
        "the session calibration, thus the calculation of a real shot can take a different "
        "time); and the wait for the movement check of each shot (only in a session with a "
        "session calibration, and the played sessions have none).",
        "",
        f'Rule of the group "{SLOW_GROUP}": {report["slow_group"]["rule"]}. The speed is that '
        'of the analysis result, else that of the truth (column "from").',
        "",
        "## Sessions",
        "",
        "| Session | Ball | Shots | Image | Time (s) | Load of the computer (%) "
        "| This process (cores) | Analysis workers (cores) | Spin warm-up (s) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for s in report["sessions"]:
        out.append(
            f"| {s['session']} | {s.get('ball') or 'plain'} | {s['played']} of {s['records']} "
            f"| {s['width']} x {s['height']} | {s['seconds']:.0f} "
            f"| {_text(s['computer_load_percent'])} | {s['process_cores']} "
            f"| {_text(s.get('workers_cores'))} "
            f"| {_text(s.get('spin_warm_up_s'))} |"
        )
    out += ["", "## Groups", ""]
    out += [
        "| Group | Ball | Shots | Results | No shot data | Total median (s) | Total 90 % (s) "
        f"| Total largest (s) | {target:g} s or more | Result |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, g in report["groups"].items():
        total = g["total"] or {}
        words = ", ".join(f"{k} {v}" for k, v in g["results"].items())
        verdict = g["verdict"] + (" (not counted)" if name == SLOW_GROUP else "")
        out.append(
            f"| {name} | {g.get('ball') or 'plain'} | {g['shots']} | {words} | {g['no_shot_data']} "
            f"| {_s(total.get('median_ms'))} | {_s(total.get('p90_ms'))} "
            f"| {_s(total.get('largest_ms'))} | {g['above_target']} | {verdict} |"
        )
    out += ["", "The times of a group are those of its shots with shot data."]
    for name, g in report["groups"].items():
        out += [
            "",
            f"### {name}: the stages (ms; n = {g['measured']})",
            "",
            "| Stage | Median | 90 % | Largest |",
            "| --- | --- | --- | --- |",
        ]
        for i, stage in enumerate(STAGES, 1):
            st = g["stages"][stage] or {}
            out.append(
                f"| {i} {stage}: {STAGE_TEXT[stage]} | {_ms(st.get('median_ms'))} "
                f"| {_ms(st.get('p90_ms'))} | {_ms(st.get('largest_ms'))} |"
            )
        total = g["total"] or {}
        out.append(
            f"| **Total: impact to shot data** | **{_ms(total.get('median_ms'))}** "
            f"| **{_ms(total.get('p90_ms'))}** | **{_ms(total.get('largest_ms'))}** |"
        )
    above = [r for r in rows if r["above_target"]]
    out += ["", f"## Shots at {target:g} s or more: {len(above)} of {len(rows)}", ""]
    if above:
        out += _shot_table(above)
    else:
        out.append("None.")
    missing = [r for r in rows if not r["shot_data"]]
    if missing:
        out += ["", f"## Shots without shot data: {len(missing)} of {len(rows)}", ""]
        halted = sum(1 for r in missing if r["halt"])
        if halted:
            from flopshot.storage.disk import GB, NO_ARM_FREE_BYTES

            out += [
                f'The app halted {halted} of these shots (column "Halt": a stop or a disarm, '
                "because the strobe was not armed or the app stopped it; for example less "
                f"than {NO_ARM_FREE_BYTES / GB:g} GB free on the disk of the output folder). "
                'See "Warnings and errors of the app".',
                "",
            ]
        out += [
            "| Group | Session | Record | Club | Result | Reason | Halt | Total (s) "
            "| Text of the analysis |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for r in missing:
            out.append(
                f"| {r['group']} | {r['session']} | {r['record']} | {_cell(r['club'])} "
                f"| {_cell(r['result'])} | {_cell(r['no_data_reason'])} | {_cell(r['halt'])} "
                f"| {_s(r['total_ms'])} | {_cell(r['error'])} |"
            )
    waited = [r for r in rows if (r["jobs_before"] or 0) > 0]
    out += [
        "",
        "## Wait for the analysis of the shot before",
        "",
        f"{len(waited)} of {len(rows)} shots were written while an analysis ran or waited "
        '(stage 3 "queue" has their wait). With 0 the time between two shots was sufficient.',
    ]
    firsts = [r for r in rows if r["first_of_session"] and r["read_ms"] is not None]
    load_s = report.get("analysis_load_s")
    if firsts:
        text = ", ".join(f"{r['read_ms']:.0f}" for r in firsts)
        out += [
            "",
            f'Stage 4 "read" of the first shot of each session (ms): {text}. The '
            "app and its worker processes load the analysis code at the start of a session (a "
            "shot that comes before that waits, in stage 5): in a new Python process on this "
            "computer that took "
            + ("a time that is not known" if load_s is None else f"{load_s:g} s")
            + ".",
        ]
    if any(s.get("ball") == "marked" for s in report["sessions"]):
        warm = report.get("spin_warm_up_s")
        out += [
            "",
            "**A marked ball (issue #306).** A marked session runs the spin step (the session has "
            "the ball label of its source records, and each shot the club of its source record). "
            "The app makes the warm-up of the spin step (the mark fields and the grid) in its own "
            "thread when the ball label becomes marked: here at the start of the session. The "
            'column "Spin warm-up" of the sessions is its time in the '
            "worker process of the live analysis, while the worker also starts. In a new "
            "Python process on this computer the warm-up took "
            + ("a time that is not known" if warm is None else f"{warm:g} s")
            + ". Groups of marked sets and of plain sets are apart.",
        ]
    checks = [
        abs(r["file_created_minus_impact_utc_ms"] - r["calculation_end_at_ms"])
        for r in rows
        if r["file_created_minus_impact_utc_ms"] is not None
        and r["calculation_end_at_ms"] is not None
    ]
    if checks:
        out += [
            "",
            "Check with the files: `created_utc` minus `times.impact_utc` of `analysis.json` "
            "against the time from the impact to the end of the calculation of this tool: the "
            f"difference is {percentile(checks, 50):.1f} ms (median) and {max(checks):.1f} ms "
            f"(largest) in {len(checks)} shots. The file has the impact that the analysis found "
            "in the images and the clock of the computer (UTC).",
        ]
    problems = [m for s in report["sessions"] for m in [*s["end_errors"], *s["messages"]]]
    if problems:
        out += ["", "## Warnings and errors of the app", ""]
        out += [f"- {text}" for text in problems[:40]]
        if len(problems) > 40:
            out.append(f"- ... and {len(problems) - 40} more (see the JSON file).")
    out += ["", "## All shots", ""]
    out += _shot_table(rows)
    out.append("")
    return "\n".join(out)


def _text(value: Any) -> str:
    return "-" if value is None else f"{value:g}"


def _shot_table(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    out = [
        "| Group | Session | Record | Club | Ball speed (m/s) | from | Result | Total (s) "
        "| " + " | ".join(STAGES) + " | Jobs before |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |" + " --- |" * (len(STAGES) + 1),
    ]
    for r in rows:
        stages = " | ".join(_ms(r[f"{name}_ms"]) for name in STAGES)
        out.append(
            f"| {r['group']} | {r['session']} | {r['record']} | {r['club'] or '-'} "
            f"| {_text(r['ball_speed_mps'])} | {r['speed_from'] or '-'} | {r['result'] or '-'} "
            f"| {_s(r['total_ms'])} | {stages} | {_text(r['jobs_before'])} |"
        )
    return out


def write_report(report: Mapping[str, Any], folder: Path) -> dict[str, Path]:
    """Write the three files of the report into ``folder``."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    paths = {"md": folder / REPORT_MD, "json": folder / REPORT_JSON, "csv": folder / REPORT_CSV}
    paths["md"].write_text(markdown(report), encoding="utf-8", newline="\n")
    paths["json"].write_text(
        json.dumps(report, indent=1, allow_nan=False) + "\n", encoding="utf-8", newline="\n"
    )
    rows = report["shots"]
    with paths["csv"].open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["group"])
        writer.writeheader()
        writer.writerows(rows)
    return paths


# ---------------------------------------------------------------- live against offline (#325)


@dataclass(frozen=True, slots=True)
class Variant:
    """One way to run the calculation of the same records (``--compare``).

    ``kind``: ``live`` (the app plays the session), ``offline`` (a loop over the records in one
    analysis thread, no app) or ``app`` (the same loop in a process with a started app that gets
    no shot). ``pause``: a record starts each ``--every`` seconds, as live; else the records
    run one after the other. ``one_blas``: the BLAS library has one thread. ``one_worker``: the
    spin step uses no thread pool (``SpinSettings.workers`` 1). ``quiet_sim``: False: the loop
    of the simulated controller is not slower during a calculation. ``workers``: a live variant
    calculates in the worker processes of the live analysis, as the app does; False: in the process
    of the app. The offline variants always calculate in their own process."""

    kind: str
    text: str
    pause: bool = False
    one_blas: bool = False
    one_worker: bool = False
    quiet_sim: bool = True
    workers: bool = True


#: The variants of ``--compare``, in the sequence of a round.
VARIANTS: dict[str, Variant] = {
    "live": Variant("live", "the app plays the session", pause=True),
    "offline": Variant("offline", "no app, the records one after the other"),
    "live-app-process": Variant(
        "live",
        "as live, the calculation in the process of the app and not in the worker processes",
        pause=True,
        workers=False,
    ),
    "offline-pause": Variant("offline", "no app, a pause between two records as live", pause=True),
    "app-threads": Variant("app", "as offline, in a process with the threads of a started app"),
    "live-sim-loop": Variant(
        "live",
        "as live, the simulated controller keeps its fast loop during a calculation",
        pause=True,
        quiet_sim=False,
    ),
    "live-blas1": Variant(
        "live",
        "as live-app-process, one BLAS thread (the worker processes always have one)",
        pause=True,
        one_blas=True,
        workers=False,
    ),
    "offline-blas1": Variant("offline", "as offline, one BLAS thread", one_blas=True),
    "live-workers1": Variant("live", "as live, no pool in the spin step", True, one_worker=True),
    "offline-workers1": Variant("offline", "as offline, no pool in the spin step", one_worker=True),
}
#: The time between two shots with ``--compare`` without ``--every`` (the time of issue #325).
COMPARE_EVERY_S = 4.0
COMPARE_ROUNDS = 2
COMPARE_MD = "live-compare.md"
COMPARE_JSON = "live-compare.json"
#: The parts of the calculation, in sequence (``CalcTimer``). ``other``: the rest.
PARTS = ("detect", "spin_prepare", "spin_anchors", "spin_track", "spin_fits", "other")


def thread_cpu_s() -> dict[int, tuple[str, float]]:
    """The processor time of each Python thread of this process: native id -> (name, seconds).
    A thread whose time the system does not give is not in the result. The threads of a library
    (BLAS, OpenCV) are no Python threads: they are not here."""
    out: dict[int, tuple[str, float]] = {}
    for thread in threading.enumerate():
        tid = thread.native_id
        if tid is None:
            continue
        seconds = _thread_seconds(tid)
        if seconds is not None:
            out[tid] = (thread.name, seconds)
    return out


def _thread_seconds(tid: int) -> float | None:
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            kernel = ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
            kernel.OpenThread.restype = wintypes.HANDLE
            kernel.GetThreadTimes.argtypes = [wintypes.HANDLE] + [ctypes.c_void_p] * 4
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            handle = kernel.OpenThread(0x0800, False, tid)  # THREAD_QUERY_LIMITED_INFORMATION
            if not handle:
                return None
            try:
                made, ended, system, user = (ctypes.c_ulonglong() for _ in range(4))
                ok = kernel.GetThreadTimes(
                    handle, *(ctypes.byref(v) for v in (made, ended, system, user))
                )
                return (system.value + user.value) * 1e-7 if ok else None
            finally:
                kernel.CloseHandle(handle)
        if sys.platform.startswith("linux"):
            text = Path(f"/proc/self/task/{tid}/schedstat").read_text(encoding="utf-8")
            return int(text.split()[0]) * 1e-9
    except (OSError, ValueError, IndexError):
        pass
    return None


class CalcTimer:
    """The times of the parts of each calculation of this process (``--compare``).

    ``install`` puts wrappers around functions of ``analysis.pipeline`` and ``analysis.spin``
    in this process; ``remove`` takes them away. The wrappers take times and change no value.
    Only with ``one_worker`` the spin step gets another setting (``workers`` 1: the same work
    without the thread pool). One calculation at a time: each path has one analysis thread.

    ``calls``: one row for each calculation. ``parts``: wall time in ms (``PARTS``;
    ``spin_prepare``: the pixels of each ball image, in the first pool; ``spin_anchors``: the
    searches of the two anchors, no pool; ``spin_track``: the other images, in the second pool,
    with the fits between; ``spin_fits``: the rest of the spin step). ``cpu_ms``: the processor
    time of the process. ``app_cpu_ms``: the part of it of each other Python thread that lived
    during the full calculation (the threads of the app).

    In a live variant with the worker processes, ``WorkerTimer`` uses it in the main worker, and
    ``time_workers`` replaces ``cpu_ms`` and ``app_cpu_ms``."""

    def __init__(self, one_worker: bool = False) -> None:
        self.one_worker = one_worker
        self.calls: list[dict[str, Any]] = []
        self._parts: dict[str, float] = {}
        self._undo: list[tuple[Any, str, Any]] = []

    def _patch(self, owner: Any, name: str, make: Callable[[Any], Any]) -> None:
        real = getattr(owner, name)
        self._undo.append((owner, name, real))
        setattr(owner, name, make(real))

    def _add(self, name: str, seconds: float) -> None:
        self._parts[name] = self._parts.get(name, 0.0) + seconds * 1000.0

    def _timed(self, part: str) -> Callable[[Any], Any]:
        def make(real: Any) -> Any:
            def timed(*args: Any, **kwargs: Any) -> Any:
                t0 = time.perf_counter()
                try:
                    return real(*args, **kwargs)
                finally:
                    self._add(part, time.perf_counter() - t0)

            return timed

        return make

    def install(self) -> None:
        from flopshot.analysis import pipeline, spin

        # The end of the first pool is the start of the tracker object of the spin step.
        spin_start = [0.0]

        def make_spin(real: Any) -> Any:
            def measure(*args: Any, **kwargs: Any) -> Any:
                if self.one_worker:
                    kwargs["settings"] = spin.SpinSettings(workers=1)
                spin_start[0] = t0 = time.perf_counter()
                try:
                    return real(*args, **kwargs)
                finally:
                    self._add("spin", time.perf_counter() - t0)

            return measure

        def make_tracker(real: Any) -> Any:
            def tracker(*args: Any, **kwargs: Any) -> Any:
                self._add("spin_prepare", time.perf_counter() - spin_start[0])
                return real(*args, **kwargs)

            return tracker

        self._patch(pipeline, "analyse_record", self._make_record)
        self._patch(pipeline, "detect_frames", self._timed("detect"))
        self._patch(pipeline, "measure_spin", make_spin)
        self._patch(spin._Tracker, "anchor", self._timed("spin_anchors"))
        self._patch(spin, "_Tracker", make_tracker)
        self._patch(spin, "_track", self._timed("spin_track"))

    def remove(self) -> None:
        while self._undo:
            owner, name, real = self._undo.pop()
            setattr(owner, name, real)

    def _make_record(self, real: Any) -> Any:
        def analyse(inp: Any, *args: Any, **kwargs: Any) -> Any:
            self._parts = {}
            me = threading.get_native_id()
            before = thread_cpu_s()
            cpu0, t0 = time.process_time(), time.perf_counter()
            try:
                return real(inp, *args, **kwargs)
            finally:
                wall = (time.perf_counter() - t0) * 1000.0
                cpu = (time.process_time() - cpu0) * 1000.0
                app: dict[str, float] = {}
                for tid, (name, seconds) in thread_cpu_s().items():
                    if tid != me and tid in before:
                        used = (seconds - before[tid][1]) * 1000.0
                        app[name] = app.get(name, 0.0) + used
                p = dict(self._parts)
                if "spin" in p:
                    p["spin_fits"] = p["spin"] - sum(
                        p.get(k, 0.0) for k in ("spin_prepare", "spin_anchors", "spin_track")
                    )
                p["other"] = wall - p.get("detect", 0.0) - p.get("spin", 0.0)
                self.calls.append(
                    {
                        "record": inp.record.number,
                        "wall_ms": round(wall, 2),
                        "cpu_ms": round(cpu, 2),
                        "parts": {k: round(v, 2) for k, v in p.items()},
                        "app_cpu_ms": {k: round(v, 2) for k, v in app.items()},
                    }
                )

        return analyse


@dataclass(frozen=True, slots=True)
class WorkerTimer:
    """``flopshot.core.liveworker.Run``: one calculation in the main worker with a ``CalcTimer``.
    The second value is its row, with the threads of the libraries of the worker."""

    one_worker: bool = False

    def __call__(self, calculate: Callable[[], Any]) -> tuple[Any, dict[str, Any]]:
        timer = CalcTimer(self.one_worker)
        timer.install()
        try:
            result = calculate()
        finally:
            timer.remove()
        return result, {**timer.calls[-1], "libraries": library_threads()}


def time_workers(analysis: Any, one_worker: bool, calls: list[dict[str, Any]]) -> None:
    """Measure each calculation of ``analysis`` (``LiveAnalysis``) in its worker processes: a row
    of ``CalcTimer`` goes to ``calls``. ``cpu_ms`` is the processor time of the two workers.
    ``app_cpu_ms`` is that of the threads of the app from the request to the answer: it is not a
    part of ``cpu_ms``. A calculation that the app does itself (lost workers) has no row here."""
    analysis.worker_run = WorkerTimer(one_worker)
    calculate = analysis._calculate

    def timed(inp: Any) -> Any:
        answers: list[Any] = []
        analysis.worker_answer = answers.append
        before = thread_cpu_s()
        try:
            return calculate(inp)
        finally:
            if answers:
                app: dict[str, float] = {}
                for tid, (name, seconds) in thread_cpu_s().items():
                    if tid in before:
                        used = (seconds - before[tid][1]) * 1000.0
                        app[name] = round(app.get(name, 0.0) + used, 2)
                cpu = round(answers[0].cpu_s * 1000.0, 2)
                calls.append({**answers[0].extra, "cpu_ms": cpu, "app_cpu_ms": app})

    analysis._calculate = timed


def library_threads() -> dict[str, Any]:
    """The threads of the calculation libraries of this process."""
    import cv2
    from threadpoolctl import threadpool_info

    return {
        "blas": [
            {k: lib.get(k) for k in ("internal_api", "version", "threading_layer", "num_threads")}
            for lib in threadpool_info()
            if lib.get("user_api") == "blas"
        ],
        "opencv": cv2.getNumThreads(),
    }


def pool_ms(repeats: int = 50) -> float:
    """The median time to make a pool of 4 threads, to run 4 empty jobs and to end it (ms)."""
    from concurrent.futures import ThreadPoolExecutor

    times = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(abs, range(4)))
        times.append((time.perf_counter() - t0) * 1000.0)
    return round(percentile(times, 50), 3)


def _shot_values(obj: Mapping[str, Any]) -> dict[str, Any]:
    """The values of the ``shot`` object of a result, for the comparison of two results."""
    shot = obj.get("shot")
    if not isinstance(shot, Mapping):
        return {}
    return {k: v.get("value") for k, v in shot.items() if isinstance(v, Mapping)}


def _offline_records(folder: Path, every_s: float | None) -> list[dict[str, Any]]:
    """The calculation of each record of ``folder`` with the functions of ``LiveAnalysis``, in
    its own thread, one after the other. ``every_s``: a record starts each ``every_s`` seconds.
    Writes nothing."""
    from flopshot.core.analysis import LiveAnalysis
    from flopshot.storage.model import AppInfo
    from flopshot.storage.reader import list_records, read_shot

    analysis = LiveAnalysis(
        folder,
        app=AppInfo("live-time", "0"),
        submit_write=lambda *a, **k: None,
        put=lambda m: None,
        worker_processes=False,
    )
    rows: list[dict[str, Any]] = []
    errors: list[BaseException] = []

    def run() -> None:
        try:
            analysis._prepare()
            assert analysis._versions is not None
            start = time.perf_counter()
            for k, ref in enumerate(r for r in list_records(folder) if r.kind == "shot"):
                if every_s is not None:
                    time.sleep(max(0.0, start + k * every_s - time.perf_counter()))
                session = analysis._session()
                record = read_shot(ref.path)
                # ``_analysis`` gives the builder of the result and the calibration (issue #411).
                build, _calibration = analysis._analysis(
                    session, ref.path, record, analysis._versions
                )
                obj = build(1)
                rows.append(
                    {
                        "record": record.number,
                        "duration_ms": obj["times"]["duration_ms"],
                        "result": obj["result"],
                        "shot": _shot_values(obj),
                    }
                )
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=run, name="offline-analysis", daemon=True)
    thread.start()
    while thread.is_alive():
        thread.join(0.2)  # short waits: Ctrl+C operates also on Windows
    if errors:
        raise LiveTimeError(f"the offline calculation stopped: {errors[0]}") from errors[0]
    return rows


def _played_folder(root: Path) -> Path:
    found = sorted(p.parent for p in Path(root).glob("*/session.json"))
    if len(found) != 1:
        raise LiveTimeError(f"{len(found)} played sessions in place of 1")
    return found[0]


def _live_row(shot: ShotTimes) -> dict[str, Any]:
    """The row of a live shot. A lost shot (no result event) has the result None."""
    return {
        "record": shot.number,
        "duration_ms": shot.duration_ms,
        "result": shot.result,
        "halt": shot.halt,
        "total_ms": shot.total_ms(),
        "shot": {},
    }


def compare_job(job: Mapping[str, Any], say: Say) -> dict[str, Any]:
    """One variant for one session: the work of one new process (``--compare``). ``job``:
    ``variant``, ``source`` (the synthetic session), ``played`` (the records of the first live
    run, for the offline variants), ``root`` (a folder for the session of the app) and
    ``every_s``."""
    variant = VARIANTS[job["variant"]]
    app: dict[str, Any] = {}
    from flopshot.core.startup import warm_up_opencv

    # The start of an app does this. Here for all the variants, also those without an app: one
    # OpenCV thread (issue #604). It also loads NumPy: BLAS must be loaded before its limit.
    warm_up_opencv()
    from flopshot.analysis.spin import warm_up
    from flopshot.blasthreads import limit_blas_threads
    from flopshot.storage.names import SHOT, record_path

    if variant.one_blas:
        limit_blas_threads()
    timer = CalcTimer(variant.one_worker)
    timer.install()
    in_workers: list[dict[str, Any]] = []
    load = cpu_times()
    root = Path(job["root"])
    try:
        if variant.kind == "live":
            source = PlaySource(Path(job["source"]))
            probe, info = play_session(
                source,
                root,
                every_s=job["every_s"],
                speed=1.0,
                opengolfsim=None,
                say=say,
                quiet=variant.quiet_sim,
                workers=variant.workers,
                on_analysis=(
                    (lambda analysis: time_workers(analysis, variant.one_worker, in_workers))
                    if variant.workers
                    else None
                ),
            )
            if info["stopped"] is not None:
                raise LiveTimeError(f"the live run stopped: {info['stopped']}")
            app = {
                "planned": info["records"],
                "messages": info["messages"],
                "end_errors": info["end_errors"],
            }
            folder = _played_folder(root)
            rows = []
            for shot in probe.shots.values():
                row = _live_row(shot)
                path = record_path(folder, shot.number, SHOT) / "analysis.json"
                with contextlib.suppress(OSError, ValueError):
                    row["shot"] = _shot_values(json.loads(path.read_text(encoding="utf-8")))
                rows.append(row)
        else:
            if marked_ball(_records_of(Path(job["played"]))):
                warm_up()  # the app does it at the start of a marked session
            every = float(job["every_s"]) if variant.pause else None
            with _idle_app(root) if variant.kind == "app" else contextlib.nullcontext():
                rows = _offline_records(Path(job["played"]), every)
        threads = library_threads()
    finally:
        timer.remove()
    if in_workers:
        threads = in_workers[-1]["libraries"]
    calls = {
        c["record"]: {k: v for k, v in c.items() if k != "libraries"}
        for c in [*timer.calls, *in_workers]
    }
    # The first calculation loads code and data (a lost shot had no calculation).
    first = next((r["record"] for r in rows if r["duration_ms"] is not None), None)
    for row in rows:
        row.update(calls.get(row["record"], {}))
        row["first"] = row["record"] == first
    return {
        "rows": rows,
        "app": app,
        "threads": threads,
        "pool_ms": pool_ms(),
        "load_percent": cpu_load_percent(load, cpu_times()),
    }


@contextlib.contextmanager
def _idle_app(root: Path) -> Any:
    """A started app with the simulated controller and the test cameras that gets no shot: its
    threads run, as between two shots of a live session."""
    from flopshot.core.app import CaptureApp, SessionParams
    from flopshot.link.transport import TcpTransport
    from flopshot.runner.simulate import make_sim_setup

    sim = make_sim_setup()
    try:
        app = CaptureApp(
            SessionParams("live-time-idle", root),
            TcpTransport("127.0.0.1", check_sim_port(sim.server.port)),
            sim.cameras,
            live_analysis=False,
        )
        try:
            app.start()
            with quiet_sim(sim.server.controller):
                yield
        finally:
            if app.core is not None:
                app.end()
    finally:
        sim.close()


def compare_order(names: Sequence[str], round_number: int) -> list[str]:
    """The sequence of the variants in a round (1, 2, ...): the even rounds are reversed, thus a
    load that slowly changes does not always hit the same variant."""
    return list(names) if round_number % 2 else list(reversed(names))


def _has_data(row: Mapping[str, Any]) -> bool:
    """True if a shot of the comparison has a result ``ok`` or ``partial`` and its time."""
    return row["result"] in DATA_RESULTS and row["duration_ms"] is not None


def _is_missing(row: Mapping[str, Any]) -> bool:
    """True if a shot must not be in the medians: no result ``ok`` or ``partial`` (a failed
    analysis is fast), or a shot that the app halted (it does not have each ball image)."""
    return not _has_data(row) or row.get("halt") is not None


def _counted(row: Mapping[str, Any]) -> bool:
    """True if a shot is in the medians: not the first one of its process, not missing."""
    return not row["first"] and not _is_missing(row)


def missing_shots(jobs_done: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The shots of one session and variant without a result ``ok`` or ``partial``
    (``no_data``), the part of them that is lost (no result came, or the shot was not played)
    and the halted shots. ``missing``: the shots with one or more of these causes; the first
    shot of each process is in these numbers. ``results``: the result words."""
    rows = [r for j in jobs_done for r in j["rows"]]
    # The live runs know how many shots the source session has.
    not_played = sum(
        max(0, (j.get("app") or {}).get("planned", 0) - len(j["rows"])) for j in jobs_done
    )
    words: dict[str, int] = {}
    lost = not_played
    for r in rows:
        is_lost = r["result"] is None or (r["result"] in DATA_RESULTS and not _has_data(r))
        lost += is_lost
        word = "no result" if is_lost else str(r["result"])
        words[word] = words.get(word, 0) + 1
    if not_played:
        words["not played"] = not_played
    return {
        "shots": len(rows) + not_played,
        "missing": sum(1 for r in rows if _is_missing(r)) + not_played,
        "no_data": sum(1 for r in rows if not _has_data(r)) + not_played,
        "lost": lost,
        "halted": sum(1 for r in rows if r.get("halt") is not None),
        "results": dict(sorted(words.items())),
    }


def compare_rows(jobs_done: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The table of the comparison: one row for each session and variant. ``source`` (the
    number of the session in the run) is the key of a session, not its name. The first shot of
    each process does not count (it loads code and data), and the missing shots do not count
    (``missing_shots``). ``against_offline_ms``: the median of the differences of the same
    record (the median of its rounds) from the variant ``offline``."""
    sources = list(dict.fromkeys(j.get("source", j["session"]) for j in jobs_done))
    out: list[dict[str, Any]] = []
    for source in sources:
        by_variant: dict[str, list[Mapping[str, Any]]] = {}
        for j in jobs_done:
            if j.get("source", j["session"]) == source:
                by_variant.setdefault(j["variant"], []).append(j)
        by: dict[str, dict[int, list[Mapping[str, Any]]]] = {}
        for name, mine in by_variant.items():
            for r in (r for j in mine for r in j["rows"] if _counted(r)):
                by.setdefault(name, {}).setdefault(r["record"], []).append(r)
        base = {
            n: percentile([r["duration_ms"] for r in rs], 50)
            for n, rs in by.get("offline", {}).items()
        }
        for name in [v for v in VARIANTS if v in by_variant]:
            mine = by_variant[name]
            records = by.get(name, {})
            rows = [r for rs in records.values() for r in rs]
            gaps = [
                percentile([r["duration_ms"] for r in rs], 50) - base[n]
                for n, rs in records.items()
                if n in base
            ]
            # Another live run writes other records (other flash times in the last digits): only
            # the results of the same record files are compared.
            pairs = [
                (r["shot"], by["offline"][r["record"]][0]["shot"])
                for j in mine
                if j.get("same_records", True)
                for r in j["rows"]
                if _counted(r) and r["record"] in base
            ]
            stats = _stats([r["duration_ms"] for r in rows]) or {}
            threads = _thread_means(rows)
            out.append(
                {
                    "source": source,
                    "session": mine[0]["session"],
                    "variant": name,
                    "n": len(rows),
                    "missing": missing_shots(mine),
                    "median_ms": stats.get("median_ms"),
                    "largest_ms": stats.get("largest_ms"),
                    # None: no shot of this round counts.
                    "round_medians_ms": [
                        _median([r["duration_ms"] for r in j["rows"] if _counted(r)]) for j in mine
                    ],
                    "against_offline_ms": round(percentile(gaps, 50), 1) if gaps else None,
                    "parts_ms": {
                        p: _median([(r.get("parts") or {}).get(p) for r in rows])
                        for p in (*PARTS, "spin")
                    },
                    "cpu_ms": _median([r.get("cpu_ms") for r in rows]),
                    "app_cpu_ms": None if threads is None else round(sum(threads.values()), 1),
                    "app_threads_cpu_ms": threads or {},
                    "different_results": sum(1 for a, b in pairs if a != b) if pairs else None,
                    "blas_threads": sorted(
                        {str(lib["num_threads"]) for j in mine for lib in j["threads"]["blas"]}
                    ),
                    "pool_ms": _median([j["pool_ms"] for j in mine]),
                    "load_percent": [
                        j["load_percent"] for j in mine if j["load_percent"] is not None
                    ],
                }
            )
    return out


def _median(values: Iterable[float | None]) -> float | None:
    data = [v for v in values if v is not None]
    return round(percentile(data, 50), 1) if data else None


def _thread_means(rows: Sequence[Mapping[str, Any]]) -> dict[str, float] | None:
    """The processor time of each thread of the app in one calculation (ms), the largest
    first: the sum over all the shots divided by their number. Not the median: Windows counts
    this time in steps of approximately 15.6 ms, thus one shot frequently has 0. Only a thread
    without any time is not in the result. None: no shot has this measure."""
    measured = [r["app_cpu_ms"] for r in rows if r.get("app_cpu_ms") is not None]
    if not measured:
        return None
    total: dict[str, float] = {}
    for times in measured:
        for name, value in times.items():
            total[name] = total.get(name, 0.0) + value
    kept = sorted(((v / len(measured), n) for n, v in total.items() if v > 0), reverse=True)
    return {n: round(v, 3) for v, n in kept}


#: The result words of ``--compare``.
COMPLETE = "COMPLETE"
SHOTS_MISSING = "SHOTS ARE MISSING"
STOPPED = "STOPPED"


def compare_result(report: Mapping[str, Any]) -> str:
    """The line "Result" of the report of ``--compare``."""
    sums = {
        key: sum(r["missing"][key] for r in report["table"])
        for key in ("shots", "missing", "no_data", "lost", "halted")
    }
    words = [STOPPED] if report["stopped"] is not None else []
    if not sums["missing"]:
        return (
            f"**{' and '.join(words) or COMPLETE}**. Each of the {sums['shots']} shots of the "
            "table has a result `ok` or `partial`, and no shot was halted"
        )
    return (
        f"**{' and '.join([*words, SHOTS_MISSING])}**. {sums['missing']} of {sums['shots']} shots "
        f"are not in the medians: {sums['no_data']} without a result `ok` or `partial` "
        f"({sums['lost']} of them lost), {sums['halted']} halted by the app. See "
        '"Missing shots"'
    )


def compare_markdown(report: Mapping[str, Any]) -> str:
    """The report of ``--compare`` as markdown text (for the issue)."""
    comp = report["computer"]
    blas = ", ".join(
        f"{b['internal_api']} {b['version']} ({b['threading_layer']})"
        for b in report["libraries"].get("blas", [])
    )
    opencv = sorted({j["threads"]["opencv"] for j in report["jobs"]})
    out = [
        "# Live against offline: the calculation of a shot (issue #325)",
        "",
        f"- Result: {compare_result(report)}.",
        f"- Computer: {comp['processor']}, {comp['cores']} cores, {comp['system']}, "
        f"Python {comp['python']}.",
        f"- BLAS library: {blas or 'not known'}. OpenCV threads in the processes of the "
        f"calculation, all variants: {' or '.join(map(str, opencv)) or '-'}.",
        f"- Commit: {report['commit'] or 'not known'}. App {report['app_version']}.",
        f"- {report['rounds']} rounds; live a shot each {report['every_s']:g} s. Nothing was "
        "sent to OpenGolfSim.",
        f"- Other programs: {report['note'].rstrip('. ') or 'no note (option --note)'}.",
        f"- Made: {report['created_utc']}.",
    ]
    if report["stopped"] is not None:
        out.append(f"- **The run was stopped before its end ({report['stopped']}).**")
    out += [
        "",
        "Each variant of each round ran in a new process. Each live variant played the synthetic "
        "session again and wrote its own records. The offline variants and `app-threads` used "
        "the records of the first `live` run of the session. The first shot of each process does "
        "not count. The time is `times.duration_ms` (the calculation).",
        "",
        "## The calculation (ms)",
        "",
        "| Session | Variant | Shots | Missing | Median | Largest | Median of each round "
        "| Against offline, same record | Different results | BLAS threads "
        "| Load of the computer (%) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in report["table"]:
        gap = r["against_offline_ms"]
        out.append(
            f"| {r['session']} | {r['variant']} | {r['n']} | {r['missing']['missing']} "
            f"| {_ms(r['median_ms'])} | {_ms(r['largest_ms'])} "
            f"| {', '.join(_ms(v) for v in r['round_medians_ms'])} "
            f"| {'-' if gap is None else f'{gap:+.0f}'} | {_text(r['different_results'])} "
            f"| {'/'.join(r['blas_threads']) or '-'} "
            f"| {', '.join(f'{v:g}' for v in r['load_percent']) or '-'} |"
        )
    out += ["", *_missing_text(report)]
    out += [
        "",
        "## The parts (median, ms)",
        "",
        "`detect`: the detector, and in the worker processes also the flight fit, which runs "
        "at the same time. `spin`: the full spin step; its parts are the pixels of the "
        "images (`prepare`, thread pool), the searches of the two anchors (`anchors`, one "
        "thread), the other images (`track`, thread pool) and the last fits (`fits`). `CPU`: "
        "the processor time of the process during the calculation. `App threads`: the part of "
        "it of the threads of the app (the mean, see the next section). In a live variant with "
        "the worker processes (`live`, `live-sim-loop`, `live-workers1`), `CPU` is the processor "
        "time of the two workers, and `App threads` is not a part of it. `Pool`: the time to make "
        "a pool of 4 threads, to run 4 empty jobs and to end it (measured after the shots).",
        "",
        "| Session | Variant | Detect | Spin | Prepare | Anchors | Track | Fits | Other | CPU "
        "| App threads | Pool |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in report["table"]:
        p = r["parts_ms"]
        names = ("detect", "spin", "spin_prepare", "spin_anchors", "spin_track", "spin_fits")
        cells = " | ".join(_ms(p[k]) for k in (*names, "other"))
        out.append(
            f"| {r['session']} | {r['variant']} | {cells} | {_ms(r['cpu_ms'])} "
            f"| {_text(r['app_cpu_ms'])} | {_text(r['pool_ms'])} |"
        )
    out += [
        "",
        "## The threads of the app (processor time in one calculation, mean, ms)",
        "",
        "The sum over all the counted shots divided by their number. The limit of this measure: "
        "Windows counts the time of a thread in steps of approximately 15.6 ms. There, one shot "
        "tells nothing, and with few shots a small value (or no value) is not exact. The threads "
        "`sim-...` are the simulated controller: the real app does not have them.",
        "",
    ]
    for r in report["table"]:
        if VARIANTS[r["variant"]].kind != "offline":
            names = ", ".join(f"{n} {_cpu(v)}" for n, v in r["app_threads_cpu_ms"].items())
            out.append(f"- {r['session']}, `{r['variant']}`: {names or 'none'}.")
    out += ["", "## The variants", ""]
    out += [f"- `{name}`: {VARIANTS[name].text}." for name in report["variants"]]
    out += ["", "## How to read it", ""]
    out += [f"- {text}" for text in READING]
    out.append("")
    return "\n".join(out)


#: How to read the table of ``--compare`` (README of the host software: the same content).
READING = (
    "`offline-pause` minus `offline` is the effect of the pause between two shots (an idle "
    "processor before the calculation). In `live` the processor is not idle there: the app does "
    "the work of the shot itself (the frames, the write and the read of the record) directly "
    "before the calculation.",
    "`live-app-process` minus `live` is the gain of the worker processes (issue #571). `offline` "
    "calculates in one process with the threads of BLAS, of the detector and of the spin step, as "
    "`live-app-process`: `live` can be faster than `offline`.",
    "OpenCV has one thread in each variant, as in the app (issue #604): it is not a cause of a "
    "difference. In a report from before that change it had more threads in the variants that "
    "calculate outside the worker processes: do not compare their times with this report.",
    "`app-threads` minus `offline` is the effect of the threads of the app.",
    "`live-sim-loop` minus `live` is the effect of the fast loop of the simulated controller "
    "(only in this tool).",
    "`live-app-process` minus `offline-pause` is the rest of the live path.",
    "When a variant with one BLAS thread or without the pool has no difference between live and "
    "offline, but the usual variants have one, these threads are a part of the cause.",
    "When one BLAS thread makes live AND offline faster, the threads of the calculation compete "
    "for the processor (more on a busy computer). Then a limit of the BLAS threads is a gain for "
    "both paths, but it is not the cause of a difference between live and offline.",
    'One BLAS thread can change the last digits of a result (the column "Different results"). '
    "This column has only the shots that count, and only the variants with the same record files "
    'as `offline` (else "-").',
    "Look at the median of each round: when the rounds do not agree, the difference is not "
    "conclusive.",
)


def _cpu(value: float) -> str:
    return f"{value:.1f}" if value >= 1 else f"{value:.2g}"


def _missing_text(report: Mapping[str, Any]) -> list[str]:
    """The missing shots of the comparison, and the messages of the app in the live runs."""
    out = [
        "## Missing shots",
        "",
        "A shot is missing if it has no result `ok` or `partial` (the analysis failed, or the "
        "shot is lost: no result came or the shot was not played), or if the app halted it. A "
        "missing shot is not in the medians: a failed analysis is fast. The first shot of each "
        "process is in this table.",
        "",
    ]
    bad = [r for r in report["table"] if r["missing"]["missing"]]
    if bad:
        out += [
            "| Session | Variant | Shots of all rounds | Without `ok` or `partial` "
            "| Of them lost | Halted | Results |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for r in bad:
            m = r["missing"]
            words = ", ".join(f"{k} {v}" for k, v in m["results"].items())
            out.append(
                f"| {r['session']} | {r['variant']} | {m['shots']} | {m['no_data']} "
                f"| {m['lost']} | {m['halted']} | {words} |"
            )
    else:
        out.append("None: 0 in each row of the table above.")
    # The same text of more than one live run is one line (the app gives some warnings in each
    # session).
    runs: dict[str, list[str]] = {}
    for j in report.get("jobs", ()):
        run = f"{j['session']}, `{j['variant']}`, round {j['round']}"
        app = j.get("app") or {}
        for text in dict.fromkeys([*app.get("end_errors", ()), *app.get("messages", ())]):
            runs.setdefault(text, []).append(run)
    problems = [
        f"{text} ({where[0]}" + (f", and {len(where) - 1} more live runs)" if where[1:] else ")")
        for text, where in runs.items()
    ]
    if problems:
        out += ["", "## Warnings and errors of the app", ""]
        out += [f"- {text}" for text in problems[:40]]
        if len(problems) > 40:
            out.append(f"- ... and {len(problems) - 40} more (see the JSON file).")
    return out


def source_names(sources: Sequence[PlaySource]) -> list[str]:
    """The name of each session in the report of ``--compare``: the folder name without its
    date and time. Sessions with the same name get their number in the run and their number of
    shots."""
    names = [source.folder.name.split("_", 2)[-1] for source in sources]
    return [
        name if names.count(name) == 1 else f"{name} (session {k}, {planned_shots(source)} shots)"
        for k, (name, source) in enumerate(zip(names, sources, strict=True), 1)
    ]


def check_compare_output(output: Path) -> None:
    """Refuse an output folder that already has a comparison: its data stays as it is."""
    for name in ("compare", COMPARE_MD, COMPARE_JSON):
        if (Path(output) / name).exists():
            raise LiveTimeError(
                f'the output folder already has a comparison ("{name}"). Give another folder '
                "with --output, or remove the old comparison. Nothing was changed"
            )


def write_compare(report: Mapping[str, Any], output: Path, say: Say) -> bool:
    """Write the report of ``--compare`` (``report``: without its table). The measured data is
    written first: it is not lost when a table cannot be made. True if the report is
    complete."""
    data = Path(output) / COMPARE_JSON

    def write_json(obj: Mapping[str, Any]) -> None:
        data.write_text(json.dumps(obj, indent=1) + "\n", encoding="utf-8", newline="\n")

    write_json({**report, "table": None})
    try:
        full = {**report, "table": compare_rows(report["jobs"])}
        text = compare_markdown(full)
        (Path(output) / COMPARE_MD).write_text(text, encoding="utf-8", newline="\n")
        write_json(full)
    except Exception as exc:
        say(
            f"ERROR   The tables of the report were not made ({type(exc).__name__}: "
            f"{_one_line(str(exc))}). The measured data of each variant is not lost: {data} "
            '("jobs").'
        )
        return False
    say("")
    say(text)
    say(f"Report: {Path(output) / COMPARE_MD}")
    say(f"Data:   {data}")
    return True


def run_compare(
    sources: Sequence[PlaySource],
    output: Path,
    *,
    names: Sequence[str],
    rounds: int,
    every_s: float,
    note: str,
    folders: Mapping[str, Path | str | None],
    say: Say,
) -> int:
    """``--compare``: each variant of each session and round in a new process, then the report.
    Ctrl+C keeps the variants that ended."""
    done: list[dict[str, Any]] = []
    stopped: str | None = None
    work = Path(output) / "compare"
    work.mkdir(parents=True, exist_ok=True)
    try:
        sessions = source_names(sources)
        for number in range(1, rounds + 1):
            for k, source in enumerate(sources):
                played = work / f"r1-s{k + 1}-live"
                for name in compare_order(names, number):
                    root = work / f"r{number}-s{k + 1}-{name}"
                    root.mkdir()
                    job = {
                        "variant": name,
                        "source": str(Path(source.folder).absolute()),
                        "played": None if name == "live" else str(_played_folder(played)),
                        "root": str(root.absolute()),
                        "every_s": every_s,
                    }
                    file = root / "job.json"
                    file.write_text(json.dumps(job), encoding="utf-8")
                    command = [sys.executable, "-m", "flopshot.runner.livetime"]
                    ended = subprocess.run(
                        [*command, "--compare-job", str(file)], capture_output=True, text=True
                    )
                    result = root / "result.json"
                    if ended.returncode != 0 or not result.is_file():
                        lines = (ended.stderr or ended.stdout).strip().splitlines() or ["-"]
                        raise LiveTimeError(f"{name}: {lines[-1]}")
                    data = json.loads(result.read_text(encoding="utf-8"))
                    session = sessions[k]
                    same = VARIANTS[name].kind != "live" or root == played
                    done.append(
                        {
                            "round": number,
                            "source": k + 1,
                            "session": session,
                            "variant": name,
                            "same_records": same,
                            **data,
                        }
                    )
                    times = [r["duration_ms"] for r in data["rows"] if _counted(r)]
                    missing = missing_shots([data])["missing"]
                    say(
                        f"Round {number}, {session}, {name}: {len(times)} shots, median "
                        f"{_ms(_median(times))} ms"
                        + (f", {missing} SHOTS ARE MISSING" if missing else "")
                    )
    except KeyboardInterrupt:
        stopped = "Ctrl+C"
    except LiveTimeError as exc:
        stopped = f"error: {_one_line(str(exc))}"
    except Exception as exc:  # the report keeps the variants that ended
        stopped = f"error: {_one_line(f'{type(exc).__name__}: {exc}')}"
    if stopped is not None:
        say(f"The run stopped: {stopped}")
    if not done:
        say("ERROR   No variant was measured: no report.")
        return 1
    from flopshot import __version__

    libraries = next((j["threads"] for j in done if not VARIANTS[j["variant"]].one_blas), {})
    report = {
        "format": "flopshot-live-compare",
        "format_version": 1,
        "created_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "computer": computer_info(),
        "commit": _commit(),
        "app_version": __version__,
        "note": note,
        "rounds": rounds,
        "every_s": every_s,
        "variants": list(names),
        "stopped": stopped,
        "libraries": libraries,
        "jobs": done,
    }
    written = write_compare(hide_folders(report, folder_names(folders)), output, say)
    return 0 if written and stopped is None else 1


def _run_compare_job(file: Path) -> int:
    """The process of one variant (``--compare-job``): reads the job, writes ``result.json``
    beside it."""
    job = json.loads(Path(file).read_text(encoding="utf-8"))
    try:
        result = compare_job(job, lambda text: None)
    except LiveTimeError as exc:
        print(f"ERROR   {exc}", file=sys.stderr)
        return 1
    (Path(file).parent / "result.json").write_text(json.dumps(result), encoding="utf-8")
    return 0


def _variants(text: str) -> list[str]:
    names = [n.strip() for n in text.split(",") if n.strip()]
    unknown = [n for n in names if n not in VARIANTS]
    if unknown:
        raise argparse.ArgumentTypeError(
            f"unknown variant {', '.join(unknown)}: give names of {', '.join(VARIANTS)}"
        )
    # ``live`` makes the records of the other variants, ``offline`` is the base of the report.
    return [n for n in VARIANTS if n in names or n in ("live", "offline")]


# ---------------------------------------------------------------- the command


def default_work_folder() -> Path:
    """``%USERPROFILE%\\FlopShot\\live-time``: not in the repository (the images of the sets
    do not go into the repository)."""
    return Path.home() / "FlopShot" / "live-time"


def _distances(text: str) -> list[float]:
    try:
        out = [float(part) for part in text.split(",") if part.strip()]
    except ValueError:
        raise argparse.ArgumentTypeError("give the distances in metres with commas") from None
    if not out:
        raise argparse.ArgumentTypeError("give one distance or more")
    return out


def _endpoint(text: str) -> tuple[str, int]:
    from flopshot.link.transport import parse_host_port

    try:
        return parse_host_port(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "give the host and the port, for example 127.0.0.1:3111 (no default: OpenGolfSim "
            f"plays each synthetic shot as a real shot): {exc}"
        ) from None


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m flopshot.runner.livetime",
        description="Time test of the live analysis (issue #93): play synthetic sessions as "
        "live shots with the simulated controller and measure the time from the impact to the "
        "shot data. It never opens a serial port or a real camera, and it sends nothing to "
        "OpenGolfSim unless --opengolfsim-send is given.",
    )
    p.add_argument(
        "--set",
        dest="sets",
        action="append",
        metavar="NAME[:COUNT]",
        help="a set of flopshot-synth sets, with its number of shots (default: "
        + ", ".join(DEFAULT_SETS)
        + "). Give the option again, or names with commas, for more sets",
    )
    p.add_argument(
        "--count",
        type=int,
        default=DEFAULT_COUNT,
        help=f"the shots of each set and distance without its own count ({DEFAULT_COUNT})",
    )
    p.add_argument(
        "--distance",
        type=_distances,
        default=list(DEFAULT_DISTANCES_M),
        help="the distances, m, with commas (0.5,0.7)",
    )
    p.add_argument("--profile", default=None, help="the profile of the sets (study)")
    p.add_argument(
        "--size",
        choices=("full", "ci"),
        default="full",
        help="full: 1280 x 800 pixels, the real load (default). ci: 320 x 200, only to try "
        "the tool",
    )
    p.add_argument(
        "--sets",
        dest="sets_folder",
        type=Path,
        help="the folder of the rendered sets; a session that it has is not rendered again "
        "(default: FlopShot\\live-time\\sets in the user folder)",
    )
    p.add_argument(
        "--sessions",
        type=Path,
        action="append",
        metavar="FOLDER",
        help="play these synthetic sessions (a session folder, or a folder with session "
        "folders) and render nothing. Then --set, --count, --distance, --profile and --size "
        "do not apply",
    )
    p.add_argument("--workers", type=int, default=2, help="the render processes (2)")
    p.add_argument(
        "--every",
        type=float,
        help="a shot each S seconds (default: the spacing of the session, 15 s)",
    )
    p.add_argument(
        "--speed",
        type=float,
        default=1.0,
        help="divide the time between two shots of the session by this (1)",
    )
    p.add_argument(
        "--output",
        type=Path,
        help="the folder of the report and of the played sessions (default: "
        "FlopShot\\live-time\\<date and time> in the user folder)",
    )
    p.add_argument(
        "--note",
        default="",
        help='a text for the report, for example "OpenGolfSim runs on the practice range"',
    )
    p.add_argument(
        "--slow-speed",
        type=float,
        help='another speed limit of the group "slow wedge shots", m/s (default: '
        "1.05 x the ball diameter / the flash interval: 25.6 m/s with 1750 us)",
    )
    p.add_argument(
        "--target", type=float, default=TARGET_S, help=f"the time target, s ({TARGET_S:g})"
    )
    p.add_argument(
        "--opengolfsim-send",
        type=_endpoint,
        metavar="HOST:PORT",
        help="ALSO switch on the OpenGolfSim output of the app: OpenGolfSim then plays each "
        "synthetic shot as a real shot (use the practice range). The host and the port are "
        "mandatory. Without this option the tool sends nothing to OpenGolfSim",
    )
    p.add_argument(
        "--compare",
        action="store_true",
        help="compare the calculation of the same records live and offline, in turn, and write "
        f"{COMPARE_MD} (issue #325). Sends nothing to OpenGolfSim. Default time between two "
        f"shots: {COMPARE_EVERY_S:g} s",
    )
    p.add_argument(
        "--rounds",
        type=int,
        default=COMPARE_ROUNDS,
        help=f"with --compare: how many times each variant runs ({COMPARE_ROUNDS})",
    )
    p.add_argument(
        "--variants",
        type=_variants,
        default=list(VARIANTS),
        help="with --compare: the variants, with commas (live and offline always run): "
        + ", ".join(VARIANTS),
    )
    p.add_argument("--compare-job", type=Path, help=argparse.SUPPRESS)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    environment_ok = prepare_environment()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.count < 1:
        parser.error("--count must be 1 or more")
    if args.every is not None and args.every <= 0:
        parser.error("--every must be more than 0")
    if args.speed <= 0:
        parser.error("--speed must be more than 0")
    if args.target <= 0:
        parser.error("--target must be more than 0")
    if args.slow_speed is not None and args.slow_speed <= 0:
        parser.error("--slow-speed must be more than 0")
    if not 1 <= args.workers <= 32:
        parser.error("--workers must be 1 to 32")
    if args.compare_job is not None:
        return _run_compare_job(args.compare_job)
    if args.compare and args.opengolfsim_send is not None:
        parser.error("--compare sends nothing to OpenGolfSim: not with --opengolfsim-send")
    if args.compare and args.speed != 1.0:
        parser.error("--compare uses --every, not --speed")
    if args.rounds < 1:
        parser.error("--rounds must be 1 or more")

    def say(text: str) -> None:
        print(text, flush=True)

    if not environment_ok:
        say("WARNING OpenCV was loaded before the app set its environment.")
    from flopshot.synth.sets.profiles import DEFAULT_PROFILE

    profile = args.profile or DEFAULT_PROFILE
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    output: Path = args.output if args.output is not None else default_work_folder() / stamp
    cache: Path | None = None
    try:
        if args.compare:
            check_compare_output(output)
        # The played sessions are written into the output folder: the app does not arm with
        # too little free space, and then no shot has shot data.
        check_output_disk(output)
        if args.sessions:
            sources = find_sessions(args.sessions)
        else:
            cache = args.sets_folder or default_work_folder() / "sets"
            sources = make_sets(
                cache,
                parse_sets(args.sets, args.count),
                distances=args.distance,
                profile=profile,
                size=args.size,
                workers=args.workers,
                say=say,
            )
    except LiveTimeError as exc:
        say(f"ERROR   {exc}")
        return 1
    except KeyboardInterrupt:
        say(
            "Ctrl+C: the render stopped. No shot was played: no report. If the next run tells "
            "that a session is not in the index, remove that session folder."
        )
        return 1
    except Exception as exc:  # for example a render process that stopped
        say(f"ERROR   The render stopped: {_one_line(f'{type(exc).__name__}: {exc}')}")
        return 1
    if args.compare:
        return run_compare(
            sources,
            output,
            names=args.variants,
            rounds=args.rounds,
            every_s=args.every if args.every is not None else COMPARE_EVERY_S,
            note=args.note,
            folders=report_folders(output, cache, args.sessions),
            say=say,
        )
    if args.opengolfsim_send is not None:
        host, port = args.opengolfsim_send
        say(
            f"OpenGolfSim output ON: each synthetic shot goes to {host}:{port} as a real shot. "
            "Use the practice range."
        )
    else:
        say("The tool sends nothing to OpenGolfSim.")
    shots: list[ShotTimes] = []
    sessions: list[dict[str, Any]] = []
    load_before = cpu_times()
    code = 0
    stopped: str | None = None
    load_s: float | None = None
    warm_s: float | None = None
    planned = 0
    try:
        planned = sum(planned_shots(source) for source in sources)
        load_s = analysis_load_s()
        if any(marked_ball(_records_of(source.folder)) for source in sources):
            warm_s = spin_warm_up_s()
        for k, source in enumerate(sources, 1):
            say(f"Play session {k} of {len(sources)}: {source.folder.name}")
            probe, info = play_session(
                source,
                output / "played",
                every_s=args.every,
                speed=args.speed,
                opengolfsim=args.opengolfsim_send,
                say=say,
            )
            shots.extend(probe.shots.values())
            sessions.append(info)
            if info["end_errors"]:
                code = 1
            if info["stopped"] is not None:
                stopped = str(info["stopped"])
                break
    except LiveTimeError as exc:
        stopped = f"error: {_one_line(str(exc))}"
    except KeyboardInterrupt:
        stopped = "Ctrl+C"
    except Exception as exc:  # the report keeps the shots that were measured
        stopped = f"error: {_one_line(f'{type(exc).__name__}: {exc}')}"
    if stopped is not None:
        code = 1
        if stopped.startswith("Ctrl+C"):
            say("Ctrl+C: the run stops. The report has the shots that were measured.")
        else:
            say(f"ERROR   The run stopped: {stopped.removeprefix('error: ')}")
    if not shots:
        say("ERROR   No shot was measured: no report.")
        return 1
    report = build_report(
        shots,
        sessions,
        target_s=args.target,
        slow_speed_mps=args.slow_speed,
        note=args.note,
        options={
            "sets": None if args.sessions else [list(s) for s in parse_sets(args.sets, args.count)],
            "distances_m": None if args.sessions else list(args.distance),
            "profile": None if args.sessions else profile,
            "size": None if args.sessions else args.size,
            "given_sessions": bool(args.sessions),
            "every_s": args.every,
            "speed": args.speed,
        },
        load_percent=cpu_load_percent(load_before, cpu_times()),
        opengolfsim_output=args.opengolfsim_send is not None,
        load_s=load_s,
        warm_up_s=warm_s,
        stopped=stopped,
        planned=planned or None,
        folders=report_folders(output, cache, args.sessions),
    )
    paths = write_report(report, output)
    say("")
    for name, g in report["groups"].items():
        total = g["total"] or {}
        say(
            f"{name}: {g['shots']} shots, {g['no_shot_data']} without shot data, total median "
            f"{_s(total.get('median_ms'))} s, largest {_s(total.get('largest_ms'))} s, "
            f"{g['above_target']} at {args.target:g} s or more: "
            f"{g['verdict']}{' (not counted)' if name == SLOW_GROUP else ''}"
        )
    if report["stopped"] is not None:
        say(
            f"The run was stopped: {report['stopped']['measured']} of {planned or '?'} shots "
            "were measured."
        )
    say(f"Result: {report['verdict']}")
    say(f"Report: {paths['md']}")
    say(f"Data:   {paths['json']} and {paths['csv']}")
    return max(code, exit_code(report))


def report_folders(
    output: Path, cache: Path | None, sessions: Sequence[Path] | None
) -> dict[str, Path | str | None]:
    """The folders of the computer that the texts of the report must not have
    (``folder_names``)."""
    folders: dict[str, Path | str | None] = {"<output>": output, "<sets>": cache}
    for k, folder in enumerate(sessions or (), 1):
        folders[f"<sessions {k}>"] = folder
    with contextlib.suppress(OSError, RuntimeError):
        folders["<home>"] = Path.home()
    folders["<temp>"] = tempfile.gettempdir()
    return folders


if __name__ == "__main__":
    sys.exit(main())
