"""Rules of the state "session calibration" (review R1-N3, R1-N4 and R1-N6 of pull request
#202): a value of session.json that is not valid locks the gate; a disk error of the
calibration record refuses before the lock; the badge shows the lock first."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import core_rig
import pytest
from test_calibration_integration import _calibrated_rig

from flopshot.calibration.store import session_calibration_state_from
from flopshot.core import commands as cmd
from flopshot.core.calibration import CalibrationManager
from flopshot.ui.status import calibration_text


@pytest.mark.parametrize(
    ("value", "active", "problem"),
    [
        (None, False, False),  # no key
        ({"active": False, "utc": "x"}, False, False),
        ({"active": True, "utc": "x"}, True, False),
        ("yes", True, True),
        ({"active": "false"}, True, True),
        ({"utc": "x"}, True, True),
        ([], True, True),
    ],
)
def test_the_value_of_session_json(value: object, active: bool, problem: bool) -> None:
    extra = {} if value is None else {"session_calibration_state": value}
    got_active, got_problem = session_calibration_state_from(extra)
    assert got_active is active
    assert (got_problem is not None) is problem


def test_a_value_that_is_not_valid_locks_the_gate_with_a_warning(tmp_path: Path) -> None:
    rig = core_rig.Rig(tmp_path / "rig")
    rig.ready()
    extra = dict(rig.session.info.extra)
    extra["session_calibration_state"] = {"active": "maybe"}
    rig.session.update(extra=extra)
    rig.core.calibration = CalibrationManager(rig.core)  # the app opens the session again
    assert rig.core.calibration.session_cal_active is True
    assert rig.core.tee_may_open() != ""
    rig.core.calibration.warn_at_start()
    assert any("not valid" in m for m in rig.messages("warning"))
    # Leaving the state writes a valid value.
    rig.core.handle(cmd.SetSessionCalibrationState(False))
    rig.run_jobs()
    rig.writer.flush()
    assert rig.session.info.extra["session_calibration_state"]["active"] is False
    assert CalibrationManager(rig.core).session_cal_active is False


def test_a_missing_key_is_not_active(tmp_path: Path) -> None:
    rig = core_rig.Rig(tmp_path / "rig")
    rig.ready()
    assert "session_calibration_state" not in rig.session.info.extra
    assert CalibrationManager(rig.core).session_cal_active is False


def test_a_disk_error_of_the_calibration_record_refuses_before_the_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, p, fix_fr = _calibrated_rig(tmp_path)

    def no_disk() -> int:
        raise OSError("test: the disk is full")

    monkeypatch.setattr(rig.session, "allocate_calibration", no_disk)
    sent_before = list(rig.link.commands)
    rig.core.handle(
        cmd.RunSessionCalibration(
            level_reference="mat", frames_a=(fix_fr.images["a"],), frames_b=(fix_fr.images["b"],)
        )
    )
    rig.run_jobs()
    assert rig.core.calibration.session_cal_active is False
    assert rig.core.tee_may_open() == rig.core.tee.may_open()
    assert any("calibration record cannot be made" in m for m in rig.messages("error"))
    assert list(rig.link.commands) == sent_before


def test_the_badge_shows_the_lock_also_when_the_unit_moved() -> None:
    cal = SimpleNamespace(
        session_cal_active=True,
        movement="moved",
        camera_problem="",
        camera_calibration_id="cam-0123456789abcdef",
        camera_optics="final",
    )
    text, _colour, tip = calibration_text(cal)
    assert "gate locked" in text.lower()
    assert "moved" in tip
    cal.session_cal_active = False
    assert calibration_text(cal)[0] == "UNIT MOVED"
