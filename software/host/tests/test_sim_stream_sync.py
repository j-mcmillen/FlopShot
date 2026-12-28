"""The simulated controller with the cameras in stream mode (issue #527): as in the trials with the
real cameras, ``camera_sync strobe`` gives no flash (watch frames and shots), ``delay`` gives them,
and the watch flashes light the stream frames. The clock is that of the tests: no thread."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
from test_sim_calframes import Rig

from flopshot.core.checks import check_flashes_in_exposure
from flopshot.sim.records import SHUTTER_TIMEOUT_TEXT
from flopshot.sim.stream import StreamScene, StreamShutters

STREAM = StreamShutters()
WATCH = ("watch_flash_div 2", "watch_flash_width_us 40", "watch_hz 19")


def run_watch(sync: str, **kw: Any) -> tuple[dict[str, Any], list[tuple[int, int]], Rig]:
    flashes: list[tuple[int, int]] = []
    rig = Rig(*WATCH, f"camera_sync {sync}", arm=None, **kw)
    rig.ctl.on_watch_flash = lambda us, width: flashes.append((us, width))
    assert rig.ask("ready 60")["ok"]
    rig.run(3_100_000)
    ticks = [r for r in rig.out.records() if r["t"] == "watch" and r["ev"] == "tick"]
    return ticks[-1], flashes, rig


def test_watch_flashes_in_stream_mode_need_delay() -> None:
    tick, flashes, _ = run_watch("strobe", stream=STREAM)
    assert tick["flashes"] == 0 and flashes == [] and tick["no_shutter"] > 20
    tick, flashes, rig = run_watch("delay", stream=STREAM)
    assert tick["no_shutter"] == 0 and tick["flashes"] > 20
    start = next(r for r in rig.out.records() if r["t"] == "watch" and r["ev"] == "start")
    delay = rig.ctl.settings["camera_delay_us"]
    times = [start["start_us"] + 2 * k * start["period_us"] + delay for k in range(len(flashes))]
    assert flashes == [(t, 40) for t in times]


def test_watch_flashes_of_trigger_mode_do_not_change() -> None:
    tick, flashes, _ = run_watch("strobe")
    assert tick["no_shutter"] == 0 and tick["flashes"] > 20 and flashes
    tick, flashes, _ = run_watch("strobe", cameras=False)
    assert tick["flashes"] == 0 and flashes == []


@pytest.mark.parametrize("sync", ["strobe", "delay"])
def test_a_shot_in_stream_mode(sync: str) -> None:
    given: list[int] = []
    rig = Rig(f"camera_sync {sync}", gate=False, stream=STREAM)
    rig.ctl.on_shot_flashes = lambda ball, club: given.extend([*ball, *club])
    assert rig.ask("trig")["ok"]
    rig.run(400_000)
    (shot,) = [r for r in rig.out.records() if r["t"] == "shot"]
    result = check_flashes_in_exposure(shot)
    if sync == "strobe":
        assert shot["flash_us"] == [] and given == []
        assert shot["flash_error"] == SHUTTER_TIMEOUT_TEXT
        assert shot["flags"]["shutter_timeout"] and shot["shutter_a"]["edges"] == 0
        assert not result["pass"]
        return
    assert shot["flash_us"] == given and shot["flash_us"][0] == shot["camera_us"] + 2000
    assert shot["flags"]["flashes_in_exposure"] is None and shot["shutter_a"]["edges"] > 8
    assert result["pass"] and "Not examined" in result["text"]


def test_the_scene_shows_a_watch_flash_in_one_frame() -> None:
    fixture = np.full((80, 128), 200, dtype=np.uint8)
    scene = StreamScene(STREAM, 40, width=128, height=80, calibration=fixture)
    flash = STREAM.open_us("a", 10) + 500
    scene.add_watch(flash * 1000)
    arrivals = [(STREAM.open_us("a", k) + STREAM.delay_us) * 1000 for k in range(8, 13)]

    def levels() -> list[int]:
        return [int(scene.image(0, t)[0].mean()) for t in arrivals]  # type: ignore[union-attr]

    assert levels() == [2, 2, 40, 2, 2]  # the light of one calibration flash
    scene.watch = np.full((80, 128), 90, dtype=np.uint8)
    assert levels() == [2, 2, 90, 2, 2]
