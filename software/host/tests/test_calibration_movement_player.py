"""The movement check with a player beside the mat (second review of pull request #202, R2-N1).

Distance 0.5 m, the reference without the player, the shot frame with the legs 0.65 m from the
target line at -0.4 m, 0 and +0.4 m along it. Before the correction, along -0.4 m (turned
images, camera B) and +0.4 m (upright images, camera A) gave a false "moved": a dark leg below
the foreground threshold covered the only vertical structure, and the patches along the leg
edge gave one wrong shift. The scenes and seeds are those of the probe of the reviewer
(render with 4 x 4 samples and 4 blur samples). About 1 minute: not in the light tier.
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from flopshot.analysis.calibration import CameraCalibration, SessionCalibration
from flopshot.calibration.movement import check_movement
from flopshot.synth.calibration import synthetic_camera_calibration, synthetic_session_calibration
from flopshot.synth.flash import FlashPattern
from flopshot.synth.flight import ShotSpec
from flopshot.synth.objects import (
    BackgroundOptions,
    make_background,
    make_fixture,
    render_calibration_frames,
)
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition
from flopshot.synth.objects.player import PlayerOptions, make_player
from flopshot.synth.render import Renderer, RenderSettings
from flopshot.synth.sets.build import moved_geometry
from flopshot.synth.shot import build_scene, render_frames
from flopshot.synth.study.arrangement import Arrangement, place

_RZ = np.diag([-1.0, -1.0, 1.0])
SHOT = ShotSpec(ball_speed_mps=45.0, vla_deg=15.0, hla_deg=0.0, launch_us=1_000_000.0)
ALONG_M = (-0.4, 0.0, 0.4)


def _turned(images: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    return {c: np.ascontiguousarray(v[::-1, ::-1]) for c, v in images.items()}


def _turned_calibrations(
    cc: CameraCalibration, sc: SessionCalibration
) -> tuple[CameraCalibration, SessionCalibration]:
    cams = {}
    for c, m in cc.cameras.items():
        k1, k2, p1, p2, k3 = m.dist
        cams[c] = replace(
            m,
            cx_px=m.width_px - 1 - m.cx_px,
            cy_px=m.height_px - 1 - m.cy_px,
            dist=(k1, k2, -p1, -p2, k3),
        )
    cc2 = CameraCalibration(
        cc.calibration_id, cams, _RZ @ cc.R_unit_cam_b @ _RZ, _RZ @ cc.t_unit_cam_b
    )
    sc2 = replace(
        sc,
        R_unit_fixture=_RZ @ sc.R_unit_fixture,
        t_unit_fixture=_RZ @ sc.t_unit_fixture,
        t_unit_cam_b=_RZ @ sc.t_unit_cam_b,
    )
    return cc2, sc2


@pytest.fixture(scope="module")
def world() -> dict[str, object]:
    p = place(Arrangement(0.25, "toed"), 0.5)
    rig, g0 = p.rig, p.geometry
    renderer = Renderer(rig, RenderSettings(supersample=4, blur_samples=4))
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    bg = make_background(g0, BackgroundOptions())
    ref = render_calibration_frames(
        make_fixture(g0, fdef),
        rig,
        first_us=1_000_000,
        frames=1,
        count=1,
        width_us=16,
        seed=10,
        extra=(bg,),
        renderer=renderer,
    )[0].images
    pat = FlashPattern(first_us=1_000_000, count=1, width_us=16).flashes()
    shots = {}
    for along in ALONG_M:
        pl = make_player(SHOT, g0, PlayerOptions(distance_m=0.65, along_m=along))
        scene = build_scene(SHOT, g0, extra=(bg, pl))
        shots[along] = render_frames(scene, rig, pat, seed=500, renderer=renderer).images
    g_turn = moved_geometry(g0, "turn", 0.3)
    scene = build_scene(SHOT, g_turn, extra=(make_background(g_turn, BackgroundOptions()),))
    turned_unit = render_frames(scene, rig, pat, seed=400, renderer=renderer).images
    return {
        "ref": ref,
        "shots": shots,
        "moved": turned_unit,
        "cc": synthetic_camera_calibration(rig),
        "sc": synthetic_session_calibration(g0, rig),
    }


def _check(world: dict, cur: dict[str, np.ndarray], orientation: str):
    ref = world["ref"]
    cc, sc = world["cc"], world["sc"]
    rot = {"a": 0, "b": 0}
    if orientation == "turned":
        ref, cur = _turned(ref), _turned(cur)
        cc, sc = _turned_calibrations(cc, sc)
        rot = {"a": 180, "b": 180}
    return check_movement(
        ref,
        cur,
        reference_rotations=rot,
        current_rotations=rot,
        camera_calibration=cc,
        session_calibration=sc,
    )


@pytest.mark.parametrize("orientation", ["upright", "turned"])
def test_a_player_beside_the_mat_is_never_moved(world: dict, orientation: str) -> None:
    for along in ALONG_M:
        res = _check(world, world["shots"][along], orientation)
        assert res.status.movement != "moved", (along, res)
        assert res.status.movement in ("not_moved", "not_known")


@pytest.mark.parametrize("orientation", ["upright", "turned"])
def test_a_turn_of_the_unit_is_still_found_in_the_same_scene(world: dict, orientation: str) -> None:
    res = _check(world, world["moved"], orientation)
    assert res.status.movement == "moved", res
