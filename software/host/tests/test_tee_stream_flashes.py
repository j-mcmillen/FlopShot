"""The tee watcher with watch flashes and the cameras in stream mode (issue #527): the cameras
ignore the trigger, and each flash is in one stream frame of a camera, or in none. The frames have
the period and the exposure of the real cameras (``StreamShutters``)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import S, tee_problems
from test_tee_core import PERIOD_US, H, TeeRig, W

from flopshot.cameras.interface import Frame
from flopshot.core.tee import FLASH_NOT_SEEN, NO_WATCH_FRAMES
from flopshot.core.tee_light import WATCH_LIGHT_MIN, lit_frame
from flopshot.link.protocol import dumps_record
from flopshot.sim.stream import StreamShutters
from flopshot.teewatch import TeeWatcher
from flopshot.teewatch.types import TeeState

CAMERA_DELAY_US = 2000
SHUTTERS = StreamShutters(delay_us=14_000)


class StreamRig(TeeRig):
    """``TeeRig`` in stream mode: ``run`` gives the frames of the two cameras. The flashes come 2 ms
    after each lit watch frame. ``dark``: the cameras that see no light. ``cameras``: those that
    give frames."""

    def __init__(self, tmp_path: Path, real: bool = False, shutters: StreamShutters = SHUTTERS):
        super().__init__(tmp_path, mode="stream", proto=9)
        if real:
            self.w = TeeWatcher()  # type: ignore[assignment]
        self.shutters, self.dark, self.cameras = shutters, "", "ab"
        self.now_us = 1_200_000
        self.flashes: list[int] = []
        self.windows = {"a": [0, 0], "b": [0, 0]}  # flashes in a frame, flashes in none
        self.ticks = 0
        self.presents = 0  # the 'ball present' commands before the watch frames of now
        self.enable()
        self.tick(1.1)
        self.arm()

    def watch_on(self) -> None:
        """The controller starts the watch frames 5 ms from now."""
        self.presents = self.sent().count("ball present")
        self.state(gate="closed", watch=True)
        self.start_us = self.now_us + 5000
        rec = {"t": "watch", "ev": "start", "start_us": self.start_us, "period_us": PERIOD_US}
        self.rig.feed([dumps_record({**rec, "flash_div": 2, "width_us": 40})])
        self.flashes = [self.start_us + 2 * k * PERIOD_US + CAMERA_DELAY_US for k in range(400)]
        for c in "ab":
            for t in self.flashes[:40]:
                self.windows[c][self.shutters.exposure_at(c, t + 20) is None] += 1

    def watch_off(self, why: str = "ball present") -> None:
        self.watch_stop(why)
        self.flashes = [t for t in self.flashes if t < self.now_us]

    def image(self, lit: bool) -> np.ndarray:
        image, *_ = self.scene.image_for(0, 0, "lit" if lit else "unlit")
        return np.array(image)

    def run(self, seconds: float) -> None:
        end = self.now_us + round(seconds * 1e6)
        sh, step = self.shutters, 0
        times = sorted(
            (t, c)
            for c in self.cameras
            for t in range(sh.next_arrival_us(c, self.now_us), end, sh.period_us)
        )
        next_tick = self.now_us
        for t, c in times:
            self.now_us = t
            opens = t - sh.delay_us
            lit = any(opens <= f + 20 <= opens + sh.exposure_us for f in self.flashes)
            self.rig.clock.set_ns(t * 1000)
            self.rig.frame(c, t / 1e6, image=self.image(lit and c not in self.dark))  # type: ignore[arg-type]
            if t >= next_tick:
                next_tick = t + 50_000
                self.tick(t / 1e6)
                step += 1
                # Firmware R13: 'ball present' ends the watch frames before its ack, thus no tick
                # record comes after it (issue #586).
                opened = self.sent().count("ball present") > self.presents
                if step % 20 == 0 and self.flashes and self.flashes[-1] > t and not opened:
                    self.ticks += 19
                    rec = {"t": "watch", "ev": "tick", "frames": self.ticks, "flashes": 9}
                    self.rig.feed([dumps_record({**rec, "no_shutter": 0, "late": 0, "gated": 0})])
        self.now_us = end
        self.tick(end / 1e6)

    def present(self) -> bool:
        return "ball present" in self.sent()

    def shot(self) -> None:
        """A shot with the gate open, 0.2 s from now, and the end of the lock-out."""
        trigger_s = self.now_us / 1e6 + 0.2
        lines = self.rig.lines(1, trigger_s, stream=self.shutters)
        head = json.loads(lines[0][1:])
        head["gate"] = "open"
        lines[0] = dumps_record(head)
        self.run(0.35)
        self.rig.feed(lines, at_s=self.now_us / 1e6)
        self.run(0.6)


# ====================================================================== the lit frame


def _frames(levels: list[float]) -> list[Frame]:
    return [
        Frame("a", k, k * 8_290_000, np.full((16, 32), v, dtype=np.uint8), "png-gray8", 32, 16)
        for k, v in enumerate(levels)
    ]


@pytest.mark.parametrize(
    ("levels", "first", "found"),
    [
        ([0, 0, 0, 6, 0, 0], 1, 3),
        ([5, 5, 5, 11, 5, 5], 1, 3),  # room light
        ([0, 0, 0, 0], 1, None),  # the flash was between two exposures
        ([0, 6, 0, 0], 2, None),  # the light of the window before
        ([0, 0, 0, 6], 1, 3),  # the last frame of the window
        ([6, 0, 0], 0, 0),  # no frame before it
        ([0, 0, 9, 9, 9, 9], 1, None),  # the room light changes: not one frame
        ([0, 2, 4, 6, 8], 1, 4),  # a ramp: the last frame has no frame after it
        ([6], 0, None),  # nothing to compare with
        ([], 0, None),
    ],
)
def test_lit_frame(levels: list[float], first: int, found: int | None) -> None:
    for expected in (None, 0, 3 * 8_290_000):
        assert lit_frame(_frames(levels), first, expected) == found
    assert WATCH_LIGHT_MIN < 6


def test_the_search_starts_at_the_expected_place(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each measure costs time: with a known place, 3 of 13 frames are measured."""
    from flopshot.core import tee_light

    measured: list[int] = []
    real = tee_light.mean_level
    monkeypatch.setattr(tee_light, "mean_level", lambda p: measured.append(1) or real(p))
    frames = _frames([0] * 6 + [6] + [0] * 6)
    assert lit_frame(frames, 1, 6 * 8_290_000) == 6 and len(measured) == 3


def test_the_brightest_frame_near_the_expected_place_counts() -> None:
    """Room light with a ripple: a weak false light nearer to the expected place than the flash."""
    frames = _frames([20, 20, 20, 20, 22, 20, 26, 20, 20])
    assert lit_frame(frames, 1, round(4.8 * 8_290_000)) == 6
    assert lit_frame(frames, 1) == 6


# ====================================================================== the arm


def test_the_firmware_settings_of_the_arm(tmp_path: Path) -> None:
    t = StreamRig(tmp_path)
    s = t.rig.link.settings
    names = ("watch_hz", "watch_flash_div", "watch_flash_width_us", "ball_gate", "camera_sync")
    assert [s[n] for n in names] == [19, 2, 40, 1, "delay"]
    assert not t.core.tee.raw_stream


@pytest.mark.parametrize("real", [False, True])
def test_the_gate_opens_for_a_still_ball(tmp_path: Path, real: bool) -> None:
    t = StreamRig(tmp_path, real)
    t.watch_on()
    assert t.windows["a"][1] > 0 and t.windows["b"][1] > 0  # some flashes are in no frame
    t.run(0.8)
    assert not t.present()
    t.run(2.2)
    assert t.present() and t.core.tee.gate == "open"
    event = [e for e in t.tee_events() if e.lit][-1]
    assert event.watch and event.flash_ok is True and event.status is not None
    assert not tee_problems(t.rig)
    # Not each frame goes to the detector, and the lit frames have the light.
    if not real:
        lit = [c for c in t.w.feeds("a") if c[3] is True]
        dark = [c for c in t.w.feeds("a") if c[3] is False]
        assert 10 <= len(lit) <= 20 and len(dark) <= 25 and not t.w.feeds("a")[0][3]


def test_no_ball_opens_no_gate_and_the_status_stays_fresh(tmp_path: Path) -> None:
    t = StreamRig(tmp_path)
    t.scene.remove()
    t.watch_on()
    states: set[TeeState] = set()
    for _ in range(50):
        t.run(0.1)
        if t.now_us > 2_000_000:
            status = t.core.tee._shown_status()
            assert status is not None
            states.add(status.state)
    assert states == {"no_ball"} and not t.present()
    assert not tee_problems(t.rig)


def test_the_gate_stays_open_without_watch_flashes(tmp_path: Path) -> None:
    """While the gate is open there are no watch flashes, thus only dark frames: this is not a ball
    that left (as in trigger mode, the controller closes the gate after ``ball_hold_s``)."""
    t = StreamRig(tmp_path)
    t.watch_on()
    t.run(3.0)
    assert t.core.tee.gate == "open"
    t.watch_off()
    t.state(gate="open", watch=False)
    t.run(5.0)
    assert "ball absent" not in t.sent() and t.core.tee.gate == "open"


def test_old_windows_are_not_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The core stands still for 3.2 s: the windows older than 2 s do not go to the detector."""
    t = StreamRig(tmp_path)
    t.scene.remove()
    t.watch_on()
    t.run(1.0)
    tee, ages = t.core.tee, []
    feed = tee._feed

    def keep(items: list[Any], run_id: int | None) -> None:
        ages.extend((t.now_us * 1000 - it.start_ns) / S for it in items)
        feed(items, run_id)

    monkeypatch.setattr(tee, "_feed", keep)
    frames = t.core.frames
    monkeypatch.setattr(frames, "expire", lambda now: [])  # the frames stay in the ring
    with monkeypatch.context() as stall:
        stall.setattr(t, "tick", lambda *_: None)
        stall.setattr(tee, "collect", lambda: None)
        t.run(3.2)
    t.tick(t.now_us / 1e6)
    assert ages and 1.5 < max(ages) < 2.2  # the age is that of the end of the window (0.1 s later)


# ====================================================================== the health check


def test_no_light_stops_the_strobe(tmp_path: Path) -> None:
    t = StreamRig(tmp_path)
    t.dark = "ab"
    t.watch_on()
    t.run(3.5)
    assert not tee_problems(t.rig) and "stop" not in t.sent()[-1:]
    t.run(1.2)
    assert any(FLASH_NOT_SEEN in f.text for f in tee_problems(t.rig))
    assert t.sent()[-1] == "stop" and t.core.tee.flash_ok is False


def test_the_light_of_one_camera_is_sufficient(tmp_path: Path) -> None:
    """The same rule as in trigger mode: a fault only if no camera with a zone sees the light."""
    t = StreamRig(tmp_path)
    t.dark = "b"
    t.scene.remove()
    t.watch_on()
    t.run(6.0)
    assert not tee_problems(t.rig) and t.core.tee.flash_ok is True


def test_the_light_that_ends_stops_the_strobe(tmp_path: Path) -> None:
    t = StreamRig(tmp_path)
    t.scene.remove()
    t.watch_on()
    t.run(5.0)
    assert t.core.tee.flash_ok is True and not tee_problems(t.rig)
    t.dark = "ab"
    t.run(2.5)
    assert any(FLASH_NOT_SEEN in f.text for f in tee_problems(t.rig))
    assert t.sent()[-1] == "stop"


def test_a_camera_without_frames_stops_the_strobe(tmp_path: Path) -> None:
    t = StreamRig(tmp_path)
    t.scene.remove()
    t.watch_on()
    t.run(3.0)
    t.cameras = "a"
    t.run(2.5)
    texts = [f.text for f in tee_problems(t.rig)]
    assert any(f"{NO_WATCH_FRAMES} (camera B)" in x for x in texts), texts
    assert t.sent()[-1] == "stop"


# ====================================================================== after a shot


@pytest.mark.parametrize("left", [True, False])
def test_the_gone_check(tmp_path: Path, left: bool) -> None:
    t = StreamRig(tmp_path, real=True)
    t.watch_on()
    t.run(3.0)
    assert t.core.tee.gate == "open"
    t.watch_off()
    t.state(gate="open", watch=False)
    if left:
        t.scene.remove()
    t.shot()
    assert t.core.tee.gone is not None
    t.watch_on()  # the lock-out ended
    t.run(1.0)
    tee = t.core.tee.record_tee(1)
    assert tee is not None and tee.lit is True
    assert tee.gone == ("gone" if left else "still_there"), tee
    assert t.core.tee.gone is None
    (record,) = [r for r in t.rig.writer.records if r.kind == "shot"]
    (check,) = [c for c in record.checks["results"] if c["name"] == "flashes_in_exposure"]
    assert check["pass"] and "Not examined" in check["text"]


# ====================================================================== the calibration state


def test_the_images_for_the_calibration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The lit frames of the two cameras go to the calibration manager, 10 or more of each in 2 s:
    the presence check needs them."""
    t = StreamRig(tmp_path)
    got: dict[str, list[int]] = {"a": [], "b": []}

    def take(images: tuple[tuple[Any, int, Any], ...]) -> None:
        for camera, t_ns, image in images:
            assert np.asarray(image).mean() > 20 and image.shape == (H, W)
            got[camera].append(t_ns)

    monkeypatch.setattr(t.core.calibration, "on_lit_watch_images", take)
    t.scene.remove()
    t.watch_on()
    t.run(6.0)
    for times in got.values():
        assert times == sorted(times)
        for start in range(2, 5):
            assert sum(start * S <= x < (start + 2) * S for x in times) >= 10
