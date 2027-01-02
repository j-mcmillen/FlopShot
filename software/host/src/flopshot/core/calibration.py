"""Core manager for session calibration, ball gate lock, and movement check (V3-T5..T10)."""

from __future__ import annotations

import logging
import os
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import numpy as np

from flopshot.analysis.calibration import (
    CameraCalibration,
    MovementStatus,
    SessionCalibration,
)
from flopshot.calibration.camera_light import LightWatch
from flopshot.calibration.devices import PORT_OF_OTHER, DeviceWarning
from flopshot.calibration.fixture_solver import (
    FixtureSolveResult,
    fixture_presence,
    solve_fixture,
)
from flopshot.calibration.movement import (
    MovementCheckResult,
    check_movement,
    reference_geometry,
)
from flopshot.calibration.result import CalibrationMismatch, CalibrationResult
from flopshot.calibration.store import (
    _SC_ID_RE,
    calibration_root_for,
    default_fixture_file,
    device_identity,
    get_active_calibration_result,
    load_calibration_result,
    load_fixture_definition,
    load_record_movement,
    load_reference_images,
    load_session_calibration_payload,
    load_session_calibrations,
    read_session_calibration_id,
    record_frames,
    reference_geometry_from_json,
    save_record_movement,
    save_session_calibration,
    session_calibration_id_for,
    session_calibration_state_from,
    session_calibration_to_json,
    update_session_calibration_info,
    update_session_calibration_state,
)
from flopshot.cameras.frame_times import CLOCK_EARLY_NS, arrival_ns, clocked, light_from
from flopshot.cameras.identity import CameraIdentity
from flopshot.cameras.interface import CAMERA_IDS, CameraId, Frame
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.analysis import (
    REASON_CAMERA_CALIBRATION_FILE,
    REASON_CAMERA_CALIBRATION_MISMATCH,
    CameraState,
)
from flopshot.core.arm import NOT_SENT_ERRORS
from flopshot.core.clock import delay_ms
from flopshot.core.frame_pictures import grey_picture, mean_level
from flopshot.core.jobs import JobDone
from flopshot.core.shots import link_lines
from flopshot.core.stream import brightness
from flopshot.link.client import Reply
from flopshot.link.clock import ClockRelation
from flopshot.link.protocol import Cal, CalFrame, Watch
from flopshot.storage import names
from flopshot.storage.fileio import error_cause
from flopshot.storage.model import (
    CalibrationRecord,
    CameraDevice,
    CameraRecord,
    ClockInfo,
    FrameRecord,
    MissedRecord,
    ShotRecord,
)
from flopshot.storage.reader import FormatError, list_records, read_session_info
from flopshot.synth.objects.fixture import FixtureDefinition

if TYPE_CHECKING:
    from flopshot.core.core import Core

log = logging.getLogger(__name__)

#: ``solved_again.reason`` of a session calibration result: the camera calibration changed.
SOLVED_AGAIN_CAMERA = "camera_calibration_changed"

TAG_CAL_SOLVE = "cal_solve"
TAG_CAL_PRESENCE = "cal_presence"
TAG_CAL_MOVE = "cal_move"
TAG_CAL_SHOT_MOVE = "cal_shot_move"
#: The start of the name of the writer task that writes ``movement.json`` of a record.
MOVEMENT_TASK_PREFIX = "movement.json of record "
CAL_TAGS = frozenset({TAG_CAL_SOLVE, TAG_CAL_PRESENCE, TAG_CAL_MOVE, TAG_CAL_SHOT_MOVE})

#: After the warning that one camera is much darker than the other one (issue #680).
LIGHT_EQUAL_TEXT = "The light of the two cameras is equal again."
#: The presence check of spec section 14.6: 10 frames with strobe light of each camera in the
#: last 2 seconds (review F6 of #202: the code had 2.5 s).
PRESENCE_MIN_FRAMES = 10
#: The fixture was never in the watch light of this state, and now the check finds no fixture.
NOT_SEEN_TEXT = (
    "The app finds no fixture in the light of the watch flashes, but it also did not see the "
    "fixture there before in this calibration state. Thus it cannot know if the fixture is gone, "
    "and the ball gate stays locked. Remove the fixture, then push 'Leave calibration state' on "
    "the page Session calibration."
)
PRESENCE_WINDOW_NS = 2_000_000_000
#: The time between two presence checks. One check examines 20 complete images (0.1 s to 0.5 s of
#: computing). Without a pause it takes the time of the tee watcher and of the cameras (#532).
PRESENCE_INTERVAL_NS = 500_000_000
#: link.txt of a calibration record: the `watch` and `state` lines from this time before the
#: first frame (and the last `watch` `start` line before them).
LINK_LINES_BEFORE_NS = 1_000_000_000
LINK_LINES_KEEP = 256
WATCH_MOVE_INTERVAL_NS = 1_000_000_000

# --- The calibration frames of the controller (protocol 6, controller link section 11) ---
#: The frames of one session calibration (owner decision of 24 December 2026).
CAL_FRAMES = 8
#: The fewest good pictures of each camera for a solve. The solver uses the mean of the pictures of
#: a camera, thus one picture is sufficient for it; fewer than half of the frames tells that
#: something is wrong with the light or the cameras.
CAL_FRAMES_MIN = 4
#: The brightest stream frame of a flash sequence is a good picture if its mean level is this much
#: (grey levels) above the dark frames around it, and if ``brightness`` tells that it is lit. In
#: the trial with the real cameras (issue #527), the weakest lit frame had 6 levels.
CAL_LIGHT_MIN = 3.0
#: The time window of a flash sequence of the camera calibration ends this long after its last
#: flash. On a computer with a high load, a frame arrived 67 ms after its flash (issue #541).
BOARD_DELAY_NS = 200_000_000
#: The time between two camera triggers if the start record does not give it.
CAL_PERIOD_NS = 255_000_000
#: The time limits: the closed ball gate; the answer and the start record; the end record, after
#: the planned time of all the frames; the last camera frames, after the end record.
GATE_WAIT_NS = 3_000_000_000
START_WAIT_NS = 2_000_000_000
FRAMES_EXTRA_NS = 3_000_000_000
LAST_FRAME_WAIT_NS = 1_000_000_000
#: The two reasons of the end record after which the arm continues (``CAL_TEXT_LATE`` and
#: ``CAL_TEXT_REFUSED`` of the firmware). Each other reason (a stop, a disarm, the end of the arm
#: time, the text of a fault, or a reason that the app does not know): no result.
END_LATE = "A calibration frame was more than 62500 us late."
END_REFUSED = "The strobe module refused the calibration flashes."
ARM_CONTINUES = frozenset({END_LATE, END_REFUSED})
#: The possible causes of ``END_LATE`` for the user (controller link section 11.3).
LATE_CAUSES = (
    "Possible causes: the calibration flash sequence is too long for 8 frames (cal_flash_count x "
    "cal_flash_period_us above approximately 300 ms gives one frame for each command), or a "
    "'dump' (the Missed shot key) came during the frames."
)
#: The user left the state while the controller can still give calibration flashes.
STILL_FLASHES = (
    "The controller can still give calibration flashes for approximately 2 s. Push Stop (Esc) to "
    "end them."
)
#: An end record with one of these reasons: the record of a stop, a fault or a disarm that
#: follows it must come first (then there is no result).
END_SETTLE_NS = 250_000_000
NEEDS_STREAM = (
    "The session calibration needs the two cameras in the stream mode, and this session has "
    "another camera mode. Start the app without '--camera-mode trigger' (the stream mode is the "
    "default)."
)
#: The possible causes of too few good pictures, for the user.
NO_LIGHT_CAUSES = (
    "Look at the lenses (a cover, an object in front of a camera), the camera exposure and gain, "
    "and the strobe."
)


def movement_task_number(name: str | None) -> int | None:
    """The record number of a ``movement.json`` writer task name, else None."""
    if not name or not name.startswith(MOVEMENT_TASK_PREFIX):
        return None
    text = name[len(MOVEMENT_TASK_PREFIX) :]
    return int(text) if text.isdigit() else None


def _decode_payload_u8(payload: Any) -> np.ndarray | None:
    if isinstance(payload, np.ndarray):
        arr = payload[:, :, 0] if payload.ndim == 3 else payload
        return arr.astype(np.uint8, copy=False) if arr.ndim == 2 else None
    if isinstance(payload, (bytes, bytearray, memoryview)):
        return grey_picture(payload)
    return None


def _angle_deg(v: Any, axis: tuple[float, float, float]) -> float | None:
    """The angle in degrees between the direction ``v`` and ``axis`` (None if not finite)."""
    a = np.asarray(v, dtype=np.float64)
    b = np.asarray(axis, dtype=np.float64)
    na = float(np.linalg.norm(a))
    if not np.isfinite(na) or na == 0.0:
        return None
    c = float(np.clip(np.dot(a, b) / (na * float(np.linalg.norm(b))), -1.0, 1.0))
    return float(np.degrees(np.arccos(c)))


#: A ``stop`` is on its way or done. The controller did not confirm it in each condition.
STOPPED_TEXT = "the strobe was stopped (Stop)."


def _lower(text: str) -> str:
    """A reason as a part of a sentence."""
    return text[:1].lower() + text[1:]


@dataclass(slots=True)
class _FrameSlot:
    """One calibration frame: its record, and the stream frames of each camera that can have the
    light of its flashes. ``picked`` is the result: the brightest of them, or None."""

    rec: CalFrame
    #: By the number of the frame: the frame and its mean level.
    stream: dict[CameraId, dict[int, tuple[Frame, float | None]]] = field(default_factory=dict)
    seen: dict[CameraId, int] = field(default_factory=dict)  # the number of these frames
    picked: dict[CameraId, Frame | None] = field(default_factory=dict)
    levels: dict[CameraId, float] = field(default_factory=dict)  # the mean level of ``picked``
    #: How much the brightest frame is above the dark frames (grey levels).
    above: dict[CameraId, float] = field(default_factory=dict)
    #: All the lit frames of the window, the brightest first (the first one is ``picked``). Also
    #: the frames of the watch flashes.
    lit: dict[CameraId, list[Frame]] = field(default_factory=dict)

    def problem(self, camera: CameraId) -> str:
        """Why the camera has no good picture of this calibration frame (empty: it has one)."""
        if self.rec.flash_error or not self.rec.flash_us:
            return self.rec.flash_error or "no calibration flash."
        if self.picked.get(camera) is not None:
            return ""
        if not self.seen.get(camera):
            return f"no frame of camera {camera.upper()}."
        return (
            f"no frame of camera {camera.upper()} has the light of the flashes (the brightest one "
            f"is {self.above.get(camera, 0.0):.1f} grey levels above the dark frames, "
            f"{CAL_LIGHT_MIN:.0f} are necessary)."
        )


@dataclass(slots=True, kw_only=True)
class _FrameRun:
    """Calibration frames of the controller that the app waits for: of a session calibration
    (``_SessionRun``) or of the camera calibration (``_BoardRun``)."""

    count: int  # the calibration frames of the command
    boot_id: int | None
    arm_no: int
    stop_no: int
    started_ns: int
    deadline_ns: int
    #: The ``hello`` and the clock relation of the start-up of the frames: after a restart, the
    #: core has those of the new start-up.
    hello: dict[str, Any]
    relation: ClockRelation | None
    #: "gate" (the ball gate closes), "asked" (the command), "frames" (after the start record),
    #: "end" (after the end record: the last camera frames).
    phase: Literal["gate", "asked", "frames", "end"] = "gate"
    answered: bool = False
    cal: int | None = None
    start_lost: bool = False  # a later record of the command came, but not the start record
    period_ns: int = CAL_PERIOD_NS
    slots: dict[int, _FrameSlot] = field(default_factory=dict)
    end: Cal | None = None
    settle_ns: int = 0

    @property
    def collected(self) -> bool:
        return all(len(s.picked) == len(CAMERA_IDS) for s in self.slots.values())

    def good(self, camera: CameraId) -> list[Frame]:
        """The good pictures of a camera, in sequence."""
        slots = (s for _, s in sorted(self.slots.items()))
        return [f for s in slots if not s.problem(camera) and (f := s.picked[camera]) is not None]


@dataclass(slots=True, kw_only=True)
class _SessionRun(_FrameRun):
    """The calibration frames of a session calibration."""

    command: cmd.RunSessionCalibration
    camera_calibration: CameraCalibration
    fixture: FixtureDefinition | None
    number: int
    start_dt: datetime


@dataclass(frozen=True, slots=True)
class BoardFlash:
    """The result of one flash sequence for the camera calibration: all the lit stream frames of
    each camera in its time window (the brightest first; also those with the light of a watch
    flash: ``calibration/flash_pictures.py`` selects), and why a camera has none. ``reason``: why
    the sequence ended early (empty: it did not)."""

    lit: dict[CameraId, list[Frame]]
    problems: dict[CameraId, str]
    reason: str


@dataclass(slots=True, kw_only=True)
class _BoardRun(_FrameRun):
    """One flash sequence of the camera calibration (``core/board_capture.py``, issue #528)."""

    done: Callable[[BoardFlash], None]


def movement_detail(res: MovementCheckResult) -> dict[str, Any]:
    """The values of a movement check for ``movement.json`` (shot-record-format.md section
    6.5): the shift, the patches, the reasons (for example ``rotation_mismatch_a``) and the
    source of the background region of each camera."""
    return {
        "shift_px_by_cam": {k: list(v) for k, v in res.shift_px_by_cam.items()},
        "matched_patches_by_cam": dict(res.matched_patches_by_cam),
        "textured_patches_by_cam": dict(res.textured_patches_by_cam),
        "reasons": list(res.reasons),
        "region_by_cam": dict(res.region_by_cam),
    }


def _iso_utc(dt: datetime) -> str:
    utc = dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass(frozen=True, slots=True)
class SessionCalibrationCheck:
    """Can a session that the app continues use its last session calibration (issue #428)?"""

    usable: bool
    text: str
    """The reason, for the user."""
    session_calibration_id: str | None = None
    """The last session calibration, or None if the session has none."""


def _local_time(session_folder: Path, session_calibration_id: str) -> str:
    """The local time of a session calibration, with the date if it is not today (from the text
    of its file)."""
    payload = load_session_calibration_payload(session_folder, session_calibration_id) or {}
    try:
        local = datetime.fromisoformat(str(payload.get("created_utc"))).astimezone()
    except ValueError:
        return "an unknown time"
    return local.strftime("%H:%M" if local.date() == datetime.now().date() else "%Y-%m-%d %H:%M")


def movement_found(session_folder: Path, session_calibration_id: str) -> bool:
    """True if the app found a movement of the unit after this session calibration. The newest
    ``movement.json`` of the calibration tells it: after a movement, each later record has
    ``"moved"`` (shot-record-format.md section 6.5)."""
    for ref in reversed(list_records(session_folder)):
        status = load_record_movement(ref.path)
        if status is not None:
            return (
                status.session_calibration_id == session_calibration_id
                and status.movement == "moved"
            )
    return False


def _newest_session_calibration_id(session_folder: Path) -> str | None:
    """The identifier of the newest session calibration of a session, also when its result file
    cannot be read. The number at the end of the identifier increases with each session
    calibration of the session (format section 6.5). The names of the result files and
    ``session_calibration_ids`` of session.json give the identifiers: the app writes the result
    file first."""
    folder = Path(session_folder)
    found = [path.stem for path in (folder / names.CALIBRATIONS_DIR).glob("sc-*.json")]
    try:
        listed = read_session_info(folder).extra.get("session_calibration_ids")
    except (OSError, FormatError):
        listed = None
    if isinstance(listed, list):
        found += [str(item) for item in listed]
    numbered = [(int(m.group(2)), m.group(0)) for m in map(_SC_ID_RE.match, found) if m]
    return max(numbered)[1] if numbered else None


def check_session_calibration(
    session_folder: Path, calibration_root: Path | None = None
) -> SessionCalibrationCheck:
    """Tell if the last session calibration of a session with no end can still be used.

    It cannot be used when there is none, when the last one failed or cannot be read (an older
    one does not apply: vision-design.md section 11.1), when a movement of the unit after it is
    recorded, or when its camera calibration is not the active one of the store. A movement
    that the app found on the watch frames (between two shots) is only in memory (``on_job``),
    so it is not known here, and the app cannot know a movement while it was off. There is no
    limit for the age. The text tells this, the time and what the user must do. Reads files
    only; raises no error for a damaged file.
    ``calibration_root``: the store (default: that of the data root of the session)."""
    folder = Path(session_folder)
    root = calibration_root_for(folder.parent) if calibration_root is None else calibration_root
    again = "Do the session calibration again."
    scals = load_session_calibrations(folder)
    newest = _newest_session_calibration_id(folder)
    if newest is not None and newest not in {s.session_calibration_id for s in scals}:
        text = f"The last session calibration ({newest}) cannot be read. {again}"
        return SessionCalibrationCheck(False, text, newest)
    if not scals:
        return SessionCalibrationCheck(False, "This session has no session calibration.")
    scal = scals[-1]
    sc_id, when = scal.session_calibration_id, _local_time(folder, scal.session_calibration_id)

    def refuse(why: str) -> SessionCalibrationCheck:
        return SessionCalibrationCheck(False, f"{why} {again}", sc_id)

    if scal.status == "fail":
        return refuse(f"The last session calibration ({when}) failed.")
    if movement_found(folder, sc_id):
        return refuse(f"The app found that the unit moved after the session calibration of {when}.")
    try:
        load_calibration_result(scal.calibration_id, root)
        active = get_active_calibration_result(root)
    except Exception as exc:
        why = str(exc).rstrip(".")
        return refuse(f"The camera calibration of the session calibration cannot be read: {why}.")
    if active is not None and active.calibration_id != scal.calibration_id:
        return refuse(
            f"The camera calibration changed after the session calibration of {when} "
            f"(before: {scal.calibration_id}, now: {active.calibration_id})."
        )
    warning = " (with a warning)" if scal.status == "warning" else ""
    try:
        has_reference = bool(load_reference_images(folder, sc_id))
    except Exception:
        has_reference = False
    movement = (
        "The app does the movement check again after the continue, but it does not find each "
        "movement."
        if has_reference
        else "The app cannot do the movement check again: the reference images are not there."
    )
    return SessionCalibrationCheck(
        True,
        f"Session calibration of {when}{warning}: no movement of the unit is recorded for it. A "
        "movement that the app found between two shots before the stop is not recorded, and the "
        f"app cannot know a movement while it was off. {movement} If the unit moved, do the "
        "session calibration again.",
        sc_id,
    )


@dataclass(frozen=True, slots=True)
class _SolveInput:
    """What a fixture solve needs, but the camera calibration (issue #411). The manager keeps the
    input of the session calibration that applies, to solve it again with a new camera
    calibration."""

    #: The images, or the payloads of calibration frames (the solve job decodes them).
    frames: Mapping[str, Sequence[Any]]
    #: The size (width, height) of the images of each camera.
    sizes: dict[str, tuple[int, int]]
    fixture: FixtureDefinition | None
    level_reference: str | None
    #: The rotation of each camera at the frames.
    rotations: dict[str, int]
    #: The number of the calibration record that has the frames.
    record_number: int
    #: The epoch of the state "session calibration" of the frames (review R1-N1).
    epoch: int
    #: Only for a repeated solve: the field ``solved_again`` of the result.
    solved_again: dict[str, Any] | None = None

    @property
    def extra(self) -> dict[str, Any]:
        """The additional fields of the result file."""
        return {} if self.solved_again is None else {"solved_again": self.solved_again}


class CalibrationManager:
    """Tracks calibration state and runs background fixture / movement checks for Core."""

    def __init__(self, core: Core, *, calibration_root: Path | None = None) -> None:
        self.core = core
        #: The calibration store: the folder ``calibrations`` in the data root of the session
        #: when not given (review F9 of #202). Never the store of the default data root when
        #: the session is in another data root.
        self.calibration_root: Path = (
            Path(calibration_root)
            if calibration_root is not None
            else calibration_root_for(core.session.folder.parent)
        )
        #: The active camera calibration of the store (task V3-T1), or None.
        self.camera_result: CalibrationResult | None = None
        #: Its values for the analysis, checked against the rotation and the identity of each
        #: camera that the camera layer reported (``check_cameras``). None: no
        #: calibration, or it does not apply (``camera_problem``). The image size is checked
        #: where the frames are.
        self.camera_calibration: CameraCalibration | None = None
        #: The text when the active camera calibration cannot be read (review I2 of #201).
        self.camera_error: str | None = None
        #: The text when the active camera calibration does not apply to the rotation of the
        #: cameras (review I1, I8 of #201) or to the cameras (issue #422), else None.
        self.camera_problem: str | None = None
        # The reason alone of ``camera_error`` or ``camera_problem``, for the live analysis.
        self._camera_reason = ""
        # The image size (width, height) of the last frame of each camera that the core saw (a
        # record, a lit watch frame or a calibration frame), for the live analysis (issue #411).
        self._frame_sizes: dict[str, tuple[int, int]] = {}
        #: The warnings about the identity of the cameras (issue #422): the calibration is used.
        self.device_warnings: tuple[DeviceWarning, ...] = ()
        #: The device of the last connect of each camera (issue #422). Another device can
        #: connect during a session; ``session.json`` keeps the device of the first connect.
        self._devices: dict[str, CameraDevice | None] = {}
        #: The calibration is not used yet: the first camera is on the USB port of the other
        #: camera, and the check waits for the second camera (``_link_if_checked``).
        self.camera_waiting = False
        # The warnings that the user got already: (calibration, code, camera), one time each.
        self._device_warned: set[tuple[str, str, str | None]] = set()
        #: The texts of the store files that are not used when the store has no
        #: ``active.json`` (review I7 of #201).
        self.skipped_files: list[str] = []
        # The values without the rotation check, for the presence check of the fixture
        # (unchanged behaviour of the ball gate).
        self._camera_values: CameraCalibration | None = None
        # The calibration that session.json names (None: none yet). A session that the app
        # opens again has it from its earlier part.
        self._linked_id = read_session_calibration_id(core.session.info.extra)
        # Review F5 (b) of #202: the state "session calibration" is kept in session.json. A
        # session that the app opens again starts with the ball gate locked when the state was
        # active (the fixture can still be on the mat).
        # Review R1-N3: a value that is not valid locks the gate, with a warning.
        active, problem = session_calibration_state_from(core.session.info.extra)
        self.session_cal_active = active
        #: The text of a value of session.json that is not valid (a warning at the start).
        self.state_problem: str | None = problem
        #: True when the state came from session.json (a warning at the start).
        self.state_restored = self.session_cal_active
        # Review F5 (c): each start and each end of the state gets a new epoch. A presence
        # result of an earlier epoch is not used. Also each session calibration starts a new
        # epoch (review R1-N1).
        self._state_epoch = 0
        # Review R1-N1: the session calibration result that was made in this state (this
        # epoch), and its fixture definition. The presence check uses only this result for the
        # non-tee ball check, and always checks the complete image (issue #247). A result of an
        # earlier state, or a restored result, can be of an older pose of the fixture.
        self._state_scal: SessionCalibration | None = None
        self._state_cam_cal: CameraCalibration | None = None
        self._state_fdef: FixtureDefinition | None = None
        self._state_entered_ns: int = self.core.clock.now_ns()
        # Review of pull request 529: "absent" ends the state only after the presence check gave
        # "present" in the same state (one start of the state to its end, also with more than one
        # session calibration). Else the watch light is possibly too dim for the fixture.
        self._fixture_seen = False
        self._not_seen_told = False
        # The calibration numbers of the solve jobs of this epoch that did not end. While
        # one is in flight, no presence job starts and no presence result is used.
        self._pending_solves: set[int] = set()
        # The solve jobs that did not end (each epoch): calibration number -> input.
        self._solve_inputs: dict[int, _SolveInput] = {}
        # The input of the session calibration that applies, for a repeated solve with a new
        # camera calibration (owner decision of 25 December 2026). In the memory only: the
        # calibration pictures, at most CAL_FRAMES of each camera. The next session calibration
        # replaces it.
        # None: none, a failed one, or one that was read from the disk.
        self._solved_input: _SolveInput | None = None
        # The earlier session calibrations with the same reference images as the present one (a
        # repeated solve uses the same frames): their movement checks stay valid.
        self._same_reference: frozenset[str] = frozenset()
        self.solve_result: FixtureSolveResult | None = None
        #: The fixture definition of the newest session calibration (for the presence check).
        self.fixture_definition: FixtureDefinition | None = None
        self.session_calibration: SessionCalibration | None = None
        self.reference_images: dict[str, np.ndarray] = {}
        #: The rotation and the size of each reference image (``reference_geometry``,
        #: vision-design.md section 6.8). ``{}`` for an older result without the record.
        self.reference_geometry: dict[str, dict[str, int]] = {}
        self.movement_status: MovementStatus = MovementStatus("not_run")
        self._lit_watch: dict[CameraId, deque[tuple[int, np.ndarray]]] = {
            "a": deque(maxlen=1),
            "b": deque(maxlen=1),
        }
        #: The light of the two cameras in the same watch flashes (issue #680).
        self._light_watch = LightWatch()
        # Only lit watch frames that arrive while the current calibration state is active go into
        # the presence check: pre-lock empty frames must not clear a newly locked gate.
        self._presence_watch: dict[CameraId, deque[tuple[int, np.ndarray]]] = {
            "a": deque(maxlen=32),
            "b": deque(maxlen=32),
        }
        # The recent `watch` and `state` lines of the controller and the last `watch` `start`
        # line, for link.txt of a calibration record (review F4 of #202).
        self._link_lines: deque[tuple[int, str]] = deque(maxlen=LINK_LINES_KEEP)
        self._watch_start_line: tuple[int, str] | None = None
        self._presence_in_flight = False
        self._move_in_flight = False
        #: The session calibration that waits for calibration frames (protocol 6), or None.
        self._run: _FrameRun | None = None
        #: The start-up of the controller and the number of the last command that a ``cal`` or a
        #: ``calframe`` record told.
        self._last_cal: tuple[int | None, int] = (None, 0)
        #: This state "session calibration" had no calibration frames yet (``light_step``).
        self._frames_open = False
        self._text = ""  # the text of the last event
        self._last_presence_ns = -PRESENCE_INTERVAL_NS  # frame time of the last presence check
        self._last_move_check_ns = 0
        #: The check of the session calibration of a session that the app opened again.
        self.restored_check: SessionCalibrationCheck | None = None
        # The records whose movement check is not settled (issue #411): record number -> the
        # session calibration of the check that waits or runs, or None when the check is done
        # and ``movement.json`` is in the queue of the storage writer.
        self._movement_open: dict[int, str | None] = {}
        self._load_initial_camera_calibration()
        self._restore_session_calibration()

    def _restore_session_calibration(self) -> None:
        """A session that the app opens again: the newest session calibration of the session,
        its reference images and its reference record (join step of #202), so that the
        movement check continues with the same reference."""
        folder = self.core.session.folder
        try:
            scals = load_session_calibrations(folder)
        except Exception:
            log.debug("calibration: session calibrations not read", exc_info=True)
            return
        if not scals:
            return
        scal = scals[-1]
        self.session_calibration = scal
        sc_id = scal.session_calibration_id
        payload = load_session_calibration_payload(folder, sc_id) or {}
        self.reference_geometry = reference_geometry_from_json(payload.get("reference_geometry"))
        try:
            self.reference_images = load_reference_images(folder, sc_id)
        except Exception:
            log.debug("calibration: reference images not read", exc_info=True)
            self.reference_images = {}
        number = payload.get("calibration_number")
        again = payload.get("solved_again")
        if isinstance(again, Mapping):  # a repeated solve: the record of the first one
            number = again.get("frames_calibration_number")
        if isinstance(number, int) and number > 0:
            fix = names.calibration_path(folder, number) / names.FIXTURE_JSON
            try:
                self.fixture_definition = load_fixture_definition(fix)
            except Exception:
                self.fixture_definition = None
        if scal.status != "fail":
            # Not checked yet in this run: the checks of the watch frames and of the shots
            # give the value. A movement that the app found before stays, until the next
            # session calibration.
            moved = movement_found(folder, sc_id)
            self.movement_status = MovementStatus(
                "moved" if moved else "not_run", session_calibration_id=sc_id
            )
        self.restored_check = check_session_calibration(folder, self.calibration_root)

    def _movement_arguments(
        self, current_rotations: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        """The arguments of ``check_movement`` for the reference of this session calibration
        (vision-design.md section 6.8): the rotation and the size of each reference image, the
        current rotation of each camera, and the calibrations for the background region. A
        reference without the record (an older result) has rotation 0 and the size of its
        image."""
        geom = self.reference_geometry
        return {
            "reference_rotations": {c: g["rotation"] for c, g in geom.items()},
            "reference_sizes": {c: (g["width_px"], g["height_px"]) for c, g in geom.items()}
            or None,
            "current_rotations": dict(
                self.frame_rotations() if current_rotations is None else current_rotations
            ),
            "camera_calibration": self.camera_calibration,
            "session_calibration": self.session_calibration,
        }

    def _load_initial_camera_calibration(self) -> None:
        """The active camera calibration at the start. The warnings come with
        ``warn_at_start`` (``Core.start``)."""
        skipped: list[str] = []
        result: CalibrationResult | None = None
        try:
            result = get_active_calibration_result(self.calibration_root, skipped=skipped)
        except Exception as exc:
            log.debug(
                "calibration: failed to load initial active camera calibration", exc_info=True
            )
            self.camera_error = f"The active camera calibration cannot be read: {exc}"
            self._camera_reason = str(exc)
        self.skipped_files = skipped
        self._set_camera_result(result)
        self._link_if_checked()

    def warn_at_start(self) -> None:
        """The warnings about the camera calibration at the start of the session."""
        for text in self.skipped_files:
            self.core.warn("calibration", text)
        if self.camera_error:
            self.core.warn("calibration", self.camera_error)
        elif self.camera_result is None:
            self.core.warn(
                "calibration",
                "No camera calibration stored. Do the step Camera calibration on the page Setup.",
            )
        elif self.camera_problem:
            self.core.warn("calibration", self._problem_warning())
        self._warn_devices()
        if self.restored_check is not None:  # a session that the app opened again
            self.core.warn("calibration", self.restored_check.text)
        if self.state_problem:
            self.core.warn("calibration", self.state_problem)
        elif self.state_restored:
            self.core.warn(
                "calibration",
                "The session calibration state of this session is active (session.json): the "
                "ball gate stays locked. If the fixture is off the mat, push 'Leave calibration "
                "state' on the page Session calibration. If it is on the mat, arm with the watch "
                "flashes on: when the app saw the fixture and then 10 lit watch frames without it "
                "in 2 s, the state ends.",
            )

    def publish(self, text: str = "") -> None:
        sc = self.session_calibration
        result = self.camera_result
        cid = None if result is None else result.calibration_id
        self._text = text
        self.core.emit(
            out.CalibrationStatusEvent(
                t_ns=self.core.clock.now_ns(),
                camera_calibration_id=cid,
                session_cal_active=self.session_cal_active,
                session_calibration_id=None if sc is None else sc.session_calibration_id,
                status=None if sc is None else sc.status,
                distance_m=None if sc is None else sc.distance_m,
                aim_sigma_deg=None if sc is None else sc.aim_sigma_deg,
                level_sigma_deg=None if sc is None else sc.level_sigma_deg,
                level_reference=None if sc is None else sc.level_reference,
                scale_error_ratio=None if sc is None else sc.scale_error_ratio,
                reasons=() if sc is None else sc.reasons,
                movement=self.movement_status.movement,
                text=text,
                camera_optics=None if result is None else result.optics.state,
                camera_problem=self.camera_error or self.camera_problem or "",
                camera_waiting=self.camera_waiting,
                aim_deg=None if sc is None else _angle_deg(sc.R_unit_fixture[:, 0], (1, 0, 0)),
                level_deg=None if sc is None else _angle_deg(sc.R_unit_fixture[:, 2], (0, -1, 0)),
                frames_running=self._session_run is not None,
            )
        )

    def set_state(self, active: bool) -> None:
        run, flashes = self._session_run, False
        if run is not None:
            if active:
                self.publish("A session calibration is in progress.")
                return
            self._end_frame_run(run, "the user ended the state.", solve=False)
            # The app sends nothing. A command that waited in the queue does not go; a command
            # that went can still give frames until its end record.
            flashes = run.phase == "frames" or (
                run.phase == "asked" and (run.answered or self.core.arm.calibration_frames_out)
            )
        self._change_state(bool(active))
        idle = "Session calibration idle."
        self.publish(
            "Session calibration active: ball gate locked."
            if self.session_cal_active
            else f"{idle} {STILL_FLASHES}"
            if flashes
            else idle
        )

    def _change_state(self, active: bool) -> None:
        """Enter or leave the state "session calibration": a new epoch (F5 c), the gate, and
        the state in session.json (F5 b) when it changes."""
        changed = active != self.session_cal_active or self.state_problem is not None
        self.session_cal_active = active
        self._frames_open = active
        self.state_problem = None
        self._state_epoch += 1
        # Review R1-N1: a new epoch has no result and no solve job of its own yet.
        self._state_scal = None
        self._state_cam_cal = None
        self._state_fdef = None
        self._pending_solves.clear()
        self._presence_watch["a"].clear()
        self._presence_watch["b"].clear()
        if not active or changed:
            self._fixture_seen = self._not_seen_told = False
        if active:
            self._state_entered_ns = self.core.clock.now_ns()
            # This state holds the gate now, and its presence check needs the images.
            self.core.board.session_calibration_starts()
        if active and (self.core.tee.gate == "open" or self.core.arm.gate_open_out):
            self.core.arm.ball_absent("session calibration")
        elif not active:
            self.state_restored = False
            self.core.tee._gate_decision()
        if changed:
            session = self.core.session
            utc = self.core.utc_text()
            self.core.write_task(
                "session.json session_calibration_state",
                lambda: update_session_calibration_state(session, active, utc),
            )

    def _set_camera_result(self, result: CalibrationResult | None) -> None:
        """Keep the stored camera calibration and check it against the cameras."""
        self.camera_result = result
        self._camera_values = None
        if result is not None:
            try:
                self._camera_values = result.camera_calibration()
            except CalibrationMismatch:
                self._camera_values = None  # refused or no camera B: check_cameras says it
        self.check_cameras()

    def check_cameras(self) -> None:
        """Compare the rotation and the cameras of the active camera calibration with the
        rotation and the identity of each camera that connected (review I1 of #201, issue
        #422). Sets ``camera_calibration``, ``camera_problem``, ``device_warnings`` and
        ``camera_waiting``; gives no warning (the callers do)."""
        self.camera_calibration = None
        self.camera_problem = None
        self.device_warnings = ()
        self.camera_waiting = False
        result = self.camera_result
        if result is None:
            return
        self._camera_reason = ""
        try:
            devices = self.frame_devices()
            self.camera_calibration = result.camera_calibration(
                self.frame_rotations(), devices=devices
            )
            self.device_warnings = result.check_devices(devices).warnings
            self.camera_waiting = (
                self._linked_id != result.calibration_id
                and len(devices) < 2
                and any(w.code == PORT_OF_OTHER for w in self.device_warnings)
            )
        except CalibrationMismatch as exc:
            # The text of the analysis (CalibrationResult.check_frames), review I1.
            self.camera_problem = (
                f"The camera calibration {result.calibration_id} does not apply to the "
                f"cameras: {exc}"
            )
            self._camera_reason = str(exc)

    def live_camera_state(self) -> CameraState:
        """What the core knows about the cameras and the active camera calibration, and what the
        live analysis cannot read from the files (issue #411)."""
        code = ""
        if self.camera_error:
            code = REASON_CAMERA_CALIBRATION_FILE
        elif self.camera_problem:
            code = REASON_CAMERA_CALIBRATION_MISMATCH
        result = self.camera_result
        store = f"{self.calibration_root}{os.sep}"
        return CameraState(
            rotations=self.frame_rotations(),
            sizes=dict(self._frame_sizes),
            problem_code=code,
            # The user sees the name of the file, not the path of the store.
            problem=self._camera_reason.replace(store, "") if code else "",
            problem_id=result.calibration_id if code and result is not None else None,
            solving=bool(self._solve_inputs) or self._session_run is not None,
        )

    def _problem_warning(self) -> str:
        """The warning of ``camera_problem``, with what the app does."""
        result = self.camera_result
        if result is not None and self._linked_id == result.calibration_id:
            what = (
                "The session was linked to this calibration before: the link stays. For each "
                "record of another rotation or of other cameras the live analysis uses the "
                "nominal calibration (with a warning), and flopshot-analyse gives a failed "
                "result."
            )
        else:
            what = "The app does not use it, and the session is not linked to it."
            scal = self.session_calibration
            if scal is not None and scal.status != "fail":
                what += (
                    f" The shots use the camera calibration {scal.calibration_id} of the session "
                    "calibration."
                )
        return f"{self.camera_problem} {what}"

    def _warn_devices(self) -> None:
        """The warnings about the identity of the cameras, one time each. While the app waits
        for the second camera it does not use the calibration: only the warning with the cause
        comes, and the others come when the calibration is used."""
        result = self.camera_result
        if result is None:
            return
        if self.camera_waiting:
            for w in self.device_warnings:
                key = (result.calibration_id, f"{w.code} (waiting)", w.camera)
                if w.code == PORT_OF_OTHER and key not in self._device_warned:
                    self._device_warned.add(key)
                    self.core.warn(
                        "calibration",
                        "The app waits for the second camera before it uses the calibration "
                        f"{result.calibration_id} (the camera calibration): {w.text}",
                    )
            return
        for w in self.device_warnings:
            key = (result.calibration_id, w.code, w.camera)
            if key not in self._device_warned:
                self._device_warned.add(key)
                self.core.warn(
                    "calibration",
                    f"The camera calibration {result.calibration_id} is used, but {w.text}",
                )

    def on_camera_settings(self) -> None:
        """A camera connected or its settings changed (``Core._write_session_cameras``): the
        check of the rotation and of the cameras again. A new problem gives a warning; the
        session is linked to the calibration when the check passes."""
        before, waited = self.camera_problem, self.camera_waiting
        self.check_cameras()
        if self.camera_problem and self.camera_problem != before:
            self.core.warn("calibration", self._problem_warning())
            self.publish(self.camera_problem)
        elif before and not self.camera_problem and self.camera_result is not None:
            self.publish(
                f"The camera calibration {self.camera_result.calibration_id} applies to the "
                "cameras."
            )
        elif waited != self.camera_waiting:
            self.publish()
        self._warn_devices()
        linked = self._link_if_checked()
        if linked:
            self._follow_camera_calibration()
        if linked or self.camera_problem != before:
            self.core.live_calibration_changed()

    @property
    def solving(self) -> bool:
        """A session calibration is calculated now. Any thread."""
        return bool(self._pending_solves or self._solve_inputs)

    def on_camera_rotation(self) -> None:
        """The rotation of a camera changed (issue #556), after ``on_camera_settings``: the
        images of before do not count, and the UI gets the state again. The calibrations of the
        next record: a calibration of another rotation is not used (``CalibrationResult``)."""
        self.forget_watch_images()
        self.publish(self.camera_problem or "")
        self.core.live_calibration_changed()

    def _link_if_checked(self) -> bool:
        """Write the calibration into session.json (``calibration_id``) when at least one
        camera reported its rotation and the calibration applies (review I1 of #201). When the
        first camera is on the USB port of the other camera, it waits for the second camera:
        then the check knows if the two cameras are exchanged (issue #422). True if it gave
        the write to the storage writer."""
        cal = self.camera_calibration
        if cal is None or not self.frame_rotations() or self._linked_id == cal.calibration_id:
            return False
        if self.camera_waiting:
            return False
        cid = cal.calibration_id
        self._linked_id = cid
        session = self.core.session
        self.core.write_task(
            "session.json calibration_id",
            lambda: update_session_calibration_info(session, cid),
        )
        return True

    def frame_rotations(self) -> dict[str, int]:
        """The rotation of each camera that the camera layer reported (shot-record-format.md
        section 5.4). Settings without the field, and a camera that connected without
        settings, give 0, as the analysis does (review I8 of #201). A camera that did not
        connect is not here."""
        return {
            c: int((s or {}).get("rotation") or 0)
            for c, s in self.core._camera_settings.items()
            if s is None or isinstance(s, Mapping)
        }

    def keep_device(self, camera: str, device: CameraDevice | None) -> bool:
        """Keep the device of a "connected" event for the check of the cameras. True: another
        device than before (issue #422, review of #448). A device is only at one camera: when
        the other camera is not connected and had this device, its old device is not known any
        more until it connects again."""
        now = device_identity(device)
        other = "b" if camera == "a" else "a"
        old = device_identity(self._devices.get(other))
        if (
            now is not None
            and old is not None
            and now.same_device(old)
            and not self.core.camera_connected[other]
        ):
            del self._devices[other]
        changed = camera not in self._devices or device_identity(self._devices[camera]) != now
        self._devices[camera] = device
        return changed

    def frame_devices(self) -> dict[str, CameraIdentity | None]:
        """The identity of each camera at its last connect (None: it reported no identity). A
        camera that did not connect is not here."""
        return {c: device_identity(d) for c, d in self._devices.items()}

    def checked_camera_calibration(
        self, sizes: Mapping[str, tuple[int, int]]
    ) -> CameraCalibration | None:
        """The camera calibration for frames of these sizes ``(width, height)`` and of the
        present rotation and identity of each camera. Raises ``CalibrationMismatch`` if the
        calibration was made with another rotation, image size or camera."""
        if self.camera_result is None:
            return None
        return self.camera_result.camera_calibration(
            self.frame_rotations(), sizes, self.frame_devices()
        )

    def reload_camera_calibration(self, calibration_id: str | None = None) -> None:
        """Read the camera calibration again (``calibration_id``, else the active one), for
        example after the calibration window made one active. The rotation check runs; the
        session is linked to the calibration only if it applies (review I1 of #201). Then the
        live analysis tells the calibration of the next shot again (issue #411). A session
        calibration that applies is solved again with the new camera calibration."""
        self._reload_camera_calibration(calibration_id)
        self._follow_camera_calibration()
        self.core.live_calibration_changed()

    def _reload_camera_calibration(self, calibration_id: str | None) -> None:
        skipped: list[str] = []
        try:
            if calibration_id:
                result = load_calibration_result(calibration_id, self.calibration_root)
            else:
                result = get_active_calibration_result(self.calibration_root, skipped=skipped)
        except Exception as exc:
            if calibration_id:
                # The calibration that was in use stays in use.
                text = f"The camera calibration {calibration_id} cannot be read: {exc}"
            else:
                text = f"The active camera calibration cannot be read: {exc}"
                self.camera_error = text
                self._camera_reason = str(exc)
                self._set_camera_result(None)
            self.core.warn("calibration", text)
            self.publish(text)
            return
        for text in skipped:
            self.core.warn("calibration", text)
        self.camera_error = None
        self._set_camera_result(result)
        if result is None:
            self.publish("No camera calibration stored.")
            return
        if self.camera_problem:
            self.core.warn("calibration", self._problem_warning())
            self.publish(self.camera_problem)
            return
        self._warn_devices()
        self._link_if_checked()
        self.publish(f"Camera calibration {result.calibration_id} selected.")

    def fixture_file(self, command: cmd.RunSessionCalibration | None = None) -> Path:
        """The fixture definition file: that of the command, else ``fixture.json`` in the
        calibration store (calibration.md section 10.1)."""
        if command is not None and command.fixture_path:
            return Path(command.fixture_path)
        return default_fixture_file(self.calibration_root)

    def _fixture_definition(
        self, command: cmd.RunSessionCalibration
    ) -> tuple[FixtureDefinition | None, bool]:
        """The fixture definition for a session calibration and True, or ``(None, True)``
        when there is no file, or ``(None, False)`` after an error for a file that is not
        valid (a refusal before the gate lock).

        No file: the owner decision of 13 December 2026 (spec section 14.3): the session
        calibration continues, writes its calibration record, and the fixture solver gives
        the fail ``no_fixture_definition``, as each other fail. The example definition of the
        spec is never used in its place (review F1 of #202)."""
        path = self.fixture_file(command)
        try:
            fdef = load_fixture_definition(path)
        except Exception as exc:
            text = (
                f"Session calibration not started: the fixture definition {path} is not "
                f"valid: {exc}"
            )
            self.core.error("calibration", text)
            self.publish(text)
            return None, False
        return fdef, True

    def _warn_no_fixture(self, command: cmd.RunSessionCalibration) -> None:
        text = (
            "Session calibration fails: no_fixture_definition. There is no fixture definition "
            f"at {self.fixture_file(command)}. Select the fixture definition file of your "
            "fixture on the page Session calibration (calibration-fixture-spec.md section 13), "
            "then do the session calibration again."
        )
        self.core.warn("calibration", text)
        self.publish(text)

    def run_session_calibration(self, command: cmd.RunSessionCalibration) -> None:
        if self._session_run is not None:
            self._refuse("Session calibration not started: a session calibration is in progress.")
            return
        if not self._session_calibration_started(command):
            # The arm that ``ArmForCalibration`` started for it ends (issue #614).
            why = "the session calibration did not start."
            self.core.light.end_step("session_calibration", why)

    def _session_calibration_started(self, command: cmd.RunSessionCalibration) -> bool:
        if self.core.board.in_use:
            self._refuse(
                "Session calibration not started: the camera calibration takes pictures of the "
                "board. End it first."
            )
            return False
        if command.frames_a is None or command.frames_b is None:
            reason = self.core.board.restore_reason
            if reason:
                self._refuse(f"Session calibration not started: {_lower(reason)}")
                return False
        if command.camera_calibration_id:
            self._reload_camera_calibration(command.camera_calibration_id)
        started = self._run_session_calibration(command)
        if command.camera_calibration_id:
            if not started:  # a new camera calibration, but no new session calibration
                self._follow_camera_calibration()
            self.core.live_calibration_changed()
        return started

    def _run_session_calibration(self, command: cmd.RunSessionCalibration) -> bool:
        """True if the solve job started, or if the calibration frames started (their end
        starts the solve job, or does the steps after a refusal: ``_end_without_solve``). False
        after a refusal."""
        # Review I3 of #201: the rotation check before the ball gate is locked, so that a
        # rotation mismatch does not lock the gate. The image size is checked below, with the
        # frames.
        self.check_cameras()
        if self.camera_problem:
            text = f"Session calibration not started. {self._problem_warning()}"
            self.core.warn("calibration", text)
            self.publish(text)
            return False
        cam_cal = self.camera_calibration
        if cam_cal is None:
            self.core.warn(
                "calibration",
                self.camera_error or "No camera calibration exists. Do camera calibration first.",
            )
            self.publish(self.camera_error or "No camera calibration exists.")
            return False
        fdef, fixture_ok = self._fixture_definition(command)
        if not fixture_ok:
            return False

        if command.frames_a is None or command.frames_b is None:
            return self._start_frame_run(command, cam_cal, fdef)

        # Review F6 of #202: each check that can refuse runs before the ball gate is locked.
        # A refusal leaves the state of the gate as it was.
        now_ns = self.core.clock.now_ns()
        # The frames of the command are for the tests and the tools: their times are not known.
        fa, fb = (
            [im for item in items if (im := _decode_payload_u8(item)) is not None]
            for items in (command.frames_a, command.frames_b)
        )
        if not fa or not fb:
            text = "Session calibration not started: the images of the command cannot be read."
            self.core.warn("calibration", text)
            self.publish(text)
            return False

        try:
            sizes = {"a": fa[0].shape[1::-1], "b": fb[0].shape[1::-1]}
            cam_cal = self.checked_camera_calibration(sizes) or cam_cal
        except CalibrationMismatch as exc:
            text = (
                f"The camera calibration {cam_cal.calibration_id} does not apply to these "
                f"frames: {exc}"
            )
            self.core.warn("calibration", text)
            self.publish(text)
            return False

        # All checks passed: the fixture is on the mat. The ball gate stays closed until the
        # presence check gives "absent" (spec section 14.6). Without a fixture definition the
        # result is the fail no_fixture_definition; the gate does the same as for each other
        # fail: it stays locked until the fixture is not in the image, or until the user
        # leaves the state with the button of the calibration window (owner decision of
        # 13 December 2026). The gate never opens earlier than before.
        cal_num = self._allocate()
        if cal_num is None:
            return False
        # Review R1-N1: a new epoch for this session calibration (also when the state was
        # active already). No presence result is used until the solve job of this epoch ends.
        self.set_state(True)
        self._pending_solves.add(cal_num)
        if fdef is None:
            self._warn_no_fixture(command)
        cam_records: dict[str, CameraRecord] = {}
        for cam_name, images in (("a", fa), ("b", fb)):
            frame_recs = [
                FrameRecord(
                    frame=idx,
                    status="ok",
                    encoding=names.PNG_GRAY8,
                    width=img.shape[1],
                    height=img.shape[0],
                    image=img,
                )
                for idx, img in enumerate(images)
            ]
            cam_records[cam_name] = CameraRecord("ok", self._device(cam_name), frame_recs)
        created_dt = datetime.now(UTC)
        self._write_record(
            command, cal_num, created_dt, created_dt, cam_cal, fdef, cam_records, now_ns
        )
        self._frames_open = False
        self._submit_solve(
            _SolveInput(
                frames={"a": fa, "b": fb},
                sizes=sizes,
                fixture=fdef,
                level_reference=command.level_reference,
                rotations=self.frame_rotations(),
                record_number=cal_num,
                epoch=self._state_epoch,
            ),
            cam_cal,
            cal_num,
            created_dt,
        )
        return True

    def _device(self, camera: str) -> CameraDevice:
        return self._devices.get(camera) or CameraDevice(None, None, None)

    def _allocate(self) -> int | None:
        """The number (and the folder) of a new calibration record, or None after an error.

        Review F3 of #202: the identifier comes from the calibration number, which the core
        allocates here on its thread (never used again in the session), not from a scan for
        the files that the solve job writes later. Review R1-N4: the allocation (a folder on
        the disk) comes before the lock; a disk error refuses and leaves the gate as it was."""
        try:
            return self.core.session.allocate_calibration()
        except Exception as exc:
            text = (
                "Session calibration not started: the calibration record cannot be made in "
                f"the session folder ({error_cause(exc)}). Look at the disk and the "
                "session folder."
            )
            self.core.error("calibration", text)
            self.publish(text)
            return None

    def _write_record(
        self,
        command: cmd.RunSessionCalibration,
        cal_num: int,
        start_dt: datetime,
        created_dt: datetime,
        cam_cal: CameraCalibration,
        fdef: FixtureDefinition | None,
        cameras: dict[str, CameraRecord],
        first_ns: int,
        status: str = "ok",
        error: str | None = None,
        started: tuple[dict[str, Any], ClockRelation | None] | None = None,
    ) -> None:
        """``started``: the ``hello`` and the clock relation of the start-up of the controller
        that made the frames (None: those of now)."""
        if started is not None:
            controller, relation = started
        else:
            hello, relation = self.core.hello, self.core.relation(self.core.boot_id)
            controller = self.core.session.info.controller if hello is None else dict(hello.raw)
        cal_record = CalibrationRecord(
            number=cal_num,
            session_calibration_id=session_calibration_id_for(cal_num, start_dt),
            session_id=self.core.session_id,
            start_utc=_iso_utc(start_dt),
            created_utc=_iso_utc(created_dt),
            app=self.core.app,
            controller=controller,
            clock=None
            if relation is None
            else ClockInfo.from_relation(relation, self.core.clock_for_records()),
            calibration_id=cam_cal.calibration_id,
            fixture_id="" if fdef is None else fdef.fixture_id,
            level_reference=command.level_reference,
            cameras=cameras,
            controller_settings=dict(self.core.controller_settings)
            if self.core.controller_settings
            else None,
            camera_settings=dict(self.core._camera_settings),
            status=status,
            error=error,
            fixture_data={} if fdef is None else fdef.data,
            link_lines=self._record_link_lines(first_ns),
        )
        try:
            self.core._writer.submit(cal_record)
        except Exception as exc:
            self.core.error("storage", f"calibration {cal_num} not given to the writer: {exc}")

    def _submit_solve(
        self, given: _SolveInput, cam_cal: CameraCalibration, cal_num: int, created: datetime
    ) -> None:
        """Start the solve job of the session calibration ``cal_num``: it solves the fixture
        and writes the result file and the reference images. ``on_job`` gets the result."""
        self._solve_inputs[cal_num] = given
        session_folder = self.core.session.folder
        sc_id = session_calibration_id_for(cal_num, created)
        fdef = given.fixture

        def job() -> tuple[
            FixtureSolveResult, int, FixtureDefinition | None, dict[str, Any], CameraCalibration
        ]:
            images = [
                [im for p in given.frames[c] if (im := _decode_payload_u8(p)) is not None]
                for c in CAMERA_IDS
            ]
            if not images[0] or not images[1]:
                raise ValueError("the images of the calibration frames cannot be read")
            res = solve_fixture(
                images[0],
                images[1],
                cam_cal,
                fdef,
                session_calibration_id=sc_id,
                created_utc=created,
                level_reference=given.level_reference,
            )
            # The rotation and the size of each reference image, with the reference
            # (vision-design.md section 6.8): the movement check compares them.
            geom = reference_geometry(res.reference_images, given.rotations)
            save_session_calibration(
                session_folder,
                res.calibration,
                reference_images=res.reference_images,
                calibration_number=cal_num,
                extra={**res.result_fields(fdef), "reference_geometry": geom, **given.extra},
                update_session_json=False,
            )
            return res, cal_num, fdef, geom, cam_cal

        def job_of_epoch() -> tuple[int, int, Any]:
            """The epoch and the number go back to the core also when the solve fails, so
            that the core knows that the solve job of the epoch ended (review R1-N1)."""
            try:
                return given.epoch, cal_num, job()
            except Exception as exc:  # the core gives the error
                log.exception("calibration: the solve job of calibration %s failed", cal_num)
                return given.epoch, cal_num, exc

        self.core._calibration_jobs.submit(TAG_CAL_SOLVE, job_of_epoch)

    # ================================================================== calibration frames

    @property
    def _session_run(self) -> _SessionRun | None:
        """The run of a session calibration (not of the camera calibration), or None."""
        return self._run if isinstance(self._run, _SessionRun) else None

    @property
    def light_step(self) -> bool:
        """The step "session calibration" needs light (issue #614): from the command that enters its
        state until its calibration frames end, with a result or not. Not after a restart of the
        app: the user did not start a step then. Any thread."""
        return self.session_cal_active and self._frames_open

    @property
    def frames_wanted(self) -> bool:
        """The command for the calibration frames can go now: a session calibration waits for
        them. The arm manager asks it just before the send (any thread)."""
        run = self._run
        return run is not None and run.phase == "asked"

    def _refuse(self, text: str) -> None:
        self.core.warn("calibration", text)
        self.publish(text)

    def _start_frame_run(
        self,
        command: cmd.RunSessionCalibration,
        cam_cal: CameraCalibration,
        fdef: FixtureDefinition | None,
    ) -> bool:
        """Issue #79: the session calibration with the calibration frames of the controller
        (protocol 6). It never arms, never extends the arm time and never opens the gate. False
        after a refusal; True: it started."""
        arm = self.core.arm
        reason = arm.calibration_reason()
        modes = self.core.session_camera_modes
        # Without ``has_calibration_frames`` the reason is the firmware or the link.
        if arm.has_calibration_frames and any(modes.get(c) != "stream" for c in CAMERA_IDS):
            reason = NEEDS_STREAM
        if reason:
            self._refuse(f"Session calibration not started: {_lower(reason)}")
            return False
        cal_num = self._allocate()
        if cal_num is None:
            return False
        self.set_state(True)  # the lock of the gate; ``ball absent`` if it is open
        self._pending_solves.add(cal_num)  # no presence check during the frames
        if fdef is None:
            self._warn_no_fixture(command)
        now = self.core.clock.now_ns()
        self._run = _SessionRun(
            count=CAL_FRAMES,
            command=command,
            camera_calibration=cam_cal,
            fixture=fdef,
            number=cal_num,
            start_dt=datetime.now(UTC),
            **self._run_start(now),
        )
        self.publish(self._text)  # ``frames_running``
        self.poll()
        return True

    def _run_start(self, now: int) -> dict[str, Any]:
        """The fields of a run that tell the arm and the start-up of the controller."""
        arm = self.core.arm
        return {
            "boot_id": self.core.boot_id,
            "arm_no": arm.arm_no,
            "stop_no": arm.stop_no,
            "started_ns": now,
            "deadline_ns": now + GATE_WAIT_NS,
            "hello": {} if self.core.hello is None else dict(self.core.hello.raw),
            "relation": self.core.relation(self.core.boot_id),
        }

    def board_flash(self, done: Callable[[BoardFlash], None]) -> bool:
        """One flash sequence for the camera calibration (issue #528), with the same rules and the
        same selection of the lit frames as a session calibration. ``done`` gets the result (core
        thread). False: calibration frames are in work already. It does not change the state
        "session calibration"; the caller holds the ball gate closed."""
        if self._run is not None:
            return False
        self._run = _BoardRun(count=1, done=done, **self._run_start(self.core.clock.now_ns()))
        self.poll()
        return True

    @property
    def frames_in_work(self) -> bool:
        """Calibration frames are in work (of a session or of the camera calibration)."""
        return self._run is not None

    def drop_board_flash(self) -> None:
        """The camera calibration does not wait for its flash sequence any more."""
        if isinstance(self._run, _BoardRun):
            self._run = None
            self.core.arm.drop_calibration_frames()

    def forget_watch_images(self) -> None:
        """A person held the board in front of the cameras: the images of the watch flashes until
        now tell nothing about the fixture or about a movement of the unit."""
        for images in (*self._presence_watch.values(), *self._lit_watch.values()):
            images.clear()
        self._state_entered_ns = max(self._state_entered_ns, self.core.clock.now_ns())

    def poll(self) -> None:
        """The next step of the calibration frames: each tick and record. An error ends the
        calibration (it must not stay in progress)."""
        run = self._run
        if run is None:
            return
        try:
            self._step(run, self.core.clock.now_ns())
        except Exception as exc:
            log.exception("calibration: error with the calibration frames")
            self._run = None
            self.core.arm.drop_calibration_frames()
            if not isinstance(run, _SessionRun):
                run.done(BoardFlash({}, {}, f"{type(exc).__name__}: {exc}"))
                return
            self._frames_open = False
            self._pending_solves.discard(run.number)
            text = f"Session calibration #{run.number} not done: {type(exc).__name__}: {exc}"
            self.core.error("calibration", text)
            self.publish(text)
            self._end_without_solve()

    def _end_without_solve(self) -> None:
        """The calibration frames started, but no solve job came of them. The same steps as after
        a refusal or an error of the solve job: a camera calibration that was selected before or
        during the frames gets its repeated solve, and the live analysis gets the state."""
        if self.core.ending:
            return
        self._follow_camera_calibration()
        self.core.live_calibration_changed()

    def _step(self, run: _FrameRun, now: int) -> None:
        arm = self.core.arm
        reason = self._abort_reason(run)
        if reason:
            self._end_frame_run(run, reason, solve=False)
            return
        if run.phase == "gate":
            closed = not self.core.tee.calibration_frames_reason(True)
            if closed and not arm.gate_open_out and not arm.gate_close_out:
                # The arm set ``camera_sync`` for the cameras in stream mode (``tee_fw``).
                run.phase, run.deadline_ns = "asked", now + START_WAIT_NS
                reason = arm.calibration_frames(run.count)
                if reason:
                    self._end_frame_run(run, reason, solve=False)
                elif isinstance(run, _SessionRun):
                    self.publish(
                        f"{CAL_FRAMES} calibration frames with calibration flashes requested."
                    )
            elif now >= run.deadline_ns:
                self._end_frame_run(run, "the ball gate did not close.", solve=False)
        elif run.phase == "asked":
            if not arm.calibration_frames_out and not run.answered:
                reason = "the command for the calibration frames was not sent."
                self._end_frame_run(run, reason, solve=False)
            elif now >= run.deadline_ns:
                reason = "the controller did not start the calibration frames in 2 s."
                if run.start_lost:
                    reason = (
                        "the start record of the calibration frames was lost, so the app cannot "
                        "use the frames. The command possibly ran: it used a part of the limit of "
                        "16 calibration sequences in 60 s."
                    )
                self._end_frame_run(run, reason, solve=False)
        else:
            self._take_frames(run, now)
            if run.end is None:
                if now >= run.deadline_ns:
                    reason = "the calibration frames did not end in the time limit."
                    self._end_frame_run(run, reason, solve=True)
            elif now >= run.deadline_ns or (now >= run.settle_ns and run.collected):
                reason = _lower(run.end.reason or "")
                if run.end.reason == END_LATE:
                    reason = f"{reason} {LATE_CAUSES}"
                self._end_frame_run(run, reason, solve=True)

    def _abort_reason(self, run: _FrameRun) -> str:
        """Why the session calibration ends without a result (empty: it continues)."""
        core, arm = self.core, self.core.arm
        if core.ending:
            return "the session ended."
        if run.end is not None and run.end.reason is None:
            return ""  # the controller gave the frames: only images can still come
        if core.boot_id != run.boot_id:
            return "the controller restarted."
        if arm.fault_active:
            return "a fault occurred."
        if arm.tee_stopped:
            return "the tee watcher stopped the strobe."
        if not core.link_ready:
            return "the link to the controller was lost."
        if arm.stop_no != run.stop_no or arm.stop_pending:
            return STOPPED_TEXT
        if arm.arm_no != run.arm_no or arm.controller != "armed" or not arm.owned:
            text = "" if run.end is None else run.end.reason
            return _lower(text or "the strobe is not armed any more.")
        if run.end is not None and run.end.reason not in ARM_CONTINUES:
            # The ``state`` record ``idle`` can be late or lost: the end record tells the cause.
            return _lower(run.end.reason or "the frames ended, and no reason came.")
        return ""

    def on_command_done(self, done: JobDone) -> None:
        """The answer to the command for the calibration frames. A lost answer is no failure:
        the ``cal`` records tell what the controller does, in the time limit."""
        run = self._run
        if run is None or run.phase == "gate":
            return
        run.answered = True
        reply = done.result
        if isinstance(done.error, NOT_SENT_ERRORS):
            self._end_frame_run(run, _lower(str(done.error)), solve=False)
        elif done.error is not None:
            self.core.info("calibration", f"No answer for the calibration frames: {done.error}")
        elif isinstance(reply, Reply) and not reply.ok:
            self._end_frame_run(run, f"the controller answered: {reply.text}", solve=False)
        self.poll()

    def on_cal(self, rec: Cal | CalFrame) -> None:
        """A ``cal`` or ``calframe`` record (``Core._on_line``)."""
        boot, last = self._last_cal
        last = last if boot == self.core.boot_id else 0
        new = rec.cal is not None and rec.cal > last
        self._last_cal = self.core.boot_id, max(last, rec.cal or 0)
        run = self._run
        if run is None or self._abort_reason(run):
            self.poll()
            return
        if new and run.phase == "asked":
            # The frames of a command are never used without its start record.
            run.start_lost = isinstance(rec, CalFrame) or (rec.ev == "end" and bool(rec.frames))
        now = self.core.clock.now_ns()
        if isinstance(rec, CalFrame):
            index = rec.frame
            of_run = run.phase == "frames" and rec.cal == run.cal
            if of_run and index is not None and 0 <= index < run.count:
                run.slots.setdefault(index, _FrameSlot(rec))
        elif rec.ev == "start" and run.phase == "asked" and rec.cal is not None:
            run.phase, run.cal = "frames", rec.cal
            if rec.period_us is not None and rec.period_us > 0:
                run.period_ns = rec.period_us * 1000
            run.deadline_ns = now + run.count * run.period_ns + FRAMES_EXTRA_NS
        elif rec.ev == "end" and run.phase == "frames" and rec.cal == run.cal:
            run.phase, run.end = "end", rec
            run.deadline_ns = now + LAST_FRAME_WAIT_NS
            # After an early end, the record of a stop, a fault or a disarm can follow.
            run.settle_ns = now + (END_SETTLE_NS if rec.reason else 0)
        elif rec.ev == "end" and run.phase == "asked" and rec.frames == 0:
            # The state changed after the ack: no start record (controller link 11.3).
            self._end_frame_run(run, _lower(rec.reason or "no frame."), solve=False)
        self.poll()

    # ----- the pictures

    def _take_frames(self, run: _FrameRun, now: int) -> None:
        """The stream frames of each calibration frame. The cameras are not synchronized with the
        flashes, thus the flashes of one sequence are in two or three frames, and the app uses the
        brightest one. The time window is only a rough one (from the camera trigger of the record
        to ``stream_delay_max_ms`` after the last flash, and not after the next camera trigger).
        The window of sequence 0 can also have the frame of a watch flash that came just before
        the sequence. That has no bad effect: the fixture does not move, thus that frame shows
        the same fixture, and the frames of the sequence are brighter. For the camera calibration
        the window is longer (``BOARD_DELAY_NS``), and it gets all the lit frames."""
        relation = self.core.relation(run.boot_id)
        if relation is None:
            return
        margin = round(self.core.config.frame_delivery_margin_s * 1e9)
        delay = round(self.core.config.stream_delay_max_ms * 1e6)
        if isinstance(run, _BoardRun):
            delay = BOARD_DELAY_NS
        for index in sorted(run.slots):
            slot = run.slots[index]
            rec = slot.rec
            if rec.camera_us is None or not rec.flash_us or rec.flash_error:
                slot.picked = dict.fromkeys(CAMERA_IDS)
                continue
            start = relation.to_app_ns(rec.camera_us)
            end = min(relation.to_app_ns(rec.flash_us[-1]) + delay, start + run.period_ns - 1)
            for camera in CAMERA_IDS:
                if camera in slot.picked:
                    continue
                # The ring drops its oldest frames first: keep them from the first call on. The
                # level of a JPEG frame takes approximately 2 ms: each tick does only new frames.
                kept = slot.stream.setdefault(camera, {})
                for frame in self.core.frames.between(camera, start - CLOCK_EARLY_NS, end):
                    if frame.sequence not in kept and light_from(frame, start):
                        kept[frame.sequence] = frame, mean_level(frame.payload)
                if now >= end + margin:
                    self._pick(slot, camera)

    def _pick(self, slot: _FrameSlot, camera: CameraId) -> None:
        """The brightest frame of the window, if it has clearly the light of flashes (the light
        measure of the shots, ``flopshot.core.stream``)."""
        found = sorted(slot.stream.pop(camera).values(), key=lambda item: item[0].t_ns)
        frames, levels = [f for f, _ in found], [level for _, level in found]
        above, lit = brightness(range(len(frames)), levels)
        slot.picked[camera], slot.seen[camera] = None, len(frames)
        if frames:
            best = int(above.argmax())
            slot.above[camera] = float(above[best])
            if lit[best] and above[best] >= CAL_LIGHT_MIN:
                slot.picked[camera], slot.levels[camera] = frames[best], levels[best] or 0.0
                order = sorted(np.flatnonzero(lit), key=lambda k: -above[k])
                slot.lit[camera] = [frames[k] for k in order]
                self._frame_sizes[camera] = (frames[best].width, frames[best].height)

    def _end_frame_run(self, run: _FrameRun, reason: str, *, solve: bool) -> None:
        """The end in each case: the calibration record, and the solve job if ``solve`` and each
        camera has ``CAL_FRAMES_MIN`` good pictures or more. The solver uses the mean of the
        pictures of each camera, thus the two cameras can have different numbers of them.
        ``reason``: why it ended early (empty: it did not)."""
        self._run = None
        self.core.arm.drop_calibration_frames()  # a queued command does not go
        if not isinstance(run, _SessionRun):
            assert isinstance(run, _BoardRun)
            slot = run.slots.get(0)
            problems_of = {c: "" if slot is None else slot.problem(c) for c in CAMERA_IDS}
            lit_frames = {} if slot is None else {c: f for c, f in slot.lit.items() if f}
            run.done(BoardFlash(lit_frames, problems_of, reason))
            return
        self._frames_open = False  # the step needs no more light, with a result or not
        problems = [reason] if reason else []
        good = {c: run.good(c) for c in CAMERA_IDS}
        fewest = min(len(frames) for frames in good.values())
        if solve and fewest < CAL_FRAMES:
            problems.append(
                f"Good pictures: {len(good['a'])} of {CAL_FRAMES} of camera A, {len(good['b'])} of "
                f"{CAL_FRAMES} of camera B."
            )
            problems += next(
                (
                    [f"Frame {k}: {text}"]
                    for k, s in sorted(run.slots.items())
                    for c in CAMERA_IDS
                    if (text := s.problem(c))
                ),
                [],
            )
            if fewest < CAL_FRAMES_MIN:
                problems.append(f"Each camera needs {CAL_FRAMES_MIN} or more.")
                if any(s.rec.flash_us for s in run.slots.values()):
                    problems.append(NO_LIGHT_CAUSES)
                solve = False
        cam_cal = run.camera_calibration
        if solve:
            sizes = {c: (good[c][0].width, good[c][0].height) for c in CAMERA_IDS}
            try:
                cam_cal = self.checked_camera_calibration(dict(sizes)) or cam_cal
            except CalibrationMismatch as exc:
                problems.append(
                    f"The camera calibration {cam_cal.calibration_id} does not apply to these "
                    f"frames: {exc}"
                )
                solve = False
        error = " ".join(problems) or None
        status = "ok" if error is None else "partial" if any(good.values()) else "failed"
        self._write_record(
            run.command,
            run.number,
            run.start_dt,
            datetime.now(UTC),
            cam_cal,
            run.fixture,
            {c: self._camera_record(run, c) for c in CAMERA_IDS},
            run.started_ns,
            status,
            error,
            (run.hello, self.core.relation(run.boot_id) or run.relation),
        )
        if not solve:
            self._pending_solves.discard(run.number)
            self._refuse(f"Session calibration #{run.number} not done: {error}")
            self._end_without_solve()
            return
        text = f"Session calibration #{run.number}"
        if error is None:
            self.core.info("calibration", f"{text}: {CAL_FRAMES} good pictures of each camera.")
        else:
            self.core.warn("calibration", f"{text}: {error}")
        self.publish("The pictures of the fixture are complete: the app calculates the result.")
        self._submit_solve(
            _SolveInput(
                frames={c: [f.payload for f in good[c]] for c in CAMERA_IDS},
                sizes=dict(sizes),
                fixture=run.fixture,
                level_reference=run.command.level_reference,
                rotations=self.frame_rotations(),
                record_number=run.number,
                epoch=self._state_epoch,
            ),
            cam_cal,
            run.number,
            run.start_dt,
        )

    def _camera_record(self, run: _SessionRun, camera: CameraId) -> CameraRecord:
        """The pictures of a camera for the calibration record: one for each calibration frame."""
        clock, relation = self.core.clock, self.core.relation(run.boot_id)
        records: list[FrameRecord] = []
        triggered = 0 if run.end is None else run.end.frames or 0
        count = min(CAL_FRAMES, max([triggered, *(k + 1 for k in run.slots)]))
        for index in range(count):
            slot = run.slots.get(index)
            if slot is None:
                error = "the controller record of this frame did not come"
                records.append(FrameRecord(index, "missing", error=error))
                continue
            us, frame = slot.rec.camera_us, slot.picked.get(camera)
            trigger_ns = None if us is None or relation is None else relation.to_app_ns(us)
            record = FrameRecord(
                index,
                "missing" if frame is None else "ok",
                trigger_us=us,
                trigger_utc=None if trigger_ns is None else self.core.utc_text(trigger_ns),
                flash_us=list(slot.rec.flash_us),
                error=None if frame is not None else slot.problem(camera).rstrip("."),
            )
            if frame is not None:
                record.encoding, record.image = frame.encoding, frame.payload
                record.width, record.height = frame.width, frame.height
                record.frame_utc = self.core.utc_text(arrival_ns(frame))
                if clocked(frame):
                    record.frame_time_utc = self.core.utc_text(frame.t_ns)
                    record.frame_time_source = frame.time_source
                if trigger_ns is not None:
                    record.frame_delay_ms = delay_ms(
                        clock.utc_us(arrival_ns(frame)), clock.utc_us(trigger_ns)
                    )
                record.level = round(slot.levels[camera], 2)
            records.append(record)
        ok = sum(r.status == "ok" for r in records)
        status = "missing" if not ok else "ok" if ok == len(records) else "partial"
        error = None if status == "ok" else f"{len(records) - ok} of {len(records)} frames missing"
        if not records:
            error = "no calibration frame was made"
        return CameraRecord(status, self._device(camera), records, error)

    def on_controller(self) -> None:
        """The link is ready or lost, or the controller restarted: calibration frames that run
        end."""
        self.poll()
        self.publish(self._text)  # the last message stays

    # ------------------------------------------ a new camera calibration (issue #411)

    def _follow_camera_calibration(self) -> None:
        """The session is linked to a camera calibration that is not that of the session
        calibration that applies: solve the session calibration again from its frames, with the
        new camera calibration (owner decision of 25 December 2026). The result is a new session
        calibration, which applies to the next shots by the usual rule (vision-design.md section
        11.1). Until then the shots use the earlier pair.

        No solve, but a warning, when the frames cannot be used. The live analysis then shows it
        too (``REASON_SESSION_CALIBRATION_OLD_CAMERA``), from the files. The state "session
        calibration" and the ball gate do not change here."""
        camera, scal = self.camera_calibration, self.session_calibration
        if (
            camera is None  # no calibration, or it has a problem (its warning tells it)
            or self._linked_id != camera.calibration_id  # no camera is connected yet
            or scal is None
            or scal.status == "fail"
            or scal.calibration_id == camera.calibration_id
        ):
            return
        if self._solve_inputs or self._session_run is not None:
            # Two solves never run for this. ``on_job`` calls again when the solve ended, and
            # ``_end_without_solve`` when the calibration frames gave no solve.
            self.core.info(
                "calibration",
                "A session calibration is in work. The app uses the camera calibration "
                f"{camera.calibration_id} for it after that.",
            )
            return
        given = self._solved_input
        if self.movement_status.movement == "moved":
            self._not_solved_again("the unit moved after the session calibration")
            return
        if given is None:
            self._not_solved_again("the app does not have the frames of it in the memory")
            return
        assert self.camera_result is not None
        try:
            camera = self.camera_result.camera_calibration(given.rotations, given.sizes)
        except CalibrationMismatch as exc:
            self._not_solved_again(f"the new one does not apply to its frames: {exc}")
            return
        try:
            cal_num = self.core.session.allocate_calibration()
        except Exception as exc:
            self._not_solved_again(
                f"no new number in the session folder ({type(exc).__name__}: {exc})"
            )
            return
        if given.epoch == self._state_epoch:
            # The fixture is possibly still on the mat: no presence result until the end.
            self._pending_solves.add(cal_num)
        # No second calibration record: the result names the record that has the frames.
        note = {
            "reason": SOLVED_AGAIN_CAMERA,
            "session_calibration_id": scal.session_calibration_id,
            "calibration_id": scal.calibration_id,
            "new_calibration_id": camera.calibration_id,
            "frames_calibration_number": given.record_number,
        }
        self._submit_solve(replace(given, solved_again=note), camera, cal_num, datetime.now(UTC))
        text = (
            f"The camera calibration changed to {camera.calibration_id}: the app solves the "
            f"session calibration {scal.session_calibration_id} again with it."
        )
        self.core.info("calibration", text)
        self.publish(text)

    def _not_solved_again(self, reason: str) -> None:
        """The warning: the session calibration keeps its earlier camera calibration."""
        scal = self.session_calibration
        assert scal is not None
        text = (
            "The session calibration was made with another camera calibration "
            f"({scal.calibration_id}), and the app cannot solve it again: "
            f"{reason.rstrip('.')}. The shots still use that camera calibration. Do the session "
            "calibration again."
        )
        self.core.warn("calibration", text)
        self.publish(text)

    def mark_record(self, record: Any) -> None:
        """Issue #76 (review F12 of #202): a shot or missed-shot record gets the field
        ``calibration_id``, the camera calibration that the session is linked to
        (``session.json``), when there is one (shot-record-format.md sections 5.1 and 8)."""
        cid = self._linked_id
        extra = getattr(record, "extra", None)
        if cid and isinstance(extra, dict):
            extra.setdefault("calibration_id", cid)

    def on_link_line(self, t_ns: int, line: str, rec: object) -> None:
        """A `watch`, `state`, `cal` or `calframe` line of the controller (``Core._on_line``)."""
        if not isinstance(line, str) or not line.strip():
            return
        self._link_lines.append((t_ns, line))
        if isinstance(rec, Watch) and rec.ev == "start":
            self._watch_start_line = (t_ns, line)

    def _record_link_lines(self, first_ns: int) -> list[str]:
        """link.txt of a calibration record: the last `watch` `start` line
        (the watch flash settings of the run: ``flash_div``, ``width_us``, ``period_us``) and
        the `watch`, `state`, `cal` and `calframe` lines from 1 s before ``first_ns`` (the first
        watch frame, or the start of the session calibration) to now."""
        since = first_ns - LINK_LINES_BEFORE_NS
        lines = [ln for t, ln in self._link_lines if t >= since]
        start = self._watch_start_line
        if start is not None and start[0] < since:
            lines.insert(0, start[1])
        return link_lines(lines)

    def on_watch_levels(self, levels: tuple[tuple[CameraId, int, float, bool], ...]) -> None:
        """One warning when a camera becomes much darker than the other one (issue #680). The
        camera calibration makes its own check of its pictures."""
        if self.core.board.holds_gate:
            return
        for camera, t_ns, level, lit in levels:
            text = self._light_watch.add(camera, t_ns, level, lit, self.core._camera_settings)
            if text:
                self.core.warn("cameras", text)
            elif text is not None:
                log.info("cameras: %s", LIGHT_EQUAL_TEXT)
                self.core.info("cameras", LIGHT_EQUAL_TEXT)

    def on_lit_watch_images(self, lit_images: tuple[tuple[CameraId, int, Any], ...]) -> None:
        latest_ns: int | None = None
        for cam, t_ns, img in lit_images:
            if cam in ("a", "b") and isinstance(img, np.ndarray) and img.ndim == 2:
                self._frame_sizes[cam] = (img.shape[1], img.shape[0])
                self._lit_watch[cam].append((t_ns, img))
                if self.session_cal_active and t_ns >= self._state_entered_ns:
                    self._presence_watch[cam].append((t_ns, img))
                latest_ns = t_ns if latest_ns is None else max(latest_ns, t_ns)
        if latest_ns is None:
            return
        if self.core.board.holds_gate:
            return  # a person holds the board: no check of the fixture, no movement check

        if self.session_cal_active:
            # Review R1-N1: no presence job while the solve job of this state is in flight:
            # its result is not known yet, and the frames show the fixture of this state.
            if self._presence_in_flight or self._pending_solves:
                return
            times = [t for c in ("a", "b") for t, _ in self._presence_watch[c]]
            if not times:
                return
            cutoff = max(times) - PRESENCE_WINDOW_NS
            fa_timed = sorted(
                ((t, im) for t, im in self._presence_watch["a"] if t >= cutoff),
                key=lambda item: item[0],
            )
            fb_timed = sorted(
                ((t, im) for t, im in self._presence_watch["b"] if t >= cutoff),
                key=lambda item: item[0],
            )
            early = latest_ns - self._last_presence_ns < PRESENCE_INTERVAL_NS
            if (
                len(fa_timed) >= PRESENCE_MIN_FRAMES
                and len(fb_timed) >= PRESENCE_MIN_FRAMES
                and not early
            ):
                self._presence_in_flight = True
                self._last_presence_ns = latest_ns
                fa_use = [im for _, im in fa_timed[-PRESENCE_MIN_FRAMES:]]
                fb_use = [im for _, im in fb_timed[-PRESENCE_MIN_FRAMES:]]
                # Only the result of this state (R1-N1); None: the rule without a result.
                last_scal = self._state_scal
                cam_cal = self._state_cam_cal or self._camera_values
                fdef = self._state_fdef
                epoch = self._state_epoch
                self.core._calibration_jobs.submit(
                    TAG_CAL_PRESENCE,
                    lambda: (
                        epoch,
                        fixture_presence(
                            fa_use,
                            fb_use,
                            last_scal,
                            camera_calibration=cam_cal,
                            fixture_definition=fdef,
                            min_frames=PRESENCE_MIN_FRAMES,
                        ),
                    ),
                )
            return

        if (
            not self.session_cal_active
            and self.session_calibration is not None
            and self.session_calibration.status != "fail"
            and self.reference_images
            and self.movement_status.movement != "moved"
            and not self._move_in_flight
            and latest_ns - self._last_move_check_ns >= WATCH_MOVE_INTERVAL_NS
        ):
            la = self._lit_watch["a"][-1][1] if self._lit_watch["a"] else None
            lb = self._lit_watch["b"][-1][1] if self._lit_watch["b"] else None
            if la is not None and lb is not None:
                self._last_move_check_ns = latest_ns
                self._move_in_flight = True
                refs = dict(self.reference_images)
                sc_id = self.session_calibration.session_calibration_id
                cur = {"a": la, "b": lb}
                kwargs = self._movement_arguments()
                self.core._calibration_jobs.submit(
                    TAG_CAL_MOVE,
                    lambda: check_movement(refs, cur, session_calibration_id=sc_id, **kwargs),
                )

    def on_shot_record(self, record: ShotRecord | MissedRecord) -> None:
        """The movement check of a completed record (shot-record-format.md section 6.5). A missed
        record has no cameras (issue #543): its check has no picture and gives "not_known"."""
        self._frame_sizes.update(record_frames(record)[1])
        scal = self.session_calibration
        if scal is None or scal.status == "fail" or not self.reference_images:
            return
        if self.movement_status.movement == "moved":
            mv = MovementStatus("moved", session_calibration_id=scal.session_calibration_id)
            self._queue_write_movement(record.number, record.kind, mv, {"reason": "latched"})
            return

        cameras = getattr(record, "cameras", None) or {}
        payloads: dict[str, Any] = {}
        for cam_name in ("a", "b"):
            cam_rec = cameras.get(cam_name)
            frame = cam_rec.main_frame() if cam_rec else None
            if frame is not None:
                payloads[cam_name] = frame.image
        refs = dict(self.reference_images)
        sc_id = scal.session_calibration_id
        # The rotation of each camera of the record (settings.cameras, shot-record-format.md
        # section 5.4; no field: 0). A record without camera settings: the present rotations.
        rec_settings = getattr(record, "camera_settings", None) or {}
        rotations: dict[str, int] | None = None
        if rec_settings:
            rotations = {
                c: int((s or {}).get("rotation") or 0)
                for c, s in rec_settings.items()
                if s is None or isinstance(s, Mapping)
            }
        kwargs = self._movement_arguments(rotations)

        def job() -> tuple[int, str, Any]:
            cur: dict[str, np.ndarray] = {}
            for c, p in payloads.items():
                im = _decode_payload_u8(p)
                if im is not None:
                    cur[c] = im
            res = check_movement(refs, cur, session_calibration_id=sc_id, **kwargs)
            return record.number, record.kind, res

        self.core._calibration_jobs.submit(TAG_CAL_SHOT_MOVE, job, number=record.number)
        self._movement_open[record.number] = sc_id

    # ---------------------------------------------------- the movement check is settled (#411)

    def movement_pending(self, number: int) -> bool:
        """True while record ``number`` can still get its ``movement.json``: from
        ``on_shot_record`` to the end of the writer task. False also for a record without a
        movement check. The core gives the record to the live analysis after this."""
        return number in self._movement_open

    def on_movement_written(self, number: int) -> None:
        """The writer task of ``movement.json`` of record ``number`` ended (also with an error:
        then the record has no file)."""
        self._settle_movement(number)

    def _settle_movement(self, number: int) -> None:
        """No more change of ``movement.json`` of record ``number`` comes: tell the core."""
        if number in self._movement_open:
            del self._movement_open[number]
            self.core.movement_settled(number)

    def _settle_old_movement_checks(self) -> None:
        """After a new session calibration: the results of the checks against an earlier
        reference are dropped (``on_job``), thus their records do not wait for them."""
        scal = self.session_calibration
        current = None if scal is None or scal.status == "fail" else scal.session_calibration_id
        keep = {None, current} | self._same_reference
        old = [n for n, sc in self._movement_open.items() if sc not in keep]
        for number in old:
            self._settle_movement(number)

    def _queue_write_movement(
        self,
        number: int,
        kind: str,
        status: MovementStatus,
        detail: Mapping[str, Any] | None = None,
    ) -> None:
        session_folder = self.core.session.folder

        def write() -> None:
            final = names.record_path(session_folder, number, kind)
            target = (
                final
                if final.is_dir()
                else names.record_path(session_folder, number, kind, partial=True)
            )
            if target.is_dir():
                save_record_movement(target, status, detail)

        self._movement_open[number] = None
        if not self.core.write_task(f"{MOVEMENT_TASK_PREFIX}{number}", write):
            self._settle_movement(number)  # the writer is closed: no file comes

    def _current_movement_result(self, res: MovementCheckResult) -> bool:
        """True if a movement check was made against the reference of the present session
        calibration (review R2-N7 of #202). A result of an earlier reference is dropped. A
        repeated solve has the reference images of the solve before it: that result is valid."""
        scal = self.session_calibration
        return (
            scal is not None
            and scal.status != "fail"
            and res.status.session_calibration_id
            in {scal.session_calibration_id, *self._same_reference}
        )

    def _of_present(self, status: MovementStatus) -> MovementStatus:
        """``status`` with the identifier of the present session calibration."""
        scal = self.session_calibration
        assert scal is not None
        return replace(status, session_calibration_id=scal.session_calibration_id)

    def on_job(self, done: JobDone) -> None:
        if done.tag == TAG_CAL_SOLVE:
            error: Any = done.error
            job_epoch: int | None = None
            outcome: Any = None
            given: _SolveInput | None = None
            if error is None:
                job_epoch, job_num, outcome = done.result
                given = self._solve_inputs.pop(job_num, None)
                # The solve job of this epoch ended (also with an error): review R1-N1.
                if job_epoch == self._state_epoch:
                    self._pending_solves.discard(job_num)
                if isinstance(outcome, BaseException):
                    error = outcome
            else:
                # The wrapper does not raise; an error here is of the job lane. The solve
                # jobs of this epoch stay pending: the state does not end by the presence
                # check (the user can leave it with the button).
                self._solve_inputs.clear()
            again = None if given is None else given.solved_again
            if error is not None:
                if again is not None:  # no second try
                    self._not_solved_again(f"the solve stopped with an error ({error})")
                    camera = self.camera_calibration
                    if camera is not None and camera.calibration_id != again["new_calibration_id"]:
                        self._follow_camera_calibration()  # another one was selected since
                else:
                    self.core.error("calibration", f"Session calibration failed: {error}")
                    self.publish(f"Session calibration error: {error}")
                    self._follow_camera_calibration()
                self.core.live_calibration_changed()
                return
            res, cal_num, fdef_used, geom, cam_cal_used = outcome
            if job_epoch == self._state_epoch and res.calibration.status != "fail":
                # The result of this state: the presence check uses it (review R1-N1).
                self._state_scal = res.calibration
                self._state_cam_cal = cam_cal_used
                self._state_fdef = fdef_used
            failed = res.calibration.status == "fail"
            self._solved_input = None if failed else given
            if again is None or failed:
                self._same_reference = frozenset()
            else:
                self._same_reference |= {again["session_calibration_id"]}
            self.solve_result = res
            self.fixture_definition = fdef_used
            self.session_calibration = res.calibration
            self.reference_images = dict(res.reference_images)
            self.reference_geometry = reference_geometry_from_json(geom)
            sc = res.calibration
            session = self.core.session
            entry = session_calibration_to_json(
                sc,
                extra={
                    "calibration_number": cal_num,
                    **res.result_fields(fdef_used),
                    "reference_geometry": geom,
                    **({} if given is None else given.extra),
                },
            )
            linked = self._linked_id

            def write_session() -> None:
                update_session_calibration_info(
                    session,
                    sc.calibration_id,
                    sc.session_calibration_id,
                    session_calibration_entry=entry,
                )
                if linked is not None and linked != sc.calibration_id:
                    # The user selected another camera calibration during the solve: the session
                    # stays linked to it.
                    update_session_calibration_info(session, linked)

            self.core.write_task("session.json session_calibration", write_session)
            if sc.status == "fail":
                self.core.warn(
                    "calibration",
                    f"Session calibration #{cal_num} failed ({', '.join(sc.reasons)})."
                    + (
                        ""
                        if again is None
                        else " It was solved again with the camera calibration "
                        f"{sc.calibration_id}. Do the session calibration again."
                    ),
                )
            else:
                if again is None:
                    self.core.offset.new_session_calibration()
                # A repeated solve has the frames of the solve before it: a movement that was
                # found stays found.
                self.movement_status = MovementStatus(
                    "not_moved" if again is None else self.movement_status.movement,
                    session_calibration_id=sc.session_calibration_id,
                )
                msg = (
                    f"Session calibration #{cal_num} "
                    f"{'' if again is None else 'solved again '}{sc.status}: "
                    f"distance {sc.distance_m:.3f} m, aim sigma {sc.aim_sigma_deg:.3f} deg, "
                    f"level sigma {sc.level_sigma_deg:.3f} deg."
                )
                if sc.status == "warning":
                    self.core.warn("calibration", f"{msg} ({', '.join(sc.reasons)})")
                else:
                    self.core.info("calibration", msg)
            self.publish(f"Session calibration {sc.status} ({sc.distance_m:.3f} m)")
            self._settle_old_movement_checks()
            self._follow_camera_calibration()  # another one was selected during the solve
            # Also a failed session calibration: then none applies (vision-design.md 11.1).
            self.core.live_calibration_changed()
        elif done.tag == TAG_CAL_PRESENCE:
            self._presence_in_flight = False
            if done.error is not None:
                return
            epoch, presence = done.result
            if epoch != self._state_epoch or self._pending_solves or self.core.board.holds_gate:
                # A result of an earlier state or of an earlier session calibration (review
                # F5 c and R1-N1 of #202), or a solve job of this state is in flight.
                return
            if not self.session_cal_active:
                return
            if presence == "present":
                self._fixture_seen = True
            elif presence == "absent" and not self._fixture_seen:
                if not self._not_seen_told:
                    self._not_seen_told = True
                    self.core.warn("calibration", NOT_SEEN_TEXT)
                    self.publish(NOT_SEEN_TEXT)
            elif presence == "absent":
                self._change_state(False)
                self.core.info(
                    "calibration",
                    "Calibration fixture removed: ball gate may open again.",
                )
                self.publish("Fixture absent: ball gate active.")
        elif done.tag == TAG_CAL_MOVE:
            self._move_in_flight = False
            if self.core.board.holds_gate:
                return
            if done.error is not None or done.result is None:
                return
            if not self._current_movement_result(done.result):
                return
            if done.result.status.movement == "moved" and self.movement_status.movement != "moved":
                self.movement_status = self._of_present(done.result.status)
                self.core.warn(
                    "calibration",
                    "Unit movement detected after session calibration. "
                    "Run session calibration again.",
                )
                self.publish("Unit moved: run session calibration again.")
        elif done.tag == TAG_CAL_SHOT_MOVE:
            if done.error is not None or done.result is None:
                failed = done.data.get("number")
                log.warning(
                    "calibration: movement check of record %s failed: %s", failed, done.error
                )
                if isinstance(failed, int):
                    self._settle_movement(failed)
                return
            number, kind, res = done.result
            if not self._current_movement_result(res):
                # Review R2-N7: a check against the reference of an earlier session
                # calibration. It does not latch "moved" on the new calibration, and the
                # record gets no movement.json (the analysis then has "not_run" for the
                # session calibration that applies).
                log.info("calibration: movement check of record %s dropped (old reference)", number)
                self._settle_movement(number)
                return
            mv = self._of_present(res.status)
            if self.movement_status.movement == "moved":
                mv = MovementStatus("moved", session_calibration_id=mv.session_calibration_id)
            elif mv.movement == "moved":
                self.movement_status = mv
                self.core.warn(
                    "calibration",
                    "Unit movement detected on shot frames. Run session calibration again.",
                )
                self.publish("Unit moved: run session calibration again.")
            self._queue_write_movement(number, kind, mv, movement_detail(res))
            self.publish()
