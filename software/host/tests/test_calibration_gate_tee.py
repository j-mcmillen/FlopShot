"""The ball gate lock of the state "session calibration" with the tee watcher (review R1-N2
of pull request #202): the tee rig of ``test_tee_core.py`` sees a still ball, but the
lock of the core (``Core.tee_may_open``) stops ``ball present``, and the detector of the ball does
not run in this state (issue #675)."""

from __future__ import annotations

from pathlib import Path

import core_set
import numpy as np
import pytest
from test_calibration_integration import _write_test_fixture
from test_tee_core import TeeRig, _armed_and_watching

import flopshot.core.calibration as core_calibration
from flopshot.calibration.store import save_camera_calibration
from flopshot.core import commands as cmd
from flopshot.link.protocol import dumps_record
from flopshot.synth.arrangement import Arrangement, place
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import exact_result
from flopshot.synth.flash import FlashPattern
from flopshot.synth.scene import Mat, Scene, Strobe
from flopshot.synth.shot import render_frames
from flopshot.teewatch.types import TeeWatchConfig, TeeZone


def test_the_state_stops_ball_present_and_its_end_lets_it_go(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The fixture is seen while the state is active (B1 near the tee): "present".
    seen = {"value": "present"}
    monkeypatch.setattr(core_calibration, "fixture_presence", lambda *a, **k: seen["value"])
    t = _armed_and_watching(tmp_path)
    t.core.handle(cmd.SetSessionCalibrationState(True))
    t.rig.run_jobs()
    t.watch_frames(2.0)  # a still ball for more than 1 s: the tee watcher would open the gate
    assert "ball present" not in t.sent()
    # Two rules stop it: the lock of the core, and no status (the detector stops, issue #675).
    assert t.core.tee_may_open().startswith("Session calibration is active")
    assert t.core.tee.status is None and t.core.tee.may_open() != ""

    # The fixture is removed: the presence check gives "absent", the state ends, and the
    # tee watcher opens the gate with the next frames.
    seen["value"] = "absent"
    t.watch_frames(1.5)
    assert t.core.calibration.session_cal_active is False
    assert "ball present" in t.sent()


def _feed_real_watch_pair(
    t: TeeRig, images: dict[str, np.ndarray], seconds: float, *, flash_div: int = 2
) -> None:
    """Feed ``seconds`` of watch frames using real 1280x800 images through the tee watcher."""
    period_us = 1_000_000 // 19
    n = round(seconds * 1e6 / period_us)
    dark = np.zeros_like(images["a"])
    for _ in range(n):
        i = t.frame_i
        t.frame_i += 1
        trigger_s = (t.start_us + i * period_us) / 1e6
        lit = flash_div > 0 and i % flash_div == 0
        t_s = trigger_s + 0.03
        t.rig.clock.set_ns(round(t_s * 1_000_000_000))
        for cam in ("a", "b"):
            img = np.array(images[cam] if lit else dark)
            t.rig.frame(cam, t_s, image=img)
        t.rig.run_jobs()
        if i % 4 == 0:
            t.tick(t_s)


def test_real_images_moved_fixture_and_tee_watcher_handoff(tmp_path: Path) -> None:
    """Issue #247 end-to-end without mocking ``fixture_presence``:
    1. A brand-new session starts idle (ball gate not locked by default).
    2. Calibrating with the fixture locks the gate even though tee watcher sees B1 at the tee.
    3. Moving the calibrated fixture (6 cm, 10 cm, 5 deg) keeps the gate locked.
    4. Removing the fixture and placing a single golf ball on the tee clears calibration mode
       and lets the tee watcher send ``ball present``.
    """
    p = place(Arrangement(0.25, "toed"), 0.60)
    cam_cal = exact_result(synthetic_camera_calibration(p.rig, calibration_id="cam-exact"))
    fix0 = dict(core_set.scene("fixture-room").images)
    fix_shift6 = dict(core_set.scene("fixture-room-shift6").images)
    fix_shift10 = dict(core_set.scene("fixture-room-shift10").images)
    fix_turn5 = dict(core_set.scene("fixture-room-turn5").images)
    ball_on_tee = dict(core_set.scene("room-no-fixture").images)
    empty = dict(
        render_frames(
            Scene((Mat(p.geometry),), Strobe()),
            p.rig,
            FlashPattern(first_us=1_000_000, count=1, width_us=16).flashes(),
            seed=12,
        ).images
    )

    t = TeeRig(tmp_path)
    store = tmp_path / "calibrations"
    save_camera_calibration(cam_cal, store, active=True)
    _write_test_fixture(store)
    t.core.calibration = core_calibration.CalibrationManager(t.core, calibration_root=store)

    # New session starts idle (not locked).
    assert t.core.calibration.session_cal_active is False

    # Configure tee zones on B1 / tee position (from room-no-fixture: a~(251,562), b~(280,544)).
    zones = {"a": TeeZone(251.0, 562.0, 75.0), "b": TeeZone(280.0, 544.0, 75.0)}
    t.core.handle(
        cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones, lit=True, flash_min_delta=2.0))  # type: ignore[arg-type]
    )
    t.rig.run_jobs()
    t.tick(1.1)
    t.arm()
    t.watch_start(2.0)
    t.state(gate="closed", watch=True)

    # Run session calibration on the fixture -> enters calibration mode and locks the gate.
    t.core.handle(
        cmd.RunSessionCalibration(
            level_reference="mat", frames_a=(fix0["a"],), frames_b=(fix0["b"],)
        )
    )
    t.rig.run_jobs()
    t.rig.writer.flush()
    assert t.core.calibration.session_calibration is not None
    assert t.core.calibration.session_calibration.status != "fail"
    assert t.core.calibration.session_cal_active is True

    # Feed calibrated fixture watch frames: B1 is at the tee, but the gate stays locked and the
    # detector does not run (issue #675).
    _feed_real_watch_pair(t, fix0, 1.5)
    assert t.core.tee_may_open().startswith("Session calibration is active")
    assert t.core.tee.status is None
    assert "ball present" not in t.sent()

    # Move the calibrated fixture without re-calibrating -> gate stays locked (also across disarm
    # and next arm, spec 14.6).
    _feed_real_watch_pair(t, fix_shift6, 1.2)
    assert t.core.calibration.session_cal_active is True
    assert "ball present" not in t.sent()

    def _rearm(next_start_s: float) -> None:
        t.core.handle(cmd.Stop())
        t.rig.run_jobs()
        t.watch_stop("stop")
        t.rig.feed([dumps_record({"t": "state", "state": "idle", "mode": "normal"})])
        t.rig.run_jobs()
        assert t.core.calibration.session_cal_active is True
        t.tick(next_start_s - 0.5)
        t.arm()
        t.watch_start(next_start_s)
        t.state(gate="closed", watch=True)

    for moved_imgs, start_s in ((fix_shift10, 10.0), (fix_turn5, 20.0)):
        _rearm(start_s)
        _feed_real_watch_pair(t, moved_imgs, 1.5)
        assert t.core.calibration.session_cal_active is True
        assert "ball present" not in t.sent()

    # Disarm, remove the fixture, and arm again -> empty mat gives "absent", calibration mode
    # ends, and no ball present is sent until a golf ball is placed on the tee.
    _rearm(30.0)
    _feed_real_watch_pair(t, empty, 2.2)
    assert t.core.calibration.session_cal_active is False
    assert "ball present" not in t.sent()

    # Place a single golf ball on the tee -> tee watcher opens the gate cleanly.
    _feed_real_watch_pair(t, ball_on_tee, 1.5)
    assert "ball present" in t.sent()
