"""Step 8 of the analysis: the value status and the quality flags (vision-design.md sections
8.8 and 10).

Task V4-T4 (issue #86) gives the six values with their status (section 10.3), their uncertainty
and the part ``c_u`` of the confidence (section 10.4). Task V4-T5 (issue #87) adds the quality
flags of section 10.1: ``flags_of`` examines each rule of the table and gives the flags that
apply (``FlagResult``: the value, the text, the best status and the factor of the confidence of
each key); ``club_overlap_flashes`` gives the value of ``club_overlap``. ``with_flags`` applies
them as the last part of the step: the status can only go down, the confidence is ``c_u`` times
the factors, ``Quality.flags`` are the flags that apply and ``Quality.examined`` is
``FLAG_NAMES`` (shot record format, section 12.6).

The status rule of section 10.3, with the limits of section 10.2, for each key:

1. No value from the step (no fit, a rejected fit, no angle): ``none``.
2. An uncertainty above the estimated limit ``sigma_e``: ``none``.
3. ``estimated`` if a rule below limits the value, or the uncertainty is above the measured
   limit ``sigma_m``.
4. Else ``measured``.

The rules of task V4-T4 that limit a value to ``estimated`` (each is a ``StatusCause`` in
``Quality.causes``, in the memory only, and each has a flag of the same name in ``flags_of``):

- ``one_camera``: the method ``radius`` (one camera) for BS, VLA and HLA (sections 5 and 9.5;
  owner decision of 12 December 2026, section 10.3).
- ``no_camera_calibration``: the default lens (``BallPositions.nominal_lens``, section 11.4)
  for BS, VLA and HLA.
- ``no_session_calibration``: the nominal orientation (section 11.3) for VLA and HLA.
- ``few_ball_images``: an ambiguous association (``Association.ambiguous`` or
  ``BallPositions.ambiguous``, section 8.2) for BS, VLA, HLA and the launch time.
- Added by the review of task V4-T4, the contradictions of the independent checks of the fit
  (``FitChecks``, section 8.4): ``launch_outside_window`` (the flash timing),
  ``mic_disagrees`` (the microphone) and ``radar_disagrees`` (the radar ball speed) for BS and
  the launch time; ``radius_contradiction`` (a position of the fit or the ball at rest with
  ``radius_contradiction``) for BS, VLA, HLA and the launch time;
  ``calibration_scale_not_known`` (``BallFit.scale_sigma_ratio`` is ``None``) for BS.

One rule gives the status ``none``, with the flag ``few_ball_images`` (issue #415):

- ``spacing_ambiguous``: the fit of 2 positions permits another flash spacing with another ball
  speed, or the radar contradicts its ball speed (``FitChecks.spacing_ambiguous`` is ``True``,
  section 8.4): BS, the launch time, the spin rate and the spin axis. The same cause gives the
  club speed the best status ``estimated``: it comes from the club images, and the launch time
  only selects them. VLA and HLA come from the places of the positions: no limit.
  ``ambiguity_reasons`` gives the ambiguity reason of the result.

A second rule gives the status ``none``, with the flag of the same name (issue #562, only a record
with a stream window):

- ``path_misses_rest``: the ball at rest is not on the path of the fit
  (``FitChecks.path_misses_rest``, section 8.4), for example after a bounce on the mat: BS, VLA,
  HLA, the launch time, the spin rate and the spin axis. The club speed is ``estimated`` at best.

The flight fit (issue #627, ``BallFit.model`` is not ``None``) adds two causes. Each has a flag of
the same name:

- ``ball_bounced``: the model ``"bounce"``. The values are those of the flight after the bounce on
  the mat: BS, VLA, HLA, the launch time and a measured spin are ``estimated`` at best. The spin
  model gives no value (``with_spin``): its table is for the ball speed at the club. The causes
  ``path_misses_rest`` and ``radar_disagrees`` of the ball do not apply: the path after a bounce
  does not come from the ball at rest, and the radar can measure the ball before the bounce.
- ``ball_images_disagree``: a ball image is not on the path, or a ball image that must be visible
  cannot be measured (``bad_images``): BS, VLA, HLA and the launch time ``estimated``.

``quality`` gives the club speed, the spin rate and the spin axis the status ``none``.
``with_spin`` then adds the spin of step 7: the spin model (task V4-T8, best status
``estimated`` for the spin rate, no spin axis), because the spin model needs the status of the
ball speed and the VLA first (section 8.7.2), or the measured spin of a marked ball (Vision 8,
section 8.7.1, method ``pattern``: the spin rate and the spin axis, best status ``measured``,
``estimated`` for a top spin). ``with_club`` adds the club speed of step 6 (task V6-T2,
section 8.6) with its own causes (see ``with_club``).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

import numpy as np

from flopshot.analysis.calibration import CameraModel, SessionCalibration
from flopshot.analysis.geometry import Pose, ball_circles
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    FLASH_SPACING_REASON,
    SHOT_KEYS,
    Association,
    BallFit,
    BallPositions,
    Camera,
    ClubResult,
    FitReason,
    Flash,
    FrameDetections,
    LaunchAngles,
    Quality,
    QualityFlag,
    RadarValues,
    RivalCheck,
    ShotValue,
    SpinResult,
    StatusCause,
    ValueStatus,
)

#: The key of the launch time in ``StatusCause.keys`` (not a key of the shot data).
LAUNCH_KEY = "launch_us"

_BALL = ("ball_speed_mps", "vla_deg", "hla_deg")
_TIME = ("ball_speed_mps", LAUNCH_KEY)

#: The name of the cause of an ambiguous flash spacing (issue #415), and its keys: the values
#: that get no value, and the value that is ``estimated`` at best.
SPACING_CAUSE = "spacing_ambiguous"
_SPACING_KEYS = (*_TIME, "spin_rate_rpm", "spin_axis_deg")
_SPACING_ESTIMATED_KEYS = ("club_speed_mps",)
#: The name of the cause and of the flag of a path that does not pass the ball at rest (stream mode,
#: issue #562), and the values that get no value.
PATH_MISSES_REST = "path_misses_rest"
_PATH_KEYS = (*_BALL, LAUNCH_KEY, "spin_rate_rpm", "spin_axis_deg")
_PATH_TEXT = (
    "The path of the ball images does not pass the place of the ball at rest: it is not the launch "
    "(for example, the ball touched the mat first)."
)

#: The flight fit (issue #627): the names of the two causes and of their flags.
BALL_BOUNCED = "ball_bounced"
IMAGES_DISAGREE = "ball_images_disagree"
BOUNCE_TEXT = (
    "The ball touched the mat after the impact. The values are for the flight after the bounce."
)
#: Why the flight fit gave no value, in plain words: the reasons that issue #627 adds to
#: ``FitReason``. The notes of the cameras, the flag ``fit_rejected`` and ``error`` of the result
#: file use them.
FLIGHT_REASON_TEXT: Mapping[FitReason, str] = {
    "speed": "The speed of the ball path is not possible.",
    "direction": "The direction of the ball path is not possible.",
    "no_calibration": "The cameras are not calibrated: no ball path can be calculated.",
    "no_path": "No ball path agrees with the pictures.",
    "few_images": "There are too few clear pictures of the ball after the impact.",
    "left_view": "The ball left the pictures too early.",
    "image_mismatch": "Too many ball images do not agree with the ball path.",
}


def _bounced(fit: BallFit | None) -> bool:
    """True if the values of the fit are those of the flight after a bounce (issue #627)."""
    return fit is not None and fit.ok and fit.model == "bounce"


def _misses_rest(fit: BallFit) -> bool | None:
    """``FitChecks.path_misses_rest``, or ``None`` (not examined) after a bounce."""
    return None if fit.model == "bounce" else fit.checks.path_misses_rest


def bad_images(fit: BallFit | None) -> tuple[int, int]:
    """(off, hidden): the ball images of the flight fit that do not agree with its path (issue
    #627, ``BallFit.image_checks``).

    ``off``: the images with the state ``"off"``. ``hidden``: the images with the state
    ``"not_measured"`` that must show a clear ball. The type does not tell if the ball is clear.
    The rule, for each camera:

    1. An image between two measured images (``"agrees"`` or ``"off"``) in time counts: the camera
       saw the ball before it and after it.
    2. If more images are not measured than measured, all those not measured count: the pictures
       then do not confirm most of the path.

    The other images do not count: the club can hide the first images, and the last images can be
    dim."""
    if fit is None or fit.model is None:
        return 0, 0
    off = sum(1 for c in fit.image_checks if c.state == "off")
    hidden = 0
    for cam in {c.camera for c in fit.image_checks}:
        mine = [c for c in fit.image_checks if c.camera == cam]
        times = [c.t_us for c in mine if c.state != "not_measured"]
        lost = [c.t_us for c in mine if c.state == "not_measured"]
        if len(lost) > len(times):
            hidden += len(lost)
        elif times:
            hidden += sum(1 for t in lost if min(times) < t < max(times))
    return off, hidden


def _images_text(fit: BallFit, off: int, hidden: int) -> str:
    n = len(fit.image_checks)
    parts = []
    if off:
        parts.append(f"{off} of {n} ball images are not on the ball path.")
    if hidden:
        parts.append(f"{hidden} of {n} ball images on the ball path cannot be measured.")
    return " ".join(parts)


def _spacing_ambiguous(fit: BallFit | None) -> bool:
    """True if the flash spacing of the fit is ambiguous (``FitChecks.spacing_ambiguous``,
    issue #415). ``None`` (not examined) and ``False`` change nothing."""
    return fit is not None and fit.checks.spacing_ambiguous is True


def _spacing_text(fit: BallFit) -> str:
    """The text of an ambiguous flash spacing, with the range of the possible ball speeds. The
    range has one speed if no other flash spacing is possible: the cause is then the radar."""
    text = "The time between the ball images is not certain"
    lo, hi = _finite(fit.checks.spacing_speed_min_mps), _finite(fit.checks.spacing_speed_max_mps)
    if lo is None or hi is None:
        return f"{text}: the ball speed is not known."
    if lo == hi:
        return (
            f"The ball speed of the two ball images ({lo:.1f} m/s) contradicts the radar, and no "
            "possible flash spacing agrees with the radar."
        )
    return f"{text}: ball speeds from {lo:.1f} m/s to {hi:.1f} m/s are possible."


def ambiguity_reasons(association: Association | None, fit: BallFit | None) -> tuple[str, ...]:
    """The ambiguity reasons of the result (``AnalysisResult.ambiguous_reasons``): the reasons
    of the association, then ``FLASH_SPACING_REASON`` if the flash spacing of the fit is
    ambiguous (issue #415). Each reason one time."""
    reasons = tuple(association.reasons) if association is not None else ()
    if _spacing_ambiguous(fit):
        reasons = (*reasons, FLASH_SPACING_REASON)
    return tuple(dict.fromkeys(reasons))


def causes_of(
    association: Association | None,
    positions: BallPositions,
    fit: BallFit,
    angles: LaunchAngles | None,
    rival_check: RivalCheck | None = None,
) -> tuple[StatusCause, ...]:
    """The rules of the first quality step that apply (see the module text)."""
    out: list[StatusCause] = []

    def add(name: str, keys: tuple[str, ...], text: str) -> None:
        out.append(StatusCause(name, keys, "estimated", text))

    if fit.method == "radius":
        # Owner decision of 12 December 2026 (section 10.3): BS, VLA and HLA estimated at best.
        add("one_camera", _BALL, "The positions come from one camera.")
    if positions.nominal_lens:
        add("no_camera_calibration", _BALL, "The camera calibration does not apply.")
    if angles is not None and angles.orientation_source == "nominal":
        if angles.hla_sigma_deg is None:
            # The aim of the nominal orientation is not known (section 8.5): no HLA.
            add("no_session_calibration", ("vla_deg",), "The nominal orientation.")
            out.append(
                StatusCause(
                    "no_session_calibration",
                    ("hla_deg",),
                    "none",
                    "Without a session calibration the aim of the unit is not known.",
                )
            )
        else:
            add("no_session_calibration", ("vla_deg", "hla_deg"), "The nominal orientation.")
    spacing = _spacing_ambiguous(fit)
    if spacing:
        # Issue #415: the ball speed can be wrong by a whole factor. The uncertainty does not
        # show it, thus the values that use the time scale get the status "none". The check of
        # the rivals (``count_independent``) does not see the other spacings: it does not clear
        # this cause.
        out.append(StatusCause(SPACING_CAUSE, _SPACING_KEYS, "none", _spacing_text(fit)))
        add(SPACING_CAUSE, _SPACING_ESTIMATED_KEYS, _spacing_text(fit))
    if (association is not None and association.ambiguous) or positions.ambiguous:
        if count_independent(association, positions, rival_check):
            add(
                "few_ball_images",
                (LAUNCH_KEY,),
                "The flash numbers are not certain. The launch angles do not depend on them."
                if spacing
                else "The flash numbers are not certain. The values do not depend on them.",
            )
        else:
            add("few_ball_images", (*_BALL, LAUNCH_KEY), "The flash numbers are not certain.")
    c = fit.checks
    if _bounced(fit):
        add(BALL_BOUNCED, (*_BALL, LAUNCH_KEY, "spin_rate_rpm", "spin_axis_deg"), BOUNCE_TEXT)
    off, hidden = bad_images(fit)
    if off or hidden:
        add(IMAGES_DISAGREE, (*_BALL, LAUNCH_KEY), _images_text(fit, off, hidden))
    if _misses_rest(fit):
        # The fit is the movement after a bounce, or the ball at rest is a different object: no
        # value tells the launch.
        out.append(StatusCause(PATH_MISSES_REST, _PATH_KEYS, "none", _PATH_TEXT))
        add(PATH_MISSES_REST, _SPACING_ESTIMATED_KEYS, _PATH_TEXT)
    if c.launch_outside_window:
        add(
            "launch_outside_window",
            _TIME,
            "The launch time is outside the window of the flash timing.",
        )
    if c.mic_contradiction:
        add("mic_disagrees", _TIME, "The launch time disagrees with the microphone.")
    if c.radar_contradiction and not _bounced(fit):
        add("radar_disagrees", _TIME, "The ball speed disagrees with the radar.")
    if c.radius_contradictions > 0 or c.rest_radius_contradiction:
        add(
            "radius_contradiction",
            (*_BALL, LAUNCH_KEY),
            "The radius of a ball image contradicts the distance of its position.",
        )
    if fit.scale_sigma_ratio is None:
        add(
            "calibration_scale_not_known",
            ("ball_speed_mps",),
            "The calibration does not give the uncertainty of its scale.",
        )
    return tuple(out)


class Limit:
    """The two limits of the standard uncertainty of one key (section 10.2). ``relative``: the
    limits are parts of the value (for example 0.005 is 0.5 %)."""

    __slots__ = ("estimated", "measured", "relative")

    def __init__(self, measured: float, estimated: float, relative: bool) -> None:
        self.measured = measured
        self.estimated = estimated
        self.relative = relative

    def bounds(self, value: float) -> tuple[float, float]:
        if self.relative:
            return self.measured * abs(value), self.estimated * abs(value)
        return self.measured, self.estimated


#: Section 10.2 (first values).
LIMITS: Mapping[str, Limit] = {
    "ball_speed_mps": Limit(0.005, 0.03, True),
    "vla_deg": Limit(0.25, 5.0, False),
    "hla_deg": Limit(0.25, 5.0, False),
    "club_speed_mps": Limit(0.015, 0.06, True),
    "spin_rate_rpm": Limit(0.05, 0.5, True),
    "spin_axis_deg": Limit(1.5, 10.0, False),
}


def shot_value(
    key: str,
    value: float | None,
    sigma: float | None,
    method: str | None,
    best: ValueStatus = "measured",
) -> ShotValue:
    """One value with the status of section 10.3 and the confidence ``c_u`` of section 10.4.
    ``best``: the best status that the rules permit."""
    if (
        best == "none"
        or value is None
        or sigma is None
        or not math.isfinite(value)
        or not math.isfinite(sigma)
        or sigma < 0.0
    ):
        return ShotValue(key)
    s_m, s_e = LIMITS[key].bounds(value)
    if not sigma <= s_e:
        return ShotValue(key)
    status: ValueStatus = "measured" if best == "measured" and sigma <= s_m else "estimated"
    c_u = 1.0
    if sigma > s_m:
        c_u = 1.0 - 0.5 * (sigma - s_m) / (s_e - s_m)
    return ShotValue(key, float(value), float(sigma), status, float(c_u), method)


def result_word(values: Mapping[str, ShotValue]) -> str:
    """``Quality.result`` (section 8.8)."""
    if values["ball_speed_mps"].status == "measured" and values["vla_deg"].status == "measured":
        return "ok"
    if any(v.status != "none" for v in values.values()):
        return "partial"
    return "failed"


def _with_difference(sigma: float | None, difference: float | None) -> float | None:
    """The uncertainty with the difference to the rival assignments (root sum of squares)."""
    if sigma is None or difference is None:
        return sigma
    return math.hypot(float(sigma), float(difference))


def rival_check(
    fit: BallFit,
    angles: LaunchAngles | None,
    rivals: Sequence[tuple[BallFit, LaunchAngles | None]],
    settings: AnalysisSettings,
) -> RivalCheck:
    """The check of the rival assignments of the flash numbers (section 8.8, issue #231).

    ``fit`` and ``angles``: the values of the selected assignment. ``rivals``: the fit and the
    angles of each rival assignment (``Association.rivals``), made with the same steps. A rival
    whose fit has the status ``"rejected"`` (``chi2``, ``speed``, ``direction``) is not a
    possible assignment (``rejected``). A rival without a velocity (the status ``"none"``: fewer
    than 2 positions) gives no values: the values do not agree. For each other rival
    and each of BS, VLA and HLA the difference to the selected value. The values agree if each
    difference is ``rival_agreement_part`` of the measured limit (section 10.2) or less, and
    each rival that is not rejected gives each value that the selected fit gives.
    """
    selected = _ball_values(fit, angles)
    differences = dict.fromkeys(_BALL, 0.0)
    rejected = 0
    agree = bool(rivals) and fit.ok
    for alt_fit, alt_angles in rivals:
        if alt_fit.status == "rejected":
            # A check of the fit rejected the velocity (``chi2``, ``speed``, ``direction``): the
            # positions of this assignment are not one possible path.
            rejected += 1
            continue
        if not alt_fit.ok:
            # No velocity (fewer than 2 positions, or the fit is not defined): the values of
            # this assignment are not known, thus they cannot agree.
            agree = False
            continue
        other = _ball_values(alt_fit, alt_angles)
        for key, value in selected.items():
            if value is None:
                continue
            o = other.get(key)
            if o is None:
                agree = False
                differences[key] = math.inf
                continue
            differences[key] = max(differences[key], abs(o - value))
    for key, value in selected.items():
        if value is None:
            continue
        s_m, _ = LIMITS[key].bounds(value)
        if not differences[key] <= settings.rival_agreement_part * s_m:
            agree = False
    return RivalCheck(len(rivals), rejected, differences, agree)


def _ball_values(fit: BallFit, angles: LaunchAngles | None) -> dict[str, float | None]:
    def finite(v: object) -> float | None:
        if v is None or isinstance(v, bool):
            return None
        f = float(v)  # type: ignore[arg-type]
        return f if math.isfinite(f) else None

    return {
        "ball_speed_mps": finite(fit.ball_speed_mps) if fit.ok else None,
        "vla_deg": finite(angles.vla_deg) if angles is not None and fit.ok else None,
        "hla_deg": finite(angles.hla_deg) if angles is not None and fit.ok else None,
    }


def count_independent(
    association: Association | None,
    positions: BallPositions | None,
    rival_check: RivalCheck | None,
) -> bool:
    """True if the flash numbers do not limit the status of BS, VLA and HLA (section 8.8,
    issue #231): the only reason of ``ambiguous`` is ``rival`` (in the association and in the
    positions), step 5 gave all its rivals (``Association.rivals_complete``), and the values of
    the rivals agree with the selected values (``RivalCheck.agree``)."""
    if association is None or rival_check is None or not rival_check.agree:
        return False
    if not association.rivals or not association.rivals_complete:
        return False
    if tuple(association.reasons) != ("rival",):
        return False
    if positions is not None and positions.ambiguous:
        return tuple(positions.ambiguous_reasons) == ("rival",)
    return True


def quality(
    association: Association | None,
    positions: BallPositions | None,
    fit: BallFit | None,
    angles: LaunchAngles | None,
    rival_check: RivalCheck | None = None,
) -> Quality:
    """The six values of the shot data, ``result`` (section 8.8), the causes that limit the
    status and the status of the launch time; first version.

    ``rival_check``: the check of the rival assignments (``rival_check``, issue #231). When
    ``count_independent`` is true, the uncertainty of BS, VLA and HLA includes the difference
    to the rivals (root sum of squares)."""
    values = {k: ShotValue(k) for k in SHOT_KEYS}
    causes: tuple[StatusCause, ...] = ()
    launch_status: ValueStatus = "none"
    if fit is not None and fit.ok and positions is not None:
        method = fit.method if fit.method != "none" else None
        best: dict[str, ValueStatus] = dict.fromkeys((*_BALL, LAUNCH_KEY), "measured")
        causes = causes_of(association, positions, fit, angles, rival_check)
        extra = (
            dict(rival_check.differences)
            if rival_check is not None and count_independent(association, positions, rival_check)
            else {}
        )
        rank = {"none": 0, "estimated": 1, "measured": 2}
        for cause in causes:
            for k in cause.keys:
                if k in best and rank[cause.best] < rank[best[k]]:
                    best[k] = cause.best
        if (
            fit.launch_us is not None
            and fit.launch_sigma_us is not None
            and math.isfinite(fit.launch_us)
        ):
            launch_status = best[LAUNCH_KEY]
        values["ball_speed_mps"] = shot_value(
            "ball_speed_mps",
            fit.ball_speed_mps,
            _with_difference(fit.ball_speed_sigma_mps, extra.get("ball_speed_mps")),
            method,
            best["ball_speed_mps"],
        )
        if angles is not None:
            values["vla_deg"] = shot_value(
                "vla_deg",
                angles.vla_deg,
                _with_difference(angles.vla_sigma_deg, extra.get("vla_deg")),
                method,
                best["vla_deg"],
            )
            values["hla_deg"] = shot_value(
                "hla_deg",
                angles.hla_deg,
                _with_difference(angles.hla_sigma_deg, extra.get("hla_deg")),
                method,
                best["hla_deg"],
            )
    return Quality(
        flags=(),
        examined=(),
        values=values,
        result=result_word(values),  # type: ignore[arg-type]
        causes=causes,
        launch_status=launch_status,
    )


def _has_spacing_cause(q: Quality) -> bool:
    """True if ``quality`` gave the cause ``spacing_ambiguous`` (issue #415) or
    ``path_misses_rest`` (issue #562): the two limit the spin and the club speed equally."""
    return any(c.name in (SPACING_CAUSE, PATH_MISSES_REST) for c in q.causes)


def is_top_spin(spin_axis_deg: float | None) -> bool:
    """True for a spin axis of more than 90 degrees from back spin (vision-frames.md, section
    8.3): a top spin."""
    return spin_axis_deg is not None and math.isfinite(spin_axis_deg) and abs(spin_axis_deg) > 90.0


def with_spin(q: Quality, spin: SpinResult | None) -> Quality:
    """``q`` with the spin rate and the spin axis of step 7 (section 8.7; task V4-T8).

    A spin from the model (``method`` ``"model"``, section 8.7.2) has the best status
    ``estimated`` for the spin rate (section 10.3, rule 3) and the status ``none`` for the spin
    axis. A measured spin (``"pattern"``, Vision 8) has the best status ``measured``, except a
    top spin (a spin axis of more than 90 degrees from back spin, section 8.7.1): a full swing
    or a chip does not give it, thus its two values have the best status ``estimated``.
    ``None`` or ``method`` ``"none"``: no spin values. With the cause ``spacing_ambiguous`` (issue
    #415) the two values have the status ``none``: the model uses the ball speed, and a
    measured spin uses the time between the flashes (also for its number of turns).

    With the cause ``ball_bounced`` (issue #627) the spin of the model has the status ``none``: the
    table of the model is for the ball speed at the club, not for the speed after a bounce. A
    measured spin is that of the flight after the bounce, ``estimated`` at best.
    """
    if spin is None or spin.method not in ("model", "pattern"):
        return q
    bounced = any(c.name == BALL_BOUNCED for c in q.causes)
    if bounced and spin.method == "model":
        return q
    rate_best: ValueStatus = "estimated" if spin.method == "model" else "measured"
    axis_best: ValueStatus = "none" if spin.method == "model" else "measured"
    if spin.method == "pattern" and is_top_spin(spin.spin_axis_deg):
        rate_best = axis_best = "estimated"
    if bounced:
        rate_best = axis_best = "estimated"
    if _has_spacing_cause(q):
        rate_best = axis_best = "none"
    values = dict(q.values)
    values["spin_rate_rpm"] = shot_value(
        "spin_rate_rpm", spin.spin_rate_rpm, spin.spin_rate_sigma_rpm, spin.method, rate_best
    )
    values["spin_axis_deg"] = shot_value(
        "spin_axis_deg", spin.spin_axis_deg, spin.spin_axis_sigma_deg, spin.method, axis_best
    )
    return replace(q, values=values, result=result_word(values))


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    v = float(value)
    return v if math.isfinite(v) else None


def _radar_disagrees(
    club: ClubResult, radar: RadarValues | None, settings: AnalysisSettings
) -> bool:
    """The rule of the flag ``radar_disagrees`` (section 10.1) for the club speed. False
    without the radar club speed or without one of the two uncertainties."""
    speed, sigma = _finite(club.club_speed_mps), _finite(club.club_speed_sigma_mps)
    r_speed = _finite(getattr(radar, "club_speed_mps", None))
    r_sigma = _finite(getattr(radar, "club_speed_sigma_mps", None))
    if speed is None or sigma is None or r_speed is None or r_sigma is None or r_speed <= 0.0:
        return False
    combined = math.hypot(sigma, r_sigma)
    if not combined > 0.0:
        return False
    difference = (speed - r_speed) / r_speed
    z = (speed - r_speed) / combined
    return abs(difference) > settings.radar_difference_min and abs(z) > settings.radar_sigma_factor


def club_cause_applies(club: ClubResult) -> bool:
    """True if the frame of the ball at rest has a club observation: only then a failure of
    the club step is a cause and a camera note (a shot without a club gets none)."""
    return any(int(n) > 0 for n in club.club_images.values())


def club_cause_name(reason: str) -> str:
    """The name of the cause of a failure of the club step."""
    return "few_club_images" if reason == "few_club_images" else f"club_{reason}"


def with_club(
    q: Quality,
    club: ClubResult | None,
    *,
    nominal_lens: bool,
    scale_known: bool,
    settings: AnalysisSettings,
    radar: RadarValues | None = None,
) -> Quality:
    """``q`` with the club speed of step 6 (section 8.6; task V6-T2).

    The causes that limit the club speed (``StatusCause`` with the key ``club_speed_mps``):

    - ``one_camera`` (``estimated``): the method ``ball_depth`` (one camera, the depth of the
      ball at rest, assumption A8).
    - ``no_camera_calibration`` (``estimated``): the default lens (section 11.4).
    - ``calibration_scale_not_known`` (``estimated``): the calibration does not give the
      uncertainty of its scale.
    - ``radar_disagrees`` (``estimated``): the rule of section 10.1 with the radar club speed
      of ``radar`` (the ``RadarValues`` of the input): a difference of more than
      ``radar_difference_min`` of the radar speed and more than ``radar_sigma_factor``
      combined standard uncertainties.
    - A failure of the club step (``none``), only if the frame has a club observation (a shot
      without a club gets no cause): ``few_club_images`` (fewer than 2 club images before
      the impact in each camera; a new name, no flag of section 10.1 has it), else
      ``club_<reason>`` with the reason of ``ClubResult`` (for example ``club_ambiguous``,
      ``club_epipolar``, ``club_no_lens``, ``club_non_finite``). The text is
      ``ClubResult.text``.

    The cause ``spacing_ambiguous`` of ``quality`` (issue #415) also limits the club speed to
    ``estimated``: the speed comes from the club images, but the club step selects these images
    and their flash numbers with the launch time of the fit.

    Then the status of section 10.3 with the limits of section 10.2 (``LIMITS``).
    """
    if club is None:
        return q
    key = ("club_speed_mps",)
    causes: list[StatusCause] = []

    def add(name: str, best: ValueStatus, text: str) -> None:
        causes.append(StatusCause(name, key, best, text))

    if club.method == "ball_depth":
        add("one_camera", "estimated", "The club points come from one camera.")
    if club.method != "none":
        if nominal_lens:
            add("no_camera_calibration", "estimated", "The camera calibration does not apply.")
        if not scale_known:
            add(
                "calibration_scale_not_known",
                "estimated",
                "The calibration does not give the uncertainty of its scale.",
            )
        if _radar_disagrees(club, radar, settings):
            add("radar_disagrees", "estimated", "The club speed disagrees with the radar.")
    if club.method == "none" and club.reason is not None and club_cause_applies(club):
        add(club_cause_name(club.reason), "none", club.text)
    rank = {"none": 0, "estimated": 1, "measured": 2}
    best: ValueStatus = "measured"
    for cause in causes:
        if rank[cause.best] < rank[best]:
            best = cause.best
    if _has_spacing_cause(q) and best == "measured":
        best = "estimated"
    method = club.method if club.method != "none" else None
    values = dict(q.values)
    values["club_speed_mps"] = shot_value(
        "club_speed_mps", club.club_speed_mps, club.club_speed_sigma_mps, method, best
    )
    return replace(q, values=values, causes=(*q.causes, *causes), result=result_word(values))


# ---------------------------------------------------------------- the flags (task V4-T5)

BS, VLA, HLA, CS, SR, SA = SHOT_KEYS

#: The names of the flags that this version examines (``Quality.examined``), in the sequence
#: of the table of section 10.1. The five names from ``radius_contradiction`` to
#: ``club_not_found`` are additions of task V4-T5 (from the causes of tasks V4-T4 and V6-T2);
#: ``spin_few_flashes`` is an addition of issue #307.
FLAG_NAMES: tuple[str, ...] = (
    "ball_not_found",
    "one_camera",
    "no_camera_calibration",
    "few_ball_images",
    "club_overlap",
    "saturated",
    "fit_rejected",
    "no_session_calibration",
    "unit_moved",
    "movement_not_known",
    "calibration_scale_warning",
    "radar_disagrees",
    "level_not_confirmed",
    "radius_contradiction",
    "launch_outside_window",
    "mic_disagrees",
    "calibration_scale_not_known",
    "club_not_found",
    "spin_few_flashes",
)
#: The flag of a ball flash that a camera did not expose, or whose frame is missing or not usable
#: (issue #515). Only a record with a
#: stream window and with confirmed flash lists can examine it (``examined_flags``).
NOT_EXPOSED_FLAG = "flash_not_exposed"

#: A confidence of this value or more is a "good confidence" (section 10.4, first value). The
#: condition of issue #87: on the difficult sets no value with a good confidence has an error
#: of more than 3 times its target (the benchmark and the tests examine it, not the analysis).
GOOD_CONFIDENCE = 0.8


@dataclass(frozen=True, slots=True)
class FlagResult:
    """One flag that applies to a result (section 10.1): the flag of the file, and in the
    memory the best status (``limits``) and the factor of the confidence (``factors``) of each
    key. The keys of the flag in the file are the keys of the two mappings."""

    name: str
    value: float | int | str | None
    text: str
    limits: Mapping[str, ValueStatus] = field(default_factory=dict)
    factors: Mapping[str, float] = field(default_factory=dict)

    def flag(self) -> QualityFlag:
        keys = tuple(k for k in SHOT_KEYS if k in self.limits or k in self.factors)
        return QualityFlag(self.name, keys, self.value, self.text)


def _limits(keys: tuple[str, ...], best: ValueStatus) -> dict[str, ValueStatus]:
    return dict.fromkeys(keys, best)


def _factors(keys: tuple[str, ...], factor: float) -> dict[str, float]:
    return dict.fromkeys(keys, factor)


def _fit_images(positions: BallPositions | None, fit: BallFit | None) -> list[object]:
    """The moving ball images (``BallImage``) of the positions that the fit used."""
    if positions is None or fit is None or not fit.ok:
        return []
    removed = set(fit.removed)
    out: list[object] = []
    for p in positions.moving:
        if p.flash in removed:
            continue
        images = p.images if isinstance(p.images, Mapping) else {}
        out.extend(images.values())
    return out


def _cover_fraction(circle: np.ndarray, boxes: list[tuple[float, float, float, float]]) -> float:
    """The part of the area of the circle (x, y, r) inside the union of the boxes
    (x_min, y_min, x_max, y_max): the share of 24 x 24 grid points in the circle that are in a
    box."""
    x, y, r = (float(v) for v in circle)
    n = 24
    s = (np.arange(n) + 0.5) / n * 2.0 - 1.0
    gx, gy = np.meshgrid(s, s)
    inside = gx * gx + gy * gy <= 1.0
    px, py = x + r * gx[inside], y + r * gy[inside]
    hit = np.zeros(px.shape, dtype=bool)
    for x0, y0, x1, y1 in boxes:
        hit |= (px >= x0) & (px <= x1) & (py >= y0) & (py <= y1)
    return float(hit.mean()) if hit.size else 0.0


def club_overlap_flashes(
    fit: BallFit | None,
    flashes: tuple[Flash, ...],
    detections: tuple[FrameDetections, ...] | list[FrameDetections],
    lenses: Mapping[Camera, tuple[CameraModel, Pose]],
    settings: AnalysisSettings,
) -> int:
    """The number of flashes after ``launch_us`` (without a launch time: after ``t0_us`` less
    one flash interval is not known, thus at ``t0_us`` or later) at which the box of a club
    observation of the frame, made larger by ``club_overlap_margin_px``, covers more than
    ``club_overlap_fraction`` of the projected circle of the fitted ball position, in one
    camera or more (the rule of ``club_overlap``, section 10.1). The club observations of
    ``club_confidence_min`` or more count, as in the club step."""
    if fit is None or not fit.ok or fit.p_unit_m is None or fit.v_unit_mps is None:
        return 0
    if fit.t0_us is None:
        return 0
    start = fit.launch_us if fit.launch_us is not None else fit.t0_us
    if _bounced(fit):  # the path of the fit starts at the bounce
        start = max(start, fit.t0_us)
    m = settings.club_overlap_margin_px
    boxes: dict[tuple[Camera, int], list[tuple[float, float, float, float]]] = {}
    for d in detections:
        if d.status != "ok":
            continue
        for c in d.clubs:
            conf = _finite(c.confidence)
            if conf is None or conf < settings.club_confidence_min:
                continue
            box = (c.box_x_min - m, c.box_y_min - m, c.box_x_max + m, c.box_y_max + m)
            if all(math.isfinite(v) for v in box):
                boxes.setdefault((d.camera, d.frame), []).append(box)
    if not boxes:
        return 0
    p0 = np.asarray(fit.p_unit_m, dtype=np.float64)
    v = np.asarray(fit.v_unit_mps, dtype=np.float64)
    count = 0
    for f in flashes:
        t = _finite(f.t_us)
        if t is None or t < start:
            continue
        p = p0 + v * (t - fit.t0_us) * 1e-6
        for cam, (model, pose) in lenses.items():
            frame_boxes = boxes.get((cam, f.frame))
            if not frame_boxes:
                continue
            circle = ball_circles(model, pose, p[None, :])[0]
            if not np.all(np.isfinite(circle)) or circle[2] <= 0.0:
                continue
            if _cover_fraction(circle, frame_boxes) > settings.club_overlap_fraction:
                count += 1
                break
    return count


def flags_of(
    *,
    association: Association | None,
    positions: BallPositions | None,
    fit: BallFit | None,
    angles: LaunchAngles | None,
    club: ClubResult | None,
    session_calibration: SessionCalibration | None,
    movement: object,
    radar: RadarValues | None,
    settings: AnalysisSettings,
    club_overlap: int = 0,
    club_scale_known: bool = True,
    rival_check: RivalCheck | None = None,
    spin: SpinResult | None = None,
) -> tuple[FlagResult, ...]:
    """The flags of section 10.1 that apply, in the sequence of ``FLAG_NAMES``.

    ``movement``: the ``MovementStatus`` of the input (another object: not known).
    ``club_overlap``: the number of flashes of ``club_overlap_flashes``.
    ``club_scale_known``: the calibration gives the scale uncertainty of the club points (the
    argument ``scale_known`` of ``with_club``).
    ``rival_check``: the check of the rival assignments (issue #231): if
    ``count_independent``, ``few_ball_images`` does not limit the status. An ambiguous flash
    spacing of the fit (issue #415) limits it in each case.
    ``spin``: the spin of step 7 (``SpinResult``), or ``None`` (no spin step). For a measured
    spin (method ``pattern``) the flag ``saturated`` does not limit the spin rate and the spin
    axis, and the flag ``spin_few_flashes`` examines ``SpinResult.flashes_used`` (issue #307).
    """
    out: list[FlagResult] = []
    fit_ok = fit is not None and fit.ok
    club_method = club.method if club is not None else "none"

    # ball_not_found
    moving = association.moving if association is not None else {}
    counts = [len(v) for v in moving.values()] if isinstance(moving, Mapping) else []
    largest = max(counts, default=0)
    if largest < 2:
        out.append(
            FlagResult(
                "ball_not_found",
                largest,
                "No camera has 2 or more moving ball images.",
                {**_limits((BS, VLA, HLA, SR, SA), "none"), CS: "estimated"},
            )
        )

    # one_camera: the ball positions (radius) or the club points (ball_depth) of one camera.
    ball_one = fit_ok and fit is not None and fit.method == "radius"
    club_one = club_method == "ball_depth"
    if ball_one or club_one:
        limits: dict[str, ValueStatus] = {}
        factors: dict[str, float] = {}
        if ball_one:
            # Owner decision of 12 December 2026 (section 10.3): a result from one camera gives
            # BS, VLA and HLA "estimated" at best, also below the measured limit of section 10.2.
            limits.update(_limits((BS, VLA, HLA), "estimated"))
            factors.update(_factors((BS, VLA), 0.8))
        if club_one:
            limits[CS] = "estimated"
        cam = (fit.radius_camera if ball_one and fit is not None else None) or (
            club.camera if club is not None else None
        )
        out.append(
            FlagResult(
                "one_camera",
                None if cam is None else str(cam),
                "The values come from one camera. The horizontal launch angle is not measured."
                if ball_one
                else "The club speed comes from one camera.",
                limits,
                factors,
            )
        )

    # no_camera_calibration
    if positions is not None and positions.nominal_lens:
        keys = (BS, VLA, HLA, CS)
        out.append(
            FlagResult(
                "no_camera_calibration",
                None,
                "No camera calibration applies: the analysis uses the default lens.",
                _limits(keys, "estimated"),
                _factors(keys, 0.5),
            )
        )

    # few_ball_images
    ambiguous = bool(association is not None and association.ambiguous) or bool(
        positions is not None and positions.ambiguous
    )
    n_positions = int(fit.n_positions) if fit is not None else 0
    spacing = _spacing_ambiguous(fit)
    if (fit_ok and n_positions < settings.flag_positions_min) or ambiguous or spacing:
        limited = ambiguous and not count_independent(association, positions, rival_check)
        few_limits = _limits((BS, VLA, HLA), "estimated") if limited else {}
        if spacing:
            # Issue #415: the limits of the cause ``spacing_ambiguous``. The club speed only if the
            # club step gave one (it then used the launch time of the fit).
            few_limits.update(_limits((BS, SR, SA), "none"))
            if fit_ok and club_method != "none":
                few_limits[CS] = "estimated"
        out.append(
            FlagResult(
                "few_ball_images",
                n_positions,
                _spacing_text(fit)
                if spacing and fit is not None
                else (
                    "The flash numbers of the ball images are not certain."
                    if limited
                    else "The flash numbers of the ball images are not certain. The values "
                    "do not depend on them."
                )
                if ambiguous
                else f"The fit uses {n_positions} ball positions.",
                few_limits,
                _factors((BS, VLA, HLA, SR, SA), 0.9),
            )
        )

    # club_overlap
    if club_overlap > 0:
        out.append(
            FlagResult(
                "club_overlap",
                int(club_overlap),
                "The club head covers a part of a ball image.",
                {},
                _factors(SHOT_KEYS, 0.9),
            )
        )

    # saturated
    fractions: list[float] = []
    for im in _fit_images(positions, fit):
        sat = _finite(getattr(getattr(im, "obs", None), "saturated_fraction", None))
        if sat is not None:
            fractions.append(sat)
    pattern = spin is not None and spin.method == "pattern"
    if fractions and max(fractions) > settings.saturated_fraction_max:
        # Issue #307 (owner decision of 18 December 2026): the spin step does not use a
        # saturated image (``SpinSettings.saturated_max``), thus the flag does not limit a
        # measured spin (method ``pattern``). It limits the spin of the spin model as before.
        out.append(
            FlagResult(
                "saturated",
                max(fractions),
                "A moving ball image is saturated.",
                {} if pattern else _limits((SR, SA), "estimated"),
                _factors((BS, VLA, HLA), 0.9),
            )
        )

    # fit_rejected
    if fit is not None and fit.status == "rejected":
        out.append(
            FlagResult(
                "fit_rejected",
                _finite(fit.chi2_per_dof),
                "The fit of the ball path was rejected."
                if fit.reason is None or fit.reason not in FLIGHT_REASON_TEXT
                else FLIGHT_REASON_TEXT[fit.reason],
                _limits((BS, VLA, HLA, SR, SA), "none"),
            )
        )

    # no_session_calibration and the flags of the session calibration
    if session_calibration is None:
        hla_best: ValueStatus = "none" if settings.nominal_aim_sigma_deg is None else "estimated"
        out.append(
            FlagResult(
                "no_session_calibration",
                None,
                "No session calibration applies: the aim and the level of the unit are not "
                "measured.",
                {VLA: "estimated", HLA: hla_best, SA: "estimated"},
                _factors((VLA, HLA, SA), 0.5),
            )
        )
    move = getattr(movement, "movement", None)
    if move == "moved":
        out.append(
            FlagResult(
                "unit_moved",
                None,
                "The unit moved after the session calibration.",
                _limits((VLA, HLA, SA), "estimated"),
                _factors((VLA, HLA, SA), 0.5),
            )
        )
    if session_calibration is not None and move in ("not_known", "not_run", None):
        out.append(
            FlagResult(
                "movement_not_known",
                None if move is None else str(move),
                "The movement check cannot tell if the unit moved.",
                {},
                _factors((VLA, HLA, SA), 0.95),
            )
        )
    if session_calibration is not None:
        warn = [
            r
            for r in getattr(session_calibration, "reasons", ())
            if r in ("scale_corrected", "scale_check_weak", "fixture_not_measured")
        ]
        if warn:
            out.append(
                FlagResult(
                    "calibration_scale_warning",
                    str(warn[0]),
                    "The scale of the session calibration is not confirmed.",
                    _limits((BS, CS), "estimated"),
                    _factors((BS, CS), 0.7),
                )
            )

    # radar_disagrees
    radar_keys: list[str] = []
    differences: list[float] = []
    if fit_ok and fit is not None and fit.checks.radar_contradiction and not _bounced(fit):
        radar_keys.append(BS)
        d = _finite(fit.checks.radar_ball_difference)
        if d is not None:
            differences.append(d)
    if club is not None and club_method != "none" and _radar_disagrees(club, radar, settings):
        radar_keys.append(CS)
        r_speed = _finite(getattr(radar, "club_speed_mps", None))
        speed = _finite(club.club_speed_mps)
        if r_speed and speed is not None:
            differences.append((speed - r_speed) / r_speed)
    if radar_keys:
        keys = tuple(radar_keys)
        out.append(
            FlagResult(
                "radar_disagrees",
                max(differences, key=abs) if differences else None,
                "The radar speed disagrees with the speed from the images.",
                _limits(keys, "estimated"),
                _factors(keys, 0.7),
            )
        )

    # level_not_confirmed
    if session_calibration is not None:
        level = getattr(session_calibration, "level_reference", None)
        if level != "spirit_level_adjusted":
            out.append(
                FlagResult(
                    "level_not_confirmed",
                    None if level is None else str(level),
                    "Nobody confirmed that the mat is level.",
                    {},
                    _factors((VLA, HLA, SA), 0.95),
                )
            )

    # The additions of task V4-T5 (the causes of tasks V4-T4 and V6-T2).
    if fit_ok and fit is not None:
        c = fit.checks
        n_radius = int(c.radius_contradictions) + (1 if c.rest_radius_contradiction else 0)
        if n_radius > 0:
            out.append(
                FlagResult(
                    "radius_contradiction",
                    n_radius,
                    "The radius of a ball image contradicts the distance of its position.",
                    _limits((BS, VLA, HLA), "estimated"),
                    _factors((BS, VLA, HLA), 0.5),
                )
            )
        if c.launch_outside_window:
            out.append(
                FlagResult(
                    "launch_outside_window",
                    _finite(c.launch_window_z),
                    "The launch time is outside the window of the flash timing.",
                    _limits((BS,), "estimated"),
                    _factors((BS,), 0.5),
                )
            )
        if c.mic_contradiction:
            out.append(
                FlagResult(
                    "mic_disagrees",
                    _finite(c.mic_launch_z),
                    "The launch time disagrees with the microphone.",
                    _limits((BS,), "estimated"),
                    _factors((BS,), 0.5),
                )
            )
    scale_keys: list[str] = []
    if fit_ok and fit is not None and fit.scale_sigma_ratio is None:
        scale_keys.append(BS)
    if club is not None and club_method != "none" and not club_scale_known:
        scale_keys.append(CS)
    if scale_keys:
        keys = tuple(scale_keys)
        out.append(
            FlagResult(
                "calibration_scale_not_known",
                None,
                "The calibration does not give the uncertainty of its scale.",
                _limits(keys, "estimated"),
                _factors(keys, 0.8),
            )
        )
    if (
        club is not None
        and club_method == "none"
        and club.reason is not None
        and club_cause_applies(club)
    ):
        out.append(
            FlagResult(
                "club_not_found",
                str(club.reason),
                club.text or "The club step gave no club speed.",
                {CS: "none"},
            )
        )

    # spin_few_flashes (issue #307): the images of a measured spin come from few flashes. With
    # fewer flashes the number of turns and the outlier rejection have less data.
    if pattern and spin is not None:
        n_flashes = spin.flashes_used
        if n_flashes is None or n_flashes < settings.spin_flashes_min:
            out.append(
                FlagResult(
                    "spin_few_flashes",
                    n_flashes,
                    "The measured spin comes from the images of "
                    + ("an unknown number of" if n_flashes is None else str(n_flashes))
                    + " flashes.",
                    _limits((SR, SA), "estimated"),
                )
            )

    order = {n: i for i, n in enumerate(FLAG_NAMES)}
    stream = (
        _path_flag(fit, club_method != "none"),
        _not_exposed_flag(association),
        _bounce_flag(fit),
        _images_flag(fit),
    )
    return (*sorted(out, key=lambda f: order[f.name]), *(f for f in stream if f is not None))


_RANK: Mapping[str, int] = {"none": 0, "estimated": 1, "measured": 2}


def examined_flags(association: Association | None, fit: BallFit | None = None) -> tuple[str, ...]:
    """The flags that ``flags_of`` examined: ``FLAG_NAMES``, ``PATH_MISSES_REST`` if the
    fit examined it (a stream window and a launch time), ``NOT_EXPOSED_FLAG`` if the flash
    lists of a camera are known (``not_exposed``), and ``BALL_BOUNCED`` and ``IMAGES_DISAGREE`` if
    the flight fit gave a path (``BallFit.model``, issue #627)."""
    names = FLAG_NAMES
    if fit is not None and fit.ok and _misses_rest(fit) is not None:
        names = (*names, PATH_MISSES_REST)
    if association is not None and association.not_exposed:
        names = (*names, NOT_EXPOSED_FLAG)
    if fit is not None and fit.ok and fit.model is not None:
        names = (*names, BALL_BOUNCED, IMAGES_DISAGREE)
    return names


def _bounce_flag(fit: BallFit | None) -> FlagResult | None:
    """The flag of a ball that touched the mat (issue #627). Its value is the time from the impact
    to the bounce in ms. It has no factor: the uncertainty tells how good the values of the flight
    after the bounce are, and the status tells that they are not the values of the launch."""
    if fit is None or not _bounced(fit):
        return None
    bounce, launch = _finite(fit.bounce_us), _finite(fit.launch_us)
    return FlagResult(
        BALL_BOUNCED,
        None if bounce is None or launch is None else round((bounce - launch) * 1e-3, 2),
        BOUNCE_TEXT,
        _limits((BS, VLA, HLA, SR, SA), "estimated"),
    )


def _images_flag(fit: BallFit | None) -> FlagResult | None:
    """The flag of the ball images that do not agree with the path of the flight fit (issue
    #627). Its value is the number of these images. The factor gives the mark "low confidence"."""
    off, hidden = bad_images(fit)
    if fit is None or not fit.ok or not (off or hidden):
        return None
    return FlagResult(
        IMAGES_DISAGREE,
        off + hidden,
        _images_text(fit, off, hidden),
        _limits((BS, VLA, HLA), "estimated"),
        _factors((BS, VLA, HLA), 0.7),
    )


def _path_flag(fit: BallFit | None, club: bool) -> FlagResult | None:
    """The flag of a path that does not pass the ball at rest (issue #562). ``club``: the club step
    gave a club speed. Its value is the distance in mm."""
    if fit is None or not fit.ok or not _misses_rest(fit):
        return None
    limits = _limits((BS, VLA, HLA, SR, SA), "none")
    if club:
        limits[CS] = "estimated"
    return FlagResult(
        PATH_MISSES_REST,
        round(1e3 * (_finite(fit.checks.rest_miss_m) or 0.0), 1),
        _PATH_TEXT,
        limits,
    )


def _not_exposed_flag(association: Association | None) -> FlagResult | None:
    """The flag of the ball flashes without a usable frame in a camera. It limits no value: the
    uncertainty and the number of positions already tell what the lost image changes."""
    lost = {} if association is None else association.not_exposed
    parts = [
        f"camera {cam.upper()}: {', '.join(str(n) for n in lost[cam])}"
        for cam in sorted(lost)
        if lost[cam]
    ]
    if not parts:
        return None
    return FlagResult(
        NOT_EXPOSED_FLAG,
        sum(len(v) for v in lost.values()),
        f"Ball flashes that are in no usable frame of a camera ({'; '.join(parts)}).",
        {},
        _factors((BS, VLA, HLA), 1.0),
    )


def with_flags(
    q: Quality, flags: tuple[FlagResult, ...], examined: tuple[str, ...] = FLAG_NAMES
) -> Quality:
    """``q`` with the flags (section 10.1): the best status of each flag (section 10.3, rules
    1 and 3) and the factors of the confidence (section 10.4). ``examined``: the names of the
    flags that were examined (``examined_flags``).

    The status of a value can only go down: the best status of a flag that is ``estimated``
    changes ``measured`` to ``estimated``; ``none`` removes the value. The confidence of a
    value is its ``c_u`` (from ``shot_value``) times the factors of the flags. Call it one time,
    after ``with_spin`` and ``with_club``.

    A second call is refused (``ValueError``): ``q.examined`` is not empty, and the confidence
    of ``q`` already contains the factors, thus a second call would multiply them again. A
    factor that is not a finite number from 0 to 1 is refused (``ValueError``).
    """
    if q.examined:
        raise ValueError("with_flags: the flags were already applied (examined is not empty)")
    for f in flags:
        for key, x in f.factors.items():
            if not (isinstance(x, (int, float)) and math.isfinite(x) and 0.0 <= x <= 1.0):
                raise ValueError(
                    f"with_flags: the factor of {f.name} for {key} is {x!r}, not in 0 to 1"
                )
    values = dict(q.values)
    for key, v in q.values.items():
        if v.status == "none":
            continue
        best = "measured"
        factor = 1.0
        for f in flags:
            b = f.limits.get(key)
            if b is not None and _RANK[b] < _RANK[best]:
                best = b
            factor *= float(f.factors.get(key, 1.0))
        if best == "none":
            values[key] = ShotValue(key)
            continue
        status: ValueStatus = v.status if _RANK[v.status] <= _RANK[best] else best  # type: ignore[assignment]
        c_u = 1.0 if v.confidence is None else float(v.confidence)
        values[key] = replace(v, status=status, confidence=c_u * factor)
    return replace(
        q,
        flags=tuple(f.flag() for f in flags),
        examined=examined,
        values=values,
        result=result_word(values),  # type: ignore[arg-type]
    )


__all__ = [
    "BALL_BOUNCED",
    "BOUNCE_TEXT",
    "FLAG_NAMES",
    "FLIGHT_REASON_TEXT",
    "IMAGES_DISAGREE",
    "bad_images",
    "PATH_MISSES_REST",
    "SPACING_CAUSE",
    "GOOD_CONFIDENCE",
    "FlagResult",
    "LAUNCH_KEY",
    "LIMITS",
    "Limit",
    "ambiguity_reasons",
    "causes_of",
    "club_overlap_flashes",
    "count_independent",
    "flags_of",
    "with_flags",
    "examined_flags",
    "quality",
    "result_word",
    "rival_check",
    "shot_value",
    "club_cause_applies",
    "club_cause_name",
    "with_club",
    "with_spin",
]
