"""User commands to the core (design sections 8, 9, 10 and 11). The UI or the runner puts them
in the core queue (``CaptureApp.command``).

Only ``Ready``, ``BenchArm``, ``ArmForCalibration`` and ``ArmAndStartBoardCapture`` can arm the
strobe, and only through the arm manager (core/arm.py), which checks the arm rules of design
section 9 first.
``UserActivity`` and a real shot only extend an arm that the app started, and not one of
``ArmForCalibration`` or ``ArmAndStartBoardCapture``. The runner (flopshot-record) never sends
``Ready``, ``UserActivity``, ``BenchArm``, ``ArmForCalibration`` or ``ArmAndStartBoardCapture``.
"""

from __future__ import annotations

from collections.abc import Mapping
from concurrent.futures import Future
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from flopshot.output.integration import OpenGolfSimConfig
from flopshot.output.opengolfsim import OpenGolfSimShot
from flopshot.storage.model import Labels
from flopshot.storage.reference import ReferenceSettings, ReferenceValue
from flopshot.teewatch.types import TeeWatchConfig

if TYPE_CHECKING:
    from flopshot.calibration.board import BoardSpec

Report = Literal["false_trigger", "bad_capture"]
CurrentField = Literal["club", "ball", "player"]
CameraName = Literal["a", "b"]
LightUser = Literal["preview", "calibration"]
CalibrationStep = Literal["calibration", "session_calibration"]
ReconnectTarget = Literal["controller", "a", "b"]


@dataclass(frozen=True, slots=True)
class MissedShot:
    """Key M. ``t_ns``: the app time of the key press (None: when the core gets it)."""

    t_ns: int | None = None


@dataclass(frozen=True, slots=True)
class ToggleReport:
    """Keys F and B: toggle a report on the last record."""

    report: Report


@dataclass(frozen=True, slots=True)
class UndoLabel:
    """Ctrl+Z: undo the last label change of the last record."""


@dataclass(frozen=True, slots=True)
class SetCurrent:
    """Set the current club, ball type or player of the session (for the next records)."""

    field: CurrentField
    value: str | None


@dataclass(frozen=True, slots=True)
class ApplyCurrent:
    """Key L: apply the current club, ball type and player to the last record."""


@dataclass(frozen=True, slots=True)
class SetNote:
    """Key N: the note of the last record."""

    text: str


@dataclass(frozen=True, slots=True)
class EditRecordLabels:
    """The shot browser (milestone 6) changed the labels of a record of this session.

    ``labels``: the complete new labels (the browser read labels.json and applied its change).
    The core gives them to the storage writer (``submit_labels``), in order with the label
    changes of the keys, and answers with ``LabelsChanged``. It refuses the change (a warning)
    if the labels of the record changed after the browser read them: the history of the new
    labels must start with the history that the core knows.

    ``request``: a number of the browser. The core answers each command with exactly one
    ``LabelEditResult`` with this number (accepted, no change, or refused).
    """

    number: int
    kind: str
    labels: Labels
    request: int = 0


@dataclass(frozen=True, slots=True)
class EditRecordAnnotations:
    """A tool changes the image labels (annotations.json) of a record of this session.

    ``command``: one ``storage.annotations.Command``. The core gives it to the storage writer
    (``submit_annotation_command``), in order with the other writes of the session (format
    section 5.9.9). ``done`` gets the new content, or the exception of the write (for example
    ``ConflictError``). The core does not keep the image labels.
    ``folder``: the session folder of the record. The core refuses the command if it is not
    the folder of the running session (for example a command for a session that ended).
    """

    number: int
    kind: str
    command: Any
    done: Future[Any] = field(compare=False)
    folder: Path | None = None


@dataclass(frozen=True, slots=True)
class ManualTrigger:
    """Ctrl+T: ``trig``. The controller refuses it when it is not in READY."""


@dataclass(frozen=True, slots=True)
class StopController:
    """Esc: ``stop``. Allowed at all times. The same as ``Stop`` (milestone 3 name)."""


@dataclass(frozen=True, slots=True)
class Ready:
    """Key R or the Ready button (design 9). In IDLE: arm with ``ready <arm time>``. While the
    strobe is armed: a user extension. The arm manager refuses it (with the reason) when the
    arm rules do not permit it."""


@dataclass(frozen=True, slots=True)
class UserActivity:
    """The UI sends it BEFORE the command of each key or button of the main window (design 9).

    It extends the normal arm that the app started, with the extend-only command of protocol
    5. It never arms. With older firmware (protocol 4 or less) it has no effect: then only
    ``Ready`` extends."""


@dataclass(frozen=True, slots=True)
class Stop:
    """Key Esc or the Stop button: ``stop`` at once (the queued arm commands are dropped)."""


@dataclass(frozen=True, slots=True)
class SetArmTime:
    """The arm time setting: 10 s to 600 s (default 300 s). Saved in session.json."""

    seconds: int


@dataclass(frozen=True, slots=True)
class SetOffsetLearning:
    """Learn the distance from the radar to the impact (``impact_offset_mm``) from the shots, or not
    (issue #546, core/offset_learning.py). Off: the app does not change the setting. The value in
    the controller stays."""

    enabled: bool


@dataclass(frozen=True, slots=True)
class BenchArm:
    """Bench arm, only from the settings window after the warning (design 9). ``confirmed``
    must be True, or the core refuses. ``seconds``: 1 s to 600 s (firmware rule R5)."""

    seconds: int
    confirmed: bool


@dataclass(frozen=True, slots=True)
class AcknowledgeFault:
    """The user closed the fault window. Only after this can the strobe be armed again."""


@dataclass(frozen=True, slots=True)
class SetPreview:
    """The setup preview window opened (True) or closed (False). While it is open the cameras
    stream, the strobe is not armed (``stop`` if it was) and the arm manager refuses to arm. The
    exception: after ``SetWatchLight("preview", True)`` the user can arm for the light."""

    open: bool


@dataclass(frozen=True, slots=True)
class SetWatchLight:
    """Ask for the watch flashes as light for the setup, without a tee zone (issue #557,
    core/watch_light.py), or let them go. It never arms: the user pushes Ready after it, and the
    ball gate stays closed in that arm. One request is for one arm.

    ``user``: "preview" (the setup preview, which must be open) or "calibration" (the focus step
    or the pictures of the board, which must be active). The core answers with
    ``WatchLightEvent``, also when it refuses. The end of the last request sends ``stop`` if the arm
    was for the light."""

    user: LightUser
    on: bool


@dataclass(frozen=True, slots=True)
class ArmForCalibration:
    """ARMS THE STROBE for a calibration step (issue #614, decision of the owner of 30 December
    2026; core/watch_light.py). A window sends it ONLY when the user clicks a button whose text
    tells that it arms the strobe: never when a window or a page opens, never from a timer, and
    never after another command by itself.

    It asks for the setup light of the step and arms, in one action. The arm always has the ball
    gate, and the gate stays closed: a trigger starts no shot. If the core cannot get such an arm,
    it does not arm. While the light is there or on its way, a second command sends nothing: it
    does not extend the arm time. Only ``Ready`` extends this arm, ``UserActivity`` does not. The
    arm ends with the step, and when ``StartBoardCapture`` or ``RunSessionCalibration`` is refused.

    ``step``: the step of the button, which must be active in the core. "calibration": the focus
    step or the pictures of the board (also their pause). "session_calibration": the state "session
    calibration" until its calibration frames end. The core answers with ``WatchLightEvent``
    (``refused``: not armed, with the reason) and ``ArmState`` (``step``). The step can use the
    light when the event tells "on"."""

    step: CalibrationStep


@dataclass(frozen=True, slots=True)
class ReadSettings:
    """``get`` (controller link 7.3): the core answers with ``ControllerSettings``.

    ``request``: a number that the answer gives back, for a caller that must know the answer to
    its own command (0: not used)."""

    request: int = 0


@dataclass(frozen=True, slots=True)
class ChangeSetting:
    """``set <name> <value>``, then ``get`` (controller link 7.3): the core answers with
    ``ControllerSettings`` (and a ``Message`` with the firmware text if the controller
    refuses)."""

    name: str
    value: int | float | str


@dataclass(frozen=True, slots=True)
class ApplySettings:
    """``set`` for a group of controller settings (a unit profile, issue #427), after the user
    confirmed it. The core sends it only while the strobe is not armed. It examines the values
    again with a new ``get`` and selects the order of the commands. The answer is one
    ``SettingsApplied``."""

    values: Mapping[str, int | float | str]


@dataclass(frozen=True, slots=True)
class SetCameraControls:
    """Exposure, gain and the other controls of one camera. The core answers with
    ``CameraStatus`` and writes the settings to session.json ``cameras.<x>.settings``."""

    camera: CameraName
    controls: dict[str, float]


@dataclass(frozen=True, slots=True)
class SetCameraRotation:
    """Turn the frames of one camera by ``rotation`` degrees (0 or 180) from now on, without a
    new session (issue #556). The core answers each command with one ``CameraRotationChanged``.
    It refuses while the strobe is armed or possibly armed, during a shot, during the pictures of
    the camera calibration and during the session calibration (``core/rotation.py``). Only for
    this session: the UI keeps the value for the next session itself."""

    camera: CameraName
    rotation: int


@dataclass(frozen=True, slots=True)
class Reconnect:
    """Connect again now, without a restart of the app (design 12)."""

    target: ReconnectTarget


@dataclass(frozen=True, slots=True)
class ReleaseController:
    """The firmware update of the settings window (design 10.2, issue #195).

    ``release`` True: the link client closes the port of the controller and does not open it
    again, so that esptool can use it. The core refuses while the strobe is armed (or an arm
    command is on its way) and while a shot record or a dump is open. While the port is
    released, the arm manager does not arm and ``Reconnect("controller")`` does nothing.
    ``release`` False: the core takes the port back and connects again (the same path as
    ``Reconnect("controller")``). The core answers each command with ``ControllerReleased``.
    """

    release: bool


@dataclass(frozen=True, slots=True)
class EndSession:
    """End the session: stop the capture, close the writer, end the session."""

    reason: str = field(default="user")


@dataclass(frozen=True, slots=True)
class SetTeeWatch:
    """Tee watcher settings of the session (issues #53 and #54): on or off, the zones, the
    watch flashes and the still time. The core saves them in the session settings. The
    firmware settings (watch_hz, watch_flash_div, ball_gate ...) change only while the strobe
    is disarmed; while armed, the core applies them at the next arm."""

    enabled: bool
    config: TeeWatchConfig
    #: False: the command changes another value and nobody examined the zones (Apply of the
    #: settings window). A kept zone that did not change then stays under its check (issue #555).
    zones_examined: bool = field(default=True, compare=False)


@dataclass(frozen=True, slots=True)
class SetOpenGolfSim:
    """OpenGolfSim output configuration for the session (issues #59 and #61). The core thread
    applies it without a wait on the network (docs/opengolfsim-output.md, section 5)."""

    config: OpenGolfSimConfig


@dataclass(frozen=True, slots=True)
class TestOpenGolfSim:
    """Send a standalone test shot to OpenGolfSim without creating a record (issue #61).

    The test shot is a real shot for OpenGolfSim: it goes into the session of the simulator
    (its shot list, the score of a round on a course). The shot values are sent as given; the
    rule of the values of the live output does not apply."""

    shot: OpenGolfSimShot


@dataclass(frozen=True, slots=True)
class SendOpenGolfSimAgain:
    """Send a shot record to OpenGolfSim again (issue #425, docs/opengolfsim-output.md,
    section 12). Only an action of the user makes this command: the app never sends it by
    itself.

    ``record``: the record number; None: the last shot record of the session.
    ``confirmed``: the user answered the question for a shot that OpenGolfSim has or possibly
    has (``SendAgain.CONFIRM``). Without it the bridge does not send such a record."""

    record: int | None = None
    confirmed: bool = False


@dataclass(frozen=True, slots=True)
class SetSessionCalibrationState:
    """Enter or leave the session calibration state (closes the ball gate until absent)."""

    active: bool


@dataclass(frozen=True, slots=True)
class RunSessionCalibration:
    """Do the session calibration (V3-T5, V3-T10). Without ``frames_a`` and ``frames_b``: with the
    calibration frames of the controller and the cameras in stream mode (issue #527). With them
    (for the tests and the tools): with these images, and no command to the controller."""

    level_reference: str | None = "mat"
    fixture_path: str | None = None
    camera_calibration_id: str | None = None
    frames_a: tuple[object, ...] | None = None
    frames_b: tuple[object, ...] | None = None


@dataclass(frozen=True, slots=True)
class ReloadCameraCalibration:
    """Reload active camera calibration from host store."""

    calibration_id: str | None = None


@dataclass(frozen=True, slots=True)
class StartBoardCapture:
    """Take the pictures of the calibration board with the calibration flashes, one pose after the
    other by the time, then calculate the camera calibration (issue #528, core/board_capture.py).
    It never arms: ``ArmForCalibration`` or the user arms first, or ``ArmAndStartBoardCapture`` does
    the two. The core answers with ``BoardCaptureEvent`` (``start`` "refused": not started)."""

    #: The board as measured. None: the board of the tool (``DEFAULT_BOARD``).
    board: BoardSpec | None = None
    #: The state of the optics (``Optics``): "provisional" or "final".
    optics: str = "provisional"
    optics_note: str = ""
    #: The time of one pose (8 s to 30 s), and the time before the first one.
    pose_s: float = 8.0
    start_delay_s: float = 10.0
    #: The calculation starts at this number of pictures, if the guidance is not content before.
    max_pictures: int = 40
    #: Calculate the uncertainty.
    uncertainty: bool = True
    #: Continue after a pause or a refused result, with the pictures until now. New sizes of
    #: ``board`` are for these pictures too; another board is refused.
    resume: bool = False
    #: The expected distance between the cameras (m), for the trial calculation of the guidance and
    #: for the final calculation (issue #658). None: 0.25 m; with ``resume``: no change.
    camera_spacing_m: float | None = None
    #: The height of the cameras above the mat (m), for the coverage that the guidance and the
    #: calculation ask for (issue #679). 0: not known, all the image is necessary. None: not known;
    #: with ``resume``: no change.
    camera_height_m: float | None = None
    #: What starts the picture of a pose (issue #558). "time": the clock, with ``pose_s``. "still":
    #: the app takes it when the board is in the target (``BoardCaptureEvent.target``) and still;
    #: ``pose_s`` is then only for the time after a fault of the live view. ``resume`` uses the
    #: value of the new command, as for the other values.
    trigger: Literal["time", "still"] = "time"


@dataclass(frozen=True, slots=True)
class ArmAndStartBoardCapture:
    """ARMS THE STROBE for the pictures of the board, and starts them when the light is confirmed
    (issue #638, core/board_capture.py). A window sends it ONLY when the user clicks a button whose
    text tells that it arms the strobe: the rules of ``ArmForCalibration`` apply.

    The arm is that of ``ArmForCalibration("calibration")``, with the closed ball gate. The focus
    step is not necessary. Before the light is on, there is no picture and no calibration flash. The
    core answers with ``BoardCaptureEvent``: ``start`` "waiting", then the phase "start", or
    ``start`` "refused" with the reason in ``text``. While it waits, ``EndBoardCapture``, ``Stop``,
    the end of a focus step that was active, a lost camera or link, and each other end of the light
    cancel the start and the arm. A second command in this time sends nothing. The core keeps
    nothing for later: a new start is a new click.

    ``start``: the values of the pictures, also with ``resume``."""

    start: StartBoardCapture = StartBoardCapture()


@dataclass(frozen=True, slots=True)
class SetBoardPoseTime:
    """Change the time of one pose (8 s to 30 s) while the pictures of the board run in the mode
    "time" (issue #558). It applies from the next pose: a pose that is in progress does not change.
    Refused with a warning when the cycle does not run (also in a pause) and in the mode "still".
    It never starts a picture sooner than 1.5 s after the command."""

    pose_s: float


@dataclass(frozen=True, slots=True)
class EndBoardCapture:
    """End the pictures of the board. ``calculate``: with the calculation, else without a result
    (the pictures stay in their folder). Without ``calculate`` it is also the end of the procedure
    after a result: the ball gate can open again."""

    calculate: bool = False
    #: The board as measured now, for the calculation with the pictures until now. None: no change.
    #: Refused if it is another board (``BoardSpec.same_layout``).
    board: BoardSpec | None = None
    #: The expected distance between the cameras (m) of now, for this calculation and for the
    #: pictures that follow it. None: no change.
    camera_spacing_m: float | None = None
    #: The height of the cameras above the mat (m) in the same way. 0: not known. None: no change.
    camera_height_m: float | None = None


@dataclass(frozen=True, slots=True)
class SetFocusStep:
    """Start or end the focus step (issue #528): the sharpness of the two cameras in the light of
    the watch flashes (of the tee watcher, or of ``SetWatchLight``). The step sends
    nothing to the controller, but an arm without a ball gate gets a ``stop`` (issue #605). The core
    answers with ``FocusEvent``."""

    active: bool
    board: BoardSpec | None = None


# ---------------------------------------------------------------- capture mode and the
# reference data (design section 10.3, issue #140; core/referencing.py). These commands never
# arm, never extend an arm and never stop.


@dataclass(frozen=True, slots=True)
class SetMode:
    """The mode of the session: ``"capture"`` or ``"opengolfsim"``. The core writes it to
    session.json and answers with ``ModeChanged``. Capture mode turns the OpenGolfSim output
    off. A change to OpenGolfSim mode does not start the output."""

    mode: str


@dataclass(frozen=True, slots=True)
class SetReferenceSettings:
    """The settings of the reference data (``settings.reference`` of session.json). The core
    answers with ``ReferenceSettingsChanged``."""

    settings: ReferenceSettings


@dataclass(frozen=True, slots=True)
class EnterReference:
    """The reference panel, only in capture mode: the values of the second launch monitor.

    ``values``: field key -> value, all the values of the record. None: the device did not read
    the shot ("no reading"). ``number``: the record that the panel showed (a recent record of
    this run of the app). None: the last record. The core answers with ``ReferenceChanged``
    (``request`` is a number of the caller)."""

    values: Mapping[str, ReferenceValue] | None
    request: int = 0
    number: int | None = None


@dataclass(frozen=True, slots=True)
class UndoReference:
    """Undo the last change of the reference panel (``EnterReference``) that was written. A
    second one is the redo. The core refuses it when the last change was not written, and when
    the shot browser changed the record after it. ``number``: the record that the panel showed;
    the core refuses it when the last change is of a different record. None: any record."""

    request: int = 0
    number: int | None = None


@dataclass(frozen=True, slots=True)
class EditRecordReference:
    """The shot browser changes the reference data of a record of this session.

    ``command``: one ``storage.reference.Command``, made from the file. The core gives it to
    the storage writer. ``done`` gets the new content, or the exception of the write.
    ``folder``: the session folder of the record; the core refuses a different folder."""

    number: int
    kind: str
    command: Any
    done: Future[Any] = field(compare=False)
    folder: Path | None = None


Command = (
    MissedShot
    | ToggleReport
    | UndoLabel
    | SetCurrent
    | ApplyCurrent
    | SetNote
    | EditRecordLabels
    | EditRecordAnnotations
    | ManualTrigger
    | StopController
    | EndSession
    | Ready
    | UserActivity
    | Stop
    | SetArmTime
    | SetOffsetLearning
    | BenchArm
    | AcknowledgeFault
    | SetPreview
    | SetWatchLight
    | ArmForCalibration
    | ReadSettings
    | ChangeSetting
    | ApplySettings
    | SetCameraControls
    | SetCameraRotation
    | Reconnect
    | ReleaseController
    | SetTeeWatch
    | SetOpenGolfSim
    | TestOpenGolfSim
    | SendOpenGolfSimAgain
    | SetSessionCalibrationState
    | RunSessionCalibration
    | ReloadCameraCalibration
    | StartBoardCapture
    | ArmAndStartBoardCapture
    | SetBoardPoseTime
    | EndBoardCapture
    | SetFocusStep
    | SetMode
    | SetReferenceSettings
    | EnterReference
    | UndoReference
    | EditRecordReference
)
