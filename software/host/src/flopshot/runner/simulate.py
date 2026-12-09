"""The simulated set-up of ``flopshot-record --sim`` and of the integration tests.

The simulated controller (NOT THE FIRMWARE) runs in the same process. Its camera trigger
hook triggers two test cameras in trigger mode: the controller time of each camera trigger
is changed to ``perf_counter`` time through the clock of the simulator. The test cameras
give synthetic images with three bright balls at different positions.

With ``tee_scene`` the test cameras show a tee scene (``TeeScene``): one ball that a test can
place, move and remove. The watch frames of the simulator (protocol 3, issues #53 and #54)
trigger the cameras too, with the tag "lit" or "unlit"; a shot frame has the tag "shot".
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from flopshot.cameras.test_layer import (
    SyntheticImages,
    TeeScene,
    TestCameraLayer,
    make_trigger_hook,
)
from flopshot.core.app import CameraSetup
from flopshot.sim import SimServer

#: Time from the camera trigger to the frame of the test cameras (first value; the camera
#: probe of issue #26 measures the real one).
TEST_FRAME_DELAY_S = (0.030, 0.034)


@dataclass
class SimSetup:
    server: SimServer
    layers: dict[str, TestCameraLayer]
    #: The tee scenes of the cameras (``tee_scene`` only), for the tests.
    scenes: dict[str, TeeScene] | None = None

    @property
    def cameras(self) -> dict[str, CameraSetup]:
        return {c: CameraSetup(layer, "trigger") for c, layer in self.layers.items()}

    def close(self) -> None:
        self.server.close()


def ball_images(y: int) -> SyntheticImages:
    return SyntheticImages(blobs=[(420, y), (560, y), (700, y)], radius=14)


#: The ball of the tee scene in the image of camera A and of camera B (pixels).
TEE_BALL = {"a": (640.0, 520.0), "b": (600.0, 500.0)}


def make_sim_setup(
    seed: int | None = None, port: int = 0, *, tee_scene: bool = False, **sim_args: Any
) -> SimSetup:
    """A started simulated controller on a free TCP port and two test cameras."""
    scenes: dict[str, TeeScene] | None = None
    if tee_scene:
        scenes = {c: TeeScene(ball=TEE_BALL[c]) for c in ("a", "b")}
        sources: dict[str, Any] = dict(scenes)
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
    return SimSetup(server, layers, scenes)
