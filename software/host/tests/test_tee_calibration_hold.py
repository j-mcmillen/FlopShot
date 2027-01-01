"""No detector of the ball while a calibration holds the ball gate (issue #675, owner decision of
1 January 2027). The pictures with light, the health check and the start after it go on."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import tee_problems
from test_tee_core import TeeRig, _armed_and_watching
from test_tee_stream_flashes import StreamRig

from flopshot.core import commands as cmd
from flopshot.core import tee as tee_module
from flopshot.core.frame_pictures import grey_picture
from flopshot.core.tee import FLASH_NOT_SEEN, NO_WATCH_FRAMES
from flopshot.teewatch import TeeWatcher
from flopshot.teewatch.types import TeeWatchConfig, TeeZone


def hold(t: TeeRig, on: bool, by: str = "focus") -> None:
    command = cmd.SetFocusStep(on) if by == "focus" else cmd.SetSessionCalibrationState(on)
    t.core.handle(command)  # type: ignore[arg-type]
    t.rig.run_jobs()


def images_of(t: TeeRig, patch: pytest.MonkeyPatch) -> dict[str, list[tuple[int, float]]]:
    """The pictures that come to the live view of the board and to the focus step."""
    got: dict[str, list[tuple[int, float]]] = {"a": [], "b": []}

    def take(images: tuple[tuple[Any, int, Any], ...]) -> None:
        for camera, t_ns, image in images:
            got[camera].append((t_ns, float(np.asarray(image).mean())))

    patch.setattr(t.core.board, "on_lit_watch_images", take)
    return got


@pytest.mark.parametrize("by", ["focus", "session"])
def test_stream_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, by: str) -> None:
    t = StreamRig(tmp_path)
    got = images_of(t, monkeypatch)
    decoded: list[float] = []

    def decode(payload: Any) -> Any:
        image = grey_picture(payload)
        decoded.append(float(np.asarray(image).mean()))
        return image

    monkeypatch.setattr(tee_module, "grey_picture", decode)
    hold(t, True, by)
    t.watch_on()
    t.run(3.0)
    # The ball is still for 3 s, but there is no detector, no status and no gate.
    assert not t.w.feeds() and t.core.tee.status is None and not t.present()
    assert t.core.tee.flash_ok is True and not tee_problems(t.rig)
    for values in got.values():
        assert len(values) >= 12 and min(mean for _, mean in values) > 20
    assert len(decoded) == len(got["a"]) + len(got["b"])  # no dark frame is decoded
    # Nothing changes, thus no event goes to the window.
    events = len(t.tee_events())
    t.run(2.0)
    assert len(t.tee_events()) == events
    # After the release: a reset, and the ball must be still for the complete time again.
    released = t.now_us / 1e6
    hold(t, False, by)
    assert ("reset",) in t.w.calls and t.core.tee.may_open() != "" and not t.present()
    t.run(0.8)
    assert t.w.feeds() and not t.present()
    t.run(1.2)
    assert t.present() and t.core.tee.status is not None and t.core.tee.status.t > released


def test_a_status_from_before_does_not_open_the_gate(tmp_path: Path) -> None:
    """A short hold: the status "placed" from before it does not count after it."""
    t = StreamRig(tmp_path)
    t.watch_on()
    t.run(0.9)
    assert t.core.tee.status is not None and not t.present()
    hold(t, True)
    t.run(0.3)
    hold(t, False)
    assert t.core.tee.status is None
    t.run(0.7)  # 1.9 s after the start, but less than 1 s after the release
    assert not t.present()
    t.run(1.0)
    assert t.present()


def test_stream_mode_without_light(tmp_path: Path) -> None:
    t = StreamRig(tmp_path)
    hold(t, True)
    t.watch_on()
    t.run(3.0)
    assert not tee_problems(t.rig)
    t.dark = "ab"
    t.run(2.5)
    assert any(FLASH_NOT_SEEN in f.text for f in tee_problems(t.rig))
    assert t.sent()[-1] == "stop" and not t.w.feeds()


def test_stream_mode_without_frames(tmp_path: Path) -> None:
    t = StreamRig(tmp_path)
    hold(t, True)
    t.watch_on()
    t.run(3.0)
    t.cameras = "a"
    t.run(2.5)
    assert any(f"{NO_WATCH_FRAMES} (camera B)" in f.text for f in tee_problems(t.rig))


def test_trigger_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    t = _armed_and_watching(tmp_path)
    got = images_of(t, monkeypatch)
    hold(t, True)
    fed = len(t.w.feeds())
    t.watch_frames(4.0)
    assert len(t.w.feeds()) == fed and not tee_problems(t.rig)
    assert t.core.tee.flash_ok is True and "ball present" not in t.sent()
    assert all(len(v) >= 30 and min(m for _, m in v[1:]) > 20 for v in got.values())
    t.watch_frames(3.0, lit_ok=False)
    assert any(FLASH_NOT_SEEN in f.text for f in tee_problems(t.rig))
    assert len(t.w.feeds()) == fed


def test_raw_stream(tmp_path: Path) -> None:
    """Without watch flashes the stream frames are only for the detector: none is used."""
    t = TeeRig(tmp_path, mode="stream")
    t.enable(lit=False)
    t.tick(1.1)
    for k in range(10):
        t.rig.frame("a", 1.2 + k * 0.1, image=t.scene.image_for(0, 0, "stream")[0])
        t.tick(1.2 + k * 0.1)
    fed = len(t.w.feeds())
    assert fed
    hold(t, True)
    for k in range(10):
        t.rig.frame("a", 2.3 + k * 0.1, image=t.scene.image_for(0, 0, "stream")[0])
        t.tick(2.3 + k * 0.1)
    assert len(t.w.feeds()) == fed
    hold(t, False)
    t.rig.frame("a", 3.4, image=t.scene.image_for(0, 0, "stream")[0])
    t.tick(3.4)
    assert len(t.w.feeds()) == fed + 1


def test_a_gone_check_that_waits_gets_its_frames(tmp_path: Path) -> None:
    t = StreamRig(tmp_path)
    t.watch_on()
    t.run(3.0)
    assert t.present()
    t.watch_off()
    t.shot()
    assert t.core.tee.gone is not None
    hold(t, True)
    t.scene.remove()
    t.watch_on()
    t.run(1.5)
    assert t.core.tee.gone is None
    info = t.core.tee.record_tee(1)
    assert info is not None and info.gone == "gone"
    fed = len(t.w.feeds())
    t.run(1.0)
    assert len(t.w.feeds()) == fed  # then the detector stops


@pytest.mark.parametrize("light", [0, 3, 40])
def test_the_light_is_the_same_as_in_the_view(light: int) -> None:
    """``TeeWatcher.light`` gives the same judgement as ``feed``, frame by frame."""
    config = TeeWatchConfig(zones={"a": TeeZone(160, 120, 50)}, lit=True)  # type: ignore[dict-item]
    one, two = TeeWatcher(config), TeeWatcher(config)
    random = np.random.default_rng(5)
    seen = []
    for k in range(60):
        lit = k % 2 == 0
        level = 12 + light * lit + 4 * np.sin(k)
        image = np.clip(random.normal(level, 2.0, (240, 320)), 0, 255).astype(np.uint8)
        got = one.light("a", k / 19, image, lit)
        assert got == two.feed("a", k / 19, image, lit).flash_seen
        seen.append(got)
    assert (True in seen) == (light == 40)
    assert one.status(60 / 19).views == {}
    assert one.light("b", 1.0, image, True) is None and one.light("a", 1.0, None, True) is None  # type: ignore[arg-type]
