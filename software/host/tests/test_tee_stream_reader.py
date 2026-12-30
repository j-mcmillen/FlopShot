"""The tee watcher with the frames of the camera reader (issue #603): JPEG data with a turn, the
times of the frame clock, and the arrival up to 25 ms later (more after a lost frame)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import tee_problems
from test_tee_core import W
from test_tee_stream_flashes import StreamRig

from flopshot.cameras.frame_times import CLOCK_PLACE_NS
from flopshot.cameras.interface import Frame
from flopshot.cameras.test_layer import ReaderFrames
from flopshot.core.tee import FLASH_NOT_SEEN
from flopshot.sim.stream import StreamShutters

#: The setting -6 of the real cameras: the shutter is always open.
SHUTTERS = StreamShutters(exposure_us=8290, delay_us=26_000)


class ReaderRig(StreamRig):
    """``StreamRig`` with the frames of the reader. ``kind``: ``jpeg``, ``grey`` (the same pictures,
    decoded) or ``arrival`` (as DirectShow). ``error_us``: the error of the clock relation."""

    def __init__(
        self,
        tmp_path: Path,
        kind: str = "jpeg",
        rotation: int = 0,
        error_us: int = 0,
        real: bool = False,
        clocked: Callable[[int], bool] = lambda t_us: True,
    ) -> None:
        super().__init__(tmp_path, real, SHUTTERS)
        reader = ReaderFrames(decoded=kind != "jpeg")
        made: dict[int, Any] = {}

        def frame(c: str, t_s: float, *, image: np.ndarray) -> Frame:
            t_us = round(t_s * 1e6)
            key = hash(image.tobytes())
            if key not in made:
                sensor = np.rot90(image, 2).copy() if rotation else image
                made[key] = reader.payload(sensor, rotation)
            use = kind != "arrival" and clocked(t_us)
            line_us = t_us - SHUTTERS.delay_us + SHUTTERS.exposure_us + 200 + error_us
            return self.rig.push_frame(
                Frame(
                    c,  # type: ignore[arg-type]
                    self.rig._seq[c],  # type: ignore[index]
                    (line_us if use else t_us) * 1000,
                    made[key],
                    "jpeg" if kind == "jpeg" else "png-gray8",
                    W,
                    image.shape[0],
                    arrival_ns=t_us * 1000,
                    time_source="frame_clock" if use else "arrival",
                )
            )

        self.rig.frame = frame  # type: ignore[method-assign, assignment]


def states(t: StreamRig, seconds: float, status: Callable[[], Any]) -> list[Any]:
    found = []
    for _ in range(round(seconds / 0.1)):
        t.run(0.1)
        found.append(status())
    return found


def story(t: StreamRig) -> dict[str, Any]:
    """An empty tee, a ball on it, the open gate, a shot and the ball that is gone."""
    tee = t.core.tee

    def status() -> Any:
        shown = tee._shown_status()
        return (shown.state if shown is not None else None, tee.flash_ok, tee.gate)

    ball = t.scene.ball
    t.scene.remove()
    t.watch_on()
    empty = states(t, 2.5, status)
    assert not t.present()
    t.scene.place(*ball)
    placed = states(t, 3.0, status)
    assert t.present() and tee.gate == "open"
    return {"empty": empty[10:], "placed": placed[-5:], "problems": tee_problems(t.rig)}


@pytest.mark.parametrize("rotation", [0, 180])
@pytest.mark.parametrize("error_us", [-900, 0, 900])
def test_the_same_states_as_with_decoded_and_old_frames(
    tmp_path: Path, rotation: int, error_us: int
) -> None:
    def run(kind: str) -> dict[str, Any]:
        return story(ReaderRig(tmp_path / kind, kind, rotation, error_us, real=True))

    found = run("jpeg")
    assert found == run("grey") == run("arrival")
    assert {s[0] for s in found["empty"]} == {"no_ball"} and found["problems"] == []


@pytest.mark.parametrize("left", [True, False])
def test_the_gone_check(tmp_path: Path, left: bool) -> None:
    t = ReaderRig(tmp_path, rotation=180, real=True)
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


@pytest.mark.parametrize("error_us", [-900, 900])
def test_the_place_of_the_light_is_known(
    tmp_path: Path, error_us: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first window uses the frame clock already, and not each frame gets a decode."""
    from flopshot.core import tee_light

    calls = []
    real = tee_light.mean_level
    monkeypatch.setattr(tee_light, "mean_level", lambda p: calls.append(1) or real(p))
    t = ReaderRig(tmp_path, error_us=error_us)
    t.watch_on()
    t.run(2.0)
    lit = [c for c in t.w.feeds("a") if c[3] is True]
    windows = len([c for c in t.w.feeds("a") if c[3] is not None]) / 2
    assert len(lit) >= 10 and t.core.tee.flash_ok is True
    # Three frames near the place and their neighbours: at most 5 levels of about 13 frames.
    assert len(calls) <= 5 * 2 * (windows + 1)
    assert not any(t.core.tee._places.values())


def test_a_change_of_the_time_source_forgets_the_place(tmp_path: Path) -> None:
    """DirectShow, then the reader: the light is at a different place of the window."""
    t = ReaderRig(tmp_path, clocked=lambda t_us: t_us > 3_000_000)
    t.scene.remove()
    t.watch_on()
    t.run(1.6)
    places = [p for d in t.core.tee._places.values() for p in d]
    assert places and min(places) > 2 * CLOCK_PLACE_NS
    t.run(2.0)
    assert not any(t.core.tee._places.values())
    assert t.core.tee.flash_ok is True and not tee_problems(t.rig)


def test_no_light_stops_the_strobe(tmp_path: Path) -> None:
    t = ReaderRig(tmp_path, rotation=180)
    t.dark = "ab"
    t.watch_on()
    t.run(4.7)
    assert not t.present() and t.sent()[-1] == "stop"
    assert any(FLASH_NOT_SEEN in f.text for f in tee_problems(t.rig))
