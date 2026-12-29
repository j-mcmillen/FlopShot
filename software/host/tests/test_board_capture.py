"""The camera calibration with the calibration flashes (issue #528) without threads: the rig of
``test_calibration_calframes.py`` (records and stream frames with the times of the controller), with
synthetic pictures of the calibration board."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from core_rig import S, reply
from test_calibration_calframes import CALFRAMES, CalRig
from test_core_safety import is_arm_command

from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.capture import PictureFolder, capture_info, read_capture_info
from flopshot.calibration.detect import detect_board
from flopshot.calibration.flash_pictures import MOVED, FlashCapture
from flopshot.calibration.result import Optics
from flopshot.calibration.store import get_active_calibration_result
from flopshot.cameras.interface import Frame
from flopshot.cameras.service import CameraEvent
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.board_capture import CAMERAS_CHANGED, FAILURES_MAX, PICTURES_DIR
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


@pytest.fixture(scope="module")
def pictures() -> list[Images]:
    """``POSES`` poses of the board, as the two cameras see them with 5 flashes."""
    poses = board_poses(POSES, seed=3)
    return [images for _, images in FastBoardRenderer(calibration_rig()).pictures(poses, seed=1)]


def empty() -> Images:
    return {c: np.full((800, 1280), 40, dtype=np.uint8) for c in "ab"}


class BoardRig(CalRig):
    """``CalRig`` with the commands of the camera calibration."""

    def __init__(self, tmp_path: Path, rotation: int = 0) -> None:
        super().__init__(tmp_path)
        self.rig.link.replies[ONE] = reply("calframes", text="Calibration frames: 1, ...")
        plain = self.rig.frames.settings  # the real camera layer always reports the rotation
        self.rig.frames.settings = lambda c: {**(plain(c) or {}), "rotation": rotation}  # type: ignore[method-assign]
        for c in "ab":
            device = {"name": f"camera {c}", "path": f"usb-{c}", "serial": f"serial-{c}"}
            detail = {"device": device, "settings": {"rotation": rotation, "mode": "stream"}}
            self.core.handle(CameraEvent(c, "connected", 5, f"Camera {c}.", detail))  # type: ignore[arg-type]
        self.sequences = 0
        self.flash_times: list[float] = []

    @property
    def board(self) -> Any:
        return self.core.board

    def begin(self, **fields: Any) -> None:
        self.core.handle(cmd.StartBoardCapture(**{"start_delay_s": 1.0, "pose_s": 4.0, **fields}))

    def disarm(self) -> None:
        """The controller confirms the stop."""
        self.record("state", state="idle", mode=None, reason="stop command", fault=False)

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

    def pose(self, images: Images, **frame: Any) -> out.BoardCaptureEvent:
        """The next flash sequence shows ``images``. Returns the event with the result."""
        self.until("picture")
        self.sequences += 1
        assert self.sent()[-1] == ONE
        self.flash_times.append(self.now)
        self.image = lambda camera, _: images[camera]
        trigger = self.now + 0.005
        self.record(
            "cal",
            ev="start",
            cal=self.sequences,
            frames=1,
            start_us=round(trigger * 1e6),
            period_us=255_000,
            flash={"count": 8, "width_us": 40, "period_us": 1500},
        )
        self.frame(0, trigger, cal=self.sequences, **frame)
        self.end(1, cal=self.sequences)
        self.wait(0.05)
        self.rig.run_jobs()
        return self.last()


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
    assert all(b - a >= 3.95 for a, b in zip(times, times[1:], strict=False))
    assert all(sum(a <= x < a + 60.0 for x in times) <= 16 for a in times)
    t.synced()
    assert t.board.holds_gate and not t.cal.session_cal_active and "Push Stop (Esc)" in event.text
    # The folder can be calculated again.
    folder = Path(event.folder or "")
    assert folder.parent == t.cal.calibration_root / PICTURES_DIR
    info = read_capture_info(folder)
    assert info["rotation"] == {"a": 0, "b": 0} and len(info["pictures"]) == event.pictures
    assert set(info["devices"]) == {"a", "b"}


def test_poses_that_are_not_used(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    event = t.pose(empty())
    assert event.pose_good is False and "no camera found the board" in event.pose_text
    assert event.cameras["a"].text == "board not found" and event.cameras["a"].view is not None
    event = t.pose(pictures[0], dark="b")
    assert event.pose_good and "only camera A" in event.pose_text
    assert (event.pictures, event.pairs) == (1, 0)
    assert "light of the flashes" in event.cameras["b"].text
    assert t.pose(pictures[1]).pairs == 1
    event = t.pose(pictures[1])
    assert event.pose_good is False and "same pose" in event.pose_text
    assert (event.pictures, event.pairs, event.poses) == (2, 1, 4)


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
    event = t.pose(images, dark="a")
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


def frames_of(images: list[np.ndarray]) -> list[Frame]:
    return [
        Frame("a", k, k * 8_000_000, im, "png-gray8", im.shape[1], im.shape[0])
        for k, im in enumerate(images)
    ]


@pytest.fixture
def capture(tmp_path: Path) -> FlashCapture:
    info = capture_info(DEFAULT_BOARD, {"a": 0, "b": 0}, Optics())
    return FlashCapture(DEFAULT_BOARD, PictureFolder(tmp_path / "pictures", info))


def dim(image: np.ndarray, part: float) -> np.ndarray:
    return (image * part).astype(np.uint8)


def test_a_frame_with_less_light_replaces_a_saturated_one(
    capture: FlashCapture, pictures: list[Images]
) -> None:
    good = pictures[0]["a"]
    bright = np.clip(good.astype(float) * 3.0, 0, 255).astype(np.uint8)
    result = capture.offer({"a": frames_of([bright, good])})
    assert result.taken and result.cameras["a"].ok
    name = capture.folder.path / "pair_0001_a.png"
    assert np.array_equal(cv2.imread(str(name), cv2.IMREAD_GRAYSCALE), good)
    only = capture.offer({"a": frames_of([bright])})
    assert not only.taken and "too bright" in only.cameras["a"].text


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
        assert capture.offer({c: frames_of([im]) for c, im in images.items()}).taken
    solved = capture.solve(jackknife=False, calibration_root=tmp_path / "store")
    assert solved.stored is not None, [r.text for r in solved.result.refusals()]
    assert capture.dropped == ["pair_0005"] and len(capture.pictures) == 13
    folder = capture.folder.path
    assert (folder / "not-used" / "pair_0005_a.png").is_file()
    assert list(folder.glob("pair_0005*")) == [] and len(list(folder.glob("camera_*.json"))) == 1
    info = read_capture_info(folder)
    assert [e["name"] for e in info["not_used"]] == ["pair_0005"] and len(info["pictures"]) == 13
    # The next picture does not get the name of an earlier one.
    capture.offer({c: frames_of([im]) for c, im in pictures[15].items()})
    assert capture.pictures[-1].name == "pair_0015"


@pytest.mark.parametrize(("shift", "taken"), [(0, True), (2, False)])
def test_a_board_that_moves_between_two_frames(
    capture: FlashCapture, pictures: list[Images], shift: int, taken: bool
) -> None:
    image = pictures[0]["a"]
    noise = np.random.default_rng(5).normal(0.0, 2.0, image.shape)
    second = np.clip(np.roll(image, shift, axis=1) * 0.3 + noise, 0, 255).astype(np.uint8)
    result = capture.offer({"a": frames_of([image, second])})
    assert result.taken is taken
    assert (MOVED in result.text) is not taken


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
