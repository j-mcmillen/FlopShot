"""The unit profiles (issue #427): the settings of one unit that stay between the sessions.

A unit profile has a name, the values of the controller settings and the values of the camera
controls. The controller uses its default settings after each restart, and the firmware
versions have different defaults. With a profile the app can show the differences at the
session start and send the values again after a confirmation (ui/profile_window.py).

**A profile contains setting values only, never a command.** ``UnitProfile`` accepts only the
names of ``PROFILE_SETTINGS`` and ``CAMERA_CONTROLS``. A text from the store with another name
is refused completely (``ProfileError``): the app does not use a part of it.

This module has no widget. All access to the keys of the store goes through it:

- ``profiles/names``: the names, comma-separated;
- ``profiles/active``: the name of the profile that the next session compares, or empty;
- ``profile/<name>``: one JSON text ``{"format_version": 1, "name", "controller": {setting:
  value}, "cameras": {"a": {control: value}, "b": {...}}}``.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Protocol

from flopshot.cameras.opencv_layer import SETTABLE_CONTROLS
from flopshot.core.exposure import flash_sequence, is_log2_s_unit
from flopshot.core.settings_rules import (
    SettingValue,
    is_number,
    plan_settings,
    same_value,
    value_problem,
)
from flopshot.sim.settings import OLD_PATTERN, default_settings

log = logging.getLogger(__name__)

FORMAT_VERSION = 1
NAMES_KEY = "profiles/names"
ACTIVE_KEY = "profiles/active"
PROFILE_KEY = "profile/{name}"

#: The strobe values of a profile (owner decision of issue #427: all of them). The window shows
#: them in their own group, before the confirmation.
STROBE_SETTINGS: tuple[str, ...] = (
    "flash_count",
    "flash_width_us",
    "flash_period_us",
    "flash_delay_us",
    "watch_hz",
    "watch_flash_div",
    "watch_flash_width_us",
    "cal_flash_count",
    "cal_flash_width_us",
    "cal_flash_period_us",
    "club_flash_count",
    "club_flash_period_us",
    "club_delay_us",
    "ball_predict_us",
    "club_auto",
    "impact_margin_us",
    "impact_offset_mm",
    "mic_early_us",
)
#: The controller settings that a profile can contain: the settings of ``get`` (controller link
#: sections 7.3, 8, 9, 11, 12.4, 13.1 and 14.1, radar-impact-prediction.md). A new
#: setting of the firmware needs an entry here.
PROFILE_SETTINGS: tuple[str, ...] = (
    *STROBE_SETTINGS,
    "camera_sync",
    "camera_delay_us",
    "shutter_timeout_us",
    "shutter_open_level",
    "trigger_high_us",
    "radar_enable",
    "radar_threshold",
    "radar_blocks",
    "mic_enable",
    "mic_wait_ms",
    "radar_pre_ms",
    "radar_post_ms",
    "lockout_ms",
    "auto_limit_s",
    "ball_gate",
    "ball_hold_s",
    "mic_blank_after_us",
    "mic_blank",
    "radar_detector",
    "radar_min_hz",
    "radar_max_hz",
    "radar_dir_ratio",
    "radar_direction",
    "radar_track_hz",
)
#: The camera controls that a profile can contain. Focus is not one of them: its flag gives the
#: mode of the camera (cameras/models.py).
CAMERA_CONTROLS: tuple[str, ...] = tuple(SETTABLE_CONTROLS)
CAMERAS: tuple[str, ...] = ("a", "b")

#: The settings that the tee watcher sets before each arm (core/tee_fw.py ``TEE_SETTINGS``).
TEE_WATCHER_SETTINGS = frozenset(
    {"watch_hz", "watch_flash_div", "watch_flash_width_us", "ball_gate", "ball_hold_s"}
)
TEE_WATCHER_NOTE = "the tee watcher can set this value again before each arm"

#: A name: a key of the INI file and an item of a comma-separated list.
_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9 ._-]{0,38}[A-Za-z0-9._-])?")
NAME_RULE = (
    "A profile name has 1 to 40 letters (A to Z), digits, spaces, points, hyphens or "
    "underscores, and it starts with a letter or a digit."
)


class ProfileError(ValueError):
    """A profile that is not valid, or that the store does not have. The text is for the user."""


class ProfileStore(Protocol):
    """The part of ``QSettings`` that this module uses."""

    def value(self, key: str, defaultValue: Any = None) -> Any: ...  # noqa: N803 (Qt name)

    def setValue(self, key: str, value: Any) -> None: ...  # noqa: N802 (Qt name)

    def remove(self, key: str) -> None: ...

    def sync(self) -> None: ...


def check_name(name: object) -> str:
    """The name, or ``ProfileError``."""
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ProfileError(f"{name!r} is not a profile name. {NAME_RULE}")
    return name


@dataclass(frozen=True)
class UnitProfile:
    """The values of one unit. The object cannot hold a name that is not a known setting or a
    known camera control, and its values cannot change after it was made."""

    name: str
    controller: Mapping[str, SettingValue] = field(default_factory=dict)
    cameras: Mapping[str, Mapping[str, float]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        check_name(self.name)
        controller = dict(_mapping(self.controller, "controller"))
        _known_names(controller, PROFILE_SETTINGS, "controller setting")
        for setting, value in controller.items():
            if not (is_number(value) or (isinstance(value, str) and value)):
                raise ProfileError(f"The value of {setting} is not valid: {value!r}.")
        given = _mapping(self.cameras, "cameras")
        _known_names(given, CAMERAS, "camera")
        cameras: dict[str, Mapping[str, float]] = {}
        for camera in CAMERAS:
            controls = dict(_mapping(given.get(camera, {}), f"camera {camera.upper()}"))
            _known_names(controls, CAMERA_CONTROLS, "camera control")
            for control, value in controls.items():
                if not is_number(value):
                    raise ProfileError(
                        f"Camera {camera.upper()}: the value of {control} is not a number: "
                        f"{value!r}."
                    )
            cameras[camera] = MappingProxyType(controls)
        object.__setattr__(self, "controller", MappingProxyType(controller))
        object.__setattr__(self, "cameras", MappingProxyType(cameras))

    def to_json(self) -> str:
        return json.dumps(
            {
                "format_version": FORMAT_VERSION,
                "name": self.name,
                "controller": dict(self.controller),
                "cameras": {c: dict(v) for c, v in self.cameras.items()},
            },
            allow_nan=False,
        )

    @classmethod
    def from_json(cls, text: object) -> UnitProfile:
        """The profile of a stored text. ``ProfileError`` if a part of it is not valid."""
        try:
            data = json.loads(str(text))
        except (ValueError, RecursionError) as exc:
            raise ProfileError(f"The stored text is damaged: {exc}") from None
        data = _mapping(data, "profile")
        version = data.get("format_version")
        if type(version) is not int or version != FORMAT_VERSION:
            raise ProfileError(f"The format version {version!r} is not known by this app.")
        _known_names(data, ("format_version", "name", "controller", "cameras"), "part")
        return cls(
            data.get("name"),  # type: ignore[arg-type]  # __post_init__ checks it
            _mapping(data.get("controller"), "controller"),
            _mapping(data.get("cameras"), "cameras"),
        )


def _mapping(value: object, what: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ProfileError(f"The part '{what}' of the profile is not valid.")
    return value


def _known_names(given: Mapping[str, Any], known: tuple[str, ...], what: str) -> None:
    unknown = [str(n) for n in given if n not in known]
    if unknown:
        raise ProfileError(
            f"The profile has a {what} that is not permitted: {', '.join(unknown)}. A profile "
            "contains only the values of known settings."
        )


# ----- store ----------------------------------------------------------------------------------


def profile_names(store: ProfileStore | None) -> list[str]:
    """The names of the stored profiles. A damaged name is not in the list."""
    if store is None:
        return []
    raw = store.value(NAMES_KEY)
    parts = raw if isinstance(raw, list | tuple) else str(raw or "").split(",")
    names: list[str] = []
    for part in parts:
        name = str(part).strip()
        if _NAME.fullmatch(name) and name not in names:
            names.append(name)
        elif name and name not in names:
            log.warning("the stored profile name %r is damaged: it is not used", name)
    return names


def load_profile(store: ProfileStore | None, name: str) -> UnitProfile:
    """The stored profile. ``ProfileError`` if there is none or if its text is not valid."""
    check_name(name)
    raw = None if store is None else store.value(PROFILE_KEY.format(name=name))
    if raw is None or raw == "":
        raise ProfileError(f"There is no unit profile '{name}'.")
    try:
        profile = UnitProfile.from_json(raw)
    except ProfileError as exc:
        raise ProfileError(f"The unit profile '{name}' is not used. {exc}") from None
    if profile.name != name:
        raise ProfileError(
            f"The unit profile '{name}' is not used. Its text has the name '{profile.name}'."
        )
    return profile


def save_profile(store: ProfileStore | None, profile: UnitProfile) -> None:
    """Store the profile. A profile with the same name is replaced."""
    if store is None:
        raise ProfileError("There is no preference store.")
    names = profile_names(store)
    if profile.name not in names:
        for name in names:
            # The keys of an INI file have no case on Windows: the two would be one key.
            if name.lower() == profile.name.lower():
                raise ProfileError(f"The names '{name}' and '{profile.name}' are too similar.")
        names.append(profile.name)
    store.setValue(PROFILE_KEY.format(name=profile.name), profile.to_json())
    store.setValue(NAMES_KEY, ",".join(names))
    store.sync()


def delete_profile(store: ProfileStore | None, name: str) -> None:
    """Remove the profile. If it was the active one, no profile is active after it."""
    check_name(name)
    if store is None:
        return
    if active_name(store) == name:
        store.setValue(ACTIVE_KEY, "")
    store.setValue(NAMES_KEY, ",".join(n for n in profile_names(store) if n != name))
    store.remove(PROFILE_KEY.format(name=name))
    store.sync()


def active_name(store: ProfileStore | None) -> str | None:
    """The name of the active profile, or None. The profile can be damaged or gone:
    ``load_profile`` tells it."""
    raw = None if store is None else store.value(ACTIVE_KEY)
    name = str(raw or "").strip()
    return name if _NAME.fullmatch(name) else None


def set_active(store: ProfileStore | None, name: str | None) -> None:
    """Select the profile that each session start compares. None: no profile."""
    if store is None:
        return
    if name is not None and name not in profile_names(store):
        raise ProfileError(f"There is no unit profile '{name}'.")
    store.setValue(ACTIVE_KEY, name or "")
    store.sync()


# ----- the present values ---------------------------------------------------------------------


def controller_values(settings: Mapping[str, object]) -> dict[str, SettingValue]:
    """The values of ``get`` that a profile can contain."""
    return {n: settings[n] for n in PROFILE_SETTINGS if n in settings}  # type: ignore[misc]


def control_value(settings: Mapping[str, object], control: str) -> object:
    """The value of a camera control (the device names of DirectShow are also accepted)."""
    if control in settings:
        return settings[control]
    return settings.get(SETTABLE_CONTROLS[control])


def camera_values(settings: Mapping[str, object]) -> dict[str, float]:
    """The camera controls that can be read. Not the exposure of an automatic exposure: it is
    not a value that the user set."""
    values: dict[str, float] = {}
    for control in CAMERA_CONTROLS:
        value = control_value(settings, control)
        if control == "exposure" and settings.get("exposure_auto") is True:
            continue
        if is_number(value):
            values[control] = value  # type: ignore[assignment]
    return values


# ----- defaults of the firmware ---------------------------------------------------------------


def firmware_defaults(firmware: object) -> dict[str, SettingValue] | None:
    """The settings that this firmware version has after a restart, or None if the app does not
    know them. The protocol has no command that restores them or reads them (controller link
    7.3), and 0.6.0 and 0.6.1 have different defaults with the same protocol version.

    The table needs an entry for each new firmware version, also if no default changed.
    ``tests/test_ui_profiles.py`` compares it with the simulated controller, and
    ``tests/test_sim_firmware_agree.py`` compares that one with the firmware source."""
    version = str(firmware or "").removesuffix("-sim")
    # issue #625. 0.15.1 and 0.16.0 changed no default (issues #643 and #690).
    if version in ("0.16.0", "0.15.1", "0.15.0"):
        return default_settings(11)
    if version == "0.14.0":  # club_auto 2, impact_offset_mm, mic_early_us (issue #546)
        return default_settings(10)
    if version == "0.13.0":  # club_auto, impact_margin_us (controller link 14.1)
        return default_settings(9)
    if version == "0.12.0":  # the club flash settings (controller link 13.1)
        return default_settings(8)
    if version == "0.11.0":  # the settings of the radar detector (controller link 12.4)
        return default_settings(7)
    if version in ("0.10.0", "0.9.0", "0.8.0"):  # 0.8.0: with the calibration flashes
        # (controller link 11.1). 0.9.0 (controller link 12) and 0.10.0 changed no setting.
        return default_settings(6)
    if version in ("0.7.0", "0.6.1"):  # 0.7.0 changed no setting (controller link 10)
        return default_settings(4)
    if version == "0.6.0":  # controller link 9.5
        values = {**default_settings(4), **OLD_PATTERN, "mic_blank_after_us": 1500}
        del values["mic_blank"]
        return values
    if version == "0.5.0":
        return default_settings(3)
    if version == "0.4.0":
        return default_settings(2)
    return None


def defaults_profile(firmware: object) -> UnitProfile:
    """The defaults of the firmware as a profile without camera controls (it is not stored).
    ``ProfileError`` if the app does not know the defaults of this version."""
    values = firmware_defaults(firmware)
    if values is None:
        raise ProfileError(
            f"The defaults of the firmware version {firmware or 'of this controller'} are not "
            "known by this app. A restart of the controller without a session gives them."
        )
    return UnitProfile(f"Defaults of firmware {str(firmware).removesuffix('-sim')}", values)


# ----- differences ----------------------------------------------------------------------------

#: The groups of the differences, in the order of the window.
STROBE_GROUP = "strobe"
CONTROLLER_GROUP = "controller"
CAMERA_GROUPS: dict[str, str] = {"a": "camera_a", "b": "camera_b"}


@dataclass(frozen=True, slots=True)
class Difference:
    """One value of a profile that is not the present value."""

    group: str
    name: str
    wanted: SettingValue
    present: object  # None: not known
    #: Why the app does not send the value. Empty: the app can send it.
    problem: str = ""
    note: str = ""


def controller_differences(
    profile: UnitProfile, present: Mapping[str, object], ranges: Mapping[str, object]
) -> list[Difference]:
    """The differences from the values and ranges of ``ControllerSettings``: first the strobe
    values, then the others. No exception for a setting that the controller does not have."""
    plan = plan_settings(present, ranges, profile.controller)
    found: list[Difference] = []
    for name in PROFILE_SETTINGS:  # the strobe values are the first ones
        if name not in plan.send and name not in plan.problems:
            continue
        found.append(
            Difference(
                STROBE_GROUP if name in STROBE_SETTINGS else CONTROLLER_GROUP,
                name,
                profile.controller[name],
                present.get(name),
                plan.problems.get(name, ""),
                TEE_WATCHER_NOTE if name in TEE_WATCHER_SETTINGS else "",
            )
        )
    return found


def camera_differences(
    profile: UnitProfile,
    camera: str,
    settings: Mapping[str, object],
    controller: Mapping[str, object] | None = None,
) -> list[Difference]:
    """The differences from the settings of one open camera (``camera_settings``, with the
    ``ranges`` of the camera if it gives them).

    ``controller``: the controller settings after the apply. The core refuses a complete
    request with an exposure that is too short for the flash sequence (core/controls.py), thus
    such an exposure is not sent and the other controls go."""
    raw = settings.get("ranges")
    ranges: Mapping[str, object] = raw if isinstance(raw, Mapping) else {}
    found: list[Difference] = []
    for control, wanted in profile.cameras[camera].items():
        present = control_value(settings, control)
        automatic = control == "exposure" and settings.get("exposure_auto") is True
        if same_value(wanted, present) and not automatic:
            continue
        problem = note = ""
        limits = ranges.get(control, ranges.get(SETTABLE_CONTROLS[control]))
        if not is_number(present) and control not in FIRST_CONTROLS:
            problem = "not known by this camera"
        elif isinstance(limits, list | tuple) and len(limits) == 2:
            problem = value_problem(wanted, {"min": limits[0], "max": limits[1]})
        else:
            note = "the camera gives no range"
        if not problem and control == "exposure":
            problem = _short_exposure(wanted, settings, controller)
        if automatic:
            note = "the camera has an automatic exposure now"
        found.append(Difference(CAMERA_GROUPS[camera], control, wanted, present, problem, note))
    return found


#: The camera controls that the app can set although the camera does not give their value (the
#: page Settings shows these two always).
FIRST_CONTROLS = ("exposure", "gain")


def _short_exposure(
    wanted: float, settings: Mapping[str, object], controller: Mapping[str, object] | None
) -> str:
    sequence = flash_sequence(controller)
    if sequence is None or not is_log2_s_unit(settings.get("exposure_unit")):
        return ""
    if wanted >= sequence.min_log2:
        return ""
    return f"too short for the flash sequence (it needs {sequence.min_log2} or more)"
