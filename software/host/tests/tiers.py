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
    python tests/tiers.py times --junit <file.xml>             makes the lists again
    python tests/tiers.py stale --junit <file.xml> [...]       compares the lists with a run

How ``select`` finds the test files of a change:

1. It reads the imports of each Python file of ``src/flopshot`` and of ``tests`` (also the imports
   inside a function). This gives, for each test file, all the modules that it can load.
2. A changed module selects each test file that can load it. A changed test file selects itself.
   A changed helper module of ``tests`` selects each test file that imports it. A changed module
   that no test file can load selects ALL test files.
3. A changed file of ``src/flopshot`` that is not a Python file (data of a package), or a
   module that is gone, counts as a change of each module of its folder.
4. A change that this method cannot follow selects ALL test files: ``flopshot/__init__.py``,
   ``conftest.py``, this module
   and its lists, ``pyproject.toml``, ``uv.lock``, the workflows, the example records of
   ``software/docs/examples``, and each file of ``software/host`` that is not known.
5. A file out of these folders (documents, firmware, hardware) selects no test.

The method does not see an import by name at run time (``importlib``) or a subprocess. The full
run of each day finds a fault that the selection did not see.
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
from pathlib import Path, PurePosixPath

HOST = Path(__file__).resolve().parents[1]
TESTS = HOST / "tests"
SRC = HOST / "src"
REPO = HOST.parents[1]
LIGHT_FILE = TESTS / "light_tests.txt"
TIMES_FILE = TESTS / "test_times.json"

#: A test in the light list took less than this time in the full run that made the list.
LIGHT_MAX_S = 0.2
#: Each test file gets at least this number of light tests (its fastest tests), if it has tests
#: below ``LIGHT_FILE_MAX_S``.
LIGHT_PER_FILE = 3
LIGHT_FILE_MAX_S = 1.0
#: The time of a test file that is not in ``test_times.json`` (a new file), for the groups.
DEFAULT_FILE_S = 10.0

#: Paths (relative to the repository, POSIX) whose change selects all test files.
ALL_PREFIXES = (
    "software/docs/examples/",
    ".github/workflows/host",
)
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
    """The known modules that the file imports directly (also inside a function)."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return set()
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
    found.discard(name)
    return found


@functools.cache
def dependencies() -> dict[str, frozenset[str]]:
    """For each test file (its module name): all the modules that it can load."""
    known = _modules()
    direct = {name: _imports(path, name, known) for name, path in known.items()}
    out: dict[str, frozenset[str]] = {}
    for name in known:
        if not name.startswith("test_"):
            continue
        seen: set[str] = set()
        todo = [name]
        while todo:
            for dep in direct.get(todo.pop(), ()):
                if dep not in seen:
                    seen.add(dep)
                    todo.append(dep)
        out[name] = frozenset(seen)
    return out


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
        if not s.startswith("software/host/"):
            continue  # documents, firmware, hardware: no test of the capture app
        rel = PurePosixPath(*p.parts[2:])
        if rel.parts[:2] == ("src", "flopshot"):
            name = _module_name(REPO / s) if p.suffix == ".py" else None
            if name in known:
                changed_modules.add(name)
            else:
                # Data of a package, or a module that is gone: each module of its folder.
                folder = (REPO / s).parent.resolve()
                mods = {n for n, path in known.items() if path.parent.resolve() == folder}
                if not mods:
                    return tests, f"all: {s} is not in a known package"
                changed_modules |= mods
        elif rel.parts[:1] == ("tests",) and len(rel.parts) == 2 and p.suffix == ".py":
            if p.name.startswith("test_"):
                if p.name in tests:
                    chosen.add(p.name)
            else:
                changed_modules.add(p.stem)
        elif rel.as_posix() == "README.md":
            continue
        else:
            return tests, f"all: {s} is not a known file of the capture app"
    if changed_modules:
        deps_of = dependencies()
        for module in sorted(changed_modules):
            users = {test + ".py" for test, deps in deps_of.items() if module in deps}
            if not users and module.startswith("flopshot"):
                return tests, f"all: no test file imports {module}"
            chosen |= users
    return sorted(chosen), f"{len(changed_modules)} changed modules"


# --------------------------------------------------------------------------- times and groups


def file_times() -> dict[str, float]:
    if not TIMES_FILE.is_file():
        return {}
    return {k: float(v) for k, v in json.loads(TIMES_FILE.read_text(encoding="utf-8")).items()}


def shards(files: list[str], count: int) -> list[list[str]]:
    """The files in ``count`` groups (or fewer) with approximately the same time."""
    times = file_times()
    groups: list[tuple[float, list[str]]] = [(0.0, []) for _ in range(max(1, count))]
    for name in sorted(files, key=lambda f: (-times.get(f, DEFAULT_FILE_S), f)):
        i = min(range(len(groups)), key=lambda k: (groups[k][0], k))
        total, members = groups[i]
        groups[i] = (total + times.get(name, DEFAULT_FILE_S), [*members, name])
    return [sorted(members) for _, members in groups if members]


def _junit(path: Path) -> list[tuple[str, float, bool]]:
    """(node id, seconds, skipped) of each test of a JUnit file of pytest."""
    out: list[tuple[str, float, bool]] = []
    for case in ET.parse(path).getroot().iter("testcase"):
        parts = (case.get("classname") or "").split(".")
        idx = next((i for i, part in enumerate(parts) if part.startswith("test_")), None)
        if idx is None:
            continue
        names = [*parts[idx + 1 :], case.get("name") or ""]
        nodeid = f"tests/{parts[idx]}.py::" + "::".join(names)
        skipped = case.find("skipped") is not None
        out.append((nodeid, float(case.get("time") or 0.0), skipped))
    return out


def make_lists(junit: Path) -> tuple[list[str], dict[str, float]]:
    """The light list and the time of each file from a full run."""
    by_file: dict[str, list[tuple[float, str]]] = defaultdict(list)
    totals: dict[str, float] = defaultdict(float)
    for nodeid, seconds, skipped in _junit(junit):
        file = nodeid.partition("::")[0].removeprefix("tests/")
        totals[file] += seconds
        if not skipped:
            by_file[file].append((seconds, nodeid))
    light: set[str] = set()
    for cases in by_file.values():
        cases.sort()
        light |= {n for s, n in cases if s < LIGHT_MAX_S}
        light |= {n for s, n in cases[:LIGHT_PER_FILE] if s < LIGHT_FILE_MAX_S}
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


def _cmd_select(args: argparse.Namespace) -> int:
    if args.all:
        files, reason = all_test_files(), "all: asked"
    else:
        try:
            changed = args.files or _git_changed(args.base)
        except (subprocess.CalledProcessError, OSError) as exc:
            # No base to compare with (for example the first push of a branch): all tests.
            files, reason = all_test_files(), f"all: no list of changed files ({exc})"
        else:
            files, reason = select(changed)
    groups = shards(files, args.shards)
    matrix = [
        {"name": f"{i + 1} of {len(groups)}", "files": " ".join(f"tests/{f}" for f in group)}
        for i, group in enumerate(groups)
    ]
    summary = f"{len(files)} of {len(all_test_files())} test files ({reason})"
    if args.github:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(f"matrix={json.dumps(matrix)}\n")
            out.write(f"count={len(files)}\n")
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write(f"Selected: {summary}\n\n")
            for entry in matrix:
                out.write(f"- Group {entry['name']}: {entry['files']}\n")
    print(summary, file=sys.stderr)
    for group in groups:
        print(" ".join(f"tests/{f}" for f in group))
    return 0


def _cmd_times(args: argparse.Namespace) -> int:
    light, totals = make_lists(Path(args.junit))
    header = (
        "# The light tests (tests/tiers.py). Made by: python tests/tiers.py times --junit <file>\n"
        "# from a full run. Do not change this file by hand.\n"
    )
    LIGHT_FILE.write_text(header + "\n".join(light) + "\n", encoding="utf-8", newline="\n")
    TIMES_FILE.write_text(json.dumps(totals, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(light)} light tests, {len(totals)} files, {sum(totals.values()):.0f} s")
    return 0


def _cmd_stale(args: argparse.Namespace) -> int:
    """Tells how well the lists agree with a full run. The result is information only."""
    cases = [case for path in args.junit for case in _junit(Path(path))]
    light = light_ids()
    ran = {n for n, _, _ in cases}
    slow = sorted((s, n) for n, s, _ in cases if n in light and s >= 5 * LIGHT_MAX_S)
    files = {n.partition("::")[0].removeprefix("tests/") for n in ran}
    without = sorted(f for f in files if not any(n.startswith(f"tests/{f}::") for n in light))
    print(f"Light tests in the list: {len(light)}; not in this run: {len(light - ran)}.")
    print(f"Light tests that took {5 * LIGHT_MAX_S:.1f} s or more in this run: {len(slow)}.")
    for seconds, name in slow[-20:]:
        print(f"  {seconds:6.2f} s  {name}")
    print(f"Test files without a light test: {len(without)}.")
    for name in without:
        print(f"  {name}")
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
    tim = sub.add_parser("times", help="make light_tests.txt and test_times.json from a full run")
    tim.add_argument("--junit", required=True)
    tim.set_defaults(run=_cmd_times)
    sta = sub.add_parser("stale", help="compare the lists with a full run")
    sta.add_argument("--junit", required=True, nargs="+")
    sta.set_defaults(run=_cmd_stale)
    args = parser.parse_args(argv)
    return int(args.run(args))


if __name__ == "__main__":
    raise SystemExit(main())
