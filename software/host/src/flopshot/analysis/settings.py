"""The thresholds of the analysis and their version (vision-design.md sections 6.4 and 12.1).

All values are first values. The analysis result records the version (``settings_version``,
section 12.2): change ``SETTINGS_VERSION`` when a value changes.

Task V4-T2 (issue #84) makes this module with the values of the associate step (section 8.2)
and ``centre_sigma_floor_px`` (section 8.3; the associate step also uses it). Task V4-T3 (issue
#85) adds the values of the position step (section 8.3). The later tasks add their own values.
"""

from __future__ import annotations

from dataclasses import dataclass

#: The version of the values. 0.2.0: the review of the associate step (pull request #174): the
#: penalty of an unused image on the path, the check of the movement of the two cameras, the
#: search limits, the launch time from the hints. 0.2.1: detector 1.2.0 (merged observations are
#: candidates for moving images): ``lines_evaluated_max`` 150 to 300, the new values
#: ``rest_zone_margin_radii`` and ``rest_count_tolerance``. 0.3.0: the values of the position
#: step (section 8.3, task V4-T3). 0.3.1: the review of the position step (pull request #175):
#: the reprojection gate is a chi-square gate with a pixel ceiling of 5 px (was 2 px), the
#: marker of a radius that contradicts a stereo position, the distance range of a position.
#: 0.3.2: the merge of the values 0.2.1 of the associate step into the position step. 0.4.0:
#: the values of the fit and of the reference step (sections 8.4 and 8.5, task V4-T4). 0.5.0:
#: 0.4.0 on top of 0.3.1, and the review of the fit (pull request #176). 0.5.1: 0.5.0 on top
#: of 0.3.2; the launch window of the fit uses ``Association.flashes_at_rest_range``. 0.5.2: the
#: 8 flashes of the study profile (1750 us apart, pull request #170): ``search_budget`` 400 to
#: 900 and ``lines_evaluated_max`` 300 to 500 (the search of perfect detections needs up to 539
#: nodes and 316 lines with 8 flashes, 355 nodes and 232 lines with 7). 0.6.0: the club step
#: (task V6-T2); contact_half_us 225 -> 195. 0.7.0: the values of the quality flags (section
#: 10.1, task V4-T5). 0.8.0: the values of the check of the rival assignments (section 8.8,
#: issue #231): ``rival_check_max`` and ``rival_agreement_part``. 0.9.0: ``spin_flashes_min``,
#: the value of the flag ``spin_few_flashes`` (section 10.1, issue #307). 0.10.0:
#: ``spacing_speed_tolerance``, the value of the examination of the other flash spacings of a
#: fit of 2 positions (section 8.4, issue #415). 0.11.0: ``mic_hint``, off (section 8.4, issue
#: #335). 0.12.0: ``stream_black_dn`` (section 8.2), ``rest_miss_max_m`` and
#: ``rest_miss_chi2_max`` (section 8.4), only for a stream window (issue #562). 0.13.0:
#: the values ``flight_*`` of the flight fit (flight-fit-contract.md, issue #627).
SETTINGS_VERSION = "0.13.0"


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
    #: Step 6: the count of the flashes at rest is exact only if the brightness ratio is this
    #: near an integer (else ``flashes_at_rest_range`` gives the two integers around it).
    rest_count_tolerance: float = 0.3
    #: Steps 5 and 6, only for a camera with flash lists (stream mode, issue #562): the black level
    #: (grey levels) that the camera subtracts from the light (``detect.dimball.BLACK_DN``). The
    #: light of an image is its brightness plus this value: a ball at rest in 2 flashes has a
    #: brightness of 48 where a moving image has 18 to 19 (55 / 26 = 2.1, not 48 / 18.5 = 2.6).
    stream_black_dn: float = 7.0
    #: The ratio of the radius of the ball at rest to the radius of the first moving image:
    #: smallest and largest value (blooming can make the ball at rest larger).
    rest_radius_ratio_min: float = 0.75
    rest_radius_ratio_max: float = 1.5
    #: Step 3: the largest number of candidates of one frame for the search (the ones with the
    #: largest confidence). 16: the largest number of flashes of the firmware.
    max_candidates: int = 16
    #: Step 3: the largest ratio of the radii of two images that follow each other in a line.
    radius_ratio_max: float = 1.3
    #: Step 3: the smallest standard uncertainty of a radius for the depth of a ball image
    #: (px): the design value of section 7.3.
    radius_sigma_floor_px: float = 0.25
    #: Step 3: the largest normalised residual (RMS for each degree of freedom) of a line.
    line_residual_max: float = 3.0
    #: Step 3: one image fits a line (or a predicted position) if its chi-square against the
    #: line, with the uncertainty of the line, is this value or less (3 degrees of freedom).
    fit_chi2_max: float = 25.0
    #: Step 3: the largest difference of the flash numbers of two images that follow each other
    #: in a line (3: two missing images between them at most).
    line_flash_gap_max: int = 3
    #: Step 3: the largest number of nodes of the search of one camera and one frame. If the
    #: search needs more, it stops and the step sets ``ambiguous``. Perfect detections of the
    #: synthetic shots (the fuzz of ``tests/associate_rig.py``, 2640 searches for each profile)
    #: need up to 355 nodes with 7 flashes and up to 539 nodes with the 8 flashes of the study
    #: profile (64 of 2640 searches above 400). The budget limits the time of the worst case
    #: (many images on one image line).
    search_budget: int = 900
    #: Step 5: the largest number of lines (the best line scores) that step 5 evaluates in one
    #: camera. With more lines the step sets ``ambiguous``. Perfect detections give fewer than
    #: 140 lines with one circle for each region, and up to about 230 lines (7 flashes) and 320
    #: lines (8 flashes) with a separate merged circle for each image of a region (detector
    #: 1.2.0: its larger uncertainty lets more lines fit).
    lines_evaluated_max: int = 500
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
    #: Step 1: with a tee zone, the centre of the ball at rest is in the zone or less than this
    #: number of its radii outside it (the zone is only approximate).
    rest_zone_margin_radii: float = 0.5
    #: Step 5: a missing image (a flash after the impact without an image) that no fact
    #: explains adds this value to the score.
    missing_image_penalty: float = 3.0
    #: Step 5: a ball observation that the line does not use, but that is on the path of the
    #: line after the launch (it fits the line at some time), adds this value to the score. It
    #: is evidence against the line: a line that skips a real image, or a line with the wrong
    #: spacing, leaves such an image.
    unused_on_path_penalty: float = 3.0
    #: Step 5: the first flash after the launch without an image and without an explanation
    #: adds this smaller value: the club head can cover that image (section 5), and the image
    #: can be in one region with the ball at rest or the mat. It is less than
    #: ``ambiguity_score``.
    first_missing_penalty: float = 0.5
    #: Step 5 and 6: each flash of difference between the flashes at rest from the brightness
    #: and from the launch time of the line adds this value to the score. Equal to
    #: ``missing_image_penalty``: a missed last image and one more flash at rest are then
    #: equally probable (``ambiguous``), not a silent choice.
    rest_count_penalty: float = 3.0
    #: Step 5: a missing image is explained if its predicted centre is outside the image or
    #: nearer than this number of radii to the edge (a dim image at the edge can be missed).
    edge_margin_radii: float = 2.0
    #: Step 5: two assignments with this difference of the score or less are almost equal
    #: (``ambiguous``).
    ambiguity_score: float = 1.0
    #: The impact time of the microphone is evidence: the associate step (step 5) and the fit
    #: (``FitChecks.mic_launch_z``, section 8.4) get it. False: they do not get it, thus the
    #: microphone changes no value, status, flag or reason; the result only reports
    #: ``mic_difference_us``. It stays False until real shots show that ``mic_us`` is correct
    #: (issues #122 and #221); studies on synthetic shots can set it.
    mic_hint: bool = False
    #: Step 5: the impact time of the microphone gives the launch time: impact time + this
    #: value (us). The fit uses the same value for ``FitChecks.mic_launch_difference_us``. The
    #: time from the impact to the launch is ``T e / (1 + e)``: 181 to 206 us for the contact
    #: model of section 8.6 (assumption A9). 195 us since task V6-T2 (was 225 us, half the
    #: contact time); the same value as ``impact_before_launch_us``.
    contact_half_us: float = 195.0
    #: Step 5: the standard uncertainty of the launch time from the microphone (us). The step
    #: uses the window +-2 x this value.
    impact_sigma_us: float = 300.0
    #: Step 5: the height of the centre of the ball at rest above the mat (m): smallest and
    #: largest value (a ball on the mat, a ball on a high tee). With the session calibration
    #: the path of the line gives a window of the launch time.
    rest_height_min_m: float = 0.018
    rest_height_max_m: float = 0.070
    #: Step 5: a hypothesis whose ball speed is below the radar ball speed by more than this
    #: number of radar standard uncertainties is not selected. The radar ball speed of section
    #: 8.10 is the full speed (the pass-by fit corrects for the direction); the step uses it
    #: as a lower limit only, because the step cannot tell a direction error of the radar.
    #: Also the factor of the flag ``radar_disagrees`` (section 10.1).
    radar_sigma_factor: float = 3.0
    #: Step 7: the largest distance of a pair from the epipolar line (px).
    epipolar_max_px: float = 2.0
    #: Step 7: in the joint search of the two cameras, each pair that passes the epipolar check
    #: subtracts this value from the score, and each flash with an image in the two cameras
    #: that fails the check adds ``pair_fail_penalty``.
    pair_bonus: float = 1.0
    pair_fail_penalty: float = 3.0
    #: Step 7: the movements of the two cameras (position and velocity in the unit frame) must
    #: agree: a chi-square of the difference above this value adds ``motion_fail_penalty``.
    motion_chi2_max: float = 100.0
    motion_fail_penalty: float = 6.0

    # --- Step 3: position (section 8.3) ---
    #: A stereo position with a larger reprojection chi-square (the normalised centre
    #: residuals, 1 degree of freedom) is removed (section 8.3, cases that fail). 10.83: the
    #: chi-square of 1 degree of freedom with the probability 0.001 above it, thus 1 correct
    #: pair in 1000 is removed if the reported uncertainties are honest.
    reprojection_chi2_max: float = 10.83
    #: A ceiling of the RMS reprojection error (px) for a stereo position, also when the
    #: reported uncertainties are large (then the chi-square gate is weak). A pair that passes
    #: the chi-square gate has an RMS error of at most sqrt(10.83 / 2) x the larger
    #: uncertainty: 4.65 px for 2 px. Thus 5 px removes no such pair for uncertainties up to
    #: 2.15 px.
    reprojection_max_px: float = 5.0
    #: ``radius_chi2`` of a stereo position (2 degrees of freedom) above this value sets
    #: ``radius_contradiction``. 13.82: the probability 0.001 above it.
    radius_chi2_max: float = 13.82
    #: A position nearer to camera A or farther from it is a failure (``out_of_range``). A
    #: limit of sanity, not of accuracy: the session distance is 0.5 m to 0.7 m (section 9.9),
    #: and the ball moves less than 0.3 m toward or away from the unit in the view.
    position_distance_min_m: float = 0.2
    position_distance_max_m: float = 1.5
    #: The smallest angle between the two lines of sight of a stereo position (degrees). With a
    #: smaller angle the depth is not defined (``parallel``). The smallest real angle is
    #: approximately 8 degrees (baseline 0.10 m at 0.7 m).
    stereo_angle_min_deg: float = 1.0
    #: A ball at rest with a saturated part above ``rest_saturated_limit`` can have a radius
    #: that is too large (blooming, section 7.3). Its radius uncertainty for the method
    #: ``"radius"`` is then at least this part of the radius (the bias of an edge fit, section
    #: 7.3 step 7).
    rest_saturated_r_sigma_ratio: float = 0.02

    # --- Step 4: fit (section 8.4) ---
    #: With this number of positions or more, the fit can remove one outlier (step 4).
    fit_outlier_min_positions: int = 4
    #: The largest ``chi2_per_dof`` of the fit. Above it the fit removes the position with the
    #: largest normalised residual one time; if it stays above, the fit is rejected.
    fit_chi2_per_dof_max: float = 9.0
    #: The permitted ball speed of the fit (m/s). A full swing or a chip cannot give a speed
    #: outside this range: the fit is rejected (section 8.4, cases that fail).
    fit_speed_min_mps: float = 3.0
    fit_speed_max_mps: float = 90.0
    #: The largest horizontal angle of the velocity from the target line, to either side
    #: (degrees). A larger angle (also a ball that goes backward) rejects the fit.
    fit_side_max_deg: float = 60.0
    #: Newton iterations of the launch time (step 5) and the time step below which they stop (s).
    launch_iterations: int = 8
    launch_tolerance_s: float = 1e-9
    #: ``FitChecks.launch_outside_window``: the launch time is more than this number of its
    #: standard uncertainties outside the window of the flash timing (review of task V4-T4).
    launch_window_z_max: float = 3.0
    #: ``FitChecks.path_misses_rest`` (only a stream window, issue #562): the ball at rest is more
    #: than this distance (m) from the fitted path, and the chi-square of the distance (2 degrees of
    #: freedom) is above the second value (the probability 0.001). The real shots of 29 December
    #: 2026: 1.4 mm to 3.5 mm for the good fits, 14 mm to 59 mm for the path after a bounce.
    rest_miss_max_m: float = 0.008
    rest_miss_chi2_max: float = 13.82
    #: ``FitChecks.mic_contradiction``: the launch time differs from the launch time of the
    #: microphone by more than this number of the combined standard uncertainties.
    mic_launch_z_max: float = 3.0
    #: ``FitChecks.radar_contradiction``: the rule of the flag ``radar_disagrees`` (section
    #: 10.1): a difference of more than this part of the radar speed, and more than
    #: ``radar_sigma_factor`` combined standard uncertainties.
    radar_difference_min: float = 0.05
    #: ``FitChecks.spacing_alternatives`` (issue #415): another pair of flashes for the 2
    #: positions of a fit counts only if its ball speed is different from the ball speed of the
    #: fit by more than this part of the speed of the fit.
    spacing_speed_tolerance: float = 0.05
    #: The air drag of assumption A10 (section 8.4 step 7): ``k = rho Cd A / (2 m)`` (1/m) with
    #: rho = 1.204 kg/m^3, Cd = 0.30, the radius 21.335 mm and the mass 45.93 g of the ball (the
    #: values of the drag model of ``flopshot.synth.flight``). The fit does not correct the
    #: drag: it adds the bias ``k x speed x (mean time of the positions - t0)`` (relative) to the
    #: uncertainty of the ball speed. 0 removes the term.
    drag_k_per_m: float = 0.005623

    # --- Step 5: reference (section 8.5) ---
    #: The uncertainty of the aim and of the level of the nominal orientation (degrees), used
    #: without a session calibration (sections 8.5 and 11.3). The nominal orientation is the
    #: designed mounting of the unit (section 8.5). ``None``: not known. Then the angle that
    #: needs the value has no uncertainty and the status ``none``. The design does not give the
    #: spread of the aim of a unit that a user places by eye (the only limit is the check of 45
    #: degrees of vision-frames.md section 6.5): thus the aim is ``None`` and the HLA has the
    #: status ``none`` without a session calibration (review of task V4-T4, a decision for the
    #: owner). The level: 3 degrees (first value); the VLA error of the synthetic rigs with the
    #: designed mounting is at most 2.6 degrees (section 8.5).
    nominal_aim_sigma_deg: float | None = None
    nominal_level_sigma_deg: float | None = 3.0

    # --- Step 6: club (section 8.6, task V6-T2) ---
    #: The standard uncertainty of x and of y of a club point (px). The first value of the
    #: design (section 8.6 step 4). The measured error of the club head detector (task V6-T1)
    #: replaces it; never a value below the measured one.
    club_point_sigma_px: float = 3.0
    #: The method ``"ball_depth"`` puts a club point on the vertical plane through the ball at
    #: rest along the target line (assumption A8, section 8.6 step 4). The standard
    #: uncertainty of the offset of the club points from that plane at the ball (m): one value
    #: for all the points.
    club_depth_sigma_m: float = 0.020
    #: The standard uncertainty of the change of that offset for each metre of distance of the
    #: club point from the ball (m/m): the club arc leaves the plane. The club model gives
    #: offset / distance with a standard deviation of 0.063 and at most 0.28 (section 15, A8).
    club_depth_slope_sigma: float = 0.10
    #: Without a session calibration the plane comes from the nominal orientation (section
    #: 8.5): this uncertainty of its aim (degrees) adds to the slope (first value).
    club_nominal_aim_sigma_deg: float = 5.0
    #: A club observation with a smaller confidence is not used (the detector gives 0.1 for a
    #: region with 2 or more club heads that it cannot separate).
    club_confidence_min: float = 0.3
    #: A club image is "before the impact" only if the leading edge of its box (the face side,
    #: along the direction of the movement of the ball in the image) is more than this number
    #: of radii of the ball at rest behind the centre of the ball at rest. After the impact the
    #: face is ahead of the back of the ball.
    club_before_margin_radii: float = 1.0
    #: The smallest limit of the distance of a stereo club point in camera B from the epipolar
    #: line of the club point in camera A (px). The limit is the larger of this value and
    #: 4 sqrt(2) x ``club_point_sigma_px`` (the epipolar distance has the uncertainty of the
    #: two points).
    club_epipolar_max_px: float = 10.0
    #: The spacing checks of section 8.6 step 3: the distance of the last club image from the
    #: ball and the spacing of the club images must agree within this part of the spacing.
    #: With 3 or more club points: the speeds of the two last intervals must agree within this
    #: part of the larger speed, else the step uses the last 2 points only.
    club_spacing_tolerance: float = 0.35
    #: The time from the impact to the launch, ``T e / (1 + e)`` (us), and its standard
    #: uncertainty: the club model gives a mean of 195 us and 199 us and a standard deviation
    #: of 14.4 us and 16.9 us over the sets club-cover and two-images (section 8.6 step 7).
    impact_before_launch_us: float = 195.0
    impact_before_launch_sigma_us: float = 17.0

    # --- Step 8: the quality flags (section 10.1, task V4-T5) ---
    #: ``few_ball_images``: the fit uses fewer positions than this value.
    flag_positions_min: int = 3
    #: ``club_overlap``: the box of a club observation, made larger by this margin (px) on each
    #: side, covers more than ``club_overlap_fraction`` of the area of the projected circle of
    #: the fitted ball position at a flash after the launch.
    club_overlap_margin_px: float = 2.0
    club_overlap_fraction: float = 0.2
    #: ``saturated``: a moving ball image that the fit uses has a larger saturated part.
    saturated_fraction_max: float = 0.1
    #: ``spin_few_flashes``: the images of a measured spin (method ``pattern``) come from fewer
    #: flashes than this value (issue #307).
    spin_flashes_min: int = 3

    # --- The rivals of the flash numbers (section 8.8, issue #231) ---
    #: The largest number of rival assignments (``rival`` of section 8.2 step 5) that the
    #: analysis fits. With more rivals the flash numbers limit the status as before.
    rival_check_max: int = 6
    #: The values of a rival assignment agree with the selected values if each difference is
    #: this part of the measured limit ``sigma_m`` of section 10.2, or less (BS 0.1 %, VLA and
    #: HLA 0.05 degrees).
    rival_agreement_part: float = 0.2

    # --- The flight fit (issue #627, ``flopshot.analysis.flight``) ---
    #: The measurement of a ball image. The smallest change of the grey level at an edge (levels for
    #: each px, after a blur of 1.2 px), and as a part of the usual edge of the same ball image.
    flight_edge_min_dn: float = 0.35
    flight_edge_part: float = 0.3
    #: An edge nearer to the measured outline than this (px) is an edge of the ball.
    flight_edge_near_px: float = 1.5
    #: The smallest number of the 48 lines of an outline with an edge of the ball: 15 lines are an
    #: arc of 112 degrees.
    flight_lines_min: int = 15
    #: The smallest standard error of one edge (px), and the number of adjacent lines that have the
    #: same error.
    flight_edge_sigma_px: float = 0.4
    flight_edge_correlation: float = 3.0
    #: A centre that is less certain than this in one direction (px) is not a measurement.
    flight_centre_sigma_max_px: float = 2.0
    #: The fit of the path. The standard uncertainty that each centre gets in addition to its own
    #: (px): the shade of the ball and the lens. And that of each radius (px).
    flight_centre_sigma_px: float = 0.6
    flight_radius_sigma_px: float = 1.0
    #: The distance of the start of the free flight from the ball at rest (m).
    flight_launch_sigma_m: float = 0.003
    #: How much the cameras can move after their calibration: the vertical move of the pictures of
    #: camera B (px).
    flight_down_sigma_px: float = 1.0
    #: The relative error of the size of the ball images of a shot.
    flight_grow_sigma: float = 0.05
    #: The search. The smallest score of a place of a picture, and the largest number of places of
    #: one picture. The score is 0 to 1: 0.73 (median) for the ball images of 30 December 2026, 0.2
    #: or less for 90 % of the other places.
    flight_peak_min: float = 0.3
    flight_peaks_max: int = 10
    #: A place with a lower score than this is evidence against a path.
    flight_score_zero: float = 0.33
    #: The largest difference between the radius of a place and the radius of the ball there (px),
    #: and the largest distance of the two lines of sight of one ball (m).
    flight_peak_radius_px: float = 9.0
    flight_stereo_gap_m: float = 0.008
    #: The first pictures of each camera in which the search looks for the ball at rest, the
    #: smallest score, and the largest number of places that it tries.
    flight_rest_frames: int = 5
    flight_rest_score_min: float = 0.45
    #: With a lower score than this, the search also tries a flight without a ball at rest.
    flight_rest_sure: float = 0.7
    flight_rests_max: int = 3
    #: The ball at rest is this near to the place of the session calibration (m): on the mat, and
    #: in height.
    flight_tee_reach_m: float = 0.20
    flight_tee_height_m: float = 0.06
    #: The grid of the launch time: its start before the first flash (s) and its step (s).
    flight_launch_early_s: float = 0.006
    flight_launch_step_s: float = 0.0005
    #: The largest angle from the target line that the search tries with one camera (degrees).
    flight_side_deg: float = 25.0
    #: The number of paths of each model that the search gives to the fit.
    flight_starts_max: int = 3
    #: The ball bounces nearer to its rest position than this (m).
    flight_bounce_reach_m: float = 0.35
    #: A measured ball image. The part of the lines of the outline with an edge of the ball, and the
    #: standard uncertainty of the growth of one image (px).
    flight_seen_min: float = 0.35
    flight_grow_px: float = 1.2
    #: The comparison of a predicted ball image with the picture (``ImageCheck``): the search around
    #: the predicted centre, and the largest distance of an image that agrees (px).
    flight_check_reach_px: float = 12.0
    flight_agree_px: float = 4.0
    #: The bounce. The distance of the ball at rest from the vertical plane of the flight after the
    #: bounce (standard uncertainty, m). An image that is lower than the ball at rest by more than
    #: ``flight_bounce_sink_m`` is before the bounce, and an image that does not agree can be before
    #: the bounce if it is lower than ``flight_bounce_height_m`` above the ball at rest.
    flight_bounce_side_m: float = 0.010
    flight_bounce_sink_m: float = 0.008
    flight_bounce_height_m: float = 0.012
    #: The mean relative difference between the measured and the real radius of a ball image: the
    #: edge of a ball is dark, thus the measured radius is too small.
    flight_grow: float = -0.09
    #: The number of starts of each model that the fit examines.
    flight_fits_max: int = 5
    #: The choice between a straight path and a bounce. A straight path with a mean squared residual
    #: below this, and without an image that does not agree, passes its images.
    flight_bounce_chi2: float = 4.0
    #: A flight after a bounce that begins after the first images can lose this number of images.
    flight_bounce_lost_max: int = 4
    #: ... and it must explain the images better by this (approximately images) if the straight
    #: path passes its images.
    flight_bounce_better: float = 0.8
    #: The decision. The smallest number of ball images that agree with the path.
    flight_images_min: int = 3
    #: The ball images that do not agree: the largest number, or this part of all the images. The
    #: part of images that do not agree or cannot be measured, and the largest mean squared
    #: residual.
    flight_off_max: int = 1
    flight_off_part: float = 0.2
    flight_lost_part: float = 0.35
    flight_chi2_max: float = 12.0
    #: The largest relative uncertainty of the ball speed.
    flight_speed_sigma_max: float = 0.08
    #: Another path with the same number of images, a value that is less by at most this, and a
    #: velocity that differs by more than this part: the images do not select the path.
    flight_rival_value: float = 0.3
    flight_rival_speed: float = 0.12
    #: The uncertainty. The factor that the difference between two halves of the images gives, and
    #: the turn of the cameras relative to each other (degrees, about the vertical axis).
    flight_sigma_factor: float = 1.3
    flight_turn_sigma_deg: float = 0.2
    #: One camera: the standard uncertainty of the direction from the target line (degrees).
    flight_side_sigma_deg: float = 8.0
    #: The part of the horizontal speed that a bounce keeps (for the time of the impact).
    flight_bounce_speed_kept: float = 0.8
    #: How far a position of one flash can be from the path (m), in the output.
    flight_spread_m: float = 0.01
    #: The distances from the camera for the size of the ball images in the search (m).
    flight_distance_min_m: float = 0.35
    flight_distance_max_m: float = 1.0
    #: An image of the moving ball that is nearer to the ball at rest than this part of its radius
    #: tells nothing: the ball at rest looks the same.
    flight_still_part: float = 0.5
    #: The hindmost place of a ball at rest counts if its score is not lower than the best score
    #: less this.
    flight_rest_behind: float = 0.25
    #: The fit of a straight path stops if fewer than this part of its expected images is measured.
    flight_seen_part: float = 0.5
    #: The same for the first fit of a path (part of the radius).
    flight_grow_first: float = 0.05
    #: A flight that passes nearer to the ball at rest than this (m) is possibly a straight path.
    flight_near_by_m: float = 0.03
    #: A path without a ball at rest explains less: its value is lower by this (images).
    flight_no_rest_cost: float = 0.3
    #: The largest vertical move of the pictures of camera B (px). Larger: the path takes images of
    #: different flashes in the two cameras. The real shots of 30 December 2026 had 1.3 or less.
    flight_down_max_px: float = 4.0
    #: The cost of an unusual move of camera B or an unusual size of the ball (images for each
    #: squared standard uncertainty), in the choice between the paths.
    flight_odd_cost: float = 0.1
    #: The largest distance of the start of a straight path from the ball at rest (m). The real
    #: shots of 30 December 2026 had 0.010 or less.
    flight_rest_miss_max_m: float = 0.015
    #: The place of a ball image is dark if its level is lower than this part of the level of the
    #: ball images of the same camera that agree.
    flight_dark_part: float = 0.25
    #: One picture with all the flashes: the ball at rest is nearer to the line through the tee
    #: than this (m).
    flight_side_m: float = 0.05
