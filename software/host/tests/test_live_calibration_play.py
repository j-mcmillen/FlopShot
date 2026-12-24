"""The live analysis with the stored calibration files, without hardware (issue #411, "Test
without hardware"; capture-app-design.md section 16.1).

Each scenario plays a synthetic session through the app core with stored calibration files
(``live_calibration_rig.py``) and compares each live ``analysis.json`` with the result of
``flopshot-analyse --calibration real`` on a copy of the session. All the fields must be equal,
with no tolerance, but the fields that differ by design (``DIFFERENT_BY_DESIGN``: the origin, the
run, the time of the result and the time of the calculation).

Two scenarios do not compare with ``--calibration real``. A camera calibration that cannot be
used (another rotation, a damaged file) makes the record fail in ``flopshot-analyse``, but the
live analysis uses the nominal calibration for that shot (owner decision of 24 December 2026):
there the live result is equal to ``--calibration none``.

The tests with the mark ``needs_live_real`` examine the live side. They do not run while
``LiveAnalysis`` refuses the calibration "real". The other tests examine the rig, the stored files
and the replay side.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import live_calibration_rig as rig
import pytest
from live_calibration_rig import (
    Calibrate,
    Played,
    Shot,
    StoreCamera,
    camera_result,
    comparable,
    flags,
    make_store,
    play,
    replay,
)

from flopshot.calibration.store import (
    active_camera_calibration_id,
    calibration_root_for,
    camera_calibration_file,
    load_session_calibrations,
)
from flopshot.core import analysis as live_module
from flopshot.core import outputs as out
from flopshot.storage.reader import read_session_info

#: Remove this mark at the join of the branches of issue #411.
LIVE_REAL = rig.live_accepts_real()
needs_live_real = pytest.mark.skipif(
    not LIVE_REAL, reason="needs the join of #411: LiveAnalysis(calibration='real')"
)
#: The calibration of the live analysis in the scenarios. Before the join: nominal, so that the
#: tests of the rig and of the replay side run.
LIVE = live_module.CALIBRATION_REAL if LIVE_REAL else live_module.CALIBRATION_NONE

MakeRoot = Callable[[str], Path]


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return rig.make_source(tmp_path_factory.mktemp("sets"))


@pytest.fixture(scope="module")
def make_root(tmp_path_factory: pytest.TempPathFactory) -> MakeRoot:
    """A new data root for each play. Its store is the only store that the test uses."""
    return lambda name: tmp_path_factory.mktemp(name) / "data"


def _assert_equal(played: Played, expected: dict[int, dict], numbers: list[int]) -> None:
    for n in numbers:
        assert played.live[n]["origin"] == "live" and played.live[n]["run"] == 1
        assert comparable(played.live[n]) == comparable(expected[n]), f"record {n}"


def _assert_mode(played: Played, number: int, mode: str, reason: str = "") -> None:
    """``LiveWrite.calibration`` of the record: the mode, the reason and the identifiers of the
    result file. A mode with a reason has a text for the user."""
    calibration = played.calibrations[number]
    assert (calibration.mode, calibration.reason_code) == (mode, reason)
    assert bool(calibration.text) is bool(reason)
    result = played.live[number]
    assert calibration.calibration_id == result["calibration_id"]
    assert calibration.session_calibration_id == result["session_calibration_id"]


def _last_status(played: Played) -> out.LiveCalibrationStatus:
    return played.events.of(out.LiveCalibrationStatus)[-1]


# ---------------------------------------------------------------- the base case


@pytest.fixture(scope="module")
def base(source: Path, make_root: MakeRoot) -> Played:
    data_root = make_root("base")
    make_store(data_root, camera_result(source))
    return play(source, data_root, [Calibrate(), Shot(), Shot()], calibration=LIVE)


def test_the_rig_makes_the_stored_files_with_the_flow_of_the_app(
    source: Path, base: Played
) -> None:
    root = calibration_root_for(base.folder.parent)
    camera_id = active_camera_calibration_id(root)
    assert camera_id is not None and camera_calibration_file(camera_id, root).is_file()
    (session_calibration,) = load_session_calibrations(base.folder)
    assert session_calibration.session_calibration_id == base.session_calibrations[0]
    assert session_calibration.calibration_id == camera_id
    assert session_calibration.status != "fail"
    info = read_session_info(base.folder)
    assert info.extra["calibration_id"] == camera_id
    assert info.synthetic is not None  # a played session keeps the synthetic mark
    assert base.end_errors == [] and sorted(base.live) == [1, 2]


def test_replay_base_case_uses_two_cameras_and_the_stored_calibration(
    base: Played, tmp_path: Path
) -> None:
    results = replay(base, tmp_path / "real", "real")
    camera_id = active_camera_calibration_id(calibration_root_for(base.folder.parent))
    for n in (1, 2):
        assert results[n]["result"] != "failed"
        assert results[n]["calibration_id"] == camera_id
        assert results[n]["session_calibration_id"] == base.session_calibrations[0]
        assert results[n]["cameras_used"] == ["a", "b"]
        assert results[n]["shot"]["hla_deg"]["status"] != "none"


@needs_live_real
def test_live_base_case_is_equal_to_the_replay(base: Played, tmp_path: Path) -> None:
    _assert_equal(base, replay(base, tmp_path / "real", "real"), [1, 2])
    for n in (1, 2):
        _assert_mode(base, n, live_module.MODE_FULL)
    assert _last_status(base).mode == live_module.MODE_FULL


def test_live_with_the_calibration_none_is_nominal(
    source: Path, make_root: MakeRoot, tmp_path: Path
) -> None:
    """The choice "none" does not use the stored files that apply: one camera."""
    data_root = make_root("none")
    make_store(data_root, camera_result(source))
    played = play(source, data_root, [Calibrate(), Shot()], calibration="none")
    assert played.live[1]["calibration_id"] is None
    assert played.live[1]["cameras_used"] == ["a"]
    _assert_equal(played, replay(played, tmp_path / "none", "none"), [1])
    if LIVE_REAL:
        _assert_mode(played, 1, live_module.MODE_NOMINAL, live_module.REASON_CALIBRATION_OFF)


# ---------------------------------------------------------------- a change during the session


@pytest.fixture(scope="module")
def change(source: Path, make_root: MakeRoot) -> Played:
    """The second session calibration shows a unit that is turned by 1 degree."""
    data_root = make_root("change")
    make_store(data_root, camera_result(source))
    steps = [Calibrate(), Shot(), Calibrate(turn_deg=1.0), Shot()]
    return play(source, data_root, steps, calibration=LIVE)


def test_replay_uses_the_session_calibration_of_the_time_of_each_shot(
    base: Played, change: Played, tmp_path: Path
) -> None:
    results = replay(change, tmp_path / "change", "real")
    assert [results[n]["session_calibration_id"] for n in (1, 2)] == change.session_calibrations
    # The aim of the second calibration is different: the HLA of the second shot changes with it.
    before = replay(base, tmp_path / "base", "real")
    hla = [r[2]["shot"]["hla_deg"]["value"] for r in (before, results)]
    assert abs(abs(hla[1] - hla[0]) - 1.0) < 0.1


@needs_live_real
def test_live_uses_a_new_session_calibration_from_the_next_shot(
    change: Played, tmp_path: Path
) -> None:
    _assert_equal(change, replay(change, tmp_path / "real", "real"), [1, 2])
    ids = [change.live[n]["session_calibration_id"] for n in (1, 2)]
    assert ids == change.session_calibrations
    for n in (1, 2):
        _assert_mode(change, n, live_module.MODE_FULL)
    assert _last_status(change).session_calibration_id == change.session_calibrations[1]


# ---------------------------------------------------------------- a failed session calibration


@pytest.fixture(scope="module")
def failed(source: Path, make_root: MakeRoot) -> Played:
    """A good session calibration, a shot, a failed session calibration, a shot."""
    data_root = make_root("failed")
    make_store(data_root, camera_result(source))
    steps = [Calibrate(), Shot(), Calibrate(fail=True), Shot()]
    return play(source, data_root, steps, calibration=LIVE)


def test_replay_with_a_failed_session_calibration_has_no_hla(
    failed: Played, tmp_path: Path
) -> None:
    """Vision design section 11.1: the newest has the status fail, thus none applies. The
    earlier session calibration does not come back."""
    results = replay(failed, tmp_path / "real", "real")
    assert results[1]["session_calibration_id"] == failed.session_calibrations[0]
    assert results[2]["session_calibration_id"] is None
    assert results[2]["calibration_id"] is not None
    assert results[2]["cameras_used"] == ["a", "b"]
    assert results[2]["shot"]["hla_deg"]["status"] == "none"
    assert "no_session_calibration" in flags(results[2])


@needs_live_real
def test_live_with_a_failed_session_calibration_is_equal_to_the_replay(
    failed: Played, tmp_path: Path
) -> None:
    _assert_equal(failed, replay(failed, tmp_path / "real", "real"), [1, 2])
    _assert_mode(failed, 1, live_module.MODE_FULL)
    _assert_mode(
        failed, 2, live_module.MODE_NO_SESSION, live_module.REASON_SESSION_CALIBRATION_FAILED
    )
    assert failed.modes[-2:] == [live_module.MODE_FULL, live_module.MODE_NO_SESSION]


# ------------------------------------------- a camera calibration that cannot be used


@pytest.fixture(scope="module")
def mismatch(source: Path, make_root: MakeRoot) -> Played:
    """The session names a camera calibration of images that are turned by 180 degrees."""
    data_root = make_root("mismatch")
    camera = camera_result(source, rotation={"a": 180, "b": 180})
    make_store(data_root, camera)
    return play(source, data_root, [Shot()], calibration=LIVE, linked_id=camera.calibration_id)


@pytest.fixture(scope="module")
def damaged(source: Path, make_root: MakeRoot) -> Played:
    """The session names a camera calibration whose file is damaged."""
    data_root = make_root("damaged")
    camera = camera_result(source)
    root = make_store(data_root, camera)
    camera_calibration_file(camera.calibration_id, root).write_text("{", encoding="utf-8")
    return play(source, data_root, [Shot()], calibration=LIVE, linked_id=camera.calibration_id)


@pytest.fixture(scope="module")
def missing(source: Path, make_root: MakeRoot) -> Played:
    """The session names a camera calibration that is not in the store."""
    data_root = make_root("missing")
    make_store(data_root, None)
    linked_id = camera_result(source).calibration_id
    return play(source, data_root, [Shot()], calibration=LIVE, linked_id=linked_id)


@pytest.mark.parametrize(
    ("name", "error"), [("mismatch", "CalibrationMismatch"), ("damaged", "CalibrationFileError")]
)
def test_replay_fails_a_record_whose_camera_calibration_cannot_be_used(
    name: str, error: str, request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    """``flopshot-analyse --calibration real`` does not change with issue #411."""
    result = replay(request.getfixturevalue(name), tmp_path / "real", "real")[1]
    assert result["result"] == "failed" and error in result["error"]


@needs_live_real
@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("mismatch", live_module.REASON_CAMERA_CALIBRATION_MISMATCH),
        ("damaged", live_module.REASON_CAMERA_CALIBRATION_FILE),
        ("missing", live_module.REASON_CAMERA_CALIBRATION_MISSING),
    ],
)
def test_live_is_nominal_when_the_camera_calibration_cannot_be_used(
    name: str, reason: str, request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    played: Played = request.getfixturevalue(name)
    _assert_equal(played, replay(played, tmp_path / "none", "none"), [1])
    assert played.live[1]["result"] != "failed"
    assert played.live[1]["cameras_used"] == ["a"]
    _assert_mode(played, 1, live_module.MODE_NOMINAL, reason)
    status = _last_status(played)
    assert (status.mode, status.reason_code) == (live_module.MODE_NOMINAL, reason)


# ---------------------------------------------------------------- no camera calibration


@pytest.fixture(scope="module")
def no_camera(source: Path, make_root: MakeRoot) -> Played:
    """No camera calibration for the first shot. Then the user makes one: the second shot."""
    data_root = make_root("no-camera")
    make_store(data_root, None)
    steps = [Shot(), StoreCamera(camera_result(source)), Shot()]
    return play(source, data_root, steps, calibration=LIVE)


def test_replay_uses_the_camera_calibration_of_the_session_for_each_record(
    source: Path, no_camera: Played, tmp_path: Path
) -> None:
    """A difference by design. ``session.json`` names one camera calibration and no time, thus a
    replay after the session uses it also for the shots before it. The live analysis had none."""
    results = replay(no_camera, tmp_path / "real", "real")
    camera_id = camera_result(source).calibration_id
    assert [results[n]["calibration_id"] for n in (1, 2)] == [camera_id] * 2


@needs_live_real
def test_live_uses_a_new_camera_calibration_from_the_next_shot(
    no_camera: Played, tmp_path: Path
) -> None:
    _assert_equal(no_camera, replay(no_camera, tmp_path / "none", "none"), [1])
    _assert_equal(no_camera, replay(no_camera, tmp_path / "real", "real"), [2])
    _assert_mode(no_camera, 1, live_module.MODE_NOMINAL, live_module.REASON_NO_CAMERA_CALIBRATION)
    _assert_mode(
        no_camera, 2, live_module.MODE_NO_SESSION, live_module.REASON_NO_SESSION_CALIBRATION
    )
    assert no_camera.modes[-2:] == [live_module.MODE_NOMINAL, live_module.MODE_NO_SESSION]


# ---------------------------------------------------------------- a movement of the unit


@pytest.fixture(scope="module")
def moved(tmp_path_factory: pytest.TempPathFactory, make_root: MakeRoot) -> Played:
    """The unit turns between the two shots. The movement check is slow (0.5 s): an analysis
    that does not wait for ``movement.json`` always has the movement status "not_run"."""
    source = rig.make_moved_source(tmp_path_factory.mktemp("moved-source"))
    data_root = make_root("moved")
    make_store(data_root, camera_result(source))
    steps = [Calibrate(background=True), Shot(), Shot()]
    return play(source, data_root, steps, calibration=LIVE, movement_delay_s=0.5)


def test_replay_finds_the_movement_at_the_first_shot_after_it(
    moved: Played, tmp_path: Path
) -> None:
    results = replay(moved, tmp_path / "real", "real")
    assert "unit_moved" not in flags(results[1])
    assert "unit_moved" in flags(results[2])


@needs_live_real
def test_live_finds_the_movement_at_the_first_shot_after_it(moved: Played, tmp_path: Path) -> None:
    """Vision design section 6.7: the live analysis starts after ``movement.json`` is there."""
    _assert_equal(moved, replay(moved, tmp_path / "real", "real"), [1, 2])
    assert "unit_moved" not in flags(moved.live[1])
    assert "unit_moved" in flags(moved.live[2])
