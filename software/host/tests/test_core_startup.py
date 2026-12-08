"""App start: the OpenCV environment and the warm-up (camera probe, issue #26)."""

from __future__ import annotations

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


def test_core_packages_do_not_import_qt() -> None:
    import subprocess
    import sys

    code = (
        "import sys, flopshot.core.app, flopshot.core.core, flopshot.runner.cli, "
        "flopshot.runner.simulate; "
        "bad = [m for m in sys.modules if m.split('.')[0] in ('PySide6', 'pyqtgraph')]; "
        "print(bad); sys.exit(1 if bad else 0)"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
