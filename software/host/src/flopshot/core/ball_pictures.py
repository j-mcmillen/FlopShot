"""The text that tells how many ball flashes have the ball in the pictures, before the shots (issue
#683, vision-design.md section 8.11; capture-app-design.md section 7.3).

``BallPictures`` gives the text for a ball at rest that the tee watcher found in the two cameras. It
is a text only: it blocks nothing and sends nothing. There is one text for each shot type
(``SHOT_TYPES``), and the page Setup shows that of the type that the user selected. The
calculation is in ``flopshot.analysis.view``.
"""

from __future__ import annotations

import logging
import math
import re
import traceback
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from flopshot.acoustics import SPEED_OF_SOUND_M_S
from flopshot.analysis import view
from flopshot.analysis.calibration import applicable_session_calibration
from flopshot.analysis.types import CAMERAS, Camera
from flopshot.teewatch.types import TeeStatus

if TYPE_CHECKING:
    from flopshot.core.core import Core

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ShotType:
    """A typical shot: the ball speed (m/s) and the launch angle (degrees)."""

    name: str
    speed_mps: float
    angle_deg: float


#: The shot types that the user can select (first values, from tables of players; the chip is that
#: of the real shots of 1 January 2027).
SHOT_TYPES: dict[str, ShotType] = {
    "chip": ShotType("chip", 25.0, 12.0),
    "wedge": ShotType("wedge", 40.0, 28.0),
    "iron": ShotType("iron", 54.0, 17.0),
    "driver": ShotType("driver", 70.0, 11.0),
}
#: The ball speed divided by the club speed (the club speed selects the row of ``FLASH_TABLE``).
#: The smallest of the types, thus the club speed is not too low.
BALL_TO_CLUB = 1.3
#: The ball flashes that the controller selects with ``club_auto``: below this club speed (m/s), the
#: count and the period (us). ``radar_flash_table`` of firmware 0.16.0 (controller link, section
#: 14.2; issue #690), and that of 0.13.0 to 0.15.0. The controller does not send its table.
#: Firmware 0.15.1 (issue #643) had no row for a full swing: 2000 us from 25 m/s.
FLASH_TABLE = (
    (8.0, 8, 8500),
    (10.0, 7, 4400),
    (25.0, 8, 3500),
    (30.0, 8, 2000),
    (60.0, 8, 1500),
)
OLD_FLASH_TABLE = ((12.0, 8, 8500), (25.0, 7, 4400), (60.0, 8, 1750))
NEW_TABLE_FROM = (0, 15, 1)
#: The name of a shot type and its text, in the sequence of ``SHOT_TYPES``.
Texts = tuple[tuple[str, str], ...]
#: A ball that moved less than this in each image (px) keeps its text: noise of the detector.
SAME_BALL_PX = 2.0


@dataclass(frozen=True, slots=True)
class FlashPattern:
    """The ball flashes of a shot. ``delay_us``: from the impact to the first flash."""

    count: int
    period_us: int
    delay_us: float

    def times_s(self) -> list[float]:
        return [(self.delay_us + k * self.period_us) * 1e-6 for k in range(self.count)]


def _whole(settings: Mapping[str, Any], name: str) -> int | None:
    value = settings.get(name)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _table(firmware: str | None) -> tuple[tuple[float, int, int], ...]:
    found = re.match(r"(\d+)\.(\d+)\.(\d+)", firmware or "")
    old = found is not None and tuple(int(n) for n in found.groups()) < NEW_TABLE_FROM
    return OLD_FLASH_TABLE if old else FLASH_TABLE


def flash_pattern(
    settings: Mapping[str, Any], firmware: str | None, club_mps: float, distance_m: float
) -> FlashPattern | None:
    """The ball flashes of a shot with the club speed ``club_mps``, if the sound of the impact
    starts them. None: the settings are not known.

    With club flashes (or ``club_auto``), the microphone edge starts the ball flashes. Without them,
    it starts the camera trigger, and the flashes come after ``camera_delay_us`` (``camera_sync``
    ``delay``) or after the two shutters opened and ``flash_delay_us`` (``strobe``; the time of the
    shutters is not known and is not in the delay)."""
    count, period = _whole(settings, "flash_count"), _whole(settings, "flash_period_us")
    if not count or not period or count < 1 or period < 1:
        return None
    auto = bool(_whole(settings, "club_auto")) and _whole(settings, "radar_detector") == 1
    delay = distance_m / SPEED_OF_SOUND_M_S * 1e6
    if auto:
        row = next((r for r in _table(firmware) if club_mps < r[0]), None)
        if row is not None:
            count, period = min(count, row[1]), row[2]
    elif not _whole(settings, "club_flash_count"):
        name = "camera_delay_us" if settings.get("camera_sync") == "delay" else "flash_delay_us"
        delay += _whole(settings, name) or 0
    return FlashPattern(count, period, delay)


def pictures_text(
    shot: ShotType,
    now: Mapping[Camera, int],
    of: int,
    better: Sequence[view.BetterPlace] = (),
    curve: bool = False,
) -> str:
    """The line for the user. The numbers come first: a small window cuts the end. ``better``: the
    places in one direction, the nearest one first. The text gives the gain of each and does not
    tell the user to move. ``curve``: the controller predicts the impact from the radar curve. Its
    distance from the radar to the impact (``impact_offset_mm``) belongs to the place of the ball.
    The cameras do not know that distance, thus the text says that the radar can limit the move."""
    text = (
        f"Ball pictures ({shot.name}, {shot.speed_mps:g} m/s, {shot.angle_deg:g} degrees): "
        f"A {now['a']}, B {now['b']} of {of}."
    )
    if not better:
        return text
    way = "against" if better[0].move_m < 0 else "in"
    gains = "; ".join(
        f"{abs(p.move_m):.2f} m gives A {p.counts['a']}, B {p.counts['b']}" for p in better
    )
    text = f"{text} A move {way} the flight direction: {gains}."
    if curve:
        return (
            f"{text} The radar can limit the move. After it, set the tee zones and the distance "
            "from the radar to the impact again."
        )
    return f"{text} After a move, set the tee zones again."


def _curve(settings: Mapping[str, Any]) -> bool:
    return _whole(settings, "club_auto") == 2 and _whole(settings, "radar_detector") == 1


class BallPictures:
    """The texts for the last ball at rest. It stays when the ball is hit, until a calibration or a
    setting of the flashes changes, or until the tee watcher finds a ball at another place."""

    def __init__(self, core: Core) -> None:
        self.core = core
        self._key: tuple[Any, ...] | None = None
        self._ball: np.ndarray | None = None
        self._texts: Texts = ()
        self._fault: tuple[Any, ...] | None = None  # the last fault in the log

    def texts(self, status: TeeStatus | None, sizes: Mapping[Any, tuple[int, int]]) -> Texts:
        """The text of each shot type, or (): not known. ``sizes``: the image size of each tee
        zone. A fault of this text never stops the tee watcher, and the log gets the same fault only
        one time: the tee watcher asks many times each second."""
        try:
            return self._update(status, sizes)
        except Exception as error:
            place = traceback.extract_tb(error.__traceback__)[-1]
            fault = (type(error), place.filename, place.lineno)
            if fault != self._fault:
                self._fault = fault
                log.exception("the number of the ball pictures cannot be calculated")
            return ()

    def _update(self, status: TeeStatus | None, sizes: Mapping[Any, tuple[int, int]]) -> Texts:
        manager, settings = self.core.calibration, self.core.known_settings()
        camera = manager.camera_calibration
        session = applicable_session_calibration(camera, manager.session_calibration, warn=False)
        if (
            camera is None
            or session is None
            or settings is None
            or manager.session_cal_active  # the ball is possibly one of the fixture
            or manager.movement_status.movement == "moved"
        ):
            self._key, self._ball, self._texts = None, None, ()
            return ()
        fw = None if self.core.hello is None else self.core.hello.fw
        patterns = {
            name: flash_pattern(settings, fw, shot.speed_mps / BALL_TO_CLUB, session.distance_m)
            for name, shot in SHOT_TYPES.items()
        }
        curve = _curve(settings)
        ids = (camera.calibration_id, session.session_calibration_id)
        key = (*ids, curve, tuple(patterns.values()))
        if key != self._key:
            self._key, self._ball, self._texts = key, None, ()
        circles = None if status is None else _circles(status)
        if circles is None:
            return self._texts
        ball = np.array([circles[c] for c in CAMERAS])
        if self._ball is not None and np.abs(ball - self._ball)[:, :2].max() < SAME_BALL_PX:
            return self._texts
        self._ball, self._texts = ball, ()
        scene = view.scene_of(camera, session)
        if scene is None or any(
            sizes.get(c) not in (None, scene.views[c].size) for c in CAMERAS
        ):  # the calibration is for another image size
            return ()
        place = view.ball_position(scene, circles)
        if place is None:
            return ()
        texts = []
        for name, shot in SHOT_TYPES.items():
            if (pattern := patterns[name]) is None:
                continue
            times, speed, angle = pattern.times_s(), shot.speed_mps, shot.angle_deg
            counts = view.flash_counts(scene, place, times, [speed], [angle])
            now: dict[Camera, int] = {c: int(n[0, 0]) for c, n in counts.items()}
            places = []
            if (better := view.better_place(scene, place, times, speed, angle)) is not None:
                step = view.first_step(scene, place, times, speed, angle, better)
                places = [better] if step is None else [step, better]
            texts.append((name, pictures_text(shot, now, pattern.count, places, curve)))
        self._texts = tuple(texts)
        return self._texts


def _circles(status: TeeStatus) -> dict[Camera, tuple[float, float, float]] | None:
    """The circles of a ball at rest that the two cameras see."""
    if status.state != "placed":
        return None
    out: dict[Camera, tuple[float, float, float]] = {}
    for camera in CAMERAS:
        seen = status.views.get(camera)
        if seen is None or seen.ball is None:
            return None
        out[camera] = (seen.ball.x, seen.ball.y, seen.ball.r)
    return out if all(math.isfinite(v) for c in out.values() for v in c) else None


__all__ = [
    "BallPictures",
    "FlashPattern",
    "SHOT_TYPES",
    "ShotType",
    "flash_pattern",
    "pictures_text",
]
