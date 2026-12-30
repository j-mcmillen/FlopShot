"""The tee watcher flow of the core without threads (core/tee.py; issues #53 and #54).

The rig of tests/core_rig.py: a manual clock, a fake link, the real frame rings, manual job
runners and a fake detector (tests/tee_fake.py). Clock relation: app ns = controller us x 1000.
"""

from __future__ import annotations

import dataclasses
import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import Rig, S, reply, tee_problems
from tee_fake import FakeTeeWatcher

from flopshot.cameras.test_layer import TeeScene
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.arm import ArmNotSent
from flopshot.core.jobs import JobDone
from flopshot.core.tee import (
    OLD_FIRMWARE,
    STATUS_FRESH_S,
    TeePrep,
    TeeWant,
    apply_firmware_settings,
    firmware_plan,
)
from flopshot.link.client import Reply
from flopshot.link.protocol import dumps_record
from flopshot.storage.labels import AUTO
from flopshot.teewatch.types import GoneResult, TeeWatchConfig, TeeZone

W, H = 160, 100
BALL = (80.0, 50.0)
ZONES = {"a": TeeZone(80, 50, 20), "b": TeeZone(80, 50, 20)}
PERIOD_US = 1_000_000 // 19
DELAY_S = 0.03
REPLY_NS = 5_000_000  # from the send of a request to its ack


def _scene() -> TeeScene:
    return TeeScene(W, H, BALL, radius=6, noise=0)


class TeeRig:
    def __init__(self, tmp_path: Path, mode: str = "trigger", proto: int = 3) -> None:
        self.w = FakeTeeWatcher()
        self.rig = Rig(tmp_path, modes={"a": mode, "b": mode}, tee_factory=lambda: self.w)
        self.core = self.rig.core
        answer = self.rig.link.request

        def request(command: str, timeout: float | None = None) -> Reply:
            """A reply has the times of a real request (issue #586): received now, sent before."""
            now = self.rig.clock.now_ns()
            times = {"sent_ns": now - REPLY_NS, "received_ns": now}
            return dataclasses.replace(answer(command, timeout), **times)

        self.rig.link.request = request  # type: ignore[method-assign]
        self.scene = _scene()
        self.rig.link.replies["ball present"] = reply("ball", text="Ball gate open for 120 s.")
        self.rig.link.replies["ball absent"] = reply("ball", text="The ball gate is closed.")
        self.rig.at(1.0)
        self.rig.ready(proto=proto)
        self.rig.run_jobs()
        self.frame_i = 0
        self.start_us = 0

    def enable(self, lit: bool = True, **kw: Any) -> None:
        config = TeeWatchConfig(zones=dict(ZONES), lit=lit, **kw)  # type: ignore[arg-type]
        self.core.handle(cmd.SetTeeWatch(True, config))
        self.rig.run_jobs()

    def tick(self, t: float) -> None:
        self.rig.at(t)
        self.rig.run_jobs()

    def arm(self) -> None:
        self.core.handle(cmd.Ready())
        self.rig.run_jobs()
        self.state(gate="closed", watch=False)

    def state(self, gate: str | None, watch: bool, seconds: int = 300) -> None:
        rec = {"t": "state", "state": "ready", "mode": "normal", "seconds": seconds}
        rec.update({"gate": gate, "watch": watch})
        self.rig.feed([dumps_record(rec)])
        self.rig.run_jobs()

    def watch_start(self, start_s: float, flash_div: int = 2) -> None:
        self.start_us = round(start_s * 1e6)
        self.frame_i = 0
        rec = {"t": "watch", "ev": "start", "start_us": self.start_us, "period_us": PERIOD_US}
        rec.update({"flash_div": flash_div, "width_us": 12})
        self.rig.feed([dumps_record(rec)])

    def watch_stop(self, why: str = "ball present") -> None:
        rec = {"t": "watch", "ev": "stop", "frames": self.frame_i, "flashes": 0}
        rec.update({"no_shutter": 0, "gated": 0, "why": why})
        self.rig.feed([dumps_record(rec)])

    def watch_frames(self, seconds: float, flash_div: int = 2, lit_ok: bool = True) -> None:
        """The watch frames of the schedule for ``seconds``, both cameras, then the jobs."""
        n = round(seconds * 1e6 / PERIOD_US)
        for _ in range(n):
            i = self.frame_i
            self.frame_i += 1
            trigger_s = (self.start_us + i * PERIOD_US) / 1e6
            lit = flash_div > 0 and i % flash_div == 0
            tag = "lit" if lit else "unlit"
            self.scene.flash_lights = lit_ok
            image, *_ = self.scene.image_for(i, 0, tag)
            t = trigger_s + DELAY_S
            self.rig.clock.set_ns(round(t * S))
            for camera in ("a", "b"):
                self.rig.frame(camera, t, image=np.array(image))  # type: ignore[arg-type]
            self.rig.run_jobs()
            if i % 4 == 0:
                self.tick(t)

    def tee_events(self) -> list[out.TeeEvent]:
        return self.rig.of(out.TeeEvent)

    def sent(self) -> list[str]:
        return list(self.rig.link.commands)


# ====================================================================== pure parts


def test_firmware_plan_order() -> None:
    assert firmware_plan(True, True, "trigger", {"watch_hz": 19}) == [
        ("watch_hz", 0),
        ("watch_flash_div", 2),
        ("watch_hz", 19),
        ("watch_flash_width_us", 12),
        ("ball_gate", 1),
        ("ball_hold_s", 120),
    ]
    plan = firmware_plan(True, True, "trigger", {"watch_hz": 0})
    assert plan[0] == ("watch_flash_div", 2)  # watch_hz 0 only if a change
    assert firmware_plan(True, False, "trigger", {"watch_hz": 0})[0] == ("watch_flash_div", 0)
    # Stream mode: the same rate, and a longer watch flash (issue #527).
    assert firmware_plan(True, True, "stream", {"watch_hz": 0}) == [
        ("watch_flash_div", 2),
        ("watch_hz", 19),
        ("watch_flash_width_us", 40),
        ("ball_gate", 1),
        ("ball_hold_s", 120),
    ]
    raw = firmware_plan(True, False, "stream", {"watch_hz": 0})
    assert ("watch_hz", 0) in raw and ("watch_flash_div", 0) in raw
    assert firmware_plan(False, True, "trigger", None) == [
        ("ball_gate", 0),
        ("watch_hz", 0),
        ("watch_flash_div", 0),
    ]
    off = {"ball_gate": 0, "watch_hz": 0, "watch_flash_div": 0}
    assert firmware_plan(False, True, "trigger", off) == []


class _Link:
    """A link with the settings of the controller: ``set`` changes them unless refused."""

    def __init__(
        self,
        refuse: frozenset[str] = frozenset(),
        settings: dict | None = None,
        lost: frozenset[str] = frozenset(),
    ) -> None:
        self.sent: list[str] = []
        self.timeouts: list[float | None] = []
        self.refuse = refuse
        self.lost = lost  # commands that the firmware does, but whose ack is lost
        self.dropped: frozenset[str] = frozenset()  # commands that do not reach the firmware
        self.settings = settings if settings is not None else {"watch_hz": 20, "ball_gate": 1}

    def request(self, command: str, timeout: float | None = None) -> Any:
        from flopshot.link.client import RequestTimeout

        self.sent.append(command)
        self.timeouts.append(timeout)
        if command == "get":
            return reply("get", settings=dict(self.settings))
        if command in self.refuse:
            return reply("set", ok=False, text="Refused: change the watch settings while ...")
        if command in self.dropped:
            raise RequestTimeout(f"no ack for '{command}'")
        _, name, value = command.split()
        self.settings[name] = int(value)
        if command in self.lost:
            raise RequestTimeout(f"no ack for '{command}'")
        return reply("set")


def test_apply_firmware_settings_refused_set_turns_the_tee_watcher_off() -> None:
    want = TeeWant(True, True, "trigger", "", 1)
    link = _Link(refuse=frozenset({"set ball_gate 1"}))
    prep = apply_firmware_settings(link, want)  # type: ignore[arg-type]
    assert isinstance(prep, TeePrep) and not prep.on and not prep.unknown
    assert "set ball_gate 1" in prep.reason and "Refused" in prep.reason
    # After the refusal: the settings for "off" (the gate must not block the shots), then a
    # last get that confirms "off".
    i = link.sent.index("set ball_gate 1")
    assert link.sent[i + 1 :] == [
        "set ball_gate 0",
        "set watch_hz 0",
        "set watch_flash_div 0",
        "get",
    ]
    # Controller link 8.1: the ack of a watch set can take 2.5 s (review finding A1).
    assert all(t is not None and t >= 3.0 for t in link.timeouts)
    ok = apply_firmware_settings(_Link(), want)  # type: ignore[arg-type]
    assert ok.on and ok.reason == "" and not ok.unknown
    old = apply_firmware_settings(_Link(settings={"flash_count": 3}), want)  # type: ignore[arg-type]
    assert not old.on and old.reason == OLD_FIRMWARE
    cancelled = apply_firmware_settings(_Link(), want, lambda: True)  # type: ignore[arg-type]
    assert not cancelled.on and [c for c in cancelled.sent] == []


def test_apply_firmware_settings_unknown_when_not_on_and_not_off() -> None:
    """Review finding A1: the set and the off plan are refused (the firmware still has the
    settings of the last arm): the last get shows neither -> unknown (the arm must not go)."""
    want = TeeWant(True, True, "trigger", "", 1)
    last_arm = {"watch_hz": 19, "watch_flash_div": 2, "ball_gate": 1, "watch_flash_width_us": 12}
    refuse = frozenset({"set watch_hz 0", "set ball_gate 0", "set watch_flash_div 0"})
    prep = apply_firmware_settings(_Link(refuse, dict(last_arm)), want)  # type: ignore[arg-type]
    assert prep.unknown and not prep.on
    assert "not known" in prep.reason and "Push R to arm again" in prep.reason
    # Off wanted, the off plan refused: unknown too (a closed gate would block the shots).
    off = TeeWant(False, False, "trigger", "The tee watcher is off.", 1)
    prep = apply_firmware_settings(_Link(refuse, dict(last_arm)), off)  # type: ignore[arg-type]
    assert prep.unknown


def test_apply_firmware_settings_lost_ack_and_the_last_get() -> None:
    """A lost ack of a set (the firmware did it): the last get decides."""
    want = TeeWant(True, True, "trigger", "", 1)
    link = _Link(lost=frozenset({"set ball_gate 1"}))
    prep = apply_firmware_settings(link, want)  # type: ignore[arg-type]
    # The plan stopped at the lost ack; the off plan went; the get shows "off".
    assert "set ball_gate 0" in link.sent and link.sent[-1] == "get"
    assert not prep.on and not prep.unknown and "No answer" in prep.reason
    # The off plan stops at its first lost ack: the watch frames and flashes stay -> unknown.
    link = _Link(lost=frozenset({"set ball_hold_s 120", "set ball_gate 0"}))
    prep = apply_firmware_settings(link, want)  # type: ignore[arg-type]
    assert prep.unknown and not prep.on
    # A lost ack of the last set of "on", and the off plan does not reach the controller:
    # the last get shows the complete "on" -> on (the firmware truth).
    link = _Link(lost=frozenset({"set ball_hold_s 120"}), settings={"watch_hz": 0, "ball_gate": 0})
    link.dropped = frozenset({"set ball_gate 0"})
    prep = apply_firmware_settings(link, want)  # type: ignore[arg-type]
    assert prep.on and not prep.unknown and prep.reason == ""

    class _NoGet(_Link):
        def request(self, command: str, timeout: float | None = None) -> Any:
            from flopshot.link.client import RequestTimeout

            if command == "get" and self.sent:
                self.sent.append(command)
                raise RequestTimeout("no ack for 'get'")
            return super().request(command, timeout)

    link = _NoGet(lost=frozenset({"set watch_hz 19"}))
    prep = apply_firmware_settings(link, want)  # type: ignore[arg-type]
    assert prep.unknown  # no answer to the last get: not known


# ====================================================================== settings


def test_settings_saved_in_session_json_and_firmware_set_in_idle(tmp_path: Path) -> None:
    t = TeeRig(tmp_path)
    t.enable()
    t.tick(1.1)
    t.rig.written()
    data = json.loads((t.rig.session.folder / "session.json").read_text("utf-8"))
    tee = data["settings"]["tee_watch"]
    assert tee["enabled"] is True and tee["zones"]["a"] == {"cx": 80.0, "cy": 50.0, "r": 20.0}
    sets = [c for c in t.sent() if c.startswith("set ")]
    assert sets == [
        "set watch_flash_div 2",
        "set watch_hz 19",
        "set watch_flash_width_us 12",
        "set ball_gate 1",
        "set ball_hold_s 120",
    ]
    assert t.w.count("configure") >= 1
    ev = t.tee_events()[-1]
    assert ev.enabled and ev.reason == "" and ev.gate is None


def test_firmware_settings_before_each_arm(tmp_path: Path) -> None:
    t = TeeRig(tmp_path)
    t.enable()
    t.tick(1.1)
    before = len(t.sent())
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    after = t.sent()[before:]
    assert after[0] == "get"
    assert after[-1].startswith("ready ")
    assert "set ball_gate 1" in after and after.index("set ball_gate 1") < len(after) - 1
    assert t.core.tee.arm_prep is not None and t.core.tee.arm_prep.on


def test_refused_set_before_the_arm_gives_the_reason(tmp_path: Path) -> None:
    t = TeeRig(tmp_path)
    t.enable()
    t.tick(1.1)
    t.rig.link.replies["set ball_gate 1"] = reply("set", ok=False, text="Refused: no.")
    t.arm()
    ev = t.tee_events()[-1]
    assert "set ball_gate 1" in ev.reason and "Refused: no." in ev.reason
    assert not t.core.tee.active
    assert t.sent()[-1].startswith("ready ")  # the arm still goes


def test_protocol_2_tee_watcher_off_with_the_reason(tmp_path: Path) -> None:
    t = TeeRig(tmp_path, proto=2)
    t.enable()
    t.tick(1.1)
    ev = t.tee_events()[-1]
    assert not ev.enabled and ev.reason == "The controller firmware is older than 0.5.0"
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    assert not [c for c in t.sent() if c.startswith("set ")]


def test_no_detector_gives_not_available(tmp_path: Path) -> None:
    rig = Rig(tmp_path, tee_factory=lambda: (_ for _ in ()).throw(ImportError("no module")))
    rig.core.handle(cmd.SetTeeWatch(True, TeeWatchConfig(zones=dict(ZONES))))  # type: ignore[arg-type]
    assert rig.core.tee.watcher is None
    assert rig.core.tee.reason().startswith("Tee watcher not available")


def test_restore_after_restart_skips_the_tee_settings(tmp_path: Path) -> None:
    t = TeeRig(tmp_path)
    t.core.session_settings = {"flash_count": 4, "ball_gate": 1, "watch_hz": 20}
    t.core._submit_restore(attempt=1)
    t.rig.run_jobs()
    assert "set flash_count 4" in t.sent()
    assert not [c for c in t.sent() if "ball_gate" in c or "watch_hz" in c]


# ====================================================================== the flow


def _armed_and_watching(tmp_path: Path, start_s: float = 2.0) -> TeeRig:
    t = TeeRig(tmp_path)
    t.enable()
    t.tick(1.1)
    t.arm()
    t.watch_start(start_s)
    t.state(gate="closed", watch=True)
    return t


def test_watch_frames_ball_present_and_gate_open(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    assert t.w.count("reset") == 1  # the arm start (review X1)
    t.watch_frames(0.5)
    assert "ball present" not in t.sent()  # not still for 1 s yet
    t.watch_frames(1.0)
    assert "ball present" in t.sent()
    # The frames are taken from the rings (never orphans, never in a shot record). After the
    # ok ack the gate is open: later frames (the firmware sends none) are not watch frames.
    opened = next(e.t_ns for e in t.tee_events() if e.gate == "open")
    for ring in t.rig.frames.rings.values():
        assert ring.first_between(0, opened - 100_000_000) is None
    lits = [c[3] for c in t.w.feeds("a")]
    assert lits[0] is True and lits[1] is False and lits[2] is True
    # The gate is open only after the ok ack (contract section 6).
    assert t.core.tee.gate == "open"
    assert t.w.count("reset") == 2  # and the gate opening
    t.watch_stop()
    t.state(gate="open", watch=False)
    assert t.tee_events()[-1].gate == "open"


def test_state_record_alone_shows_open_but_is_not_confirmed(tmp_path: Path) -> None:
    """Contract section 6 and review finding A2: a state record with the gate open shows the
    gate open (the triggers are live), but the work of the opening waits for the ok ack."""
    t = _armed_and_watching(tmp_path)
    t.state(gate="open", watch=False)
    assert t.core.tee.gate == "open" and t.tee_events()[-1].gate == "open"
    assert not t.core.tee._gate_ok
    assert t.w.count("reset") == 1  # the arm start only: no reset before the ack
    assert t.core.tee.may_open()  # no ball present


def test_ball_present_only_for_the_apps_arm(tmp_path: Path) -> None:
    t = TeeRig(tmp_path)
    t.enable()
    t.tick(1.1)
    t.state(gate="closed", watch=False)  # an arm that the app did not start
    t.watch_start(2.0)
    t.state(gate="closed", watch=True)
    t.watch_frames(1.6)
    assert "ball present" not in t.sent()


def test_stop_drops_a_queued_ball_present(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    t.core.tee.status = None
    t.watch_frames(1.5)
    # Ask again with the job still queued, then Stop.
    t.core.tee.gate = "closed"
    t.core.arm._gate_open_out = 0
    assert t.core.arm.ball_present()
    t.core.handle(cmd.Stop())
    assert "gate_open" not in [tag for tag, *_ in t.rig.gate_jobs.queued]
    assert "arm_stop" in [tag for tag, *_ in t.rig.stop_jobs.queued]


def _the_ball_left(t: TeeRig) -> None:
    status = t.core.tee.status
    assert status is not None
    t.core.tee.status = dataclasses.replace(status, state="no_ball")


def _the_status_became_old(t: TeeRig) -> None:
    t.rig.clock.advance(STATUS_FRESH_S + 0.1)


def _session_calibration_started(t: TeeRig) -> None:
    t.core.calibration.session_cal_active = True


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (_the_ball_left, "not in the zone"),
        (_the_status_became_old, "status is old"),
        (_session_calibration_started, "Session calibration is active"),
        (None, ""),
    ],
)
def test_tee_status_changes_while_ball_present_waits_for_the_send_lock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: Callable[[TeeRig], None] | None,
    reason: str,
) -> None:
    """Issue #353: the job of 'ball present' passed its first check and waits for the send
    lock of the ArmLink (a different command is on its way). The tee status changes: the
    last check, with the lock held, stops the command. With no change, the command goes."""
    t = _armed_and_watching(tmp_path)
    arm = t.core.arm
    with monkeypatch.context() as m:
        m.setattr(arm, "ball_present", lambda: False)  # the test asks for it below
        t.watch_frames(1.5)
    assert t.core.tee_may_open() == ""
    assert arm.ball_present()

    first_check = threading.Event()
    may_open = t.core.tee_may_open

    def tee_may_open() -> str:
        answer = may_open()
        first_check.set()
        return answer

    monkeypatch.setattr(t.core, "tee_may_open", tee_may_open)
    done: list[JobDone] = []
    thread = threading.Thread(target=lambda: done.extend(t.rig.gate_jobs.run()), daemon=True)
    assert arm._arm_link is not None
    with arm._arm_link._send_lock:
        thread.start()
        assert first_check.wait(10.0)  # the first check gave "it may"
        if change is not None:
            change(t)
        assert "ball present" not in t.sent()
    thread.join(10.0)
    assert not thread.is_alive() and len(done) == 1

    t.core.handle(done[0])
    assert not arm.gate_open_out
    if change is None:
        assert done[0].error is None
        assert t.sent().count("ball present") == 1 and t.core.tee.gate == "open"
        return
    assert "ball present" not in t.sent()
    assert isinstance(done[0].error, ArmNotSent) and reason in str(done[0].error)
    # Not sent: the gate is known (closed), thus no 'ball absent' is necessary.
    assert t.core.tee.gate == "closed" and "ball absent" not in t.sent()


def test_watch_frames_expire_without_orphans(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    t.core.tee.watcher = None  # frames are taken and dropped
    t.watch_frames(0.3)
    t.rig.at(20.0)
    t.rig.written()
    assert t.rig.writer.orphans == []


def test_shot_gone_and_auto_report(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    t.watch_frames(1.5)
    assert t.core.tee.gate == "open"
    t.watch_stop()
    t.state(gate="open", watch=False)
    # The shot.
    trigger_s = t.rig.clock.now_ns() / S + 0.5
    lines = t.rig.lines(1, trigger_s)
    shot = json.loads(lines[0][1:])
    shot["gate"] = "open"
    lines[0] = dumps_record(shot)
    t.rig.at(trigger_s + 0.03)
    for camera in ("a", "b"):  # the shot frame: the same camera delay as the watch frames
        t.rig.frame(camera, trigger_s + 0.000031 + DELAY_S)
    t.rig.feed(lines, at_s=trigger_s + 0.2)
    t.tick(trigger_s + 0.25)
    rec = t.rig.writer.records[-1]
    assert rec.tee is not None and rec.tee.gate == "open" and rec.tee.gone is None
    assert rec.tee.lit is True and rec.tee.still_s >= 1.0
    # After the lock-out: the watch frames again, the ball still there.
    t.watch_start(trigger_s + 0.8)
    t.state(gate="closed", watch=True)
    t.watch_frames(0.7)
    t.rig.written()
    assert t.w.count("gone") == 1
    labels = t.core.labels.get(rec.number).labels  # type: ignore[union-attr]
    assert labels.tee is not None and labels.tee.gone == "still_there"
    assert labels.false_trigger and labels.history[-1].source == AUTO
    on_disk = json.loads(
        (t.rig.session.folder / "records")
        .glob("*")
        .__next__()
        .joinpath("labels.json")
        .read_text("utf-8")
    )
    assert on_disk["tee"]["gone"] == "still_there"
    # Key F removes the automatic report.
    t.core.handle(cmd.ToggleReport("false_trigger"))
    assert not t.core.labels.get(rec.number).labels.false_trigger  # type: ignore[union-attr]
    # No ball present while the check of the last shot was not complete; now it can.
    t.watch_frames(1.2)
    assert t.sent().count("ball present") == 2


def test_gone_result_gone_gives_no_report(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    t.watch_frames(1.5)
    t.watch_stop()
    trigger_s = t.rig.clock.now_ns() / S + 0.3
    lines = t.rig.lines(1, trigger_s)
    shot = json.loads(lines[0][1:])
    shot["gate"] = "open"
    lines[0] = dumps_record(shot)
    t.rig.feed(lines, at_s=trigger_s + 0.2)
    t.tick(trigger_s + 3.0)  # the shot frames are missing: the record closes
    t.w.gone_result = GoneResult("gone", "No ball in the zone in 10 frames", 10)
    t.watch_start(trigger_s + 3.1)
    t.state(gate="closed", watch=True)
    t.scene.remove()
    t.watch_frames(0.7)
    number = t.rig.writer.records[-1].number
    labels = t.core.labels.get(number).labels  # type: ignore[union-attr]
    assert labels.tee is not None and labels.tee.gone == "gone"
    assert labels.tee.gone_frames == 10 and not labels.false_trigger


def test_health_check_flash_not_seen(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    t.scene.remove()  # no ball: the gate stays closed
    t.watch_frames(1.9, lit_ok=False)
    assert not tee_problems(t.rig)  # the first 2 s do not count
    t.watch_frames(2.4, lit_ok=False)
    faults = tee_problems(t.rig)
    assert len(faults) == 1 and "Watch flash not seen" in faults[0].text
    assert (
        t.core.arm.stop_pending
        or "stop" in [tag for tag, *_ in t.rig.arm_jobs.queued]
        or ("stop" in t.sent())
    )
    assert t.tee_events()[-1].flash_ok is False
    assert t.sent().count("stop") == 2  # the session start, and one for the problem
    assert faults[0].kind == "flash_not_seen" and faults[0].camera is None
    assert not t.core.arm.fault_active and t.rig.of(out.ArmState)[-1].state == "idle"


def test_health_check_flash_seen_no_fault(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    t.scene.remove()
    t.watch_frames(4.5)
    assert not tee_problems(t.rig)
    assert t.tee_events()[-1].flash_ok is True


def test_health_check_no_watch_frames(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    t.scene.remove()
    t.watch_frames(2.2)
    # The firmware counts frames, but no frame arrives for more than 1 s.
    for k in range(1, 4):
        t.rig.at(2.0 + 2.2 + k * 0.6)
        tick = {"t": "watch", "ev": "tick", "frames": 100 + k * 20, "flashes": 0}
        tick.update({"no_shutter": 0, "gated": 0})
        t.rig.feed([dumps_record(tick)])
    faults = tee_problems(t.rig)
    assert len(faults) == 1 and "No watch frames" in faults[0].text
    assert (faults[0].kind, faults[0].camera) == ("no_frames", "a")
    # The one stop is in the queue at once (the later tick adds none), then it goes.
    assert [tag for tag, *_ in t.rig.stop_jobs.queued] == ["arm_stop"]
    assert t.core.arm.stop_pending and t.sent().count("stop") == 1  # the session start
    t.rig.run_jobs()
    assert t.sent()[-1] == "stop" and t.sent().count("stop") == 2
    # The tee state tells this problem, not "Watch flash not seen".
    assert t.tee_events()[-1].reason == "No watch frames (camera A). Push R to arm again."


def test_tee_events_at_most_10_each_second(tmp_path: Path) -> None:
    t = _armed_and_watching(tmp_path)
    n0 = len(t.tee_events())
    t.watch_frames(1.0)
    events = t.tee_events()[n0:]
    assert 3 <= len(events) <= 12
    times = [e.t_ns for e in events if e.gate != "open"]
    gaps = [b - a for a, b in zip(times, times[1:], strict=False)]
    assert all(g >= 0.1 * S - 1 for g in gaps[1:])


def test_restart_ends_the_watch(tmp_path: Path) -> None:
    from core_rig import make_hello

    from flopshot.link.client import ControllerRestart

    t = _armed_and_watching(tmp_path)
    t.watch_frames(0.4)
    t.core.handle(ControllerRestart(t.rig.clock.now_ns(), 1, 99, make_hello(99, "0.5.0", 3), 1))
    ev = t.tee_events()[-1]
    assert ev.gate is None and not ev.watch
    assert not t.core.tee.active


# ====================================================================== stream mode


def test_stream_mode_feeds_and_present_absent(tmp_path: Path) -> None:
    """Stream mode with the watch flashes switched off."""
    t = TeeRig(tmp_path, mode="stream")
    t.enable(lit=False)
    t.tick(1.1)
    assert "set watch_hz 0" in t.sent() or "set watch_flash_div 0" in t.sent()
    t.arm()
    image, *_ = t.scene.image_for(0, 0, None)
    tt = 1.2
    while tt < 3.0:
        for camera in ("a", "b"):
            t.rig.frame(camera, tt, image=np.array(image))  # type: ignore[arg-type]
        t.tick(tt)
        tt += 0.02  # 50 fps: the core feeds at most 20 each second
    feeds = t.w.feeds("a")
    assert feeds and all(c[3] is None for c in feeds)
    assert len(feeds) <= 20 * 1.8 + 2
    assert "ball present" in t.sent()
    assert t.core.tee.gate == "open"
    t.state(gate="open", watch=False)
    # The ball leaves: ball absent after 0.5 s without "placed".
    t.scene.remove()
    empty, *_ = t.scene.image_for(0, 0, None)
    while tt < 4.0:
        for camera in ("a", "b"):
            t.rig.frame(camera, tt, image=np.array(empty))  # type: ignore[arg-type]
        t.tick(tt)
        tt += 0.02
    assert "ball absent" in t.sent()


@pytest.mark.parametrize("enabled", [True, False])
def test_session_reopened_keeps_tee_settings(tmp_path: Path, enabled: bool) -> None:
    t = TeeRig(tmp_path)
    config = TeeWatchConfig(zones=dict(ZONES), still_s=1.5)  # type: ignore[arg-type]
    t.core.handle(cmd.SetTeeWatch(enabled, config))
    t.rig.written()
    from flopshot.storage.tee import read_tee_settings

    info = t.rig.session.info
    stored = read_tee_settings(info)
    assert stored is not None and stored[0] is enabled and stored[1] == config


def test_stop_during_gated_shot_keeps_tee_in_both_orders(tmp_path: Path) -> None:
    """F1: a stop ack that arrives before the shot lines still keeps ShotRecord.tee without
    starting a GoneCheck or emitting a warning."""
    from flopshot.storage.model import TeeInfo

    def run_case(sub: Path, ack_first: bool, *, confirm_gate: bool = True) -> TeeInfo:
        t = _armed_and_watching(sub)
        if confirm_gate:
            t.watch_frames(1.5)
            assert t.core.tee.gate == "open" and t.core.tee._gate_ok
            t.watch_stop()
        else:
            t.watch_frames(0.6)
            t.watch_stop()
        t.state(gate="open", watch=False)

        trigger_s = t.rig.clock.now_ns() / S + 0.5
        lines = t.rig.lines(1, trigger_s)
        shot = json.loads(lines[0][1:])
        shot["gate"] = "open"
        lines[0] = dumps_record(shot)
        t.rig.at(trigger_s + 0.03)
        for camera in ("a", "b"):
            t.rig.frame(camera, trigger_s + 0.000031 + DELAY_S)
        idle_line = dumps_record(
            {"t": "state", "state": "idle", "reason": "The command 'stop' was given during a shot."}
        )

        t.core.handle(cmd.Stop())
        if ack_first:
            t.rig.run_jobs()
            assert not t.core.tee.active
            assert t.core.tee._ended_open_gate is not None
            t.rig.feed(lines, at_s=trigger_s + 0.2)
            t.rig.feed([idle_line], at_s=trigger_s + 0.21)
        else:
            t.rig.feed(lines, at_s=trigger_s + 0.2)
            t.rig.feed([idle_line], at_s=trigger_s + 0.21)
            t.rig.run_jobs()
        t.tick(trigger_s + 0.25)

        rec = t.rig.writer.records[-1]
        assert rec.tee is not None
        assert t.core.tee.gone is None
        assert t.core.tee._ended_open_gate is None
        assert t.w.count("gone") == 0
        assert t.rig.messages("warning") == []
        return rec.tee

    ack_tee = run_case(tmp_path / "ack_first", True)
    shot_tee = run_case(tmp_path / "shot_first", False)
    assert ack_tee == shot_tee
    assert ack_tee.gate == "open" and ack_tee.lit is True and ack_tee.gone is None
    assert ack_tee.still_s is not None and ack_tee.still_s >= 1.0
    assert ack_tee.ready_dx_mm == 0.0 and ack_tee.ready_dy_mm == 0.0

    unacked_ack = run_case(tmp_path / "unacked_ack", True, confirm_gate=False)
    unacked_shot = run_case(tmp_path / "unacked_shot", False, confirm_gate=False)
    assert unacked_ack == unacked_shot
    assert unacked_ack.gate == "open" and unacked_ack.lit is True and unacked_ack.gone is None


def test_stop_open_gate_snapshot_cleared_without_gated_shot(tmp_path: Path) -> None:
    """An unused open-gate snapshot is cleared on a new arm, on restart, and is never applied
    to a shot whose gate is closed or null."""
    from core_rig import make_hello

    from flopshot.link.client import ControllerRestart

    # 1. Stop while the gate is open (no shot), then start a new arm and take a non-gated shot.
    t1 = _armed_and_watching(tmp_path / "new_arm")
    t1.watch_frames(1.5)
    t1.core.handle(cmd.Stop())
    t1.rig.run_jobs()
    assert t1.core.tee._ended_open_gate is not None
    t1.arm()
    assert t1.core.tee._ended_open_gate is None
    trigger_s = t1.rig.clock.now_ns() / S + 0.5
    lines = t1.rig.lines(1, trigger_s)
    shot = json.loads(lines[0][1:])
    shot["gate"] = None
    lines[0] = dumps_record(shot)
    t1.rig.at(trigger_s + 0.03)
    for camera in ("a", "b"):
        t1.rig.frame(camera, trigger_s + 0.000031 + DELAY_S)
    t1.rig.feed(lines, at_s=trigger_s + 0.2)
    t1.tick(trigger_s + 0.25)
    assert t1.rig.writer.records[-1].tee is None

    # 2. A shot with gate "closed" does not consume the snapshot into TeeInfo.
    t2 = _armed_and_watching(tmp_path / "closed_gate")
    t2.watch_frames(1.5)
    t2.core.handle(cmd.Stop())
    t2.rig.run_jobs()
    assert t2.core.tee._ended_open_gate is not None
    trigger_s = t2.rig.clock.now_ns() / S + 0.5
    lines = t2.rig.lines(2, trigger_s)
    shot = json.loads(lines[0][1:])
    shot["gate"] = "closed"
    lines[0] = dumps_record(shot)
    t2.rig.at(trigger_s + 0.03)
    for camera in ("a", "b"):
        t2.rig.frame(camera, trigger_s + 0.000031 + DELAY_S)
    t2.rig.feed(lines, at_s=trigger_s + 0.2)
    t2.tick(trigger_s + 0.25)
    assert t2.rig.writer.records[-1].tee is None
    assert t2.core.tee._ended_open_gate is None

    # 3. A controller restart clears any unused snapshot.
    t3 = _armed_and_watching(tmp_path / "restart")
    t3.watch_frames(1.5)
    t3.core.handle(cmd.Stop())
    t3.rig.run_jobs()
    assert t3.core.tee._ended_open_gate is not None
    t3.core.handle(ControllerRestart(t3.rig.clock.now_ns(), 1, 99, make_hello(99, "0.5.0", 3), 1))
    assert t3.core.tee._ended_open_gate is None
