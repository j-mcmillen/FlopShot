"""The simulated set-up of ``flopshot-record --sim`` and of the integration tests.

The simulated controller (NOT THE FIRMWARE) runs in the same process. Its camera trigger
hook triggers two test cameras in trigger mode: the controller time of each camera trigger
is changed to ``perf_counter`` time through the clock of the simulator. The test cameras
give synthetic images with three bright balls at different positions.

With ``tee_scene`` the test cameras show a tee scene (``TeeScene``): one ball that a test can
place, move and remove. The watch frames of the simulator (protocol 3, issues #53 and #54)
trigger the cameras too, with the tag "lit" or "unlit"; a shot frame has the tag "shot".

With ``player`` (a ``flopshot.sim.play.SessionPlayer``, task V2-T7) the simulated controller
plays the records of a synthetic session, and the test cameras give the frames of that
session (``PlayedImages``): the stored image of the record at the camera trigger of each
played shot, and the watch frames that the player made from ``truth.json``.

With ``stream`` (a ``StreamShutters``, issue #512) the test cameras are in stream mode: they
give frames all the time, and the flashes of a shot are in different frames (``StreamScene``).

The command ``calframes`` of the simulated controller (the session calibration, issue #527): in
stream mode the calibration flashes and the watch flashes are in the frames too, and
``calibration_images`` gives the picture that they light. In trigger mode the test cameras give no
frame for it: the session calibration of the app is for the stream mode only.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from flopshot.cameras.interface import CameraMode
from flopshot.cameras.test_layer import (
    STREAM_KEPT_FRAMES,
    ReaderFrames,
    SyntheticImages,
    TeeScene,
    TestCameraLayer,
    make_trigger_hook,
)
from flopshot.core.app import CameraSetup
from flopshot.sim import SimServer
from flopshot.sim.stream import StreamScene, StreamShutters

#: Time from the camera trigger to the frame of the test cameras (first value; the camera
#: probe of issue #26 measures the real one).
TEST_FRAME_DELAY_S = (0.030, 0.034)


@dataclass
class SimSetup:
    server: SimServer
    layers: dict[str, TestCameraLayer]
    #: The tee scenes of the cameras (``tee_scene`` only), for the tests.
    scenes: dict[str, TeeScene] | None = None
    #: The scenes of the cameras in stream mode (``stream`` only), for the tests.
    stream_scenes: dict[str, StreamScene] | None = None
    #: The session player (``player`` only).
    player: Any = None
    mode: CameraMode = "trigger"

    @property
    def cameras(self) -> dict[str, CameraSetup]:
        return {c: CameraSetup(layer, self.mode) for c, layer in self.layers.items()}

    def close(self) -> None:
        self.server.close()


#: From the end of the exposure to the end of the frame on the line (measured: issue #603).
EXPOSURE_TO_LINE_US = 200


def ball_images(y: int) -> SyntheticImages:
    return SyntheticImages(blobs=[(420, y), (560, y), (700, y)], radius=14)


#: The ball of the tee scene in the image of camera A and of camera B (pixels).
TEE_BALL = {"a": (640.0, 520.0), "b": (600.0, 500.0)}


def make_sim_setup(
    seed: int | None = None,
    port: int = 0,
    *,
    tee_scene: bool = False,
    player: Any = None,
    stream: StreamShutters | None = None,
    calibration_images: Mapping[str, np.ndarray] | None = None,
    reader: ReaderFrames | None = None,
    kept_frames: int = STREAM_KEPT_FRAMES,
    **sim_args: Any,
) -> SimSetup:
    """A started simulated controller on a free TCP port and two test cameras.

    ``player``: a ``SessionPlayer``: the controller plays its session (not with
    ``tee_scene``). ``stream``: the cameras are in stream mode (not with the two others).
    ``calibration_images``: with ``stream``, the picture of each camera that the calibration
    flashes light (``StreamScene``). ``reader``: with ``stream``, the frames are those of the
    camera reader (``ReaderFrames``; this function sets its ``lead_ns``). ``kept_frames``: with
    ``stream``, the frames that wait for a late camera thread (``TestCameraLayer``)."""
    if stream is not None:
        if player is not None or tee_scene:
            raise ValueError("give stream, a player or a tee scene, not two of them")
        images = calibration_images or {}
        return _stream_setup(stream, seed, port, images, reader, kept_frames, sim_args)
    scenes: dict[str, TeeScene] | None = None
    if player is not None:
        if tee_scene:
            raise ValueError("give a player or a tee scene, not both")
        from flopshot.sim.play import PlayedImages

        sources: dict[str, Any] = {c: PlayedImages(player, c) for c in ("a", "b")}
        sim_args["player"] = player
    elif tee_scene:
        scenes = {c: TeeScene(ball=TEE_BALL[c]) for c in ("a", "b")}
        sources = dict(scenes)
    else:
        sources = {"a": ball_images(380), "b": ball_images(420)}
    layers = {
        "a": TestCameraLayer(sources["a"], trigger_delay_s=TEST_FRAME_DELAY_S[0]),
        "b": TestCameraLayer(sources["b"], trigger_delay_s=TEST_FRAME_DELAY_S[1]),
    }
    hook = make_trigger_hook(layers["a"], layers["b"])
    server = SimServer(port=port, seed=seed, **sim_args)
    clock = server.controller.clock
    server.controller.on_camera_trigger = lambda c_us: hook(clock.to_perf_ns(c_us), "shot")
    server.controller.on_watch_frame = lambda c_us, lit: hook(
        clock.to_perf_ns(c_us), "lit" if lit else "unlit"
    )
    server.start()
    return SimSetup(server, layers, scenes=scenes, player=player)


def _stream_setup(
    stream: StreamShutters,
    seed: int | None,
    port: int,
    calibration_images: Mapping[str, np.ndarray],
    reader: ReaderFrames | None,
    kept_frames: int,
    sim_args: dict[str, Any],
) -> SimSetup:
    """The set-up with two cameras in stream mode."""
    server = SimServer(port=port, seed=seed, stream=stream, **sim_args)
    clock = server.controller.clock

    def wait_flashes(t_ns: int) -> None:
        server.controller.wait_stepped(clock.from_perf_ns(t_ns))

    scenes = {
        c: StreamScene(stream, y, calibration=calibration_images.get(c), wait_flashes=wait_flashes)
        for c, y in (("a", 380), ("b", 420))
    }
    width_us = int(server.controller.settings["flash_width_us"])

    def due(camera: str) -> Callable[[int], int]:
        return lambda after_ns: clock.to_perf_ns(
            stream.next_arrival_us(camera, clock.from_perf_ns(after_ns))
        )

    def flashes(ball_us: Sequence[int], club_us: Sequence[int]) -> None:
        ball, club = (
            [clock.to_perf_ns(t + width_us // 2) for t in times] for times in (ball_us, club_us)
        )
        for scene in scenes.values():
            scene.add_flashes(ball, club)

    def cal_flashes(starts_us: Sequence[int], flash_width_us: int) -> None:
        for scene in scenes.values():
            scene.add_calibration([clock.to_perf_ns(t + flash_width_us // 2) for t in starts_us])

    def watch_flash(start_us: int, flash_width_us: int) -> None:
        for scene in scenes.values():
            scene.add_watch(clock.to_perf_ns(start_us + flash_width_us // 2))

    # The exposure of the settings: 2^-7 s is 7.81 ms, as the real cameras at 120 fps.
    exposure = -7.0
    if reader is not None:
        # The frame ends on the line soon after the end of the exposure.
        lead_us = stream.delay_us - stream.exposure_us - EXPOSURE_TO_LINE_US
        reader = replace(reader, lead_ns=lead_us * 1000)
        exposure = float(round(math.log2(stream.exposure_us * 1e-6)))
    layers = {
        c: TestCameraLayer(
            scenes[c],
            fps=1e6 / stream.period_us,
            exposure=exposure,
            stream_due=due(c),
            reader=reader,
            kept_frames=kept_frames,
        )
        for c in ("a", "b")
    }
    server.controller.on_shot_flashes = flashes
    server.controller.on_cal_flashes = cal_flashes
    server.controller.on_watch_flash = watch_flash
    server.start()
    return SimSetup(server, layers, mode="stream", stream_scenes=scenes)
