"""The inputs of the device status for OpenGolfSim, from the events of the core (issue #425,
docs/opengolfsim-output.md, section 10).

``DeviceTracker`` reads the events that the core emits and applies the rule
``flopshot.output.device_status.device_status``. It only reads: it has no effect on the arm,
the gate or the shot. It is not thread-safe: only the core thread uses it.

The inputs:

- ``LinkStatus.ready``: the link to the controller. The ``ArmState`` stays "armed" after a lost
  link until the end of the arm time, thus the link is an input of its own.
- ``FaultRaised``, ``FaultCleared``: the fault window.
- ``ArmState``: ``state``, ``armed`` and ``unconfirmed``.
- ``TeeEvent``: ``enabled``, ``gate`` and ``gate_known``. A gate that the core does not know is
  "unknown": it counts as closed. This is the case when ``ball present`` got no answer, and after
  a lost link until a new gate value comes from the controller.

The start of an arm with the tee watcher: the ``ArmState`` "armed" comes before the first
``TeeEvent`` with the gate of this arm. Until then the last ``TeeEvent`` has the gate None, but
the firmware holds the gate closed (R12: only ``ball present`` opens it). The tracker takes the
gate as "closed" for this time. Without this, OpenGolfSim gets a short "ready" at each arm.
When the controller told a gate in this arm and the gate is None later, the gate is off.
"""

from __future__ import annotations

from dataclasses import replace

from flopshot.core import outputs as out
from flopshot.output.device_status import device_status
from flopshot.output.sendstate import DeviceDecision, DeviceInputs

__all__ = ["DeviceTracker"]


class DeviceTracker:
    """Keeps the ``DeviceInputs`` of one session and gives each new decision one time."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        """The state before the first event of a session (also: the output is off)."""
        #: ``gate`` is here the last value of ``TeeEvent.gate``; ``inputs`` has the used value.
        self._raw = DeviceInputs()
        self._gate_seen = False  # a TeeEvent gave a gate ("open", "closed") in this arm
        self._decision = device_status(self.inputs)

    @property
    def inputs(self) -> DeviceInputs:
        """The inputs of the rule now."""
        raw = self._raw
        gate_not_told = raw.gate is None and not self._gate_seen
        if raw.arm_state == "armed" and raw.tee_enabled and gate_not_told:
            return replace(raw, gate="closed")
        return raw

    @property
    def decision(self) -> DeviceDecision:
        """The decision of now."""
        return self._decision

    def update(self, event: object) -> DeviceDecision | None:
        """Take one event of the core. Gives the new decision when the status or the reason
        changed, else None (also for an event of another type)."""
        if isinstance(event, out.LinkStatus):
            self._raw = replace(self._raw, controller_ready=event.ready)
        elif isinstance(event, out.ArmState):
            self._raw = replace(
                self._raw,
                arm_state=event.state,
                armed=event.armed,
                unconfirmed=event.unconfirmed,
            )
            if not event.armed:
                # The gate closes at the end of the arm: an old value is not for the next arm.
                self._raw = replace(self._raw, gate=None)
                self._gate_seen = False
        elif isinstance(event, out.FaultRaised):
            self._raw = replace(self._raw, fault=True)
        elif isinstance(event, out.FaultCleared):
            self._raw = replace(self._raw, fault=False)
        elif isinstance(event, out.TeeEvent):
            gate: str | None = event.gate
            if gate is not None and not event.gate_known:
                gate = "unknown"
            self._raw = replace(self._raw, tee_enabled=event.enabled, gate=gate)
            if event.gate is not None and self._raw.armed:
                self._gate_seen = True
        else:
            return None
        return self._changed()

    def set_output(self, on: bool, persistent: bool) -> DeviceDecision | None:
        """The state of the output: ``on`` (on and not closed) and ``persistent`` (the output
        keeps its connection). Gives the new decision as ``update``."""
        self._raw = replace(self._raw, output_on=on, persistent=persistent)
        return self._changed()

    def _changed(self) -> DeviceDecision | None:
        old, new = self._decision, device_status(self.inputs)
        self._decision = new
        return None if (new.status, new.reason) == (old.status, old.reason) else new
