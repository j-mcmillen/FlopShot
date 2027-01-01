"""The distance from the ball to the microphone for a record on the disk (issue #498).

``flopshot-compare`` and ``flopshot-triage`` use it. The rule is the rule of the analysis
(``flopshot.analysis.calibration.session_mic_distance_m``): the distance of the newest session
calibration at the time of the record, if its status is ``"ok"`` or ``"warning"``. Without one:
the default of the app (``core.config.MIC_DISTANCE_M``), which is not a measured distance. A
distance that the user gives replaces the two. The module reads only the files of the session
calibrations and ``session.json``, never ``truth.json``: a synthetic session has the default.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from flopshot.analysis.calibration import session_mic_distance_m
from flopshot.calibration.store import RealCalibrationProvider
from flopshot.core.config import MIC_DISTANCE_M
from flopshot.storage.model import ShotRecord
from flopshot.storage.reader import SessionData

#: The sources of a distance (``MicDistance.source``).
GIVEN = "given"
SESSION_CALIBRATION = "session_calibration"
DEFAULT = "default"

_TEXTS = {
    GIVEN: "{m}, as given in the command",
    SESSION_CALIBRATION: "{m}, from the session calibration",
    DEFAULT: "{m}, the default of the app, not a measured distance",
}


@dataclass(frozen=True, slots=True)
class MicDistance:
    """A distance in metres and its source."""

    metres: float
    source: str

    @property
    def text(self) -> str:
        """For example ``0.612 m, from the session calibration``."""
        return distance_text(self.metres, self.source)


def distance_text(metres: float, source: str) -> str:
    """The distance to the millimetre, and its source if it is known."""
    return _TEXTS.get(source, "{m}").format(m=f"{round(metres, 3):g} m")


def distances_text(distances: Iterable[MicDistance]) -> str:
    """The different distances of some records. With more than one: with the number of records."""
    counts: dict[str, int] = {}
    for d in distances:
        counts[d.text] = counts.get(d.text, 0) + 1
    if len(counts) < 2:
        return "".join(counts)
    return "; ".join(f"{text} ({n} record{'' if n == 1 else 's'})" for text, n in counts.items())


class MicDistances:
    """The distance of each record of one session.

    ``session`` None: no session calibration is known. ``given``: the distance of the user for
    all the records, or None."""

    def __init__(self, session: SessionData | None = None, given: float | None = None) -> None:
        self._session = session
        self._given = given
        self._provider = RealCalibrationProvider()

    def of(self, record: ShotRecord | None) -> MicDistance:
        """The distance for ``record`` (None: a record that cannot be read)."""
        if self._given is not None:
            return MicDistance(float(self._given), GIVEN)
        if self._session is not None and record is not None:
            # The camera calibration of a record is that of its session calibration
            # (``selection``), thus it always agrees.
            scal, _ = self._provider.selection(self._session, record)
            metres = session_mic_distance_m(None, scal)
            if metres is not None:
                return MicDistance(metres, SESSION_CALIBRATION)
        return MicDistance(MIC_DISTANCE_M, DEFAULT)
