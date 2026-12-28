"""The session calibration with the calibration frames of the controller in stream mode (issues #79
and #527, protocol 6; controller link section 11) without threads: the tee rig of
``test_tee_core.py``, records and stream frames with the times of the controller. The calibration
frames are 255 ms apart, the stream frames 8 ms, and the 8 flashes of a sequence are in three
stream frames, as in the trial with the real cameras. The fake detector sees a still ball, so only
the lock of the state "session calibration" stops ``ball present``."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import core_set
import numpy as np
import pytest
from core_rig import BOOT, Rig, S, make_hello, relation, reply
from live_calibration_rig import changed_camera_result
from test_calibration_integration import _write_test_fixture
from test_core_safety import is_arm_command
from test_tee_core import TeeRig

from flopshot.calibration.store import save_camera_calibration
from flopshot.cameras.service import CameraEvent
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.calibration import (
    CAL_FRAMES,
    CAL_FRAMES_MIN,
    NEEDS_STREAM,
    CalibrationManager,
)
from flopshot.link.client import ControllerRestart, LinkDisconnected, LinkReady, RequestTimeout
from flopshot.link.protocol import dumps_record
from flopshot.synth.arrangement import Arrangement, place
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import exact_result

CALFRAMES = "calframes 8"
SYNC, SYNC_BACK = "set camera_sync delay", "set camera_sync strobe"
CAL_PERIOD_S = 0.255
#: The stream frames of one calibration frame: the arrival after the camera trigger (s), and the
#: number of flashes in the exposure.
STREAM_S = 0.008
LIGHTS = {3: 2, 4: 5, 5: 1}
STREAM_FRAMES = 18
RUN = cmd.RunSessionCalibration(level_reference="mat")
BUDGET = "Refused: Only 3 more calibration frames are permitted in this 60 s (16 in each 60 s)."


def cal_image(camera: str, index: int) -> np.ndarray:
    """The brightest stream frame of calibration frame ``index`` (5 flashes): a flat image of the
    size of the camera calibration with its camera and its index."""
    image = np.full((800, 1280), 30, dtype=np.uint8)
    image[0, 0], image[0, 1] = 100 + index, ord(camera)
    return image


class CalRig(TeeRig):
    """Armed by the user, the tee watch on (stream mode: no watch frames). ``solves``: the solve
    jobs that the calibration manager started (without the solver): (number, marks of a, of b).
    ``lights``: which stream frames of a sequence have how many flashes."""

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch | None = None,
        proto: int = 6,
        arm: bool = True,
    ) -> None:
        super().__init__(tmp_path, mode="stream", proto=proto)
        self.lights = dict(LIGHTS)
        store = tmp_path / "calibrations"
        p = place(Arrangement(0.25, "toed"), 0.60)
        cam_cal = exact_result(synthetic_camera_calibration(p.rig, calibration_id="cam-exact"))
        save_camera_calibration(cam_cal, store, active=True)
        _write_test_fixture(store)
        self.cal = self.core.calibration = CalibrationManager(self.core, calibration_root=store)
        self.rig.link.replies[CALFRAMES] = reply("calframes", text="Calibration frames: 8, ...")
        self.solves: list[tuple[int, list[int], list[int]]] = []
        if monkeypatch is not None:
            monkeypatch.setattr(self.cal, "_submit_solve", self._solve)
        self.image: Callable[[str, int], np.ndarray] = cal_image
        self.now = 1.1
        self.enable()
        self.tick(1.1)
        if arm:
            self.arm()
            assert self.sent()[-1] == "ready 300"

    def _solve(self, given: Any, cam_cal: Any, number: int, created: Any) -> None:
        a, b = given.frames["a"], given.frames["b"]
        assert all(im[0, 1] == ord("a") for im in a) and all(im[0, 1] == ord("b") for im in b)
        marks = [[int(im[0, 0]) - 100 for im in images] for images in (a, b)]
        self.solves.append((number, marks[0], marks[1]))

    # ---------------------------------------------------------------- the controller

    def run(self) -> None:
        self.core.handle(RUN)
        self.rig.run_jobs()

    def record(self, t: str, **fields: Any) -> None:
        self.rig.feed([dumps_record({"t": t, **fields})])

    def start(self, cal: int = 1) -> float:
        """The ``cal`` start record. Returns the time (s) of frame 0."""
        first = self.now + 0.005
        self.record(
            "cal",
            ev="start",
            cal=cal,
            frames=8,
            start_us=round(first * 1e6),
            period_us=255_000,
            flash={"count": 8, "width_us": 40, "period_us": 1500},
        )
        return first

    def push(self, camera: str, t_s: float, image: np.ndarray) -> None:
        self.now = max(self.now, t_s)
        self.rig.clock.set_ns(round(self.now * S))
        self.rig.frame(camera, t_s, image=image)  # type: ignore[arg-type]

    def frame(
        self,
        k: int,
        trigger_s: float,
        cameras: str = "ab",
        flash: bool = True,
        cal: int = 1,
        dark: str = "",
    ) -> None:
        """Calibration frame ``k``: its record 14 ms after the trigger, the stream frames of
        ``cameras``, and a tick after the end of its time window. ``dark``: the cameras that see
        no light."""
        us = round(trigger_s * 1e6)
        error = "The two shutters were not open within shutter_timeout_us. No flash was given."
        sent = False
        for i in range(STREAM_FRAMES):
            at = trigger_s + i * STREAM_S
            if at >= trigger_s + 0.014 and not sent:
                sent = True
                self.now = max(self.now, at)
                self.rig.clock.set_ns(round(self.now * S))
                self.record(
                    "calframe",
                    cal=cal,
                    frame=k,
                    of=8,
                    camera_us=us,
                    flash_us=[us + 2200 + n * 1500 for n in range(8)] if flash else [],
                    flash_error=None if flash else error,
                    flags={"flashes_in_exposure": None},
                )
            for camera in cameras:
                flashes = self.lights.get(i, 0) if flash and camera not in dark else 0
                self.push(camera, at, self.stream_image(camera, k, flashes))
        self.wait(trigger_s + 0.17 - self.now)

    def stream_image(self, camera: str, k: int, flashes: int) -> np.ndarray:
        """5 flashes: ``image``. Fewer: the same image with less light."""
        image = self.image(camera, k)
        return image if flashes == 5 else (image * (flashes / 5.0)).astype(np.uint8)

    def frames(self, first: float, n: int = 8) -> None:
        for k in range(n):
            self.frame(k, first + k * CAL_PERIOD_S)

    def end(self, frames: int = 8, reason: str | None = None, cal: int = 1) -> None:
        self.record("cal", ev="end", cal=cal, frames=frames, complete=reason is None, reason=reason)
        self.rig.run_jobs()

    def wait(self, seconds: float) -> None:
        self.now += seconds
        self.tick(self.now)

    # ---------------------------------------------------------------- the results

    def number(self) -> int:
        """The ``calframes`` commands on the wire."""
        return self.sent().count(CALFRAMES)

    def folder(self, number: int = 1) -> Path:
        return self.rig.session.folder / "calibrations" / f"{number:04d}_calibration"

    def calibration_record(self, number: int = 1) -> dict[str, Any]:
        self.rig.written()
        return json.loads((self.folder(number) / "calibration.json").read_text("utf-8"))

    def text(self) -> str:
        return self.rig.of(out.CalibrationStatusEvent)[-1].text

    def failed(self, *parts: str) -> None:
        """It ended with a message and no solve job; nothing blocks the next one."""
        text = self.text()
        assert text in self.rig.messages("warning")
        assert "not done" in text and all(p in text for p in parts), text
        assert self.solves == [] and self.cal._run is None and not self.cal._pending_solves
        assert not self.core.arm.calibration_frames_out

    def synced(self) -> None:
        """``camera_sync`` is that of the session again, and the last command about it said so."""
        settings = self.core.controller_settings
        assert settings is not None and settings["camera_sync"] == "strobe"
        sync = [c for c in self.sent() if "camera_sync" in c]
        assert not sync or sync[-1] == SYNC_BACK
        assert not self.cal._sync_changed and self.cal._sync_job is None


ALL = (1, list(range(8)), list(range(8)))


@pytest.fixture
def t(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CalRig:
    return CalRig(tmp_path, monkeypatch)


# ====================================================================== the complete flow


def test_the_complete_flow(t: CalRig) -> None:
    arms = [c for c in t.sent() if is_arm_command(c)]
    t.run()
    assert t.sent()[-2:] == [SYNC, CALFRAMES]  # the command only after the answer
    assert t.cal.session_cal_active and t.core.tee_may_open() != ""
    assert "requested" in t.text()
    first = t.start()
    end_ns = t.core.arm.arm_end_ns
    t.frames(first)
    assert t.solves == []  # the end record did not come
    assert t.core.controller_settings["camera_sync"] == "delay"  # type: ignore[index]
    t.end()
    assert t.solves == [ALL]
    assert "the app calculates the result" in t.text()
    assert any("8 good pictures of each camera" in m for m in t.rig.messages("info"))
    t.wait(0.05)
    t.synced()
    # Only the one command: no arm, no extension, no ball gate.
    assert [c for c in t.sent() if is_arm_command(c)] == [*arms, CALFRAMES]
    assert t.core.arm.arm_end_ns == end_ns

    rec = t.calibration_record()
    assert rec["status"] == "ok" and rec["error"] is None
    for camera in ("a", "b"):
        frames = rec["cameras"][camera]["frames"]
        assert [f["frame"] for f in frames] == list(range(8))
        times = [round((first + k * CAL_PERIOD_S) * 1e6) for k in range(8)]
        assert [f["trigger_us"] for f in frames] == times
        assert all(f["status"] == "ok" and len(f["flash_us"]) == 8 for f in frames)
        assert all(f["frame_delay_ms"] == pytest.approx(32.0, abs=0.01) for f in frames)
        assert all(f["level"] == pytest.approx(30.0, abs=0.1) for f in frames)
        assert all(f["trigger_utc"] and f["frame_utc"] and f["file"] for f in frames)
    assert rec["settings"]["controller"]["camera_sync"] == "delay"  # as for the frames
    lines = (t.folder() / "link.txt").read_text("utf-8").splitlines()
    kinds = [(r["t"], r.get("ev")) for r in (json.loads(x[1:]) for x in lines)]
    assert kinds[-10:] == [("cal", "start"), *[("calframe", None)] * 8, ("cal", "end")]


def test_the_result_with_the_real_solver(tmp_path: Path) -> None:
    images = core_set.scene("fixture-room").images
    t = CalRig(tmp_path)
    t.image = lambda camera, k: images[camera]
    t.run()
    t.frames(t.start())
    t.end()
    scal = t.cal.session_calibration
    assert scal is not None and scal.status != "fail"
    assert scal.distance_m == pytest.approx(0.60, abs=0.01)
    assert t.cal.session_cal_active and not t.cal._pending_solves


def test_a_late_frame_moves_the_frames_after_it(t: CalRig) -> None:
    """``camera_us`` counts, not the planned time."""
    t.run()
    first = t.start()
    for k in range(8):
        t.frame(k, first + k * CAL_PERIOD_S + (0.06 if k >= 3 else 0.0))
    t.end()
    assert t.solves == [ALL]


def test_no_fixture_definition_still_gives_the_record(t: CalRig) -> None:
    t.cal.fixture_file().unlink()
    t.run()
    assert t.number() == 1
    assert any("no_fixture_definition" in m for m in t.rig.messages("warning"))
    t.frames(t.start())
    t.end()
    assert len(t.solves) == 1 and t.calibration_record()["fixture_id"] == ""


# ====================================================================== the ball gate


def test_an_open_gate_closes_first(t: CalRig) -> None:
    t.state(gate="open", watch=False)
    t.run()
    assert "ball absent" in t.sent()
    t.wait(0.1)
    assert t.number() == 0  # the ack is not the closed gate
    t.state(gate="closed", watch=False)
    t.wait(0.05)
    assert t.number() == 1


def test_a_gate_that_does_not_close_ends_the_calibration(t: CalRig) -> None:
    t.state(gate="open", watch=False)
    t.run()
    t.wait(2.9)
    assert t.cal._run is not None
    t.wait(0.2)
    t.failed("the ball gate did not close")
    assert t.number() == 0 and t.calibration_record()["status"] == "failed"
    t.state(gate="closed", watch=False)
    t.wait(1.0)
    assert t.number() == 0  # nothing goes later
    t.run()
    assert t.number() == 1


# ====================================================================== the pictures


@pytest.mark.parametrize("lights", [{4: 5, 5: 3}, {3: 1, 4: 5, 5: 2}, {4: 5}, {0: 5}, {13: 5}])
def test_the_brightest_frame_of_each_sequence(t: CalRig, lights: dict[int, int]) -> None:
    """The flashes are in one, two or three stream frames, soon or late after the trigger."""
    t.lights = lights
    t.run()
    t.frames(t.start())
    t.end()
    assert t.solves == [ALL]
    frames = t.calibration_record()["cameras"]["b"]["frames"]
    at = next(i for i, n in lights.items() if n == 5) * STREAM_S * 1000
    assert all(f["frame_delay_ms"] == pytest.approx(at, abs=0.01) for f in frames)


def test_the_cameras_can_have_different_pictures(t: CalRig) -> None:
    """Frame 2 has no flash, camera B has no frame for 5 and no light for 6. The fixture does not
    move: each camera keeps its own good pictures."""
    t.run()
    first = t.start()
    for k in range(8):
        cameras, dark = "a" if k == 5 else "ab", "b" if k == 6 else ""
        t.frame(k, first + k * CAL_PERIOD_S, cameras=cameras, flash=k != 2, dark=dark)
    t.end()
    assert t.solves == [(1, [0, 1, 3, 4, 5, 6, 7], [0, 1, 3, 4, 7])]
    rec = t.calibration_record()
    assert rec["status"] == "partial"
    assert "Good pictures: 7 of 8 of camera A, 5 of 8 of camera B." in rec["error"]
    a, b = rec["cameras"]["a"]["frames"], rec["cameras"]["b"]["frames"]
    assert [f["status"] for f in b] == [
        "ok",
        "ok",
        "missing",
        "ok",
        "ok",
        "missing",
        "missing",
        "ok",
    ]
    assert a[2]["flash_us"] == [] and "No flash was given" in a[2]["error"]
    assert b[5]["error"] == "no frame of camera B"
    assert "no frame of camera B has the light of the flashes" in b[6]["error"]
    assert any("7 of 8 of camera A" in m for m in t.rig.messages("warning"))


@pytest.mark.parametrize("good", [CAL_FRAMES_MIN, CAL_FRAMES_MIN - 1])
def test_the_fewest_good_pictures(t: CalRig, good: int) -> None:
    t.run()
    first = t.start()
    for k in range(8):
        t.frame(k, first + k * CAL_PERIOD_S, dark="" if k < good else "b")
    t.end()
    if good == CAL_FRAMES_MIN:
        assert t.solves == [(1, list(range(8)), list(range(good)))]
        return
    t.failed(
        "Good pictures: 8 of 8 of camera A, 3 of 8 of camera B.",
        "Each camera needs 4 or more.",
        "Look at the lenses",
    )
    t.wait(0.05)
    t.synced()


def test_a_camera_with_no_light(t: CalRig) -> None:
    """Also with a change of the level that is too small for a flash."""
    t.run()
    first = t.start()
    base = t.image
    t.image = lambda camera, k: base(camera, k) if camera == "a" else base(camera, k) // 12
    t.frames(first)
    t.end()
    t.failed("0 of 8 of camera B", "Frame 0: no frame of camera B has the light", "3 are necessary")
    rec = t.calibration_record()
    assert rec["status"] == "partial" and rec["cameras"]["b"]["status"] == "missing"


def test_the_last_pictures_come_after_the_end_record(t: CalRig) -> None:
    t.run()
    first = t.start()
    t.frames(first, 7)
    last = first + 7 * CAL_PERIOD_S
    us = round(last * 1e6)
    t.now = last + 0.014
    t.rig.clock.set_ns(round(t.now * S))
    flash_us = [us + 2200 + n * 1500 for n in range(8)]
    t.record("calframe", cal=1, frame=7, of=8, camera_us=us, flash_us=flash_us, flags={})
    t.end()
    assert t.solves == []
    for i in range(STREAM_FRAMES):
        for camera in "ab":
            image = t.stream_image(camera, 7, LIGHTS.get(i, 0))
            t.push(camera, last + i * STREAM_S, image)
        t.core.tick()
    assert t.solves == []  # the margin for a late frame
    t.wait(0.04)
    assert t.solves == [ALL]


# ====================================================================== camera_sync


def test_a_session_with_delay_needs_no_change(t: CalRig) -> None:
    for settings in (t.core.session_settings, t.core.controller_settings):
        assert settings is not None
        settings["camera_sync"] = "delay"
    t.run()
    t.frames(t.start())
    t.end()
    t.wait(0.1)
    assert t.solves == [ALL] and not [c for c in t.sent() if "camera_sync" in c]


@pytest.mark.parametrize("answer", ["refused", "lost"])
def test_camera_sync_that_cannot_be_set(t: CalRig, answer: str) -> None:
    """No calibration frames. After a lost answer the controller can have the value: the app sets
    it back in each case."""
    t.rig.link.replies[SYNC] = (
        reply("set", ok=False, text="Refused: no.") if answer == "refused" else RequestTimeout("no")
    )
    t.run()
    t.failed("camera_sync could not be set to delay")
    t.wait(0.05)
    assert t.number() == 0 and t.sent()[-2:] == [SYNC, SYNC_BACK]
    t.synced()


def test_no_answer_for_camera_sync_in_the_time_limit(t: CalRig) -> None:
    t.core.handle(RUN)
    assert t.cal._run is not None and t.cal._run.phase == "sync"
    t.now += 5.1
    t.rig.clock.set_ns(round(t.now * S))
    t.core.tick()
    t.failed("did not set camera_sync to delay in 5 s")
    t.rig.run_jobs()  # the job goes late: its value is set back
    t.wait(0.05)
    assert t.number() == 0 and t.sent()[-2:] == [SYNC, SYNC_BACK]
    t.synced()


def test_camera_sync_that_is_not_set_back(t: CalRig) -> None:
    """Three tries, one warning, and again when the link is ready again. The session value does
    not change."""
    t.rig.link.replies[SYNC_BACK] = RequestTimeout("no ack")
    t.run()
    t.frames(t.start())
    t.end()
    for _ in range(6):
        t.wait(0.05)
    assert t.solves == [ALL] and t.sent().count(SYNC_BACK) == 3
    warnings = [m for m in t.rig.messages("warning") if "camera_sync back to strobe" in m]
    assert len(warnings) == 1
    assert t.core.session_settings["camera_sync"] == "strobe"  # type: ignore[index]
    del t.rig.link.replies[SYNC_BACK]
    _lost_and_back(t)
    t.wait(0.05)
    assert t.sent().count(SYNC_BACK) == 4
    t.synced()


def test_a_value_of_the_user_during_the_frames_stays(t: CalRig) -> None:
    """``camera_sync`` goes back to the session value of the end, not of the start."""
    t.run()
    t.frames(t.start())
    assert t.core.session_settings is not None
    t.core.session_settings["camera_sync"] = "delay"
    t.end()
    t.wait(0.1)
    assert t.solves == [ALL] and SYNC_BACK not in t.sent() and not t.cal._sync_changed


def test_camera_sync_that_is_not_known(t: CalRig) -> None:
    assert t.core.session_settings is not None
    del t.core.session_settings["camera_sync"]
    t.run()
    assert "does not know the controller setting camera_sync" in t.text()
    assert t.cal._run is None and SYNC not in t.sent()


# ====================================================================== partial results


def test_a_record_that_does_not_come(t: CalRig) -> None:
    t.run()
    first = t.start()
    came = [0, 1, 2, 4, 5, 6, 7]
    for k in came:
        t.frame(k, first + k * CAL_PERIOD_S)
    t.end()
    assert t.solves == [(1, came, came)]
    missing = t.calibration_record()["cameras"]["a"]["frames"][3]
    assert missing["status"] == "missing" and missing["trigger_us"] is None


def test_an_early_end_with_a_reason_uses_the_frames_that_came(t: CalRig) -> None:
    t.run()
    t.frames(t.start(), 5)
    t.end(5, "A calibration frame was more than 62500 us late.")
    assert t.solves == []  # the record of a stop or a fault can follow
    t.wait(0.3)
    assert t.solves == [(1, list(range(5)), list(range(5)))]
    rec = t.calibration_record()
    assert rec["status"] == "partial" and "62500 us late" in rec["error"]


def test_no_frame_with_a_flash_gives_no_result(t: CalRig) -> None:
    t.run()
    t.frame(0, t.start(), flash=False)
    t.end(1, "The strobe module refused the calibration flashes.")
    t.wait(0.3)
    t.failed("the strobe module refused the calibration flashes")
    rec = t.calibration_record()
    assert rec["status"] == "failed" and rec["cameras"]["a"]["frames"][0]["status"] == "missing"
    assert t.cal.session_cal_active  # the fixture is still there: the gate stays locked


def test_no_end_record_uses_the_frames_at_the_time_limit(t: CalRig) -> None:
    t.run()
    t.frames(t.start())
    t.wait(1.0)
    assert t.solves == [] and t.cal._run is not None
    t.wait(3.0)
    assert t.solves == [ALL]
    assert "time limit" in t.calibration_record()["error"]


# ====================================================================== it does not start


def test_no_start_record(t: CalRig) -> None:
    t.run()
    t.wait(1.9)
    assert t.cal._run is not None
    t.wait(0.2)
    t.failed("did not start the calibration frames")
    t.start()  # too late: nobody takes the frames
    assert t.cal._run is None
    t.run()
    assert t.number() == 2


def queue_command(t: CalRig) -> None:
    """The user starts a session calibration: ``camera_sync`` is set, and the command for the
    frames waits in the queue."""
    t.core.handle(RUN)
    for done in t.rig.link_jobs.run():
        t.core.handle(done)
    assert t.cal._run is not None and t.cal._run.phase == "asked"


def test_a_queued_command_does_not_go_after_the_time_limit(t: CalRig) -> None:
    queue_command(t)
    assert [tag for tag, *_ in t.rig.arm_jobs.queued] == ["cal_frames"]
    t.now += 2.1
    t.rig.clock.set_ns(round(t.now * S))
    t.core.tick()
    t.failed("did not start")
    assert t.rig.arm_jobs.queued == []
    t.rig.run_jobs()
    assert t.number() == 0


def test_the_controller_refuses(t: CalRig) -> None:
    t.rig.link.replies[CALFRAMES] = reply("calframes", ok=False, text=BUDGET)
    t.run()
    t.failed(BUDGET)
    assert t.calibration_record()["status"] == "failed"
    t.rig.link.replies[CALFRAMES] = reply("calframes")
    t.run()
    assert t.number() == 2 and t.cal._run is not None


def test_a_lost_answer_does_not_end_it_and_nothing_goes_again(t: CalRig) -> None:
    t.rig.link.replies[CALFRAMES] = RequestTimeout("no ack")
    t.run()
    assert t.cal._run is not None
    t.frames(t.start())
    t.end()
    assert t.solves == [ALL] and t.number() == 1
    assert t.core.arm.state == "armed" and not t.core.arm.unconfirmed


def test_an_end_record_without_a_start_record(t: CalRig) -> None:
    t.run()
    t.end(0, "The sequencer was not in READY with the closed ball gate.")
    t.failed("the sequencer was not in READY")


REFUSALS = {
    "not armed": "the strobe is not armed. Arm the strobe (Ready key) with the tee watch on",
    "other arm": "the app did not start this arm",
    "tee watch off": "the tee watch does not operate",
    "trigger mode": "the session calibration needs the two cameras in the stream mode",
    "record": "a shot record is in progress",
}


@pytest.mark.parametrize("why", REFUSALS)
def test_a_refusal_before_the_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    t = CalRig(tmp_path, monkeypatch, arm=False)
    if why == "tee watch off":
        t.core.handle(cmd.SetTeeWatch(False, t.core.tee.config))
        t.rig.run_jobs()
    if why == "other arm":
        t.state(gate="closed", watch=False)
    elif why != "not armed":
        t.arm()
    if why == "trigger mode":
        t.core.session_camera_modes["b"] = "trigger"
    if why == "record":
        monkeypatch.setattr(t.core, "record_in_progress", lambda: True)
    t.run()
    assert t.text().startswith("Session calibration not started: ")
    assert REFUSALS[why] in t.text()
    assert t.number() == 0 and not t.cal.session_cal_active and t.cal._run is None
    assert SYNC not in t.sent()
    assert not (t.rig.session.folder / "calibrations").exists()


def test_a_session_in_trigger_mode_is_refused_first(tmp_path: Path) -> None:
    """The user reads about the camera mode before the strobe is armed, not after it."""
    t = CalRig(tmp_path, arm=False)
    t.core.session_camera_modes.update(a="trigger", b="trigger")
    t.run()
    assert NEEDS_STREAM[1:] in t.text() and "--camera-mode trigger" in t.text()


@pytest.mark.parametrize("arm", [True, False])
def test_an_old_controller_is_refused(tmp_path: Path, arm: bool) -> None:
    t = CalRig(tmp_path, proto=5, arm=arm)
    before = t.sent()
    t.run()
    assert "the session calibration needs the controller firmware 0.8.0 or later" in t.text()
    assert t.sent() == before and t.cal._run is None and not t.cal.session_cal_active


def test_a_disk_error_leaves_the_gate_as_it_was(t: CalRig, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail() -> int:
        raise OSError("no space")

    monkeypatch.setattr(t.rig.session, "allocate_calibration", fail)
    t.run()
    assert not t.cal.session_cal_active and t.number() == 0 and t.cal._run is None


def test_a_second_calibration_during_the_frames_is_refused(t: CalRig) -> None:
    t.run()
    t.run()
    assert "is in progress" in t.text() and t.number() == 1
    t.core.handle(cmd.SetSessionCalibrationState(True))
    t.frames(t.start())
    t.end()
    assert t.solves == [ALL]


def test_a_second_calibration_after_the_first(t: CalRig) -> None:
    t.run()
    first = t.start()
    t.frames(first)
    t.end()
    t.run()
    assert t.number() == 2
    again = max(first + 8 * CAL_PERIOD_S, t.now + 0.005)
    t.record("cal", ev="start", cal=2, frames=8, start_us=round(again * 1e6), period_us=255_000)
    for k in range(8):
        t.frame(k, again + k * CAL_PERIOD_S, cal=2)
    t.end(cal=2)
    assert t.solves == [ALL, (2, *ALL[1:])]


# ====================================================================== an end during the frames


def _stop(t: CalRig) -> None:
    t.core.handle(cmd.Stop())


def _fault(t: CalRig) -> None:
    t.record("fault", text="FAULT: The bank voltage is low.")


def _lost(t: CalRig) -> None:
    t.core.handle(LinkDisconnected(t.rig.clock.now_ns(), "sim", "unplugged"))


def _no_answer(t: CalRig) -> None:
    """The link client closes the port itself (issue #426)."""
    now = t.rig.clock.now_ns()
    t.core.handle(LinkDisconnected(now, "sim", "the controller does not answer", no_answer=True))


def _lost_and_back(t: CalRig) -> None:
    _lost(t)
    now = t.rig.clock.now_ns()
    t.core.handle(LinkReady(now, make_hello(BOOT, "0.8.0", 6), relation(BOOT, 0, now)))


def _restart(t: CalRig) -> None:
    now = t.rig.clock.now_ns()
    t.core.handle(ControllerRestart(now, BOOT, 9, make_hello(9, "0.8.0", 6), 1))


def _arm_end(t: CalRig) -> None:
    reason = "The strobe is disarmed (the arm time ended, or a disarm occurred)."
    if t.cal._run is not None and t.cal._run.phase == "frames":
        t.end(3, reason)
    t.record("state", state="idle", reason=reason, fault=False)


ENDS = {
    "stop": (_stop, "Stop"),
    "fault": (_fault, "a fault occurred"),
    "lost link": (_lost, "the link to the controller was lost"),
    "no answer": (_no_answer, "the link to the controller was lost"),
    "lost link, back": (_lost_and_back, "the link to the controller was lost"),
    "restart": (_restart, "the controller restarted"),
    "arm end": (_arm_end, "the strobe is"),
}


@pytest.mark.parametrize("phase", ["sync", "queue", "asked", "frames"])
@pytest.mark.parametrize("why", ENDS)
def test_the_end_of_the_arm_ends_the_calibration(t: CalRig, why: str, phase: str) -> None:
    """Nothing goes to the controller for it, and the frames that came are not solved."""
    do, text = ENDS[why]
    sent = 0 if phase in ("sync", "queue") else 1
    if phase == "sync":
        t.core.handle(RUN)
    else:
        queue_command(t)
    if phase in ("asked", "frames"):
        t.rig.run_jobs()
    if phase == "frames":
        t.frames(t.start(), 3)
    do(t)
    t.wait(0.05)
    t.wait(0.3)
    t.failed(text)
    after = t.sent()[t.sent().index("ready 300") + 1 :]
    assert [c for c in after if is_arm_command(c)] == [CALFRAMES] * sent
    rec = t.calibration_record()
    assert rec["status"] == ("partial" if phase == "frames" else "failed")
    assert len(rec["cameras"]["a"]["frames"]) == (3 if phase == "frames" else 0)
    assert t.cal.session_cal_active
    t.wait(5.0)
    assert t.number() == sent
    if "lost" in why and "back" not in why or why == "no answer":
        now = t.rig.clock.now_ns()
        t.core.handle(LinkReady(now, make_hello(BOOT, "0.8.0", 6), relation(BOOT, 0, now)))
        t.wait(0.05)
    t.synced()


def test_the_user_leaves_the_state(t: CalRig) -> None:
    t.run()
    t.frames(t.start(), 3)
    t.core.handle(cmd.SetSessionCalibrationState(False))
    assert not t.cal.session_cal_active and t.solves == [] and t.cal._run is None
    assert any("the user ended the state" in m for m in t.rig.messages("warning"))
    t.wait(0.05)
    t.synced()
    t.frame(3, t.now)
    t.end()
    assert t.solves == []


def test_leaving_the_state_drops_the_queued_command(t: CalRig) -> None:
    queue_command(t)
    t.core.handle(cmd.SetSessionCalibrationState(False))
    t.rig.run_jobs()
    assert t.number() == 0


def test_stop_after_all_the_frames_keeps_the_result(t: CalRig) -> None:
    t.run()
    t.frames(t.start())
    t.end()
    _stop(t)
    t.rig.run_jobs()
    assert t.solves == [ALL]


def test_the_session_end_during_the_frames(t: CalRig) -> None:
    t.run()
    t.frames(t.start(), 2)
    t.core.handle(cmd.EndSession())
    assert t.solves == [] and t.cal._run is None
    assert t.sent()[-3:] == ["stop", SYNC_BACK, "stop"]  # stop goes first, and is the last one
    rec = t.calibration_record()
    assert rec["status"] == "partial" and "the session ended" in rec["error"]


def test_an_error_in_the_flow_ends_it(t: CalRig, monkeypatch: pytest.MonkeyPatch) -> None:
    t.run()
    monkeypatch.setattr(t.cal, "_take_frames", lambda *a: 1 / 0)
    t.start()
    t.wait(0.05)
    assert t.cal._run is None and not t.cal._pending_solves
    assert any("ZeroDivisionError" in m for m in t.rig.messages("error"))
    t.wait(0.05)
    t.synced()


# ============================================ the live analysis and the cameras (#411, #422)


class LiveRig(CalRig):
    """The real solver with the images of a fixture, and two connected cameras (path "usb-a",
    "usb-b"). ``changed``: the calls of ``Core.live_calibration_changed``."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        super().__init__(tmp_path)
        images = core_set.scene("fixture-room").images
        self.image = lambda camera, k: images[camera]
        self.changed: list[bool] = []
        monkeypatch.setattr(
            self.core,
            "live_calibration_changed",
            lambda: self.changed.append(self.cal.live_camera_state().solving),
        )
        for c in ("a", "b"):
            settings = {**(self.rig.frames.settings(c) or {}), "rotation": 0}
            detail = {"device": {"name": c, "path": f"usb-{c}"}, "settings": settings}
            self.core.handle(CameraEvent(c, "connected", 5, f"Camera {c}.", detail))
        assert self.cal.camera_result is not None
        self.first = self.cal.camera_result
        self.second = changed_camera_result(self.first)

    def calibrated(self) -> str:
        self.run()
        self.frames(self.start())
        self.end()
        scal = self.cal.session_calibration
        assert scal is not None and scal.calibration_id == self.first.calibration_id
        self.changed.clear()
        return str(scal.session_calibration_id)

    def select(self, result: Any) -> None:
        save_camera_calibration(result, self.cal.calibration_root, active=True)
        self.core.handle(cmd.ReloadCameraCalibration())

    def result(self) -> dict[str, Any]:
        """The result file of the session calibration that applies."""
        scal = self.cal.session_calibration
        assert scal is not None and scal.status != "fail"
        folder = self.rig.session.folder / "calibrations"
        return json.loads((folder / f"{scal.session_calibration_id}.json").read_text("utf-8"))


@pytest.fixture
def lt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> LiveRig:
    return LiveRig(tmp_path, monkeypatch)


def test_the_record_has_the_device_of_the_last_connect(lt: LiveRig) -> None:
    settings = {**(lt.rig.frames.settings("b") or {}), "rotation": 0}
    detail = {"device": {"name": "b", "path": "usb-c"}, "settings": settings}
    lt.core.handle(CameraEvent("b", "connected", 6, "Camera b.", detail))
    lt.calibrated()
    cameras = lt.calibration_record()["cameras"]
    assert [cameras[c]["device"]["path"] for c in ("a", "b")] == ["usb-a", "usb-c"]
    assert lt.cal.live_camera_state().sizes == {"a": (1280, 800), "b": (1280, 800)}


def test_the_calibration_frames_are_solved_again_with_a_new_camera_calibration(
    lt: LiveRig,
) -> None:
    old = lt.calibrated()
    lt.select(lt.second)
    lt.rig.run_jobs()
    again = lt.result()
    assert again["calibration_id"] == lt.second.calibration_id
    assert again["solved_again"]["session_calibration_id"] == old
    assert again["solved_again"]["frames_calibration_number"] == 1
    assert lt.number() == 1  # no second command


def test_a_new_camera_calibration_during_the_frames(lt: LiveRig) -> None:
    """The frames use it. No repeated solve of the earlier session calibration runs beside it."""
    lt.calibrated()
    lt.run()
    lt.select(lt.second)
    assert lt.cal.live_camera_state().solving and not lt.cal._solve_inputs
    assert any("is in work" in m for m in lt.rig.messages("info"))
    lt.rig.run_jobs()
    first = lt.now + 0.3
    lt.record("cal", ev="start", cal=2, frames=8, start_us=round(first * 1e6), period_us=255_000)
    for k in range(8):
        lt.frame(k, first + k * CAL_PERIOD_S, cal=2)
    lt.end(cal=2)
    result = lt.result()
    assert result["calibration_id"] == lt.second.calibration_id
    assert result["calibration_number"] == 2 and "solved_again" not in result
    assert lt.changed[-1] is False and not lt.cal.live_camera_state().solving


def test_a_new_camera_calibration_and_frames_that_end_with_stop(lt: LiveRig) -> None:
    """The command selects the camera calibration and starts the frames; ``stop`` ends them. As
    after a refusal, the earlier session calibration is solved again; the new frames are not."""
    old = lt.calibrated()
    save_camera_calibration(lt.second, lt.cal.calibration_root)
    lt.core.handle(cmd.RunSessionCalibration(camera_calibration_id=lt.second.calibration_id))
    lt.rig.run_jobs()
    assert lt.number() == 2 and lt.changed == [True] and not lt.cal._solve_inputs
    _stop(lt)
    lt.wait(0.05)
    assert lt.cal._run is None and "not done" in " ".join(lt.rig.messages("warning"))
    result = lt.result()
    assert result["calibration_id"] == lt.second.calibration_id
    assert result["solved_again"]["session_calibration_id"] == old
    assert result["solved_again"]["frames_calibration_number"] == 1
    assert lt.changed[-1] is False


# ====================================================================== the event


def test_the_last_text_stays_when_the_controller_changes(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.core.calibration.publish("a message")
    rig.ready(1, proto=6)
    now = rig.clock.now_ns()
    rig.core.handle(ControllerRestart(now, 1, 2, make_hello(2, "0.8.0", 6), 1))
    n = len(rig.of(out.CalibrationStatusEvent))
    rig.core.handle(LinkDisconnected(now, "sim", "unplugged"))
    events = rig.of(out.CalibrationStatusEvent)
    assert len(events) == n + 1 and events[-1].text == "a message"


def test_the_number_of_frames_is_the_decision_of_the_owner() -> None:
    assert CAL_FRAMES == 8
