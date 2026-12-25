"""The rule of the device status for OpenGolfSim (docs/opengolfsim-output.md, section 10)."""

from __future__ import annotations

import itertools
from dataclasses import replace

import pytest

from flopshot.output.device_status import device_status
from flopshot.output.sendstate import DeviceDecision, DeviceInputs

#: Armed, confirmed, the link ready, no tee watcher.
ARMED = DeviceInputs(output_on=True, controller_ready=True, arm_state="armed", armed=True)


@pytest.mark.parametrize(
    ("changes", "status", "reason", "row"),
    [
        ({"output_on": False}, None, "output off", 1),
        ({"persistent": False}, None, "no device status in per-shot mode", 1),
        ({"controller_ready": False}, "busy", "controller link not ready", 3),
        ({"fault": True}, "busy", "fault", 4),
        ({"arm_state": "fault"}, "busy", "fault", 4),
        ({"arm_state": "idle", "armed": False}, "busy", "not armed", 5),
        ({"arm_state": "stopped"}, "busy", "stop not confirmed", 5),
        ({"arm_state": "stopped", "armed": False}, "busy", "stop not confirmed", 5),
        ({"arm_state": "bench"}, "busy", "strobe armed for the bench test", 6),
        ({"unconfirmed": True}, "busy", "the arm is not confirmed", 7),
        ({"tee_enabled": True, "gate": "closed"}, "busy", "ball gate closed", 8),
        ({"tee_enabled": True, "gate": "unknown"}, "busy", "ball gate not known", 8),
        ({"tee_enabled": True, "gate": "open"}, "ready", "armed, ball gate open", 9),
        ({"tee_enabled": True, "gate": None}, "ready", "armed", 10),
        ({"tee_enabled": False, "gate": None}, "ready", "armed", 10),
        # The tee watcher is off: an old "closed" does not hold the status.
        ({"tee_enabled": False, "gate": "closed"}, "ready", "armed", 10),
    ],
)
def test_each_row(changes: dict, status: str | None, reason: str, row: int) -> None:
    assert device_status(replace(ARMED, **changes)) == DeviceDecision(status, reason, row)


#: One change for each row that gives no "ready", in the order of the table.
ROW_CHANGES = [
    (1, {"output_on": False}),
    (3, {"controller_ready": False}),
    (4, {"fault": True}),
    (5, {"armed": False}),
    (6, {"arm_state": "bench"}),
    (7, {"unconfirmed": True}),
    (8, {"tee_enabled": True, "gate": "closed"}),
]


def test_the_first_row_that_applies_wins() -> None:
    for n in range(1, len(ROW_CHANGES) + 1):
        for some in itertools.combinations(ROW_CHANGES, n):
            inputs = ARMED
            for _row, change in some:
                inputs = replace(inputs, **change)
            assert device_status(inputs).row == some[0][0], some


def test_ready_only_when_all_is_known() -> None:
    """All combinations: "ready" only with the output on, the link ready, no fault, a normal
    confirmed arm, and a gate that the tee watcher does not hold closed."""
    for on, link, fault, armed, unconfirmed, tee in itertools.product((False, True), repeat=6):
        for state in ("idle", "armed", "bench", "stopped", "fault", "a new state"):
            for gate in (None, "open", "closed", "unknown"):
                i = DeviceInputs(on, True, link, state, armed, unconfirmed, fault, tee, gate)
                ready = on and link and not fault and armed and state == "armed"
                ready = ready and not unconfirmed and not (tee and gate in ("closed", "unknown"))
                assert (device_status(i).status == "ready") is ready, i


def test_the_first_status_is_busy() -> None:
    assert device_status(DeviceInputs(output_on=True)).status == "busy"
    assert device_status(DeviceInputs()).status is None  # the output is off
