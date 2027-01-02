"""The parts of the image that a board on the mat can reach (issue #679; software/docs/
calibration.md section 6.1, row "Coverage").

The cameras look level, a few centimetres above the mat. Near the unit the lowest corners of a
board that stands on the mat are still above the bottom of the image: no position of the board
puts a corner there. The coverage rule does not ask for these cells.
"""

from __future__ import annotations

import numpy as np

#: The distance from the lower edge of the board to its lowest corners (m): one square of 24 mm
#: and the white border of 7 mm.
BOARD_MARGIN_M = 0.031
#: The smallest distance (m) at which the guidance asks for a board.
MIN_DISTANCE_M = 0.4


def required_cells(
    size: tuple[int, int],
    grid: tuple[int, int],
    *,
    focal_px: float,
    principal_row: float,
    camera_height_m: float | None,
    board_margin_m: float = BOARD_MARGIN_M,
    min_distance_m: float = MIN_DISTANCE_M,
) -> np.ndarray:
    """The cells of ``grid`` (columns, rows) over an image of ``size`` (width, height) in which
    the coverage rule asks for corners: a bool array (rows, cols).

    ``camera_height_m``: the height of the cameras above the mat; None: each cell is required. A
    cell is not required when its top row is below ``principal_row + focal_px * (camera_height_m -
    board_margin_m) / min_distance_m``: the lowest image row that a corner of a board on the mat
    can have at the distance ``min_distance_m``. The image must be upright and the camera level.
    """
    cols, rows = grid
    if camera_height_m is None:
        return np.ones((rows, cols), dtype=bool)
    lowest = principal_row + focal_px * (camera_height_m - board_margin_m) / min_distance_m
    top = np.arange(rows) * (size[1] / rows)
    return np.repeat((top <= lowest)[:, None], cols, axis=1)


def corner_cells(required: np.ndarray) -> set[tuple[int, int]]:
    """The corners (row, column) of the part of the image that the coverage rule asks for: each of
    them must have corners of the board. Without a camera height: the four corners of the image."""
    rows, cols = np.flatnonzero(required.any(axis=1)), np.flatnonzero(required.any(axis=0))
    if rows.size == 0:
        return set()
    return {(int(r), int(c)) for r in (rows[0], rows[-1]) for c in (cols[0], cols[-1])}
