"""What a change of the rotation of a camera makes necessary again (issue #613). No Qt.

The tee zones and the camera calibration are for one rotation. The core keeps them after a change,
but it does not use them (``core/tee.py`` ``_zone_problem``, ``core/calibration.py``). When the
camera turns back, it uses them again. ``rotation_effects`` tells this before the click, from the
last events. It tells only what is true for this session: nothing about a zone or a calibration
that does not exist.
"""

from __future__ import annotations

from typing import Any

#: Without a session the app does not know which zones and calibrations it will use.
GENERAL_TEXT = (
    "The tee zones and the camera calibration are for one rotation. After a change, set the tee "
    "zones (step 5) and do the camera calibration (step 4) again."
)
#: ``when``: "C", or "After Apply, c" for a change that is not applied (``rotations_differ``).
ROTATIONS_DIFFER_TEXT = (
    "{when}amera A turns its frames by {a} degrees and camera B by {b} degrees. Both cameras of "
    "the enclosure are usually mounted the same way: check the rotation of each camera."
)
EXAMINES_TEXT = "The app then examines the camera calibration again."


def rotations_differ(a: int, b: int, pending: bool) -> str:
    """The warning for two cameras with different selected rotations, or ``""``."""
    when = "After Apply, c" if pending else "C"
    return "" if a == b else ROTATIONS_DIFFER_TEXT.format(when=when, a=a, b=b)


def rotation_effects(
    camera: str, now: int, new: int, tee: Any | None, calibration: Any | None
) -> tuple[str, ...]:
    """The sentences for a change of ``camera`` from ``now`` to ``new`` degrees. ``tee``: the last
    ``TeeEvent``. ``calibration``: the last ``CalibrationStatusEvent``."""
    if now == new:
        return ()
    found = (_zone(camera, now, new, tee), _calibration(now, calibration))
    return tuple(text for text in found if text)


def _zone(camera: str, now: int, new: int, tee: Any | None) -> str:
    used = getattr(tee, "config", None)
    saved = getattr(tee, "saved_config", None) or used
    if saved is None or camera not in saved.zones:
        return ""
    name = f"The tee zone of camera {camera.upper()}"
    # A zone without a saved rotation is a zone of the rotation of now (``on_camera_rotation``).
    if saved.rotations.get(camera, now) == new:
        return f"{name} was set with {new} degrees: the app can use it again."
    if used is not None and camera in used.zones:
        return f"{name} is for {now} degrees: the app then does not use it. Set it again (step 5)."
    return f"{name} stays out of use. Set it again (step 5)."


def _calibration(now: int, calibration: Any | None) -> str:
    if not getattr(calibration, "camera_calibration_id", None):
        return ""
    if getattr(calibration, "camera_problem", ""):
        return EXAMINES_TEXT
    text = f"The camera calibration is for {now} degrees: the app then does not use it"
    if getattr(calibration, "session_calibration_id", None):
        return f"{text}, and not the session calibration. Do step 4 and then step 7 again."
    return f"{text}. Do step 4 again."
