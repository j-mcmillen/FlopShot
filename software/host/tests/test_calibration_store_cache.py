"""The option ``cache`` of ``RealCalibrationProvider`` (issue #411): the live analysis reads the
calibration files again for each record, ``flopshot-analyse`` reads them one time."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_calibration_camera import _exact, _session_with_two_calibrations, _shot

from flopshot.calibration.result import CalibrationFileError
from flopshot.calibration.store import (
    RealCalibrationProvider,
    save_camera_calibration,
)
from flopshot.storage.names import CALIBRATIONS_DIR
from flopshot.storage.reader import SessionData, read_session

NEWEST = "sc-2026-12-20-2.json"


@pytest.fixture
def made(tmp_path: Path) -> tuple[Path, str, SessionData]:
    """An empty store, the identifier of a camera calibration, and a session with two session
    calibrations of it (minutes 0 and 10)."""
    res = _exact()
    folder = _session_with_two_calibrations(tmp_path, res.calibration_id, res.stereo.t_unit_cam_b)
    return tmp_path / "cals", res.calibration_id, read_session(folder)


@pytest.mark.parametrize("cache", [True, False])
def test_a_new_session_calibration_and_a_new_camera_calibration(
    made: tuple[Path, str, SessionData], tmp_path: Path, cache: bool
) -> None:
    root, cal_id, session = made
    newest = session.folder / CALIBRATIONS_DIR / NEWEST
    content = newest.read_bytes()
    newest.unlink()
    provider = RealCalibrationProvider(root, cache=cache)
    first = provider.calibration(session, tmp_path, _shot(1, 12))
    assert first.camera_calibration is None
    assert first.session_calibration is not None
    assert first.session_calibration.session_calibration_id == "sc-2026-12-20-1"

    newest.write_bytes(content)
    save_camera_calibration(_exact(), root)
    second = provider.calibration(session, tmp_path, _shot(2, 12))
    assert second.session_calibration is not None
    if cache:  # flopshot-analyse: as before
        assert second.camera_calibration is None
        assert second.session_calibration is first.session_calibration
    else:
        assert second.camera_calibration is not None
        assert second.camera_calibration.calibration_id == cal_id
        assert second.session_calibration.session_calibration_id == "sc-2026-12-20-2"
        # A record before the new session calibration keeps the older one.
        early = provider.calibration(session, tmp_path, _shot(3, 2)).session_calibration
        assert early is not None and early.session_calibration_id == "sc-2026-12-20-1"


@pytest.mark.parametrize("cache", [True, False])
def test_a_camera_calibration_file_that_is_damaged_later(
    made: tuple[Path, str, SessionData], tmp_path: Path, cache: bool
) -> None:
    root, _, session = made
    path = save_camera_calibration(_exact(), root)
    provider = RealCalibrationProvider(root, cache=cache)
    assert provider.calibration(session, tmp_path, _shot(1, 2)).camera_calibration is not None
    path.write_text("{", encoding="utf-8")
    if cache:
        assert provider.calibration(session, tmp_path, _shot(2, 2)).camera_calibration is not None
    else:
        with pytest.raises(CalibrationFileError):
            provider.calibration(session, tmp_path, _shot(2, 2))


def test_the_cache_is_the_default() -> None:
    assert RealCalibrationProvider().cache


def test_the_selection_without_a_record_is_the_newest(
    made: tuple[Path, str, SessionData],
) -> None:
    root, cal_id, session = made
    provider = RealCalibrationProvider(root, cache=False)
    scal, cid = provider.selection(session, None)
    assert scal is not None and scal.session_calibration_id == "sc-2026-12-20-2"
    assert cid == cal_id
    assert provider.stored_camera_calibration(session, cid) is None
    save_camera_calibration(_exact(), root)
    stored = provider.stored_camera_calibration(session, cid)
    assert stored is not None and stored.calibration_id == cal_id
