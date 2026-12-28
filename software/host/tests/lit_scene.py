"""Synthetic lit frames of one camera for the comparison of the frames (issue #514): a bright
scene that does not move, a ball, and a club that moves. Each frame has its own flashes."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from functools import lru_cache

import cv2
import numpy as np

from flopshot.analysis.clubframes import HeadFlash, LitFrame
from flopshot.storage.model import (
    CameraRecord,
    FrameFlash,
    FrameRecord,
    ShotRecord,
    StreamInfo,
)

WIDTH, HEIGHT = 1280, 800
#: The radius of the ball image and the place of the ball at rest (px).
RADIUS = 57.0
REST = (720.0, 590.0)
#: The time of the impact, the speed of the club and of the ball in the image (px in 1 ms).
IMPACT_US = 25_000.0
CLUB_SPEED = 45.0
BALL_SPEED = 65.0
#: The grey level of n flashes is the grey level of 1 flash x n ** CURVE (5 flashes: 2.55).
CURVE = 0.58
WIDTH_US = 20.0


def club_flash(n: int) -> HeadFlash:
    """4 club flashes, 5 ms apart: 20, 15, 10 and 5 ms before the impact."""
    return HeadFlash("club", n, IMPACT_US - 20_000.0 + 5000.0 * n)


def ball_flash(n: int) -> HeadFlash:
    """8 ball flashes, 1.75 ms apart; flash 0 is 0.3 ms after the impact."""
    return HeadFlash("ball", n, IMPACT_US + 300.0 + 1750.0 * n)


def face(t_us: float) -> tuple[float, float]:
    """The centre of the bright edge of the face."""
    return REST[0] - 25.0 + CLUB_SPEED * (t_us - IMPACT_US) * 1e-3, REST[1] - 40.0


@lru_cache(maxsize=8)
def _scene(legs_px: float) -> np.ndarray:
    """The light of one flash on the scene (linear, as a grey level of 1 flash)."""
    rng = np.random.default_rng(1)
    out = np.zeros((HEIGHT, WIDTH), np.float32)
    rows = np.arange(560, HEIGHT)
    out[560:] = ((rows - 540) / 260.0 * 45.0)[:, None]  # the mat
    out[560:] *= rng.uniform(0.8, 1.2, out[560:].shape).astype(np.float32)
    x = int(round(legs_px))
    cv2.rectangle(out, (300 + x, 0), (460 + x, 380), 70.0, -1)  # trousers
    cv2.rectangle(out, (720 + x, 0), (880 + x, 380), 75.0, -1)
    cv2.ellipse(out, (380 + x, 480), (90, 14), 0, 0, 360, 110.0, -1)  # shoes
    cv2.ellipse(out, (800 + x, 480), (90, 14), 0, 0, 360, 115.0, -1)
    cv2.line(out, (560, 100), (560, 380), 90.0, 4)  # a narrow line that does not move
    return out


def ball_place(t_us: float, speed: float = BALL_SPEED) -> tuple[int, int]:
    """The centre of the ball image."""
    moved = max(0.0, speed * (t_us - IMPACT_US) * 1e-3)
    return int(REST[0] + moved), int(REST[1] - 0.1 * moved)


def _club(t_us: float) -> np.ndarray:
    """The light of one flash on the club: the bright edge of the face, the shaft."""
    out = np.zeros((HEIGHT, WIDTH), np.float32)
    x, y = face(t_us)
    s = 16  # the coordinates of OpenCV with 4 bits for a part of a pixel

    def line(points: Sequence[tuple[float, float]], level: float, width: int) -> None:
        p = np.array([[(round(a * s), round(b * s)) for a, b in points]], np.int32)
        cv2.polylines(out, p, False, level, width, cv2.LINE_8, 4)

    line([(x - 22, y - 12), (x + 4, y - 4), (x + 22, y + 16)], 200.0, 12)
    line([(x + 12, y - 110), (x + 4, y - 60)], 60.0, 4)
    return out


def lit_frame(
    number: int,
    flashes: Sequence[HeadFlash],
    *,
    club: bool = True,
    legs_px: float = 0.0,
    marks: bool = False,
    ball_speed: float = BALL_SPEED,
    dark_edge: float = 0.0,
    no_face: Sequence[HeadFlash] = (),
) -> LitFrame:
    """The frame of these flashes: the sum of their light through the grey curve, with noise.
    ``legs_px``: the scene is moved to the right by this distance. ``marks``: a marked ball, dark
    with a bright line. ``dark_edge``: the light of a ball with no marks is
    ``(1 - d^2) ** (dark_edge / 2)`` at the distance ``d`` (in radii) from its centre; 0 is a flat
    disc. ``no_face``: the flashes whose light the club does not send to the camera."""
    scene = _scene(legs_px)

    def light(grey: np.ndarray) -> np.ndarray:
        return np.power(grey, 1.0 / CURVE)

    still = light(scene)
    total = still * len(flashes)

    for f in flashes:
        one = scene.copy()
        x, y = ball_place(f.t_us, ball_speed)
        if dark_edge:
            ys, xs = np.ogrid[:HEIGHT, :WIDTH]
            inside = 1.0 - ((xs - x) ** 2 + (ys - y) ** 2) / RADIUS**2
            ball = 170.0 * np.maximum(inside, 0.0) ** (0.5 * dark_edge)
            one = np.where(inside > 0.0, ball, one).astype(np.float32)
        else:
            cv2.circle(one, (x, y), int(RADIUS), 60.0 if marks else 170.0, -1)
        if marks:
            cv2.line(one, (x - 22, y - 8), (x + 22, y + 8), 200.0, 12)
        if club and f not in no_face:
            one = np.maximum(one, _club(f.t_us))
        moving = one != scene
        total[moving] += light(one[moving]) - still[moving]
    grey = np.power(total, CURVE)
    noise = np.random.default_rng(number).normal(0.0, 0.7, grey.shape)
    image = np.clip(np.round(grey + noise), 0, 255).astype(np.uint8)
    return LitFrame(number, image, tuple(flashes))


def stream_camera(frames: Sequence[LitFrame], source: str = "light") -> CameraRecord:
    """The frames as the stream window of a camera (shot record format, section 5.7)."""

    def of(f: LitFrame, kind: str) -> list[FrameFlash]:
        start = -WIDTH_US / 2.0
        return [FrameFlash(q.number, int(q.t_us + start)) for q in f.flashes if q.kind == kind]

    records = [
        FrameRecord(
            frame=f.frame,
            status="ok",
            encoding="png-gray8",
            width=f.image.shape[1],
            height=f.image.shape[0],
            flash_us=[q.start_us for q in of(f, "ball")],
            image=f.image,
            open_us=int(f.flashes[0].t_us) - 300,
            close_us=int(f.flashes[-1].t_us) + 300,
            ball_flashes=of(f, "ball"),
            club_flashes=of(f, "club"),
            level=round(float(f.image.mean()), 2),
            light=True,
        )
        for f in frames
    ]
    info = StreamInfo(
        reference="radar_us",
        reference_us=0,
        shutter_source="edges",
        delay_source=source,
        ball_outside=[],
        club_outside=[],
        frames_lit=len(records),
        lit_without_flash=0,
        flash_without_light=0,
    )
    return CameraRecord("ok", None, records, None, info)


def stream_record(record: ShotRecord, cameras: dict[str, CameraRecord]) -> ShotRecord:
    """``record`` with these cameras and the flashes of this scene."""
    start = -WIDTH_US / 2.0
    controller = {
        **record.controller_record,
        "flash_us": [int(ball_flash(n).t_us + start) for n in range(8)],
        "club_flash_us": [int(club_flash(n).t_us + start) for n in range(4)],
        "flash": {"count": 8, "width_us": int(WIDTH_US), "period_us": 1750, "delay_us": 200},
    }
    return replace(record, controller_record=controller, cameras=cameras)
