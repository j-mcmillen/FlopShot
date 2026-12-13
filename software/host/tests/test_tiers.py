"""Tests of the tiers of the tests (``tests/tiers.py``; README, "The tiers of the tests")."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import tiers

HOST = "software/host/"


@pytest.fixture(scope="module")
def all_files() -> list[str]:
    return tiers.all_test_files()


def test_a_document_or_the_firmware_selects_no_test() -> None:
    files, _ = tiers.select(
        ["software/docs/vision-design.md", "software/firmware/main/main.c", "README.md"]
    )
    assert files == []


@pytest.mark.parametrize(
    "path",
    [
        HOST + "uv.lock",
        HOST + "pyproject.toml",
        HOST + "tests/conftest.py",
        HOST + "tests/tiers.py",
        HOST + "tests/light_tests.txt",
        "software/docs/examples/shot-record/2026-12-20_143005_example/session.json",
        ".github/workflows/host.yml",
        HOST + "a_new_file_that_is_not_known.cfg",
        HOST + "src/flopshot/__init__.py",
    ],
)
def test_a_change_that_the_imports_do_not_show_selects_all_tests(
    path: str, all_files: list[str]
) -> None:
    files, reason = tiers.select([path])
    assert files == all_files, reason


def test_a_changed_test_file_selects_itself() -> None:
    files, _ = tiers.select([HOST + "tests/test_tiers.py"])
    assert files == ["test_tiers.py"]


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


def test_a_changed_data_file_of_a_package_counts_as_its_modules() -> None:
    package = tiers.SRC / "flopshot" / "storage"
    files, reason = tiers.select([HOST + "src/flopshot/storage/a_data_file.json"])
    assert package.is_dir()
    assert "test_storage_reader.py" in files, reason


def test_a_removed_module_counts_as_its_package() -> None:
    files, reason = tiers.select([HOST + "src/flopshot/storage/a_module_that_is_gone.py"])
    assert files, reason
    assert any(name.startswith("test_storage_") for name in files)


def test_each_test_file_can_load_a_module_of_the_app_or_is_named_here() -> None:
    """A test file with no import of the app is never selected by a change of the app. The
    files of this list test only the tools of the tests."""
    without = sorted(
        name
        for name, deps in tiers.dependencies().items()
        if not any(dep.startswith("flopshot") for dep in deps)
    )
    assert without == ["test_tiers"]


def test_the_groups_contain_each_file_one_time(all_files: list[str]) -> None:
    groups = tiers.shards(all_files, 4)
    assert len(groups) == 4
    assert sorted(name for group in groups for name in group) == all_files
    assert tiers.shards([], 4) == []
    assert tiers.shards(["test_tiers.py"], 4) == [["test_tiers.py"]]


def test_the_groups_have_approximately_the_same_time(all_files: list[str]) -> None:
    times = tiers.file_times()
    totals = [sum(times.get(name, 0.0) for name in group) for group in tiers.shards(all_files, 4)]
    assert max(totals) <= 1.25 * (sum(totals) / len(totals))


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
    light, totals = tiers.make_lists(junit)
    assert light == [
        "tests/test_a.py::test_fast",
        "tests/test_b.py::TestC::test_1[x]",
        "tests/test_b.py::TestC::test_2",
        "tests/test_b.py::TestC::test_3",
    ]
    assert totals == {"test_a.py": 3.0, "test_b.py": 1.8, "test_c.py": 2.0}
    assert json.loads(json.dumps(totals)) == totals
