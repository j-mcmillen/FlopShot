"""Minimum camera exposure for the controller flash sequence (design sections 5 and 12).

The camera exposure must contain the full flash sequence of the controller:

    min_exposure_us = flash_delay_us + (flash_count - 1) * flash_period_us + flash_width_us

For Windows DirectShow and Media Foundation drivers with ``exposure_unit`` in ``log2 s``
(where control value ``v`` gives ``2^v s``), the shortest integer control value that covers
``min_exposure_us`` is ``ceil(log2(min_exposure_us / 1_000_000))``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

#: The controller settings needed to find the duration of one flash sequence.
FLASH_SETTING_KEYS: tuple[str, ...] = (
    "flash_delay_us",
    "flash_count",
    "flash_period_us",
    "flash_width_us",
)

FlashSequenceKey = tuple[int | float, int, int | float, int | float]

ExposureState = Literal[
    "unknown_flash",
    "unsupported_unit",
    "unreadable",
    "needs_tune",
    "ok",
]


@dataclass(frozen=True, slots=True)
class FlashSequence:
    """Duration and minimum camera exposure derived from controller flash settings."""

    flash_delay_us: int | float
    flash_count: int
    flash_period_us: int | float
    flash_width_us: int | float
    min_exposure_us: int | float
    min_log2: int

    @property
    def key(self) -> FlashSequenceKey:
        """Hashable identity of the flash sequence settings."""
        return (
            self.flash_delay_us,
            self.flash_count,
            self.flash_period_us,
            self.flash_width_us,
        )


@dataclass(frozen=True, slots=True)
class CameraExposureCheck:
    """Assessment of one camera's exposure against the controller flash sequence."""

    state: ExposureState
    sequence: FlashSequence | None
    exposure: float | None = None
    exposure_auto: bool | None = None
    exposure_unit: object = None


def _finite_number(value: object) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        finite = math.isfinite(value)
    except OverflowError:
        return None
    return value if finite else None


def min_exposure_us(controller_settings: Mapping[str, object] | None) -> int | float | None:
    """Return the minimum exposure in microseconds for the controller flash settings, or None.

    Returns None when any required setting is missing or outside valid bounds (for example
    ``flash_count < 1``, non-numeric values, negative times, overflow or zero total duration).
    """
    if not isinstance(controller_settings, Mapping):
        return None
    delay = _finite_number(controller_settings.get("flash_delay_us"))
    count = _finite_number(controller_settings.get("flash_count"))
    period = _finite_number(controller_settings.get("flash_period_us"))
    width = _finite_number(controller_settings.get("flash_width_us"))
    if delay is None or count is None or period is None or width is None:
        return None
    if delay < 0 or period < 0 or width < 0 or count < 1:
        return None
    if isinstance(count, float) and not count.is_integer():
        return None
    n = int(count)
    total = delay + (n - 1) * period + width
    try:
        finite = math.isfinite(total)
    except OverflowError:
        return None
    if not finite or total <= 0:
        return None
    if isinstance(total, float) and total.is_integer():
        return int(total)
    return total


def exposure_us_from_log2(value: float) -> float:
    """Convert a ``log2 s`` exposure control value ``v`` to microseconds (``2^v * 1e6``)."""
    num = _finite_number(value)
    if num is None:
        raise ValueError(f"exposure value must be a finite number, not {value!r}")
    try:
        us = float((2.0 ** float(num)) * 1_000_000.0)
    except OverflowError as exc:
        raise ValueError(f"exposure value is out of representable range: {value!r}") from exc
    if not math.isfinite(us):
        raise ValueError(f"exposure value is out of representable range: {value!r}")
    return us


def min_log2_for_us(min_us: float) -> int:
    """Smallest integer ``log2 s`` control value whose duration is ``>= min_us``."""
    num = _finite_number(min_us)
    if num is None or num <= 0:
        raise ValueError(f"minimum exposure must be positive and finite, not {min_us!r}")
    ratio = float(num) / 1_000_000.0
    if ratio <= 0.0 or not math.isfinite(ratio):
        raise ValueError(f"minimum exposure is out of representable range, not {min_us!r}")
    target = math.ceil(math.log2(ratio))
    # Guard against binary floating-point rounding right at powers of two.
    target_frac = Fraction(num)
    while Fraction(1_000_000) * (Fraction(2) ** target) < target_frac:
        target += 1
    while Fraction(1_000_000) * (Fraction(2) ** (target - 1)) >= target_frac:
        target -= 1
    return target


def flash_sequence(controller_settings: Mapping[str, object] | None) -> FlashSequence | None:
    """Build a :class:`FlashSequence` from controller settings, or None if invalid/missing."""
    min_us = min_exposure_us(controller_settings)
    if min_us is None:
        return None
    assert isinstance(controller_settings, Mapping)
    delay = _finite_number(controller_settings["flash_delay_us"])
    count = _finite_number(controller_settings["flash_count"])
    period = _finite_number(controller_settings["flash_period_us"])
    width = _finite_number(controller_settings["flash_width_us"])
    assert delay is not None and count is not None and period is not None and width is not None
    return FlashSequence(
        flash_delay_us=delay,
        flash_count=int(round(count)),
        flash_period_us=period,
        flash_width_us=width,
        min_exposure_us=min_us,
        min_log2=min_log2_for_us(min_us),
    )


def required_exposure(
    controller_settings: Mapping[str, object] | None,
) -> tuple[int | float, int] | None:
    """Return ``(min_exposure_us, min_log2)`` from controller settings, or None."""
    seq = flash_sequence(controller_settings)
    return None if seq is None else (seq.min_exposure_us, seq.min_log2)


def is_log2_s_unit(unit: object) -> bool:
    """True when ``exposure_unit`` describes ``log2 s`` values (DirectShow, Media Foundation)."""
    return isinstance(unit, str) and unit.strip().lower().startswith("log2 s")


def format_us(value: int | float) -> str:
    """Format microseconds with space thousands separators, e.g. ``12 462 us``."""
    num = _finite_number(value)
    if num is None or num < 0:
        raise ValueError(f"duration must be non-negative and finite, not {value!r}")
    if isinstance(num, int) or float(num).is_integer():
        return f"{int(num):,}".replace(",", " ") + " us"
    text = f"{float(num):.3f}".rstrip("0").rstrip(".")
    if num > 0 and text == "0":
        return f"{float(num):g} us"
    whole, _, frac = text.partition(".")
    whole_text = f"{int(whole):,}".replace(",", " ")
    return f"{whole_text}.{frac} us" if frac else f"{whole_text} us"


def assess_camera_exposure(
    controller_settings: Mapping[str, object] | None,
    camera_settings: Mapping[str, object] | None,
) -> CameraExposureCheck:
    """Evaluate camera exposure settings against the controller flash sequence."""
    seq = flash_sequence(controller_settings)
    if seq is None:
        return CameraExposureCheck("unknown_flash", None)
    cam = camera_settings if isinstance(camera_settings, Mapping) else {}
    unit = cam.get("exposure_unit")
    raw_exp = _finite_number(cam.get("exposure"))
    exp = None if raw_exp is None else float(raw_exp)
    raw_auto = cam.get("exposure_auto")
    auto = raw_auto if isinstance(raw_auto, bool) else None
    if not is_log2_s_unit(unit):
        return CameraExposureCheck(
            "unsupported_unit", seq, exposure=exp, exposure_auto=auto, exposure_unit=unit
        )
    if auto is True:
        return CameraExposureCheck(
            "needs_tune", seq, exposure=exp, exposure_auto=auto, exposure_unit=unit
        )
    if exp is None:
        return CameraExposureCheck(
            "unreadable", seq, exposure=None, exposure_auto=auto, exposure_unit=unit
        )
    if exp < seq.min_log2:
        return CameraExposureCheck(
            "needs_tune", seq, exposure=exp, exposure_auto=auto, exposure_unit=unit
        )
    return CameraExposureCheck("ok", seq, exposure=exp, exposure_auto=auto, exposure_unit=unit)
