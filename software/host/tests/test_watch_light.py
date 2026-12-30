"""The setup light: watch flashes without a tee zone (issue #557; core/watch_light.py), without
threads: the rigs of the tee watcher tests, a fake link and manual job runners."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from core_rig import BOOT, S, make_hello, reply, tee_problems
from test_core_safety import is_arm_command
from test_tee_core import TeeRig
from test_tee_stream_flashes import StreamRig

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import watch_light
from flopshot.core.tee import LIGHT_ONLY, OLD_FIRMWARE
from flopshot.link.client import ControllerRestart, LinkDisconnected, RequestTimeout
from flopshot.link.protocol import dumps_record

LIGHT_SETS = [
    "set watch_flash_div 2",
    "set watch_hz 19",
    "set watch_flash_width_us 12",
    "set ball_gate 1",
    "set ball_hold_s 120",
]


class LightRig(TeeRig):
    """Trigger mode, no tee zone, the tee watcher off."""

    def do(self, *commands: Any) -> None:
        for c in commands:
            self.core.handle(c)
            self.rig.run_jobs()

    def preview(self) -> None:
        self.do(cmd.SetPreview(True), cmd.SetWatchLight("preview", True))

    def focus(self) -> None:
        self.do(cmd.SetFocusStep(True), cmd.SetWatchLight("calibration", True))

    def lit(self, seconds: float = 1.0) -> None:
        """Ready, then the watch frames."""
        self.arm()
        now = self.rig.clock.now_ns() / S
        self.state(gate="closed", watch=True)
        self.watch_start(now + 0.05)
        self.watch_frames(seconds)

    def idle(self) -> None:
        rec = {"t": "state", "state": "idle", "reason": "stop", "fault": False}
        self.rig.feed([dumps_record(rec)])
        self.rig.run_jobs()

    @property
    def light(self) -> out.WatchLightEvent:
        return [e for e in self.rig.of(out.WatchLightEvent) if e.refused is None][-1]

    @property
    def refused(self) -> list[str]:
        return [e.text for e in self.rig.of(out.WatchLightEvent) if e.refused is not None]

    def arms(self) -> list[str]:
        return [c for c in self.sent() if is_arm_command(c)]

    def since(self, n: int) -> list[str]:
        return [c for c in self.sent()[n:] if c.split()[0] not in ("get", "dump", "trig")]

    def reason(self) -> str:
        return self.core.arm.block_reason()


# ====================================================================== the light


@pytest.mark.parametrize("user", ["preview", "focus"])
def test_the_light_comes_only_with_the_ready_of_the_user(tmp_path: Path, user: str) -> None:
    t = LightRig(tmp_path)
    n = len(t.sent())
    getattr(t, user)()
    t.tick(3.0)
    assert t.light.state == "waiting" and t.light.text == watch_light.WAIT_TEXT
    assert t.since(n) == (["stop"] if user == "preview" else [])  # it does not arm
    n = len(t.sent())
    t.lit()
    assert t.since(n) == [*LIGHT_SETS, "ready 300"]
    assert t.light.state == "on" and t.light.text == watch_light.ON_TEXT
    assert t.core.tee.reason() == LIGHT_ONLY
    # The pictures: only those with light, for the preview of the window.
    for c in ("a", "b"):
        frame = t.core.light.latest(c)  # type: ignore[arg-type]
        assert frame is not None and t.rig.clock.now_ns() - frame.t_ns < 0.3 * S
    # No status of the tee, no detector, no shot frames.
    assert t.w.count("feed") == 0 and t.core.tee._shown_status() is None
    assert not t.rig.writer.items and not tee_problems(t.rig)


def test_the_pictures_are_those_with_light(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.preview()
    t.lit()
    lit, *_ = t.scene.image_for(0, 0, "lit")
    dark, *_ = t.scene.image_for(1, 0, "unlit")
    frame = t.core.light.latest("a")
    assert frame is not None
    assert float(frame.payload.mean()) == pytest.approx(float(lit.mean()), abs=0.5)  # type: ignore[union-attr]
    assert float(lit.mean()) > float(dark.mean()) + 1


def test_a_request_of_the_preview_while_its_stop_waits(tmp_path: Path) -> None:
    """The strobe is armed without a ball gate, and the setup preview opens. Its ``stop`` has no
    answer yet when the window asks for the light and the user pushes R. No arm without a gate: the
    ``stop`` goes first, then the settings with the gate, then the arm."""
    t = LightRig(tmp_path)
    t.arm()
    n = len(t.sent())
    t.core.handle(cmd.SetPreview(True))
    assert t.core.arm.stop_pending and t.core.arm.controller == "armed"
    t.core.handle(cmd.SetWatchLight("preview", True))
    assert not t.refused and t.light.state == "waiting"
    assert t.light.text == watch_light.STOP_WAITS
    t.core.handle(cmd.Ready())
    t.core.handle(cmd.Ready())
    assert t.since(n) == []
    t.rig.run_jobs()
    sent = t.since(n)
    first = sent.index("ready 300")
    assert sent[0] == "stop" and sent[1:first] == LIGHT_SETS and "ready 300" not in sent[1:first]
    assert t.core.tee.light_arm and t.rig.link.settings["ball_gate"] == 1


@pytest.mark.parametrize("ready", [False, True])
def test_a_request_of_the_preview_after_a_stop_without_an_answer(
    tmp_path: Path, ready: bool
) -> None:
    """The ``stop`` failed two times: the arm without a gate possibly goes on, and the controller
    refuses the settings while it is armed. Then no ``ready`` goes."""
    t = LightRig(tmp_path)
    t.arm()
    n = len(t.sent())
    t.rig.link.replies["stop"] = RequestTimeout("no ack")
    for name in LIGHT_SETS:
        t.rig.link.replies[name] = reply("set", ok=False, text="Refused: armed.")
    t.do(cmd.SetPreview(True), cmd.SetWatchLight("preview", True))
    assert t.core.arm.stop_pending and t.light.text == watch_light.STOP_WAITS
    if ready:
        t.do(cmd.Ready())
    t.tick(5.0)
    assert "ready 300" not in t.since(n) and t.since(n).count("stop") >= 2
    assert t.core.arm.stop_pending and _shown_as_armed(t) and not t.core.tee.light_arm


def _shown_as_armed(t: LightRig) -> bool:
    return t.rig.of(out.ArmState)[-1].armed


def test_the_arm_time_does_not_change(tmp_path: Path) -> None:
    """The request, its frames and the time send no extension."""
    t = LightRig(tmp_path)
    t.preview()
    t.lit(3.0)
    assert t.arms() == ["ready 300"]
    end = t.core.arm.arm_end_ns
    t.do(cmd.SetWatchLight("preview", True))
    assert t.core.arm.arm_end_ns == end and t.arms() == ["ready 300"]


def test_ready_again_extends_the_light_arm(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.preview()
    t.lit()
    n = len(t.sent())
    t.do(cmd.Ready())
    t.state(gate="closed", watch=True)
    t.watch_frames(0.5)
    assert t.since(n) == ["ready 300"] and t.light.state == "on"


def test_the_settings_go_back_after_the_light(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.preview()
    t.lit()
    n = len(t.sent())
    t.do(cmd.SetWatchLight("preview", False))
    t.idle()
    t.tick(8.0)
    assert t.since(n) == ["stop", "set ball_gate 0", "set watch_hz 0", "set watch_flash_div 0"]


# ====================================================================== the refusals


def test_a_request_without_its_user_is_refused(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    n = len(t.sent())
    t.do(cmd.SetWatchLight("preview", True), cmd.SetWatchLight("calibration", True))
    t.do(cmd.SetWatchLight("other", True))  # type: ignore[arg-type]
    assert t.refused == [
        "The setup preview is not open.",
        "The focus step and the pictures of the board are not active.",
    ]
    assert not t.core.light.requested and t.sent()[n:] == []


def test_an_old_firmware_is_refused(tmp_path: Path) -> None:
    t = LightRig(tmp_path, proto=2)
    t.preview()
    assert t.refused == [watch_light.OLD_FIRMWARE] and not t.core.light.requested
    assert t.reason() == "The setup preview is open."
    t.do(cmd.Ready())
    assert t.arms() == [] and OLD_FIRMWARE not in t.refused


def test_mixed_camera_modes_are_refused(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.core.session_camera_modes["b"] = "stream"
    t.preview()
    assert t.refused == [watch_light.MIXED_MODES]


def test_no_link_is_refused(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.do(LinkDisconnected(t.rig.clock.now_ns(), "tcp", "x"))
    t.preview()
    assert t.refused == ["The controller is not connected."]


def test_an_arm_without_watch_flashes_is_refused(tmp_path: Path) -> None:
    """The tee watcher in stream mode without watch flashes: the settings change only in IDLE. This
    arm has the ball gate, thus it goes on (issue #605: one without a gate gets a ``stop``)."""
    t = LightRig(tmp_path, mode="stream")
    t.enable(lit=False)
    t.arm()
    n = len(t.sent())
    t.focus()
    assert t.refused == [watch_light.OTHER_ARM] and t.since(n) == []
    assert t.core.arm.armed and not t.core.light.requested


# ====================================================================== the end of the light


def _release(t: LightRig) -> None:
    t.do(cmd.SetWatchLight("preview", False))


def _close(t: LightRig) -> None:
    t.do(cmd.SetPreview(False))


def _stop(t: LightRig) -> None:
    t.do(cmd.Stop())


def _fault(t: LightRig) -> None:
    t.rig.feed([dumps_record({"t": "fault", "text": "FAULT"})])
    t.rig.run_jobs()


def _disk(t: LightRig) -> None:
    t.rig.free_gb = 1.0
    t.core.check_disk()
    t.rig.run_jobs()


def _time_limit(t: LightRig) -> None:
    rec = {"t": "state", "state": "idle", "reason": "time limit", "fault": False}
    t.rig.feed([dumps_record(rec)])
    t.rig.run_jobs()


def _restart(t: LightRig) -> None:
    t.do(ControllerRestart(t.rig.clock.now_ns(), BOOT, 9, make_hello(9, "0.5.0", 3), 1))


def _link(t: LightRig) -> None:
    t.do(LinkDisconnected(t.rig.clock.now_ns(), "tcp", "x"))


def _end_session(t: LightRig) -> None:
    t.do(cmd.EndSession())


@pytest.mark.parametrize(
    ("end", "sends_stop"),
    [
        (_release, True),
        (_close, True),
        (_stop, True),
        (_fault, True),
        (_disk, True),
        (_time_limit, False),
        (_restart, False),
        (_link, False),
        (_end_session, True),
    ],
)
def test_the_light_ends(tmp_path: Path, end: Callable[[LightRig], None], sends_stop: bool) -> None:
    t = LightRig(tmp_path)
    t.preview()
    t.lit()
    n = len(t.sent())
    end(t)
    assert not t.core.light.requested and t.light.state == "off"
    assert t.core.light.latest("a") is None
    if sends_stop:
        assert "stop" in t.sent()[n:]
    if end is not _end_session:
        t.idle()
        t.do(cmd.Ready())
        if end is _release or end is _close:
            return
        # No light again by itself, and no arm without a gate while the preview is open.
        assert t.arms() == ["ready 300"]


def test_a_lost_link_sends_the_stop_when_it_is_back(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.preview()
    t.lit()
    t.rig.link.replies["stop"] = RequestTimeout("no link")
    _link(t)
    assert t.core.arm.stop_pending
    del t.rig.link.replies["stop"]
    n = len(t.sent())
    t.rig.ready(proto=3)
    assert "stop" in t.sent()[n:]
    assert t.arms() == ["ready 300"]


def test_a_new_arm_has_no_light_without_a_new_request(tmp_path: Path) -> None:
    """The focus step stays on after the end of the arm: Ready is blocked with a reason, not an
    arm without a gate. A new request, then Ready: light."""
    t = LightRig(tmp_path)
    t.focus()
    t.lit()
    _time_limit(t)
    assert "camera calibration" in t.reason()
    t.do(cmd.Ready())
    assert t.arms() == ["ready 300"]
    t.do(cmd.SetWatchLight("calibration", True))
    assert t.reason() == "" and t.light.state == "waiting"
    t.do(cmd.Ready())
    assert t.arms() == ["ready 300"] * 2 and t.sent()[-2] != "ready 300"


def test_an_arm_after_the_end_of_the_light_gets_a_stop(tmp_path: Path) -> None:
    """Not a Ready of the app (for example a command that crossed the end of the arm): the focus
    step is still on, and the arm can have no gate."""
    t = LightRig(tmp_path)
    t.focus()
    t.lit()
    _time_limit(t)
    t.tick(8.0)
    n = len(t.sent())
    t.state(gate="none", watch=False)
    assert t.since(n)[:1] == ["stop"]


def test_an_arm_with_the_settings_of_the_light_gets_a_stop(tmp_path: Path) -> None:
    """The focus step ended too, but the controller has the settings of the light."""
    t = LightRig(tmp_path)
    t.focus()
    t.lit()
    t.do(cmd.SetFocusStep(False))
    t.rig.feed([dumps_record({"t": "state", "state": "idle", "reason": "stop", "fault": False})])
    n = len(t.sent())
    t.state(gate="closed", watch=True)
    assert t.since(n)[:1] == ["stop"]


def test_the_block_ends_with_the_user_of_the_light(tmp_path: Path) -> None:
    """To let the light go does not end the block: the focus step is still active."""
    t = LightRig(tmp_path)
    t.focus()
    t.lit()
    _time_limit(t)
    assert t.reason()
    t.do(cmd.SetWatchLight("calibration", False), cmd.Ready())
    assert "camera calibration" in t.reason() and t.arms() == ["ready 300"]
    t.do(cmd.SetFocusStep(False))
    assert t.reason() == ""


def test_the_focus_step_ends_without_letting_the_light_go(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.focus()
    t.lit()
    n = len(t.sent())
    t.do(cmd.SetFocusStep(False))
    assert t.since(n) == ["stop"] and t.light.state == "off"


def test_two_users(tmp_path: Path) -> None:
    """The light stays until the last one lets it go."""
    t = LightRig(tmp_path)
    t.do(cmd.SetPreview(True), cmd.SetFocusStep(True))
    t.do(cmd.SetWatchLight("preview", True), cmd.SetWatchLight("calibration", True))
    t.lit()
    assert t.light.users == ("preview", "calibration")
    n = len(t.sent())
    t.do(cmd.SetWatchLight("calibration", False))
    t.watch_frames(0.5)
    assert t.since(n) == [] and t.light.users == ("preview",) and t.light.state == "on"
    t.do(cmd.SetWatchLight("preview", False))
    assert t.since(n) == ["stop"]


def test_the_preview_lets_go_and_the_calibration_stays(tmp_path: Path) -> None:
    """The preview is open without a request: the present rule (it blocks the arm) is back."""
    t = LightRig(tmp_path)
    t.do(cmd.SetPreview(True), cmd.SetFocusStep(True))
    t.do(cmd.SetWatchLight("preview", True), cmd.SetWatchLight("calibration", True))
    t.lit()
    n = len(t.sent())
    t.do(cmd.SetWatchLight("preview", False))
    t.tick(20.0)
    assert t.since(n)[0] == "stop" and not t.core.light.requested


def test_a_restart_ends_a_request_that_waits(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.preview()
    _restart(t)
    assert not t.core.light.requested and "restarted" in t.light.text


def test_a_normal_arm_after_the_light(tmp_path: Path) -> None:
    """The tee watcher is on: after the light, the next Ready is the usual one."""
    t = LightRig(tmp_path)
    t.enable()
    t.focus()
    t.lit()
    t.do(cmd.SetFocusStep(False))
    t.idle()
    t.tick(8.0)
    n = len(t.sent())
    t.lit(3.0)
    assert t.since(n) == ["set watch_hz 0", *LIGHT_SETS, "ready 300", "ball present"]
    assert t.core.tee.active


@pytest.mark.parametrize("tee_on", [False, True])
def test_no_picture_with_light_ends_the_light(tmp_path: Path, tee_on: bool) -> None:
    """Also with the tee watcher on: this is not its problem, it does not operate in this arm."""
    t = LightRig(tmp_path)
    if tee_on:
        t.enable()
    t.preview()
    t.arm()
    t.state(gate="closed", watch=True)
    t.watch_start(t.rig.clock.now_ns() / S + 0.05)
    n = len(t.sent())
    t.watch_frames(3.5, lit_ok=False)
    assert t.core.light.requested
    t.watch_frames(1.0, lit_ok=False)
    assert not t.core.light.requested and t.since(n)[0] == "stop"
    assert watch_light.NO_LIGHT in t.light.text
    assert not t.rig.of(out.FaultRaised) and not tee_problems(t.rig)


# ====================================================================== limits of the arm


def test_ready_without_the_settings_does_not_arm(tmp_path: Path) -> None:
    """The gate setting did not go: no arm (the tee watcher would arm without a gate)."""
    t = LightRig(tmp_path)
    t.rig.link.replies["set ball_gate 1"] = reply("set", ok=False, text="Refused")
    t.preview()
    t.do(cmd.Ready())
    assert t.arms() == [] and not t.core.arm.armed
    t.rig.link.replies["set ball_gate 1"] = RequestTimeout("no ack")
    t.do(cmd.Ready())
    assert t.arms() == []


@pytest.mark.parametrize("on", [True, False])
def test_a_change_of_the_request_before_the_arm_command(tmp_path: Path, on: bool) -> None:
    """The settings of the arm job do not agree with the request at its last check."""
    t = LightRig(tmp_path)
    if not on:
        t.focus()
    t.core.handle(cmd.Ready())
    if on:
        t.core.handle(cmd.SetFocusStep(True))  # after Ready: else it is refused (issue #605)
        t.core.handle(cmd.SetWatchLight("calibration", True))
        assert t.refused == [watch_light.ARM_ON_ITS_WAY]
        t.rig.run_jobs()
        assert t.arms() == [] and not t.core.light.requested
        return
    t.core.handle(cmd.SetWatchLight("calibration", False))
    t.rig.run_jobs()
    assert t.arms() == [] and "stop" in t.sent()


def test_the_last_check_compares_the_settings_with_the_request(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    tee = t.core.tee
    assert tee.arm_refusal(None) == ""
    t.focus()
    assert tee.arm_refusal(None) != ""


@pytest.mark.parametrize("user", ["preview", "focus"])
def test_no_bench_arm(tmp_path: Path, user: str) -> None:
    t = LightRig(tmp_path)
    getattr(t, user)()
    t.do(cmd.BenchArm(60, confirmed=True))
    assert t.arms() == []


def test_a_foreign_arm_ends_the_light(tmp_path: Path) -> None:
    """Another program armed the controller (no Ready of the app): with the preview open, stop."""
    t = LightRig(tmp_path)
    t.preview()
    n = len(t.sent())
    t.state(gate="none", watch=False)
    assert "stop" in t.sent()[n:] and not t.core.light.requested and t.arms() == []


# ====================================================================== the ball gate


@pytest.mark.parametrize("user", ["preview", "focus"])
def test_the_gate_stays_closed(tmp_path: Path, user: str) -> None:
    """The tee watcher is on, with zones and a still ball: with the light, no 'ball present'. A
    trigger is a blocked trigger."""
    t = LightRig(tmp_path)
    t.enable()
    getattr(t, user)()
    t.lit(4.0)
    assert "ball present" not in t.sent() and t.core.tee.gate == "closed"
    assert t.core.tee_may_open()
    assert not t.core.tee.active and t.core.tee.reason() == LIGHT_ONLY
    assert t.core.tee._shown_status() is None and t.w.count("feed") == 0
    rec = {"t": "watch", "ev": "tick", "frames": 60, "flashes": 30, "no_shutter": 0, "late": 0}
    t.rig.feed([dumps_record({**rec, "gated": 1})])
    assert not t.rig.of(out.ShotStarted) and len(t.rig.of(out.TriggerBlocked)) == 1


def test_a_request_closes_the_open_gate(tmp_path: Path) -> None:
    """An arm of the tee watcher with the open gate: 'ball absent', and the gate stays closed
    until the release. That arm then goes on as before: no stop."""
    t = LightRig(tmp_path)
    t.enable()
    t.lit(2.5)
    assert t.sent()[-1] == "ball present"
    n = len(t.sent())
    t.watch_stop()
    t.state(gate="open", watch=False)
    t.do(cmd.SetFocusStep(True))
    t.do(cmd.SetWatchLight("calibration", True))
    # One of the focus step, one of the request.
    assert t.since(n) == ["ball absent"] * 2
    now = t.rig.clock.now_ns() / S
    t.state(gate="closed", watch=True)
    t.watch_start(now + 0.05)
    t.watch_frames(4.0)
    assert t.since(n) == ["ball absent"] * 2 and t.light.state == "on"
    assert t.core.light.latest("a") is not None
    t.do(cmd.SetFocusStep(False))
    assert not t.core.light.requested and t.since(n) == ["ball absent"] * 2
    t.watch_frames(3.0)
    assert t.since(n) == ["ball absent"] * 2 + ["ball present"] and t.core.arm.armed


def test_the_request_wins_over_an_opening_on_its_way(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.enable()
    t.do(cmd.SetFocusStep(True))
    t.do(cmd.SetFocusStep(False))
    t.lit(0.8)
    t.core.arm.ball_present()  # in the queue
    t.core.handle(cmd.SetFocusStep(True))
    t.core.handle(cmd.SetWatchLight("calibration", True))
    t.rig.run_jobs()
    assert "ball present" not in t.sent()


# ====================================================================== the setup preview


def test_the_preview_without_a_request_blocks_the_arm_as_before(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.enable()
    t.do(cmd.SetPreview(True), cmd.Ready())
    assert t.arms() == [] and t.reason() == "The setup preview is open."
    assert set(t.rig.frames.modes.values()) == {"stream"}


def test_the_preview_stops_a_light_arm(tmp_path: Path) -> None:
    """The setup preview opens in the light arm of the focus step: stop, as always."""
    t = LightRig(tmp_path)
    t.focus()
    t.lit()
    n = len(t.sent())
    t.do(cmd.SetPreview(True))
    assert t.since(n)[0] == "stop" and not t.core.light.requested
    assert t.reason() == "The setup preview is open."


def test_the_camera_modes_of_the_preview(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.do(cmd.SetPreview(True))
    assert set(t.rig.frames.modes.values()) == {"stream"}
    t.do(cmd.SetWatchLight("preview", True))
    assert set(t.rig.frames.modes.values()) == {"trigger"}
    t.lit()
    t.do(cmd.SetWatchLight("preview", False))
    t.idle()
    for k in range(6):
        t.tick(t.rig.clock.now_ns() / S + 1)
        assert k or t.core.preview_open
    assert set(t.rig.frames.modes.values()) == {"stream"}
    t.do(cmd.SetPreview(False))
    assert set(t.rig.frames.modes.values()) == {"trigger"}


# ====================================================================== stream mode


class LightStreamRig(StreamRig):
    """Stream mode, no tee zone: the focus step has the light."""

    def enable(self, lit: bool = True, **kw: Any) -> None:
        self.core.handle(cmd.SetFocusStep(True))
        self.core.handle(cmd.SetWatchLight("calibration", True))
        self.rig.run_jobs()


def test_stream_mode(tmp_path: Path) -> None:
    t = LightStreamRig(tmp_path)
    sent = [c for c in t.sent() if c.startswith(("set ", "ready"))]
    assert sent[-6:] == [
        *LIGHT_SETS[:2],
        "set watch_flash_width_us 40",
        *LIGHT_SETS[3:],
        "ready 300",
    ]
    assert "set camera_sync delay" in sent
    t.watch_on()
    t.run(6.0)
    assert t.core.light.requested and not t.present()
    for c in "ab":
        frame = t.core.light.latest(c)  # type: ignore[arg-type]
        assert frame is not None and frame.payload.mean() == t.image(True).mean()  # type: ignore[union-attr]
    assert t.rig.of(out.FocusEvent)[-1].text != watch_light.WAIT_TEXT
    assert not t.w.feeds("a") and not t.rig.writer.items and not tee_problems(t.rig)


def test_stream_mode_without_light(tmp_path: Path) -> None:
    t = LightStreamRig(tmp_path)
    t.dark = "ab"
    t.watch_on()
    n = len(t.sent())
    t.run(6.0)
    assert not t.core.light.requested and "stop" in t.sent()[n:]
