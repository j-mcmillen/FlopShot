"""Firmware update of the controller from the capture app (issue #195). No Qt.

- ``image``: the check of a firmware file (``inspect_image``), pure Python.
- ``update``: the update sequence (``read_controller``, ``update_firmware``).
- ``flasher``: the interface of the program that writes the file; ``esptool_flasher``: the
  real one (esptool in a separate process).
- ``cli``: the command ``flopshot-firmware-update``.

esptool is not imported here: the package operates without it, and the update then refuses
with a plain text.
"""

from flopshot.firmware.flasher import Flasher, FlashError, FlashFailure, FlashReport
from flopshot.firmware.image import FirmwareImage, ImageError, Refusal, inspect_image
from flopshot.firmware.update import (
    ControllerInfo,
    Outcome,
    PortIdentity,
    Progress,
    Stage,
    UpdateResult,
    UpdateTiming,
    lookup_port_identity,
    read_controller,
    update_firmware,
)

__all__ = [
    "ControllerInfo",
    "FirmwareImage",
    "FlashError",
    "FlashFailure",
    "FlashReport",
    "Flasher",
    "ImageError",
    "Outcome",
    "PortIdentity",
    "Progress",
    "Refusal",
    "Stage",
    "UpdateResult",
    "UpdateTiming",
    "inspect_image",
    "lookup_port_identity",
    "read_controller",
    "update_firmware",
]
