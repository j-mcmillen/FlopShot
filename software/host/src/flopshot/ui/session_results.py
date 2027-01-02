"""The words of a result of the session calibration (issue #655). No Qt.

The fixture solver gives a status and a list of codes (``docs/calibration-fixture-spec.md``,
sections 14.3 and 14.4). ``CODES`` has for each code what it means and what to do. A code or a
status that is not in this file shows as it is, and the page tells not to trust the result: never as
a good result. The same applies to a good result that does not apply any more (``result_problem``):
the unit moved, or the camera calibration has a problem.
"""

from __future__ import annotations

import math
from typing import Any

from flopshot.ui import style

#: The limits of the solver (``fixture_solver.FIXTURE_DISTANCE_*``; a test compares them: an import
#: of the solver is slow).
FIXTURE_DISTANCE_MIN_M, FIXTURE_DISTANCE_MAX_M = 0.50, 0.78
PERMITTED_RANGE = f"{FIXTURE_DISTANCE_MIN_M:.2f} m to {FIXTURE_DISTANCE_MAX_M:.2f} m"
#: The range that the texts recommend: the ball images are large and bright there.
BEST_RANGE = "0.60 m to 0.70 m"
#: The distance for the page (step 1). The design place of the ball on enclosure version 2 is
#: 0.703 m from camera A: the text must not tell the user to leave it.
DISTANCE_TEXT = (
    f"{PERMITTED_RANGE} from camera A is permitted, {BEST_RANGE} is best. The ball mark of "
    "enclosure version 2 (0.703 m) is correct."
)

AGAIN = "Then do the session calibration again."
#: The start of the text of the core while it calculates (``core/calibration.py``).
SOLVES = "The pictures of the fixture are complete"
CAMERA_AGAIN = "Do the camera calibration again, then the session calibration."

#: Code of the fixture solver -> (what it means, what to do).
CODES: dict[str, tuple[str, str]] = {
    "no_fixture_definition": (
        "The app has no file with the positions of the balls of your fixture.",
        f'Push "Select fixture file...". {AGAIN}',
    ),
    "ball_missing": (
        "A camera does not see the four balls of the fixture completely.",
        "Examine the pictures on the page Tee zones: no ball at the edge, nothing in front of the "
        f"balls. {AGAIN}",
    ),
    "saturated": (
        "The pictures of a ball are too bright.",
        f"Decrease the gain or the exposure of the cameras. {AGAIN}",
    ),
    "fixture_not_found": (
        "The four balls do not agree with the fixture file.",
        "Examine that the file is of this fixture, and that no other ball is there. If the fixture "
        f"is clearly more than 0.70 m from camera A, put it nearer. {AGAIN}",
    ),
    "ball_ambiguous": (
        "The app cannot tell which ball is which.",
        "Remove each other ball. Point the fixture along the target line. If the fixture is "
        f"clearly more than 0.70 m from camera A, put it nearer. {AGAIN}",
    ),
    "mirror": (
        "The balls have the opposite sequence of the fixture file.",
        f"Examine that cameras A and B are not exchanged, and the fixture file. {AGAIN}",
    ),
    "scale_error_high": (
        "The distances between the balls do not agree with the camera calibration (more than 2 %).",
        CAMERA_AGAIN,
    ),
    "scale_corrected": (
        "The distance between the cameras changed a little. The app corrected it.",
        "You can use the result. If this comes again, do the camera calibration again.",
    ),
    "scale_check_weak": (
        "The pictures are not accurate enough to examine the scale of the cameras.",
        "You can use the result. For a better one, examine the focus and the light, and do it "
        "again.",
    ),
    "fixture_not_measured": (
        "The fixture file has only the design positions of the balls. The app did not examine the "
        "scale of the cameras.",
        "You can use the result. For a better one, measure the fixture and select its file.",
    ),
    "print_scale": (
        "The app used the size factor of the print from the fixture file.",
        "You can use the result. For a better one, measure the fixture and select its file.",
    ),
    "epipolar_error_high": (
        "The two cameras do not agree: a camera moved after the camera calibration.",
        CAMERA_AGAIN,
    ),
    "epipolar_warning": (
        "The two cameras agree less well than usual.",
        "You can use the result. If this comes again, do the camera calibration again.",
    ),
    "uncertainty_high": (
        "The aim or the level is too uncertain.",
        f"Put the fixture {BEST_RANGE} from camera A. Examine the focus and the light. {AGAIN}",
    ),
    "accuracy_below_target": (
        "The aim or the level is less accurate than the target.",
        "You can use the result. For a better one, examine the focus and the light, and do it "
        "again.",
    ),
    "fixture_direction": (
        "The fixture does not point along the target line of the unit (more than 45 degrees).",
        f"Turn the fixture. {AGAIN}",
    ),
    "not_upright": (
        "The fixture is not upright for the cameras.",
        f"Put the fixture flat on the mat, and the unit upright. {AGAIN}",
    ),
    "unit_side": (
        "The unit is on the incorrect side of the fixture.",
        f"Turn the fixture by 180 degrees. {AGAIN}",
    ),
    "distance_out_of_range": (
        f"The fixture is not {PERMITTED_RANGE} from camera A.",
        f"Move the unit or the fixture. {AGAIN}",
    ),
    "fit_residual_high": (
        "The balls do not fit the fixture file.",
        f"Examine that no ball moved in the fixture and that the file is of this fixture. {AGAIN}",
    ),
}
BAD = "#ff6a63"  # red
UNKNOWN_CODE = "The app gives a code that this page does not know. Do not trust the result."

#: Status of the solver -> (the word, its meaning, the colour).
STATUS: dict[str, tuple[str, str, str]] = {
    "ok": ("ok", "All the checks are good: the app uses this result.", "#4cd27a"),
    "warning": (
        "ok, with a warning",
        "The app uses this result. Read the warning.",
        "#f0a03c",
    ),
    "fail": ("failed", "The app does not use this result.", BAD),
}
UNKNOWN_RESULT = "A reason below does not agree with this result. Do not trust the result."
UNKNOWN_STATUS = "This page does not know this status. Do not trust the result."
#: The result was good, but it does not apply any more: the problem -> (the word, its meaning).
PROBLEMS = {
    "moved": (
        "not valid: the unit moved",
        "The unit moved after this session calibration: the result does not apply any more. Do the "
        "session calibration again.",
    ),
    "camera": (
        "camera calibration problem",
        "The camera calibration is missing or has a problem. Do not trust the result.",
    ),
    "movement": (
        "movement not known",
        "This page does not know the result of the movement check. Do not trust the result.",
    ),
}
#: The codes of a result that the app uses. Each other code makes the result a failed one.
WARNED = frozenset(
    {
        "accuracy_below_target",
        "epipolar_warning",
        "fixture_not_measured",
        "print_scale",
        "scale_check_weak",
        "scale_corrected",
    }
)
#: The solver gives a failed result without a calculation these sigmas, and a distance of 0.6 m
#: that it did not measure (``fixture_solver._failed_result``).
NO_VALUE_DEG = 5.0

LEVELS = {
    "mat": "the mat is not adjusted",
    "spirit_level_adjusted": "the mat is level (spirit level)",
}
MOVEMENT = {
    "not_run": "not examined",
    "not_moved": "the unit did not move",
    "moved": "THE UNIT MOVED after the session calibration: do it again",
}


def code_name(code: str) -> str:
    """The code without its value: ``print_scale=0.9965`` is ``print_scale``."""
    name, equals, _ = code.partition("=")
    return name if equals and name == "print_scale" else code


def distance_text(distance_m: float) -> str:
    """What to do with a fixture that is too near or too far: the measured distance, the permitted
    range, and the direction and the length of the movement (1 cm or more inside the limit)."""
    far = distance_m > FIXTURE_DISTANCE_MAX_M
    past = distance_m - FIXTURE_DISTANCE_MAX_M if far else FIXTURE_DISTANCE_MIN_M - distance_m
    move_cm = math.ceil(round(100 * past, 3)) + 1
    return (
        f"The fixture is {distance_m:.3f} m from camera A: too {'far' if far else 'near'}. The "
        f"permitted distance is {PERMITTED_RANGE}. Move the fixture "
        f"{'nearer to' if far else 'away from'} the unit by {move_cm} cm or a "
        f"little more. {AGAIN}"
    )


def code_text(code: str, distance_m: float | None = None) -> str:
    """What a code means and what to do. The code shows too: the documents and the log have it.
    ``distance_m``: the measured distance of the fixture, for the code that is about it."""
    name = code_name(code)
    outside = distance_m is not None and not (
        FIXTURE_DISTANCE_MIN_M <= distance_m <= FIXTURE_DISTANCE_MAX_M
    )
    if name == "distance_out_of_range" and distance_m is not None and outside:
        return f"{distance_text(distance_m)} ({code})"
    if name not in CODES:
        return f"{code}: {UNKNOWN_CODE}"
    meaning, action = CODES[name]
    return f"{meaning} {action} ({code})"


def code_meaning(code: str) -> str:
    """The short text for the list of the setup steps, or "" for a code that is not known."""
    name = code_name(code)
    return CODES[name][0] if name in CODES else ""


def result_problem(event: Any) -> str:
    """Why the result of an event is not a good one, or "": "result" (it failed, or this page does
    not know it), or a key of ``PROBLEMS``."""
    codes = {code_name(str(code)) for code in event.reasons}
    if str(event.status) not in ("ok", "warning") or not codes <= WARNED:
        return "result"
    if event.movement == "moved":
        return "moved"
    if event.camera_problem or not event.camera_calibration_id:
        return "camera"
    return "" if event.movement in MOVEMENT else "movement"


def status_words(event: Any) -> tuple[str, str, str]:
    """(word, meaning, colour) of the result of an event. "ok" is good only without a code, and only
    while the result applies."""
    status = str(event.status)
    if status not in STATUS:
        return status, UNKNOWN_STATUS, style.WARNING
    problem = result_problem(event)
    if problem in PROBLEMS:
        return *PROBLEMS[problem], BAD
    if problem and status != "fail":
        return f"{status}, with a problem", UNKNOWN_RESULT, BAD
    if status == "ok" and event.reasons:
        return STATUS["warning"]
    return STATUS[status]


def level_text(value: str | None) -> str:
    return LEVELS.get(value or "", value or "-")


def movement_text(value: str) -> str:
    return MOVEMENT.get(value, value)


def metrics_text(event: Any) -> str:
    """The aim, the level and the distance of a session calibration, with their sigmas
    (review F12 of #202: the values, not only the sigmas)."""

    def deg(value: Any) -> str:
        return "-" if value is None else f"{float(value):.2f}"

    def sig(value: Any) -> str:
        return "-" if value is None else f"{float(value):.3f}"

    no_values = event.status == "fail" and event.aim_sigma_deg == NO_VALUE_DEG
    if event.distance_m is None or no_values:
        return "No values."
    aim, level = getattr(event, "aim_deg", None), getattr(event, "level_deg", None)
    return (
        f"aim {deg(aim)} deg from the X axis of camera A (sigma {sig(event.aim_sigma_deg)})\n"
        f"level {deg(level)} deg from the up direction of camera A "
        f"(sigma {sig(event.level_sigma_deg)})\ndistance {event.distance_m:.3f} m"
    )
