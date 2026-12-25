"""One test for each rule of the session calibration with calibration frames that had none (issue
#79, review findings C4 and S5): each test fails when its rule is removed. The rig of
``test_calibration_calframes.py``."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import test_calibration_calframes as calframes_rig
from core_rig import S
from test_calibration_calframes import ALL, CAL_PERIOD_S, RUN, CalRig, cal_image

from flopshot.cameras.interface import Frame
from flopshot.core.arm import TAG_CAL_FRAMES
from flopshot.core.tee import CAL_LATE_US, CAL_MARGIN_NS
from flopshot.sim import calframes as sim


@pytest.fixture
def t(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CalRig:
    return CalRig(tmp_path, monkeypatch)


def queued(t: CalRig) -> list[str]:
    return [tag for tag, *_ in t.rig.arm_jobs.queued]


def test_images_of_another_size_are_not_solved(t: CalRig) -> None:
    """The camera calibration is for 1280 x 800."""

    def small(camera: str, index: int) -> np.ndarray:
        image = np.zeros((400, 640), dtype=np.uint8)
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
    t.core.handle(RUN)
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
    assert t.cal._run is not None and t.cal._run.phase == "asked"
    assert queued(t) == [TAG_CAL_FRAMES]
    t.rig.run_jobs()
    assert t.number() == 1


def test_an_image_before_its_camera_trigger_does_not_count(
    t: CalRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check of the times: the camera delay is 1 ms, and an image 1 ms before its trigger is
    in the margin of the delay."""
    monkeypatch.setattr(calframes_rig, "DELAY_S", 0.001)
    t.run()
    first = t.start()
    t.frames(first)
    run = t.cal._run
    assert run is not None and sorted(run.slots[3].frames) == ["a", "b"]
    time_ns = round((first + 3 * CAL_PERIOD_S - 0.001) * S)
    image = cal_image("b", 90)
    run.slots[3].frames["b"] = Frame("b", 10_000, time_ns, image, "png-gray8", 1280, 800)
    t.end()
    came = [0, 1, 2, 4, 5, 6, 7]
    assert t.solves == [(1, came, came)]


def test_no_image_before_the_limit_of_the_tee_watcher_is_taken(t: CalRig) -> None:
    """``TeeManager.cal_limits``: an image before it is not a calibration image, also in the
    margin of the camera delay."""
    t.run()
    first = t.start()
    cal = t.core.tee._cal
    assert cal is not None
    delay = calframes_rig.DELAY_S
    cal.from_ns["b"] = round((first + delay - 0.002) * S)
    t.frame(0, first, cameras="a")
    t.push("b", first + delay - 0.003, cal_image("b", 90))
    assert CAL_MARGIN_NS > 3_000_000
    t.push("b", first + delay, cal_image("b", 0))
    for k in range(1, 8):
        t.frame(k, first + k * CAL_PERIOD_S)
    t.end()
    assert t.solves == [ALL]


def test_the_largest_lateness_is_that_of_the_simulated_controller() -> None:
    """``test_sim_firmware_agree.py`` compares its two constants with the firmware source."""
    assert sim.CAL_FRAME_LATE_MAX_US + sim.CAL_FLASH_WAIT_MAX_US == CAL_LATE_US


def test_the_tee_watcher_ignores_the_records_of_another_command(t: CalRig) -> None:
    """Their times are not camera triggers of this command, and their end is not its end."""
    t.run()
    first = t.start(cal=1)
    t.frame(0, first, cameras="", cal=2)
    t.end(8, cal=2)
    cal = t.core.tee._cal
    assert cal is not None
    assert (cal.number, cal.triggers_us, cal.last_frame, cal.ended) == (1, [], -1, False)
    t.frame(0, first)
    t.end(1)
    assert (len(cal.triggers_us), cal.last_frame, cal.frames, cal.ended) == (1, 0, 1, True)
