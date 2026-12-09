"""The watch frames of the tee watcher (task V2-T3, issue #71).

capture-app-design.md section 7.3 and controller-link.md section 8.3: while the ball gate is
closed, the controller triggers the cameras ``watch_hz`` times each second (the app uses 19).
Frame ``i`` has its camera trigger at ``start_us + i x period_us``, ``period_us = 1000000 //
watch_hz``. Frame ``i`` gets one watch flash if ``i mod watch_flash_div`` is 0 (the app uses
2: frames 0, 2, 4 ... are lit), of ``watch_flash_width_us`` (12 us). The time of the flash
follows the rules of a shot: here the model of the simulated controller in "strobe" mode
(``flopshot.sim.records``: the later shutter edge plus 37 us, plus ``flash_delay_us``), as in
``flopshot.synth.session``. An unlit frame has no flash: the cameras see only the light of the
strobe, thus it is dark (only the sensor noise; vision-plan.md section 4.1).

The tee watcher (``flopshot.teewatch``) gets each frame as ``feed(camera, t, image, lit)``.

Scene states (``WatchBall``): the ball on the tee (``"on_tee"``), no ball (``"absent"``), and a
ball that moves into place (``"arriving"``: in a straight line from ``from_fixture_m`` to the
position on the tee, from ``move_start_us`` to ``move_end_us``, then still).

Shot record format section 5.8: a record keeps only the object ``tee`` of the tee watcher; the
watch frames are not written (capture-app-design.md section 7.3, item 7). Thus this module
gives the watch frames through the Python interface only.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np

from flopshot.synth.camera import CAMERAS, Cam, StereoRig
from flopshot.synth.constants import BALL_RADIUS_M
from flopshot.synth.flash import Flash
from flopshot.synth.geometry import SessionGeometry
from flopshot.synth.objects.common import vec
from flopshot.synth.projection import outline_points, project_ball
from flopshot.synth.render import Renderer, RenderSettings
from flopshot.synth.scene import (
    Hit,
    Mat,
    Rect,
    Scene,
    SceneObject,
    Strobe,
    Tee,
    rect_from_points,
    sphere_hit,
)
from flopshot.synth.session import strobe_latency_us
from flopshot.synth.shot import render_frames
from flopshot.synth.truth import camera_image_json

BallState = Literal["on_tee", "absent", "arriving"]
BALL_STATES: tuple[BallState, ...] = ("on_tee", "absent", "arriving")


@dataclass(frozen=True, slots=True)
class WatchSettings:
    """The watch settings of controller-link.md section 8.1 (the values of the app) and
    ``flash_delay_us`` of the controller settings."""

    watch_hz: int = 19
    watch_flash_div: int = 2
    watch_flash_width_us: int = 12
    flash_delay_us: int = 200

    def __post_init__(self) -> None:
        if not 1 <= self.watch_hz <= 20:
            raise ValueError("watch_hz must be 1 to 20 (controller-link.md section 8.1)")
        if not 0 <= self.watch_flash_div <= 20:
            raise ValueError("watch_flash_div must be 0 to 20")
        if not 1 <= self.watch_flash_width_us <= 40:
            raise ValueError("watch_flash_width_us must be 1 to 40")
        if self.watch_flash_div and self.watch_flash_div * self.period_us < 101_000:
            raise ValueError("the lit frames must be 101 ms or more apart (section 8.1)")

    @property
    def period_us(self) -> int:
        return 1_000_000 // self.watch_hz

    def lit(self, index: int) -> bool:
        return self.watch_flash_div > 0 and index % self.watch_flash_div == 0


@dataclass(frozen=True, slots=True)
class WatchBall:
    state: BallState = "on_tee"
    ball_fixture_m: tuple[float, float, float] = (0.0, 0.0, 0.030)
    radius_m: float = BALL_RADIUS_M
    from_fixture_m: tuple[float, float, float] = (-0.20, 0.12, BALL_RADIUS_M)
    move_start_us: float = 0.0
    move_end_us: float = 0.0
    albedo: float = 0.90

    def __post_init__(self) -> None:
        if self.state not in BALL_STATES:
            raise ValueError(f"the ball state must be one of {', '.join(BALL_STATES)}")
        if self.state == "arriving" and not self.move_end_us > self.move_start_us:
            raise ValueError("a ball that arrives needs move_end_us after move_start_us")

    def position_fixture_m(self, t_us: np.ndarray) -> np.ndarray:
        t = np.atleast_1d(np.asarray(t_us, dtype=np.float64))
        end = np.asarray(self.ball_fixture_m, dtype=np.float64)
        if self.state != "arriving":
            return np.broadcast_to(end, (t.size, 3)).copy()
        start = np.asarray(self.from_fixture_m, dtype=np.float64)
        f = np.clip((t - self.move_start_us) / (self.move_end_us - self.move_start_us), 0.0, 1.0)
        return start + f[:, None] * (end - start)

    def moving(self, t_us: float) -> bool:
        return self.state == "arriving" and self.move_start_us < t_us < self.move_end_us


@dataclass(frozen=True, slots=True, eq=False)
class WatchBallObject:
    """The ball of the watch frames as a ``SceneObject``."""

    geometry: SessionGeometry
    ball: WatchBall
    name: str = "watch_ball"

    @property
    def static(self) -> bool:
        return self.ball.state != "arriving"

    def moves(self, t0_us: float, t1_us: float) -> bool:
        b = self.ball
        return b.state == "arriving" and t0_us < b.move_end_us and t1_us > b.move_start_us

    def _centres_unit(self, t_us: np.ndarray) -> np.ndarray:
        return self.geometry.fixture_to_unit(self.ball.position_fixture_m(t_us))

    def bounds(self, rig: StereoRig, cam: Cam, t0_us: float, t1_us: float) -> Rect | None:
        if self.static:
            times = np.array([t0_us])
        else:
            times = np.array([t0_us, 0.5 * (t0_us + t1_us), t1_us])
        centres = rig.to_cam(cam, self._centres_unit(times))
        r = self.ball.radius_m
        if np.any(centres[:, 2] <= r * 1.5):
            return None
        pts = np.concatenate([outline_points(rig.model(cam), c, r, 32) for c in centres])
        return rect_from_points(rig, cam, pts, pad_px=3)

    def intersect(self, origin: np.ndarray, dirs: np.ndarray, t_us: np.ndarray) -> Hit:
        uniq, inv = np.unique(np.asarray(t_us, dtype=np.float64), return_inverse=True)
        centres = self._centres_unit(uniq)
        dist, normal = sphere_hit(
            origin, dirs, centres[:1] if uniq.size == 1 else centres[inv], self.ball.radius_m
        )
        return Hit(dist, normal, np.full(dirs.shape[0], self.ball.albedo))


@dataclass(frozen=True, slots=True, eq=False)
class WatchFrame:
    """One watch frame of the two cameras. ``lit``: the frame has a watch flash. ``truth``:
    JSON-ready."""

    index: int
    trigger_us: int
    lit: bool
    flashes: tuple[Flash, ...]
    images: dict[Cam, np.ndarray]
    electrons: dict[Cam, np.ndarray]
    truth: dict[str, Any]


def _tee(geometry: SessionGeometry, ball: WatchBall) -> Tee | None:
    """The tee of ``flopshot.synth.shot.build_scene`` under the position on the tee."""
    bx, by, bz = ball.ball_fixture_m
    tee_radius = 0.0025
    if bz - ball.radius_m <= 0.0:
        return None
    top = bz - math.sqrt(ball.radius_m**2 - tee_radius**2)
    return Tee(geometry, bx, by, top, radius_m=tee_radius)


def watch_scene(
    geometry: SessionGeometry,
    ball: WatchBall,
    *,
    tee: bool = True,
    mat: bool = True,
    extra: Sequence[SceneObject] = (),
    strobe: Strobe | None = None,
) -> Scene:
    objects: list[SceneObject] = []
    if ball.state != "absent":
        objects.append(WatchBallObject(geometry, ball))
    t = _tee(geometry, ball) if tee else None
    if t is not None:
        objects.append(t)
    if mat:
        objects.append(Mat(geometry))
    objects.extend(extra)
    return Scene(tuple(objects), strobe or Strobe())


def _frame_seed(seed: int, index: int) -> int:
    return int(np.random.default_rng([int(seed) & 0xFFFFFFFF, 7, index]).integers(0, 2**31))


def watch_frames(
    geometry: SessionGeometry,
    rig: StereoRig,
    *,
    start_us: int,
    count: int,
    ball: WatchBall | None = None,
    watch: WatchSettings | None = None,
    seed: int | None,
    tee: bool = True,
    mat: bool = True,
    extra: Sequence[SceneObject] = (),
    strobe: Strobe | None = None,
    settings: RenderSettings | None = None,
    renderer: Renderer | None = None,
) -> tuple[WatchFrame, ...]:
    """The watch frames ``0 .. count - 1`` of one watch run that starts at ``start_us`` (the
    ``start_us`` of the ``watch`` start record) for one scene state. ``extra``: more objects
    (legs and shoes, a background)."""
    if count < 1:
        raise ValueError("give 1 watch frame or more")
    w = watch or WatchSettings()
    b = ball or WatchBall()
    scene = watch_scene(geometry, b, tee=tee, mat=mat, extra=extra, strobe=strobe)
    r = renderer or Renderer(rig, settings or RenderSettings())
    latency = strobe_latency_us(w.flash_delay_us)
    frames = []
    for i in range(count):
        trigger = int(start_us) + i * w.period_us
        lit = w.lit(i)
        flashes: tuple[Flash, ...] = ()
        if lit:
            start = trigger + latency
            width = w.watch_flash_width_us
            flashes = (Flash(i, 0, start, start + width / 2.0, width),)
        fr = render_frames(
            scene,
            rig,
            flashes,
            seed=None if seed is None else _frame_seed(seed, i),
            renderer=r,
        )
        t_img = flashes[0].t_us if flashes else float(trigger + latency)
        frames.append(
            WatchFrame(
                i,
                trigger,
                lit,
                flashes,
                fr.images,
                fr.electrons,
                _truth(geometry, rig, b, i, trigger, lit, flashes, t_img),
            )
        )
    return tuple(frames)


def _truth(
    geometry: SessionGeometry,
    rig: StereoRig,
    ball: WatchBall,
    index: int,
    trigger: int,
    lit: bool,
    flashes: tuple[Flash, ...],
    t_img: float,
) -> dict[str, Any]:
    ball_truth: dict[str, Any] = {"state": ball.state, "present": ball.state != "absent"}
    if ball.state != "absent":
        p_f = ball.position_fixture_m(np.array([t_img]))[0]
        p_u = geometry.fixture_to_unit(p_f)
        at_tee = bool(np.allclose(p_f, ball.ball_fixture_m, atol=1e-9))
        ball_truth.update(
            {
                "t_us": float(t_img),
                "position_fixture_m": vec(p_f),
                "position_unit_m": vec(p_u),
                "on_tee": at_tee,
                "moving": ball.moving(t_img),
                "cameras": {
                    c: camera_image_json(project_ball(rig, c, p_u, ball.radius_m)) for c in CAMERAS
                },
            }
        )
    return {
        "index": index,
        "trigger_us": int(trigger),
        "lit": bool(lit),
        "flash_us": [int(f.start_us) for f in flashes],
        "ball": ball_truth,
    }
