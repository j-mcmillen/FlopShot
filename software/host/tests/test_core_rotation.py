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
