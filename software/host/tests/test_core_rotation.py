"""``SetCameraRotation``: the rotation of a camera changes during the session (issue #556).

The core with a fake of the camera services (the change waits for ``Frames.finish``, as in the
camera thread), then the real app with the simulated controller and the test cameras.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from core_rig import FakeFrames, Rig
from integration_rig import crash, session_folder, shoot, start_app
from tee_fake import FakeTeeWatcher

from flopshot.cameras.interface import CameraId, Frame
from flopshot.cameras.service import CameraEvent, FrameExpired
from flopshot.cameras.test_layer import SyntheticImages, TestCameraLayer
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import rotation as rot
from flopshot.core.app import CameraSetup, SessionParams
from flopshot.link.protocol import dumps_record
from flopshot.runner.simulate import SimSetup
from flopshot.storage.reader import read_session_info
from flopshot.storage.tee_zones import zones_for_record
from flopshot.teewatch.types import TeeWatchConfig, TeeZone

ZONES = {"a": TeeZone(40.0, 30.0, 10.0), "b": TeeZone(50.0, 30.0, 10.0)}
LATER = 10.0  # s: long after the stop of the session start


class Frames(FakeFrames):
    """The camera services with a rotation. A change waits in the camera thread for ``finish``."""

    def __init__(self, modes: Any) -> None:
        super().__init__(modes)
        self.rotation = {"a": 0, "b": 0}
        self.waiting: list[tuple[CameraId, int, int, Callable[[], str]]] = []

    def settings(self, camera: CameraId) -> dict[str, Any] | None:
        return {**(super().settings(camera) or {}), "rotation": self.rotation[camera]}

    def set_rotation(
        self, camera: CameraId, rotation: int, request: int, refusal: Callable[[], str]
    ) -> None:
        self.waiting.append((camera, rotation, request, refusal))

    def finish(self, rig: Rig) -> None:
        """The camera thread does the changes; the core gets its items."""
        waiting, self.waiting = self.waiting, []
        for camera, rotation, request, refusal in waiting:
            reason = refusal()
            old: list[Frame] = []
            if not reason:
                self.rotation[camera] = rotation
                old = self.rings[camera].remove_all()
            for frame in old:
                rig.core.handle(FrameExpired(frame))
            detail = {"rotation": rotation, "request": request, "reason": reason}
            rig.core.handle(CameraEvent(camera, "rotation", rig.clock.now_ns(), "", detail))


def split(frames: Frames, camera: str = "a") -> CameraEvent:
    """The camera thread does the change now. The event, which the core did not handle yet."""
    (item,) = [w for w in frames.waiting if w[0] == camera]
    frames.waiting.remove(item)
    cam, rotation, request, refusal = item
    assert refusal() == ""
    frames.rotation[cam] = rotation
    frames.rings[cam].remove_all()
    return CameraEvent(
        cam, "rotation", 0, "", {"rotation": rotation, "request": request, "reason": ""}
    )


def lines(rig: Rig) -> list[tuple[int | None, int]]:
    """The changes of the rotation in events.jsonl."""
    return [(e["old"], e["new"]) for e in rig.jsonl() if e.get("name") == "rotation"]


def make_rig(tmp_path: Path, mode: str = "trigger") -> tuple[Rig, Frames, FakeTeeWatcher]:
    watcher = FakeTeeWatcher()
    rig = Rig(tmp_path, modes={"a": mode, "b": mode}, tee_factory=lambda: watcher)
    frames = Frames(dict(rig.modes))
    rig.frames = rig.core.frames = frames  # type: ignore[assignment]
    rig.core.assembly.host = rig.core
    for c in ("a", "b"):
        detail = {"mode": mode, "settings": frames.settings(c)}  # type: ignore[arg-type]
        rig.core.handle(CameraEvent(c, "connected", rig.clock.now_ns(), "", detail))  # type: ignore[arg-type]
    rig.ready(proto=3)
    rig.at(2.0)
    rig.run_jobs()
    rig.at(LATER)
    rig.run_jobs()
    assert rig.core.rotation.refusal() == ""
    return rig, frames, watcher


def answers(rig: Rig) -> list[tuple[str, int, bool, str]]:
    return [(e.camera, e.rotation, e.ok, e.reason) for e in rig.of(out.CameraRotationChanged)]


def turn(rig: Rig, camera: str = "a", rotation: Any = 180) -> None:
    rig.core.handle(cmd.SetCameraRotation(camera, rotation))  # type: ignore[arg-type]


def refused(rig: Rig, frames: Frames, reason: str) -> None:
    """The command changes nothing and tells ``reason``."""
    n = len(answers(rig))
    turn(rig)
    assert answers(rig)[n:] == [("a", 180, False, reason)]
    assert frames.waiting == [] and frames.rotation == {"a": 0, "b": 0}
    assert any(reason in m for m in rig.messages("warning"))


# ---------------------------------------------------------------- done


def test_the_change_is_done_with_one_answer_and_it_is_in_the_session(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    turn(rig)
    assert answers(rig) == [] and frames.rotation["a"] == 0  # the camera thread does it
    turn(rig)  # the same camera again, before the answer
    assert answers(rig) == [("a", 180, False, rot.IN_PROGRESS_TEXT)]
    frames.finish(rig)
    assert answers(rig)[1:] == [("a", 180, True, "")]
    (line,) = [e for e in rig.jsonl() if e["type"] == "settings" and e["name"] == "rotation"]
    assert (line["target"], line["old"], line["new"]) == ("camera_a", 0, 180)
    assert line["from_record"] == 1 and line["utc"]
    stored = read_session_info(rig.session.folder).camera_settings
    assert [(stored[c] or {})["rotation"] for c in ("a", "b")] == [180, 0]
    assert rig.core.calibration.frame_rotations() == {"a": 180, "b": 0}


def test_the_same_rotation_is_done_without_an_event_in_the_session(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    turn(rig, rotation=0)
    frames.finish(rig)
    assert answers(rig) == [("a", 0, True, "")]
    assert not [e for e in rig.jsonl() if e.get("name") == "rotation"]


def test_the_two_cameras_change_apart(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    turn(rig, "a")
    turn(rig, "b")
    frames.finish(rig)
    assert answers(rig) == [("a", 180, True, ""), ("b", 180, True, "")]
    turn(rig, "a", 0)
    frames.finish(rig)
    assert rig.core.calibration.frame_rotations() == {"a": 0, "b": 180}


@pytest.mark.parametrize("rotation", [90, "180", 180.0, True, None])
def test_a_bad_value_and_an_unknown_camera_are_refused(tmp_path: Path, rotation: Any) -> None:
    rig, frames, _ = make_rig(tmp_path)
    turn(rig, "a", rotation)
    turn(rig, "c", 180)
    assert [a[2] for a in answers(rig)] == [False, False] and all(a[3] for a in answers(rig))
    assert frames.waiting == []


def test_a_camera_service_that_stops_gives_the_answer(tmp_path: Path) -> None:
    rig, _, _ = make_rig(tmp_path)
    turn(rig)
    rig.core.handle(CameraEvent("a", "stopped", rig.clock.now_ns(), "", {}))
    assert answers(rig) == [("a", 180, False, rot.STOPPED_TEXT)]


def test_a_session_without_cameras_refuses(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    frames.modes.clear()
    refused(rig, frames, rot.NO_SERVICE_TEXT)


# ---------------------------------------------------------------- the refusals


def arm(rig: Rig) -> None:
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    rig.state_ready()


def test_refused_at_the_session_start_until_the_controller_confirms(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    frames = Frames(dict(rig.modes))
    rig.frames = rig.core.frames = frames  # type: ignore[assignment]
    rig.at(LATER)
    assert rig.core.arm.start_unknown
    refused(rig, frames, rot.POSSIBLY_ARMED_TEXT)


def test_refused_from_the_ready_command_until_after_the_confirmed_stop(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    rig.core.handle(cmd.Ready())
    refused(rig, frames, rot.ARM_ON_WAY_TEXT)
    rig.run_jobs()
    rig.state_ready()
    refused(rig, frames, rot.ARMED_TEXT)
    rig.at(LATER + 1)
    rig.core.handle(cmd.Stop())
    refused(rig, frames, rot.POSSIBLY_ARMED_TEXT)
    rig.run_jobs()  # the controller confirms the stop
    assert not rig.core.arm.armed and not rig.core.arm.unconfirmed
    refused(rig, frames, rot.RECENT_TEXT)  # the record of a shot can still arrive
    rig.at(LATER + 1 + rot.AFTER_ARM_NS / 1e9 + 0.1)
    turn(rig)
    frames.finish(rig)
    assert answers(rig)[-1] == ("a", 180, True, "")


def test_refused_while_an_arm_is_assumed_without_an_answer(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    rig.core.arm.controller, rig.core.arm._assumed = "armed", True
    refused(rig, frames, rot.POSSIBLY_ARMED_TEXT)


def test_refused_during_a_shot_and_a_short_time_after_a_trigger_frame(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    lines = rig.lines(1, LATER - 0.5)
    rig.feed(lines[:2])
    assert rig.core.record_in_progress()
    refused(rig, frames, rot.SHOT_TEXT)
    rig.at(LATER + 5)  # the time limit closes the record
    assert not rig.core.record_in_progress()
    rig.frame("a", LATER + 5)
    refused(rig, frames, rot.SHOT_TEXT)  # its shot record can still come


def test_refused_during_a_dump(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    rig.core.handle(cmd.MissedShot())
    assert rig.core.dumps.active
    refused(rig, frames, rot.DUMP_TEXT)


@pytest.mark.parametrize(
    ("values", "reason"),
    [
        ({"focus": True}, rot.BOARD_TEXT),
        ({"phase": "paused"}, rot.BOARD_TEXT),
        ({"phase": "calculating"}, rot.BOARD_SOLVE_TEXT),
    ],
)
def test_refused_during_the_pictures_of_the_board(
    tmp_path: Path, values: dict[str, Any], reason: str
) -> None:
    rig, frames, _ = make_rig(tmp_path)
    for name, value in values.items():
        setattr(rig.core.board, name, value)
    refused(rig, frames, reason)


def test_refused_during_the_session_calibration_until_the_user_ends_it(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    rig.core.handle(cmd.SetSessionCalibrationState(True))
    rig.at(LATER + 5)
    refused(rig, frames, rot.SESSION_CALIBRATION_TEXT)
    rig.core.handle(cmd.SetSessionCalibrationState(False))
    rig.core.calibration._pending_solves.add(1)
    refused(rig, frames, rot.SOLVE_TEXT)
    rig.core.calibration._pending_solves.clear()
    turn(rig)
    assert len(frames.waiting) == 1


def test_refused_during_the_check_after_a_shot(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    rig.core.tee.gone = object()  # type: ignore[assignment]
    refused(rig, frames, rot.SHOT_TEXT)


def test_refused_while_calibration_frames_are_in_work(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    rig.core.calibration._run = object()  # type: ignore[assignment]
    assert not rig.core.calibration.session_cal_active
    refused(rig, frames, rot.SESSION_CALIBRATION_TEXT)


def test_refused_while_the_session_ends(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    rig.core._ending = True
    refused(rig, frames, rot.ENDS_TEXT)


# ---------------------------------------------------------------- an arm in the short time


def test_an_arm_before_the_change_wins_and_does_not_wait(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    turn(rig)
    arm(rig)  # the camera thread did not do the change yet
    assert rig.core.arm.controller == "armed"
    frames.finish(rig)
    assert frames.rotation["a"] == 0
    assert answers(rig) == [("a", 180, False, rot.ARMED_TEXT)]
    assert not [e for e in rig.jsonl() if e.get("name") == "rotation"]
    turn(rig)  # the request is not in progress any more: the reason is the arm
    assert answers(rig)[-1][3] == rot.ARMED_TEXT


def test_an_event_of_the_change_in_an_arm_warns_the_user(tmp_path: Path) -> None:
    """The change, then R before the core handles the event of the change (F6)."""
    rig, frames, _ = make_rig(tmp_path)
    turn(rig)
    event = split(frames)
    arm(rig)
    rig.core.handle(event)
    assert answers(rig) == [("a", 180, True, "")] and rig.core.arm.armed
    assert rot.CHANGED_ARMED_TEXT.format(camera="A") in rig.messages("warning")


# ---------------------------------------------------------------- the settings come first


@pytest.mark.parametrize("rotations", [{"a": 0, "b": 0}, {}])
def test_a_change_of_the_controls_directly_before(tmp_path: Path, rotations: Any) -> None:
    """The ``controls`` event fills the known settings with the new rotation (F1)."""
    rig, frames, _ = make_rig(tmp_path)
    set_zones(rig, rotations)
    rig.core.handle(cmd.SetCameraControls("a", {"gain": 5.0}))
    turn(rig)
    event = split(frames)
    detail = {"controls": {"gain": 5.0}}
    rig.core.handle(CameraEvent("a", "controls", rig.clock.now_ns(), "", detail))
    assert (rig.core.controls.settings["a"] or {})["rotation"] == 180  # before the event
    n = len(rig.of(out.CalibrationStatusEvent))
    rig.core.handle(event)
    assert answers(rig) == [("a", 180, True, "")] and lines(rig) == [(0, 180)]
    assert set(rig.core.tee.config.zones) == {"b"}
    assert len(rig.of(out.CalibrationStatusEvent)) > n


def test_a_tick_between_the_second_change_and_its_event(tmp_path: Path) -> None:
    """The tick after the first change reads the settings of the second one (F1)."""
    rig, frames, _ = make_rig(tmp_path)
    set_zones(rig, {"a": 180, "b": 0})
    turn(rig)
    frames.finish(rig)
    turn(rig, rotation=0)
    event = split(frames)
    rig.core.tick()
    assert (rig.core.controls.settings["a"] or {})["rotation"] == 0  # before the event
    rig.core.handle(event)
    assert lines(rig) == [(0, 180), (180, 0)]
    assert set(rig.core.tee.config.zones) == {"b"}


def test_a_change_with_the_same_value_examines_the_zones_and_the_calibration(
    tmp_path: Path,
) -> None:
    rig, frames, _ = make_rig(tmp_path)
    set_zones(rig, {"a": 0, "b": 0})
    epoch, n = rig.core.tee._epoch, len(rig.of(out.CalibrationStatusEvent))
    turn(rig, rotation=0)
    frames.finish(rig)
    assert rig.core.tee._epoch > epoch and len(rig.of(out.CalibrationStatusEvent)) > n
    assert lines(rig) == [] and set(rig.core.tee.config.zones) == {"a", "b"}


def test_the_old_rotation_is_not_known_before_the_first_connection(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    frames = Frames(dict(rig.modes))
    rig.frames = rig.core.frames = frames  # type: ignore[assignment]
    rig.core.handle(CameraEvent("a", "rotation", 0, "", {"rotation": 180, "request": 1}))
    rig.core.handle(CameraEvent("a", "rotation", 0, "", {"rotation": 0, "request": 2}))
    assert lines(rig) == [(None, 180), (180, 0)]


# ---------------------------------------------------------------- each command gets its answer


def test_a_command_after_the_service_stopped_is_refused(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    rig.core.handle(CameraEvent("a", "stopped", rig.clock.now_ns(), "", {}))
    refused(rig, frames, rot.STOPPED_TEXT)
    refused(rig, frames, rot.STOPPED_TEXT)  # not "in progress"
    turn(rig, "b")  # the other camera has its service
    frames.finish(rig)
    assert answers(rig)[-1] == ("b", 180, True, "")


def test_the_session_end_answers_the_open_changes_and_a_late_command(tmp_path: Path) -> None:
    rig, _, _ = make_rig(tmp_path)
    turn(rig)
    rig.core.end_session()
    assert answers(rig) == [("a", 180, False, rot.ENDS_TEXT)]
    turn(rig, "b")
    rig.core.put(cmd.SetCameraRotation("b", 0))  # the core reads its inbox no more
    assert answers(rig)[1:] == [("b", 180, False, rot.ENDS_TEXT), ("b", 0, False, rot.ENDS_TEXT)]


def test_the_session_end_handles_a_change_that_is_done_and_a_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The two come when the cameras stop: the core does not read its inbox as usual any more."""
    rig, frames, _ = make_rig(tmp_path)
    turn(rig)
    event, stop = split(frames), frames.stop

    def last_items() -> list[Frame]:
        rig.core.put(event)
        rig.core.put(cmd.SetCameraRotation("b", 180))
        return stop()

    monkeypatch.setattr(frames, "stop", last_items)
    rig.core.end_session()
    assert answers(rig) == [("a", 180, True, ""), ("b", 180, False, rot.ENDS_TEXT)]
    assert lines(rig) == [(0, 180)]


def test_an_error_after_the_change_does_not_stop_the_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig, frames, _ = make_rig(tmp_path)

    def broken(*_: Any) -> None:
        raise RuntimeError("broken")

    monkeypatch.setattr(rig.core.tee, "on_camera_rotation", broken)
    turn(rig)
    frames.finish(rig)
    assert answers(rig) == [("a", 180, True, "")]
    assert any("broken" in m for m in rig.messages("error"))


def test_an_event_with_another_request_is_not_the_answer(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    turn(rig)
    detail = {"rotation": 0, "request": 99, "reason": ""}
    rig.core.handle(CameraEvent("a", "rotation", rig.clock.now_ns(), "", detail))
    assert answers(rig) == []
    turn(rig)
    assert answers(rig) == [("a", 180, False, rot.IN_PROGRESS_TEXT)]
    frames.finish(rig)
    assert answers(rig)[1:] == [("a", 180, True, "")]


# ---------------------------------------------------------------- the old frames


def test_no_frame_of_the_old_rotation_is_in_the_next_record(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path, "stream")
    rig.frame("a", LATER - 0.1, mark=1)
    rig.frame("b", LATER - 0.1, mark=1)
    turn(rig)
    frames.finish(rig)
    assert len(frames.rings["a"]) == 0 and len(frames.rings["b"]) == 1
    assert rig.writer.orphans == []  # stream frames are dropped


def test_an_old_trigger_frame_becomes_an_orphan_frame_as_before(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    rig.frame("a", LATER, mark=1)
    rig.clock.set_ns(round((LATER + 3) * 1e9))
    turn(rig)
    frames.finish(rig)
    assert answers(rig) == [("a", 180, True, "")]
    assert len(rig.writer.orphans) == 1


# ---------------------------------------------------------------- the tee watcher


def set_zones(rig: Rig, rotations: dict[str, int]) -> None:
    config = TeeWatchConfig(zones=dict(ZONES), rotations=rotations)  # type: ignore[arg-type]
    rig.core.handle(cmd.SetTeeWatch(True, config))
    rig.run_jobs()


@pytest.mark.parametrize("rotations", [{"a": 0, "b": 0}, {}])
def test_the_zone_goes_out_and_comes_back(tmp_path: Path, rotations: dict[str, int]) -> None:
    """Also a zone without a saved rotation (an older file): it was correct until the change."""
    rig, frames, _ = make_rig(tmp_path)
    set_zones(rig, rotations)
    assert set(rig.core.tee.config.zones) == {"a", "b"}
    turn(rig)
    frames.finish(rig)
    assert set(rig.core.tee.config.zones) == {"b"}
    assert set(rig.of(out.TeeEvent)[-1].config.zones) == {"b"}
    assert any("tee zone of camera A" in m for m in rig.messages("warning"))
    turn(rig, rotation=0)
    frames.finish(rig)
    assert set(rig.core.tee.config.zones) == {"a", "b"}
    assert set(rig.of(out.TeeEvent)[-1].config.zones) == {"a", "b"}


def stored_tee(rig: Rig) -> dict[str, Any]:
    rig.writer.flush()
    return read_session_info(rig.session.folder).extra["settings"]["tee_watch"]


def test_a_zone_without_a_rotation_gets_the_old_one_in_the_file(tmp_path: Path) -> None:
    """F3: the analysis, the same settings again and a continued session use the zone only for
    the rotation from before the change."""
    rig, frames, _ = make_rig(tmp_path / "1")
    set_zones(rig, {})
    assert stored_tee(rig)["rotations"] == {}
    turn(rig)
    frames.finish(rig)
    tee = stored_tee(rig)
    assert tee["rotations"] == {"a": 0} and set(tee["zones"]) == {"a", "b"}
    of = {"a": {"rotation": 180}, "b": {"rotation": 0}}
    assert set(zones_for_record(tee, of)) == {"b"}
    set_zones(rig, {})  # the same stored settings again
    assert set(rig.core.tee.config.zones) == {"b"}
    assert stored_tee(rig)["rotations"] == {"a": 0}
    turn(rig, rotation=0)
    frames.finish(rig)
    assert set(rig.core.tee.config.zones) == {"a", "b"}
    # A new zone without a rotation is a zone of the user: it is used, as before.
    turn(rig)
    frames.finish(rig)
    new = TeeWatchConfig(zones={"a": TeeZone(20.0, 20.0, 10.0)})
    rig.core.handle(cmd.SetTeeWatch(True, new))
    assert set(rig.core.tee.config.zones) == {"a"} and stored_tee(rig)["rotations"] == {}


@pytest.mark.parametrize(("rotation", "used"), [(0, {"a", "b"}), (180, {"b"})])
def test_a_continued_session_knows_the_rotation_of_the_zone(
    tmp_path: Path, rotation: int, used: set[str]
) -> None:
    rig, frames, _ = make_rig(tmp_path / "1")
    set_zones(rig, {})
    turn(rig)
    frames.finish(rig)
    rig.writer.flush()
    later = Rig(tmp_path / "2", tee_factory=FakeTeeWatcher)
    later.session.update(extra=read_session_info(rig.session.folder).extra)
    later.core.tee.load()  # as at the start of a continued session
    cameras = Frames(dict(later.modes))
    cameras.rotation["a"] = rotation
    later.frames = later.core.frames = cameras  # type: ignore[assignment]
    for c in ("a", "b"):
        detail = {"mode": "trigger", "settings": cameras.settings(c)}  # type: ignore[arg-type]
        later.core.handle(CameraEvent(c, "connected", 0, "", detail))  # type: ignore[arg-type]
    assert set(later.core.tee.config.zones) == used


def test_the_watch_runs_from_before_end(tmp_path: Path) -> None:
    """A watch run that is open at the event (R directly after the change): its next frames do not
    go to the detector as frames of this run."""
    rig, frames, _ = make_rig(tmp_path)
    set_zones(rig, {"a": 0, "b": 0})
    turn(rig)
    event = split(frames)
    arm(rig)
    start = {"t": "watch", "ev": "start", "start_us": 11_000_000, "period_us": 52631}
    rig.feed([dumps_record({**start, "flash_div": 2})])
    (run,) = rig.core.tee.runs
    assert run.stop_ns is None
    rig.core.handle(event)
    assert run.stop_ns is not None and rig.core.tee._open_run() is None


def test_the_live_analysis_examines_its_calibration_again(tmp_path: Path) -> None:
    """Also when the problem of the camera calibration did not change (here: there is none)."""
    rig, frames, _ = make_rig(tmp_path)
    calls: list[int] = []
    rig.core.live_calibration_changed = lambda: calls.append(1)  # type: ignore[method-assign]
    turn(rig)
    frames.finish(rig)
    assert rig.core.calibration.camera_problem in (None, "") and calls


def test_a_zone_that_was_saved_with_the_new_rotation_comes_back(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    set_zones(rig, {"a": 180, "b": 0})
    assert set(rig.core.tee.config.zones) == {"b"}
    turn(rig)
    frames.finish(rig)
    assert set(rig.core.tee.config.zones) == {"a", "b"}


def test_a_detector_result_of_the_old_frames_does_not_count(tmp_path: Path) -> None:
    rig, frames, watcher = make_rig(tmp_path, "stream")
    set_zones(rig, {"a": 0, "b": 0})
    rig.frame("a", LATER + 0.1)
    rig.at(LATER + 0.1)
    turn(rig)
    frames.finish(rig)
    epoch = rig.core.tee._epoch
    results = rig.tee_jobs.run()  # the feed of the old frame ends after the change
    for done in results:
        rig.core.handle(done)
    assert any(getattr(d.result, "epoch", epoch) < epoch for d in results)
    assert rig.core.tee.status is None


def test_the_kept_images_of_the_watch_flashes_go(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    image = np.zeros((8, 16), dtype=np.uint8)
    rig.core.calibration.on_lit_watch_images((("a", rig.clock.now_ns(), image),))
    assert rig.core.calibration._lit_watch["a"]
    turn(rig)
    frames.finish(rig)
    assert not rig.core.calibration._lit_watch["a"]


def test_the_calibration_state_goes_out_again(tmp_path: Path) -> None:
    rig, frames, _ = make_rig(tmp_path)
    n = len(rig.of(out.CalibrationStatusEvent))
    turn(rig)
    frames.finish(rig)
    assert len(rig.of(out.CalibrationStatusEvent)) > n


def test_the_analysis_uses_only_a_zone_of_the_rotation_of_the_record() -> None:
    zones = {"a": {"cx": 1.0}, "b": {"cx": 2.0}}
    tee = {"zones": zones, "rotations": {"a": 180, "b": 0}}
    of = {"a": {"rotation": 0}, "b": {"rotation": 0}}
    assert zones_for_record(tee, of) == {"b": zones["b"]}
    assert zones_for_record(tee, {"a": {"rotation": 180}, "b": None}) == zones
    assert zones_for_record({"zones": zones}, of) == zones  # an older file
    assert zones_for_record({"zones": 3}, of) == {}


# ---------------------------------------------------------------- the app, without hardware


def turn_app(app: Any, events: Any, camera: str, rotation: int) -> None:
    """Stop, then the command until the core does it."""
    app.command(cmd.Stop())
    for _ in range(100):
        n = len(events.of(out.CameraRotationChanged))
        app.command(cmd.SetCameraRotation(camera, rotation))  # type: ignore[arg-type]
        if events.wait(out.CameraRotationChanged, n + 1)[n].ok:
            return
        time.sleep(0.1)
    pytest.fail("the rotation did not change")


def test_the_zones_are_correct_with_the_real_threads(tmp_path: Path, sim_setup: SimSetup) -> None:
    """The camera thread does the controls and the rotation before the core gets their events."""
    pictures = {c: TestCameraLayer(SyntheticImages(blobs=[(420, 300)])) for c in ("a", "b")}
    cameras = {c: CameraSetup(layer, "stream") for c, layer in pictures.items()}  # type: ignore[arg-type]
    app, events = start_app(tmp_path, sim_setup, cameras=cameras, tee_factory=FakeTeeWatcher)
    core = app.core
    assert core is not None
    request = core.rotation.request

    def slow_core(camera: object, rotation: object) -> None:
        request(camera, rotation)
        time.sleep(0.05)  # the core thread is busy: the camera thread is faster

    core.rotation.request = slow_core  # type: ignore[method-assign]
    app.command(cmd.SetTeeWatch(True, TeeWatchConfig(dict(ZONES), rotations={"a": 0, "b": 0})))  # type: ignore[arg-type]
    turn_app(app, events, "a", 180)
    seen = []
    for i, rotation in enumerate([0, 180, 0, 180]):
        n = len(events.of(out.CameraRotationChanged))
        app.command(cmd.SetCameraControls("a", {"gain": float(i + 1)}))
        app.command(cmd.SetCameraRotation("a", rotation))
        assert events.wait(out.CameraRotationChanged, n + 1)[n].ok
        seen.append(set(core.tee.config.zones))
    folder = session_folder(tmp_path)
    app.end()
    assert seen == [{"a", "b"}, {"b"}] * 2
    log = [json.loads(x) for x in (folder / "events.jsonl").read_text("utf-8").splitlines()]
    changes = [(e["old"], e["new"]) for e in log if e.get("name") == "rotation"]
    assert changes == [(0, 180), (180, 0), (0, 180), (180, 0), (0, 180)]


def images(folder: Path, number: int, camera: str) -> list[np.ndarray]:
    (record,) = folder.glob(f"records/{number:04d}_shot")
    data = json.loads((record / "shot.json").read_text("utf-8"))
    return [
        cv2.imread(str(record / f["file"]), cv2.IMREAD_GRAYSCALE)
        for f in data["cameras"][camera]["frames"]
        if f["status"] == "ok"
    ]


def rotations(folder: Path, number: int) -> dict[str, int]:
    data = json.loads((folder / f"records/{number:04d}_shot/shot.json").read_text("utf-8"))
    return {c: s["rotation"] for c, s in data["settings"]["cameras"].items()}


def centre(image: np.ndarray) -> tuple[float, float]:
    """The centre of the light, from the centre of the image."""
    ys, xs = np.nonzero(image > 100)
    h, w = image.shape
    return float(xs.mean()) - (w - 1) / 2, float(ys.mean()) - (h - 1) / 2


def test_a_shot_after_the_change_and_a_continue(tmp_path: Path, sim_setup: SimSetup) -> None:
    app, events = start_app(tmp_path, sim_setup)
    controller = sim_setup.server.controller
    controller.test_ready()
    shoot(app, events, [1])
    turn_app(app, events, "a", 180)
    controller.test_ready()
    shoot(app, events, [2])
    folder = session_folder(tmp_path)
    layer = sim_setup.layers["a"]
    assert (layer.opens, layer.closes) == (1, 0)  # the camera did not close
    crash(app)
    assert rotations(folder, 1) == {"a": 0, "b": 0}
    assert rotations(folder, 2) == {"a": 180, "b": 0}
    for camera, sign in (("a", -1), ("b", 1)):
        before, after = images(folder, 1, camera), images(folder, 2, camera)
        assert before and after
        x, y = centre(before[0])
        assert abs(x) > 5 and abs(y) > 5  # a turn is visible in this picture
        for image in after:
            assert centre(image) == pytest.approx((sign * x, sign * y), abs=1.0)
    info = read_session_info(folder)
    assert [(info.camera_settings[c] or {})["rotation"] for c in ("a", "b")] == [180, 0]
    # A continue: the cameras open with the rotation of the settings of the app (here 0). The
    # records of before keep theirs.
    layers = {c: TestCameraLayer(SyntheticImages(blobs=[(420, 300)])) for c in ("a", "b")}
    cameras = {c: CameraSetup(layer, "trigger") for c, layer in layers.items()}  # type: ignore[arg-type]
    params = SessionParams("x", None, continue_folder=folder)
    app, events = start_app(tmp_path, sim_setup, cameras=cameras, params=params)
    assert app.writer is not None and app.writer.wait_idle(10)
    app.end()
    info = read_session_info(folder)
    assert (info.camera_settings["a"] or {})["rotation"] == 0
    assert rotations(folder, 2) == {"a": 180, "b": 0}


# ---------------------------------------------------------------- the kept tee zones (issue #555)


def kept_rig(tmp_path: Path, rotation: int) -> tuple[Rig, Frames]:
    """A session that starts with a kept zone of camera A, saved with ``rotation``. The two
    cameras connect with the rotation 0 (images of 16 x 8 pixels)."""
    rig = Rig(tmp_path, tee_factory=FakeTeeWatcher)
    frames = Frames(dict(rig.modes))
    rig.frames = rig.core.frames = frames  # type: ignore[assignment]
    config = TeeWatchConfig(
        zones={"a": ZONES["a"]}, rotations={"a": rotation}, image_sizes={"a": (16, 8)}
    )
    rig.core.tee.apply_kept(cmd.SetTeeWatch(True, config))
    for c in ("a", "b"):
        detail = {"mode": "trigger", "settings": frames.settings(c)}  # type: ignore[arg-type]
        rig.core.handle(CameraEvent(c, "connected", rig.clock.now_ns(), "", detail))  # type: ignore[arg-type]
    rig.ready(proto=3)
    rig.at(2.0)
    rig.run_jobs()
    rig.at(LATER)
    rig.run_jobs()
    return rig, frames


@pytest.mark.parametrize("saved", [180, 0])
def test_a_kept_zone_follows_the_rotation_of_its_camera(tmp_path: Path, saved: int) -> None:
    rig, frames = kept_rig(tmp_path, saved)
    for rotation in (0, 180, 0, 180):
        if rotation != frames.rotation["a"]:
            turn(rig, "a", rotation)
            frames.finish(rig)
        assert frames.rotation["a"] == rotation
        used = {"a"} if rotation == saved else set()
        assert set(rig.core.tee.config.zones) == used
        rig.run_jobs()
        if used:
            assert set(stored_tee(rig)["zones"]) == {"a"}
    assert set(rig.core.tee.saved_config.zones) == {"a"}  # the zone is not lost
