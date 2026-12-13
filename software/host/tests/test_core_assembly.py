"""Shot assembly of the core with a test clock and no threads (design 7, 7.2, 12)."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pytest
from core_rig import BOOT, Rig, make_hello, relation

from flopshot.cameras.service import FrameExpired
from flopshot.core import outputs as out
from flopshot.core.config import STREAM_WINDOW_MS, TRIGGER_WINDOW_MS, CoreConfig
from flopshot.core.shots import NO_RELATION
from flopshot.link.client import ClockMeasured, ControllerRestart
from flopshot.link.protocol import dumps_record, parse_line
from flopshot.sim import settings as sim_settings
from flopshot.storage.model import OrphanFrame, ShotRecord

CAM_DELAY_US = 31  # simulator: trigger to camera trigger


def cam_s(trigger_s: float) -> float:
    return trigger_s + CAM_DELAY_US / 1e6


def records(rig: Rig) -> list[ShotRecord]:
    return [r for r in rig.writer.records if isinstance(r, ShotRecord)]


def test_window_constants_are_the_design_values() -> None:
    assert TRIGGER_WINDOW_MS == (-20.0, 1000.0)
    assert STREAM_WINDOW_MS == (0.0, 1000.0)
    cfg = CoreConfig()
    assert cfg.frame_wait_s == 2.0 and cfg.shot_end_timeout_s == 3.0
    assert cfg.lost_shot_wait_s == 3.0 and cfg.dump_timeout_s == 30.0
    assert cfg.window_ms("stream") == STREAM_WINDOW_MS


def test_first_frame_in_the_window_is_used(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.frame("a", cam_s(5.0) - 0.021)  # before the window: not used
    fa = rig.frame("a", cam_s(5.0) + 0.035)
    rig.frame("a", cam_s(5.0) + 0.100)  # a second frame in the window: not used
    fb = rig.frame("b", cam_s(5.0) + 0.036)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    (rec,) = records(rig)
    assert rec.number == 1 and rec.controller.shot_id == 1 and rec.controller.boot == 1
    assert rec.controller.boot_id == BOOT
    a, b = rec.cameras["a"], rec.cameras["b"]
    assert a.status == "ok" and b.status == "ok"
    assert a.frames[0].image is fa.payload and b.frames[0].image is fb.payload
    assert a.frames[0].frame_delay_ms == pytest.approx(35.0, abs=0.002)
    assert a.frames[0].trigger_us == round(cam_s(5.0) * 1e6)
    assert a.frames[0].flash_us == rec.controller_record["flash_us"]
    assert rec.radar.status == "ok" and rec.radar.samples.shape == (7200, 2)
    assert rec.radar.det is not None and rec.radar.chunks_received == 16
    assert rec.checks["verdict"] == "pass"
    assert len(rec.link_lines) == 1 + 16 + 1 + 1
    assert rec.labels.club == "7i" and rec.labels.player == "Justin"
    assert rec.controller_settings == rec.controller_record["settings"]
    assert rec.camera_settings["a"]["mode"] == "trigger"
    assert ("a", fa.sequence) in rig.frames.taken and ("b", fb.sequence) in rig.frames.taken
    (done,) = rig.of(out.RecordCompleted)
    assert done.verdict == "pass" and done.failed == ()
    assert rig.of(out.ShotStarted)[0].number == 1
    assert not rig.messages("error")


def test_record_number_is_given_at_the_first_line(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    lines = rig.lines(1, 5.0)
    rig.feed(lines[:1], at_s=5.15)
    assert (rig.session.records_dir / "0001_shot.partial").is_dir()
    assert rig.of(out.ShotStarted)[0].number == 1


def test_missing_frame_waits_2_s_after_shot_end(tmp_path: Any) -> None:
    rig = Rig(tmp_path, CoreConfig(trigger_window_ms=(-20.0, 10_000.0)))
    rig.ready()
    rig.frame("a", cam_s(5.0) + 0.03)
    # A long lockout: the earliest time of the next shot does not end the window first.
    rig.feed(rig.lines(1, 5.0, settings={"lockout_ms": 5000}), at_s=5.2)
    rig.at(7.19)
    assert not records(rig)
    rig.at(7.2)
    (rec,) = records(rig)
    assert rec.cameras["a"].status == "ok"
    b = rec.cameras["b"]
    assert b.status == "missing" and b.frames[0].status == "missing"
    assert b.frames[0].error == "no frame in the time limit" and b.frames[0].image is None
    assert rec.checks["verdict"] == "fail"
    assert rig.of(out.RecordCompleted)[0].failed == ("frame_b",)


def test_missing_frame_ends_when_the_window_has_passed(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.frame("a", cam_s(5.0) + 0.03)
    rig.feed(rig.lines(1, 5.0, settings={"lockout_ms": 5000}), at_s=5.2)
    rig.at(cam_s(5.0) + 1.0 + 0.049)
    assert not records(rig)
    rig.at(cam_s(5.0) + 1.0 + 0.051)
    assert records(rig)[0].cameras["b"].status == "missing"


def test_window_ends_at_the_earliest_time_of_the_next_shot(tmp_path: Any) -> None:
    """Review L3: the window ends at trigger + radar_post_ms + lockout_ms (100 + 500 ms)."""
    rig = Rig(tmp_path)
    rig.ready()
    rig.frame("a", cam_s(5.0) + 0.03)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    rig.at(5.6 + 0.049)
    assert not records(rig)
    late = rig.frame("b", 5.6 + 0.001)  # after the cap: a frame of the next shot
    rig.at(5.6 + 0.051)
    (rec,) = records(rig)
    assert rec.cameras["b"].status == "missing"
    assert late.sequence not in [seq for cam, seq in rig.frames.taken if cam == "b"]


def test_missing_frame_does_not_take_the_frame_of_the_next_shot(tmp_path: Any) -> None:
    """Review L3 (reviewer test test_missing_frame_takes_next_shot_frame): shot 1 has no
    frame of camera B; shot 2 triggers 0.7 s later and its frames arrive before its shot
    line. Shot 2 keeps its own frame."""
    rig = Rig(tmp_path)
    rig.ready()
    t1, t2 = 5.0, 5.7
    rig.frame("a", cam_s(t1) + 0.03)
    rig.feed(rig.lines(1, t1), at_s=5.2)
    rig.at(5.6)
    a2 = rig.frame("a", cam_s(t2) + 0.03)
    b2 = rig.frame("b", cam_s(t2) + 0.03)
    rig.feed(rig.lines(2, t2), at_s=5.9)
    rig.at(8.0)
    r1, r2 = records(rig)
    assert r1.cameras["b"].status == "missing"
    assert r2.cameras["b"].frames[0].image is b2.payload
    assert r2.cameras["a"].frames[0].image is a2.payload


def test_frame_that_arrives_while_the_core_waits_is_used(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    rig.at(5.4)
    rig.frame("a", 5.35)
    assert not records(rig)
    rig.frame("b", 5.36)
    assert records(rig)[0].cameras["b"].frames[0].frame_delay_ms == pytest.approx(360, abs=0.1)


def test_late_frame_becomes_an_orphan_in_trigger_mode(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.frame("a", cam_s(5.0) + 0.03)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    rig.at(6.1)
    assert records(rig)[0].cameras["b"].status == "missing"
    late = rig.frame("b", 6.2)  # after the window: no shot
    rig.core.handle(FrameExpired(late))
    (orphan,) = rig.writer.orphans
    assert isinstance(orphan, OrphanFrame) and orphan.camera == "b"
    assert orphan.frame_utc == rig.clock.utc_text(late.t_ns)


def test_used_frame_never_becomes_an_orphan(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    fa = rig.frame("a", cam_s(5.0) + 0.03)
    fb = rig.frame("b", cam_s(5.0) + 0.03)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    assert records(rig)
    # The core took the frames from the rings: they cannot expire.
    assert ("a", fa.sequence) in rig.frames.taken and ("b", fb.sequence) in rig.frames.taken
    assert len(rig.frames.rings["a"]) == 0 and len(rig.frames.rings["b"]) == 0
    rig.at(12.0)
    assert not rig.writer.orphans


def test_frame_with_no_shot_trigger_mode_orphan_stream_mode_dropped(tmp_path: Any) -> None:
    rig = Rig(tmp_path, modes={"a": "trigger", "b": "stream"})
    rig.ready()
    fa = rig.frame("a", 3.0)
    for k in range(5):
        rig.frame("b", 3.0 + k * 0.1)
    rig.at(7.9)
    assert not rig.writer.orphans
    rig.at(8.1)  # 5 s: the ring reports the trigger-mode frame (FrameExpired)
    assert [o.camera for o in rig.writer.orphans] == ["a"]
    assert rig.writer.orphans[0].frame_utc == rig.clock.utc_text(fa.t_ns)
    rig.at(9.0)  # stream frames leave the ring without a report
    assert len(rig.frames.rings["b"]) == 0
    assert [o.camera for o in rig.writer.orphans] == ["a"]


def test_stream_mode_window_starts_at_the_trigger(tmp_path: Any) -> None:
    rig = Rig(tmp_path, modes={"a": "stream", "b": "stream"})
    rig.ready()
    rig.frame("a", cam_s(5.0) - 0.010)  # before the trigger: not the frame with the flashes
    fa = rig.frame("a", cam_s(5.0) + 0.040)
    rig.frame("b", cam_s(5.0) - 0.001)
    fb = rig.frame("b", cam_s(5.0) + 0.090)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    rec = records(rig)[0]
    assert rec.cameras["a"].frames[0].image is fa.payload
    assert rec.cameras["b"].frames[0].image is fb.payload


def test_frame_is_used_for_one_shot_only(tmp_path: Any) -> None:
    rig = Rig(tmp_path, CoreConfig(trigger_window_ms=(-20.0, 1000.0)))
    rig.ready()
    # The trigger windows of shot 1 (ends at the trigger of shot 2) and of shot 2 (starts
    # 20 ms before its trigger) overlap. One frame of camera A is in both.
    both = rig.frame("a", cam_s(5.6) - 0.010)
    rig.frame("b", cam_s(5.0) + 0.03)
    rig.frame("b", cam_s(5.6) + 0.03)
    rig.feed(rig.lines(1, 5.0) + rig.lines(2, 5.6), at_s=5.8)
    rig.at(6.8)
    r1, r2 = records(rig)
    assert r1.cameras["a"].frames[0].image is both.payload  # the older shot first
    assert r2.cameras["a"].status == "missing"


def test_window_ends_at_the_next_shot(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.frame("b", cam_s(5.0) + 0.03)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    rig.feed(rig.lines(2, 5.7), at_s=5.9)  # shot 1 still waits for camera A
    fa2 = rig.frame("a", cam_s(5.7) + 0.03)  # in the 1000 ms of shot 1, after shot 2
    rig.frame("b", cam_s(5.7) + 0.03)
    r1, r2 = records(rig)
    assert r1.cameras["a"].status == "missing"
    assert r2.cameras["a"].frames[0].image is fa2.payload


def multi_frame_records(rig: Rig, trigger_s: float, period_us: int) -> list[dict[str, Any]]:
    """A shot with two camera triggers (controller link 7.7, frames 2)."""
    lines = rig.lines(1, trigger_s)
    recs = [json.loads(line[1:]) for line in lines]
    shot = recs[0]
    c0 = shot["camera_us"]
    flashes0 = shot["flash_us"]
    flashes1 = [f + period_us for f in flashes0]
    shot["camera_trigger_us"] = [c0, c0 + period_us]
    shot["frame_flash_us"] = [flashes0, flashes1]
    shot["flash_us"] = flashes0 + flashes1
    return recs


def test_multi_frame_shot(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    t0, t1 = cam_s(5.0), cam_s(5.0) + 0.1
    frames = {c: [rig.frame(c, t0 + 0.03), rig.frame(c, t1 + 0.03)] for c in ("a", "b")}
    rig.feed([dumps_record(r) for r in multi_frame_records(rig, 5.0, 100_000)], at_s=5.3)
    rec = records(rig)[0]
    for c in ("a", "b"):
        cam = rec.cameras[c]
        assert cam.status == "ok" and [f.frame for f in cam.frames] == [0, 1]
        assert [f.image for f in cam.frames] == [f.payload for f in frames[c]]
        assert [f.file_name(c) for f in cam.frames] == [f"cam_{c}_0.png", f"cam_{c}_1.png"]
        assert cam.frames[1].flash_us == [f + 100_000 for f in cam.frames[0].flash_us]
    flash = next(r for r in rec.checks["results"] if r["name"] == "flash_count")
    assert flash["pass"] is True and flash["value"] == 16  # 2 frames x 8 flashes (the default)


def test_multi_frame_window_ends_at_the_next_camera_trigger(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    t0, t1 = cam_s(5.0), cam_s(5.0) + 0.1
    fa1 = rig.frame("a", t1 + 0.03)  # the frame of trigger 0 is lost
    for t in (t0, t1):
        rig.frame("b", t + 0.03)
    rig.feed([dumps_record(r) for r in multi_frame_records(rig, 5.0, 100_000)], at_s=5.3)
    rec = records(rig)[0]
    a = rec.cameras["a"]
    assert a.status == "partial"
    assert a.frames[0].status == "missing" and a.frames[1].image is fa1.payload


# ------------------------------------------------------------------ design 7.2


def jsonl_errors(rig: Rig) -> list[str]:
    return [e["text"] for e in rig.jsonl() if e["type"] == "error"]


def test_no_shot_end_in_3_s(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.frame("a", cam_s(5.0) + 0.03)
    rig.frame("b", cam_s(5.0) + 0.03)
    lines = rig.lines(1, 5.0)
    rig.feed(lines[:-1], at_s=5.2)  # the shot_end line is lost
    rig.at(8.19)
    assert not records(rig)
    rig.at(8.2)
    rec = records(rig)[0]
    assert rec.radar.status == "incomplete" and rec.controller_record is not None
    assert rec.pc_times.record_received_utc is None
    assert rec.cameras["a"].status == "ok"
    assert any("no shot_end" in t for t in jsonl_errors(rig))


def test_lines_with_no_shot_record(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    fa = rig.frame("a", cam_s(5.0) + 0.03)
    fb = rig.frame("b", cam_s(5.0) + 0.04)
    lines = rig.lines(1, 5.0)
    rig.feed(lines[1:], at_s=5.2)  # the shot line is lost
    assert (rig.session.records_dir / "0001_shot.partial").is_dir()
    rig.at(8.19)
    assert not records(rig)
    rig.at(8.2)
    rec = records(rig)[0]
    assert rec.controller_record is None and rec.trigger is None
    assert rec.radar.status == "incomplete"
    assert rec.radar.samples is not None and rec.radar.samples.shape == (7200, 2)
    # The frames in the (estimated) time window go into the record.
    assert rec.cameras["a"].frames[0].image is fa.payload
    assert rec.cameras["b"].frames[0].image is fb.payload
    assert rec.cameras["a"].frames[0].trigger_us is None
    assert any("shot record is lost" in t for t in jsonl_errors(rig))
    assert rec.checks["verdict"] == "fail"


def test_shot_end_says_more_chunks_than_arrived(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.frame("a", cam_s(5.0) + 0.03)
    rig.frame("b", cam_s(5.0) + 0.03)
    lines = rig.lines(1, 5.0)
    full = rig.lines(1, 5.0)
    kept = [ln for k, ln in enumerate(lines) if k not in (1 + 3, 1 + 7)]  # radar seq 3 and 7
    rig.feed(kept, at_s=5.2)
    rec = records(rig)[0]
    assert rec.radar.status == "incomplete"
    assert rec.radar.chunks_expected == 16 and rec.radar.chunks_received == 14
    assert rec.radar.samples.shape == (7200, 2)
    assert not rec.radar.samples[3 * 450 : 4 * 450].any()
    seq4 = parse_line(full[1 + 4])
    assert np.array_equal(rec.radar.samples[4 * 450 : 5 * 450], seq4.samples())
    radar_check = next(r for r in rec.checks["results"] if r["name"] == "radar_data")
    assert radar_check["pass"] is False
    assert any("14 of 16 radar records" in t for t in jsonl_errors(rig))


def test_lost_shot_det_gives_det_null(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    lines = [ln for ln in rig.lines(1, 5.0) if '"t":"shot_det"' not in ln]
    rig.feed(lines, at_s=5.2)
    rig.at(6.2)
    rec = records(rig)[0]
    assert rec.radar.det is None and rec.radar.det_first_us is None


def test_restart_in_the_middle_of_a_shot(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.link.settings["flash_count"] = 4  # the session settings differ from the defaults
    rig.ready()
    assert rig.core.session_settings["flash_count"] == 4
    rig.frame("a", cam_s(5.0) + 0.03)
    rig.frame("b", cam_s(5.0) + 0.03)
    lines = rig.lines(1, 5.0)
    rig.feed(lines[:5], at_s=5.2)  # the controller restarts during the radar lines
    rig.state_ready()  # the controller is armed
    rig.link.settings = sim_settings.default_settings()  # the controller restarts
    new_boot = 999
    rig.clock.set_ns(round(5.3e9))
    rig.core.handle(ControllerRestart(rig.clock.now_ns(), BOOT, new_boot, make_hello(new_boot), 1))
    rig.run_jobs()
    rec = records(rig)[0]
    assert rec.radar.status == "incomplete" and rec.controller.boot == 1
    assert rec.cameras["a"].status == "ok"  # matched with the relation of the old start-up
    assert rig.core.boot == 2 and rig.core.boot_id == new_boot and rig.core.armed is False
    assert rig.of(out.ControllerRestarted)[0].boot == 2
    assert rig.of(out.ArmState)[-1].armed is False
    ev = rig.jsonl()
    restart = [e for e in ev if e["type"] == "controller" and e["event"] == "restart"]
    assert restart and restart[0]["boot"] == 2 and restart[0]["hello"]["boot"] == new_boot
    settings = [e for e in ev if e["type"] == "settings"]
    assert settings == [
        {
            "utc": settings[0]["utc"],
            "type": "settings",
            "target": "controller",
            "name": "flash_count",
            "old": 8,  # the default of the simulated controller (firmware 0.6.1)
            "new": 4,
        }
    ]
    assert "set flash_count 4" in rig.link.commands
    assert any("restarted during the shot" in t for t in jsonl_errors(rig))
    # Step 3: the new start-up has no relation yet; its frames are not matched until then.
    rig.frame("a", 6.03)
    rig.feed(rig.lines(1, 6.0 - 0.000031), at_s=6.2)  # shot 1 of the new start-up
    assert len(records(rig)) == 1
    rig.core.handle(ClockMeasured(rig.clock.now_ns(), relation(new_boot, 0, rig.clock.now_ns())))
    rig.frame("b", 6.04)
    r2 = records(rig)[1]
    assert r2.controller.boot == 2 and r2.controller.shot_id == 1
    assert r2.cameras["a"].status == "ok"


def test_no_relation_until_the_deadline_gives_missing_frames(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.core.handle(ControllerRestart(rig.clock.now_ns(), BOOT, 5, make_hello(5), 1))
    rig.run_jobs()
    rig.frame("a", 6.03)
    rig.feed(rig.lines(1, 6.0), at_s=6.2)
    rig.at(8.19)
    assert not records(rig)
    rig.at(8.2)
    rec = records(rig)[0]
    assert rec.cameras["a"].frames[0].error == NO_RELATION and rec.clock is None


def test_clock_relation_older_than_60_s_gives_one_warning(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()  # measured at 1 s
    rig.at(61.0)
    assert not [m for m in rig.messages("warning") if "clock relation" in m]
    rig.at(61.1)
    rig.at(70.0)
    warnings = [m for m in rig.messages("warning") if "clock relation" in m]
    assert len(warnings) == 1
    # The matching continues with the old relation.
    rig.frame("a", cam_s(80.0) + 0.03)
    rig.frame("b", cam_s(80.0) + 0.03)
    rig.feed(rig.lines(1, 80.0), at_s=80.2)
    assert records(rig)[0].cameras["a"].status == "ok"
    rig.core.handle(ClockMeasured(rig.clock.now_ns(), relation(BOOT, 0, rig.clock.now_ns())))
    rig.at(141.2)
    assert len([m for m in rig.messages("warning") if "clock relation" in m]) == 2


def test_late_line_of_a_finished_shot_is_ignored(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    lines = rig.lines(1, 5.0)
    rig.feed(lines, at_s=5.2)
    rig.at(6.2)
    rig.feed(lines[1:2], at_s=6.3)
    assert len(records(rig)) == 1
    assert rig.session.last_record_number == 1
    assert any("late radar" in m for m in rig.messages("warning"))


def test_relation_of_each_start_up_is_used(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready(offset_ns=2 * 10**9)  # app = controller + 2 s
    rig.frame("a", cam_s(5.0) + 2.0 + 0.03)
    rig.frame("b", cam_s(5.0) + 2.0 + 0.03)
    rig.feed(rig.lines(1, 5.0), at_s=7.2)
    rec = records(rig)[0]
    assert rec.cameras["a"].status == "ok"
    assert rec.clock is not None and rec.clock.rtt_us == 200
