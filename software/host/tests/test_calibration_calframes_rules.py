"""One test for each rule of the session calibration with calibration frames that had none (issue
#79, review findings C4 and S5): each test fails when its rule is removed. The rig of
``test_calibration_calframes.py``."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from test_calibration_calframes import RUN, CalRig, cal_image, queue_command

from flopshot.core.arm import TAG_CAL_FRAMES


@pytest.fixture
def t(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CalRig:
    return CalRig(tmp_path, monkeypatch)


def queued(t: CalRig) -> list[str]:
    return [tag for tag, *_ in t.rig.arm_jobs.queued]


def test_images_of_another_size_are_not_solved(t: CalRig) -> None:
    """The camera calibration is for 1280 x 800."""

    def small(camera: str, index: int) -> np.ndarray:
        image = np.full((400, 640), 30, dtype=np.uint8)
        image[:1, :2] = cal_image(camera, index)[:1, :2]
        return image

    t.image = small
    t.run()
    t.frames(t.start())
    t.end()
    t.failed("does not apply to these frames", "640")
    assert t.calibration_record()["cameras"]["a"]["frames"][0]["width"] == 640


def test_a_restart_drops_the_queued_command(t: CalRig) -> None:
    """The arm manager alone: the session calibration does not know the restart yet."""
    queue_command(t)
    assert queued(t) == [TAG_CAL_FRAMES]
    t.core.arm.on_restart()
    assert queued(t) == [] and not t.core.arm.calibration_frames_out


@pytest.mark.parametrize("name", ["_gate_open_out", "_gate_close_out"])
def test_the_command_waits_for_the_gate_commands(t: CalRig, name: str) -> None:
    """A ``ball present`` or a ``ball absent`` is on its way, and the last ``state`` record has the
    closed gate: the command is not queued, and the session calibration waits."""
    arm = t.core.arm
    assert t.core.tee.gate == "closed"
    setattr(arm, name, 1)
    t.core.handle(RUN)
    t.rig.run_jobs()
    t.core.tick()
    assert t.cal._run is not None and t.cal._run.phase == "gate"
    assert queued(t) == [] and not arm.calibration_frames_out
    setattr(arm, name, 0)
    t.core.tick()
    for done in t.rig.link_jobs.run():  # camera_sync
        t.core.handle(done)
    assert t.cal._run is not None and t.cal._run.phase == "asked"
    assert queued(t) == [TAG_CAL_FRAMES]
    t.rig.run_jobs()
    assert t.number() == 1
