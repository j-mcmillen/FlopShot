"""Shared fixtures: the simulated controller on a free TCP port, and link clients for it.

This file also limits the threads of each process of the test run (``blas_rig.py``)."""

from __future__ import annotations

# isort: split
import blas_rig  # noqa: F401  (first: the limit of the BLAS threads, before NumPy loads)

# isort: split
import gc
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import tiers

# Hooks of pytest: the setup time of the shared fixtures, for the light list (tests/tiers.py).
from shared_setup import pytest_fixture_setup, pytest_runtest_setup  # noqa: F401
from sleep_fake import SimulatedSleepSystem

from flopshot.link.client import LinkClient
from flopshot.link.transport import TcpTransport
from flopshot.sim import SimServer

# The Qt tests (test_ui_*) run without a screen, also on the Windows runner of CI.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# The default of ``flopshot-synth --workers`` is ``auto``. A test renders in one
# process (no worker processes for each small session), if it does not give
# the option.
os.environ["FLOPSHOT_SYNTH_WORKERS"] = "1"
# The live analysis calculates in the process of the test: a pair of worker processes needs
# approximately 1 s to start. ``test_core_live_workers.py`` switches them on for its tests.
os.environ["FLOPSHOT_LIVE_WORKERS"] = "0"
# No test reads or writes the stored detections of the user (``flopshot.analysis.detectstore``).
os.environ["FLOPSHOT_DETECTIONS"] = "off"


def _simulate_sleep(patch: pytest.MonkeyPatch, systems: list[SimulatedSleepSystem]) -> None:
    """From now on, each ``CaptureApp`` of this process without its own ``sleep_block`` gets a
    simulated system. ``systems`` gets it too, in the sequence of the creation."""
    from flopshot.core import power

    def make() -> power.SleepBlock:
        systems.append(SimulatedSleepSystem())
        return power.SleepBlock(systems[-1])

    patch.setattr(power, "session_sleep_block", make)


@pytest.fixture(scope="session", autouse=True)
def no_real_sleep_request() -> Iterator[None]:
    """No ``CaptureApp`` in the process of the tests makes the real system call
    (``SetThreadExecutionState``), also not one that a fixture of a module or of the session
    makes. This does not include the other processes that a test starts: the runner processes
    of ``test_runner.py`` make the real call on Windows. Such a request ends at the latest with
    its process."""
    with pytest.MonkeyPatch.context() as patch:
        _simulate_sleep(patch, [])
        yield


@pytest.fixture(autouse=True)
def simulated_sleep_system(no_real_sleep_request: None) -> Iterator[list[SimulatedSleepSystem]]:
    """The simulated system of each ``CaptureApp`` that is made during this test, in the sequence
    of their creation (``no_real_sleep_request`` tells which processes this includes).

    The fixture has its own ``MonkeyPatch`` and does not use the fixture ``monkeypatch``: an
    autouse fixture that uses ``monkeypatch`` makes it the first fixture of each test, so its
    undo becomes the last step of the teardown. A test that needs the undo before the teardown
    of its other fixtures then leaves its patch behind (``test_render_cache.py``: the pool test
    after ``test_an_object_of_the_app_out_of_the_key_is_rendered_without_the_cache`` waited
    without end)."""
    systems: list[SimulatedSleepSystem] = []
    with pytest.MonkeyPatch.context() as patch:
        _simulate_sleep(patch, systems)
        yield systems


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Gives the marker ``light`` to each test of the light list (``tests/tiers.py``; README,
    section "The tiers of the tests"). ``pytest -m light`` runs only these tests."""
    light = tiers.light_ids()
    for item in items:
        if tiers.node_id(item.nodeid) in light:
            item.add_marker(pytest.mark.light)


@pytest.fixture(autouse=True)
def no_log_file_in_the_folder_of_the_user(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[None]:
    """A test never writes a log file to the log folder of the user (``FlopShot/logs``, issue
    #423). A test that starts the app without ``log_dir`` (for example ``run_app`` with the
    connection page) gets a folder in the temporary folder of the test run. ``test_applog.py``
    has its own, stricter rule, and it tests the real function.

    This fixture has its own ``MonkeyPatch`` object. It must not use the fixture ``monkeypatch``:
    an autouse fixture would make that fixture the first one of each test, and thus the last
    one that is undone. A test that patches ``RenderPool.submit`` with ``monkeypatch`` then
    keeps its patch until after the render cache is active again, and the cache keeps the
    patch as the original function: a later test of the pool never ends."""
    if request.module.__name__ == "test_applog":
        yield
        return
    from flopshot import applog

    def temporary_log_dir() -> Path:
        return tmp_path_factory.getbasetemp() / "flopshot-logs"

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(applog, "default_log_dir", temporary_log_dir)
        yield


@pytest.fixture(scope="module", autouse=True)
def render_cache_of_the_module(request: pytest.FixtureRequest) -> Iterator[None]:
    """The renders of the tests of a module use the cache on the disk (``tests/render_cache.py``;
    README, section "The cache of the rendered frames"). The tests of the renderer itself
    (``test_synth_*.py``) always render."""
    import render_cache

    if not render_cache.applies_to(request.module.__name__):
        yield
        return
    with render_cache.active():
        yield


#: The key of the counts of the render cache in the output of a worker of ``pytest-xdist``.
RENDER_COUNTS = "flopshot_render_cache"
#: In the controller of ``pytest-xdist``: the counts of each worker that ended normally.
_counts_of_workers: list[dict[str, int]] = []


def pytest_sessionfinish(session: pytest.Session) -> None:
    """A worker of ``pytest-xdist`` gives the counts of its render cache to the controller."""
    output = getattr(session.config, "workeroutput", None)
    if output is not None:
        import render_cache

        output[RENDER_COUNTS] = render_cache.counts()


@pytest.hookimpl(optionalhook=True)  # a hook of pytest-xdist
def pytest_testnodedown(node: Any) -> None:
    """The controller keeps the counts of a worker. A worker that crashed has no output."""
    counts = getattr(node, "workeroutput", {}).get(RENDER_COUNTS)
    if counts:
        _counts_of_workers.append(counts)


def pytest_terminal_summary(terminalreporter: Any) -> None:
    """One line about the cache of the rendered frames, if a test used it: the sum of all the
    processes of the run (a worker that crashed is not in the sum)."""
    import render_cache

    text = render_cache.summary(_counts_of_workers)
    if text:
        terminalreporter.write_line(text)


@pytest.fixture
def sim() -> Iterator[SimServer]:
    server = SimServer(port=0, seed=7)
    server.start()
    yield server
    server.close()


ClientFactory = Callable[..., LinkClient]


@pytest.fixture
def make_client() -> Iterator[ClientFactory]:
    clients: list[LinkClient] = []

    def make(server: SimServer, *, ready: bool = True, **kwargs: Any) -> LinkClient:
        kwargs.setdefault("reconnect_s", 0.2)
        client = LinkClient(TcpTransport("127.0.0.1", server.port), **kwargs)
        client.start()
        clients.append(client)
        if ready:
            assert client.wait_ready(5.0), "the handshake did not complete"
        return client

    yield make
    for c in clients:
        c.stop()


@pytest.fixture
def sim_setup() -> Iterator[Any]:
    """The simulated controller and two test cameras (runner/simulate.py). At the end, the
    test fails if the controller received an arm command: only the tests of the arm manager
    may arm, and they use ``arm_sim_setup``."""
    from test_core_safety import is_arm_command

    from flopshot.runner.simulate import make_sim_setup

    s = make_sim_setup(seed=11)
    s.server.controller.settings["lockout_ms"] = 100  # shorter tests
    yield s
    s.close()
    sent = s.server.controller.lines_received
    assert not [line for line in sent if is_arm_command(line)], "the core sent an arm command"


@pytest.fixture
def arm_sim_setup() -> Iterator[Any]:
    """As ``sim_setup``, for the tests of the arm manager: arm commands are permitted (the
    tests check each one themselves)."""
    from flopshot.runner.simulate import make_sim_setup

    s = make_sim_setup(seed=13)
    s.server.controller.settings["lockout_ms"] = 100  # shorter tests
    yield s
    s.close()


def _delete_qt_garbage_in_this_thread() -> None:
    """Collect the garbage and delete the Qt objects that wait for ``deleteLater``."""
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication

    gc.collect()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()


@pytest.fixture(scope="module")
def qt_garbage_of_the_module() -> Iterator[None]:
    """For ``qt_garbage_ends_in_the_ui_thread``: at the end of the module, the objects that
    were frozen during the module are collected in the UI thread."""
    yield
    gc.unfreeze()
    _delete_qt_garbage_in_this_thread()


@pytest.fixture
def qt_garbage_ends_in_the_ui_thread(qt_garbage_of_the_module: None) -> Iterator[None]:
    """Delete the Qt objects of a test in the UI thread, after the test (the Qt tests use it
    with ``pytest.mark.usefixtures``).

    ``processEvents`` does not run ``deleteLater``, and Python can collect garbage in any
    thread: a widget, a QTimer or an AppProxy that only Python owns could then be deleted in a
    core or camera thread, which can block the UI thread (a hang of the end-to-end tests).

    A full ``gc.collect()`` examines all the objects of the process (about 0.17 s in a test
    run). Thus the objects that exist before the test are frozen (``gc.freeze``): the
    collection after the test examines only the objects that were made after the freeze, the
    objects of the test. A frozen object is never collected by the garbage collector (in no
    thread) until the end of the module (``qt_garbage_of_the_module``). This fixture replaces
    the autouse fixture ``qt_objects_end_in_the_ui_thread`` of ui_rig.py, which made two full
    collections after each test."""
    gc.freeze()
    yield
    _delete_qt_garbage_in_this_thread()


@pytest.fixture
def tee_sim_setup() -> Iterator[Any]:
    """The simulated controller (protocol 3) with the tee scene in the test cameras, for the
    tee watcher tests. Arm commands and ``ball present`` are permitted (the tests arm with
    Ready, as the user does)."""
    from flopshot.runner.simulate import make_sim_setup

    s = make_sim_setup(seed=17, tee_scene=True)
    s.server.controller.settings["lockout_ms"] = 100  # shorter tests
    yield s
    s.close()


@pytest.fixture(scope="module")
def cached_tee_scenes(request: pytest.FixtureRequest) -> Iterator[None]:
    """Makes ``tee_scenes.scene`` keep its images, for the tests of one module.

    ``scene`` is a pure function of its arguments, and a 1280 x 800 image costs some 10 ms.
    The tee watcher tests ask for the same images many times (``feed_pairs`` makes each pair
    again). For the module that uses this fixture, ``tee_scenes.scene`` and the name ``scene``
    of the module (if it is the same function) give the kept image of the same arguments.
    The kept images are read-only: a write into one raises an error. ``TeeWatcher.feed``
    catches that error, logs it and gives the state "dark", so a test that only examines that
    a state is absent does not find such a write.
    The most frequent scenes (no ball or one ball in the zone, with the default values) are
    in the core set of frames: their images come from the files of ``tests/data/core``, if
    the test module has the line ``STORED_TEE_SCENES = core_set.tee_image``.
    The noise of a scene comes from ``seed % 4``; the key uses ``seed % 4`` only after a check
    that this is true, else the full seed.
    """
    import functools

    import numpy as np
    import tee_scenes

    original = tee_scenes.scene
    # ``STORED_TEE_SCENES`` of the test module: ``core_set.tee_image``. The module imports
    # ``core_set`` itself, so that a change of the core set selects that test file and not
    # each test file (tests/tiers.py).
    stored = getattr(request.module, "STORED_TEE_SCENES", None)
    by_four = np.array_equal(original(lit=True, seed=1), original(lit=True, seed=5))

    @functools.lru_cache(maxsize=64)
    def kept(balls: tuple[tuple[float, float], ...], lit: bool, items: tuple) -> Any:
        # A scene of the core set comes from its file (``stored``), also read-only.
        image = None if stored is None else stored(balls, lit, **dict(items))
        if image is None:
            image = original(balls, lit=lit, **dict(items))
            image.flags.writeable = False
        return image

    def scene(balls: Any = (), *, lit: bool, seed: int = 0, **changes: Any) -> Any:
        key = tuple((float(x), float(y)) for x, y in balls)
        items = tuple(sorted({**changes, "seed": seed % 4 if by_four else seed}.items()))
        return kept(key, lit, items)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(tee_scenes, "scene", scene)
        if getattr(request.module, "scene", None) is original:
            mp.setattr(request.module, "scene", scene)
        yield
    kept.cache_clear()
