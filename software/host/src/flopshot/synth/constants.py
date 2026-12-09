"""Constants of the synthetic camera and scene model.

The names and values are the constants of vision-design.md section 6.2. ``flopshot.analysis``
does not exist yet (Vision 4). When it exists, it owns these constants and this module imports
them from there.
"""

from __future__ import annotations

#: Radius of a golf ball (diameter 42.67 mm). vision-design.md section 6.2.
BALL_RADIUS_M = 0.021335
#: Nominal focal length: 4 mm lens, 3 micrometre pixels. vision-design.md section 6.2.
FOCAL_NOMINAL_PX = 1333.3
#: Nominal image size. vision-design.md section 6.2.
IMAGE_WIDTH_PX = 1280
IMAGE_HEIGHT_PX = 800
#: Nominal pixel pitch of the sensor (interface note, vision-frames.md section 4.2).
PIXEL_PITCH_NOMINAL_UM = 3.0
#: Acceleration of gravity. vision-design.md section 6.2.
GRAVITY_MPS2 = 9.81
#: Permitted distance from the unit to the reference point (owner decision, 8 December 2026).
#: vision-frames.md section 6.3, vision-design.md section 9.9.
DISTANCE_MIN_M = 0.5
DISTANCE_MAX_M = 0.7
#: Strobe rules of version 1 (controller-link.md section 7.7): flashes for each shot, the
#: shortest gap from the end of one flash to the start of the next, and the longest time from
#: the first flash to the last flash.
FLASH_COUNT_MAX = 16
FLASH_GAP_MIN_US = 400
FLASH_SEQUENCE_MAX_US = 500_000
#: Firmware defaults of the flash pattern (controller link, sim settings).
FLASH_COUNT_DEFAULT = 3
FLASH_PERIOD_DEFAULT_US = 1500
FLASH_WIDTH_DEFAULT_US = 12
