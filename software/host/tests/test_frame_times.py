"""The rules for the times of the reader frames where a small error changes the result (issue #603;
review of pull request #612): which frame has the light of a flash, and which frames give the
period of the camera."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from flopshot.cameras.frame_times import CLOCK_EARLY_NS, light_from
from flopshot.cameras.interface import Frame
from flopshot.cameras.jpeg import JpegImage
from flopshot.core.shots import observe_period
from flopshot.core.stream import CameraMemory
from flopshot.core.tee import TeeManager

MS = 1_000_000
LINE_NS = 200_000  # from the end of the exposure to the time of the frame
PERIOD_NS = 8_290_000


def frame(t_ns: int, sequence: int = 0, *, reader: bool = True, clocked: bool = True) -> Frame:
    return Frame(
        *("a", sequence, t_ns, JpegImage(b"\xff\xd8\xff\xd9"), "jpeg", 1280, 800),
        arrival_ns=t_ns + 12 * MS if reader else None,
        time_source="frame_clock" if clocked else "arrival",
    )


@pytest.mark.parametrize("error_ns", [-1_800_000, -900_000, 0, 900_000])
def test_a_flash_at_the_end_of_the_exposure_is_in_the_frame(error_ns: int) -> None:
    """The errors of the clocks can put the time of the frame before the flash."""
    flash = 1000 * MS
    closes = flash + 50_000
    assert light_from(frame(closes + LINE_NS + error_ns), flash)
    # The frame before it does not have the light.
    assert not light_from(frame(closes + LINE_NS + error_ns - PERIOD_NS), flash)


def test_a_frame_with_only_an_arrival_never_comes_before_its_light() -> None:
    flash = 1000 * MS
    assert light_from(frame(flash - CLOCK_EARLY_NS), flash)
    old = [frame(flash + d, reader=False, clocked=False) for d in (-1, 0)]
    assert [light_from(f, flash) for f in old] == [False, True]


def test_the_light_of_the_next_watch_flash_is_not_in_the_window() -> None:
    """With an early frame clock, the frame of the next watch flash has a time before it."""
    start, step = 1000 * MS, 100 * MS
    inside = [frame(start + 5 * MS, 1), frame(start + 50 * MS, 2)]
    early = frame(start + step - 1 * MS, 3)
    fed: list[Any] = []
    run = SimpleNamespace(
        lit=True, flash_div=2, period_ns=step // 2, window=0, stop_ns=None, last_ns={}
    )
    rings = SimpleNamespace(
        between=lambda c, lo, hi: [f for f in (*inside, early) if c == "a" and lo <= f.t_ns <= hi]
    )
    tee = SimpleNamespace(
        core=SimpleNamespace(frames=rings, config=SimpleNamespace(frame_delivery_margin_s=0.05)),
        _feed=lambda items, run_id: fed.extend(items),
        _run_id=lambda run: 1,
    )
    TeeManager._collect_windows(tee, run, start, start + step + 60 * MS)  # type: ignore[arg-type]
    assert run.window == 1
    assert run.last_ns == {"a": inside[-1].t_ns}
    assert len(fed) == 1 and early not in fed[0].window


def test_a_frame_without_a_sure_time_gives_no_period() -> None:
    """The estimates after a start are nearer together than the period of the camera."""
    sure = [frame(k * PERIOD_NS, k) for k in range(120)]
    estimates = [frame(k * 7 * MS - 1000 * MS, k, clocked=False) for k in range(120)]
    source = SimpleNamespace(settings=lambda c: None, between=lambda c, lo, hi: [*estimates, *sure])
    memory = CameraMemory()
    observe_period(memory, "a", source, 1000 * MS)  # type: ignore[arg-type]
    assert memory.shortest_us == pytest.approx(PERIOD_NS / 1000)
