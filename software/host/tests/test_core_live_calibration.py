"""The calibration of the live analysis (issue #411; core/analysis.py): the stored camera
calibration and the session calibrations of a real session, the nominal calibration when they
cannot be used, the messages, and ``check_calibration``.

The records come from a small synthetic session (320 x 200) without its synthetic mark, thus
the live analysis takes it for a real session. The stored calibrations have the exact values of
its rig and its geometry (only the test reads ``truth.json``). All folders are temporary.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
import threading
import time
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from flopshot.analysis import cli, pipeline
from flopshot.analysis.detect import ClassicDetector
from flopshot.analysis.pipeline import analyse_record, record_input
from flopshot.analysis.result import to_json
from flopshot.calibration.store import (
    RealCalibrationProvider,
    link_session_camera_calibration,
    record_frames,
    save_camera_calibration,
    save_session_calibration,
)
from flopshot.core import analysis as live
from flopshot.core.analysis import LiveAnalysis, LiveCalibration, LiveCalibrationState, LiveMessage
from flopshot.storage import names
from flopshot.storage.lock import LOCK_FILE
from flopshot.storage.model import AppInfo
from flopshot.storage.reader import list_records, read_session, read_shot
from flopshot.storage.results import analysis_files, check_analysis_object, read_analysis_file
from flopshot.synth.calibration import synthetic_camera_calibration, synthetic_session_calibration
from flopshot.synth.camcal import exact_result
from flopshot.synth.cli import full_swing_session
from flopshot.synth.session import write_session
from flopshot.synth.truth import geometry_from_json, read_truth, rig_from_json

APP = AppInfo("test")


class World:
    """One session folder in a temporary data root, its calibration store and one live
    analysis. A writer task runs at once in the analysis thread."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.store = folder.parent / names.CALIBRATIONS_DIR
        self.records = [r.path for r in list_records(folder)]
        truth = read_truth(self.records[0])
        self.rig = rig_from_json(truth["rig"])
        self.geometry = geometry_from_json(truth["geometry"])
        self.camera = exact_result(synthetic_camera_calibration(self.rig))
        self.times = [datetime.fromisoformat(read_shot(r).created_utc) for r in self.records]
        self.messages: list[LiveMessage] = []
        self.states: list[LiveCalibration] = []
        self.writes: dict[int, Any] = {}
        self._new = threading.Condition()
        self.analysis: LiveAnalysis | None = None

    def edit_session(self, **values: Any) -> None:
        path = self.folder / names.SESSION_JSON
        data = json.loads(path.read_text(encoding="utf-8"))
        for key, value in values.items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        path.write_text(json.dumps(data), encoding="utf-8")

    def link(self, calibration_id: str | None = None) -> None:
        link_session_camera_calibration(self.folder, calibration_id or self.camera.calibration_id)

    def session_calibration(self, number: int, created: datetime, **changes: Any) -> str:
        scal = synthetic_session_calibration(
            self.geometry,
            self.rig,
            calibration_id=self.camera.calibration_id,
            session_calibration_id=f"sc-2026-12-20-{number}",
            created_utc=created,
        )
        save_session_calibration(self.folder, dataclasses.replace(scal, **changes))
        return scal.session_calibration_id

    def start(self, **kwargs: Any) -> LiveAnalysis:
        self.analysis = LiveAnalysis(
            self.folder, app=APP, submit_write=self._submit_write, put=self._put, **kwargs
        )
        return self.analysis

    def _submit_write(self, fn: Any, *, name: str) -> None:
        value = fn()
        with self._new:
            self.writes[value.number] = value
            self._new.notify_all()

    def _put(self, item: object) -> None:
        with self._new:
            if isinstance(item, LiveMessage):
                self.messages.append(item)
            elif isinstance(item, LiveCalibrationState):
                self.states.append(item.calibration)
            else:
                raise AssertionError(item)
            self._new.notify_all()

    def shot(self, number: int) -> tuple[LiveCalibration, dict[str, Any]]:
        """The live analysis of one record: its calibration and its ``analysis.json``."""
        assert self.analysis is not None
        assert self.analysis.submit(number, self.records[number - 1]) == (True, None)
        with self._new:
            assert self._new.wait_for(lambda: number in self.writes, 60.0)
        value = self.writes[number]
        obj = json.loads(value.path.read_text(encoding="utf-8"))
        assert check_analysis_object(obj) == []
        # The mode agrees with what the analysis used.
        used = value.calibration
        if used.mode == live.MODE_NOMINAL:
            # The path of the ball needs the calibration of the two cameras (issue #627).
            assert obj["result"] == "failed" and "not calibrated" in obj["error"]
            assert obj["shot"]["ball_speed_mps"]["status"] == "none"
        else:
            assert obj["result"] != "failed", obj["error"]
        assert obj["calibration_id"] == used.calibration_id
        assert obj["session_calibration_id"] == used.session_calibration_id
        return used, obj

    def check(self) -> LiveCalibration:
        assert self.analysis is not None
        n = len(self.states)
        self.analysis.check_calibration()
        with self._new:
            assert self._new.wait_for(lambda: len(self.states) > n, 30.0)
        return self.states[-1]

    def expected(self, number: int) -> dict[str, Any]:
        """The result of the same record as ``flopshot-analyse --calibration real`` makes it."""
        record_dir = self.records[number - 1]
        record = read_shot(record_dir)
        provider = RealCalibrationProvider(self.store)
        inp = record_input(read_session(self.folder), record_dir, record, provider)
        return to_json(
            analyse_record(inp, ClassicDetector()),
            1,
            "live",
            record_number=record.number,
            session_id=record.session_id,
            created_utc=record.created_utc,
            app=APP,
            clock=record.clock,
            radar=inp.radar,
            duration_ms=1,
        )


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> Path:
    spec = full_swing_session(seed=31, shots=3, scale=0.25, distance_m=0.6, name="live-cal")
    return write_session(spec, tmp_path_factory.mktemp("live-cal")).folder


@pytest.fixture
def world(made: Path, tmp_path: Path) -> Iterator[World]:
    folder = tmp_path / "data" / made.name
    shutil.copytree(made, folder, ignore=shutil.ignore_patterns(LOCK_FILE))
    w = World(folder)
    w.edit_session(synthetic=None)
    yield w
    if w.analysis is not None:
        assert w.analysis.close(30.0) == 0


def _stored(world: World) -> None:
    save_camera_calibration(world.camera, world.store)
    world.link()


# ---------------------------------------------------------------- the calibration that applies


def test_a_real_session_uses_its_stored_calibrations(world: World) -> None:
    _stored(world)
    sc_id = world.session_calibration(1, world.times[0] - timedelta(minutes=1))
    world.start()
    used, obj = world.shot(1)
    assert used == LiveCalibration(live.MODE_FULL, "", "", world.camera.calibration_id, sc_id)
    assert obj["cameras_used"] == ["a", "b"]
    assert obj["shot"]["hla_deg"]["status"] != "none"
    expected = world.expected(1)
    for key in ("result", "shot", "calibration_id", "session_calibration_id", "cameras_used"):
        assert obj[key] == expected[key], key
    assert world.messages == []  # no message for a complete calibration at the first shot


def test_a_session_calibration_between_two_shots_applies_to_the_second(world: World) -> None:
    _stored(world)
    world.start()
    first, obj1 = world.shot(1)
    assert (first.mode, first.reason_code) == (
        live.MODE_NO_SESSION,
        live.REASON_NO_SESSION_CALIBRATION,
    )
    assert first.text == "No session calibration was made before the shot."
    assert obj1["shot"]["hla_deg"]["status"] == "none"
    assert obj1["cameras_used"] == ["a", "b"]

    sc_id = world.session_calibration(1, world.times[1] - timedelta(seconds=1))
    second, obj2 = world.shot(2)
    assert (second.mode, second.session_calibration_id) == (live.MODE_FULL, sc_id)
    assert obj2["shot"] == world.expected(2)["shot"]
    assert [m.level for m in world.messages] == ["warning", "info"]
    assert world.messages[0].text.startswith(f"Live analysis: {first.text} ")
    assert "no horizontal launch angle" in world.messages[0].text
    assert sc_id in world.messages[1].text and "record 2" in world.messages[1].text


def test_the_live_analysis_and_the_tool_use_the_same_sound_delay(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #335: in a real session, the live analysis and ``flopshot-analyse`` get the sound
    delay of the distance of the session calibration that applies. There is no delay without a
    session calibration and with one of the status ``fail``."""
    seen: list[float | None] = []
    real = pipeline.impact_from_microphone

    def spy(record: Any, sound_delay_us: float | None) -> Any:
        seen.append(sound_delay_us)
        return real(record, sound_delay_us)

    monkeypatch.setattr(pipeline, "impact_from_microphone", spy)
    _stored(world)
    world.session_calibration(1, world.times[1] - timedelta(seconds=1))
    world.session_calibration(2, world.times[2] - timedelta(seconds=1), status="fail")
    distance_m = world.geometry.distance_m
    expected = [None, pytest.approx(distance_m / 343.0 * 1e6, abs=0.01), None]
    world.start()
    live_times = [world.shot(n)[1]["times"] for n in (1, 2, 3)]
    assert seen == expected
    assert world.analysis is not None and world.analysis.close(30.0) == 0

    seen.clear()
    # --force: the result of the live analysis has the same versions.
    assert cli.main([str(world.folder), "--calibration", "real", "--force"]) == cli.EXIT_OK
    assert seen == expected
    files = [analysis_files(record) for record in world.records]
    assert [len(f) for f in files] == [2, 2, 2]
    replay = [read_analysis_file(f[-1][1]) for f in files]
    assert [r["origin"] for r in replay] == ["replay"] * 3
    # These fast shots have one picture with all the flashes: launch times one flash period apart
    # are possible, thus the club step has no impact time to compare (issue #627).
    differences = [t["mic_difference_us"] for t in live_times]
    assert differences == [r["times"]["mic_difference_us"] for r in replay]


def test_a_late_job_uses_the_calibration_of_the_time_of_its_shot(world: World) -> None:
    _stored(world)
    old = world.session_calibration(1, world.times[0] - timedelta(minutes=1))
    new = world.session_calibration(2, world.times[0] + timedelta(seconds=1))
    world.start()
    assert world.shot(1)[0].session_calibration_id == old
    assert world.shot(2)[0].session_calibration_id == new


def test_a_camera_calibration_that_comes_after_the_first_shot(world: World) -> None:
    world.start()
    first, obj = world.shot(1)
    assert (first.mode, first.reason_code) == (
        live.MODE_NOMINAL,
        live.REASON_NO_CAMERA_CALIBRATION,
    )
    assert obj["cameras_used"] in (["a"], [])
    world.link()  # session.json names it, the file is not there
    second, _ = world.shot(2)
    assert second.reason_code == live.REASON_CAMERA_CALIBRATION_MISSING
    assert f"{world.camera.calibration_id} is not in the calibration store" in second.text
    save_camera_calibration(world.camera, world.store)
    third, _ = world.shot(3)
    assert third.mode == live.MODE_NO_SESSION
    assert third.calibration_id == world.camera.calibration_id
    # Each change of the mode or of the reason gives a message.
    assert len(world.messages) == 3
    for message, used in zip(world.messages, (first, second, third), strict=True):
        assert message.text.startswith(f"Live analysis: {used.text} ")
    assert {m.level for m in world.messages} == {"warning"}
    assert world.messages[0].text == live.NOMINAL_TEXT
    assert "no ball speed and no launch angles" in live.NOMINAL_TEXT


def test_the_same_state_gives_one_message(world: World) -> None:
    world.start()
    assert world.shot(1)[0] == world.shot(2)[0]
    assert len(world.messages) == 1


# ---------------------------------------------------------------- a calibration of no use


def _other_rotation(world: World) -> None:
    turned = exact_result(
        synthetic_camera_calibration(world.rig),
        rotation={"a": 180, "b": 180},
    )
    world.camera = turned
    _stored(world)


def _other_size(world: World) -> None:
    lens = {c: dataclasses.replace(v, width_px=640) for c, v in world.camera.cameras.items()}
    world.camera = dataclasses.replace(world.camera, cameras=lens).with_identifier()
    _stored(world)


def _damaged(world: World) -> None:
    _stored(world)
    path = world.store / f"{world.camera.calibration_id}.json"
    path.write_text(path.read_text(encoding="utf-8")[:-40], encoding="utf-8")


def _bad_identifier(world: World) -> None:
    _stored(world)
    world.link("../other")


@pytest.mark.parametrize(
    ("prepare", "code", "part"),
    [
        (_other_rotation, live.REASON_CAMERA_CALIBRATION_MISMATCH, "rotation 180 degrees"),
        (_other_size, live.REASON_CAMERA_CALIBRATION_MISMATCH, "the frames are 320 x 200 px"),
        (_damaged, live.REASON_CAMERA_CALIBRATION_FILE, "is not JSON"),
        (_bad_identifier, live.REASON_CAMERA_CALIBRATION_FILE, "is not the identifier"),
    ],
)
def test_a_camera_calibration_that_cannot_be_used_gives_the_nominal_calibration(
    world: World, caplog: pytest.LogCaptureFixture, prepare: Any, code: str, part: str
) -> None:
    prepare(world)
    if prepare is not _bad_identifier:  # a session calibration names its camera calibration
        world.session_calibration(1, world.times[0] - timedelta(minutes=1))
    world.start()
    used, obj = world.shot(1)
    assert (used.mode, used.reason_code) == (live.MODE_NOMINAL, code)
    assert part in used.text and len(used.text) <= live.CALIBRATION_TEXT_MAX
    assert str(world.store) not in used.text
    # No session calibration applies either: the same result as no calibration.
    assert obj["session_calibration_id"] is None and len(obj["cameras_used"]) <= 1
    assert obj["shot"]["hla_deg"]["status"] == "none"
    (message,) = world.messages
    assert message.level == "warning"
    assert used.text in message.text and "no ball speed" in message.text
    assert any(part in r.getMessage() for r in caplog.records)
    # Without a record: the core gives the rotation and the size of the frames, and the state
    # is that of the shot (review finding 3 of #449).
    assert world.analysis is not None
    rotations, sizes = record_frames(read_shot(world.records[0]))
    world.analysis.camera_state(live.CameraState(rotations=rotations, sizes=sizes))
    assert world.check() == used


def test_a_calibration_that_the_analysis_itself_refuses(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The analysis has its own check of the values. When it refuses the camera calibration,
    the mode follows the result; the session calibration still applies then."""
    _stored(world)
    sc_id = world.session_calibration(1, world.times[0] - timedelta(minutes=1))
    monkeypatch.setattr(pipeline, "_valid_camera_calibration", lambda _c: False)
    world.start()
    used, _ = world.shot(1)
    assert (used.mode, used.reason_code) == (
        live.MODE_NOMINAL,
        live.REASON_CAMERA_CALIBRATION_FILE,
    )
    assert used.session_calibration_id == sc_id
    assert "horizontal launch angle" not in world.messages[0].text


@pytest.mark.parametrize("error", [TypeError("bad code"), KeyError("fx"), ValueError("no")])
def test_a_program_error_gives_a_failed_result_and_not_the_nominal_calibration(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
) -> None:
    """Review finding 8 of #449: the fallback is only for the errors of a calibration."""
    _stored(world)

    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr(RealCalibrationProvider, "_camera_result", broken)
    analysis = world.start()
    assert analysis.submit(1, world.records[0])[0]
    with world._new:
        assert world._new.wait_for(lambda: 1 in world.writes, 60.0)
    summary = world.writes[1].summary
    assert summary.result == "failed" and type(error).__name__ in summary.error
    assert world.writes[1].calibration is None and world.messages == []
    (logged,) = [r for r in caplog.records if "record 1 stopped" in r.getMessage()]
    assert logged.exc_info is not None and logged.exc_info[1] is error
    # The check: no answer, but a message and the traceback in the log.
    analysis.check_calibration()
    with world._new:
        assert world._new.wait_for(lambda: bool(world.messages), 30.0)
    assert world.states == []
    assert world.messages[0].level == "error" and type(error).__name__ in world.messages[0].text
    assert any(
        r.exc_info and r.exc_info[1] is error and "check of the calibration" in r.getMessage()
        for r in caplog.records
    )


def test_a_file_that_the_system_does_not_give_is_the_nominal_calibration(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stored(world)

    def refused(*_args: Any, **_kwargs: Any) -> Any:
        raise PermissionError("the file is open (test)")

    monkeypatch.setattr(RealCalibrationProvider, "_camera_result", refused)
    world.start()
    used, _ = world.shot(1)
    assert (used.mode, used.reason_code) == (
        live.MODE_NOMINAL,
        live.REASON_CAMERA_CALIBRATION_FILE,
    )
    assert world.check() == used


# ------------------------------------- another camera calibration than the active one


def test_a_session_calibration_of_an_earlier_camera_calibration_has_a_reason(
    world: World,
) -> None:
    """The analysis uses the earlier pair (mode "full"), and the reason tells it. It comes
    from the files, thus it is there also after the app opened the session again."""
    _stored(world)
    sc_id = world.session_calibration(1, world.times[0] - timedelta(minutes=1))
    old = world.camera.calibration_id
    analysis = world.start()
    assert world.shot(1)[0].reason_code == ""
    world.link("cam-00000000000000aa")
    analysis.camera_state(live.CameraState(solving=True))
    assert world.check().reason_code == ""  # a solve is coming
    analysis.camera_state(live.CameraState())
    used, obj = world.shot(2)
    assert used == LiveCalibration(
        live.MODE_FULL,
        live.REASON_SESSION_CALIBRATION_OLD_CAMERA,
        "The session calibration was made with another camera calibration: do the session "
        "calibration again.",
        old,
        sc_id,
    )
    assert world.check() == used
    assert obj["shot"]["hla_deg"]["status"] != "none"
    (message,) = world.messages
    assert message.level == "warning" and used.text in message.text and old in message.text
    # A late record that has an older session calibration than the newest: no reason.
    camera = world.camera
    world.camera = dataclasses.replace(
        camera, created_utc="2026-12-13T00:00:00.000000Z"
    ).with_identifier()
    _stored(world)
    world.session_calibration(2, world.times[2] + timedelta(seconds=1))
    assert world.shot(3)[0] == LiveCalibration(live.MODE_FULL, "", "", old, sc_id)


def test_an_active_camera_calibration_of_no_use_beside_a_session_calibration(
    world: World,
) -> None:
    """The user selected a camera calibration that does not apply to the cameras: the session is
    not linked to it, and the shots use the pair of the session calibration."""
    _stored(world)
    world.session_calibration(1, world.times[0] - timedelta(minutes=1))
    analysis = world.start()
    analysis.camera_state(
        live.CameraState(
            problem_code=live.REASON_CAMERA_CALIBRATION_MISMATCH,
            problem="camera A: another rotation.",
            problem_id="cam-00000000000000aa",
        )
    )
    used, _ = world.shot(1)
    assert (used.mode, used.reason_code) == (
        live.MODE_FULL,
        live.REASON_SESSION_CALIBRATION_OLD_CAMERA,
    )
    assert "is not used: camera A: another rotation." in used.text
    assert world.check() == used


def test_a_problem_of_the_active_calibration_is_the_reason_without_a_link(world: World) -> None:
    """Review finding 2 of #449."""
    analysis = world.start()
    analysis.camera_state(
        live.CameraState(
            problem_code=live.REASON_CAMERA_CALIBRATION_FILE, problem="cam-1.json is not JSON"
        )
    )
    used, _ = world.shot(1)
    assert used == LiveCalibration(
        live.MODE_NOMINAL,
        live.REASON_CAMERA_CALIBRATION_FILE,
        "Camera calibration not used: cam-1.json is not JSON.",
    )
    assert world.check() == used
    assert "No camera calibration" not in world.messages[0].text


def test_a_long_reason_is_cut() -> None:
    text = live._nominal(live.REASON_CAMERA_CALIBRATION_FILE, "word " * 100).text
    assert len(text) <= live.CALIBRATION_TEXT_MAX and text.endswith("...")


def test_a_failed_session_calibration_is_no_session_calibration(world: World) -> None:
    _stored(world)
    world.start()
    _, without = world.shot(1)
    world.session_calibration(1, world.times[0] - timedelta(minutes=2))
    failed = world.session_calibration(2, world.times[0] - timedelta(minutes=1), status="fail")
    used, obj = world.shot(2)
    assert (used.mode, used.reason_code) == (
        live.MODE_NO_SESSION,
        live.REASON_SESSION_CALIBRATION_FAILED,
    )
    assert failed in used.text and used.session_calibration_id is None
    assert obj["shot"]["hla_deg"]["status"] == without["shot"]["hla_deg"]["status"] == "none"
    assert obj["shot"] == world.expected(2)["shot"]
    assert [m.level for m in world.messages] == ["warning", "warning"]  # another reason


def test_a_session_calibration_of_another_camera_calibration(world: World) -> None:
    """The provider takes the camera calibration of the session calibration, thus this comes
    only from another source of the values: the rule of the analysis decides."""
    from flopshot.analysis.calibration import RecordCalibration

    scal = synthetic_session_calibration(world.geometry, world.rig, calibration_id="cam-other")
    camera = synthetic_camera_calibration(world.rig, calibration_id="cam-this")
    used = live._of_values(RecordCalibration(camera, scal))
    assert (used.mode, used.reason_code) == (
        live.MODE_NO_SESSION,
        live.REASON_SESSION_CALIBRATION_OTHER,
    )
    assert "cam-other" in used.text


# ---------------------------------------------------------------- the choices


def test_the_calibration_choices(world: World, made: Path) -> None:
    _stored(world)
    world.session_calibration(1, world.times[0] - timedelta(minutes=1))
    synthetic = json.loads((made / names.SESSION_JSON).read_text(encoding="utf-8"))["synthetic"]
    world.edit_session(synthetic=synthetic)

    world.start()
    used, _ = world.shot(1)
    assert used == LiveCalibration(live.MODE_SYNTHETIC, "", "", "synthetic", "synthetic")
    assert world.check() == used
    assert world.messages == []
    assert world.analysis is not None and world.analysis.close(30.0) == 0

    world.start(calibration=live.CALIBRATION_REAL)
    assert world.shot(2)[0].mode == world.check().mode == live.MODE_FULL
    assert world.messages == []
    assert world.analysis.close(30.0) == 0

    world.start(calibration=live.CALIBRATION_NONE)
    used, _ = world.shot(3)
    assert (used.mode, used.reason_code) == (live.MODE_NOMINAL, live.REASON_CALIBRATION_OFF)
    assert world.check() == used

    with pytest.raises(ValueError, match="give auto, real or none"):
        world.start(calibration="synthetic")


def test_a_given_store_is_used(world: World, tmp_path: Path) -> None:
    save_camera_calibration(world.camera, tmp_path / "other")
    world.link()
    world.start(calibration_root=tmp_path / "other")
    assert world.check().mode == live.MODE_NO_SESSION


# ---------------------------------------------------------------- check_calibration


def test_the_check_reads_the_files_each_time_and_not_the_detector(world: World) -> None:
    def no_detector() -> Any:
        raise AssertionError("the check does not need the detector")

    analysis = world.start(detector_factory=no_detector)
    assert world.check().reason_code == live.REASON_NO_CAMERA_CALIBRATION
    world.link()
    assert world.check().reason_code == live.REASON_CAMERA_CALIBRATION_MISSING
    save_camera_calibration(world.camera, world.store)
    assert world.check().reason_code == live.REASON_NO_SESSION_CALIBRATION
    sc_id = world.session_calibration(1, world.times[2] + timedelta(hours=1))
    state = world.check()
    assert (state.mode, state.session_calibration_id) == (live.MODE_FULL, sc_id)
    world.session_calibration(2, world.times[2] + timedelta(hours=2), status="fail")
    assert world.check().reason_code == live.REASON_SESSION_CALIBRATION_FAILED
    assert world.messages == []  # the messages are for the shots
    assert analysis.waiting == 0

    # A session.json that cannot be read gives no answer, and the thread goes on.
    path = world.folder / names.SESSION_JSON
    content = path.read_bytes()
    path.write_text("{", encoding="utf-8")
    n = len(world.states)
    analysis.check_calibration()
    deadline = time.monotonic() + 10.0
    while not analysis._queue.empty() and time.monotonic() < deadline:
        time.sleep(0.01)
    time.sleep(0.1)
    path.write_bytes(content)
    world.check()
    assert len(world.states) == n + 1


def test_the_checks_do_not_count_as_waiting_shots(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = threading.Event()

    def blocked(_session: Any, _dir: Path, _record: Any) -> Any:
        gate.wait(30.0)
        raise RuntimeError("end")

    analysis = world.start(analyse=blocked, max_queue=2, warn_at=2)
    monkeypatch.setattr(analysis, "_put", lambda _item: None)
    try:
        assert analysis.submit(1, world.records[0]) == (True, None)
        start = time.perf_counter()
        for _ in range(10):
            analysis.check_calibration()
        assert time.perf_counter() - start < 1.0  # never waits
        assert analysis.waiting == 1
        accepted, text = analysis.submit(2, world.records[1])
        assert accepted and text is not None and "2 shot records wait" in text
        assert not analysis.submit(3, world.records[2])[0]
        assert analysis.close(0.1) == 2  # the shot in work and the waiting shot, no check
        analysis.check_calibration()  # after close: nothing
    finally:
        gate.set()
    analysis._thread.join(10.0)
    assert not analysis._thread.is_alive()
    assert analysis.waiting == 0


def test_close_after_only_a_check(world: World) -> None:
    analysis = world.start()
    analysis.check_calibration()
    assert analysis.close(10.0) == 0
    assert not analysis._thread.is_alive()
    assert len(world.states) == 1
