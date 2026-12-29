"""The camera calibration with the calibration flashes (issue #528) without threads: the rig of
``test_calibration_calframes.py`` (records and stream frames with the times of the controller), with
synthetic pictures of the calibration board."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from core_rig import S, reply
from test_calibration_calframes import CALFRAMES, STREAM_FRAMES, STREAM_S, CalRig
from test_core_safety import is_arm_command

from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.capture import PictureFolder, capture_info, read_capture_info
from flopshot.calibration.detect import detect_board
from flopshot.calibration.flash_pictures import (
    DROP_MAX,
    MOVED,
    NOT_CHECKED,
    OTHER_LAYOUT,
    START_AGAIN,
    Burst,
    FlashCapture,
    PoseResult,
    burst_picture,
)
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
    NEEDS_STREAM,
    PICTURES_DIR,
)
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
        **burst: Any,
    ) -> out.BoardCaptureEvent:
        """The two bursts of the next pose show ``images`` (the second one ``second``). ``lights``:
        of each burst, or of the two. Returns the event with the result."""
        self.until("picture")
        self.flash_times.append(self.now)
        both = lights if isinstance(lights, tuple) else (lights, lights)
        for shown, light in zip((images, second or images), both, strict=True):
            self.burst(shown, dark=dark, lights=light, **burst)
            if self.board.phase != "picture":
                break
        return self.last()

    def burst(
        self,
        images: Images,
        dark: str = "",
        lights: Lights | None = None,
        watch: dict[str, int] | None = None,
        lost: str = "",
        count: int = 4,
        period_us: int = 450,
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
            if i == 2:
                self.record("calframe", cal=cal, frame=0, of=1, camera_us=us, flash_us=times)
            for c in "ab":
                part = (lights or {}).get(c, {4: 4}).get(i, 0) / 4 if c not in dark else 0.0
                if part and c in lost:
                    continue
                if (watch or {}).get(c) == i:
                    part = 0.21
                image = images[c] if part == 1.0 else (images[c] * part).astype(np.uint8)
                self.push(c, first + i * STREAM_S, image)
        self.wait(first + 0.17 - self.now)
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
    assert info["flash"] == {
        "count": 4,
        "period_us": 450,
        "width_us": 40,
        "bursts_for_each_pose": 2,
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
    assert "1 of 2 pictures had no check of the movement" in t.last().text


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


def burst_of(images: Images, at: int = 0, lit: str = "ab") -> Burst:
    """A burst with one frame of each camera that arrives 25 ms after its first flash."""
    frames = {
        c: [Frame(c, at, at + 25 * MS, images[c], "png-gray8", 1280, 800)]  # type: ignore[arg-type]
        for c in lit
    }
    return Burst(frames, (at, at + 1_350_000))


def offer(capture: FlashCapture, images: Images, second: Images | None = None) -> PoseResult:
    return capture.offer([burst_of(images), burst_of(second or images, 300 * MS)])


def moved(images: Images, shift: int) -> Images:
    return {c: np.roll(image, shift, axis=1) for c, image in images.items()}


def test_a_picture_that_is_too_bright_is_refused(
    capture: FlashCapture, pictures: list[Images]
) -> None:
    bright = {c: np.clip(im * 3.0, 0, 255).astype(np.uint8) for c, im in pictures[0].items()}
    result = offer(capture, bright)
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
    found = burst_picture(Burst({"a": frames}, (0, 1_350_000)), "a")
    assert found is not None and found.t_ns == 28 * MS and found.image.dtype == np.uint8
    assert np.abs(found.image.astype(int) - full).max() <= (2 if encoding == "png-gray8" else 8)
    # A frame that is not beside the brightest one is not a part of the burst.
    alone = burst_picture(Burst({"a": [frames[0], frame(3, parts[0])]}, (0, 1_350_000)), "a")
    assert alone is not None and np.abs(alone.image.astype(int) - parts[1]).max() <= 6
    white = np.full((800, 1280), 200, dtype=np.uint8)
    both = Burst({"a": [frame(0, white), frame(1, white)]}, (0, 1_350_000))
    clipped = burst_picture(both, "a")
    assert clipped is not None and clipped.image.min() >= 254


@pytest.mark.parametrize("at_ms", [-1, 53])
def test_a_frame_at_another_time_is_not_of_the_burst(pictures: list[Images], at_ms: int) -> None:
    frame = Frame("a", 1, at_ms * MS, pictures[0]["a"], "png-gray8", 1280, 800)
    assert burst_picture(Burst({"a": [frame]}, (0, 1_350_000)), "a") is None
    assert burst_picture(Burst({"a": [frame]}, None), "a") is None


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
    """The time does not refuse this frame, but it has only the light of one flash."""
    weak = {"a": pictures[0]["a"], "b": dim(pictures[0]["b"], 0.21)}
    result = offer(capture, weak, pictures[0])
    assert result.taken
    (entry,) = read_capture_info(capture.folder.path)["pictures"]
    assert entry["t_ns"] == {"a": 325 * MS, "b": 325 * MS}


def test_the_movement_must_be_known(capture: FlashCapture, pictures: list[Images]) -> None:
    for second in (Burst(), burst_of(empty(), 300 * MS)):
        result = capture.offer([burst_of(pictures[0]), second])
        assert not result.taken and NOT_CHECKED in result.text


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


@pytest.mark.parametrize(("shift", "taken"), [(0, True), (2, False)])
def test_a_board_that_moves_between_the_two_bursts(
    capture: FlashCapture, pictures: list[Images], shift: int, taken: bool
) -> None:
    rng = np.random.default_rng(5)
    second = {
        c: np.clip(im + rng.normal(0.0, 2.0, im.shape), 0, 255).astype(np.uint8)
        for c, im in moved(pictures[0], shift).items()
    }
    result = offer(capture, pictures[0], second)
    assert result.taken is taken
    assert (MOVED in result.text) is not taken
    if not taken:
        assert "moved 2.0 px" in result.cameras["a"].text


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
    assert "was lost" in event.cameras["b"].text and event.pictures == 1
    event = t.pose(pictures[1], watch={"a": 10, "b": 11}, lost="ab")
    assert event.pose_good is False and "(camera A and B)" in event.pose_text


def test_the_board_moves_between_the_bursts(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    event = t.pose(pictures[0], second=moved(pictures[0], 3))
    assert event.pose_good is False and MOVED in event.pose_text and event.pictures == 0


def test_other_flashes_than_the_burst_pause(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    event = t.pose(pictures[0], count=8, period_us=1500)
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
    assert "No light from the watch flashes" in t.rig.of(out.FocusEvent)[-1].text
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
