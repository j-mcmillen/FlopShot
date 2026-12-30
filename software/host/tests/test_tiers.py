"""Tests of the tiers of the tests (``tests/tiers.py``; README, "The tiers of the tests")."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import tiers
import yaml

HOST = "software/host/"


@pytest.fixture(scope="module", autouse=True)
def import_graph() -> None:
    """Reads all the modules before the first test. Almost each test of this file uses these kept
    results (``functools.cache``). In a fixture, their time counts for each test in the rule of
    the light list (``shared_setup.py``), and not only for the test that is the first one."""
    tiers.dependencies()
    tiers.serial_files()
    tiers.outside_paths()


@pytest.fixture(scope="module")
def all_files() -> list[str]:
    return tiers.all_test_files()


def test_a_document_or_the_firmware_selects_no_test() -> None:
    files, reason = tiers.select(
        ["software/docs/vision-design.md", "software/firmware/sdkconfig.defaults", "README.md"]
    )
    assert files == []
    assert reason == "0 changed modules"


@pytest.mark.parametrize(("path", "tests"), sorted(tiers.READ_BY_TESTS.items()))
def test_a_file_out_of_the_app_that_a_test_reads_selects_that_test(
    path: str, tests: tuple[str, ...], all_files: list[str]
) -> None:
    """The file (or the folder, with ``/`` at the end) exists, its name is in the text of each of
    its test files, and it selects them."""
    if path.endswith("/"):
        assert (tiers.REPO / path).is_dir()
        changed = path + "a/file.csv"
    else:
        assert (tiers.REPO / path).is_file()
        changed = path
    for name in tests:
        assert name in all_files
        assert Path(path).name in (tiers.TESTS / name).read_text(encoding="utf-8")
    # A file can have its own entry and the entry of its folder: it selects the tests of both.
    files, _ = tiers.select([changed])
    assert set(tests) <= set(files)
    assert files == sorted(tiers.readers_of(changed) or ())


def test_a_detector_selects_each_test_file_that_compiles_it(all_files: list[str]) -> None:
    """The test files that load ``flopshot.radarbench.replay`` themselves compile the C code (the
    path is in that module, thus the check of the paths does not find it)."""
    compiles = {
        name
        for name in all_files
        if name.startswith("test_radarbench_")
        and "from flopshot.radarbench.replay import"
        in (tiers.TESTS / name).read_text(encoding="utf-8")
    }
    assert "test_radarbench_v1.py" in compiles
    for path in ("main/radar_det_v1.c", "main/radar_detector.h", "test/radar_replay.c"):
        files, _ = tiers.select(["software/firmware/" + path])
        assert compiles <= set(files), path


def test_the_workflow_starts_for_each_file_that_a_test_reads() -> None:
    path = tiers.REPO / ".github" / "workflows" / "host.yml"
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    needed = {read + "**" if read.endswith("/") else read for read in tiers.READ_BY_TESTS}
    needed |= {tiers.EXAMPLES + "**", HOST + "**"}
    # The files that select all tests: the workflows of the app (tests read them) and the actions.
    for prefix in tiers.ALL_PREFIXES:
        if prefix.endswith("/"):
            needed.add(prefix + "**")
        else:
            found = [p.relative_to(tiers.REPO).as_posix() for p in tiers.REPO.glob(prefix + "*")]
            assert found, prefix
            needed |= set(found)
    for event in ("pull_request", "push"):
        paths = workflow[True][event]["paths"]  # "on" is True in YAML 1.1
        assert needed <= set(paths), event
        assert len(paths) == len(set(paths))
        # A change of only these files selects no test. A later pattern wins.
        for name in ("*.md", tiers.EXAMPLE_MAKER):
            without = f"!{tiers.EXAMPLES}*/{name}"
            assert paths.index(without) > paths.index(tiers.EXAMPLES + "**"), event


#: The modules of ``tests`` that use the folder of the repository itself, with the reason why no
#: file of it is read.
USES_THE_REPOSITORY_FOLDER = {
    "test_render_cache": "makes sure that the cache folder is not in the repository",
}


def _faults_of_the_paths(module: str, users: set[str]) -> list[str]:
    """The paths of a module of ``tests`` that go out of ``software/host`` and have no entry for
    each test file of ``users``."""
    faults = []
    for use in tiers.outside_paths()[module]:
        where = f"tests/{module}.py line {use.line}: '{use.path}'"
        if not use.path or use.path == "software":
            if not use.complete or module not in USES_THE_REPOSITORY_FOLDER:
                faults.append(f"{where}: this check cannot follow the path")
            continue
        path = tiers.REPO / use.path
        folder = use.path + "/" if path.is_dir() or not use.complete else use.path
        if folder.startswith(tiers.ALL_PREFIXES):
            continue  # a change selects all test files
        if folder.startswith(tiers.EXAMPLES):
            missing = users - {name.removesuffix(".py") for name in tiers.example_readers()}
        else:
            readers = tiers.readers_of(folder) or set()
            missing = users - {name.removesuffix(".py") for name in readers}
        if missing:
            faults.append(f"{where}: no entry for {sorted(missing)}")
    return faults


def test_each_path_out_of_the_app_in_a_test_file_has_an_entry() -> None:
    """Each test file that makes a path to a file out of ``software/host`` is a reader of that
    path in ``READ_BY_TESTS``, or a reader of the example record. A path of ``ALL_PREFIXES`` (the
    workflows of the app, the actions) needs no entry: it selects all test files. A path in a
    helper module (a rig) counts for each test file that can load the helper. A folder needs an
    entry for the folder. The text of ``tiers.py`` tells the limits (``outside_paths``)."""
    faults: list[str] = []
    for module in tiers.outside_paths():
        if module.startswith("test_"):
            users = {module}
        else:
            users = {test for test, deps in tiers.dependencies().items() if module in deps}
        faults += _faults_of_the_paths(module, users)
    assert not faults, "\n".join(faults)


def test_the_check_of_the_paths_finds_a_path_without_an_entry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the entries of ``READ_BY_TESTS`` the check finds each file of the issue #343."""
    monkeypatch.setattr(tiers, "READ_BY_TESTS", {})
    for module, path in (
        ("test_analysis_spin", "hardware/ball-marking-jig/dot-pattern-a1.json"),
        ("test_synth_marked_dotset", "hardware/ball-marking-jig/dot-pattern-a1.json"),
        ("test_runner_livetime", "software/docs/capture-app-design.md"),
        ("test_synth_study_unit", "software/docs/camera-geometry-study/views.csv"),
        ("test_storage_annotations", "software/docs/shot-record-format.md"),
        ("test_analysis_result", "software/docs/shot-record-format.md"),
        ("test_firmware_image", "software/firmware/main/main.c"),
    ):
        assert any(f"'{path}': no entry" in f for f in _faults_of_the_paths(module, {module})), path


def test_the_paths_of_a_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The forms of a path that ``outside_paths`` computes, and the forms that it reports as not
    complete."""
    tests = tmp_path / "software" / "host" / "tests"
    tests.mkdir(parents=True)
    (tests / "rig.py").write_text(
        "from pathlib import Path\n"
        "DOCS = Path(__file__).resolve().parents[2] / 'docs'\n"
        "RECORD: Path = DOCS / 'record'\n",
        encoding="utf-8",
    )
    (tests / "test_a.py").write_text(
        "import os\n"
        "from pathlib import Path\n"
        "import rig\n"
        "from rig import RECORD as R\n"
        "ROOT = Path(__file__).parent.parent.parent.parent\n"
        "HERE = Path(__file__).resolve().parents[1]\n"
        "def test_1(name):\n"
        "    (R / 'a.json').read_text()\n"
        "    rig.DOCS.joinpath('b', 'c.md').is_file()\n"
        "    open(HERE / '..' / 'firmware' / 'd.c')\n"
        "    Path(ROOT, 'hardware', 'e.csv')\n"
        "    R.parent / 'f.md'\n"
        "    HERE / 'src' / name\n"
        "    Path('relative') / 'g'\n"
        "    ROOT / name\n"
        "    rig.DOCS / f'{name}.csv' / 'h'\n"
        "    os.path.dirname(__file__)\n"
        "    HERE.parents[name] / 'docs'\n"
        "    HERE.parents[1]\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(tiers, "REPO", tmp_path)
    monkeypatch.setattr(tiers, "HOST", tmp_path / "software" / "host")
    monkeypatch.setattr(tiers, "TESTS", tests)
    paths = tiers.outside_paths.__wrapped__()
    assert paths["rig"] == ()  # the definition of a name is no use
    assert [(p.line, p.path, p.complete) for p in paths["test_a"]] == [
        (8, "software/docs/record/a.json", True),
        (9, "software/docs/b/c.md", True),
        (10, "software/firmware/d.c", True),
        (11, "hardware/e.csv", True),
        (12, "software/docs/f.md", True),
        (15, "", False),
        (16, "software/docs", False),
        (17, "", False),
        (18, "", False),
        (19, "", True),
    ]


def test_a_file_of_the_example_record_selects_its_readers(all_files: list[str]) -> None:
    """Each test file that names the record or imports ``EXAMPLE`` (a search in the text, not the
    method of ``tiers.py``), and each test file that imports such a module."""
    record = Path(tiers.EXAMPLE_RECORD).name
    texts = {p.stem: p.read_text(encoding="utf-8") for p in tiers.TESTS.glob("*.py")}
    reading = {
        name
        for name, text in texts.items()
        if name not in (*tiers.PATH_TOOLS, "helpers", "conftest")
        and (
            any("import" in ln and "EXAMPLE" in ln.split() for ln in _words(text))
            or f'/ "{record}"' in text
            or f"/{record}" in text
        )
    }
    assert {"dataset_rig", "test_basics", "test_dataset_shotdata", "test_sim"} <= reading
    needed = {
        test + ".py"
        for test, deps in tiers.dependencies().items()
        if test in reading or deps & reading
    }
    for path in ("session.json", "records/0001_shot/cam_a_0.png", "a_new_file.md"):
        files, reason = tiers.select([tiers.EXAMPLE_RECORD + path])
        assert needed == set(files), reason
    assert len(needed) < len(all_files) / 2
    assert (tiers.REPO / tiers.EXAMPLE_RECORD / "session.json").is_file()


def _words(text: str) -> list[str]:
    return [line.replace(",", " ") for line in text.splitlines()]


def test_the_documents_of_the_examples_select_no_test(all_files: list[str]) -> None:
    folder = tiers.EXAMPLES + "shot-record/"
    for name in ("README.md", tiers.EXAMPLE_MAKER):
        assert (tiers.REPO / folder / name).is_file()
        assert tiers.select([folder + name])[0] == []
    # A new record: no rule knows its readers.
    files, reason = tiers.select([folder + "2027-01-01_120000_new/session.json"])
    assert files == all_files, reason


def test_each_data_folder_of_the_app_has_its_reader(all_files: list[str]) -> None:
    """Each folder of the app with a data file and no Python module is in ``DATA_FOLDERS``. The
    reader names the folder and each file. A folder that is not in the list selects all tests."""
    data = {
        p
        for p in (tiers.SRC / "flopshot").rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and not any(p.parent.glob("*.py"))
    }
    folders = {p.parent.relative_to(tiers.SRC).as_posix() for p in data}
    assert folders == set(tiers.DATA_FOLDERS)
    for path in data:
        folder = path.parent.relative_to(tiers.SRC).as_posix()
        reader = tiers.SRC / tiers.DATA_FOLDERS[folder]
        text = reader.read_text(encoding="utf-8")
        assert f'"{path.parent.name}"' in text and f'"{path.name}"' in text
        files, reason = tiers.select([path.relative_to(tiers.REPO).as_posix()])
        assert files == tiers.select([reader.relative_to(tiers.REPO).as_posix()])[0]
        assert len(files) < len(all_files), reason
    assert "test_analysis_spin.py" in files
    files, reason = tiers.select([HOST + "src/flopshot/analysis/new_folder/table.json"])
    assert files == all_files, reason


def test_the_helpers_do_not_bring_the_imports_of_conftest() -> None:
    """``helpers.py`` does not import ``conftest`` and the reverse (issue #349). A test file that
    imports a name from ``conftest.py`` loads the simulated controller and the link itself:
    ``dependencies`` does not follow the imports of ``conftest.py``."""
    known = tiers._modules()
    direct = {n: tiers._imports(known[n], n, known) for n in ("helpers", "conftest")}
    assert "conftest" not in direct["helpers"] and "helpers" not in direct["conftest"]
    # No module name as one text constant: it counts as an import of this file.
    sim, link = (f"{tiers.TOP_PACKAGE}.{name}" for name in ("sim.server", "link.client"))
    assert sim not in tiers.dependencies()["test_storage_reader"]
    users = [test for test, deps in tiers.dependencies().items() if "conftest" in deps]
    assert users, "no test file imports conftest: remove this part of the test"
    for test in users:
        used = tiers.dependencies()[test]
        assert {sim, link} <= used, test
        assert "sim_setup" not in (tiers.TESTS / f"{test}.py").read_text(encoding="utf-8")


def test_a_later_push_to_a_pull_request_cancels_only_the_runs_of_that_pull_request() -> None:
    """host.yml: the runs of one pull request share a group and a later run cancels the earlier
    one. Each other run has a group with its run id and is not cancelled (README, "The tiers of
    the tests"). The workflow has no other trigger, and "checks" runs also in a cancelled run."""
    path = tiers.REPO / ".github" / "workflows" / "host.yml"
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert set(workflow[True]) == {"pull_request", "push"}  # "on" is True in YAML 1.1
    assert workflow[True]["push"]["branches"] == ["main"]
    group = workflow["concurrency"]["group"]
    assert "format('pr-{0}', github.event.pull_request.number)" in group
    assert "format('run-{0}', github.run_id)" in group
    assert "github.event_name == 'pull_request' &&" in group
    cancel = workflow["concurrency"]["cancel-in-progress"]
    assert cancel == "${{ github.event_name == 'pull_request' }}"
    checks = workflow["jobs"]["checks"]
    assert checks["if"] == "always()"
    assert set(checks["needs"]) == {"plan", "light", "changed", "kernels"}


def test_each_change_of_the_app_selects_the_scans_of_the_sources() -> None:
    """``test_core_safety`` reads each source file as text (the arm command, the data key).
    ``test_core_set`` reads each source file as text (no source names the core set of frames)."""
    assert set(tiers.SCANS_OF_SRC) == {"test_core_safety.py", "test_core_set.py"}
    for name in tiers.SCANS_OF_SRC:
        assert "SRC.rglob(" in (tiers.TESTS / name).read_text(encoding="utf-8"), name
    for path in ("src/flopshot/analysis/fit.py", "src/flopshot/storage/a_data_file.json"):
        files, _ = tiers.select([HOST + path])
        assert {"test_core_safety.py", "test_core_set.py"} <= set(files), path


@pytest.mark.parametrize(
    "path",
    [
        HOST + "uv.lock",
        HOST + "pyproject.toml",
        HOST + "tests/conftest.py",
        HOST + "tests/tiers.py",
        HOST + "tests/light_tests.txt",
        "software/docs/examples/a_file_that_is_not_known.json",
        ".github/workflows/host.yml",
        ".github/workflows/host-full.yml",
        ".github/actions/render-cache/action.yml",
        HOST + "a_new_file_that_is_not_known.cfg",
        HOST + "src/flopshot/__init__.py",
    ],
)
def test_a_change_that_the_imports_do_not_show_selects_all_tests(
    path: str, all_files: list[str]
) -> None:
    files, reason = tiers.select([path])
    assert files == all_files, reason


def test_the_changelog_selects_only_the_test_that_reads_it() -> None:
    files, _ = tiers.select([HOST + "CHANGELOG.md"])
    assert files == [tiers.CHANGELOG_CHECK]
    assert "CHANGELOG.md" in (tiers.TESTS / tiers.CHANGELOG_CHECK).read_text(encoding="utf-8")


def test_a_changed_test_file_selects_itself() -> None:
    files, _ = tiers.select([HOST + "tests/test_checks.py"])
    assert files == ["test_checks.py", tiers.PATH_CHECK]


def test_each_python_file_of_the_tests_selects_the_check_of_the_paths(all_files: list[str]) -> None:
    """The check of the paths (issue #343) reads each Python file of ``tests``: it must run in the
    pull request that adds a path. The file of this test is ``PATH_CHECK``."""
    assert Path(__file__).name == tiers.PATH_CHECK
    assert callable(test_each_path_out_of_the_app_in_a_test_file_has_an_entry)
    names = [path.name for path in tiers.TESTS.glob("*.py")]
    assert len(names) > len(all_files)
    for name in names:
        files, reason = tiers.select([HOST + "tests/" + name])
        assert tiers.PATH_CHECK in files, (name, reason)
    # Also a file that is new or gone.
    assert tiers.PATH_CHECK in tiers.select([HOST + "tests/test_that_is_gone.py"])[0]


def test_a_module_that_conftest_loads_through_a_test_module_selects_all_tests(
    all_files: list[str],
) -> None:
    """The fixture ``sim_setup`` imports ``test_core_safety``, which imports ``core_rig``."""
    known = tiers._modules()
    assert "core_rig" not in tiers._imports(known["conftest"], "conftest", known)
    assert "core_rig" in tiers._imports(known["test_core_safety"], "test_core_safety", known)
    files, reason = tiers.select([HOST + "tests/core_rig.py"])
    assert files == all_files, reason
    # The modules of the app that these modules import do not count for each test file.
    assert f"{tiers.TOP_PACKAGE}.core.core" not in tiers.dependencies()["test_storage_reader"]


def test_a_changed_test_file_selects_the_test_files_that_import_it() -> None:
    files, _ = tiers.select([HOST + "tests/test_storage_factory.py"])
    users = [
        name
        for name in tiers.all_test_files()
        if name != "test_tiers.py"
        and "from test_storage_factory import" in (tiers.TESTS / name).read_text(encoding="utf-8")
    ]
    assert users, "no test file imports test_storage_factory: select another file for this test"
    assert {"test_storage_factory.py", *users} <= set(files)


def test_a_test_file_that_conftest_imports_selects_all_tests(all_files: list[str]) -> None:
    """A fixture of ``conftest.py`` imports the arm command check of ``test_core_safety``.
    Each test file can use that fixture."""
    assert "from test_core_safety import" in (tiers.TESTS / "conftest.py").read_text(
        encoding="utf-8"
    )
    files, _ = tiers.select([HOST + "tests/test_core_safety.py"])
    assert files == all_files


def test_a_helper_that_no_test_file_imports_selects_all_tests(all_files: list[str]) -> None:
    """``fit_without_fonts.py`` runs only as a subprocess of a test."""
    assert "fit_without_fonts" not in {
        dep for deps in tiers.dependencies().values() for dep in deps
    }
    files, reason = tiers.select([HOST + "tests/fit_without_fonts.py"])
    assert files == all_files, reason


#: A small app for the rule of the nearest package (tiers.py, rule 2a). Each module with its
#: file name; each test file with its dependencies (the result of ``dependencies``).
FAKE_MODULES = {
    "flopshot.a": "__init__.py",
    "flopshot.a.cmd": "cmd.py",
    "flopshot.a.core": "core.py",
    "flopshot.a.b": "__init__.py",
    "flopshot.a.b.used": "used.py",
    "flopshot.a.b.c": "__init__.py",
    "flopshot.a.b.c.tool": "tool.py",
    "flopshot.a.b.c.new": "new.py",
    "flopshot.a.sib": "__init__.py",
    "flopshot.a.sib.part": "part.py",
    "flopshot.top_cmd": "top_cmd.py",
    "flopshot.z": "__init__.py",
    "flopshot.z.lone": "lone.py",
    "flopshot.y": "__init__.py",
    "flopshot.y.y1": "y1.py",
    # A package whose name starts with the name of the package flopshot.a, without the dot.
    "flopshot.ab": "__init__.py",
    "flopshot.ab.thing": "thing.py",
}
FAKE_DEPENDENCIES = {
    "test_ab_thing": frozenset({"flopshot.ab.thing"}),
    "test_a_core": frozenset({"flopshot.a.core"}),
    "test_ab_used": frozenset({"flopshot.a.b.used"}),
    "test_sibling": frozenset({"flopshot.a.sib.part"}),
    "test_y": frozenset({"flopshot.y.y1"}),
    "test_core_safety": frozenset({"flopshot.y.y1"}),
}


@pytest.fixture
def fake_app(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """``select`` with the modules and the test files of ``FAKE_MODULES``. Returns all test
    files."""
    known = {name: tiers.REPO / _src(name) for name in FAKE_MODULES}
    files = sorted(test + ".py" for test in FAKE_DEPENDENCIES)
    monkeypatch.setattr(tiers, "_modules", lambda: dict(known))
    monkeypatch.setattr(tiers, "dependencies", lambda: dict(FAKE_DEPENDENCIES))
    monkeypatch.setattr(tiers, "all_test_files", lambda: list(files))
    return files


def _src(module: str) -> str:
    """The path of a module file of the fake app, as git gives it."""
    path = HOST + "src/" + module.replace(".", "/")
    return path + ("/__init__.py" if FAKE_MODULES[module] == "__init__.py" else ".py")


def test_a_module_that_no_test_imports_selects_the_test_files_of_its_package(
    fake_app: list[str],
) -> None:
    """A new module that only a command runs: the test files of its package, not all files.
    ``test_sibling`` imports ``flopshot.a.sib.part``, a module in a sub-package of
    ``flopshot.a``: it is a test file of ``flopshot.a``."""
    files, reason = tiers.select([_src("flopshot.a.cmd")])
    assert files == ["test_a_core.py", "test_ab_used.py", "test_core_safety.py", "test_sibling.py"]
    assert not reason.startswith("all"), reason
    assert "test_y.py" not in files


def test_a_package_with_a_longer_name_is_not_a_part_of_the_package(fake_app: list[str]) -> None:
    """``flopshot.ab`` is not in ``flopshot.a``: its test file is not a test file of
    ``flopshot.a``. And the reverse: a module of ``flopshot.ab`` gives only its own package."""
    files, reason = tiers.select([_src("flopshot.a.cmd")])
    assert "test_ab_thing.py" not in files, reason
    assert "the test files of flopshot.a" in reason
    files, reason = tiers.select([_src("flopshot.ab")])
    assert files == ["test_ab_thing.py", "test_core_safety.py"]
    assert reason.endswith("the test files of flopshot.ab"), reason


def test_the_nearest_package_with_a_test_file_gives_the_test_files(fake_app: list[str]) -> None:
    """``flopshot.a.b.c`` has no test file; ``flopshot.a.b`` has one: only that one (and the scan
    of the sources), not the test files of ``flopshot.a``."""
    files, reason = tiers.select([_src("flopshot.a.b.c.new")])
    assert files == ["test_ab_used.py", "test_core_safety.py"]
    assert "the test files of flopshot.a.b" in reason and "flopshot.a.b.c:" not in reason


def test_a_changed_package_that_no_test_imports_is_its_own_nearest_package(
    fake_app: list[str],
) -> None:
    """``flopshot.a.b.c/__init__.py``: no test file of ``flopshot.a.b.c``, thus ``flopshot.a.b``.
    The ``__init__.py`` of ``flopshot.a.sib``: its own module ``part`` has a test file."""
    files, _ = tiers.select([_src("flopshot.a.b.c")])
    assert files == ["test_ab_used.py", "test_core_safety.py"]
    files, reason = tiers.select([_src("flopshot.a.sib")])
    assert files == ["test_core_safety.py", "test_sibling.py"]
    assert "the test files of flopshot.a.sib" in reason


@pytest.mark.parametrize("module", ["flopshot.z.lone", "flopshot.top_cmd"])
def test_a_module_with_no_tested_package_below_the_top_selects_all_tests(
    module: str, fake_app: list[str]
) -> None:
    """The top package ``flopshot`` does not count: each test file imports a module in it."""
    files, reason = tiers.select([_src(module)])
    assert files == fake_app
    assert reason == f"all: no test file imports {module} or a package above it below flopshot"


def test_an_imported_module_and_a_module_that_no_test_imports_give_the_union(
    fake_app: list[str],
) -> None:
    files, reason = tiers.select([_src("flopshot.y.y1"), _src("flopshot.a.b.c.tool")])
    assert files == ["test_ab_used.py", "test_core_safety.py", "test_y.py"]
    assert reason == (
        "2 changed modules; no test file imports flopshot.a.b.c.tool: "
        "the test files of flopshot.a.b"
    )


def test_the_reason_names_each_module_and_its_package(fake_app: list[str]) -> None:
    files, reason = tiers.select([_src("flopshot.a.cmd"), _src("flopshot.a.b.c.new")])
    assert set(files) == {"test_a_core.py", "test_ab_used.py", "test_core_safety.py"} | {
        "test_sibling.py"
    }
    assert reason == (
        "2 changed modules; "
        "no test file imports flopshot.a.b.c.new: the test files of flopshot.a.b; "
        "no test file imports flopshot.a.cmd: the test files of flopshot.a"
    )


def test_a_module_that_no_test_imports_in_the_real_app(all_files: list[str]) -> None:
    """The case of the issue #293 (pull request 290): a module of a study that only its command
    runs. The test files of its nearest package, not all test files. The module is the first
    (sorted) module of the app that no test file imports and that has a package with a test file."""
    known = tiers._modules()
    deps = tiers.dependencies()
    imported = {dep for d in deps.values() for dep in d}
    cases = [
        (module, *tiers.package_users(module, known, deps))
        for module in sorted(known)
        if module.startswith(tiers.TOP_PACKAGE + ".") and module not in imported
    ]
    cases = [case for case in cases if case[1] is not None]
    if not cases:
        pytest.skip("each module of the app that no test file imports has no tested package")
    module, package, users = cases[0]
    files, reason = tiers.select([known[module].relative_to(tiers.REPO).as_posix()])
    assert f"no test file imports {module}: the test files of {package}" in reason
    assert users <= set(files)
    assert len(files) < len(all_files)


def test_the_imports_of_a_file(tmp_path: Path) -> None:
    """Absolute and relative imports, an import in a function, and a module name as text."""
    known = {
        name: tmp_path / "x.py"
        for name in (
            "flopshot.a",
            "flopshot.a.b",
            "flopshot.a.c",
            "flopshot.a.d",
            "flopshot.e",
            "flopshot.e.f",
            "flopshot.g",
            "flopshot.h",
            "helper",
        )
    }
    source = tmp_path / "b.py"
    source.write_text(
        "import os\n"
        "import flopshot.g as g\n"
        "import helper\n"
        "from . import c\n"
        "from .d import name\n"
        "from ..e import f\n"
        "from .. import not_a_module\n"
        "def later():\n"
        "    import importlib\n"
        "    return importlib.import_module('flopshot.h')\n",
        encoding="utf-8",
    )
    assert tiers._imports(source, "flopshot.a.b", known) == {
        "flopshot.g",
        "helper",
        "flopshot.a.c",
        "flopshot.a.d",
        "flopshot.e.f",
        "flopshot.h",
    }
    init = tmp_path / "__init__.py"
    init.write_text("from .b import x\nfrom . import c\n", encoding="utf-8")
    assert tiers._imports(init, "flopshot.a", known) == {"flopshot.a.b", "flopshot.a.c"}


def test_a_file_that_does_not_parse_is_an_error(tmp_path: Path) -> None:
    """``select`` then gives all test files: a file without its imports gives too few tests."""
    bad = tmp_path / "bad.py"
    bad.write_text("def (:\n", encoding="utf-8")
    with pytest.raises(SyntaxError):
        tiers._imports(bad, "flopshot.bad", {})


def test_a_changed_helper_of_the_tests_selects_the_files_that_import_it(
    all_files: list[str],
) -> None:
    files, _ = tiers.select([HOST + "tests/ui_rig.py"])
    users = [
        name
        for name in all_files
        if name != "test_tiers.py"
        and "ui_rig" in (Path(tiers.TESTS) / name).read_text(encoding="utf-8")
    ]
    assert users, "no test file uses ui_rig: select another helper for this test"
    assert set(users) <= set(files)
    assert len(files) < len(all_files)


def test_a_changed_module_selects_the_test_files_that_load_it_through_other_modules(
    all_files: list[str],
) -> None:
    """The reader of the storage: its own tests, and the tests of the parts that read records
    through other modules (the analysis). Not all files: the link tests do not load it."""
    files, _ = tiers.select([HOST + "src/flopshot/storage/reader.py"])
    assert "test_storage_reader.py" in files
    assert any(name.startswith("test_analysis_") for name in files)
    assert len(files) < len(all_files)


def test_a_data_file_of_the_tests_selects_the_test_files_of_its_reader() -> None:
    # The core set of frames: the files of tests/data, read by core_set.py.
    files, reason = tiers.select(["software/host/tests/data/core/manifest.json"])
    assert "test_core_set.py" in files and "test_analysis_detect_synth.py" in files
    assert "test_teewatch_watcher.py" in files
    assert "test_link_protocol.py" not in files and not reason.startswith("all")
    module = tiers.select(["software/host/tests/core_set.py"])[0]
    assert sorted({*files, tiers.PATH_CHECK}) == module


def test_a_changed_data_file_of_a_package_counts_as_its_modules(all_files: list[str]) -> None:
    package = tiers.SRC / "flopshot" / "storage"
    files, reason = tiers.select([HOST + "src/flopshot/storage/a_data_file.json"])
    assert package.is_dir()
    assert "test_storage_reader.py" in files, reason
    assert len(files) < len(all_files), reason


def test_a_removed_module_selects_all_tests(all_files: list[str]) -> None:
    """A test file that still imports the module must run: the imports of the new state do not
    show it (tiers.py, rule 3)."""
    path = HOST + "src/flopshot/storage/a_module_that_is_gone.py"
    files, reason = tiers.select([path])
    assert files == all_files
    assert reason == f"all: the module {path} is gone"


def test_a_data_file_in_the_fake_app_selects_the_test_files_of_its_package(
    fake_app: list[str],
) -> None:
    """A data file of ``flopshot.a.b.c``: its modules have no test file, thus the test files of
    ``flopshot.a.b`` (rule 2a). A removed module of the same folder selects all test files."""
    folder = HOST + "src/flopshot/a/b/c/"
    files, reason = tiers.select([folder + "table.json"])
    assert files == ["test_ab_used.py", "test_core_safety.py"]
    assert "the test files of flopshot.a.b" in reason
    files, reason = tiers.select([folder + "gone.py"])
    assert files == fake_app
    assert reason == f"all: the module {folder}gone.py is gone"


def test_each_test_file_can_load_a_module_of_the_app_or_is_named_here() -> None:
    """A test file with no import of the app is never selected by a change of the app. The
    files of this list test only the tools of the tests, or the build of the package (a change of
    ``pyproject.toml`` or ``hatch_build.py`` selects all test files)."""
    without = sorted(
        name
        for name, deps in tiers.dependencies().items()
        if not any(dep.startswith("flopshot") for dep in deps)
    )
    assert without == ["test_build_commit", "test_shared_setup", "test_tiers"]


def test_the_groups_contain_each_file_one_time(all_files: list[str]) -> None:
    groups = tiers.shards(all_files, 4)
    assert len(groups) == 4
    assert sorted(name for group in groups for name in group) == all_files
    assert tiers.shards([], 4) == []
    assert tiers.shards(["test_tiers.py"], 4) == [["test_tiers.py"]]


def test_the_groups_have_approximately_the_same_time(all_files: list[str]) -> None:
    times = tiers.file_times()
    totals = [tiers.group_time(group, times) for group in tiers.shards(all_files, 4)]
    assert max(totals) <= 1.25 * (sum(totals) / len(totals))


def test_the_time_of_a_group(monkeypatch: pytest.MonkeyPatch) -> None:
    """The parallel files share 4 processes, one file stays in one process, and the serial files
    run one after the other."""
    monkeypatch.setattr(tiers, "serial_files", lambda: frozenset({"test_s.py", "test_t.py"}))
    times = {"test_a.py": 8.0, "test_b.py": 4.0, "test_c.py": 60.0, "test_s.py": 5.0}
    assert tiers.PARALLEL_WORKERS == 4
    assert tiers.group_time([], times) == 0.0
    assert tiers.group_time(["test_a.py", "test_b.py"], times) == 8.0  # the longest file
    assert tiers.group_time([f"test_{i}.py" for i in range(8)], times) == 20.0  # 8 x 10 s / 4
    assert tiers.group_time(["test_s.py", "test_t.py", "test_a.py"], times) == 5.0 + 10.0 + 8.0
    # The long parallel file gets its own group; the serial files are not together with it.
    groups = tiers.shards(["test_a.py", "test_b.py", "test_c.py", "test_s.py"], 2, times)
    assert groups == [["test_c.py"], ["test_a.py", "test_b.py", "test_s.py"]]


def test_the_serial_files_are_the_files_that_can_load_qt(all_files: list[str]) -> None:
    """Issue #350: the parallel files run in more than one process, the others in one process."""
    parallel, serial = tiers.by_kind(all_files)
    assert sorted(parallel + serial) == all_files and parallel and serial
    for name in all_files:
        if name == "test_tiers.py":  # it has these texts, and loads no Qt
            assert name in parallel
            continue
        text = (tiers.TESTS / name).read_text(encoding="utf-8")
        if name.startswith("test_ui_") or "import ui_rig" in text or "from ui_rig" in text:
            assert name in serial, name
        # The fixture of conftest.py that loads Qt: conftest.py does not count in serial_files.
        if "qt_garbage_ends_in_the_ui_thread" in text:
            assert name in serial, name
    assert "test_calibration_integration.py" in serial  # Qt only in a part of the tests
    assert {"test_storage_reader.py", "test_synth_sets.py", "test_sim.py"} <= set(parallel)


def test_the_files_with_a_time_limit_are_serial_files(
    monkeypatch: pytest.MonkeyPatch, all_files: list[str]
) -> None:
    """Issue #402: a test that compares the time of a calculation with a limit must not run
    while the worker processes of the parallel run use all the processors."""
    assert set(all_files) >= tiers.TIME_LIMIT_FILES  # no name of a file that is gone
    assert tiers.serial_files() >= tiers.TIME_LIMIT_FILES
    for name in sorted(tiers.TIME_LIMIT_FILES):
        text = (tiers.TESTS / name).read_text(encoding="utf-8")
        assert "time.perf_counter()" in text and ("took" in text or "PERIOD_S" in text), name
    # The two tests that failed on ``main`` in the parallel run.
    ballfind = (tiers.TESTS / "test_checks_ballfind.py").read_text(encoding="utf-8")
    assert "def test_time_with_very_many_blobs_that_fail_the_moment_test" in ballfind
    assert "def test_time_for_one_1280x800_image" in ballfind
    # Without the list, these files are parallel files: no entry is for a file that is a
    # serial file already because it can load Qt.
    with_the_list = tiers.serial_files()
    monkeypatch.setattr(tiers, "TIME_LIMIT_FILES", frozenset())
    because_of_qt = tiers.serial_files.__wrapped__()
    assert with_the_list - because_of_qt == {
        "test_camera_read_ahead.py",
        "test_checks_ballfind.py",
        "test_teewatch_robust.py",
    }
    assert because_of_qt < with_the_list < frozenset(all_files)


def test_a_file_that_does_not_parse_makes_all_files_serial(
    monkeypatch: pytest.MonkeyPatch, all_files: list[str]
) -> None:
    def fault(_path: Path) -> bool:
        raise SyntaxError("not Python")

    monkeypatch.setattr(tiers, "_loads_qt", fault)
    assert tiers.serial_files.__wrapped__() == frozenset(all_files)


def test_the_command_files_prints_one_line_for_each_kind(
    capsys: pytest.CaptureFixture[str], all_files: list[str]
) -> None:
    names: list[str] = []
    for kind in ("parallel", "serial"):
        assert tiers.main(["files", "--kind", kind]) == 0
        (line,) = capsys.readouterr().out.splitlines()
        names += line.split(" ")
    assert sorted(names) == [f"tests/{name}" for name in all_files]


def test_the_lists_name_only_test_files_that_exist(all_files: list[str]) -> None:
    light_files = {nodeid.partition("::")[0].removeprefix("tests/") for nodeid in tiers.light_ids()}
    assert light_files, "the light list is empty"
    assert light_files <= set(all_files)
    assert set(tiers.file_times()) <= set(all_files)


def test_the_node_id_has_the_form_of_the_list() -> None:
    assert tiers.node_id("tests/test_a.py::test_b[c]") == "tests/test_a.py::test_b[c]"
    assert tiers.node_id("tests\\test_a.py::test_b") == "tests/test_a.py::test_b"
    assert tiers.node_id("test_a.py::TestC::test_b") == "tests/test_a.py::TestC::test_b"


def test_the_lists_from_a_run(tmp_path: Path) -> None:
    """Each test below 0.2 s is light. A file gets its 3 fastest tests below 1 s. A skipped
    test is not light. A test of 1 s or more is not light."""
    cases = [
        ("tests.test_a", "test_fast", 0.01, False),
        ("tests.test_a", "test_slow", 3.0, False),
        ("tests.test_a", "test_skipped", 0.0, True),
        ("tests.test_b.TestC", "test_1[x]", 0.3, False),
        ("tests.test_b.TestC", "test_2", 0.4, False),
        ("tests.test_b.TestC", "test_3", 0.5, False),
        ("tests.test_b.TestC", "test_4", 0.6, False),
        ("tests.test_c", "test_only", 2.0, False),
    ]
    body = "".join(
        f'<testcase classname="{c}" name="{n}" time="{t}">{"<skipped/>" if s else ""}</testcase>'
        for c, n, t, s in cases
    )
    junit = tmp_path / "run.xml"
    junit.write_text(f"<testsuites><testsuite>{body}</testsuite></testsuites>", encoding="utf-8")
    light, totals = tiers.make_lists([junit])
    assert light == [
        "tests/test_a.py::test_fast",
        "tests/test_b.py::TestC::test_1[x]",
        "tests/test_b.py::TestC::test_2",
        "tests/test_b.py::TestC::test_3",
    ]
    assert totals == {"test_a.py": 3.0, "test_b.py": 1.8, "test_c.py": 2.0}
    assert json.loads(json.dumps(totals)) == totals


def test_the_setup_time_of_a_shared_fixture_counts_for_each_test(tmp_path: Path) -> None:
    """Issue #351: the first test gets the setup time of the fixture as its own time, each other
    test has it in the property. The time of the file has it one time."""
    junit = tmp_path / "run.xml"
    shared = f'<properties><property name="{tiers.SHARED_SETUP}" value="55.0"/></properties>'
    other = '<properties><property name="another" value="x"/></properties>'
    junit.write_text(
        "<testsuites><testsuite>"
        '<testcase classname="tests.test_a" name="test_first" time="55.1"/>'
        f'<testcase classname="tests.test_a" name="test_second" time="0.1">{shared}</testcase>'
        f'<testcase classname="tests.test_a" name="test_third" time="0.1">{shared}</testcase>'
        f'<testcase classname="tests.test_a" name="test_alone" time="0.1">{other}</testcase>'
        "</testsuite></testsuites>",
        encoding="utf-8",
    )
    light, totals = tiers.make_lists([junit])
    assert light == ["tests/test_a.py::test_alone"]
    assert totals == {"test_a.py": 55.4}


def _junit_file(path: Path, times: dict[str, float]) -> Path:
    cases = "".join(
        f'<testcase classname="tests.{file.removesuffix(".py")}" name="test_1" time="{seconds}"/>'
        for file, seconds in times.items()
    )
    path.write_text(f"<testsuites><testsuite>{cases}</testsuite></testsuites>", encoding="utf-8")
    return path


@pytest.mark.parametrize("only_times", [True, False])
def test_the_command_times_writes_the_files(
    only_times: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    light, times = tmp_path / "light.txt", tmp_path / "times.json"
    monkeypatch.setattr(tiers, "LIGHT_FILE", light)
    monkeypatch.setattr(tiers, "TIMES_FILE", times)
    first = _junit_file(tmp_path / "1.xml", {"test_a.py": 0.1})
    second = _junit_file(tmp_path / "2.xml", {"test_b.py": 12.0})
    arguments = ["times", "--junit", str(first), str(second)]
    if only_times:
        output = tmp_path / "out.json"
        arguments += ["--only-times", "--output", str(output)]
    else:
        output = times
    assert tiers.main(arguments) == 0
    assert json.loads(output.read_text(encoding="utf-8")) == {"test_a.py": 0.1, "test_b.py": 12.0}
    assert light.is_file() is not only_times
    assert times.is_file() is not only_times


def _light_case(name: str, seconds: float, shared: float = 0.0) -> str:
    more = f'<property name="{tiers.SHARED_SETUP}" value="{shared}"/>' if shared else ""
    return (
        f'<testcase classname="tests.test_a" name="{name}" time="{seconds}">'
        f"<properties>{more}</properties></testcase>"
    )


def _junit_of(path: Path, *cases: str) -> Path:
    path.write_text(f"<testsuites><testsuite>{''.join(cases)}</testsuite></testsuites>", "utf-8")
    return path


def test_a_test_that_is_slow_in_a_light_run_is_not_a_light_test(tmp_path: Path) -> None:
    """Review of the pull request 391: in the full run an earlier test left a result (for example
    ``lru_cache``), and the test looks fast. The run of only the light tests shows its time."""
    names = ("test_cached", "test_at_limit", "test_below", "test_shared", "test_not_in_the_run")
    full = _junit_of(tmp_path / "full.xml", *(_light_case(name, 0.001) for name in names))
    first = _junit_of(
        tmp_path / "light-1.xml",
        _light_case("test_cached", 12.5),
        _light_case("test_at_limit", tiers.LIGHT_RUN_MAX_S),
        _light_case("test_below", tiers.LIGHT_RUN_MAX_S - 0.01),
    )
    second = _junit_of(
        tmp_path / "light-2.xml",
        _light_case("test_cached", 0.1),  # the longest time counts
        _light_case("test_shared", 0.6, shared=tiers.LIGHT_RUN_MAX_S - 0.6),
    )
    assert len(tiers.make_lists([full])[0]) == len(names)
    light, totals = tiers.make_lists([full], [first, second])
    assert light == ["tests/test_a.py::test_below", "tests/test_a.py::test_not_in_the_run"]
    assert totals == tiers.make_lists([full])[1]  # the light runs do not change the times


def test_the_command_times_writes_only_the_light_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    light, times = tmp_path / "light.txt", tmp_path / "times.json"
    monkeypatch.setattr(tiers, "LIGHT_FILE", light)
    monkeypatch.setattr(tiers, "TIMES_FILE", times)
    full = _junit_of(tmp_path / "f.xml", _light_case("test_1", 0.1), _light_case("test_2", 0.1))
    slow = _junit_of(tmp_path / "l.xml", _light_case("test_1", tiers.LIGHT_RUN_MAX_S))
    command = ["times", "--junit", str(full), "--only-light"]
    assert tiers.main([*command, "--light-junit", str(slow)]) == 0
    assert tiers.light_ids(light) == {"tests/test_a.py::test_2"}
    assert not times.exists()
    assert capsys.readouterr().out == "1 light tests\n"
    for wrong in (
        [*command, "--only-times"],
        [*command, "--output", str(times)],
        ["times", "--junit", str(full), "--only-times", "--light-junit", str(slow)],
    ):
        with pytest.raises(SystemExit) as info:
            tiers.main(wrong)
        assert info.value.code == 2
    assert not times.exists()


def test_the_light_check_names_the_slow_light_tests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The text of the summary of the job "Light". The exit code is always 0."""
    names = [f"test_{i:02}" for i in range(25)]
    monkeypatch.setattr(tiers, "light_ids", lambda: {f"tests/test_a.py::{n}" for n in names})
    fast = _junit_of(tmp_path / "fast.xml", *(_light_case(n, 0.9) for n in names))
    # A test with the mark "light" in its file is not in the list: the list cannot change it.
    marked = _junit_of(tmp_path / "marked.xml", _light_case("test_with_the_mark", 9.0))
    assert tiers.main(["light-check", "--junit", str(fast), str(marked)]) == 0
    out = capsys.readouterr().out
    assert (
        out.splitlines()[-1]
        == f"Light tests that took {tiers.LIGHT_RUN_MAX_S:.1f} s or more in this run: none."
    )

    slow = _junit_of(
        tmp_path / "slow.xml",
        *(_light_case(n, tiers.LIGHT_RUN_MAX_S + i) for i, n in enumerate(names)),
    )
    assert tiers.main(["light-check", "--junit", str(slow)]) == 0
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if line.startswith("- ")]
    assert (
        f"{tiers.LIGHT_RUN_MAX_S:.1f} s or more in this run: 25." in out and "--light-junit" in out
    )
    assert lines[0] == f"- {tiers.LIGHT_RUN_MAX_S + 24:.1f} s `tests/test_a.py::test_24`"
    assert len(lines) == tiers.LIGHT_RUN_LINES + 1 and lines[-1] == "- and 5 more"

    bad = tmp_path / "bad.xml"
    bad.write_text("<testsuites>", encoding="utf-8")
    assert tiers.main(["light-check", "--junit", str(bad), str(tmp_path / "missing.xml")]) == 0
    out = capsys.readouterr().out
    assert out.count("cannot be read") == 2 and out.isascii()


def test_the_comparison_of_the_times(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tiers, "serial_files", lambda: frozenset())
    old = {f"test_{i}.py": 20.0 for i in range(40)}
    lines = tiers.compare_times(old, old)
    assert lines[0].endswith("not in test_times.json: 0.")
    assert lines[1].endswith("not in the run: 0.")
    assert lines[2].endswith("more than 10 s: 0.")
    assert lines[-1] == "test_times.json must be made again: no."
    # The limits: a factor of 1.5 and 10 s, the two of them.
    new = {**old, "test_0.py": 31.0, "test_1.py": 29.0, "test_2.py": 9.0, "test_new.py": 1.0}
    del new["test_3.py"]
    lines = tiers.compare_times({**old, "test_4.py": 1.0}, {**new, "test_4.py": 9.0})
    assert lines[0].endswith(": 1.") and lines[1].endswith(": 1.")
    assert [line.split()[-1] for line in lines[3:-2]] == ["test_0.py", "test_2.py"]
    # Many new files.
    lines = tiers.compare_times({}, old)
    assert lines[-1] == "test_times.json must be made again: yes (40 test files are new or gone)."
    # Many changed files: 20 lines at most, and groups that are not balanced.
    new = {name: 200.0 if i % 4 == 0 else 1.0 for i, name in enumerate(sorted(old))}
    lines = tiers.compare_times(old, new)
    assert len(lines) == 3 + tiers.CHANGED_LINES + 2
    assert lines[-1].endswith("made again: yes (the groups are not balanced).")


def test_the_command_stale_ends_with_the_result_of_the_times(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    junit = _junit_file(tmp_path / "run.xml", tiers.file_times())
    assert tiers.main(["stale", "--junit", str(junit)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("Light tests in the list: ")
    assert lines[-1] == "test_times.json must be made again: no."


def test_a_test_that_measures_a_time_is_not_a_light_test(tmp_path: Path) -> None:
    source = tmp_path / "test_x.py"
    source.write_text(
        "import time\n"
        "from time import perf_counter\n"
        "def test_limit():\n"
        "    t0 = time.perf_counter()\n"
        "    assert time.perf_counter() - t0 < 1\n"
        "def test_limit_2():\n"
        "    assert perf_counter() > 0\n"
        "def test_timeout():\n"
        "    end = time.monotonic() + 5\n"
        "class TestC:\n"
        "    def test_cpu(self):\n"
        "        time.process_time()\n",
        encoding="utf-8",
    )
    assert tiers.timed_tests(source) == {"test_limit", "test_limit_2", "test_cpu"}
    light = tiers.light_ids()
    for name in tiers.all_test_files():
        timed = tiers.timed_tests(tiers.TESTS / name)
        used = {
            nodeid
            for nodeid in light
            if nodeid.startswith(f"tests/{name}::")
            and nodeid.rpartition("::")[2].partition("[")[0] in timed
        }
        assert not used, name


@pytest.mark.parametrize(
    ("arguments", "count", "groups"),
    [
        (["software/docs/vision-design.md"], 0, 0),
        ([HOST + "tests/test_tiers.py"], 1, 1),
        ([HOST + "uv.lock"], None, 4),
        (["--base", ""], None, 4),
        (["--all"], None, 4),
    ],
)
def test_the_outputs_for_the_workflow(
    arguments: list[str],
    count: int | None,
    groups: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    all_files: list[str],
) -> None:
    """No changed test gives the count 0 and an empty matrix (the workflow then has no job
    "changed"). No base commit gives all test files."""
    output, summary = tmp_path / "output", tmp_path / "summary"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert tiers.main(["select", "--shards", "4", "--github", *arguments]) == 0
    values = dict(line.split("=", 1) for line in output.read_text(encoding="utf-8").splitlines())
    matrix = json.loads(values["matrix"])
    assert int(values["count"]) == (len(all_files) if count is None else count)
    assert len(matrix) == groups
    for entry in matrix:
        assert set(entry) == {"name", "files", "serial"} and (entry["files"] or entry["serial"])
        for kind, names in zip(("files", "serial"), tiers.by_kind(all_files), strict=True):
            assert {name.removeprefix("tests/") for name in entry[kind].split()} <= set(names)
    named = [name for entry in matrix for name in f"{entry['files']} {entry['serial']}".split()]
    assert len(named) == int(values["count"])
    assert all(name.startswith("tests/test_") and " " not in name for name in named)
    assert summary.read_text(encoding="utf-8").startswith("Selected: ")
