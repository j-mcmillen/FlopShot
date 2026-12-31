"""The picture that the app takes by itself when the calibration board is in the target and still
(issue #558, step 3), without threads: the rig of ``test_board_capture.py`` with synthetic pictures
and a manual clock."""

from __future__ import annotations

import gc
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from board_user import user_pose
from test_board_capture import BUDGET, ONE, BoardRig, Images, empty
from test_board_live import later, lit, lives, queued, shine
from test_core_safety import is_arm_command

from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.board_live import board_sight
from flopshot.calibration.board_target import STILL_NS, targets
from flopshot.calibration.detect import detect_board
from flopshot.cameras.service import CameraEvent
from flopshot.core import board_capture
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.board_capture import AUTO_MIN_S, AUTO_WAIT_S, HOLD_S, OTHER_STILL_S
from flopshot.sim.calframes import CAL_WINDOW_MAX, used_in_window
from flopshot.synth.camcal import (
    BoardPose,
    FastBoardRenderer,
    calibration_rig,
    turn_180,
    turned_rig,
)

RENDER = FastBoardRenderer(calibration_rig())
#: A phase "start" that is longer than each test.
LONG = 60.0


@pytest.fixture(scope="module")
def others() -> list[Images]:
    """Poses that are different from each other, near the middle of the two pictures."""
    poses = [
        BoardPose(f"p{k}", "a", 0.35 + 0.1 * (k % 4), 0.4 + 0.1 * (k % 3), 0.5 + 0.03 * k)
        for k in range(10)
    ]
    return [images for _, images in RENDER.pictures(poses, seed=1)]


class AutoRig(BoardRig):
    """``BoardRig`` with a user in front of the live view."""

    def still(self, **fields: Any) -> None:
        self.begin(**{"trigger": "still", "uncertainty": False, **fields})

    @property
    def flashes(self) -> int:
        return self.sent().count(ONE)

    def in_target(self, seed: int = 1) -> Images:
        """The board where the target of now tells it."""
        target = self.board._target
        assert target is not None
        pose = user_pose(target)
        return {c: RENDER.image(c, pose, seed=seed + k) for k, c in enumerate("ab")}

    def show(self, images: Images, limit_s: float = 10.0, cameras: str = "ab") -> bool:
        """The live view shows ``images`` until a pose starts. False: none in this time."""
        end = self.now + limit_s
        while self.now < end - 0.01:
            shine(self, images, 0.1, cameras)
            if self.board.phase == "picture":
                return True
        return False

    def bursts(self, images: Images, **fields: Any) -> out.BoardCaptureEvent:
        """The two bursts of the pose that started."""
        self.flash_times.append(self.now)
        self.watch_before(images)
        for _ in range(2):
            self.burst(images, **fields)
            if self.board.phase != "picture":
                break
        return self.last()

    def take(self, images: Images, limit_s: float = 10.0, **fields: Any) -> out.BoardCaptureEvent:
        assert self.show(images, limit_s), lives(self)[-1]
        return self.bursts(images, **fields)


@pytest.fixture
def t(tmp_path: Path) -> AutoRig:
    # The rig of the test before has reference cycles, with up to 1 GB of pictures.
    gc.collect()
    return AutoRig(tmp_path)


def _fail(*args: Any) -> None:
    raise ValueError("no target")


def ready(t: AutoRig, images: Images) -> None:
    """The live view shows the board until the pose starts with the next tick."""
    t.until("move")
    for _ in range(12):
        lit(t, images)
        later(t, 0.05)
        t.rig.run_jobs()
        if lives(t)[-1].waits == "now":
            break
        later(t, 0.2)
    assert lives(t)[-1].waits == "now" and t.board.phase == "move"


# ====================================================================== the target


def test_the_mode_time_has_no_target(t: AutoRig, others: list[Images]) -> None:
    t.begin()
    shine(t, others[0], 0.5)
    event = t.pose(others[0])
    assert {(e.trigger, e.target) for e in t.rig.of(out.BoardCaptureEvent)} == {("time", None)}
    assert (event.pose_s, event.pose_by) == (8.0, "clock")
    live = lives(t)[-1]
    assert (live.target, live.waits, live.text) == (None, None, "")
    assert all(s.in_target is s.still is None and s.change == () for s in live.cameras.values())


def test_the_target_follows_the_pictures(t: AutoRig) -> None:
    t.still()
    first = t.last().target
    assert t.last().trigger == "still" and first.kind == "coverage" and (0, 0) in first.cells
    event = t.take(t.in_target())
    second = event.target
    assert event.pose_good and event.pose_by == "target" and event.phase == "move"
    assert second.number > first.number and not set(second.cells) & set(first.cells)
    assert second.text in event.text
    state = event.coverage[first.camera]
    assert all(state.cells[r][c] > 0 for r, c in first.cells)
    # While the app takes or examines a pose, there is no target.
    events = t.rig.of(out.BoardCaptureEvent)
    assert [e.target for e in events if e.phase == "picture"] == [None]
    assert next(e for e in events if e.phase == "move" and e.poses == 1).target is None


# ====================================================================== the automatic picture


def test_the_target_uses_the_camera_spacing(t: AutoRig, monkeypatch: pytest.MonkeyPatch) -> None:
    """Issue #658: the targets get the value of the start, and that of "Continue"."""
    given: list[float] = []

    def seen(*args: Any) -> Any:
        given.append(args[4])
        return targets(*args)

    monkeypatch.setattr(board_capture, "targets", seen)
    t.still(camera_spacing_m=0.35)
    assert given and set(given) == {0.35}
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.disarm()
    t.wait(0.05)
    assert t.board.phase == "paused"
    given.clear()
    t.arm()
    t.still(resume=True, camera_spacing_m=0.25)
    assert given and set(given) == {0.25}


def test_a_still_board_in_the_target_gives_one_pose(t: AutoRig) -> None:
    t.still()
    images = t.in_target()
    t.until("move")
    start = t.now
    event = t.take(images)
    assert t.flash_times[0] - start < 1.0 and event.pose_by == "target"
    assert event.pictures == event.pairs == 1 and t.flashes == 2
    # The user holds the board at the same place: no more pose before the clock.
    assert not t.show(images, AUTO_WAIT_S - 1.0)
    assert t.flashes == 2 and lives(t)[-1].waits == "target"


def test_no_pose_before_the_results_in_sequence(t: AutoRig) -> None:
    t.still()
    images = t.in_target()
    t.until("move")
    t.show(images, 0.4)
    live = lives(t)[-1]
    assert t.flashes == 0 and live.cameras["a"].in_target and live.waits == "still"
    assert live.cameras["a"].still is False and live.cameras["b"].in_target is None
    assert live.target == t.last().target.number
    assert t.show(images, 0.5)
    assert t.rig.of(out.BoardLiveEvent)[-1].waits == "now"


def test_a_board_that_moves_gives_none(t: AutoRig) -> None:
    """In the target all the time, 20 px between two pictures."""
    t.still()
    images = t.in_target()
    other = {c: np.roll(image, 20, axis=1) for c, image in images.items()}
    t.until("move")
    for k in range(60):
        shine(t, (images, other)[k % 2], 0.2)
        assert t.board.phase == "move"
    live = lives(t)[-1]
    assert t.flashes == 0 and live.waits == "still" and live.cameras["a"].in_target


def test_the_other_camera_must_show_the_board(t: AutoRig) -> None:
    t.still()
    images = t.in_target()
    t.until("move")
    assert not t.show({**images, "b": empty()["b"]}, 12.0)
    live = lives(t)[-1]
    assert live.waits == "board" and "Camera B" in live.text and live.cameras["a"].in_target
    assert live.cameras["b"].change == ("show",) and t.flashes == 0
    assert t.show(images)  # now the two


def test_the_two_cameras_must_show_the_same_part(t: AutoRig) -> None:
    """Each camera finds a board, but the guidance does not count this as a pair."""
    t.still()
    images = {c: image.copy() for c, image in t.in_target().items()}
    for c, image in images.items():
        x = np.median(detect_board(image, DEFAULT_BOARD).corners_px[:, 0])
        image[:, slice(int(x), None) if c == "a" else slice(None, int(x))] = 40
    t.until("move")
    assert not t.show(images, 6.0)
    live = lives(t)[-1]
    assert live.cameras["a"].found and live.cameras["b"].found
    assert live.waits == "board" and "same part" in live.text and t.flashes == 0


def test_no_pose_before_the_settings_of_the_burst(t: AutoRig) -> None:
    t.board._settings_busy = True  # their job is on its way
    t.still()
    images = t.in_target()
    t.until("move")
    assert not t.show(images, 4.0)
    assert lives(t)[-1].waits == "now" and t.flashes == 0
    t.board._settings_busy = False
    assert t.show(images, 1.0)


def test_no_lit_picture_of_the_other_camera(t: AutoRig) -> None:
    """The last result of camera B is too old."""
    t.still(start_delay_s=2.0)
    images = t.in_target()
    shine(t, images, 1.0)
    assert not t.show(images, 8.0, cameras="a")
    assert t.flashes == 0 and lives(t)[-1].waits in ("board", "now")


def test_the_shortest_time_between_two_poses(t: AutoRig) -> None:
    t.still()
    t.take(t.in_target())
    images = t.in_target()
    assert t.show(images)
    assert AUTO_MIN_S <= t.now - t.flash_times[0] < AUTO_MIN_S + 0.2
    assert "time" in [e.waits for e in lives(t)]


def test_a_still_board_at_another_place_counts_later(t: AutoRig, others: list[Images]) -> None:
    """The live tilt can be wrong: the user does not depend on the target only. A copy of an earlier
    picture does not count."""
    t.still()
    t.until("move")
    images = others[5]
    start = t.now
    event = t.take(images)
    assert not lives(t)[-1].cameras["a"].in_target
    assert OTHER_STILL_S <= t.flash_times[0] - start < OTHER_STILL_S + 1.0
    assert event.pose_by == "still" and event.pose_good and event.pairs == 1
    shine(t, others[6], 0.5)  # the board leaves the place, and comes back
    assert not t.show(images, 12.0) and t.flashes == 2


def test_a_copy_of_an_older_picture_does_not_count(t: AutoRig, others: list[Images]) -> None:
    """The board left the place of the last pose, but it is where it was one pose before."""
    t.still()
    t.take(others[5])
    t.take(others[6], 12.0)
    assert t.flashes == 4
    assert not t.show(others[5], 12.0) and t.flashes == 4


def test_the_text_at_the_place_of_an_earlier_picture(t: AutoRig) -> None:
    """The board is in the target, and at the place of a picture before the last one."""
    t.still()
    images = t.in_target()
    target = t.board._target
    t.take(images)
    t.take(t.in_target(3))
    t.board._target = replace(target, number=99)
    t.show(images, 2.0)
    live = lives(t)[-1]
    assert live.cameras["a"].in_target and live.cameras["a"].still and live.waits == "same"
    assert live.text == "An earlier picture was at this place. Move the board."


def test_no_pose_while_the_app_examines_the_last_one(t: AutoRig) -> None:
    t.still()
    images = t.in_target()
    t.until("move")
    t.board._checking = True
    assert not t.show(images, 4.0) and t.flashes == 0
    t.board._checking = False
    assert t.show(images, 1.0)


def test_a_result_that_is_ready_waits_for_the_examination(t: AutoRig) -> None:
    """The live view tells "now", and the app still examines a pose at the next tick."""
    t.still()
    images = t.in_target()
    ready(t, images)
    t.board._checking = True
    for _ in range(4):
        later(t, 0.05)
    assert t.board.phase == "move" and t.flashes == 0
    t.board._checking = False
    later(t, 0.05)
    assert t.board.phase == "picture"


def test_only_results_after_the_pose_count(t: AutoRig) -> None:
    """The board stays where it is. A picture from the time of the bursts waits for its job, and
    the results from before the pose are not old: the board is still only after a new sequence."""
    t.still()
    images = t.in_target()
    assert t.show(images)
    t.flash_times.append(t.now)
    t.watch_before(images)
    t.burst(images)
    lit(t, images)
    t.burst(images)
    end, shown = t.board._sights_from_ns, len(lives(t))
    assert t.board.phase == "move" and t.last().poses == 1
    t.show(images, 1.5)
    seen = [e.cameras["a"] for e in lives(t)[shown:]]
    new = [s for s in seen if s.t_ns > end]
    still = [s for s in new if s.still]
    assert still and still[0].t_ns - new[0].t_ns >= STILL_NS
    assert not any(s.still for s in seen if s.t_ns <= end)


def test_no_pose_while_a_job_of_the_live_view_is_in_work(t: AutoRig) -> None:
    """The job takes the time of the computer from the pictures of the burst (review of #651)."""
    t.still()
    t.take(t.in_target())
    images = t.in_target()
    t.show(images, AUTO_MIN_S - (t.now - t.flash_times[0]) - 0.3)
    assert lives(t)[-1].waits == "time"
    while "board_live" not in queued(t):
        lit(t, images)
        later(t, 0.05)
    while not t.board._time_passed(t.core.now_ns()):
        later(t, 0.05)
    for _ in range(3):
        later(t, 0.05)
    assert t.board._waits[0] == "now" and t.board.phase == "move"
    t.rig.run_jobs()
    later(t, 0.05)
    assert t.board.phase == "picture" and t.board._pose_by == "target"


def test_the_clock_waits_for_the_job_of_the_live_view(t: AutoRig) -> None:
    t.still()
    t.until("still", AUTO_WAIT_S + 3.0)
    while "board_live" not in queued(t):
        lit(t, empty())
        later(t, 0.05)
    for _ in range(round(HOLD_S / 0.05) + 5):
        later(t, 0.05)
    assert t.board.phase == "still" and t.flashes == 0
    t.rig.run_jobs()
    later(t, 0.05)
    assert t.board.phase == "picture" and t.board._pose_by == "clock"


@pytest.mark.parametrize("trigger", ["time", "still"])
def test_only_the_mode_still_looks_for_more_corners_of_a_far_board(
    t: AutoRig, trigger: str
) -> None:
    """The complete picture takes longer: the mode "time" has the live view of before."""
    pose = BoardPose("far", "a", 0.5, 0.5, 0.8)
    images = {c: RENDER.image(c, pose) for c in "ab"}
    small = {c: board_sight(i, DEFAULT_BOARD, 0) for c, i in images.items()}
    full = {c: board_sight(i, DEFAULT_BOARD, 0, far_corners=True) for c, i in images.items()}
    t.begin(trigger=trigger, start_delay_s=LONG)
    shine(t, images, 0.5)
    for c, sight in lives(t)[-1].cameras.items():
        assert len(small[c].ids) < 0.7 * len(full[c].ids)
        assert len(sight.ids) == len((small if trigger == "time" else full)[c].ids)


def test_a_pose_that_was_not_good_needs_a_movement(t: AutoRig) -> None:
    t.still()
    images = t.in_target()
    number = t.last().target.number
    assert t.show(images)
    event = t.bursts(empty())
    assert event.pose_good is False and event.pictures == 0
    # The target did not help: another one is next. The first one comes back later.
    assert event.target.number != number
    assert not t.show(images, 12.0) and t.flashes == 2


def test_after_lost_frames_the_same_place_again(t: AutoRig) -> None:
    """The fault was not of the user."""
    t.still()
    images = t.in_target()
    target = t.last().target
    assert t.show(images)
    event = t.bursts(images, dark="b")
    assert event.pose_good is False and event.target is target
    assert t.take(images).pose_good


def test_a_board_that_is_too_bright_waits(t: AutoRig) -> None:
    t.still()
    images = {c: np.where(i > 100, 255, i).astype(np.uint8) for c, i in t.in_target().items()}
    t.until("move")
    assert not t.show(images, 6.0)
    assert lives(t)[-1].waits == "board" and "too bright" in lives(t)[-1].text


def test_cameras_that_are_upside_down(tmp_path: Path) -> None:
    """The core gets the frames after the turn of the camera layer: the target is for them."""
    t = AutoRig(tmp_path, rotation=180)
    raw = FastBoardRenderer(turned_rig(calibration_rig()))
    t.still()
    target = t.last().target
    up = user_pose(target)
    # The same place in the frames before the turn.
    pose = replace(up, u=1 - up.u, v=1 - up.v, roll_deg=180.0)
    event = t.take({c: turn_180(raw.image(c, pose)) for c in "ab"})
    assert event.pose_by == "target" and event.pairs == 1
    assert all(event.coverage[target.camera].cells[r][c] > 0 for r, c in target.cells)


# ====================================================================== the clock


def test_the_clock_takes_the_picture_in_the_end(t: AutoRig) -> None:
    t.still()
    t.until("move")
    start, first = t.now, t.last().target
    images = {**t.in_target(), "b": empty()["b"]}
    assert not t.show(images, AUTO_WAIT_S - 0.5) and t.flashes == 0
    t.until("still")
    assert "the clock takes this one" in t.last().text
    assert t.show(images)
    assert t.now - start == pytest.approx(AUTO_WAIT_S + HOLD_S, abs=0.3)
    event = t.bursts(images)
    assert event.pose_by == "clock" and event.pose_good and event.pairs == 0
    assert event.target.key != first.key


def test_a_target_that_the_user_cannot_reach_does_not_stay(t: AutoRig) -> None:
    """Nobody is there: the cycle goes on, slower than by the time."""
    t.still()
    keys = []
    for _ in range(3):
        keys.append(t.last().target.key)
        t.until("picture", AUTO_WAIT_S + 5.0)
        t.bursts(empty())
    assert len(set(keys)) == 3
    assert min(np.diff(t.flash_times)) > AUTO_WAIT_S


def test_a_fault_of_the_live_view_gives_the_mode_time(
    t: AutoRig, others: list[Images], monkeypatch: pytest.MonkeyPatch
) -> None:
    t.still()
    t.take(t.in_target())

    monkeypatch.setattr(board_capture, "changes", _fail)
    shine(t, others[0], 0.5)
    text = t.rig.messages("warning")[-1]
    assert "no target" in text and "by the clock" in text and t.last().target is None
    t.pose(others[0])
    t.pose(others[1])
    assert np.diff(t.flash_times) == pytest.approx(8.0, abs=0.3) and t.last().pictures == 3


@pytest.mark.parametrize("name", ["targets", "next_target"])
def test_an_error_in_the_next_target_gives_the_mode_time(
    t: AutoRig, others: list[Images], monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """After a pose. The user gets the result of the pose."""
    t.still()
    images = t.in_target()
    assert t.show(images)
    monkeypatch.setattr(board_capture, name, _fail)
    event = t.bursts(images)
    assert event.pose_good and event.pictures == event.pairs == 1 and event.phase == "move"
    assert event.target is None and "NOT" not in event.pose_text
    text = t.rig.messages("warning")[-1]
    assert "no target" in text and "by the clock" in text and not t.rig.messages("error")
    t.pose(others[0])
    t.pose(others[1])
    assert np.diff(t.flash_times) == pytest.approx(8.0, abs=0.3) and t.last().pictures == 3


@pytest.mark.parametrize("name", ["targets", "next_target"])
def test_an_error_in_the_first_target_gives_the_mode_time(
    t: AutoRig, others: list[Images], monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    monkeypatch.setattr(board_capture, name, _fail)
    t.still()
    assert t.last().phase == "start" and t.last().start is None and t.last().target is None
    text = t.rig.messages("warning")[-1]
    assert "no target" in text and "by the clock" in text and not t.rig.messages("error")
    t.pose(others[0])
    t.pose(others[1])
    assert np.diff(t.flash_times) == pytest.approx(8.0, abs=0.3) and t.last().pictures == 2
    # The next start has its targets again.
    monkeypatch.undo()
    t.board._pause("a test.")
    t.still(resume=True)
    assert t.last().target is not None


def test_a_lost_camera_pauses_after_a_fault_of_the_live_view(
    t: AutoRig, others: list[Images], monkeypatch: pytest.MonkeyPatch
) -> None:
    t.still()
    t.take(t.in_target())
    monkeypatch.setattr(board_capture, "changes", _fail)
    shine(t, others[0], 0.5)
    assert not t.board._by_still and t.board.phase == "move"
    _camera(t)
    t.wait(0.05)
    assert t.board.phase == "paused" and "Camera B is not connected" in t.last().text
    t.wait(10.0)
    assert t.flashes == 2


# ====================================================================== the limit of the firmware


def test_the_17th_sequence_waits(
    t: AutoRig, others: list[Images], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A user who is faster than the limit: 8 poses, then the cycle waits and tells it."""
    monkeypatch.setattr(board_capture, "AUTO_MIN_S", 1.0)
    monkeypatch.setattr(board_capture, "OTHER_STILL_S", 0.5)
    t.still()
    for images in others[:8]:
        t.take(images)
    assert t.flashes == 16 == CAL_WINDOW_MAX and t.now - t.flash_times[0] < 40.0
    images = others[8]
    assert not t.show(images, 5.0)
    event = t.last()
    assert event.phase == "wait" and "limit of 16 flash sequences" in event.text
    assert event.phase_end_ns == pytest.approx((t.flash_times[0] + 60.0) * 1e9, abs=1e9)
    assert lives(t)[-1].waits == "limit"
    event = t.take(images, 60.0)  # by itself, with the board in place
    assert event.pose_by in ("still", "target") and event.poses == 9
    # The rule of the firmware, with the times of the requests.
    times = [round(x * 1e6) for x in t.flash_times]
    assert times[8] - times[0] >= 60_000_000
    assert all(2 * used_in_window(times[:k], times[k]) <= 14 for k in range(len(times)))


@pytest.mark.parametrize("trigger", ["time", "still"])
def test_the_sequences_of_before_count(t: AutoRig, others: list[Images], trigger: str) -> None:
    """The firmware tells 15 sequences that this app does not know. The core learns it with the
    first burst, and does not ask for the second one."""
    t.begin(trigger=trigger)
    images = t.in_target() if trigger == "still" else others[0]
    if trigger == "still":
        assert t.show(images)
    t.until("picture")
    t.record("cal", ev="start", cal=1, frames=1, used=15, max=16, window_s=60)
    t.sequences = 0
    t.watch_before(images)
    t.burst(images)
    learned = t.now
    t.until("wait")
    assert t.flashes == 1 and t.last().poses == 0
    t.wait(50.0)
    assert t.flashes == 1 and t.board.phase == "wait"
    t.until("picture", 40.0)
    assert t.now - learned > 59.0


@pytest.mark.parametrize("trigger", ["time", "still"])
def test_a_pose_needs_room_for_its_two_sequences(
    t: AutoRig, others: list[Images], trigger: str
) -> None:
    """The core knows 15 sequences before the pose: no pose with one burst."""
    t.begin(trigger=trigger)
    images = t.in_target() if trigger == "still" else others[0]
    t.record("cal", ev="start", cal=1, frames=1, used=15, max=16, window_s=60)
    learned = t.now
    if trigger == "still":
        t.show(images, 5.0)
    else:
        t.until("wait")
    assert t.board.phase == "wait" and t.flashes == 0 and "limit of 16" in t.last().text
    t.until("picture", 90.0)
    assert t.now - learned > 59.0
    t.bursts(images)
    assert t.flashes == 2 and t.last().poses == 1 and t.last().pose_good


def test_a_pose_that_the_limit_ended_can_be_at_the_same_place(t: AutoRig) -> None:
    """The first burst tells 15 sequences: there is no pose, and the board can stay."""
    t.still()
    images = t.in_target()
    assert t.show(images)
    t.record("cal", ev="start", cal=1, frames=1, used=15, max=16, window_s=60)
    t.watch_before(images)
    t.burst(images)
    t.until("wait")
    assert t.flashes == 1 and t.last().poses == 0
    event = t.take(images, 70.0)
    assert event.pose_by == "target" and event.pose_good and event.poses == 1


def test_a_refusal_of_the_firmware_is_still_a_wait(t: AutoRig) -> None:
    from core_rig import reply

    t.rig.link.replies[ONE] = reply("calframes", ok=False, text=BUDGET)
    t.still()
    images = t.in_target()
    for _ in range(40):
        if t.board.phase != "wait":
            shine(t, images, 0.1)
    assert t.board.phase == "wait"
    t.rig.link.replies[ONE] = reply("calframes", text="Calibration frames: 1, ...")
    assert t.take(images).pose_good


# ====================================================================== no picture out of the cycle


def _stop(t: AutoRig) -> None:
    t.core.handle(cmd.Stop())


def _calculate(t: AutoRig) -> None:
    # The calculation starts; its job does not run.
    t.board._capture.pictures.append(SimpleNamespace(name="p"))
    t.core.handle(cmd.EndBoardCapture(True))
    t.board._capture.pictures.clear()


def _camera(t: AutoRig) -> None:
    t.core.handle(CameraEvent("b", "disconnected", 5, "Camera B.", {}))


ENDS: dict[str, tuple[Callable[[AutoRig], None], str]] = {
    "stop": (_stop, "paused"),
    "pause": (lambda t: t.board._pause("a test."), "paused"),
    "end": (lambda t: t.core.handle(cmd.EndBoardCapture(False)), "off"),
    "calculate": (_calculate, "calculating"),
    "camera": (_camera, "paused"),
    "idle": (lambda t: t.disarm(), "paused"),
    "link": (lambda t: t.core.handle(_lost_link()), "paused"),
    "session": (lambda t: t.core.handle(cmd.EndSession()), "off"),
}


def _lost_link() -> Any:
    from flopshot.link.client import LinkDisconnected

    return LinkDisconnected(5, "SIM", "lost")


@pytest.mark.parametrize("end", ENDS)
def test_no_picture_after_the_end(t: AutoRig, end: str) -> None:
    """The next live result would start the pose. Its job is on its way at the end."""
    do, phase = ENDS[end]
    t.still()
    images = t.in_target()
    t.until("move")
    for _ in range(2):
        lit(t, images)
        later(t, 0.05)
        t.rig.run_jobs()
        later(t, 0.2)
    lit(t, images)
    later(t, 0.05)
    assert "board_live" in queued(t) and lives(t)[-1].waits == "still"
    shown = len(lives(t))
    do(t)
    later(t, 0.05)
    assert t.board.phase == phase, t.last().text
    if end == "calculate":
        t.core._calibration_jobs.queued[:] = [  # type: ignore[attr-defined]
            q
            for q in t.core._calibration_jobs.queued
            if q[0] == "board_live"  # type: ignore[attr-defined]
        ]
    t.rig.run_jobs()
    if end != "session":
        shine(t, images, 3.0)
    assert t.board.phase == phase and t.flashes == 0 and len(lives(t)) == shown
    assert t.board._shown_target is None


def test_a_result_that_is_ready_does_not_survive_the_pause(t: AutoRig) -> None:
    """The third result came, and the pause comes before the next tick. The user continues: the
    results of before do not count."""
    t.still()
    images = t.in_target()
    t.until("move")
    for _ in range(3):
        lit(t, images)
        later(t, 0.05)
        t.rig.run_jobs()
        if lives(t)[-1].waits != "now":
            later(t, 0.2)
    assert lives(t)[-1].waits == "now" and t.board.phase == "move"
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.disarm()
    t.wait(0.05)
    assert t.board.phase == "paused" and t.flashes == 0
    t.arm()
    # A quick user: the old results are not older than 1 s when the pictures go on.
    seen = t.now
    t.still(resume=True, start_delay_s=0.0)
    while t.board.phase != "move":
        t.wait(0.05)
    assert t.now - seen < 0.5
    t.wait(0.3)
    assert t.board.phase == "move" and t.flashes == 0
    assert t.show(images)


def test_no_picture_while_the_user_goes_to_the_unit(t: AutoRig) -> None:
    t.still(start_delay_s=LONG)
    assert not t.show(t.in_target(), 8.0)
    assert t.flashes == 0 and t.board.phase == "start" and lives(t)[-1].waits == "time"


def test_a_lost_camera_pauses_between_the_two_bursts(t: AutoRig) -> None:
    t.still()
    images = t.in_target()
    assert t.show(images)
    t.watch_before(images)
    _camera(t)
    t.burst(images)
    t.wait(1.0)
    assert t.board.phase == "paused" and "Camera B is not connected" in t.last().text
    assert t.flashes == 1
    # The pose has no picture: the board can stay at its place.
    device = {"name": "camera b", "path": "usb-b", "serial": "serial-b"}
    detail = {"device": device, "settings": {"rotation": 0, "mode": "stream"}}
    t.core.handle(CameraEvent("b", "connected", 5, "Camera B.", detail))
    t.still(resume=True)
    assert t.board.phase == "start", t.last().text
    assert t.take(images).pose_by == "target"


# ====================================================================== the commands


def test_a_continue_uses_the_mode_of_the_new_command(t: AutoRig, others: list[Images]) -> None:
    t.still()
    t.take(t.in_target())
    t.board._pause("a test.")
    assert t.last().target is None
    t.begin(resume=True)
    assert t.last().trigger == "time" and t.last().target is None
    assert t.pose(others[1]).pictures == 2
    t.board._pause("a test.")
    t.still(resume=True)
    assert t.last().trigger == "still" and t.last().target is not None
    assert t.take(t.in_target()).pictures == 3


def test_a_new_capture_knows_nothing_of_the_one_before(t: AutoRig) -> None:
    """Its first target is the same one, thus the board is frequently still there."""
    t.still()
    images, target = t.in_target(), t.last().target
    assert t.take(images).pictures == 1
    t.core.handle(cmd.EndBoardCapture(False))
    assert t.board.phase == "off"
    t.still()
    assert t.last().target.key == target.key and t.last().pose_by is None
    event = t.take(images, 3.0)
    assert (event.poses, event.pictures, event.pose_by) == (1, 1, "target")


def test_a_continue_keeps_the_place_of_the_last_pose(t: AutoRig) -> None:
    t.still()
    images = t.in_target()
    t.take(images)
    t.board._pause("a test.")
    t.still(resume=True)
    assert not t.show(images, 12.0) and t.flashes == 2


@pytest.mark.parametrize("resume", [False, True])
def test_a_start_begins_with_the_best_target_again(t: AutoRig, resume: bool) -> None:
    """Its pose did not help before the end or the pause."""
    t.still()
    first = t.last().target.key
    assert t.show(t.in_target())
    assert t.bursts(empty()).target.key != first
    if resume:
        t.board._pause("a test.")
    else:
        t.core.handle(cmd.EndBoardCapture(False))
    t.still(resume=resume)
    assert t.last().target.key == first


def test_an_unknown_mode_is_refused(t: AutoRig) -> None:
    t.begin(trigger="sound")
    assert t.last().start == "refused" and "sound" in t.last().text and t.board.phase == "off"


def test_the_time_of_a_pose_changes_in_the_cycle(t: AutoRig, others: list[Images]) -> None:
    t.begin()
    t.pose(others[0])
    t.core.handle(cmd.SetBoardPoseTime(12.0))
    assert t.last().pose_s == 12.0 and t.board.phase == "move"
    t.pose(others[1])
    t.pose(others[2])
    t.core.handle(cmd.SetBoardPoseTime(8.0))
    t.pose(others[3])
    assert np.diff(t.flash_times) == pytest.approx([12.0, 12.0, 8.0], abs=0.2)


def test_a_shorter_time_leaves_the_time_to_move(t: AutoRig, others: list[Images]) -> None:
    t.begin(pose_s=30.0)
    t.pose(others[0])
    t.wait(15.0)
    t.core.handle(cmd.SetBoardPoseTime(8.0))
    asked = t.now
    t.until("picture")
    assert t.now - asked == pytest.approx(board_capture.MOVE_MIN_S + HOLD_S, abs=0.2)


@pytest.mark.parametrize("state", ["off", "paused", "still", "short", "long"])
def test_the_time_of_a_pose_is_refused(t: AutoRig, state: str) -> None:
    if state != "off":
        t.begin(trigger="still" if state == "still" else "time", start_delay_s=LONG)
    if state == "paused":
        t.board._pause("a test.")
    before = t.last() if state != "off" else None
    n = len(t.rig.messages("warning"))
    t.core.handle(cmd.SetBoardPoseTime({"short": 7.9, "long": 30.1}.get(state, 9.0)))
    assert len(t.rig.messages("warning")) == n + 1
    after = t.last()
    assert after.pose_s == (None if before is None else 8.0)
    if before is not None:
        assert (after.phase, after.text, after.phase_end_ns) == (
            before.phase,
            before.text,
            before.phase_end_ns,
        )


# ====================================================================== a complete calibration


@pytest.mark.parametrize(("error", "seed"), [(1.0, 4), (0.0, 0), (0.25, 1), (0.5, 1), (1.0, 1)])
def test_a_complete_calibration(t: AutoRig, error: float, seed: int) -> None:
    """A user follows the targets until the guidance is content, exact (0) or with the errors of a
    person (1). No target is a dead end, and the time is not longer than by the time (a pose each
    8 s). The mode "time" with the plan of ``board_poses`` needs 20 to 22 poses."""
    arms = [c for c in t.sent() if is_arm_command(c)]
    rng = np.random.default_rng(seed)
    t.still(uncertainty=seed == 4)
    n = 0
    while t.board.phase == "move" or n == 0:
        n += 1
        assert n <= 22, t.last().missing
        target = t.board._target
        pose = user_pose(target, rng, error=error)
        event = t.take({c: RENDER.image(c, pose, seed=2 * n + k) for k, c in enumerate("ab")}, 30.0)
        assert event.pose_good, (n, target.text, event.pose_text)
    event = t.last()
    assert event.phase == "done", event.text
    assert event.status in ("ok", "warning") and event.pairs >= 20
    assert event.result.stereo.baseline_m == pytest.approx(0.25, abs=0.001)
    assert all(lens.rms_px < 0.3 for lens in event.result.cameras.values())
    by = [e.pose_by for e in t.rig.of(out.BoardCaptureEvent) if e.phase == "picture"]
    span = t.flash_times[-1] - t.flash_times[0]
    print(
        f"\nSTILL error x {error}, seed {seed}: {n} poses, {by.count('target')} in the target, "
        f"{span:.0f} s, {event.status}"
    )
    assert by.count("target") >= 0.8 * n and "clock" not in by and span <= 8.0 * (n - 1)
    assert [c for c in t.sent() if is_arm_command(c)] == [*arms, *[ONE] * (2 * n)]
    times = [round(x * 1e6) for x in t.flash_times]
    assert all(2 * used_in_window(times[:k], times[k]) <= 14 for k in range(len(times)))
