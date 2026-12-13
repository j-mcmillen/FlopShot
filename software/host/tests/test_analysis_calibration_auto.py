"""``flopshot-analyse --calibration auto`` (finding F10 of the review of pull request #202): a
session with the synthetic mark stays ``synthetic``, also when its ``session.json`` names a
camera calibration (the core writes ``calibration_id`` into each session when a camera
calibration is stored)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from flopshot.analysis import cli
from flopshot.storage import names
from flopshot.storage.reader import read_session
from flopshot.synth.cli import full_swing_session
from flopshot.synth.session import write_session

CAM_ID = "cam-0123456789abcdef"


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("auto-made")
    session = write_session(
        full_swing_session(seed=7, shots=1, scale=0.25, distance_m=0.6, name="auto"), root
    )
    return session.folder


def _edit(folder: Path, *, calibration_id: str | None, synthetic: bool) -> None:
    path = folder / names.SESSION_JSON
    data = json.loads(path.read_text(encoding="utf-8"))
    if calibration_id is not None:
        data["calibration_id"] = calibration_id
    if not synthetic:
        data.pop("synthetic", None)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")


@pytest.fixture
def folder(made: Path, tmp_path: Path) -> Path:
    import shutil

    target = tmp_path / made.name
    shutil.copytree(made, target)
    return target


def test_a_synthetic_session_with_a_calibration_id_stays_synthetic(folder: Path) -> None:
    _edit(folder, calibration_id=CAM_ID, synthetic=True)
    data = read_session(folder)
    assert data.info.synthetic is not None
    assert data.info.extra.get("calibration_id") == CAM_ID
    choice = cli.select_calibration(cli.CALIBRATION_AUTO, data)
    assert choice.name == cli.CALIBRATION_SYNTHETIC
    # ``real`` can still be selected by name.
    assert cli.select_calibration(cli.CALIBRATION_REAL, data).name == cli.CALIBRATION_REAL


def test_a_real_session_with_a_calibration_id_is_real(folder: Path) -> None:
    _edit(folder, calibration_id=CAM_ID, synthetic=False)
    data = read_session(folder)
    assert cli.select_calibration(cli.CALIBRATION_AUTO, data).name == cli.CALIBRATION_REAL


def test_sessions_without_a_calibration_id(folder: Path) -> None:
    data = read_session(folder)
    assert cli.select_calibration(cli.CALIBRATION_AUTO, data).name == cli.CALIBRATION_SYNTHETIC
    _edit(folder, calibration_id=None, synthetic=False)
    data = read_session(folder)
    assert cli.select_calibration(cli.CALIBRATION_AUTO, data).name == cli.CALIBRATION_NONE
