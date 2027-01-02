"""The first failed step of each record of a session (issue #420).

``triage_session`` reads a session folder and gives a ``SessionTriage`` (``triage.model``):
the facts of each record, the state of each step of ``model.STEPS``, the first failed step and
the ranked causes. It only reads. It does not write into the session folder, it sends nothing,
and it does not read ``truth.json``. ``software/docs/triage-report.md`` (sections 4 and 5) has
the same rules for the user: change the two together.

Sources of the facts: ``storage.reader``, the best analysis result (``dataset.comparison``:
the full check of the fields and the notes of the files that do not count), ``core.counts``
(an attempt), ``core.checks`` (a real shot, the lead of the detection), and the rule of the
OpenGolfSim output (``output.integration``, ``output.shotvalues``).

The rule of each step
---------------------

A step has the state ``FAIL`` if it has a cause with the severity ``"fail"``. It is
``NOT_KNOWN`` if the data to judge it does not exist. Else it is ``PASS``. The steps are
independent: a step after a failed step keeps its own state if its data exists. These cases
make a later step ``NOT_KNOWN`` (its fail causes are then warnings):

- A missed-shot record: each step after the trigger. The record has no shot data.
- A false trigger: each step from "ball found". There was no shot, thus no ball to find.
- No analysis result file that can be used: association, fit, calibration and output. The
  steps trigger, frames, exposure and ball found come from the capture checks.
- The analysis stopped with an error (an exception): association and calibration. The fit
  fails with the text of the error, because it is the step that must give the values.
- No ball that moves (``flag:ball_not_found``): association and fit. No ball in one of the
  cameras: the association, if it has no fail of its own.

=============  ==================================================================================
Step           Fail (F), warning (W), not known (N)
=============  ==================================================================================
trigger        F ``missed_shot``, ``label:false_trigger``. W ``mic_trigger`` (the second trigger
               started the shot: critical path stage 3), ``check:impact_time``,
               ``check:detection_before_impact`` (for a radar trigger). N with W
               ``manual_trigger``: it is no failure of the hardware, but no sensor was examined.
               N with W ``trigger_not_known``: the record has no trigger source.
frames         F ``controller_record_lost``; ``check:`` ``frame_a``, ``frame_b``,
               ``flash_count``, ``radar_data``. N if one of these checks is missing. W
               ``frame_file:<camera>``: the frame arrived, but its file is not in the record
               folder now, or it is not an 8-bit grey image. W ``radar_file``, and
               ``detector_file`` of a missed-shot record: the record names the file, but the
               file is not in the record folder now.
exposure       F ``check:flashes_in_exposure``; ``dark_frame:<camera>`` and
               ``white_frame:<camera>`` (below). N if the controller record is lost, if the check
               is missing, or if the controller did not know the exposures (``camera_sync``
               ``delay`` with firmware 0.12.0 or later).
ball_found     F ``label:bad_capture``, ``check:ball_seen_a``, ``check:ball_seen_b``,
               ``ball_images:<camera>``, ``flag:ball_not_found``. N for a camera without a frame.
association    F ``flag:few_ball_images`` when the flash numbers are not certain and the values
               depend on them, ``flag:one_camera`` for the ball, ``cameras_used`` (the same fact
               in a result without examined flags).
fit            F ``analysis_error``, ``result_failed``, the flags below, ``value:<key>``,
               ``flag:few_ball_images`` when too few ball positions explain such a value.
calibration    F the flags below, ``calibration_id``, ``session_calibration_id``.
output         F ``output:<reason>`` (the rule of the values, ``shotvalues.REFUSE_*``),
               ``output:record`` (``is_eligible_record`` refuses the record),
               ``output:practice_swing`` (``practice_swing_reason``: the ball did not move).
=============  ==================================================================================

- The bad-capture report is a fail of "ball found": its meaning is "the record is not usable,
  for example the ball went out of the image" (capture app design, section 8.2).
- The ball of one camera: a camera in ``cameras_used`` gave ball positions to the result, thus
  it shows the ball, and a failed ``ball_seen`` check is a warning (the simple check does not
  find each ball, capture app design, section 13). Else fewer than 2 ball images of the
  analysis are a fail (2 positions, as the check), also if the check passes. Else the check
  decides.
- Dark and white frames: examined for a camera whose ball was not found (the check
  ``ball_seen`` failed and the camera is not in ``cameras_used``, or the analysis did not find
  it), and for a camera for which the association failed (flash numbers that are not certain:
  the two cameras). The source is ``core.ballfind.find_balls``: no region above its threshold is
  a dark frame, a threshold of 255 is a white frame. Limit: with nothing lit in the image, the
  tool cannot tell an empty view from a view without light. A frame with light and no ball (the
  mat is visible) is a fail of "ball found".
- No camera calibration: if the first failed step is "ball found", "association" or "fit", with
  a cause from the analysis, that step gets the warning ``default_lens:<step>`` and its text
  tells it. The missing calibration is then a possible cause. The sequence of the steps stays.
- A number of a file that is not finite, or a whole number above ``INT_MAX``, is not known.
- Each text of a file goes through ``sources.no_path``. ``sources.frame_image`` opens the images;
  it refuses the name ``truth.json``.
- The output uses the default options of the live output (``OpenGolfSimConfig``), but accepts
  each known origin: a result of the replay tool shows what the output does with these values
  (OpenGolfSim document, section 8.1). A manual trigger is not a reason here. A failed capture
  check alone is not a cause of the step "output" (issue #432): it is a cause of its own step.
  The sequence is that of the live output: a record or a result that is refused for another
  reason is not examined for a practice swing.

Quality flags
-------------

The table of the best status is vision-design.md, section 10.1. A flag is a fail if it does not
let the ball speed, the VLA or the HLA be ``"measured"`` (its best status is ``"estimated"`` or
``"none"``). A flag that only decreases the confidence, or that limits only the club speed or
the spin, is a warning.

===============================  ============  ==================================================
Flag                             Step          Severity
===============================  ============  ==================================================
``ball_not_found``               ball_found    fail. Warning if the controller record is lost: the
                                               flag then tells that no flash number is known, not
                                               that no camera shows the ball
``saturated``                    exposure      warning (limits only a spin that is not measured)
``flash_not_exposed``            exposure      warning (a flash between two frames of a stream)
``ball_left_picture``            ball_found    warning (the cause of few ball images)
``club_overlap``                 ball_found    warning
``few_ball_images``              association   fail if the flash numbers limit the values, else
                                               warning. Fail of the step "fit" (its first cause)
                                               if the fit has fewer than ``POSITIONS_MIN``
                                               positions and a value is not measured for no other
                                               reason (a result with values)
``one_camera``                   association   fail for the ball. Warning: only the club speed; or
                                               ``no_camera_calibration`` is set (it always gives
                                               one camera, section 11.4); or a camera shows no
                                               ball (an earlier step has the cause)
``fit_rejected``                 fit           fail
``ball_bounced``                 fit           fail (the values are those after the bounce)
``ball_images_disagree``         fit           fail
``mic_disagrees``                fit           fail
``radar_disagrees``              fit           fail for the ball speed, warning for the club speed
``club_not_found``               fit           warning
``spin_few_flashes``             fit           warning
``no_camera_calibration``        calibration   fail
``no_session_calibration``       calibration   fail
``unit_moved``                   calibration   fail
``calibration_scale_warning``    calibration   fail
``calibration_scale_not_known``  calibration   fail for the ball speed. Warning: only the club
                                               speed, or the ball positions of one camera
``movement_not_known``           calibration   warning
``level_not_confirmed``          calibration   warning
another name                     fit           warning
===============================  ============  ==================================================

An analysis before 0.19.0 (issue #627) could also give ``path_misses_rest``,
``radius_contradiction`` and ``launch_outside_window``. The page reads its files: the three are in
``OLD_FLAGS`` and are a fail of the step "fit".

The fit passes when the ball speed and the VLA are measured, and also when they are only
estimated because of a flag of another step: that step then has the fail. A value that no flag
explains is the fail ``value:<key>`` (for example an uncertainty above the limit of section
10.2). The HLA is not necessary: the result ``"ok"`` does not need it.
"""

from __future__ import annotations

import contextlib
import logging
import math
from collections.abc import Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np

from flopshot.analysis.result import NO_VALUE_ERROR
from flopshot.analysis.settings import AnalysisSettings
from flopshot.core.ballfind import find_balls
from flopshot.core.checks import check_detection_before_impact, exposure_not_examined, is_real_shot
from flopshot.core.config import MIC_DISTANCE_M
from flopshot.core.counts import SessionCounter
from flopshot.dataset.comparison import _best, shot_row, sound_delay_us
from flopshot.dataset.mic_distance import DEFAULT, MicDistances
from flopshot.dataset.shotdata import NO_PATH_TEXTS
from flopshot.output.integration import (
    OpenGolfSimConfig,
    is_eligible_record,
    live_reason,
    practice_swing_reason,
)
from flopshot.output.shotvalues import ShotDecision, ValueRules, decide_shot
from flopshot.storage import names
from flopshot.storage.model import MissedRecord, ShotRecord
from flopshot.storage.reader import (
    RecordRef,
    read_missed,
    read_session,
    read_shot,
)
from flopshot.storage.results import ORIGINS
from flopshot.triage import model as m
from flopshot.triage.sources import MISSING, frame_image, no_path

log = logging.getLogger(__name__)

_FAIL = "fail"
_WARNING = "warning"
_CAMERA_NAMES = {"a": "camera A", "b": "camera B"}
#: The code of the warning for an image file with a problem: ``frame_file:<camera>``. The page
#: does not fold a record with it.
FRAME_FILE = "frame_file"
#: The codes of the warnings for a lost ``radar.npy`` and a lost ``detector.npy``. The page does
#: not fold a record with ``RADAR_FILE``, and the notes of the session tell the two.
RADAR_FILE = "radar_file"
DETECTOR_FILE = "detector_file"
#: The fit has too few ball positions below this number (the flag ``few_ball_images``).
POSITIONS_MIN = AnalysisSettings().flag_positions_min

_BS, _VLA, _HLA = "ball_speed_mps", "vla_deg", "hla_deg"
_VALUE_NAMES = {_BS: "ball speed", _VLA: "vertical launch angle"}
_ALL = frozenset({_BS, _VLA, _HLA})
_NONE: frozenset[str] = frozenset()

#: The flags that only a file of an analysis before 0.19.0 has.
OLD_FLAGS: Mapping[str, tuple[str, frozenset[str]]] = {
    "path_misses_rest": (m.FIT, _ALL),
    "radius_contradiction": (m.FIT, _ALL),
    "launch_outside_window": (m.FIT, frozenset({_BS})),
}
#: Each flag: its step, and the values of the ball that cannot be "measured" with the flag
#: (vision-design.md section 10.1, column "Best status").
FLAG_RULES: Mapping[str, tuple[str, frozenset[str]]] = {
    "ball_not_found": (m.BALL_FOUND, _ALL),
    "one_camera": (m.ASSOCIATION, _ALL),
    "no_camera_calibration": (m.CALIBRATION, _ALL),
    "few_ball_images": (m.ASSOCIATION, _ALL),
    "club_overlap": (m.BALL_FOUND, _NONE),
    "saturated": (m.EXPOSURE, _NONE),
    "flash_not_exposed": (m.EXPOSURE, _NONE),
    "ball_left_picture": (m.BALL_FOUND, _NONE),
    "fit_rejected": (m.FIT, _ALL),
    "ball_bounced": (m.FIT, _ALL),
    "ball_images_disagree": (m.FIT, _ALL),
    "no_session_calibration": (m.CALIBRATION, frozenset({_VLA, _HLA})),
    "unit_moved": (m.CALIBRATION, frozenset({_VLA, _HLA})),
    "movement_not_known": (m.CALIBRATION, _NONE),
    "calibration_scale_warning": (m.CALIBRATION, frozenset({_BS})),
    "radar_disagrees": (m.FIT, frozenset({_BS})),
    "level_not_confirmed": (m.CALIBRATION, _NONE),
    "mic_disagrees": (m.FIT, frozenset({_BS})),
    "calibration_scale_not_known": (m.CALIBRATION, frozenset({_BS})),
    "club_not_found": (m.FIT, _NONE),
    "spin_few_flashes": (m.FIT, _NONE),
    **OLD_FLAGS,
}
#: The flags that can be for the ball or only for the club speed: their ``keys`` tell it.
_FLAGS_BY_KEY = frozenset({"one_camera", "radar_disagrees", "calibration_scale_not_known"})
#: The flags with the best status "none" for the ball values.
_FLAGS_NONE = frozenset({"ball_not_found", "fit_rejected", "path_misses_rest"})


# ---------------------------------------------------------------- helpers


#: A whole number of a file above this is damaged data: it is not known. (The times of the
#: controller and the counts are far below it, and a float has each whole number up to it.)
INT_MAX = 2**53


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, int | float):
        return None
    try:
        number = float(v)
    except OverflowError:  # a whole number with more than 308 digits
        return None
    return number if math.isfinite(number) else None


def _int(v: Any) -> int | None:
    if not isinstance(v, int) or isinstance(v, bool) or abs(v) > INT_MAX:
        return None
    return v


def _ints(v: Any) -> tuple[int, ...]:
    return tuple(x for x in v if _int(x) is not None) if isinstance(v, list | tuple) else ()


def _text(v: Any) -> str:
    return v if isinstance(v, str) else ""


def _map(v: Any) -> Mapping[str, Any]:
    return v if isinstance(v, Mapping) else {}


def _error_text(exc: BaseException) -> str:
    if isinstance(exc, OSError) and exc.strerror:
        name = Path(str(exc.filename)).name if exc.filename else ""
        return ": ".join(t for t in (type(exc).__name__, name, exc.strerror) if t)
    return f"{type(exc).__name__}: {no_path(str(exc))}"


# ---------------------------------------------------------------- the facts


def _checks(record: ShotRecord) -> tuple[dict[str, bool], dict[str, str], dict[str, Any]]:
    """The results, the texts and the values of the capture checks, by name."""
    passed: dict[str, bool] = {}
    texts: dict[str, str] = {}
    values: dict[str, Any] = {}
    results = _map(record.checks).get("results")
    for r in results if isinstance(results, list) else ():
        name = r.get("name") if isinstance(r, Mapping) else None
        if isinstance(name, str):
            passed[name] = r.get("pass") is True
            texts[name] = no_path(_text(r.get("text")))
            values[name] = r.get("value")
    return passed, texts, values


def _value_facts(section: Any) -> dict[str, m.ValueFacts]:
    out: dict[str, m.ValueFacts] = {}
    for key, v in _map(section).items():
        if isinstance(v, Mapping):
            out[key] = m.ValueFacts(
                value=_num(v.get("value")),
                uncertainty=_num(v.get("uncertainty")),
                status=_text(v.get("status")) or "none",
                method=_text(v.get("method")) or None,
            )
    return out


def output_rules() -> ValueRules:
    """The default options of the live output, for a result of each known origin."""
    live = OpenGolfSimConfig().value_rules()
    return ValueRules(
        allow_estimated=live.allow_estimated,
        origins=ORIGINS,
        hla_if_none=live.hla_if_none,
        spin_if_none=live.spin_if_none,
        spin_default_rpm=live.spin_default_rpm,
    )


def _flags(data: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    flags = _map(data.get("quality")).get("flags")
    return [
        f
        for f in (flags if isinstance(flags, list) else ())
        if isinstance(f, Mapping) and isinstance(f.get("name"), str)
    ]


def _analysis(
    session: str, ref: RecordRef, distances: MicDistances
) -> tuple[m.AnalysisFacts | None, Mapping[str, Any], ShotDecision | None, list[str]]:
    """The facts and the JSON object of the best analysis result, the decision of the rule of
    the output, and the notes of the files that do not count."""
    best, notes = _best(ref.path)
    notes = [no_path(n) for n in notes]
    if best is None or best.data is None:
        return None, {}, None, notes[1:]  # notes[0]: "no analysis result"
    data = best.data
    try:
        row = shot_row(session, ref, distances=distances)
    except OverflowError:  # a whole number of the record that a float cannot have
        row = None
        notes = [*notes, "a number of the record is too large: the times were not compared"]
    decision = decide_shot(
        data, output_rules(), record_number=ref.number, analysis_file=best.path.name
    )
    facts = m.AnalysisFacts(
        file=best.path.name,
        run=_int(data.get("run")),
        origin=_text(data.get("origin")) or None,
        analysis_version=_text(data.get("analysis_version")) or None,
        result=_text(data.get("result")),
        error=no_path(_text(data.get("error"))) or None,
        cameras_used=tuple(c for c in data.get("cameras_used") or () if isinstance(c, str)),
        shot=_value_facts(data.get("shot")),
        radar=_value_facts(data.get("radar")),
        radar_ball_difference=None if row is None else row.radar_ball_difference,
        radar_club_difference=None if row is None else row.radar_club_difference,
        launch_us=None if row is None else row.launch_us,
        impact_us=None if row is None else row.impact_us,
        mic_difference_us=None if row is None else row.mic_difference_us,
        duration_ms=_num(_map(data.get("times")).get("duration_ms")),
        calibration_id=_text(data.get("calibration_id")) or None,
        session_calibration_id=_text(data.get("session_calibration_id")) or None,
        flags=tuple(f["name"] for f in _flags(data)),
        examined=tuple(
            n for n in _map(data.get("quality")).get("examined") or () if isinstance(n, str)
        ),
        notes=tuple(notes),
        output_known=True,
        output_error=None if decision.sent else no_path(live_reason(decision)),
    )
    return facts, data, decision, notes


def _times(record: ShotRecord, lead_of_check: Any, distances: MicDistances) -> m.Times:
    """``lead_of_check``: the value of the check ``detection_before_impact`` in the record. It
    has the distance of the recording. It counts only if no better distance is known: that of the
    caller or that of the session calibration (then all the times of the record agree, and
    ``check_other_distance`` tells if the check of the recording does not)."""
    rec = record.controller_record
    if not isinstance(rec, Mapping):
        return m.Times()
    distance = distances.of(record)
    radar_us, mic_us = _int(rec.get("radar_us")), _int(rec.get("mic_us"))
    mic_impact_us = None if mic_us is None else mic_us - sound_delay_us(distance.metres)
    stored = _num(lead_of_check)
    other = False
    if stored is not None and mic_impact_us is not None and radar_us is not None:
        with contextlib.suppress(OverflowError):
            # More than 1 us: the check rounds its value to 1 us.
            other = abs(mic_impact_us - radar_us - stored) > 1.0
    lead = stored if distance.source == DEFAULT else None
    if lead is None:
        with contextlib.suppress(OverflowError):
            lead = _num(check_detection_before_impact(rec, distance.metres)["value"])
    triggers = _ints(rec.get("camera_trigger_us"))
    if not triggers:  # protocol version 1: one camera trigger
        triggers = _ints([rec.get("camera_us")])
    return m.Times(
        radar_us=radar_us,
        mic_us=mic_us,
        mic_impact_us=mic_impact_us,
        detection_lead_us=lead,
        camera_trigger_us=triggers,
        flash_us=_ints(rec.get("flash_us")),
        mic_distance_m=distance.metres,
        mic_distance_source=distance.source,
        check_lead_us=stored,
        check_other_distance=other,
    )


def _camera(cam: str, record: ShotRecord, times: m.Times, data: Mapping[str, Any]) -> m.CameraFacts:
    rec = record.cameras.get(cam)
    frames = [] if rec is None else rec.frames
    good = [f for f in frames if f.status == "ok"]
    expected = len(times.camera_trigger_us) or None
    shown = good
    if rec is not None and rec.stream is not None:
        # A stream window: the frames of the window, and the images of those with a flash.
        missing = rec.stream.frames_missing  # None: not known
        expected = None if missing is None else len(good) + missing or None
        shown = [f for f in rec.frames_to_examine() if f.status == "ok"]
    found = _map(_map(data.get("cameras")).get(cam))
    circle = _map(_map(_map(data.get("ball_at_rest")).get("cameras")).get(cam))
    xyr = [_num(circle.get(k)) for k in ("x", "y", "r")]
    # Without a frame, the counts of 0 are no measurement (``analysis.result.failed_json``).
    examined = bool(found.get("frames"))
    text = _text(found.get("text"))
    if not text and rec is not None:
        problems = [p for (c, _), p in record.frame_problems.items() if c == cam]
        text = _text(rec.error) or "; ".join(problems)
    return m.CameraFacts(
        camera=cam,
        status=None if rec is None else rec.status,
        frames_expected=expected,
        frames_ok=len(good),
        frame_files=tuple(f.file for f in shown if f.file),
        flash_us=tuple(t for f in frames for t in _ints(f.flash_us)),
        ball_images=_int(found.get("ball_images")) if examined else None,
        club_images=_int(found.get("club_images")) if examined else None,
        text=no_path(text),
        rest_circle=None if None in xyr else (xyr[0], xyr[1], xyr[2]),  # type: ignore[arg-type]
    )


def _is_attempt(record: ShotRecord | MissedRecord) -> bool:
    counter = SessionCounter()
    counter.add(record)
    return bool(counter.attempts())


# ---------------------------------------------------------------- the rule of the steps


def _numbers_text(flag: Mapping[str, Any]) -> bool:
    """The flag ``few_ball_images`` is about flash numbers that are not certain: only a result of an
    analysis before 0.19.0
    (``quality.flags_of``: its other text is "The fit uses n ball positions")."""
    return "not certain" in _text(flag.get("text"))


class _Judge:
    """Collects the causes and the states of one record."""

    def __init__(self) -> None:
        self.causes: list[m.Cause] = []
        #: The steps that cannot be judged, with the reason.
        self.unknown: dict[str, str] = {}
        #: The text of a step that passes.
        self.passed: dict[str, str] = {}

    def add(
        self,
        step: str,
        severity: str,
        code: str,
        text: str,
        source: str,
        value: Any = None,
    ) -> None:
        """The text goes through ``no_path``: it can be the text of a file."""
        if isinstance(value, str):
            value = no_path(value)
        elif _int(value) is None:
            value = _num(value)
        self.causes.append(m.Cause(step, severity, code, no_path(text), source, value))

    def lost_file(self, code: str, file: str | None, data: np.ndarray | None) -> bool:
        """A warning if the record names the file and the reader found no file (``data`` is
        ``None``). The same severity as for an image file that is not there."""
        if not file or data is not None:
            return False
        self.add(m.FRAMES, _WARNING, code, f"{file} is not in the record folder.", "record")
        return True

    def not_known(self, steps: Iterable[str], text: str) -> None:
        """These steps have no data to judge them. The first reason stays. A fail cause of
        such a step becomes a warning."""
        for step in steps:
            self.unknown.setdefault(step, text)

    def failed(self, step: str) -> bool:
        return any(c.step == step and c.severity == _FAIL for c in self.causes)

    def result(self) -> tuple[tuple[m.StepResult, ...], str | None, tuple[m.Cause, ...]]:
        causes = [
            m.Cause(c.step, _WARNING, c.code, c.text, c.source, c.value)
            if c.step in self.unknown
            else c
            for c in self.causes
        ]
        steps: list[m.StepResult] = []
        for step in m.STEPS:
            fails = [c.text for c in causes if c.step == step and c.severity == _FAIL]
            if fails:
                steps.append(m.StepResult(step, m.FAIL, fails[0]))
            elif step in self.unknown:
                steps.append(m.StepResult(step, m.NOT_KNOWN, self.unknown[step]))
            else:
                steps.append(m.StepResult(step, m.PASS, self.passed.get(step, "")))
        first = next((s.step for s in steps if s.state == m.FAIL), None)

        def rank(c: m.Cause) -> tuple[int, int]:
            if c.severity != _FAIL:
                return 2, m.STEPS.index(c.step)
            return (0 if c.step == first else 1), m.STEPS.index(c.step)

        return tuple(steps), first, tuple(sorted(causes, key=rank))  # the sort is stable


_AFTER_TRIGGER = m.STEPS[1:]
_ANALYSIS_STEPS = (m.ASSOCIATION, m.FIT, m.CALIBRATION, m.OUTPUT)


def _judge_missed(record: MissedRecord) -> _Judge:
    j = _Judge()
    j.add(
        m.TRIGGER,
        _FAIL,
        "missed_shot",
        "The user reported a shot, but no trigger started a record.",
        "record",
    )
    j.not_known(_AFTER_TRIGGER, "A missed-shot record has no images and no shot data.")
    j.lost_file(RADAR_FILE, record.radar.file, record.radar.samples)
    j.lost_file(DETECTOR_FILE, record.detector.file, record.detector.values)
    return j


class _ShotJudge(_Judge):
    """The rule of the steps for one shot record (see the module text)."""

    def __init__(
        self,
        record: ShotRecord,
        record_dir: Path,
        checks: Mapping[str, bool],
        check_texts: Mapping[str, str],
        check_values: Mapping[str, Any],
        cameras: Mapping[str, m.CameraFacts],
        analysis: m.AnalysisFacts | None,
        data: Mapping[str, Any],
        decision: ShotDecision | None,
        notes: list[str],
    ) -> None:
        super().__init__()
        self.record = record
        self.dir = record_dir
        self.checks = checks
        self.check_texts = check_texts
        self.check_values = check_values
        self.cameras = cameras
        self.analysis = analysis
        self.data = data
        self.decision = decision
        #: The analysis result files that do not count, with the reason.
        self.notes = notes
        self.lost = not isinstance(record.controller_record, Mapping)
        #: The analysis stopped with an exception (``analysis.result.failed_json``): it
        #: examined no flag, and the error is not the text of a result without values.
        self.stopped = (
            analysis is not None
            and analysis.result == "failed"
            and not analysis.examined
            and not (analysis.error or "").startswith(NO_VALUE_ERROR)
        )
        self.flags = {f["name"]: f for f in _flags(data)}
        self.ball = {cam: self._camera_shows_ball(cam) for cam in names.CAMERAS}
        #: The images of each camera that can be used (``frames`` reads them).
        self.images: dict[str, list[np.ndarray]] = {cam: [] for cam in names.CAMERAS}

        self.trigger()
        self.frames()
        self.exposure()
        self.ball_found()
        self.quality_flags()
        self.association()
        self.image_levels()
        self.calibration()
        self.fit()
        self.output()
        if record.labels.false_trigger:
            for step in m.STEPS[m.STEPS.index(m.BALL_FOUND) :]:
                self.unknown[step] = "False trigger: there was no shot."

    def result(self) -> tuple[tuple[m.StepResult, ...], str | None, tuple[m.Cause, ...]]:
        """If the analysis had no camera calibration, and the first failed step is an earlier
        step of the analysis: a warning, and the text of the step tells it."""
        steps, first, causes = super().result()
        by_analysis = any(
            c.step == first and c.severity == _FAIL and c.source == "analysis" for c in causes
        )
        if first not in (m.BALL_FOUND, m.ASSOCIATION, m.FIT) or not by_analysis:
            return steps, first, causes
        if not self.no_camera_calibration():
            return steps, first, causes
        text = (
            "No camera calibration applies: the analysis gives no ball values then (before "
            "analysis 0.19.0 it used the default lens). This is a possible cause of the failure "
            "of this step."
        )
        self.add(first, _WARNING, f"default_lens:{first}", text, "analysis")
        steps, first, causes = super().result()
        steps = tuple(replace(s, text=f"{s.text} {text}") if s.step == first else s for s in steps)
        return steps, first, causes

    # -------------------------------------------------- helpers

    def no_camera_calibration(self) -> bool:
        """The analysis gave a result without a camera calibration. An analysis that stopped does
        not tell it: its identifiers are always null."""
        a = self.analysis
        if a is None or self.stopped:
            return False
        return a.calibration_id is None or "no_camera_calibration" in self.flags

    def check(self, step: str, name: str, severity: str = _FAIL) -> None:
        """A cause if the check failed. A check that is not in the record: not known."""
        if name not in self.checks:
            if severity == _FAIL:
                self.not_known((step,), f"The record has no result of the check {name}.")
        elif not self.checks[name]:
            text = self.check_texts.get(name) or f"The check {name} failed."
            self.add(step, severity, f"check:{name}", text, "checks", self.check_values.get(name))

    def used(self, cam: str) -> bool:
        return self.analysis is not None and cam in self.analysis.cameras_used

    def analysed_images(self, cam: str) -> int | None:
        """The ball images that the analysis found, or None if it examined no frame."""
        if self.analysis is None or self.stopped:
            return None
        return self.cameras[cam].ball_images

    def _camera_shows_ball(self, cam: str) -> bool | None:
        if self.used(cam):
            return True
        if self.cameras[cam].frames_ok == 0:
            return None
        n = self.analysed_images(cam)
        if n is not None and n < 2:
            return False
        check = self.checks.get(f"ball_seen_{cam}")
        return check if check is not None else (None if n is None else True)

    def flag_for_ball(self, name: str) -> bool:
        """The flag is set, and it limits a value of the ball."""
        flag = self.flags.get(name)
        if flag is None or name not in FLAG_RULES:
            return False
        limits = FLAG_RULES[name][1]
        if name == "few_ball_images":
            # ``quality.flags_of``: only this text has a limit. The other texts are "The values
            # do not depend on them" and "The fit uses n ball positions".
            return _numbers_text(flag) and "do not depend" not in _text(flag.get("text"))
        if name in _FLAGS_BY_KEY and flag.get("keys"):
            return any(k in limits for k in flag["keys"])
        return bool(limits)

    # -------------------------------------------------- the capture steps

    def trigger(self) -> None:
        trigger = self.record.trigger
        if self.record.labels.false_trigger:
            text = "False-trigger report: a trigger without a shot."
            self.add(m.TRIGGER, _FAIL, "label:false_trigger", text, "labels")
        if trigger == "radar":
            self.passed[m.TRIGGER] = "The radar started the shot."
            self.check(m.TRIGGER, "detection_before_impact", _WARNING)
        elif trigger == "mic":
            text = "The microphone started the shot: the radar did not give the first trigger."
            self.add(m.TRIGGER, _WARNING, "mic_trigger", text, "record", trigger)
            self.passed[m.TRIGGER] = text
        elif not self.record.labels.false_trigger:
            if trigger == "manual":
                code = "manual_trigger"
                text = "A manual trigger started the record: no sensor was examined."
            else:
                code = "trigger_not_known"
                text = "The record does not tell which trigger started it."
            self.add(m.TRIGGER, _WARNING, code, text, "record", trigger)
            self.not_known((m.TRIGGER,), text)
        if not self.lost:
            self.check(m.TRIGGER, "impact_time", _WARNING)

    def frames(self) -> None:
        if self.lost:
            text = "The controller record is lost: the times and the flashes are not known."
            self.add(m.FRAMES, _FAIL, "controller_record_lost", text, "record")
        for name in ("frame_a", "frame_b", "flash_count", "radar_data"):
            self.check(m.FRAMES, name)
        for cam in names.CAMERAS:
            self._frame_files(cam)
        self.passed[m.FRAMES] = "The frames, the flashes and the radar data arrived."
        radar = self.record.radar
        if self.lost_file(RADAR_FILE, radar.file, radar.samples):
            text = f"The frames and the flashes arrived. {radar.file} is not in the record folder."
            self.passed[m.FRAMES] = no_path(text)
        if self.failed(m.FRAMES):  # a fail is known, also if another check is missing
            self.unknown.pop(m.FRAMES, None)

    def _frame_files(self, cam: str) -> None:
        """Reads the images of a camera. A warning for the files that are not there, and for
        those that are not an image: the frame arrived, but nobody can examine it now."""
        rec = self.record.cameras.get(cam)
        gone, damaged = 0, []
        for frame in rec.frames_to_examine() if rec is not None else ():
            if frame.status != "ok":
                continue
            image, problem = frame_image(self.dir, frame)
            if image is not None:
                self.images[cam].append(image)
            elif frame.file is None or problem == MISSING:
                gone += 1
            else:
                damaged.append(f"{frame.file}: {problem}")
        texts = []
        if gone:
            texts.append(
                f"{gone} image file(s) of {_CAMERA_NAMES[cam]} are not in the record folder."
            )
        if damaged:
            texts.append(
                f"{len(damaged)} image file(s) of {_CAMERA_NAMES[cam]} cannot be used. "
                + " ".join(damaged)
            )
        if texts:
            code, n = f"{FRAME_FILE}:{cam}", gone + len(damaged)
            self.add(m.FRAMES, _WARNING, code, " ".join(texts), "images", n)

    def exposure(self) -> None:
        if self.lost:
            text = "The controller record is lost: it is not known if the flashes were in time."
            self.not_known((m.EXPOSURE,), text)
        elif exposure_not_examined(self.record.controller_record):
            text = (
                "It is not known if the flashes were in the exposure: with camera_sync delay the "
                "controller does not know the exposures."
            )
            self.not_known((m.EXPOSURE,), text)
        self.check(m.EXPOSURE, "flashes_in_exposure", _WARNING if self.lost else _FAIL)
        self.passed[m.EXPOSURE] = "The flashes were in the exposure of the two cameras."

    def image_levels(self) -> None:
        """The dark and the white images, for each camera that a step names as the fault: the
        capture check or the analysis did not find its ball, or the association failed for it.
        This is after ``association``, because the exposure is a possible cause of that fault."""
        association = self.failed(m.ASSOCIATION)
        # Without certain flash numbers, the fault can be in each of the cameras.
        numbers = self.flag_for_ball("few_ball_images")
        for cam in names.CAMERAS:
            if (
                (self.checks.get(f"ball_seen_{cam}") is False and not self.used(cam))
                or self.ball[cam] is False
                or ("ball_not_found" in self.flags and not self.lost)
                or (association and (numbers or not self.used(cam)))
            ):
                self._image_level(cam)
        if self.failed(m.EXPOSURE):  # a fail is known, also without the data of the flashes
            self.unknown.pop(m.EXPOSURE, None)

    def _image_level(self, cam: str) -> None:
        """A cause if no image of the camera has a region above the threshold of the ball
        finder (dark), or if its background is too bright for it (white)."""
        found = [find_balls(image) for image in self.images[cam] if image.size]
        if not found:
            return
        name = _CAMERA_NAMES[cam]
        if all(f.threshold < 255 and f.bright_blobs == 0 for f in found):
            text = (
                f"Nothing is lit in the image of {name}: it has no bright region. Possible "
                "causes: no light reached the view of this camera, its lens is covered, or it "
                "does not look at the region that the strobe lights."
            )
            other = next(c for c in names.CAMERAS if c != cam)
            if self.ball[other]:
                text += (
                    f" Camera {other.upper()} shows the ball of the same shot: the strobe gave "
                    f"light, thus the cause is at {name}."
                )
            self.add(m.EXPOSURE, _FAIL, f"dark_frame:{cam}", text, "images")
        elif all(f.threshold >= 255 for f in found):
            text = f"The image of {name} is too bright: nothing is brighter than the background."
            self.add(m.EXPOSURE, _FAIL, f"white_frame:{cam}", text, "images")

    def ball_found(self) -> None:
        if self.record.labels.bad_capture:
            text = "Bad-capture report: the user marked the record as not usable."
            self.add(m.BALL_FOUND, _FAIL, "label:bad_capture", text, "labels")
        for cam, shows in self.ball.items():
            check = f"ball_seen_{cam}"
            if shows is None:
                why = (
                    "gave no frame"
                    if self.cameras[cam].frames_ok == 0
                    else "has no result of the ball check"
                )
                self.not_known((m.BALL_FOUND,), f"Camera {cam.upper()} {why}.")
                self.check(m.BALL_FOUND, check, _WARNING)
                continue
            self.check(m.BALL_FOUND, check, _WARNING if shows else _FAIL)
            n = self.analysed_images(cam)
            if not shows and n is not None and n < 2:
                text = f"The analysis found {n} ball image(s) in {_CAMERA_NAMES[cam]}; 2 are "
                text += "necessary."
                self.add(m.BALL_FOUND, _FAIL, f"ball_images:{cam}", text, "analysis", n)
        self.passed[m.BALL_FOUND] = "Each camera shows the ball."

    # -------------------------------------------------- the analysis steps

    def quality_flags(self) -> None:
        for name, flag in self.flags.items():
            if name == "few_ball_images" and self.few_positions() and not _numbers_text(flag):
                continue  # only the number of the positions: ``fit`` has it as a fail
            step = FLAG_RULES[name][0] if name in FLAG_RULES else m.FIT
            fail = self.flag_for_ball(name)
            if name == "one_camera" and (
                self.flag_for_ball("no_camera_calibration")
                or any(shows is not True for shows in self.ball.values())
            ):
                fail = False
            if name == "ball_not_found" and self.lost:
                fail = False  # the ball images have no flash number: see ``association``
            if name == "calibration_scale_not_known" and self.flag_for_ball("one_camera"):
                fail = False
            text = _text(flag.get("text")) or f"The quality flag {name} is set."
            severity = _FAIL if fail else _WARNING
            self.add(step, severity, f"flag:{name}", text, "analysis", flag.get("value"))
        # A fail of the ball step is known, also if one of the cameras gave no frame.
        if self.failed(m.BALL_FOUND) and (
            self.record.labels.bad_capture or any(s is not None for s in self.ball.values())
        ):
            self.unknown.pop(m.BALL_FOUND, None)

        if self.analysis is None:
            text = (
                f"No analysis result can be used: {self.notes[0]}."
                if self.notes
                else "No analysis result: the analysis did not examine the record."
            )
            self.not_known(_ANALYSIS_STEPS, text)
        elif self.stopped:
            text = "The analysis stopped with an error before it gave a result."
            self.not_known((m.ASSOCIATION, m.CALIBRATION), text)

    def association(self) -> None:
        a = self.analysis
        if a is None or self.stopped:
            return
        both = set(names.CAMERAS) <= set(a.cameras_used)
        if (
            len(a.cameras_used) == 1
            and "one_camera" not in a.examined
            and a.calibration_id is not None
            and all(shows is True for shows in self.ball.values())
        ):
            cam = a.cameras_used[0]
            text = f"Only {_CAMERA_NAMES.get(cam, cam)} gave ball positions."
            self.add(m.ASSOCIATION, _FAIL, "cameras_used", text, "analysis", cam)
        self.passed[m.ASSOCIATION] = "The ball images have their flash numbers."
        if "ball_not_found" in self.flags:
            text = (
                "The controller record is lost: the ball images have no flash numbers."
                if self.lost
                else "No camera has 2 ball images that move: there is nothing to associate."
            )
            self.not_known((m.ASSOCIATION,), text)
        elif self.failed(m.ASSOCIATION) or both:
            return
        elif any(shows is not True for shows in self.ball.values()):
            text = "The two cameras do not both show the ball."
            self.not_known((m.ASSOCIATION,), text)
        elif not a.cameras_used and "fit_rejected" not in self.flags:
            self.not_known((m.ASSOCIATION,), "The result has no ball positions of a camera.")

    def calibration(self) -> None:
        a = self.analysis
        if a is None or self.stopped:
            return
        # The flag ``no_camera_calibration`` needs ball positions, and an old analysis examined
        # no flag. The identifiers always tell it (shot record format, section 12.3).
        if a.calibration_id is None and "no_camera_calibration" not in self.flags:
            text = "The analysis had no camera calibration."
            self.add(m.CALIBRATION, _FAIL, "calibration_id", text, "analysis")
        if a.session_calibration_id is None and "no_session_calibration" not in self.flags:
            text = "No session calibration applies to the record."
            self.add(m.CALIBRATION, _FAIL, "session_calibration_id", text, "analysis")
        self.passed[m.CALIBRATION] = "The camera and the session calibration apply."

    def _explained(self, key: str, status: str) -> bool:
        """Another step has the reason why this value is not measured."""
        a = self.analysis
        assert a is not None
        if status == "none":
            if self._no_values_without_calibration():
                return True
            return "ball_not_found" in self.flags or not any(self.ball.values())
        if a.calibration_id is None or (key == _VLA and a.session_calibration_id is None):
            return True
        if len(a.cameras_used) == 1:  # the radius method: never above "estimated"
            return True
        return any(
            key in limits and name not in _FLAGS_NONE and self.flag_for_ball(name)
            for name, (_, limits) in FLAG_RULES.items()
        )

    def _no_values_without_calibration(self) -> bool:
        """The analysis gave no ball path because there is no camera calibration: this is a
        fault of the calibration, not of the fit."""
        return _text(_map(self.data.get("ball_path")).get("reason")) == "no_calibration"

    def _open_keys(self) -> list[str]:
        """The values that are not measured and that no flag and no other step explains."""
        a = self.analysis
        if a is None or self.stopped:
            return []
        status = {k: a.shot.get(k, m.ValueFacts()).status for k in (_BS, _VLA)}
        return [k for k, s in status.items() if s != "measured" and not self._explained(k, s)]

    def few_positions(self) -> int | None:
        """The number of the ball positions of the fit, if there are too few and this explains
        a value that is not measured: the flag ``few_ball_images`` has no limit for the status
        then, but few positions give a large uncertainty (vision-design.md, section 10.1)."""
        a, flag = self.analysis, self.flags.get("few_ball_images")
        if a is None or flag is None or a.result == "failed":
            return None
        n = _int(flag.get("value"))
        few = n is not None and 0 < n < POSITIONS_MIN and bool(self._open_keys())
        return n if few else None

    def fit(self) -> None:
        a = self.analysis
        if a is None:
            return
        if self.stopped:
            text = a.error or "The analysis stopped with an error."
            self.add(m.FIT, _FAIL, "analysis_error", text, "analysis")
            return
        if self.failed(m.FIT):
            return
        status = {k: a.shot.get(k, m.ValueFacts()).status for k in (_BS, _VLA)}
        open_keys = self._open_keys()
        if open_keys and a.result == "failed":
            text = a.error or "The analysis gave no value."
            self.add(m.FIT, _FAIL, "result_failed", text, "analysis")
            return
        n = self.few_positions()
        if n is not None:
            text = (
                f"The fit has only {n} ball position(s): fewer than {POSITIONS_MIN} give a large "
                f"uncertainty. Not measured: {', '.join(_VALUE_NAMES[k] for k in open_keys)}."
            )
            self.add(m.FIT, _FAIL, "flag:few_ball_images", text, "analysis", n)
        for key in open_keys:
            facts = a.shot.get(key, m.ValueFacts())
            why = NO_PATH_TEXTS.get(_text(_map(self.data.get("ball_path")).get("reason")), "")
            text = (
                f"The {_VALUE_NAMES[key]} has no value{': ' if why else ''}{why}."
                if facts.status == "none"
                else f"The {_VALUE_NAMES[key]} is only {facts.status}, not measured: its "
                "uncertainty is possibly above the limit."
            )
            self.add(m.FIT, _FAIL, f"value:{key}", text, "analysis", facts.uncertainty)
        if self._no_values_without_calibration():
            self.not_known((m.FIT,), "The fit needs a camera calibration.")
        elif "none" in status.values() and not open_keys:
            self.not_known((m.FIT,), "There are no ball images that the fit can use.")
        elif any(s != "measured" for s in status.values()):
            text = "The fit gave the values. They are only estimated because of another step."
            self.passed[m.FIT] = text
        else:
            self.passed[m.FIT] = "The ball speed and the vertical launch angle are measured."

    def output(self) -> None:
        """The gate of the live output: the record, the values, then the practice swing rule."""
        a, d = self.analysis, self.decision
        if a is None or d is None:
            return
        if a.output_error is not None:
            code = f"output:{(d.refusal or 'refused').replace(' ', '_')}"
            text = f"The output refuses the result: {a.output_error.rstrip('.')}."
            self.add(m.OUTPUT, _FAIL, code, text, "output", d.key)
        ok, reason = is_eligible_record(self.record, allow_manual=True)
        if not ok:
            text = f"The live output does not send the record: {reason}."
            self.add(m.OUTPUT, _FAIL, "output:record", text, "output", reason)
        elif d.sent and (swing := practice_swing_reason(self.record, d)) is not None:
            text = f"The live output does not send the record: {swing}."
            self.add(m.OUTPUT, _FAIL, "output:practice_swing", text, "output", swing)
        self.passed[m.OUTPUT] = "The OpenGolfSim output accepts the result."


# ---------------------------------------------------------------- one record


def _triage_missed(ref: RecordRef, record: MissedRecord) -> m.RecordTriage:
    steps, first, causes = _judge_missed(record).result()
    return m.RecordTriage(
        number=ref.number,
        kind=ref.kind,
        folder=ref.path.name,
        created_utc=record.created_utc,
        false_trigger=record.labels.false_trigger is True,
        bad_capture=record.labels.bad_capture is True,
        attempt=_is_attempt(record),
        club=record.labels.club,
        ball=record.labels.ball,
        radar_status=record.radar.status,
        steps=steps,
        first_failed=first,
        causes=causes,
    )


def _triage_shot(
    session: str, ref: RecordRef, record: ShotRecord, distances: MicDistances
) -> tuple[m.RecordTriage, list[str]]:
    checks, texts, values = _checks(record)
    times = _times(record, values.get("detection_before_impact"), distances)
    analysis, data, decision, notes = _analysis(session, ref, distances)
    cameras = {cam: _camera(cam, record, times, data) for cam in names.CAMERAS}
    steps, first, causes = _ShotJudge(
        record, ref.path, checks, texts, values, cameras, analysis, data, decision, notes
    ).result()
    triage = m.RecordTriage(
        number=ref.number,
        kind=ref.kind,
        folder=ref.path.name,
        created_utc=record.created_utc,
        trigger=record.trigger,
        verdict=record.verdict,
        false_trigger=record.labels.false_trigger is True,
        bad_capture=record.labels.bad_capture is True,
        attempt=_is_attempt(record),
        real_shot=is_real_shot(record.checks or {}),
        club=record.labels.club,
        ball=record.labels.ball,
        controller_record=isinstance(record.controller_record, Mapping),
        radar_status=record.radar.status,
        checks=checks,
        check_texts=texts,
        cameras=cameras,
        times=times,
        analysis=analysis,
        steps=steps,
        first_failed=first,
        causes=causes,
    )
    return triage, notes


def _not_readable(ref: RecordRef, error: str) -> m.RecordTriage:
    text = "The record cannot be read."
    return m.RecordTriage(
        number=ref.number,
        kind=ref.kind,
        folder=ref.path.name,
        readable=False,
        read_error=error,
        # The rule of the counts: each missed-shot record is an attempt. The folder name tells
        # the kind. The trigger of a shot record is not known: it is then not an attempt.
        attempt=ref.kind == names.MISSED,
        steps=tuple(m.StepResult(step, m.NOT_KNOWN, text) for step in m.STEPS),
    )


def triage_record(
    session: str, ref: RecordRef, *, distances: MicDistances | None = None
) -> tuple[m.RecordTriage, tuple[str, ...]]:
    """The triage of one record, and its notes for the user. It never raises for the content of
    the record: a record that cannot be read has ``readable`` false. ``session``: the name of
    the session folder. ``distances``: the distances to the microphone of the session (None: the
    default)."""
    distances = distances or MicDistances()
    try:
        if ref.kind == names.MISSED:
            triage, notes = _triage_missed(ref, read_missed(ref.path)), []
        else:
            triage, notes = _triage_shot(session, ref, read_shot(ref.path), distances)
    except Exception as exc:  # one damaged record must not stop the session
        log.warning("cannot triage the record %s: %s", ref.path.name, type(exc).__name__)
        log.debug("the traceback", exc_info=True)
        error = _error_text(exc)
        return _not_readable(ref, error), (f"{ref.path.name} cannot be read: {error}",)
    lost = [c.text for c in triage.causes if c.code in (RADAR_FILE, DETECTOR_FILE)]
    return triage, tuple(f"{ref.path.name}: {n}" for n in [*notes, *lost])


# ---------------------------------------------------------------- the session


def triage_session(folder: Path, *, mic_distance_m: float | None = None) -> m.SessionTriage:
    """The triage of a session folder (see the module text).

    ``mic_distance_m``: the distance from the ball to the microphone for all the records.
    ``None``: that of the session calibration that applies to each record, as in the analysis
    (``flopshot.dataset.mic_distance``). A record without one gets
    ``core.config.MIC_DISTANCE_M``, the default of the app; its ``detection_lead_us`` is then the
    value of the capture check, which has the distance of the recording.

    ``ValueError`` for a bad distance. ``OSError`` or ``FormatError`` if ``session.json``
    cannot be read. A record that cannot be read does not stop the session.
    """
    if mic_distance_m is not None and not (math.isfinite(mic_distance_m) and mic_distance_m >= 0):
        raise ValueError("mic_distance_m must be a finite number of metres, 0 or more")
    folder = Path(folder).resolve()
    data = read_session(folder)
    distances = MicDistances(data, mic_distance_m)
    records: list[m.RecordTriage] = []
    notes: list[str] = []
    for ref in data.records:
        record, record_notes = triage_record(folder.name, ref, distances=distances)
        records.append(record)
        notes.extend(record_notes)
    if data.partial:
        notes.append(f"{len(data.partial)} record folder(s) are not complete (.partial).")
    if data.bad_event_lines:
        notes.append(f"{data.bad_event_lines} line(s) of events.jsonl are damaged.")
    others = [r.times.mic_distance_source for r in records if r.times.check_other_distance]
    if unknown := others.count(DEFAULT):
        notes.append(
            f"{unknown} record(s) used another distance to the microphone than {MIC_DISTANCE_M:g}"
            " m. Give the distance of the recording to get the correct impact times."
        )
    if better := len(others) - unknown:
        notes.append(
            f"The capture check of {better} record(s) used another distance to the microphone"
            " than the page."
        )
    info = data.info
    return m.SessionTriage(
        folder=folder.name,
        name=info.name,
        session_id=info.session_id,
        start_utc=info.start_utc,
        end_utc=info.end_utc,
        synthetic=info.synthetic is not None,
        mic_distance_m=MIC_DISTANCE_M if mic_distance_m is None else float(mic_distance_m),
        records=tuple(records),
        events=tuple(data.events),
        partial=len(data.partial),
        notes=tuple(notes),
    )


__all__ = [
    "FLAG_RULES",
    "FRAME_FILE",
    "RADAR_FILE",
    "output_rules",
    "triage_record",
    "triage_session",
]
