"""The calibration frames of the simulated set-up (``runner/simulate.py``, issue #79): the
command ``calframes`` of the simulated controller triggers the two test cameras.

``tests/test_sim_play.py`` has the test with the calibration frames of a session player. The
simulated controller is not the firmware.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from flopshot.cameras.interface import RawFrame
from flopshot.link.client import LineReceived, LinkClient
from flopshot.runner import simulate
from flopshot.runner.simulate import TEE_BALL, TEST_FRAME_DELAY_S, SimSetup, calibration_tag
from flopshot.sim.play import CalibrationTag, PlayedImages

DELAY_S = dict(zip(("a", "b"), TEST_FRAME_DELAY_S, strict=True))
#: The positions of the three balls of the default images (``ball_images``).
THREE_BALLS = {"a": 380, "b": 420}

MakeSetup = Callable[..., SimSetup]


@pytest.fixture
def make_setup() -> Iterator[MakeSetup]:
    """A simulated set-up with open test cameras in trigger mode."""
    setups: list[SimSetup] = []

    def make(**kwargs: Any) -> SimSetup:
        s = simulate.make_sim_setup(seed=3, **kwargs)
        setups.append(s)
        for layer in s.layers.values():
            layer.open()
            layer.set_mode("trigger")
        return s

    yield make
    for s in setups:
        s.close()
        for layer in s.layers.values():
            layer.close()


def records(client: LinkClient, seconds: float = 10.0) -> list[dict[str, Any]]:
    """The ``cal`` and ``calframe`` records up to the ``cal`` end record."""
    got: list[dict[str, Any]] = []
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        event = client.items.get(timeout=seconds)
        raw = getattr(event.item, "raw", None) if isinstance(event, LineReceived) else None
        if raw is not None and raw.get("t") in ("cal", "calframe"):
            got.append(raw)
            if raw["t"] == "cal" and raw["ev"] == "end":
                return got
    raise AssertionError(f"no cal end record: {got}")


def three_frames(s: SimSetup, client: LinkClient) -> dict[str, list[RawFrame]]:
    """``calframes 3`` on the armed simulated controller: 3 frames from each camera at the
    times of the ``calframe`` records, and no more."""
    assert client.request("set ball_gate 1").ok
    s.server.controller.test_ready()
    reply = client.request("calframes 3")
    assert reply.ok, reply.text
    recs = records(client)
    assert recs[-1]["complete"] is True and recs[-1]["frames"] == 3
    times = [r["camera_us"] for r in recs if r["t"] == "calframe"]
    assert len(times) == 3
    to_perf = s.server.controller.clock.to_perf_ns
    frames: dict[str, list[RawFrame]] = {}
    for c, layer in s.layers.items():
        got = [layer.read(1.0) for _ in times]
        assert all(f is not None for f in got)
        frames[c] = [f for f in got if f is not None]
        # The frame time is the camera trigger plus the delay of the test camera, exactly.
        assert [f.t_ns for f in frames[c]] == [
            to_perf(us) + round(DELAY_S[c] * 1e9) for us in times
        ]
        assert layer.read(0.4) is None
        assert layer.triggers == 3
    return frames


def test_a_tee_scene_gives_lit_calibration_frames(make_setup: MakeSetup, make_client: Any) -> None:
    s = make_setup(tee_scene=True)
    assert s.scenes is not None
    frames = three_frames(s, make_client(s.server))
    for c, scene in s.scenes.items():
        x, y = (round(v) for v in TEE_BALL[c])
        for frame in frames[c]:
            image = np.asarray(frame.payload)
            assert image[y, x] >= 190 and np.median(image) >= 25  # the ball, and light
        assert scene.tags["calibration"] == 3


def test_the_default_images_give_calibration_frames(
    make_setup: MakeSetup, make_client: Any
) -> None:
    s = make_setup()
    frames = three_frames(s, make_client(s.server))
    for c, y in THREE_BALLS.items():
        for frame in frames[c]:
            assert all(np.asarray(frame.payload)[y, x] == 240 for x in (420, 560, 700))


@pytest.mark.parametrize(
    ("kwargs", "arm", "text"),
    [
        ({}, False, "The sequencer is IDLE"),
        ({"proto": 5}, True, "The command 'calframes' is not known"),
    ],
    ids=["idle", "protocol-5"],
)
def test_a_refused_command_gives_no_frame(
    make_setup: MakeSetup, make_client: Any, kwargs: dict[str, Any], arm: bool, text: str
) -> None:
    s = make_setup(tee_scene=True, **kwargs)
    client = make_client(s.server)
    assert client.request("set ball_gate 1").ok
    if arm:
        s.server.controller.test_ready()
    reply = client.request("calframes 3")
    assert not reply.ok and text in reply.text
    for layer in s.layers.values():
        assert layer.read(0.4) is None
        assert layer.triggers == 0
    assert s.scenes is not None
    assert all("calibration" not in scene.tags for scene in s.scenes.values())


def test_the_tag_of_each_image_source() -> None:
    two = SimpleNamespace(calibration=({}, {}))
    assert [calibration_tag(two, k) for k in range(4)] == [CalibrationTag(k % 2) for k in range(4)]
    ten = SimpleNamespace(calibration=({},) * 10)
    assert [calibration_tag(ten, k).index for k in range(8)] == list(range(8))
    assert calibration_tag(None, 7) == "calibration"
    # A player without calibration frames: a dark image, never a stored or a watch frame.
    record = SimpleNamespace(images={"a": (Path(), "png-gray8", 32, 20)})
    player: Any = SimpleNamespace(calibration=(), source=SimpleNamespace(records=[record]))
    assert calibration_tag(player, 0) == "calibration"
    image, _encoding, width, height = PlayedImages(player, "a").image_for(0, 0, "calibration")
    assert (width, height) == (32, 20) and not image.any()
