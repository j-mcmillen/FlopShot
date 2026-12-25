"""The session calibration with the calibration frames of the controller (issue #79, protocol 6;
controller link section 11) without threads: the tee rig of ``test_tee_core.py``, records and
camera frames with the times of the controller (the frames are 255 ms apart, the camera delay is
30 ms; ``CalRig.gap_s``: the time from the last watch trigger to frame 0). The fake detector sees a
still ball, so only the lock of the state "session calibration" stops ``ball present``."""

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
from test_tee_core import DELAY_S, PERIOD_US, TeeRig

from flopshot.calibration.store import save_camera_calibration
from flopshot.cameras.interface import Frame
from flopshot.cameras.service import CameraEvent
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.calibration import CAL_FRAMES, CalibrationManager
from flopshot.link.client import ControllerRestart, LinkDisconnected, LinkReady, RequestTimeout
from flopshot.link.protocol import dumps_record
from flopshot.synth.arrangement import Arrangement, place
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import exact_result

CALFRAMES = "calframes 8"
CAL_PERIOD_S = 0.255
RUN = cmd.RunSessionCalibration(level_reference="mat")
BUDGET = "Refused: Only 3 more calibration frames are permitted in this 60 s (16 in each 60 s)."


def cal_image(camera: str, index: int) -> np.ndarray:
    """A frame of the size of the camera calibration with its camera and its index."""
    image = np.zeros((800, 1280), dtype=np.uint8)
    image[0, 0], image[0, 1] = 100 + index, ord(camera)
    return image


class CalRig(TeeRig):
    """Armed by the user, the tee watch on, the watch frames run. ``solves``: the solve jobs
    that the calibration manager started (without the solver): (number, marks of a, of b).
    ``gap_s``: the time from the last watch trigger to frame 0. The shortest one: 5 ms after the
    end of the watch frame. Later firmware waits one watch period."""

    gap_s = 0.009

    def __init__(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch | None = None,
        proto: int = 6,
        arm: bool = True,
    ) -> None:
        super().__init__(tmp_path, proto=proto)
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
            self.watch_start(2.0)
            self.state(gate="closed", watch=True)
            self.watch_frames(0.5)
            self.now = self.rig.clock.now_ns() / S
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

    def last_watch_s(self) -> float:
        return (self.start_us + (self.frame_i - 1) * PERIOD_US) / 1e6

    def start(self, cal: int = 1) -> float:
        """The records after the ``ack``: watch stop, state, cal start. Returns the time (s) of
        frame 0: ``gap_s`` after the camera trigger of the last watch frame."""
        first = self.last_watch_s() + self.gap_s
        self.now = max(self.now, first - 0.005)
        self.rig.clock.set_ns(round(self.now * S))
        self.watch_stop("calibration")
        self.state(gate="closed", watch=False)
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
        inside: bool = True,
    ) -> None:
        """Calibration frame ``k``: its record 14 ms after the trigger, its images after 30 ms."""
        us = round(trigger_s * 1e6)
        self.now = max(self.now, trigger_s + 0.014)
        self.rig.clock.set_ns(round(self.now * S))
        self.record(
            "calframe",
            cal=cal,
            frame=k,
            of=8,
            camera_us=us,
            flash_us=[us + 2200 + i * 1500 for i in range(8)] if flash else [],
            flash_error=None if flash else "The shutters did not open in time.",
            flags={"flashes_in_exposure": inside and flash},
        )
        for camera in cameras:
            self.push(camera, trigger_s + DELAY_S, self.image(camera, k))
        self.rig.run_jobs()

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


ALL = (1, list(range(8)), list(range(8)))


@pytest.fixture
def t(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CalRig:
    return CalRig(tmp_path, monkeypatch)


# ====================================================================== the complete flow


def test_the_complete_flow(t: CalRig) -> None:
    arms = [c for c in t.sent() if is_arm_command(c)]
    t.run()
    assert t.number() == 1 and t.cal.session_cal_active and t.core.tee_may_open() != ""
    assert "requested" in t.text()
    first = t.start()
    end_ns = t.core.arm.arm_end_ns
    t.frames(first)
    assert t.solves == []  # the end record did not come
    t.end()
    assert t.solves == [ALL]
    assert "8 calibration frames" in t.text()
    assert any("8 calibration frames with calibration flashes" in m for m in t.rig.messages("info"))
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
        assert all(f["frame_delay_ms"] == pytest.approx(30.0, abs=0.01) for f in frames)
        assert all(f["trigger_utc"] and f["frame_utc"] and f["file"] for f in frames)
    lines = (t.folder() / "link.txt").read_text("utf-8").splitlines()
    kinds = [(r["t"], r.get("ev")) for r in (json.loads(x[1:]) for x in lines)]
    assert kinds[-10:] == [("cal", "start"), *[("calframe", None)] * 8, ("cal", "end")]
    assert ("watch", "stop") in kinds and ("state", None) in kinds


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


# ====================================================================== partial results


def test_frames_that_cannot_be_used(t: CalRig) -> None:
    """Frame 2 has no flash, frame 5 has no image of camera B: 6 pairs. The image of camera B
    of frame 6 does not go to frame 5."""
    t.run()
    first = t.start()
    for k in range(8):
        t.frame(k, first + k * CAL_PERIOD_S, cameras="a" if k == 5 else "ab", flash=k != 2)
    t.end()
    assert t.solves == [(1, [0, 1, 3, 4, 6, 7], [0, 1, 3, 4, 6, 7])]
    rec = t.calibration_record()
    assert rec["status"] == "partial" and "6 of 8" in rec["error"]
    a, b = rec["cameras"]["a"], rec["cameras"]["b"]
    assert a["status"] == "ok" and b["status"] == "partial"
    assert a["frames"][2]["flash_us"] == [] and b["frames"][5]["status"] == "missing"
    assert any("6 calibration frames" in m for m in t.rig.messages("warning"))


def test_the_last_image_that_does_not_come(t: CalRig) -> None:
    t.run()
    first = t.start()
    t.frames(first, 7)
    t.frame(7, first + 7 * CAL_PERIOD_S, cameras="b")
    t.end()
    assert t.solves == []
    t.wait(0.4)
    assert t.solves == [(1, list(range(7)), list(range(7)))]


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
    t.frames(t.start(), 3)
    t.end(3, "A calibration frame was more than 62500 us late.")
    assert t.solves == []  # the record of a stop or a fault can follow
    t.wait(0.3)
    assert t.solves == [(1, [0, 1, 2], [0, 1, 2])]
    rec = t.calibration_record()
    assert rec["status"] == "partial" and "62500 us late" in rec["error"]


def test_no_frame_with_a_flash_gives_no_result(t: CalRig) -> None:
    t.run()
    t.frame(0, t.start(), flash=False)
    t.end(1, "The strobe module refused the calibration flashes.")
    t.wait(0.3)
    t.failed("the strobe module refused the calibration flashes")
    rec = t.calibration_record()
    assert rec["status"] == "failed" and rec["cameras"]["a"]["frames"][0]["status"] == "ok"
    assert t.cal.session_cal_active  # the fixture is still there: the gate stays locked


def test_flashes_out_of_the_exposure_give_one_warning(t: CalRig) -> None:
    t.run()
    first = t.start()
    for k in range(8):
        t.frame(k, first + k * CAL_PERIOD_S, inside=k < 3)
    t.end()
    assert t.solves == [ALL]
    assert sum("not all in the camera exposure" in m for m in t.rig.messages("warning")) == 1


def test_no_end_record_uses_the_frames_at_the_time_limit(t: CalRig) -> None:
    t.run()
    t.frames(t.start())
    t.wait(1.0)
    assert t.solves == [] and t.cal._run is not None
    t.wait(3.0)
    assert t.solves == [ALL]
    assert "time limit" in t.calibration_record()["error"]


def test_the_times_of_the_images_must_agree(t: CalRig, monkeypatch: pytest.MonkeyPatch) -> None:
    """The second protection: the limits of the tee watcher are wrong (as before the
    correction: 0 ms for camera B), and the image of the last watch frame comes 1 ms after the
    camera trigger of frame 0. It is taken as frame 0, but it does not go to the solver."""
    tee = t.core.tee
    t.run()
    first = t.start()
    assert tee._cal is not None
    tee._cal.delay["b"], tee._cal.from_ns["b"] = 0.0, 0
    t.push("b", first + 0.001, cal_image("b", 90))
    t.frames(first)
    t.end()
    t.wait(1.0)
    assert t.solves == [(1, list(range(1, 8)), list(range(1, 8)))]
    rec = t.calibration_record()
    assert rec["status"] == "partial" and "7 of 8" in rec["error"]
    text = "Frame 0: the time of the image of camera B does not agree with its camera trigger."
    assert text in rec["error"] and any(text in m for m in t.rig.messages("warning"))


def test_an_image_before_its_camera_trigger_is_never_taken(t: CalRig) -> None:
    """With each limit of the tee watcher wrong. The next image is the image of the frame."""
    t.run()
    first = t.start()
    cal = t.core.tee._cal
    assert cal is not None
    for camera in "ab":
        cal.delay[camera] = 0.0  # type: ignore[index]
        cal.from_ns[camera] = 0  # type: ignore[index]
        t.rig.frames.push(_frame(t, camera, first - 0.0035))
    t.frames(first)
    t.end()
    t.wait(1.0)
    assert t.solves == [ALL]


def _frame(t: CalRig, camera: str, t_s: float) -> Any:
    """A camera frame for the ring only (the core does not know it yet)."""
    return Frame(camera, 10_000, round(t_s * S), cal_image(camera, 90), "png-gray8", 1280, 800)  # type: ignore[arg-type]


def test_two_images_for_one_camera_trigger(t: CalRig) -> None:
    """The last watch image comes so late that it is at the place of frame 0: the time does not
    show it, but there is one image too many. The pair is not used."""
    t.run()
    first = t.start()
    t.frame(0, first, cameras="a")
    t.push("b", first + DELAY_S - 0.002, cal_image("b", 90))
    t.push("b", first + DELAY_S, cal_image("b", 0))
    for k in range(1, 8):
        t.frame(k, first + k * CAL_PERIOD_S)
    t.end()
    assert t.solves == [(1, list(range(1, 8)), list(range(1, 8)))]
    assert "Frame 0: two images of camera B came for one camera" in t.calibration_record()["error"]


@pytest.mark.parametrize("late_s", [0.008, 0.02])
def test_a_late_image(t: CalRig, late_s: float) -> None:
    """An image can arrive some milliseconds late. Later than that, it is not used."""
    t.run()
    first = t.start()
    for k in range(8):
        t.frame(k, first + k * CAL_PERIOD_S, cameras="a" if k == 3 else "ab")
        if k == 3:
            t.push("b", first + k * CAL_PERIOD_S + DELAY_S + late_s, cal_image("b", 3))
    t.end()
    used = [k for k in range(8) if k != 3 or late_s < 0.009]
    assert t.solves == [(1, used, used)]


def test_images_that_never_agree_give_no_result(t: CalRig) -> None:
    t.run()
    first = t.start()
    for k in range(8):
        t.frame(k, first + k * CAL_PERIOD_S, cameras="a")
        t.push("b", first + k * (CAL_PERIOD_S + 0.012) + DELAY_S, cal_image("b", k))
    t.end()
    t.failed("the time of the image of camera B does not agree with its camera trigger")


@pytest.mark.parametrize("known", [True, False])
def test_one_calibration_frame_needs_a_known_delay(t: CalRig, known: bool) -> None:
    """The frames end after frame 0. Without a known camera delay, its image can be a watch
    image: it is not used, no other part takes it, and the user gets the cause."""
    if not known:
        t.core.tee.runs.clear()
        t.watch_start(t.now + 0.1)
        t.frame_i = 1
        for camera in "ab":
            t.push(camera, t.last_watch_s() + DELAY_S, np.zeros((100, 160), dtype=np.uint8))
    t.run()
    first = t.start()
    t.frame(0, first)
    feeds = t.w.count("feed")
    t.end(1, "A calibration frame was more than 62500 us late.")
    t.state(gate="closed", watch=True)
    t.watch_start(first + 0.02)
    t.wait(1.1)
    if known:
        assert t.solves == [(1, [0], [0])]
    else:
        t.failed(
            "The time from the camera trigger to the image of camera A is not known",
            "0 of 8 calibration frames can be used",
        )
    assert t.w.count("feed") == feeds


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


def test_a_queued_command_does_not_go_after_the_time_limit(t: CalRig) -> None:
    t.core.handle(RUN)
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
    "stream": "trigger mode",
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
    if why == "stream":
        t.core.session_camera_modes["b"] = "stream"
    if why == "record":
        monkeypatch.setattr(t.core, "record_in_progress", lambda: True)
    t.run()
    assert t.text().startswith("Session calibration not started: ")
    assert REFUSALS[why] in t.text()
    assert t.number() == 0 and not t.cal.session_cal_active and t.cal._run is None
    assert not (t.rig.session.folder / "calibrations").exists()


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
    again = first + 8 * CAL_PERIOD_S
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


@pytest.mark.parametrize("phase", ["queue", "asked", "frames"])
@pytest.mark.parametrize("why", ENDS)
def test_the_end_of_the_arm_ends_the_calibration(t: CalRig, why: str, phase: str) -> None:
    """Nothing goes to the controller for it, and the frames that came are not solved."""
    do, text = ENDS[why]
    sent = 0 if phase == "queue" else 1
    t.core.handle(RUN)
    if phase != "queue":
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


def test_the_user_leaves_the_state(t: CalRig) -> None:
    t.run()
    t.frames(t.start(), 3)
    t.core.handle(cmd.SetSessionCalibrationState(False))
    assert not t.cal.session_cal_active and t.solves == [] and t.cal._run is None
    assert any("the user ended the state" in m for m in t.rig.messages("warning"))
    t.frame(3, t.now)
    t.end()
    assert t.solves == []


def test_leaving_the_state_drops_the_queued_command(t: CalRig) -> None:
    t.core.handle(RUN)
    t.core.handle(cmd.SetSessionCalibrationState(False))
    t.rig.run_jobs()
    assert t.number() == 0


def test_stop_after_all_the_frames_keeps_the_result(t: CalRig) -> None:
    t.run()
    first = t.start()
    t.frames(first, 7)
    t.frame(7, first + 7 * CAL_PERIOD_S, cameras="")
    t.end()
    _stop(t)
    t.rig.run_jobs()
    for camera in "ab":
        t.push(camera, first + 7 * CAL_PERIOD_S + DELAY_S, cal_image(camera, 7))
    assert t.solves == [ALL]


def test_the_session_end_during_the_frames(t: CalRig) -> None:
    t.run()
    t.frames(t.start(), 2)
    t.core.handle(cmd.EndSession())
    assert t.solves == [] and t.cal._run is None and t.sent()[-1] == "stop"
    rec = t.calibration_record()
    assert rec["status"] == "partial" and "the session ended" in rec["error"]


def test_an_error_in_the_flow_ends_it(t: CalRig, monkeypatch: pytest.MonkeyPatch) -> None:
    t.run()
    monkeypatch.setattr(t.cal, "_take_frames", lambda *a: 1 / 0)
    t.start()
    t.wait(0.05)
    assert t.cal._run is None and not t.cal._pending_solves
    assert any("ZeroDivisionError" in m for m in t.rig.messages("error"))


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


# ====================================================================== older firmware, the event


def test_protocol_5_uses_the_lit_watch_frames_and_sends_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = CalRig(tmp_path, monkeypatch, proto=5)
    before = t.sent()
    lit = {c: [im for _, im in t.cal._lit_watch[c]] for c in ("a", "b")}
    assert lit["a"] and lit["b"]
    monkeypatch.setattr(t.cal, "checked_camera_calibration", lambda sizes: None)
    given: list[Any] = []
    monkeypatch.setattr(
        t.cal, "_submit_solve", lambda g, *a: given.append(tuple(g.frames.values()))
    )
    t.run()
    assert t.sent() == before and t.cal._run is None and t.cal.session_cal_active
    ((a, b),) = given
    assert [id(x) for x in a] == [id(x) for x in lit["a"]] and len(b) == len(lit["b"])
    assert t.calibration_record()["cameras"]["a"]["frames"][0]["trigger_us"] is None
    assert any("lit watch frames" in m for m in t.rig.messages("info"))


def test_the_event_follows_the_controller(tmp_path: Path) -> None:
    rig = Rig(tmp_path)

    def last() -> tuple[bool | None, str]:
        event = rig.of(out.CalibrationStatusEvent)[-1]
        return event.calibration_frames, event.text

    rig.core.calibration.publish("a message")
    assert last() == (None, "a message")  # no hello yet
    rig.ready(1, proto=5)
    assert last() == (False, "a message")
    now = rig.clock.now_ns()
    rig.core.handle(ControllerRestart(now, 1, 2, make_hello(2, "0.8.0", 6), 1))
    assert last() == (True, "a message")
    n = len(rig.of(out.CalibrationStatusEvent))
    rig.core.handle(LinkDisconnected(now, "sim", "unplugged"))
    assert len(rig.of(out.CalibrationStatusEvent)) == n + 1
    rig.ready(3, proto=2)
    assert last() == (False, "a message")


def test_the_number_of_frames_is_the_decision_of_the_owner() -> None:
    assert CAL_FRAMES == 8
