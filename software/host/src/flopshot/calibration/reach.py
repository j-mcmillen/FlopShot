"""The parts of the image that a board on the mat can reach (issue #679; software/docs/
calibration.md section 6.1, row "Coverage").

The cameras look level, a few centimetres above the mat. Near the unit the lowest corners of a
board that stands on the mat are still above the bottom of the image: no position of the board
puts a corner there. The coverage rule does not ask for these cells.
"""

from __future__ import annotations

import numpy as np

from flopshot.calibration.board import BoardSpec

#: The nominal focal length of the design (4 mm lens, 3 micrometre pixels). The coverage rule uses
#: the nominal lens, not the solved one: the region is then known before the pictures, and the
#: guidance and the calculation ask for the same cells.
NOMINAL_FOCAL_PX = 1333.3
#: The margin of the board of the bench (m), for a caller without a board: one square of 24 mm and
#: the white border of 7 mm. ``board_margin_m`` gives the value of a board.
BOARD_MARGIN_M = 0.031
#: The smallest distance (m) of a usual target of the app (``board_target.COVER_BAND_M``). A target
#: in the lower part of the image permits 0.30 m, but the rule does not ask for a cell that only
#: such a near board gets.
MIN_DISTANCE_M = 0.4
#: A cell is required only if the nominal lens puts corners this far below its top row (px). The
#: real lenses of 1 January 2027 have their centre up to 48 px above the centre of the image, and
#: their distortion moves a point near the lower corners up by 20 px to 25 px; 12 px are the margin
#: of a target in a cell. Without it, the unit of enclosure version 2 (120 mm above the mat) asks
#: for the lowest cells, and the board cannot get there (issue #693).
REACH_MARGIN_PX = 85.0


def board_margin_m(spec: BoardSpec) -> float:
    """The distance from the lower edge of the board to its lowest corners (m): one square and the
    white border."""
    return spec.square_m + spec.margin_m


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
    board_margin_m) / min_distance_m - REACH_MARGIN_PX``: the lowest image row that a corner of a
    board on the mat can have at the distance ``min_distance_m``, with the margin for the
    lens. ``board_margin_m``: the function with this name
    gives it for a board. The image must be upright and the camera level.
    """
    cols, rows = grid
    if camera_height_m is None:
        return np.ones((rows, cols), dtype=bool)
    lowest = principal_row + focal_px * (camera_height_m - board_margin_m) / min_distance_m
    top = np.arange(rows) * (size[1] / rows)
    return np.repeat((top <= lowest - REACH_MARGIN_PX)[:, None], cols, axis=1)


def reach_distance_m(
    top_row: float, size: tuple[int, int], camera_height_m: float | None, board_margin_m: float
) -> float:
    """The largest distance (m) at which a board on the mat has corners in a cell with this top row
    (the nominal lens, with ``REACH_MARGIN_PX``). Infinite if each distance is good."""
    below = top_row + REACH_MARGIN_PX - (size[1] - 1) / 2.0
    if camera_height_m is None or below <= 0.0:
        return float("inf")
    return NOMINAL_FOCAL_PX * (camera_height_m - board_margin_m) / below


def corner_cells(required: np.ndarray) -> list[tuple[int, int]]:
    """The corners (row, column) of the part of the image that the coverage rule asks for: each of
    them must have corners of the board. Without a camera height: the four corners of the image."""
    rows, cols = np.flatnonzero(required.any(axis=1)), np.flatnonzero(required.any(axis=0))
    if rows.size == 0:
        return []
    return sorted({(int(r), int(c)) for r in (rows[0], rows[-1]) for c in (cols[0], cols[-1])})


def coverage_cells(
    size: tuple[int, int],
    grid: tuple[int, int],
    camera_height_m: float | None,
    board: BoardSpec | None = None,
) -> tuple[np.ndarray, list[tuple[int, int]]]:
    """The region of the coverage rule, for the guidance and for the calculation: the required
    cells (``required_cells`` with the nominal lens, the principal point at the centre of the image
    and the margin of ``board``; None: the board of the bench), and the cells (row, column) that
    must each have corners (``corner_cells``)."""
    required = required_cells(
        size,
        grid,
        focal_px=NOMINAL_FOCAL_PX,
        principal_row=(size[1] - 1) / 2.0,
        camera_height_m=camera_height_m,
        board_margin_m=BOARD_MARGIN_M if board is None else board_margin_m(board),
    )
    return required, corner_cells(required)
