"""The time test of the live analysis (task V5-T4, issue #93).

    python -m flopshot.runner.livetime [--set NAME[:COUNT]] [--count N] [--distance 0.5,0.7]
                                       [--profile study] [--size full|ci] [--sets FOLDER]
                                       [--sessions FOLDER] [--every S | --speed F]
                                       [--output FOLDER] [--note TEXT] [--slow-speed V]
                                       [--target S] [--opengolfsim-send HOST:PORT]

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
5. ``analysis``: the calculation (``times.duration_ms`` of ``analysis.json``).
6. ``result``: to the end of the write of ``analysis.json`` in the storage writer.
7. ``event``: to the event ``AnalysisWritten`` at a listener of the app. This is the moment
   "the shot data is available". The user interface gets its events from a queue that a timer
   reads each ``UI_DRAIN_MS`` (``flopshot.ui.bridge.DRAIN_INTERVAL_MS``): the screen shows the
   data at most that time later, plus the time to draw. This time is not in the total.

The events of stages 1, 2 and 7 are public events of ``CaptureApp``; the tool takes the time
in its listener (it runs in the core thread). The live analysis has no public event for the
start of a job and for the write of the file. Thus the tool puts a wrapper around two
functions of the ``LiveAnalysis`` object of its own app (``_one``: one job; ``_submit_write``:
the write task). The wrappers only take times. The product code does not change.

**Not in the time:** the time from a real camera to the computer (the test cameras give the
frame 30 ms and 34 ms after the camera trigger; task V12-T6 measures the full time with the
board), and the time from the event to the screen (see stage 7).

**The group "slow wedge shots".** A shot is in this group if the club of the source record
is a wedge (``WEDGE_CLUBS``) and the ball speed is below ``SLOW_MARGIN`` (1.05) times the
speed at which two ball images of consecutive flashes touch: the ball diameter divided by the
flash interval of the record (24.4 m/s with 1750 us; with the margin 25.6 m/s). The margin:
the path of the ball is not parallel to the image, and the blur joins ball images that almost
touch. The ball speed is that of the analysis result if it has one, else that of the truth of
the synthetic shot. The analysis result does not tell if the overlap fit ran. The detector
fits such ball images with the overlap fit (vision design, section 7.3, step 12), which takes
more time. The owner accepted this time for now (issue #253): the group is in the report, but
it does not count for the target.

**OpenGolfSim.** The owner starts OpenGolfSim himself as a load on the computer. The tool
sends nothing to it. Only with ``--opengolfsim-send HOST:PORT`` (the host and the port are
mandatory: no default) the OpenGolfSim output of the app is on during the measure: then
OpenGolfSim plays each synthetic shot as a real shot.

This module does not import Qt.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import platform
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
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
    "read": "read the record (first shot: load the analysis)",
    "analysis": "calculation (duration_ms)",
    "result": "calculation end to analysis.json written",
    "event": "analysis.json written to the event AnalysisWritten",
}
#: The longest wait for the results of the last shots after the player ended (seconds).
END_WAIT_S = 120.0
REPORT_MD = "live-time.md"
REPORT_JSON = "live-time.json"
REPORT_CSV = "live-time.csv"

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

    def total_ms(self) -> float | None:
        if self.event_ns is None:
            return None
        return (self.event_ns - self.impact_ns) / 1e6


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
        self.player: Any = None
        self.sim_clock: Any = None
        self.analysis: Any = None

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
                shot.result = event.result if event.ok else "not written"
                shot.duration_ms = event.duration_ms
                speed = event.shot.get("ball_speed_mps") if event.ok else None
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
            impact_ns=to_ns(round(float(impact_us)) + played.offset_us),
            trigger_ns=to_ns(played.trigger_us),
            started_ns=now,
        )

    # --- after the session

    def results_open(self) -> int:
        """Shots that the core completed and whose event ``AnalysisWritten`` did not come."""
        return sum(1 for s in self.shots.values() if s.event_ns is None)

    def read_files(self, folder: Path) -> None:
        """Read ``analysis.json`` of each record: the time check of the file and the
        versions."""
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


def _source_club(record_dir: Path) -> str | None:
    """The club label of the source record (``labels.json``), else None."""
    try:
        obj = json.loads((Path(record_dir) / "labels.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    club = obj.get("club") if isinstance(obj, dict) else None
    return club if isinstance(club, str) else None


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


#: The modules that the analysis thread loads at the first shot of a session.
ANALYSIS_MODULES = (
    "flopshot.analysis.detect",
    "flopshot.analysis.pipeline",
    "flopshot.analysis.result",
    "flopshot.synth.calibration",
)


def analysis_load_s() -> float | None:
    """The time to load the analysis code in a new Python process (seconds), else None.

    The analysis thread of the app loads this code at the first shot of a session
    (``LiveAnalysis._prepare``). The process of this tool has loaded it before the first shot
    (the session player uses a part of it), so stage 4 of the first shot does not show it."""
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
                    stale = [
                        p
                        for p in (job.folder(root).iterdir() if job.folder(root).is_dir() else ())
                        if p.is_dir() and p.name.endswith("_" + job.name)
                    ]
                    if stale:
                        raise LiveTimeError(
                            f"the folder of the sets has a session {job.name} that is not in "
                            "its index (a stopped run?). Remove that session folder, then start "
                            "again."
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
) -> tuple[Probe, dict[str, Any]]:
    """Play one synthetic session as live shots and measure each shot. The path is that of
    ``flopshot-record --sim --play`` (``flopshot.runner.cli``), with the live analysis on."""
    from flopshot.core.app import CaptureApp, SessionParams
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
    sim = make_sim_setup(player=player)
    app = None
    load_before = cpu_times()
    process_before = time.process_time()
    wall_before = time.perf_counter()
    try:
        if sim.server.port == OPENGOLFSIM_PORT:
            raise LiveTimeError("the simulated controller got the port of OpenGolfSim: start again")
        ogs_config = None
        if opengolfsim is not None:
            from flopshot.output.integration import OpenGolfSimConfig
            from flopshot.output.shotvalues import SPIN_IF_NONE_DEFAULT

            # The played records have no club label: send the default spin, so that
            # OpenGolfSim gets each shot.
            ogs_config = OpenGolfSimConfig(
                enabled=True,
                host=opengolfsim[0],
                port=opengolfsim[1],
                spin_if_none=SPIN_IF_NONE_DEFAULT,
            )
        params = played_params(SessionParams(f"live-time-{player.source.name}", data_root), player)
        app = CaptureApp(
            params,
            TcpTransport("127.0.0.1", sim.server.port),
            sim.cameras,
            listeners=[probe, truth_writer],
            opengolfsim=ogs_config,
            live_analysis=True,
        )
        truth_writer.bind(app)
        app.start()
        assert app.session is not None
        folder = Path(app.session.folder)
        probe.bind(app, player, sim.server.controller.clock)
        said = 0
        done_at: float | None = None
        while True:
            time.sleep(0.05)
            sim.server.controller.test_ready()  # simulator only: see sim/controller.py
            for shot in list(probe.shots.values())[said:]:
                if shot.event_ns is None:
                    break  # the lines stay in the sequence of the shots
                say(_shot_line(shot))
                said += 1
            now = time.monotonic()
            if player.done.is_set() and done_at is None:
                done_at = now
            if done_at is None:
                continue
            all_seen = len(probe.shots) >= player.sent and probe.results_open() == 0
            if all_seen or now - done_at > end_wait_s:
                break
    finally:
        try:
            if app is not None and app.core is not None:
                app.end()
        finally:
            sim.close()
    for shot in list(probe.shots.values())[said:]:
        say(_shot_line(shot))
    probe.read_files(folder)
    wall = time.perf_counter() - wall_before
    info.update(
        {
            "played": len(probe.shots),
            "seconds": round(wall, 1),
            "computer_load_percent": cpu_load_percent(load_before, cpu_times()),
            # The processor time of this process, as a part of one core.
            "process_cores": round((time.process_time() - process_before) / wall, 2),
            "end_errors": list(app.end_errors) if app is not None else [],
            "messages": [f"{level} {source}: {text}" for level, source, text in probe.messages],
        }
    )
    return probe, info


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


def shot_row(shot: ShotTimes, slow_speed_mps: float | None) -> dict[str, Any]:
    """One row of the JSON and CSV output. Times are milliseconds after the impact."""
    stages = shot.stages_ms()
    total = shot.total_ms()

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
        "verdict": shot.verdict,
        "first_of_session": shot.first_of_session,
        "jobs_before": shot.jobs_before,
        "impact_from": shot.impact_from,
        "total_ms": None if total is None else round(total, 3),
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


def group_summary(rows: Sequence[Mapping[str, Any]], target_s: float) -> dict[str, Any]:
    """The numbers of one group: each stage and the total, the result words, the shots above
    the target and the verdict."""
    measured = [r for r in rows if r["total_ms"] is not None and r["capture_ms"] is not None]
    above = [r for r in measured if r["total_ms"] >= target_s * 1000.0]
    no_result = [r for r in rows if r not in measured]
    words: dict[str, int] = {}
    for r in rows:
        word = str(r["result"] or "no result")
        words[word] = words.get(word, 0) + 1
    if not measured:
        verdict = "NO RESULT"
    elif above or no_result:
        verdict = "ABOVE TARGET"
    else:
        verdict = "PASS"
    return {
        "shots": len(rows),
        "measured": len(measured),
        "no_result": len(no_result),
        "results": dict(sorted(words.items())),
        "stages": {name: _stats([r[f"{name}_ms"] for r in measured]) for name in STAGES},
        "total": _stats([r["total_ms"] for r in measured]),
        "above_target": len(above),
        "verdict": verdict,
    }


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
) -> dict[str, Any]:
    """The report object (the JSON output)."""
    rows = [shot_row(s, slow_speed_mps) for s in shots]
    names: list[str] = []
    for r in rows:
        if r["group"] not in names and r["group"] != SLOW_GROUP:
            names.append(r["group"])
    if any(r["group"] == SLOW_GROUP for r in rows):
        names.append(SLOW_GROUP)
    groups = {n: group_summary([r for r in rows if r["group"] == n], target_s) for n in names}
    counted = [g for n, g in groups.items() if n != SLOW_GROUP]
    if not counted or all(g["verdict"] == "NO RESULT" for g in counted):
        verdict = "NO RESULT"
    elif all(g["verdict"] == "PASS" for g in counted):
        verdict = "PASS"
    else:
        verdict = "ABOVE TARGET"
    versions: dict[str, list[Any]] = {}
    for s in shots:
        for key, value in s.versions.items():
            if value not in versions.setdefault(key, []):
                versions[key].append(value)
    from flopshot import __version__

    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "created_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "target_s": target_s,
        "verdict": verdict,
        "note": note,
        "opengolfsim_output": opengolfsim_output,
        "computer": computer_info(),
        "computer_load_percent": load_percent,
        "app_version": __version__,
        "commit": _commit(),
        "versions": versions,
        "ui_drain_ms": UI_DRAIN_MS,
        "analysis_load_s": load_s,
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


def _ms(value: Any) -> str:
    return "-" if value is None else f"{value:.0f}"


def _s(value: Any) -> str:
    return "-" if value is None else f"{value / 1000.0:.2f}"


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
    out += [
        f"- Result: **{report['verdict']}** (target: the shot data less than {target:g} s after "
        f'the impact; the group "{SLOW_GROUP}" is shown apart and does not count).',
        f"- Computer: {comp['processor']}, {comp['cores']} cores, "
        f"{'memory not known' if memory is None else f'{memory:g} GB memory'}, {comp['system']}, "
        f"Python {comp['python']}.",
        "- Load of all the processor cores during the run (this tool and all other programs): "
        f"{'not known' if load is None else f'{load:g} %'}.",
        f"- Other programs: {report['note'].rstrip('. ') or 'no note (option --note)'}.",
        "- OpenGolfSim output of the app during the measure: "
        f"{'ON (each shot was sent)' if report['opengolfsim_output'] else 'off (nothing sent)'}.",
        f"- Commit: {report['commit'] or 'not known'}. App {report['app_version']}. "
        f"{versions or 'No analysis result was read'}.",
        f"- Made: {report['created_utc']}.",
        "",
        "The time is from the impact of the played shot (the truth of the synthetic shot, in "
        "the clock of the simulated controller) to the event `AnalysisWritten` of the app. One "
        "clock: `time.perf_counter_ns()`. Not in the time: the time from a real camera to the "
        "computer (the test cameras give the frame 30 ms to 34 ms after the camera trigger), and "
        f"the event drain of the user interface (each {report['ui_drain_ms']} ms) with the time "
        "to draw.",
        "",
        f'Rule of the group "{SLOW_GROUP}": {report["slow_group"]["rule"]}. The speed is that '
        'of the analysis result, else that of the truth (column "from").',
        "",
        "## Sessions",
        "",
        "| Session | Shots | Image | Time (s) | Load of the computer (%) | This process (cores) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for s in report["sessions"]:
        out.append(
            f"| {s['session']} | {s['played']} of {s['records']} | {s['width']} x {s['height']} "
            f"| {s['seconds']:.0f} | {_text(s['computer_load_percent'])} | {s['process_cores']} |"
        )
    out += ["", "## Groups", ""]
    out += [
        "| Group | Shots | Results | Total median (s) | Total 90 % (s) | Total largest (s) "
        f"| {target:g} s or more | Result |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, g in report["groups"].items():
        total = g["total"] or {}
        words = ", ".join(f"{k} {v}" for k, v in g["results"].items())
        verdict = g["verdict"] + (" (not counted)" if name == SLOW_GROUP else "")
        out.append(
            f"| {name} | {g['shots']} | {words} | {_s(total.get('median_ms'))} "
            f"| {_s(total.get('p90_ms'))} | {_s(total.get('largest_ms'))} | {g['above_target']} "
            f"| {verdict} |"
        )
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
    rows = report["shots"]
    above = [r for r in rows if r["total_ms"] is not None and r["total_ms"] >= target * 1000.0]
    out += ["", f"## Shots at {target:g} s or more: {len(above)} of {len(rows)}", ""]
    if above:
        out += _shot_table(above)
    else:
        out.append("None.")
    missing = [r for r in rows if r["total_ms"] is None]
    if missing:
        out += ["", f"## Shots without a result event: {len(missing)}", ""]
        out += _shot_table(missing)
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
            f'Stage 4 "read" of the first shot of each session (ms): {text}. This tool has '
            "loaded the analysis code before the first shot. The app loads it in the analysis "
            "thread at the first shot of a session: in a new Python process on this computer "
            "that took "
            + ("a time that is not known" if load_s is None else f"{load_s:g} s")
            + " (not in the table; only the first shot of a session has it).",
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
    host, sep, port = text.rpartition(":")
    if not sep or not host.strip() or not port.strip().isdigit():
        raise argparse.ArgumentTypeError(
            "give the host and the port, for example 127.0.0.1:3111 (no default: OpenGolfSim "
            "plays each synthetic shot as a real shot)"
        )
    from flopshot.output.opengolfsim import validate_endpoint

    try:
        return validate_endpoint(host, int(port))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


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
        help='another speed limit of the group "slow wedge shots", m/s (default: the ball '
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

    def say(text: str) -> None:
        print(text, flush=True)

    if not environment_ok:
        say("WARNING OpenCV was loaded before the app set its environment.")
    from flopshot.synth.sets.profiles import DEFAULT_PROFILE

    profile = args.profile or DEFAULT_PROFILE
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    output: Path = args.output if args.output is not None else default_work_folder() / stamp
    try:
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
    if args.opengolfsim_send is not None:
        host, port = args.opengolfsim_send
        say(
            f"OpenGolfSim output ON: each synthetic shot goes to {host}:{port} as a real shot. "
            "Use the practice range."
        )
    else:
        say("The tool sends nothing to OpenGolfSim.")
    load_s = analysis_load_s()
    shots: list[ShotTimes] = []
    sessions: list[dict[str, Any]] = []
    load_before = cpu_times()
    code = 0
    try:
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
    except LiveTimeError as exc:
        say(f"ERROR   {exc}")
        code = 1
    except KeyboardInterrupt:
        say("Ctrl+C: the run stops. The report has the shots that were measured.")
        code = 1
    except Exception as exc:  # the report keeps the sessions that were measured
        say(f"ERROR   The run stopped: {type(exc).__name__}: {exc}")
        code = 1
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
    )
    paths = write_report(report, output)
    say("")
    for name, g in report["groups"].items():
        total = g["total"] or {}
        say(
            f"{name}: {g['shots']} shots, total median {_s(total.get('median_ms'))} s, largest "
            f"{_s(total.get('largest_ms'))} s, {g['above_target']} at {args.target:g} s or more: "
            f"{g['verdict']}{' (not counted)' if name == SLOW_GROUP else ''}"
        )
    say(f"Result: {report['verdict']}")
    say(f"Report: {paths['md']}")
    say(f"Data:   {paths['json']} and {paths['csv']}")
    return code


if __name__ == "__main__":
    sys.exit(main())
