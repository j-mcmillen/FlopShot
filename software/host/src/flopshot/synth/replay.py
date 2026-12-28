"""The frames that a played session needs and that a session does not keep (task V2-T7).

The session player (``flopshot.sim.play``) plays the records of a synthetic session to the
app. A session keeps the shot frames, but not the watch frames of the tee watcher and not the
frames of the session calibration (shot record format section 13.1). This module makes them
again from ``truth.json`` of a record:

- the rig (``rig``), the position of the unit (``geometry``), the strobe and the render
  settings (``scene``), the seed of the noise (``scene.noise_seed``), the tee and the mat;
- the ball on the tee: ``ball_at_rest.position_fixture_m`` and ``model.ball_radius_m``.

Watch frames (capture-app-design.md section 7.3, ``flopshot.synth.objects.watch``): for each
record, one lit and one unlit frame with the ball on the tee, and one lit and one unlit frame
without the ball (after the shot). The player gives these images again for each watch frame:
the scene does not move, and the tee watcher sees a still ball.

Not made again: the extra objects of the record (club, legs and shoes, background) and a
marked ball. ``truth.json`` keeps only their truth, not their options. The watch ball is a
plain ball.

Calibration frames (``flopshot.synth.objects.fixture``): the fixture of the example fixture
definition (calibration-fixture-spec.md section 13.3; ``truth.json`` does not keep a fixture
definition) at the geometry of the record.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from flopshot.synth.camera import CAMERAS, Cam, StereoRig
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.objects.fixture import (
    CalibrationFrame,
    make_fixture,
    render_calibration_frames,
)
from flopshot.synth.objects.watch import BallState, WatchBall, WatchSettings, watch_frames
from flopshot.synth.render import Renderer, RenderSettings
from flopshot.synth.scene import Strobe
from flopshot.synth.truth import geometry_from_json, rig_from_json

#: Lit (True) or unlit (False) to the images of the two cameras.
WatchPair = dict[bool, dict[Cam, np.ndarray]]


@dataclass(frozen=True, slots=True, eq=False)
class ReplayScene:
    """The scene of one record, from its ``truth.json``."""

    rig: StereoRig
    geometry: SessionGeometry
    strobe: Strobe
    settings: RenderSettings
    seed: int | None
    tee: bool
    mat: bool
    ball_fixture_m: tuple[float, float, float]
    ball_radius_m: float
    #: A key that is equal for two records with the same rig and render settings.
    renderer_key: str

    def watch_ball(self, state: BallState) -> WatchBall:
        return WatchBall(state, ball_fixture_m=self.ball_fixture_m, radius_m=self.ball_radius_m)


def replay_scene(truth: Mapping[str, Any]) -> ReplayScene:
    """The scene of a record from its ``truth.json`` object. ``ValueError`` for a truth that
    does not have the values."""
    try:
        rig = rig_from_json(truth["rig"])
        geometry = geometry_from_json(truth["geometry"])
        scene = truth["scene"]
        s = scene["strobe"]
        strobe = Strobe(
            np.asarray(s["position_unit_m"], dtype=np.float64),
            float(s["e_per_us_at_ref"]),
            float(s["ref_distance_m"]),
        )
        r = scene["render"]
        settings = RenderSettings(int(r["supersample"]), int(r["blur_samples"]), r["shading"])
        seed = scene["noise_seed"]
        ball = truth["ball_at_rest"]["position_fixture_m"]
        radius = float(truth["model"]["ball_radius_m"])
        key = json.dumps([truth["rig"], r], sort_keys=True)
        return ReplayScene(
            rig,
            geometry,
            strobe,
            settings,
            None if seed is None else int(seed),
            bool(scene["tee"]),
            bool(scene["mat"]),
            (float(ball[0]), float(ball[1]), float(ball[2])),
            radius,
            key,
        )
    except (KeyError, TypeError, IndexError, ValueError) as exc:
        raise ValueError(f"truth.json has no complete scene: {type(exc).__name__}: {exc}") from exc


@dataclass(slots=True)
class Renderers:
    """One renderer for each rig and render settings (a renderer keeps the rays)."""

    _items: dict[str, Renderer] = field(default_factory=dict)

    def get(self, scene: ReplayScene) -> Renderer:
        r = self._items.get(scene.renderer_key)
        if r is None:
            r = Renderer(scene.rig, scene.settings)
            self._items[scene.renderer_key] = r
        return r


def watch_images(
    scene: ReplayScene,
    state: BallState,
    *,
    renderers: Renderers | None = None,
    watch: WatchSettings | None = None,
) -> WatchPair:
    """One lit and one unlit watch frame of the scene with the ball ``state`` ("on_tee" or
    "absent"). ``watch``: the watch settings, by default those of the app in trigger mode (19 frames
    each second, every second frame lit, 12 us): frame 0 is lit, frame 1 is unlit
    (``watch_frames``)."""
    r = (renderers or Renderers()).get(scene)
    frames = watch_frames(
        scene.geometry,
        r.rig,  # the same values as scene.rig (renderer_key)
        start_us=0,
        count=2,
        ball=scene.watch_ball(state),
        watch=watch or WatchSettings(),
        seed=scene.seed,
        tee=scene.tee,
        mat=scene.mat,
        strobe=scene.strobe,
        renderer=r,
    )
    return {f.lit: {c: f.images[c] for c in CAMERAS} for f in frames}


def calibration_frames(
    scene: ReplayScene, *, frames: int = 1, renderers: Renderers | None = None
) -> tuple[CalibrationFrame, ...]:
    """The frames of the session calibration at the geometry of the scene: the fixture of the
    example definition, one calibration flash of 16 us in each frame
    (``render_calibration_frames``)."""
    fixture = make_fixture(scene.geometry)
    r = (renderers or Renderers()).get(scene)
    return render_calibration_frames(
        fixture,
        r.rig,  # the same values as scene.rig (renderer_key)
        first_us=0,
        frames=frames,
        seed=scene.seed,
        mat=scene.mat,
        strobe=scene.strobe,
        renderer=r,
    )


__all__ = [
    "ReplayScene",
    "Renderers",
    "WatchPair",
    "calibration_frames",
    "replay_scene",
    "watch_images",
]
