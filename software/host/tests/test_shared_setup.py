"""Tests of ``shared_setup.py``: the setup time of the shared fixtures (issue #351)."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest
import shared_setup
import tiers

#: A small test module. Each ``sleep`` is the setup time of a fixture. The fixture ``far`` uses
#: ``near``; ``by_name`` asks for ``near`` at run time.
SOURCE = """
import time

import pytest


@pytest.fixture(scope="session")
def near():
    time.sleep(0.3)


@pytest.fixture(scope="module")
def far(near):
    time.sleep(0.6)


@pytest.fixture(scope="module", params=[0.1, 0.4])
def each(request):
    time.sleep(request.param)


@pytest.fixture
def own():
    time.sleep(0.2)


@pytest.fixture
def through(far):
    pass


def test_makes_all(far):
    pass


def test_uses_all(far):
    pass


def test_uses_near(near):
    pass


def test_uses_all_through_another(through):
    pass


def test_uses_nothing(own):
    pass


@pytest.mark.parametrize("n", [1, 2])
def test_each(each, n):
    pass


class TestOfAClass:
    def test_in_a_class(self, near):
        pass
"""


@pytest.mark.parametrize("workers", [0, 1])
def test_each_test_has_the_setup_time_of_its_shared_fixtures(tmp_path: Path, workers: int) -> None:
    """A run of a small test module with the hooks. ``workers`` 1: in a worker process of
    ``pytest-xdist``, if it is installed (else the same run as 0)."""
    (tmp_path / "test_small.py").write_text(SOURCE, encoding="utf-8")
    command = [sys.executable, "-m", "pytest", "-q", "-p", "shared_setup", "--junitxml=run.xml"]
    if workers and importlib.util.find_spec("xdist") is not None:
        command += ["-n", str(workers)]
    done = subprocess.run(
        [*command, "--rootdir", str(tmp_path), "test_small.py"],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(tiers.TESTS)},
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    cases = {c.nodeid.rpartition("::")[2]: c for c in tiers._junit(tmp_path / "run.xml")}
    assert len(cases) == 10
    # The first test made the fixtures: the time is its own time.
    assert cases["test_makes_all"].shared == 0.0 and cases["test_makes_all"].seconds >= 0.9
    # The sleep is a lower limit. The setup of "near" is not counted a second time in "far".
    for name, least in (
        ("test_uses_all", 0.9),
        ("test_uses_all_through_another", 0.9),
        ("test_uses_near", 0.3),
        ("test_in_a_class", 0.3),
    ):
        assert cases[name].shared >= least, name
    assert cases["test_uses_near"].shared < cases["test_uses_all"].shared
    both = cases["test_uses_all"].shared
    assert both == cases["test_uses_all_through_another"].shared
    assert both <= cases["test_makes_all"].seconds + 0.01
    assert cases["test_uses_nothing"].shared == 0.0
    # A fixture with parameters: the setup time of the parameter of the test.
    assert cases["test_each[0.1-1]"].shared == cases["test_each[0.4-1]"].shared == 0.0
    assert cases["test_each[0.1-2]"].shared >= 0.1
    assert cases["test_each[0.4-2]"].shared >= 0.4


def test_the_hooks_are_active_in_the_tests(request: pytest.FixtureRequest) -> None:
    """``conftest.py`` imports the hooks."""
    for name in ("pytest_fixture_setup", "pytest_runtest_setup"):
        hook = getattr(shared_setup, name)
        plugins = request.config.pluginmanager.get_plugins()
        assert any(getattr(plugin, name, None) is hook for plugin in plugins), name
