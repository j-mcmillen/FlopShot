"""The rotation of the cameras and the tee zones (review F6 of pull request 200).

A tee zone is a place in the image of a camera. When the camera turns its frames by another
angle than when the user saved the zone, the zone is at the wrong place: the core does not
use it and tells the user to set it again. Camera A and camera B with different rotations
give a warning in the session messages.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from core_rig import Rig
from tee_fake import FakeTeeWatcher

from flopshot.cameras.service import CameraEvent
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.storage.reader import read_session_info
from flopshot.storage.tee import read_tee_settings, tee_settings_from_json, tee_settings_to_json
from flopshot.teewatch.limits import checked_config
from flopshot.teewatch.types import TeeWatchConfig, TeeZone
from flopshot.ui import tee_settings as tee

ZONES = {"a": TeeZone(40.0, 30.0, 10.0), "b": TeeZone(50.0, 30.0, 10.0)}


# ---------------------------------------------------------------- the stored settings


def test_the_rotations_are_stored_with_the_zones_in_session_json() -> None:
    config = TeeWatchConfig(zones=dict(ZONES), rotations={"a": 180, "b": 0})
    d = tee_settings_to_json(True, config)
    assert d["rotations"] == {"a": 180, "b": 0}
    enabled, back, problems = tee_settings_from_json(json.loads(json.dumps(d)))
    assert enabled and back == config and problems == []


def test_an_older_file_without_rotations_reads_as_no_rotation() -> None:
    d = tee_settings_to_json(True, TeeWatchConfig(zones=dict(ZONES)))
    del d["rotations"]
    _, back, problems = tee_settings_from_json(d)
    assert back.rotations == {} and problems == []


def test_a_bad_rotation_is_left_out_with_a_text() -> None:
    d = tee_settings_to_json(True, TeeWatchConfig(zones=dict(ZONES)))
    d["rotations"] = {"a": 90, "b": True, "c": 0}
    _, back, problems = tee_settings_from_json(d)
    assert back.rotations == {} and len(problems) == 3
    checked, problems = checked_config(TeeWatchConfig(rotations={"a": 90, "b": 180}))  # type: ignore[dict-item]
    assert checked.rotations == {"b": 180} and len(problems) == 1


def test_the_remembered_settings_of_the_ui_keep_the_rotations() -> None:
    value = cmd.SetTeeWatch(True, TeeWatchConfig(zones=dict(ZONES), rotations={"a": 180}))
    assert tee.tee_watch_from_text(tee.tee_watch_to_text(value)) == value


class _Proxy:
    tee_watch: Any = None
    remembered_tee_watch: Any = None


def test_with_zones_keeps_the_rotation_of_the_cameras_with_a_zone() -> None:
    sent = tee.with_zones(_Proxy(), {"a": ZONES["a"], "b": None}, rotations={"a": 180, "b": 0})
    assert sent.config.rotations == {"a": 180}


# ---------------------------------------------------------------- the core


def _rig(tmp_path: Path, turns: dict[str, int]) -> Rig:
    """A core whose cameras turn their frames by ``turns`` (the settings of the services)."""
    w = FakeTeeWatcher()
    rig = Rig(tmp_path, tee_factory=lambda: w)
    plain = rig.frames.settings

    def settings(camera: str) -> dict[str, Any] | None:
        values = plain(camera)  # type: ignore[arg-type]
        return None if values is None else dict(values, rotation=turns[camera])

    rig.frames.settings = settings  # type: ignore[method-assign]
    rig.ready(proto=3)
    rig.run_jobs()
    return rig


def test_a_zone_of_another_rotation_is_not_used(tmp_path: Path) -> None:
    rig = _rig(tmp_path, {"a": 180, "b": 0})
    config = TeeWatchConfig(zones=dict(ZONES), rotations={"a": 0, "b": 0})
    rig.core.handle(cmd.SetTeeWatch(True, config))
    rig.run_jobs()
    manager = rig.core.tee
    assert set(manager.config.zones) == {"b"} and manager.config.rotations == {"b": 0}
    assert manager.saved_config == config  # session.json keeps what the user saved
    warnings = [m for m in rig.messages("warning") if "tee zone of camera A" in m]
    assert len(warnings) == 1 and "Set the zone again" in warnings[0]
    assert set(rig.of(out.TeeEvent)[-1].config.zones) == {"b"}  # the windows show it
    rig.written()
    stored = read_tee_settings(read_session_info(rig.session.folder))
    assert stored is not None and stored[1].zones == ZONES


def test_a_zone_of_the_same_rotation_or_without_a_rotation_is_used(tmp_path: Path) -> None:
    rig = _rig(tmp_path, {"a": 180, "b": 0})
    config = TeeWatchConfig(zones=dict(ZONES), rotations={"a": 180})  # B: an older file
    rig.core.handle(cmd.SetTeeWatch(True, config))
    rig.run_jobs()
    assert rig.core.tee.config == config
    assert not [m for m in rig.messages() if "tee zone of camera" in m]


def test_a_reconnect_with_another_rotation_drops_the_zone(tmp_path: Path) -> None:
    turns = {"a": 0, "b": 0}
    rig = _rig(tmp_path, turns)
    config = TeeWatchConfig(zones=dict(ZONES), rotations={"a": 0, "b": 0})
    rig.core.handle(cmd.SetTeeWatch(True, config))
    rig.run_jobs()
    assert rig.core.tee.config == config
    turns["a"] = 180  # another camera, or the camera opened again with another rotation
    rig.core.handle(CameraEvent("a", "connected", rig.clock.now_ns(), "Camera A", {}))
    rig.run_jobs()
    assert set(rig.core.tee.config.zones) == {"b"}
    assert set(rig.of(out.TeeEvent)[-1].config.zones) == {"b"}


def test_different_rotations_of_a_and_b_give_a_warning(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    for camera, rotation in (("a", 0), ("b", 180)):
        detail = {"mode": "trigger", "settings": {"mode": "trigger", "rotation": rotation}}
        rig.core.handle(CameraEvent(camera, "connected", 0, f"Camera {camera}", detail))
    texts = [m for m in rig.messages() if "turns its frames by" in m]
    assert texts == [
        "Camera A turns its frames by 0 degrees and camera B by 180 degrees. Both cameras of "
        "the enclosure are usually mounted the same way: check the rotation of each camera "
        "(settings window, Cameras tab). A change applies at the start of the next session."
    ]


def test_the_same_rotation_of_a_and_b_gives_no_warning(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    for camera in ("a", "b"):
        detail = {"mode": "trigger", "settings": {"mode": "trigger", "rotation": 180}}
        rig.core.handle(CameraEvent(camera, "connected", 0, f"Camera {camera}", detail))
    assert not [m for m in rig.messages() if "turns its frames by" in m]
