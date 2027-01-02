"""The unit profiles without a window (ui/profiles.py, issue #427): the type, the store, the
differences and the defaults of the firmware. The stores are a dictionary and a ``QSettings``
on a temporary file: never the settings file of the app."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings

from flopshot.cameras.identity import CameraIdentity
from flopshot.core.core import setting_ranges
from flopshot.core.settings_rules import NOT_KNOWN_TEXT
from flopshot.core.tee_fw import TEE_SETTINGS
from flopshot.sim import controller as sim_controller
from flopshot.sim import settings as cfg
from flopshot.ui import profiles as pr
from flopshot.ui.connection import Connection, load_connection, save_connection
from flopshot.ui.profiles import ProfileError, UnitProfile

RANGES = setting_ranges(cfg.ranges())
UNIT = "log2 s: the value v is 2^v s"


class DictStore:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}

    def value(self, key: str, defaultValue: Any = None) -> Any:  # noqa: N803 (Qt name)
        return self.data.get(key, defaultValue)

    def setValue(self, key: str, value: Any) -> None:  # noqa: N802 (Qt name)
        self.data[key] = value

    def remove(self, key: str) -> None:
        self.data.pop(key, None)

    def sync(self) -> None:
        pass


def profile(name: str = "Unit 1", **controller: Any) -> UnitProfile:
    return UnitProfile(name, controller, {"a": {"exposure": -6, "gain": 3}})


def text_of(**changes: Any) -> str:
    data = {
        "format_version": 1,
        "name": "Unit 1",
        "controller": {"flash_count": 4},
        "cameras": {"a": {"gain": 3}, "b": {}},
    }
    data.update(changes)
    return json.dumps(data)


# ----- the type --------------------------------------------------------------------------------


def test_the_settings_of_a_profile_are_the_settings_of_the_controller() -> None:
    """A new setting of the firmware needs a decision: is it in the profile?"""
    assert set(pr.PROFILE_SETTINGS) == set(cfg.SPEC_BY_NAME)
    assert len(set(pr.PROFILE_SETTINGS)) == len(pr.PROFILE_SETTINGS)
    assert pr.PROFILE_SETTINGS[: len(pr.STROBE_SETTINGS)] == pr.STROBE_SETTINGS
    assert set(TEE_SETTINGS) == pr.TEE_WATCHER_SETTINGS
    assert "focus" not in pr.CAMERA_CONTROLS  # its flag is the mode of the camera


@pytest.mark.parametrize("name", ["arm", "ready", "bench", "flash", "ball", "set", "stop", "x"])
def test_a_profile_cannot_hold_a_command(name: str) -> None:
    """Structural: neither the object nor a stored text can have a name that is not a setting."""
    with pytest.raises(ProfileError, match="not permitted"):
        UnitProfile("Unit 1", {"flash_count": 4, name: 30})
    with pytest.raises(ProfileError, match="not permitted"):
        UnitProfile("Unit 1", {}, {"a": {name: 1.0}})
    for text in (
        text_of(controller={"flash_count": 4, name: 30}),
        text_of(cameras={"a": {name: 1}, "b": {}}),
        text_of(cameras={"a": {}, "b": {}, name: {}}),
        text_of(**{name: "30"}),
    ):
        store = DictStore()
        store.data.update({"profiles/names": "Unit 1", "profile/Unit 1": text})
        with pytest.raises(ProfileError, match="not permitted"):
            pr.load_profile(store, "Unit 1")


def test_a_profile_does_not_change_after_it_was_made() -> None:
    values = {"flash_count": 4}
    p = UnitProfile("Unit 1", values, {"a": {"gain": 1}})
    values["arm"] = 30
    assert dict(p.controller) == {"flash_count": 4}
    with pytest.raises(TypeError):
        p.controller["arm"] = 30  # type: ignore[index]
    with pytest.raises(TypeError):
        p.cameras["a"]["arm"] = 30  # type: ignore[index]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "{",
        "[]",
        "null",
        "[" * 100_000,
        text_of(format_version=2),
        text_of(format_version=True),
        text_of(name="Other"),
        text_of(name=None),
        text_of(controller=None),
        text_of(controller=[["flash_count", 4]]),
        text_of(controller={"flash_count": None}),
        text_of(controller={"flash_count": True}),
        text_of(controller={"flash_count": {"arm": 1}}),
        text_of(controller={"flash_count": float("nan")}),
        text_of(cameras=None),
        text_of(cameras={"a": 5}),
        text_of(cameras={"a": {"gain": "3"}}),
        '{"format_version": 1}',
    ],
)
def test_a_damaged_text_is_refused_completely(text: str) -> None:
    store = DictStore()
    store.data.update({"profiles/names": "Unit 1", "profile/Unit 1": text})
    with pytest.raises(ProfileError, match="Unit 1"):
        pr.load_profile(store, "Unit 1")


@pytest.mark.parametrize("name", ["", " a", "a ", "a,b", "a/b", "a\\b", "x" * 41, "ä", "a\n", None])
def test_names_that_the_store_cannot_keep_are_refused(name: Any) -> None:
    with pytest.raises(ProfileError, match="profile name"):
        UnitProfile(name)


# ----- the store -------------------------------------------------------------------------------


def test_the_store_keeps_profiles_after_a_new_start_of_the_app(tmp_path: Path) -> None:
    path = str(tmp_path / "p.ini")
    store = QSettings(path, QSettings.Format.IniFormat)
    first = profile(flash_count=4, radar_threshold=8.25, camera_sync="delay")
    second = profile("Bay_2.b", lockout_ms=700)
    pr.save_profile(store, first)
    pr.save_profile(store, second)
    pr.set_active(store, "Unit 1")
    del store
    again = QSettings(path, QSettings.Format.IniFormat)
    assert pr.profile_names(again) == ["Unit 1", "Bay_2.b"]
    assert pr.active_name(again) == "Unit 1"
    assert pr.load_profile(again, "Unit 1") == first
    assert pr.load_profile(again, "Bay_2.b") == second
    pr.delete_profile(again, "Unit 1")
    assert pr.profile_names(again) == ["Bay_2.b"] and pr.active_name(again) is None
    assert not again.contains("profile/Unit 1")
    with pytest.raises(ProfileError, match="no unit profile"):
        pr.load_profile(again, "Unit 1")


def test_store_rules() -> None:
    store = DictStore()
    pr.save_profile(store, profile(flash_count=4))
    pr.save_profile(store, profile(flash_count=5))  # the same name: replaced
    assert pr.profile_names(store) == ["Unit 1"]
    assert pr.load_profile(store, "Unit 1").controller["flash_count"] == 5
    with pytest.raises(ProfileError, match="too similar"):
        pr.save_profile(store, profile("unit 1"))
    with pytest.raises(ProfileError):
        pr.set_active(store, "Other")
    pr.set_active(store, "Unit 1")
    pr.set_active(store, None)
    assert pr.active_name(store) is None
    store.data["profiles/names"] = "Unit 1,, a/b ,Unit 1"
    assert pr.profile_names(store) == ["Unit 1"]
    assert set(store.data) == {"profiles/names", "profiles/active", "profile/Unit 1"}


def test_without_a_store() -> None:
    assert pr.profile_names(None) == [] and pr.active_name(None) is None
    pr.set_active(None, None)
    with pytest.raises(ProfileError):
        pr.load_profile(None, "Unit 1")
    with pytest.raises(ProfileError):
        pr.save_profile(None, profile())


# ----- the differences -------------------------------------------------------------------------


def test_the_old_default_pattern_gives_differences_in_the_strobe_group() -> None:
    """Issue #427: firmware 0.6.0 starts with 3 flashes 1500 us apart, 0.6.1 with 8 flashes
    1750 us apart, with the same protocol version."""
    p = UnitProfile("Unit 1", cfg.default_settings(4))  # those of 0.6.1
    old = pr.firmware_defaults("0.6.0")
    assert old is not None
    found = {d.name: d for d in pr.controller_differences(p, old, RANGES)}
    assert set(found) == {"flash_count", "flash_period_us", "mic_blank_after_us", "mic_blank"}
    assert (found["flash_count"].present, found["flash_count"].wanted) == (3, 8)
    assert (found["flash_period_us"].present, found["flash_period_us"].wanted) == (1500, 1750)
    assert found["flash_count"].group == found["flash_period_us"].group == pr.STROBE_GROUP
    assert found["mic_blank_after_us"].group == pr.CONTROLLER_GROUP
    assert found["mic_blank"].problem == NOT_KNOWN_TEXT  # 0.6.0 does not have it


def test_a_controller_with_an_older_protocol_gives_no_exception() -> None:
    values = {n: s.default for n, s in cfg.SPEC_BY_NAME.items()}
    values["watch_hz"] = 9
    found = pr.controller_differences(
        UnitProfile("Unit 1", values), cfg.default_settings(2), setting_ranges(cfg.ranges(2))
    )
    unknown = {d.name for d in found if d.problem == NOT_KNOWN_TEXT}
    assert unknown == set(cfg.SPEC_BY_NAME) - set(cfg.default_settings(2))
    assert [d.group for d in found] == sorted((d.group for d in found), reverse=True)  # strobe 1st
    # No answer of 'get' at all: no exception.
    assert all(d.problem for d in pr.controller_differences(profile(flash_count=4), {}, {}))


def test_camera_differences() -> None:
    p = UnitProfile("Unit 1", {}, {"a": {"exposure": -5, "gain": 99, "sharpness": 2, "hue": 1}})
    settings: dict[str, Any] = {
        "exposure": -7,
        "gain": 3,
        "hue": 1,
        "exposure_unit": UNIT,
        "exposure_auto": False,
        "ranges": {"exposure": [-13, 0], "gain": [0, 64]},
    }
    found = {d.name: d for d in pr.camera_differences(p, "a", settings, cfg.default_settings())}
    assert set(found) == {"exposure", "gain", "sharpness"}
    assert found["exposure"].problem == "" and found["exposure"].group == "camera_a"
    assert found["gain"].problem == "99 is out of the range 0 to 64"
    assert found["sharpness"].problem == "not known by this camera"
    assert pr.camera_differences(p, "b", settings) == []


def test_an_exposure_that_is_too_short_for_the_flash_sequence_is_not_sent() -> None:
    p = UnitProfile("Unit 1", {}, {"a": {"exposure": -9, "gain": 5}})
    settings = {"exposure": -6, "gain": 0, "exposure_unit": UNIT}
    exposure, gain = pr.camera_differences(p, "a", settings, cfg.default_settings())
    assert "too short for the flash sequence" in exposure.problem and "-6" in exposure.problem
    assert gain.problem == "" and gain.note == "the camera gives no range"
    # Another unit, or no flash settings: the app cannot examine it.
    assert pr.camera_differences(p, "a", settings)[0].problem == ""


def test_an_automatic_exposure_is_a_difference_and_is_not_saved() -> None:
    settings = {"exposure": -6, "gain": 2, "exposure_auto": True, "exposure_unit": UNIT}
    p = UnitProfile("Unit 1", {}, {"a": {"exposure": -6}})
    (found,) = pr.camera_differences(p, "a", settings)
    assert "automatic" in found.note
    assert pr.camera_values(settings) == {"gain": 2}
    assert pr.camera_values({**settings, "exposure_auto": False, "white_balance": 4000}) == {
        "exposure": -6,
        "gain": 2,
        "white_balance_temperature": 4000,
    }


# ----- the defaults of the firmware ------------------------------------------------------------


@pytest.mark.parametrize("proto", sim_controller.PROTOS)
def test_the_defaults_are_those_of_the_simulated_controller(proto: int) -> None:
    """If this test fails after a new firmware version: give ``firmware_defaults`` the new
    version and keep the values of the old one. ``test_sim_firmware_agree.py`` compares the
    version and the defaults of the simulated controller with the firmware source."""
    p = pr.defaults_profile(sim_controller.fw_version(proto))
    assert dict(p.controller) == cfg.default_settings(proto)
    assert not any(p.cameras.values())


def test_the_defaults_of_known_and_unknown_versions() -> None:
    new, old = pr.firmware_defaults("0.6.1"), pr.firmware_defaults("0.6.0")
    assert new is not None and old is not None
    names = ("flash_count", "flash_period_us", "mic_blank_after_us", "mic_blank")
    assert [new.get(n) for n in names] == [8, 1750, 0, 0]
    assert [old.get(n) for n in names] == [3, 1500, 1500, None]  # controller link 9.1 and 9.5
    for version in ("0.6.2", "0.7.1", "0.7.1-sim", "0.7", "0.8", "0.8.1", "0.8.1-sim", "", None):
        with pytest.raises(ProfileError, match="not known"):
            pr.defaults_profile(version)


#: All the defaults of firmware 0.7.0 and 0.6.1 (``settings_defaults`` of settings_logic.c, the
#: same file in the two versions). Written here again: the entry of an old version must not
#: change when a new firmware version changes a default.
DEFAULTS_0_7_0: dict[str, object] = {
    "flash_count": 8,
    "flash_width_us": 12,
    "flash_period_us": 1750,
    "flash_delay_us": 200,
    "camera_sync": "strobe",
    "camera_delay_us": 2000,
    "shutter_timeout_us": 20_000,
    "shutter_open_level": 0,
    "trigger_high_us": 1000,
    "radar_enable": 1,
    "radar_threshold": 6.0,
    "radar_blocks": 3,
    "mic_enable": 1,
    "mic_wait_ms": 50,
    "radar_pre_ms": 50,
    "radar_post_ms": 100,
    "lockout_ms": 500,
    "auto_limit_s": 3600,
    "watch_hz": 0,
    "watch_flash_div": 0,
    "watch_flash_width_us": 12,
    "ball_gate": 0,
    "ball_hold_s": 120,
    "mic_blank_after_us": 0,
    "mic_blank": 0,
}


#: The three settings that firmware 0.8.0 adds.
CAL_DEFAULTS = {"cal_flash_count": 8, "cal_flash_width_us": 40, "cal_flash_period_us": 1500}


@pytest.mark.parametrize("version", ["0.7.0", "0.7.0-sim", "0.6.1", "0.6.1-sim"])
def test_the_defaults_of_firmware_0_7_0_and_0_6_1(version: str) -> None:
    p = pr.defaults_profile(version)
    assert dict(p.controller) == DEFAULTS_0_7_0
    assert p.name == f"Defaults of firmware {version.removesuffix('-sim')}"


@pytest.mark.parametrize("version", ["0.8.0", "0.8.0-sim", "0.9.0", "0.10.0", "0.10.0-sim"])
def test_the_defaults_of_firmware_0_8_0(version: str) -> None:
    """The defaults of 0.7.0 and the three calibration flash settings (controller link 11.1).
    0.10.0 changed no setting."""
    p = pr.defaults_profile(version)
    assert dict(p.controller) == {**DEFAULTS_0_7_0, **CAL_DEFAULTS}
    assert p.name == f"Defaults of firmware {version.removesuffix('-sim')}"


@pytest.mark.parametrize("version", ["0.11.0", "0.11.0-sim"])
def test_the_defaults_of_firmware_0_11_0(version: str) -> None:
    """The defaults of 0.9.0 and the six settings of the radar detector (controller link 12.4)."""
    p = pr.defaults_profile(version)
    radar = {
        "radar_detector": 1,
        "radar_min_hz": 1500,
        "radar_max_hz": 10_000,
        "radar_dir_ratio": 2.0,
        "radar_direction": -1,
        "radar_track_hz": 0,
    }
    assert dict(p.controller) == {**DEFAULTS_0_7_0, **CAL_DEFAULTS, **radar}
    assert p.name == "Defaults of firmware 0.11.0"
    club = {
        "club_flash_count": 0,
        "club_flash_period_us": 5000,
        "club_delay_us": 30_000,
        "ball_predict_us": 62_000,
    }
    new = pr.defaults_profile(version.replace("0.11.0", "0.12.0"))  # controller link 13.1
    assert dict(new.controller) == {**p.controller, **club}
    auto = pr.defaults_profile(version.replace("0.11.0", "0.13.0"))  # controller link 14.1
    assert dict(auto.controller) == {**new.controller, "club_auto": 0, "impact_margin_us": 0}
    curve = pr.defaults_profile(version.replace("0.11.0", "0.14.0"))  # issue #546
    added = {"impact_offset_mm": 50, "mic_early_us": 7000}
    assert dict(curve.controller) == {**auto.controller, **added}
    last = pr.defaults_profile(version.replace("0.11.0", "0.15.0"))  # controller link 16.5
    table = pr.defaults_profile(version.replace("0.11.0", "0.15.1"))  # only the flash table (#643)
    assert dict(table.controller) == dict(last.controller)
    fast = pr.defaults_profile(version.replace("0.11.0", "0.16.0"))  # no default changed (#690)
    assert dict(fast.controller) == dict(last.controller)
    changed = {
        "club_auto": 2,
        "impact_margin_us": 5000,
        "radar_min_hz": 1050,
        "club_flash_count": 4,
    }
    assert dict(last.controller) == {**curve.controller, **changed, "mic_wait_ms": 200}


def test_a_club_flash_count_of_an_old_profile_wins() -> None:
    """Firmware 0.15.0 has 4 club flashes by default (issue #625). A profile with 0 is a difference
    that the app can send. A profile of firmware 0.11.0 does not have the setting: the value of
    the controller stays."""
    present, limits = cfg.default_settings(), RANGES
    assert present["club_flash_count"] == 4
    old = pr.defaults_profile("0.14.0")
    found = {d.name: d for d in pr.controller_differences(old, present, limits)}
    club = found["club_flash_count"]
    assert (club.wanted, club.present, club.problem) == (0, 4, "")
    older = pr.defaults_profile("0.11.0")
    names = {d.name for d in pr.controller_differences(older, present, limits)}
    assert "mic_wait_ms" in names and "club_flash_count" not in names


# ----- the calibration flashes (protocol 6) ----------------------------------------------------


@pytest.mark.parametrize("proto", [4, 5, 6])
def test_the_calibration_flashes_on_each_protocol(proto: int) -> None:
    """Only protocol 6 has the three settings. They are strobe values. With an older protocol
    they are "not known", as the watch settings with protocol 2, and the other values go."""
    cal = {"cal_flash_count": 4, "cal_flash_width_us": 30, "cal_flash_period_us": 2000}
    present, ranges = cfg.default_settings(proto), setting_ranges(cfg.ranges(proto))
    found = pr.controller_differences(profile(flash_count=4, **cal), present, ranges)
    assert [(d.name, d.group) for d in found] == [
        (n, pr.STROBE_GROUP) for n in ("flash_count", *cal)
    ]
    problem = "" if proto == 6 else NOT_KNOWN_TEXT
    assert [d.problem for d in found] == ["", problem, problem, problem]
    assert all(d.note == "" for d in found)
    # A profile of an older controller does not have them: no difference, on each protocol.
    without = UnitProfile("Unit 1", cfg.default_settings(5))
    assert pr.controller_differences(without, present, ranges) == []


def test_a_stored_profile_without_the_calibration_flashes_loads() -> None:
    """The text is as the app wrote it before firmware 0.8.0."""
    old = {"flash_count": 4, "mic_blank": 0}
    p = UnitProfile.from_json(text_of(controller=old))
    assert dict(p.controller) == old
    new = UnitProfile("Unit 1", cfg.default_settings(6))
    assert UnitProfile.from_json(new.to_json()) == new


# ----- the other parts of the store ------------------------------------------------------------


def test_the_profiles_and_the_connection_use_the_same_store(tmp_path: Path) -> None:
    """The connection page (issue #422) has its keys in the same file. No part changes the
    other one, also with a profile that has the name of a key of the connection."""
    path = str(tmp_path / "capture.ini")
    connection = Connection(
        "serial", port="COM7", camera_a=CameraIdentity("usb-path", "x"), camera_mode="trigger"
    )
    profile = UnitProfile("connection", {"flash_count": 4}, {"a": {"gain": 3}})
    store = QSettings(path, QSettings.Format.IniFormat)
    save_connection(store, connection)
    pr.save_profile(store, profile)
    pr.set_active(store, "connection")
    stored = load_connection(QSettings(path, QSettings.Format.IniFormat))
    assert stored == connection
    save_connection(store, Connection("sim"))
    again = QSettings(path, QSettings.Format.IniFormat)
    assert pr.active_name(again) == "connection"
    assert pr.load_profile(again, "connection") == profile
    pr.delete_profile(again, "connection")
    assert load_connection(again) == Connection("sim")
