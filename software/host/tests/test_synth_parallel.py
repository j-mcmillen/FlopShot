"""Renders in worker processes (``flopshot.synth.parallel``) give the images of one process.

The images of a session must be the same, bit for bit, for each number of workers: each unit of
work (one camera of one record) gets its noise seed from its identity. The tests use small
images and few shots, and at most 2 workers.
"""

from __future__ import annotations

import multiprocessing
import pickle
import time
from concurrent.futures import BrokenExecutor, Future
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
from flopshot.synth.parallel import CameraTask, RenderPool, camera_tasks, render_camera
from flopshot.synth.render import RenderSettings
from flopshot.synth.session import write_session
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
    """A KeyboardInterrupt (Ctrl+C) while the records are written: no worker stays."""

    def stop(_rec: object) -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        write_session(small_spec(), tmp_path / "data", on_record=stop, workers=2)
    assert multiprocessing.active_children() == []
