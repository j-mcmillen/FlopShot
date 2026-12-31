"""A new camera calibration after a session calibration (issue #411, owner decision of 25
December 2026): the core solves the session calibration again from its frames, or it tells why
it cannot. The core is the real one, with manual job runners, and the solver is the real one."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import core_set
import numpy as np
import pytest
from core_rig import Rig, ball_image
from live_calibration_rig import changed_camera_result

from flopshot.analysis.calibration import MovementStatus
from flopshot.calibration.movement import MovementCheckResult
from flopshot.calibration.result import CalibrationResult
from flopshot.calibration.store import (
    camera_calibration_file,
    load_session_calibrations,
    save_camera_calibration,
)
from flopshot.cameras.service import CameraEvent
from flopshot.core import analysis as live
from flopshot.core import calibration as core_calibration
from flopshot.core import commands as cmd
from flopshot.core.calibration import (
    TAG_CAL_PRESENCE,
    TAG_CAL_SOLVE,
    CalibrationManager,
)
from flopshot.synth.arrangement import Arrangement, place
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import exact_result
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION


class World:
    """A core with two connected cameras (rotation 0), a fixture definition and an active camera
    calibration. ``solves``: the camera calibration of each solve that ran."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.rig = Rig(tmp_path)
        self.images = dict(core_set.scene("fixture-room").images)
        rig = place(Arrangement(0.25, "toed"), 0.60).rig
        self.first: CalibrationResult = exact_result(synthetic_camera_calibration(rig))
        self.second = changed_camera_result(self.first)
        self.store = self.rig.core.calibration.calibration_root
        self.store.mkdir(parents=True, exist_ok=True)
        text = json.dumps(DEFAULT_FIXTURE_DEFINITION)
        (self.store / "fixture.json").write_text(text, encoding="utf-8")
        self.solves: list[str] = []
        self.solve_error: Exception | None = None
        real = core_calibration.solve_fixture

        def solve(a: Any, b: Any, camera: Any, *args: Any, **kwargs: Any) -> Any:
            self.solves.append(camera.calibration_id)
            if self.solve_error is not None:
                raise self.solve_error
            return real(a, b, camera, *args, **kwargs)

        monkeypatch.setattr(core_calibration, "solve_fixture", solve)
        self.rig.ready()
        self.connect()
        self.select(self.first)

    @property
    def manager(self) -> CalibrationManager:
        return self.rig.core.calibration

    def connect(self, rotation: int = 0) -> None:
        for c in ("a", "b"):
            settings = {**(self.rig.frames.settings(c) or {}), "rotation": rotation}
            detail = {"device": {"name": c, "path": c, "serial": None}, "settings": settings}
            self.rig.core.handle(CameraEvent(c, "connected", 5, f"Camera {c}.", detail))

    def select(self, result: CalibrationResult) -> None:
        """Keep the camera calibration and make it active, as the calibration window does."""
        save_camera_calibration(result, self.store, active=True)
        self.rig.core.handle(cmd.ReloadCameraCalibration())

    def calibrate(self, **values: Any) -> None:
        self.rig.core.handle(
            cmd.RunSessionCalibration(
                frames_a=(self.images["a"],), frames_b=(self.images["b"],), **values
            )
        )

    def leave(self) -> None:
        self.rig.core.handle(cmd.SetSessionCalibrationState(False))

    def finish(self) -> None:
        """The jobs and the writes until nothing waits."""
        for _ in range(4):
            self.rig.run_jobs()
            self.rig.written()

    def calibrated(self) -> str:
        self.calibrate()
        self.finish()
        self.leave()
        self.finish()
        scal = self.manager.session_calibration
        assert scal is not None and scal.calibration_id == self.first.calibration_id
        return str(scal.session_calibration_id)

    def session_json(self) -> dict[str, Any]:
        path = self.rig.session.folder / "session.json"
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return data

    def state(self) -> live.LiveCalibration:
        """The state that the live analysis finds for the next shot (no thread)."""
        analysis = live.LiveAnalysis(
            self.rig.session.folder,
            app=self.rig.core.app,
            submit_write=lambda *_a, **_k: None,
            put=lambda _item: None,
            calibration_root=self.store,
        )
        analysis.camera_state(self.manager.live_camera_state())
        return analysis._next_calibration()

    def warnings(self) -> list[str]:
        return self.rig.messages("warning")


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    return World(tmp_path, monkeypatch)


def _assert_old_pair(world: World, sc_id: str, part: str) -> None:
    """No second solve; a warning tells why; the state is "full" with the reason."""
    assert world.solves == [world.first.calibration_id]
    text = world.warnings()[-1]
    assert part in text and "cannot solve it again" in text
    assert text.endswith("Do the session calibration again.")
    state = world.state()
    assert (state.mode, state.reason_code) == (
        live.MODE_FULL,
        live.REASON_SESSION_CALIBRATION_OLD_CAMERA,
    )
    assert (state.calibration_id, state.session_calibration_id) == (
        world.first.calibration_id,
        sc_id,
    )


# ---------------------------------------------------------------- the repeated solve


def test_the_session_calibration_is_solved_again_and_the_record_is_not_written_again(
    world: World,
) -> None:
    restarts: list[int] = []
    world.rig.core.offset.new_session_calibration = lambda: restarts.append(1)  # type: ignore[method-assign]
    old_id = world.calibrated()
    assert restarts == [1]  # issue #546: the learned distance belongs to the setup
    old = world.manager.session_calibration
    gate, active = world.rig.core.tee_may_open(), world.manager.session_cal_active
    sent = list(world.rig.link.commands)
    world.select(world.second)
    assert world.manager.live_camera_state().solving
    # Until the end of the solve: the earlier pair, without a warning.
    world.rig.writer.flush()
    assert world.session_json()["calibration_id"] == world.second.calibration_id
    assert world.state() == live.LiveCalibration(
        live.MODE_FULL, "", "", world.first.calibration_id, old_id
    )
    world.finish()
    new = world.manager.session_calibration
    assert old is not None and new is not None and new.status != "fail"
    assert world.solves == [world.first.calibration_id, world.second.calibration_id]
    assert new.calibration_id == world.second.calibration_id
    assert new.session_calibration_id != old_id and new.created_utc > old.created_utc
    assert new.level_reference == old.level_reference and new.fixture_id == old.fixture_id
    assert world.state() == live.LiveCalibration(
        live.MODE_FULL, "", "", world.second.calibration_id, new.session_calibration_id
    )
    # The gate, the state and the controller: no change.
    assert (world.rig.core.tee_may_open(), world.manager.session_cal_active) == (gate, active)
    assert list(world.rig.link.commands) == sent
    assert restarts == [1]  # the setup is the same: the app does not learn again
    # The files: a new result with its number, and the record of the frames.
    folder = world.rig.session.folder / "calibrations"
    result = json.loads((folder / f"{new.session_calibration_id}.json").read_text("utf-8"))
    assert result["calibration_number"] == 2
    assert result["solved_again"] == {
        "reason": "camera_calibration_changed",
        "session_calibration_id": old_id,
        "calibration_id": world.first.calibration_id,
        "new_calibration_id": world.second.calibration_id,
        "frames_calibration_number": 1,
    }
    for c in ("a", "b"):
        assert (folder / f"{new.session_calibration_id}_ref_{c}.png").is_file()
    assert (folder / "0001_calibration" / "calibration.json").is_file()
    assert not (folder / "0002_calibration").exists()  # only the number is used
    assert list((folder / "0002_calibration.partial").iterdir()) == []
    session = world.session_json()
    assert session["calibration_id"] == world.second.calibration_id
    assert session["session_calibration_ids"] == [old_id, new.session_calibration_id]
    assert session["session_calibrations"][-1] == result
    # The app opens the session again: the fixture definition of the record of the frames.
    again = CalibrationManager(world.rig.core)
    assert again.session_calibration is not None
    assert again.session_calibration.session_calibration_id == new.session_calibration_id
    assert again.fixture_definition is not None and set(again.reference_images) == {"a", "b"}


def test_the_same_camera_calibration_gives_no_solve(world: World) -> None:
    world.calibrated()
    world.select(world.first)
    world.connect()
    world.finish()
    assert world.solves == [world.first.calibration_id]
    assert world.state().reason_code == ""


def test_the_calibration_can_change_more_than_one_time(world: World) -> None:
    """Also back to the first one. The frames are always those of the one record."""
    world.calibrated()
    world.select(world.second)
    world.finish()
    world.select(world.first)
    world.finish()
    first, second = world.first.calibration_id, world.second.calibration_id
    assert world.solves == [first, second, first]
    folder = world.rig.session.folder
    scals = load_session_calibrations(folder)
    assert [s.calibration_id for s in scals] == [first, second, first]
    np.testing.assert_allclose(scals[2].R_unit_fixture, scals[0].R_unit_fixture)
    entry = world.session_json()["session_calibrations"][-1]
    assert entry["solved_again"]["frames_calibration_number"] == 1


def test_a_new_camera_calibration_during_a_solve_waits_for_its_end(world: World) -> None:
    """Never two solves for it. The session stays linked to the selected calibration, also when
    the first solve ends after the selection."""
    world.calibrate()
    world.select(world.second)
    assert world.rig.calibration_jobs.tags.count(TAG_CAL_SOLVE) == 1
    world.finish()
    assert world.solves == [world.first.calibration_id, world.second.calibration_id]
    assert world.session_json()["calibration_id"] == world.second.calibration_id
    assert world.state() == live.LiveCalibration(
        live.MODE_FULL,
        "",
        "",
        world.second.calibration_id,
        world.manager.session_calibration.session_calibration_id,  # type: ignore[union-attr]
    )


def test_a_session_calibration_with_a_new_camera_calibration_gives_one_solve(
    world: World,
) -> None:
    """The command selects the camera calibration and gives new frames: no solve of the old
    frames. A command that is refused solves the old frames again."""
    world.calibrated()
    save_camera_calibration(world.second, world.store, active=False)
    world.calibrate(camera_calibration_id=world.second.calibration_id)
    world.finish()
    first, second = world.first.calibration_id, world.second.calibration_id
    assert world.solves == [first, second]
    assert "solved_again" not in world.session_json()["session_calibrations"][-1]
    world.rig.core.handle(cmd.RunSessionCalibration(camera_calibration_id=first))  # no frames
    world.finish()
    assert world.solves == [first, second, first]
    assert "solved_again" in world.session_json()["session_calibrations"][-1]


def test_the_presence_check_waits_for_the_solve_of_its_state(world: World) -> None:
    """The fixture is still on the mat when the camera calibration changes: the ball gate
    stays locked, and no presence check runs before the solve ended."""
    world.calibrate()
    world.finish()
    assert world.manager.session_cal_active
    world.select(world.second)
    t0 = world.rig.clock.now_ns()

    def lit(start: int) -> None:
        for k in range(12):
            t = start + k * 100_000_000
            pair = (("a", t, self_a), ("b", t, self_b))
            world.rig.core.on_lit_watch_images(pair)

    self_a, self_b = world.images["a"], world.images["b"]
    lit(t0)
    assert TAG_CAL_PRESENCE not in world.rig.calibration_jobs.tags
    world.finish()
    lit(t0 + 2_000_000_000)
    assert TAG_CAL_PRESENCE in world.rig.calibration_jobs.tags
    world.finish()
    assert world.manager.session_cal_active and world.rig.core.tee_may_open() != ""


# ---------------------------------------------------------------- no repeated solve


def test_no_solve_after_a_movement(world: World) -> None:
    sc_id = world.calibrated()
    world.manager.movement_status = MovementStatus("moved", session_calibration_id=sc_id)
    world.select(world.second)
    world.finish()
    _assert_old_pair(world, sc_id, "the unit moved after the session calibration")


def test_no_solve_when_the_frames_are_not_in_the_memory(world: World) -> None:
    """The app opened the session again: the session calibration comes from the disk."""
    sc_id = world.calibrated()
    world.rig.core.calibration = CalibrationManager(world.rig.core)
    world.connect()
    world.finish()
    assert world.state().reason_code == ""
    world.select(world.second)
    world.finish()
    _assert_old_pair(world, sc_id, "does not have the frames of it in the memory")
    # A new session calibration ends the state.
    world.calibrate()
    world.finish()
    assert world.state().reason_code == ""
    assert world.state().calibration_id == world.second.calibration_id


def test_no_solve_with_a_camera_calibration_of_another_image_size(world: World) -> None:
    """The rotation applies, the size of the frames of the session calibration does not."""
    sc_id = world.calibrated()
    cameras = {
        c: dataclasses.replace(v, width_px=v.width_px * 2) for c, v in world.first.cameras.items()
    }
    world.select(dataclasses.replace(world.first, cameras=cameras).with_identifier())
    world.finish()
    _assert_old_pair(world, sc_id, "the new one does not apply to its frames: camera A")


def test_no_solve_with_a_camera_calibration_that_does_not_apply_to_the_cameras(
    world: World,
) -> None:
    sc_id = world.calibrated()
    turned = dataclasses.replace(world.first, rotation={"a": 180, "b": 180}).with_identifier()
    world.select(turned)
    world.finish()
    assert world.solves == [world.first.calibration_id]
    text = world.warnings()[-1]
    assert "does not apply to the cameras" in text
    assert f"The shots use the camera calibration {world.first.calibration_id}" in text
    # The session stays linked to the first one; the core tells the problem to the analysis.
    assert world.session_json()["calibration_id"] == world.first.calibration_id
    state = world.state()
    assert (state.mode, state.reason_code, state.session_calibration_id) == (
        live.MODE_FULL,
        live.REASON_SESSION_CALIBRATION_OLD_CAMERA,
        sc_id,
    )
    assert "is not used: camera A" in state.text


def test_no_solve_without_a_number_in_the_session_folder(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    sc_id = world.calibrated()

    def no_disk() -> int:
        raise OSError("the disk is full (test)")

    monkeypatch.setattr(world.rig.session, "allocate_calibration", no_disk)
    world.select(world.second)
    world.finish()
    _assert_old_pair(world, sc_id, "the disk is full (test)")


def test_a_failed_session_calibration_is_not_solved_again(world: World) -> None:
    world.calibrate(fixture_path=str(world.store / "not-there.json"))
    world.finish()
    world.select(world.second)
    world.finish()
    assert world.solves == [world.first.calibration_id]
    assert world.state().reason_code == live.REASON_SESSION_CALIBRATION_FAILED


# ---------------------------------------------------------------- the repeated solve fails


def test_a_repeated_solve_with_the_status_fail(world: World) -> None:
    """As each failed session calibration: then none applies (vision design section 11.1)."""
    world.calibrated()
    world.select(changed_camera_result(world.first, 1.03))
    world.finish()
    scal = world.manager.session_calibration
    assert scal is not None and scal.status == "fail"
    text = world.warnings()[-1]
    assert "failed" in text and "solved again" in text
    assert text.endswith("Do the session calibration again.")
    state = world.state()
    assert (state.mode, state.reason_code) == (
        live.MODE_NO_SESSION,
        live.REASON_SESSION_CALIBRATION_FAILED,
    )
    assert "do the session calibration again" in state.text
    assert len(world.solves) == 2  # no loop


def test_a_repeated_solve_that_stops_with_an_error(world: World) -> None:
    sc_id = world.calibrated()
    world.solve_error = RuntimeError("the solver stopped (test)")
    world.select(world.second)
    world.finish()
    assert len(world.solves) == 2  # no loop
    assert "the solver stopped (test)" in world.warnings()[-1]
    state = world.state()
    assert (state.mode, state.reason_code, state.session_calibration_id) == (
        live.MODE_FULL,
        live.REASON_SESSION_CALIBRATION_OLD_CAMERA,
        sc_id,
    )
    # The user selects it again: the frames are still there.
    world.solve_error = None
    world.select(world.second)
    world.finish()
    assert world.state().calibration_id == world.second.calibration_id
    assert world.state().reason_code == ""


def test_another_selection_during_a_repeated_solve_that_stops_with_an_error(world: World) -> None:
    """The error is of the earlier selection: the newest one gets its own solve."""
    world.calibrated()
    third = changed_camera_result(world.first, 0.999)
    world.solve_error = RuntimeError("the solver stopped (test)")
    world.select(world.second)
    world.select(third)
    (done,) = [d for d in world.rig.calibration_jobs.run() if d.tag == TAG_CAL_SOLVE]
    world.solve_error = None
    world.rig.core.handle(done)
    world.finish()
    ids = [r.calibration_id for r in (world.first, world.second, third)]
    assert world.solves == ids
    assert (world.state().calibration_id, world.state().reason_code) == (ids[2], "")


# ---------------------------------------------------------------- the movement check


def _movement(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    def check(_refs: Any, _cur: Any, *, session_calibration_id: str, **_k: Any) -> Any:
        status = MovementStatus(value, session_calibration_id=session_calibration_id)  # type: ignore[arg-type]
        return MovementCheckResult(status, {}, {}, {})

    monkeypatch.setattr(core_calibration, "check_movement", check)


def test_a_movement_check_during_the_solve_stays_valid(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reference images are the same: the result of the check is not dropped, and the shot
    record gets its ``movement.json`` with the session calibration that applies now."""
    world.calibrated()
    _movement(monkeypatch, "moved")
    world.select(world.second)
    rig = world.rig
    for c in ("a", "b"):
        rig.frame(c, 5.035, image=ball_image())  # type: ignore[arg-type]
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    assert world.manager.movement_pending(1)
    solve, check = rig.calibration_jobs.run()
    rig.core.handle(solve)
    assert world.manager.movement_pending(1)  # not settled by the new session calibration
    rig.core.handle(check)
    rig.written()
    assert not world.manager.movement_pending(1)
    scal = world.manager.session_calibration
    assert scal is not None and scal.calibration_id == world.second.calibration_id
    path = rig.session.records_dir / "0001_shot" / "movement.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["movement"] == "moved"
    assert data["session_calibration_id"] == scal.session_calibration_id
    assert world.manager.movement_status == MovementStatus(
        "moved", session_calibration_id=scal.session_calibration_id
    )


def test_a_movement_that_was_found_during_the_solve_stays(world: World) -> None:
    sc_id = world.calibrated()
    world.select(world.second)
    world.manager.movement_status = MovementStatus("moved", session_calibration_id=sc_id)
    world.finish()
    status = world.manager.movement_status
    assert status.movement == "moved" and status.session_calibration_id != sc_id
    # A session calibration with new frames ends it, and then the old checks do not count.
    world.calibrate()
    world.finish()
    assert world.manager.movement_status.movement == "not_moved"
    assert world.manager._same_reference == frozenset()


# ---------------------------------------------------------------- what the core tells


def test_the_state_of_the_cameras_for_the_live_analysis(world: World) -> None:
    state = world.manager.live_camera_state()
    assert state == live.CameraState(rotations={"a": 0, "b": 0})
    image = np.zeros((120, 240), np.uint8)
    world.rig.core.on_lit_watch_images((("a", 1, image),))
    assert world.manager.live_camera_state().sizes == {"a": (240, 120)}


def test_an_active_calibration_that_cannot_be_read_is_told_without_the_path(
    world: World,
) -> None:
    camera_calibration_file(world.first.calibration_id, world.store).write_text("{", "utf-8")
    world.rig.core.handle(cmd.ReloadCameraCalibration())
    state = world.manager.live_camera_state()
    assert state.problem_code == live.REASON_CAMERA_CALIBRATION_FILE
    assert "is not JSON" in state.problem and str(world.store) not in state.problem
    assert state.problem_id is None
