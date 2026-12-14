"""Minimum camera exposure for the controller flash sequence (issue #222)."""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any

import pytest
from core_rig import BOOT, Rig, make_hello
from integration_rig import SimSetup, session_folder, start_app

from flopshot.cameras.service import CameraEvent
from flopshot.cameras.test_layer import EXPOSURE_UNIT, SyntheticImages, TestCameraLayer
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CameraSetup
from flopshot.core.exposure import (
    assess_camera_exposure,
    exposure_us_from_log2,
    flash_sequence,
    format_us,
    is_log2_s_unit,
    min_exposure_us,
    min_log2_for_us,
    required_exposure,
)
from flopshot.link.client import ControllerRestart
from flopshot.sim import settings as sim_settings
from flopshot.storage.reader import read_session, read_session_info


def _jsonl(rig: Rig, kind: str) -> list[dict[str, Any]]:
    return [e for e in rig.jsonl() if e["type"] == kind]


def _wait_for(pred: Any, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return
        time.sleep(0.02)
    pytest.fail(f"condition not reached within {timeout} s")


# ====================================================================== pure helpers


def test_min_exposure_formula_and_log2_conversion() -> None:
    defaults = sim_settings.default_settings()
    assert min_exposure_us(defaults) == 12_462
    assert required_exposure(defaults) == (12_462, -6)
    assert format_us(12_462) == "12 462 us"
    assert exposure_us_from_log2(-6) == pytest.approx(15_625.0)

    three = {"flash_delay_us": 200, "flash_count": 3, "flash_period_us": 1500, "flash_width_us": 12}
    assert min_exposure_us(three) == 3_212
    assert min_log2_for_us(3_212) == -8
    assert format_us(exposure_us_from_log2(-8)) == "3 906.25 us"

    one = {"flash_delay_us": 200, "flash_count": 1, "flash_period_us": 1750, "flash_width_us": 12}
    assert min_exposure_us(one) == 212
    assert min_log2_for_us(212) == -12

    # Exact power-of-two boundaries: 2^-6 s = 15 625 us, 2^-7 s = 7 812.5 us.
    assert min_log2_for_us(15_625) == -6
    assert min_log2_for_us(15_626) == -5
    assert min_log2_for_us(7_812.5) == -7
    assert min_log2_for_us(7_813) == -6


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {},
        {"flash_delay_us": 200, "flash_count": 8, "flash_period_us": 1750},
        {"flash_delay_us": 200, "flash_count": 0, "flash_period_us": 1750, "flash_width_us": 12},
        {"flash_delay_us": 200, "flash_count": -1, "flash_period_us": 1750, "flash_width_us": 12},
        {"flash_delay_us": 200, "flash_count": 2.5, "flash_period_us": 1750, "flash_width_us": 12},
        {
            "flash_delay_us": 200,
            "flash_count": True,
            "flash_period_us": 1750,
            "flash_width_us": 12,
        },
        {
            "flash_delay_us": 200,
            "flash_count": 4,
            "flash_period_us": -10,
            "flash_width_us": 12,
        },
        {
            "flash_delay_us": 200,
            "flash_count": "8",
            "flash_period_us": 1750,
            "flash_width_us": 12,
        },
        {
            "flash_delay_us": math.nan,
            "flash_count": 8,
            "flash_period_us": 1750,
            "flash_width_us": 12,
        },
        {"flash_delay_us": 0, "flash_count": 1, "flash_period_us": 1750, "flash_width_us": 0},
    ],
)
def test_invalid_or_missing_flash_settings_give_none(bad: Any) -> None:
    assert min_exposure_us(bad) is None
    assert flash_sequence(bad) is None
    assert required_exposure(bad) is None


def test_assess_camera_exposure_states() -> None:
    ctl = sim_settings.default_settings()
    assert is_log2_s_unit(EXPOSURE_UNIT)
    assert is_log2_s_unit("log2 s")
    assert not is_log2_s_unit("ms")
    assert not is_log2_s_unit(None)

    assert assess_camera_exposure(None, {"exposure": -8.0}).state == "unknown_flash"
    assert (
        assess_camera_exposure(ctl, {"exposure": -8.0, "exposure_unit": "ms"}).state
        == "unsupported_unit"
    )
    assert assess_camera_exposure(ctl, {"exposure": -8.0}).state == "unsupported_unit"
    assert (
        assess_camera_exposure(
            ctl, {"exposure": None, "exposure_auto": False, "exposure_unit": EXPOSURE_UNIT}
        ).state
        == "unreadable"
    )
    assert (
        assess_camera_exposure(
            ctl, {"exposure": -8.0, "exposure_auto": False, "exposure_unit": EXPOSURE_UNIT}
        ).state
        == "needs_tune"
    )
    assert (
        assess_camera_exposure(
            ctl, {"exposure": -6.0, "exposure_auto": True, "exposure_unit": EXPOSURE_UNIT}
        ).state
        == "needs_tune"
    )
    assert (
        assess_camera_exposure(
            ctl, {"exposure": -5.0, "exposure_auto": False, "exposure_unit": EXPOSURE_UNIT}
        ).state
        == "ok"
    )


def test_exposure_edge_cases_overflow_subnormal_and_format() -> None:
    """F5: huge integers, subnormal min_us, and sub-microsecond formatting do not fail."""
    huge = 10**400
    for key in ("flash_delay_us", "flash_count", "flash_period_us", "flash_width_us"):
        bad = sim_settings.default_settings() | {key: huge}
        assert min_exposure_us(bad) is None
        assert flash_sequence(bad) is None

    # Individual values fit in float, but their sum overflows float.
    sum_overflow = {
        "flash_delay_us": 10**308,
        "flash_count": 2,
        "flash_period_us": 10**308,
        "flash_width_us": 0,
    }
    assert min_exposure_us(sum_overflow) is None
    assert flash_sequence(sum_overflow) is None

    with pytest.raises(ValueError):
        exposure_us_from_log2(huge)
    with pytest.raises(ValueError):
        exposure_us_from_log2(1024)
    with pytest.raises(ValueError):
        min_log2_for_us(huge)
    with pytest.raises(ValueError):
        min_log2_for_us(1e-320)
    with pytest.raises(ValueError):
        format_us(huge)

    # Large representable float still computes exact min_log2 without overflowing 2^v * 1e6.
    assert min_log2_for_us(1.5e308) == 1004

    assert format_us(0) == "0 us"
    assert format_us(0.0) == "0 us"
    assert format_us(0.0001) == "0.0001 us"
    assert format_us(1e-6) == "1e-06 us"
    assert format_us(0.0005) == "0.001 us"


# ====================================================================== Core unit tests (Rig)


def test_auto_tunes_short_and_leaves_longer_manual_unchanged(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.frames.controls["a"]["exposure"] = -8.0
    rig.frames.controls["b"]["exposure"] = -5.0
    rig.ready()

    assert rig.frames.control_requests == [("a", {"exposure": -6.0})]
    assert rig.frames.controls["a"]["exposure"] == -6.0
    assert rig.frames.controls["b"]["exposure"] == -5.0
    infos = rig.messages("info")
    assert any("Camera A" in m and "-6" in m and "12 462 us" in m for m in infos)

    rig.core.handle(CameraEvent("a", "controls", 5, "Camera A: controls set."))
    rig.written()
    settings_events = [
        (e["target"], e["name"], e["old"], e["new"]) for e in _jsonl(rig, "settings")
    ]
    assert ("camera_a", "exposure", -8.0, -6.0) in settings_events
    assert not any(t == "camera_b" for t, *_ in settings_events)
    assert read_session_info(rig.session.folder).camera_settings["a"]["exposure"] == -6.0


def test_auto_tunes_exposure_auto_and_records_change(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.frames.controls["a"]["exposure"] = -6.0
    rig.frames.exposure_auto["a"] = True
    rig.frames.controls["b"]["exposure"] = -8.0
    rig.frames.exposure_auto["b"] = True
    rig.ready()

    assert rig.frames.control_requests == [("a", {"exposure": -6.0}), ("b", {"exposure": -6.0})]
    assert rig.frames.exposure_auto == {"a": False, "b": False}

    rig.core.handle(CameraEvent("a", "controls", 5, "Camera A: controls set."))
    rig.core.handle(CameraEvent("b", "controls", 6, "Camera B: controls set."))
    rig.written()
    events = {(e["target"], e["name"], e["old"], e["new"]) for e in _jsonl(rig, "settings")}
    assert ("camera_a", "exposure_auto", True, False) in events
    assert ("camera_b", "exposure", -8.0, -6.0) in events
    assert ("camera_b", "exposure_auto", True, False) in events


def test_camera_connect_and_reconnect_tune_exposure(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.frames.is_connected["b"] = False
    rig.frames.controls["b"]["exposure"] = -8.0
    rig.ready()
    assert rig.frames.control_requests == []

    # Camera B connects later with a too-short exposure.
    rig.frames.is_connected["b"] = True
    detail = {
        "device": {"name": "cam b", "path": "test://b", "serial": None},
        "settings": rig.frames.settings("b"),
        "mode": "trigger",
    }
    rig.core.handle(CameraEvent("b", "connected", 5, "Camera B is connected.", detail))
    assert rig.frames.control_requests == [("b", {"exposure": -6.0})]
    assert rig.frames.controls["b"]["exposure"] == -6.0
    rig.core.handle(CameraEvent("b", "controls", 6, "Camera B: controls set."))

    # Disconnect and reconnect with a reset camera resets the check cleanly.
    rig.frames.is_connected["b"] = False
    rig.core.handle(CameraEvent("b", "disconnected", 7, "Camera B is disconnected."))
    rig.frames.is_connected["b"] = True
    rig.frames.controls["b"]["exposure"] = -8.0
    detail["settings"] = rig.frames.settings("b")
    rig.core.handle(CameraEvent("b", "connected", 8, "Camera B is connected.", detail))
    assert rig.frames.control_requests == [("b", {"exposure": -6.0}), ("b", {"exposure": -6.0})]


def test_controller_setting_change_read_and_restart_tune_exposure(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.link.settings.update({"flash_count": 3, "flash_period_us": 1500})  # 3 212 us -> min -8
    rig.frames.controls["a"]["exposure"] = -8.0
    rig.frames.controls["b"]["exposure"] = -8.0
    rig.ready()
    assert rig.frames.control_requests == []

    # Raising flash_count to 8 gives 10 712 us -> requires -6.
    rig.core.handle(cmd.ChangeSetting("flash_count", 8))
    rig.run_jobs()
    assert rig.frames.control_requests == [("a", {"exposure": -6.0}), ("b", {"exposure": -6.0})]
    rig.core.handle(CameraEvent("a", "controls", 1, "Camera A: controls set."))
    rig.core.handle(CameraEvent("b", "controls", 2, "Camera B: controls set."))

    # ReadSettings discovering longer flash_period_us raises further to -5.
    # 200 + 7 * 2500 + 12 = 17 712 us > 15 625 us -> requires -5.
    rig.link.settings["flash_period_us"] = 2500
    rig.core.handle(cmd.ReadSettings())
    rig.run_jobs()
    assert rig.frames.controls["a"]["exposure"] == -5.0
    assert rig.frames.controls["b"]["exposure"] == -5.0
    rig.core.handle(CameraEvent("a", "controls", 3, "Camera A: controls set."))
    rig.core.handle(CameraEvent("b", "controls", 4, "Camera B: controls set."))

    # Persist flash_period_us = 2500 in session_settings via ChangeSetting, then restart.
    rig.core.handle(cmd.ChangeSetting("flash_period_us", 2500))
    rig.run_jobs()
    rig.frames.controls["a"]["exposure"] = -6.0
    rig.link.settings = sim_settings.default_settings()
    rig.core.handle(ControllerRestart(rig.clock.now_ns(), BOOT, 9, make_hello(9), 1))
    rig.run_jobs()
    assert rig.frames.controls["a"]["exposure"] == -5.0


def test_manual_below_minimum_refused_atomically(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    before_statuses = len(rig.of(out.CameraStatus))

    rig.core.handle(cmd.SetCameraControls("a", {"exposure": -7.0, "gain": 25.0}))
    assert rig.frames.control_requests == []
    assert rig.frames.controls["a"]["exposure"] == -6.0
    assert rig.frames.controls["a"]["gain"] == 0.0
    errors = rig.messages("error")
    assert any("Camera A" in m and "12 462 us" in m and "-6" in m for m in errors)
    statuses = rig.of(out.CameraStatus)
    assert len(statuses) == before_statuses + 1 and statuses[-1].camera == "a"

    # Raising exposure >= minimum is accepted.
    rig.core.handle(cmd.SetCameraControls("a", {"exposure": -5.0, "gain": 25.0}))
    assert rig.frames.control_requests == [("a", {"exposure": -5.0, "gain": 25.0})]


def test_unreadable_or_unsupported_unit_warns_once_and_allows_arm(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.frames.controls["a"]["exposure"] = None
    rig.frames.exposure_unit["b"] = "ms"
    rig.frames.controls["b"]["exposure"] = 5.0
    rig.ready()

    assert rig.frames.control_requests == []
    warnings = rig.messages("warning")
    assert len([m for m in warnings if "Camera A" in m and "could not read" in m]) == 1
    assert len([m for m in warnings if "Camera B" in m and "not supported" in m]) == 1

    # Additional settings updates or ticks do not repeat identical warnings while connected.
    rig.core.handle(cmd.ReadSettings())
    rig.run_jobs()
    rig.at(2.0)
    warnings_after = rig.messages("warning")
    assert len([m for m in warnings_after if "Camera A" in m]) == 1
    assert len([m for m in warnings_after if "Camera B" in m]) == 1

    # Arming is NOT blocked by exposure warnings (owner decision 4).
    assert rig.of(out.ArmState)[-1].can_arm is True


def test_failed_readback_or_error_warns_once_without_loop(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.frames.controls["a"]["exposure"] = -8.0

    # Simulate a camera driver that accepts set_controls without actually raising exposure.
    def stubborn_set_controls(camera: str, controls: dict[str, float]) -> None:
        rig.frames.control_requests.append((camera, dict(controls)))

    rig.frames.set_controls = stubborn_set_controls  # type: ignore[method-assign]
    rig.ready()
    assert rig.frames.control_requests == [("a", {"exposure": -6.0})]

    rig.core.handle(CameraEvent("a", "controls", 5, "Camera A: controls set."))
    assert len([m for m in rig.messages("warning") if "Camera A" in m]) == 1

    # Subsequent reads/ticks do NOT loop on the same target.
    rig.core.handle(cmd.ReadSettings())
    rig.run_jobs()
    rig.at(2.0)
    assert rig.frames.control_requests == [("a", {"exposure": -6.0})]
    assert len([m for m in rig.messages("warning") if "Camera A" in m]) == 1

    # An error("controls") response also stops retries for that flash sequence.
    rig2 = Rig(tmp_path / "err")
    rig2.frames.controls["b"]["exposure"] = -8.0
    rig2.frames.set_controls = lambda c, ctrl: rig2.frames.control_requests.append((c, dict(ctrl)))  # type: ignore[method-assign]
    rig2.ready()
    rig2.core.handle(
        CameraEvent("b", "error", 5, "controls not set", {"what": "controls", "error": "busy"})
    )
    assert len([m for m in rig2.messages("warning") if "Camera B" in m and "busy" in m]) == 1
    rig2.core.handle(cmd.ReadSettings())
    rig2.run_jobs()
    assert rig2.frames.control_requests == [("b", {"exposure": -6.0})]


def test_invalid_controller_flash_settings_skip_tuning_safely(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.link.settings["flash_count"] = 0
    rig.frames.controls["a"]["exposure"] = -8.0
    rig.ready()
    assert rig.frames.control_requests == []
    rig.core.handle(cmd.SetCameraControls("a", {"exposure": -7.0}))
    assert rig.frames.control_requests == [("a", {"exposure": -7.0})]


def test_f1_startup_race_before_connected_event_does_not_duplicate_tune(tmp_path: Path) -> None:
    """F1: _on_get running after frames.connected() becomes True and before CameraEvent('connected')
    must queue only one auto-tune and log settings once when CameraEvent('controls') arrives."""
    rig = Rig(tmp_path)
    rig.frames.controls["a"]["exposure"] = -8.0
    rig.frames.exposure_auto["a"] = True
    pending: list[tuple[str, dict[str, float]]] = []
    rig.frames.set_controls = lambda cam, c: (  # type: ignore[method-assign]
        rig.frames.control_requests.append((cam, dict(c))),
        pending.append((cam, dict(c))),
    )

    # _on_get sees frames.connected('a') == True before Core processes CameraEvent('connected').
    rig.ready()
    assert rig.frames.control_requests == [("a", {"exposure": -6.0})]
    assert len([m for m in rig.messages("info") if "Camera A: set exposure" in m]) == 1

    # CameraEvent('connected') arrives while set_controls({'exposure': -6.0}) is still in flight.
    detail = {
        "device": {"name": "cam a", "path": "test://a", "serial": None},
        "settings": rig.frames.settings("a"),
        "mode": "trigger",
    }
    rig.core.handle(CameraEvent("a", "connected", 5, "Camera A is connected.", detail))
    assert rig.frames.control_requests == [("a", {"exposure": -6.0})]
    assert len([m for m in rig.messages("info") if "Camera A: set exposure" in m]) == 1

    # CameraService finishes the in-flight set_controls and emits CameraEvent('controls').
    assert len(pending) == 1
    rig.frames.controls["a"].update(pending[0][1])
    rig.frames.exposure_auto["a"] = False
    rig.core.handle(CameraEvent("a", "controls", 6, "Camera A: controls set."))
    rig.written()
    events = {(e["target"], e["name"], e["old"], e["new"]) for e in _jsonl(rig, "settings")}
    assert ("camera_a", "exposure", -8.0, -6.0) in events
    assert ("camera_a", "exposure_auto", True, False) in events
    assert read_session_info(rig.session.folder).camera_settings["a"]["exposure"] == -6.0


def test_f1_reconnect_race_preserves_post_connect_controls_and_at_connect_controls(
    tmp_path: Path,
) -> None:
    """F1: CameraEvent('connected') drains only pre-disconnect controls (at_connect=True), not
    controls queued after frames.connected() became True."""
    rig = Rig(tmp_path)
    rig.ready()
    detail_b = {
        "device": {"name": "cam b", "path": "test://b", "serial": None},
        "settings": rig.frames.settings("b"),
        "mode": "trigger",
    }
    rig.core.handle(CameraEvent("b", "connected", 1, "Camera B is connected.", detail_b))

    # Queue gain=15.0 while connected, then disconnect before CameraEvent('controls') arrives.
    pending: list[tuple[str, dict[str, float]]] = []
    rig.frames.set_controls = lambda cam, c: (  # type: ignore[method-assign]
        rig.frames.control_requests.append((cam, dict(c))),
        pending.append((cam, dict(c))),
    )
    rig.core.handle(cmd.SetCameraControls("b", {"gain": 15.0}))
    rig.frames.is_connected["b"] = False
    rig.core.handle(CameraEvent("b", "disconnected", 2, "Camera B is disconnected."))

    # Reconnect: CameraService applies gain=15.0 at open and sets connected=True, then a new
    # SetCameraControls({'gain': 25.0}) runs before Core processes CameraEvent('connected').
    rig.frames.is_connected["b"] = True
    rig.frames.controls["b"]["gain"] = 15.0
    detail_b["settings"] = rig.frames.settings("b")
    rig.core.handle(cmd.SetCameraControls("b", {"gain": 25.0}))

    rig.core.handle(CameraEvent("b", "connected", 3, "Camera B is connected.", detail_b))
    rig.written()
    events_after_connect = [
        (e["target"], e["name"], e["old"], e["new"]) for e in _jsonl(rig, "settings")
    ]
    assert events_after_connect == [("camera_b", "gain", 0.0, 15.0)]

    # Now the post-connect set_controls completes and emits CameraEvent('controls').
    rig.frames.controls["b"]["gain"] = 25.0
    rig.core.handle(CameraEvent("b", "controls", 4, "Camera B: controls set."))
    rig.written()
    events = [(e["target"], e["name"], e["old"], e["new"]) for e in _jsonl(rig, "settings")]
    assert events == [
        ("camera_b", "gain", 0.0, 15.0),
        ("camera_b", "gain", 15.0, 25.0),
    ]
    assert read_session_info(rig.session.folder).camera_settings["b"]["gain"] == 25.0


def test_f2_failed_manual_or_superseded_exposure_triggers_auto_tune(tmp_path: Path) -> None:
    """F2: when a pending manual or superseded auto-tune fails, Core re-checks exposure."""
    # Case 1: pending manual exposure -5.0 fails after flash_count rises from 3 to 8.
    rig = Rig(tmp_path / "manual")
    rig.link.settings.update({"flash_count": 3, "flash_period_us": 1500})  # min -8
    rig.frames.controls["a"]["exposure"] = -8.0
    rig.ready()

    pending: list[tuple[str, dict[str, float]]] = []
    rig.frames.set_controls = lambda cam, c: (  # type: ignore[method-assign]
        rig.frames.control_requests.append((cam, dict(c))),
        pending.append((cam, dict(c))),
    )
    rig.core.handle(cmd.SetCameraControls("a", {"exposure": -5.0}))
    assert rig.frames.control_requests == [("a", {"exposure": -5.0})]

    rig.core.handle(cmd.ChangeSetting("flash_count", 8))  # raises min to -6
    rig.run_jobs()
    assert rig.frames.control_requests == [("a", {"exposure": -5.0})]

    rig.core.handle(
        CameraEvent("a", "error", 5, "controls not set", {"what": "controls", "error": "busy"})
    )
    assert rig.frames.control_requests == [("a", {"exposure": -5.0}), ("a", {"exposure": -6.0})]

    rig.frames.controls["a"]["exposure"] = -6.0
    rig.core.handle(CameraEvent("a", "controls", 6, "Camera A: controls set."))
    rig.written()
    assert ("camera_a", "exposure", -8.0, -6.0) in [
        (e["target"], e["name"], e["old"], e["new"]) for e in _jsonl(rig, "settings")
    ]

    # Case 2: pending superseded auto-tune -5.0 (flash_count=12) fails after flash_count drops to 8.
    rig2 = Rig(tmp_path / "superseded")
    rig2.link.settings["flash_count"] = 12  # min -5
    rig2.frames.controls["a"]["exposure"] = -8.0
    rig2.frames.controls["b"]["exposure"] = -5.0
    rig2.frames.set_controls = lambda cam, c: rig2.frames.control_requests.append(  # type: ignore[method-assign]
        (cam, dict(c))
    )
    rig2.ready()
    assert rig2.frames.control_requests == [("a", {"exposure": -5.0})]

    rig2.core.handle(cmd.ChangeSetting("flash_count", 8))  # lowers min to -6
    rig2.run_jobs()
    assert rig2.frames.control_requests == [("a", {"exposure": -5.0})]

    rig2.core.handle(
        CameraEvent("a", "error", 5, "controls not set", {"what": "controls", "error": "range"})
    )
    assert rig2.frames.control_requests == [("a", {"exposure": -5.0}), ("a", {"exposure": -6.0})]


# ====================================================================== full CaptureApp integration


def test_integration_auto_tunes_and_enforces_floor_with_test_cameras(
    tmp_path: Path, sim_setup: SimSetup
) -> None:
    cameras = {
        "a": CameraSetup(
            TestCameraLayer(SyntheticImages(1280, 800), fps=30.0, exposure=-8.0),
            "trigger",
        ),
        "b": CameraSetup(
            TestCameraLayer(
                SyntheticImages(1280, 800), fps=30.0, exposure=-5.0, exposure_auto=True
            ),
            "trigger",
        ),
    }
    app, events = start_app(tmp_path, sim_setup, cameras=cameras)
    try:
        _wait_for(
            lambda: (
                app.camera_settings("a").get("exposure") == -6.0
                and app.camera_settings("b").get("exposure") == -6.0
                and app.camera_settings("b").get("exposure_auto") is False
            )
        )
        # Manual request below -6 is refused cleanly.
        app.command(cmd.SetCameraControls("a", {"exposure": -8.0}))
        events.wait(
            out.Message,
            pred=lambda m: m.level == "error" and "12 462 us" in m.text and "-6" in m.text,
        )
        assert app.camera_settings("a")["exposure"] == -6.0
    finally:
        app.end()

    data = read_session(session_folder(tmp_path))
    assert data.info.camera_settings["a"]["exposure"] == -6.0
    assert data.info.camera_settings["b"]["exposure"] == -6.0
    assert data.info.camera_settings["b"]["exposure_auto"] is False
    cam_events = {
        (e["target"], e["name"], e["old"], e["new"]) for e in data.events if e["type"] == "settings"
    }
    assert ("camera_a", "exposure", -8.0, -6.0) in cam_events
    assert ("camera_b", "exposure_auto", True, False) in cam_events
