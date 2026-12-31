"""The three tiers of the tests of the capture app (README, section "The tiers of the tests").

- **Light**: the tests of the list ``light_tests.txt`` (fast tests, at least some of each test
  file). ``pytest -m light``. It runs for each push of a pull request.
- **Changed**: all tests of the test files that can see a changed file. ``select`` (below) finds
  them from the imports. It runs for each push of a pull request.
- **Full**: all tests. ``pytest``. It runs each day on ``main``.

This module uses only the standard library, so that the workflow can run it before the
installation. It is not a test file (pytest does not collect it). ``conftest.py`` uses
``light_ids`` to give the marker ``light``.

Commands (run them in ``software/host``)::

    python tests/tiers.py select --base origin/main            the test files of a change
    python tests/tiers.py select --all --shards 4 --github     all test files, in 4 groups
    python tests/tiers.py files --kind parallel                the test files without Qt
    python tests/tiers.py files --kind serial                  the test files that can load Qt
    python tests/tiers.py times --junit <file.xml> [...]       makes the lists again
    python tests/tiers.py times --only-times --output <path> --junit <file.xml> [...]
                                                               makes only the file of the times
    python tests/tiers.py times --only-light --junit <file.xml> [...] --light-junit <file.xml> [...]
                                                               makes only the light list, without
                                                               the tests that are slow in runs of
                                                               only the light tests
    python tests/tiers.py light-check --junit <file.xml> [...] the slow tests of a light run
    python tests/tiers.py stale --junit <file.xml> [...]       compares the lists with a run

**Parallel and serial test files** (issue #350). A serial test file can load ``PySide6``, directly
or through the modules of ``tests`` and of ``src/flopshot`` that it imports, or it is in
``TIME_LIMIT_FILES`` (a test of the file compares the time of a calculation with a limit: it must
not run while other tests use all the processors, issue #402). Each other test file
is a parallel test file: the workflows run these files with ``pytest -n 4 --dist loadfile``
(pytest-xdist, one file in one worker process), and the serial files after them in one process.
``select --github`` gives the two lists of each group apart (``files`` and ``serial``).

**The groups** (``shards``) have approximately the same time. The time of a group is the time of its
serial files, plus the time of its parallel files divided by ``PARALLEL_WORKERS`` (but not less
than its longest parallel file, because one file stays in one worker process).

How ``select`` finds the test files of a change:

1. It reads the imports of each Python file of ``src/flopshot`` and of ``tests`` (also the imports
   inside a function). This gives, for each test file, all the modules that it can load.
2. A changed module selects each test file that can load it. A changed test file selects itself
   and each test file that imports it. A changed helper module of ``tests`` selects each test
   file that imports it (also ``helpers.py``). A module of ``tests`` that ``conftest.py`` can load,
   directly or through other modules of ``tests``, counts for each test file. The modules of the
   app that ``conftest.py`` imports count for no test file, also not for a test file that imports
   a name from ``conftest.py``: a test file that uses a fixture of ``conftest.py`` loads the part
   of the app itself (``dependencies``).
   Each change of a Python file of ``tests`` also selects ``PATH_CHECK`` (``test_tiers.py``): its
   check of the paths reads all of these files (rule 6).
2a. A changed module of ``src/flopshot`` that no test file can load (for example a new module
   that only a command runs) selects the test files of its nearest package: the module itself if
   it is a package, then each package above it, down to the package below ``flopshot``. A test
   file of a package can load the package or a module in it (``package_users``). Example: no test
   file loads ``flopshot.synth.study.flashpattern.heldout``; the test files of
   ``flopshot.synth.study.flashpattern`` are selected. If no such package has a test file, ALL test
   files are selected (the package ``flopshot`` itself does not count: each test file loads a
   module in it). The reason of the selection names the module and the package.
2b. A changed helper of ``tests`` that no test file imports (for example a helper that runs only
   as a subprocess) selects ALL test files.
3. A changed file of ``src/flopshot`` that is not a Python file (data of a package) counts as a
   change of each module of its folder (thus rule 2a applies to these modules). A Python module
   of ``src/flopshot`` that is gone selects ALL test files: a test file that still imports it
   must run, and the import graph of the new state does not show that test file. A data file in a
   folder with no Python module counts as a change of the module that reads the folder
   (``DATA_FOLDERS``); a folder that is not in this list selects ALL test files.
4. A change that this method cannot follow selects ALL test files: ``flopshot/__init__.py``,
   ``conftest.py``, this module and its lists, ``pyproject.toml``, ``uv.lock``, the workflows
   ``host.yml`` and ``host-full.yml``, the actions of ``.github/actions``, and each file of
   ``software/host`` that is not known.
5. Each change of ``src/flopshot`` selects the test files of ``SCANS_OF_SRC``: they read all the
   sources as text (the scans of the safety rules in ``test_core_safety.py``, and the check of
   ``test_core_set.py`` that no source file names the core set of frames).
6. A file out of ``software/host`` that a test reads (``READ_BY_TESTS``) selects its test files.
   An entry that ends with ``/`` is a folder: each file below it selects the test files.
6a. A file of the example record (``EXAMPLE_RECORD``) selects the test files that make a path to
   the record (``example_readers`` finds them, no list is necessary). A document (``*.md``) and
   ``make_example.py`` of ``software/docs/examples``, out of the record, select no test. Each
   other file of ``software/docs/examples`` (for example a new record) selects ALL test files.
7. A data file of ``tests/data`` (the core set of frames) counts as a change of the module
   that reads it (``core_set.py``).
7a. ``CHANGELOG.md`` selects the test file that reads it (``CHANGELOG_CHECK``). ``README.md``
   selects no test.
8. Other files out of these folders (documents, firmware, hardware) select no test.

How ``example_readers`` finds a path (``outside_paths``): it computes the path expressions of the
Python files of ``tests`` that start from ``__file__`` (``Path(__file__).resolve().parents[2] /
"docs"``), also through a name of the module and a name that comes from another module of
``tests``. A test of ``test_tiers.py`` uses the same function: each path out of ``software/host``
must have an entry in rule 6 or 6a, or select all test files by rule 4 (``ALL_PREFIXES``). The
test also fails for a path that starts from ``__file__`` or from a computed folder out of
``software/host`` and goes on with a part that the function cannot compute, and for
``parents[...]`` with an index that is not a number.

The function does not see these paths. The test then does NOT fail, thus add the entry by hand:

- a path that a module of ``src/flopshot`` makes (``default_root()``, ``flopshot.__file__``);
- a path from the current folder, or the name of a file that a function gets as an argument;
- a path that leaves ``software/host`` in a part that is not computed: ``HOST / name`` with ``..``
  in ``name``, a text (``f"{HOST}/../docs"``, ``str(HOST) + "/../docs"``) or a pattern
  (``HOST.glob("../docs/*.md")``);
- a path from pytest (``request.path``, ``rootpath``) or from ``__spec__``;
- a name from ``import *`` or from ``globals()``, and the earlier value of a name of the module that
  is defined two times.

Limits of the method. It sees an import by name at run time only when the module name is a
text constant. It does not see a subprocess, and not the packages above an imported module
(``_imports`` gives the reason). The full run of each day finds a fault that the selection did
not see.
"""

from __future__ import annotations

import argparse
import ast
import functools
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

HOST = Path(__file__).resolve().parents[1]
TESTS = HOST / "tests"
SRC = HOST / "src"
REPO = HOST.parents[1]
LIGHT_FILE = TESTS / "light_tests.txt"
TIMES_FILE = TESTS / "test_times.json"

#: A test in the light list took less than this time in the full run that made the list. The time
#: of a test is here the time that it takes alone: its own time, plus the setup time of each module
#: or session fixture that it uses and that an earlier test made (issue #351).
LIGHT_MAX_S = 0.2
#: The property of the JUnit file with the setup time of these fixtures, in seconds. ``conftest.py``
#: writes it for each test that uses such a fixture.
SHARED_SETUP = "shared_setup_s"
#: Each test file gets at least this number of light tests (its fastest tests), if it has tests
#: below ``LIGHT_FILE_MAX_S``.
LIGHT_PER_FILE = 3
LIGHT_FILE_MAX_S = 1.0
#: ``times --light-junit`` removes a test from the light list, and ``light-check`` names it, when it
#: took this time or more in a run of only the light tests. In the full run a test looks fast when
#: an earlier test of its module, which is not a light test, left a result for it (for example
#: ``functools.cache``). The limit is not ``LIGHT_MAX_S`` and not ``LIGHT_FILE_MAX_S``: in a light
#: run the first test of a file also pays for the imports and for each small result that all the
#: tests of the file share (a user interface file: the start of Qt), in 4 processes at the same
#: time, and the speed of the runners of GitHub is different from run to run. In the light run
#: 50953296109, 119 tests took 1 s or more, 3 took 2 s or more and none took 3 s or more; with a
#: limit of 1 s each round would remove the first test of many files, and the next test would then
#: be the first one. Thus the limit is for a result of some seconds that tests share.
LIGHT_RUN_MAX_S = 3.0
LIGHT_RUN_LINES = 20
#: The time of a test file that is not in ``test_times.json`` (a new file), for the groups.
DEFAULT_FILE_S = 10.0
#: The number of worker processes of ``pytest -n`` for the parallel test files (the workflows).
PARALLEL_WORKERS = 4
#: The top-level names of the Qt modules.
QT_NAMES = ("PySide6", "shiboken6", "pyqtgraph")
#: ``stale`` names a file whose time changed by more than this factor and by more than this time.
CHANGED_FACTOR = 1.5
CHANGED_S = 10.0
CHANGED_LINES = 20
#: ``stale`` asks for a new ``test_times.json`` when more test files than this are new or gone, or
#: when the slowest group takes this factor longer than with the times of the run.
STALE_FILES = 10
STALE_GROUPS_FACTOR = 1.15
STALE_GROUPS = 4

#: Paths (relative to the repository, POSIX) whose change selects all test files.
#: Not the workflows host-wheel.yml and host-release.yml: no test reads them, and they do not run
#: the tests.
ALL_PREFIXES = (
    ".github/workflows/host.yml",
    ".github/workflows/host-full.yml",
    ".github/actions/",
)
#: Files out of ``software/host`` that tests read (relative to the repository), with their test
#: files. A path that ends with ``/`` is a folder with all its files. The path filter of the
#: workflow host.yml has the same paths (a folder with ``**`` at the end).
READ_BY_TESTS = {
    "docs/critical-path.md": ("test_triage_conditions.py",),
    "hardware/ball-marking-jig/dot-pattern-a1.json": (
        "test_analysis_spin.py",
        "test_synth_marked_dotset.py",
    ),
    "software/docs/camera-geometry-study/": ("test_synth_study_unit.py",),
    "software/docs/capture-app-design.md": ("test_runner_livetime.py",),
    # The committed report is the baseline of the command ``compare``.
    "software/docs/vision-benchmark-vision-4/": ("test_benchmark_vision4_compare.py",),
    "software/docs/compatibility.md": ("test_release.py",),
    "software/firmware/main/main.c": ("test_firmware_image.py",),
    # The comparison of the simulator with the firmware reads the sources of the folder
    # (``FILES`` of ``tests/firmware_source.py``).
    # The tests of the radar bench compile the detectors of the folder and the C side of the tool
    # (``FIRMWARE`` of ``flopshot.radarbench.replay``).
    # ``test_firmware_contract.py`` compiles the host test of the firmware with these sources.
    # ``test_core_blocked.py`` reads the text of a refused ``trig`` in ``shot.c``.
    "software/firmware/main/": (
        "test_core_blocked.py",
        "test_firmware_contract.py",
        "test_sim_club_plan.py",
        "test_link_ack_time.py",
        "test_link_health.py",
        "test_radarbench_cli.py",
        "test_radarbench_replay.py",
        "test_radarbench_report.py",
        "test_radarbench_v1.py",
        "test_release.py",
        "test_sim_firmware_agree.py",
    ),
    "software/firmware/test/radar_replay.c": (
        "test_radarbench_cli.py",
        "test_radarbench_replay.py",
        "test_radarbench_report.py",
        "test_radarbench_v1.py",
    ),
    "software/firmware/test/run_host_tests.sh": ("test_firmware_contract.py",),
    "software/firmware/test/stubs/": ("test_firmware_contract.py", "test_sim_club_plan.py"),
    "software/firmware/test/test_host.c": ("test_firmware_contract.py",),
    "software/firmware/CMakeLists.txt": ("test_firmware_image.py",),
    "software/docs/controller-link.md": ("test_problemreport.py",),
    "software/docs/shot-record-format.md": (
        "test_analysis_result.py",
        "test_problemreport.py",
        "test_storage_annotations.py",
    ),
    # The path comes from the command of the study (``default_out``), not from the test file.
    "software/docs/vision-flash-pattern-study/contract.md": ("test_flashpattern_study.py",),
    # The same: ``default_root`` of the tables of the study.
    "software/docs/vision-marking-pattern-study/ci/": ("test_study_marking_tables.py",),
}
#: The examples of the documents, and the example record in them that many tests read.
EXAMPLES = "software/docs/examples/"
EXAMPLE_RECORD = EXAMPLES + "shot-record/2026-12-20_143005_example/"
#: A file with this name in ``EXAMPLES`` makes the example again. No test runs it.
EXAMPLE_MAKER = "make_example.py"
#: The folders of ``src/flopshot`` with data and no Python module (relative to ``src``), with the
#: Python file that reads them (also relative to ``src``). Not the module name: ``_imports``
#: counts a module name as text as an import, and each test file loads this module.
DATA_FOLDERS = {
    "flopshot/analysis/patterns": "flopshot/analysis/pattern.py",
}
#: The test file whose check of the paths reads each Python file of ``tests``. Each change of such a
#: file selects it.
PATH_CHECK = "test_tiers.py"
#: The test file that reads ``CHANGELOG.md``. Most pull requests change that file: it must not
#: select all test files.
CHANGELOG_CHECK = "test_release.py"
#: The module of ``tests`` that reads the data files of ``tests/data`` (the core set of frames).
#: A changed data file selects each test file that imports this module.
DATA_READER = "core_set"
#: Test files that read all the sources of the app as text: the scans of the safety rules
#: (``test_core_safety.py``), and the check that no source file names the core set of frames
#: (``test_core_set.py``). Each change of ``src/flopshot`` selects them.
SCANS_OF_SRC = ("test_core_safety.py", "test_core_set.py")
#: The package of the app. A changed module that no test file imports selects the test files of
#: its nearest package below this one (``package_users``).
TOP_PACKAGE = "flopshot"
#: A test that uses one of these clocks has a time limit or measures a time. It is not a light
#: test: a time limit fails on a busy computer.
CLOCKS = ("perf_counter", "perf_counter_ns", "process_time", "thread_time")
ALL_FILES = (
    "software/host/pyproject.toml",
    "software/host/uv.lock",
    "software/host/src/flopshot/__init__.py",
    "software/host/tests/conftest.py",
    "software/host/tests/tiers.py",
    "software/host/tests/light_tests.txt",
    "software/host/tests/test_times.json",
)


# --------------------------------------------------------------------------- the light list


def light_ids(path: Path = LIGHT_FILE) -> frozenset[str]:
    """The node ids of the light tests (``tests/test_x.py::test_name[case]``)."""
    if not path.is_file():
        return frozenset()
    lines = path.read_text(encoding="utf-8").splitlines()
    return frozenset(s for s in (ln.strip() for ln in lines) if s and not s.startswith("#"))


def node_id(nodeid: str) -> str:
    """The node id in the form of the light list: POSIX, with ``tests/`` at the start."""
    file, sep, rest = nodeid.partition("::")
    file = file.replace("\\", "/")
    if not file.startswith("tests/"):
        file = "tests/" + file.rsplit("/", 1)[-1]
    return file + sep + rest


# --------------------------------------------------------------------------- the import graph


def _module_name(path: Path) -> str | None:
    """The module name of a Python file of ``src`` (``flopshot.a.b``) or of ``tests`` (``x``)."""
    try:
        rel = path.resolve().relative_to(SRC)
    except ValueError:
        try:
            rel = path.resolve().relative_to(TESTS)
        except ValueError:
            return None
        return rel.stem if len(rel.parts) == 1 else None
    parts = list(rel.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _modules() -> dict[str, Path]:
    out: dict[str, Path] = {}
    for path in sorted(SRC.rglob("*.py")):
        name = _module_name(path)
        if name:
            out[name] = path
    for path in sorted(TESTS.glob("*.py")):
        out[path.stem] = path
    return out


def _imports(path: Path, name: str, known: dict[str, Path]) -> set[str]:
    """The known modules that the file imports directly (also inside a function, and a module
    name of the app as a text constant). The packages above an imported module are not added
    (``import a.b.c`` also runs ``a/__init__.py``): with them, almost each change selects
    almost all test files. An import error of such a package shows in the light tier, because
    pytest imports each test file there."""
    tree = ast.parse(path.read_text(encoding="utf-8"))  # a file that does not parse: all tests
    is_package = path.name == "__init__.py"
    package = name if is_package else name.rpartition(".")[0]
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in known:
                    found.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                up = package.split(".") if package else []
                up = up[: len(up) - (node.level - 1)] if node.level > 1 else up
                base = ".".join([*up, base] if base else up)
            for alias in node.names:
                # "from package import module" is the module; "from module import name" is
                # the module (for a package: its __init__, and the imports of that file follow).
                full = f"{base}.{alias.name}" if base else alias.name
                if full in known:
                    found.add(full)
                elif base in known:
                    found.add(base)
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value.startswith("flopshot.")
            and node.value in known
        ):
            # A module name as text: an import by name at run time (importlib).
            found.add(node.value)
    found.discard(name)
    return found


def closure(
    start: str, direct: Mapping[str, Iterable[str]], stop: tuple[str, ...] = ()
) -> set[str]:
    """The modules that ``start`` loads through the imports ``direct``. The imports of a module
    of ``stop`` are not followed."""
    seen: set[str] = set()
    todo = [start]
    while todo:
        for dep in direct.get(todo.pop(), ()):
            if dep not in seen:
                seen.add(dep)
                if dep not in stop:
                    todo.append(dep)
    return seen


@functools.cache
def dependencies() -> dict[str, frozenset[str]]:
    """For each test file (its module name): the modules that it can load through its imports,
    and the modules of ``tests`` that ``conftest.py`` imports."""
    known = _modules()
    direct = {name: _imports(path, name, known) for name, path in known.items()}

    # Each test file can use the fixtures of conftest.py. The modules of tests/ that conftest.py
    # can load through modules of tests/ (also inside a fixture: the arm command check of
    # test_core_safety, which imports core_rig) thus count for each test file. The modules of the
    # app that conftest.py imports do not: a test file that uses such a fixture imports the
    # simulated controller and the link itself (review of the tiers, 12 December 2026), and with
    # them each change of those parts would select all files. For the same reason the imports of
    # conftest.py are not followed for a test file that imports a name from it
    # (``ClientFactory``). A test of test_tiers.py checks these files.
    of_tests = {
        name: {dep for dep in deps if not dep.startswith(TOP_PACKAGE)}
        for name, deps in direct.items()
    }
    shared = closure("conftest", of_tests)
    out: dict[str, frozenset[str]] = {}
    for name in known:
        if name.startswith("test_"):
            out[name] = frozenset((closure(name, direct, ("conftest",)) | shared) - {name})
    return out


# --------------------------------------------------------------------------- the paths of tests

#: These two modules work with each path of the repository: they are not examined.
PATH_TOOLS = ("tiers", "test_tiers")


@dataclass(frozen=True)
class _Partial:
    """A path expression with a known start (``path``) and an end that is not known."""

    path: Path


@dataclass(frozen=True)
class OutsidePath:
    """A path of a file of ``tests`` that is out of ``software/host`` and in the repository."""

    path: str  #: relative to the repository, POSIX ("" is the repository itself)
    complete: bool  #: False: the expression goes on with a part that is not known
    line: int


class _Paths:
    """Computes the path expressions of one module of ``tests``, without running it."""

    def __init__(self, path: Path, module_of: Callable[[str], _Paths | None]) -> None:
        self.file = path
        self.tree = ast.parse(path.read_text(encoding="utf-8"))
        self.module_of = module_of
        self.names: dict[str, object] = {}
        self.modules: dict[str, _Paths] = {}
        self.definitions: set[int] = set()  # the values of the names below: no use of the path
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if other := module_of(alias.name):
                        self.modules[alias.asname or alias.name] = other
            elif isinstance(node, ast.ImportFrom) and not node.level:
                other = module_of(node.module or "")
                if other is not None:
                    for alias in node.names:
                        if alias.name in other.names:
                            self.names[alias.asname or alias.name] = other.names[alias.name]
        for node in self.tree.body:
            targets = node.targets if isinstance(node, ast.Assign) else []
            if isinstance(node, ast.AnnAssign) and node.value is not None:
                targets = [node.target]
            if len(targets) == 1 and isinstance(targets[0], ast.Name):
                value = self.value(node.value)
                if value is not None:
                    self.names[targets[0].id] = value
                    self.definitions.add(id(node.value))

    def value(self, node: ast.AST) -> object:
        """A ``Path``, a ``_Partial``, a text, or None (not known)."""
        if isinstance(node, ast.Constant):
            return node.value if isinstance(node.value, str) else None
        if isinstance(node, ast.Name):
            if not isinstance(node.ctx, ast.Load):
                return None
            return str(self.file) if node.id == "__file__" else self.names.get(node.id)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            return self._join(self.value(node.left), [node.right])
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name) and node.value.id in self.modules:
                return self.modules[node.value.id].names.get(node.attr)
            base = self.value(node.value)
            if node.attr == "parent" and isinstance(base, Path):
                return base.parent
            return None
        if isinstance(node, ast.Subscript):
            of, index = node.value, node.slice
            if isinstance(of, ast.Attribute) and of.attr == "parents":
                base = self.value(of.value)
                number = index.value if isinstance(index, ast.Constant) else None
                if isinstance(base, Path) and base.is_absolute():
                    if not isinstance(number, int):
                        return _Partial(REPO)  # the check then cannot follow the path
                    if number < len(base.parents):
                        return base.parents[number]
            return None
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id == "Path" and node.args:
                first = self.value(node.args[0])
                if isinstance(first, str):
                    first = Path(first)
                return self._join(first, node.args[1:])
            if isinstance(node.func, ast.Attribute):
                base = self.value(node.func.value)
                if node.func.attr in ("resolve", "absolute") and isinstance(base, Path | _Partial):
                    return base
                if node.func.attr == "joinpath":
                    return self._join(base, node.args)
        return None

    def _join(self, base: object, parts: Iterable[ast.AST]) -> object:
        for part in parts:
            if not isinstance(base, Path):
                break
            more = self.value(part)
            if isinstance(more, str | Path):
                base = Path(os.path.normpath(base / more))  # also without a part ".."
            else:
                base = _Partial(base)
        return base if isinstance(base, Path | _Partial) else None

    def uses(self) -> list[tuple[Path | None, bool, int]]:
        """(path, complete, line) of each largest path expression. The definition of a name at
        the top of the module is not a use, a use of the name is one. The path is None for a
        ``__file__`` that is in no path expression."""
        out: list[tuple[Path | None, bool, int]] = []

        def visit(node: ast.AST) -> None:
            if id(node) in self.definitions:
                return
            value = self.value(node) if isinstance(node, ast.expr) else None
            if isinstance(value, Path) and value.is_absolute():
                out.append((value, True, node.lineno))
                return
            if isinstance(value, _Partial) and value.path.is_absolute():
                out.append((value.path, False, node.lineno))
                return
            if isinstance(node, ast.Name) and node.id == "__file__":
                out.append((None, False, node.lineno))
            for child in ast.iter_child_nodes(node):
                visit(child)

        visit(self.tree)
        return out


@functools.cache
def outside_paths() -> dict[str, tuple[OutsidePath, ...]]:
    """For each module of ``tests``: the paths in it that go out of ``software/host``. A
    ``__file__`` that the method cannot follow gives the repository itself, not complete."""
    files = {path.stem: path for path in TESTS.glob("*.py")}
    made: dict[str, _Paths | None] = {}

    def module_of(name: str) -> _Paths | None:
        if name not in files:
            return None
        if name not in made:
            made[name] = None  # two modules that import each other: the names are not known
            made[name] = _Paths(files[name], module_of)
        return made[name]

    out: dict[str, tuple[OutsidePath, ...]] = {}
    for name in sorted(files):
        if name in PATH_TOOLS:
            continue
        found: list[OutsidePath] = []
        module = module_of(name)
        for path, complete, line in module.uses() if module else ():
            if path is None:
                found.append(OutsidePath("", False, line))
            elif path.is_relative_to(REPO) and not path.is_relative_to(HOST):
                rel = path.relative_to(REPO).as_posix()
                found.append(OutsidePath("" if rel == "." else rel, complete, line))
        out[name] = tuple(found)
    return out


def example_readers() -> set[str]:
    """The test files that make a path to the example record, or that import a module of
    ``tests`` that does it (a rig, or another test file)."""
    record = EXAMPLE_RECORD.rstrip("/")
    readers = {
        name
        for name, paths in outside_paths().items()
        # Also a path to a folder above the record: the test can go down to the record. Not the
        # repository itself: test_tiers.py has the list of the files that are permitted to use it.
        if any(f"{p.path}/".startswith(EXAMPLE_RECORD) or _is_above(p.path, record) for p in paths)
    }
    return {
        test + ".py" for test, deps in dependencies().items() if test in readers or deps & readers
    }


def _is_above(folder: str, path: str) -> bool:
    return bool(folder) and path.startswith(folder + "/")


def readers_of(path: str) -> set[str] | None:
    """The test files of ``READ_BY_TESTS`` for a path, or None if the path has no entry."""
    names = [
        tests
        for entry, tests in READ_BY_TESTS.items()
        if path == entry or (entry.endswith("/") and path.startswith(entry))
    ]
    return {name for tests in names for name in tests} if names else None


# --------------------------------------------------------------------------- the selection


def _loads_qt(path: Path) -> bool:
    """True if the file has an import of a Qt module (also inside a function)."""
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level:
            names = [node.module or ""]
        if any(name.partition(".")[0] in QT_NAMES for name in names):
            return True
    return False


#: Test files with a test that compares the time of a calculation with a limit (for example
#: "find_balls in less than 0.1 s"). In the parallel run, the 4 worker processes use all the
#: processors of a runner for the full run, and such a test then fails at random (issue #402:
#: 102 ms against a limit of 100 ms, two times on ``main``). Thus these files are serial files:
#: they run in one process, after the parallel files. A test file that can load Qt is a serial
#: file already and is not in this list.
#: ``test_camera_read_ahead.py`` counts the frames that a late thread loses (a frame each 20 ms):
#: in the parallel run it lost 3 to 21 frames against a limit of 2 (issue #540).
TIME_LIMIT_FILES = frozenset(
    {
        "test_camera_read_ahead.py",
        "test_checks_ballfind.py",
        "test_storage_rename_pending.py",
        "test_teewatch_robust.py",
    }
)


@functools.cache
def serial_files() -> frozenset[str]:
    """The test files that run in one process: the files that can load Qt, and the files of
    ``TIME_LIMIT_FILES``. ``conftest.py`` does not count for Qt: only its fixture
    ``qt_garbage_ends_in_the_ui_thread`` loads Qt, and a test file that uses it loads Qt itself
    (a test of test_tiers.py checks this). If a file does not parse, each test file is a serial
    file: a run in one process is always correct."""
    try:
        qt = {name for name, path in _modules().items() if _loads_qt(path)} - {"conftest"}
        return frozenset(
            test + ".py" for test, deps in dependencies().items() if test in qt or deps & qt
        ) | (TIME_LIMIT_FILES & frozenset(all_test_files()))
    except (SyntaxError, UnicodeDecodeError):
        return frozenset(all_test_files())


def by_kind(files: Iterable[str]) -> tuple[list[str], list[str]]:
    """(parallel test files, serial test files), each one sorted."""
    names = sorted(files)
    serial = serial_files()
    return [f for f in names if f not in serial], [f for f in names if f in serial]


def all_test_files() -> list[str]:
    return sorted(p.name for p in TESTS.glob("test_*.py"))


def select(changed: list[str]) -> tuple[list[str], str]:
    """The test files (names) for the changed paths (relative to the repository), and the reason."""
    tests = all_test_files()
    known = _modules()
    changed_modules: set[str] = set()
    chosen: set[str] = set()
    for raw in changed:
        p = PurePosixPath(raw.replace("\\", "/"))
        s = p.as_posix()
        if s in ALL_FILES or s.startswith(ALL_PREFIXES):
            return tests, f"all: {s} changed"
        readers = readers_of(s)
        if readers is not None:
            chosen |= readers & set(tests)
            continue
        if s.startswith(EXAMPLE_RECORD):
            try:
                chosen |= example_readers()
            except (SyntaxError, UnicodeDecodeError) as exc:
                return tests, f"all: a file does not parse ({exc})"
            continue
        if s.startswith(EXAMPLES):
            if p.suffix == ".md" or p.name == EXAMPLE_MAKER:
                continue
            return tests, f"all: {s} is not in the example record"
        if not s.startswith("software/host/"):
            continue  # documents, firmware, hardware: no test of the capture app
        rel = PurePosixPath(*p.parts[2:])
        if rel.parts[:2] == ("src", "flopshot"):
            chosen |= set(SCANS_OF_SRC) & set(tests)
            name = _module_name(REPO / s) if p.suffix == ".py" else None
            if name in known:
                changed_modules.add(name)
            elif p.suffix == ".py":
                # A module that is gone: a test file that still imports it must run, and the
                # imports of the new state do not show that test file.
                return tests, f"all: the module {s} is gone"
            else:
                # Data of a package: each module of its folder.
                folder = (REPO / s).parent.resolve()
                mods = {n for n, path in known.items() if path.parent.resolve() == folder}
                reader = DATA_FOLDERS.get(PurePosixPath(*rel.parts[1:-1]).as_posix())
                if not mods and reader is not None:
                    mods = {n for n, path in known.items() if path == SRC / reader}
                if not mods:
                    return tests, f"all: {s} is not in a known package"
                changed_modules |= mods
        elif rel.parts[:1] == ("tests",) and len(rel.parts) == 2 and p.suffix == ".py":
            # A test file runs itself. Other test files and conftest.py can import it, as they
            # import a helper module.
            chosen |= {p.name, PATH_CHECK} & set(tests)
            changed_modules.add(p.stem)
        elif rel.parts[:2] == ("tests", "data"):
            # A data file of the tests (the core set of frames) counts as its reader.
            changed_modules.add(DATA_READER)
        elif rel.as_posix() == "README.md":
            continue
        elif rel.as_posix() == "CHANGELOG.md":
            chosen |= {CHANGELOG_CHECK} & set(tests)
        else:
            return tests, f"all: {s} is not a known file of the capture app"
    if changed_modules:
        try:
            deps_of = dependencies()
        except (SyntaxError, UnicodeDecodeError) as exc:
            return tests, f"all: a file does not parse ({exc})"
        notes: list[str] = []
        for module in sorted(changed_modules):
            users = {test + ".py" for test, deps in deps_of.items() if module in deps}
            if users or module.startswith("test_"):
                # A changed test file that no other file imports has already selected itself.
                chosen |= users
                continue
            package, users = package_users(module, known, deps_of)
            if package is None:
                # A helper of tests/ (also one that runs only as a subprocess), or a module of
                # the top package that no test file imports.
                top = TOP_PACKAGE if module.startswith(TOP_PACKAGE + ".") else None
                where = f" or a package above it below {top}" if top else ""
                return tests, f"all: no test file imports {module}{where}"
            chosen |= users
            notes.append(f"no test file imports {module}: the test files of {package}")
        reason = f"{len(changed_modules)} changed modules"
        return sorted(chosen), "; ".join([reason, *notes])
    return sorted(chosen), "0 changed modules"


def _in_package(dep: str, package: str) -> bool:
    return dep == package or dep.startswith(package + ".")


def package_users(
    module: str, known: dict[str, Path], deps_of: dict[str, frozenset[str]]
) -> tuple[str | None, set[str]]:
    """The nearest package of a module that no test file imports, and the test files of it.

    The candidates are the module itself if it is a package (``__init__.py``), then each package
    above it, the nearest first, down to the package below ``TOP_PACKAGE``. A test file is a test
    file of a package if its dependencies (``dependencies``) contain the package or a module in it
    (also a module of a sub-package). For example a test file that imports
    ``flopshot.synth.objects`` is a test file of ``flopshot.synth``. The first candidate with a
    test file gives the result. The top package itself is not a candidate: each test file
    imports a module in it. Thus ``(None, set())`` means: no package of the module below the top
    has a test file (also a module of ``tests``, which has no package)."""
    parts = module.split(".")
    if len(parts) < 2 or parts[0] != TOP_PACKAGE:
        return None, set()
    path = known.get(module)
    first = len(parts) if path is not None and path.name == "__init__.py" else len(parts) - 1
    for size in range(first, 1, -1):
        package = ".".join(parts[:size])
        users = {
            test + ".py"
            for test, deps in deps_of.items()
            if any(_in_package(dep, package) for dep in deps)
        }
        if users:
            return package, users
    return None, set()


# --------------------------------------------------------------------------- times and groups


def file_times() -> dict[str, float]:
    if not TIMES_FILE.is_file():
        return {}
    return {k: float(v) for k, v in json.loads(TIMES_FILE.read_text(encoding="utf-8")).items()}


def group_time(files: Iterable[str], times: Mapping[str, float]) -> float:
    """The time of a group: its serial files one after the other, plus its parallel files in
    ``PARALLEL_WORKERS`` processes (one file stays in one process)."""
    parallel, serial = by_kind(files)
    each = [times.get(name, DEFAULT_FILE_S) for name in parallel]
    together = max(sum(each) / PARALLEL_WORKERS, max(each, default=0.0))
    return together + sum(times.get(name, DEFAULT_FILE_S) for name in serial)


def shards(
    files: list[str], count: int, times: Mapping[str, float] | None = None
) -> list[list[str]]:
    """The files in ``count`` groups (or fewer) with approximately the same time
    (``group_time``). The longest file first, each one to the group that is then the shortest."""
    known = file_times() if times is None else times
    groups: list[list[str]] = [[] for _ in range(max(1, count))]
    for name in sorted(files, key=lambda f: (-known.get(f, DEFAULT_FILE_S), f)):
        min(groups, key=lambda group: group_time([*group, name], known)).append(name)
    return [sorted(members) for members in groups if members]


@dataclass(frozen=True)
class Case:
    """One test of a JUnit file of pytest."""

    nodeid: str
    seconds: float
    skipped: bool
    #: The setup time of the module and session fixtures that the test uses and that an earlier
    #: test made (the property ``SHARED_SETUP`` of ``conftest.py``). 0 without the property.
    shared: float = 0.0

    @property
    def alone(self) -> float:
        """The time that the test takes alone, as far as the run shows it."""
        return self.seconds + self.shared


def _junit(path: Path) -> list[Case]:
    out: list[Case] = []
    for case in ET.parse(path).getroot().iter("testcase"):
        parts = (case.get("classname") or "").split(".")
        idx = next((i for i, part in enumerate(parts) if part.startswith("test_")), None)
        if idx is None:
            continue
        names = [*parts[idx + 1 :], case.get("name") or ""]
        nodeid = f"tests/{parts[idx]}.py::" + "::".join(names)
        shared = sum(
            float(prop.get("value") or 0.0)
            for prop in case.iter("property")
            if prop.get("name") == SHARED_SETUP
        )
        skipped = case.find("skipped") is not None
        out.append(Case(nodeid, float(case.get("time") or 0.0), skipped, shared))
    return out


def timed_tests(path: Path) -> frozenset[str]:
    """The names of the test functions of a test file that use a clock of ``CLOCKS``."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return frozenset()
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            for sub in ast.walk(node):
                name = getattr(sub, "attr", None) or getattr(sub, "id", None)
                if name in CLOCKS:
                    out.add(node.name)
                    break
    return frozenset(out)


def slow_light_tests(cases: Iterable[Case]) -> dict[str, float]:
    """The tests of a run of only the light tests that took ``LIGHT_RUN_MAX_S`` or more, with their
    time, the slowest first. With more than one run, the longest time of a test counts."""
    slow: dict[str, float] = {}
    for case in cases:
        if case.alone >= LIGHT_RUN_MAX_S:
            slow[case.nodeid] = max(case.alone, slow.get(case.nodeid, 0.0))
    return dict(sorted(slow.items(), key=lambda item: (-item[1], item[0])))


def make_lists(
    junit: list[Path], light_junit: Iterable[Path] = ()
) -> tuple[list[str], dict[str, float]]:
    """The light list and the time of each file from a full run (one JUnit file or more). The
    setup time of a shared fixture counts for each test that uses it in the rule of the light
    list, and one time in the time of the file. ``light_junit``: the files of runs of only the
    light tests. A test that is slow there (``slow_light_tests``) is not in the list; a test that
    is not in these runs stays."""
    by_file: dict[str, list[tuple[float, str]]] = defaultdict(list)
    totals: dict[str, float] = defaultdict(float)
    timed: dict[str, frozenset[str]] = {}
    for case in (case for path in junit for case in _junit(path)):
        file = case.nodeid.partition("::")[0].removeprefix("tests/")
        totals[file] += case.seconds
        if file not in timed:
            timed[file] = timed_tests(TESTS / file)
        function = case.nodeid.rpartition("::")[2].partition("[")[0]
        if not case.skipped and function not in timed[file]:
            by_file[file].append((case.alone, case.nodeid))
    light: set[str] = set()
    for cases in by_file.values():
        cases.sort()
        light |= {n for s, n in cases if s < LIGHT_MAX_S}
        light |= {n for s, n in cases[:LIGHT_PER_FILE] if s < LIGHT_FILE_MAX_S}
    light -= set(slow_light_tests(case for path in light_junit for case in _junit(path)))
    return sorted(light), {f: round(t, 1) for f, t in sorted(totals.items())}


# --------------------------------------------------------------------------- the commands


def _git_changed(base: str) -> list[str]:
    done = subprocess.run(
        ["git", "diff", "--name-only", "--no-renames", f"{base}...HEAD"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    return [ln.strip() for ln in done.stdout.splitlines() if ln.strip()]


def _arguments(files: Iterable[str]) -> str:
    """The test files as the arguments of pytest, separated by a space."""
    return " ".join(f"tests/{name}" for name in files)


def _cmd_select(args: argparse.Namespace) -> int:
    if args.all:
        files, reason = all_test_files(), "all: asked"
    else:
        try:
            if not args.files and not args.base.strip():
                raise OSError("no base commit")
            changed = args.files or _git_changed(args.base)
        except (subprocess.CalledProcessError, OSError) as exc:
            # No base to compare with (for example the first push of a branch): all tests.
            files, reason = all_test_files(), f"all: no list of changed files ({exc})"
        else:
            files, reason = select(changed)
    groups = shards(files, args.shards)
    matrix = []
    for i, group in enumerate(groups):
        parallel, serial = by_kind(group)
        matrix.append(
            {
                "name": f"{i + 1} of {len(groups)}",
                "files": _arguments(parallel),
                "serial": _arguments(serial),
            }
        )
    summary = f"{len(files)} of {len(all_test_files())} test files ({reason})"
    if args.github:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(f"matrix={json.dumps(matrix)}\n")
            out.write(f"count={len(files)}\n")
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write(f"Selected: {summary}\n\n")
            for entry in matrix:
                out.write(f"- Group {entry['name']}, parallel: {entry['files'] or 'none'}\n")
                out.write(f"- Group {entry['name']}, serial: {entry['serial'] or 'none'}\n")
    print(summary, file=sys.stderr)
    for entry in matrix:
        print(" ".join(text for text in (entry["files"], entry["serial"]) if text))
    return 0


def _cmd_files(args: argparse.Namespace) -> int:
    parallel, serial = by_kind(all_test_files())
    print(_arguments(parallel if args.kind == "parallel" else serial))
    return 0


def _cmd_times(args: argparse.Namespace) -> int:
    light, totals = make_lists(
        [Path(path) for path in args.junit], [Path(path) for path in args.light_junit]
    )
    header = (
        "# The light tests (tests/tiers.py). Made by: python tests/tiers.py times --junit <file>\n"
        "# from a full run. Do not change this file by hand.\n"
    )
    done = []
    if not args.only_times:
        LIGHT_FILE.write_text(header + "\n".join(light) + "\n", encoding="utf-8", newline="\n")
        done.append(f"{len(light)} light tests")
    if not args.only_light:
        text = json.dumps(totals, indent=1) + "\n"
        Path(args.output or TIMES_FILE).write_text(text, encoding="utf-8", newline="\n")
        done.append(f"{len(totals)} files, {sum(totals.values()):.0f} s")
    print(", ".join(done))
    return 0


def _cmd_light_check(args: argparse.Namespace) -> int:
    """The slow light tests of a run of only the light tests, as Markdown for the summary of a job.
    Information only: also a file that cannot be read is no error. A test with the mark ``light``
    in its file is not in the light list, thus it is not named."""
    cases: list[Case] = []
    print("### Slow light tests")
    print()
    for path in args.junit:
        try:
            cases += _junit(Path(path))
        except (OSError, ET.ParseError):
            print(f"The file `{path}` cannot be read: its tests were not examined.")
            print()
    light = light_ids()
    slow = {n: s for n, s in slow_light_tests(cases).items() if n in light}
    limit = f"{LIGHT_RUN_MAX_S:.1f} s"
    if not slow:
        print(f"Light tests that took {limit} or more in this run: none.")
        return 0
    print(f"Light tests that took {limit} or more in this run: {len(slow)}.")
    print()
    for nodeid, seconds in list(slow.items())[:LIGHT_RUN_LINES]:
        print(f"- {seconds:.1f} s `{nodeid}`")
    if len(slow) > LIGHT_RUN_LINES:
        print(f"- and {len(slow) - LIGHT_RUN_LINES} more")
    print()
    print(
        "Make the light list again without them: `python tests/tiers.py times --only-light --junit "
        "<files of the full run> --light-junit <files of the light runs>` "
        '(software/host/README.md, "The tiers of the tests").'
    )
    return 0


def compare_times(old: Mapping[str, float], new: Mapping[str, float]) -> list[str]:
    """The lines of ``stale`` about ``test_times.json`` (``old``) and the times of a full run
    (``new``). The last line tells if the file must be made again."""
    missing = sorted(set(new) - set(old))
    gone = sorted(set(old) - set(new))
    changed = sorted(
        (name for name in set(old) & set(new) if _changed(old[name], new[name])),
        key=lambda name: (-abs(new[name] - old[name]), name),
    )
    files = sorted(new)
    now = max((group_time(g, new) for g in shards(files, STALE_GROUPS, old)), default=0.0)
    best = max((group_time(g, new) for g in shards(files, STALE_GROUPS, new)), default=0.0)
    lines = [
        f"Test files of the run that are not in {TIMES_FILE.name}: {len(missing)}.",
        f"Test files of {TIMES_FILE.name} that are not in the run: {len(gone)}.",
        f"Test files whose time changed by more than a factor {CHANGED_FACTOR} and more than "
        f"{CHANGED_S:.0f} s: {len(changed)}.",
        *(f"  {old[f]:7.1f} s -> {new[f]:7.1f} s  {f}" for f in changed[:CHANGED_LINES]),
        f"The slowest of {STALE_GROUPS} groups takes approximately {now:.0f} s; with the times of "
        f"this run in the file: {best:.0f} s.",
    ]
    reasons = []
    if len(missing) + len(gone) > STALE_FILES:
        reasons.append(f"{len(missing) + len(gone)} test files are new or gone")
    if now > STALE_GROUPS_FACTOR * best:
        reasons.append("the groups are not balanced")
    again = f"yes ({'; '.join(reasons)})" if reasons else "no"
    return [*lines, f"{TIMES_FILE.name} must be made again: {again}."]


def _changed(old: float, new: float) -> bool:
    return abs(new - old) > CHANGED_S and max(old, new) > CHANGED_FACTOR * min(old, new)


def _cmd_stale(args: argparse.Namespace) -> int:
    """Tells how well the lists agree with a full run. The result is information only."""
    cases = [case for path in args.junit for case in _junit(Path(path))]
    light = light_ids()
    ran = {case.nodeid for case in cases}
    slow = sorted(
        (case.alone, case.nodeid)
        for case in cases
        if case.nodeid in light and case.alone >= 5 * LIGHT_MAX_S
    )
    files = {n.partition("::")[0].removeprefix("tests/") for n in ran}
    without = sorted(f for f in files if not any(n.startswith(f"tests/{f}::") for n in light))
    print(f"Light tests in the list: {len(light)}; not in this run: {len(light - ran)}.")
    print(
        f"Light tests that took {5 * LIGHT_MAX_S:.1f} s or more in this run (with the setup of "
        f"their shared fixtures): {len(slow)}."
    )
    for seconds, name in slow[-20:]:
        print(f"  {seconds:6.2f} s  {name}")
    print(f"Test files without a light test: {len(without)}.")
    for name in without:
        print(f"  {name}")
    totals: dict[str, float] = defaultdict(float)
    for case in cases:
        totals[case.nodeid.partition("::")[0].removeprefix("tests/")] += case.seconds
    for line in compare_times(file_times(), totals):
        print(line)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sel = sub.add_parser("select", help="the test files of a change, in groups")
    sel.add_argument("--base", default="origin/main", help="the commit to compare HEAD with")
    sel.add_argument("--all", action="store_true", help="all test files")
    sel.add_argument("--shards", type=int, default=1, help="the largest number of groups")
    sel.add_argument("--github", action="store_true", help="write the outputs of a workflow step")
    sel.add_argument("files", nargs="*", help="changed paths (in place of git)")
    sel.set_defaults(run=_cmd_select)
    fil = sub.add_parser("files", help="the test files with or without the user interface")
    fil.add_argument("--kind", required=True, choices=("parallel", "serial"))
    fil.set_defaults(run=_cmd_files)
    tim = sub.add_parser("times", help="make light_tests.txt and test_times.json from a full run")
    tim.add_argument("--junit", required=True, nargs="+")
    only = tim.add_mutually_exclusive_group()
    only.add_argument("--only-times", action="store_true", help="do not write light_tests.txt")
    only.add_argument("--only-light", action="store_true", help="do not write test_times.json")
    tim.add_argument("--output", help="where to write the times (default: tests/test_times.json)")
    tim.add_argument(
        "--light-junit",
        nargs="+",
        default=[],
        help="runs of only the light tests: a test that is slow there is not a light test",
    )
    tim.set_defaults(run=_cmd_times)
    che = sub.add_parser("light-check", help="the slow tests of a run of only the light tests")
    che.add_argument("--junit", required=True, nargs="+")
    che.set_defaults(run=_cmd_light_check)
    sta = sub.add_parser("stale", help="compare the lists with a full run")
    sta.add_argument("--junit", required=True, nargs="+")
    sta.set_defaults(run=_cmd_stale)
    args = parser.parse_args(argv)
    if args.command == "times" and args.only_light and args.output:
        parser.error("--output is the file of the times: --only-light does not write it")
    if args.command == "times" and args.only_times and args.light_junit:
        parser.error("--light-junit is for the light list: --only-times does not write it")
    return int(args.run(args))


if __name__ == "__main__":
    raise SystemExit(main())
