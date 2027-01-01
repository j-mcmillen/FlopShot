"""The setup light (issue #557; docs/safety.md section 2.3): the rules after a refusal, after the
end of the light and with an open gate, one dark camera, and an error in the core. Without
threads."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from core_rig import S, reply
from test_tee_core import PERIOD_US
from test_watch_light import LIGHT_SETS, LightRig, LightStreamRig, _link, _time_limit

from flopshot.cameras.service import CameraService, ServiceConfig
from flopshot.cameras.test_layer import TestCameraLayer
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import tee as tee_module
from flopshot.core import watch_light
from flopshot.core.app import CaptureApp
from flopshot.core.board_capture import BoardCaptureManager
from flopshot.link.client import RequestTimeout

DARK, LIGHT = 10, 16


def _frames(t: LightRig, seconds: float, level: Callable[[str, int], int]) -> None:
    """The watch frames of the schedule with a mean level for each camera and index."""
    for _ in range(round(seconds * 1e6 / PERIOD_US)):
        i = t.frame_i
        t.frame_i += 1
        at = (t.start_us + i * PERIOD_US) / 1e6 + 0.002
        t.rig.clock.set_ns(round(at * S))
        for c in ("a", "b"):
            t.rig.frame(c, at, image=np.full((16, 32), level(c, i), np.uint8))  # type: ignore[arg-type]
        t.rig.run_jobs()
        if i % 4 == 0:
            t.tick(at)


def _light_arm(t: LightRig) -> None:
    """Ready and the start of the watch frames, no frame yet."""
    t.arm()
    t.state(gate="closed", watch=True)
    t.watch_start(t.rig.clock.now_ns() / S + 0.05)


def _later(t: LightRig, seconds: float) -> None:
    t.tick(t.rig.clock.now_ns() / S + seconds)


# ====================================================================== the block of the arm


def _no_link(t: LightRig) -> None:
    _link(t)
    t.focus()
    t.rig.ready(proto=3)


def _mixed(t: LightRig) -> None:
    t.core.session_camera_modes["b"] = "stream"
    t.focus()


def _old(t: LightRig) -> None:
    t.rig.ready(proto=2)
    t.focus()


def _on_its_way(t: LightRig) -> None:
    t.core.handle(cmd.Ready())  # before the step: else it is refused (issue #605)
    t.core.handle(cmd.SetFocusStep(True))
    t.core.handle(cmd.SetWatchLight("calibration", True))
    t.rig.run_jobs()


REFUSALS = [
    (_no_link, "The controller is not connected."),
    (_mixed, watch_light.MIXED_MODES),
    (_old, watch_light.OLD_FIRMWARE),
    (_on_its_way, watch_light.ARM_ON_ITS_WAY),
]


@pytest.mark.parametrize(("refuse", "text"), REFUSALS)
def test_a_refused_request_blocks_the_arm(
    tmp_path: Path, refuse: Callable[[LightRig], None], text: str
) -> None:
    """The person at the unit asked for the light: no arm without a gate while the focus step is
    active. The reason tells the two ways out, and the end of the step is one of them."""
    t = LightRig(tmp_path)
    refuse(t)
    assert t.refused == [text]
    t.do(cmd.Ready())
    _later(t, 8.0)
    t.do(cmd.Ready(), cmd.UserActivity(), cmd.BenchArm(60, confirmed=True))
    assert t.arms() == [] and not t.core.arm.armed
    state = t.rig.of(out.ArmState)[-1]
    assert not state.can_arm and state.reason == t.reason()
    assert "Ask for the light there again" in t.reason() and "end the focus step" in t.reason()
    t.do(cmd.SetWatchLight("calibration", False), cmd.Ready())
    assert t.arms() == [] and t.reason()  # to let it go is not the end of the step
    t.do(cmd.SetFocusStep(False))
    assert t.reason() == ""
    t.do(cmd.Ready())
    assert t.arms() == ["ready 300"]


@pytest.mark.parametrize("refuse", [_no_link, _on_its_way])
def test_a_new_request_ends_the_block(tmp_path: Path, refuse: Callable[[LightRig], None]) -> None:
    t = LightRig(tmp_path)
    refuse(t)
    assert t.reason()
    t.do(cmd.SetWatchLight("calibration", True))
    assert t.reason() == ""
    t.lit()
    assert t.arms() == ["ready 300"] and t.light.state == "on"
    assert t.rig.link.settings["ball_gate"] == 1


def test_a_refused_preview_gives_no_arm(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.core.session_camera_modes["b"] = "stream"
    t.preview()
    t.do(cmd.Ready())
    assert t.refused and t.arms() == [] and t.reason() == "The setup preview is open."
    t.do(cmd.SetPreview(False))
    assert t.reason() == ""


def test_a_user_that_is_not_active_does_not_block(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.do(cmd.SetWatchLight("calibration", True), cmd.SetWatchLight("preview", True))
    assert len(t.refused) == 2 and t.reason() == ""


def test_a_focus_step_that_never_asked_blocks_too(tmp_path: Path) -> None:
    """docs/safety.md 2.3, point 4, and issue #605. The same for a new step after the end of the
    step that asked. The reason is not that of the setup light."""
    t = LightRig(tmp_path)
    t.focus()
    t.do(cmd.SetFocusStep(False), cmd.SetFocusStep(True))
    assert "Without the ball gate" in t.reason() and "asked for" not in t.reason()
    t.do(cmd.Ready())
    assert t.arms() == []


def test_a_refusal_in_an_arm_without_watch_flashes(tmp_path: Path) -> None:
    """The arm of the user has the ball gate (stream mode without watch flashes), thus it goes on.
    Nothing extends this arm, and no Ready goes after it."""
    t = LightRig(tmp_path, mode="stream")
    t.enable(lit=False)
    t.arm()
    n = len(t.sent())
    t.focus()
    (text,) = t.refused
    assert text == watch_light.OTHER_ARM and "a trigger can start a shot now" in text
    assert "Push Stop, ask for the light again, then push Ready" in text
    _later(t, 3.0)
    t.do(cmd.Ready(), cmd.UserActivity())
    assert t.since(n) == [] and t.core.arm.armed
    t.do(cmd.Stop(), cmd.Ready())
    assert t.since(n) == ["stop"]


def test_the_other_refusals_in_an_arm_tell_the_trigger(tmp_path: Path) -> None:
    """An arm of the tee watcher whose gate is open when the step starts."""
    t = LightRig(tmp_path)
    t.enable()
    t.arm()
    t.state(gate="open", watch=False)
    t.core.session_camera_modes["b"] = "stream"
    t.focus()
    assert t.refused == [f"{watch_light.MIXED_MODES} {watch_light.TRIGGER_NOW}"]


def test_an_arm_that_shows_after_a_refusal_gets_a_stop(tmp_path: Path) -> None:
    """The arm command was on the wire already when the request came."""
    t = LightRig(tmp_path)
    t.core.handle(cmd.Ready())
    results = t.rig.arm_jobs.run()
    assert t.arms() == ["ready 300"]
    t.core.handle(cmd.SetFocusStep(True))
    t.core.handle(cmd.SetWatchLight("calibration", True))
    assert t.refused == [watch_light.ARM_ON_ITS_WAY]
    n = len(t.sent())
    for done in results:
        t.core.handle(done)
    t.rig.run_jobs()
    assert t.since(n)[:1] == ["stop"] and not t.core.arm.armed


def test_an_arm_from_before_a_lost_link_gets_a_stop(tmp_path: Path) -> None:
    """The request came without a link: the user does not know that this arm goes on."""
    t = LightRig(tmp_path)
    t.arm()
    t.rig.link.replies["stop"] = RequestTimeout("no link")
    _link(t)
    t.focus()
    assert watch_light.TRIGGER_NOW in t.refused[0]
    del t.rig.link.replies["stop"]
    n = len(t.sent())
    t.rig.ready(proto=3)
    assert "stop" in t.sent()[n:] and t.arms() == ["ready 300"]


def test_an_arm_of_the_tee_watcher_goes_on_after_the_release(tmp_path: Path) -> None:
    """The focus step lets the light go in an arm of the tee watcher: that arm goes on with the
    closed gate, and nothing opens the gate or extends the arm until the step ends."""
    t = LightRig(tmp_path)
    t.enable()
    t.lit(0.8)
    t.focus()
    t.do(cmd.SetWatchLight("calibration", False))
    n = len(t.sent())
    t.watch_frames(3.0)
    t.do(cmd.Ready())
    assert t.since(n) == [] and t.core.tee.active and t.core.tee.gate == "closed"
    assert t.light.state == "off" and t.light.possibly_on
    assert watch_light.ARM_GOES_ON in t.light.text
    t.do(cmd.SetFocusStep(False))
    assert t.since(n) == []  # the detector did not run in the step: no status yet (issue #675)
    t.watch_frames(1.6)
    assert t.since(n) == ["ball present"]


# ====================================================================== the open gate


def _opening(t: LightRig) -> list[Any]:
    """An arm of the tee watcher with 'ball present' on the wire: its answer comes later."""
    t.enable()
    real = t.core.arm.ball_present
    t.core.arm.ball_present = lambda: False  # type: ignore[method-assign]
    t.lit(3.0)
    assert "ball present" not in t.sent()
    t.core.arm.ball_present = real  # type: ignore[method-assign]
    t.core.tee._present_refused_ns = None
    t.core.tee._gate_decision()
    results = t.rig.gate_jobs.run()
    assert t.sent()[-1] == "ball present"
    return results


def test_no_light_before_the_gate_is_closed(tmp_path: Path) -> None:
    """The answer to 'ball present' comes 1 s after the request."""
    t = LightRig(tmp_path)
    results = _opening(t)
    n = len(t.sent())
    t.core.handle(cmd.SetFocusStep(True))
    t.core.handle(cmd.SetWatchLight("calibration", True))
    for k in range(5):
        assert t.light.state == "waiting" and t.light.text == watch_light.GATE_TEXT
        t.core.handle(cmd.ReadSettings())
        t.rig.clock.set_ns(t.rig.clock.now_ns() + S // 5)
        t.core.tick()
        assert k or t.core.light.requested
    for done in results:  # the gate opened
        t.core.handle(done)
    assert t.light.state == "waiting" and t.core.tee.gate == "open"
    closing = t.rig.gate_jobs.run()
    assert t.since(n)[-1] == "ball absent"
    for done in closing:
        t.core.handle(done)
    t.rig.run_jobs()
    assert t.light.state == "waiting"  # the ack, but no record of the closing yet
    t.state(gate="closed", watch=True)
    t.watch_start(t.rig.clock.now_ns() / S + 0.05)
    t.watch_frames(0.5)
    assert t.light.state == "on" and "ball present" not in t.sent()[n:]


def test_the_gate_check_while_the_tee_watcher_operates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The request alone holds the gate: without the hold of the camera calibration."""
    t = LightRig(tmp_path)
    t.enable()
    t.lit(0.3)
    t.focus()
    monkeypatch.setattr(BoardCaptureManager, "holds_gate", property(lambda self: False))
    monkeypatch.setattr(BoardCaptureManager, "pictures_run", property(lambda self: False))
    t.watch_frames(3.0)
    assert t.core.tee.active and t.core.tee.may_open() == ""  # a still ball in the zone
    assert t.core.tee_may_open() == watch_light.GATE_HELD and "ball present" not in t.sent()


# ====================================================================== one dark camera


def test_one_dark_camera(tmp_path: Path) -> None:
    """The light stays on for the good camera, the text names the dark one, and there is no old
    picture. When the good one is dark too, the 4 s rule ends the light."""
    t = LightRig(tmp_path)
    t.preview()
    _light_arm(t)
    alternate = lambda c, i: LIGHT if i % 2 == 0 else DARK  # noqa: E731
    _frames(t, 1.0, alternate)
    assert t.core.light.latest("a") is not None and t.light.text == watch_light.ON_TEXT
    _frames(t, 0.9, lambda c, i: DARK if c == "a" else alternate(c, i))
    assert t.core.light.latest("a") is not None  # approximately 0.95 s old
    _frames(t, 0.3, lambda c, i: DARK if c == "a" else alternate(c, i))
    assert t.core.light.latest("a") is None and t.core.light.latest("b") is not None
    _frames(t, 9.0, lambda c, i: DARK if c == "a" else alternate(c, i))
    assert t.light.state == "on" and "camera A" in t.light.text
    assert t.core.light.latest("a") is None and t.core.light.latest("b") is not None
    n = len(t.sent())
    _frames(t, 3.5, lambda c, i: DARK)
    assert t.core.light.requested
    _frames(t, 1.0, lambda c, i: DARK)
    assert not t.core.light.requested and t.since(n)[0] == "stop"


@pytest.mark.parametrize(
    "noise",
    [
        lambda c, i: DARK + 3 * (i // 60 % 2),  # a step of 3 levels each 60 frames
        lambda c, i: DARK + 3 * (i % 30 == 0),  # one bright frame of 30
        lambda c, i: DARK + round(4 * np.cos(2 * np.pi * 100 * i * PERIOD_US / 1e6)),
        lambda c, i: DARK + round(4 * np.cos(2 * np.pi * 120 * i * PERIOD_US / 1e6)),
    ],
    ids=["step", "blink", "100 Hz", "120 Hz"],
)
def test_noise_without_flashes_is_not_light(
    tmp_path: Path, noise: Callable[[str, int], int]
) -> None:
    t = LightRig(tmp_path)
    t.preview()
    _light_arm(t)
    n = len(t.sent())
    _frames(t, 4.6, noise)
    assert not t.core.light.requested and t.since(n)[0] == "stop"


# ====================================================================== the end of the light


def test_the_open_preview_without_a_request_gets_a_stop(tmp_path: Path) -> None:
    """The calibration has a request too: the arm ends all the same. The frames have light, thus
    this is not the 4 s rule."""
    t = LightRig(tmp_path)
    t.do(cmd.SetPreview(True), cmd.SetFocusStep(True))
    t.do(cmd.SetWatchLight("preview", True), cmd.SetWatchLight("calibration", True))
    t.lit()
    n = len(t.sent())
    t.do(cmd.SetWatchLight("preview", False))
    assert t.since(n) == ["stop"] and not t.core.light.requested
    t.watch_frames(0.5)
    t.do(cmd.Ready())
    assert t.arms() == ["ready 300"]


def test_an_arm_that_shows_while_the_preview_is_open_gets_a_stop(tmp_path: Path) -> None:
    """No request for the light: the rule of the arm manager alone (design section 9)."""
    t = LightRig(tmp_path)
    t.do(cmd.SetPreview(True))
    n = len(t.sent())
    t.state(gate="none", watch=False)
    assert t.since(n) == ["stop"]


def test_the_end_tells_a_stop_that_is_not_confirmed(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.focus()
    t.lit()
    t.rig.link.replies["stop"] = RequestTimeout("no ack")
    t.do(cmd.SetFocusStep(False))
    assert t.light.state == "off" and t.light.possibly_on
    assert watch_light.POSSIBLY_ON in t.light.text
    t.idle()  # the controller tells that it stopped
    assert t.light.state == "off" and not t.light.possibly_on
    assert watch_light.POSSIBLY_ON not in t.light.text and "ended" in t.light.text


@pytest.mark.parametrize("end", ["link back", "arm time"])
def test_the_end_with_a_lost_link(tmp_path: Path, end: str) -> None:
    """The watch flashes possibly go on with the closed gate until the link is back (then 'stop')
    or the arm time ends."""
    t = LightRig(tmp_path)
    t.preview()
    t.lit()
    t.rig.link.replies["stop"] = RequestTimeout("no link")
    _link(t)
    assert t.light.state == "off" and t.light.possibly_on
    assert "link" in t.light.text and watch_light.POSSIBLY_ON in t.light.text
    assert "ball present" not in t.sent()
    if end == "link back":
        del t.rig.link.replies["stop"]
        n = len(t.sent())
        t.rig.ready(proto=3)
        assert "stop" in t.sent()[n:]
    else:
        _later(t, 200.0)
        assert t.light.possibly_on
        _later(t, 110.0)
    assert not t.core.arm.armed and not t.light.possibly_on


def test_a_new_request_before_the_stop_is_confirmed(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.focus()
    t.lit()
    t.rig.link.replies["stop"] = RequestTimeout("no ack")
    t.do(cmd.SetWatchLight("calibration", False), cmd.SetWatchLight("calibration", True))
    assert t.light.state == "waiting" and t.light.possibly_on
    assert t.light.text == watch_light.STOP_WAITS
    t.idle()
    assert not t.light.possibly_on and t.light.text == watch_light.WAIT_TEXT


@pytest.mark.parametrize("persistent", [True, False])
def test_an_error_in_the_poll(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, persistent: bool
) -> None:
    """One 'stop', one message, the request ends and blocks the arm, and the core goes on."""
    t = LightRig(tmp_path)
    t.focus()
    t.lit()
    n, m = len(t.sent()), len(t.rig.messages("error"))

    def broken(user: str) -> bool:
        if not persistent:
            monkeypatch.undo()
        raise RuntimeError("injected")

    monkeypatch.setattr(t.core.light, "_holds", broken)
    for _ in range(20):
        _later(t, 0.05)
    t.watch_frames(0.3)
    assert t.since(n)[0] == "stop" and t.since(n).count("stop") == 1
    errors = t.rig.messages("error")[m:]
    assert len(errors) == 1 and "injected" in errors[0]
    assert not t.core.light.requested and t.light.state == "off" and not t.core.arm.armed
    t.do(cmd.Ready())
    assert t.arms() == ["ready 300"] and t.reason()
    monkeypatch.undo()
    t.do(cmd.SetFocusStep(False))
    assert t.reason() == ""


# ====================================================================== limits of a light arm


def test_no_calibration_frames_in_a_light_arm_of_the_preview(tmp_path: Path) -> None:
    t = LightRig(tmp_path, proto=9)
    t.preview()
    t.lit()
    text = (
        "The strobe is armed only for the setup light. Push Stop, then start the calibration step "
        "again."
    )
    assert t.core.arm.calibration_reason() == text
    assert t.core.tee.calibration_frames_reason(True) == text
    assert t.core.arm.calibration_frames(1) and t.arms() == ["ready 300"]


@pytest.mark.parametrize("light", [True, False])
def test_no_movement_check_in_a_light_arm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, light: bool
) -> None:
    t = LightRig(tmp_path)
    given: list[Any] = []
    monkeypatch.setattr(t.core.calibration, "on_lit_watch_images", given.append)
    if light:
        t.focus()
    else:
        t.enable()  # the tee watcher: the check has its images
    t.lit(0.8)
    assert bool(given) is not light


def _rates(t: LightRig) -> list[float]:
    rates: list[float] = []

    def set_rate(camera: str, hz: float) -> None:
        if camera == "a":
            rates.append(hz)

    t.rig.frames.set_trigger_rate = set_rate  # type: ignore[attr-defined]
    return rates


def test_the_trigger_rate_for_the_light(tmp_path: Path) -> None:
    """The camera services permit the watch frames from the request on, thus before the first one,
    and up to 2 s after the last one."""
    t = LightRig(tmp_path)
    rates = _rates(t)
    t.focus()
    _later(t, 0.1)
    assert rates == [19.0]
    t.lit()
    last = t.rig.clock.now_ns() / S
    t.do(cmd.SetFocusStep(False))
    t.idle()
    t.tick(last + 1.9)
    assert rates == [19.0]
    t.tick(last + 2.1)
    assert rates == [19.0, 0.0]


def test_the_trigger_rate_after_the_tee_watcher_was_switched_off(tmp_path: Path) -> None:
    """The same rule: the tee watcher goes off in its arm. A camera that gives more frames after
    the end does not make the time longer."""
    t = LightRig(tmp_path)
    rates = _rates(t)
    t.enable()
    t.lit(0.8)
    last = t.rig.clock.now_ns() / S
    t.do(cmd.SetTeeWatch(False, t.core.tee.config))
    t.idle()
    assert rates == [19.0]
    for k in range(1, 50):
        t.rig.frame("a", last + 0.3 + k * 0.01)
    t.tick(last + 1.9)
    assert rates == [19.0]
    t.tick(last + 2.1)
    assert rates == [19.0, 0.0] and tee_module.RATE_STAYS_S == 2.0


def test_stream_mode_with_one_dark_camera(tmp_path: Path) -> None:
    t = LightStreamRig(tmp_path)
    t.dark = "a"
    t.watch_on()
    t.run(8.0)
    assert t.core.light.requested and "camera A" in t.rig.of(out.WatchLightEvent)[-1].text
    assert t.core.light.latest("a") is None and t.core.light.latest("b") is not None


def test_a_refused_gate_setting_ends_with_no_arm_and_the_request_stays(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.focus()
    t.rig.link.replies["set ball_gate 1"] = reply("set", ok=False, text="Refused")
    t.do(cmd.Ready())
    assert t.arms() == [] and t.core.light.requested
    del t.rig.link.replies["set ball_gate 1"]
    n = len(t.sent())
    t.do(cmd.Ready())
    assert t.since(n)[-1] == "ready 300" and set(LIGHT_SETS) & set(t.since(n))


def test_the_end_of_the_arm_time_ends_the_light(tmp_path: Path) -> None:
    t = LightRig(tmp_path)
    t.preview()
    t.lit()
    _time_limit(t)
    assert t.light.state == "off" and not t.light.possibly_on and t.reason()


@pytest.mark.parametrize("streams", [False, True])
def test_the_guard_of_the_camera_service_after_the_light(tmp_path: Path, streams: bool) -> None:
    """With the real guard of the camera service: the end of the light gives no error "streams in
    trigger mode". A camera that goes on with 20 frames each second gives it after the 2 s."""
    t = LightRig(tmp_path)
    errors: list[tuple[float, str]] = []
    now = [0.0]

    def sink(item: Any) -> None:
        if getattr(item, "kind", "") == "error":
            errors.append((now[0], item.text))

    service = CameraService("a", TestCameraLayer(), sink, ServiceConfig(mode="trigger"))  # type: ignore[arg-type]

    def set_rate(camera: str, hz: float) -> None:
        if camera == "a":
            service.set_trigger_rate(hz)

    def frame(at: float) -> None:
        now[0] = at
        service._streams(round(at * S))

    t.rig.frames.set_trigger_rate = set_rate  # type: ignore[attr-defined]
    t.focus()
    _light_arm(t)
    first = t.start_us / 1e6
    t.watch_frames(1.6)
    for k in range(t.frame_i):
        frame(first + k * PERIOD_US / 1e6 + 0.002)
    end = now[0]
    t.do(cmd.SetFocusStep(False))
    t.idle()
    for k in range(1, 100):
        t.tick(end + k * 0.05)
        if streams or k == 1:  # k == 1: the last frame of the watch run
            frame(end + k * 0.05)
    if streams:
        ((at, text),) = errors
        assert "streams in trigger mode" in text and 1.9 < at - end < 2.3
    else:
        assert errors == []


def test_ready_with_the_light_of_the_other_user(tmp_path: Path) -> None:
    """The calibration let its light go and the focus step is active: the light arm of the preview
    goes on, but Ready does not extend it before the calibration asks again or ends."""
    t = LightRig(tmp_path)
    t.do(cmd.SetPreview(True), cmd.SetFocusStep(True))
    t.do(cmd.SetWatchLight("preview", True), cmd.SetWatchLight("calibration", True))
    t.lit()
    n = len(t.sent())
    t.do(cmd.SetWatchLight("calibration", False), cmd.Ready())
    t.watch_frames(0.5)
    assert t.since(n) == [] and t.light.state == "on" and "end the focus step" in t.reason()
    t.do(cmd.SetFocusStep(False), cmd.Ready())
    assert t.since(n) == ["ready 300"]


def test_latest_frame_without_a_new_picture_with_light() -> None:
    """The newest frame in the ring, as without the light."""
    lit, ring = object(), object()
    given: list[Any] = [lit, None]
    app = SimpleNamespace(
        core=SimpleNamespace(light=SimpleNamespace(latest=lambda c: given.pop(0))),
        services={"a": SimpleNamespace(latest=lambda: ring)},
    )
    assert CaptureApp.latest_frame(app, "a") is lit  # type: ignore[arg-type]
    assert CaptureApp.latest_frame(app, "a") is ring  # type: ignore[arg-type]


def test_a_key_extends_the_light_arm_as_each_arm(tmp_path: Path) -> None:
    """docs/safety.md 2.3, point 1: the usual rules of the arm time."""
    t = LightRig(tmp_path, proto=9)
    t.focus()
    t.do(cmd.UserActivity())
    assert t.arms() == []  # the request and a key do not arm
    t.lit()
    answer = reply("ready", text="User extension: the arm stays for 300 s from now.")
    t.rig.link.replies["ready extend 300"] = answer
    n = len(t.sent())
    t.do(cmd.UserActivity())
    assert t.since(n) == ["ready extend 300"]


def test_the_block_ends_with_the_pictures_of_the_board(tmp_path: Path) -> None:
    """The pictures of the board ended (the result shows): the user of the light ended, thus the
    block of the light too. An arm without a gate stays refused until the user ends the procedure
    (issue #605; docs/safety.md 2.3, point 4)."""
    t = LightRig(tmp_path)
    t.focus()
    t.lit()
    _time_limit(t)
    assert t.reason()
    t.core.board.focus = False
    t.core.board.phase = "done"
    _later(t, 0.1)
    assert "asked for the light" not in t.reason() and "Without the ball gate" in t.reason()
    t.do(cmd.EndBoardCapture(False))
    assert t.reason() == ""
