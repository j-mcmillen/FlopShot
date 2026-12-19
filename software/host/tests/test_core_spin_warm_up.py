"""The warm-up of the spin step in the capture app (issue #306; ``flopshot.core.analysis``,
``LiveAnalysis.ball_type``): it runs for a marked ball type, never for a plain ball, once in a
session, in its own thread. A session with a plain ball does not make the data of the spin step
and does not run the warm-up."""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig

from flopshot.core import commands as cmd
from flopshot.core.analysis import LiveAnalysis
from flopshot.core.core import Current
from flopshot.storage.model import AppInfo
from flopshot.synth.cli import main as synth_main
from flopshot.synth.sets import DEFAULT_PROFILE

APP = AppInfo(version="test")


class CountWarmUp:
    def __init__(self, gate: threading.Event | None = None) -> None:
        self.calls = 0
        self.threads: list[str] = []
        self.gate = gate

    def __call__(self) -> None:
        self.calls += 1
        self.threads.append(threading.current_thread().name)
        if self.gate is not None:
            self.gate.wait(10.0)


def _analysis(folder: Path, warm: Any) -> LiveAnalysis:
    return LiveAnalysis(
        folder,
        app=APP,
        submit_write=lambda _fn, *, name: None,
        put=lambda _item: None,
        detector_factory=lambda: None,
        warm_up=warm,
    )


def _join(analysis: LiveAnalysis) -> None:
    thread = analysis.warm_up_thread
    assert thread is not None
    thread.join(10.0)
    assert not thread.is_alive()


@pytest.mark.parametrize("ball", ["marked", "radar-marked"])
def test_a_marked_ball_type_starts_the_warm_up_once_in_its_own_thread(
    tmp_path: Path, ball: str
) -> None:
    warm = CountWarmUp()
    analysis = _analysis(tmp_path, warm)
    assert analysis.ball_type(ball)
    _join(analysis)
    assert not analysis.ball_type(ball)
    assert not analysis.ball_type("marked")
    assert warm.calls == 1
    assert warm.threads == ["core-spin-warm-up"]
    assert analysis.warm_up_s is not None


@pytest.mark.parametrize("ball", [None, "normal", "radar", "golf"])
def test_a_plain_ball_type_starts_no_warm_up(tmp_path: Path, ball: str | None) -> None:
    warm = CountWarmUp()
    analysis = _analysis(tmp_path, warm)
    assert not analysis.ball_type(ball)
    assert analysis.warm_up_thread is None and warm.calls == 0


def test_the_warm_up_never_waits(tmp_path: Path) -> None:
    """The core thread gives the ball type and goes on while the warm-up runs."""
    gate = threading.Event()
    warm = CountWarmUp(gate)
    analysis = _analysis(tmp_path, warm)
    try:
        assert analysis.ball_type("marked")
        assert analysis.warm_up_thread is not None and analysis.warm_up_thread.is_alive()
    finally:
        gate.set()
    _join(analysis)


def test_no_warm_up_after_the_close(tmp_path: Path) -> None:
    warm = CountWarmUp()
    analysis = _analysis(tmp_path, warm)
    analysis.close(0.0)
    assert not analysis.ball_type("marked") and warm.calls == 0


def _rig(tmp_path: Path, ball: str | None) -> tuple[Rig, CountWarmUp]:
    rig = Rig(tmp_path)
    warm = CountWarmUp()
    rig.core.current = Current("7i", ball, "Justin")
    rig.core.analysis = _analysis(rig.session.folder, warm)
    return rig, warm


def test_the_session_starts_with_a_marked_ball(tmp_path: Path) -> None:
    rig, warm = _rig(tmp_path, "marked")
    rig.core.start()
    try:
        assert rig.core.analysis is not None
        _join(rig.core.analysis)
        assert warm.calls == 1
    finally:
        rig.core.put(cmd.EndSession())
        assert rig.core.join(10.0)


def test_the_session_starts_with_a_plain_ball(tmp_path: Path) -> None:
    rig, warm = _rig(tmp_path, "normal")
    rig.core.start()
    try:
        assert rig.core.analysis is not None
        assert rig.core.analysis.warm_up_thread is None
    finally:
        rig.core.put(cmd.EndSession())
        assert rig.core.join(10.0)
    assert warm.calls == 0


def test_the_ball_type_becomes_marked_during_the_session(tmp_path: Path) -> None:
    rig, warm = _rig(tmp_path, "normal")
    rig.core.handle(cmd.SetCurrent("ball", "radar"))
    rig.core.handle(cmd.SetCurrent("club", "PW"))
    assert rig.core.analysis is not None and rig.core.analysis.warm_up_thread is None
    rig.core.handle(cmd.SetCurrent("ball", "radar-marked"))
    _join(rig.core.analysis)
    rig.core.handle(cmd.SetCurrent("ball", "normal"))
    rig.core.handle(cmd.SetCurrent("ball", "marked"))
    assert warm.calls == 1


@pytest.fixture(scope="module")
def plain_source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The ``ci`` session of the set full-driver at 0.6 m (two shots of a plain ball)."""
    out_dir = tmp_path_factory.mktemp("sets")
    args = ["sets", str(out_dir), "--size", "ci", "--set", "full-driver", "--distance", "0.6"]
    assert synth_main(args) == 0
    (folder,) = (out_dir / DEFAULT_PROFILE / "full-driver" / "0.60m").iterdir()
    return folder


def test_a_plain_session_does_not_make_the_spin_data_and_runs_no_warm_up(
    plain_source: Path, tmp_path: Path
) -> None:
    """In a new process: the live analysis of a session with a plain ball analyses its shots
    and does not make the data of the spin step (the caches of the mark fields and of the grid
    stay empty) and does not run the warm-up. The module ``flopshot.analysis.spin`` is loaded
    (``flopshot.analysis.pipeline`` imports it); that costs no data and no warm-up."""
    folder = tmp_path / "session"
    shutil.copytree(plain_source, folder)
    code = (
        "import sys\n"
        "from pathlib import Path\n"
        "from flopshot.core.analysis import LiveAnalysis\n"
        "from flopshot.storage.model import AppInfo\n"
        "from flopshot.analysis import orientation, pattern, spin\n"
        "warm = []\n"
        "real = spin.warm_up\n"
        "spin.warm_up = lambda *a, **k: (warm.append(1), real(*a, **k))[1]\n"
        "folder = Path(sys.argv[1])\n"
        "writes = []\n"
        "a = LiveAnalysis(folder, app=AppInfo('test'),\n"
        "                 submit_write=lambda f, *, name: writes.append(f()), put=lambda i: None)\n"
        "for ball in (None, 'normal', 'radar'):\n"
        "    assert not a.ball_type(ball)\n"
        "records = sorted((folder / 'records').glob('*_shot'))\n"
        "assert len(records) == 2\n"
        "for rec in records:\n"
        "    assert a.submit(int(rec.name[:4]), rec)[0]\n"
        "assert a.close(120.0) == 0\n"
        "assert len(writes) == 2, writes\n"
        "for rec in records:\n"
        "    assert (rec / 'analysis.json').is_file()\n"
        "assert a.warm_up_thread is None and a.warm_up_s is None\n"
        "assert warm == []\n"
        "assert pattern.mark_field.cache_info().currsize == 0\n"
        "assert orientation.so3_grid.cache_info().currsize == 0\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(folder)], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_warm_up_of_a_marked_ball_type_makes_the_spin_data() -> None:
    """In a new process: the warm-up thread makes the data of the spin step."""
    code = (
        "from flopshot.core.analysis import LiveAnalysis\n"
        "from flopshot.storage.model import AppInfo\n"
        "import tempfile\n"
        "a = LiveAnalysis(tempfile.gettempdir(), app=AppInfo('test'),\n"
        "                 submit_write=lambda f, *, name: None, put=lambda i: None)\n"
        "assert a.ball_type('marked')\n"
        "a.warm_up_thread.join(60)\n"
        "from flopshot.analysis import orientation, pattern\n"
        "assert a.warm_up_s is not None\n"
        "assert pattern.mark_field.cache_info().currsize == len(orientation.SIGMAS_DEG)\n"
        "assert orientation.so3_grid.cache_info().currsize == 1\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
