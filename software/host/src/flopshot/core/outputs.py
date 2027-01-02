"""The events that the core gives to the user interface (and to the headless runner).

The core calls its listeners in the core thread, and it puts each event on ``Core.events``.
A listener must return quickly. Each event has ``t_ns``, the app time of the event.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from flopshot.cameras.interface import CameraId
from flopshot.output.integration import OpenGolfSimShotOutcome
from flopshot.output.sendstate import LinkState, RecordSend
from flopshot.storage.model import Labels, MissedRecord, ShotRecord
from flopshot.storage.reference import Reference, ReferenceSettings
from flopshot.teewatch.types import TeeStatus, TeeWatchConfig

Level = Literal["info", "warning", "error"]


@dataclass(frozen=True, slots=True)
class LinkStatus:
    """The link to the controller. ``hello``: the ``hello`` record of a ready link.
    ``port``: the name of the port of the link (``COM5``, ``tcp:127.0.0.1:7878``) after it
    opened one time; it stays while the link is lost. ``released``: the port is released for
    the firmware update (``ReleaseController``). ``no_answer``: the port was open, but the
    controller gave no answer. The link client closes the port and opens it again; until the
    controller answers, the core sends no other status, and ``connected`` stays False.
    ``asked``: the app closed the port because the user asked for a new connection.
    ``failed``: the parts of the controller that did not start (``Hello.failed``, issue #429),
    only with a ready link; empty also when the health is not known (protocol 6 or less)."""

    t_ns: int
    connected: bool
    ready: bool
    text: str
    hello: dict[str, Any] | None = None
    port: str | None = None
    released: bool = False
    no_answer: bool = False
    asked: bool = False
    failed: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ControllerReleased:
    """The answer to ``ReleaseController`` (design 10.2, issue #195).

    ``released`` True and ``ok`` True: the link client closed the port and does not open it;
    esptool can use it now. ``released`` False and ``ok`` True: the core takes the port back
    (or never released it) and connects again. ``ok`` False: the core refused the command;
    ``text`` tells why, and the port stays as it was."""

    t_ns: int
    released: bool
    ok: bool
    port: str | None
    text: str


@dataclass(frozen=True, slots=True)
class ControllerRestarted:
    """Design 7.2: the controller restarted. The strobe is not armed; the user must push
    Ready again."""

    t_ns: int
    boot: int  # the start-up number in the session, from 1
    boot_id: int
    text: str


#: The values of ``ArmState.state``.
ArmStateName = Literal["idle", "armed", "bench", "stopped", "fault"]


@dataclass(frozen=True, slots=True)
class ArmState:
    """The arm state from the arm manager (design 9). The controller records and acks decide
    it; the app never guesses an arm that the controller did not report.

    ``armed``: the controller reported an arm (normal or bench) and no disarm since. It stays
    True when the link is lost: the firmware disarms by itself at ``arm_end_ns``.
    ``state``: "idle" (not armed), "armed" (normal arm), "bench" (bench arm), "stopped" (the
    app sent ``stop``; the controller did not confirm it yet), "fault" (a fault window that the
    user did not close: no arm until ``AcknowledgeFault``).
    ``arm_end_ns``: app clock time when the arm time ends (the UI counts down by itself).
    ``auto_end_ns``: app clock time when the automatic extensions stop (last user extension +
    ``auto_limit_s``), for an arm that the app started; else None. Also None for an arm that a
    calibration step started: nothing extends it automatically, it ends at ``arm_end_ns``.
    ``can_arm``: the Ready key would arm (in IDLE) or extend (while armed). ``reason``: why
    not, in words (empty when ``can_arm``).
    ``arm_time_s``: the arm time setting of the app (``SetArmTime``, 10 s to 600 s), for the
    settings window. None only from code that does not know it.
    ``unconfirmed``: the app assumes this state; the controller did not confirm it. True after
    an arm command without an answer (the arm is "possibly done") and while a ``stop`` is not
    confirmed. ``armed`` stays True then: the UI never shows "not armed" for it. Also True at
    the session start until the controller confirms its arm state (the ``stop`` of the session
    start): then ``armed`` can be False (no arm reported) with the state "stopped". The arm
    state is not known: the UI shows "maybe armed".
    ``step``: ``ArmForCalibration`` or ``ArmAndStartBoardCapture`` started this arm, for this
    calibration step (issue #614), and a record of the controller showed the closed ball gate: a
    trigger starts no shot. None: each other arm, no arm, and before that record.
    """

    t_ns: int
    armed: bool
    text: str
    state: str = "idle"
    arm_end_ns: int | None = None
    auto_end_ns: int | None = None
    can_arm: bool = False
    reason: str = ""
    arm_time_s: int | None = None
    unconfirmed: bool = False
    step: LightUser | None = None


@dataclass(frozen=True, slots=True)
class FaultRaised:
    """Show the red fault window over the main window (design 9). Once for each fault.

    ``power_off``: the firmware text tells the user to disconnect the power supply (or that a
    failure possibly keeps the emitters on): show that instruction first.
    """

    t_ns: int
    text: str
    power_off: bool


@dataclass(frozen=True, slots=True)
class FaultCleared:
    """After ``AcknowledgeFault``: the fault window can close; the arm is possible again."""

    t_ns: int


#: The cause of a ``TeeWatchProblem``: "flash_not_seen" (no strobe light in the watch frames),
#: "no_frames" (the controller makes watch frames, but a camera gives none), "too_slow" (the
#: detector is too slow to look at the watch frames), "start_lost" (the controller makes watch
#: frames, but the app did not get their start record: it cannot use them, issue #594).
TeeProblemKind = Literal["flash_not_seen", "no_frames", "too_slow", "start_lost"]


@dataclass(frozen=True, slots=True)
class TeeWatchProblem:
    """The health check of the tee watcher failed, and the app sent ``stop`` (issue #560). Once
    for each problem of a watch run. It is not a fault of the strobe: no fault window and no
    ``AcknowledgeFault``. The next ``Ready`` of the user arms again.

    ``ArmState`` tells if the controller confirmed the stop ("stopped", then "idle").
    ``TeeEvent.flash_ok`` is False and its ``reason`` tells the problem until that ``Ready``
    has an effect (see ``TeeEvent``). A bench arm also arms, but it does not end them.
    ``text``: the cause and what to do, for the user (also an error ``Message``).
    ``camera``: the camera that gives no frames ("no_frames"), else None: no one camera.
    "start_lost" comes once for each time that the state goes on after a ``Ready``.
    """

    t_ns: int
    kind: TeeProblemKind
    text: str
    camera: CameraId | None = None


@dataclass(frozen=True, slots=True)
class AppSetting:
    """A controller setting that the app sets for the session: its value, and why."""

    value: object
    reason: str


@dataclass(frozen=True, slots=True)
class ControllerSettings:
    """The answer of ``get`` (controller link 7.3): the settings and their ranges.

    ``ranges``: for each setting ``{"min": a, "max": b}`` (numbers) or ``{"values": [...]}``
    (the permitted values), from the ``[minimum, maximum]`` or the list of the firmware.
    ``text``: the firmware answer of the last ``set`` (empty after ``ReadSettings``).
    ``request``: the number of the ``ReadSettings`` that this event answers (0: none).
    ``app_settings``: the settings that the app sets for the session: the user
    cannot change them (``camera_sync`` with cameras in stream mode).
    """

    t_ns: int
    values: dict[str, object]
    ranges: dict[str, dict]
    text: str
    request: int = 0
    app_settings: dict[str, AppSetting] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ImpactOffsetStatus:
    """The learning of the distance from the radar to the impact (``impact_offset_mm``, issue #546,
    core/offset_learning.py). It comes when a field other than ``t_ns`` changes.

    ``enabled``: the switch (``SetOffsetLearning``). ``in_use``: the controller uses the distance
    (firmware 0.14.0 or later, ``club_auto`` 2, detector v1); if not, ``text`` tells why.
    ``present_mm``: the value in the controller, or None. ``learned_mm``: the learned value, or None
    with too few shots. ``shots``: the number of the good shots of this setup. ``start_mm``: the
    value before the learning. ``waiting_mm``: a value that the app sends between two shots
    (protocol 10: when the strobe is not armed, before the next arm). ``text``: one line for the
    user."""

    t_ns: int
    enabled: bool
    in_use: bool
    present_mm: int | None
    learned_mm: int | None
    shots: int
    start_mm: int | None
    waiting_mm: int | None
    text: str


#: "set": the controller has the value. "refused": the controller did not take it. "not_sent":
#: the app did not send it. "not_known": the app does not know which value the controller has (no
#: answer to ``set`` and to the last ``get``: the controller possibly took the value; or the
#: controller restarted during the job).
SettingState = Literal["set", "refused", "not_sent", "not_known"]


@dataclass(frozen=True, slots=True)
class SettingOutcome:
    """The result of one value of ``ApplySettings``. ``text``: the reason if not "set"."""

    name: str
    value: int | float | str
    state: SettingState
    text: str = ""


@dataclass(frozen=True, slots=True)
class SettingsApplied:
    """The answer to ``ApplySettings``. ``ok``: the controller has each value that was
    requested. ``text``: why the core stopped or sent nothing (else empty). A
    ``ControllerSettings`` with the values of the last ``get`` comes before it.

    ``values_known`` False: the last ``get`` had no answer, or the controller restarted during
    the job. The values of an earlier ``ControllerSettings`` are possibly wrong: send
    ``ReadSettings``. After a restart, a ``ControllerSettings`` also comes when the core sent
    the session values again."""

    t_ns: int
    ok: bool
    text: str
    outcomes: tuple[SettingOutcome, ...] = ()
    values_known: bool = True


@dataclass(frozen=True, slots=True)
class SessionContinued:
    """The app continues a session that had no end (issue #428). It comes at the start, before
    ``CurrentValues`` and the first ``SessionCountsEvent``. ``records``: the newest records of
    the earlier part, the oldest first, without images and radar data (at most
    ``CONTINUED_RECORDS``). ``count``: the number of all its records."""

    t_ns: int
    folder: str
    count: int
    records: tuple[Any, ...]
    text: str


#: The records in ``SessionContinued`` (the history strip of the main window shows 10).
CONTINUED_RECORDS = 10


@dataclass(frozen=True, slots=True)
class SessionCountsEvent:
    """The session row of design 10.1 (critical path stage 3), at the session start (all
    zero for a new session), after each record and after each report change.

    An attempt: a shot record with the trigger "radar" or "mic" and no false-trigger report,
    or a missed-shot record. Manual-trigger and false-trigger records are not attempts.
    ``ball_images_in_a_row``: attempts back from the newest that are real shots
    (``checks.is_real_shot``); a missed record, a shot that is not real or a bad-capture
    report ends the row (target 100). ``first_trigger_complete``: of the last
    ``attempts_in_window`` attempts (at most 100), those with the trigger "radar" and the
    verdict "pass" (target 95 of 100). ``false_trigger_count``: records with the
    false-trigger report. ``attempts``, ``missed``: all attempts and the missed records of the
    session (for a session that the app continues, also those before the continue).
    """

    t_ns: int
    ball_images_in_a_row: int
    first_trigger_complete: int
    attempts_in_window: int
    false_trigger_count: int
    attempts: int
    missed: int


@dataclass(frozen=True, slots=True)
class CameraStatus:
    t_ns: int
    camera: str
    connected: bool
    mode: str | None
    text: str


@dataclass(frozen=True, slots=True)
class CameraRotationChanged:
    """The answer to ``SetCameraRotation``, one for each command (issue #556).

    ``ok`` True: the camera turns its frames by ``rotation`` degrees from now on, or from its next
    connection on. The frames of before are gone. Also when the camera had this rotation before.
    ``ok`` False: nothing changed, and ``reason`` tells why, in words for the user (empty with
    ``ok`` True). ``rotation``: the value of the command (-1 for a value that is not a number).
    """

    t_ns: int
    camera: str
    rotation: int
    ok: bool
    reason: str


@dataclass(frozen=True, slots=True)
class ShotStarted:
    """The first line of a shot arrived; the record has its number (format 4.1)."""

    t_ns: int
    number: int
    shot_id: int | None


@dataclass(frozen=True, slots=True)
class RecordCompleted:
    """The core completed a record and gave it to the record consumers.

    ``verdict``: "pass"/"fail" for a shot, None for a missed record. ``failed``: the names of
    the checks that failed. ``status``: the ``status`` of a missed record.
    """

    t_ns: int
    number: int
    kind: str
    verdict: str | None
    failed: tuple[str, ...]
    checks: dict[str, Any] | None
    status: str | None
    record: ShotRecord | MissedRecord = field(repr=False)


@dataclass(frozen=True, slots=True)
class RecordWritten:
    t_ns: int
    number: int | None
    kind: str
    ok: bool
    text: str


@dataclass(frozen=True, slots=True)
class AnalysisWritten:
    """The live analysis of a shot record is done (issue #90; ``flopshot.core.analysis``).

    ``ok``: ``analysis.json`` (or ``analysis_<run>.json``) is on the disk. ``result``:
    ``"ok"``, ``"partial"`` or ``"failed"`` (None when no file was written). ``file``: the name
    of the file. ``shot``: the ``shot`` object of the file (each key: ``value``, ``status``,
    ``method``). ``calibration_id``: None for the nominal calibration. ``duration_ms``: the
    time of the calculation. ``text``: one line for the user. ``cameras_used``: the
    ``cameras_used`` of the file (one name: a result from one camera), None when no file was
    written or when the file does not give it. ``flags``: the names of the quality flags that
    apply. ``path_reason``: ``ball_path.reason`` of the file, why there are no ball values (issue
    #627), or None. ``club``: the ``club`` object of the file (issue #689), or None.
    """

    t_ns: int
    number: int
    ok: bool
    result: str | None
    file: str | None
    shot: dict[str, Any]
    calibration_id: str | None
    duration_ms: int | None
    text: str
    cameras_used: tuple[str, ...] | None = None
    flags: tuple[str, ...] = ()
    path_reason: str | None = None
    club: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class LiveCalibrationStatus:
    """The calibration of the live analysis (issue #411; ``flopshot.core.analysis``).

    The core gives it at the start of a session with a live analysis, after each change of
    the calibration state of the session (a camera calibration, a session calibration), and
    after the live result of each shot record, when a field differs from the last event.

    ``mode``: ``"synthetic"``, ``"full"`` (a camera calibration and a session calibration
    apply), ``"no_session"`` (a camera calibration, but no session calibration: no horizontal
    launch angle), ``"nominal"`` (no camera calibration: no ball speed and no launch
    angles) or ``"unknown"`` (the analysis thread did not answer yet).
    ``reason_code``, ``text``: as ``LiveCalibration``. With ``"full"`` they are empty, or
    ``"session_calibration_old_camera"``: the session calibration was made with another camera
    calibration than the active one, and the user must do it again. ``number``: the shot record
    that the state comes from; None: the state that the next shot record gets.

    The user interface shows a warning that stays while ``mode`` is ``"nominal"`` or
    ``"no_session"``, or ``"full"`` with a ``reason_code``, and the OpenGolfSim output is on
    (``OpenGolfSimStatus.enabled``).
    """

    t_ns: int
    mode: str
    reason_code: str = ""
    text: str = ""
    number: int | None = None
    calibration_id: str | None = None
    session_calibration_id: str | None = None


@dataclass(frozen=True, slots=True)
class DumpProgress:
    """Missed shot: "receiving data" (design 8.1, step 2)."""

    t_ns: int
    number: int
    radar_received: int
    radar_expected: int | None
    det_received: int
    det_expected: int | None
    text: str


@dataclass(frozen=True, slots=True)
class LabelsChanged:
    """The labels of a record changed. ``queued``: the record is still being written; the
    change goes to the disk when the writer has finished."""

    t_ns: int
    number: int
    labels: Labels
    queued: bool
    text: str


@dataclass(frozen=True, slots=True)
class LabelEditResult:
    """The answer to one ``EditRecordLabels`` of the shot browser (``request``: its number).

    ``ok``: the core accepted the change (``LabelsChanged`` came before this answer) or the
    labels had the change already. False: the core refused it (``text`` tells why)."""

    t_ns: int
    number: int
    request: int
    ok: bool
    text: str


@dataclass(frozen=True, slots=True)
class LabelsNotWritten:
    """The storage writer could not write labels.json of a record (the labels that
    ``LabelsChanged`` gave are not on the disk). ``forgotten``: the core does not keep the
    labels of the record any more (a record outside the label book): the shot browser reads
    them from the disk again."""

    t_ns: int
    number: int
    forgotten: bool
    text: str


@dataclass(frozen=True, slots=True)
class CurrentValues:
    t_ns: int
    club: str | None
    ball: str | None
    player: str | None


@dataclass(frozen=True, slots=True)
class DiskStatusEvent:
    t_ns: int
    free_gb: float
    level: str  # "ok", "low", "critical"
    can_arm: bool
    text: str


@dataclass(frozen=True, slots=True)
class Message:
    """A warning, an error or information for the user, in words."""

    t_ns: int
    level: Level
    source: str
    text: str


@dataclass(frozen=True, slots=True)
class SessionEnded:
    t_ns: int
    folder: str
    counts: dict[str, int]


TeeGate = Literal["closed", "open"]


@dataclass(frozen=True, slots=True)
class TeeEvent:
    """Tee watcher state for the main window (issues #53 and #54). The core sends it when a
    value changes, at most 10 times a second.

    ``enabled``: the tee watcher is on for the session and the controller has protocol 3.
    ``reason``: why it is off or cannot operate, in words (empty if it operates).
    ``status``: the last detector status, or None (off, or no frames yet).
    ``gate``: the ball gate of the controller (None: no gate, for example bench arm, gate off).
    ``watch``: the controller makes watch frames now (trigger mode).
    ``lit``: the watch frames have watch flashes.
    ``flash_ok``: False after a problem of the health check (``TeeWatchProblem``; ``reason``
    tells it), None when not judged. The False ends when the core has the result of the tee
    watcher settings of the next ``Ready`` (also when the controller then refuses the arm), or
    when the controller confirms the extension of that ``Ready``. A bench arm does not end it.
    """

    t_ns: int
    enabled: bool
    reason: str
    status: TeeStatus | None
    gate: TeeGate | None
    watch: bool
    lit: bool
    flash_ok: bool | None
    #: The tee watcher settings that the core uses for the session (also after a session was
    #: opened again), so the windows show them as sent (review finding m5). None: not known.
    config: TeeWatchConfig | None = None
    #: The on/off setting of the session (``enabled`` above also needs protocol 3).
    config_enabled: bool = False
    #: False when ``gate`` is possibly not the state of the controller: ``ball present`` got no
    #: answer, or the link was lost in this arm and no new gate value came from the controller.
    #: Only the device status for OpenGolfSim uses it (issue #425).
    gate_known: bool = True
    #: True when the settings (``config``) are the kept settings of an earlier session, applied
    #: at the start, and no ``SetTeeWatch`` of this session replaced them (issue #555). Nobody
    #: examined the zones in this session.
    kept: bool = False
    #: The settings as the user saved them, or the kept settings: ``config`` and the zones that
    #: the core does not use now (issue #555). The camera of a kept zone did not connect in this
    #: session, or the rotation or the image size does not agree, or the zone waits for the end of
    #: the arm. An edit starts from these settings, thus it does not lose a zone.
    saved_config: TeeWatchConfig | None = None
    #: How many ball flashes have the last ball at rest in the pictures, and a better place
    #: (issue #683, ``core/ball_pictures.py``). Empty: not known, for example without a session
    #: calibration.
    ball_pictures: str = ""


#: Who can ask for the setup light, and its state (``WatchLightEvent``).
LightUser = Literal["preview", "calibration", "session_calibration"]
LightState = Literal["off", "waiting", "on"]


@dataclass(frozen=True, slots=True)
class WatchLightEvent:
    """The watch flashes as light for the setup (issue #557): the answer to each
    ``SetWatchLight``, ``ArmForCalibration`` and ``ArmAndStartBoardCapture``, and each change.

    ``state``: "off" (no request), "waiting" (a request, but no light yet: ``text`` tells what is
    missing) or "on". ``users``: who asks for the light. ``text``: the state or the reason of the
    end, for the user. ``refused``: the core refused the request of this user, ``text`` is the
    reason, and the state did not change. ``possibly_on``: the light ended, but its arm did not end
    (the ``stop`` is not confirmed, the link is lost, or the arm of the tee watcher goes on): the
    strobe possibly still flashes, also with the state "off". One more event tells the end of it."""

    t_ns: int
    state: LightState
    users: tuple[LightUser, ...]
    text: str
    refused: LightUser | None = None
    possibly_on: bool = False


#: The source of a trigger (``TriggerBlocked.source``).
TriggerSource = Literal["radar", "mic", "manual"]

#: Why the ball gate was closed when it blocked a trigger (``TriggerBlocked.reason``):
#:
#: - ``calibration``: a session calibration or a camera calibration holds the gate closed. The
#:   triggers can come from its flashes or from a person at the unit.
#: - ``after_shot``: the check after the last shot was not complete.
#: - ``watch_fault``: the health check of the tee watcher failed (``TeeEvent.flash_ok`` False).
#: - ``gate_not_known``: the app did not know the gate (no answer, or the link was lost).
#: - ``not_watched``: the tee watcher did not operate for this arm, or its detector was off.
#: - ``no_status``: the tee watcher had no result of the running watch frames yet (they just
#:   started, or the result of the arm command is not here yet).
#: - ``no_frames``: the last result was old (the detector state "stale"): the frames stopped.
#: - ``dark``, ``no_ball``, ``outside``, ``several``: the states of the detector (``TeeState``).
#: - ``moving``: the ball moved, or it was not still for ``still_s`` yet.
#: - ``just_placed``: the ball was in the zone and still, but the gate was not open yet.
BlockReason = Literal[
    "calibration",
    "after_shot",
    "watch_fault",
    "gate_not_known",
    "not_watched",
    "no_status",
    "no_frames",
    "dark",
    "no_ball",
    "outside",
    "several",
    "moving",
    "just_placed",
]


@dataclass(frozen=True, slots=True)
class TriggerBlocked:
    """The controller blocked one or more triggers because the ball gate was closed (issue
    #559; ``core/blocked.py`` tells the rules). It is not certain that there was a hit: the
    radar also counts a practice swing or a person who moves, and the microphone other sounds.

    ``since_ns``, ``t_ns``: the triggers came between these two app times (normally 1 s). The
    controller does not tell the exact time without a dump. On a slow link (for example during a
    dump), the triggers can be some seconds before ``since_ns``.
    ``count``: the number of the triggers. The radar detector counts at most 4 each second.
    ``source``: "manual": the manual trigger of the app, not a hit. "radar" or "mic": only if the
    settings of the controller had the other detector off. None: radar or microphone; the
    controller does not tell it.
    ``reason``: why the gate was closed in that time. ``text``: the same in words.
    ``status``: the newest detector status of the state that ``reason`` tells, or None if there
    was no result yet.
    ``arm_state``: ``ArmState.state`` of that time (normally "armed").
    ``reasons``: all the reasons of that time, the oldest first (the state can change).
    """

    t_ns: int
    since_ns: int
    count: int
    source: TriggerSource | None
    reason: BlockReason
    text: str
    status: TeeStatus | None
    arm_state: str
    reasons: tuple[BlockReason, ...]


@dataclass(frozen=True, slots=True)
class OpenGolfSimStatus:
    """OpenGolfSim output state for the UI and headless runner (issues #59 and #61)."""

    t_ns: int
    enabled: bool
    connected: bool
    host: str
    port: int
    state: str
    text: str
    last_error: str | None = None
    last_sent_record: int | None = None
    last_result: dict[str, Any] | None = None
    #: The notes of the last sent shot: what the rule of the values replaced, for example
    #: "direction not measured: sent as 0" (docs/opengolfsim-output.md, section 4).
    notes: tuple[str, ...] = ()
    #: The text of the last shot record that was not sent, with the reason.
    last_refusal: str | None = None
    #: The last shot that the output sent (``OpenGolfSimShotOutcome``): the values that went,
    #: the record number (None: the test shot) and the notes of that shot.
    last_sent_shot: OpenGolfSimShotOutcome | None = None
    #: The outcome of the last test shot (sent or not): the result of "Send test shot".
    last_test_shot: OpenGolfSimShotOutcome | None = None
    #: Issue #425: the same fields as ``OpenGolfSimSnapshot`` (``flopshot.output.sendstate``).
    #: ``link``: the connection state for the badge. ``sends``: the send state of the newest
    #: shot records, the oldest first. ``device_status``, ``device_reason``: the device status
    #: for OpenGolfSim. ``played_held``: the records of a played session are held back.
    link: LinkState = LinkState.OFF
    sends: tuple[RecordSend, ...] = ()
    device_status: str | None = None
    device_reason: str = ""
    played_held: bool = False
    #: The last shot record of the session, also a record with no send state: the record of
    #: "Send the last shot again". None: no such record yet. ``last_record_refusal``: why it
    #: cannot be sent now ("false trigger", "bad capture", "manual trigger", "incomplete
    #: controller record", "its write or its analysis did not end yet", "it was not
    #: written"), or empty.
    last_record: int | None = None
    last_record_refusal: str = ""
    #: The record that ``last_result`` belongs to. None: OpenGolfSim did not prove it
    #: (docs/opengolfsim-output.md, section 2.1). ``RecordSend.carry_m`` in ``sends`` keeps the
    #: carry of each record.
    last_result_record: int | None = None


@dataclass(frozen=True, slots=True)
class CalibrationStatusEvent:
    """Camera calibration, session calibration, gate lock, and movement status (V3-T5..T10)."""

    t_ns: int
    camera_calibration_id: str | None
    session_cal_active: bool
    session_calibration_id: str | None
    status: str | None
    distance_m: float | None = None
    aim_sigma_deg: float | None = None
    level_sigma_deg: float | None = None
    level_reference: str | None = None
    scale_error_ratio: float | None = None
    reasons: tuple[str, ...] = ()
    movement: str = "not_run"
    text: str = ""
    #: The optics state of the active camera calibration (``"final"`` or ``"provisional"``),
    #: or None without a camera calibration (review I4 of pull request #201).
    camera_optics: str | None = None
    #: Why the active camera calibration is not used: it cannot be read, or it does not apply
    #: to the rotation of the cameras (review I1, I2). Empty: no problem.
    camera_problem: str = ""
    #: The camera calibration is not used yet: only one camera connected, and it is on the USB
    #: port that the other camera had at the calibration (issue #422).
    camera_waiting: bool = False
    #: The aim and the level of the session calibration (review F12 of #202): the angle in
    #: degrees of the aim (column 1 of ``R_unit_fixture``) from the X axis of camera A, and of
    #: the level (column 3) from the up direction of camera A (-Y). None without a result.
    aim_deg: float | None = None
    level_deg: float | None = None
    #: A session calibration with calibration frames is in work: from the accepted request
    #: until its frames ended (with a solve job or without). The window disables the button
    #: "Run session calibration" in this time.
    frames_running: bool = False


#: ``BoardCaptureEvent.start``.
BoardStart = Literal["waiting", "refused"]
#: The phases of the pictures of the calibration board (core/board_capture.py).
BoardPhase = Literal[
    "off", "start", "still", "picture", "move", "wait", "paused", "calculating", "done", "failed"
]


@dataclass(frozen=True, slots=True, eq=False)
class BoardCaptureEvent:
    """The camera calibration with the strobe (issue #528): at each change of the phase and after
    each pose."""

    t_ns: int
    phase: BoardPhase
    text: str
    #: The planned end of the phase (app clock), or None.
    phase_end_ns: int | None = None
    #: The poses (two bursts each), the good pictures, and those of them with the board in the two
    #: cameras.
    poses: int = 0
    pictures: int = 0
    pairs: int = 0
    pairs_wanted: int = 0
    #: The good pictures with a movement that is not known in one camera (only one burst).
    unchecked: int = 0
    #: What the pictures still need, the most important first (``Guidance.missing``).
    missing: tuple[str, ...] = ()
    #: The last pose: True if its pictures are kept, None before the first one; and for each
    #: camera a ``CameraPose`` (calibration/flash_pictures.py) with the picture for the display.
    pose_good: bool | None = None
    pose_text: str = ""
    cameras: Mapping[str, Any] = field(default_factory=dict)
    #: ``StartBoardCapture`` with ``resume`` is possible.
    can_continue: bool = False
    #: The folder of the pictures.
    folder: str | None = None
    #: The result: its identifier, its status ("ok", "warning" or "refused") and the
    #: ``CalibrationResult``.
    calibration_id: str | None = None
    status: str | None = None
    result: Any = None
    #: Of a start that is not in progress (issue #638; ``phase`` does not change). "waiting":
    #: ``ArmAndStartBoardCapture`` arms, and the pictures start when the light is on. "refused":
    #: this start did not go, or it was cancelled before the light; ``text`` tells why. Only the one
    #: event of the refusal has it. None: all other events, also the one of the phase "start".
    #: A second command gets no "refused": in the wait, during the pictures and in the calculation
    #: it changes nothing. The answer is a warning and one event with the state of now (``start``
    #: "waiting" in the wait, else None).
    start: BoardStart | None = None
    #: For each camera a ``CameraState`` (calibration/guidance.py) of the good pictures: the cells
    #: of the image, the tilts and the distances that are done (issue #558). Empty without a
    #: capture.
    coverage: Mapping[str, Any] = field(default_factory=dict)
    #: ``StartBoardCapture.trigger`` of these pictures, and the time of a pose (s).
    trigger: Literal["time", "still"] = "time"
    pose_s: float | None = None
    #: Where the board must be for the next picture, a ``BoardTarget``
    #: (calibration/board_target.py). None in the mode "time", when the cycle does not run, while
    #: the app takes or examines a pose, and when nothing is missing.
    target: Any = None
    #: What started the last pose: "clock", "target" (the board was in the target and still), or
    #: "still" (it was still for a longer time at another place that helps). None before it.
    pose_by: Literal["clock", "target", "still"] | None = None
    #: One camera has much less light than the other one (issue #680): the text for the user, or "".
    #: It does not stop the pictures.
    light_warning: str = ""


#: ``BoardLiveEvent.waits``.
BoardWaits = Literal["board", "target", "still", "same", "time", "limit", "now"]


@dataclass(frozen=True, slots=True, eq=False)
class BoardLiveEvent:
    """The live view of the calibration board during the cycle of the pictures (issue #558), at most
    5 times each second. ``cameras``: a ``BoardSight`` (calibration/board_live.py) for each camera
    with a newer lit picture. No examination of a picture starts during the two bursts of a pose and
    while the app examines them, but the result of one that started before can come then.

    One more event tells one time that a camera gives no lit pictures any more (``no_picture``). It
    has no picture, and it can come at any time of the cycle, also during the bursts. No event comes
    after the end or a pause of the cycle."""

    t_ns: int
    cameras: Mapping[str, Any] = field(default_factory=dict)
    #: The mode "still" (issue #558), else None and empty. ``target``: the number of the
    #: ``BoardTarget`` that ``in_target`` and ``change`` of the cameras are for. ``waits``: the
    #: first thing that the automatic picture waits for: "board" (a camera does not see it, or it is
    #: too bright), "target", "still", "same" (the board is where an earlier picture was), "time"
    #: (too soon after the last pose), "limit" (of the flash sequences), or "now": it comes now.
    #: ``text``: the same as one instruction for the user.
    target: int | None = None
    waits: BoardWaits | None = None
    text: str = ""


@dataclass(frozen=True, slots=True, eq=False)
class FocusEvent:
    """The focus step of the camera calibration (issue #528). ``cameras``: a ``FocusReading``
    (calibration/lens_focus.py) for each camera with a new value. ``text``: why there is none."""

    t_ns: int
    active: bool
    cameras: Mapping[str, Any] = field(default_factory=dict)
    text: str = ""


# ---------------------------------------------------------------- capture mode and the
# reference data (design section 10.3, issue #140; core/referencing.py)


@dataclass(frozen=True, slots=True)
class ModeChanged:
    """The mode of the session (``"capture"`` or ``"opengolfsim"``), at the start of the core
    and after each change."""

    t_ns: int
    mode: str


@dataclass(frozen=True, slots=True)
class ReferenceSettingsChanged:
    """The settings of the reference data, at the start of the core and after each change."""

    t_ns: int
    settings: ReferenceSettings


@dataclass(frozen=True, slots=True)
class ReferenceChanged:
    """The reference data of a record changed (or a change failed).

    Each accepted change gives this event two times: with ``queued`` True (the writer has the
    change, or the record is still open), then with the result of the write. A refused change
    or a change without a difference gives it one time. ``number``: None if the command named
    no record. ``reference``: the new content; None if it is not known. ``request``: the number
    of the command (0: the shot browser)."""

    t_ns: int
    number: int | None
    kind: str
    reference: Reference | None
    has_data: bool
    request: int
    ok: bool
    text: str
    queued: bool = False


@dataclass(frozen=True, slots=True)
class ReferenceLoaded:
    """A continued session (issue #428), at the start of the core: the reference data of its last
    record, for the reference panel. ``reference``: None if the file cannot be read."""

    t_ns: int
    number: int
    reference: Reference | None


@dataclass(frozen=True, slots=True)
class ReferenceCount:
    """The records of the session (also those of an earlier run of the app), and those with
    reference data (values or "no reading")."""

    t_ns: int
    with_data: int
    records: int


CoreEvent = (
    LiveCalibrationStatus
    | LinkStatus
    | ControllerRestarted
    | ControllerReleased
    | ArmState
    | CameraStatus
    | CameraRotationChanged
    | ShotStarted
    | RecordCompleted
    | RecordWritten
    | AnalysisWritten
    | DumpProgress
    | LabelsChanged
    | LabelEditResult
    | LabelsNotWritten
    | CurrentValues
    | DiskStatusEvent
    | Message
    | SessionEnded
    | FaultRaised
    | FaultCleared
    | TeeWatchProblem
    | ControllerSettings
    | SettingsApplied
    | ImpactOffsetStatus
    | SessionCountsEvent
    | TeeEvent
    | TriggerBlocked
    | WatchLightEvent
    | OpenGolfSimStatus
    | CalibrationStatusEvent
    | BoardCaptureEvent
    | BoardLiveEvent
    | FocusEvent
    | ModeChanged
    | ReferenceSettingsChanged
    | ReferenceChanged
    | ReferenceLoaded
    | ReferenceCount
)
