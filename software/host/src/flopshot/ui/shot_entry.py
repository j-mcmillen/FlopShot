"""What the main window keeps about the shot data of each record of the history (design 10.1,
issue #91): the values of the live analysis, or the reason why there are none.

The shot data panel (``ui/shot_panel.py``), the history table (``ui/shot_history.py``) and the
hit state (``ui/hit_state.py``) use it. The texts of the values come from
``flopshot.dataset.shotdata``: the shot browser uses the same texts. This module has no widget.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from flopshot.dataset.shotdata import (
    BOUNCED_REASON,
    NONE,
    ShotData,
    no_shot_data,
    shot_data_from_shot,
)
from flopshot.storage.model import BALL_TYPES, MARKED_BALL_TYPES

MISSED_TEXT = "a missed-shot record has no analysis"
LIVE_OFF_TEXT = "the live analysis is off"
NOT_WRITTEN_TEXT = "the record was not written"
SESSION_ENDED_TEXT = "the session ended before the analysis was done"
#: A record of the earlier part of a continued session (issue #428).
EARLIER_TEXT = "before the continue: refer to the shot browser"

#: Why a value of a result is missing, in plain words. The user interface gives a reason only when
#: its data proves it (``missing_reason``).
NO_SESSION_CALIBRATION_TEXT = "no session calibration"
NO_MARKS_TEXT = "ball has no marks"
NO_BALL_SPEED_TEXT = "no ball speed"
BALL_KEYS = ("ball_speed_mps", "vla_deg", "hla_deg")
SPIN_KEYS = ("spin_rate_rpm", "spin_axis_deg")


@dataclass(frozen=True, slots=True)
class ShotDataEntry:
    """What the main window keeps for a record of the history. ``data`` None: the analysis of
    the record runs. ``detail``: the calibration and the time of the calculation. ``missing``: the
    known reasons of missing values, for each key (``calibration_reasons``). ``club``: the ``club``
    object of the result (``ui/club_panel.py``)."""

    data: ShotData | None
    detail: str = ""
    missing: Mapping[str, str] = field(default_factory=dict)
    club: Mapping[str, Any] | None = None

    @property
    def pending(self) -> bool:
        return self.data is None


PENDING = ShotDataEntry(None)


def no_data_entry(reason: str) -> ShotDataEntry:
    return ShotDataEntry(no_shot_data(reason))


def event_reason(event: Any) -> str:
    """The reason in the text of an ``AnalysisWritten`` event without a result, or with a
    failed result: the text without the record number and without the file name."""
    text = str(getattr(event, "text", "") or "")
    _, found, reason = text.partition(": failed: ")
    if found:
        return reason
    prefix = f"record {event.number}: "
    return text[len(prefix) :] if text.startswith(prefix) else text


def entry_of_event(event: Any) -> ShotDataEntry:
    """The entry of an ``AnalysisWritten`` event (``flopshot.core.outputs``)."""
    if not event.ok or event.result not in ("ok", "partial", "failed"):
        return no_data_entry(event_reason(event))
    data = shot_data_from_shot(
        event.shot,
        event.result,
        cameras_used=getattr(event, "cameras_used", None),
        flags=getattr(event, "flags", ()),
        path_reason=getattr(event, "path_reason", None),
        file=event.file,
        error=event_reason(event) if event.result == "failed" else None,
    )
    calibration = "nominal" if event.calibration_id is None else str(event.calibration_id)
    parts = [f"{calibration} calibration"]
    if event.duration_ms is not None:
        parts.append(f"{event.duration_ms} ms")
    return ShotDataEntry(data, ", ".join(parts), club=getattr(event, "club", None))


def calibration_reasons(
    entry: ShotDataEntry, status: Any, calibration_id: str | None
) -> ShotDataEntry:
    """``entry`` with the reason of a missing horizontal launch angle, when it is known.

    ``status``: the last ``LiveCalibrationStatus``. ``calibration_id``: the camera calibration of
    the result (``AnalysisWritten.calibration_id``). The analysis gives the angle only with a
    session calibration. The reason applies when the status tells that there is none, and when the
    status is for the camera calibration that the result used."""
    if entry.data is None or entry.data.value("hla_deg").status != NONE or status is None:
        return entry
    known = status.mode in ("nominal", "no_session")
    if (
        known
        and status.session_calibration_id is None
        and status.calibration_id == calibration_id
        and entry.data.result in ("ok", "partial")
    ):
        return replace(entry, missing={"hla_deg": NO_SESSION_CALIBRATION_TEXT})
    return entry


def missing_reason(entry: ShotDataEntry, key: str, ball: str | None) -> str:
    """Why the value ``key`` is missing, in plain words, or ``""``: the user interface does not
    know it.

    The spin axis: the model of the spin gives no axis. When the ball type of the record has no
    marking pattern, the marks are the reason. A marked ball whose marks were not found gets the
    model too: then the reason is not known here.

    The flight fit (issue #627): the result tells why it has no ball values. After a bounce on the
    mat there is no spin from the model."""
    data = entry.data
    if data is None or data.value(key).has_value:
        return ""
    if key in BALL_KEYS and data.no_path_text:
        return data.no_path_text
    if key in SPIN_KEYS and not data.value("spin_rate_rpm").has_value:
        if data.bounced:
            return BOUNCED_REASON
        if data.no_path_text:
            return NO_BALL_SPEED_TEXT
    if key == "spin_axis_deg":
        spin = data.value("spin_rate_rpm")
        plain = ball in BALL_TYPES and ball not in MARKED_BALL_TYPES
        return NO_MARKS_TEXT if spin.has_value and spin.method == "model" and plain else ""
    return entry.missing.get(key, "")
