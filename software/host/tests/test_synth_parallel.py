"""Renders in worker processes (``flopshot.synth.parallel``) give the images of one process.

The images of a session must be the same, bit for bit, for each number of workers: each unit of
work (one camera of one record) gets its noise seed from its identity. The tests use small
images and few shots, and at most 2 workers.
"""

from __future__ import annotations

import multiprocessing
import pickle
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from flopshot.synth import parallel
from flopshot.synth.cli import build_parser, full_swing_session
from flopshot.synth.objects import (
    BallPattern,
    ClubOptions,
    PlayerOptions,
    SceneOptions,
)
from flopshot.synth.parallel import RenderPool, camera_tasks, render_camera
from flopshot.synth.render import RenderSettings
from flopshot.synth.session import write_session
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


def test_a_session_with_workers_has_the_bytes_of_one_process(tmp_path: Path) -> None:
    serial = write_session(small_spec(), tmp_path / "serial")
    # A pool of the caller (``write_session(workers=2)`` makes its own pool: the test of
    # Ctrl+C below uses it).
    with RenderPool(2) as pool:
        two = write_session(small_spec(), tmp_path / "two", pool=pool)
    first = _files(serial.folder)
    assert len([n for n in first if n.endswith(".png")]) == 4
    files = _files(two.folder)
    assert list(files) == list(first)
    for name in first:
        assert files[name] == first[name], name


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


def test_the_command_option_workers() -> None:
    p = build_parser()
    assert p.parse_args(["session", "x"]).workers == 1
    assert p.parse_args(["session", "x", "--workers", "3"]).workers == 3
    assert p.parse_args(["session", "x", "--workers", "auto"]).workers == parallel.default_workers()
    assert p.parse_args(["sets", "x"]).workers == 1
    assert p.parse_args(["sets", "x", "--workers", "2"]).workers == 2
    for bad in ("0", "x", "-2"):
        with pytest.raises(SystemExit):
            p.parse_args(["session", "x", "--workers", bad])


def test_ctrl_c_in_the_main_process_stops_the_workers(tmp_path: Path) -> None:
    """A KeyboardInterrupt (Ctrl+C) while the records are written: no worker stays."""

    def stop(_rec: object) -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        write_session(small_spec(), tmp_path / "data", on_record=stop, workers=2)
    assert multiprocessing.active_children() == []
