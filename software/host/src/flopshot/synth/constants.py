"""Constants of the synthetic camera and scene model.

The names and values are the constants of vision-design.md section 6.2. ``flopshot.analysis``
owns them (``flopshot.analysis.types``, task V4-T1) and this module imports them from there:
the radius of the ball, the nominal focal length (4 mm lens, 3 micrometre pixels), the nominal
image size, gravity, and the permitted distance from the unit to the reference point (owner
decision, 8 December 2026; vision-frames.md section 6.3, vision-design.md section 9.9).
"""

from __future__ import annotations

from flopshot.analysis.types import (
    BALL_RADIUS_M,
    DISTANCE_MAX_M,
    DISTANCE_MIN_M,
    FOCAL_NOMINAL_PX,
    GRAVITY_MPS2,
    IMAGE_HEIGHT_PX,
    IMAGE_WIDTH_PX,
)

__all__ = [
    "BALL_RADIUS_M",
    "DISTANCE_MAX_M",
    "DISTANCE_MIN_M",
    "FLASH_COUNT_DEFAULT",
    "FLASH_COUNT_MAX",
    "FLASH_GAP_MIN_US",
    "FLASH_PERIOD_DEFAULT_US",
    "FLASH_PERIOD_MAX_US",
    "FLASH_PERIOD_MIN_US",
    "FLASH_SEQUENCE_MAX_US",
    "FLASH_WIDTH_DEFAULT_US",
    "FOCAL_NOMINAL_PX",
    "GRAVITY_MPS2",
    "IMAGE_HEIGHT_PX",
    "IMAGE_WIDTH_PX",
    "PIXEL_PITCH_NOMINAL_UM",
]

#: Nominal pixel pitch of the sensor (interface note, vision-frames.md section 4.2).
PIXEL_PITCH_NOMINAL_UM = 3.0
#: Strobe rules of version 1 (controller-link.md section 7.7): flashes for each shot, the
#: shortest gap from the end of one flash to the start of the next, and the longest time from
#: the first flash to the last flash.
FLASH_COUNT_MAX = 16
FLASH_GAP_MIN_US = 400
FLASH_SEQUENCE_MAX_US = 500_000
#: The range of the firmware setting ``flash_period_us`` (firmware README, section "Settings").
FLASH_PERIOD_MIN_US = 401
FLASH_PERIOD_MAX_US = 100_000
#: The pattern of the profile ``default`` of the shot sets: the firmware defaults until
#: 12 December 2026 (now 8 flashes, 1750 us apart). The width is the firmware default.
FLASH_COUNT_DEFAULT = 3
FLASH_PERIOD_DEFAULT_US = 1500
FLASH_WIDTH_DEFAULT_US = 12
