"""A synthetic shot with one frame for each camera, changed to a stream window (issue #512).
Only the tests read ``truth.json``. ``split_record`` makes the lit frames in one of two ways:

- With ``pictures`` (``FlashPictures``, issue #515): each frame is rendered with only its own
  flashes, as a camera sees it.
- Without: the one picture of the shot is divided, and the ball images of the other flashes are
  painted over. The ball at rest then has the light of all its flashes in each frame, which is
  not physically correct. Only for tests that do not examine the light of the ball at rest.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from flopshot.storage.model import (
    CameraRecord,
    FrameFlash,
    FrameRecord,
    OutsideFlash,
    ShotRecord,
    StreamInfo,
)
from flopshot.synth.camera import StereoRig
from flopshot.synth.projection import outline_points
from flopshot.synth.render import Renderer, RenderSettings, camera_rng, expose
from flopshot.synth.scene import Hit, rect_from_points, sphere_hit
from flopshot.synth.session import SessionSpec
from flopshot.synth.shot import build_scene

#: The exposure of the stream frames (us): the flashes of one frame must fit in it.
EXPOSURE_US = 7831.0
#: The painted disc is this much larger than the ball image.
DISC = 1.12


@dataclass(frozen=True, slots=True, eq=False)
class StillBall:
    """A round object that does not move. ``from_us``: it is there only after that time (a thing
    at the place of the ball after the launch); None: always."""

    centre_unit_m: np.ndarray
    radius_m: float
    albedo: float = 0.6
    from_us: float | None = None
    name: str = "still"

    @property
    def static(self) -> bool:
        return self.from_us is None

    def moves(self, t0_us: float, t1_us: float) -> bool:
        return False

    def bounds(self, rig: StereoRig, cam: Any, t0_us: float, t1_us: float) -> Any:
        if self.from_us is not None and t0_us < self.from_us:
            return None
        centre = rig.to_cam(cam, self.centre_unit_m[None, :])[0]
        return rect_from_points(rig, cam, outline_points(rig.model(cam), centre, self.radius_m, 32))

    def intersect(self, origin: np.ndarray, dirs: np.ndarray, t_us: np.ndarray) -> Hit:
        dist, normal = sphere_hit(origin, dirs, self.centre_unit_m[None, :], self.radius_m)
        return Hit(dist, normal, np.full(dirs.shape[0], self.albedo))


class FlashPictures:
    """The light of each flash of one shot apart. The light of a frame is the sum of the light of
    its flashes; the noise and the limits of the sensor come after the sum."""

    def __init__(self, spec: SessionSpec, index: int, extra: Sequence[Any] = ()) -> None:
        self.spec, self.index = spec, index
        item = spec.items[index]
        self.scene = build_scene(
            item.shot,
            item.geometry or spec.geometry,
            strobe=item.strobe,
            tee=item.tee,
            mat=item.mat,
            extra=(*item.extra, *extra),
            ball=item.ball_object,
        )
        self.rig = spec.rig
        self.flashes = item.pattern.flashes()
        self.renderer = Renderer(spec.rig, spec.settings or RenderSettings())
        self.light = {
            cam: [self.electrons(cam, (n,)) for n in range(len(self.flashes))] for cam in ("a", "b")
        }
        self._images: dict[tuple[str, tuple[int, ...]], np.ndarray] = {}

    def electrons(self, cam: Any, group: Sequence[int]) -> np.ndarray:
        """One render with the flashes of ``group`` together."""
        flashes = tuple(self.flashes[n] for n in group)
        return self.renderer.render_electrons(self.scene, cam, flashes)

    def with_object(self, radii: float) -> FlashPictures:
        """The same shot with a ``StillBall``: ``radii`` ball radii from the ball at rest along the
        path (negative: behind it). At 0 it is there only after the impact."""
        item = self.spec.items[self.index]
        shot = item.shot
        flight = shot.flight(item.geometry or self.spec.geometry)
        start = flight.p0_unit_m
        path = flight.position_unit(np.array([shot.impact_us + 1000.0]))[0] - start
        centre = start + radii * shot.ball_radius_m * path / np.linalg.norm(path)
        still = StillBall(
            centre, 0.95 * shot.ball_radius_m, from_us=shot.impact_us if radii == 0.0 else None
        )
        return FlashPictures(self.spec, self.index, (still,))

    def image(self, cam: Any, group: Sequence[int]) -> np.ndarray:
        """The picture of a frame with the flashes of ``group``. Do not change the array."""
        key = (cam, tuple(group))
        if key not in self._images:
            light = np.sum([self.light[cam][n] for n in group], axis=0, dtype=np.float64)
            seed = 519 + sum(1 << n for n in group)
            self._images[key] = expose(light, self.rig.sensor(cam), camera_rng(seed, cam))
        return self._images[key]


def split_record(
    record: ShotRecord,
    truth: Mapping[str, Any],
    groups: Mapping[str, Sequence[Sequence[int]]],
    dark_before: int = 3,
    pictures: FlashPictures | None = None,
) -> ShotRecord:
    """``record`` with a stream window for each camera of ``groups``: ``groups[camera]`` has the
    flash numbers of each lit frame. A flash of no group is between two exposures. Dark frames
    come before and after them. With ``pictures`` each lit frame has the light of its own flashes.
    Without, the ball images of the other flashes are painted with the level of the scene."""
    times = [int(t) for t in record.controller_record["flash_us"]]
    cameras: dict[str, Any] = dict(record.cameras)
    for camera, lit in groups.items():
        cam = record.cameras[camera]
        full = cam.frames[0].image
        dark = np.full_like(full, 2)
        background = int(np.median(full))
        circles = {f["flash"]: f["cameras"][camera] for f in truth["flashes"]}
        yy, xx = np.mgrid[: full.shape[0], : full.shape[1]]

        def disc(
            n: int, circles: Any = circles, yy: np.ndarray = yy, xx: np.ndarray = xx
        ) -> np.ndarray:
            c = circles[n]
            return (xx - c["x"]) ** 2 + (yy - c["y"]) ** 2 <= (DISC * c["r"]) ** 2

        frames = []
        first = times[lit[0][0]] - 8290 * dark_before - 500

        def add(
            image: np.ndarray,
            flashes: Sequence[int],
            open_us: int,
            close_us: int,
            frames: list[FrameRecord] = frames,
        ) -> None:
            frames.append(
                FrameRecord(
                    frame=len(frames),
                    status="ok",
                    encoding="png-gray8",
                    width=image.shape[1],
                    height=image.shape[0],
                    flash_us=[times[n] for n in flashes],
                    image=image,
                    open_us=open_us,
                    close_us=close_us,
                    ball_flashes=[FrameFlash(n, times[n]) for n in flashes],
                    level=round(float(image.mean()), 2),
                )
            )

        for k in range(dark_before):
            add(dark, (), first + k * 8290, first + k * 8290 + 7831)
        for group in lit:
            if pictures is not None:
                width = pictures.flashes[0].width_us
                if times[group[-1]] + width - times[group[0]] > EXPOSURE_US:
                    raise ValueError(f"the flashes {group} do not fit in one exposure")
                image = pictures.image(camera, group)
                add(image, group, times[group[0]] - 300, times[group[-1]] + 300)
                continue
            image = full.copy()
            keep = np.zeros(image.shape, dtype=bool)
            for n in group:
                keep |= disc(n)
            for n in circles:
                if n not in group:
                    image[disc(n) & ~keep] = background
            add(image, group, times[group[0]] - 300, times[group[-1]] + 300)
        add(dark, (), times[-1] + 9000, times[-1] + 16_831)
        used = {n for group in lit for n in group}
        info = StreamInfo(
            from_us=times[0] - 50_000,
            to_us=times[0] + 150_000,
            reference="trigger_us",
            reference_us=times[0],
            shutter_source="edges",
            first_open_us=first,
            period_us=8290.0,
            exposure_us=EXPOSURE_US,
            open_rule="exposure_setting",
            frame_delay_us=14_000,
            delay_source="light",
            frames_missing=0,
            ball_outside=[
                OutsideFlash(n, t, "between_exposures")
                for n, t in enumerate(times)
                if n not in used
            ],
        )
        cameras[camera] = CameraRecord("ok", cam.device, frames, None, info)
    return replace(record, cameras=cameras)
