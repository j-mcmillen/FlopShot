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

The other tests examine the rig, the stored files and the replay side.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import live_calibration_rig as rig
import pytest
from live_calibration_rig import (
    Calibrate,
    Played,
    Shot,
    StoreCamera,
    Turn,
    camera_result,
    changed_camera_result,
    comparable,
    flags,
    make_store,
    play,
    replay,
)

from flopshot.analysis import cli as analyse_cli
from flopshot.calibration.store import (
    SessionCalibrationChoiceError,
    active_camera_calibration_id,
    calibration_root_for,
    camera_calibration_file,
    chosen_session_calibration,
    load_session_calibrations,
)
from flopshot.core import analysis as live_module
from flopshot.core import outputs as out
from flopshot.storage.reader import read_session_info

#: The calibration of the live analysis in the scenarios.
LIVE = live_module.CALIBRATION_REAL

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


def _assert_no_ball_values(result: dict) -> None:
    """The path of the ball needs the calibration of the two cameras (issue #627)."""
    assert result["result"] == "failed" and "not calibrated" in result["error"]
    assert result["cameras_used"] == []
    assert result["shot"]["ball_speed_mps"]["status"] == "none"


def test_live_base_case_is_equal_to_the_replay(base: Played, tmp_path: Path) -> None:
    _assert_equal(base, replay(base, tmp_path / "real", "real"), [1, 2])
    for n in (1, 2):
        _assert_mode(base, n, live_module.MODE_FULL)
    assert _last_status(base).mode == live_module.MODE_FULL


def test_live_with_the_calibration_none_is_nominal(
    source: Path, make_root: MakeRoot, tmp_path: Path
) -> None:
    """The choice "none" does not use the stored files that apply: no ball values."""
    data_root = make_root("none")
    make_store(data_root, camera_result(source))
    played = play(source, data_root, [Calibrate(), Shot()], calibration="none")
    assert played.live[1]["calibration_id"] is None
    _assert_no_ball_values(played.live[1])
    _assert_equal(played, replay(played, tmp_path / "none", "none"), [1])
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


def test_live_with_a_failed_session_calibration_is_equal_to_the_replay(
    failed: Played, tmp_path: Path
) -> None:
    _assert_equal(failed, replay(failed, tmp_path / "real", "real"), [1, 2])
    _assert_mode(failed, 1, live_module.MODE_FULL)
    _assert_mode(
        failed, 2, live_module.MODE_NO_SESSION, live_module.REASON_SESSION_CALIBRATION_FAILED
    )
    assert failed.modes[-2:] == [live_module.MODE_FULL, live_module.MODE_NO_SESSION]


# ---------------------------- a session calibration that is made after the shots (issue #693)


@pytest.fixture(scope="module")
def late(source: Path, make_root: MakeRoot) -> Played:
    """A failed session calibration, two shots, then a good session calibration. The unit did not
    move."""
    data_root = make_root("late")
    make_store(data_root, camera_result(source))
    steps = [Calibrate(fail=True), Shot(), Shot(), Calibrate()]
    return play(source, data_root, steps, calibration=LIVE)


def test_a_session_without_a_good_session_calibration_records_each_shot(late: Played) -> None:
    """The session calibration failed: each shot still has its record with the pictures of the two
    cameras and a live result. Only the values that need the target line are missing."""
    records = sorted((late.folder / "records").iterdir())
    assert [r.name for r in records] == ["0001_shot", "0002_shot"]
    for n, record in enumerate(records, start=1):
        assert (record / "shot.json").is_file()
        assert list(record.glob("cam_a_*")) and list(record.glob("cam_b_*"))
        assert late.live[n]["cameras_used"] == ["a", "b"]
        assert late.live[n]["shot"]["ball_speed_mps"]["status"] != "none"
        assert late.live[n]["shot"]["hla_deg"]["status"] == "none"
    assert late.end_errors == []


@pytest.mark.parametrize("how", ["latest", "id", "file"])
def test_the_records_get_a_session_calibration_that_was_made_after_them(
    base: Played, late: Played, tmp_path: Path, how: str
) -> None:
    """Without the option, no session calibration applies (vision design, section 11.1). With it,
    the values are those of a session whose calibration was made before the shots."""
    given = late.session_calibrations[1]
    file = late.folder / "calibrations" / f"{given}.json"
    choice = {"latest": "latest", "id": given, "file": str(file)}[how]
    results = replay(late, tmp_path / "late", "real", "--session-calibration", choice)
    for n in (1, 2):
        assert results[n]["session_calibration_id"] == given
        by_hand = results[n]["session_calibration_by_hand"]
        assert by_hand["created_utc"] == json.loads(file.read_text("utf-8"))["created_utc"]
        assert (by_hand["after_record"], by_hand["other_session"]) == (True, False)
        assert results[n]["shot"]["hla_deg"]["status"] != "none"
        for key in ("ball_speed_mps", "vla_deg", "hla_deg"):
            found, want = (r[n]["shot"][key]["value"] for r in (results, base.live))
            assert found == pytest.approx(want, abs=1e-6)


def test_the_result_tells_who_selected_the_session_calibration(
    base: Played, late: Played, tmp_path: Path
) -> None:
    """One before the shots, by the automatic rule and by hand. Then a file of another session."""
    for result in replay(base, tmp_path / "auto", "real").values():
        assert "session_calibration_by_hand" not in result
    for result in replay(
        base, tmp_path / "hand", "real", "--session-calibration", "latest"
    ).values():
        by_hand = result["session_calibration_by_hand"]
        assert (by_hand["after_record"], by_hand["other_session"]) == (False, False)
    file = base.folder / "calibrations" / f"{base.session_calibrations[0]}.json"
    for result in replay(
        late, tmp_path / "other", "real", "--session-calibration", str(file)
    ).values():
        assert result["session_calibration_by_hand"]["other_session"] is True


def test_the_command_tells_that_a_later_session_calibration_is_there(
    late: Played, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    results = replay(late, tmp_path / "late", "real")
    assert [results[n]["session_calibration_id"] for n in (1, 2)] == [None, None]
    printed = capsys.readouterr().out
    assert "2 shot record(s) have no session calibration (1-2)" in printed
    folder = tmp_path / "late" / late.folder.name
    assert (
        f'flopshot-analyse "{folder}" --records 1-2 --calibration real '
        "--session-calibration latest --force"
    ) in printed
    assert "would lose" not in printed


@pytest.fixture(scope="module")
def mixed(source: Path, make_root: MakeRoot) -> Played:
    """A good session calibration, a shot, a failed one, a shot, then one of a unit that is turned
    by 1 degree."""
    data_root = make_root("mixed")
    make_store(data_root, camera_result(source))
    steps = [Calibrate(), Shot(), Calibrate(fail=True), Shot(), Calibrate(turn_deg=1.0)]
    return play(source, data_root, steps, calibration=LIVE)


def _hint_arguments(printed: str) -> list[str]:
    """The arguments of the command in the output, without the session folder."""
    (line,) = [row for row in printed.splitlines() if row.strip().startswith("flopshot-analyse")]
    return line.split('" ', 1)[1].split()


def test_the_command_of_the_hint_keeps_the_good_session_calibration_of_a_record(
    mixed: Played, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Record 1 has its own good session calibration: the command of the hint does not change it."""
    replay(mixed, tmp_path / "first", "real")
    printed = capsys.readouterr().out
    assert "1 shot record(s) have no session calibration (2)" in printed
    assert "1 other shot record(s) (1) would lose the session calibration" in printed
    arguments = _hint_arguments(printed)
    folder = tmp_path / "first" / mixed.folder.name
    assert analyse_cli.main([str(folder), *arguments]) == 0
    assert not list(folder.glob("records/0001_shot/analysis_2.json"))
    (path,) = folder.glob("records/0002_shot/analysis_2.json")
    new = json.loads(path.read_text(encoding="utf-8"))
    assert new["session_calibration_id"] == mixed.session_calibrations[2]
    # Also when the user selected only the record without one.
    replay(mixed, tmp_path / "second", "real", "--records", "2")
    assert "(1) would lose the session calibration" in capsys.readouterr().out


def test_without_force_the_command_tells_that_the_given_calibration_was_not_used(
    late: Played, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The records have a result of the same versions: the option alone does nothing."""
    replay(late, tmp_path / "late", "real")
    folder = tmp_path / "late" / late.folder.name
    command = [str(folder), "--calibration", "real", "--session-calibration", "latest"]
    capsys.readouterr()
    assert analyse_cli.main(command) == 0
    summary = capsys.readouterr().out.splitlines()[-1]
    assert "THE GIVEN SESSION CALIBRATION WAS NOT USED for 2 record(s) (1-2)" in summary
    assert "Give --force" in summary
    assert not list(folder.glob("records/*/analysis_2.json"))
    assert analyse_cli.main([*command, "--force"]) == 0
    assert "WAS NOT USED" not in capsys.readouterr().out
    assert len(list(folder.glob("records/*/analysis_2.json"))) == 2


def test_a_failed_session_calibration_is_never_used_by_hand(
    late: Played, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    failed_id = late.session_calibrations[0]
    assert not replay(late, tmp_path / "a", "real", "--session-calibration", failed_id)
    assert "it is never used" in capsys.readouterr().err
    assert not replay(late, tmp_path / "b", "real", "--session-calibration", "sc-2020-01-01-9")
    assert "no session calibration sc-2020-01-01-9" in capsys.readouterr().err
    assert not replay(late, tmp_path / "c", "none", "--session-calibration", "latest")
    assert "only for --calibration real" in capsys.readouterr().err
    other = tmp_path / "other.json"
    other.write_text("[]", encoding="utf-8")
    assert not replay(late, tmp_path / "d", "real", "--session-calibration", str(other))
    assert "cannot be read as a session calibration" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("key", "value", "text"),
    [
        ("t_unit_fixture", [float("nan"), 0.0, 0.6], "not a finite number: t_unit_fixture"),
        ("aim_sigma_deg", float("inf"), "not a finite number: aim_sigma_deg"),
        ("R_unit_fixture", [[float("nan")] * 3] * 3, "not a finite number: R_unit_fixture"),
        ("R_unit_fixture", [[2, 0, 0], [0, 1, 0], [0, 0, 1]], "is not a rotation"),
        ("R_unit_fixture", [[-1, 0, 0], [0, 1, 0], [0, 0, 1]], "is not a rotation"),
    ],
)
def test_a_session_calibration_with_bad_numbers_is_refused_by_hand(
    late: Played, tmp_path: Path, key: str, value: object, text: str
) -> None:
    """Python reads and writes NaN and Infinity in JSON, thus a file can have them."""
    good = late.folder / "calibrations" / f"{late.session_calibrations[1]}.json"
    data = json.loads(good.read_text(encoding="utf-8"))
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({**data, key: value}), encoding="utf-8")
    assert chosen_session_calibration(late.folder, str(good)).status != "fail"
    with pytest.raises(SessionCalibrationChoiceError, match=text):
        chosen_session_calibration(late.folder, str(bad))


@pytest.fixture(scope="module")
def all_late(source: Path, make_root: MakeRoot) -> Played:
    """No calibration at all for two shots. Then the camera calibration and the session calibration
    of the same unit."""
    data_root = make_root("all-late")
    make_store(data_root, None)
    steps = [Shot(), Shot(), StoreCamera(camera_result(source)), Calibrate()]
    return play(source, data_root, steps, calibration=LIVE)


def test_the_records_get_the_two_calibrations_that_were_made_after_them(
    source: Path, base: Played, all_late: Played, tmp_path: Path
) -> None:
    """The safety net of a session at a new place: also the camera calibration came after the shots.
    The values are those of a session that had the two calibrations before."""
    assert [all_late.live[n]["calibration_id"] for n in (1, 2)] == [None, None]
    results = replay(all_late, tmp_path / "late", "real", "--session-calibration", "latest")
    for n in (1, 2):
        assert results[n]["calibration_id"] == camera_result(source).calibration_id
        assert results[n]["session_calibration_id"] == all_late.session_calibrations[0]
        for key in ("ball_speed_mps", "vla_deg", "hla_deg"):
            found, want = (r[n]["shot"][key]["value"] for r in (results, base.live))
            assert found == pytest.approx(want, abs=1e-6)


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
    _assert_no_ball_values(played.live[1])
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


# ------------------------------------- a new camera calibration after a session calibration


@pytest.fixture(scope="module")
def new_camera(source: Path, make_root: MakeRoot) -> Played:
    data_root = make_root("new-camera")
    first = camera_result(source)
    make_store(data_root, first)
    second = StoreCamera(changed_camera_result(first), solves_again=True)
    return play(source, data_root, [Calibrate(), Shot(), second, Shot()], calibration=LIVE)


def test_a_new_camera_calibration_applies_with_a_new_session_calibration(
    source: Path, new_camera: Played, tmp_path: Path
) -> None:
    """Owner decision of 25 December 2026: the shots use the new camera calibration, and the
    horizontal launch angle stays. ``flopshot-analyse`` finds the same."""
    played = new_camera
    _assert_equal(played, replay(played, tmp_path / "real", "real"), [1, 2])
    first = camera_result(source)
    new_id = changed_camera_result(first).calibration_id
    assert [played.live[n]["calibration_id"] for n in (1, 2)] == [first.calibration_id, new_id]
    assert [played.live[n]["session_calibration_id"] for n in (1, 2)] == [
        *played.session_calibrations,
        *played.solved_again,
    ]
    for n in (1, 2):
        assert played.live[n]["shot"]["hla_deg"]["status"] != "none"
        _assert_mode(played, n, live_module.MODE_FULL)
    # The new pair is not the old one with another name: the solve used the other lens.
    old, new = load_session_calibrations(played.folder)
    assert (old.calibration_id, new.calibration_id) == (first.calibration_id, new_id)
    assert abs(new.distance_m - old.distance_m) > 1e-5
    # No warning at any time, and the session names the new camera calibration.
    states = [e for e in played.events.of(out.LiveCalibrationStatus) if e.mode == "full"]
    assert {e.reason_code for e in states} == {""}
    assert states[-1].session_calibration_id == played.solved_again[0]
    assert read_session_info(played.folder).extra["calibration_id"] == new_id


# --------------------------- the state between the shots with a camera calibration of no use


def test_a_rotation_mismatch_at_the_start_is_not_no_camera_calibration(
    source: Path, make_root: MakeRoot, tmp_path: Path
) -> None:
    """The core does not link the session to the active camera calibration (rotation 180, the
    frames 0): the reason is the mismatch, not that there is no camera calibration."""
    data_root = make_root("mismatch-start")
    make_store(data_root, camera_result(source, rotation={"a": 180, "b": 180}))
    played = play(source, data_root, [Shot()], calibration=LIVE)
    assert "calibration_id" not in read_session_info(played.folder).extra
    _assert_equal(played, replay(played, tmp_path / "none", "none"), [1])
    code = live_module.REASON_CAMERA_CALIBRATION_MISMATCH
    _assert_mode(played, 1, live_module.MODE_NOMINAL, code)
    text = played.calibrations[1].text
    assert "rotation 180 degrees, the frames have the rotation 0" in text
    status = _last_status(played)
    assert (status.mode, status.reason_code, status.text) == ("nominal", code, text)
    messages = [m.text for m in played.events.of(out.Message) if m.source == "analysis"]
    assert any(text in m for m in messages)
    assert not any("No camera calibration" in m for m in messages)


def test_the_state_does_not_get_better_between_two_shots_with_a_mismatch(
    source: Path, make_root: MakeRoot
) -> None:
    """Camera A applies (the session is linked), then camera B connects with another
    rotation. A check without a record gives the state of the shots."""
    data_root = make_root("mismatch-between")
    camera = camera_result(source, rotation={"a": 0, "b": 180})
    make_store(data_root, camera)
    steps = [Shot(), StoreCamera(camera), Shot()]
    played = play(source, data_root, steps, calibration=LIVE, linked_id=camera.calibration_id)
    code = live_module.REASON_CAMERA_CALIBRATION_MISMATCH
    for n in (1, 2):
        _assert_mode(played, n, live_module.MODE_NOMINAL, code)
    states = [(e.mode, e.reason_code) for e in played.events.of(out.LiveCalibrationStatus)]
    first = states.index(("nominal", code))
    assert states[first:] == [("nominal", code)]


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


def test_live_finds_the_movement_at_the_first_shot_after_it(moved: Played, tmp_path: Path) -> None:
    """Vision design section 6.7: the live analysis starts after ``movement.json`` is there."""
    _assert_equal(moved, replay(moved, tmp_path / "real", "real"), [1, 2])
    assert "unit_moved" not in flags(moved.live[1])
    assert "unit_moved" in flags(moved.live[2])


# ---------------------------------------------------------------- the rotation in the session


def test_a_rotation_in_the_session_selects_the_calibration_of_each_record(
    source: Path, make_root: MakeRoot
) -> None:
    """Issue #556: a calibration of the other rotation is not used, also not the session
    calibration of this session. After the turn back it is used again."""
    data_root = make_root("rotation")
    make_store(data_root, camera_result(source))
    steps = [Calibrate(), Shot(), Turn("a", 180), Shot(), Turn("a", 0)]  # the source has 2 shots
    played = play(source, data_root, steps, calibration=LIVE)
    session_calibration = played.session_calibrations[0]
    assert played.live[1]["session_calibration_id"] == session_calibration
    assert played.live[1]["calibration_id"] is not None
    turned = played.live[2]
    assert turned["session_calibration_id"] is None
    _assert_mode(played, 2, "nominal", "camera_calibration_mismatch")
    # The user interface knows it before each shot, not only after it.
    assert played.modes[-3:] == ["full", "nominal", "full"]
    # No direction from the calibration of the other rotation: OpenGolfSim does not get one.
    assert turned["shot"]["hla_deg"]["status"] != "measured"
    states = played.events.of(out.CalibrationStatusEvent)
    assert any("rotation" in e.camera_problem for e in states) and not states[-1].camera_problem
    records = [rig.record_rotation(played.folder, n) for n in (1, 2)]
    assert records == [{"a": 0, "b": 0}, {"a": 180, "b": 0}]
