"""The modules of ``flopshot`` out of ``flopshot.ui`` do not import Qt (issue #250).

One test with one process start: the test finds each module of the package ``flopshot`` out of
``flopshot.ui`` from the files (it does not import them in the test process), and a new Python
process imports them one after the other, in sorted order. After each import the process looks
for a Qt module in ``sys.modules``. A new module is examined with no change of this test.

When a Qt module is loaded, the failure message tells:

1. The ``flopshot`` module, the file and the line where Qt was first requested. The process puts
   an import hook at the start of ``sys.meta_path``. When a Qt top-level name is requested, the
   hook looks at the stack for the nearest frame of a ``flopshot`` module and saves that module,
   file and line. Then it gives ``None``, and the normal import goes on. This is the module that
   has the Qt import, also when it is deep in the import chain.
2. The module of the list after whose import Qt was loaded ("after the import of X"). This is
   frequently an early package that imports the module of item 1 through other modules.
3. The Qt top-level names and the number of Qt modules.

A request of a Qt name that does not load Qt (for example a check that Qt is installed) is
forgotten at the next import of the list.

The test also finds the modules from the ``.py`` files (``rglob``) out of ``flopshot/ui``. A file
that the module search does not give (for example a file in a folder without ``__init__.py``)
makes the test fail, so that no file is skipped without a message.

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


def is_qt(name):
    top = name.split(".")[0]
    return top in names or top.startswith(prefixes)


def qt():
    return sorted(m for m in sys.modules if is_qt(m))


class Hook:
    # The first place where a flopshot module requested a Qt name, or None.
    site = None

    def find_spec(self, name, path=None, target=None):
        if Hook.site is None and is_qt(name):
            frame = sys._getframe(1)
            while frame is not None:
                module = frame.f_globals.get("__name__", "")
                if module == "flopshot" or module.startswith("flopshot."):
                    Hook.site = {
                        "module": module,
                        "file": frame.f_code.co_filename,
                        "line": frame.f_lineno,
                    }
                    break
                frame = frame.f_back
            else:
                Hook.site = {"module": None, "file": None, "line": None}
        return None  # the normal import goes on


def stop(**result):
    result["site"] = Hook.site
    print(json.dumps(result))
    sys.exit(1)


if qt():
    stop(module=None, qt=qt())
sys.meta_path.insert(0, Hook())
for name in job["modules"]:
    try:
        importlib.import_module(name)
    except BaseException:
        stop(module=name, error=traceback.format_exc())
    if qt():
        stop(module=name, qt=qt())
    Hook.site = None  # a request that did not load Qt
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


def _found_modules() -> set[str]:
    """Each module of ``flopshot`` out of ``flopshot.ui`` that the module search gives."""
    names = {"flopshot"}
    for folder in flopshot.__path__:
        names.update(_walk(Path(folder), "flopshot."))
    return names


def _file_modules() -> dict[str, Path]:
    """The module name of each ``.py`` file of ``flopshot`` out of ``flopshot/ui``.

    The value is the file, relative to the folder that contains ``flopshot``.
    """
    files: dict[str, Path] = {}
    for folder in flopshot.__path__:
        root = Path(folder)
        for file in root.rglob("*.py"):
            parts = file.relative_to(root).with_suffix("").parts
            if parts[0] == "ui":
                continue
            if parts[-1] == "__init__":
                parts = parts[:-1]
            files[".".join(("flopshot", *parts))] = file.relative_to(root.parent)
    return files


def modules_to_examine() -> list[str]:
    """Each module of ``flopshot`` out of ``flopshot.ui`` and ``EXCEPTIONS``, sorted."""
    return sorted(_found_modules() - set(EXCEPTIONS))


def _place(site: dict | None, src: Path) -> str:
    """The text for the place where Qt was first requested."""
    if site is None:
        return "Qt was not requested through an import (the place is not known)"
    if site["module"] is None:
        return "Qt was first requested by a module out of flopshot (no flopshot frame on the stack)"
    file = Path(site["file"])
    if file.is_relative_to(src):
        file = file.relative_to(src)
    return f"Qt was first requested by {site['module']} ({file.as_posix()}:{site['line']})"


@pytest.mark.light
def test_the_modules_out_of_the_ui_do_not_import_qt() -> None:
    names = modules_to_examine()
    assert "flopshot.core.core" in names and "flopshot.analysis" in names  # the search works
    files = _file_modules()
    not_found = sorted(set(files) - _found_modules())
    assert not not_found, (
        "These .py files are not found by the module search, thus they are not examined "
        "(a folder without __init__.py?): "
        + ", ".join(f"{name} ({files[name].as_posix()})" for name in not_found)
    )
    job = {"modules": names, "qt_names": QT_NAMES, "qt_prefixes": QT_PREFIXES}
    # The subprocess loads the same files of ``flopshot`` as this process.
    src = Path(flopshot.__path__[0]).parent
    env = dict(
        os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(src), os.getenv("PYTHONPATH")]))
    )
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
            f"{_place(result['site'], src)}. Qt is loaded after the import of {where}: "
            f"{', '.join(tops)} ({len(result['qt'])} Qt modules)"
        )
    assert done.returncode == 0, done.stderr
    assert result == {"checked": len(names)}
