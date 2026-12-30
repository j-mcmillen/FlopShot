"""App start: the OpenCV environment and the warm-up (camera probe, issue #26)."""

from __future__ import annotations

from pathlib import Path

import cv2
from integration_rig import SimSetup, start_app

from flopshot.core import startup


def test_warm_up_once() -> None:
    first = startup.warm_up_opencv()
    assert first >= 0 and startup.warm_up_opencv() == first


def test_runner_sets_the_opencv_environment_before_cv2_loads() -> None:
    """Review item 12: flopshot.cameras.prepare_environment() replaces the old startup
    function; the runner calls it first. Importing the runner does not load cv2."""
    import subprocess
    import sys

    code = (
        "import os, sys\n"
        "os.environ.pop('OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS', None)\n"
        "import flopshot.runner.cli as cli\n"
        "assert 'cv2' not in sys.modules, 'the runner import loads cv2'\n"
        "seen = {}\n"
        "def parser():\n"
        "    seen['cv2'] = 'cv2' in sys.modules\n"
        "    seen['env'] = os.environ.get('OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS')\n"
        "    raise SystemExit(0)\n"
        "cli.build_parser = parser\n"
        "try:\n"
        "    cli.main([])\n"
        "except SystemExit:\n"
        "    pass\n"
        "assert seen == {'cv2': False, 'env': '0'}, seen\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_each_session_start_gives_opencv_one_thread(tmp_path: Path, sim_setup: SimSetup) -> None:
    """Issue #604: its threads used processor time beside the tee watcher. Also after the warm-up of
    an earlier session."""
    startup.warm_up_opencv()
    before = cv2.getNumThreads()
    cv2.setNumThreads(3)
    try:
        app, _events = start_app(tmp_path, sim_setup)
        try:
            assert cv2.getNumThreads() == 1
        finally:
            app.end()
    finally:
        cv2.setNumThreads(before)
