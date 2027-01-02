"""The steps of the page Setup and their states (design 10.1, issue #593). Pure functions, no Qt.

``setup_steps`` makes one ``Step`` for each row from the last events and states that the main
window has. The rules:

- A state comes from an event or from a value of this session. When the app cannot know it, the
  step tells "not known". It never tells "done" from an old value or from a guess.
- The steps ``NECESSARY`` count in the mark of the tab: without one of them a hit gives no record,
  or no shot data with all its values. The steps "Camera pictures", "Focus of the lenses" and
  "OpenGolfSim" never count: the app works without them, and it cannot know if a focus is good.
- The kept tee zones of the last session (owner decision D7) are done, with the words "check it":
  the core uses them, but nobody examined them in this session.
- While the controller is not connected, the tee zones and the tee watcher are "not known": the
  last ``TeeEvent`` is old.
- The tee watcher is "done" only when it is on, a zone is in use and the core gives no reason. When
  the strobe is not armed, ``TeeEvent.enabled`` alone does not tell that it can operate.

The button of a step has an ``action``. The main window gives it to the function that the menus
and the page Settings use. No action arms or triggers. One action stops the strobe: "tee_off"
while the present arm uses the tee watcher. The step tells it before the click.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from types import SimpleNamespace
from typing import Any

from flopshot.core.analysis import (
    MODE_FULL,
    MODE_NO_SESSION,
    MODE_NOMINAL,
    MODE_SYNTHETIC,
    REASON_SESSION_CALIBRATION_OLD_CAMERA,
)
from flopshot.core.ball_pictures import SHOT_TYPES
from flopshot.core.health import failed_text
from flopshot.teewatch.types import TeeWatchConfig
from flopshot.ui import opengolfsim_settings as ogs
from flopshot.ui import style
from flopshot.ui.hit_state import sentence, waits_for_camera
from flopshot.ui.session_results import code_meaning
from flopshot.ui.tee_settings import (
    NEXT_ARM_TEXT,
    STOPS_TEXT,
    arm_uses_tee_watcher,
    unused_zones_text,
)

CAMERAS = ("a", "b")


class StepState(Enum):
    DONE = "done"
    TO_DO = "to do"
    OPTIONAL = "optional"
    PROBLEM = "problem"
    NOT_KNOWN = "not known"


class StepKey(Enum):
    """The steps in their sequence."""

    CONNECTION = "connection"
    PICTURES = "pictures"
    FOCUS = "focus"
    CAMERA_CALIBRATION = "camera_calibration"
    TEE_ZONES = "tee_zones"
    TEE_WATCHER = "tee_watcher"
    SESSION_CALIBRATION = "session_calibration"
    OPENGOLFSIM = "opengolfsim"


#: The steps that count in the mark of the tab.
NECESSARY = frozenset(
    {
        StepKey.CONNECTION,
        StepKey.CAMERA_CALIBRATION,
        StepKey.TEE_ZONES,
        StepKey.TEE_WATCHER,
        StepKey.SESSION_CALIBRATION,
    }
)

TITLES = {
    StepKey.CONNECTION: "Connection",
    StepKey.PICTURES: "Camera pictures",
    StepKey.FOCUS: "Focus of the lenses",
    StepKey.CAMERA_CALIBRATION: "Camera calibration",
    StepKey.TEE_ZONES: "Tee zones",
    StepKey.TEE_WATCHER: "Tee watcher",
    StepKey.SESSION_CALIBRATION: "Session calibration",
    StepKey.OPENGOLFSIM: "OpenGolfSim",
}

NO_SESSION_CONNECTION_TEXT = (
    "Start a session: the app then connects to the controller and to the cameras."
)
NO_SESSION_STEP_TEXT = "Start a session: then the app can tell the state."
STARTING_TEXT = "The session starts. Wait."
ENDING_TEXT = "The session ends. Wait."
WAIT_TEXT = "Wait: the app has no state yet."
NO_LINK_TEXT = "The controller is not connected: the app does not know the state."
OTHER_DEVICE_TEXT = "To change the port or the cameras, start the app again."
DETAILS_TIP = "Show the controller and the two cameras, with their last errors"
FOCUS_TEXT = "Do this after a change of a lens."
FOCUS_DONE_TEXT = (
    "Done in this session. A new focus makes each earlier camera calibration not valid: do step 4 "
    "again."
)
NO_CAMERA_CALIBRATION_TEXT = (
    "No camera calibration: the shots have no ball values, and no shot goes to OpenGolfSim."
)
SYNTHETIC_TEXT = "The pictures are simulated: no calibration is necessary."
CAMERA_FIRST_TEXT = "Do the camera calibration first. This step is necessary for each session."
SESSION_CALIBRATION_TEXT = (
    "Necessary for each session and after each movement of the unit: without it there is no "
    "horizontal launch angle."
)
FIXTURE_TEXT = (
    "The calibration state is active: the ball gate is locked. Remove the fixture when the strobe "
    "is not armed, then leave the state on the page of this step."
)
MOVED_TEXT = "UNIT MOVED after the session calibration: do it again."
NO_ZONES_TEXT = "No tee zone: the app cannot see if a ball is on the tee."
KEPT_TEXT = "Kept from the last session: check the circle in the pictures."
EARLIER_ZONES_TEXT = (
    "The tee zones of an earlier session are not in use. Check the circles on the page "
    "of this step."
)
WATCHER_OFF_TEXT = "Off: the app cannot see if a ball is on the tee."
ZONES_FIRST_TEXT = "Set a tee zone first."
LIGHT_ON_TEXT = "On. Now the strobe flashes only for the pictures of the setup."
WATCHER_WAITS_TEXT = "On, but the strobe was armed without it."
OFF_STOPS_TEXT = f'"Switch off": {STOPS_TEXT}'
CAPTURE_TEXT = (
    "The session is in capture mode: the output stays off. Select OpenGolfSim mode (button "
    "Session, Mode)."
)
#: The second button of the step "Session calibration" (issue #683): the next shot type.
NEXT_SHOT = "next_shot"
SHOT_TYPE = "iron"
SHOT_TIP = "The shot for the number of the ball pictures. Click for the next: {}."
#: All the texts of the buttons: the page makes its buttons wide enough for each of them.
START, DETAILS, CONNECT_AGAIN = "Start a session...", "Details...", "Connect again"
ADJUST, FOCUS = "Adjust...", "Focus..."
CALIBRATE, CALIBRATE_AGAIN = "Calibrate...", "Calibrate again..."
SET_ZONES, CHANGE_ZONES = "Set the zones...", "Change..."
SWITCH_ON, SWITCH_OFF = "Switch on", "Switch off"
CONNECT, DISCONNECT = "Connect", "Disconnect"
BUTTON_TEXTS = (
    START,
    DETAILS,
    CONNECT_AGAIN,
    ADJUST,
    FOCUS,
    CALIBRATE,
    CALIBRATE_AGAIN,
    SET_ZONES,
    CHANGE_ZONES,
    SWITCH_ON,
    SWITCH_OFF,
    CONNECT,
    DISCONNECT,
)
#: The end of the text of the core (core/tee.py) about a kept zone that is good, but that waits
#: for the end of this arm.
FROM_NEXT_ARM = "is used from the next arm."


@dataclass(frozen=True, slots=True)
class OutputView:
    """The OpenGolfSim output, from ``OpenGolfSimControl``."""

    wanted: bool = False
    connection: str = ogs.OFF
    host: str = "127.0.0.1"
    port: int = 3111
    reason: str = ""
    capture_mode: bool = False


@dataclass(frozen=True, slots=True)
class SetupInputs:
    """The last events and values that the main window has. None: no such event yet."""

    session: str = "none"  # ``AppProxy.state``
    link_status: Any | None = None
    cameras: Mapping[str, Any | None] = field(default_factory=dict)
    #: ``AppProxy.camera_settings`` of each camera, and the stored rotation of each camera.
    camera_settings: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    rotations: Mapping[str, int] = field(default_factory=dict)
    calibration: Any | None = None
    live: Any | None = None
    tee: Any | None = None
    #: The app has tee zones of an earlier session that the core does not have.
    earlier_zones: bool = False
    #: The last text of the core about the tee zone of each camera.
    zone_texts: Mapping[str, str] = field(default_factory=dict)
    #: Tee watcher settings went to the core while the strobe was, or could be, armed.
    waits_for_arm: bool = False
    output: OutputView = field(default_factory=OutputView)
    arm: Any | None = None
    #: The changes of the rotation and the exposure that are not applied.
    camera_changes: int = 0
    #: This arm is only light for the pictures of the setup (``WatchLightEvent``).
    light_on: bool = False
    #: The user told in this session that the focus is set.
    focus_done: bool = False
    #: The shot type for the number of the ball pictures (a name of ``SHOT_TYPES``).
    shot_type: str = SHOT_TYPE


@dataclass(frozen=True, slots=True)
class Step:
    key: StepKey
    state: StepState
    text: str  # one line: the present value, or what is missing
    button: str = ""  # the text of the button, or "": no button
    action: str = ""
    tip: str = ""  # the tooltip of the button
    word: str = ""  # the word of the state, if it is not the usual one
    #: The action of the small second button, or "": no second button. Its text and its tooltip.
    details: str = ""
    details_text: str = DETAILS
    details_tip: str = DETAILS_TIP

    @property
    def title(self) -> str:
        return TITLES[self.key]

    @property
    def number(self) -> int:
        return list(StepKey).index(self.key) + 1

    @property
    def necessary(self) -> bool:
        return self.key in NECESSARY

    @property
    def state_word(self) -> str:
        return self.word or self.state.value


@dataclass(frozen=True, slots=True)
class SetupMark:
    """The mark of the tab Setup."""

    text: str
    colour: str
    tooltip: str


def setup_steps(i: SetupInputs) -> tuple[Step, ...]:
    """The steps in the sequence of the page."""
    return (
        _connection(i),
        _pictures(i),
        _focus(i),
        _camera_calibration(i),
        _tee_zones(i),
        _tee_watcher(i),
        _session_calibration(i),
        _output(i),
    )


def first_open_step(steps: tuple[Step, ...]) -> Step | None:
    """The first necessary step that is to do or that has a problem."""
    todo = (StepState.TO_DO, StepState.PROBLEM)
    return next((s for s in steps if s.necessary and s.state in todo), None)


def setup_mark(session: str, steps: tuple[Step, ...]) -> SetupMark:
    """The count of the necessary steps that are not done. "All steps done" only when the app
    knows each of them."""
    if session != "running":
        text = "no session" if session == "none" else "wait"
        return SetupMark(text, style.NEUTRAL, NO_SESSION_CONNECTION_TEXT)
    necessary = [s for s in steps if s.necessary]

    def named(state: StepState) -> list[Step]:
        return [s for s in necessary if s.state is state]

    problems, todo = named(StepState.PROBLEM), named(StepState.TO_DO)
    unknown = named(StepState.NOT_KNOWN)
    open_steps = [s for s in necessary if s.state is not StepState.DONE]
    tooltip = "\n".join(f"{s.number}. {s.title}: {s.state_word}. {s.text}" for s in open_steps)
    if problems:
        text = "1 problem" if len(problems) == 1 else f"{len(problems)} problems"
        if todo:
            text += f", {len(todo)} to do"
        return SetupMark(text, style.FAIL, tooltip)
    if todo:
        return SetupMark(f"{len(todo)} to do", style.MISSED, tooltip)
    if unknown:
        return SetupMark(f"{len(unknown)} not known", style.NEUTRAL, tooltip)
    return SetupMark(
        "\N{CHECK MARK} all steps done", style.OK, "All the necessary steps of the setup are done."
    )


# ---------------------------------------------------------------- the rows


def _no_session(i: SetupInputs) -> str:
    """The text of a step without a session that runs, or ``""``."""
    return {"none": NO_SESSION_STEP_TEXT, "starting": STARTING_TEXT, "ending": ENDING_TEXT}.get(
        i.session, ""
    )


def _reconnect(target: str, text: str) -> Step:
    what = "the controller" if target == "controller" else f"camera {target.upper()}"
    return Step(
        StepKey.CONNECTION,
        StepState.PROBLEM,
        f"{text} {OTHER_DEVICE_TEXT}",
        CONNECT_AGAIN,  # the text and the tooltip name the device
        f"reconnect:{target}",
        f"Connect {what} again now",
        details="connection",
    )


def _connection(i: SetupInputs) -> Step:
    def step(state: StepState, text: str) -> Step:
        return Step(StepKey.CONNECTION, state, text, DETAILS, "connection", DETAILS_TIP)

    if i.session == "none":
        return Step(
            StepKey.CONNECTION,
            StepState.NOT_KNOWN,
            NO_SESSION_CONNECTION_TEXT,
            START,
            "start_session",
            "Open the window for a new session",
        )
    if text := _no_session(i):
        return step(StepState.NOT_KNOWN, text)
    link = i.link_status
    if link is not None and getattr(link, "released", False):
        return step(StepState.NOT_KNOWN, "A firmware update uses the controller. Wait.")
    lost = [c for c in CAMERAS if i.cameras.get(c) is not None and not i.cameras[c].connected]  # type: ignore[union-attr]
    if link is not None and not link.connected:
        text = sentence(link.text) or "The controller is disconnected."
        name = "" if "controller" in text.lower() else "Controller: "
        return _reconnect("controller", f"{name}{text}")
    if link is not None and link.ready and (failure := failed_text(getattr(link, "failed", ()))):
        return step(StepState.PROBLEM, failure)
    if lost:
        texts = []
        for camera in lost:
            text = sentence(i.cameras[camera].text)  # type: ignore[union-attr]
            name = f"camera {camera}"
            texts.append(text if name in text.lower() else f"Camera {camera.upper()}: {text}")
        return _reconnect(lost[0], " ".join(texts))
    if link is None or not link.ready:
        return step(StepState.NOT_KNOWN, "The app connects to the controller. Wait.")
    waits = [c.upper() for c in CAMERAS if i.cameras.get(c) is None]
    if waits:
        return step(StepState.NOT_KNOWN, f"No state of camera {' and '.join(waits)} yet. Wait.")
    version = (link.hello or {}).get("fw")
    controller = f"Controller {link.port}" if link.port else "Controller connected"
    if version:
        controller += f", firmware {version}"
    parts = [controller]
    for camera in CAMERAS:
        mode = i.cameras[camera].mode  # type: ignore[union-attr]
        parts.append(f"Camera {camera.upper()} {f'{mode} mode' if mode else 'connected'}")
    return step(StepState.DONE, ". ".join(parts) + ".")


def _pictures(i: SetupInputs) -> Step:
    parts = []
    for camera in CAMERAS:
        settings, stored = i.camera_settings.get(camera) or {}, i.rotations.get(camera)
        now = settings.get("rotation")
        words = []
        if isinstance(now, int):
            words.append(f"rotation {now} degrees")
            if stored is not None and stored != now:
                words[-1] += f" ({stored} from the next session)"
        elif stored is not None:
            words.append(f"rotation {stored} degrees")
        exposure = settings.get("exposure")
        if isinstance(exposure, int | float) and not isinstance(exposure, bool):
            words.append(f"exposure {exposure:g}")
        if words:
            parts.append(f"Camera {camera.upper()}: {', '.join(words)}.")
    if not any("exposure" in part for part in parts):
        parts.append("The exposure is not known.")
    if i.camera_changes:
        count = i.camera_changes
        changes = "1 change is" if count == 1 else f"{count} changes are"
        parts.insert(0, f"{changes} not applied.")
    return Step(
        StepKey.PICTURES,
        StepState.OPTIONAL,
        " ".join(parts),
        ADJUST,
        "pictures",
        "Show the picture of each camera, with its rotation and its exposure",
    )


def _focus(i: SetupInputs) -> Step:
    done = i.focus_done and i.session == "running"
    return Step(
        StepKey.FOCUS,
        StepState.DONE if done else StepState.OPTIONAL,
        FOCUS_DONE_TEXT if done else FOCUS_TEXT,
        FOCUS,
        "focus",
        "Show the page with the focus value of each camera",
    )


def _is_synthetic(i: SetupInputs) -> bool:
    return getattr(i.live, "mode", "") == MODE_SYNTHETIC


def _camera_calibration(i: SetupInputs) -> Step:
    def step(state: StepState, text: str) -> Step:
        return Step(
            StepKey.CAMERA_CALIBRATION,
            state,
            text,
            CALIBRATE_AGAIN if state is StepState.DONE else CALIBRATE,
            "camera_calibration",
            "Show the page Camera calibration",
        )

    if text := _no_session(i):
        return step(StepState.NOT_KNOWN, text)
    if _is_synthetic(i):
        return step(StepState.DONE, SYNTHETIC_TEXT)
    cal = i.calibration
    if cal is None:
        return step(StepState.NOT_KNOWN, WAIT_TEXT)
    if cal.camera_problem:
        return step(StepState.PROBLEM, sentence(cal.camera_problem))
    if not cal.camera_calibration_id:
        return step(StepState.TO_DO, NO_CAMERA_CALIBRATION_TEXT)
    if waits_for_camera(cal):
        return step(
            StepState.NOT_KNOWN,
            "The app waits for the second camera before it uses the calibration "
            f"{cal.camera_calibration_id}.",
        )
    if getattr(i.live, "mode", "") == MODE_NOMINAL:
        why = sentence(getattr(i.live, "text", ""))
        return step(StepState.PROBLEM, why or "The live analysis does not use the calibration.")
    name = f"Calibration {cal.camera_calibration_id}"
    if cal.camera_optics == "provisional":
        return step(
            StepState.DONE,
            f"{name}, provisional. Calibrate again with the IR filters and locked focus.",
        )
    return step(StepState.DONE, f"{name}, final." if cal.camera_optics == "final" else f"{name}.")


def _no_tee_state(i: SetupInputs) -> str:
    """Why the last ``TeeEvent`` is not a state of now, or ``""``."""
    if text := _no_session(i):
        return text
    link = i.link_status
    if link is None or not link.connected or not link.ready:
        return NO_LINK_TEXT
    return WAIT_TEXT if i.tee is None else ""


def _zone_state(i: SetupInputs) -> tuple[StepState, str, bool]:
    """(the state, the text, the zones are kept) of the tee zones."""
    if text := _no_tee_state(i):
        return StepState.NOT_KNOWN, text, False
    tee: Any = i.tee
    used = getattr(tee, "config", None)
    saved = getattr(tee, "saved_config", None) or used
    # A session without tee watcher settings: the core tells no config (``TeeEvent.config`` None),
    # and it uses no zone.
    # In an arm that is only light for the setup, ``enabled`` is True without a config.
    if saved is None and (i.light_on or not tee.enabled) and not tee.config_enabled:
        return StepState.TO_DO, EARLIER_ZONES_TEXT if i.earlier_zones else NO_ZONES_TEXT, False
    if not isinstance(saved, TeeWatchConfig) or not isinstance(used, TeeWatchConfig):
        return StepState.NOT_KNOWN, WAIT_TEXT, False
    if not saved.zones:
        return StepState.TO_DO, EARLIER_ZONES_TEXT if i.earlier_zones else NO_ZONES_TEXT, False
    unused = [c for c in CAMERAS if c in saved.zones and c not in used.zones]
    if unused:
        texts = [t for c in unused if (t := i.zone_texts.get(c, ""))]
        reason = sentence(getattr(tee, "reason", ""))
        if not texts and "tee zone" in reason and "No tee zone" not in reason:
            texts = [reason]
        text = " ".join(texts) or unused_zones_text(SimpleNamespace(tee_event=tee))
        late = bool(texts) and all(t.endswith(FROM_NEXT_ARM) for t in texts)
        return StepState.TO_DO if late else StepState.PROBLEM, text, False
    zones = [c.upper() for c in CAMERAS if c in used.zones]
    if getattr(tee, "kept", False):
        return StepState.DONE, KEPT_TEXT, True
    if len(zones) < len(CAMERAS):
        other = "B" if zones == ["A"] else "A"
        return StepState.DONE, f"Camera {zones[0]} only. Camera {other} has no tee zone.", False
    return StepState.DONE, "Camera A and camera B.", False


def _tee_zones(i: SetupInputs) -> Step:
    state, text, kept = _zone_state(i)
    if kept:
        used = i.tee.config.zones  # type: ignore[union-attr]
        if len(used) == 1:
            text += f" Only camera {next(iter(used)).upper()} has a zone."
    return Step(
        StepKey.TEE_ZONES,
        state,
        text,
        CHANGE_ZONES if state is StepState.DONE else SET_ZONES,
        "tee_zones",
        "Show the pictures of the cameras with the tee zones, and change the zones",
        "done, check it" if kept else "",
    )


def _tee_watcher(i: SetupInputs) -> Step:
    if text := _no_tee_state(i):
        return Step(StepKey.TEE_WATCHER, StepState.NOT_KNOWN, text)
    tee: Any = i.tee
    on, config, reason = bool(tee.config_enabled), tee.config, sentence(tee.reason)
    stops = arm_uses_tee_watcher(i.arm, tee)

    def step(state: StepState, text: str) -> Step:
        tip = 'The same switch as "Tee watcher on" in the page Settings'
        if i.waits_for_arm:
            text = f"{text} {NEXT_ARM_TEXT}"
        if stops:  # first: a cut text shows it too
            text, tip = f"{OFF_STOPS_TEXT} {text}", f"{STOPS_TEXT}\n{tip}"
        return Step(
            StepKey.TEE_WATCHER,
            state,
            text,
            SWITCH_OFF if on else SWITCH_ON,
            "tee_off" if on else "tee_on",
            tip,
        )

    if not on:
        text = WATCHER_OFF_TEXT
        if _zone_state(i)[0] is StepState.TO_DO:
            text += f" {ZONES_FIRST_TEXT}"
        elif reason and not i.light_on and "tee watcher is off" not in reason.lower():
            text += f" {reason}"
        return step(StepState.TO_DO, text)
    if tee.enabled and tee.flash_ok is False:
        return step(StepState.PROBLEM, reason or "The tee watcher has a problem.")
    if not isinstance(config, TeeWatchConfig):
        return Step(StepKey.TEE_WATCHER, StepState.NOT_KNOWN, WAIT_TEXT)
    if not config.zones:
        # No zone is in use. The step before it tells the cause: this one follows it.
        return step(StepState.TO_DO, f"It cannot operate. {reason or ZONES_FIRST_TEXT}")
    if i.light_on:  # the reason is that of the light, not a problem of the tee watcher
        return step(StepState.DONE, LIGHT_ON_TEXT)
    if i.waits_for_arm and not tee.enabled and "tee watcher is off" in reason.lower():
        return step(StepState.TO_DO, WATCHER_WAITS_TEXT)  # the reason is that of the present arm
    if reason or not tee.enabled:
        return step(StepState.PROBLEM, f"It cannot operate. {reason}".rstrip())
    lit = "with watch flashes" if config.lit else "without watch flashes"
    return step(StepState.DONE, f"On, {lit}, still time {config.still_s:g} s.")


def next_shot_type(now: str) -> str:
    """The shot type after ``now``; after the last one, the first one."""
    names = list(SHOT_TYPES)
    return names[(names.index(now) + 1) % len(names)] if now in names else SHOT_TYPE


def _session_calibration(i: SetupInputs) -> Step:
    def step(state: StepState, text: str, shot: str = "") -> Step:
        return Step(
            StepKey.SESSION_CALIBRATION,
            state,
            text,
            CALIBRATE_AGAIN if state is StepState.DONE else CALIBRATE,
            "session_calibration",
            "Show the page of this step",
            details=NEXT_SHOT if shot else "",
            details_text=f"Shot: {shot}",
            details_tip=SHOT_TIP.format(", ".join(SHOT_TYPES)),
        )

    if text := _no_session(i):
        return step(StepState.NOT_KNOWN, text)
    cal, live = i.calibration, i.live
    # The state "session calibration" locks the ball gate, also for simulated pictures.
    if getattr(cal, "session_cal_active", False):
        return step(StepState.TO_DO, FIXTURE_TEXT)
    if _is_synthetic(i):
        return step(StepState.DONE, SYNTHETIC_TEXT)
    if cal is None:
        return step(StepState.NOT_KNOWN, WAIT_TEXT)
    if cal.movement == "moved":
        return step(StepState.PROBLEM, MOVED_TEXT)
    if cal.status == "fail":
        why = " ".join(code_meaning(r) or sentence(r) for r in cal.reasons)
        return step(StepState.PROBLEM, f"The session calibration failed. {why}".rstrip())
    if not cal.session_calibration_id:
        text = SESSION_CALIBRATION_TEXT
        if not cal.camera_calibration_id and not cal.camera_waiting:
            text = CAMERA_FIRST_TEXT
        return step(StepState.TO_DO, text)
    mode, code = getattr(live, "mode", ""), getattr(live, "reason_code", "")
    if mode == MODE_NO_SESSION or (
        mode == MODE_FULL and code == REASON_SESSION_CALIBRATION_OLD_CAMERA
    ):
        why = sentence(getattr(live, "text", ""))
        return step(StepState.TO_DO, why or SESSION_CALIBRATION_TEXT)
    distance = f" {cal.distance_m:.2f} m" if isinstance(cal.distance_m, int | float) else ""
    texts = dict(getattr(i.tee, "ball_pictures", ()))  # issue #683
    shot = i.shot_type if i.shot_type in texts else ""
    pictures = f" {texts[shot]}" if shot else ""
    if cal.status == "warning":
        why = " ".join(code_meaning(r) or sentence(r) for r in cal.reasons)
        # The numbers of the pictures come before the reasons: a small window cuts the end.
        return step(StepState.DONE, f"Cal warn{distance}.{pictures} {why}".rstrip(), shot)
    if cal.status == "ok":
        return step(StepState.DONE, f"Cal ok{distance}.{pictures}", shot)
    return step(StepState.NOT_KNOWN, f"The result of {cal.session_calibration_id} is not known.")


def _output(i: SetupInputs) -> Step:
    out = i.output
    where = f"{out.host}:{out.port}"
    state, text = StepState.OPTIONAL, f"Not connected. The address is {where}."
    if out.capture_mode:
        text = CAPTURE_TEXT
    elif out.wanted and out.connection == ogs.NO_SESSION:
        text = f"The app connects to {where} at the start of the session."
    elif out.wanted:
        text = ogs.connection_view(out.connection, out.host, out.port, out.reason)[2]
        if out.connection == ogs.CONNECTED:
            state = StepState.DONE
        elif out.connection == ogs.DISCONNECTED:
            state = StepState.PROBLEM
    return Step(
        StepKey.OPENGOLFSIM,
        state,
        text,
        DISCONNECT if out.wanted else CONNECT,
        "output",
        "Stop the OpenGolfSim output" if out.wanted else "Start the OpenGolfSim output",
    )
