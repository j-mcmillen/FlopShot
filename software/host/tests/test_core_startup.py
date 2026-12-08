"""App start: the OpenCV variable and the warm-up (camera probe, issue #26)."""

from __future__ import annotations

import pytest

from flopshot.core import startup


def test_opencv_variable_and_warm_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(startup.HW_TRANSFORMS_VARIABLE, raising=False)
    startup.set_opencv_environment()
    import os

    assert os.environ[startup.HW_TRANSFORMS_VARIABLE] == "0"
    monkeypatch.setenv(startup.HW_TRANSFORMS_VARIABLE, "1")
    startup.set_opencv_environment()  # the value of the user wins
    assert os.environ[startup.HW_TRANSFORMS_VARIABLE] == "1"
    first = startup.warm_up_opencv()
    assert first >= 0 and startup.warm_up_opencv() == first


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
