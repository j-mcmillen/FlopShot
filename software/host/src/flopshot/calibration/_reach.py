"""The cells of the image that a board on the mat can get (issue #679). A copy of the contract of
``flopshot.calibration.reach``: ``guidance`` uses it only until that module is there."""

from __future__ import annotations

import numpy as np

#: The smallest distance of the board for the coverage (m).
MIN_DISTANCE_M = 0.4


def required_cells(
    size: tuple[int, int],
    grid: tuple[int, int],
    *,
    focal_px: float,
    principal_row: float,
    camera_height_m: float | None,
    board_margin_m: float = 0.031,
    min_distance_m: float = MIN_DISTANCE_M,
) -> np.ndarray:
    """True for each cell (rows, columns) that the coverage rule asks for. ``camera_height_m``: the
    height of the cameras above the mat, or None: all the cells. A cell is not required if its top
    row is below the lowest corner of a board on the mat at the smallest distance."""
    cols, rows = grid
    needed = np.ones((rows, cols), dtype=bool)
    if camera_height_m is not None:
        lowest = principal_row + focal_px * (camera_height_m - board_margin_m) / min_distance_m
        needed[np.arange(rows) * size[1] / rows > lowest] = False
    return needed
