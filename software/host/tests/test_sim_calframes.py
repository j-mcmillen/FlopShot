"""The calibration frames of the simulated controller (issue #132, protocol 6): the command
``calframes``, rule R14, the records and their sequence, and each way to stop the frames.

The tests set the clock of the simulator (``FakeClock``) and run its steps themselves: no
thread, no sleep. The simulator is not the firmware.
"""

from __future__ import annotations

import itertools
import random
import time
from typing import Any

import numpy as np
import pytest
from test_sim_stop import FakeClock, Lines

from flopshot.sim import calframes as cal
from flopshot.sim import controller
from flopshot.sim import settings as cfg
from flopshot.sim.controller import REASON_DISARM, REASON_GATE, REASON_STOP, SimController
from flopshot.sim.records import ARM_ENDED, FAULT_LATCHED, SHUTTER_TIMEOUT_TEXT
from flopshot.sim.stream import StreamScene, StreamShutters

ANSWER_8 = "Calibration frames: 8, 8 flashes of 40 us, 1500 us apart."
WATCH = ("watch_flash_div 2", "watch_hz 19")


class Rig:
    def __init__(self, *settings: str, gate: bool = True, arm: str | None = "ready 60", **kw: Any):
        self.out = Lines()
        self.hook: list[tuple[int, int, int]] = []
        kw.setdefault("on_cal_frame", lambda us, i, n: self.hook.append((us, i, n)))
        self.ctl = SimController(self.out, seed=1, **kw)  # type: ignore[arg-type]
        self.clock = FakeClock()
        self.ctl.clock = self.clock  # type: ignore[assignment]
        self.req = 0
        for s in (*settings, *(["ball_gate 1"] if gate else [])):
            assert self.ask(f"set {s}")["ok"], s
        if arm:
            assert self.ask(arm)["ok"]
        self.out.take()

    def ask(self, command: str) -> dict[str, Any]:
        """The ``ack`` of a command that does not wait."""
        self.req += 1
        self.ctl.handle_line(f"@{self.req} {command}")
        return next(
            r for r in reversed(self.out.records()) if r["t"] == "ack" and r["req"] == self.req
        )

    def run(self, us: int, step: int = 1000) -> None:
        end = self.clock.us + us
        while self.clock.us < end:
            self.clock.us = min(end, self.clock.us + step)
            self.ctl._step()

    def run_to(self, us: int) -> None:
        self.run(us - self.clock.us)

    def start(self, frames: int = 8) -> dict[str, Any]:
        """``calframes`` accepted; the ``cal`` start record."""
        ack = self.ask(f"calframes {frames}")
        assert ack["ok"], ack
        for _ in range(30):
            self.run(1000)
            cals = [r for r in self.out.records() if r["t"] == "cal"]
            if cals and cals[-1]["ev"] == "start":
                return cals[-1]
        raise AssertionError("no cal start record")

    def finish(self, frames: int = 8) -> dict[str, Any]:
        """All the frames of one command; its ``cal`` end record."""
        self.start(frames)
        for _ in range(100):
            last = [r for r in self.out.records() if r["t"] == "cal"][-1]
            if last["ev"] == "end":
                return last
            self.run(50_000)
        raise AssertionError("no cal end record")

    def arm(self) -> tuple[Any, ...]:
        c = self.ctl
        return c.armed, c.mode, c._arm_end_us, c._last_user_us, c.gate_open


def of(records: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [r for r in records if r["t"] == kind]


def kinds(records: list[dict[str, Any]]) -> list[str]:
    return [f"{r['t']} {r.get('ev') or r.get('state') or ''}".strip() for r in records]


# --- the settings and the versions ------------------------------------------------------------


def test_the_settings_of_protocol_6() -> None:
    assert cfg.LATEST == controller.PROTO
    rig = Rig(arm=None)
    ack = rig.ask("get")
    names = ["cal_flash_count", "cal_flash_width_us", "cal_flash_period_us"]
    assert list(ack["settings"])[-15:-12] == list(ack["ranges"])[-15:-12] == names
    assert [ack["settings"][n] for n in names] == [8, 40, 1500]
    assert [ack["ranges"][n] for n in names] == [[1, 16], [1, 40], [401, 100_000]]
    for n, m in zip(names, ("flash_count", "flash_width_us", "flash_period_us"), strict=True):
        assert ack["ranges"][n] == ack["ranges"][m]
    # The three values together, as the flash settings of a shot.
    assert rig.ask("set cal_flash_period_us 439")["text"] == f"Refused: {cfg.BAD_GAP}"
    assert rig.ask("set cal_flash_period_us 440")["ok"]
    assert rig.ask("set cal_flash_period_us 71423")["text"] == f"Refused: {cfg.BAD_LENGTH}"
    assert rig.ask("set cal_flash_period_us 71422")["ok"]
    assert rig.ask("set cal_flash_count 16")["text"] == f"Refused: {cfg.BAD_LENGTH}"
    for wrong in ("cal_flash_count 17", "cal_flash_width_us 41", "cal_flash_width_us 0"):
        assert rig.ask(f"set {wrong}")["text"] == f"Refused: {cfg.NOT_WHOLE}"


@pytest.mark.parametrize("proto", [2, 3, 4, 5])
def test_the_older_protocols_do_not_know_it(proto: int) -> None:
    rig = Rig(gate=proto >= 3, proto=proto)
    ack = rig.ask("calframes 1")
    assert not ack["ok"] and ack["text"] == controller.console.UNKNOWN_COMMAND % "calframes"
    assert not set(cfg.CAL_NAMES) & rig.ask("get")["settings"].keys()
    assert not rig.ask("set cal_flash_count 4")["ok"]
    rig.out.lines.clear()
    rig.ask("help")
    assert "ready [" in rig.out.lines[0] and "calframes" not in rig.out.lines[0]
    rig.run(600_000)
    assert not of(rig.out.records(), "cal") and not rig.hook


# --- the command --------------------------------------------------------------------------------


@pytest.mark.parametrize("args", ["", " 1", " 8"])
def test_accepted(args: str) -> None:
    rig = Rig()
    frames = int(args or 1)
    ack = rig.ask(f"calframes{args}")
    assert ack["ok"] and ack["cmd"] == "calframes"
    assert ack["text"] == ANSWER_8.replace("8,", f"{frames},", 1)
    rig.run(2_500_000)
    assert len(rig.hook) == frames


def _shot(rig: Rig) -> None:
    rig.ctl.gate_open = True
    assert rig.ctl.inject_shot("radar")


def _lockout(rig: Rig) -> None:
    _shot(rig)
    rig.run(200_000)
    assert rig.ctl.seq == "lockout"


def _shot_disarmed(rig: Rig) -> None:
    _shot(rig)
    rig.ctl.inject_fault()
    assert rig.ctl.seq == "shot" and not rig.ctl.armed


def _stopping(rig: Rig) -> None:
    assert rig.ask("stop")["ok"]
    assert rig.ctl.seq == "ready" and not rig.ctl.armed


def _gate_open(rig: Rig) -> None:
    assert rig.ask("ball present")["ok"]


NUMBER = cal.REQUEST_NUMBER
REFUSALS: list[tuple[str, dict[str, Any], Any, str]] = [
    ("0", {}, None, NUMBER),
    ("9", {}, None, NUMBER),
    ("x", {}, None, NUMBER),
    ("1.5", {}, None, NUMBER),
    ("-1", {}, None, NUMBER),
    ("0", {"arm": None}, None, NUMBER),  # the number is the first check
    ("1 2", {"arm": None}, None, "Too many arguments. Use: calframes [frames]."),
    ("1", {"arm": None}, None, cal.REQUEST_IDLE),
    ("1", {}, _stopping, cal.REQUEST_IDLE),
    ("1", {"arm": "ready bench 60"}, None, cal.REQUEST_BENCH),
    ("1", {"gate": False}, None, cal.REQUEST_NO_GATE),
    ("1", {}, _gate_open, cal.REQUEST_GATE_OPEN),
    ("1", {}, _shot, cal.REQUEST_SHOT),
    ("1", {}, _lockout, cal.REQUEST_SHOT),
    ("1", {}, _shot_disarmed, cal.REQUEST_SHOT),
    ("1", {}, lambda rig: rig.start(8), cal.REQUEST_BUSY),
]


@pytest.mark.parametrize(("args", "kw", "before", "text"), REFUSALS)
def test_refused(args: str, kw: dict[str, Any], before: Any, text: str) -> None:
    rig = Rig(**kw)
    if before is not None:
        before(rig)
    arm, frames = rig.arm(), len(rig.hook)
    running = rig.ctl._cal
    ack = rig.ask(f"calframes {args}")
    assert not ack["ok"] and ack["text"] == f"Refused: {text}"
    assert rig.arm() == arm and rig.ctl._cal is running and len(rig.hook) == frames


def test_the_settings_are_checked_together() -> None:
    rig = Rig()
    rig.ctl.settings["cal_flash_period_us"] = 439  # 'set' refuses it
    text = rig.ask("calframes")["text"]
    assert text == f"Refused: The calibration flash settings are not correct: {cfg.BAD_GAP}"


def test_the_decision_never_accepts_a_wrong_state() -> None:
    accepted = []
    for idle, ready, mode, ball_gate, gate, running, frames, used in itertools.product(
        (False, True), (False, True), (None, "normal", "bench"), (0, 1),
        (None, "open", "closed"), (False, True), (0, 1, 8, 9), (0, 8, 9, 16, 17),
    ):  # fmt: skip
        why = cal.request_refusal(
            seq_idle=idle, seq_ready=ready, mode=mode, ball_gate=ball_gate, gate=gate,
            cal_running=running, frames=frames, used=used,
        )  # fmt: skip
        if why is None:
            accepted.append((idle, ready, mode, ball_gate, gate, running))
            assert 1 <= frames <= 8 and used + frames <= 16
    assert set(accepted) == {(False, True, "normal", 1, "closed", False)}
    common = {"seq_idle": False, "seq_ready": True, "ball_gate": 1, "gate": "closed"}
    text = cal.request_refusal(**common, mode=None, cal_running=False, frames=1, used=0)
    assert text == cal.REQUEST_MODE
    common["gate"] = None
    text = cal.request_refusal(**common, mode="normal", cal_running=False, frames=1, used=0)
    assert text == cal.END_NOT_READY


# --- the records --------------------------------------------------------------------------------


def test_the_records_and_their_sequence() -> None:
    rig = Rig(*WATCH)
    rig.run(300_000)
    assert rig.ctl.watch_on
    arm = rig.arm()
    rig.out.take()
    assert rig.ask("calframes 8")["ok"]
    rig.run(2_000_000)
    rig.run(200_000)
    records = [r for r in rig.out.take() if r.get("ev") != "tick"]
    assert kinds(records) == [
        "ack", "watch stop", "state ready", "cal start", *["calframe"] * 8, "cal end",
        "state ready", "watch start",
    ]  # fmt: skip
    assert records[1]["why"] == "calibration"
    assert (records[2]["gate"], records[2]["watch"]) == ("closed", False)
    assert (records[-2]["gate"], records[-2]["watch"]) == ("closed", True)
    start, end = of(records, "cal")
    t0 = start["start_us"]
    assert start == {
        "t": "cal", "ev": "start", "cal": 1, "frames": 8, "start_us": t0, "period_us": 255_000,
        "flash": {"count": 8, "width_us": 40, "period_us": 1500},
        "used": 0, "max": 16, "window_s": 60,
    }  # fmt: skip
    assert end == {
        "t": "cal", "ev": "end", "cal": 1, "frames": 8, "flashes": 64, "complete": True,
        "reason": None,
    }  # fmt: skip
    for k, r in enumerate(of(records, "calframe")):
        assert list(r) == [
            "t", "cal", "frame", "of", "camera_us", "shutter_a", "shutter_b", "flash_us",
            "flash_error", "flash", "camera_sync", "flags", "bank_mv", "bank_t_us",
        ]  # fmt: skip
        assert (r["cal"], r["frame"], r["of"]) == (1, k, 8)
        assert r["camera_us"] == t0 + k * 255_000
        opens = max(r["shutter_a"]["open_us"], r["shutter_b"]["open_us"])
        closes = min(r["shutter_a"]["close_us"], r["shutter_b"]["close_us"])
        assert opens + 200 <= r["flash_us"][0] and r["flash_us"][-1] + 40 <= closes
        assert [b - a for a, b in itertools.pairwise(r["flash_us"])] == [1500] * 7
        assert r["flash"] == {"count": 8, "width_us": 40, "period_us": 1500, "delay_us": 200}
        assert r["flash_error"] is None and r["camera_sync"] == "strobe"
        assert r["flags"] == {
            "flashes_in_exposure": True, "shutter_timeout": False, "shutter_a_seen": True,
            "shutter_b_seen": True,
        }  # fmt: skip
        assert r["bank_mv"] == 14_980 and r["bank_t_us"] <= r["camera_us"]
        assert rig.hook[k] == (r["camera_us"], k, 1)
    # It did not arm, extend the arm or open the gate, and it is not a shot.
    assert rig.arm() == arm and rig.ctl.seq == "ready" and rig.ctl.shot_id == 0
    sent = rig.ctl.watch_flashes_total + 64
    assert f"Flashes sent   {sent}\n" in rig.ask("status")["text"]


def test_no_watch_records_without_watch_frames() -> None:
    rig = Rig()
    end = rig.finish(1)
    rig.run(100_000)
    assert end["cal"] == 1 and rig.finish(1)["cal"] == 2
    assert kinds(rig.out.take()) == ["ack", "cal start", "calframe", "cal end"] * 2


def test_the_frames_wait_for_the_last_watch_frame() -> None:
    rig = Rig(*WATCH, "trigger_high_us 20000")
    rig.run(112_000)
    last = rig.ctl._last_watch_frame_us
    assert last is not None and last + 20_000 > rig.clock.us
    assert rig.start(1)["start_us"] >= last + 25_000
    assert rig.ctl.watch_on is False


def test_one_command_uses_the_same_flash_settings_for_all_frames() -> None:
    rig = Rig()
    start = rig.start(2)
    assert rig.ask("set cal_flash_count 3")["ok"]
    rig.run(400_000)
    assert [len(r["flash_us"]) for r in of(rig.out.take(), "calframe")] == [8, 8]
    assert start["flash"]["count"] == 8 and rig.start(1)["flash"]["count"] == 3


def test_camera_sync_delay_and_no_shutter_signals() -> None:
    rig = Rig("camera_sync delay", "camera_delay_us 5000", cameras=False)
    assert rig.finish(1)["complete"] is True
    r = of(rig.out.records(), "calframe")[0]
    assert r["flash_us"][0] == r["camera_us"] + 5000
    assert r["flags"]["flashes_in_exposure"] is (None if flashes else False)  # protocol 8, controller link 13.3
    rig = Rig(cameras=False)
    end = rig.finish(2)
    # No shutter signal: no flash, but the frames go on (the firmware refused no sequence).
    assert (end["frames"], end["flashes"], end["complete"]) == (2, 0, False)
    assert end["reason"] is None
    for r in of(rig.out.records(), "calframe"):
        assert r["flash_us"] == [] and r["flash_error"] == SHUTTER_TIMEOUT_TEXT
        assert r["flags"]["shutter_timeout"] and r["shutter_a"]["open_us"] is None
    assert not rig.ctl._cal_starts  # no sequence: the budget of R14 is not used


def test_the_worst_lines_are_short() -> None:
    rig = Rig("cal_flash_count 16")
    rig.finish(8)
    assert max(len(line) for line in rig.out.lines) < 4000


# --- rule R14 -------------------------------------------------------------------------------------


def _flash(**changes: Any) -> str | None:
    values: dict[str, Any] = {
        "armed": True, "mode": "normal", "seq_running": False, "count": 8, "width_us": 40,
        "period_us": 1500, "now_us": 100_000_000, "last_end_us": None, "starts": (),
    }  # fmt: skip
    return cal.flash_refusal(**{**values, **changes})


def test_the_decision_of_rule_r14() -> None:
    now = 100_000_000
    assert _flash() is None
    assert _flash(armed=False, mode="bench") == "The strobe is not armed."
    assert _flash(mode="bench") == _flash(mode=None) == cal.FLASH_MODE
    assert _flash(seq_running=True, count=17) == "A flash sequence is in progress."
    assert _flash(count=17) == cfg.BAD_COUNT and _flash(period_us=439) == cfg.BAD_GAP
    assert _flash(last_end_us=now - 399, starts=[now]) == cal.FLASH_GAP
    assert _flash(last_end_us=now - 400) is None
    # 250 ms, and a time that goes back.
    assert _flash(starts=[now - 249_999]) == cal.FLASH_PERIOD == _flash(starts=[now + 1])
    assert _flash(starts=[now - 250_000]) is None
    assert _flash(last_end_us=now + 1) == cal.FLASH_GAP == _flash(last_end_us=now + 10**9)
    assert _flash(starts=[now + 10**9]) == cal.FLASH_PERIOD
    # 16 in each 60 s: number 17 is permitted when the oldest is 60 s old.
    young = [now - 59_999_999 + k * 1_000_000 for k in range(16)]
    assert _flash(starts=young) == cal.FLASH_WINDOW and _flash(starts=young[1:]) is None
    assert _flash(starts=[now - 60_000_000, *young[1:]]) is None


@pytest.mark.parametrize("early_us", [0, 300, 900])
def test_a_flash_some_hundred_us_early_passes_r14(early_us: int) -> None:
    """The flash follows the shutters. With camera triggers 250 ms apart, a shutter that opens
    1 us earlier than in the frame before would be refused."""
    rig = Rig()
    delays = itertools.cycle([1000, 1000 - early_us])
    rig.ctl.on_cal_frame = None
    trigger = rig.ctl._cal_trigger

    def with_jitter(run: cal.CalRun, camera_us: int) -> None:
        rig.ctl.settings["flash_delay_us"] = next(delays)
        trigger(run, camera_us)

    rig.ctl._cal_trigger = with_jitter  # type: ignore[method-assign]
    assert rig.finish(8)["complete"] is True
    starts = [r["flash_us"][0] for r in of(rig.out.records(), "calframe")]
    gaps = [b - a for a, b in itertools.pairwise(starts)]
    assert min(gaps) == 255_000 - early_us and min(gaps) >= 250_000


def _nominal(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fault of the sequencer: ``flash_plan`` does not move and does not stop a sequence."""
    monkeypatch.setattr(cal, "flash_plan", lambda nominal_us, _last: nominal_us)


def test_a_sequence_249999_us_after_the_last_one_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R14 does not depend on the plan of the sequencer."""
    _nominal(monkeypatch)
    rig = Rig()
    start = rig.start(8)
    first = start["start_us"] + 1852 + 200 + 37
    rig.run_to(first + 100)
    assert list(rig.ctl._cal_starts) == [first]
    # Frame 1 as if the triggers were 250 ms apart and its shutters opened 1 us earlier.
    rig.ctl.settings["flash_delay_us"] = 200 - 5001
    rig.run(400_000)
    records = rig.out.take()
    frame = of(records, "calframe")[1]
    assert frame["flash_us"] == [] and frame["flash_error"] == cal.FLASH_PERIOD
    end = of(records, "cal")[-1]
    assert (end["frames"], end["flashes"], end["complete"]) == (2, 8, False)
    assert end["reason"] == "The strobe module refused the calibration flashes."
    assert len(rig.hook) == 2 and rig.ctl.seq == "ready" and rig.ctl.armed


def test_the_plan_of_a_sequence() -> None:
    assert (cal.CAL_FLASH_MARGIN_US, cal.CAL_FLASH_WAIT_MAX_US) == (1000, 5000)
    last = 1_000_000
    assert cal.flash_plan(5, None) == 5
    for nominal, at in [
        (1_251_000, 1_251_000), (9_000_000, 9_000_000),  # no wait
        (1_250_999, 1_251_000), (1_246_000, 1_251_000),  # a wait of 5000 us or less
        (1_245_999, None), (999_999, None),  # no flash
    ]:  # fmt: skip
        assert cal.flash_plan(nominal, last) == at
        assert at is None or _flash(now_us=at, starts=[last]) is None


def test_the_due_time_of_a_frame() -> None:
    assert cal.frame_due_us(7_000_000, 0, None) == 7_000_000
    assert cal.frame_due_us(7_000_000, 2, 7_255_000) == 7_510_000
    assert cal.frame_due_us(7_000_000, 2, 7_254_000) == 7_510_000  # never early
    assert cal.frame_due_us(7_000_000, 2, 7_315_000) == 7_570_000


@pytest.mark.parametrize("late", [[0, 0, 30_000], [60_000], [0, 62_500, 5001, 0, 62_500]])
def test_a_late_frame_moves_the_frames_after_it(late: list[int]) -> None:
    rig = Rig(cal_late_us=lambda i: late[i] if i < len(late) else 0)
    end = rig.finish(8)
    assert (end["frames"], end["flashes"], end["complete"]) == (8, 64, True)
    assert end["reason"] is None
    start = of(rig.out.records(), "cal")[0]
    frames = of(rig.out.records(), "calframe")
    camera = [r["camera_us"] for r in frames]
    delays = late + [0] * (8 - len(late))
    # Each delay stays in the times of all the frames after it. The start record has the plan.
    assert start["period_us"] == 255_000
    assert camera == [start["start_us"] + k * 255_000 + sum(delays[: k + 1]) for k in range(8)]
    assert [us for us, _, _ in rig.hook] == camera
    flashes = [r["flash_us"][0] for r in frames]
    assert all(b - a >= 255_000 for a, b in itertools.pairwise(flashes))
    # The next command keeps its distance to the last real camera trigger.
    assert rig.finish(8)["complete"]
    second = of(rig.out.records(), "calframe")[8]
    assert second["camera_us"] - camera[-1] >= 255_000


def test_a_frame_62501_us_after_its_due_time_ends_the_command() -> None:
    rig = Rig(cal_late_us=lambda i: (0, 62_500, 62_501)[i])
    end = rig.finish(8)
    assert (end["frames"], end["complete"], end["reason"]) == (2, False, cal.END_LATE)
    assert len(rig.hook) == 2 and rig.ctl.armed


def test_random_late_frames_and_shutters_never_give_a_refusal() -> None:
    """The model of the host tests of the firmware, with the records of the simulator."""
    rnd = random.Random(132)
    rig = Rig(arm="ready 600", cal_late_us=lambda _i: late[0])
    late = [0]
    trigger = rig.ctl._cal_trigger

    def with_jitter(run: cal.CalRun, camera_us: int) -> None:
        rig.ctl.settings["flash_delay_us"] = rnd.randint(0, 4000)
        trigger(run, camera_us)
        late[0] = rnd.randint(0, 60_000)

    rig.ctl._cal_trigger = with_jitter  # type: ignore[method-assign]
    for _ in range(6):
        end = rig.finish(8)
        assert end["complete"] is True and end["flashes"] == 64
        if len(rig.ctl._cal_starts) == 16:
            rig.run(61_000_000, step=1_000_000)
        assert rig.ctl.armed
    records = of(rig.out.records(), "calframe")
    starts = [r["flash_us"][0] for r in records]
    camera = [r["camera_us"] for r in records]
    assert all(b - a >= 250_000 for a, b in itertools.pairwise(starts))
    assert all(b - a >= 255_000 for a, b in itertools.pairwise(camera))


def _late_sequences(rig: Rig, delays: list[int]) -> None:
    """``flash_delay_us`` of each frame: the sequence of a frame starts late (as with a late
    shutter)."""
    trigger = rig.ctl._cal_trigger

    def with_delay(run: cal.CalRun, camera_us: int) -> None:
        rig.ctl.settings["flash_delay_us"] = delays[min(run.triggered, len(delays) - 1)]
        trigger(run, camera_us)

    rig.ctl._cal_trigger = with_delay  # type: ignore[method-assign]


def test_a_sequence_too_near_waits_5_ms_or_gives_no_flash() -> None:
    rig = Rig()
    # Frame 2 after frame 1: 246000 us (a wait of 5000 us). Frame 4 after frame 3: 245999 us.
    _late_sequences(rig, [200, 9200, 200, 9201, 200, 200])
    end = rig.finish(6)
    assert (end["frames"], end["flashes"], end["complete"]) == (6, 40, False)
    assert end["reason"] is None  # the frames after it come
    frames = of(rig.out.records(), "calframe")
    starts = [r["flash_us"][0] if r["flash_us"] else None for r in frames]
    assert starts[1] and starts[2] == starts[1] + 251_000
    assert [b - a for a, b in itertools.pairwise(frames[2]["flash_us"])] == [1500] * 7
    assert [r["flash_error"] for r in frames] == [None] * 4 + [cal.FLASH_NEAR, None]
    assert cal.FLASH_NEAR == (
        "The calibration flashes would start less than 250 ms after the last calibration frame."
    )
    assert frames[4]["flash_us"] == [] and not frames[4]["flags"]["flashes_in_exposure"]
    assert not frames[4]["flags"]["shutter_timeout"] and frames[4]["flags"]["shutter_a_seen"]
    assert len(rig.ctl._cal_starts) == 5  # the frame with no flash uses no budget


@pytest.mark.parametrize(("how", "error"), [("stop", REASON_STOP), ("disarm", REASON_DISARM)])
def test_a_stop_in_the_wait_before_a_sequence(how: str, error: str) -> None:
    rig = Rig()
    _late_sequences(rig, [9200, 200])
    camera = rig.start(8)["start_us"] + 255_000
    rig.run_to(camera + 4000)  # the nominal start of the sequence was at 2089 us
    assert rig.ctl._cal is not None and rig.ctl._cal.triggered == 2
    rig.out.take()
    assert rig.ask(how)["ok"]
    rig.run(20_000)
    records = rig.out.take()
    frame = of(records, "calframe")[0]
    assert frame["flash_us"] == [] and frame["flash_error"] == error
    _expect_end(rig, records, 2, 8, error)


def test_a_second_command_at_once_waits_for_its_first_frame() -> None:
    rig = Rig()
    assert rig.finish(1)["complete"]
    assert rig.finish(1)["complete"]
    a, b = of(rig.out.records(), "calframe")
    assert b["camera_us"] - a["camera_us"] >= 255_000
    # Also with a stop and a new arm in between.
    assert rig.ask("stop")["ok"] and rig.ask("ready 60")["ok"]
    assert rig.finish(1)["complete"]
    c = of(rig.out.records(), "calframe")[-1]
    assert c["camera_us"] - b["camera_us"] >= 255_000
    assert c["camera_us"] == of(rig.out.records(), "cal")[-2]["start_us"]


def _new_arm(rig: Rig, how: str) -> None:
    if how == "fault":
        rig.ctl.inject_fault()
    elif how == "arm end":
        rig.ctl._arm_end_us = rig.clock.us
        rig.ctl._step()
    else:
        assert rig.ask(how)["ok"]
    rig.run(20_000)
    assert rig.ctl.seq == "idle"
    assert rig.ask("ready 600")["ok"]


@pytest.mark.parametrize("how", ["stop", "disarm", "fault", "arm end"])
def test_a_new_arm_gives_no_new_budget(how: str) -> None:
    rig = Rig()
    assert rig.finish(8)["complete"] and rig.finish(7)["complete"]
    first = rig.ctl._cal_starts[0]
    _new_arm(rig, how)
    one = "Refused: Only 1 more calibration frames are permitted in this 60 s (16 in each 60 s)."
    assert rig.ask("calframes 2")["text"] == one
    assert rig.finish(1)["complete"]
    none = "Refused: No more calibration frames are permitted in this 60 s (16 in each 60 s)."
    assert rig.ask("calframes")["text"] == none
    _new_arm(rig, how)
    assert rig.ask("calframes")["text"] == none
    assert rig.ask("ready 600")["ok"]
    rig.run_to(first + 59_999_999)
    assert rig.ask("calframes")["text"] == none
    rig.run_to(first + 60_000_000)
    assert rig.finish(1)["complete"]


def test_no_window_has_more_than_16_sequences() -> None:
    """Ask each 100 ms for 3 minutes: each accepted command is also in the limits of R14."""
    rig = Rig(arm="ready 600")
    n = 0
    while rig.clock.us < 180_000_000:
        n += 1
        rig.ask(f"calframes {n % 8 + 1}")
        rig.run(100_000, step=2000)
    starts = [r["flash_us"][0] for r in of(rig.out.records(), "calframe") if r["flash_us"]]
    assert len(starts) >= 40
    assert all(b - a >= 250_000 for a, b in itertools.pairwise(starts))
    assert all(starts[k + 16] - starts[k] >= 60_000_000 for k in range(len(starts) - 16))


def test_the_strobe_module_enforces_the_window_without_the_command() -> None:
    """R14 does not depend on the check of the command."""
    rig = Rig()
    rig.finish(8)
    rig.finish(4)
    assert rig.ask("calframes 4")["ok"]
    assert rig.ctl._cal is not None
    rig.ctl._cal.frames = 8  # a fault of the sequencer
    rig.run(3_000_000)
    end = of(rig.out.records(), "cal")[-1]
    assert (end["frames"], end["flashes"]) == (5, 32) and end["reason"] == cal.END_REFUSED
    last = of(rig.out.records(), "calframe")[-1]
    assert last["flash_error"] == cal.FLASH_WINDOW and len(rig.ctl._cal_starts) == 16


def test_a_restart_clears_the_times() -> None:
    rig = Rig()
    rig.finish(8)
    rig.ctl.restart(send_hello=False)
    assert not rig.ctl._cal_starts and rig.ctl._last_cal_camera_us is None
    assert rig.ask("set ball_gate 1")["ok"] and rig.ask("ready 60")["ok"]
    assert rig.finish(1)["cal"] == 1


# --- the end of the frames ----------------------------------------------------------------------


def _expect_end(
    rig: Rig, records: list[dict[str, Any]], frames: int, flashes: int, reason: str
) -> None:
    end = of(records, "cal")[-1]
    assert (end["ev"], end["frames"], end["flashes"]) == ("end", frames, flashes)
    assert end["complete"] is False and end["reason"] == reason
    idle = records[-1]
    assert records.index(end) == len(records) - 2 and idle["state"] == "idle"
    assert idle["reason"] == reason
    n = len(rig.hook)
    rig.run(1_000_000)
    assert len(rig.hook) == n and not rig.out.take()  # no more frames, no records
    assert not rig.ctl.armed and rig.ctl.seq == "idle"


@pytest.mark.parametrize(("how", "reason"), [("stop", REASON_STOP), ("disarm", REASON_DISARM)])
def test_stop_between_the_frames(how: str, reason: str) -> None:
    rig = Rig(*WATCH)
    start = rig.start(8)
    rig.run_to(start["start_us"] + 300_000)
    rig.out.take()
    assert rig.ask(how)["ok"]
    assert not rig.ctl.armed
    rig.run(10_000)
    records = rig.out.take()
    assert kinds(records) == ["ack", "cal end", "state idle"]
    _expect_end(rig, records, 2, 16, reason)


def test_stop_before_the_first_frame() -> None:
    rig = Rig(*WATCH)
    rig.run(100_000)
    rig.out.take()
    assert rig.ask("calframes 3")["ok"] and rig.ask("stop")["ok"]
    rig.run(10_000)
    records = rig.out.take()
    assert kinds(records)[-3:] == ["cal end", "watch stop", "state idle"]
    assert (of(records, "cal")[0]["frames"], of(records, "cal")[0]["reason"]) == (0, REASON_STOP)
    assert not rig.hook


@pytest.mark.parametrize(("how", "error"), [("stop", REASON_STOP), ("disarm", REASON_DISARM)])
def test_stop_in_a_frame_before_the_flash(how: str, error: str) -> None:
    rig = Rig()
    camera = rig.start(8)["start_us"]
    rig.run_to(camera + 1845)  # shutter A is open, shutter B not
    rig.out.take()
    assert rig.ask(how)["ok"]
    rig.run(20_000)
    records = rig.out.take()
    frame = of(records, "calframe")[0]
    assert frame["flash_us"] == [] and frame["flash_error"] == error
    assert frame["shutter_a"]["open_us"] and frame["shutter_a"]["close_us"] is None
    assert frame["flags"] == {
        "flashes_in_exposure": False, "shutter_timeout": False, "shutter_a_seen": True,
        "shutter_b_seen": False,
    }  # fmt: skip
    _expect_end(rig, records, 1, 0, error)


def test_stop_in_the_flash_sequence_waits_for_its_end() -> None:
    rig = Rig()
    camera = rig.start(8)["start_us"]
    rig.run_to(camera + 5000)
    rig.out.take()
    rig.req += 1
    rig.ctl.handle_line(f"@{rig.req} stop")
    assert not rig.ctl.armed and not rig.out.records()  # the console waits, as in a shot
    rig.run(20_000)
    records = rig.out.take()
    assert kinds(records) == ["ack", "calframe", "cal end", "state idle"]
    frame = records[1]
    assert len(frame["flash_us"]) == 8 and frame["flash_error"] is None
    _expect_end(rig, records, 1, 8, REASON_STOP)


@pytest.mark.parametrize(
    ("offset", "flashes", "error"), [(1000, 0, FAULT_LATCHED), (5000, 8, None)]
)
def test_a_fault_during_the_frames(offset: int, flashes: int, error: str | None) -> None:
    rig = Rig()
    camera = rig.start(8)["start_us"]
    rig.run_to(camera + offset)
    rig.out.take()
    rig.ctl.inject_fault("FAULT: test")
    if flashes:
        assert not rig.out.records()  # the monitor finds it at the end of the sequence
    rig.run(20_000)
    records = rig.out.take()
    assert kinds(records) == ["fault", "calframe", "cal end", "state idle"]
    assert len(records[1]["flash_us"]) == flashes and records[1]["flash_error"] == error
    assert records[-1]["fault"] is True
    _expect_end(rig, records, 1, flashes, "FAULT: test")


@pytest.mark.parametrize(
    ("offset", "frames", "flashes", "error"),
    [
        (1000, 1, 0, ARM_ENDED),
        (5000, 1, 8, None),
        (100_000, 1, 8, None),
        (256_000, 2, 8, ARM_ENDED),
    ],
)
def test_the_end_of_the_arm_time(offset: int, frames: int, flashes: int, error: str | None) -> None:
    rig = Rig(arm="ready 2")
    end = rig.ctl._arm_end_us
    rig.run_to(end - offset - 5000)
    assert rig.ask("calframes 8")["ok"]
    rig.ctl._step()
    assert rig.ctl._cal is not None and rig.ctl._cal.start_us == end - offset
    rig.run(offset + 30_000)
    assert rig.ctl._arm_end_us == end  # the command did not extend the arm
    records = rig.out.take()
    frame = of(records, "calframe")[-1]
    assert frame["flash_error"] == error
    assert all(t < end or offset == 5000 for t in frame["flash_us"])
    _expect_end(rig, records, frames, flashes, REASON_DISARM)


def test_a_late_step_gives_no_frame_after_the_end_of_the_arm_time() -> None:
    rig = Rig(arm="ready 2")
    end = rig.ctl._arm_end_us
    rig.run_to(end - 4000)
    assert rig.ask("calframes 8")["ok"]
    rig.ctl._step()
    assert rig.ctl._cal is not None and rig.ctl._cal.start_us == end + 1000
    rig.clock.us = end + 5000  # the thread of the simulator runs late
    rig.ctl._step()
    assert not rig.hook
    _expect_end(rig, rig.out.take(), 0, 0, REASON_DISARM)


@pytest.mark.parametrize("late_us", [70_000, 300_000, 2_000_000])
@pytest.mark.parametrize("at_us", [-6000, -4000, 200_000, 256_000, 1_700_000])
def test_a_late_step_does_not_end_the_command(late_us: int, at_us: int) -> None:
    """A busy computer: one step of the simulator comes late. Each frame has its planned time.
    ``at_us``: the time of the last step before it, from the camera trigger of frame 0."""
    rig = Rig()
    assert rig.ask("calframes 8")["ok"]
    if at_us > -5000:  # -6000: also the start of the command waits
        rig.ctl._step()
        rig.run(at_us + 5000)
    rig.clock.us += late_us
    rig.ctl._step()
    rig.run(2_500_000)
    start, end = of(rig.out.records(), "cal")
    assert (end["frames"], end["flashes"], end["complete"]) == (8, 64, True)
    assert end["reason"] is None and rig.ctl.armed
    camera = [r["camera_us"] for r in of(rig.out.records(), "calframe")]
    assert camera == [start["start_us"] + k * 255_000 for k in range(8)]
    assert [us for us, _, _ in rig.hook] == camera


def test_a_busy_computer_does_not_end_the_command() -> None:
    """The real thread and the real clock: the lock of the simulator is held for 300 ms."""
    out = Lines()
    ctl = SimController(out, seed=1)  # type: ignore[arg-type]
    ctl.start()

    def wait(done: Any) -> None:
        end = time.monotonic() + 30
        while not done():
            assert time.monotonic() < end, out.lines
            time.sleep(0.005)

    try:
        for command in ("set ball_gate 1", "ready 60", "calframes 4"):
            ctl.handle_line(command)
        wait(lambda: of(out.records(), "calframe"))
        with ctl._lock:
            time.sleep(0.3)
        wait(lambda: len(of(out.records(), "cal")) == 2)
    finally:
        ctl.close()
    end = of(out.records(), "cal")[-1]
    assert (end["frames"], end["flashes"], end["complete"]) == (4, 32, True)


def test_frame_0_is_never_too_late() -> None:
    rig = Rig(cal_late_us=lambda i: (700_000, 0, 62_500)[i])
    start = rig.start(3)
    rig.run(1_800_000)
    end = of(rig.out.records(), "cal")[-1]
    assert (end["frames"], end["complete"], end["reason"]) == (3, True, None)
    camera = [us - start["start_us"] for us, _, _ in rig.hook]
    assert camera == [700_000, 955_000, 1_272_500]  # the frames after it follow frame 0
    assert not cal.too_late(0, 0, 10**9) and not cal.too_late(1, 0, 62_500)
    assert cal.too_late(1, 0, 62_501) and cal.too_late(7, 0, 62_501)


def test_the_state_changed_after_the_request() -> None:
    rig = Rig()
    assert rig.ask("calframes")["ok"]
    rig.ctl.gate_open = True  # cannot occur with the commands of the simulator
    rig.ctl._step()
    end = of(rig.out.records(), "cal")[-1]
    assert (end["ev"], end["frames"]) == ("end", 0) and end["reason"] == cal.END_NOT_READY
    assert not rig.hook


# --- the other commands during the frames ---------------------------------------------------------


def test_a_trigger_during_the_frames_is_gated() -> None:
    rig = Rig()
    rig.start(8)
    assert not rig.ctl.inject_shot("radar") and not rig.ctl.inject_shot("mic")
    ack = rig.ask("trig")
    assert not ack["ok"] and ack["text"] == REASON_GATE
    rig.run(2_500_000)
    assert rig.ctl.gated_triggers == 3 and rig.ctl.shot_id == 0
    records = rig.out.take()
    assert not of(records, "shot") and of(records, "cal")[-1]["complete"] is True


def test_the_ball_gate_stays_closed() -> None:
    rig = Rig()
    rig.start(8)
    assert rig.ask("ball present")["text"] == "Refused: Calibration frames are in progress."
    assert rig.ask("ball absent")["text"] == "The ball gate was not open."
    assert not rig.ctl.gate_open and rig.ctl._cal is not None
    rig.run(2_500_000)
    assert not rig.ctl.gate_open and rig.ask("ball present")["ok"]


@pytest.mark.parametrize("command", ["ready 90", "ready auto 90", "ready extend 90"])
def test_an_extension_during_the_frames(command: str) -> None:
    rig = Rig(*WATCH)
    rig.start(8)
    rig.run(20_000)
    rig.out.take()
    assert rig.ask(command)["ok"]
    state = rig.out.take()[0]
    assert (state["state"], state["seconds"]) == ("ready", 90)
    assert (state["gate"], state["watch"]) == ("closed", False)
    end = rig.ctl._arm_end_us
    rig.run(2_100_000)
    assert of(rig.out.take(), "cal")[-1]["complete"] and rig.ctl._arm_end_us == end


# --- the camera triggers around a command ---------------------------------------------------------


@pytest.mark.parametrize("delay_us", range(0, 57_000, 7000))
def test_the_camera_triggers_around_a_command_are_one_watch_period_apart(delay_us: int) -> None:
    watch: list[int] = []
    rig = Rig(*WATCH, on_watch_frame=lambda us, _lit: watch.append(us))
    rig.run(300_000 + delay_us)
    asked = rig.clock.us
    assert rig.finish(2)["complete"]
    rig.run(300_000)
    period = 1_000_000 // 19
    first, last = rig.hook[0][0], rig.hook[-1][0]
    before = max(us for us in watch if us < first)
    after = min(us for us in watch if us > last)
    assert first == of(rig.out.records(), "cal")[0]["start_us"]
    assert first - before >= period and after - last == period
    assert first <= max(before + period, asked + 25_000)  # no longer wait than necessary
    # The start record of the watch frames has the time of its first frame.
    starts = [r for r in of(rig.out.records(), "watch") if r["ev"] == "start"]
    assert starts[-1]["start_us"] == after
    assert min(b - a for a, b in itertools.pairwise(watch)) >= period


def test_a_start_of_the_watch_frames_with_no_command_before_it_does_not_move() -> None:
    assert cal.watch_start_us(5000, None, 52_631) == 5000
    assert cal.watch_start_us(152_631, 100_000, 52_631) == 152_631
    assert cal.watch_start_us(152_630, 100_000, 52_631) == 152_631
    rig = Rig(*WATCH, arm=None)
    for _ in range(2):  # the start of an arm, also long after a command
        now = rig.clock.us
        assert rig.ask("ready 60")["ok"]
        start = [r for r in of(rig.out.take(), "watch") if r["ev"] == "start"][-1]
        assert start["start_us"] == now + 5000
        assert rig.finish(1)["complete"]
        rig.run(100_000)
        assert rig.ask("stop")["ok"]
        rig.run(100_000)
        rig.out.take()


def test_the_start_of_frame_0() -> None:
    assert cal.start_us(20_000, None, None, 0) == 20_000
    assert cal.start_us(20_000, None, 0, 52_631) == 52_631
    assert cal.start_us(60_000, None, 0, 52_631) == 60_000
    assert cal.start_us(20_000, 10_000, 0, 52_631) == 265_000
    assert cal.start_us(20_000, 10_000, 0, 1_000_000) == 1_000_000


# --- a halt in the last frame ---------------------------------------------------------------------


@pytest.mark.parametrize("frames", [1, 8])
@pytest.mark.parametrize("how", ["stop", "disarm", "fault", "arm end"])
@pytest.mark.parametrize("where", ["before the trigger", "before the flashes", "after the flashes"])
def test_a_halt_in_the_last_frame(frames: int, how: str, where: str) -> None:
    rig = Rig()
    camera = rig.start(frames)["start_us"] + (frames - 1) * 255_000
    at = camera + {"before the trigger": -2000, "before the flashes": 1845}.get(where, 13_000)
    rig.run_to(at - 100)
    rig.out.take()
    if how == "arm end":
        rig.ctl._arm_end_us = at
    rig.run_to(at)
    if how == "fault":
        rig.ctl.inject_fault("FAULT: test")
    elif how != "arm end":
        assert rig.ask(how)["ok"]
    assert not rig.ctl.armed  # at once, also if the sequencer finds it at the end of the frame
    rig.run(20_000)
    records = rig.out.take()
    end = of(records, "cal")[-1]
    reason = {"stop": REASON_STOP, "fault": "FAULT: test"}.get(how, REASON_DISARM)
    n = frames - (where == "before the trigger")
    lit = frames - (where != "after the flashes")
    assert end == {
        "t": "cal", "ev": "end", "cal": 1, "frames": n, "flashes": 8 * lit, "complete": False,
        "reason": reason,
    }  # fmt: skip
    assert records[-1]["state"] == "idle" and records[-1]["reason"] == reason
    last = of(records, "calframe")
    assert len(last) == (where != "before the trigger")
    if where == "after the flashes":
        # Only stop and disarm end the frame at once.
        cut = how in ("stop", "disarm")
        assert len(last[0]["flash_us"]) == 8 and last[0]["flash_error"] is None
        for sh in (last[0]["shutter_a"], last[0]["shutter_b"]):
            assert (sh["close_us"] is None) == cut and sh["edges"] == (1 if cut else 2)
        assert last[0]["flags"]["flashes_in_exposure"] is not cut


def test_the_records_of_a_fault_come_at_the_end_of_the_frame() -> None:
    rig = Rig()
    camera = rig.start(8)["start_us"]
    rig.run_to(camera + 13_000)
    rig.out.take()
    rig.ctl.inject_fault("FAULT: test")
    assert kinds(rig.out.records()) == ["fault"] and not rig.ctl.armed
    # The sequencer is not in IDLE yet: no new arm. 'stop' changes nothing.
    assert rig.ask("ready 60")["text"] == "Refused: The strobe is not armed."
    assert rig.ask("stop")["ok"] and not rig.ctl.armed
    end = camera + 1852 + 200 + 7 * 1500 + 40 + 900 + 100
    rig.run_to(end + 1000)
    records = rig.out.take()
    assert kinds(records) == ["fault", "ack", "ack", "calframe", "cal end", "state idle"]
    assert records[-1]["fault"] is True and records[-1]["reason"] == "FAULT: test"
    assert records[3]["shutter_b"]["close_us"] <= end


# --- the cameras in stream mode (issue #527) --------------------------------------------------


@pytest.mark.parametrize("sync", ["strobe", "delay"])
def test_the_stream_mode_gives_flashes_only_with_delay(sync: str) -> None:
    """The result of the trial with the real cameras (firmware 0.13.0): no shutter signal. All the
    frames come; ``strobe`` waits for the shutters and gives no flash."""
    shown: list[tuple[list[int], int]] = []
    rig = Rig(
        f"camera_sync {sync}",
        stream=StreamShutters(),
        on_cal_flashes=lambda starts, width: shown.append((list(starts), width)),
    )
    end = rig.finish(8)
    flashes = sync == "delay"
    assert (end["frames"], end["reason"]) == (8, None)
    assert (end["flashes"], end["complete"]) == ((64, True) if flashes else (0, False))
    frames = of(rig.out.records(), "calframe")
    assert len(frames) == 8
    for r in frames:
        assert r["camera_sync"] == sync and len(r["flash_us"]) == (8 if flashes else 0)
        assert r["flash_error"] == (None if flashes else SHUTTER_TIMEOUT_TEXT)
        assert r["flags"]["flashes_in_exposure"] is (None if flashes else False)
        assert r["flags"]["shutter_timeout"] is not flashes
        assert not r["flags"]["shutter_a_seen"] and not r["flags"]["shutter_b_seen"]
    assert shown == [(r["flash_us"], 40) for r in frames if flashes]


def test_the_test_cameras_show_the_calibration_flashes() -> None:
    """A sequence over the end of an exposure: each frame has the light of its own flashes."""
    shutters = StreamShutters(period_us=8000, exposure_us=7800, phase_us={"a": 0, "b": 0})
    picture = np.full((800, 1280), 200, dtype=np.uint8)
    scene = StreamScene(shutters, calibration=picture)
    dark = StreamScene(shutters)
    flash_us = [4000 + k * 1500 for k in range(8)]  # 3 flashes, then 5, in the exposures 0 and 1
    for s in (scene, dark):
        s.add_calibration([t * 1000 for t in flash_us])

    def level(s: StreamScene, k: int) -> float:
        image, *_ = s.image(0, (shutters.open_us("a", k) + shutters.delay_us) * 1000)
        return float(np.asarray(image).mean())

    assert [level(scene, k) for k in range(-1, 3)] == [2.0, 120.0, 200.0, 2.0]
    assert [level(dark, k) for k in range(-1, 3)] == [2.0, 20.0, 32.0, 2.0]
