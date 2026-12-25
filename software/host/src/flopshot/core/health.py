"""The health of the controller in its ``hello`` record (issue #429, protocol 7, controller link
section 12): the texts for the user. Pure functions.

``failed`` names the parts whose driver, timer, task or memory did not start in the firmware. It
does not tell that a part on a cable is good: the start does not examine the radar, the
microphone or the cameras. Thus no text tells the user to examine the cable of a part.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from flopshot.link.protocol import Hello, record_from_dict

#: What does not operate when a part did not start (the names: ``CONTROLLER_PARTS``).
PART_TEXTS = {
    "adc": "The controller cannot measure the bank voltage and refuses to arm.",
    "strobe": "The strobe does not operate and the controller refuses to arm.",
    # The firmware cannot send this name: without the driver it sends no record. The entry is
    # here because the list of the names is complete (the simulator can send it).
    "link": "The driver of the USB port of the controller did not start.",
    "camera": "The camera triggers or the shutter signals do not operate.",
    "mic": "The microphone does not start a shot.",
    "radar": "Shots have no radar data, the radar does not start a shot, and the data of a "
    "missed shot can also be absent.",
    "sequencer": "The controller cannot make shots.",
    "dump": "The controller cannot send the data of a missed shot.",
}
FAILED_ACTION = (
    "Disconnect the controller from its power and connect it again. If the failure comes again, "
    "load the firmware again. If it stays, the controller board is possibly damaged."
)
_FIRMWARE_ERROR = (
    "This is an error of the firmware. If it occurs again, write an issue on GitHub with the "
    "firmware version."
)
#: The reset reasons that are a problem, in words with the action of the user.
RESET_TEXTS = {
    "brownout": "its supply voltage was too low (brownout). Examine the USB cable, and connect "
    "it directly to the computer or to a hub with its own power supply.",
    "panic": f"its firmware stopped (panic). {_FIRMWARE_ERROR}",
    "int_wdt": f"its firmware did not answer (interrupt watchdog). {_FIRMWARE_ERROR}",
    "task_wdt": f"its firmware did not answer (task watchdog). {_FIRMWARE_ERROR}",
    "wdt": f"its firmware did not answer (watchdog). {_FIRMWARE_ERROR}",
}


def failed_text(failed: Sequence[str] | None) -> str | None:
    """The error message for the parts that did not start. None: no failure, or not known."""
    if not failed:
        return None
    effects = [PART_TEXTS[name] for name in failed if name in PART_TEXTS]
    return " ".join(
        [f"The controller reports a start failure: {', '.join(failed)}.", *effects, FAILED_ACTION]
    )


def reset_text(reset: str | None) -> str | None:
    """The warning for the reason of the last reset. None: a usual reason, or not known."""
    problem = RESET_TEXTS.get(reset or "")
    return (
        None
        if problem is None
        else f"The last restart of the controller occurred because {problem}"
    )


def summary(raw: Mapping[str, Any]) -> str:
    """One line for the firmware tab from the ``hello`` record of ``LinkStatus``, or "" if the
    health is not known (protocol 6 or less)."""
    hello = record_from_dict({**raw, "t": "hello"})
    if not isinstance(hello, Hello):
        return ""
    parts = []
    if hello.failed is not None:
        names = ", ".join(hello.failed)
        parts.append(f"START FAILURE: {names}." if names else "All parts started.")
    if hello.reset is not None:
        parts.append(f"Last reset: {hello.reset.replace('_', ' ')}.")
    return " ".join(parts)
