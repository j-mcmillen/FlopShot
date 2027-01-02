"""The words of the page "Settings" (design 10.2, issue #599). No Qt.

- ``CONTROLLER_TEXTS``: for each setting of the controller its name in words, the section, a short
  help text and when a change takes effect. The help texts are from the table of the settings in
  ``software/firmware/README.md``. The unit and the default value come from the table of the
  simulated controller (``sim/settings.py``), which a test compares with the firmware.
- ``CAMERA_TEXTS``: the same for the controls of a camera.
- ``When`` and the functions ``..._when``: when a change takes effect, if it stops the strobe, and
  if it is not possible now. The page shows this text BEFORE the user pushes Apply. Each text of
  this kind has a test with the real core and the simulated controller
  (``tests/test_ui_settings_core.py``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum, auto

from flopshot.core.offset_learning import ARMED_PROTO
from flopshot.core.offset_learning import SETTING as OFFSET_NAME
from flopshot.sim.settings import SPEC_BY_NAME


class SectionKey(Enum):
    """The sections of the page, in their order. The value is the title."""

    SESSION = "Session"
    TEE = "Tee watcher"
    CAMERAS = "Cameras"
    TRIGGER = "Trigger"
    FLASHES = "Flashes"
    OPENGOLFSIM = "OpenGolfSim"
    REFERENCE = "Reference device"
    PROFILE = "Unit profile"
    FIRMWARE = "Firmware"
    BENCH = "First power"


SECTION_INTROS: dict[SectionKey, str] = {
    SectionKey.SESSION: "The arm time and the folders of the session.",
    SectionKey.TEE: (
        "The tee watcher finds the ball in the tee zone. The controller starts a shot only when "
        "the ball is in the zone and still for the still time. Set the zones on the page Tee "
        "zones. The tee watcher needs controller firmware 0.5.0 or later."
    ),
    SectionKey.CAMERAS: "The controls and the image format of camera A and camera B.",
    SectionKey.TRIGGER: "What starts a shot: the radar and the microphone.",
    SectionKey.FLASHES: "The flashes of a shot, and the times between the cameras and the flashes.",
    SectionKey.OPENGOLFSIM: "The output of the shots to OpenGolfSim.",
    SectionKey.REFERENCE: (
        "The launch monitor that you compare with, and the fields that you type (key D)."
    ),
    SectionKey.PROFILE: (
        "A unit profile keeps the settings of the controller and of the cameras between the "
        "sessions. Without a profile, the controller starts each time with its default values."
    ),
    SectionKey.FIRMWARE: "The firmware of the controller, and its update.",
    SectionKey.BENCH: "Only for the first-power procedure.",
}


class Applies(Enum):
    """When the controller uses a changed setting (firmware README, "Settings")."""

    NEXT_SHOT = auto()
    AUTO_LIMIT = auto()
    CALIBRATION = auto()  # the next calibration frames
    DETECTOR = auto()  # at once, but the controller refuses it while the strobe is armed
    NEXT_ARM = auto()  # the controller refuses it while the strobe is armed
    BY_APP = auto()  # the app sets it for the tee watcher: read only


@dataclass(frozen=True, slots=True)
class SettingText:
    """The words of one setting. ``more``: the user does not change it usually. ``labels``: the
    words of the values of a number that is a choice."""

    title: str
    help: str
    section: SectionKey = SectionKey.CAMERAS
    applies: Applies = Applies.NEXT_SHOT
    more: bool = True
    labels: Mapping[object, str] = field(default_factory=dict)


ON_OFF: Mapping[object, str] = {0: "Off (0)", 1: "On (1)"}
_T, _F, _W = SectionKey.TRIGGER, SectionKey.FLASHES, SectionKey.TEE
_CLUB = "Only for a shot that the radar started."

CONTROLLER_TEXTS: dict[str, SettingText] = {
    # ---- the trigger
    "radar_enable": SettingText(
        "Start a shot with the radar",
        "On: a radar detection starts a shot.",
        _T,
        Applies.NEXT_SHOT,
        False,
        ON_OFF,
    ),
    "mic_enable": SettingText(
        "Start a shot with the microphone",
        "On: the microphone starts a shot.",
        _T,
        Applies.NEXT_SHOT,
        False,
        ON_OFF,
    ),
    "radar_threshold": SettingText(
        "Radar sensitivity",
        "The limit for the detector value: a power divided by its noise floor. A lower value "
        "triggers more easily.",
        _T,
        Applies.NEXT_SHOT,
        False,
    ),
    "lockout_ms": SettingText(
        "Ignore triggers after a shot",
        "After a shot, the controller ignores the triggers for this time.",
        _T,
        more=False,
    ),
    "radar_blocks": SettingText(
        "Radar blocks above the limit",
        "The number of consecutive blocks of 5 ms that must be above the limit.",
        _T,
        Applies.NEXT_SHOT,
    ),
    "radar_detector": SettingText(
        "Radar detector",
        "v0 uses the power of the block. v1 uses the speed band and the direction.",
        _T,
        Applies.DETECTOR,
        labels={0: "v0: power (0)", 1: "v1: speed band (1)"},
    ),
    "radar_min_hz": SettingText(
        "Speed band: low limit",
        "Only for detector v1. 161 Hz is 1 m/s.",
        _T,
        Applies.DETECTOR,
    ),
    "radar_max_hz": SettingText(
        "Speed band: high limit",
        "Only for detector v1. It must be the low limit plus 200 Hz or more.",
        _T,
        Applies.DETECTOR,
    ),
    "radar_dir_ratio": SettingText(
        "Direction test",
        "Only for detector v1. The smallest approaching power divided by the receding power. "
        "0: no test.",
        _T,
        Applies.DETECTOR,
    ),
    "radar_direction": SettingText(
        "Sign of the approaching direction",
        "Only for detector v1. The sign of the frequency of a club that comes nearer.",
        _T,
        Applies.DETECTOR,
        labels={-1: "Negative (-1)", 0: "The two sides (0)", 1: "Positive (1)"},
    ),
    "radar_track_hz": SettingText(
        "Largest step of the peak",
        "Only for detector v1. The largest step of the peak from one block to the next. 0: off.",
        _T,
        Applies.DETECTOR,
    ),
    "radar_pre_ms": SettingText(
        "Radar data before the trigger", "The time that the record keeps before the trigger.", _T
    ),
    "radar_post_ms": SettingText(
        "Radar data after the trigger", "The time that the record keeps after the trigger.", _T
    ),
    "mic_wait_ms": SettingText(
        "Longest wait for the microphone",
        "After a radar start, the controller waits for the microphone for this time or less.",
        _T,
    ),
    "mic_blank": SettingText(
        "Ignore the microphone near each flash",
        "On: the controller ignores the microphone near each flash. It does not change the radar.",
        _T,
        labels=ON_OFF,
    ),
    "mic_blank_after_us": SettingText(
        "Time without the microphone after a flash",
        'It has an effect only while "Ignore the microphone near each flash" is on.',
        _T,
    ),
    # ---- the flashes
    "flash_count": SettingText(
        "Flashes for each shot", "The number of flashes of one shot.", _F, more=False
    ),
    "flash_width_us": SettingText(
        "Time of each flash", "How long one flash is on.", _F, more=False
    ),
    "flash_period_us": SettingText(
        "Time between two flashes",
        "From the start of one flash to the start of the next one. It must be the time of a flash "
        "plus 400 us or more. The sequence must be 500000 us or less.",
        _F,
        more=False,
    ),
    "flash_delay_us": SettingText(
        "Delay of the first flash",
        "From the time when the two shutters are open to the first flash (camera_sync strobe).",
        _F,
    ),
    "camera_sync": SettingText(
        "Start of the flashes",
        "strobe: the controller waits for the shutter signals of the cameras. delay: it waits a "
        "fixed time after the camera trigger.",
        _F,
        labels={"strobe": "Shutter signals (strobe)", "delay": "Fixed time (delay)"},
    ),
    "camera_delay_us": SettingText(
        "Fixed time to the first flash",
        "From the camera trigger to the first flash (camera_sync delay).",
        _F,
    ),
    "shutter_timeout_us": SettingText(
        "Longest wait for the shutters", "The longest wait, from the camera trigger.", _F
    ),
    "shutter_open_level": SettingText(
        "Level of the shutter signal",
        "The level of the signal while the shutter is open.",
        _F,
        labels={0: "Low (0)", 1: "High (1)"},
    ),
    "trigger_high_us": SettingText(
        "Length of the camera trigger", "The time that the camera trigger pins stay high.", _F
    ),
    "cal_flash_count": SettingText(
        "Calibration: flashes for each frame",
        "The number of flashes in one calibration frame.",
        _F,
        Applies.CALIBRATION,
    ),
    "cal_flash_width_us": SettingText(
        "Calibration: time of each flash",
        "How long one calibration flash is on.",
        _F,
        Applies.CALIBRATION,
    ),
    "cal_flash_period_us": SettingText(
        "Calibration: time between two flashes",
        "From the start of one flash to the start of the next one. The rules of "
        '"Time between two flashes" apply.',
        _F,
        Applies.CALIBRATION,
    ),
    "club_flash_count": SettingText(
        "Club: largest number of flashes", f"{_CLUB} 0: off.", _F, Applies.NEXT_ARM
    ),
    "club_flash_period_us": SettingText(
        "Club: time between two flashes",
        "From start to start. It must be the time of a flash plus 420 us or more.",
        _F,
        Applies.NEXT_ARM,
    ),
    "club_delay_us": SettingText(
        "Club: delay of the first flash",
        "From the radar detection to the first club flash.",
        _F,
        Applies.NEXT_ARM,
    ),
    "ball_predict_us": SettingText(
        "Club: ball flashes without a microphone",
        "From the radar detection to the ball flashes of a shot with club flashes, if the "
        "microphone gave no signal. With the club speed or the radar curve, it operates only if "
        "the radar gives no value. 0: off, also for the predicted impact. It has no effect if it "
        'is later than "Longest wait for the microphone".',
        _F,
        Applies.NEXT_ARM,
    ),
    "club_auto": SettingText(
        "Club: how the flashes find the impact",
        "Only for a shot that the radar started, with detector v1. Fixed times: the settings give "
        "the times of the flashes. Club speed: the speed of the club gives them. Radar curve: the "
        "controller follows the club on the radar and predicts the impact (firmware 0.14.0).",
        _F,
        Applies.NEXT_ARM,
        labels={0: "Fixed times (0)", 1: "Club speed (1)", 2: "Radar curve (2)"},
    ),
    "impact_margin_us": SettingText(
        "Club: margin after the impact",
        "Only with the club speed or the radar curve: from the predicted impact to the ball "
        "flashes, if the microphone gave no signal.",
        _F,
        Applies.NEXT_ARM,
    ),
    "impact_offset_mm": SettingText(
        "Club: distance from the radar to the impact",
        "Only with the radar curve. The way of the club from the place where it passes the radar "
        "to the ball, in the scale of the radar speed. It is approximately 50 mm at the normal "
        "place of the unit. Negative (firmware 0.16.0): the club hits the ball before it passes "
        "the radar. The app can learn it. Your value starts the learning again.",
        _F,
        Applies.NEXT_SHOT,  # an older controller: controller_applies()
    ),
    "mic_early_us": SettingText(
        "Club: ignore a sound before the impact",
        "Only with the radar curve. A sound that comes earlier than this time before the predicted "
        "impact does not start the ball flashes.",
        _F,
        Applies.NEXT_ARM,
    ),
    # ---- the session
    "auto_limit_s": SettingText(
        "Limit of the automatic extension",
        "After each shot, the app starts the arm time again. It does this only for this time after "
        "your last key or button. 0: no automatic extension.",
        SectionKey.SESSION,
        Applies.AUTO_LIMIT,
    ),
    # ---- the tee watcher: the app sets these values before each arm
    "watch_hz": SettingText("Watch frames", "0: no watch frames.", _W, Applies.BY_APP),
    "watch_flash_div": SettingText(
        "Watch frames for each watch flash",
        "A watch flash on every Nth watch frame. 0: no watch flashes.",
        _W,
        Applies.BY_APP,
    ),
    "watch_flash_width_us": SettingText(
        "Time of each watch flash", "How long one watch flash is on.", _W, Applies.BY_APP
    ),
    "ball_gate": SettingText(
        "Ball gate",
        "On: in a normal arm, a trigger starts a shot only while the ball gate is open.",
        _W,
        Applies.BY_APP,
        labels=ON_OFF,
    ),
    "ball_hold_s": SettingText(
        "Longest time of an open ball gate",
        "The ball gate closes after this time if no shot starts.",
        _W,
        Applies.BY_APP,
    ),
}


def controller_text(name: str) -> SettingText:
    """The words of a setting. A setting that this app does not know shows its own name."""
    known = CONTROLLER_TEXTS.get(name)
    if known is not None:
        return known
    return SettingText(name, "This version of the app does not know this setting.", _F)


def unit_of(name: str) -> str:
    spec = SPEC_BY_NAME.get(name)
    return "" if spec is None else spec.unit


def default_of(name: str) -> object | None:
    """The default value of the firmware, or None."""
    spec = SPEC_BY_NAME.get(name)
    return None if spec is None else spec.default


#: The controls of a camera (``cameras/opencv_layer.py`` ``SETTABLE_CONTROLS``). The documents give
#: no meaning for the other controls: they keep the name of the control.
CAMERA_TEXTS: dict[str, SettingText] = {
    "exposure": SettingText(
        "Exposure time",
        "A power of 2: -6 is 2^-6 s = 15.6 ms. It must be longer than the flash sequence.",
        more=False,
    ),
    "gain": SettingText("Gain", "The amplification of the picture.", more=False),
    "white_balance_temperature": SettingText("White balance temperature", ""),
}


def camera_text(name: str) -> SettingText:
    known = CAMERA_TEXTS.get(name)
    return known or SettingText(name.replace("_", " ").capitalize(), "")


# ---------------------------------------------------------------- when a change takes effect


@dataclass(frozen=True, slots=True)
class When:
    """When a change takes effect. ``blocked``: it is not possible now (``text`` tells why), and
    Apply does not send it. ``stops``: Apply stops the strobe."""

    text: str
    blocked: bool = False
    stops: bool = False


@dataclass(frozen=True, slots=True)
class Change:
    """One change that is not applied."""

    section: SectionKey
    title: str
    old: str
    new: str
    when: When

    def text(self) -> str:
        return f"{self.title} {self.old} → {self.new}"


@dataclass(frozen=True, slots=True)
class SettingsState:
    """What the page knows about the session: the last events of the core."""

    running: bool = False
    connected: bool = False  # the controller answers
    armed: bool = False
    #: The app does not know if the strobe is armed (no confirmed state).
    unconfirmed: bool = False
    firmware_busy: bool = False
    #: The protocol version of the controller. None: not known.
    proto: int | None = None
    output_on: bool = False


NO_SESSION_TEXT = "Not possible now: there is no session. The change stays here."
NO_LINK_TEXT = "Not possible now: the controller is not connected. The change stays here."
FIRMWARE_TEXT = "Not possible now: a firmware update runs. The change stays here."
ARMED_TEXT = (
    "Not possible while the strobe is armed: the controller refuses it. Push Stop, then Apply."
)
UNCONFIRMED_TEXT = "Not possible now: the app does not know if the strobe is armed. Push Stop."

APPLIES_TEXTS: dict[Applies, str] = {
    Applies.NEXT_SHOT: "It operates from the next shot, also while the strobe is armed.",
    Applies.AUTO_LIMIT: (
        "It operates at once for the automatic extensions. The arm time does not change."
    ),
    Applies.CALIBRATION: "It operates from the next calibration frames.",
    Applies.DETECTOR: "It operates at once.",
    Applies.NEXT_ARM: "It operates from the next arm (key R).",
}
NOT_WHILE_ARMED = frozenset({Applies.DETECTOR, Applies.NEXT_ARM})
CAMERA_NOW_TEXT = "It operates at once, also while the strobe is armed."
CAMERA_LATER_TEXT = "The camera is not connected: the app sets it when the camera connects."
ARM_TIME_TEXT = (
    "After Apply, the arm time starts with this value at the next key or button, or at the next "
    "arm (key R)."
)
#: The rotation: ``SetCameraRotation`` during a session, else the preference store.
ROTATION_NOW_TEXT = "It operates at once."
ROTATION_NEXT_TEXT = "It operates at the start of the next session."
ROTATION_ARMED_TEXT = (
    "Not possible while the strobe is armed. Push Stop, wait 2 seconds, then push Apply."
)
OUTPUT_ON_TEXT = "It operates at once, for the next shot that the app sends."
OUTPUT_OFF_TEXT = "The app keeps it. It operates when the output is on (Connect)."
REFERENCE_TEXT = "It operates from the next entry. The stored values do not change."


def _session(state: SettingsState) -> When | None:
    return None if state.running else When(NO_SESSION_TEXT, blocked=True)


def controller_applies(name: str, state: SettingsState) -> Applies:
    """When the connected controller uses a change of ``name``. The catalogue has the rule of the
    newest firmware. Before protocol 11 (firmware 0.15.0), or with a version that is not known,
    ``impact_offset_mm`` changes only while the strobe is not armed (controller link 16.1)."""
    if name == OFFSET_NAME and (state.proto or 0) < ARMED_PROTO:
        return Applies.NEXT_ARM
    return controller_text(name).applies


def controller_when(applies: Applies, state: SettingsState) -> When:
    if (no_session := _session(state)) is not None:
        return no_session
    if state.firmware_busy:
        return When(FIRMWARE_TEXT, blocked=True)
    if not state.connected:
        return When(NO_LINK_TEXT, blocked=True)
    if applies in NOT_WHILE_ARMED:
        if state.unconfirmed:
            return When(UNCONFIRMED_TEXT, blocked=True)
        if state.armed:
            return When(ARMED_TEXT, blocked=True)
    return When(APPLIES_TEXTS[applies])


def camera_when(state: SettingsState, connected: bool) -> When:
    return _session(state) or When(CAMERA_NOW_TEXT if connected else CAMERA_LATER_TEXT)


def rotation_when(state: SettingsState, connected: bool) -> When:
    """The app refuses a rotation while a flash is possible: the frames of one record never have
    two rotations (``core/rotation.py``). That module has more reasons, for example a shot in work:
    they show after Apply."""
    if not state.running:
        return When(ROTATION_NEXT_TEXT)
    if state.unconfirmed:
        return When(UNCONFIRMED_TEXT, blocked=True)
    if state.armed:
        return When(ROTATION_ARMED_TEXT, blocked=True)
    return When(ROTATION_NOW_TEXT if connected else CAMERA_LATER_TEXT)


def arm_time_when(state: SettingsState) -> When:
    return _session(state) or When(ARM_TIME_TEXT)


def offset_learning_when(state: SettingsState) -> When:
    return _session(state) or When("It applies immediately, and for the next sessions.")


def reference_when(state: SettingsState) -> When:
    return _session(state) or When(REFERENCE_TEXT)


def output_when(state: SettingsState) -> When:
    return When(OUTPUT_ON_TEXT if state.running and state.output_on else OUTPUT_OFF_TEXT)
