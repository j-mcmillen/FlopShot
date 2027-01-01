"""The data model of the triage report (issue #420): the contract between the parts.

The parts and their modules:

- ``flopshot.triage.records`` makes a ``SessionTriage`` from a session folder
  (``triage_session``). It decides the state of each step of each record.
- ``flopshot.triage.conditions`` makes the ``Condition`` objects from a ``SessionTriage``
  (``evaluate``) and from a set of them (``evaluate_set``). It reads only this model: it does
  not open a session folder.
- ``flopshot.triage.thumbs`` makes the small images of one record (``record_thumbs``).
- ``flopshot.triage.html`` makes the HTML text from a ``Report`` (``report_html``). It reads
  only this model.

Rules of the model:

- All objects are frozen data classes with plain values: text, numbers, ``None``, tuples and
  mappings of these. No object keeps an image array or an open file.
- A value that is not known is ``None``. A program never puts an invented value in its place.
- No part reads ``truth.json``. No part writes into a session folder.
- A text for the user is simplified technical English.

The functions (the signatures are a part of the contract)::

    records.triage_session(folder: Path, *, mic_distance_m: float | None = None) -> SessionTriage
    conditions.evaluate(session: SessionTriage) -> tuple[Condition, ...]
    conditions.evaluate_set(sessions: Sequence[SessionTriage]) -> tuple[Condition, ...]
    thumbs.record_thumbs(session_folder: Path, record: RecordTriage, *,
                         max_width: int = 320, detect: bool = True) -> tuple[Thumb, ...]
    html.report_html(report: Report, *, title: str | None = None) -> str

``conditions.evaluate`` gives one ``Condition`` for each line of ``CONDITION_IDS``, in that
sequence. ``conditions.evaluate_set`` gives the same lines for a set of sessions (the lines
that count shots use all the sessions; the lines about shots in a row use the best session).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

# ---------------------------------------------------------------- states

#: The state of a step, of a cause and of a condition.
PASS = "pass"
FAIL = "fail"
NOT_KNOWN = "not_known"
STATES = (PASS, FAIL, NOT_KNOWN)

#: The text of each state in the report.
STATE_TEXT: Mapping[str, str] = {PASS: "pass", FAIL: "fail", NOT_KNOWN: "not known"}

# ---------------------------------------------------------------- steps

#: The steps of a record, in the sequence of issue #420. The first failed step of a record is
#: the first step of this sequence with the state ``FAIL``.
TRIGGER = "trigger"
FRAMES = "frames"
EXPOSURE = "exposure"
BALL_FOUND = "ball_found"
ASSOCIATION = "association"
FIT = "fit"
CALIBRATION = "calibration"
OUTPUT = "output"
STEPS = (TRIGGER, FRAMES, EXPOSURE, BALL_FOUND, ASSOCIATION, FIT, CALIBRATION, OUTPUT)

#: The title of each step in the report.
STEP_TITLES: Mapping[str, str] = {
    TRIGGER: "Trigger",
    FRAMES: "Frames",
    EXPOSURE: "Exposure",
    BALL_FOUND: "Ball found",
    ASSOCIATION: "Association",
    FIT: "Fit",
    CALIBRATION: "Calibration",
    OUTPUT: "Output",
}

#: What each step examines (a summary; ``records`` has the full rule of each step).
STEP_MEANING: Mapping[str, str] = {
    TRIGGER: "A trigger of the radar or of the microphone started the record, and it was a shot.",
    FRAMES: "The data of the set arrived: the frames of the two cameras, the flashes, the radar.",
    EXPOSURE: "The flashes were in the exposure. The images of a camera without a usable ball are "
    "not dark (nothing is lit) and not white. A saturated ball is only a warning.",
    BALL_FOUND: "Each camera shows the ball.",
    ASSOCIATION: "The ball images have their flash numbers, in the two cameras.",
    FIT: "The fit of the ball path gave a measured ball speed and a measured launch angle.",
    CALIBRATION: "The camera calibration and the session calibration apply to the record.",
    OUTPUT: "The OpenGolfSim output can send the result.",
}

# ---------------------------------------------------------------- one record


@dataclass(frozen=True, slots=True)
class Cause:
    """One cause of a step state, or one warning.

    ``severity``: ``"fail"`` (the cause makes its step fail) or ``"warning"`` (the cause does
    not make the step fail, for example a quality flag that only decreases a confidence).
    ``code``: a stable name, for the tests and for the counts of the report. A capture check
    has ``check:<name>``, a quality flag has ``flag:<name>``; ``records`` lists the others.
    ``source``: where the cause comes from: ``"record"``, ``"checks"``, ``"labels"``,
    ``"analysis"``, ``"images"`` or ``"output"``.
    """

    step: str
    severity: str
    code: str
    text: str
    source: str
    value: int | float | str | None = None


@dataclass(frozen=True, slots=True)
class StepResult:
    """The state of one step of one record. ``text``: one sentence that tells why."""

    step: str
    state: str
    text: str = ""


@dataclass(frozen=True, slots=True)
class CameraFacts:
    """What is known of one camera of one shot record. ``None``: not known.

    ``frame_files``: the file names of the frames with the status ``"ok"`` (of a stream
    window only the frames with a flash), in the sequence of
    the frames (plain file names in the record folder).
    ``ball_images`` and ``club_images``: ``cameras.<x>`` of the analysis result. The ball at
    rest counts as one ball image (shot record format, section 12.6).
    ``rest_circle``: ``ball_at_rest.cameras.<x>`` of the analysis result, ``(x, y, r)`` pixels.
    """

    camera: str
    status: str | None = None
    frames_expected: int | None = None
    frames_ok: int = 0
    frame_files: tuple[str, ...] = ()
    flash_us: tuple[int, ...] = ()
    ball_images: int | None = None
    club_images: int | None = None
    text: str = ""
    rest_circle: tuple[float, float, float] | None = None


@dataclass(frozen=True, slots=True)
class ValueFacts:
    """One value object of the analysis result (shot record format, section 12.4)."""

    value: float | None = None
    uncertainty: float | None = None
    status: str = "none"
    method: str | None = None


@dataclass(frozen=True, slots=True)
class AnalysisFacts:
    """What the triage uses of the best analysis result file of a record.

    ``shot`` and ``radar``: the value objects by key (sections 12.5 and 12.7).
    ``flags``: the names of the quality flags that apply. ``examined``: the names that the
    analysis examined. ``notes``: the files that did not count, with the reason.
    ``output_error``: why the OpenGolfSim output refuses this result, or ``None`` if it
    accepts it. ``output_known``: false if the rule of the output was not applied.
    """

    file: str
    run: int | None
    origin: str | None
    analysis_version: str | None
    result: str
    error: str | None = None
    cameras_used: tuple[str, ...] = ()
    shot: Mapping[str, ValueFacts] = field(default_factory=dict)
    radar: Mapping[str, ValueFacts] = field(default_factory=dict)
    radar_ball_difference: float | None = None
    radar_club_difference: float | None = None
    launch_us: float | None = None
    impact_us: float | None = None
    mic_difference_us: float | None = None
    duration_ms: float | None = None
    calibration_id: str | None = None
    session_calibration_id: str | None = None
    flags: tuple[str, ...] = ()
    examined: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    output_known: bool = False
    output_error: str | None = None


@dataclass(frozen=True, slots=True)
class Times:
    """The times of one shot record, in controller time (microseconds). ``None``: not known.

    ``radar_us``: the club detection. ``mic_us``: the microphone time as the controller gave
    it. ``mic_impact_us``: ``mic_us`` minus the sound delay. ``detection_lead_us``: the time of
    the impact minus the time of the club detection (the value of the capture check
    ``detection_before_impact``); more than 0 when the club detection is before the impact.
    ``camera_trigger_us`` and ``flash_us``: from the controller record. ``mic_distance_m`` and
    ``mic_distance_source``: the distance from the ball to the microphone for the sound delay, and
    its source (``flopshot.dataset.mic_distance``). ``check_lead_us``: the value of the capture
    check in the record, which has the distance of the recording. ``check_other_distance``: that
    distance is not ``mic_distance_m`` (the value does not agree with ``mic_impact_us``).
    """

    radar_us: int | None = None
    mic_us: int | None = None
    mic_impact_us: float | None = None
    detection_lead_us: float | None = None
    camera_trigger_us: tuple[int, ...] = ()
    flash_us: tuple[int, ...] = ()
    mic_distance_m: float | None = None
    mic_distance_source: str = ""
    check_lead_us: float | None = None
    check_other_distance: bool = False


@dataclass(frozen=True, slots=True)
class RecordTriage:
    """One record of a session: the facts, the state of each step and the causes.

    ``kind``: ``"shot"`` or ``"missed"``. ``folder``: the name of the record folder in
    ``records``. ``readable``: false if the record cannot be read (then ``read_error`` tells
    why and the steps are ``NOT_KNOWN``).
    ``trigger``: ``"radar"``, ``"mic"``, ``"manual"`` or ``None``.
    ``attempt``: the record is an attempt by the rule of ``flopshot.core.counts``.
    ``real_shot``: ``flopshot.core.checks.is_real_shot`` of the checks.
    ``checks``: the capture checks by name: true (pass), false (fail). A check that the record
    does not have is not in the mapping. ``check_texts``: the text of each check.
    ``controller_record``: false if the ``shot`` record of the controller is lost.
    ``analysis``: ``None`` if the record has no analysis result file that can be used.
    ``steps``: one ``StepResult`` for each step of ``STEPS``, in that sequence.
    ``first_failed``: the first step with the state ``FAIL``, or ``None``.
    ``causes``: ranked: the causes of the first failed step first, then the other causes with
    the severity ``"fail"`` in the sequence of the steps, then the warnings.
    """

    number: int
    kind: str
    folder: str
    created_utc: str | None = None
    readable: bool = True
    read_error: str | None = None
    trigger: str | None = None
    verdict: str | None = None
    false_trigger: bool = False
    bad_capture: bool = False
    attempt: bool = False
    real_shot: bool = False
    club: str | None = None
    ball: str | None = None
    controller_record: bool = False
    radar_status: str | None = None
    checks: Mapping[str, bool] = field(default_factory=dict)
    check_texts: Mapping[str, str] = field(default_factory=dict)
    cameras: Mapping[str, CameraFacts] = field(default_factory=dict)
    times: Times = field(default_factory=Times)
    analysis: AnalysisFacts | None = None
    steps: tuple[StepResult, ...] = ()
    first_failed: str | None = None
    causes: tuple[Cause, ...] = ()

    def step(self, name: str) -> StepResult:
        for s in self.steps:
            if s.step == name:
                return s
        return StepResult(name, NOT_KNOWN)

    @property
    def ok(self) -> bool:
        """True if each step has the state ``PASS``."""
        return bool(self.steps) and all(s.state == PASS for s in self.steps)


@dataclass(frozen=True, slots=True)
class SessionTriage:
    """One session. ``records``: by number. ``events``: ``events.jsonl`` as the reader gives it.

    ``synthetic``: the session has the synthetic mark in ``session.json``.
    ``mic_distance_m``: the distance from the ball to the microphone that the caller gave, else
    the default of the app, which the records without a session calibration use (``Times`` has the
    distance of each record).
    ``partial``: the number of ``.partial`` record folders. ``notes``: problems of the read,
    for the user (for example a record that cannot be read).
    """

    folder: str
    name: str
    session_id: str
    start_utc: str | None = None
    end_utc: str | None = None
    synthetic: bool = False
    mic_distance_m: float | None = None
    records: tuple[RecordTriage, ...] = ()
    events: tuple[Mapping[str, Any], ...] = ()
    partial: int = 0
    notes: tuple[str, ...] = ()


# ---------------------------------------------------------------- conditions

#: The "complete when" lines of docs/critical-path.md, stages 3, 4 and 5, in the sequence of
#: the document. ``conditions`` gives the text of each line (a copy of the document) and a
#: test compares the copies with the document.
CONDITION_IDS = (
    "3.1",  # 100 of 100 consecutive shots give images of the ball from the two cameras
    "3.2",  # 95 of these 100 start from the first trigger and give a complete set
    "3.3",  # in each complete set, the club detection occurs before the impact
    "3.4",  # each complete set shows the club 2 times or more before the impact, each camera
    "3.5",  # each complete set shows the ball 2 times or more after the impact, each camera
    "3.6",  # the blur of the ball is less than 2 pixels
    "3.7",  # no trigger without a shot in 30 minutes
    "3.8",  # 200 shots or more are saved for stage 4
    "4.1",  # shot data of the ball and club speed for 95 of 100 recorded shots
    "4.2",  # the times of the club detection, the impact and the images agree
    "4.3",  # club speed: images and side radar agree in 10 percent
    "4.4",  # ball speed: images and side radar agree in 10 percent
    "4.5",  # launch angles: no second source (scale check, flight in the simulator)
    "4.6",  # shot data for a live shot in less than 2 seconds
    "5.1",  # a real shot shows in OpenGolfSim with no manual step
    "5.2",  # 50 consecutive shots show in OpenGolfSim with no failure of the software
)


@dataclass(frozen=True, slots=True)
class Condition:
    """One "complete when" line, examined for one session or for a set of sessions.

    ``id``: one of ``CONDITION_IDS``. ``stage``: 3, 4 or 5. ``line``: the text of the line in
    the document. ``state``: ``PASS``, ``FAIL`` or ``NOT_KNOWN``.
    ``value``: the measured value as a short text (for example ``"37 of 100"``), or ``""``.
    ``text``: why the state is what it is; for ``NOT_KNOWN``, which data is missing.
    ``records``: the numbers of the records that make the condition fail (not all of them
    when there are many: ``conditions`` gives the limit). Empty for a set of sessions.
    """

    id: str
    stage: int
    line: str
    state: str
    value: str = ""
    text: str = ""
    records: tuple[int, ...] = ()


# ---------------------------------------------------------------- small images


@dataclass(frozen=True, slots=True)
class Circle:
    """One circle in a small image, in the pixels of the full image.

    ``kind``: ``"ball"`` (a ball image that the detector found), ``"rest"`` (the ball at rest
    of the analysis result) or ``"club"`` (``r`` is then half of the larger side of the box).
    """

    x: float
    y: float
    r: float
    kind: str = "ball"


@dataclass(frozen=True, slots=True)
class Thumb:
    """One small image of one frame, with the circles drawn in it.

    ``data_uri``: the small image as a ``data:`` URI (JPEG), so that the report is one file.
    ``width`` and ``height``: of the small image. ``scale``: small image pixels for each pixel
    of the full image. ``circles``: what was drawn. ``text``: a note, for example why the
    image has no circles. ``mean_level`` and ``saturated_fraction``: of the full image
    (grey level 0 to 255; the fraction of the pixels at 255), or ``None``.
    """

    camera: str
    frame: int
    file: str
    data_uri: str
    width: int
    height: int
    scale: float
    circles: tuple[Circle, ...] = ()
    text: str = ""
    mean_level: float | None = None
    saturated_fraction: float | None = None


# ---------------------------------------------------------------- the report


@dataclass(frozen=True, slots=True)
class SessionReport:
    """One session in the report. ``thumbs``: by record number (a record can have none)."""

    session: SessionTriage
    conditions: tuple[Condition, ...] = ()
    thumbs: Mapping[int, tuple[Thumb, ...]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Report:
    """The full report. ``set_conditions``: for the set, empty with one session.

    ``created_utc``: when the command made the report. ``command``: the command line, for the
    reader of the report (no path of a user folder: folder names only).
    """

    sessions: tuple[SessionReport, ...]
    set_conditions: tuple[Condition, ...] = ()
    created_utc: str = ""
    command: str = ""
