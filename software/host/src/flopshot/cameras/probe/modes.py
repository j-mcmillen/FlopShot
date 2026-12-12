"""The mode table: the modes that the probe tries, and the modes that the documents give.

Sources:
- Innomaker U20CAM-9281M datasheet, revision 1.0 (2023-10-17), section 1.4.
- The seller listing (issue #26): YUY2 at 30 fps up to 800x600, 20 fps at 1280x720 and
  1280x800. The datasheet gives less for YUY2. The probe tries both values.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import Any, Protocol

# (format, width, height) -> frame rates. Datasheet revision 1.0, section 1.4.
DATASHEET_MODES: dict[tuple[str, int, int], tuple[int, ...]] = {
    ("MJPG", 1280, 800): (10, 15, 30, 120),
    ("MJPG", 1280, 720): (10, 15, 20, 30, 60, 120),
    ("MJPG", 800, 600): (10, 15, 20, 30, 60, 120),
    ("MJPG", 640, 360): (10, 15, 20, 30, 60, 120),
    ("MJPG", 640, 400): (10, 15, 20, 30, 60, 120),
    ("MJPG", 640, 480): (10, 15, 20, 30, 60, 120),
    ("MJPG", 320, 240): (10, 15, 20, 30, 60, 120),
    ("MJPG", 320, 200): (30, 60, 120),
    ("YUY2", 1280, 800): (10,),
    ("YUY2", 1280, 720): (10,),
    ("YUY2", 800, 600): (10,),
    ("YUY2", 640, 400): (10, 15, 20, 30),
    ("YUY2", 640, 480): (10, 15, 20, 30),
    ("YUY2", 320, 240): (10, 15, 20, 30, 60),
    ("YUY2", 320, 200): (10, 15, 20, 30, 60),
}

# What the seller lists for YUY2, where it differs from the datasheet.
SELLER_YUY2: dict[tuple[int, int], int] = {(1280, 800): 20, (1280, 720): 20, (800, 600): 30}


@dataclass(frozen=True)
class Mode:
    fourcc: str
    width: int
    height: int
    fps: float
    source: str
    priority: bool = False

    @property
    def key(self) -> tuple[str, int, int, int]:
        return self.fourcc, self.width, self.height, round(self.fps)

    @property
    def label(self) -> str:
        return f"{self.width}x{self.height} {self.fourcc} {self.fps:g} fps"

    @property
    def slug(self) -> str:
        return f"{self.width}x{self.height}_{self.fourcc}_{self.fps:g}fps"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["label"] = self.label
        return data


# The modes of the brief first: the target mode, uncompressed full size, half size.
PRIORITY_MODES: tuple[Mode, ...] = (
    Mode("MJPG", 1280, 800, 120, "brief", True),
    Mode("YUY2", 1280, 800, 10, "datasheet", True),
    Mode("YUY2", 1280, 800, 20, "seller", True),
    Mode("MJPG", 640, 400, 120, "brief", True),
    Mode("YUY2", 640, 400, 30, "datasheet", True),
)

# The modes for the format tests (raw frames, CAP_PROP_FORMAT).
FORMAT_TEST_MODES: tuple[Mode, ...] = (PRIORITY_MODES[0], PRIORITY_MODES[1])
# The modes for two cameras at the same time. The probe finds the largest mode in which
# both cameras give frames (dual.py). Two 0C45:636D cameras on one USB 2.0 controller gave
# frames together only in the small MJPG modes (11 December 2026): the first camera
# reserves too much of the USB bandwidth, and the second camera does not open.
DUAL_MODES: tuple[Mode, ...] = (
    Mode("MJPG", 1280, 800, 120, "dual"),
    Mode("MJPG", 1280, 800, 60, "dual"),
    Mode("MJPG", 1280, 800, 30, "dual"),
    Mode("MJPG", 1280, 720, 120, "dual"),
    Mode("MJPG", 800, 600, 120, "dual"),
    Mode("MJPG", 640, 400, 120, "dual"),
    Mode("YUY2", 1280, 800, 10, "dual"),
    Mode("YUY2", 640, 400, 30, "dual"),
)


class ReportedMode(Protocol):
    @property
    def subtype(self) -> str: ...

    @property
    def width(self) -> int: ...

    @property
    def height(self) -> int: ...

    @property
    def fps(self) -> float: ...


def best_rates(modes: Iterable[ReportedMode]) -> dict[tuple[str, int, int], float]:
    """The highest frame rate of each (format, width, height)."""
    best: dict[tuple[str, int, int], float] = {}
    for m in modes:
        key = (m.subtype, m.width, m.height)
        best[key] = max(best.get(key, 0.0), float(m.fps))
    return best


def plan_modes(reported: Iterable[ReportedMode] | None) -> list[Mode]:
    """The modes to try, in order.

    First the priority modes. Then one mode for each other (format, width, height) at its
    highest frame rate: from the camera's own list if it is available, otherwise from
    the datasheet.
    """
    plan = list(PRIORITY_MODES)
    seen = {m.key for m in plan}
    if reported is not None:
        extra = [
            Mode(fmt, w, h, round(fps, 3), "camera")
            for (fmt, w, h), fps in best_rates(reported).items()
            if w > 0 and h > 0
        ]
    else:
        extra = [
            Mode(fmt, w, h, max(rates), "datasheet")
            for (fmt, w, h), rates in DATASHEET_MODES.items()
        ]
    extra.sort(key=lambda m: (m.fourcc, -m.width * m.height, -m.fps))
    for mode in extra:
        if mode.key not in seen:
            plan.append(mode)
            seen.add(mode.key)
    return plan


def compare_with_datasheet(reported: Iterable[ReportedMode]) -> dict[str, list[str]]:
    """Differences between the camera's list and the datasheet, as readable lines."""
    have: dict[tuple[str, int, int], set[int]] = {}
    for m in reported:
        have.setdefault((m.subtype, m.width, m.height), set()).add(round(m.fps))
    missing = []
    for key, rates in DATASHEET_MODES.items():
        absent = sorted(set(rates) - have.get(key, set()))
        if absent:
            fmt, w, h = key
            missing.append(f"{w}x{h} {fmt} at {', '.join(map(str, absent))} fps")
    extra = []
    for key, rates in sorted(have.items()):
        more = sorted(rates - set(DATASHEET_MODES.get(key, ())))
        if more:
            fmt, w, h = key
            extra.append(f"{w}x{h} {fmt} at {', '.join(map(str, more))} fps")
    return {"in_datasheet_not_reported": missing, "reported_not_in_datasheet": extra}
