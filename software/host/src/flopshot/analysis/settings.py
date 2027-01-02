"""The thresholds of the analysis and their version (vision-design.md sections 6.4 and 12.1).

All values are first values. The analysis result records the version (``settings_version``,
section 12.2): change ``SETTINGS_VERSION`` when a value changes.

Section 8.2 gives the use of the values ``flight_*`` of the flight fit.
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
#: the values ``flight_*`` of the flight fit (section 8.2, issue #627). 0.14.0: the values of the
#: associate step, of the position step and of the old fit are removed: the flight fit replaces
#: these steps. The values that stay did not change. 0.15.0: ``club_fusion_z_max`` is new (section
#: 8.6.2, issue #627). 0.16.0: the values of the attack angle, of the height of the club at the
#: impact and of the contact class (section 8.6.3, issue #689).
SETTINGS_VERSION = "0.16.0"


@dataclass(frozen=True, slots=True)
class AnalysisSettings:
    """The thresholds of the analysis (first values)."""

    version: str = SETTINGS_VERSION

    # --- The ball centre (sections 7.3 and 8.3) ---
    #: The smallest standard uncertainty of a ball centre and of a radius (px): the design
    #: value of a moving ball image (section 7.3). The detector gives only the fit part.
    centre_sigma_floor_px: float = 0.25

    # --- The microphone and the radar (section 8.4) ---
    #: The impact time of the microphone is evidence: the flight fit uses it to select one of the
    #: launch times that agree with the same images, and the check ``FitChecks.mic_launch_z``
    #: (section 8.4) compares the two times. False: they do not get it, thus the microphone
    #: changes no value, status, flag or reason; the result only reports ``mic_difference_us``. It
    #: stays False until real shots show that ``mic_us`` is correct (issues #122 and #221); studies
    #: on synthetic shots can set it.
    mic_hint: bool = False
    #: The time from the impact to the launch (us): ``FitChecks.mic_launch_difference_us``. It is
    #: ``T e / (1 + e)``: 181 to 206 us for the contact model of section 8.6 (assumption A9). The
    #: same value as ``impact_before_launch_us``.
    contact_half_us: float = 195.0
    #: The standard uncertainty of the launch time from the microphone (us).
    impact_sigma_us: float = 300.0
    #: The factor of the flag ``radar_disagrees`` (section 10.1): the number of combined standard
    #: uncertainties.
    radar_sigma_factor: float = 3.0

    # --- Step 3: position (section 8.3) ---
    #: A position nearer to camera A or farther from it is a failure (``out_of_range``). A
    #: limit of sanity, not of accuracy: the session distance is 0.5 m to 0.7 m (section 9.9),
    #: and the ball moves less than 0.3 m toward or away from the unit in the view.
    position_distance_min_m: float = 0.2
    position_distance_max_m: float = 1.5
    #: The smallest angle between the two lines of sight of a stereo position (degrees). With a
    #: smaller angle the depth is not defined (``parallel``). The smallest real angle is
    #: approximately 8 degrees (baseline 0.10 m at 0.7 m).
    stereo_angle_min_deg: float = 1.0

    # --- Step 4: fit (section 8.4) ---
    #: The permitted ball speed of the fit (m/s). A full swing or a chip cannot give a speed
    #: outside this range: the fit is rejected (section 8.4, cases that fail).
    fit_speed_min_mps: float = 3.0
    fit_speed_max_mps: float = 90.0
    #: The largest horizontal angle of the velocity from the target line, to either side
    #: (degrees). A larger angle (also a ball that goes backward) rejects the fit.
    fit_side_max_deg: float = 60.0
    #: ``FitChecks.mic_contradiction``: the launch time differs from the launch time of the
    #: microphone by more than this number of the combined standard uncertainties.
    mic_launch_z_max: float = 3.0
    #: ``FitChecks.radar_contradiction``: the rule of the flag ``radar_disagrees`` (section
    #: 10.1): a difference of more than this part of the radar speed, and more than
    #: ``radar_sigma_factor`` combined standard uncertainties.
    radar_difference_min: float = 0.05
    #: The club speed of the images and of the radar disagree (section 8.6.2): a difference of more
    #: than ``radar_difference_min`` and of more than this number of combined standard
    #: uncertainties. Two correct values are less than this apart in 95 of 100 shots.
    club_fusion_z_max: float = 2.0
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

    # --- The attack angle and the contact (section 8.6.3, issue #689) ---
    #: The club turns up until the impact, and two points do not tell how much. The standard
    #: uncertainty of the turn rate (degrees for each ms), for the attack angle of the last interval
    #: (x the time from the centre of the interval to the impact) and for the height on its straight
    #: line. First value: the rate on 26 real curves is 0.48 (median).
    club_attack_turn_sigma_deg_per_ms: float = 0.5
    #: The same uncertainty of the attack angle (degrees) when there is no impact time after the
    #: last point. It takes the place of the turn rate, the two are never added.
    club_attack_curve_sigma_deg: float = 3.0
    #: The longest time from the last club point to the impact for a calculation at the impact time.
    club_impact_gap_max_ms: float = 9.0
    #: The place of the club point at the impact along the target line, behind and in front of the
    #: centre of the ball at rest (mm). Outside this range there is no height.
    club_impact_behind_max_mm: float = 60.0
    club_impact_ahead_max_mm: float = 10.0
    #: A club point that is this much or more above the centre of the ball at the impact is a topped
    #: shot (mm). An estimate: from 40 shots with a foam ball and one 6 iron, without a reference
    #: device. The middle of the limits with the fewest faults (29 mm to 31 mm): of the 11 bad hits
    #: it finds 9, and it is wrong for none of the 29 good hits. The same shots gave the limit.
    club_topped_height_mm: float = 30.0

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

    # --- The flight fit (section 8.2, issue #627, ``flopshot.analysis.flight``) ---
    #: A record with more flashes for one camera than this is damaged: no path. The controller makes
    #: at most 16 flashes in each of the two groups. The time of the search increases with them.
    flight_flashes_max: int = 32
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
    #: The position of the lamp: the centre of the emitters from the centre of the baseline (m),
    #: toward camera A, down, and behind the optical centres (hardware/enclosure/README.md, "The
    #: strobe position"). ``CameraCalibration.strobe_unit_m`` replaces it (synthetic sessions).
    flight_lamp_m: tuple[float, float, float] = (0.0001, 0.0, 0.0082)
    #: The mean relative difference between the measured and the real radius of a ball image, after
    #: the correction for the light of the lamp (``flight.shade``).
    flight_grow: float = -0.05
    #: The same without that correction, for the search: the edge of a ball is dark, thus the ring
    #: of the largest change of the grey level is smaller than the ball.
    flight_grow_search: float = -0.09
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
    #: A path with two flashes only (issue #415): the light of the ball at rest tells the number of
    #: the flashes before the launch (not in stream mode). The saturated part of a ball at rest
    #: that gives only a lower limit, and the largest relative difference of two flash spacings
    #: that are the same.
    flight_rest_full_part: float = 0.05
    flight_spacing_same: float = 0.05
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
    #: One picture with all the flashes: the good places nearer to the hindmost place than this (m)
    #: can also be the ball at rest. A wrong pair of the two cameras is up to 0.08 m too far away.
    flight_rest_beside_m: float = 0.10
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
    #: A camera whose pictures are all darker than this (levels between the middle and the brightest
    #: 0.1 % of the pixels) saw no flash: its missing ball images say nothing about the path.
    flight_no_light_dn: float = 10.0
    #: One picture with all the flashes: the ball at rest is nearer to the line through the tee
    #: than this (m).
    flight_side_m: float = 0.05
