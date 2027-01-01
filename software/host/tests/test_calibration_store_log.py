"""The calibration store: the log for a file that it cannot use (issue #364), and the times of
the session calibrations that it reads (issue #482)."""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from test_storage_factory import shot_record

from flopshot.analysis.calibration import MovementStatus, SessionCalibration
from flopshot.calibration.store import (
    RealCalibrationProvider,
    load_record_movement,
    load_session_calibrations,
    save_record_movement,
    save_session_calibration,
    select_session_calibration_for_time,
)
from flopshot.storage.model import ShotRecord
from flopshot.storage.reader import read_session
from flopshot.storage.session import Session

T0 = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
LOGGER = "flopshot.calibration.store"


def _calibration(number: int) -> SessionCalibration:
    return SessionCalibration(
        session_calibration_id=f"sc-2026-12-20-{number}",
        calibration_id="cam-0123456789abcdef",
        fixture_id="fix-1",
        created_utc=T0 + timedelta(minutes=number),
        status="ok",
        R_unit_fixture=np.eye(3),
        t_unit_fixture=np.array([0.6, 0.0, 0.0]),
        t_unit_cam_b=np.array([0.0, 0.25, 0.0]),
        distance_m=0.6,
        aim_sigma_deg=0.04,
        level_sigma_deg=0.04,
    )


@pytest.mark.parametrize("content", ["{not json", '{"session_calibration_id": "sc-2026-12-20-2"}'])
def test_a_damaged_newest_session_calibration_is_in_the_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, content: str
) -> None:
    """The records use the older session calibration, as before; the log tells the file."""
    session = Session.create(tmp_path, "s", computer="PC")
    session.close()
    for number in (1, 2):
        newest = save_session_calibration(
            session.folder, _calibration(number), update_session_json=False
        )
    with caplog.at_level(logging.WARNING, LOGGER):
        assert len(load_session_calibrations(session.folder)) == 2
    assert caplog.messages == []

    newest.write_text(content, encoding="utf-8")
    with caplog.at_level(logging.WARNING, LOGGER):
        found = load_session_calibrations(session.folder)
    chosen = select_session_calibration_for_time(found, T0 + timedelta(hours=1))
    assert chosen is not None and chosen.session_calibration_id == "sc-2026-12-20-1"
    (message,) = caplog.messages
    assert "sc-2026-12-20-2.json is not used: " in message
    assert "JSONDecodeError" in message or "KeyError" in message


def test_a_damaged_movement_file_is_in_the_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    record = tmp_path / "0001_shot"
    record.mkdir()
    with caplog.at_level(logging.WARNING, LOGGER):
        assert load_record_movement(record) is None  # no file: normal, no log
        path = save_record_movement(record, MovementStatus("moved"))
        assert load_record_movement(record) == MovementStatus("moved")
        assert caplog.messages == []
        path.write_text("[]", encoding="utf-8")
        assert load_record_movement(record) is None
    (message,) = caplog.messages
    assert "movement.json of 0001_shot is not used: AttributeError" in message


def test_a_session_calibration_keeps_its_time_to_the_microsecond(tmp_path: Path) -> None:
    """Issue #482: each time that the store read was in January 1970."""
    session = Session.create(tmp_path, "s", computer="PC")
    session.close()
    made = replace(_calibration(1), created_utc=datetime(2026, 12, 20, 12, 0, 1, 234567, UTC))
    path = save_session_calibration(session.folder, made)
    assert json.loads(path.read_text("utf-8"))["created_utc"] == "2026-12-20T12:00:01.234567Z"
    (found,) = load_session_calibrations(session.folder)
    assert found.created_utc == made.created_utc

    # The same text again after a read and a write.
    again = save_session_calibration(session.folder, found)
    assert json.loads(again.read_text("utf-8"))["created_utc"] == "2026-12-20T12:00:01.234567Z"

    # Without the file, the provider reads the copy of session.json.
    path.unlink()
    provider = RealCalibrationProvider(tmp_path / "store")
    newest, calibration_id = provider.selection(read_session(session.folder), None)
    assert newest is not None and newest.created_utc == made.created_utc
    assert calibration_id == made.calibration_id


@pytest.mark.parametrize(
    ("offset_us", "number"), [(-1, 1), (0, 2), (1, 2)], ids=["before", "same", "after"]
)
def test_a_record_gets_the_session_calibration_of_its_time(
    tmp_path: Path, offset_us: int, number: int
) -> None:
    """The time of the record and the times of the calibrations have the same scale, to the
    microsecond."""
    session = Session.create(tmp_path, "s", computer="PC")
    session.close()
    for n in (1, 2):
        save_session_calibration(session.folder, _calibration(n))
    when = _calibration(2).created_utc + timedelta(microseconds=offset_us)
    record = shot_record(1)
    assert isinstance(record, ShotRecord)
    record = replace(record, created_utc=when.strftime("%Y-%m-%dT%H:%M:%S.%fZ"))
    provider = RealCalibrationProvider(tmp_path / "store")
    chosen, _ = provider.selection(read_session(session.folder), record)
    assert chosen is not None and chosen.session_calibration_id == f"sc-2026-12-20-{number}"
