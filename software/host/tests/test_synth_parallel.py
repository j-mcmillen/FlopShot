"""Renders in worker processes (``flopshot.synth.parallel``) give the images of one process.

The images of a session must be the same, bit for bit, for each number of workers: each unit of
work (one camera of one record) gets its noise seed from its identity. The tests use small
images and few shots, and at most 2 workers.
"""

from __future__ import annotations

import contextlib
import json
import multiprocessing
import os
import pickle
import platform
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from concurrent.futures import BrokenExecutor, CancelledError, Future
from concurrent.futures.process import BrokenProcessPool
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import threadpoolctl

from flopshot.synth import cli as synth_cli
from flopshot.synth import parallel
from flopshot.synth.cli import build_parser, full_swing_session
from flopshot.synth.objects import (
    BallPattern,
    ClubOptions,
    PlayerOptions,
    SceneOptions,
)
from flopshot.synth.parallel import (
    CameraTask,
    RenderFuture,
    RenderPool,
    camera_tasks,
    render_camera,
)
from flopshot.synth.render import RenderSettings
from flopshot.synth.session import SessionRenders, record_seed, write_session
from flopshot.synth.sets import build
from flopshot.synth.sets import cli as sets_cli
from flopshot.synth.shot import build_scene, render_shot

#: Objects of a record: the club, the legs that move (a movement function in the scene) and a
#: marked ball. Without the club shaft and the background: a fast test.
OBJECTS = SceneOptions(
    club=ClubOptions(shaft=False),
    player=PlayerOptions(sway_m=0.01),
    marked_ball=BallPattern("dots"),
)


def small_spec(seed: int = 5, shots: int = 2):
    return full_swing_session(seed=seed, shots=shots, scale=0.1, objects=OBJECTS)


def _files(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file() and p.name != "session.lock"
    }


def other_spec():
    """A session with another rig (the unit ``study``) and other render settings."""
    spec = full_swing_session(seed=6, shots=1, scale=0.1, unit="study")
    return replace(spec, settings=RenderSettings(supersample=4, blur_samples=4))


def test_a_session_with_workers_has_the_bytes_of_one_process(tmp_path: Path) -> None:
    serial = write_session(small_spec(), tmp_path / "serial")
    serial_other = write_session(other_spec(), tmp_path / "serial_other")
    # A pool of the caller for two sessions with different rigs and settings: each worker must
    # use the renderer of the rig and the settings of the task (``rig_key``).
    # (``write_session(workers=2)`` makes its own pool: the test of Ctrl+C below uses it.)
    with RenderPool(2) as pool:
        two = write_session(small_spec(), tmp_path / "two", pool=pool)
        two_other = write_session(other_spec(), tmp_path / "two_other", pool=pool)
    for a, b, pngs in ((serial, two, 4), (serial_other, two_other, 2)):
        first = _files(a.folder)
        assert len([n for n in first if n.endswith(".png")]) == pngs
        files = _files(b.folder)
        assert list(files) == list(first)
        for name in first:
            assert files[name] == first[name], name


def _slow_first(task: CameraTask) -> tuple[np.ndarray, np.ndarray | None]:
    """``render_camera``, 3 s later for the task with the seed 1 (in a worker process)."""
    if task.seed == 1:
        time.sleep(3.0)
    return render_camera(task)


class _SlowFirstPool(RenderPool):
    def submit(self, task: CameraTask) -> Future[tuple[np.ndarray, np.ndarray | None]]:
        return self._pool().submit(_slow_first, task)


def test_the_frames_come_in_their_order_when_a_later_frame_finishes_first() -> None:
    spec = small_spec(shots=1)
    rec = spec.items[0]
    scene = build_scene(rec.shot, spec.geometry)
    flashes = rec.pattern.flashes()
    frames = [
        camera_tasks(scene, spec.rig, flashes, seed=seed, settings=RenderSettings())[:1]
        for seed in (1, 2, 3)
    ]
    serial = [render_camera(f[0])[0] for f in frames]
    done: list[int] = []
    with _SlowFirstPool(2) as pool:
        for k, result in enumerate(pool.frames(frames)):
            done.append(k)
            assert np.array_equal(result[0][0], serial[k]), k
    assert done == [0, 1, 2]
    # The noise seeds make the three frames different: a wrong order is found.
    assert not np.array_equal(serial[0], serial[1])


def test_the_tasks_of_a_record_do_not_depend_on_the_order() -> None:
    spec = small_spec(shots=1)
    rec = spec.items[0]
    geometry = rec.geometry or spec.geometry
    scene = build_scene(rec.shot, geometry, extra=tuple(rec.extra), ball=rec.ball_object)
    tasks = camera_tasks(
        scene, spec.rig, rec.pattern.flashes(), seed=100, settings=RenderSettings()
    )
    # Camera B first, then camera A: the same images as ``render_shot`` (the serial path).
    images = {t.cam: render_camera(t)[0] for t in reversed(tasks)}
    fr = render_shot(
        rec.shot,
        geometry,
        spec.rig,
        rec.pattern,
        seed=100,
        extra=tuple(rec.extra),
        ball=rec.ball_object,
    )
    for cam in ("a", "b"):
        assert np.array_equal(fr.images[cam], images[cam])


def test_the_tasks_are_picklable() -> None:
    spec = small_spec(shots=1)
    rec = spec.items[0]
    scene = build_scene(rec.shot, spec.geometry, extra=tuple(rec.extra), ball=rec.ball_object)
    for task in camera_tasks(
        scene, spec.rig, rec.pattern.flashes(), seed=1, settings=RenderSettings()
    ):
        back = pickle.loads(pickle.dumps(task))
        assert np.array_equal(render_camera(back)[0], render_camera(task)[0])


def test_the_number_of_workers_is_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    for bad in (0, -1, 1.5, True):
        with pytest.raises(ValueError):
            RenderPool(bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        write_session(small_spec(shots=1), Path("unused"), workers=0)
    monkeypatch.setattr(parallel, "_IN_WORKER", True)
    with pytest.raises(RuntimeError):
        RenderPool(2)
    assert 1 <= parallel.default_workers() <= parallel.DEFAULT_WORKERS_MAX


def test_an_error_in_a_worker_stops_the_pool(tmp_path: Path) -> None:
    spec = small_spec(shots=1)
    rec = spec.items[0]
    scene = build_scene(rec.shot, spec.geometry)
    good = camera_tasks(scene, spec.rig, rec.pattern.flashes(), seed=1, settings=RenderSettings())
    bad = (replace(good[0], seed=-1),)  # a negative seed: NumPy refuses it in the worker
    pool = RenderPool(2)
    with pytest.raises(ValueError), pool:
        list(pool.frames([good, bad, good]))
    assert pool._executor is None


def test_the_default_of_workers_is_auto(monkeypatch: pytest.MonkeyPatch) -> None:
    # The tests run with the environment variable set to 1 (conftest.py).
    assert build_parser().parse_args(["session", "x"]).workers == 1
    assert build_parser().parse_args(["sets", "x"]).workers == 1
    monkeypatch.delenv("FLOPSHOT_SYNTH_WORKERS")
    for command in ("session", "sets"):
        assert build_parser().parse_args([command, "x"]).workers == parallel.default_workers()
    monkeypatch.setenv("FLOPSHOT_SYNTH_WORKERS", "  ")
    assert build_parser().parse_args(["session", "x"]).workers == parallel.default_workers()
    monkeypatch.setenv("FLOPSHOT_SYNTH_WORKERS", "3")
    assert build_parser().parse_args(["session", "x"]).workers == 3
    assert build_parser().parse_args(["sets", "x", "--workers", "2"]).workers == 2
    for bad in ("0", "x", "33"):
        monkeypatch.setenv("FLOPSHOT_SYNTH_WORKERS", bad)
        with pytest.raises(SystemExit):
            build_parser().parse_args(["session", "x"])


def test_the_command_option_workers() -> None:
    p = build_parser()
    assert p.parse_args(["session", "x"]).workers == 1
    assert p.parse_args(["session", "x", "--workers", "3"]).workers == 3
    assert p.parse_args(["session", "x", "--workers", "auto"]).workers == parallel.default_workers()
    assert p.parse_args(["sets", "x"]).workers == 1
    assert p.parse_args(["sets", "x", "--workers", "2"]).workers == 2
    assert p.parse_args(["session", "x", "--workers", "32"]).workers == parallel.WORKERS_LIMIT
    for bad in ("0", "x", "-2", "33", "62"):
        with pytest.raises(SystemExit):
            p.parse_args(["session", "x", "--workers", bad])
        with pytest.raises(SystemExit):
            p.parse_args(["sets", "x", "--workers", bad])


def test_too_many_workers_are_refused_before_the_session_is_made(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="32 or less"):
        RenderPool(parallel.WORKERS_LIMIT + 1)
    with pytest.raises(ValueError, match="32 or less"):
        write_session(small_spec(shots=1), tmp_path / "data", workers=62)
    assert not (tmp_path / "data").exists()


def test_a_broken_worker_gives_a_short_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A worker that ends without a result (``BrokenProcessPool``): the commands give a short
    message and exit code 1, not a traceback. No process is stopped in the test: a stub raises
    the error."""

    def broken(*_args: object, **_kw: object) -> None:
        raise BrokenProcessPool("A process in the process pool was terminated abruptly")

    assert issubclass(BrokenProcessPool, BrokenExecutor)
    monkeypatch.setattr(synth_cli, "write_session", broken)
    assert synth_cli.main(["session", str(tmp_path / "s"), "--workers", "2"]) == 1
    err = capsys.readouterr().err
    assert "a render worker stopped without a result" in err
    assert "Traceback" not in err
    monkeypatch.setattr(sets_cli, "write_job", broken)
    args = ["sets", str(tmp_path / "sets"), "--size", "ci", "--set", "chips", "--count", "1"]
    assert synth_cli.main([*args, "--distance", "0.6"]) == 1
    err = capsys.readouterr().err
    assert "chips" in err and "a render worker stopped without a result" in err


def _blas_threads() -> list[int]:
    """The thread limit of each BLAS library of this process."""
    return [
        lib["num_threads"] for lib in threadpoolctl.threadpool_info() if lib["user_api"] == "blas"
    ]


def test_a_worker_uses_one_blas_thread() -> None:
    with RenderPool(1) as pool:
        limits = pool._pool().submit(_blas_threads).result()
    if not limits:
        pytest.skip("threadpoolctl finds no BLAS library with a thread limit")
    assert set(limits) == {1}


def test_the_main_process_uses_one_blas_thread_while_it_writes(tmp_path: Path) -> None:
    before = _blas_threads()
    if not before:
        pytest.skip("threadpoolctl finds no BLAS library with a thread limit")
    seen: list[int] = []
    write_session(small_spec(shots=1), tmp_path, on_record=lambda _r: seen.extend(_blas_threads()))
    assert set(seen) == {1}
    assert _blas_threads() == before


def test_ctrl_c_in_the_main_process_stops_the_workers(tmp_path: Path) -> None:
    """A KeyboardInterrupt (Ctrl+C) while the records are written: no worker stays, and also
    the thread of the pool is at its end (issue #400)."""
    threads = set(threading.enumerate())

    def stop(_rec: object) -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        write_session(small_spec(), tmp_path / "data", on_record=stop, workers=2)
    assert multiprocessing.active_children() == []
    assert set(threading.enumerate()) <= threads


@pytest.fixture
def python_ctrl_c() -> Iterator[None]:
    """The handler of Python for Ctrl+C, also when the test run started with SIGINT ignored (a
    shell does this for a command in the background). A child process gets the default."""
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, before)


def _once_with_ctrl_c(monkeypatch: pytest.MonkeyPatch, owner: type, name: str) -> list[int]:
    """The next call of the method ``name`` of ``owner`` in this thread gets a SIGINT at its
    end. The list has one entry after it."""
    real = getattr(owner, name)
    sent: list[int] = []

    def method(self: object, *args: object) -> object:
        result = real(self, *args)
        if not sent and threading.current_thread() is threading.main_thread():
            sent.append(1)
            signal.raise_signal(signal.SIGINT)
        return result

    monkeypatch.setattr(owner, name, method)
    return sent


@pytest.mark.usefixtures("python_ctrl_c")
def test_ctrl_c_during_the_start_of_a_worker_does_not_lose_the_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The SIGINT comes when the process runs and the pool did not record it. A worker that the
    pool does not know never stops, and the main process then waits for it without an end."""
    spec = small_spec(shots=1)
    rec = spec.items[0]
    scene = build_scene(rec.shot, spec.geometry)
    task = camera_tasks(scene, spec.rig, rec.pattern.flashes(), seed=1, settings=RenderSettings())[
        0
    ]
    process = multiprocessing.get_context("spawn").Process
    sent = _once_with_ctrl_c(monkeypatch, process, "start")
    try:
        with pytest.raises(KeyboardInterrupt), RenderPool(1) as pool:
            pool.submit(task)
        assert sent == [1]
        assert multiprocessing.active_children() == []
    finally:
        for p in multiprocessing.active_children():  # only after a failure
            p.terminate()
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler


@pytest.mark.usefixtures("python_ctrl_c")
@pytest.mark.parametrize("call", ["result", "cancel"])
def test_ctrl_c_does_not_leave_the_lock_of_a_future_closed(
    call: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The SIGINT comes when the main thread has closed the lock of the future."""
    future: Future[object] = RenderFuture()
    with monkeypatch.context() as patch:
        sent = _once_with_ctrl_c(patch, threading.Condition, "__enter__")
        with pytest.raises(KeyboardInterrupt):
            getattr(future, call)()
        assert sent == [1]
    # Another thread (that of the pool) can use the future.
    other = threading.Thread(target=future.cancelled, daemon=True)
    other.start()
    other.join(timeout=30)
    assert not other.is_alive()


def test_a_render_future_gives_the_time_limit_and_the_error() -> None:
    future: Future[object] = RenderFuture()
    with pytest.raises(TimeoutError):
        future.result(timeout=0.01)
    future.set_exception(ValueError("a test"))
    with pytest.raises(ValueError, match="a test"):
        future.result()


#: The time limit, s, for ``result`` of a cancelled task. It is a limit against a block (a
#: blocked call never ends), not a measurement.
CANCELLED_LIMIT_S = 60.0


class _ResultInThread:
    """``future.result()`` in another thread: a blocked call does not block the test run."""

    def __init__(self, future: Future[object]) -> None:
        self.future = future
        self.error: BaseException | None = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        try:
            self.future.result()
        except BaseException as exc:
            self.error = exc

    def check_cancelled(self) -> None:
        self.thread.join(timeout=CANCELLED_LIMIT_S)
        ended = not self.thread.is_alive()
        if not ended:  # only after a failure: this ends the wait of the thread
            self.future.set_running_or_notify_cancel()
        assert ended, "result() of a cancelled task waits"
        assert isinstance(self.error, CancelledError)


def _a_task() -> CameraTask:
    spec = small_spec(shots=1)
    rec = spec.items[0]
    scene = build_scene(rec.shot, spec.geometry)
    return camera_tasks(scene, spec.rig, rec.pattern.flashes(), seed=1, settings=RenderSettings())[
        0
    ]


def test_the_result_of_a_cancelled_task_does_not_wait() -> None:
    future: Future[object] = RenderFuture()
    assert future.cancel()
    _ResultInThread(future).check_cancelled()


def test_the_result_of_a_task_that_the_stop_cancelled_does_not_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = _a_task()
    pool = RenderPool(1)
    futures = [pool.submit(task) for _ in range(6)]
    # The pool gives the first tasks to the worker. The last task does not start.
    last = futures[-1]
    real = parallel._stop_workers

    def stop(*args: object) -> None:
        # The thread of the pool cancels the tasks. If the workers end before it does this, the
        # tasks get ``BrokenProcessPool``: the test waits for the cancel.
        end = time.monotonic() + CANCELLED_LIMIT_S
        while not last.cancelled() and time.monotonic() < end:
            time.sleep(0.01)
        real(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(parallel, "_stop_workers", stop)
    pool.close(abort=True)
    assert last.cancelled()
    _ResultInThread(last).check_cancelled()  # type: ignore[arg-type]


def test_an_interrupted_wait_for_the_end_does_not_stop_the_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On Windows, one more Ctrl+C during the stop ends the wait with an ``InterruptedError``."""
    pool = RenderPool(1)
    pool.submit(_a_task())
    manager = pool._executor._executor_manager_thread  # type: ignore[union-attr]
    real, calls = parallel.wait_for_end, 0

    def interrupted(*args: object, **kw: object) -> object:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise InterruptedError(4, "Interrupted function call")
        return real(*args, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(parallel, "wait_for_end", interrupted)
    pool.close(abort=True)
    assert calls > 1
    assert not manager.is_alive() and not multiprocessing.active_children()


def test_a_cancel_from_another_thread_ends_the_wait_for_the_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waits = threading.Event()
    real = parallel.wait

    def wait(*args: object, **kw: object) -> object:
        waits.set()
        return real(*args, **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(parallel, "wait", wait)
    future: Future[object] = RenderFuture()
    result = _ResultInThread(future)
    assert waits.wait(timeout=CANCELLED_LIMIT_S)
    assert future.cancel()
    result.check_cancelled()


@pytest.mark.parametrize(
    "name", ["_processes", "_executor_manager_thread", "_result_queue", "_writer"]
)
def test_a_missing_private_name_of_python_gives_a_clear_error(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``close`` uses private names of ``concurrent.futures``. Without one of them it tells the
    name and the version of Python, and a second ``close`` can stop the workers."""
    pool = RenderPool(1)
    pool.submit(_a_task())
    executor = pool._executor
    assert executor is not None
    owner = executor._result_queue if name == "_writer" else executor
    try:
        with monkeypatch.context() as patch:
            patch.delattr(owner, name)
            with pytest.raises(RuntimeError) as error:
                pool.close(abort=True)
        assert f"attribute {name} " in str(error.value)
        assert platform.python_version() in str(error.value)
        assert pool._executor is executor
        pool.close(abort=True)
        assert multiprocessing.active_children() == []
    finally:
        for p in multiprocessing.active_children():  # only after a failure
            p.terminate()


def _part_of_a_result(started: str) -> None:
    """In a worker: send the first bytes of a result, make the file ``started``, then wait."""
    frame = sys._getframe()
    while "result_queue" not in frame.f_locals:
        assert frame.f_back is not None
        frame = frame.f_back
    pipe = frame.f_locals["result_queue"]._writer
    os.write(pipe.fileno(), struct.pack("!i", 1000) + b"part")
    Path(started).touch()
    time.sleep(600)


@pytest.mark.skipif(sys.platform == "win32", reason="a pipe of Windows gives complete messages")
def test_a_stop_while_a_worker_sends_a_result_ends_the_thread_of_the_pool(tmp_path: Path) -> None:
    """The thread of the pool waits for the other part of the result. That part never comes."""
    started = tmp_path / "started"
    pool = RenderPool(1)
    executor = pool._pool()
    executor.submit(_part_of_a_result, str(started))
    manager, results = executor._executor_manager_thread, executor._result_queue
    try:
        end = time.monotonic() + 120
        while not started.exists() and time.monotonic() < end:
            time.sleep(0.02)
        assert started.exists()
        pool.close(abort=True)
        assert not manager.is_alive()
        assert multiprocessing.active_children() == []
    finally:
        with contextlib.suppress(OSError):  # after a failure: the test run can end
            results._writer.close()


#: The time limit, s, for each wait of the test of a real SIGINT. It is a limit against a block
#: (a blocked command never ends), not a measurement: a stop needs less than 1 s.
SIGINT_LIMIT_S = 180.0


def _children(pid: int) -> dict[tuple[int, str], str]:
    """The child processes of ``pid`` that run (Linux): (process id, start time) and the
    command line."""
    found = {}
    for folder in Path("/proc").iterdir():
        if folder.name.isdigit():
            with contextlib.suppress(OSError):
                stat = (folder / "stat").read_text().rpartition(")")[2].split()
                if int(stat[1]) == pid and stat[0] != "Z":
                    line = (folder / "cmdline").read_bytes().replace(b"\0", b" ").decode()
                    found[int(folder.name), stat[19]] = line
    return found


def _runs(process: tuple[int, str]) -> bool:
    try:
        stat = Path(f"/proc/{process[0]}/stat").read_text().rpartition(")")[2].split()
    except OSError:
        return False
    return stat[19] == process[1] and stat[0] != "Z"


@pytest.mark.usefixtures("python_ctrl_c")
@pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="Windows cannot send Ctrl+C to one child process; the list of the workers is /proc",
)
def test_a_real_sigint_stops_the_command_sets_and_its_workers(tmp_path: Path) -> None:
    """``flopshot-synth sets --workers 2`` gets a SIGINT while the workers render (issue #400).
    The command ends, no worker stays, and a later run continues.

    The first session (no objects in the scene) is complete after some seconds. The sessions of
    ``club-cover`` need much more time: without the signal, the command renders for some tens
    of seconds more. Thus the signal comes in time also when this process has a pause."""
    out = tmp_path / "sets"
    command = [sys.executable, "-u", "-m", "flopshot.synth.cli", "sets", str(out)]
    command += ["--size", "ci", "--set", "full-irons,club-cover", "--distance", "0.5,0.6"]
    command += ["--workers", "2"]

    def log() -> str:
        return (tmp_path / "log.txt").read_text(encoding="utf-8")

    with (tmp_path / "log.txt").open("w", encoding="utf-8") as file:
        proc = subprocess.Popen([*command, "--count", "20"], stdout=file, stderr=subprocess.STDOUT)
    children: dict[tuple[int, str], str] = {}
    try:
        # The first line comes at the end of the first session. The workers then have the
        # tasks of the second session.
        end = time.monotonic() + SIGINT_LIMIT_S
        while " shots, " not in log() and proc.poll() is None and time.monotonic() < end:
            time.sleep(0.02)
        children = _children(proc.pid)
        workers = [p for p, line in children.items() if "multiprocessing.spawn" in line]
        assert len(workers) == 2, (log(), children)
        proc.send_signal(signal.SIGINT)
        proc.wait(timeout=SIGINT_LIMIT_S)
        assert [p for p in workers if _runs(p)] == []
        # The other child is the resource tracker of Python: it ends after the main process.
        end = time.monotonic() + SIGINT_LIMIT_S
        while any(map(_runs, children)) and time.monotonic() < end:
            time.sleep(0.02)
        assert not any(map(_runs, children))
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        for process in filter(_runs, children):
            os.kill(process[0], signal.SIGKILL)
    # Python ends as each program that a SIGINT stops (a shell shows 130).
    assert proc.returncode == -signal.SIGINT, log()
    assert log().rstrip().endswith("KeyboardInterrupt")
    index = json.loads((out / "sets.json").read_text(encoding="utf-8"))["sessions"]
    assert 1 <= len(index) < 4

    # As the README tells: remove the session that is not in the index, then start the command
    # again. The sessions of the index are not made again. One shot for each other session: the
    # key of a session does not have the number of shots, and the run needs less time.
    complete = {(out / entry["folder"]).resolve() for entry in index.values()}
    for path in list(out.rglob("session.json")):
        if path.parent.resolve() not in complete:
            shutil.rmtree(path.parent)
    again = subprocess.run(
        [*command, "--count", "1"], capture_output=True, text=True, timeout=SIGINT_LIMIT_S * 2
    )
    assert again.returncode == 0, again.stderr
    for key in index:
        assert f"{key}: in the index, not written again" in again.stdout
    after = json.loads((out / "sets.json").read_text(encoding="utf-8"))["sessions"]
    assert len(after) == 4
    assert {key: after[key] for key in index} == index


# ---------------------------------------------------------------- the look-ahead (issue #380)


class _RecordingPool(RenderPool):
    """A pool with no process: ``submit`` renders at once, or keeps the task as "not started"
    after ``started`` tasks. ``bad``: the tasks (from 0) that end with an error. ``log``: the
    sequence of the calls."""

    def __init__(self, workers: int, started: int | None = None, bad: tuple[int, ...] = ()):
        super().__init__(workers)
        self.log: list[tuple[str, object]] = []
        self.futures: list[Future[tuple[np.ndarray, np.ndarray | None]]] = []
        self.started = started
        self.bad = bad

    def submit(self, task: CameraTask) -> Future[tuple[np.ndarray, np.ndarray | None]]:
        self.log.append(("submit", task.seed))
        future: Future[tuple[np.ndarray, np.ndarray | None]] = Future()
        self.futures.append(future)
        if len(self.futures) - 1 in self.bad:
            future.set_exception(BrokenProcessPool("a test"))
        elif self.started is None or len(self.futures) <= self.started:
            future.set_result(render_camera(task))
        return future


def _small_jobs(count: int = 5) -> list[build.Job]:
    distances = [0.5 + 0.05 * k for k in range(count)]
    return build.jobs(sets=["chips"], distances=distances, size="ci", count=1, scale=0.1)


def _noise_seed(job: build.Job) -> int | None:
    spec = job.spec()
    return record_seed(spec, 0, spec.items[0])  # type: ignore[arg-type]


def test_the_pool_gets_the_tasks_of_the_next_sessions_before_a_session_is_written(
    tmp_path: Path,
) -> None:
    todo = _small_jobs()
    pool = _RecordingPool(1)
    out = tmp_path / "ahead"
    build._write_all(
        out, todo, None, lambda job, _s, _dt: pool.log.append(("written", job.index)), pool
    )
    # One record for each session. The limit is 1 worker + 1: when a session is written, the
    # frames of the next two sessions are given to the pool, not the frames of all sessions.
    seeds = [_noise_seed(job) for job in todo]
    kinds = [kind for kind, _ in pool.log]
    before = [kinds[: k + 1].count("submit") for k, kind in enumerate(kinds) if kind == "written"]
    assert before == [6, 8, 10, 10, 10]  # two cameras for each frame
    assert [seed for kind, seed in pool.log if kind == "submit"] == [s for s in seeds for _ in "ab"]
    # The same files as without a pool.
    build.write_sets(tmp_path / "serial", todo)
    assert _files(out) == _files(tmp_path / "serial")


def test_an_error_of_a_later_session_comes_at_its_turn(tmp_path: Path) -> None:
    todo = _small_jobs(4)
    bad = replace(todo[1], session=replace(todo[1].session, objects="unknown"))
    pool = _RecordingPool(3)
    written: list[str] = []
    with pytest.raises(ValueError, match="unknown objects"):
        build._write_all(
            tmp_path,
            [todo[0], bad, *todo[2:]],
            None,
            lambda j, _s, _dt: written.append(j.key),
            pool,
        )
    # The first session is complete; the session of the error and the later ones did not start.
    assert written == [todo[0].key]
    assert len(list(tmp_path.rglob("session.json"))) == 1
    assert list(bad.folder(tmp_path).iterdir()) == []
    assert not todo[2].folder(tmp_path).exists()
    assert len(pool.futures) == 2


def test_an_error_of_a_render_cancels_the_tasks_of_the_later_sessions(tmp_path: Path) -> None:
    todo = _small_jobs(4)
    pool = _RecordingPool(2, started=2, bad=(2, 3))
    written: list[str] = []
    with pytest.raises(BrokenExecutor):
        build._write_all(tmp_path, todo, None, lambda j, _s, _dt: written.append(j.key), pool)
    assert written == [todo[0].key]
    # As without the look-ahead: the session of the error is open and has no record.
    folder = next(todo[1].folder(tmp_path).iterdir())
    assert not list(folder.rglob("shot.json")) and not list(folder.rglob("*.partial"))
    assert json.loads((folder / "session.json").read_text(encoding="utf-8"))["end_utc"] is None
    assert not todo[2].folder(tmp_path).exists()
    # The tasks of the sessions 3 and 4 were given to the pool, and they are cancelled.
    assert [f.cancelled() for f in pool.futures] == [False] * 4 + [True] * 4


def test_ctrl_c_during_a_run_cancels_the_tasks_of_the_later_sessions(tmp_path: Path) -> None:
    def stop(*_args: object) -> None:
        raise KeyboardInterrupt

    pool = _RecordingPool(2, started=2)
    todo = _small_jobs(4)
    with pytest.raises(KeyboardInterrupt):
        build._write_all(tmp_path, todo, None, stop, pool)
    assert [f.cancelled() for f in pool.futures] == [False] * 2 + [True] * 6
    assert len(list(tmp_path.rglob("session.json"))) == 1


def test_the_command_sets_with_workers_has_the_files_of_one_process(tmp_path: Path) -> None:
    """The look-ahead with a true pool; the first run makes one session, the second run finds
    it in the index and makes the others."""
    args = ["--size", "ci", "--set", "chips,full-wedges", "--count", "2", "--scale", "0.1"]
    for name, workers in (("one", "1"), ("two", "2")):
        out = str(tmp_path / name)
        first = ["sets", out, *args, "--workers", workers]
        assert synth_cli.main([*first, "--set", "chips", "--distance", "0.6"]) == 0
        assert synth_cli.main(first) == 0

    def files(name: str) -> dict[str, bytes]:
        found = _files(tmp_path / name)
        index = json.loads(found.pop("sets.json"))
        assert len(index["sessions"]) == 6
        return found

    assert files("two") == files("one")


def test_the_frames_of_a_session_must_be_used_before_the_next_session() -> None:
    specs = [small_spec(shots=1), other_spec()]
    with SessionRenders(_RecordingPool(1), [lambda s=s: s for s in specs]) as renders:
        spec, frames = renders.next_session()
        assert spec is specs[0]
        assert len(list(frames)) == 1
        assert renders.next_session()[0] is specs[1]
        with pytest.raises(RuntimeError, match="not used"):
            renders.next_session()
