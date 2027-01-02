"""Regression tests of the app review of the tee watcher (core, link, storage): the reviewers'
tests of findings A1 to A9, N1, N2 and flow 1 to 12, turned round to assert the fixed
behaviour. The rig of tests/test_tee_core.py (no threads, a manual clock)."""

from __future__ import annotations

import dataclasses
import json
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import Rig, S, reply, tee_problems
from tee_fake import FakeTeeWatcher
from test_tee_core import DELAY_S, PERIOD_US, ZONES, TeeRig, _armed_and_watching

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.arm import GATE_OPEN_TIMEOUT_S
from flopshot.core.tee import (
    FLASH_NOT_SEEN,
    MIXED_MODES,
    SWITCHED_OFF,
    TEE_ACK_S,
    best_shift,
    camera_delay,
    watch_phase,
)
from flopshot.link.client import LinkDisconnected, LinkReady, RequestTimeout
from flopshot.link.protocol import dumps_record
from flopshot.storage.labels import AUTO
from flopshot.teewatch.types import TeeWatchConfig

REFUSED = "Refused: change the watch settings while the strobe is disarmed."
P_S = PERIOD_US / 1e6


def _fw_on(t: TeeRig) -> None:
    """The firmware still has the settings of the last arm (tee watcher on)."""
    t.rig.link.settings.update(
        {"watch_hz": 19, "watch_flash_div": 2, "ball_gate": 1, "watch_flash_width_us": 12}
    )


def _frames(
    t: TeeRig,
    indices: list[int],
    *,
    delay_s: float = DELAY_S,
    lit_ok: bool = True,
    drift: float = 0.0,
    flash_div: int = 2,
) -> list[tuple[float, int]]:
    """Watch frames ``indices`` of the run of ``t`` (both cameras), with a camera delay and a
    drift of the app clock (frame time x (1 + drift)). Returns (frame time, index)."""
    out_: list[tuple[float, int]] = []
    for i in indices:
        trigger_s = (t.start_us + i * PERIOD_US) / 1e6
        trigger_s += (trigger_s - t.start_us / 1e6) * drift
        lit = flash_div > 0 and i % flash_div == 0
        t.scene.flash_lights = lit_ok
        image, *_ = t.scene.image_for(i, 0, "lit" if lit else "unlit")
        ts = trigger_s + delay_s
        t.rig.clock.set_ns(round(ts * S))
        for camera in ("a", "b"):
            t.rig.frame(camera, ts, image=np.array(image))  # type: ignore[arg-type]
        out_.append((ts, i))
        t.rig.run_jobs()
        if i % 4 == 0:
            t.tick(ts)
    t.frame_i = max(indices) + 1
    return out_


def _shot_lines(t: TeeRig, trigger_s: float, gate: str | None = "open") -> list[str]:
    lines = t.rig.lines(1, trigger_s)
    shot = json.loads(lines[0][1:])
    shot["gate"] = gate
    lines[0] = dumps_record(shot)
    return lines


# ====================================================================== pure parts


def test_watch_phase_is_circular_and_ignores_missing_frames() -> None:
    p = 52_631_000
    times = [1_000 + i * p + 30_000_000 for i in range(1, 40)]  # frame 0 missing
    assert abs(watch_phase(times, 1_000, p) - 30_000_000) < 1  # type: ignore[operator]
    # Near 0: values just below the period are neighbours of 0.
    near = [i * p + (p - 500_000 if i % 2 else 400_000) for i in range(20)]
    phase = watch_phase(near, 0, p)
    assert phase is not None and abs(phase) < 600_000
    assert watch_phase([], 0, p) is None
    assert camera_delay(7_400_000, 60_000_000, p) == 7_400_000 + p
    assert camera_delay(30_000_000, None, p) == 30_000_000
    assert camera_delay(None, None, p) == 0.0
    samples = [(i, 100.0 if i % 2 else 10.0) for i in range(20)]
    assert best_shift(samples, 2)[0][0] == 1
    assert best_shift(samples[:5], 2) == []


# ====================================================================== A1, flow 5


def test_refused_sets_with_the_wanted_settings_in_the_firmware_arm(tmp_path: Path) -> None:
    """The sets are refused, but the last get shows the complete "on" settings that the app
    wants (the firmware truth): the arm goes with the tee watcher on."""
    t = TeeRig(tmp_path)
    t.enable()
    t.tick(1.1)
    _fw_on(t)
    for c in ("set watch_hz 0", "set ball_gate 0", "set watch_flash_div 0"):
        t.rig.link.replies[c] = reply("set", ok=False, text=REFUSED)
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    assert t.sent()[-1].startswith("ready ")
    assert t.core.tee.arm_prep is not None and t.core.tee.arm_prep.on


def test_unknown_watch_settings_do_not_arm(tmp_path: Path) -> None:
    """Review A1: the watch sets and the off plan are refused (the firmware still has the
    watch flashes of the last arm, the app wants none): nothing arms, the reason tells the
    user to push R again."""
    t = TeeRig(tmp_path)
    t.enable(lit=False)
    t.tick(1.1)
    _fw_on(t)
    for c in ("set watch_hz 0", "set ball_gate 0", "set watch_flash_div 0"):
        t.rig.link.replies[c] = reply("set", ok=False, text=REFUSED)
    n = len(t.sent())
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    after = t.sent()[n:]
    assert after[-1] == "get"  # the last get: neither on nor off
    assert not [c for c in after if c.startswith("ready ")]
    assert not t.core.arm.armed
    assert any("Ready not sent" in m and "not known" in m for m in t.rig.messages())
    assert "not known" in t.tee_events()[-1].reason


def test_lost_set_ack_sends_off_and_a_confirmed_off_arms(tmp_path: Path) -> None:
    """Review A1: a lost ack of 'set ball_gate 1': the off plan goes; the last get shows the
    complete "off" settings: the arm goes without the tee watcher."""
    t = TeeRig(tmp_path)
    t.enable()
    t.tick(1.1)
    t.rig.link.replies["set ball_gate 1"] = RequestTimeout("no ack")
    t.rig.link.settings["ball_gate"] = 0
    n = len(t.sent())
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    after = t.sent()[n:]
    assert "set watch_hz 0" in after and "set watch_flash_div 0" in after
    assert after[-2] == "get" and after[-1].startswith("ready ")
    assert t.rig.link.settings["watch_hz"] == 0 and t.rig.link.settings["ball_gate"] == 0
    assert not t.core.tee.active


def test_prep_link_error_does_not_arm_with_a_stale_gate(tmp_path: Path) -> None:
    """Review flow 5: before arm 2 'set watch_hz 0' gets no answer; the firmware keeps the
    gate and the watch flashes of arm 1: nothing arms."""
    t = _armed_and_watching(tmp_path)
    t.rig.feed([dumps_record({"t": "state", "state": "idle", "reason": "x", "fault": False})])
    t.rig.run_jobs()
    t.tick(5.0)
    t.rig.link.replies["set watch_hz 0"] = RequestTimeout("set watch_hz 0: no answer")
    n = len(t.sent())
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    sent = t.sent()[n:]
    assert not [c for c in sent if c.startswith("ready ")]
    assert t.rig.link.settings["watch_hz"] == 19  # the firmware still has it: no arm
    assert not t.core.arm.armed


def test_tee_requests_wait_for_the_late_ack(tmp_path: Path) -> None:
    """Controller link 8.1: the ack of a watch set can come 2.5 s after the command."""
    t = TeeRig(tmp_path)
    timeouts: dict[str, float | None] = {}
    real = t.rig.link.request

    def request(command: str, timeout: float | None = None) -> Any:
        timeouts[command] = timeout
        return real(command, timeout)

    t.rig.link.request = request  # type: ignore[method-assign]
    t.enable()
    t.tick(1.1)
    t.arm()
    sets = {c: v for c, v in timeouts.items() if c.startswith("set ") or c == "get"}
    assert sets and all(v is not None and v >= 3.0 for v in sets.values())
    assert TEE_ACK_S >= 3.0


# ====================================================================== A2


def test_ball_present_without_ack_closes_the_gate(tmp_path: Path) -> None:
    """Review A2: no ack of 'ball present' (the firmware possibly opened the gate): the app
    sends 'ball absent'; the gate shows open until it is known; no second 'ball present'."""
    assert GATE_OPEN_TIMEOUT_S >= 4.0
    t = _armed_and_watching(tmp_path)
    timeouts: list[float | None] = []
    real = t.rig.link.request

    def request(command: str, timeout: float | None = None) -> Any:
        if command == "ball present":
            timeouts.append(timeout)
        return real(command, timeout)

    t.rig.link.request = request  # type: ignore[method-assign]
    t.rig.link.replies["ball present"] = RequestTimeout("no ack for 'ball present'")
    t.rig.link.replies["ball absent"] = RequestTimeout("no ack for 'ball absent'")
    t.watch_frames(1.5)
    sent = t.sent()
    assert sent.count("ball present") == 1 and timeouts == [GATE_OPEN_TIMEOUT_S]
    assert "ball absent" in sent[sent.index("ball present") :]
    # The firmware records of the opening came; the gate is not known: shown as open.
    t.watch_stop()
    t.state(gate="open", watch=False)
    assert t.core.tee.gate == "open" and t.tee_events()[-1].gate == "open"
    assert not t.core.tee._gate_ok
    t.tick(t.rig.clock.now_ns() / S + 2.0)
    assert t.sent().count("ball present") == 1
    # The firmware closed the gate (the ball absent arrived): the state record resyncs.
    t.state(gate="closed", watch=True)
    assert t.core.tee.gate == "closed" and t.tee_events()[-1].gate == "closed"


def test_ball_absent_ack_after_a_lost_present_ack_closes_the_gate(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    t.rig.link.replies["ball present"] = RequestTimeout("no ack for 'ball present'")
    t.rig.link.replies["ball absent"] = reply("ball", text="The ball gate was not open.")
    t.watch_frames(1.5)
    assert "ball absent" in t.sent()
    assert t.core.tee.gate == "closed" and not t.core.tee._gate_unknown


# ====================================================================== A3


def test_tee_watcher_off_while_armed_stops_the_arm(tmp_path: Path) -> None:
    """Review A3: the firmware keeps the watch flashes and the closed gate of the arm: the
    app sends stop; R arms again (with the new settings)."""
    t = _armed_and_watching(tmp_path)
    t.watch_frames(0.3)
    t.core.handle(cmd.SetTeeWatch(False, t.core.tee.config))
    assert t.core.arm.stop_pending
    t.rig.run_jobs()
    assert t.sent()[-1] == "stop"
    assert SWITCHED_OFF in t.rig.messages("warning")
    assert not t.core.arm.armed  # the stop ack
    t.scene.remove()
    t.watch_frames(3.0, lit_ok=False)
    assert not tee_problems(t.rig)
    assert "ball present" not in t.sent()


def test_event_shows_the_firmware_while_armed(tmp_path: Path) -> None:
    """Review A3/A7: while armed, enabled, watch and lit come from the firmware."""
    t = _armed_and_watching(tmp_path)
    ev = t.tee_events()[-1]
    assert ev.enabled and ev.watch and ev.lit
    assert ev.config == t.core.tee.config and ev.config_enabled


# ====================================================================== A4, flow 1, flow 4


def test_missing_frame_0_gives_no_false_fault(tmp_path: Path) -> None:
    """Review A4/flow 1: frame 0 does not arrive (no shot record yet): the phase of all
    frames gives the index; the strobe works: no fault, and the lit frames are lit."""
    t = _armed_and_watching(tmp_path)
    t.scene.remove()
    _frames(t, list(range(1, 90)))
    lits = [c[3] for c in t.w.feeds("a")]
    assert lits[:4] == [False, True, False, True]
    assert not tee_problems(t.rig)
    assert t.tee_events()[-1].flash_ok is True


@pytest.mark.parametrize("delta", [4.0, 8.0])
def test_a_delay_of_more_than_one_period_is_corrected(tmp_path: Path, delta: float) -> None:
    """Review A4: a camera delay of more than one period and no known delay: the first index
    is off by one. Before the fault, the index test finds the bright frames: no fault. (The
    shared default of ``flash_min_delta`` changes from 8 to 4: both.)"""
    t = TeeRig(tmp_path)
    t.enable(flash_min_delta=delta)
    t.tick(1.1)
    t.arm()
    t.watch_start(2.0)
    t.state(gate="closed", watch=True)
    t.scene.remove()
    _frames(t, list(range(0, 110)), delay_s=0.080)
    assert not tee_problems(t.rig)
    assert any("corrected the index" in m for m in t.rig.messages("info"))
    lits = [c[3] for c in t.w.feeds("a")]
    assert lits[-4:] in ([True, False, True, False], [False, True, False, True])
    feeds = t.w.feeds("a")
    last_t, last_lit = feeds[-1][2], feeds[-1][3]
    i = round((last_t - 0.080 - t.start_us / 1e6) / P_S)
    assert last_lit == (i % 2 == 0)
    # The learned delay serves the next run of the arm.
    assert abs(t.core.tee._known_delay("a") - 0.080e9) < 2e6  # type: ignore[operator]


def test_dark_strobe_still_faults_after_the_index_test(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    t.scene.remove()
    _frames(t, list(range(0, 100)), lit_ok=False)
    faults = tee_problems(t.rig)
    assert len(faults) == 1 and FLASH_NOT_SEEN in faults[0].text
    assert t.sent().count("stop") == 2  # the session start, and the problem


def test_clock_drift_keeps_the_index(tmp_path: Path) -> None:
    """Review flow 4: the clocks drift (here 2000 ppm, as 40 ppm for some minutes): the phase
    of the recent frames follows; the index stays correct; no fault."""
    t = _armed_and_watching(tmp_path)
    t.scene.remove()
    frames = _frames(t, list(range(0, 420)), drift=2e-3)
    feeds = t.w.feeds("a")
    truth = {round(ts, 6): i % 2 == 0 for ts, i in frames}
    wrong = [c for c in feeds if truth.get(round(c[2], 6)) is not c[3]]
    assert wrong == []
    assert not tee_problems(t.rig)


# ====================================================================== A5, m1


def test_one_camera_without_judgement_does_not_disable_the_check(tmp_path: Path) -> None:
    """Review A5: camera B gives flash_seen None, the strobe is dark: fault."""
    t = _armed_and_watching(tmp_path)
    t.scene.remove()
    real_feed = t.w.feed

    def feed(camera, tt, image, lit):  # type: ignore[no-untyped-def]
        view = real_feed(camera, tt, image, lit)
        return dataclasses.replace(view, flash_seen=None) if camera == "b" else view

    t.w.feed = feed  # type: ignore[method-assign]
    t.watch_frames(5.0, lit_ok=False)
    faults = tee_problems(t.rig)
    assert len(faults) == 1 and FLASH_NOT_SEEN in faults[0].text
    assert t.sent().count("stop") == 2  # the session start, and the problem


def test_a_rare_flash_seen_does_not_restart_the_check(tmp_path: Path) -> None:
    """Review m1: flicker gives flash_seen True on 1 lit frame of 10: less than 20 % seen."""
    t = _armed_and_watching(tmp_path)
    t.scene.remove()
    real_feed = t.w.feed
    count = {"n": 0}

    def feed(camera, tt, image, lit):  # type: ignore[no-untyped-def]
        view = real_feed(camera, tt, image, lit)
        if lit:
            count["n"] += 1
            return dataclasses.replace(view, flash_seen=count["n"] % 10 == 0)
        return view

    t.w.feed = feed  # type: ignore[method-assign]
    t.watch_frames(5.0, lit_ok=False)
    assert len(tee_problems(t.rig)) == 1
    assert t.sent().count("stop") == 2  # the session start, and the problem


# ====================================================================== A6


def test_old_status_does_not_open_the_gate_of_a_new_arm(tmp_path: Path) -> None:
    """Review A6: Stop, and R again within 0.5 s: the status of the last arm does not count."""
    t = _armed_and_watching(tmp_path)
    t.rig.link.replies["ball present"] = reply(
        "ball", ok=False, text="The last watch frame did not end in time."
    )
    t.watch_frames(1.5)
    assert t.core.tee.status is not None and t.core.tee.status.state == "placed"
    now = t.rig.clock.now_ns() / S
    t.core.tee._present_refused_ns = None
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.rig.feed(['@{"t":"state","state":"idle"}'])
    t.rig.run_jobs()
    assert t.core.tee.status is None
    del t.rig.link.replies["ball present"]
    n = t.sent().count("ball present")
    t.rig.at(now + 0.2)
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    t.state(gate="closed", watch=False)  # new arm, no watch frame yet
    t.tick(now + 0.3)
    assert t.sent().count("ball present") == n
    assert t.core.tee.may_open()


# ====================================================================== A7, flow 6


def test_lit_comes_from_the_watch_start(tmp_path: Path) -> None:
    t = TeeRig(tmp_path)
    t.enable()  # config lit True
    t.tick(1.1)
    t.arm()
    t.watch_start(2.0, flash_div=0)  # the firmware gives no watch flashes
    t.state(gate="closed", watch=True)
    assert t.tee_events()[-1].lit is False
    t.watch_start(3.0, flash_div=2)
    t.tick(3.0)
    assert t.tee_events()[-1].lit is True


def test_stream_mode_lit_is_false(tmp_path: Path) -> None:
    """Review flow 6: stream mode without watch flashes: TeeEvent.lit and record tee.lit."""
    t = TeeRig(tmp_path, mode="stream")
    t.enable(lit=False)
    t.tick(1.1)
    t.arm()
    assert t.tee_events()[-1].lit is False
    image, *_ = t.scene.image_for(0, 0, None)
    tt = 1.2
    while t.core.tee.gate != "open" and tt < 4.0:
        for camera in ("a", "b"):
            t.rig.frame(camera, tt, image=np.array(image))  # type: ignore[arg-type]
        t.tick(tt)
        tt += 0.05
    assert t.core.tee.gate == "open"
    t.state(gate="open", watch=False)
    t.rig.feed(_shot_lines(t, tt), at_s=tt + 0.2)
    for after in (3.0, 3.1):  # the record waits 0.1 s more after its limit (issue #688)
        t.tick(tt + after)
    rec = t.rig.writer.records[-1]
    assert rec.tee is not None and rec.tee.lit is False
    assert t.tee_events()[-1].lit is False


# ====================================================================== A8


def test_the_settings_lock_stays_and_no_idle_job_beside_an_arm_job(tmp_path: Path) -> None:
    t = TeeRig(tmp_path)
    lock = t.core.tee._fw_lock
    t.enable()
    t.tick(1.1)
    assert t.core.tee._fw_lock is lock  # never replaced (review A8)
    t.core.handle(cmd.Ready())  # the arm job waits in its queue
    assert t.core.arm.arm_jobs_out
    t.core.handle(cmd.SetTeeWatch(True, TeeWatchConfig(zones=dict(ZONES), lit=False)))  # type: ignore[arg-type]
    t.rig.at(1.2)
    assert not [tag for tag, *_ in t.rig.link_jobs.queued if tag == "tee_settings"]
    t.rig.run_jobs()
    assert not t.core.arm.arm_jobs_out
    assert t.core.tee._fw_lock is lock


# ====================================================================== flow 2


def test_a_link_blip_does_not_make_orphans(tmp_path: Path) -> None:
    """Review flow 2: the link is lost for a moment while the firmware keeps the watch
    frames (same boot): the run stays open; its frames are watch frames."""
    t = _armed_and_watching(tmp_path)
    t.scene.remove()
    t.watch_frames(0.5)
    hello = t.core.hello
    rel = t.core.relation(t.core.boot_id)
    t.core.handle(LinkDisconnected(t.rig.clock.now_ns(), "tcp", "gone"))
    t.core.handle(LinkReady(t.rig.clock.now_ns(), hello, rel))  # type: ignore[arg-type]
    t.rig.run_jobs()
    t.watch_frames(2.0)
    t.rig.at(t.rig.clock.now_ns() / S + 20.0)
    t.rig.written()
    assert t.rig.writer.orphans == []


# ====================================================================== flow 3 (item 11)


def _open_gate_at_frame(t: TeeRig) -> int:
    """Watch frames until the gate is open (ok ack). The index of the last frame."""
    t.core.tee.status = None
    k = 0
    while t.core.tee.gate != "open":
        _frames(t, [k])
        k += 1
        assert k < 100
    return k - 1


def test_shot_right_after_the_last_watch_frame_keeps_its_frame(tmp_path: Path) -> None:
    """Review flow 3: a radar trigger 10 ms after the trigger of the last watch frame. The
    shot frame stays in the ring for the shot record."""
    t = _armed_and_watching(tmp_path)
    k = _open_gate_at_frame(t)
    fk_s = (t.start_us + k * PERIOD_US) / 1e6
    t.watch_stop()
    t.state(gate="open", watch=False)
    trigger_s = fk_s + 0.010
    shot_frame_t = trigger_s + 0.000031 + DELAY_S
    n_before = len(t.w.feeds("a"))
    for camera in ("a", "b"):
        t.rig.frame(camera, shot_frame_t)
    t.rig.run_jobs()
    assert [c[2] for c in t.w.feeds("a")][n_before:] == []  # not fed as a watch frame
    t.rig.feed(_shot_lines(t, trigger_s), at_s=trigger_s + 0.2)
    t.tick(trigger_s + 3.0)
    rec = t.rig.writer.records[-1]
    for c in ("a", "b"):
        assert [f.status for f in rec.cameras[c].frames][:1] == ["ok"]


def test_a_late_watch_frame_is_not_the_shot_frame(tmp_path: Path) -> None:
    """Review flow 3: the last watch frame arrives after the gate opened and before the shot
    frame: at the shot record it is a watch frame; the shot frame goes into the record."""
    t = _armed_and_watching(tmp_path)
    _frames(t, list(range(0, 30)))
    assert t.core.tee.gate == "open"
    k = t.frame_i  # the frame of the schedule after the ack (it arrives late)
    fk_s = (t.start_us + k * PERIOD_US) / 1e6
    trigger_s = fk_s + 0.008
    watch_t, shot_t = fk_s + DELAY_S, trigger_s + 0.000031 + DELAY_S
    t.rig.clock.set_ns(round(fk_s * S))
    t.core.tee.runs[-1].stop_ns = round(fk_s * S) + 1_000_000  # the stop after frame k
    for camera in ("a", "b"):
        t.rig.frame(camera, watch_t)
        t.rig.frame(camera, shot_t)
    t.rig.run_jobs()
    t.rig.feed(_shot_lines(t, trigger_s), at_s=trigger_s + 0.2)
    t.tick(trigger_s + 3.0)
    rec = t.rig.writer.records[-1]
    for c in ("a", "b"):
        first = rec.cameras[c].frames[0]
        assert first.status == "ok"
        assert first.frame_delay_ms is not None and first.frame_delay_ms > 25  # not 22 ms


def test_waiting_frames_become_watch_frames_without_a_shot(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    k = _open_gate_at_frame(t)
    late_t = (t.start_us + k * PERIOD_US) / 1e6 + DELAY_S + 0.005
    n = len(t.w.feeds("a"))
    for camera in ("a", "b"):
        t.rig.frame(camera, late_t)
    t.rig.run_jobs()
    assert len(t.w.feeds("a")) == n  # it waits for the shot record
    t.tick(late_t + 1.6)  # radar_post_ms + 0.5 s: a watch frame
    assert len(t.w.feeds("a")) == n + 1
    t.rig.at(late_t + 20)
    t.rig.written()
    assert t.rig.writer.orphans == []


# ====================================================================== flow 7


def test_no_auto_report_when_the_user_reported_first(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    t.watch_frames(1.5)
    t.watch_stop()
    t.state(gate="open", watch=False)
    trigger_s = t.rig.clock.now_ns() / S + 0.5
    t.rig.at(trigger_s + 0.03)
    for camera in ("a", "b"):
        t.rig.frame(camera, trigger_s + 0.000031 + DELAY_S)
    t.rig.feed(_shot_lines(t, trigger_s), at_s=trigger_s + 0.2)
    t.tick(trigger_s + 0.25)
    rec = t.rig.writer.records[-1]
    t.core.handle(cmd.ToggleReport("false_trigger"))  # the user reports first
    t.state(gate="closed", watch=True)
    t.watch_start(trigger_s + 2.3)
    t.watch_frames(0.7)
    t.rig.written()
    labels = t.core.labels.get(rec.number).labels  # type: ignore[union-attr]
    assert labels.tee is not None and labels.tee.gone == "still_there"
    assert [h.source for h in labels.history if h.field == "reports.false_trigger"] == ["key"]
    reports = [e for e in t.rig.jsonl() if e.get("type") == "report"]
    assert not any(e.get("source") == AUTO for e in reports)
    assert not any("marked it as a false trigger" in m for m in t.rig.messages())


# ====================================================================== flow 10


def test_stream_gone_check_waits_for_the_lock_out(tmp_path: Path) -> None:
    t = TeeRig(tmp_path, mode="stream")
    t.enable(lit=False)
    t.tick(1.1)
    t.arm()
    image, *_ = t.scene.image_for(0, 0, None)
    tt = 1.2
    while t.core.tee.gate != "open" and tt < 4.0:
        for camera in ("a", "b"):
            t.rig.frame(camera, tt, image=np.array(image))  # type: ignore[arg-type]
        t.tick(tt)
        tt += 0.05
    t.state(gate="open", watch=False)
    t.rig.feed(_shot_lines(t, tt), at_s=tt + 0.13)  # radar_post_ms 100 + the send time
    g = t.core.tee.gone
    assert g is not None and g.start_ns is None
    t.rig.clock.set_ns(round((tt + 0.3) * S))
    t.state(gate="closed", watch=False)  # an extension during the lock-out (500 ms)
    assert g.start_ns is None
    t.rig.clock.set_ns(round((tt + 0.65) * S))  # after radar_post_ms + lockout_ms
    t.state(gate="closed", watch=False)
    assert g.start_ns is not None


# ====================================================================== flow 12


def test_mixed_camera_modes_refuse_the_tee_watcher(tmp_path: Path) -> None:
    w = FakeTeeWatcher()
    rig = Rig(tmp_path, modes={"a": "trigger", "b": "stream"}, tee_factory=lambda: w)
    rig.ready(proto=3)
    rig.core.handle(cmd.SetTeeWatch(True, TeeWatchConfig(zones=dict(ZONES))))  # type: ignore[arg-type]
    rig.run_jobs()
    assert rig.core.tee.session_reason() == MIXED_MODES
    assert rig.of(out.TeeEvent)[-1].reason == MIXED_MODES
    # One camera with a zone: its mode counts.
    rig.core.handle(cmd.SetTeeWatch(True, TeeWatchConfig(zones={"b": ZONES["b"]})))
    assert rig.core.tee.session_reason() == "" and rig.core.tee.session_mode() == "stream"


def test_camera_reconnect_forgets_its_delay(tmp_path: Path) -> None:
    from flopshot.cameras.service import CameraEvent

    t = TeeRig(tmp_path)
    t.core.tee._delays["a"].append(30_000_000)
    t.core.tee._learned["a"] = 1.0
    t.core.handle(CameraEvent("a", "connected", t.rig.clock.now_ns(), "camera A", {}))
    assert not t.core.tee._delays["a"] and "a" not in t.core.tee._learned


def test_feed_results_attach_to_their_own_run(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    t.scene.remove()
    old_run = t.core.tee.runs[-1]
    # Frames of the first run wait in the ring when the next run starts.
    for i in range(3):
        ts = (t.start_us + i * PERIOD_US) / 1e6 + DELAY_S
        for camera in ("a", "b"):
            t.rig.frames.push(
                __import__("flopshot.cameras.interface", fromlist=["Frame"]).Frame(
                    camera,
                    1000 + i,
                    round(ts * S),
                    np.zeros((100, 160), np.uint8),
                    "png-gray8",
                    160,
                    100,
                )
            )
    t.rig.clock.set_ns(round(((t.start_us + 2 * PERIOD_US) / 1e6 + 0.04) * S))
    old_run.delay.update({"a": DELAY_S * 1e9, "b": DELAY_S * 1e9})  # measured before
    t.watch_stop("stop")
    t.watch_start(2.5)
    t.rig.run_jobs()
    assert old_run.means.get("a") and len(old_run.means["a"]) == 3
    assert not t.core.tee.runs[-1].means.get("a")


def test_trigger_rate_only_with_protocol_3(tmp_path: Path) -> None:
    rates: list[tuple[str, float]] = []
    for proto in (2, 3):
        rates.clear()
        rig = Rig(tmp_path / str(proto), tee_factory=FakeTeeWatcher)
        rig.frames.set_trigger_rate = lambda c, hz: rates.append((c, hz))  # type: ignore[attr-defined]
        rig.ready(proto=proto)
        rig.core.handle(cmd.SetTeeWatch(True, TeeWatchConfig(zones=dict(ZONES))))  # type: ignore[arg-type]
        rig.at(1.5)
        assert ("a", 19.0) in rates if proto == 3 else all(hz == 0 for _, hz in rates)


# ====================================================================== N1, N2


def test_session_end_stops_first_with_a_ball_present_on_its_way(tmp_path: Path) -> None:
    """Review N1: the session end does not wait for the ack of 'ball present': 'stop' goes
    at once, and again after it (the last command)."""
    t = _armed_and_watching(tmp_path)
    release = threading.Event()
    real = t.rig.link.request

    def request(command: str, timeout: float | None = None) -> Any:
        if command == "ball present":
            t.rig.link.commands.append(command)
            release.wait(5.0)
            return reply(
                "ball", text="Refused: The command 'stop' or 'disarm' came first.", ok=False
            )
        return real(command, timeout)

    t.rig.link.request = request  # type: ignore[method-assign]
    arm_link = t.core.arm._arm_link
    assert arm_link is not None
    worker = threading.Thread(target=lambda: arm_link.request("ball present"))
    worker.start()
    while "ball present" not in t.rig.link.commands:
        time.sleep(0.001)

    # Review N12: the stop of the session start is in the list already: wait for one more.
    stops_before = t.rig.link.commands.count("stop")

    def release_after_stop() -> None:
        while t.rig.link.commands.count("stop") <= stops_before:
            time.sleep(0.001)
        release.set()

    helper = threading.Thread(target=release_after_stop)
    helper.start()
    t.core.config = dataclasses.replace(t.core.config, end_grace_s=0.01)
    started = time.monotonic()
    t.core.handle(cmd.EndSession())
    helper.join(2)
    worker.join(2)
    sent = t.sent()
    i = sent.index("ball present")
    assert sent[i + 1 :] == ["stop", "stop"]
    assert time.monotonic() - started < GATE_OPEN_TIMEOUT_S


def test_a_late_stop_ack_after_state_idle_gives_no_warning(tmp_path: Path) -> None:
    """Review N2: the firmware answers a 'stop' during 'ball present' late; the state idle
    record came first: no "'stop' was not done" warning."""
    t = _armed_and_watching(tmp_path)
    t.rig.link.replies["stop"] = RequestTimeout("no ack for 'stop'")
    t.core.handle(cmd.Stop())
    t.rig.feed(['@{"t":"state","state":"idle","reason":"stop","fault":false}'])
    t.rig.run_jobs()
    assert not [m for m in t.rig.messages("warning") if "'stop' was not done" in m]
    assert any("'stop' was not done" in m for m in t.rig.messages("info"))


# ====================================================================== item 4: stored delay


def test_camera_delay_is_kept_for_the_next_session(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    t.watch_frames(1.5)
    t.watch_stop()
    t.state(gate="open", watch=False)
    trigger_s = t.rig.clock.now_ns() / S + 0.5
    t.rig.at(trigger_s + 0.03)
    for camera in ("a", "b"):
        t.rig.frame(camera, trigger_s + 0.000031 + DELAY_S)
    t.rig.feed(_shot_lines(t, trigger_s), at_s=trigger_s + 0.2)
    t.tick(trigger_s + 0.25)
    t.rig.written()
    data = json.loads((t.rig.session.folder / "session.json").read_text("utf-8"))
    delays = data["settings"]["tee_watch_camera_delay_ms"]
    assert abs(delays["a"] - DELAY_S * 1000) < 0.1
    assert data["settings"]["tee_watch"]["enabled"] is True  # the other key stays
    # A new session in the same data root starts with the delay.
    t.rig.session.close()
    later = Rig(tmp_path, tee_factory=FakeTeeWatcher)
    known = later.core.tee._known_delay("a")
    assert known is not None and abs(known - DELAY_S * 1e9) < 1e5


def test_reopened_session_shows_its_settings_in_the_event(tmp_path: Path) -> None:
    """Review m5 (core part): TeeEvent.config and config_enabled from the loaded settings."""
    from flopshot.storage.session import Session

    t = TeeRig(tmp_path)
    config = TeeWatchConfig(
        zones=dict(ZONES),  # type: ignore[arg-type]
        still_s=1.5,
        ball_r_ref_px={"a": 21.5},
        image_sizes={"a": (160, 100)},
    )
    t.core.handle(cmd.SetTeeWatch(True, config))
    t.rig.written()
    folder = t.rig.session.folder
    t.rig.session.close()
    session = Session.open(folder)
    try:
        from flopshot.storage.tee import read_tee_settings

        stored = read_tee_settings(session.info)
        assert stored is not None and stored[1] == config and stored[2] == []
    finally:
        session.close()


@pytest.mark.parametrize("proto", [3])
def test_tee_event_config_after_load(tmp_path: Path, proto: int) -> None:
    t = TeeRig(tmp_path, proto=proto)
    config = TeeWatchConfig(zones=dict(ZONES), still_s=1.5)  # type: ignore[arg-type]
    t.core.handle(cmd.SetTeeWatch(False, config))
    t.rig.written()
    folder = t.rig.session.folder
    t.rig.session.close()
    from flopshot.core.core import Core
    from flopshot.storage.session import Session

    session = Session.open(folder)
    events: list[Any] = []
    core = Core(
        session=session,
        clock=t.rig.clock,
        link=None,
        frames=t.rig.frames,
        writer=t.rig.writer,
        listeners=[events.append],
        link_jobs=t.rig.link_jobs,
        disk_jobs=t.rig.disk_jobs,
        arm_jobs=t.rig.arm_jobs,
        gate_jobs=t.rig.gate_jobs,
        tee_jobs=t.rig.tee_jobs,
        tee_factory=FakeTeeWatcher,
    )
    core.tee.publish(force=True)
    ev = [e for e in events if isinstance(e, out.TeeEvent)][-1]
    assert ev.config == config and ev.config_enabled is False
    session.close()


def test_early_lit_views_without_judgement_give_no_fault(tmp_path: Path) -> None:
    """The detector gives flash_seen None until it has an unlit reference (the first lit
    frames of a run): with a working strobe that is no fault."""
    t = _armed_and_watching(tmp_path)
    t.scene.remove()
    real_feed = t.w.feed
    lit_count = {"a": 0, "b": 0}

    def feed(camera, tt, image, lit):  # type: ignore[no-untyped-def]
        view = real_feed(camera, tt, image, lit)
        if lit:
            lit_count[camera] += 1
            if lit_count[camera] <= 3:
                return dataclasses.replace(view, flash_seen=None)
        return view

    t.w.feed = feed  # type: ignore[method-assign]
    t.watch_frames(5.0)
    assert not tee_problems(t.rig)
    assert t.tee_events()[-1].flash_ok is True
