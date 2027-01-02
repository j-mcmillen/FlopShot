"""The values of the camera calibration that the app keeps: the board, with its file and its
measured sizes (issue #630), the expected camera spacing (issue #658), the height of the cameras
above the mat (issue #679), and the state of the optics (issue #616).

The user gives these values one time, on the page "Camera calibration". The page "Focus of the
lenses" only shows them and uses them. They are in the preference store. The numbers
of the board itself stay in its file (``calibration.board.read_board``): the app reads the file
again when it changed. The camera spacing, the height and the optics are properties of the unit, not
of the board: another board does not change them.
"""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from flopshot.calibration.board import BoardSpec, read_board
from flopshot.calibration.result import OPTICS_STATES
from flopshot.calibration.solve import DEFAULT_BASELINE_M
from flopshot.core.board_capture import HEIGHT_MAX_M, HEIGHT_MIN_M, SPACING_MAX_M, SPACING_MIN_M

log = logging.getLogger(__name__)

FILE_KEY = "calibration_board/file"
SQUARE_KEY = "calibration_board/square_mm"
MARKER_KEY = "calibration_board/marker_mm"
SPACING_KEY = "camera_calibration/camera_spacing_mm"
HEIGHT_KEY = "camera_calibration/camera_height_mm"
OPTICS_KEY = "camera_calibration/optics"
FILTERS_KEY = "camera_calibration/ir_filters_installed"
FOCUS_KEY = "camera_calibration/focus_locked"

#: The expected distance between the cameras (mm): the default, and the range of the core.
SPACING_MM = DEFAULT_BASELINE_M * 1000.0
SPACING_MIN_MM, SPACING_MAX_MM = SPACING_MIN_M * 1000.0, SPACING_MAX_M * 1000.0
#: The height of the cameras above the mat (mm): the range of the core. 0: not known.
HEIGHT_MIN_MM, HEIGHT_MAX_MM = HEIGHT_MIN_M * 1000.0, HEIGHT_MAX_M * 1000.0

NO_BOARD_TEXT = "No board is selected."
#: Why a kept board is not valid.
GONE_TEXT = "the file is not there any more (moved, renamed or deleted)"
NOT_READ_TEXT = "the app cannot read the file"
WRONG_TEXT = "its values are wrong"
#: The file is good, and the measured sizes are not possible.
SIZES_TEXT = (
    "The sizes of the board are wrong: square {square:.3f} mm, marker {marker:.3f} mm. The marker "
    "must be more than 0 mm and less than the square. Correct the measured sizes."
)
#: Where the user gives the values.
WHERE_TEXT = "Give the board on the page Camera calibration, field Board, with its measured sizes."


class WrongSizesError(ValueError):
    """The board file is good, but not together with the measured sizes."""


@dataclass(frozen=True, slots=True)
class BoardValues:
    """``square_mm``, ``marker_mm``: the measured sizes, or 0: the sizes of the file."""

    path: str = ""
    square_mm: float = 0.0
    marker_mm: float = 0.0

    @property
    def name(self) -> str:
        """The name of the file. The windows never show the folder: it can have personal data."""
        return Path(self.path).name

    def board(self) -> BoardSpec:
        """The board with its measured sizes. Raises ``WrongSizesError`` for the sizes, and another
        ``ValueError`` or ``OSError`` for the file."""
        spec = read_board(Path(self.path))
        changes = {}
        if self.square_mm > 0:
            changes["square_m"] = self.square_mm / 1000.0
        if self.marker_mm > 0:
            changes["marker_m"] = self.marker_mm / 1000.0
        try:
            return replace(spec, **changes) if changes else spec
        except ValueError as exc:
            sizes = {"square_m": spec.square_m, "marker_m": spec.marker_m, **changes}
            raise WrongSizesError(
                SIZES_TEXT.format(
                    square=sizes["square_m"] * 1000.0, marker=sizes["marker_m"] * 1000.0
                )
            ) from exc


def _size(value: Any) -> float:
    try:
        number = float(str(value))
    except ValueError:
        return 0.0
    return number if 0.0 < number <= 200.0 else 0.0


def load_board_values(store: Any) -> BoardValues:
    if store is None:
        return BoardValues()
    path = str(store.value(FILE_KEY) or "").strip()
    return BoardValues(path, _size(store.value(SQUARE_KEY)), _size(store.value(MARKER_KEY)))


def save_board_values(store: Any, values: BoardValues) -> None:
    if store is None or load_board_values(store) == values:
        return
    store.setValue(FILE_KEY, values.path)
    store.setValue(SQUARE_KEY, values.square_mm)
    store.setValue(MARKER_KEY, values.marker_mm)
    store.sync()


def load_spacing_mm(store: Any) -> float:
    """The kept camera spacing (mm). The default without a value or with one that is not valid."""
    value = None if store is None else store.value(SPACING_KEY)
    if value is None:
        return SPACING_MM
    try:
        number = float(str(value))
    except ValueError:
        number = math.nan
    if SPACING_MIN_MM <= number <= SPACING_MAX_MM:
        return number
    log.warning("the kept camera spacing is not valid: %r", value)
    return SPACING_MM


def save_spacing_mm(store: Any, spacing_mm: float) -> None:
    if store is None or load_spacing_mm(store) == spacing_mm:
        return
    store.setValue(SPACING_KEY, spacing_mm)
    store.sync()


def valid_height_mm(height_mm: float) -> float:
    """The height if the core accepts it, else 0: not known."""
    return height_mm if HEIGHT_MIN_MM <= height_mm <= HEIGHT_MAX_MM else 0.0


def load_height_mm(store: Any) -> float:
    """The kept height of the cameras above the mat (mm), or 0: not known."""
    value = None if store is None else store.value(HEIGHT_KEY)
    try:
        return valid_height_mm(float(str(value or 0)))
    except ValueError:
        log.warning("the kept height of the cameras is not valid: %r", value)
        return 0.0


def save_height_mm(store: Any, height_mm: float) -> None:
    if store is None or load_height_mm(store) == height_mm:
        return
    store.setValue(HEIGHT_KEY, height_mm)
    store.sync()


@dataclass(frozen=True, slots=True)
class OpticsValues:
    """The list "Optics" and its two marks, as the user gave them."""

    state: str = "provisional"
    filters: bool = False
    focus: bool = False


def load_optics(store: Any) -> OpticsValues | None:
    """The kept optics, or None: the app keeps none, or a state that is not known. A mark that is
    not valid is not set: the user must then give it again."""
    state = None if store is None else store.value(OPTICS_KEY)
    if state is None:
        return None
    if state not in OPTICS_STATES:
        log.warning("the kept state of the optics is not valid: %r", state)
        return None

    def mark(key: str) -> bool:
        return str(store.value(key)).lower() == "true"

    return OpticsValues(state, mark(FILTERS_KEY), mark(FOCUS_KEY))


def save_optics(store: Any, values: OpticsValues) -> None:
    if store is None or load_optics(store) == values:
        return
    store.setValue(OPTICS_KEY, values.state)
    store.setValue(FILTERS_KEY, values.filters)
    store.setValue(FOCUS_KEY, values.focus)
    store.sync()


def sizes_text(values: BoardValues, board: BoardSpec) -> str:
    """The board for the user, for example "board.json: 11 x 9 squares, ..."."""

    def size(name: str, metres: float, measured: float) -> str:
        return f"{name} {metres * 1000:.3f} mm ({'measured' if measured else 'as the file'})"

    return (
        f"{values.name}: {board.cols} x {board.rows} squares, {board.dictionary}, "
        f"{size('square', board.square_m, values.square_mm)}, "
        f"{size('marker', board.marker_m, values.marker_mm)}."
    )


class KeptBoard:
    """The kept board for a page. ``look`` reads the file only when the values or the file
    changed, and again after a failure to read it: another program possibly had the file open."""

    def __init__(self, store: Any) -> None:
        self.store = store
        self.board: BoardSpec | None = None
        self.text = NO_BOARD_TEXT  # the sizes, or why there is no board
        self._seen: Any = None

    def look(self) -> None:
        values = load_board_values(self.store)
        try:
            stat = os.stat(values.path) if values.path else None
            key: Any = (values, stat and (stat.st_mtime_ns, stat.st_size))
        except FileNotFoundError:
            key = (values, GONE_TEXT)
        except OSError:
            key = (values, NOT_READ_TEXT)
        if key == self._seen:
            return
        self._seen, self.board = key, None
        if not values.path:
            self.text = NO_BOARD_TEXT
            return
        try:
            self.board = values.board()
            self.text = sizes_text(values, self.board)
        except (OSError, ValueError) as exc:
            why = key[1] if isinstance(key[1], str) else WRONG_TEXT
            if why == WRONG_TEXT and isinstance(exc.__cause__, OSError):  # ``read_board``
                why, self._seen = NOT_READ_TEXT, None
            text = f"The board {values.name} is not valid: {why}."
            if isinstance(exc, WrongSizesError):
                text = str(exc)
            if text != self.text:  # one line, not one for each look
                log.warning("the kept board is not valid: %s", exc)
            self.text = text
