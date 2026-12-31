"""The automatic picture of the calibration board (issue #558, step 3) with the core and its
threads, the simulated controller and the test cameras: ``ArmAndStartBoardCapture`` with the mode
"still", a user who follows the targets, Stop, and the limit of the flash sequences."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import numpy as np
import pytest
from board_user import user_pose
from integration_rig import usual_switch_interval  # noqa: F401
from test_board_capture import Images, empty
from test_calibration_arms import SETS
from test_calibration_arms_pause import LONG_S, PauseRig, rig  # noqa: F401
from test_calibration_arms_sim import BURST, setup  # noqa: F401
from test_core_safety import is_arm_command

from flopshot.core import board_capture, flash_limit
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.sim import calframes
from flopshot.synth.camcal import FastBoardRenderer, calibration_rig

pytestmark = pytest.mark.usefixtures("usual_switch_interval")

START = cmd.ArmAndStartBoardCapture(
    cmd.StartBoardCapture(trigger="still", start_delay_s=0.0, uncertainty=False)
)


class User:
    """The board in front of the simulated cameras."""

    def __init__(self, rig: PauseRig) -> None:  # noqa: F811
        self.rig, self.render = rig, FastBoardRenderer(calibration_rig())
        self.show(empty())

    def show(self, images: Images) -> None:
        for c, scene in (self.rig.setup.stream_scenes or {}).items():
            scene.watch = np.rint(images[c] * 0.2).astype(np.uint8)
            scene.calibration = images[c]

    def follow(self) -> out.BoardCaptureEvent:
        """The board goes to the target of now. Returns the event with the result of the pose. On
        a busy computer, a pose without a complete burst comes again by itself."""
        board, events = self.rig.core.board, self.rig.events
        self.rig.wait(lambda: board._shown_target is not None, "a target")
        target, before = board._shown_target, self.rig.last.pictures
        pose = user_pose(target)
        self.show({c: self.render.image(c, pose) for c in "ab"})
        (event, *_) = events.wait(
            out.BoardCaptureEvent, timeout=LONG_S, pred=lambda e: e.pictures > before
        )
        return event


@pytest.fixture
def user(rig: PauseRig, monkeypatch: pytest.MonkeyPatch) -> Iterator[User]:  # noqa: F811
    monkeypatch.setattr(board_capture, "AUTO_MIN_S", 1.0)
    monkeypatch.setattr(board_capture, "AUTO_WAIT_S", 600.0)  # no picture by the clock
    yield User(rig)


def test_one_command_and_a_user_who_follows_the_targets(user: User) -> None:
    rig = user.rig  # noqa: F811
    rig.do(START)
    events = [user.follow() for _ in range(3)]
    assert [e.pairs for e in events] == [1, 2, 3]
    assert {e.pose_by for e in events} == {"target"}
    targets = [e.target.number for e in rig.events.of(out.BoardCaptureEvent) if e.target]
    assert targets == sorted(targets) and len(set(targets)) >= 3
    live = [e for e in rig.events.of(out.BoardLiveEvent) if e.waits == "now"]
    assert live and all(s.still for s in live[0].cameras.values())
    # The board stays: no more pose. Then Stop, and a board that is still in a new target.
    poses = rig.last.poses
    n = len(rig.events.of(out.BoardLiveEvent))
    rig.wait(lambda: len(rig.events.of(out.BoardLiveEvent)) > n + 8, "the live view")
    assert rig.last.poses == poses
    rig.do(cmd.Stop())
    rig.wait(lambda: rig.core.board.phase == "paused", "the pause")
    rig.off()
    flashes = rig.lines.count("calframes 1")
    assert rig.last.target is None and not rig.sim.gate_open
    rig.do(cmd.EndBoardCapture(False))
    rig.handled()
    # One arm with the closed gate, and only the sequences of the poses.
    sent = [x for x in rig.lines if is_arm_command(x)]
    assert sent[0] == "ready 300" and set(sent[1:]) == {"calframes 1"}
    assert flashes == len(sent) - 1 == 2 * poses
    i = rig.lines.index("ready 300")
    words = ("set ", "ready", "ball", "stop", "calframes")
    lines = [x for x in rig.lines if x.startswith(words)]
    i = lines.index("ready 300")
    assert lines[i - 5 : i] == SETS and lines[i + 1 : i + 4] == [*BURST, "calframes 1"]


def test_the_core_never_meets_the_limit_of_the_firmware(
    user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With 2 sequences in 15 s in the two programs: the second pose waits, also on a slow computer,
    and the firmware refuses nothing."""
    rig = user.rig  # noqa: F811
    monkeypatch.setattr(calframes, "CAL_WINDOW_MAX", 2)
    monkeypatch.setattr(calframes, "CAL_WINDOW_US", 15_000_000)
    monkeypatch.setattr(flash_limit, "FLASH_MAX", 2)
    monkeypatch.setattr(flash_limit, "FLASH_WINDOW_NS", 15_100_000_000)
    answers: list[Any] = []
    decide = calframes.request_refusal

    def request(**fields: Any) -> str | None:
        answers.append(decide(**fields))
        return answers[-1]

    monkeypatch.setattr(calframes, "request_refusal", request)
    rig.do(START)
    for _ in range(2):
        user.follow()
    waits = rig.events.of(out.BoardCaptureEvent, lambda e: e.phase == "wait")
    assert waits and "limit" in waits[0].text
    assert len(answers) >= 4 and set(answers) == {None}
