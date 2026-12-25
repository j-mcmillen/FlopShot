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

The command ``calframes`` of the simulated controller (protocol 6, issue #132) triggers the
test cameras too, one time for each calibration frame that the controller triggers
(``calibration_tag``). The image of a calibration frame:

- A ``player`` with calibration frames (``calibration_frames`` more than 0): the calibration
  frame of the player with the index of the frame in the command, modulo the number of frames
  of the player. A command has the indexes 0 to 7. Thus with fewer frames in the player they
  come again, and with more than 8 frames the last ones do not come.
- A ``player`` without calibration frames: a dark image.
- ``tee_scene``: the scene with light (the light of stream mode): the ball at its place, or no
  ball.
- The default images: the three bright balls, as for each other trigger.

The image does not depend on the flashes of the frame: the hook comes at the camera trigger,
before the controller knows if the flashes occur (``flash_error`` of the ``calframe`` record).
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
    #: The session player (``player`` only).
    player: Any = None

    @property
    def cameras(self) -> dict[str, CameraSetup]:
        return {c: CameraSetup(layer, "trigger") for c, layer in self.layers.items()}

    def close(self) -> None:
        self.server.close()


def ball_images(y: int) -> SyntheticImages:
    return SyntheticImages(blobs=[(420, y), (560, y), (700, y)], radius=14)


#: The ball of the tee scene in the image of camera A and of camera B (pixels).
TEE_BALL = {"a": (640.0, 520.0), "b": (600.0, 500.0)}


#: The tag of a camera trigger for a calibration frame when no player has an image for it.
CALIBRATION_TAG = "calibration"


def calibration_tag(player: Any, index: int) -> Any:
    """The tag of the camera trigger of calibration frame ``index`` of a command ``calframes``.
    The module text tells which image each source gives for it."""
    from flopshot.sim.play import CalibrationTag

    if player is not None and player.calibration:
        return CalibrationTag(index % len(player.calibration))
    return CALIBRATION_TAG


def make_sim_setup(
    seed: int | None = None,
    port: int = 0,
    *,
    tee_scene: bool = False,
    player: Any = None,
    **sim_args: Any,
) -> SimSetup:
    """A started simulated controller on a free TCP port and two test cameras.

    ``player``: a ``SessionPlayer``: the controller plays its session (not with
    ``tee_scene``)."""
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
    server.controller.on_cal_frame = lambda c_us, index, _cal: hook(
        clock.to_perf_ns(c_us), calibration_tag(player, index)
    )
    server.start()
    return SimSetup(server, layers, scenes, player)
