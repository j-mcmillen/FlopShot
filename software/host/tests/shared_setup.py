"""The setup time of the shared fixtures, for the rule of the light tests (issue #351).

A fixture with a scope wider than one test (module, session) runs one time, and only the first test
that uses it gets the time in the JUnit file. Each other test then looks fast, but it is not fast
when it runs without the first test: the tier "Light" must make the fixture too. The hooks of this
module measure the setup of each such fixture. They give the property ``tiers.SHARED_SETUP`` to
each test: the sum of the setup times of the shared fixtures that the test uses and that an EARLIER
test made. The own time of the test plus this value is the time that the test takes alone.
``tiers.make_lists`` reads the property.

``conftest.py`` imports the hooks. With ``pytest-xdist`` each worker process measures its own
fixtures, and the property goes to the JUnit file with the report of the test.

Limits. A fixture that a test asks for with ``request.getfixturevalue`` counts only in the test that
makes it. The setup time of a value that is not a fixture (for example a ``functools.cache`` of the
test module) does not count here: a run of only the light tests finds such a test
(``tiers.py light-check`` and ``tiers.py times --light-junit``).
"""

from __future__ import annotations

import time
from collections.abc import Generator
from typing import Any

import pytest
import tiers

#: A shorter sum is not written: it cannot change the light list, and most tests have none.
SMALLEST_S = 0.001

#: The setup time of each shared fixture: (node id of its module or session, name) -> seconds. A
#: fixture with parameters has the time of its newest setup, which is the one of the next tests.
_setup_s: dict[tuple[str, str], float] = {}
#: The shared fixtures that the current test made.
_made: set[tuple[str, str]] = set()
#: For each fixture whose setup runs now: the time of the shared fixtures that it made itself.
_inner_s: list[float] = []


@pytest.hookimpl(wrapper=True)
def pytest_fixture_setup(
    fixturedef: pytest.FixtureDef[Any], request: pytest.FixtureRequest
) -> Generator[None, object, object]:
    if fixturedef.scope == "function":
        return (yield)
    key = (request.node.nodeid, fixturedef.argname)
    _inner_s.append(0.0)
    start = time.perf_counter()
    try:
        return (yield)
    finally:
        total = time.perf_counter() - start
        _setup_s[key] = total - _inner_s.pop()
        _made.add(key)
        if _inner_s:
            _inner_s[-1] += total


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item: pytest.Item) -> Generator[None, object, object]:
    _made.clear()
    try:
        return (yield)
    finally:
        shared = shared_setup_s(item)
        if shared >= SMALLEST_S:
            item.user_properties.append((tiers.SHARED_SETUP, f"{shared:.3f}"))


def shared_setup_s(item: pytest.Item) -> float:
    """The setup time of the shared fixtures that the test uses (also through another fixture)
    and that an earlier test made."""
    keys = {
        (node.nodeid, name)
        for node in item.listchain()[:-1]
        for name in getattr(item, "fixturenames", ())
    }
    return sum(_setup_s.get(key, 0.0) for key in keys - _made)
