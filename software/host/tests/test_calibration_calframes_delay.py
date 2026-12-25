"""The camera delay that the calibration frames of a command show (issue #79, review finding C1):
it is measured again for each command, so a delay that changes during a session (for example with
another exposure) does not stop the next session calibrations. The rig of
``test_calibration_calframes.py``; the images come at each camera delay of the test."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import test_calibration_calframes as calframes_rig
import test_tee_core as tee_rig
from core_rig import S
from test_calibration_calframes import CAL_PERIOD_S, CalRig
from test_tee_core import PERIOD_US

from flopshot.core.calibration import END_LATE

PERIOD_S = PERIOD_US / 1e6


def set_delay(monkeypatch: pytest.MonkeyPatch, delay_s: float) -> None:
    """The images of the rig come this time after their camera triggers (all kinds)."""
    monkeypatch.setattr(tee_rig, "DELAY_S", delay_s)
    monkeypatch.setattr(calframes_rig, "DELAY_S", delay_s)


def next_run(t: CalRig, seconds: float = 0.6) -> None:
    """The controller starts the watch frames again after the frames of a command."""
    t.state(gate="closed", watch=True)
    t.watch_start(t.rig.clock.now_ns() / 1e9 + 0.1)
    t.watch_frames(seconds)
    t.now = t.rig.clock.now_ns() / 1e9


def calibrate(t: CalRig, cal: int) -> None:
    """A complete command, number ``cal``."""
    t.run()
    first = t.start(cal)
    for k in range(8):
        t.frame(k, first + k * CAL_PERIOD_S, cal=cal)
    t.end(cal=cal)
    t.wait(1.1)


@pytest.mark.parametrize(("before_ms", "after_ms"), [(70, 60), (60, 70)])
def test_a_camera_delay_that_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, before_ms: int, after_ms: int
) -> None:
    """A delay of more than one watch period (52.6 ms) comes only from the calibration frames.
    After a change of the delay, with new watch frames, each session calibration is correct."""
    set_delay(monkeypatch, before_ms / 1e3)
    t = CalRig(tmp_path, monkeypatch)
    calibrate(t, 1)
    assert t.calibration_record(1)["status"] == "ok"
    set_delay(monkeypatch, after_ms / 1e3)
    for cal in (2, 3, 4):
        next_run(t)
        calibrate(t, cal)
        rec = t.calibration_record(cal)
        assert (rec["status"], rec["error"]) == ("ok", None)
        delays = {f["frame_delay_ms"] for c in "ab" for f in rec["cameras"][c]["frames"]}
        assert all(d == pytest.approx(after_ms, abs=0.01) for d in delays)
    frames = list(range(8))
    assert t.solves == [(n, frames, frames) for n in (1, 2, 3, 4)]


def one_frame(t: CalRig, cal: int) -> float:
    """A command that ends after frame 0: one image does not show the delay."""
    t.run()
    first = t.start(cal)
    t.frame(0, first, cal=cal)
    t.end(1, END_LATE, cal=cal)
    t.wait(1.1)
    return first


def known(t: CalRig, camera: str = "a") -> float | None:
    """The camera delay (ms) that the next command starts with."""
    delay = t.core.tee._cal_known_delay(camera)  # type: ignore[arg-type]
    return None if delay is None else round(delay / 1e6, 2)


def test_an_old_delay_and_one_image_give_the_cause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The delay becomes one watch period shorter: the watch frames cannot show that. The images
    came: the message tells the times. The old value is deleted."""
    set_delay(monkeypatch, 0.070 + PERIOD_S)
    t = CalRig(tmp_path, monkeypatch)
    calibrate(t, 1)
    t.solves.clear()
    set_delay(monkeypatch, 0.070)
    next_run(t)
    assert known(t) == 122.63
    feeds = t.w.count("feed")
    one_frame(t, 2)
    assert t.w.count("feed") == feeds  # the old value does not give the image to the tee watcher
    text = "camera A came, but not at the expected time: 70.0 ms after the camera trigger, not 122"
    t.failed(text)
    assert "no frame of camera" not in t.text()
    rec = t.calibration_record(2)
    assert text in rec["cameras"]["a"]["frames"][0]["error"]
    assert known(t) is None and known(t, "b") is None
    next_run(t)
    one_frame(t, 3)
    t.failed("an image of camera A came, but the camera delay is not known")
    next_run(t)
    calibrate(t, 4)
    assert t.calibration_record(4)["status"] == "ok" and known(t) == 70.0


@pytest.mark.parametrize("watch_s", [0.06, 0.6])
def test_a_delay_that_does_not_agree_with_the_watch_frames_is_old(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, watch_s: float
) -> None:
    """The stored delay is 60 ms, the camera needs 70 ms, and frame 0 is the only frame. The
    image of the last watch frame comes 61 ms after the trigger of frame 0: with the old value it
    is at the place of frame 0. It does not go to the solver. One watch image is sufficient."""
    set_delay(monkeypatch, 0.060)
    t = CalRig(tmp_path, monkeypatch)
    calibrate(t, 1)
    t.solves.clear()
    set_delay(monkeypatch, 0.070)
    next_run(t, watch_s)
    assert known(t) is None
    t.run()
    t.frame_i += 1
    first = t.start(2)
    for camera in "ab":
        t.push(camera, t.last_watch_s() + 0.070, np.zeros((100, 160), dtype=np.uint8))
    t.frame(0, first, cal=2)
    t.end(1, END_LATE, cal=2)
    t.wait(1.1)
    t.failed("the camera delay is not known")


def test_a_stored_delay_and_one_image(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The stored value agrees with the watch frames: the one frame can be used."""
    set_delay(monkeypatch, 0.070)
    t = CalRig(tmp_path, monkeypatch)
    calibrate(t, 1)
    next_run(t)
    assert known(t) == 70.0
    one_frame(t, 2)
    assert t.solves[1:] == [(2, [0], [0])]


def test_a_changed_control_deletes_the_delay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only of the camera whose settings changed; also a watch run from before does not count.
    The next command measures it."""
    set_delay(monkeypatch, 0.070)
    t = CalRig(tmp_path, monkeypatch)
    settings = t.core.controls.settings
    settings["a"], settings["b"] = {"exposure": -7}, {"exposure": -7}
    t.core.write_camera_settings()
    calibrate(t, 1)
    t.core.write_camera_settings()  # no change
    assert known(t) == known(t, "b") == 70.0
    settings["a"] = {"exposure": -8}
    t.core.write_camera_settings()
    assert known(t) is None and known(t, "b") == 70.0
    set_delay(monkeypatch, 0.030)
    next_run(t)
    assert known(t) == 30.0
    settings["a"] = {"exposure": -9}
    t.core.write_camera_settings()
    assert known(t) is None
    calibrate(t, 2)
    assert t.calibration_record(2)["status"] == "ok"
    assert known(t) == known(t, "b") == 30.0


def test_the_newer_of_the_stored_delays_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The delay of the calibration frames, and the delay of the shot records."""
    set_delay(monkeypatch, 0.070)
    t = CalRig(tmp_path, monkeypatch)
    calibrate(t, 1)
    t.core.tee.runs.clear()
    now = t.core.now_ns()
    t.core.tee._delays["a"].append(65 * S // 1000)
    t.core.tee._shot_delay_ns["a"] = now - 10 * S
    assert known(t) == 70.0
    t.core.tee._shot_delay_ns["a"] = now + 1
    assert known(t) == 65.0


def test_the_images_correct_a_wrong_delay_of_the_watch_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The delay counts from the start of the frames, but it is 40 ms and the images come after
    30 ms: no image is in the first window. The image of frame 1 is lost, so the correct value
    comes with frame 2, when the time limit of frame 0 ended: its image is still in the ring."""
    t = CalRig(tmp_path, monkeypatch)
    t.run()
    first = t.start()
    cal = t.core.tee._cal
    assert cal is not None
    for camera in t.core.tee._delays:
        cal.delay[camera] = 40e6
    t.frame(0, first)
    t.wait(0.3)
    run = t.cal._run
    assert run is not None and run.slots[0].closed == {"a", "b"}
    for k in range(1, 8):
        t.frame(k, first + k * CAL_PERIOD_S, cameras="" if k == 1 else "ab")
    t.end()
    t.wait(1.1)
    came = [0, *range(2, 8)]
    assert t.solves == [(1, came, came)]
