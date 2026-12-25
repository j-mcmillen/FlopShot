"""The rule of the device status for OpenGolfSim: "ready" or "busy" (issue #425,
docs/opengolfsim-output.md, section 10).

A pure function: no Qt, no socket, no thread, no import of ``flopshot.core``. The core keeps
the inputs (``flopshot.core.ogs_device.DeviceTracker``), and the bridge gives the result to
the output.

"ready" tells OpenGolfSim that a shot can start now. The rule gives "ready" only when the
core knows this. Each doubt gives "busy".
"""

from __future__ import annotations

from flopshot.output.opengolfsim import DEVICE_BUSY, DEVICE_READY
from flopshot.output.sendstate import DeviceDecision, DeviceInputs

__all__ = [
    "REASON_BENCH",
    "REASON_FAULT",
    "REASON_GATE_CLOSED",
    "REASON_GATE_OPEN",
    "REASON_GATE_UNKNOWN",
    "REASON_LINK",
    "REASON_NOT_ARMED",
    "REASON_NO_GATE",
    "REASON_OUTPUT_OFF",
    "REASON_PER_SHOT",
    "REASON_STOPPED",
    "REASON_UNCONFIRMED",
    "device_status",
]

#: The reasons in words (the user sees them in a tooltip).
REASON_OUTPUT_OFF = "output off"
REASON_PER_SHOT = "no device status in per-shot mode"
REASON_LINK = "controller link not ready"
REASON_FAULT = "fault"
REASON_NOT_ARMED = "not armed"
#: Row 5 with the arm state "stopped": the strobe is possibly armed, thus not "not armed".
REASON_STOPPED = "stop not confirmed"
REASON_BENCH = "strobe armed for the bench test"
REASON_UNCONFIRMED = "the arm is not confirmed"
REASON_GATE_CLOSED = "ball gate closed"
#: Row 8 when the core does not know the state of the gate: it counts as closed.
REASON_GATE_UNKNOWN = "ball gate not known"
REASON_GATE_OPEN = "armed, ball gate open"
REASON_NO_GATE = "armed"


def device_status(inputs: DeviceInputs) -> DeviceDecision:
    """The device status from the inputs. The first row of the table that applies gives it.

    Row 2 of the table (no connection to OpenGolfSim) is not here: the output worker sends
    the status of now first after each connect."""
    i = inputs
    if not i.output_on:
        return DeviceDecision(None, REASON_OUTPUT_OFF, 1)
    if not i.persistent:
        return DeviceDecision(None, REASON_PER_SHOT, 1)
    if not i.controller_ready:
        return DeviceDecision(DEVICE_BUSY, REASON_LINK, 3)
    if i.fault or i.arm_state == "fault":
        return DeviceDecision(DEVICE_BUSY, REASON_FAULT, 4)
    if i.arm_state == "stopped":
        return DeviceDecision(DEVICE_BUSY, REASON_STOPPED, 5)
    if not i.armed or i.arm_state not in ("armed", "bench"):
        return DeviceDecision(DEVICE_BUSY, REASON_NOT_ARMED, 5)
    if i.arm_state == "bench":
        return DeviceDecision(DEVICE_BUSY, REASON_BENCH, 6)
    if i.unconfirmed:
        return DeviceDecision(DEVICE_BUSY, REASON_UNCONFIRMED, 7)
    if i.tee_enabled and i.gate == "closed":
        return DeviceDecision(DEVICE_BUSY, REASON_GATE_CLOSED, 8)
    if i.tee_enabled and i.gate == "unknown":
        return DeviceDecision(DEVICE_BUSY, REASON_GATE_UNKNOWN, 8)
    if i.gate == "open":
        return DeviceDecision(DEVICE_READY, REASON_GATE_OPEN, 9)
    return DeviceDecision(DEVICE_READY, REASON_NO_GATE, 10)
