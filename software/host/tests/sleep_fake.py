"""The simulated system call of the request against the sleep of the computer (issue #428).

It is a module of its own, not a part of ``conftest.py``: a test file that uses the fixture
``sim_setup`` must not import a name from ``conftest.py`` (``test_tiers.py``,
``test_the_helpers_do_not_bring_the_imports_of_conftest``).
"""

from __future__ import annotations

import threading


class SimulatedSleepSystem:
    """The simulated system call of the request against the sleep of the computer (issue #428).
    ``calls`` has the name and the thread of each call."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    def set_request(self) -> int:
        self.calls.append(("set", threading.get_ident()))
        return 1

    def clear_request(self) -> int:
        self.calls.append(("clear", threading.get_ident()))
        return 1
