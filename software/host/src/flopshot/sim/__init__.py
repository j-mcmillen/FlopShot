"""Simulated controller (issue #25).

THE SIMULATOR IS NOT THE FIRMWARE. It follows software/docs/controller-link.md (protocol
version 5; older versions with ``proto``) as written. It does not prove that the firmware
behaves the same.
A test that passes against the simulator must be done again with the controller board.

This package must not import Qt.
"""

from flopshot.sim.controller import SimController
from flopshot.sim.output import SimFaults, SimOutput
from flopshot.sim.server import DEFAULT_PORT, ReplayServer, SimServer

__all__ = ["DEFAULT_PORT", "ReplayServer", "SimController", "SimFaults", "SimOutput", "SimServer"]
