"""The camera calibration with the calibration flashes (issue #528) without threads: the rig of
``test_calibration_calframes.py`` (records and stream frames with the times of the controller), with
synthetic pictures of the calibration board."""

from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np
import pytest
from core_rig import S, reply
from test_calibration_calframes import CALFRAMES, STREAM_S, CalRig
from test_core_safety import is_arm_command

from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.capture import PictureFolder, capture_info, read_capture_info
from flopshot.calibration.detect import detect_board
from flopshot.calibration.flash_pictures import (
    DROP_MAX,
    LOST_FRAME,
    LOST_FRAME_HELP,
    NO_BURST,
    NO_BURST_HELP,
    NO_WATCH,
    OTHER_LAYOUT,
    START_AGAIN,
    Burst,
    FlashCapture,
    PoseResult,
    burst_picture,
)
from flopshot.calibration.folder import FolderSolve
from flopshot.calibration.lens_focus import FocusMeter
from flopshot.calibration.result import Optics
from flopshot.calibration.store import get_active_calibration_result
from flopshot.cameras.interface import Frame
from flopshot.cameras.service import CameraEvent
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.board_capture import (
    CAMERAS_CHANGED,
    FAILURES_MAX,
    LIGHT_BLOCKED,
    NEEDS_STREAM,
    PAUSE_KEEPS,
    PAUSE_TEXT,
    PICTURES_DIR,
)
from flopshot.core.calibration import STOPPED_TEXT
from flopshot.link.client import LinkDisconnected, RequestTimeout
from flopshot.synth.camcal import (
    FastBoardRenderer,
    board_poses,
    calibration_rig,
    turn_180,
    turned_rig,
)
from flopshot.teewatch.types import TeeStatus

ONE = "calframes 1"
POSES = 22
BUDGET = "Refused: No more calibration frames are permitted in this 60 s (16 in each 60 s)."
HELD = "The camera calibration is active: a person is in front of the unit."
Images = dict[str, np.ndarray]
#: The stream frames of each camera with their number of flashes.
Lights = dict[str, dict[int, int]]
SPLIT: Lights = {"a": {4: 4}, "b": {4: 1, 5: 3}}
#: The part of the light of a burst that one watch flash gives.
WATCH = 0.21
#: The stream frames of one burst.
STREAM_FRAMES = 26
#: All the dark frames are this one picture: a new one for each frame takes much memory.
DARK = np.zeros((800, 1280), dtype=np.uint8)
SET = ["set cal_flash_count 4", "set cal_flash_period_us 450"]
SET_BACK = ["set cal_flash_count 8", "set cal_flash_period_us 1500"]


@pytest.fixture(scope="module")
def pictures() -> list[Images]:
    """``POSES`` poses of the board, as the two cameras see them with one burst."""
    poses = board_poses(POSES, seed=3)
    return [images for _, images in FastBoardRenderer(calibration_rig()).pictures(poses, seed=1)]


def empty() -> Images:
    return {c: np.full((800, 1280), 40, dtype=np.uint8) for c in "ab"}


class BoardRig(CalRig):
    """``CalRig`` with the commands of the camera calibration."""

    def __init__(self, tmp_path: Path, rotation: int = 0, **fields: Any) -> None:
        super().__init__(tmp_path, **fields)
        self.rig.link.replies[ONE] = reply("calframes", text="Calibration frames: 1, ...")
        plain = self.rig.frames.settings  # the real camera layer always reports the rotation
        self.rig.frames.settings = lambda c: {**(plain(c) or {}), "rotation": rotation}  # type: ignore[method-assign]
        for c in "ab":
            device = {"name": f"camera {c}", "path": f"usb-{c}", "serial": f"serial-{c}"}
            detail = {"device": device, "settings": {"rotation": rotation, "mode": "stream"}}
            self.core.handle(CameraEvent(c, "connected", 5, f"Camera {c}.", detail))  # type: ignore[arg-type]
        self.sequences = self.asked = 0
        self.flash_times: list[float] = []

    @property
    def board(self) -> Any:
        return self.core.board

    def begin(self, **fields: Any) -> None:
        self.core.handle(cmd.StartBoardCapture(**{"start_delay_s": 1.0, "pose_s": 8.0, **fields}))

    def disarm(self) -> None:
        """The controller confirms the stop."""
        self.record("state", state="idle", mode=None, reason="stop command", fault=False)

    def cal_settings(self) -> list[str]:
        """The commands for the settings of the calibration flashes."""
        return [c for c in self.sent() if c.startswith("set cal_flash")]

    def ball(self) -> int:
        """A still ball is on the tee. Returns the number of ``ball present`` until now."""
        for _ in range(2):
            now = self.core.now_ns() / 1e9
            tee = self.core.tee
            tee.flash_ok = True
            tee._status_since_s = now - 1.0
            tee.status = TeeStatus(now, "placed", {}, 0.0, 0.0, 1.0, "")
            tee._gate_decision()
            self.rig.run_jobs()
        return self.sent().count("ball present")

    def last(self) -> out.BoardCaptureEvent:
        return self.rig.of(out.BoardCaptureEvent)[-1]

    def until(self, phase: str, limit_s: float = 12.0) -> None:
        """Ticks of 50 ms until the phase."""
        end = self.now + limit_s
        while self.board.phase != phase:
            assert self.now < end, f"{self.board.phase}: {self.last().text}"
            self.wait(0.05)
            self.rig.run_jobs()

    def pose(
        self,
        images: Images,
        *,
        second: Images | None = None,
        dark: str = "",
        lights: Lights | tuple[Lights, Lights] | None = None,
        before: str = "ab",
        no_record: int = 0,
        **burst: Any,
    ) -> out.BoardCaptureEvent:
        """The two bursts of the next pose show ``images`` (the second one ``second``). ``lights``:
        of each burst, or of the two. ``before``: the cameras that see the watch flashes before the
        first burst. ``no_record``: this burst has no ``calframe`` record. Returns the event with
        the result."""
        self.until("picture")
        self.flash_times.append(self.now)
        self.watch_before(images, before)
        both = lights if isinstance(lights, tuple) else (lights, lights)
        for n, (shown, light) in enumerate(zip((images, second or images), both, strict=True), 1):
            self.burst(shown, dark=dark, lights=light, record=n != no_record, **burst)
            if self.board.phase != "picture":
                break
        return self.last()

    def watch_before(self, images: Images, cameras: str = "ab") -> None:
        """The stream frames before the first burst: each 13th one has a watch flash."""
        for i in range(52):
            for c in "ab":
                lit = i % 13 == 5 and c in cameras
                image = dim(images[c], WATCH) if lit else DARK
                self.rig.frame(c, self.now - 0.43 + i * STREAM_S, image=image)  # type: ignore[arg-type]

    def burst(
        self,
        images: Images,
        dark: str = "",
        lights: Lights | None = None,
        watch: dict[str, int] | None = None,
        lost: str = "",
        count: int = 4,
        period_us: int = 450,
        record: bool = True,
    ) -> None:
        """One calibration frame: its records and its stream frames, 8 ms apart. ``lights``: the
        number of the flashes in each stream frame of a camera (default: all in frame 4). ``watch``:
        the stream frame of each camera with the light of a watch flash. ``lost``: the cameras that
        lose the frames of the burst."""
        self.sequences += 1
        asked, self.asked = self.asked, self.sent().count(ONE)
        assert self.asked > asked
        first = self.now + 0.005
        us = round(first * 1e6)
        flash = {"count": count, "width_us": 40, "period_us": period_us}
        cal = self.sequences
        self.record(
            "cal", ev="start", cal=cal, frames=1, start_us=us, period_us=255_000, flash=flash
        )
        times = [us + 2200 + n * period_us for n in range(count)]
        for i in range(STREAM_FRAMES):
            if i == 2 and record:
                self.record("calframe", cal=cal, frame=0, of=1, camera_us=us, flash_us=times)
            for c in "ab":
                part = (lights or {}).get(c, {4: 4}).get(i, 0) / 4 if c not in dark else 0.0
                if part and c in lost:
                    continue
                if (watch or {}).get(c) == i:
                    part = WATCH
                image = images[c] if part == 1.0 else dim(images[c], part) if part else DARK
                self.push(c, first + i * STREAM_S, image)
        self.wait(first + 0.26 - self.now)
        self.end(1, cal=cal)
        self.wait(0.05)
        self.rig.run_jobs()


@pytest.fixture
def t(tmp_path: Path) -> BoardRig:
    return BoardRig(tmp_path)


# ====================================================================== the complete flow


def test_from_the_start_to_the_active_camera_calibration(
    t: BoardRig, pictures: list[Images]
) -> None:
    before = t.cal.camera_calibration
    arms = [c for c in t.sent() if is_arm_command(c)]
    end_ns = t.core.arm.arm_end_ns
    t.begin(optics="final", optics_note="filters installed, focus locked")
    assert t.last().phase == "start" and t.board.holds_gate
    assert t.core.tee_may_open() == HELD
    event = t.pose(pictures[0])
    assert event.phase == "move" and event.pose_good and event.pictures == event.pairs == 1
    assert event.pairs_wanted == 20 and event.missing
    assert all(p.ok and p.view.shape == (400, 640, 3) for p in event.cameras.values())
    for images in pictures[1:]:
        if t.board.phase != "move":
            break
        t.pose(images)
    event = t.last()
    assert event.phase == "done", event.text
    assert event.status in ("ok", "warning") and event.pairs >= 20
    # The session uses it, and the store keeps it.
    result = get_active_calibration_result(t.cal.calibration_root)
    assert result is not None and result.calibration_id == event.calibration_id
    assert t.cal.camera_calibration is not None and before is not None
    assert t.cal.camera_calibration.calibration_id == event.calibration_id
    assert result.optics.state == "final"
    assert result.stereo is not None and abs(result.stereo.baseline_m - 0.25) < 0.001
    assert all(lens.rms_px < 0.3 for lens in result.cameras.values())
    # Only the flash sequences: no arm, no extension, no ball gate, and the pace.
    n = t.sequences
    assert [c for c in t.sent() if is_arm_command(c)] == [*arms, *[ONE] * n]
    assert t.core.arm.arm_end_ns == end_ns
    times = t.flash_times
    assert all(b - a >= 7.95 for a, b in zip(times, times[1:], strict=False))
    assert all(sum(a <= x < a + 60.0 for x in times) <= 8 for a in times)
    t.synced()
    assert t.board.holds_gate and not t.cal.session_cal_active and "Push Stop (Esc)" in event.text
    # The folder can be calculated again.
    folder = Path(event.folder or "")
    assert folder.parent == t.cal.calibration_root / PICTURES_DIR
    info = read_capture_info(folder)
    assert info["rotation"] == {"a": 0, "b": 0} and len(info["pictures"]) == event.pictures
    assert set(info["devices"]) == {"a", "b"}
    assert info["burst"] == {
        "count": 4,
        "period_us": 450,
        "width_us": 40,
        "for_each_pose": 2,
    }
    assert t.cal_settings() == [*SET, *SET_BACK]


def test_poses_that_are_not_used(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    event = t.pose(empty())
    assert event.pose_good is False and "no camera found the board" in event.pose_text
    assert event.cameras["a"].text == "board not found" and event.cameras["a"].view is not None
    event = t.pose({"a": pictures[0]["a"], "b": empty()["b"]})
    assert event.pose_good and "only camera A" in event.pose_text
    assert (event.pictures, event.pairs) == (1, 0)
    # A camera without the light: no picture of the other camera alone.
    event = t.pose(pictures[2], dark="b")
    assert event.pose_good is False and "(camera B)" in event.pose_text
    assert "light of the flashes" in event.cameras["b"].text and event.pictures == 1
    assert t.pose(pictures[1]).pairs == 1
    event = t.pose(pictures[1])
    assert event.pose_good is False and "same pose" in event.pose_text
    assert (event.pictures, event.pairs, event.poses) == (2, 1, 5)


def test_the_same_pose_with_fewer_corners_in_one_camera(
    t: BoardRig, pictures: list[Images]
) -> None:
    """Finding 2 of the review: the board does not move, and a part of it is dark in camera A."""
    images = pictures[4]
    t.begin()
    first = t.pose(images)
    assert first.pairs == 1
    x = detect_board(images["a"], DEFAULT_BOARD).corners_px[:, 0]
    for part in (0.35, 0.5):
        dark = images["a"].copy()
        dark[:, int(np.quantile(x, part)) :] = 12
        event = t.pose({"a": dark, "b": images["b"]})
        assert event.cameras["a"].ok and event.cameras["a"].corners < first.cameras["a"].corners / 2
        assert "same pose" in event.pose_text and (event.pictures, event.pairs) == (1, 1)
    event = t.pose({"a": empty()["a"], "b": images["b"]})
    assert "same pose" in event.pose_text and event.pictures == 1


def test_cameras_that_are_mounted_upside_down(tmp_path: Path) -> None:
    """The two cameras are upside down (``turned_rig``). The camera layer turns their frames
    (rotation 180) before the core gets them. The result is for the turned frames."""
    t = BoardRig(tmp_path, rotation=180)
    raw = FastBoardRenderer(turned_rig(calibration_rig())).pictures(board_poses(14, seed=3), seed=1)
    t.begin(uncertainty=False)
    for _, images in raw:
        t.pose({c: turn_180(image) for c, image in images.items()})
    t.core.handle(cmd.EndBoardCapture(True))
    t.rig.run_jobs()
    event = t.last()
    assert event.phase == "done", event.text
    assert event.result is not None
    assert dict(event.result.rotation) == {"a": 180, "b": 180}
    assert event.result.stereo is not None
    assert event.result.stereo.baseline_m == pytest.approx(0.25, abs=0.002)
    assert t.cal.camera_calibration is not None
    assert t.cal.camera_calibration.calibration_id == event.calibration_id


# ====================================================================== the refusals and the pauses


def test_the_start_needs_an_arm_and_never_arms(tmp_path: Path) -> None:
    t = BoardRig(tmp_path)
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.disarm()
    sent = t.sent()
    t.begin()
    assert t.board.phase == "off" and "not armed" in t.last().text
    t.wait(5.0)
    assert t.sent() == sent and not t.board.holds_gate
    assert not (t.cal.calibration_root / PICTURES_DIR).exists()


def test_the_trigger_mode_is_refused(t: BoardRig) -> None:
    t.core.session_camera_modes = {"a": "stream", "b": "trigger"}
    sent = t.sent()
    t.begin()
    assert t.board.phase == "off" and NEEDS_STREAM in t.last().text and t.sent() == sent


def test_old_firmware_is_refused_with_the_name_of_this_procedure(tmp_path: Path) -> None:
    t = BoardRig(tmp_path, proto=5)
    t.begin()
    text = t.last().text
    assert t.board.phase == "off" and "firmware 0.8.0 or later" in text
    assert "camera calibration needs" in text and "session calibration" not in text


@pytest.mark.parametrize("pose_s", [7.9, 30.1])
def test_the_time_of_a_pose_has_limits(t: BoardRig, pose_s: float) -> None:
    t.begin(pose_s=pose_s)
    assert t.board.phase == "off" and "must be 8 s to 30 s" in t.last().text


def test_a_second_start_changes_nothing(t: BoardRig) -> None:
    """The display keeps its instruction. The warning is a message."""
    t.begin()
    before = t.last()
    t.begin()
    assert t.last().phase == "start" and t.last().text == before.text
    assert t.last().phase_end_ns == before.phase_end_ns
    assert "in progress already" in t.rig.messages("warning")[-1]


def test_the_calculation_starts_at_the_largest_number_of_pictures(
    t: BoardRig, pictures: list[Images]
) -> None:
    t.begin(uncertainty=False, max_pictures=2)
    assert t.pose(pictures[0]).phase == "move"
    event = t.pose(pictures[1])
    assert event.phase == "failed" and event.status == "refused" and event.pictures == 2


def paused(t: BoardRig, pictures: list[Images]) -> None:
    t.begin(uncertainty=False)
    t.pose(pictures[0])
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.disarm()
    t.wait(0.05)
    t.arm()
    assert t.board.phase == "paused"


def test_the_text_of_a_pause_agrees_with_a_late_result(
    t: BoardRig, pictures: list[Images], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #639: the result of the last pose comes after the pause. The text told the count of
    the pause (1), and the event had the new one (2)."""
    t.begin(uncertainty=False)
    t.pose(pictures[0])
    with monkeypatch.context() as slow:  # the app still examines the second pose
        slow.setattr(t.rig.calibration_jobs, "run", list)
        t.pose(pictures[1])
        t.core.handle(cmd.Stop())
        t.rig.run_jobs()
        t.disarm()
        t.wait(0.05)
        assert t.last().phase == "paused" and t.last().pictures == 1
    t.rig.run_jobs()
    event = t.last()
    assert event.phase == "paused" and event.pictures == 2
    told = re.findall(r"(\d+) good pictures", event.text)
    assert told in ([], ["2"]), event.text
    assert event.text.endswith(f" {PAUSE_KEEPS}") and PAUSED.endswith(f" {PAUSE_KEEPS}")


#: The complete text of a pause that had the reason for R (issue #639). It tells nothing about the
#: light, and nothing about the strobe that the controller did not confirm.
PAUSED = (
    "Camera calibration paused: the pictures stopped. The arm state in the top bar tells if the "
    "strobe is armed. Look at it before you go to the unit. The app keeps each good picture. "
    "Continue or end. If there are good pictures, you can also calculate."
)


@pytest.mark.parametrize("count", [0, 1])
@pytest.mark.parametrize("stop", ["confirmed", "no answer"])
def test_the_text_of_a_pause_with_stop_during_a_flash(
    t: BoardRig, pictures: list[Images], count: int, stop: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #639: the text told "the strobe was stopped (Stop)." before the controller confirmed
    it. The text is the same with and without good pictures."""
    t.begin(uncertainty=False)
    for images in pictures[:count]:
        t.pose(images)
    t.until("picture")
    if stop == "no answer":
        monkeypatch.setattr(t.rig.stop_jobs, "run", list)
    t.core.handle(cmd.Stop())
    t.wait(0.05)
    event = t.last()
    assert event.phase == "paused" and event.pictures == count and event.text == PAUSED
    assert PAUSED in t.rig.messages("warning")
    if stop == "no answer":
        assert t.core.arm.stop_pending


@pytest.mark.parametrize(
    "reason",
    [
        LIGHT_BLOCKED,
        LIGHT_BLOCKED[0].lower() + LIGHT_BLOCKED[1:],  # from a flash sequence that did not go
        STOPPED_TEXT,
    ],
)
def test_the_reasons_that_a_pause_does_not_tell(t: BoardRig, reason: str) -> None:
    t.begin()
    t.board._pause(reason)
    assert t.last().text == PAUSED


@pytest.mark.parametrize("reason", ["a reason.", "Camera B is not connected."])
def test_a_pause_keeps_its_other_reasons(t: BoardRig, reason: str) -> None:
    t.begin()
    t.board._pause(reason)
    assert t.last().text == PAUSED.replace(PAUSE_TEXT, reason)


#: The arm state before the calculation (issue #639).
STOP_STATES = ("armed", "idle", "fault", "link lost", "stop not confirmed")


def go_to(t: BoardRig, state: str, patch: pytest.MonkeyPatch) -> None:
    arm = t.core.arm
    if state == "idle":
        t.core.handle(cmd.Stop())
        t.rig.run_jobs()
        t.disarm()
    elif state == "fault":  # the arm state is "idle", and the emitters are possibly on
        t.record("fault", text="DISCONNECT THE USB-C POWER SUPPLY NOW.")
        t.record("state", state="idle", mode=None, reason="A fault.", fault=True)
    elif state == "link lost":
        t.core.handle(LinkDisconnected(t.rig.clock.now_ns(), "COM0", "the cable"))
    elif state == "stop not confirmed":
        patch.setattr(t.rig.stop_jobs, "run", list)
        t.core.handle(cmd.Stop())
    t.wait(0.05)
    assert arm.armed is (state in ("armed", "link lost", "stop not confirmed"))
    assert arm.fault_active is (state == "fault") and t.core.link_ready is (state != "link lost")
    assert arm.stop_pending is (state == "stop not confirmed")


@pytest.mark.parametrize("state", STOP_STATES)
@pytest.mark.parametrize("end", ["result", "refusal", "start again", "error"])
def test_the_texts_of_the_calculation_tell_stop_in_each_arm_state(
    t: BoardRig, pictures: list[Images], state: str, end: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A safety text does not depend on the arm state: that state can be wrong, and after a fault
    "not armed" does not tell that there is no light."""
    t.begin(uncertainty=False)
    t.pose(pictures[0])
    go_to(t, state, monkeypatch)

    def solve(**_: Any) -> FolderSolve:
        if end == "error":
            raise ValueError("a test")
        refusals = [SimpleNamespace(text="a reason")]
        result = SimpleNamespace(
            calibration_id="cal_1", status="ok", refusals=lambda: refusals, rejected=[]
        )
        folder = Path("x")
        return FolderSolve(result, folder, folder if end == "result" else None)

    capture = t.board._capture
    monkeypatch.setattr(capture, "solve", solve)
    monkeypatch.setattr(t.cal, "reload_camera_calibration", lambda _: None)
    if end == "start again":
        monkeypatch.setattr(capture, "start_again", True)
    t.core.handle(cmd.EndBoardCapture(True))
    event = t.last()
    assert event.phase == "calculating"
    assert event.text == "The app calculates the camera calibration. Push Stop (Esc)."
    t.rig.run_jobs()
    event = t.last()
    assert event.phase == ("done" if end == "result" else "failed"), event.text
    after = {
        "result": " Push Stop (Esc). Then do the session calibration.",
        "refusal": " Push Stop (Esc). Or continue with more pictures, or start again.",
        "start again": f" Push Stop (Esc). {START_AGAIN}",
        "error": "stopped: a test. Push Stop (Esc).",
    }
    assert event.text.endswith(after[end])


def test_continue_uses_the_new_sizes_of_the_board(t: BoardRig, pictures: list[Images]) -> None:
    """Finding 4 of the review: the user corrects the size of the squares after the refusal."""
    paused(t, pictures)
    other = dataclasses.replace(DEFAULT_BOARD, dictionary="DICT_5X5_50")
    t.begin(resume=True, board=other)
    assert t.board.phase == "paused" and OTHER_LAYOUT in t.last().text
    new = dataclasses.replace(DEFAULT_BOARD, square_m=0.0181, marker_m=0.0131)
    t.begin(resume=True, board=new)
    event = t.last()
    assert event.phase == "start" and event.pictures == 1
    assert "square 18.100 mm, marker 13.100 mm" in event.text
    assert read_capture_info(Path(event.folder or ""))["board"] == new.json()
    assert t.pose(pictures[1]).pictures == 2


def test_calculate_uses_the_new_sizes_of_the_board(t: BoardRig, pictures: list[Images]) -> None:
    paused(t, pictures)
    t.core.handle(cmd.EndBoardCapture(True, dataclasses.replace(DEFAULT_BOARD, cols=10)))
    assert t.board.phase == "paused" and OTHER_LAYOUT in t.last().text
    new = dataclasses.replace(DEFAULT_BOARD, square_m=0.0181)
    t.core.handle(cmd.EndBoardCapture(True, new))
    t.rig.run_jobs()
    event = t.last()
    assert event.phase == "failed" and event.result.board == new
    assert "square 18.100 mm" in t.rig.messages("info")[-1]


def test_continue_needs_the_same_cameras(t: BoardRig, pictures: list[Images]) -> None:
    paused(t, pictures)
    t.cal.frame_rotations = lambda: {"a": 180, "b": 0}  # type: ignore[method-assign]
    t.begin(resume=True)
    assert t.board.phase == "paused" and CAMERAS_CHANGED in t.last().text


def test_the_result_tells_the_pictures_without_a_movement_check(
    t: BoardRig, pictures: list[Images]
) -> None:
    """Camera B lost a frame of the second burst: only camera A tells that the board is still."""
    t.begin(uncertainty=False)
    event = t.pose(pictures[0])
    assert event.unchecked == 0 and all(p.movement_known for p in event.cameras.values())
    event = t.pose(pictures[1], lights=({}, {"b": {}}))
    assert (event.pictures, event.unchecked) == (2, 1)
    assert "movement not known" in event.cameras["b"].text
    info = read_capture_info(Path(event.folder or ""))["pictures"]
    assert info[0]["movement_px"]["a"] < 0.4
    assert info[1]["movement_px"] == {"a": 0.0, "b": None}
    t.core.handle(cmd.EndBoardCapture(True))
    t.rig.run_jobs()
    assert "1 of 2 pictures do not tell the movement" in t.last().text


def test_the_text_when_more_pictures_do_not_help(t: BoardRig, pictures: list[Images]) -> None:
    """Finding 7 of the review: the app took out all the pictures that it may take out."""
    t.begin(uncertainty=False)
    t.pose(pictures[0])
    capture = t.board._capture
    solve = capture.solve

    def bad(**fields: Any) -> Any:
        solved = solve(**fields)
        capture.start_again = True
        return solved

    capture.solve = bad
    t.core.handle(cmd.EndBoardCapture(True))
    t.rig.run_jobs()
    event = t.last()
    assert START_AGAIN in event.text and "ontinue with more" not in event.text
    assert event.missing == (START_AGAIN,)


def test_a_stop_pauses_and_the_user_continues(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    t.pose(pictures[0])
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.disarm()
    t.wait(0.05)
    event = t.last()
    assert event.phase == "paused" and event.can_continue and event.pictures == 1
    count = t.sent().count(ONE)
    t.wait(10.0)
    t.begin(resume=True)  # not armed
    assert t.board.phase == "paused" and "not armed" in t.last().text and t.last().can_continue
    t.arm()
    t.wait(1.0)
    assert t.board.phase == "paused" and t.sent().count(ONE) == count  # not by itself
    t.begin(resume=True)
    event = t.pose(pictures[1])
    assert event.pictures == 2 and event.folder and len(list(Path(event.folder).glob("*.png"))) == 4


def test_the_limit_of_the_firmware_is_a_wait(t: BoardRig, pictures: list[Images]) -> None:
    t.rig.link.replies[ONE] = reply("calframes", ok=False, text=BUDGET)
    t.begin()
    t.until("wait")
    assert t.last().poses == 0 and "by itself" in t.last().text
    t.rig.link.replies[ONE] = reply("calframes", text="Calibration frames: 1, ...")
    assert t.pose(pictures[0]).pose_good


def test_no_light_pauses_after_some_sequences(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    for _ in range(FAILURES_MAX - 1):
        event = t.pose(pictures[0], dark="ab")
        assert event.phase == "move" and event.pose_good is False
    event = t.pose(pictures[0], dark="ab")
    assert event.phase == "paused" and "no picture" in event.text


def test_a_refused_result_can_continue(t: BoardRig, pictures: list[Images]) -> None:
    active = t.cal.camera_result
    t.begin(uncertainty=False)
    for images in pictures[:2]:
        t.pose(images)
    t.core.handle(cmd.EndBoardCapture(True))
    assert t.last().phase == "calculating"
    t.rig.run_jobs()
    event = t.last()
    assert event.phase == "failed" and event.status == "refused" and event.can_continue
    assert "REFUSED" in event.text and t.cal.camera_result is active
    assert t.board.holds_gate and "Push Stop (Esc)" in event.text
    t.begin(resume=True)
    assert t.pose(pictures[2]).pictures == 3


def test_an_end_without_a_result(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    t.pose(pictures[0])
    t.core.handle(cmd.EndBoardCapture())
    assert t.last().phase == "off" and "The pictures are in" in t.last().text
    count = t.sent().count(ONE)
    t.wait(10.0)
    assert t.sent().count(ONE) == count and not t.board.holds_gate
    t.begin(resume=True)
    assert t.board.phase == "off" and "no pictures to continue" in t.last().text


def test_no_calculation_without_pictures(t: BoardRig) -> None:
    t.core.handle(cmd.EndBoardCapture(True))
    assert t.board.phase == "off" and "no good pictures" in t.last().text


def test_another_rotation_ends_the_pictures(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    t.pose(pictures[0])
    t.cal.frame_rotations = lambda: {"a": 180, "b": 0}  # type: ignore[method-assign]
    t.wait(0.05)
    assert t.last().phase == "paused" and not t.last().can_continue
    assert CAMERAS_CHANGED in t.last().text


# ====================================================================== the ball gate


def refused(t: BoardRig, pictures: list[Images]) -> None:
    """The cycle, then a calculation that refuses the pictures. The user is still at the unit."""
    t.begin(uncertainty=False)
    assert t.ball() == 0
    t.pose(pictures[0])
    assert t.ball() == 0 and t.board.phase == "move"
    t.core.handle(cmd.EndBoardCapture(True))
    assert t.board.phase == "calculating" and t.core.tee_may_open() == HELD
    assert t.ball() == 0 and t.board.phase == "failed"
    assert t.core.tee_may_open() == HELD


def test_the_rig_opens_the_gate_without_a_camera_calibration(t: BoardRig) -> None:
    """The control of the tests below: this ball opens the gate if nothing holds it."""
    assert t.ball() == 1


def test_the_gate_stays_closed_after_the_calculation_until_the_end(
    t: BoardRig, pictures: list[Images]
) -> None:
    refused(t, pictures)
    t.wait(5.0)
    assert t.ball() == 0
    t.core.handle(cmd.EndBoardCapture())
    assert t.board.phase == "off" and t.ball() == 1


def test_the_gate_stays_closed_after_the_calculation_until_a_new_arm(
    t: BoardRig, pictures: list[Images]
) -> None:
    refused(t, pictures)
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.disarm()
    t.wait(0.05)
    assert t.board.holds_gate
    t.arm()
    t.wait(0.05)
    assert t.board.phase == "failed" and not t.board.holds_gate
    t.begin(resume=True)  # the next cycle and its calculation hold it again
    assert t.board.holds_gate and t.pose(pictures[1]).pictures == 2
    t.core.handle(cmd.EndBoardCapture(True))
    t.rig.run_jobs()
    t.wait(0.05)
    assert t.board.phase == "failed" and t.board.holds_gate


def test_a_calculation_after_a_stop_holds_the_gate_until_the_arm(
    t: BoardRig, pictures: list[Images]
) -> None:
    """Stop, then "Calculate now" from the pause: the next arm is a new one."""
    t.begin(uncertainty=False)
    t.pose(pictures[0])
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.disarm()
    t.wait(0.05)
    assert t.board.phase == "paused" and t.board.holds_gate
    t.core.handle(cmd.EndBoardCapture(True))
    t.rig.run_jobs()
    t.wait(0.05)
    assert t.board.phase == "failed" and t.board.holds_gate
    t.arm()
    t.wait(0.05)
    assert not t.board.holds_gate


def test_a_pause_holds_the_gate(t: BoardRig, pictures: list[Images]) -> None:
    """A pause with the strobe armed: no picture from some flash sequences."""
    t.begin()
    for _ in range(FAILURES_MAX):
        t.pose(pictures[0], dark="ab")
    assert t.board.phase == "paused" and t.core.tee_may_open() == HELD
    assert t.ball() == 0


def test_the_window_that_closes_in_the_calculation_releases_the_gate(
    t: BoardRig, pictures: list[Images]
) -> None:
    t.begin(uncertainty=False)
    t.pose(pictures[0])
    t.core.handle(cmd.EndBoardCapture(True))
    t.core.handle(cmd.EndBoardCapture())
    assert t.board.phase == "calculating" and not t.board.holds_gate
    t.rig.run_jobs()
    assert t.last().phase == "failed" and not t.board.holds_gate


def test_a_session_calibration_after_the_result(t: BoardRig, pictures: list[Images]) -> None:
    """It starts without an end of the camera calibration, and its state holds the gate."""
    refused(t, pictures)
    settle(t)  # the values of the session are back
    t.run()
    assert t.sent()[-1] == CALFRAMES and t.cal.session_cal_active
    assert not t.board.holds_gate and "Session calibration" in t.core.tee_may_open()


# ====================================================================== the session calibration


def test_the_two_calibrations_do_not_run_at_the_same_time(
    t: BoardRig, pictures: list[Images]
) -> None:
    t.begin()
    t.run()
    assert "takes pictures of the board" in t.text() and t.sent().count(CALFRAMES) == 0
    assert t.pose(pictures[0]).pose_good and not t.cal.session_cal_active
    t.core.handle(cmd.EndBoardCapture())
    settle(t)  # the values of the session are back
    t.run()
    assert t.sent()[-1] == CALFRAMES
    t.begin()
    assert t.board.phase == "off" and "session calibration is in progress" in t.last().text


def test_an_open_gate_closes_and_the_watch_images_do_not_count(t: BoardRig) -> None:
    t.state(gate="open", watch=False)
    t.begin()
    t.rig.run_jobs()
    assert "ball absent" in t.sent()
    t.cal.session_cal_active = True
    image = np.zeros((800, 1280), dtype=np.uint8)
    for k in range(20):
        t.core.on_lit_watch_images((("a", k, image), ("b", k, image)))
    assert not t.cal._presence_in_flight and not any(t.cal._presence_watch.values())


# ====================================================================== the frames of a pose


@pytest.fixture
def capture(tmp_path: Path) -> FlashCapture:
    info = capture_info(DEFAULT_BOARD, {"a": 0, "b": 0}, Optics())
    return FlashCapture(DEFAULT_BOARD, PictureFolder(tmp_path / "pictures", info))


def dim(image: np.ndarray, part: float) -> np.ndarray:
    return (image * part).astype(np.uint8)


MS = 1_000_000


FLASHES = (0, 1_350_000)


def frame_of(image: np.ndarray, at_ms: float, sequence: int = 1, camera: str = "a") -> Frame:
    h, w = image.shape
    return Frame(camera, sequence, round(at_ms * MS), image, "png-gray8", w, h)  # type: ignore[arg-type]


def burst_of(images: Images, at: int = 0, lit: str = "ab", watch: Images | None = None) -> Burst:
    """A burst with one frame of each camera that arrives 25 ms after its first flash. ``watch``:
    the pictures of the watch flash before it (default: those of ``images``)."""
    seen = watch or {c: dim(im, WATCH) for c, im in images.items()}
    return Burst(
        {c: [frame_of(images[c], at / MS + 25, at, c)] for c in lit},
        (at, at + 1_350_000),
        watch={c: frame_of(im, at / MS - 90, 0, c) for c, im in seen.items()},
    )


def offer(capture: FlashCapture, images: Images, second: Images | None = None) -> PoseResult:
    return capture.offer([burst_of(images), burst_of(second or images, 300 * MS)])


def moved(images: Images, shift: int) -> Images:
    return {c: np.roll(image, shift, axis=1) for c, image in images.items()}


@pytest.mark.parametrize("light", [3.0, 6.0])
def test_a_picture_that_is_too_bright_is_refused(
    capture: FlashCapture, pictures: list[Images], light: float
) -> None:
    """The burst is at the limit of the pixels, thus it does not have 4.7 times the grey level of
    the watch flash. It is still the burst, and the text tells the true reason."""

    def lit(part: float) -> Images:
        return {c: np.clip(im * part, 0, 255).astype(np.uint8) for c, im in pictures[0].items()}

    result = capture.offer(
        [burst_of(lit(light), at, watch=lit(light * WATCH)) for at in (0, 300 * MS)]
    )
    assert not result.taken and "too bright (too near)" in result.cameras["a"].text


@pytest.mark.parametrize("encoding", ["png-gray8", "jpeg"])
def test_a_burst_in_two_frames_gives_their_sum(pictures: list[Images], encoding: str) -> None:
    full = pictures[0]["a"]
    parts = [(full * 0.25).astype(np.uint8), (full * 0.75).astype(np.uint8)]

    def frame(k: int, image: np.ndarray) -> Frame:
        payload: Any = image
        if encoding == "jpeg":
            payload = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 100])[1].tobytes()
        return Frame("a", 7 + k, (20 + 8 * k) * MS, payload, encoding, 1280, 800)  # type: ignore[arg-type]

    frames = [frame(1, parts[1]), frame(0, parts[0])]
    watch = {"a": frame_of(dim(full, WATCH), 0)}
    found = burst_picture(Burst({"a": frames}, FLASHES, watch=watch), "a")
    assert found is not None and found.t_ns == 28 * MS and found.image.dtype == np.uint8
    assert np.abs(found.image.astype(int) - full).max() <= (2 if encoding == "png-gray8" else 8)
    # A frame that is not beside the brightest one is not a part of the burst.
    alone = burst_picture(Burst({"a": [frames[0], frame(3, parts[0])]}, FLASHES, watch=watch), "a")
    assert alone is not None and np.abs(alone.image.astype(int) - parts[1]).max() <= 6
    white = np.full((800, 1280), 200, dtype=np.uint8)
    watch = {"a": frame_of(dim(white, 0.42), 0)}
    both = Burst({"a": [frame(0, white), frame(1, white)]}, FLASHES, watch=watch)
    clipped = burst_picture(both, "a")
    assert clipped is not None and clipped.image.min() >= 254


def test_the_arrival_time_does_not_find_the_burst(pictures: list[Images]) -> None:
    """A late frame is the burst. A frame from before the flashes is not. Without a frame of a watch
    flash the app does not know it."""
    full = pictures[0]["a"]
    watch = {"a": frame_of(dim(full, WATCH), 0)}
    for at_ms in (1, 53, 200):
        found = burst_picture(Burst({"a": [frame_of(full, at_ms)]}, FLASHES, watch=watch), "a")
        assert found is not None and np.array_equal(found.image, full)
    assert burst_picture(Burst({"a": [frame_of(full, -1)]}, FLASHES, watch=watch), "a") is None
    assert burst_picture(Burst({"a": [frame_of(full, 30)]}, None, watch=watch), "a") is None
    assert burst_picture(Burst({"a": [frame_of(full, 30)]}, FLASHES), "a") is None


def test_the_neighbours_of_a_frame(pictures: list[Images]) -> None:
    """The frames between two flashes were lost, thus the frame of a watch flash is the neighbour
    of the burst, or of another watch flash."""
    full = pictures[0]["a"]
    weak = dim(full, WATCH)

    def picture(*frames: Frame) -> np.ndarray | None:
        found = burst_picture(
            Burst({"a": list(frames)}, FLASHES, watch={"a": frame_of(weak, 0)}), "a"
        )
        return None if found is None else found.image

    alone = picture(frame_of(full, 40, 7), frame_of(weak, 95, 8))
    assert alone is not None and np.array_equal(alone, full)
    assert picture(frame_of(weak, 2, 7), frame_of(weak, 95, 8)) is None
    assert picture(frame_of(dim(full, 0.5), 40, 7), frame_of(weak, 95, 12)) is None
    assert picture(frame_of(full, 5, 3), frame_of(full, 60, 9)) is None  # which burst?
    # The reader tells a loss with ``lost_before``: the sequence has no gap.
    half, rest = frame_of(dim(full, 0.5), 40, 7), frame_of(dim(full, 0.5), 48, 8)
    assert picture(half, rest) is not None
    assert picture(half, replace(rest, lost_before=4)) is None


def test_the_light_of_the_room_gives_no_watch_flash(pictures: list[Images]) -> None:
    """Room light makes the rule more strict: a burst is refused, a watch flash is never used."""
    full = pictures[0]["a"].astype(float) * 0.4

    def used(flash: float, room: float, frames: int = 1) -> bool:
        image = (full * (flash + room * WATCH)).astype(np.uint8)
        watch = {"a": frame_of((full * WATCH * (1 + room)).astype(np.uint8), 0)}
        lit = [frame_of(image, 40 + k, k) for k in range(frames)]
        return burst_picture(Burst({"a": lit}, FLASHES, watch=watch), "a") is not None

    assert used(1.0, 0.0) and used(1.0, 0.5) and not used(1.0, 1.5)
    for room in (0.0, 0.5, 1.5, 5.0):
        assert not used(WATCH, room) and not used(WATCH, room, 2)


#: Pull request 549, the real cameras on a computer with a high load: for each pose, its two bursts
#: with camera A and camera B: (ms after the first flash, sequence number, mean level) of the lit
#: frames that the core gave (the brightest one, and the frames 25 ms or less from it).
MEASURED: list[list[dict[str, list[tuple[float, int, float]]]]] = [
    [
        {"a": [(62.2, 2228, 30.4)], "b": [(60.9, 2326, 32.5)]},
        {"a": [(61.0, 2250, 30.3)], "b": [(59.2, 2347, 32.4)]},
    ],
    [
        {"a": [(99.4, 2896, 6.1)], "b": [(52.2, 2966, 32.3)]},
        {"a": [], "b": [(91.0, 2992, 6.4)]},
    ],
    [
        {"a": [(-1.3, 3532, 6.5)], "b": [(0.5, 3616, 6.8)]},
        {"a": [], "b": [(51.5, 3641, 32.5)]},
    ],
    [
        {"a": [(52.5, 4161, 23.3)], "b": [(57.6, 4251, 32.4)]},
        {"a": [(57.6, 4183, 30.5)], "b": [(67.1, 4273, 32.6)]},
    ],
    [
        {"a": [(50.4, 4793, 30.4)], "b": [(45.6, 4905, 32.5)]},
        {"a": [(53.3, 4815, 30.5)], "b": [(51.8, 4927, 25.2), (62.8, 4928, 6.3)]},
    ],
    [
        {"a": [(98.9, 5833, 6.2)], "b": [(57.7, 5840, 32.9)]},
        {"a": [(47.2, 5854, 30.6)], "b": [(52.5, 5866, 32.8)]},
    ],
    [
        {"a": [(50.8, 6604, 23.0), (40.4, 6603, 6.7)], "b": [(95.6, 6612, 6.5)]},
        {"a": [(93.6, 6636, 6.2)], "b": [(37.1, 6633, 32.8)]},
    ],
    [
        {"a": [], "b": []},
        {"a": [(49.0, 7405, 30.7)], "b": [(48.8, 7395, 32.9)]},
    ],
]
#: The largest and the smallest level of a watch flash of each camera in the same run.
MEASURED_WATCH = {"a": (6.5, 6.1), "b": (6.8, 6.4)}


def of_level(level: float) -> np.ndarray:
    """A small picture with this mean level."""
    ramp = np.tile(np.linspace(0.0, 2.0, 240), (160, 1)) * level
    return np.floor(ramp + np.random.default_rng(1).random(ramp.shape)).astype(np.uint8)


@pytest.mark.parametrize("which", [0, 1])
def test_the_measured_frames_of_a_loaded_computer(capture: FlashCapture, which: int) -> None:
    """Each case with a frame of the burst gives a picture with all its light, and each case with
    only a watch flash or without a frame gives none."""
    watch = {c: frame_of(of_level(v[which]), 0, camera=c) for c, v in MEASURED_WATCH.items()}
    used, complete = 0, []
    for pose in MEASURED:
        bursts = []
        for case in pose:
            lit = {c: [frame_of(of_level(v), t, n, c) for t, n, v in f] for c, f in case.items()}
            bursts.append(Burst({c: f for c, f in lit.items() if f}, FLASHES, watch=watch))
            for c, frames in case.items():
                found = burst_picture(bursts[-1], c)
                burst = any(level > 20.0 for _, _, level in frames)
                assert (found is not None) is burst, (c, frames)
                if found is not None:
                    used += 1
                    light = sum(float(of_level(f[2])[::8, ::8].mean()) for f in frames)
                    assert found.light == pytest.approx(light, abs=0.01)
        result = capture.offer(bursts)
        complete.append(result.complete)
        assert "lost" not in " ".join(p.text for p in result.cameras.values())
    assert used == 21 and len(MEASURED) * 4 == 32
    assert complete == [True, False, False, True, True, True, False, True]


def test_the_two_pictures_are_from_the_same_burst(
    capture: FlashCapture, pictures: list[Images]
) -> None:
    """Camera B has no frame of the first burst: the two pictures are those of the second one."""
    bursts = [burst_of(pictures[0], lit="a"), burst_of(pictures[0], 300 * MS)]
    result = capture.offer(bursts)
    assert result.taken and result.cameras["a"].movement_known
    assert not result.cameras["b"].movement_known and capture.unchecked == 1
    (entry,) = read_capture_info(capture.folder.path)["pictures"]
    assert entry["t_ns"] == {"a": 325 * MS, "b": 325 * MS}


def test_no_pair_from_two_bursts(capture: FlashCapture, pictures: list[Images]) -> None:
    bursts = [burst_of(pictures[0], lit="a"), burst_of(pictures[0], 300 * MS, lit="b")]
    result = capture.offer(bursts)
    assert not result.taken and "(camera A and B)" in result.text
    assert capture.pictures == [] and list(capture.folder.path.glob("*.png")) == []


def test_a_burst_with_much_less_light_is_not_used(
    capture: FlashCapture, pictures: list[Images]
) -> None:
    """The picture of the watch flash is wrong (the board was not in it), thus the rule of the burst
    does not refuse this frame. It has only the light of one flash."""
    weak = {"a": pictures[0]["a"], "b": dim(pictures[0]["b"], 0.21)}
    seen = {"a": dim(pictures[0]["a"], WATCH), "b": dim(pictures[0]["b"], 0.05)}
    result = capture.offer([burst_of(weak, watch=seen), burst_of(pictures[0], 300 * MS)])
    assert result.taken
    (entry,) = read_capture_info(capture.folder.path)["pictures"]
    assert entry["t_ns"] == {"a": 325 * MS, "b": 325 * MS}


def test_the_movement_is_not_necessary(capture: FlashCapture, pictures: list[Images]) -> None:
    for k, second in enumerate((Burst(), burst_of(empty(), 300 * MS))):
        result = capture.offer([burst_of(pictures[k]), second])
        assert result.taken and not any(p.movement_known for p in result.cameras.values())
        assert "movement not known" in result.cameras["a"].text and capture.unchecked == k + 1


@pytest.mark.parametrize("best", [0, 1])
def test_the_burst_that_shows_the_board_in_more_cameras(
    capture: FlashCapture, pictures: list[Images], best: int
) -> None:
    """The two bursts have the two pictures, but one of them shows the board only in camera A."""
    half = {"a": pictures[0]["a"], "b": np.full_like(pictures[0]["b"], 60)}
    both = [half, half]
    both[best] = pictures[0]
    result = offer(capture, *both)
    assert result.taken and "the two cameras found" in result.text
    (entry,) = read_capture_info(capture.folder.path)["pictures"]
    assert entry["t_ns"] == dict.fromkeys("ab", (25 + 300 * best) * MS)


def test_a_bad_picture_does_not_refuse_the_calibration(
    capture: FlashCapture, pictures: list[Images], tmp_path: Path
) -> None:
    """The board bent or moved in one pose: the app takes this picture out and calculates again."""
    for k, images in enumerate(pictures[:14]):
        if k == 4:  # a part of the picture is moved, thus the corners are not on one plane
            image = images["a"].copy()
            row = round(float(np.median(detect_board(image, DEFAULT_BOARD).corners_px[:, 1])))
            image[row:] = np.roll(image[row:], 3, axis=1)
            images = {**images, "a": image}
        assert offer(capture, images).taken
    solved = capture.solve(jackknife=False, calibration_root=tmp_path / "store")
    assert solved.stored is not None, [r.text for r in solved.result.refusals()]
    assert capture.dropped == ["pair_0005"] and len(capture.pictures) == 13
    folder = capture.folder.path
    assert (folder / "not-used" / "pair_0005_a.png").is_file()
    assert list(folder.glob("pair_0005*")) == [] and len(list(folder.glob("camera_*.json"))) == 1
    info = read_capture_info(folder)
    assert [e["name"] for e in info["not_used"]] == ["pair_0005"] and len(info["pictures"]) == 13
    # The next picture does not get the name of an earlier one.
    offer(capture, pictures[15])
    assert capture.pictures[-1].name == "pair_0015"


def test_the_app_takes_only_some_bad_pictures_out(
    capture: FlashCapture, pictures: list[Images], tmp_path: Path
) -> None:
    """One bad picture more than ``DROP_MAX``: the result stays refused and tells to start again."""
    bad = (2, 6, 10, 14)
    assert len(bad) == DROP_MAX + 1
    for k, images in enumerate(pictures[:20]):
        if k in bad:
            image = images["a"].copy()
            row = round(float(np.median(detect_board(image, DEFAULT_BOARD).corners_px[:, 1])))
            image[row:] = np.roll(image[row:], 3, axis=1)
            images = {**images, "a": image}
        assert offer(capture, images).taken
    solved = capture.solve(jackknife=False, calibration_root=tmp_path / "store")
    assert solved.stored is None and "outlier" in {r.code for r in solved.result.refusals()}
    assert len(capture.dropped) == DROP_MAX and capture.start_again
    assert len(capture.pictures) == 20 - DROP_MAX
    # The state of the coverage is that of the pictures that stay.
    assert capture.guidance.pairs == 20 - DROP_MAX
    assert {s.views for s in capture.guidance.cameras.values()} == {20 - DROP_MAX}


def test_new_sizes_of_the_board_change_the_result(
    capture: FlashCapture, pictures: list[Images], tmp_path: Path
) -> None:
    for images in pictures[:14]:
        offer(capture, images)
    with pytest.raises(ValueError, match="not the board of the first pictures"):
        capture.use_board(dataclasses.replace(DEFAULT_BOARD, rows=8))
    assert capture.use_board(DEFAULT_BOARD) is False
    assert capture.use_board(DEFAULT_BOARD.scaled(1.01)) is True
    solved = capture.solve(jackknife=False, calibration_root=tmp_path / "store")
    assert solved.result.stereo.baseline_m == pytest.approx(0.2525, abs=0.0005)


@pytest.mark.parametrize("shift", [0, 2, 9])
def test_the_text_tells_the_movement_between_the_bursts(
    capture: FlashCapture, pictures: list[Images], shift: int
) -> None:
    """The pair is from one burst: a movement does not refuse it."""
    rng = np.random.default_rng(5)
    second = {
        c: np.clip(im + rng.normal(0.0, 2.0, im.shape), 0, 255).astype(np.uint8)
        for c, im in moved(pictures[0], shift).items()
    }
    result = offer(capture, pictures[0], second)
    assert result.taken and capture.unchecked == 0
    assert f"moved {shift}.0 px between the two bursts" in result.cameras["a"].text
    (entry,) = read_capture_info(capture.folder.path)["pictures"]
    assert entry["movement_px"]["a"] == pytest.approx(shift, abs=0.05)
    assert entry["t_ns"] == {"a": 25 * MS, "b": 25 * MS}


# ====================================================================== the bursts in the core


def test_a_burst_in_one_frame_and_in_two(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    event = t.pose(pictures[0], lights=SPLIT)
    assert event.pose_good and event.pairs == 1 and event.unchecked == 0
    image = cv2.imread(str(Path(event.folder or "") / "pair_0001_b.png"), cv2.IMREAD_GRAYSCALE)
    assert np.abs(image.astype(int) - pictures[0]["b"]).max() <= 2
    assert t.sent().count(ONE) == 2


def test_the_frame_of_a_watch_flash_is_never_a_picture(t: BoardRig, pictures: list[Images]) -> None:
    """The next watch flash comes 52.6 ms after the camera trigger or later. Its frame is in the
    time window of the burst, and it is the brightest one if the frame of the burst is lost."""
    t.begin()
    assert t.pose(pictures[0], watch={"a": 10, "b": 11}).pairs == 1  # the burst is brighter
    folder = Path(t.last().folder or "")
    image = cv2.imread(str(folder / "pair_0001_a.png"), cv2.IMREAD_GRAYSCALE)
    assert np.array_equal(image, pictures[0]["a"])
    event = t.pose(pictures[1], watch={"a": 10, "b": 11}, lost="b")
    assert event.pose_good is False and "(camera B)" in event.pose_text
    assert event.cameras["b"].text == NO_BURST and event.pictures == 1
    event = t.pose(pictures[1], watch={"a": 10, "b": 11}, lost="ab")
    assert event.pose_good is False and "(camera A and B)" in event.pose_text


def test_the_reader_tells_the_lost_frame_of_a_burst(
    t: BoardRig, pictures: list[Images], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #679: the text of the camera tells it, and so does the help of a pause."""
    push, last = t.rig.frames.push, {"a": 0, "b": 0}

    def with_loss(frame: Frame) -> list[Frame]:
        before, last[frame.camera] = last[frame.camera], frame.t_ns
        gap = round((frame.t_ns - before) / 1e9 / STREAM_S) - 1 if before else 0
        return push(replace(frame, lost_before=gap if gap == 1 else 0))

    monkeypatch.setattr(t.rig.frames, "push", with_loss)
    t.begin()
    event = t.pose(pictures[0], watch={"a": 10, "b": 11}, lost="b")
    assert event.pose_good is False and event.cameras["b"].text == LOST_FRAME
    assert event.cameras["a"].ok  # no lost frame
    for _ in range(FAILURES_MAX - 1):
        event = t.pose(pictures[0], watch={"a": 10, "b": 11}, lost="b")
    assert f"camera B: {LOST_FRAME}. {LOST_FRAME_HELP} {PAUSE_KEEPS}" in event.text


def test_the_board_moves_between_the_bursts(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    event = t.pose(pictures[0], second=moved(pictures[0], 3))
    assert event.pose_good and event.pairs == 1 and event.unchecked == 0
    assert "moved 3.0 px between the two bursts" in event.cameras["a"].text


def test_a_very_late_frame_is_used(t: BoardRig, pictures: list[Images]) -> None:
    """The frame of the burst comes 165 ms after its flashes, and a watch flash comes before it."""
    late: Lights = {"a": {21: 4}, "b": {20: 1, 21: 3}}
    t.begin()
    event = t.pose(pictures[0], lights=late, watch={"a": 1, "b": 2})
    assert event.pairs == 1 and event.unchecked == 0
    image = cv2.imread(str(Path(event.folder or "") / "pair_0001_b.png"), cv2.IMREAD_GRAYSCALE)
    assert np.abs(image.astype(int) - pictures[0]["b"]).max() <= 2


def test_no_watch_flash_before_the_burst(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    event = t.pose(pictures[0], before="a")
    assert event.pose_good is False and event.cameras["b"].text == NO_WATCH


def test_frames_without_the_burst_also_pause(t: BoardRig, pictures: list[Images]) -> None:
    """The frames of the watch flashes are there, but no burst has its two pictures. A pose with
    the pictures of a burst starts the count again, also when it does not show the board."""
    t.begin()
    for _ in range(FAILURES_MAX - 1):
        assert t.pose(pictures[0], watch={"a": 10, "b": 11}, lost="b").phase == "move"
    assert t.pose(empty()).phase == "move"
    for _ in range(FAILURES_MAX - 1):
        assert t.pose(pictures[0], watch={"a": 10, "b": 11}, lost="b").phase == "move"
    event = t.pose(pictures[0], watch={"a": 10, "b": 11}, lost="b")
    assert event.phase == "paused" and f"no picture from {FAILURES_MAX} poses" in event.text
    assert f"camera B: {NO_BURST}. {NO_BURST_HELP} {PAUSE_KEEPS}" in event.text
    assert "camera A" not in event.text


def test_a_burst_does_not_get_the_times_of_the_one_before_it(
    t: BoardRig, pictures: list[Images]
) -> None:
    """The ``calframe`` record of the second burst is lost."""
    t.begin()
    t.until("picture")
    given: list[Any] = []
    offered = t.board._capture.offer
    t.board._capture.offer = lambda bursts: given.extend(bursts) or offered(bursts)
    event = t.pose(pictures[0], no_record=2)
    assert event.pairs == 1 and event.unchecked == 1
    assert given[0].flash_ns is not None and given[1].flash_ns is None


@pytest.mark.parametrize(("count", "period_us"), [(8, 1500), (4, 1500), (8, 450)])
def test_other_flashes_than_the_burst_pause(
    t: BoardRig, pictures: list[Images], count: int, period_us: int
) -> None:
    t.begin()
    event = t.pose(pictures[0], count=count, period_us=period_us)
    assert event.phase == "paused" and "did not use the settings of the burst" in event.text


def test_the_limit_in_the_second_burst_repeats_the_pose(
    t: BoardRig, pictures: list[Images]
) -> None:
    t.begin()
    t.until("picture")
    t.rig.link.replies[ONE] = reply("calframes", ok=False, text=BUDGET)
    t.burst(pictures[0])
    t.until("wait")
    assert t.last().poses == 0
    t.rig.link.replies[ONE] = reply("calframes", text="Calibration frames: 1, ...")
    assert t.pose(pictures[0]).poses == 1 and t.last().pictures == 1


# ====================================================================== the settings of the burst


def settle(t: BoardRig, seconds: float = 0.1) -> None:
    t.wait(seconds)
    t.rig.run_jobs()


def no_answer(t: BoardRig, seconds: float = 0.05) -> None:
    """Ticks without the jobs: a command on its way has no answer yet."""
    for _ in range(round(seconds / 0.05)):
        t.now += 0.05
        t.rig.at(t.now)


def values(t: BoardRig) -> tuple[int, int]:
    s = t.rig.link.settings
    known = t.core.controller_settings
    assert known is not None and known["cal_flash_count"] == s["cal_flash_count"]
    return s["cal_flash_count"], s["cal_flash_period_us"]


@pytest.mark.parametrize("end", ["stop", "end", "calculate"])
def test_the_settings_of_before_come_back(tmp_path: Path, pictures: list[Images], end: str) -> None:
    t = BoardRig(tmp_path)
    t.core.handle(cmd.ChangeSetting("cal_flash_count", 6))  # the value of the user
    t.rig.run_jobs()
    t.begin(uncertainty=False)
    t.pose(pictures[0])
    assert values(t) == (4, 450)
    if end == "stop":
        t.core.handle(cmd.Stop())
        t.rig.run_jobs()
        t.disarm()
    else:
        t.core.handle(cmd.EndBoardCapture(end == "calculate"))
    settle(t)
    assert values(t) == (6, 1500)
    count = len(t.cal_settings())
    settle(t, 10.0)
    assert len(t.cal_settings()) == count
    if end == "stop":
        t.arm()
        t.begin(resume=True)
        assert t.pose(pictures[1]).pictures == 2 and values(t) == (4, 450)


def test_a_fault_sets_the_values_of_before(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    t.pose(pictures[0])
    t.record("state", state="idle", mode=None, reason="A fault.", fault=True)
    settle(t)
    assert t.board.phase == "paused" and values(t) == (8, 1500)


def test_a_lost_link_sets_the_values_of_before_later(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    t.pose(pictures[0])
    t.core.handle(LinkDisconnected(t.rig.clock.now_ns(), "COM0", "the cable"))
    settle(t, 3.0)
    assert t.board.phase == "paused" and values(t) == (4, 450)
    t.rig.ready(proto=6)
    settle(t)
    assert values(t) == (8, 1500)


def test_a_set_that_fails_is_tried_again(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    t.pose(pictures[0])
    t.rig.link.replies[SET_BACK[1]] = RequestTimeout("no answer")
    t.core.handle(cmd.EndBoardCapture())
    settle(t, 1.0)
    assert values(t) == (8, 450)
    assert any("possibly keeps the calibration flashes" in m for m in t.rig.messages("warning"))
    del t.rig.link.replies[SET_BACK[1]]
    settle(t, 5.0)
    assert values(t) == (8, 1500)


def test_no_flash_without_the_settings(t: BoardRig) -> None:
    t.rig.link.replies[SET[1]] = reply("set", ok=False, text="Refused: no.")
    t.begin()
    settle(t, 3.0)
    assert t.board.phase == "paused" and "Refused: no." in t.rig.messages("warning")[-1]
    assert ONE not in t.sent() and values(t) == (8, 1500)


def test_the_session_end_sets_the_values_of_before(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    t.pose(pictures[0])
    t.core.handle(cmd.EndSession())
    s = t.rig.link.settings
    assert (s["cal_flash_count"], s["cal_flash_period_us"]) == (8, 1500)
    assert t.sent()[-1] == "stop"


def test_a_cycle_that_ends_before_its_settings_sends_none(t: BoardRig) -> None:
    t.begin()
    no_answer(t)  # the job is on its way
    t.core.handle(cmd.EndBoardCapture())
    settle(t)
    assert t.cal_settings() == [] and values(t) == (8, 1500)


def test_a_cycle_that_starts_again_before_the_values_come_back(
    t: BoardRig, pictures: list[Images]
) -> None:
    paused(t, pictures)
    settle(t)
    t.begin(resume=True)
    settle(t)
    t.core.handle(cmd.EndBoardCapture())
    no_answer(t)  # the job that sets the values of the session is on its way
    count = len(t.cal_settings())
    t.begin()
    settle(t)
    assert len(t.cal_settings()) == count and values(t) == (4, 450)
    assert t.pose(pictures[0]).pose_good


@pytest.mark.parametrize("cycle", [True, False])
def test_no_setting_of_a_job_after_the_session_end(
    t: BoardRig, pictures: list[Images], cycle: bool
) -> None:
    """``restore_at_end`` sends the last values: a job on its way must not send others after it."""
    t.begin()
    if not cycle:
        t.pose(pictures[0])
        t.core.handle(cmd.EndBoardCapture())
    no_answer(t)
    count = len(t.cal_settings())
    t.core._ending = True
    t.rig.run_jobs()
    assert len(t.cal_settings()) == count


def test_the_cycle_waits_for_the_settings(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    no_answer(t, 6.0)
    assert t.board.phase == "still" and ONE not in t.sent()
    t.rig.run_jobs()
    assert t.pose(pictures[0]).pose_good


def test_the_values_of_a_session_without_an_earlier_get(
    t: BoardRig, pictures: list[Images]
) -> None:
    """The first ``get`` had no answer: the values are those from before the burst."""
    t.core.session_settings = None
    t.begin()
    t.pose(pictures[0])
    t.core.handle(cmd.EndBoardCapture())
    settle(t)
    assert t.core.session_settings is not None and values(t) == (8, 1500)


def test_no_session_calibration_with_the_flashes_of_the_burst(
    t: BoardRig, pictures: list[Images]
) -> None:
    """The controller did not confirm the values of the session: 4 flashes are not sufficient."""
    t.begin()
    t.pose(pictures[0])
    t.rig.link.replies[SET_BACK[0]] = RequestTimeout("no answer")
    t.core.handle(cmd.EndBoardCapture())
    for _ in range(2):  # before the job of the settings, and after it failed
        t.run()
        assert "does not have the calibration flashes of the session again" in t.text()
        assert CALFRAMES not in t.sent() and not t.cal.session_cal_active
        settle(t, 1.0)
    assert values(t) == (4, 450)
    del t.rig.link.replies[SET_BACK[0]]
    settle(t, 5.0)
    assert values(t) == (8, 1500)
    t.run()
    assert t.sent()[-1] == CALFRAMES


# ====================================================================== the focus step


@pytest.fixture
def blurs(pictures: list[Images]) -> Callable[[float, float], tuple[Any, ...]]:
    def images(sigma: float, light: float = 0.3) -> tuple[Any, ...]:
        out = []
        for camera in "ab":
            image = pictures[0][camera]
            if sigma:
                image = cv2.GaussianBlur(image, (0, 0), sigma)
            out.append((camera, 0, dim(image, light)))
        return tuple(out)

    return images


def test_the_focus_step(t: BoardRig, blurs: Callable[..., tuple[Any, ...]]) -> None:
    sent = t.sent()
    t.core.handle(cmd.SetFocusStep(True))
    assert t.board.holds_gate and t.core.tee_may_open() == HELD

    def readings(sigma: float, light: float = 0.3, n: int = 3) -> dict[str, Any]:
        for _ in range(n):
            t.core.on_lit_watch_images(blurs(sigma, light))
            t.rig.run_jobs()
        return dict(t.rig.of(out.FocusEvent)[-1].cameras)

    first = readings(2.0)
    assert all(r.source == "board" for r in first.values())
    better = readings(1.0)
    sharp = readings(0.0)
    for c in "ab":
        assert first[c].value < better[c].value < sharp[c].value
        assert better[c].trend == sharp[c].trend == "better"
        assert sharp[c].part_of_best == pytest.approx(1.0, abs=0.02)
    worse = readings(1.5)
    assert all(r.trend == "worse" and r.part_of_best < 0.9 for r in worse.values())
    # The light does not change the value of the board.
    again = readings(0.0, 0.6)
    assert again["a"].value == pytest.approx(sharp["a"].value, rel=0.05)
    # No board: the centre of the picture.
    grey = np.random.default_rng(1).integers(0, 40, (800, 1280), dtype=np.uint8)
    t.core.on_lit_watch_images((("a", 0, grey),))
    t.rig.run_jobs()
    assert t.rig.of(out.FocusEvent)[-1].cameras["a"].source == "centre"

    t.wait(2.5)
    assert t.rig.of(out.FocusEvent)[-1].text == (
        "No light from the watch flashes. Start the focus step again: this arms the strobe for "
        "the light."
    )
    t.core.handle(cmd.SetFocusStep(False))
    assert not t.rig.of(out.FocusEvent)[-1].active and not t.board.holds_gate
    assert t.sent() == sent  # the step sends nothing


def test_the_board_and_the_centre_are_not_compared(blurs: Callable[..., tuple[Any, ...]]) -> None:
    """Finding 11 of the review: in weak light the app finds the board in some pictures only. The
    lens is not touched, thus no word may tell a change."""
    meter = FocusMeter(DEFAULT_BOARD)
    seen = []
    for k in range(24):
        ((_, _, image), _) = blurs(1.0, 0.5 if k % 3 else 0.05)
        reading = meter.add(image)
        seen.append(reading.source)
        assert reading.trend == "same"
        assert reading.part_of_best > 0.9  # the best value of the same source
    assert set(seen) == {"board", "centre"}
    # A turn of the lens between two pictures of the board is still a change.
    meter.add(blurs(1.0, 0.05)[0][2])
    readings = [meter.add(blurs(0.0, 0.5)[0][2]) for _ in range(3)]
    assert readings[-1].source == "board" and readings[-1].trend == "better"


def test_the_pictures_end_the_focus_step(t: BoardRig) -> None:
    t.core.handle(cmd.SetFocusStep(True))
    t.begin()
    assert not t.board.focus and t.board.phase == "start" and t.board.holds_gate
    t.core.handle(cmd.SetFocusStep(True))
    assert not t.board.focus


def test_the_session_end_ends_all(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    t.pose(pictures[0])
    t.core.handle(cmd.EndSession())
    assert t.board.phase == "off" and not t.board.holds_gate
    assert t.rig.clock.now_ns() >= S and json.dumps(t.sent()[-1])
