"""Round 2 of the app review fixes, core part (review N1-N18, X1-X8). Each test was a
reviewer's proof of a defect; it now asserts the fixed behaviour.

The rig of tests/test_tee_core.py: a manual clock, a fake link, the real frame rings, manual
job runners and the fake detector (tests/tee_fake.py), or the real detector where the finding
needs it.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import Rig, S, reply
from tee_fake import FakeTeeWatcher
from test_tee_core import DELAY_S, PERIOD_US, ZONES, TeeRig, _armed_and_watching
from test_tee_review_fixes import _shot_lines

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import tee as tee_mod
from flopshot.core.tee_phase import best_shift, shift_noise
from flopshot.link.client import (
    LinkDisconnected,
    LinkNotConnected,
    LinkReady,
    RequestTimeout,
)
from flopshot.link.protocol import dumps_record
from flopshot.teewatch.types import GoneResult, TeeStatus, TeeWatchConfig, TeeZone

P = PERIOD_US / 1e6
REFUSED = "Refused: change the watch settings while the strobe is disarmed."


def _tick_record(t: TeeRig) -> None:
    rec = {"t": "watch", "ev": "tick", "frames": t.frame_i, "flashes": t.frame_i // 2}
    rec.update({"no_shutter": 0, "late": 0, "gated": 0})
    t.rig.feed([dumps_record(rec)])
    t.rig.run_jobs()


def _stream_open(tmp_path: Path) -> tuple[TeeRig, float]:
    """Stream mode, armed, the ball placed: the gate is open (ok ack and state record)."""
    t = TeeRig(tmp_path, mode="stream")
    t.enable()
    t.tick(1.1)
    t.arm()
    image, *_ = t.scene.image_for(0, 0, None)
    tt = 1.2
    while t.core.tee.gate != "open":
        for camera in ("a", "b"):
            t.rig.frame(camera, tt, image=np.array(image))  # type: ignore[arg-type]
        t.tick(tt)
        tt += 0.02
        assert tt < 4.0
    t.state(gate="open", watch=False)
    return t, tt


# ====================================================================== N1 and X8


def test_moving_does_not_close_the_gate_in_stream_mode(tmp_path: Path) -> None:
    """Review N1: the club at address or the takeaway makes the ball "moving" for a moment;
    the ball is there: no 'ball absent'. The ball leaves: 'ball absent' after 0.5 s."""
    t, tt = _stream_open(tmp_path)
    n = t.sent().count("ball absent")
    image, *_ = t.scene.image_for(0, 0, None)
    end = tt + 1.5
    k = 0
    while tt < end:  # the ball moves by 4 px each frame: "moving" all the time
        t.scene.move(4.0 if k % 2 == 0 else -4.0, 0.0)
        moved, *_ = t.scene.image_for(0, 0, None)
        for camera in ("a", "b"):
            t.rig.frame(camera, tt, image=np.array(moved))  # type: ignore[arg-type]
        t.tick(tt)
        tt += 0.02
        k += 1
    assert t.core.tee.status is not None and t.core.tee.status.state == "moving"
    assert t.sent().count("ball absent") == n and t.core.tee.gate == "open"
    t.scene.remove()
    empty, *_ = t.scene.image_for(0, 0, None)
    first_empty = tt
    while t.sent().count("ball absent") == n:
        for camera in ("a", "b"):
            t.rig.frame(camera, tt, image=np.array(empty))  # type: ignore[arg-type]
        t.tick(tt)
        tt += 0.02
        assert tt < first_empty + 1.5
    assert tt - first_empty >= tee_mod.ABSENT_AFTER_S


@pytest.mark.parametrize("state", ["no_ball", "outside", "several", "dark", "off"])
def test_the_states_that_show_the_ball_left(state: str) -> None:
    assert state in tee_mod.LEFT_STATES
    assert "moving" not in tee_mod.LEFT_STATES and "placed" not in tee_mod.LEFT_STATES


def test_takeaway_does_not_close_the_gate_with_the_real_detector(tmp_path: Path) -> None:
    """Review N1 with the real detector (the reviewer's scene, stream mode): a club head
    beside the still ball, then the takeaway. The app does not close the gate during the
    backswing."""
    import cv2

    from flopshot.teewatch import TeeWatcher

    w, h, ball, radius = 640, 400, (322, 198), 18
    zone = TeeZone(320, 200, 40)

    def image(club_x: float | None, seed: int) -> np.ndarray:
        img = np.full((h, w), 30.0)
        if club_x is not None:
            x0 = round(ball[0] - radius - 10 - 60 - club_x)
            cv2.rectangle(img, (x0, ball[1] - 10), (x0 + 60, ball[1] + 28), 110.0, -1)
        cv2.circle(img, (ball[0] * 16, ball[1] * 16), radius * 16, 160.0, -1, cv2.LINE_AA, 4)
        img += np.random.default_rng(seed).normal(0, 2.0, img.shape)
        np.rint(img, out=img)  # in place: fewer large temporary arrays
        np.clip(img, 0, 255, out=img)
        return img.astype(np.uint8)

    rig = Rig(tmp_path, modes={"a": "stream", "b": "stream"}, tee_factory=TeeWatcher)
    core = rig.core
    rig.link.replies["ball present"] = reply("ball", text="Ball gate open for 120 s.")
    rig.link.replies["ball absent"] = reply("ball", text="The ball gate is closed.")
    rig.at(1.0)
    rig.ready(proto=3)
    cfg = TeeWatchConfig(zones={"a": zone, "b": zone}, ball_r_ref_px={"a": 18.0, "b": 18.0})
    core.handle(cmd.SetTeeWatch(True, cfg))
    rig.run_jobs()
    rig.at(1.1)
    rig.run_jobs()
    core.handle(cmd.Ready())
    rig.run_jobs()

    def state(gate: str) -> None:
        rec = {"t": "state", "state": "ready", "mode": "normal", "seconds": 300}
        rec.update({"gate": gate, "watch": False})
        rig.feed([dumps_record(rec)])
        rig.run_jobs()

    state("closed")
    log: list[tuple[float, str]] = []
    n_sent, tt, i = 0, 1.2, 0
    while tt < 6.0:
        x: float | None = 0.0 if tt < 4.0 else 3000.0 * (tt - 4.0) ** 2
        if x is not None and x > 400:
            x = None
        img = image(x, i)
        for camera in ("a", "b"):
            rig.frame(camera, tt, image=img)
        rig.at(tt)
        rig.run_jobs()
        for c in rig.link.commands[n_sent:]:
            if c.startswith("ball"):
                log.append((round(tt, 2), c))
                state("open" if c == "ball present" else "closed")
        n_sent = len(rig.link.commands)
        tt += 0.05
        i += 1
    present = [t for t, c in log if c == "ball present"]
    absent = [t for t, c in log if c == "ball absent"]
    assert present and present[0] < 4.0, log  # the gate opened while the club was still
    # A normal swing reaches the ball 0.9 s to 1.4 s after the takeaway (4.0 s).
    assert not [t for t in absent if 4.0 < t < 4.9], log


# ====================================================================== X3


def test_stream_cameras_stall_with_the_gate_open(tmp_path: Path) -> None:
    """Review X3: no frames from the cameras: the status becomes "stale" (event too) and
    'ball absent' goes; the indicator does not stay at TEE READY with an old status."""
    t, tt = _stream_open(tmp_path)
    n = t.sent().count("ball absent")
    end = tt + 3.0
    while tt < end:  # no frames
        t.tick(tt)
        tt += 0.1
    assert t.sent().count("ball absent") == n + 1
    ev = t.tee_events()[-1]
    assert ev.status is not None and ev.status.state == "stale"


def test_an_old_status_is_not_placed_for_the_gate(tmp_path: Path) -> None:
    t, tt = _stream_open(tmp_path)
    status = t.core.tee.status
    assert status is not None and status.state == "placed"
    assert t.core.tee._fresh_state(status, status.t + 0.4) == "placed"
    assert t.core.tee._fresh_state(status, status.t + tee_mod.STATUS_FRESH_S + 0.01) == "stale"


# ====================================================================== N2


def test_a_fresh_session_sends_no_settings_in_the_event(tmp_path: Path) -> None:
    """Review N2: a new session without SetTeeWatch: TeeEvent.config is None (the windows
    keep the remembered settings). After SetTeeWatch: the settings."""
    t = TeeRig(tmp_path)
    t.tick(1.1)
    t.core.tee.publish(force=True)
    events = t.tee_events()
    assert events and all(e.config is None for e in events)
    t.enable()
    ev = t.tee_events()[-1]
    assert ev.config is not None and ev.config.zones == ZONES and ev.config_enabled


# ====================================================================== N6


@pytest.mark.parametrize("delay_ms", [30.0, 45.0, 70.0, 120.0, 135.0])
def test_no_orphan_watch_frames_with_a_long_unknown_camera_delay(
    tmp_path: Path, delay_ms: float
) -> None:
    """Review N6: no shot record yet, no saved delay: only the phase is known. The frames
    that the firmware triggered before 'ball present' come after it: they are watch frames,
    not orphans."""
    t = _armed_and_watching(tmp_path)
    d = delay_ms / 1e3

    def frames(seconds: float) -> None:
        for _ in range(round(seconds / P)):
            i = t.frame_i
            t.frame_i += 1
            trig = (t.start_us + i * PERIOD_US) / 1e6
            image, *_ = t.scene.image_for(i, 0, "lit" if i % 2 == 0 else "unlit")
            ts = trig + d
            t.rig.clock.set_ns(round(ts * S))
            for camera in ("a", "b"):
                t.rig.frame(camera, ts, image=np.array(image))  # type: ignore[arg-type]
            t.rig.run_jobs()
            if i % 4 == 0:
                t.tick(ts)

    n = 0
    while "ball present" not in t.sent():
        frames(0.05)
        n += 1
        assert n < 200
    t_bp = t.rig.clock.now_ns() / S
    last = int((t_bp * 1e6 - t.start_us) // PERIOD_US)  # the last frame that it triggered
    t.watch_stop()
    t.state(gate="open", watch=False)
    while t.frame_i <= last:
        frames(P)
    t.rig.at(t.rig.clock.now_ns() / S + 30.0)
    t.rig.run_jobs()
    t.rig.written()
    assert t.rig.writer.orphans == []


# ====================================================================== N7


def _session_with_delay(tmp_path: Path) -> TeeRig:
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
    return t


def test_the_saved_delay_has_its_source(tmp_path: Path) -> None:
    t = _session_with_delay(tmp_path)
    data = json.loads((t.rig.session.folder / "session.json").read_text("utf-8"))
    source = data["settings"]["tee_watch_camera_delay_source"]
    assert source["a"] == {"mode": "trigger", "camera": "test://a"}


def test_a_saved_delay_only_for_the_same_camera_and_mode(tmp_path: Path) -> None:
    """Review N7: the next session uses the delay only for the same camera in trigger mode."""
    t = _session_with_delay(tmp_path)
    t.rig.session.close()
    same = Rig(tmp_path, tee_factory=FakeTeeWatcher)
    assert same.core.tee._known_delay("a") is not None
    same.session.close()
    stream = Rig(tmp_path, modes={"a": "stream", "b": "stream"}, tee_factory=FakeTeeWatcher)
    assert stream.core.tee._known_delay("a") is None
    stream.session.close()

    other = Rig(tmp_path, tee_factory=FakeTeeWatcher)
    other.frames.identity = lambda camera: None  # type: ignore[method-assign]
    other.core.tee.on_camera_connected("a")  # the first connect: another (unknown) camera
    assert other.core.tee._known_delay("a") is None


def test_a_reconnect_forgets_the_saved_delay(tmp_path: Path) -> None:
    t = _session_with_delay(tmp_path)
    t.rig.session.close()
    later = Rig(tmp_path, tee_factory=FakeTeeWatcher)
    tee = later.core.tee
    tee.on_camera_connected("a")  # the first connect: the same camera
    assert tee._known_delay("a") is not None
    tee.on_camera_connected("a")  # a reconnect: possibly another device
    assert tee._known_delay("a") is None


@pytest.mark.parametrize("kind", ["off", "stream", "sim"])
def test_no_delay_is_saved_from_these_sessions(tmp_path: Path, kind: str) -> None:
    t = TeeRig(tmp_path, mode="stream" if kind == "stream" else "trigger")
    if kind != "off":
        t.enable()
    if kind == "sim":
        hello = dataclasses.replace(t.core.hello, raw={**t.core.hello.raw, "sim": True})
        t.core.hello = hello
    t.tick(1.1)
    t.core.tee._delays["a"].append(30_000_000)
    t.core.tee._write_delays()
    t.rig.written()
    data = json.loads((t.rig.session.folder / "session.json").read_text("utf-8"))
    assert "tee_watch_camera_delay_ms" not in data.get("settings", {})


# ====================================================================== N8


def test_a_watch_record_ends_the_doubt_about_the_gate(tmp_path: Path) -> None:
    """Review N8 (the reviewer's proof, inverted): the link drops during 'ball present';
    'ball absent' fails too. The link comes back: 'ball absent' goes again at once, and the
    watch records (firmware R13: the gate is closed) end the doubt."""
    t = _armed_and_watching(tmp_path)
    t.rig.link.replies["ball present"] = LinkNotConnected("the port closed during the request")
    t.rig.link.replies["ball absent"] = LinkNotConnected("the port is not open")
    t.watch_frames(1.5)
    assert t.sent().count("ball present") == 1
    assert t.core.tee._gate_unknown and t.core.tee.gate == "open"  # a doubt shows as open
    hello, rel = t.core.hello, t.core.relation(t.core.boot_id)
    n_absent = t.sent().count("ball absent")
    t.core.handle(LinkDisconnected(t.rig.clock.now_ns(), "tcp", "gone"))
    t.rig.link.replies["ball absent"] = reply("ball", text="The ball gate was not open.")
    t.core.handle(LinkReady(t.rig.clock.now_ns(), hello, rel))
    t.rig.run_jobs()
    assert t.sent().count("ball absent") == n_absent + 1  # at the link ready
    assert not t.core.tee._gate_unknown and t.core.tee.gate == "closed"
    # The same with only a tick record (the absent ack lost).
    t.core.tee._gate_unknown, t.core.tee.gate = True, "open"
    _tick_record(t)
    ev = t.tee_events()[-1]
    assert not t.core.tee._gate_unknown and ev.gate == "closed"


def test_a_failed_ball_absent_goes_again(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    t.rig.link.replies["ball present"] = RequestTimeout("no ack")
    t.rig.link.replies["ball absent"] = RequestTimeout("no ack")
    t.watch_frames(1.5)
    n = t.sent().count("ball absent")
    assert n == 1 and t.core.tee._gate_unknown
    now = t.rig.clock.now_ns() / S
    t.tick(now + 0.5)
    assert t.sent().count("ball absent") == 1  # not at once
    del t.rig.link.replies["ball absent"]
    t.tick(now + tee_mod.ABSENT_RETRY_S + 0.1)
    assert t.sent().count("ball absent") == 2
    assert not t.core.tee._gate_unknown and t.core.tee.gate == "closed"


# ====================================================================== N9


def test_the_idle_settings_go_again_after_some_seconds_not_each_tick(tmp_path: Path) -> None:
    """Review N9 (the reviewer's proof, inverted): the controller refuses the watch settings
    in IDLE (it is armed by somebody else): not 600 commands in 5 s."""
    t = TeeRig(tmp_path)
    t.rig.link.settings.update(
        {"watch_hz": 19, "watch_flash_div": 2, "ball_gate": 1, "ball_hold_s": 60}
    )
    for c in ("set watch_hz 0", "set ball_gate 0", "set watch_flash_div 0", "set ball_hold_s 120"):
        t.rig.link.replies[c] = reply("set", ok=False, text=REFUSED)
    t.enable()
    n0 = len(t.sent())
    for k in range(100):  # 5 s of ticks
        t.tick(1.1 + 0.05 * k)
    jobs = t.sent()[n0:].count("get") // 2  # each job: a get, the sets, a last get
    assert 1 <= jobs <= 2
    t.tick(1.1 + 5.0 + tee_mod.IDLE_RETRY_S)
    assert t.sent()[n0:].count("get") // 2 == jobs + 1


# ====================================================================== X2


def _lost_arm_ack(tmp_path: Path) -> TeeRig:
    """The firmware arms and sends its state record; only the ack of 'ready' is lost."""
    t = TeeRig(tmp_path)
    t.enable()
    t.tick(1.1)
    link = t.rig.link
    real = link.request

    def request(command: str, timeout: float | None = None) -> Any:
        if command.startswith("ready "):
            link.commands.append(command)
            rec = {"t": "state", "state": "ready", "mode": "normal", "seconds": 300}
            rec.update({"gate": "closed", "watch": False})
            t.rig.feed([dumps_record(rec)])
            raise RequestTimeout("no ack for 'ready 300'")
        return real(command, timeout)

    link.request = request  # type: ignore[method-assign]
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    link.request = real  # type: ignore[method-assign]
    assert link.settings["ball_gate"] == 1 and link.settings["watch_hz"] == 19
    return t


def test_a_lost_ack_of_the_arm_command_keeps_the_settings_result(tmp_path: Path) -> None:
    """Review X2 (the reviewer's proof, inverted): the firmware armed with the gate, only the
    ack was lost. The tee watcher operates: 'ball present' goes, and the health check runs."""
    t = _lost_arm_ack(tmp_path)
    t.watch_start(2.0)
    t.state(gate="closed", watch=True)
    assert t.core.arm.owned and t.core.tee.arm_prep is not None and t.core.tee.active
    t.watch_frames(1.6)
    assert "ball present" in t.sent()


def test_a_lost_ack_of_the_arm_command_keeps_the_health_check(tmp_path: Path) -> None:
    t = _lost_arm_ack(tmp_path)
    t.watch_start(2.0)
    t.state(gate="closed", watch=True)
    t.scene.remove()
    t.watch_frames(5.0, lit_ok=False)
    assert t.rig.of(out.FaultRaised)


# ====================================================================== X4 and X5


def _open_gate(t: TeeRig) -> None:
    k = 0
    while t.core.tee.gate != "open":
        t.watch_frames(P)
        k += 1
        assert k < 100


def test_a_watch_frame_of_before_the_shot_does_not_count_in_the_gone_check(
    tmp_path: Path,
) -> None:
    """Review X4 (the reviewer's proof, inverted): the image of the last watch frame comes
    after the ok ack (the reset). It does not count: the ball has gone."""
    t = _armed_and_watching(tmp_path)
    _open_gate(t)
    while t.frame_i % 2 != 0:
        t.frame_i += 1
    stop_s = (t.start_us + (t.frame_i + 0.9) * PERIOD_US) / 1e6
    t.core.tee.runs[-1].stop_ns = round(stop_s * S)
    t.watch_frames(P)  # one lit frame with the ball, after the ack
    t.watch_stop()
    t.state(gate="open", watch=False)
    trigger_s = t.rig.clock.now_ns() / S + 0.5
    t.rig.feed(_shot_lines(t, trigger_s), at_s=trigger_s + 0.2)
    t.tick(trigger_s + 3.0)
    t.state(gate="closed", watch=True)
    t.watch_start(trigger_s + 3.1)
    t.scene.remove()
    t.watch_frames(0.7)
    t.rig.written()
    number = t.rig.writer.records[-1].number
    labels = t.core.labels.get(number).labels
    assert labels.tee is not None and labels.tee.gone == "gone"


def test_an_ok_ack_after_the_shot_record_does_not_open_the_gate(tmp_path: Path) -> None:
    """Review X5 (the reviewer's proof, inverted): the shot record comes before the ok ack of
    'ball present': the gate stays closed (R12), and the gone check has its 'before'."""
    t = _armed_and_watching(tmp_path)
    t.watch_frames(0.9)
    k = 0
    while not t.rig.gate_jobs.queued:
        i = t.frame_i
        t.frame_i += 1
        ts = (t.start_us + i * PERIOD_US) / 1e6 + DELAY_S
        image, *_ = t.scene.image_for(i, 0, "lit" if i % 2 == 0 else "unlit")
        t.rig.clock.set_ns(round(ts * S))
        for camera in ("a", "b"):
            t.rig.frame(camera, ts, image=np.array(image))  # type: ignore[arg-type]
        for d in t.rig.tee_jobs.run():
            t.core.handle(d)
        k += 1
        assert k < 50
    done = t.rig.gate_jobs.run()  # the firmware opened the gate, the ack is on its way
    t.watch_stop()
    t.state(gate="open", watch=False)
    trigger_s = t.rig.clock.now_ns() / S + 0.01
    t.rig.feed(_shot_lines(t, trigger_s)[:1], at_s=trigger_s + 0.02)  # the shot record first
    assert t.core.tee.gate == "closed"
    for d in done:
        t.core.handle(d)  # the ok ack now
    assert t.core.tee.gate == "closed"
    assert t.core.tee.gone is not None and t.core.tee.gone.before is not None


# ====================================================================== X7


def test_the_gate_ends_with_the_arm_that_the_arm_manager_ends(tmp_path: Path) -> None:
    """Review X7: the link is lost with the gate open; the arm time ends: the event shows no
    gate (no TEE READY from an old value)."""
    t = _armed_and_watching(tmp_path)
    t.watch_frames(1.5)
    assert t.core.tee.gate == "open"
    t.watch_stop()
    t.state(gate="open", watch=False)
    t.core.handle(LinkDisconnected(t.rig.clock.now_ns(), "tcp", "gone"))
    assert t.tee_events()[-1].gate == "open"  # armed: the firmware keeps the gate
    t.tick(400.0)
    ev = t.tee_events()[-1]
    assert t.core.arm.controller == "idle" and ev.gate is None and not ev.watch


def test_a_link_loss_without_an_arm_clears_the_gate(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    t.core.arm.controller = "idle"  # the app thinks: no arm (a lost state record)
    t.core.handle(LinkDisconnected(t.rig.clock.now_ns(), "tcp", "gone"))
    ev = t.tee_events()[-1]
    assert ev.gate is None and not ev.watch
    assert t.core.tee._open_run() is None


# ====================================================================== A1 and N13


def test_the_reason_of_a_refused_prep_shows_in_the_arm_state(tmp_path: Path) -> None:
    """Review N13: the arm state says why the arm did not go (not "Arm requested.")."""
    t = TeeRig(tmp_path)
    t.enable()
    t.tick(1.1)
    t.rig.link.settings.update(
        {"watch_hz": 19, "watch_flash_div": 2, "ball_gate": 1, "ball_hold_s": 60}
    )
    for c in ("set watch_hz 0", "set ball_gate 0", "set watch_flash_div 0", "set ball_hold_s 120"):
        t.rig.link.replies[c] = reply("set", ok=False, text=REFUSED)
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    arm = t.rig.of(out.ArmState)[-1]
    assert not arm.armed and "Arm requested" not in arm.text
    assert "not known" in arm.text and "Ready not sent" in arm.text
    for c in ("set watch_hz 0", "set ball_gate 0", "set watch_flash_div 0", "set ball_hold_s 120"):
        del t.rig.link.replies[c]
    t.core.handle(cmd.Ready())  # R works after
    t.rig.run_jobs()
    assert t.sent()[-1].startswith("ready ") and t.core.tee.arm_prep is not None
    assert t.core.tee.arm_prep.on


# ====================================================================== X1


def test_a_new_arm_needs_the_still_time_again_real_detector(tmp_path: Path) -> None:
    """Review X1 (the reviewer's proof, inverted): arm 1 saw the ball 0.5 s; 100 s later arm
    2 does not send 'ball present' in its first frames (the still time starts again)."""
    from flopshot.cameras.test_layer import TeeScene
    from flopshot.teewatch import TeeWatcher

    t = TeeRig(tmp_path)
    t.w = TeeWatcher()  # type: ignore[assignment]
    t.scene = TeeScene(1280, 800, (640.0, 420.0), radius=18, noise=0)
    zone = TeeZone(640, 420, 40)
    t.core.handle(cmd.SetTeeWatch(True, TeeWatchConfig(zones={"a": zone, "b": zone})))
    t.rig.run_jobs()
    t.tick(1.1)
    t.arm()
    t.watch_start(2.0)
    t.state(gate="closed", watch=True)
    t.watch_frames(0.5)
    assert "ball present" not in t.sent()
    t.core.handle(cmd.Stop())
    t.rig.run_jobs()
    t.watch_stop("stop")
    t.rig.feed(['@{"t":"state","state":"idle"}'])
    t.rig.run_jobs()
    t.tick(100.0)
    t.arm()
    t.watch_start(101.0)
    t.state(gate="closed", watch=True)
    t.watch_frames(3 * P + 0.001)
    assert "ball present" not in t.sent()
    t.watch_frames(1.5)
    assert "ball present" in t.sent()  # after the still time of this arm


# ====================================================================== notes


def test_the_health_check_keeps_only_the_cameras_with_a_zone(tmp_path: Path) -> None:
    """Review N14: a camera without a zone gives views; its list does not grow."""
    t = TeeRig(tmp_path)
    config = TeeWatchConfig(zones={"a": ZONES["a"]})
    t.core.handle(cmd.SetTeeWatch(True, config))
    t.rig.run_jobs()
    t.tick(1.1)
    t.arm()
    t.watch_start(2.0)
    t.state(gate="closed", watch=True)
    t.scene.remove()
    t.watch_frames(4.0)
    run = t.core.tee.runs[-1]
    assert "b" not in run.seen
    assert all(len(seen) <= 2 / (2 * P) + 2 for seen in run.seen.values())


def test_held_frames_wait_for_the_lockout_too(tmp_path: Path) -> None:
    """Review N15: the frames at the end of a run that 'ball present' closed wait until
    radar_post_ms + lockout_ms + 0.5 s."""
    t = _armed_and_watching(tmp_path)
    _open_gate(t)
    run = t.core.tee.runs[-1]
    assert run.hold and run.stop_ns is not None and run.hold_until_ns is not None
    wait_ms = (run.hold_until_ns - run.stop_ns) / 1e6
    expected = tee_mod.DEFAULT_RADAR_POST_MS + tee_mod.DEFAULT_LOCKOUT_MS + 500
    settings = t.core.known_settings() or {}
    if isinstance(settings.get("lockout_ms"), int):
        expected = settings.get("radar_post_ms", 100) + settings["lockout_ms"] + 500
    assert abs(wait_ms - expected) < 1


def test_the_index_test_threshold_follows_the_noise() -> None:
    """Review N16: a small but clear difference (2 grey levels, noise 0.2) fixes the index;
    the noise alone (no strobe light) does not."""
    rng = np.random.default_rng(3)
    clear = [(i, 50.0 + (2.0 if i % 2 == 1 else 0.0) + rng.normal(0, 0.2)) for i in range(40)]
    ranked = best_shift(clear, 2)
    assert ranked[0][0] == 1
    noise = shift_noise(clear, 2, 1)
    assert ranked[0][1] >= max(tee_mod.INDEX_MIN_LEVELS, tee_mod.INDEX_NOISE_FACTOR * noise)
    assert ranked[0][1] < 4.0  # below the old threshold (flash_min_delta)
    flat = [(i, 50.0 + rng.normal(0, 2.0)) for i in range(40)]
    ranked = best_shift(flat, 2)
    noise = shift_noise(flat, 2, ranked[0][0])
    assert ranked[0][1] < tee_mod.INDEX_NOISE_FACTOR * noise


def test_a_slow_detector_gives_no_watch_frames_fault(tmp_path: Path) -> None:
    """Review note: the detector falls behind (the feeds are dropped) while the health check
    is due: after 2 s a fault "No watch frames", not silence."""
    t = _armed_and_watching(tmp_path)
    t.scene.remove()  # no ball: the gate stays closed, the watch frames go on
    t.watch_frames(2.2)  # the grace time of the run
    assert not t.rig.of(out.FaultRaised)
    real_run = t.rig.tee_jobs.run
    t.rig.tee_jobs.run = lambda: []  # type: ignore[method-assign]  # the detector hangs
    t.watch_frames(3.0)
    t.rig.tee_jobs.run = real_run  # type: ignore[method-assign]
    faults = [f.text for f in t.rig.of(out.FaultRaised)]
    assert faults and tee_mod.NO_WATCH_FRAMES in faults[0] and "too slow" in faults[0]
    assert "stop" in t.sent()[-3:] or t.rig.stop_jobs.tags.count("arm_stop") >= 2


def test_the_gone_check_ignores_a_forced_result_reset(tmp_path: Path) -> None:
    """The shot start resets the detector in trigger mode (review X4)."""
    t = _armed_and_watching(tmp_path)
    _open_gate(t)
    resets = t.w.count("reset")
    t.watch_stop()
    t.state(gate="open", watch=False)
    trigger_s = t.rig.clock.now_ns() / S + 0.5
    t.w.gone_result = GoneResult("gone", "test", 3)
    t.rig.feed(_shot_lines(t, trigger_s)[:1], at_s=trigger_s + 0.2)
    assert t.w.count("reset") == resets  # queued, not run
    t.rig.run_jobs()
    assert t.w.count("reset") == resets + 1


def test_status_of_an_earlier_arm_is_cleared_at_the_arm_start(tmp_path: Path) -> None:
    """Review X1 (core part): the status and the detector are cleared at each arm start."""
    t = TeeRig(tmp_path)
    t.enable()
    t.tick(1.1)
    t.core.tee.status = TeeStatus(1.1, "placed", {}, 0.0, 0.0, 5.0, "")
    resets = t.w.count("reset")
    t.arm()
    assert t.core.tee.status is None and t.w.count("reset") == resets + 1


# ====================================================================== storage (N7, N17)


def test_the_still_time_of_session_json_is_clamped_as_the_detector_does() -> None:
    """Review N17: session.json with still_s 0.1 or 9: the detector range (0.5 s to 3 s)."""
    from flopshot.storage.tee import tee_settings_from_json
    from flopshot.teewatch.limits import STILL_S_MAX, STILL_S_MIN

    for raw, expected in ((0.1, STILL_S_MIN), (9.0, STILL_S_MAX), (1.5, 1.5)):
        _, config, problems = tee_settings_from_json({"enabled": True, "still_s": raw})
        assert config.still_s == expected
        assert bool(problems) is (raw != expected)


def test_saved_delays_with_their_sources(tmp_path: Path) -> None:
    from flopshot.storage.session import Session
    from flopshot.storage.tee import (
        DelaySource,
        camera_delay_candidates,
        latest_camera_delays,
        read_camera_delay_sources,
        with_camera_delays,
    )

    older = Session.create(tmp_path, "older")
    src = {"a": DelaySource("trigger", "SN1")}
    older.update(extra=with_camera_delays(older.info.extra, {"a": 31.0}, src))
    assert read_camera_delay_sources(older.info) == src
    older.close()
    newer = Session.create(tmp_path, "newer")
    newer.update(extra=with_camera_delays(newer.info.extra, {"a": 45.0}))  # no source
    newer.close()
    found = camera_delay_candidates(tmp_path)
    assert sorted(v for v, _ in found["a"]) == [31.0, 45.0]  # the newest first (by name)
    same = latest_camera_delays(tmp_path, accept=lambda c, s: s == DelaySource("trigger", "SN1"))
    assert same == {"a": 31.0}
    assert latest_camera_delays(tmp_path, accept=lambda c, s: False) == {}
