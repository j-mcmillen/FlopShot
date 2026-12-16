"""The modules of ``flopshot`` out of ``flopshot.ui`` do not import Qt (issue #250).

One test with one process start: the test finds each module of the package ``flopshot`` out of
``flopshot.ui`` from the files (it does not import them in the test process), and a new Python
process imports them one after the other, in sorted order. After each import the process looks
for a Qt module in ``sys.modules``. The first module after which a Qt module is loaded is the
module that brought in Qt: the failure message names it and the Qt modules. A new module is
examined with no change of this test.

A Qt module is a module whose top-level name is ``PySide6``, ``shiboken6`` or ``pyqtgraph``, or
starts with ``PyQt``, ``PySide`` or ``shiboken`` (the widest rule of the old tests, which this test
replaces).

The test only imports the modules. An import inside a function (a lazy import) is not examined.

The tier "Changed" (``tests/tiers.py select``) sees a module name only as an import or as a
text constant. It does not see the names that this test finds and gives to a subprocess. That is
acceptable: this test is in the tier "Light" (the mark below), which runs for each push of a pull
request. Its time is more than the limit of the light list (``tests/light_tests.txt``), thus the
mark is in this file, as in ``test_core_set.py``.
"""

from __future__ import annotations

import json
import os
import pkgutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

import flopshot

#: The modules that the test does not import, with the reason of each. Keep this list short.
#: The package ``flopshot.ui`` (the window) is never examined: it uses Qt.
EXCEPTIONS: dict[str, str] = {}

#: A module is Qt if its top-level name is one of these, or starts with one of the prefixes.
QT_NAMES = ("PySide6", "shiboken6", "pyqtgraph")
QT_PREFIXES = ("PyQt", "PySide", "shiboken")

# The code of the subprocess. It reads the module names and the Qt rule as JSON from stdin and
# writes one JSON line: the result.
_CHILD = """
import importlib, json, sys, traceback

job = json.load(sys.stdin)
names, prefixes = set(job["qt_names"]), tuple(job["qt_prefixes"])


def qt():
    return sorted(
        m for m in sys.modules
        if m.split(".")[0] in names or m.split(".")[0].startswith(prefixes)
    )


def stop(**result):
    print(json.dumps(result))
    sys.exit(1)


if qt():
    stop(module=None, qt=qt())
for name in job["modules"]:
    try:
        importlib.import_module(name)
    except BaseException:
        stop(module=name, error=traceback.format_exc())
    if qt():
        stop(module=name, qt=qt())
print(json.dumps({"checked": len(job["modules"])}))
"""


def _walk(folder: Path, prefix: str) -> Iterator[str]:
    """The module names under ``folder`` from the files; it imports nothing."""
    for info in pkgutil.iter_modules([str(folder)]):
        name = prefix + info.name
        if name == "flopshot.ui":
            continue
        yield name
        if info.ispkg:
            yield from _walk(folder / info.name, name + ".")


def modules_to_examine() -> list[str]:
    """Each module of ``flopshot`` out of ``flopshot.ui`` and ``EXCEPTIONS``, sorted."""
    names = {"flopshot"}
    for folder in flopshot.__path__:
        names.update(_walk(Path(folder), "flopshot."))
    return sorted(names - set(EXCEPTIONS))


@pytest.mark.light
def test_the_modules_out_of_the_ui_do_not_import_qt() -> None:
    names = modules_to_examine()
    assert "flopshot.core.core" in names and "flopshot.analysis" in names  # the search works
    job = {"modules": names, "qt_names": QT_NAMES, "qt_prefixes": QT_PREFIXES}
    # The subprocess loads the same files of ``flopshot`` as this process.
    src = str(Path(flopshot.__path__[0]).parent)
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [src, os.getenv("PYTHONPATH")])))
    done = subprocess.run(
        [sys.executable, "-c", _CHILD],
        input=json.dumps(job),
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    lines = done.stdout.strip().splitlines()
    assert lines, f"no result from the subprocess (exit code {done.returncode}):\n{done.stderr}"
    result = json.loads(lines[-1])
    if "error" in result:
        pytest.fail(f"The import of {result['module']} failed:\n{result['error']}")
    if "qt" in result:
        where = result["module"] or "(before the first import: the Python start)"
        tops = sorted({m.split(".")[0] for m in result["qt"]})
        pytest.fail(
            f"Qt is loaded after the import of {where}: {', '.join(tops)} "
            f"({len(result['qt'])} Qt modules)"
        )
    assert done.returncode == 0, done.stderr
    assert result == {"checked": len(names)}
