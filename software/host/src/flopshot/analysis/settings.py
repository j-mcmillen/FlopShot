"""The thresholds of the analysis and their version (vision-design.md sections 6.4 and 12.1).

All values are first values. The analysis result records the version (``settings_version``,
section 12.2): change ``SETTINGS_VERSION`` when a value changes.

Task V4-T2 (issue #84) makes this module with the values of the associate step (section 8.2)
and ``centre_sigma_floor_px`` (section 8.3; the associate step also uses it). The later tasks
add their own values.
"""

from __future__ import annotations

from dataclasses import dataclass

#: The version of the first values.
SETTINGS_VERSION = "0.1.0"


@dataclass(frozen=True, slots=True)
class AnalysisSettings:
    """The thresholds of the analysis (first values). Section 8.2 gives the use of each value
    of the associate step."""

    version: str = SETTINGS_VERSION

    # --- The ball centre (sections 7.3 and 8.3) ---
    #: The smallest standard uncertainty of a ball centre and of a radius (px): the design
    #: value of a moving ball image (section 7.3). The detector gives only the fit part.
    centre_sigma_floor_px: float = 0.25

    # --- Step 2: associate (section 8.2) ---
    #: Step 1: a ball observation with this ratio (or more) to the median brightness of the
    #: other ball observations of the frame is a candidate for the ball at rest.
    rest_brightness_ratio: float = 1.5
    #: Step 1: a ball observation with a larger saturated part is a candidate for the ball at
    #: rest.
    rest_saturated_fraction: float = 0.3
    #: Step 6: the ball at rest is saturated (``flashes_at_rest`` is a lower limit only) if its
    #: saturated part is larger than this value.
    rest_saturated_limit: float = 0.05
    #: The ratio of the radius of the ball at rest to the radius of the first moving image:
    #: smallest and largest value (blooming can make the ball at rest larger).
    rest_radius_ratio_min: float = 0.75
    rest_radius_ratio_max: float = 1.5
    #: Step 3: the largest number of candidates of one frame for the search (the ones with the
    #: largest confidence).
    max_candidates: int = 10
    #: Step 3: the largest ratio of the radii of two images that follow each other in a line.
    radius_ratio_max: float = 1.3
    #: Step 3: the smallest standard uncertainty of a radius for the depth of a ball image
    #: (px): the design value of section 7.3.
    radius_sigma_floor_px: float = 0.25
    #: Step 3: the largest normalised residual (RMS for each degree of freedom) of a line.
    line_residual_max: float = 3.0
    #: Step 3: the score of a line is (normalised residual) - this value x (number of images).
    #: A ball at rest on the line counts as one more image (step 1).
    image_weight: float = 2.0
    #: Step 4: the permitted ball speed (m/s).
    speed_min_mps: float = 3.0
    speed_max_mps: float = 90.0
    #: Step 4: the largest angle between the movement in the image and the expected direction
    #: (degrees). The expected direction: to the right in the image (right-handed player).
    direction_max_deg: float = 45.0
    #: Step 4: the line of two images must pass within this number of radii of the ball at rest.
    rest_line_radii: float = 3.0
    #: Step 5: a missing image (a flash after the impact without an image) that no fact
    #: explains adds this value to the score.
    missing_image_penalty: float = 3.0
    #: Step 5: the first flash after the launch without an image and without an explanation
    #: adds this smaller value: the club head can cover that image (section 5), and the image
    #: can be in one region with the ball at rest or the mat. It is less than
    #: ``ambiguity_score``.
    first_missing_penalty: float = 0.5
    #: Step 5: if no camera finds the ball at rest, an assignment with flashes before the first
    #: moving image (flashes at rest that no image shows) adds this value to the score. It is
    #: less than ``ambiguity_score``: such an assignment stays almost equally good, thus the
    #: step sets ``ambiguous`` (the number of flashes at rest is not known).
    missing_rest_penalty: float = 0.5
    #: Step 5 and 6: each flash of difference between the flashes at rest from the brightness
    #: and from the launch time of the line adds this value to the score.
    rest_count_penalty: float = 2.0
    #: Step 5: a missing image is explained if its predicted centre is outside the image or
    #: nearer than this number of radii to the edge (a dim image at the edge can be missed).
    edge_margin_radii: float = 2.0
    #: Step 5: two assignments with a smaller difference of the score are almost equal
    #: (``ambiguous``).
    ambiguity_score: float = 1.0
    #: Step 7: the largest distance of a pair from the epipolar line (px).
    epipolar_max_px: float = 2.0
    #: Step 7: in the joint search of the two cameras, each pair that passes the epipolar check
    #: subtracts this value from the score, and each flash with an image in the two cameras
    #: that fails the check adds ``pair_fail_penalty``.
    pair_bonus: float = 1.0
    pair_fail_penalty: float = 3.0
