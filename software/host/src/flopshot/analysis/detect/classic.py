"""The first detector: classical image processing (vision-design.md section 7.3, task V4-T1).

Steps (all thresholds are first values):

1. to 3a. The region stage, ``regions.find_regions``.
4. Edge points (``edge_points``): from the centre of the region, 64 radial lines. On each line
   the image is sampled (bicubic, 0.25 px steps) from 0.4 to 1.6 times the radius of the
   region. The edge is the maximum of the falling gradient along the line, with a parabola
   through three samples (sub-pixel). The point is kept if the gradient is more than
   ``edge_threshold(contrast)`` grey levels for each pixel: 0.1 x the contrast of the region
   (95th percentile of its pixels minus the background), not below 4 (the noise) and not above
   10 (the value of the first version). Its weight is its gradient. Version 1.7.0 (issue
   #295; ``mark_edge_index``): a maximum that is the near edge of a dark mark is not used (the
   grey level rises again after it by more than ``EDGE_RISE_FRACTION`` of its drop, and its
   lowest sample is a pixel of the region or of a hole in it, ``filled_region``); the line
   then takes its outermost other local maximum, if it has one. A line without a mark keeps
   its point of version 1.6.1.
5. The circle fit, ``circlefit.fit_circle``.
5a. Version 1.7.0 (issue #295; ``_fit_without_inner_points``): while the RMS of the residuals
   is more than ``INNER_TRIM_RMS_FRACTION`` (0.06) x ``r`` and 2 px, the fit again without the
   points more than max(2 px, 0.04 x ``r``) inside the circle (the edges of marks that step 4
   kept), at most 3 times. A ``ValueError`` of this fit keeps the circle of step 5.
6. Accept a circle for the refinement if: ``r`` is in the range of the context, 16 or more edge
   points remain, ``arc_deg`` is 120 degrees or more, and the RMS of the residuals is 0.15 x ``r``
   or less (a loose gate: the edge of a ball lit from the side or of a marked ball is not a circle).
   Version 1.7.0 (``_edge_circle``, ``_Step5``): the circle of step 5a first, and the circle of step
   5 as the other circle (review of pull request #297, finding F1); if the circle of step 5a does
   not pass, the circle of step 5 alone.
6a. The shading refinement, ``shading.refine_circle``: the fit of the image of a lit sphere
   removes the bias of the side light (the circle of step 5 is 0.5 px to 3 px wrong on
   ``flopshot.synth`` frames). The refined circle is used if the fit gives a result (it
   converged, or it reached the limit of the iterations with a smaller cost), its radius is
   in the range of the context, its centre and its radius are within 0.15 x ``r`` of the
   circle of step 5, and the model fits the image: ``fit_ratio`` (robust RMS of the grey
   level residuals / pixel noise of the image) is 3 or less, or not known (a saturated ball).
   Version 1.7.0: if the refinement of the first circle of step 6 is not used, the refinement of
   the other circle (``_observe_step5``). Else the circle of step 5 is used only if the RMS of
   its residuals is 1.0 px or less (the strict gate, on the circle of step 5 before step 5a: a
   circle that step 5a changed is never given without a refinement), and ``refined`` is false.
   Version 1.7.0 (issue #295; ``mark_pixels``): the dark pixels of marks inside the circle do
   not go into the refinement, if they are 0.03 x pi r^2 or more.
   Version 1.8.0 (issue #302): a saturated ball (``SATURATED_FIT_FRACTION``, 0.7 or more of the
   pixels of the refined disc at 255). If the two circles of step 6 are not used with the limit
   3, they are tried again with the limit ``FIT_RATIO_MAX_SATURATED`` (6) for a saturated disc
   (``_observe_step5``; ``_observe`` of step 10 uses this limit at once). With this limit, a
   saturated refined disc that the gate of the shift refuses, and whose radius is larger than
   that of step 5, also gets the second run of step 6b (the circle of step 5 of a saturated ball
   is too small). If no refinement is used, the circle of step 5 of a saturated ball is given
   with the strict gate as before, with the larger bias ``EDGE_BIAS_FRACTION_SATURATED`` in its
   uncertainty (step 7) and the larger limit of its error of section 7.3
   (``SATURATED_STEP5_LIMIT_FRACTION``; review of pull request #312, finding F2: the fit ratio
   does not separate a correct refinement from a wrong one, thus a larger limit of the fit
   ratio is not a correction). In ``balls_in_region`` a circle that passed only with the limit
   of a saturated disc, and the circle of step 5 of a saturated ball, come after step 12 (step
   12 runs as for a region without an observation; its result is used if it gives one).
6b. A ball image that the edge of the frame cuts (version 1.6.0, issue #241; ``_refine``,
   ``cut_part``). The circle of step 5 of a cut image is too small and inside the frame, thus
   the gate of the shift of step 6a refused a refinement that was correct. Only if the frame
   cuts the refined circle: a refinement that moves more than 0.15 x ``r`` and
   ``CUT_SHIFT_FRACTION_MAX`` (0.30) x ``r`` or less runs a second time from its result and is
   used if the two runs agree (``CUT_AGREE_PX``). A circle with a cut part of more than
   ``CUT_PART_MAX`` (0.70), and a cut circle without a refinement, give no observation. The
   uncertainty of a cut circle gets the part ``CUT_SIGMA_FRACTION x cut part x r``.
7. Uncertainty (``BallObservation.refined`` tells which case applies):

   - A refined circle: ``sqrt((s x max(1, q))^2 + (m r)^2 + (k f r)^2)``, with ``s`` the
     uncertainty of the refinement from its normal equations, ``q`` the ``fit_ratio``, ``m =
     0.001 x (1 + 12 x max(0, q - 1))`` (the error of the model: the motion blur, the
     background, the light; it grows when the model does not fit to the noise), ``f`` the
     saturated fraction and ``k = 0.003``. Minimum 0.05 px. Version 1.8.0: for a saturated disc
     (``SATURATED_FIT_FRACTION``) ``q`` is limited to 3 here and in step 8. Version 1.11.0 (issue
     #513): not below 0.02 x ``r`` (``EDGE_BIAS_FRACTION``) if the noise of the fit ratio is the
     replacement for an estimate that is too small (``shading.limit_noise_dn``); also in steps 10
     and 13. For the centre this limit grows to 0.08 x ``r`` for ``q`` from 2.0 to 2.3
     (``_replaced_centre_fraction``). Version 1.11.1: a refined circle whose centre
     uncertainty is more than its radius is not used (``REFINED_SIGMA_MAX_FRACTION``).
   - The circle of step 5: the uncertainty of the circle fit and the bias of the side light,
     ``sqrt(sigma_fit^2 + (0.02 r)^2)`` (the RMS of the error of step 5 for each axis is
     0.020 x ``r`` to 0.023 x ``r`` at 0.5 m and 0.014 x ``r`` to 0.017 x ``r`` at 0.7 m on
     synthetic frames, the profile ``default`` and the study profile, a normal and a saturated
     ball; the largest error is 0.05 x ``r`` for the profile ``default`` and 0.09 x ``r`` for
     the study profile). Version 1.8.0: the bias of a saturated ball (``SATURATED_FIT_FRACTION``)
     is ``EDGE_BIAS_FRACTION_SATURATED`` (0.03) x ``r``.
8. ``confidence = (arc_deg / 360) x exp(-e / 0.5 px) x min(1, contrast / 80)``. ``e``: the
   RMS of the circle fit (step 5 circle), or ``0.5 px x max(0, q - 1)`` (refined circle: the
   edge points of a ball lit from the side are not on a circle, the fit of the refinement
   tells more). The contrast is ``brightness`` minus the background level.
9. Club head (version 1.3.0, task V6-T1): ``club.find_clubs`` after the balls of all the
   regions are known (section 7.3.2). Version 1.2.0 and before gave the centre and the box of
   each region that gave no ball and had an area of 2 ball images or more, with
   ``confidence`` 0.5.
10. A region with more than one ball image (``balls_in_region``, version 1.2.0). The region
   can have more than one image if it is ``merged`` (step 3), if steps 4 to 6 give no circle,
   or if more than 0.08 x the area of the circle of step 5 is region pixels more than 2 px
   outside it (a tee: 0.02 to 0.03; a second image 16 px to 27 px away: 0.13 or more). Then:

   - Edge candidates (``edge_candidates``): 128 radial lines from the centre of the region,
     on each the 3 largest maxima of the falling gradient (also the edge of one image inside
     another one).
   - Circles (``_circle_search``): a random sample search with a fixed seed. A circle through
     3 candidates gets a score: the number of lines with a candidate within 0.04 x ``r`` (not
     below 1.5 px). In the order of the score, the fit of step 5 with these candidates, and
     the gate of step 6 (the arc as 64 angle bins). A rejected circle does not take its
     candidates. At most 4 circles; a circle less than 0.2 x ``ball_r_min_px`` from one found
     before is the same image. Up to 3 passes: a next pass starts from the centre of the
     region pixels outside the circles found (an image at the end of a chain).
   - If there are 2 circles or more (or one circle with more than 0.08 of its area outside
     it): the refinement of step 6a for each circle, without the pixels inside the other
     circles (2 px larger). Only a refined circle is kept (a circle through the edges of two
     images does not fit the model of one lit sphere). Each observation has ``merged`` true,
     and its uncertainty gets the merged part ``0.02 x r`` (as the bias of step 5): the error
     of a refined merged circle was 0.01 px to 0.2 px and once 1.4 px on synthetic frames. The
     circle of steps 4 to 8 is also kept (``merged`` true) if it is not near a kept circle.
     Version 1.8.0 (issue #302): if it is refined, it replaces a kept circle that is the same
     ball image: a refinement that starts at the kept circle does not stay there
     (``_replace_same_image``, ``SAME_IMAGE_MOVE_FRACTION``); each other kept circle of the same
     ball image (the same test) is removed.
   - Else the circle of steps 4 to 8, with ``merged`` true and the merged part if more than
     0.08 of its area is outside it.
   - Version 1.6.0 (issue #241): two circles of the region are the same ball image if less
     than ``MERGED_OWN_PART_MIN`` (0.10) of the area of one of them is outside the other one
     (``own_part``). If the frame cuts one of the two: the circle whose refinement of step 6a
     with the pixels of the two circles moves less stays, if it moves
     ``shading.MAX_SHIFT_FRACTION`` (0.15) x ``r`` or less, else none of the two (review of
     pull request #266, finding F1). Else the circle with the larger arc of edge points stays
     (``_without_same_image``, ``_hold_shift``).

11. The saturated core of a lost region (version 1.4.0, integration of Vision 6; review of
   pull request #213, finding A9). With a club in the frame, the saturated ball at rest and the
   head exposures on it are one region: a piece of step 3a out of the area limits (it keeps the
   label of the large region, so no ball is searched in it), or a ``merged`` region in which
   step 10 finds no circle. Only in a frame with a club observation of
   ``SATURATED_CORE_CLUB_CONFIDENCE`` (0.3, the floor of the club step) or more, thus after
   step 9 (review of the integration, J1 and J2: without this limit, saturated round objects
   at glare patches, mat stripes and shoes gave false static balls, and a ball at rest found
   as ``merged`` made an association ambiguous on a set without a club). Only for these
   regions: the region pixels at ``SATURATED_CORE_LEVEL`` (250) or more; each connected part
   of ``SATURATED_CORE_MIN_AREA`` to ``SATURATED_CORE_MAX_AREA`` x pi x ``ball_r_max_px``^2
   that is round is a candidate region, and steps 4 to 8 run on it with their gates. The circle
   must contain the centre of its core and must not be inside a ball found before. Each
   observation has ``merged`` true and ``SATURATED_CORE_SIGMA_FRACTION`` (0.07) x ``r`` in its
   uncertainty (the head on the edge pulls the circle, review J3). The observations of steps 1
   to 10 do not change (they come first, in the same order). With a new ball, step 9 runs
   again, so that the club pixels do not contain it.

12. The fit of ball images that overlap (version 1.5.0, issue #100; ``overlap.py``). Runs in
   ``balls_in_region`` after step 10 for a region of ``OVERLAP_MIN_AREA_FACTOR`` (1.3) x pi x
   ``ball_r_min_px``^2 or more if steps 4 to 10 give no observation or do not explain the region
   (thus a region that they explain does not change). A joint fit of one lit sphere for each ball
   image (the model of step 6a) with one radius law, one light and the light of the overlaps added
   and limited to 255. If its gates pass (``balls_in_chain``), its observations replace those of
   step 10 for the region; else those of step 10 stay. An image nearer than ``OVERLAP_STEP_MIN_D``
   (0.4) ball diameters to another one gives no observation, except the brighter one of a pair (the
   ball at rest). Each observation has ``merged`` true. Stage 2 (the slow part) runs only if the
   radii of the start are in the range of the context (``OVERLAP_START_RADIUS_MARGIN``) and at
   most one place of the start does not show the shading of a lit sphere (``overlap.unshaded``),
   for at most ``OVERLAP_FITS_MAX`` (3) regions of a frame.
   Version 1.9.0 (issue #370): the start (stage 1) stops early for an area that is not a chain
   (too narrow for a ball image, or discs with a very large radius and no start before them that
   passes the gates: ``overlap._outline_start``).

13. The ball images in the light of the club head (version 1.10.0, issue #327; ``clublight.py``).
   The club head of one flash and the ball image of another flash give one bright region: too
   large for steps 4 to 12, or the light of the club makes the refinement of step 6a fail. Only in
   a frame with a club (``_club_in_frame``: a club observation with a shaft and the image of a long
   shaft), after step 9 and before step 11, for the regions that the balls do not explain
   (``lost_area``). The circles come from the votes of the edge pixels along their gradient; the
   refinement of step 6a then uses only the pixels that are the light of one sphere, and only the
   sectors of the outline without the light of the club, in two runs. An observation is used if the
   two runs agree (``CLUB_LIGHT_AGREE_PX``), the uncertainty of the fit is small
   (``CLUB_LIGHT_FIT_SIGMA_MAX``) and the gates of step 6a pass. ``brightness`` is the light of the
   ball image without the club. Its uncertainty has a part for the sectors that are not used
   (``CLUB_LIGHT_SIGMA_FRACTION``) and the move between the two runs. It replaces an observation of
   steps 4 to 12 of the same ball image that is ``merged`` or not refined and has a larger
   uncertainty. With a new ball, step 9 runs again. The step does not know if the long thin object
   is a club: a stick, a leg or a bright stripe can open the gate, and then the step can change
   the observations of a frame without a club. In a frame without a long, thin, bright object it
   does not run (all the benchmark frames without a club).

14. The dim ball images of a stream window (version 1.12.0, issue #562; ``dimball.py``,
   ``with_dim_balls``). Only if ``DetectContext.stream_flashes`` is 1 or more: a frame of trigger
   mode does not have this step. It adds observations and does not change those of the other steps,
   except their ``merged``.

``FrameDetections.occluders``: the box of each region (not a piece of step 3a) that gives no
ball, by the rule of the club head of detector 1.2.0 (2 ball images or more, ``occluder``). The
associate step uses these boxes, not the club observations, as the explanation of a missing
ball image (section 8.2 step 5): thus the ball values do not depend on the club head detector.

A region that is ``merged`` (step 3) can still give one observation, with ``merged`` true
(section 7.3, "Cases that fail").

No I/O, no state between calls (section 7.1). NumPy and OpenCV only.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import partial

import cv2
import numpy as np

from flopshot.analysis.detect import clublight, dimball, overlap, shading
from flopshot.analysis.detect.circlefit import SIGMA_MIN_PX, CircleFit, circle_only, fit_circle
from flopshot.analysis.detect.club import (
    CLUB_CONFIDENCE_NO_SHAFT,
    closed_pixels,
    clubs_and_shaft,
    find_clubs,
)
from flopshot.analysis.detect.interface import DetectContext
from flopshot.analysis.detect.regions import (
    ROUND_MIN_MOMENT_RATIO,
    Region,
    RegionSearch,
    find_regions,
    moment_ratio,
)
from flopshot.analysis.types import BallObservation, ClubObservation, FrameDetections

DETECTOR_NAME = "classic"
#: 1.3.0: the club head detector of section 7.3.2 (task V6-T1). The ball observations are the
#: same as in 1.2.0. 1.4.0: step 11, a ball in the saturated core of a region that is lost (the
#: ball at rest with a club in the frame, only in a frame with a club observation of 0.3 or
#: more); the observations of 1.3.0 do not change; ``occluders`` by the rule of 1.2.0. 1.5.0:
#: step 12, the fit of ball images that overlap (issue #100), for a region of 2 ball images or
#: more (area) with no observation or with pixels that the observations of steps 4 to 10 do not
#: explain; the observations of a region that steps 4 to 10 explain do not change. 1.6.0 (issue
#: #241): a ball image that the edge of the frame cuts (step 6a: the refinement is used after a
#: second run that agrees; no observation above ``CUT_PART_MAX`` and for a cut circle without a
#: refinement; a part of the uncertainty for the cut), and in step 10 two circles that are the
#: same ball image give one observation (``MERGED_OWN_PART_MIN``; for a pair that the frame cuts
#: the circle whose refinement with the pixels of the two circles holds: review of pull request
#: #266, finding F1). 1.6.1 (issue #253): analytic geometry derivatives in step 6a and step 12,
#: faster shading, overlap and club operations, and step 12 runs before step 10 refinements
#: when step 10 candidates cannot cover the region. 1.7.0 (issue #295): a ball with dark marks
#: (steps 4, 5a, 6 and 6a; steps 10 and 11 use the same steps 4 to 6a). A line without a mark
#: keeps its point; some plain regions change (vision-design.md section 7.3). 1.8.0 (issue #302):
#: the saturated ball (``SATURATED_FIT_FRACTION``): the limit of the fit ratio of step 6a is
#: ``FIT_RATIO_MAX_SATURATED``, and the circle of step 5 without the refinement has the larger
#: bias ``EDGE_BIAS_FRACTION_SATURATED`` in its uncertainty; in step 10 the refined circle of
#: steps 4 to 8 replaces a circle of the search if a refinement from that circle does not stay
#: there (the same ball image, ``_replace_same_image``). 1.9.0 (issue #370): less time in step 12:
#: the start stops early for an area that is not a chain (``overlap._outline_start``). 1.10.0
#: (issue #327): step 13, the ball images in the light of the club head (``clublight.py``), only in
#: a frame with a club, or with a different long, thin, bright object (a stick, a leg): there it can
#: change the observations without a club. Faster steps 3a, 6a, 9, 10, 12 and 13 with the same
#: bits (issue #323). A very bright ball at rest beside a saturated mat (issue #318,
#: ``_background_saturated``): this rule can change an observation of a frame without a club, in
#: the measured frames only for 3.5 times the designed strobe light or more. 1.11.0 (issue #513): a
#: ball image whose noise estimate is too small (a compressed image of a real camera) gets the
#: fit ratio of 2 % of its grey level (``shading.limit_noise_dn``; steps 6a, 10 and 13, not step
#: 12), and an uncertainty of ``EDGE_BIAS_FRACTION`` x ``r`` or more (``_replaced_noise_sigma``).
#: 1.11.1 (issue #513): a refined circle whose centre uncertainty is more than its radius is not
#: used (``REFINED_SIGMA_MAX_FRACTION``). 1.12.0 (issue #562): step 14, the dim ball images of a
#: frame of a stream window (``dimball.py``, only with ``DetectContext.stream_flashes``). Without
#: it the results are those of 1.11.1.
#: 1.13.0 (issue #562, review of pull request #570): step 14 has a smaller limit of the noise at the
#: end (``dimball.like_a_ball``) and a larger uncertainty for a ball that is partly hidden and for
#: an outline that does not agree. Without a stream window nothing changes.
#: 1.13.1 (issue #587): less time in step 14: the fit and the circles of the edge pixels are in
#: ``dimfit.py``, with a compiled kernel, and only the part of the frame with light is searched. The
#: balls are those of 1.13.0; a centre and a radius usually change by less than 0.001 px. A few
#: images move more: by up to 0.006 px in 1738 synthetic images, and one mostly hidden ball image of
#: 1823 others by 2.7 px. 1.13.0 moves these images more than that if its start circles change by
#: 1e-9 px to 1e-5 px.
#: 1.14.0 (issue #694): step 14 has a second search for a frame with fewer ball images than flashes
#: (``dimball.find_hidden``): a ball that the club head hides in part, two images that touch, and a
#: ball that flies away. The balls of 1.13.1 stay; a neighbour of a new image can move a little.
#: Without a stream window nothing changes.
DETECTOR_VERSION = "1.14.0"

# --- First values (vision-design.md section 7.3) ------------------------------------------------

#: Step 4: the radial lines, their range relative to the radius of the region, the sample step
#: and the smallest gradient (grey levels for each pixel).
EDGE_RAYS = 64
EDGE_INNER_FACTOR = 0.4
EDGE_OUTER_FACTOR = 1.6
EDGE_STEP_PX = 0.25
EDGE_MIN_GRADIENT = 10.0
#: Step 4: the smallest gradient relative to the contrast of the region, and its lower limit
#: against the noise (grey levels for each pixel; ``edge_threshold``).
EDGE_GRADIENT_FRACTION = 0.1
EDGE_GRADIENT_FLOOR = 4.0
#: Step 4 (version 1.7.0, issue #295; ``mark_edge_index``): the maximum of the falling gradient
#: of a line is the near edge of a dark mark if the grey level rises again after it by more than
#: this part of its drop, inside this window (relative to the radius; a dot of the pattern ``a1``
#: is 0.26 x ``r`` wide or less), and if the lowest grey level after it is a pixel of the region
#: or of a hole in it.
EDGE_RISE_FRACTION = 0.5
EDGE_RISE_WINDOW = 0.5
#: Step 5a (version 1.7.0, issue #295; ``_fit_without_inner_points``): while the RMS of the
#: residuals is more than ``INNER_TRIM_RMS_FRACTION`` x ``r`` and ``INNER_TRIM_RMS_MIN_PX`` (a small
#: ball image, for example of the frames of the size ``ci``), the fit again without the edge points
#: more than ``INNER_TRIM_FRACTION`` x ``r`` (not below ``INNER_TRIM_MIN_PX``) inside the circle, at
#: most ``INNER_TRIM_PASSES`` times. The RMS of a plain ball lit from the side is usually 0.02 x
#: ``r`` to 0.04 x ``r`` (1 px to 2 px), below the limit. Some plain regions still get this step: a
#: club scene (19 of 282 calls on the core set), and the saturated ball at rest of camera B of the
#: study profile at 0.5 m with the mat below it (RMS 3.4 px: review of pull request #297, finding
#: F1). Thus step 6 refines the circle of step 5 if the refinement of the circle of step 5a is
#: refused, and never gives a circle of step 5a without a refinement.
INNER_TRIM_RMS_FRACTION = 0.06
INNER_TRIM_RMS_MIN_PX = 2.0
INNER_TRIM_FRACTION = 0.04
INNER_TRIM_MIN_PX = 2.0
INNER_TRIM_PASSES = 3
#: Step 6a (version 1.7.0, issue #295; ``mark_pixels``): the dark pixels of marks do not go into the
#: refinement. A pixel inside ``r`` - 1 px is dark if it is below the grey level close of the image
#: (an ellipse of ``MARK_CLOSE_FRACTION`` x ``r``; it fills a dark mark) by more than
#: ``MARK_DARK_FRACTION`` x (close - background), and the close is more than ``MARK_MIN_CONTRAST``
#: grey levels above the background. The dark pixels are grown by ``MARK_GROW_PX`` (the blur of the
#: edge of a mark). They are removed only if they are ``MARK_MIN_SHARE`` x pi r^2 or more: a black
#: ``a1`` ball has 0.08 or more, a plain ball lit by the strobe alone 0.009 or less (synthetic
#: frames). A plain region can also pass the limit (review of pull request #297, finding F2): a ball
#: next to a bright mat or a club head, where the close fills the darker lower part of the ball as
#: if it were a mark (on the plain frames of the core set, 4 of 269 calls: the ball at rest of
#: ``glare-d05`` camera B, 0.092 after the growth, a moving ball of ``club-d05-7i`` camera B, 0.095,
#: and 2 club head regions; the shares are numbers of the reviewer). The effect on these circles is
#: small (0.011 px -> 0.008 px and 0.691 px -> 0.669 px from the truth).
MARK_CLOSE_FRACTION = 0.45
MARK_DARK_FRACTION = 0.5
MARK_MIN_CONTRAST = 10.0
MARK_GROW_PX = 1
MARK_MIN_SHARE = 0.03
#: ``mark_pixels``: the window of the close is the circle plus this margin (px).
MARK_WINDOW_OUT_PX = 6.0
#: Step 6: the limits of an accepted circle. The RMS limit of the circle of step 5 before the
#: refinement is loose, relative to the radius (the edge of a ball lit from the side is not a
#: circle: RMS 1 px to 2 px on synthetic frames with toed cameras; the marks of a marked ball
#: give edge points inside the ball: RMS 3 px to 11 px with detector 1.6.1). The refinement then
#: decides (its own gates). The strict limit (px) applies to the RMS of the circle of step 5
#: (before step 5a), for a circle that the detector gives without the refinement.
ACCEPT_MIN_POINTS = 16
ACCEPT_MIN_ARC_DEG = 120.0
ACCEPT_MAX_RMS_PX = 1.0
ACCEPT_MAX_RMS_FRACTION_REFINE = 0.15
#: Step 6a: the refinement is not used if the robust RMS of its grey level residuals is more
#: than this many times the pixel noise (the model does not fit the image).
FIT_RATIO_MAX = 3.0
#: Step 6a (version 1.8.0, issue #302): a ball image with ``SATURATED_FIT_FRACTION`` or more of
#: the pixels of its disc at 255 (the ball at rest of a marked ball with the strobe 2.5 times) has
#: the limit ``FIT_RATIO_MAX_SATURATED``. The noise of the fit ratio then comes from the few pixels
#: below 255 inside the ball (the marks, the dark side), and most residuals are probably at the
#: edge of the saturated part (not measured): the fit ratio of a correct refinement is 3.0 to 6.2
#: (stress set of
#: ``flopshot.synth.study.marking.stress``, synthetic frames: 45 refinements above 3 that pass the
#: other gates, all 0.26 px or less from the truth, saturated fraction 0.76 to 0.91). Below 0.7
#: the fit ratio of the same set is 2.81 or less. For such a ball, steps 7 and 8 use the fit ratio
#: limited to ``FIT_RATIO_MAX`` (the error does not grow with the fit ratio above 3 in this set).
SATURATED_FIT_FRACTION = 0.7
FIT_RATIO_MAX_SATURATED = 6.0
#: Step 6a (version 1.8.0, review of pull request #312, finding F1): a refinement with a fit
#: ratio above ``FIT_RATIO_MAX`` (thus used only with ``FIT_RATIO_MAX_SATURATED``) is used only if
#: a run from its result moves the centre and the radius by this part of its radius or less
#: (``_saturated_move``; 2 px at 0.5 m). A refinement over two ball images that overlap moves
#: on: measured 0.066 x r to 0.36 x r (3.3 px to 19.9 px, synthetic frames) for a refinement
#: more than 1.5 px wrong, against 0.019 x r (1.03 px) or less for a refinement within 1 px of
#: the truth. See vision-design.md section 7.3, step 6a.
SATURATED_AGREE_FRACTION = 0.04
#: Step 6a (version 1.10.0, issue #318): the mat beside a very bright ball at rest can be saturated
#: too. There the outline has no edge (255 against 255), and the background is not the plane of the
#: model: the refinement can stop at a wrong circle (up to 9 px on synthetic frames). The fit ratio
#: does not show it: a disc that is almost fully saturated has no pixel noise. A refined circle with
#: a saturated disc is not used if more than ``SATURATED_RING_MAX`` of the pixels
#: ``SATURATED_RING_IN_PX`` to ``SATURATED_RING_OUT_PX`` outside it are at 255 and the RMS of the
#: residuals of the background is more than ``SATURATED_RING_RMS_DN`` grey levels
#: (``_background_saturated``; vision-design.md section 7.3, step 6a). The saturated pixels must be
#: the mat, not the next ball image (on one side only) or the tee (below the ball): on each side,
#: more than ``SATURATED_RING_SIDE_MIN`` of the ring from ``SATURATED_RING_SIDE_FROM_DEG`` to
#: ``SATURATED_RING_SIDE_TO_DEG`` from the direction down in the image is at 255.
SATURATED_RING_MAX = 0.15
SATURATED_RING_IN_PX = 2.0
SATURATED_RING_OUT_PX = 6.0
SATURATED_RING_RMS_DN = 15.0
SATURATED_RING_SIDE_MIN = 0.1
SATURATED_RING_SIDE_FROM_DEG = 15.0
SATURATED_RING_SIDE_TO_DEG = 30.0
#: Step 7, a refined circle: the part of the model error relative to the radius (it covers
#: the motion blur and the other errors of the model that remain on synthetic frames), its
#: growth with the excess of the fit ratio over 1, and the part of a saturated ball (times the
#: saturated fraction). Step 7, the circle of step 5: the bias of the side light relative to
#: the radius. The values come from the measurements of section 7.3 of vision-design.md.
MODEL_SIGMA_FRACTION = 1.0e-3
FIT_RATIO_GAIN = 12.0
SATURATION_SIGMA_FRACTION = 3.0e-3
EDGE_BIAS_FRACTION = 0.02
#: Step 7 (version 1.11.0, issue #513): the lower limit of the uncertainty of the centre if the
#: noise of the fit ratio is a replacement. It grows from ``EDGE_BIAS_FRACTION`` x ``r`` at the fit
#: ratio ``REPLACED_RATIO_FROM`` to ``REPLACED_SIGMA_FRACTION`` x ``r`` at ``REPLACED_RATIO_TO`` and
#: more. On synthetic images with the grey curve, a light near the camera plane and 4 or 5 flashes,
#: the centre of a refinement with a ratio of 2.3 to 3 can be 0.03 x r to 0.08 x r (4.6 px) wrong
#: (vision-design.md section 7.3, step 7).
REPLACED_RATIO_FROM = 2.0
REPLACED_RATIO_TO = 2.3
REPLACED_SIGMA_FRACTION = 0.08
#: Steps 6a, 10 and 11 (version 1.11.1, issue #513): a refined circle whose uncertainty of the
#: centre (step 7) is more than this part of its radius is not used. The pixels do not define such
#: a circle: on real frames that were compressed again, a circle on the bare mat had 591 px (16.8 x
#: ``r``). The largest value of a real ball image in these runs is 0.083 x ``r``. Step 13 has its
#: own smaller limit (``CLUB_LIGHT_FIT_SIGMA_MAX``).
REFINED_SIGMA_MAX_FRACTION = 1.0
#: Step 7, the circle of step 5 of a saturated ball (``SATURATED_FIT_FRACTION`` or more of its
#: disc at 255; version 1.8.0, issue #302, review of pull request #312, finding F2): the bias
#: relative to the radius. The edge is inside the saturated disc, thus the circle is too small
#: and its centre moves: on the stress sets of ``flopshot.synth.study.marking.stress`` (synthetic
#: frames, the strobe 2 to 4 times, detectors 1.6.1 and 1.7.0) its error is 0.019 x ``r`` to
#: 0.035 x ``r`` (1.1 px to 2.05 px), up to 1.76 x the uncertainty with ``EDGE_BIAS_FRACTION``.
EDGE_BIAS_FRACTION_SATURATED = 0.03
#: The limit of the error of the centre of the circle of step 5 of a saturated ball, relative to
#: the radius (vision-design.md section 7.3, step 7; 2.3 px at 0.5 m). The limit of a refined
#: circle is 1 px. The detector does not use this value; the stress set and the tests check it.
SATURATED_STEP5_LIMIT_FRACTION = 0.04
#: A ball image that the edge of the frame cuts (version 1.6.0, issue #241). The cut part is the
#: part of the area of the circle outside the frame (``cut_part``). The values come from own
#: renders (1680 shots, other seeds than the benchmark: vision-design.md section 7.3, step 6a).
#: The refinement of a cut circle that moves more than ``shading.MAX_SHIFT_FRACTION`` from the
#: circle of step 5 is used if it moves ``CUT_SHIFT_FRACTION_MAX`` x ``r`` of step 5 or less
#: (measured: 0.15 to 0.23 for a cut of 75 % or less) and a second refinement from its result
#: agrees with it: the centre and the radius within ``CUT_AGREE_PX`` (measured: 0.40 px or less).
CUT_SHIFT_FRACTION_MAX = 0.30
CUT_AGREE_PX = 0.5
#: No observation for a circle with a cut part of more than this value (owner decision of 13
#: December 2026: about 70 %). Measured: up to 70 % the centre error is 0.46 px or less (0.58 px
#: in the benchmark sessions), above it up to 0.81 px (1.9 px), more than 3 x the uncertainty.
CUT_PART_MAX = 0.70
#: The part of the uncertainty of the centre and of the radius of a cut circle:
#: ``CUT_SIGMA_FRACTION x cut part x r``. With it, the RMS of error / stated uncertainty of the
#: cut images (1.2, 0.9 and 0.8 for a cut of 0 to 30 %, 30 to 50 % and 50 to 70 %) is that of
#: the images that are not cut (1.1); without it: 1.4, 1.5 and 1.8.
CUT_SIGMA_FRACTION = 0.004
#: Step 8: the scales of the confidence.
CONFIDENCE_RMS_PX = 0.5
CONFIDENCE_CONTRAST = 80.0
#: Step 10, a region with more than one ball image: the region pixels more than
#: ``MERGED_OUTSIDE_PX`` outside the circle, relative to the area of the circle, above which
#: the region has more than the ball image of the circle (a tee: 0.02 to 0.03; a second ball
#: image 20 px away: 0.11 to 0.24).
MERGED_OUTSIDE_PX = 2.0
MERGED_OUTSIDE_MAX = 0.08
#: Step 10: the radial lines of the edge candidates, the maxima on each line, and how far the
#: lines go past half the diagonal of the box of the region (relative to ``ball_r_max_px``).
MERGED_RAYS = 128
MERGED_PEAKS_PER_RAY = 3
MERGED_REACH_FRACTION = 0.3
#: Step 10: the most passes of the search (a next pass starts from the centre of the region
#: pixels outside the circles found).
MERGED_PASSES = 3
#: Step 10: the circle search. The trials of each circle, the seed of the random sample, the
#: tolerance of a candidate on a circle (relative to ``r``, not below the minimum in px), the
#: most circles, and the smallest distance between two centres (relative to ``ball_r_min_px``;
#: a circle nearer to a circle found before is the edge of the light inside the same image).
MERGED_TRIALS = 400
MERGED_TRIES = 40
MERGED_SEED = 0
MERGED_TOLERANCE_FRACTION = 0.04
MERGED_TOLERANCE_MIN_PX = 1.5
MERGED_MAX_CIRCLES = 4
MERGED_SEPARATION_FRACTION = 0.2
#: Step 10: the refinement of one circle does not use the pixels inside the other circles, each
#: this much larger (px).
MERGED_MASK_MARGIN_PX = 2.0
#: Step 10: the part of the uncertainty of a ball image in a merged region, relative to ``r``.
MERGED_SIGMA_FRACTION = 0.02
#: Step 10 (version 1.6.0, issue #241): two circles of one region are the same ball image if
#: less than this part of the area of one of them is outside the other one (``own_part``). Two
#: equal circles with their centres 0.157 r apart have this part: the rule is the rule
#: ``MERGED_SEPARATION_FRACTION`` (the same image if the centres are near) for two circles of
#: different radii. Of the two, the circle with the larger arc of edge points stays; if the frame
#: cuts one of them, the circle whose refinement with the pixels of the two circles moves less,
#: and only if it moves ``shading.MAX_SHIFT_FRACTION`` x ``r`` or less (``_without_same_image``).
MERGED_OWN_PART_MIN = 0.10
#: Step 10 (version 1.8.0, issue #302; ``_replace_same_image``): a circle of the search near the
#: refined circle of step 5 is the same ball image if a refinement from it moves more than this
#: part of the distance of the two circles. Measured on the stress set of
#: ``flopshot.synth.study.marking.stress`` (synthetic frames): see vision-design.md section 7.3,
#: step 10.
SAME_IMAGE_MOVE_FRACTION = 0.5
#: Step 10 (``_replace_same_image``): the most runs of that refinement, each from the result of
#: the run before (one run can stop before the end: the limit of the iterations of step 6a).
SAME_IMAGE_RUNS = 2
#: Step 11 (version 1.4.0): the grey level of the saturated core of a lost region, and the
#: area limits of a core part relative to pi x ``ball_r_max_px``^2.
SATURATED_CORE_LEVEL = 250
SATURATED_CORE_MIN_AREA = 0.25
SATURATED_CORE_MAX_AREA = 1.6
#: Step 11: it runs only in a frame with a club observation of this confidence or more (the
#: setting ``club_confidence_min`` of the club step; review of the integration, J1 and J2).
SATURATED_CORE_CLUB_CONFIDENCE = 0.3
#: Step 11: the part of the uncertainty of the centre and the radius, relative to ``r`` (the
#: head on the edge pulls the circle: error up to 0.13 r on full-size frames, review J3).
SATURATED_CORE_SIGMA_FRACTION = 0.07
#: Step 12 (version 1.5.0, issue #100): it runs for a region of this many ball images or more
#: (area, relative to pi x ``ball_r_min_px``^2) that steps 4 to 10 do not explain. The most
#: images of one region without a flash count. The largest area of disagreement of the outline
#: of the start (relative to pi r^2: a region that is not a chain of discs, for example a club
#: head, stops there). The largest fit ratio of the region. The measurements that give the two
#: limits are in vision-design.md, section 7.3, step 12 (the one source of these numbers).
OVERLAP_MIN_AREA_FACTOR = 1.3
OVERLAP_N_MAX = 8
OVERLAP_MISMATCH_MAX = 0.7
OVERLAP_FIT_RATIO_MAX = 3.5
#: Step 12: the smallest step between two ball images (ball diameters) for which the centres
#: are used; below it see ``balls_in_chain``. At the smallest step the centres are less exact
#: than far apart (0.4 to 0.5 diameters: RMS 0.13 px at 0.5 m and 0.26 px at 0.7 m; from 0.5
#: up: 0.11 px to 0.13 px; vision-design.md, section 7.3, step 12); the overlap part of the
#: uncertainty covers this. The brightness ratio above which the brighter image of such a pair
#: is the ball at rest (it has the light of 2 flashes or more).
OVERLAP_STEP_MIN_D = 0.4
OVERLAP_REST_RATIO = 1.5
#: Step 12: the overlap part of the uncertainty of a centre, relative to ``r``: a base and a
#: gain with the part of the disc that other discs cover.
OVERLAP_SIGMA_FRACTION = 0.002
OVERLAP_SIGMA_GAIN = 0.004
#: Step 12: the largest fit ratio of the disc of one image (the residuals of the tee and of the
#: saturated ball at rest are in the disc of the ball at rest).
OVERLAP_BALL_RATIO_MAX = 6.0
#: Step 12: the most images of one region that do not show the shading of a lit sphere
#: (``overlap.unshaded``): only the ball at rest has the light of more than one flash and can be
#: saturated inside, thus one, and it must be the brightest image of the fit.
OVERLAP_UNSHADED_MAX = 1
#: Step 12, the time (review of pull request #236, F3). Stage 2 (the slow part) runs only if
#: each radius of the start is in the range of the context with this margin (relative): pieces
#: of the mat give start radii of 9 to 200 x ``ball_r_min_px``, a tee 0.5 to 0.8 x, the chains
#: of the renders 1.0 x to 0.8 x ``ball_r_max_px``. And at most ``OVERLAP_FITS_MAX`` regions of
#: one frame get stage 2 (in the order of the regions; the others keep the observations of
#: step 10): a slow shot has one chain in a frame.
OVERLAP_START_RADIUS_MARGIN = 0.2
OVERLAP_FITS_MAX = 3
#: Step 13 (version 1.10.0, issue #327; ``clublight.py``): a region that steps 4 to 12 do not
#: explain is lost if its pixels outside the circles found are this many ball images or more
#: (area, relative to pi x ``ball_r_min_px``^2).
CLUB_LIGHT_MIN_AREA = 0.3
#: Step 13: the gates of a refined circle: the largest move from the first to the second run (px),
#: and the largest uncertainty of the fit relative to ``r``.
CLUB_LIGHT_AGREE_PX = 1.0
CLUB_LIGHT_FIT_SIGMA_MAX = 0.004
#: Step 13: the part of the uncertainty of the centre and of the radius for the sectors of the
#: outline that the refinement did not use, relative to ``r``.
CLUB_LIGHT_SIGMA_FRACTION = 0.008
#: The boxes for the associate step (``occluder``): the rule of the club head of detector
#: 1.2.0, 2 ball images or more, confidence 0.5.
OCCLUDER_MIN_BALL_AREAS = 2.0
OCCLUDER_CONFIDENCE = 0.5


@dataclass(frozen=True, slots=True, eq=False)
class EdgePoints:
    """The edge points of step 4 (image coordinates, px)."""

    #: (n, 2) the kept points.
    points: np.ndarray
    #: (n,) the gradient at each point (grey levels for each pixel): the weight of the fit.
    gradients: np.ndarray
    #: (n,) the direction of the radial line of each point (radians from +x toward +y).
    angles: np.ndarray


def _sample(image: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Bicubic samples of ``image`` at the points ``(x, y)`` (OpenCV ``remap``)."""
    mx = np.asarray(x, dtype=np.float32)
    my = np.asarray(y, dtype=np.float32)
    out = cv2.remap(image, mx, my, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return out.astype(np.float64)


def edge_points(
    image: np.ndarray,
    x: float,
    y: float,
    r: float,
    *,
    rays: int = EDGE_RAYS,
    min_gradient: float = EDGE_MIN_GRADIENT,
    inside: np.ndarray | None = None,
    inside_origin: tuple[int, int] = (0, 0),
) -> EdgePoints:
    """Step 4: the edge points of a bright disc near ``(x, y)`` with a radius of about ``r``.

    ``image``: 2-D, any number type (a mean of frames is permitted). Public, so that the
    fixture solver can take the points, remove the points of a sector (the seat of a fixture
    ball) and give the rest to ``fit_circle``.

    The edge of a line is the maximum of its falling gradient. ``inside`` (version 1.7.0, issue
    #295): ``None`` (the default, which the fixture solver uses) gives the points of version
    1.6.1 and before, bit for bit. The detector gives a bool image: the pixels of the region
    and of the holes in it (``filled_region``). Then a maximum that is the near edge of a dark
    mark is not used: the edge of its line is the outermost other local maximum
    (``mark_edge_index``). ``inside`` can be only a window of the image that contains the
    samples of all the lines: ``inside_origin`` is its first pixel ``(x0, y0)``.
    """
    img = np.asarray(image, dtype=np.float32)
    angles = np.linspace(0.0, 2.0 * math.pi, rays, endpoint=False)
    s = np.arange(EDGE_INNER_FACTOR * r, EDGE_OUTER_FACTOR * r, EDGE_STEP_PX)
    ca, sa = np.cos(angles), np.sin(angles)
    px, py = x + np.outer(ca, s), y + np.outer(sa, s)
    prof = _sample(img, px, py)  # (rays, samples)
    grad = -np.gradient(prof, EDGE_STEP_PX, axis=1)
    i = np.argmax(grad[:, 1:-1], axis=1) + 1
    rows = np.arange(rays)
    if inside is not None:
        h, w = img.shape
        x0, y0 = inside_origin
        ix = np.clip(np.rint(px).astype(np.intp), 0, w - 1)
        iy = np.clip(np.rint(py).astype(np.intp), 0, h - 1)
        i = mark_edge_index(prof, grad, i, r, min_gradient, inside[iy - y0, ix - x0])
    g0, g1, g2 = grad[rows, i - 1], grad[rows, i], grad[rows, i + 1]
    den = g0 - 2.0 * g1 + g2
    safe = np.where(den < 0.0, den, -1.0)
    off = np.where(den < 0.0, 0.5 * (g0 - g2) / safe, 0.0)
    rr = s[i] + off * EDGE_STEP_PX
    keep = g1 > min_gradient
    pts = np.stack([x + rr * ca, y + rr * sa], axis=1)
    return EdgePoints(pts[keep], g1[keep], angles[keep])


def mark_edge_index(
    prof: np.ndarray,
    grad: np.ndarray,
    i: np.ndarray,
    r: float,
    min_gradient: float,
    inside: np.ndarray,
) -> np.ndarray:
    """Step 4 of version 1.7.0 (issue #295). ``prof``: the grey levels of the lines (rays x
    samples, from the inside out); ``grad``: their falling gradient; ``i``: the index of the
    maximum of ``grad`` of each line; ``inside`` (bool, the shape of ``prof``): the sample is a
    pixel of the region or of a hole in it. Returns the index of the edge of each line.

    A candidate is a local maximum of ``grad`` of more than ``min_gradient``. Its drop: the
    highest grey level in the ``EDGE_RISE_WINDOW`` / 2 x ``r`` before it, minus the lowest grey
    level in the ``EDGE_RISE_WINDOW`` x ``r`` after it. Its rise: the highest grey level after
    that lowest one (in the same window), minus the lowest one. A candidate is the near edge of
    a dark mark if its rise is more than ``EDGE_RISE_FRACTION`` x its drop (the grey level comes
    back on the far side of the mark) and its lowest sample is ``inside`` (a mark is in the ball
    image; a gap to another bright object is not). The edge of a line is ``i`` if ``i`` is not
    the near edge of a mark, else the outermost candidate that is not; if there is no such
    candidate, ``i`` (step 5a and the outlier step of ``fit_circle`` then remove the point; the
    sector of a removed point does not go into step 6a). Thus a line without a mark keeps the
    point of version 1.6.1. A limit: for a mark less than ``EDGE_RISE_WINDOW`` x ``r`` from the
    outline, the lowest sample is usually the background outside the ball; then the mark is not
    found here, and step 5a removes its point."""
    rays, n = prof.shape
    win = max(4, round(EDGE_RISE_WINDOW * r / EDGE_STEP_PX))
    g0, g1, g2 = grad[:, :-2], grad[:, 1:-1], grad[:, 2:]
    pr, pc = np.nonzero((g1 > g0) & (g1 >= g2) & (g1 > min_gradient))
    pc = pc + 1
    if pr.size == 0:
        return i
    k = np.arange(pr.size)
    after_idx = np.minimum(pc[:, None] + 1 + np.arange(win)[None, :], n - 1)
    after = prof[pr[:, None], after_idx]
    j = np.argmin(after, axis=1)
    low = after[k, j]
    # The highest grey level after the lowest one: the maximum of the rest of the window.
    rest_max = np.maximum.accumulate(after[:, ::-1], axis=1)[:, ::-1]
    rise = rest_max[k, j] - low
    half = win // 2
    before = prof[pr[:, None], np.maximum(pc[:, None] - half + np.arange(half + 1)[None, :], 0)]
    drop = before.max(axis=1) - low
    mark = (rise > EDGE_RISE_FRACTION * drop) & inside[pr, after_idx[k, j]]
    max_is_mark = np.zeros(rays, dtype=bool)
    max_is_mark[pr[mark & (pc == i[pr])]] = True
    if not max_is_mark.any():
        return i
    outer = np.full(rays, -1, dtype=np.intp)
    np.maximum.at(outer, pr[~mark], pc[~mark])
    return np.where(max_is_mark & (outer >= 0), outer, i)


def filled_region(
    search: RegionSearch, region: Region, x: float, y: float, reach: float
) -> tuple[int, int, np.ndarray]:
    """Step 4 (version 1.7.0): the pixels of ``region`` and of the holes in it, in the square of
    ``reach`` around ``(x, y)`` (a point of the image), as ``(x0, y0, mask)`` (the mask of the
    window whose first pixel is ``(x0, y0)``). A hole: the pixels of other labels that are not
    connected to the edge of the square (8-connected), for example the dark marks of a marked
    ball that the close of step 2 does not fill."""
    labels = search.labels
    assert labels is not None
    h, w = labels.shape
    x0, x1 = max(0, math.floor(x - reach)), min(w, math.ceil(x + reach) + 1)
    y0, y1 = max(0, math.floor(y - reach)), min(h, math.ceil(y + reach) + 1)
    own = labels[y0:y1, x0:x1] == region.label
    _, parts = cv2.connectedComponents((~own).astype(np.uint8), connectivity=8)
    border = np.unique(np.concatenate([parts[0, :], parts[-1, :], parts[:, 0], parts[:, -1]]))
    hole = ~own & ~np.isin(parts, border)
    return x0, y0, own | hole


def _disc_stats(image: np.ndarray, x: float, y: float, r: float) -> tuple[float, float]:
    """The mean grey level and the part of the pixels at 255 of the pixels whose centres are
    inside the circle."""
    h, w = image.shape
    x0, x1 = max(0, math.floor(x - r)), min(w, math.ceil(x + r) + 1)
    y0, y1 = max(0, math.floor(y - r)), min(h, math.ceil(y + r) + 1)
    if x0 >= x1 or y0 >= y1:
        return 0.0, 0.0
    xs = np.arange(x0, x1, dtype=np.float64)[None, :]
    ys = np.arange(y0, y1, dtype=np.float64)[:, None]
    inside = (xs - x) ** 2 + (ys - y) ** 2 <= r * r
    values = image[y0:y1, x0:x1][inside]
    if values.size == 0:
        return 0.0, 0.0
    return float(values.mean()), float(np.count_nonzero(values == 255)) / values.size


def _accept(fit: CircleFit, context: DetectContext, max_rms_px: float) -> bool:
    return (
        context.ball_r_min_px <= fit.r <= context.ball_r_max_px
        and fit.n_points >= ACCEPT_MIN_POINTS
        and fit.arc_deg >= ACCEPT_MIN_ARC_DEG
        and fit.rms_px <= max_rms_px
    )


class _FitMask:
    """The pixels that the shading refinement of one circle ``fit`` may use (step 6a): not in
    another bright region, not in the outer part of a sector around an edge point that the
    circle fit removed, and (version 1.7.0) not a dark pixel of a mark (``mark_pixels``).

    ``window`` makes the mask only for the window that the refinement reads (issue #372). The
    window is not the same for each refinement of a circle: the second run of step 6b starts
    from the result of the first one. The sectors and the marks depend only on ``edges`` and
    ``fit``: they are made one time and kept for each window."""

    def __init__(
        self,
        image: np.ndarray,
        region: Region,
        search: RegionSearch,
        edges: EdgePoints,
        fit: CircleFit,
    ) -> None:
        self.fit = fit
        self._image = image
        self._region = region
        self._search = search
        self._edges = edges
        self._removed: list[tuple[int, int, np.ndarray]] | None = None

    def window(
        self, x0: int, x1: int, y0: int, y1: int, exclude: Sequence[CircleFit] = ()
    ) -> np.ndarray:
        """The mask of the window (bool, ``(y1 - y0, x1 - x0)``), without the pixels inside the
        circles ``exclude`` (each ``MERGED_MASK_MARGIN_PX`` larger)."""
        assert self._search.labels is not None
        labels = self._search.labels[y0:y1, x0:x1]
        use = (labels == 0) | (labels == self._region.label)
        if self._removed is None:
            parts = (self._sectors(), self._marks())
            self._removed = [part for part in parts if part is not None]
        for px, py, part in self._removed:
            # The common pixels of the window and of the part.
            cx0, cx1 = max(x0, px), min(x1, px + part.shape[1])
            cy0, cy1 = max(y0, py), min(y1, py + part.shape[0])
            if cx0 < cx1 and cy0 < cy1:
                use[cy0 - y0 : cy1 - y0, cx0 - x0 : cx1 - x0] &= ~part[
                    cy0 - py : cy1 - py, cx0 - px : cx1 - px
                ]
        if exclude:
            use &= ~_disc_mask((x0, x1, y0, y1), exclude, MERGED_MASK_MARGIN_PX)
        return use

    def _sectors(self) -> tuple[int, int, np.ndarray] | None:
        """The outer parts of the sectors around the removed edge points, as ``(x0, y0, mask)``;
        ``None`` if the circle fit removed no point."""
        fit = self.fit
        bad = self._edges.angles[~fit.inliers]
        if not bad.size:
            return None
        h, w = self._image.shape
        reach = fit.r + shading.WINDOW_OUT_PX + 1.0
        x0, x1 = max(0, math.floor(fit.x - reach)), min(w, math.ceil(fit.x + reach) + 1)
        y0, y1 = max(0, math.floor(fit.y - reach)), min(h, math.ceil(fit.y + reach) + 1)
        dx = np.arange(x0, x1, dtype=np.float64)[None, :] - fit.x
        dy = np.arange(y0, y1, dtype=np.float64)[:, None] - fit.y
        ang = np.arctan2(dy, dx)
        outer = (dx * dx + dy * dy) > (shading.SECTOR_INNER * fit.r) ** 2
        half = math.radians(180.0 / EDGE_RAYS + shading.SECTOR_HALF_DEG)
        near = np.zeros(ang.shape, dtype=bool)
        for a in bad:
            near |= np.abs((ang - a + math.pi) % (2.0 * math.pi) - math.pi) <= half
        return x0, y0, near & outer

    def _marks(self) -> tuple[int, int, np.ndarray] | None:
        fit = self.fit
        return mark_pixels(self._image, fit.x, fit.y, fit.r, self._search.background_level)


def mark_pixels(
    image: np.ndarray, x: float, y: float, r: float, background: float
) -> tuple[int, int, np.ndarray] | None:
    """Step 6a (version 1.7.0, issue #295): the dark pixels of marks inside the circle ``(x, y,
    r)``, as ``(x0, y0, mask)`` (the mask of the window whose first pixel is ``(x0, y0)``), or
    ``None`` if they are less than ``MARK_MIN_SHARE`` x pi r^2 (see the constants ``MARK_*``).
    The refinement models a ball of one albedo: a dark mark is a large negative residual. The
    robust weight reduces it, but the marks still move the centre (median error 0.091 px
    without this mask against 0.066 px with it, black ``a1`` at 0.5 m, the 8 random orientations
    of the fragment run, vision-design.md section 7.3)."""
    h, w = image.shape
    reach = r + MARK_WINDOW_OUT_PX
    x0, x1 = max(0, math.floor(x - reach)), min(w, math.ceil(x + reach) + 1)
    y0, y1 = max(0, math.floor(y - reach)), min(h, math.ceil(y + reach) + 1)
    if x1 - x0 < 3 or y1 - y0 < 3 or r <= 2.0:
        return None
    win = np.ascontiguousarray(image[y0:y1, x0:x1])
    k = max(3, round(MARK_CLOSE_FRACTION * r) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    closed = cv2.morphologyEx(win, cv2.MORPH_CLOSE, kernel).astype(np.float64)
    level = closed - background
    dark = (win.astype(np.float64) < closed - MARK_DARK_FRACTION * np.maximum(level, 0.0)) & (
        level > MARK_MIN_CONTRAST
    )
    dy = np.arange(y0, y1, dtype=np.float64)[:, None] - y
    dx = np.arange(x0, x1, dtype=np.float64)[None, :] - x
    dark &= dx * dx + dy * dy < (r - 1.0) ** 2
    if np.count_nonzero(dark) < MARK_MIN_SHARE * math.pi * r * r:
        return None
    if MARK_GROW_PX > 0:
        g = 2 * MARK_GROW_PX + 1
        dark = cv2.dilate(dark.astype(np.uint8), np.ones((g, g), np.uint8)).astype(bool)
    return x0, y0, dark


def _pixel_box(region: Region) -> tuple[int, int, int, int]:
    """The box of a region as ``(x0, x1, y0, y1)``: the first pixel and the end of the columns,
    then of the rows."""
    return (
        round(region.box_x_min + 0.5),
        round(region.box_x_max + 0.5),
        round(region.box_y_min + 0.5),
        round(region.box_y_max + 0.5),
    )


def region_contrast(image: np.ndarray, region: Region, search: RegionSearch) -> float:
    """The contrast of a region: the 95th percentile of its pixels minus the background
    level (grey levels)."""
    labels = search.labels
    assert labels is not None
    x0, x1, y0, y1 = _pixel_box(region)
    values = image[y0:y1, x0:x1][labels[y0:y1, x0:x1] == region.label]
    if values.size == 0:
        return 0.0
    return max(0.0, float(np.percentile(values, 95)) - search.background_level)


def edge_threshold(contrast: float) -> float:
    """Step 4: the smallest gradient of an edge point of a region with this contrast:
    ``EDGE_GRADIENT_FRACTION x contrast``, not below ``EDGE_GRADIENT_FLOOR`` (the noise) and not
    above ``EDGE_MIN_GRADIENT`` (the value of the first version, thus the same points for a
    ball of 100 grey levels of contrast or more)."""
    return min(EDGE_MIN_GRADIENT, max(EDGE_GRADIENT_FLOOR, EDGE_GRADIENT_FRACTION * contrast))


@dataclass(frozen=True, slots=True)
class _Refined:
    """The circle and the uncertainty of step 6a and 7 for a refined ball (see the module
    text)."""

    x: float
    y: float
    r: float
    centre_sigma_px: float
    r_sigma_px: float
    #: The RMS term of the confidence (px).
    rms_px: float


def _fit_ratio_max(saturated: float) -> float:
    """Step 6a: the limit of the fit ratio for a disc with this saturated fraction."""
    return FIT_RATIO_MAX_SATURATED if saturated >= SATURATED_FIT_FRACTION else FIT_RATIO_MAX


def _sigma_ratio(ratio: float, saturated: float) -> float:
    """Steps 7 and 8: the fit ratio that the uncertainty and the confidence use (limited to
    ``FIT_RATIO_MAX`` for a disc of ``SATURATED_FIT_FRACTION`` or more saturated)."""
    if saturated >= SATURATED_FIT_FRACTION and math.isfinite(ratio):
        return min(ratio, FIT_RATIO_MAX)
    return ratio


def _background_saturated(image: np.ndarray, c: shading.ShadedCircle) -> bool:
    """Step 6a (version 1.10.0, issue #318): the disc of ``c`` is saturated, more than
    ``SATURATED_RING_MAX`` of the background around it too (the mat, on the two sides of the
    tee), and the background is not a plane: the RMS of its residuals is more than
    ``SATURATED_RING_RMS_DN``."""
    if not c.outside_rms_dn > SATURATED_RING_RMS_DN:
        return False
    if _disc_stats(image, c.x, c.y, c.r)[1] < SATURATED_FIT_FRACTION:
        return False
    h, w = image.shape
    reach = c.r + SATURATED_RING_OUT_PX
    x0, x1 = max(0, math.floor(c.x - reach)), min(w, math.ceil(c.x + reach) + 1)
    y0, y1 = max(0, math.floor(c.y - reach)), min(h, math.ceil(c.y + reach) + 1)
    if x0 >= x1 or y0 >= y1:
        return False
    dx, dy = np.arange(x0, x1)[None, :] - c.x, np.arange(y0, y1)[:, None] - c.y
    d = np.hypot(dx, dy)
    inside = (d > c.r + SATURATED_RING_IN_PX) & (d < reach)
    ring = image[y0:y1, x0:x1][inside] == 255
    if not np.count_nonzero(ring) > SATURATED_RING_MAX * max(1, ring.size):
        return False
    # The angle from the direction down in the image: positive to the right.
    down = np.degrees(np.arctan2(*np.broadcast_arrays(dx, dy)))[inside]
    for side in (down, -down):
        part = ring[(side >= SATURATED_RING_SIDE_FROM_DEG) & (side < SATURATED_RING_SIDE_TO_DEG)]
        if not np.count_nonzero(part) > SATURATED_RING_SIDE_MIN * max(1, part.size):
            return False
    return True


def _saturated_move(again: shading.ShadedCircle | None, shaded: shading.ShadedCircle) -> float:
    """Step 6a (version 1.8.0): the move (px) of the run ``again`` from the result ``shaded``:
    the larger of the move of the centre and of the change of the radius; ``math.inf`` without a
    result (``SATURATED_AGREE_FRACTION``)."""
    if again is None:
        return math.inf
    move = max(math.hypot(again.x - shaded.x, again.y - shaded.y), abs(again.r - shaded.r))
    return move if math.isfinite(move) else math.inf


def _replaced_centre_fraction(ratio: float) -> float:
    """Step 7 (version 1.11.0, issue #513): the lower limit of the uncertainty of the centre,
    relative to the radius, for the fit ratio ``ratio`` with a replaced noise. A ratio near the
    limit ``FIT_RATIO_MAX`` can be a wrong fit of a ball with the light of 4 or 5 flashes."""
    part = (ratio - REPLACED_RATIO_FROM) / (REPLACED_RATIO_TO - REPLACED_RATIO_FROM)
    return EDGE_BIAS_FRACTION + (REPLACED_SIGMA_FRACTION - EDGE_BIAS_FRACTION) * min(
        1.0, max(0.0, part)
    )


def _replaced_noise_sigma(
    sigma: float, r: float, replaced: bool, fraction: float = EDGE_BIAS_FRACTION
) -> float:
    """Step 7 (version 1.11.0, issue #513): the uncertainty ``sigma`` (px) of a refined circle, not
    below ``fraction`` x ``r`` if the noise of its fit ratio is a replacement
    (``shading.limit_noise_dn``). The grey curve of a real camera is not linear. It moves the
    centre of the fit toward the light by approximately 0.6 px to 0.75 px and makes the radius
    approximately 0.5 px too small, and the fit ratio does not show it. A lower limit, not one
    more part of the sum: the model part of step 7 already grows with the fit ratio."""
    return max(sigma, fraction * r) if replaced else sigma


def _model_sigma(shaded: shading.ShadedCircle, saturated: float) -> tuple[float, float]:
    """Step 7 for a refined circle: the uncertainty of the centre and of the radius (px).
    ``saturated``: the saturated fraction of the disc."""
    ratio = _sigma_ratio(shaded.fit_ratio, saturated)
    known = math.isfinite(ratio)
    excess = max(0.0, ratio - 1.0) if known else 0.0
    inflate = max(1.0, ratio) if known else 1.0
    model = MODEL_SIGMA_FRACTION * shaded.r * (1.0 + FIT_RATIO_GAIN * excess)
    sat = SATURATION_SIGMA_FRACTION * saturated * shaded.r
    centre = math.sqrt((shaded.centre_sigma_px * inflate) ** 2 + model**2 + sat**2)
    radius = math.sqrt((shaded.r_sigma_px * inflate) ** 2 + model**2 + sat**2)
    fraction = _replaced_centre_fraction(inflate)
    centre = _replaced_noise_sigma(centre, shaded.r, shaded.noise_replaced, fraction)
    radius = _replaced_noise_sigma(radius, shaded.r, shaded.noise_replaced)
    return max(SIGMA_MIN_PX, centre), max(SIGMA_MIN_PX, radius)


def cut_part(x: float, y: float, r: float, shape: tuple[int, ...]) -> float:
    """The part of the area of the circle ``(x, y, r)`` that is outside the frame (0 to 1).
    ``shape``: height, width. The frame contains the pixel centres 0 to width - 1 and 0 to
    height - 1: its edges are at -0.5 and width - 0.5 (height - 0.5). 0.0 exactly for a circle
    that the frame does not cut, and more than 0 for each circle that it cuts."""
    h, w = shape[0], shape[1]
    if not (r > 0.0 and math.isfinite(x + y + r)):
        return 0.0
    if x - r >= -0.5 and x + r <= w - 0.5 and y - r >= -0.5 and y + r <= h - 0.5:
        return 0.0
    u = (np.arange(_CUT_GRID) + 0.5) / _CUT_GRID * 2.0 - 1.0
    gx, gy = np.meshgrid(u, u)
    disc = gx * gx + gy * gy <= 1.0
    px, py = x + r * gx, y + r * gy
    inside = (px >= -0.5) & (px <= w - 0.5) & (py >= -0.5) & (py <= h - 0.5)
    part = 1.0 - np.count_nonzero(inside & disc) / np.count_nonzero(disc)
    # More than 0 for each circle that the frame cuts, also by less than one sample.
    return float(max(part, 1e-6))


#: The samples across the circle of ``cut_part`` (the part is exact to about 0.002).
_CUT_GRID = 200


def cut_sigma_px(part: float, r: float) -> float:
    """Step 7, the part of the uncertainty of a circle that the frame cuts (px)."""
    return CUT_SIGMA_FRACTION * max(0.0, part) * r


#: ``_refine``: the circle gives no observation (a circle that the frame cuts by more than
#: ``CUT_PART_MAX``, or a cut circle without a refinement that can be used).
_NO_OBSERVATION = "no observation"


def _refine(
    image: np.ndarray,
    context: DetectContext,
    search: RegionSearch,
    mask: _FitMask,
    exclude: Sequence[CircleFit] = (),
    *,
    saturated_limit: bool = True,
    cache: dict[tuple[float, ...], shading.ShadedCircle | None] | None = None,
) -> _Refined | str | None:
    """Step 6a and its gates for the circle of ``mask`` (of step 5, or of step 10), without the
    pixels inside the circles ``exclude``: the refined circle; ``None`` if it is not used (then
    the circle of step 5 with its strict gate); ``_NO_OBSERVATION`` if the circle gives no
    observation.
    ``saturated_limit`` (version 1.8.0; false only in the first try of ``_observe_step5``): the
    limit of the fit ratio of a saturated disc is ``FIT_RATIO_MAX_SATURATED``, and a saturated
    disc whose refined radius is larger gets the second run of step 6b (else ``FIT_RATIO_MAX``
    for each disc and the rules of 1.7.0). ``cache``: the results of
    the refinements of earlier calls with the same ``mask`` and ``exclude``.

    A circle that the frame cuts (version 1.6.0, issue #241). The circle of step 5 of a cut
    ball image is too small and its centre is inside the frame (6 px to 21 px wrong for a cut of
    50 % to 90 %), thus the gate of the shift refused a refinement that was correct, and the
    detector gave the circle of step 5. Now, only if the frame cuts the refined circle: a
    refinement that the gate of the shift refuses, and that moves ``CUT_SHIFT_FRACTION_MAX`` x
    ``r`` or less, runs a second time from its own result (the window of the pixels is then
    around the right place), and it is used if the second result agrees with the first
    (``CUT_AGREE_PX``). The other gates do not change, and a circle that the frame does not
    cut keeps the gate of the shift. A
    circle with a cut part of more than ``CUT_PART_MAX`` gives no observation, and a cut circle
    without a refinement gives no observation (the circle of step 5 is not given: its error is
    far more than its uncertainty)."""
    fit = mask.fit
    use = partial(mask.window, exclude=exclude)

    def run(x: float, y: float, r: float) -> shading.ShadedCircle | None:
        key = (x, y, r)
        if cache is not None and key in cache:
            return cache[key]
        out = shading.refine_circle(
            image,
            x,
            y,
            r,
            use=use,
            background=search.background_level,
            camera_model=context.camera_model,
        )
        if cache is not None:
            cache[key] = out
        return out

    def passes(c: shading.ShadedCircle) -> bool:
        """The gates of step 6a without the gate of the shift."""
        if not (
            math.isfinite(c.centre_sigma_px)
            and context.ball_r_min_px <= c.r <= context.ball_r_max_px
        ):
            return False
        if _background_saturated(image, c):
            return False
        if not c.fit_ratio > FIT_RATIO_MAX:
            return True
        if not saturated_limit:
            return False
        return not c.fit_ratio > _fit_ratio_max(_disc_stats(image, c.x, c.y, c.r)[1])

    cut5 = cut_part(fit.x, fit.y, fit.r, image.shape)
    shaded = run(fit.x, fit.y, fit.r)
    if shaded is None:
        return _NO_OBSERVATION if cut5 > 0.0 else None
    limit = shading.MAX_SHIFT_FRACTION * fit.r
    near = (
        math.hypot(shaded.x - fit.x, shaded.y - fit.y) <= limit and abs(shaded.r - fit.r) <= limit
    )
    part = cut_part(shaded.x, shaded.y, shaded.r, image.shape)
    shift = max(math.hypot(shaded.x - fit.x, shaded.y - fit.y), abs(shaded.r - fit.r))
    # Version 1.8.0 (issue #302): with ``saturated_limit``, also a saturated disc whose refined
    # radius is larger gets the second run: the circle of step 5 of a saturated ball is too small
    # (the edge is inside the saturated disc), as the circle of step 5 of a cut image is wrong.
    # A refinement that makes the circle smaller is not this case (a circle of step 5 on two
    # ball images; measured: 70.8 px to 61.1 px, V4 CI, full-irons, study-7, 0.5 m, record 2).
    second = part > 0.0 or (
        saturated_limit
        and not near
        and shaded.r > fit.r
        and _disc_stats(image, shaded.x, shaded.y, shaded.r)[1] >= SATURATED_FIT_FRACTION
    )
    if not near and second and shift <= CUT_SHIFT_FRACTION_MAX * fit.r and passes(shaded):
        # The second run, from the result of the first.
        again = run(shaded.x, shaded.y, shaded.r)
        if (
            again is not None
            and passes(again)
            and math.hypot(again.x - shaded.x, again.y - shaded.y) <= CUT_AGREE_PX
            and abs(again.r - shaded.r) <= CUT_AGREE_PX
        ):
            shaded, near = again, True
            part = cut_part(shaded.x, shaded.y, shaded.r, image.shape)
    if not (near and passes(shaded)):
        # The frame cuts the circle (of step 5, or of a refinement that the other gates accept):
        # the circle of step 5 is not given.
        return _NO_OBSERVATION if cut5 > 0.0 or (part > 0.0 and passes(shaded)) else None
    if part > CUT_PART_MAX:
        return _NO_OBSERVATION
    if (
        shaded.fit_ratio > FIT_RATIO_MAX
        and _saturated_move(run(shaded.x, shaded.y, shaded.r), shaded)
        > SATURATED_AGREE_FRACTION * shaded.r
    ):
        # Version 1.8.0 (review of pull request #312, finding F1): a refinement that passes only
        # with the limit of a saturated disc must stay where it is: a run from its result.
        return _NO_OBSERVATION if cut5 > 0.0 or part > 0.0 else None
    _, saturated = _disc_stats(image, shaded.x, shaded.y, shaded.r)
    c_sig, r_sig = _model_sigma(shaded, saturated)
    if part > 0.0:
        extra = cut_sigma_px(part, shaded.r)
        c_sig, r_sig = math.hypot(c_sig, extra), math.hypot(r_sig, extra)
    if c_sig > REFINED_SIGMA_MAX_FRACTION * shaded.r:
        # Version 1.11.1 (issue #513): the pixels do not define this circle.
        return _NO_OBSERVATION if cut5 > 0.0 or part > 0.0 else None
    ratio = _sigma_ratio(shaded.fit_ratio, saturated)
    rms = CONFIDENCE_RMS_PX * max(0.0, ratio - 1.0) if math.isfinite(ratio) else 0.0
    return _Refined(shaded.x, shaded.y, shaded.r, c_sig, r_sig, rms)


@dataclass(frozen=True, slots=True)
class _Step5:
    """The result of steps 4 to 6 for one region."""

    #: The edge points and the accepted circle: the first circle for the refinement.
    edges: EdgePoints
    fit: CircleFit
    #: The other accepted circle (step 5a or step 5), for the refinement if the refinement of
    #: the first circle is not used; ``None`` if there is no other.
    other: tuple[EdgePoints, CircleFit] | None
    #: The RMS of the residuals of the circle of step 5 (before step 5a): the strict gate.
    rms5_px: float


def _edge_circle(
    image: np.ndarray, region: Region, context: DetectContext, search: RegionSearch
) -> _Step5 | None:
    """Steps 4 to 6 for one region: the edge points and the accepted circles (``_Step5``), or
    ``None``. A ``ValueError`` of the fit of step 5a keeps the circle of step 5."""
    r0 = min(max(region.radius_px, context.ball_r_min_px), context.ball_r_max_px)
    contrast0 = region_contrast(image, region, search)
    reach = EDGE_OUTER_FACTOR * r0 + 2.0
    x0, y0, inside = filled_region(search, region, region.x, region.y, reach)
    edges = edge_points(
        image,
        region.x,
        region.y,
        r0,
        min_gradient=edge_threshold(contrast0),
        inside=inside,
        inside_origin=(x0, y0),
    )
    if edges.points.shape[0] < ACCEPT_MIN_POINTS:
        return None
    try:
        fit = fit_circle(edges.points, edges.gradients)
    except ValueError:
        return None
    try:
        trimmed: tuple[EdgePoints, CircleFit] | None = _fit_without_inner_points(edges, fit)
    except ValueError:
        trimmed = None
    if trimmed is not None and trimmed[1] is fit:
        trimmed = None
    ok5 = _accept(fit, context, ACCEPT_MAX_RMS_FRACTION_REFINE * fit.r)
    ok5a = trimmed is not None and _accept(
        trimmed[1], context, ACCEPT_MAX_RMS_FRACTION_REFINE * trimmed[1].r
    )
    # Step 6: the circle of step 5a first; the circle of step 5 is the other circle for the
    # refinement (or the first circle if step 5a gives no circle that passes the gate).
    c5 = (edges, fit) if ok5 else None
    c5a = trimmed if ok5a else None
    first, other = (c5a, c5) if c5a is not None else (c5, None)
    if first is None:
        return None
    return _Step5(first[0], first[1], other, fit.rms_px)


def _fit_without_inner_points(edges: EdgePoints, fit: CircleFit) -> tuple[EdgePoints, CircleFit]:
    """Step 5a (version 1.7.0, issue #295): while the RMS of the residuals of ``fit`` is more
    than ``INNER_TRIM_RMS_FRACTION`` x ``r`` and ``INNER_TRIM_RMS_MIN_PX``, the fit again
    without the points that are more than
    ``max(INNER_TRIM_MIN_PX, INNER_TRIM_FRACTION x r)`` inside the circle (at most
    ``INNER_TRIM_PASSES`` times, and only if ``ACCEPT_MIN_POINTS`` points or more remain). Such a
    point is the edge of a dark mark that step 4 kept (for example a mark on the dark side of the
    ball, where the outline is below the threshold). A point outside the circle (a tee, a club)
    stays for the outlier step of ``fit_circle``. Returns the points of the last fit and the
    fit (``edges`` and ``fit`` if nothing is removed). Raises ``ValueError`` as ``fit_circle``."""
    for _ in range(INNER_TRIM_PASSES):
        if fit.rms_px <= max(INNER_TRIM_RMS_MIN_PX, INNER_TRIM_RMS_FRACTION * fit.r):
            break
        inner = fit.residuals < -max(INNER_TRIM_MIN_PX, INNER_TRIM_FRACTION * fit.r)
        keep = ~inner
        if not inner.any() or int(np.count_nonzero(keep)) < ACCEPT_MIN_POINTS:
            break
        edges = EdgePoints(edges.points[keep], edges.gradients[keep], edges.angles[keep])
        fit = fit_circle(edges.points, edges.gradients)
    return edges, fit


def _observe_step5(
    image: np.ndarray,
    region: Region,
    context: DetectContext,
    search: RegionSearch,
    step5: _Step5,
) -> tuple[BallObservation | None, _FitMask, bool]:
    """Steps 6a to 8 for the circles of ``step5``: the observation, the circle that gave it with
    its mask of step 6a, and true if the observation comes after step 12 (``balls_in_region``):
    a refinement that passed only with the limit of a saturated disc, or the circle of step 5 of
    a saturated disc. The refinement of the first circle; if it is not used, the refinement of
    the other circle; if it is also not used, the first circle with the strict gate on the RMS
    of the circle of step 5.

    Version 1.8.0 (issue #302): the two circles first with the limit ``FIT_RATIO_MAX`` for each
    disc, then (if none of the two is used) with the limit of a saturated disc
    (``FIT_RATIO_MAX_SATURATED``). Thus a refinement that 1.7.0 used does not change."""
    pairs = [(step5.edges, step5.fit)]
    if step5.other is not None:
        pairs.append(step5.other)
    masks = [_FitMask(image, region, search, *p) for p in pairs]
    caches: list[dict[tuple[float, ...], shading.ShadedCircle | None]] = [{} for _ in masks]
    refined: _Refined | str | None = None
    used = masks[0]
    relaxed = False
    for saturated_limit in (False, True):
        relaxed = saturated_limit
        for mask, cache in zip(masks, caches, strict=True):
            refined = _refine(
                image,
                context,
                search,
                mask,
                saturated_limit=saturated_limit,
                cache=cache,
            )
            if refined is not None:
                used = mask
                break
        if refined is not None:
            break
    obs = _finish(image, region, context, search, used.fit, refined, step5.rms5_px)
    if obs is None:
        return obs, used, False
    late = relaxed if obs.refined else obs.saturated_fraction >= SATURATED_FIT_FRACTION
    return obs, used, late


def _observe(
    image: np.ndarray,
    region: Region,
    context: DetectContext,
    search: RegionSearch,
    mask: _FitMask,
    exclude: Sequence[CircleFit] = (),
) -> BallObservation | None:
    """Steps 6a to 8 for the circle of ``mask`` (step 10). ``exclude``: circles whose pixels the
    refinement must not use (the other ball images of a merged region)."""
    refined = _refine(image, context, search, mask, exclude)
    return _finish(image, region, context, search, mask.fit, refined, mask.fit.rms_px)


def _finish(
    image: np.ndarray,
    region: Region,
    context: DetectContext,
    search: RegionSearch,
    fit: CircleFit,
    refined: _Refined | str | None,
    strict_rms_px: float,
) -> BallObservation | None:
    """Steps 7 and 8: the observation of the refined circle, or of the circle ``fit`` if
    ``strict_rms_px`` passes the strict gate."""
    background = search.background_level
    if isinstance(refined, str):
        return None  # a circle that the frame cuts: no observation (step 6a)
    if refined is not None:
        cx, cy, cr = refined.x, refined.y, refined.r
        centre_sigma, r_sigma = refined.centre_sigma_px, refined.r_sigma_px
        rms_term = refined.rms_px
        brightness, saturated = _disc_stats(image, cx, cy, cr)
    else:
        # The circle of step 5 only with the strict gate, and with the bias of the side
        # light in its uncertainty (see the module text, step 7).
        if strict_rms_px > ACCEPT_MAX_RMS_PX:
            return None
        cx, cy, cr = fit.x, fit.y, fit.r
        brightness, saturated = _disc_stats(image, cx, cy, cr)
        # Version 1.8.0 (issue #302): the bias of the circle of step 5 of a saturated ball is
        # larger (see the module text, step 7).
        bias = (
            EDGE_BIAS_FRACTION_SATURATED
            if saturated >= SATURATED_FIT_FRACTION
            else EDGE_BIAS_FRACTION
        ) * fit.r
        centre_sigma = math.hypot(fit.centre_sigma_px, bias)
        r_sigma = math.hypot(fit.r_sigma_px, bias)
        rms_term = fit.rms_px
    contrast = max(0.0, brightness - background)
    confidence = (
        (fit.arc_deg / 360.0)
        * math.exp(-rms_term / CONFIDENCE_RMS_PX)
        * min(1.0, contrast / CONFIDENCE_CONTRAST)
    )
    return BallObservation(
        camera=context.camera,
        frame=context.frame,
        x=cx,
        y=cy,
        r=cr,
        confidence=float(min(1.0, max(0.0, confidence))),
        centre_sigma_px=centre_sigma,
        r_sigma_px=r_sigma,
        brightness=brightness,
        saturated_fraction=saturated,
        arc_deg=fit.arc_deg,
        merged=region.merged,
        refined=refined is not None,
    )


# --- Step 10: a region with more than one ball image ---------------------------------------


def outside_fraction(
    search: RegionSearch, region: Region, circles: list[tuple[float, float, float]]
) -> float:
    """The pixels of ``region`` that are more than ``MERGED_OUTSIDE_PX`` outside each circle
    ``(x, y, r)``, divided by the area of the first circle (pi x r^2)."""
    rest = _outside_pixels(search, region, circles)
    count = 0 if rest is None else rest[2]
    return count / (math.pi * circles[0][2] ** 2)


def _outside_pixels(
    search: RegionSearch, region: Region, circles: list[tuple[float, float, float]]
) -> tuple[float, float, int] | None:
    """The centre (x, y) and the number of the pixels of ``region`` that are more than
    ``MERGED_OUTSIDE_PX`` outside each circle ``(x, y, r)``; ``None`` if there is none."""
    labels = search.labels
    assert labels is not None
    x0, x1, y0, y1 = _pixel_box(region)
    out = labels[y0:y1, x0:x1] == region.label
    xs = np.arange(x0, x1, dtype=np.float64)
    ys = np.arange(y0, y1, dtype=np.float64)
    for x, y, r in circles:
        r_out = r + MERGED_OUTSIDE_PX
        lx0 = max(0, math.floor(x - r_out) - x0)
        lx1 = min(x1 - x0, math.ceil(x + r_out) + 1 - x0)
        ly0 = max(0, math.floor(y - r_out) - y0)
        ly1 = min(y1 - y0, math.ceil(y + r_out) + 1 - y0)
        if lx0 >= lx1 or ly0 >= ly1:
            continue
        dx2 = (xs[lx0:lx1] - x) ** 2
        dy2 = (ys[ly0:ly1] - y) ** 2
        out[ly0:ly1, lx0:lx1] &= (dy2[:, None] + dx2[None, :]) > r_out * r_out
    oy, ox = np.nonzero(out)
    n = ox.size
    if n == 0:
        return None
    return float(x0 + ox.mean()), float(y0 + oy.mean()), n


def edge_candidates(
    image: np.ndarray, x: float, y: float, reach: float, min_gradient: float
) -> tuple[EdgePoints, np.ndarray]:
    """Step 10, edge candidates: on ``MERGED_RAYS`` radial lines from ``(x, y)`` to ``reach``,
    the ``MERGED_PEAKS_PER_RAY`` largest local maxima of the falling gradient (more than
    ``min_gradient``), sub-pixel as in step 4. Also the edge of a ball image inside another one
    (the grey level falls from the sum of the two images to one image). Returns the points and
    the index of the line of each point."""
    img = np.asarray(image, dtype=np.float32)
    angles = np.linspace(0.0, 2.0 * math.pi, MERGED_RAYS, endpoint=False)
    s = np.arange(2.0, max(reach, 4.0), EDGE_STEP_PX)
    ca, sa = np.cos(angles), np.sin(angles)
    prof = _sample(img, x + np.outer(ca, s), y + np.outer(sa, s))
    grad = -np.gradient(prof, EDGE_STEP_PX, axis=1)
    g0, g1, g2 = grad[:, :-2], grad[:, 1:-1], grad[:, 2:]
    score = np.where((g1 > g0) & (g1 >= g2) & (g1 > min_gradient), g1, -np.inf)
    best = np.argsort(-score, axis=1)[:, :MERGED_PEAKS_PER_RAY]
    rows = np.repeat(np.arange(MERGED_RAYS), best.shape[1])
    i = best.ravel() + 1
    keep = np.isfinite(score[rows, i - 1])
    rows, i = rows[keep], i[keep]
    a, b, c = grad[rows, i - 1], grad[rows, i], grad[rows, i + 1]
    den = a - 2.0 * b + c
    off = np.where(den < 0.0, 0.5 * (a - c) / np.where(den < 0.0, den, -1.0), 0.0)
    rr = s[i] + off * EDGE_STEP_PX
    pts = np.stack([x + rr * ca[rows], y + rr * sa[rows]], axis=1)
    return EdgePoints(pts, b, angles[rows]), rows


def _three_point_circles(p: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The circles through the three points of each row of ``p`` (m, 3, 2): x, y, r (NaN if
    the points are on a line)."""
    a, b, c = p[:, 0], p[:, 1], p[:, 2]
    d = 2.0 * (
        a[:, 0] * (b[:, 1] - c[:, 1])
        + b[:, 0] * (c[:, 1] - a[:, 1])
        + c[:, 0] * (a[:, 1] - b[:, 1])
    )
    d = np.where(np.abs(d) > 1e-9, d, np.nan)
    na, nb, nc = (a * a).sum(1), (b * b).sum(1), (c * c).sum(1)
    ux = (na * (b[:, 1] - c[:, 1]) + nb * (c[:, 1] - a[:, 1]) + nc * (a[:, 1] - b[:, 1])) / d
    uy = (na * (c[:, 0] - b[:, 0]) + nb * (a[:, 0] - c[:, 0]) + nc * (b[:, 0] - a[:, 0])) / d
    return ux, uy, np.hypot(a[:, 0] - ux, a[:, 1] - uy)


def _binned_arc(fit: CircleFit, points: np.ndarray) -> CircleFit:
    """``fit`` with the arc of its kept points as ``EDGE_RAYS`` angle bins seen from its centre:
    the number of bins with a point x (360 / ``EDGE_RAYS``) degrees. The arc of
    ``fit_circle`` limits each step to the median step; the candidates of step 10 are not at
    equal steps (up to 3 on one line, from a point that is not the centre), thus its median
    step is too small."""
    p = points[fit.inliers]
    ang = np.arctan2(p[:, 1] - fit.y, p[:, 0] - fit.x)
    bins = np.floor((ang + math.pi) / (2.0 * math.pi) * EDGE_RAYS).astype(int) % EDGE_RAYS
    return replace(fit, arc_deg=np.unique(bins).size * 360.0 / EDGE_RAYS)


def _circle_search(
    cand: EdgePoints, rays: np.ndarray, context: DetectContext, before: list[CircleFit]
) -> list[tuple[CircleFit, EdgePoints]]:
    """Step 10, the circles: a random sample search (fixed seed, thus the same result each
    time). Each trial is the circle through 3 free candidates; its score is the number of
    radial lines with a free candidate within the tolerance. In the order of the score, a trial
    gets the fit of step 5 with the free candidates near it. The first fit that passes the loose
    gate of step 6, and that is not near a circle found before, is kept, and its candidates are
    then not free. A rejected fit does not take its candidates (it can be a circle through the
    edges of two images). ``before``: the circles of an earlier pass (their candidates are not
    free). Returns each kept circle with the points of its fit."""
    pts, wts = cand.points, cand.gradients
    rng = np.random.default_rng(MERGED_SEED)
    free = np.ones(len(pts), dtype=bool)
    for f in before:
        d0 = np.abs(np.hypot(pts[:, 0] - f.x, pts[:, 1] - f.y) - f.r)
        free &= d0 >= max(MERGED_TOLERANCE_MIN_PX, MERGED_TOLERANCE_FRACTION * f.r)
    found: list[tuple[CircleFit, np.ndarray]] = []
    tried: list[tuple[float, float, float]] = [(f.x, f.y, f.r) for f in before]
    separation = MERGED_SEPARATION_FRACTION * context.ball_r_min_px
    fits: dict[bytes, CircleFit] = {}

    def known(x: float, y: float, r: float) -> bool:
        return any(
            math.hypot(x - tx, y - ty) < separation and abs(r - tr) < separation
            for tx, ty, tr in tried
        )

    while len(before) + len(found) < MERGED_MAX_CIRCLES:
        idx = np.flatnonzero(free)
        if idx.size < ACCEPT_MIN_POINTS:
            break
        tri = idx[rng.integers(0, idx.size, size=(MERGED_TRIALS, 3))]
        ux, uy, ur = _three_point_circles(pts[tri])
        ok = np.isfinite(ur) & (ur >= context.ball_r_min_px) & (ur <= context.ball_r_max_px)
        if not ok.any():
            break
        ux, uy, ur = ux[ok], uy[ok], ur[ok]
        tol = np.maximum(MERGED_TOLERANCE_MIN_PX, MERGED_TOLERANCE_FRACTION * ur)
        d = np.hypot(pts[idx, 0][None, :] - ux[:, None], pts[idx, 1][None, :] - uy[:, None])
        near = np.abs(d - ur[:, None]) < tol[:, None]
        # The score: the number of different radial lines with a point near the circle.
        hit = np.zeros((near.shape[0], MERGED_RAYS), dtype=bool)
        rr, cc = np.nonzero(near)
        hit[rr, rays[idx][cc]] = True
        score = hit.sum(axis=1)
        got: tuple[CircleFit, np.ndarray] | None = None
        # The trials in the order of their score. A rejected circle does not take its
        # candidates (a circle through the edges of two images must not remove them).
        for best in np.argsort(-score, kind="stable")[:MERGED_TRIES]:
            if score[best] < ACCEPT_MIN_POINTS:
                break
            if known(ux[best], uy[best], ur[best]):
                continue
            tried.append((float(ux[best]), float(uy[best]), float(ur[best])))
            sel = idx[near[best]]
            try:
                fx, fy, fr = circle_only(pts[sel], wts[sel])
                # Again with all the free candidates near the fitted circle.
                d1 = np.abs(np.hypot(pts[idx, 0] - fx, pts[idx, 1] - fy) - fr)
                sel = idx[d1 < max(MERGED_TOLERANCE_MIN_PX, MERGED_TOLERANCE_FRACTION * fr)]
                # More than one trial can come to the same candidates: the same fit (issue #323).
                key = sel.tobytes()
                if key not in fits:
                    fits[key] = _binned_arc(fit_circle(pts[sel], wts[sel]), pts[sel])
                fit = fits[key]
            except ValueError:
                continue
            tried.append((fit.x, fit.y, fit.r))
            if not _accept(fit, context, ACCEPT_MAX_RMS_FRACTION_REFINE * fit.r):
                continue
            centres = [*before, *(f for f, _ in found)]
            if any(math.hypot(fit.x - f.x, fit.y - f.y) < separation for f in centres):
                continue
            got = (fit, sel)
            break
        if got is None:
            break
        found.append(got)
        free[got[1]] = False
    out: list[tuple[CircleFit, EdgePoints]] = []
    for fit, sel in found:
        angles = np.arctan2(pts[sel, 1] - fit.y, pts[sel, 0] - fit.x)
        out.append((fit, EdgePoints(pts[sel], wts[sel], angles)))
    return out


def _disc_mask(
    window: tuple[int, int, int, int], circles: Sequence[CircleFit], margin: float
) -> np.ndarray:
    """The pixels of the window ``(x0, x1, y0, y1)`` that are inside the circles, each ``margin``
    px larger (bool, ``(y1 - y0, x1 - x0)``)."""
    wx0, wx1, wy0, wy1 = window
    mask = np.zeros((wy1 - wy0, wx1 - wx0), dtype=bool)
    for f in circles:
        r = f.r + margin
        x0, x1 = max(wx0, math.floor(f.x - r)), min(wx1, math.ceil(f.x + r) + 1)
        y0, y1 = max(wy0, math.floor(f.y - r)), min(wy1, math.ceil(f.y + r) + 1)
        if x0 >= x1 or y0 >= y1:
            continue
        xs = np.arange(x0, x1, dtype=np.float64)[None, :] - f.x
        ys = np.arange(y0, y1, dtype=np.float64)[:, None] - f.y
        mask[y0 - wy0 : y1 - wy0, x0 - wx0 : x1 - wx0] |= xs * xs + ys * ys <= r * r
    return mask


def _merged(obs: BallObservation, extra_px: float) -> BallObservation:
    """``obs`` with ``merged`` true and the merged part of the uncertainty (step 10)."""
    return replace(
        obs,
        merged=True,
        centre_sigma_px=math.hypot(obs.centre_sigma_px, extra_px),
        r_sigma_px=math.hypot(obs.r_sigma_px, extra_px),
    )


class OverlapBudget:
    """The fits of stage 2 of step 12 that one frame may still do (``OVERLAP_FITS_MAX``)."""

    def __init__(self, fits: int = OVERLAP_FITS_MAX) -> None:
        self.fits = fits

    def take(self) -> bool:
        if self.fits <= 0:
            return False
        self.fits -= 1
        return True


def _definitely_needs_overlap(
    image: np.ndarray,
    region: Region,
    context: DetectContext,
    search: RegionSearch,
    step5: _Step5 | None,
    found: list[tuple[CircleFit, EdgePoints]],
) -> bool:
    """True when step 10 cannot possibly cover ``region`` even under maximum shift/growth of
    every candidate circle, guaranteeing ``_needs_overlap_fit`` would return True."""
    if region.area_px < OVERLAP_MIN_AREA_FACTOR * math.pi * context.ball_r_min_px**2:
        return False
    cands = [(f.x, f.y, f.r) for f, _ in found]
    if step5 is not None:
        cands.append((step5.fit.x, step5.fit.y, step5.fit.r))
    if not cands:
        return True
    shape = image.shape
    for cx, cy, cr in cands:
        if cut_part(cx, cy, (1.0 + 2.0 * CUT_SHIFT_FRACTION_MAX) * cr, shape) > 0.0:
            return False
    grow = 1.0 + 2.0 * shading.MAX_SHIFT_FRACTION
    expanded = [(cx, cy, grow * cr) for cx, cy, cr in cands]
    rest = _outside_pixels(search, region, expanded)
    if rest is None:
        return False
    r_upper = min(
        context.ball_r_max_px,
        max(cr * (1.0 + shading.MAX_SHIFT_FRACTION) for _, _, cr in cands),
    )
    return rest[2] > MERGED_OUTSIDE_MAX * math.pi * r_upper * r_upper


def balls_in_region(
    image: np.ndarray,
    region: Region,
    context: DetectContext,
    search: RegionSearch,
    budget: OverlapBudget | None = None,
) -> tuple[BallObservation, ...]:
    """Steps 4 to 8, step 10 and step 12 for one region: its ball observations (none, one, or
    one for each ball image of a merged region). ``budget``: the fits of step 12 that the frame
    may still do (None: no limit)."""
    step5, found_raw = _step_10_candidates(image, region, context, search)
    if found_raw is None:
        assert step5 is not None
        single, _, late = _observe_step5(image, region, context, search, step5)
        found = () if single is None else (single,)
        # Version 1.8.0 (issue #302): a circle that passed only with the limit of the fit ratio
        # of a saturated disc, and the circle of step 5 of a saturated disc, come after step 12.
        # Step 12 runs as for a region without an observation, and its result is used if it
        # gives one.
        if not _needs_overlap_fit(region, context, search, () if late else found):
            return found
        chain = balls_in_chain(image, region, context, search, budget)
        return found if chain is None else chain
    if _definitely_needs_overlap(image, region, context, search, step5, found_raw):
        chain = balls_in_chain(image, region, context, search, budget)
        if chain is not None:
            return chain
        return _finish_step_10(image, region, context, search, step5, found_raw)
    found = _finish_step_10(image, region, context, search, step5, found_raw)
    if not _needs_overlap_fit(region, context, search, found):
        return found
    chain = balls_in_chain(image, region, context, search, budget)
    return found if chain is None else chain


def _step_10_candidates(
    image: np.ndarray, region: Region, context: DetectContext, search: RegionSearch
) -> tuple[_Step5 | None, list[tuple[CircleFit, EdgePoints]] | None]:
    step5 = _edge_circle(image, region, context, search)
    if step5 is not None and not region.merged:
        fit5 = step5.fit
        if outside_fraction(search, region, [(fit5.x, fit5.y, fit5.r)]) <= MERGED_OUTSIDE_MAX:
            return step5, None
    reach = (
        0.5 * math.hypot(region.box_x_max - region.box_x_min, region.box_y_max - region.box_y_min)
        + MERGED_REACH_FRACTION * context.ball_r_max_px
    )
    threshold = edge_threshold(region_contrast(image, region, search))
    found: list[tuple[CircleFit, EdgePoints]] = []
    x, y = region.x, region.y
    for _ in range(MERGED_PASSES):
        cand, rays = edge_candidates(image, x, y, reach, threshold)
        new = _circle_search(cand, rays, context, [f for f, _ in found])
        if not new:
            break
        found += new
        # The next pass starts from the centre of the region pixels outside the circles (a
        # ball image far from the centre of a chain of images has few candidates).
        rest = _outside_pixels(search, region, [(f.x, f.y, f.r) for f, _ in found])
        if rest is None or rest[2] <= MERGED_OUTSIDE_MAX * math.pi * context.ball_r_min_px**2:
            break
        x, y = rest[0], rest[1]
    return step5, found


def _finish_step_10(
    image: np.ndarray,
    region: Region,
    context: DetectContext,
    search: RegionSearch,
    step5: _Step5 | None,
    found: list[tuple[CircleFit, EdgePoints]],
) -> tuple[BallObservation, ...]:
    """Steps 4 to 8 and step 10 circle refinement for ``found``."""
    # Step 10: the region can have more than one ball image. The refinement of the circle of
    # step 5 is done only if it is used (it is the slow part).
    cache: list[tuple[BallObservation | None, _FitMask | None]] = []

    def single_observation() -> BallObservation | None:
        if not cache:
            cache.append(
                (None, None)
                if step5 is None
                else _observe_step5(image, region, context, search, step5)[:2]
            )
        return cache[0][0]

    circles = [f for f, _ in found]
    many = len(circles) >= 2 or (
        len(circles) == 1
        and outside_fraction(search, region, [(c.x, c.y, c.r) for c in circles])
        > MERGED_OUTSIDE_MAX
    )
    if many:
        out: list[BallObservation] = []
        # The circle of step 5 of each observation with its mask (for ``_hold_shift``).
        sources: list[_FitMask] = []
        separation = MERGED_SEPARATION_FRACTION * context.ball_r_min_px
        for k, (fit, edges) in enumerate(found):
            others = [c for j, c in enumerate(circles) if j != k]
            mask = _FitMask(image, region, search, edges, fit)
            obs = _observe(image, region, context, search, mask, others)
            # Only a refined circle: the fit of the model of a lit sphere confirms that the
            # circle is a ball image and not a circle through the edges of two images.
            if obs is None or not obs.refined:
                continue
            if any(math.hypot(obs.x - o.x, obs.y - o.y) < separation for o in out):
                continue
            out.append(_merged(obs, MERGED_SIGMA_FRACTION * obs.r))
            sources.append(mask)
        if out:
            # Version 1.8.0 (issue #302): a refined circle of steps 4 to 8 replaces a circle of
            # step 10 that is the same ball image (``_replace_same_image``). Else the circle of
            # steps 4 to 8 (refined, or the circle of step 5) is also kept if it is not near a
            # circle of step 10 (a ball image whose refinement failed here, beside a round object;
            # the rule of 1.7.0).
            fit5 = None if step5 is None else step5.fit
            single = None if fit5 is None else single_observation()
            source5 = cache[0][1] if cache else None
            near5 = fit5 is not None and any(
                math.hypot(fit5.x - o.x, fit5.y - o.y) < separation for o in out
            )
            if (
                single is not None
                and single.refined
                and source5 is not None
                and _replace_same_image(image, context, search, out, sources, single, source5)
            ):
                pass
            elif (
                single is not None
                and not near5
                and all(math.hypot(single.x - o.x, single.y - o.y) >= separation for o in out)
            ):
                out.append(_merged(single, MERGED_SIGMA_FRACTION * single.r))
                assert source5 is not None
                sources.append(source5)

            def shift(i: int, j: int) -> float:
                # Observation i with the pixels of i and j: the other observations of the
                # region are not used (each 2 px larger, as in the refinement above).
                rest = [sources[k].fit for k in range(len(out)) if k not in (i, j)]
                return _hold_shift(image, context, search, sources[i], out[i], rest)

            return tuple(_without_same_image(out, shift, image.shape))
    single = single_observation()
    if single is None:
        return ()
    if outside_fraction(search, region, [(single.x, single.y, single.r)]) > MERGED_OUTSIDE_MAX:
        return (_merged(single, MERGED_SIGMA_FRACTION * single.r),)
    return (single,)


def own_part(x: float, y: float, r: float, ox: float, oy: float, o_r: float) -> float:
    """The part of the area of the circle ``(x, y, r)`` that is outside the circle
    ``(ox, oy, o_r)`` (0 to 1): what the first circle has of its own."""
    d = math.hypot(ox - x, oy - y)
    if d >= r + o_r:
        return 1.0
    if d <= abs(o_r - r):
        return 0.0 if o_r >= r else 1.0 - (o_r / r) ** 2
    a1 = math.acos(max(-1.0, min(1.0, (d * d + r * r - o_r * o_r) / (2.0 * d * r))))
    a2 = math.acos(max(-1.0, min(1.0, (d * d + o_r * o_r - r * r) / (2.0 * d * o_r))))
    lens = r * r * (a1 - 0.5 * math.sin(2.0 * a1)) + o_r * o_r * (a2 - 0.5 * math.sin(2.0 * a2))
    return float(min(1.0, max(0.0, 1.0 - lens / (math.pi * r * r))))


def _hold_shift(
    image: np.ndarray,
    context: DetectContext,
    search: RegionSearch,
    mask: _FitMask,
    obs: BallObservation,
    exclude: Sequence[CircleFit],
) -> float:
    """Step 10, ``_without_same_image``: the shift (px) of the centre of the refinement of step
    6a from the circle of ``obs``, with the pixels of ``mask`` that are not
    inside the circles ``exclude``; ``math.inf`` if the refinement gives no result."""
    c = _hold_circle(image, context, search, mask, obs, exclude)
    if c is None:
        return math.inf
    d = math.hypot(c.x - obs.x, c.y - obs.y)
    return d if math.isfinite(d) else math.inf


def _replace_same_image(
    image: np.ndarray,
    context: DetectContext,
    search: RegionSearch,
    out: list[BallObservation],
    sources: list[_FitMask],
    single: BallObservation,
    source5: _FitMask,
) -> bool:
    """Step 10 (version 1.8.0, issue #302): replace a circle of the search by the refined circle
    of steps 4 to 8 (``single``) if the two are the same ball image. True if a circle is replaced.

    The refinement of step 10 does not use the pixels inside the other circles of the search,
    and a circle of the search can cover a large part of the ball image: the refinement can then
    pass its gates at a wrong place (the saturated ball at rest with its tee: 3.3 px to 10.5 px
    wrong; the refined circle of step 5: 0.01 px to 0.1 px). The test: a refinement that starts
    at the circle of step 10 (``_hold_circle``: the pixels of its mask of step 6a without the
    other circles of the search; the refinement of step 10 started at the circle of step 5 of the
    search) does not stay: it moves more than ``SAME_IMAGE_MOVE_FRACTION`` of the distance of the
    two circles (at least ``MERGED_SIGMA_FRACTION`` x ``r``), or it gives no result. A circle of
    another ball image stays where it is, thus it is not replaced. The first circle that does not
    stay is replaced; each other one that does not stay is removed from ``out`` and ``sources``
    (review of pull request #312: a second circle of the search on the same ball image). The
    test does not compare two values that are near each other (see vision-design.md section 7.3,
    step 10). The circles of step 10 are tried from the nearest one; only a circle that overlaps
    ``single`` (a distance less than its radius) and that is more than ``MERGED_SIGMA_FRACTION``
    x ``r`` from it."""
    order = sorted(
        range(len(out)), key=lambda j: math.hypot(single.x - out[j].x, single.y - out[j].y)
    )
    replaced: int | None = None
    drop: list[int] = []
    for k in order:
        d = math.hypot(single.x - out[k].x, single.y - out[k].y)
        if d >= single.r:
            break
        if d <= MERGED_SIGMA_FRACTION * single.r:
            continue
        tol = max(SAME_IMAGE_MOVE_FRACTION * d, MERGED_SIGMA_FRACTION * single.r)
        rest = [sources[j].fit for j in range(len(out)) if j != k and j not in drop]
        start = out[k]
        stays = True
        for _ in range(SAME_IMAGE_RUNS):
            end = _hold_circle(image, context, search, sources[k], start, rest)
            if end is None or math.hypot(end.x - out[k].x, end.y - out[k].y) > tol:
                stays = False
                break
            start = replace(start, x=float(end.x), y=float(end.y), r=float(end.r))
        if stays:
            continue  # the circle of step 10 stays: another ball image
        if replaced is None:
            out[k] = _merged(single, MERGED_SIGMA_FRACTION * single.r)
            sources[k] = source5
            replaced = k
        else:
            # Review of pull request #312 (the perturbation test): a second circle of the search
            # on the same ball image that does not stay is removed, not kept beside it.
            drop.append(k)
    for k in sorted(drop, reverse=True):
        del out[k], sources[k]
    return replaced is not None


def _hold_circle(
    image: np.ndarray,
    context: DetectContext,
    search: RegionSearch,
    mask: _FitMask,
    obs: BallObservation,
    exclude: Sequence[CircleFit],
) -> shading.ShadedCircle | None:
    """The refinement of ``_hold_shift``: from the circle of ``obs``, with the pixels of
    ``mask`` that are not inside the circles ``exclude``; ``None`` without a finite result."""
    c = shading.refine_circle(
        image,
        obs.x,
        obs.y,
        obs.r,
        use=partial(mask.window, exclude=exclude),
        background=search.background_level,
        camera_model=context.camera_model,
    )
    if c is None or not (math.isfinite(c.x) and math.isfinite(c.y)):
        return None
    return c


def _without_same_image(
    balls: list[BallObservation],
    shift: Callable[[int, int], float],
    shape: tuple[int, ...],
) -> list[BallObservation]:
    """Step 10 (version 1.6.0): one observation for one ball image. Two circles of the region
    are the same ball image if less than ``MERGED_OWN_PART_MIN`` of the area of one of them is
    outside the other one (``own_part``). Which one stays:

    - If the frame (``shape``: height, width) cuts one of the two circles (``cut_part``): the
      circle whose refinement moves less stays, if it moves ``shading.MAX_SHIFT_FRACTION`` x
      ``r`` or less; else none of the two stays. ``shift(i, j)``: the shift (px) of the
      refinement of step 6a from the circle of ``balls[i]`` with the pixels of the circles i
      and j (``_hold_shift``). These pairs come first, in the order of the observations.
    - Else the circle with the larger arc of edge points stays (then the higher confidence).

    The circle search can give a second circle for one ball image: a smaller circle inside the
    ball at rest through a part of its outline, or a larger circle around the ball at rest and
    a moving image that it hides in part. The refinement of step 6a does not refuse such a
    circle, because it runs without the pixels inside the other circles: a circle inside
    another one keeps almost no pixel of its own. The false circle has the smaller arc of edge
    points, but the frame removes a part of the outline of a cut circle: then the arc of the
    true circle can be the smaller one (review of pull request #266, finding F1). With the
    pixels of the two circles, the refinement from the false circle runs to the ball image (a
    shift of 0.076 r to 0.50 r on synthetic frames), and the refinement from the true circle
    stays (0.067 r or less). A round object of the scene that is not a ball can hold better
    than the ball image (a sphere almost inside it): thus the arc stays the rule for the
    circles that the frame does not cut (vision-design.md section 7.3, step 10). The order of
    the other observations does not change."""
    n = len(balls)
    cut = [cut_part(b.x, b.y, b.r, shape) > 0.0 for b in balls]

    def same(i: int, j: int) -> bool:
        a, b = balls[i], balls[j]
        part = min(own_part(a.x, a.y, a.r, b.x, b.y, b.r), own_part(b.x, b.y, b.r, a.x, a.y, a.r))
        return part < MERGED_OWN_PART_MIN

    removed: set[int] = set()
    for i in range(n):
        for j in range(i + 1, n):
            if i in removed or j in removed or not (cut[i] or cut[j]) or not same(i, j):
                continue
            si, sj = shift(i, j), shift(j, i)
            keep, moved = (i, si) if si <= sj else (j, sj)
            removed.add(j if keep == i else i)
            if not moved <= shading.MAX_SHIFT_FRACTION * balls[keep].r:
                removed.add(keep)
    keep = [k for k in range(n) if k not in removed]

    def key(k: int) -> tuple[float, float]:
        return (balls[k].arc_deg, balls[k].confidence)

    while True:
        worst: int | None = None
        for m, i in enumerate(keep):
            for j in keep[m + 1 :]:
                if not same(i, j):
                    continue
                loser = i if key(i) < key(j) else j
                if worst is None or key(loser) < key(worst):
                    worst = loser
        if worst is None:
            return [balls[k] for k in keep]
        keep.remove(worst)


# --- Step 12: the fit of ball images that overlap ------------------------------------------


def _needs_overlap_fit(
    region: Region,
    context: DetectContext,
    search: RegionSearch,
    found: tuple[BallObservation, ...],
) -> bool:
    """Step 12 runs for a region of 2 ball images or more (area) if steps 4 to 10 give no
    observation or do not explain the region: more than ``MERGED_OUTSIDE_MAX`` x pi r^2 of its
    pixels are more than ``MERGED_OUTSIDE_PX`` outside each circle (r: the smallest radius of
    the circles). Thus a region that steps 4 to 10 explain does not change: one ball image with
    its tee or a club head, and also 2 or more images whose circles step 10 finds (a first
    moving image 0.2 ball diameters from the ball at rest: step 10 measures it from its free
    edge, step 12 is below its smallest step there)."""
    if region.area_px < OVERLAP_MIN_AREA_FACTOR * math.pi * context.ball_r_min_px**2:
        return False
    if not found:
        return True
    circles = [(o.x, o.y, o.r) for o in found]
    rest = _outside_pixels(search, region, circles)
    if rest is None:
        return False
    r_ref = min(o.r for o in found)
    return rest[2] > MERGED_OUTSIDE_MAX * math.pi * r_ref * r_ref


def overlap_sigma_px(
    ball: overlap.OverlapBall, ratio: float, saturated: float
) -> tuple[float, float]:
    """Step 12, the uncertainty of the centre and of the radius of one ball image of the fit
    (px): the fit part (inflated by the fit ratio of its disc, as step 7), the model part of
    step 7 without its gain (the fit ratio of an image that others overlap is 2 to 3 also when
    its centre is right: the sum of the light of two images is not exact in the overlap), the
    saturated part of step 7, and the overlap part
    ``(OVERLAP_SIGMA_FRACTION + OVERLAP_SIGMA_GAIN x overlap) x r`` (a centre of an image that
    other images cover depends more on the model)."""
    known = math.isfinite(ratio)
    inflate = max(1.0, ratio) if known else 1.0
    model = MODEL_SIGMA_FRACTION * ball.r
    sat = SATURATION_SIGMA_FRACTION * saturated * ball.r
    part = (OVERLAP_SIGMA_FRACTION + OVERLAP_SIGMA_GAIN * ball.overlap) * ball.r
    centre = math.sqrt((ball.centre_sigma_px * inflate) ** 2 + model**2 + sat**2 + part**2)
    radius = math.sqrt((ball.r_sigma_px * inflate) ** 2 + model**2 + sat**2 + part**2)
    return max(SIGMA_MIN_PX, centre), max(SIGMA_MIN_PX, radius)


def balls_in_chain(
    image: np.ndarray,
    region: Region,
    context: DetectContext,
    search: RegionSearch,
    budget: OverlapBudget | None = None,
) -> tuple[BallObservation, ...] | None:
    """Step 12: the fit of ball images that overlap (``overlap.fit_overlap``) to one region.
    ``None`` if the fit is not used (then the observations of steps 4 to 10 stay).

    The fit is used if it has 2 images or more, the outline of the start fits the region
    (``OVERLAP_MISMATCH_MAX``), at most ``OVERLAP_UNSHADED_MAX`` image (of the start and of the
    fit) does not show the shading of a lit sphere and it is the brightest one (the ball at
    rest; a saturated bar is a chain of discs whose saturated pixels fit any model), each
    radius is in the range of the context, the model fits the image (the fit ratio of the
    region is known and ``OVERLAP_FIT_RATIO_MAX`` or less), and the circles explain the region
    (``MERGED_OUTSIDE_MAX``), and no disc is cut by the edge of the frame (a cut image disturbs
    the common radius law: in a rendered chain it was 3 px wrong, and its neighbour 3.2 px with
    an uncertainty of 0.6 px). An image of the fit whose own fit ratio (the residuals in its
    disc) is more than ``OVERLAP_BALL_RATIO_MAX`` gives no observation (the ball at rest with
    its tee: up to about 4; its uncertainty grows with the ratio). Two images nearer than
    ``OVERLAP_STEP_MIN_D`` ball diameters are below the smallest step: the fainter gives no
    observation, the brighter one (the ball at rest has the light of more flashes) keeps its
    observation with the overlap part of its uncertainty; if their brightness is nearly the
    same (less than ``OVERLAP_REST_RATIO`` times), neither gives an observation. Each
    observation has ``merged`` true and ``refined`` true."""
    labels = search.labels
    assert labels is not None
    x0, x1, y0, y1 = _pixel_box(region)

    def use(ux0: int, ux1: int, uy0: int, uy1: int) -> np.ndarray:
        part = labels[uy0:uy1, ux0:ux1]
        return (part == 0) | (part == region.label)

    n_max = context.flash_count if context.flash_count > 0 else OVERLAP_N_MAX
    fit = overlap.fit_overlap(
        image,
        labels[y0:y1, x0:x1] == region.label,
        box=(x0, x1, y0, y1),
        r_min=context.ball_r_min_px,
        r_max=context.ball_r_max_px,
        n_max=n_max,
        use=use,
        background=search.background_level,
        camera_model=context.camera_model,
        mismatch_max=OVERLAP_MISMATCH_MAX,
        unshaded_max=OVERLAP_UNSHADED_MAX,
        radius_margin=OVERLAP_START_RADIUS_MARGIN,
        may_fit=None if budget is None else budget.take,
    )
    if fit is None or len(fit.balls) < 2:
        return None
    ratio = fit.fit_ratio
    if not ratio <= OVERLAP_FIT_RATIO_MAX:
        # Also a ratio that is not known (no pixel of the discs below saturation for the noise).
        return None
    flat = overlap.unshaded(image, [(b.x, b.y, b.r) for b in fit.balls])
    if len(flat) > OVERLAP_UNSHADED_MAX or any(
        fit.balls[k].amplitude < max(b.amplitude for b in fit.balls) for k in flat
    ):
        return None
    if not all(context.ball_r_min_px <= b.r <= context.ball_r_max_px for b in fit.balls):
        return None
    circles = [(b.x, b.y, b.r) for b in fit.balls]
    rest = _outside_pixels(search, region, circles)
    r_ref = min(b.r for b in fit.balls)
    if rest is not None and rest[2] > MERGED_OUTSIDE_MAX * math.pi * r_ref * r_ref:
        return None
    if _cut_by_the_edge(fit.balls, image.shape[:2]):
        return None
    drop = _below_smallest_step(fit.balls)
    out: list[BallObservation] = []
    background = search.background_level
    for k, ball in enumerate(fit.balls):
        if k in drop:
            continue
        own = ball.robust_dn / fit.noise_dn if fit.noise_dn > 0.0 else math.nan
        if own > OVERLAP_BALL_RATIO_MAX:
            continue
        brightness, saturated = _disc_stats(image, ball.x, ball.y, ball.r)
        c_sig, r_sig = overlap_sigma_px(ball, own, saturated)
        contrast = max(0.0, brightness - background)
        e = CONFIDENCE_RMS_PX * max(0.0, own - 1.0) if math.isfinite(own) else 0.0
        confidence = (
            (ball.free_arc_deg / 360.0)
            * math.exp(-e / CONFIDENCE_RMS_PX)
            * min(1.0, contrast / CONFIDENCE_CONTRAST)
        )
        out.append(
            BallObservation(
                camera=context.camera,
                frame=context.frame,
                x=ball.x,
                y=ball.y,
                r=ball.r,
                confidence=float(min(1.0, max(0.0, confidence))),
                centre_sigma_px=c_sig,
                r_sigma_px=r_sig,
                brightness=brightness,
                saturated_fraction=saturated,
                arc_deg=ball.free_arc_deg,
                merged=True,
                refined=True,
            )
        )
    return tuple(out) if out else None


def _cut_by_the_edge(balls: tuple[overlap.OverlapBall, ...], shape: tuple[int, ...]) -> bool:
    """Step 12: a disc of the fit is cut by the edge of the frame (``shape``: height, width)."""
    h, w = shape[0], shape[1]
    return not all(b.r <= b.x <= w - 1 - b.r and b.r <= b.y <= h - 1 - b.r for b in balls)


def _below_smallest_step(balls: tuple[overlap.OverlapBall, ...]) -> set[int]:
    """Step 12: the images that give no observation because an other image is nearer than
    ``OVERLAP_STEP_MIN_D`` ball diameters (see ``balls_in_chain``)."""
    drop: set[int] = set()
    n = len(balls)
    for i in range(n):
        for j in range(i + 1, n):
            bi, bj = balls[i], balls[j]
            if math.hypot(bi.x - bj.x, bi.y - bj.y) >= OVERLAP_STEP_MIN_D * (bi.r + bj.r):
                continue
            hi, lo = (i, j) if bi.amplitude >= bj.amplitude else (j, i)
            drop.add(lo)
            if balls[hi].amplitude < OVERLAP_REST_RATIO * balls[lo].amplitude:
                drop.add(hi)
    return drop


# --- Step 11: the saturated core of a lost region ------------------------------------------


def _lost_masks(
    image: np.ndarray, search: RegionSearch, without_ball: list[Region]
) -> list[tuple[np.ndarray, int]]:
    """Step 11: the pixels of each region that is lost today and has saturated pixels, with
    its label.

    - The pixels that keep the label of a region larger than the area limit after step 3a (the
      pieces out of the area limits: no ball is searched in them).
    - Each ``merged`` region of step 3 that gave no ball image (``balls_in_region`` found no
      circle in it)."""
    labels = search.labels
    assert labels is not None
    saturated = np.unique(labels[image >= SATURATED_CORE_LEVEL])
    kept = {r.label for r in search.regions}
    lost = {r.label for r in without_ball if r.merged}
    out: list[tuple[np.ndarray, int]] = []
    for value in saturated:
        label = int(value)
        if label == 0 or (label in kept and label not in lost):
            continue
        out.append((labels == label, label))
    return out


def balls_in_saturated_core(
    image: np.ndarray,
    mask: np.ndarray,
    label: int,
    context: DetectContext,
    search: RegionSearch,
) -> tuple[BallObservation, ...]:
    """Step 11 for one lost region (``mask``, its ``label``): a ball image in its saturated
    core. The core is the region pixels at ``SATURATED_CORE_LEVEL`` or more; each connected
    part of the core with an area of ``SATURATED_CORE_MIN_AREA`` to ``SATURATED_CORE_MAX_AREA``
    x pi ``ball_r_max_px``^2 and round (``ROUND_MIN_MOMENT_RATIO``) is a candidate region.
    Then steps 4 to 8 with their gates, as for a region of step 3. An observation has
    ``merged`` true and the merged part of the uncertainty (step 10)."""
    core = (mask & (image >= SATURATED_CORE_LEVEL)).astype(np.uint8)
    if not core.any():
        return ()
    n, parts, stats, centroids = cv2.connectedComponentsWithStats(core, connectivity=8)
    ball_area = math.pi * context.ball_r_max_px**2
    out: list[BallObservation] = []
    for k in range(1, n):
        area = int(stats[k, cv2.CC_STAT_AREA])
        if not SATURATED_CORE_MIN_AREA * ball_area <= area <= SATURATED_CORE_MAX_AREA * ball_area:
            continue
        ratio = moment_ratio(parts, stats[k], k)
        if ratio < ROUND_MIN_MOMENT_RATIO:
            continue
        x0, y0 = int(stats[k, cv2.CC_STAT_LEFT]), int(stats[k, cv2.CC_STAT_TOP])
        w, h = int(stats[k, cv2.CC_STAT_WIDTH]), int(stats[k, cv2.CC_STAT_HEIGHT])
        region = Region(
            x=float(centroids[k][0]),
            y=float(centroids[k][1]),
            area_px=area,
            box_x_min=x0 - 0.5,
            box_y_min=y0 - 0.5,
            box_x_max=x0 + w - 0.5,
            box_y_max=y0 + h - 0.5,
            moment_ratio=ratio,
            merged=True,
            label=label,
            piece=True,
        )
        step5 = _edge_circle(image, region, context, search)
        if step5 is None:
            continue
        obs = _observe_step5(image, region, context, search, step5)[0]
        if obs is None:
            continue
        # The circle must contain the core that gave it (not a circle beside it).
        if math.hypot(obs.x - region.x, obs.y - region.y) > obs.r:
            continue
        out.append(_merged(obs, SATURATED_CORE_SIGMA_FRACTION * obs.r))
    return tuple(out)


# --- Step 13: ball images in the light of the club head -------------------------------------


def _club_in_frame(clubs: Sequence[ClubObservation], shaft: bool) -> bool:
    """Step 13 runs only in a frame with a club: a club observation with a shaft (also one that the
    club step ignores: heads that overlap, a head at the edge of the frame), and the image of a
    long shaft (``shaft``; ``club.clubs_and_shaft``)."""
    return shaft and any(c.confidence != CLUB_CONFIDENCE_NO_SHAFT for c in clubs)


def lost_area(
    search: RegionSearch, balls: Sequence[BallObservation], context: DetectContext
) -> np.ndarray | None:
    """Step 13: the pixels (bool, the shape of the image) of the bright regions that the ball
    observations do not explain; ``None`` if there is none. A label (a kept region, or the pieces
    of a large region that step 3a did not keep) is lost if ``CLUB_LIGHT_MIN_AREA`` ball images or
    more of its pixels are more than ``MERGED_OUTSIDE_PX`` outside each circle."""
    labels = search.labels
    assert labels is not None
    h, w = labels.shape
    rest = labels.copy()
    for b in balls:
        r = b.r + MERGED_OUTSIDE_PX
        x0, x1 = max(0, math.floor(b.x - r)), min(w, math.ceil(b.x + r) + 1)
        y0, y1 = max(0, math.floor(b.y - r)), min(h, math.ceil(b.y + r) + 1)
        if x0 < x1 and y0 < y1:
            xs = np.arange(x0, x1, dtype=np.float64)[None, :] - b.x
            ys = np.arange(y0, y1, dtype=np.float64)[:, None] - b.y
            rest[y0:y1, x0:x1][xs * xs + ys * ys <= r * r] = 0
    count = np.bincount(rest.ravel(), minlength=int(labels.max()) + 1)
    lost = count >= CLUB_LIGHT_MIN_AREA * math.pi * context.ball_r_min_px**2
    lost[0] = False
    return lost[labels] if lost.any() else None


def _moved_by_the_club(ball: BallObservation) -> bool:
    """Step 13: an observation of steps 4 to 10 that the light of the club can have moved."""
    return ball.merged or not ball.refined


def _club_light_gates(
    image: np.ndarray, context: DetectContext, ball: clublight.ClubLightBall
) -> bool:
    """Step 13: the gates of a refined circle."""
    c = ball.circle
    move = max(math.hypot(c.x - ball.first.x, c.y - ball.first.y), abs(c.r - ball.first.r))
    saturated = _disc_stats(image, c.x, c.y, c.r)[1]
    return (
        context.ball_r_min_px <= c.r <= context.ball_r_max_px
        and move <= CLUB_LIGHT_AGREE_PX
        and c.centre_sigma_px <= CLUB_LIGHT_FIT_SIGMA_MAX * c.r
        and not c.fit_ratio > _fit_ratio_max(saturated)
        and cut_part(c.x, c.y, c.r, image.shape) <= CUT_PART_MAX
    )


def balls_in_club_light(
    image: np.ndarray,
    context: DetectContext,
    search: RegionSearch,
    balls: Sequence[BallObservation],
) -> list[BallObservation]:
    """Step 13: ``balls`` and the ball images in the regions that ``balls`` do not explain. The
    light of the club can move the circle of a ball image that steps 4 to 10 found (a ``merged``
    circle), or make its refinement fail (the circle of step 5, ``refined`` false): if step 13
    finds the same ball image (``clublight.KNOWN_FRACTION``) with a smaller uncertainty, its
    observation replaces this one (``_moved_by_the_club``)."""
    # The regions of the circles without a refinement are searched too.
    area = lost_area(search, [b for b in balls if b.refined], context)
    if area is None:
        return list(balls)
    assert search.labels is not None

    found = clublight.balls_in_club_light(
        image,
        area,
        search.labels,
        search.background_level,
        context.ball_r_min_px,
        context.ball_r_max_px,
        context.camera_model,
        partial(_club_light_gates, image, context),
        [(b.x, b.y, b.r) for b in balls if not _moved_by_the_club(b)],
    )
    new = _club_light_observations(image, context, search, balls, found)
    out = list(balls)
    for obs in new:
        same = [
            k
            for k, b in enumerate(out)
            if _moved_by_the_club(b)
            and b not in new
            and math.hypot(obs.x - b.x, obs.y - b.y) < clublight.KNOWN_FRACTION * b.r
        ]
        if any(out[k].centre_sigma_px <= obs.centre_sigma_px for k in same):
            continue
        out = [b for k, b in enumerate(out) if k not in same]
        out.append(obs)
    return out


def _club_light_observations(
    image: np.ndarray,
    context: DetectContext,
    search: RegionSearch,
    balls: Sequence[BallObservation],
    found: Sequence[clublight.ClubLightBall],
) -> list[BallObservation]:
    """Step 13: the observations of the ball images ``found`` (steps 7 and 8)."""

    def other(x: float, y: float) -> list[tuple[float, float, float]]:
        """The circles of the other ball images of the frame."""
        circles = [(b.x, b.y, b.r) for b in balls] + [
            (b.circle.x, b.circle.y, b.circle.r) for b in found
        ]
        near = clublight.KNOWN_FRACTION
        return [c for c in circles if math.hypot(c[0] - x, c[1] - y) >= near * c[2]]

    out = []
    for ball in found:
        c = ball.circle
        _, saturated = _disc_stats(image, c.x, c.y, c.r)
        c_sig, r_sig = _model_sigma(c, saturated)
        move = max(math.hypot(c.x - ball.first.x, c.y - ball.first.y), abs(c.r - ball.first.r))
        extra = math.hypot(
            CLUB_LIGHT_SIGMA_FRACTION * (1.0 - ball.sectors) * c.r,
            MERGED_SIGMA_FRACTION * c.r if saturated >= SATURATED_FIT_FRACTION else 0.0,
            move,
            cut_sigma_px(cut_part(c.x, c.y, c.r, image.shape), c.r),
        )
        ratio = _sigma_ratio(c.fit_ratio, saturated)
        rms = max(0.0, ratio - 1.0) if math.isfinite(ratio) else 0.0
        contrast = max(0.0, ball.brightness - search.background_level)
        touches = any(
            math.hypot(c.x - x, c.y - y) < c.r + r + MERGED_OUTSIDE_PX
            for x, y, r in other(c.x, c.y)
        )
        out.append(
            BallObservation(
                camera=context.camera,
                frame=context.frame,
                x=c.x,
                y=c.y,
                r=c.r,
                confidence=float(
                    ball.start.arc * math.exp(-rms) * min(1.0, contrast / CONFIDENCE_CONTRAST)
                ),
                centre_sigma_px=math.hypot(c_sig, extra),
                r_sigma_px=math.hypot(r_sig, extra),
                brightness=ball.brightness,
                saturated_fraction=saturated,
                arc_deg=360.0 * ball.start.arc,
                merged=touches or saturated >= SATURATED_FIT_FRACTION,
                refined=True,
            )
        )
    return out


def with_dim_balls(
    image: np.ndarray, context: DetectContext, found: FrameDetections
) -> FrameDetections:
    """Step 14 (version 1.12.0, issue #562): ``found`` with the dim ball images of a frame of a
    stream window that the other steps did not find (``dimball.find_dim_balls``). The observations
    of the other steps stay; only their ``merged`` becomes true if a dim image touches them. A box
    of ``occluders`` that is inside a dim image is the ball itself: it is removed."""
    dim = dimball.find_dim_balls(
        image,
        context.ball_r_min_px,
        context.ball_r_max_px,
        context.stream_flashes,
        context.camera_model,
        [(b.x, b.y, b.r) for b in found.balls],
    )
    if not dim:
        return found
    circles = [(b.x, b.y, b.r) for b in found.balls] + [(b.x, b.y, b.r) for b in dim]

    def touches(k: int) -> bool:
        x, y, r = circles[k]
        return any(
            math.hypot(x - ox, y - oy) < r + o_r + MERGED_OUTSIDE_PX
            for i, (ox, oy, o_r) in enumerate(circles)
            if i != k
        )

    balls = [
        b if b.merged or not touches(k) else replace(b, merged=True)
        for k, b in enumerate(found.balls)
    ]
    for k, d in enumerate(dim, start=len(balls)):
        extra = cut_sigma_px(cut_part(d.x, d.y, d.r, image.shape), d.r)
        balls.append(
            BallObservation(
                camera=context.camera,
                frame=context.frame,
                x=d.x,
                y=d.y,
                r=d.r,
                confidence=float(
                    d.share
                    * math.exp(-d.noise_dn / d.level / dimball.NOISE_LEVEL_MAX)
                    * min(1.0, d.level / CONFIDENCE_CONTRAST)
                ),
                centre_sigma_px=math.hypot(d.centre_sigma_px, extra),
                r_sigma_px=math.hypot(d.r_sigma_px, extra),
                brightness=d.brightness,
                saturated_fraction=_disc_stats(image, d.x, d.y, d.r)[1],
                arc_deg=360.0 * d.sectors,
                merged=touches(k),
                refined=True,
            )
        )
    boxes = found.occluders
    if boxes is not None:
        boxes = tuple(
            o
            for o in boxes
            if not any(
                max(o.box_x_max - d.x, d.x - o.box_x_min, o.box_y_max - d.y, d.y - o.box_y_min)
                <= d.r + MERGED_OUTSIDE_PX
                for d in dim
            )
        )
    return replace(found, status="ok", balls=tuple(balls), occluders=boxes)


def occluder(region: Region, context: DetectContext) -> ClubObservation | None:
    """The box of a region that gave no ball, by the rule of detector 1.2.0 (the club head of
    version 1.2.0): an area of ``OCCLUDER_MIN_BALL_AREAS`` ball images or more (``r`` the
    middle of the radius range), the centre and the box of the region, confidence 0.5.
    ``FrameDetections.occluders``: the associate step uses these boxes as the explanation of a
    missing ball image (section 8.2 step 5), so that the ball values do not depend on the club
    head detector of section 7.3.2."""
    r_mid = 0.5 * (context.ball_r_min_px + context.ball_r_max_px)
    if region.area_px < OCCLUDER_MIN_BALL_AREAS * math.pi * r_mid * r_mid:
        return None
    return ClubObservation(
        camera=context.camera,
        frame=context.frame,
        x=region.x,
        y=region.y,
        box_x_min=region.box_x_min,
        box_y_min=region.box_y_min,
        box_x_max=region.box_x_max,
        box_y_max=region.box_y_max,
        confidence=OCCLUDER_CONFIDENCE,
    )


def _valid_image(image: object) -> bool:
    return (
        isinstance(image, np.ndarray)
        and image.dtype == np.uint8
        and image.ndim == 2
        and image.size > 0
    )


class ClassicDetector:
    """The first detector of section 7.3. It keeps no data between calls."""

    name: str = DETECTOR_NAME
    version: str = DETECTOR_VERSION

    def detect(self, image: np.ndarray, context: DetectContext) -> FrameDetections:
        found = self._detect(image, context)
        if context.stream_flashes > 0 and found.status != "no_image":
            return with_dim_balls(image, context, found)
        return found

    def _detect(self, image: np.ndarray, context: DetectContext) -> FrameDetections:
        """Steps 1 to 13."""
        if not _valid_image(image):
            return self._result(context, "no_image", (), (), 0.0)
        search: RegionSearch = find_regions(image, context)
        if not search.regions:
            return self._result(context, "dark", (), (), search.background_level)
        balls: list[BallObservation] = []
        without_ball: list[Region] = []
        occluders: list[ClubObservation] = []
        budget = OverlapBudget()
        for region in search.regions:
            found = balls_in_region(image, region, context, search, budget)
            if found:
                balls.extend(found)
                continue
            without_ball.append(region)
            if not region.piece:
                box = occluder(region, context)
                if box is not None:
                    occluders.append(box)
        # Step 9 (section 7.3.2): the club heads, after the balls of all the regions are known.
        candidates = [r for r in search.regions if not r.piece]
        closed = None if search.threshold >= 255 else closed_pixels(image, search, context)
        clubs, shaft = clubs_and_shaft(image, search, context, balls, closed)
        # Step 13 (version 1.10.0): the ball images in the light of the club head, only in a frame
        # with a club. Before step 11: the circles of step 13 are refined.
        if _club_in_frame(clubs, shaft):
            lit = balls_in_club_light(image, context, search, balls)
            if lit != balls:
                balls = lit
                clubs = find_clubs(image, search, context, balls, candidates, closed)
        # Step 11 (version 1.4.0): a ball image in the saturated core of a region that is lost,
        # only in a frame with a club head that the club step can use.
        if search.threshold < SATURATED_CORE_LEVEL and any(
            c.confidence >= SATURATED_CORE_CLUB_CONFIDENCE for c in clubs
        ):
            added: list[BallObservation] = []
            for mask, label in _lost_masks(image, search, without_ball):
                for obs in balls_in_saturated_core(image, mask, label, context, search):
                    if all(math.hypot(obs.x - b.x, obs.y - b.y) >= b.r for b in balls + added):
                        added.append(obs)
            if added:
                balls.extend(added)
                # The club pixels must not contain the new ball (step 3 of section 7.3.2).
                clubs = find_clubs(image, search, context, balls, candidates, closed)
        return self._result(
            context, "ok", tuple(balls), clubs, search.background_level, tuple(occluders)
        )

    def _result(
        self,
        context: DetectContext,
        status: str,
        balls: tuple[BallObservation, ...],
        clubs: tuple[ClubObservation, ...],
        background: float,
        occluders: tuple[ClubObservation, ...] | None = (),
    ) -> FrameDetections:
        return FrameDetections(
            camera=context.camera,
            frame=context.frame,
            status=status,  # type: ignore[arg-type]
            balls=balls,
            clubs=clubs,
            background_level=background,
            detector=self.name,
            detector_version=self.version,
            occluders=occluders,
        )
