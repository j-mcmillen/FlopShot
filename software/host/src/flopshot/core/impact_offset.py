"""The offset distance between the radar pass and the impact: the calculation (issue #546).

Design: ``software/docs/radar-impact-prediction.md`` section 5. Pure code: no Qt, no files, no
link. ``flopshot.core.offset_learning`` uses it in the session core.

The controller predicts the impact with ``impact = pass time + distance / radar speed``. The
distance is a property of the setup (the place and the angle of the unit), and it is in the scale of
the radar speed: it is not a true length. Each good shot gives one distance:

    distance = (reference time - ``club_pass_us``) x ``club_speed_mps``

The controller estimates the pass time again and again, and the later estimates are later. The start
of the ball flashes freezes the estimate: ``club_pass_us``, ``club_speed_mps`` and
``impact_pred_us`` of the record are all of the estimate that the ball flashes used (controller
link, section 15.3). Thus the learned distance is right for the estimate that uses it.

The reference is the launch time of the image analysis. Without it, it is the microphone edge, but
only if the edge is not more than ``MIC_LIMIT_US`` from the prediction: an edge far from it is
probably a different sound. An edge that the controller refused as too early (``mic_early_us``) is
not a reference.

A known limit: the two references are not the same time. The launch is approximately 0.2 ms after
the impact. The edge also has the travel time of the sound to the microphone, approximately 1.5 ms
for 0.5 m. The app does not correct this.

**The value.** A few shots are less accurate than a good start value. Thus the start value counts as
``START_WEIGHT_SHOTS`` shots, and the value goes step by step to the median of the last
``MAX_SHOTS`` distances:

    value = (START_WEIGHT_SHOTS x start + shots x median) / (START_WEIGHT_SHOTS + shots)

``shots`` is the number of all the good shots of the setup, not only of the last ones: after many
shots, the start value has almost no effect.

A shot counts one time: ``OffsetLearning`` keeps the distances by record number, and a later result
of the same record (the image analysis comes after the shot, and it can be repeated) replaces the
earlier one.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from statistics import median
from typing import Any, Literal

from flopshot.sim.settings import CLUB_CURVE_CMPS_MIN

#: The range of the setting ``impact_offset_mm`` (firmware 0.16.0, issue #690; before: 0 to 400).
#: Negative: the club hits the ball before it passes the radar.
MIN_MM, MAX_MM = -300, 400
#: The median is that of the last ``MAX_SHOTS`` distances. With fewer than ``MIN_SHOTS`` shots, the
#: value is the start value.
MAX_SHOTS, MIN_SHOTS = 15, 3
#: The start value counts as this number of shots. FIRST VALUE.
START_WEIGHT_SHOTS = 5
#: The app changes the setting only for a difference of this or more.
MIN_CHANGE_MM = 5
#: The largest time between the microphone edge and the prediction.
MIC_LIMIT_US = 7000
#: Plausible radar speeds of a club (m/s). The smallest one is the lowest speed that the curve fit
#: of the controller can give (3.68 m/s: 0.92 x the lowest reference speed, 4 m/s): the controller
#: uses each estimate for the flashes, so the app can learn from each of them. A test compares the
#: number with the firmware (tests/test_sim_firmware_agree.py). The largest one is above the highest
#: speed of the fit (31.28 m/s, firmware 0.16.0).
MIN_MPS, MAX_MPS = CLUB_CURVE_CMPS_MIN / 100, 32.0
#: Plausible distances of one shot. FIRST VALUES. A single distance has an error of some 10 mm, thus
#: a shot can be a little below the range. Without these shots the median would be too large.
MIN_SHOT_MM, MAX_SHOT_MM = -350.0, 400.0

Reference = Literal["launch", "mic"]


@dataclass(frozen=True, slots=True)
class ShotTimes:
    """The values of one shot (controller times, us)."""

    pass_us: int
    speed_mps: float
    mic_us: int | None = None
    predicted_us: int | None = None
    #: The controller refused the edge of the record as too early: ``mic_us`` here is None.
    mic_refused: bool = False


@dataclass(frozen=True, slots=True)
class Distance:
    """The distance of one shot, and the reference that gave it."""

    mm: float
    reference: Reference


@dataclass(frozen=True, slots=True)
class Rejected:
    """The shot gives no distance. ``reason``: for the log, a sentence without its point. ``far``:
    the only reference is the microphone edge, and it is too far from the prediction."""

    reason: str
    far: bool = False


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return value


def shot_times(record: Mapping[str, Any] | None) -> ShotTimes | Rejected:
    """The values of a ``shot`` record of the controller, or why the shot is not usable."""
    record = record or {}
    if record.get("trigger") != "radar":
        return Rejected("the radar did not start the shot")
    if (record.get("flags") or {}).get("aborted"):
        return Rejected("the shot was stopped")
    passed, speed = _number(record.get("club_pass_us")), _number(record.get("club_speed_mps"))
    if passed is None or speed is None:
        return Rejected("the controller gave no pass time or no club speed")
    if not MIN_MPS <= speed <= MAX_MPS:
        return Rejected(f"the club speed {speed:.1f} m/s is not plausible")
    if record.get("club_fast") is True:  # firmware 0.16.0: the pass time is possibly late
        return Rejected("the swing was faster than the table of the controller")
    mic, predicted = _number(record.get("mic_us")), _number(record.get("impact_pred_us"))
    # Only early edges came, or a later edge after the predicted start: the record does not tell
    # which one ``mic_us`` is.
    refused = bool(_number(record.get("mic_early_ignored"))) and record.get("ball_start") != "mic"
    return ShotTimes(
        int(passed),
        float(speed),
        None if mic is None or refused else int(mic),
        None if predicted is None else int(predicted),
        refused,
    )


def shot_distance(times: ShotTimes, launch_us: float | None) -> Distance | Rejected:
    """The distance of one shot. ``launch_us``: the launch time of the image analysis, or None."""
    reference: Reference = "launch"
    at = _number(launch_us)
    if at is None:
        reference = "mic"
        if times.mic_refused:
            return Rejected(
                "there is no launch time from the images, and the controller refused a microphone "
                "edge that came too early"
            )
        if times.mic_us is None:
            return Rejected("there is no launch time from the images and no microphone time")
        if times.predicted_us is None:
            return Rejected("there is no launch time from the images and no prediction")
        off = times.mic_us - times.predicted_us
        if abs(off) > MIC_LIMIT_US:
            return Rejected(
                f"the microphone time is {off / 1000:+.1f} ms from the prediction (limit "
                f"{MIC_LIMIT_US / 1000:g} ms)",
                far=True,
            )
        at = times.mic_us
    mm = (at - times.pass_us) * times.speed_mps / 1000
    if not MIN_SHOT_MM <= mm <= MAX_SHOT_MM:
        return Rejected(f"the distance {mm:.0f} mm is not plausible")
    return Distance(mm, reference)


class OffsetLearning:
    """The distances of the setup and their value. ``start_mm``: the value of the setup before the
    app learned one (None: not known)."""

    def __init__(self, start_mm: int | None = None) -> None:
        self.start_mm = start_mm
        self._distances: dict[int, Distance] = {}
        self._dropped = 0  # the shots that are older than the last ``MAX_SHOTS``
        self._dropped_to = -1  # the largest record number of them

    def restart(self, start_mm: int | None) -> None:
        """Another setup, or a value of the user: the distances of before do not count."""
        self.start_mm = start_mm
        self._distances.clear()
        self._dropped, self._dropped_to = 0, -1

    def set(self, number: int, distance: Distance) -> None:
        """The distance of record ``number``. A second one replaces the first one. A result of a
        record that is older than the last ``MAX_SHOTS`` changes nothing."""
        full = len(self._distances) >= MAX_SHOTS
        if number <= self._dropped_to or (full and number < min(self._distances)):
            return
        self._distances[number] = distance
        while len(self._distances) > MAX_SHOTS:
            self._dropped_to = min(self._distances)
            del self._distances[self._dropped_to]
            self._dropped += 1

    def remove(self, number: int) -> None:
        """A later result tells that the shot is not usable."""
        self._distances.pop(number, None)

    @property
    def shots(self) -> int:
        """The number of the good shots of the setup."""
        return self._dropped + len(self._distances)

    @property
    def median_mm(self) -> float | None:
        return median(d.mm for d in self._distances.values()) if self._distances else None

    @property
    def learned_mm(self) -> int | None:
        """The learned distance in the range of the setting, or None with too few shots."""
        middle, shots = self.median_mm, self.shots
        if middle is None or len(self._distances) < MIN_SHOTS:
            return None
        if self.start_mm is not None:
            weight = START_WEIGHT_SHOTS
            middle = (weight * self.start_mm + shots * middle) / (weight + shots)
        return min(MAX_MM, max(MIN_MM, round(middle)))

    @property
    def wanted_mm(self) -> int | None:
        """The value that the controller must have: the learned one, else the start value."""
        learned = self.learned_mm
        return self.start_mm if learned is None else learned

    def to_send(self, present_mm: object) -> int | None:
        """The value for ``set impact_offset_mm``, or None: the difference from ``present_mm``, the
        value of the controller, is too small, or nothing is known."""
        present, wanted = _number(present_mm), self.wanted_mm
        if present is None or wanted is None or abs(wanted - present) < MIN_CHANGE_MM:
            return None
        return wanted
