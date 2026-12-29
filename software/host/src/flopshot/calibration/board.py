"""The calibration target: a ChArUco board (task V3-T1, issue #75; software/docs/calibration.md
section 3).

Owner decision of 11 December 2026: the target is a ChArUco board that the owner makes with a
3D printer (flat and rigid). Its size is not known yet, thus each number is a parameter
(``BoardSpec``). A ChArUco board is a chessboard with an ArUco marker in each white square.
Each inner corner of the chessboard has an identifier, thus a part of the board is
sufficient: the two cameras often see different parts of it.

Board frame (the frame of OpenCV ``cv2.aruco.CharucoBoard``): the origin is the outer corner
of the board at the top left of the printed image, +x to the right along a row, +y down to
the next row, +z into the board (out of its back). Metres. The inner corners are at
``(i * square_m, j * square_m, 0)`` for ``i`` = 1 .. ``cols`` - 1 and ``j`` = 1 .. ``rows``
- 1; corner number ``k`` is ``(j - 1) * (cols - 1) + (i - 1)`` (the identifier of OpenCV).

``legacy``: the flag ``setLegacyPattern`` of OpenCV. It changes the board only when ``rows`` is
an even number: OpenCV before version 4.6 started such a board with a white square at the top
left. A board with an odd number of rows (the default) is the same with each flag.

``write_board`` writes the board as a PNG image, as an SVG file at the exact scale (1 SVG unit
= 1 mm) and as the text of its numbers (``board.json``), so that a printer or a 3D model can
make the board from the definition of the tool.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import cv2
import numpy as np

#: The ArUco dictionaries that the tool accepts (the predefined dictionaries of OpenCV).
DICTIONARIES: dict[str, int] = {
    name: int(getattr(cv2.aruco, name))
    for name in dir(cv2.aruco)
    if name.startswith("DICT_") and isinstance(getattr(cv2.aruco, name), int)
}


@dataclass(frozen=True, slots=True)
class BoardSpec:
    """The numbers of one ChArUco board (see the module text).

    ``cols`` x ``rows`` squares of ``square_m``; a marker of ``marker_m`` in each white
    square; ``dictionary`` is the name of a predefined ArUco dictionary of OpenCV;
    ``margin_m`` is the white border around the squares (it is not part of the pattern of
    OpenCV, but a white border helps the detection of the outer markers).
    """

    cols: int = 11
    rows: int = 9
    square_m: float = 0.018
    marker_m: float = 0.013
    dictionary: str = "DICT_4X4_50"
    legacy: bool = False
    margin_m: float = 0.005

    def __post_init__(self) -> None:
        if self.cols < 3 or self.rows < 3:
            raise ValueError("a ChArUco board needs 3 x 3 squares or more")
        if not (math.isfinite(self.square_m) and self.square_m > 0):
            raise ValueError("square_m must be a positive number")
        if not (math.isfinite(self.marker_m) and 0 < self.marker_m < self.square_m):
            raise ValueError("marker_m must be more than 0 and less than square_m")
        if not (math.isfinite(self.margin_m) and self.margin_m >= 0):
            raise ValueError("margin_m must be 0 or more")
        if self.dictionary not in DICTIONARIES:
            raise ValueError(f"unknown ArUco dictionary {self.dictionary!r}")
        markers = (self.cols * self.rows) // 2
        dictionary = cv2.aruco.getPredefinedDictionary(DICTIONARIES[self.dictionary])
        size = dictionary.bytesList.shape[0]
        if markers > size:
            raise ValueError(
                f"the board needs {markers} markers, the dictionary {self.dictionary} has {size}"
            )

    # ------------------------------------------------------------------ numbers

    @property
    def corners_count(self) -> int:
        """The number of inner corners (the calibration points)."""
        return (self.cols - 1) * (self.rows - 1)

    @property
    def size_m(self) -> tuple[float, float]:
        """Width and height of the pattern, without the margin."""
        return self.cols * self.square_m, self.rows * self.square_m

    @property
    def outer_size_m(self) -> tuple[float, float]:
        """Width and height of the board with the margin."""
        w, h = self.size_m
        return w + 2 * self.margin_m, h + 2 * self.margin_m

    def corner_points_m(self) -> np.ndarray:
        """The inner corners ``(N, 3)`` in the board frame, in the order of their identifiers."""
        ys, xs = np.mgrid[1 : self.rows, 1 : self.cols]
        pts = np.stack([xs.ravel(), ys.ravel(), np.zeros(xs.size)], axis=1)
        return pts.astype(np.float64) * self.square_m

    def same_layout(self, other: BoardSpec) -> bool:
        """If ``other`` is the same printed pattern, possibly with other (measured) sizes. The
        corners in a picture then have the same identifiers."""

        def layout(b: BoardSpec) -> tuple[Any, ...]:
            return b.cols, b.rows, b.dictionary, b.legacy and b.rows % 2 == 0

        return layout(self) == layout(other)

    def scaled(self, factor: float) -> BoardSpec:
        """The same board with all lengths multiplied by ``factor`` (a test of a wrong size)."""
        return replace(
            self,
            square_m=self.square_m * factor,
            marker_m=self.marker_m * factor,
            margin_m=self.margin_m * factor,
        )

    # ------------------------------------------------------------------ text

    def json(self) -> dict[str, Any]:
        return {
            "kind": "charuco",
            "cols": self.cols,
            "rows": self.rows,
            "square_m": self.square_m,
            "marker_m": self.marker_m,
            "dictionary": self.dictionary,
            "legacy": self.legacy,
            "margin_m": self.margin_m,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> BoardSpec:
        """The board from its numbers. Raises ``ValueError`` (with the name of the field) for
        numbers that are missing or not valid."""
        if not isinstance(data, dict):
            raise ValueError(f"the board must be an object with its numbers, not {data!r}")
        if data.get("kind", "charuco") != "charuco":
            raise ValueError(f"not a ChArUco board: {data.get('kind')!r}")
        missing = [
            k for k in ("cols", "rows", "square_m", "marker_m", "dictionary") if k not in data
        ]
        if missing:
            raise ValueError("the board has no " + ", ".join(missing))
        try:
            return cls(
                cols=_whole(data["cols"], "cols"),
                rows=_whole(data["rows"], "rows"),
                square_m=float(data["square_m"]),
                marker_m=float(data["marker_m"]),
                dictionary=str(data["dictionary"]),
                legacy=bool(data.get("legacy", False)),
                margin_m=float(data.get("margin_m", 0.0)),
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(f"the board numbers are not valid: {exc}") from exc


def _whole(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float) or value != int(value):
        raise ValueError(f"{name} must be a whole number, not {value!r}")
    return int(value)


#: The default board (first value, a decision for the owner): 11 x 9 squares of 18 mm, markers
#: of 13 mm from DICT_4X4_50 (49 markers of 50), a white border of 5 mm: 208 mm x 172 mm, it
#: fits the bed of a usual 3D printer (220 mm). 80 corners. A marker cell is 2.17 mm: 3.6 px at
#: 0.8 m with the nominal lens. 9 rows: the legacy flag of OpenCV does not change the board.
#: With the plan of 24 pictures of software/docs/calibration.md section 4 it gives a
#: calibration well inside the limits; a board of 10 x 7 squares of 20 mm (54 corners) gave a
#: 2 times larger uncertainty of the focal length (software/docs/calibration.md section 9).
DEFAULT_BOARD = BoardSpec()

_BOARDS: dict[BoardSpec, Any] = {}


def cv_dictionary(spec: BoardSpec) -> Any:
    return cv2.aruco.getPredefinedDictionary(DICTIONARIES[spec.dictionary])


def cv_board(spec: BoardSpec) -> Any:
    """The ``cv2.aruco.CharucoBoard`` of the spec (kept for later calls)."""
    board = _BOARDS.get(spec)
    if board is None:
        board = cv2.aruco.CharucoBoard(
            (spec.cols, spec.rows), spec.square_m, spec.marker_m, cv_dictionary(spec)
        )
        board.setLegacyPattern(bool(spec.legacy))
        _BOARDS[spec] = board
    return board


@dataclass(frozen=True, slots=True, eq=False)
class BoardPattern:
    """The black and white areas of the board, exactly as OpenCV defines them.

    ``dark(x, y)`` is True where the board is black (points in the board frame, metres). The
    synthetic target (``flopshot.synth.objects.target.Charuco``) and the SVG writer use it.
    """

    spec: BoardSpec
    #: The top-left corner (x, y) of each marker, metres.
    marker_origin_m: np.ndarray
    #: The bits of each marker with its black border, ``(M, n + 2, n + 2)``, 1 = white.
    marker_cells: np.ndarray
    #: For each square (row, col): the index of its marker, or -1 (a black square).
    square_marker: np.ndarray

    def dark(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        s = self.spec
        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        col = np.floor(x / s.square_m).astype(np.int64)
        row = np.floor(y / s.square_m).astype(np.int64)
        inside = (col >= 0) & (col < s.cols) & (row >= 0) & (row < s.rows)
        out = np.zeros(x.shape, dtype=bool)
        if not np.any(inside):
            return out
        m = np.full(x.shape, -1, dtype=np.int64)
        m[inside] = self.square_marker[row[inside], col[inside]]
        out[inside & (m < 0)] = True  # a black square
        sel = inside & (m >= 0)
        if np.any(sel):
            k = m[sel]
            n = self.marker_cells.shape[1]
            cell = s.marker_m / n
            u = (x[sel] - self.marker_origin_m[k, 0]) / cell
            v = (y[sel] - self.marker_origin_m[k, 1]) / cell
            iu = np.floor(u).astype(np.int64)
            iv = np.floor(v).astype(np.int64)
            in_marker = (iu >= 0) & (iu < n) & (iv >= 0) & (iv < n)
            black = np.zeros(k.shape, dtype=bool)
            black[in_marker] = self.marker_cells[k[in_marker], iv[in_marker], iu[in_marker]] == 0
            out[sel] = black
        return out


_PATTERNS: dict[BoardSpec, BoardPattern] = {}


def board_pattern(spec: BoardSpec) -> BoardPattern:
    """The ``BoardPattern`` of a spec, from the board object of OpenCV (marker places, ids and
    bits), so that the synthetic board is the board that ``cv2.aruco`` detects."""
    pattern = _PATTERNS.get(spec)
    if pattern is not None:
        return pattern
    board = cv_board(spec)
    dictionary = cv_dictionary(spec)
    n = int(dictionary.markerSize)
    ids = np.asarray(board.getIds()).reshape(-1)
    obj = [np.asarray(p, dtype=np.float64).reshape(4, 3) for p in board.getObjPoints()]
    origin = np.array([[p[:, 0].min(), p[:, 1].min()] for p in obj])
    cells = np.zeros((len(ids), n + 2, n + 2), dtype=np.uint8)
    for k, marker_id in enumerate(ids):
        bits = cv2.aruco.Dictionary.getBitsFromByteList(
            dictionary.bytesList[int(marker_id) : int(marker_id) + 1], n
        )
        cells[k, 1 : n + 1, 1 : n + 1] = np.asarray(bits, dtype=np.uint8)
    square_marker = np.full((spec.rows, spec.cols), -1, dtype=np.int64)
    for k, p in enumerate(obj):
        cx = float(p[:, 0].mean())
        cy = float(p[:, 1].mean())
        square_marker[int(cy // spec.square_m), int(cx // spec.square_m)] = k
    pattern = BoardPattern(spec, origin, cells, square_marker)
    _PATTERNS[spec] = pattern
    return pattern


# ---------------------------------------------------------------------------- files


def board_image(spec: BoardSpec, px_per_mm: float = 10.0) -> np.ndarray:
    """The board with its margin as an 8-bit grey image, ``px_per_mm`` pixels for each
    millimetre (sampled at the pixel centres of ``dark``, 4 x 4 samples for each pixel)."""
    w_m, h_m = spec.outer_size_m
    w = round(w_m * 1000 * px_per_mm)
    h = round(h_m * 1000 * px_per_mm)
    pattern = board_pattern(spec)
    ss = 4
    out = np.zeros((h, w), dtype=np.float64)
    step = 1.0 / (px_per_mm * 1000.0)
    xs0 = (np.arange(w) * step) - spec.margin_m
    ys0 = (np.arange(h) * step) - spec.margin_m
    for sy in range(ss):
        for sx in range(ss):
            gx, gy = np.meshgrid(xs0 + (sx + 0.5) * step / ss, ys0 + (sy + 0.5) * step / ss)
            out += np.where(pattern.dark(gx, gy), 0.0, 255.0)
    return np.clip(np.rint(out / (ss * ss)), 0, 255).astype(np.uint8)


#: The height of the label strip under the board (the text of the board numbers), metres.
LABEL_M = 0.008
#: A marker cell (the marker side divided by its bits and its border) smaller than this cannot
#: be printed well with a 0.4 mm nozzle (2.5 lines): the board command refuses it. Proposed
#: value (decision for the owner).
MIN_PRINT_CELL_M = 0.001
#: A marker cell smaller than this is less than 2.5 px at 0.8 m with the nominal lens (1333 px):
#: the detection of the markers at the far distances is not certain. The board command gives a
#: warning. Proposed value (decision for the owner).
WARN_CELL_M = 0.0015
#: The print bed of the board command when ``--bed-mm`` is not given (a usual 3D printer).
DEFAULT_BED_MM: tuple[float, float] = (220.0, 220.0)
#: The PNG resolution limits of the board command (pixels for each mm). Below 1: a marker cell
#: is less than 3 px for the default board; above 20 the image needs too much memory.
MIN_PX_PER_MM = 1.0
MAX_PX_PER_MM = 20.0


def marker_cell_m(spec: BoardSpec) -> float:
    """The side of one cell of a marker (its bits and its black border), metres."""
    n = int(cv_dictionary(spec).markerSize) + 2
    return spec.marker_m / n


def sheet_size_m(
    spec: BoardSpec, *, grip_m: float = 0.0, label: bool = True
) -> tuple[float, float]:
    """The size of the printed sheet: the board with its border, a white grip area of
    ``grip_m`` at the left and at the right (where the hands hold the board), and the label
    strip under the board."""
    w, h = spec.outer_size_m
    return w + 2 * grip_m, h + (LABEL_M if label else 0.0)


def board_problems(
    spec: BoardSpec,
    *,
    grip_m: float = 0.0,
    label: bool = True,
    bed_mm: tuple[float, float] | None = DEFAULT_BED_MM,
    px_per_mm: float | None = None,
) -> tuple[list[str], list[str]]:
    """The problems of a board for the tool: ``(errors, warnings)``. An error: the tool cannot
    use the board (fewer corners than the detection needs, a marker that cannot be printed, a
    PNG resolution out of the limits). A warning: the board is larger than the print bed, or
    the markers are small for the far distances."""
    from flopshot.calibration.detect import DEFAULT_DETECT

    errors: list[str] = []
    warnings: list[str] = []
    need = DEFAULT_DETECT.min_corners
    if spec.corners_count < need:
        errors.append(
            f"the board has {spec.corners_count} inner corners: the detection needs {need} or "
            "more in each picture (use more squares)"
        )
    cell = marker_cell_m(spec)
    if cell < MIN_PRINT_CELL_M:
        errors.append(
            f"a marker cell is {cell * 1000:.2f} mm: less than {MIN_PRINT_CELL_M * 1000:g} mm "
            "cannot be printed well (use larger markers or a dictionary with fewer bits)"
        )
    elif cell < WARN_CELL_M:
        px = 1333.3 * cell / 0.8
        warnings.append(
            f"a marker cell is {cell * 1000:.2f} mm ({px:.1f} px at 0.8 m): the detection at "
            "the far distances is not certain"
        )
    if px_per_mm is not None:
        if not (math.isfinite(px_per_mm) and MIN_PX_PER_MM <= px_per_mm <= MAX_PX_PER_MM):
            errors.append(
                f"--px-per-mm {px_per_mm:g}: it must be {MIN_PX_PER_MM:g} to {MAX_PX_PER_MM:g}"
            )
        elif cell * 1000 * px_per_mm < 3.0:
            errors.append(
                f"--px-per-mm {px_per_mm:g} gives {cell * 1000 * px_per_mm:.1f} px for a marker "
                f"cell: it must be 3 px or more ({3.0 / (cell * 1000):.2f} or more)"
            )
    if bed_mm is not None:
        w, h = (v * 1000 for v in sheet_size_m(spec, grip_m=grip_m, label=label))
        bw, bh = bed_mm
        if not ((w <= bw and h <= bh) or (w <= bh and h <= bw)):
            warnings.append(
                f"the sheet is {w:g} mm x {h:g} mm: larger than the print bed of {bw:g} mm x "
                f"{bh:g} mm"
            )
    return errors, warnings


def board_label(spec: BoardSpec) -> str:
    """The text of the label under the board: the numbers that the solve command needs."""
    return (
        f"FlopShot ChArUco {spec.cols} x {spec.rows}, square {spec.square_m * 1000:g} mm, "
        f"marker {spec.marker_m * 1000:g} mm, {spec.dictionary}, legacy "
        f"{'yes' if spec.legacy else 'no'}"
    )


def sheet_image(
    spec: BoardSpec, px_per_mm: float = 10.0, *, grip_m: float = 0.0, label: bool = True
) -> np.ndarray:
    """The printed sheet as an 8-bit grey image: ``board_image`` with the grip areas at the
    left and at the right and the label strip under it (``sheet_size_m``)."""
    board = board_image(spec, px_per_mm)
    grip = round(grip_m * 1000 * px_per_mm)
    strip = round(LABEL_M * 1000 * px_per_mm) if label else 0
    h, w = board.shape
    out = np.full((h + strip, w + 2 * grip), 255, dtype=np.uint8)
    out[:h, grip : grip + w] = board
    if label:
        text = board_label(spec)
        font = cv2.FONT_HERSHEY_SIMPLEX
        (tw, th), _ = cv2.getTextSize(text, font, 1.0, 1)
        scale = min(3.0 * px_per_mm / th, 0.95 * out.shape[1] / tw)
        thick = max(1, round(0.25 * px_per_mm))
        (tw, th), _ = cv2.getTextSize(text, font, scale, thick)
        x = max(0, (out.shape[1] - tw) // 2)
        y = h + (strip + th) // 2
        cv2.putText(out, text, (x, y), font, scale, 0, thick, cv2.LINE_AA)
    return out


def board_svg(spec: BoardSpec, *, grip_m: float = 0.0, label: bool = False) -> str:
    """The board as an SVG document at the exact scale: 1 user unit = 1 mm (``width`` and
    ``height`` in mm). The black areas are rectangles: the black squares and the black cells of
    each marker. ``grip_m`` and ``label``: the sheet of ``sheet_size_m`` (the label is a text
    element under the board)."""
    pattern = board_pattern(spec)
    w_m, h_m = sheet_size_m(spec, grip_m=grip_m, label=label)
    mm = 1000.0

    def f(v: float) -> str:
        return f"{v:.4f}".rstrip("0").rstrip(".")

    rects: list[str] = []
    off_x = grip_m + spec.margin_m
    off = spec.margin_m
    for row in range(spec.rows):
        for col in range(spec.cols):
            if pattern.square_marker[row, col] < 0:
                rects.append(
                    f'<rect x="{f((off_x + col * spec.square_m) * mm)}" '
                    f'y="{f((off + row * spec.square_m) * mm)}" '
                    f'width="{f(spec.square_m * mm)}" height="{f(spec.square_m * mm)}"/>'
                )
    n = pattern.marker_cells.shape[1]
    cell = spec.marker_m / n
    for k in range(pattern.marker_cells.shape[0]):
        x0, y0 = pattern.marker_origin_m[k]
        for v in range(n):
            for u in range(n):
                if pattern.marker_cells[k, v, u] == 0:
                    rects.append(
                        f'<rect x="{f((off_x + x0 + u * cell) * mm)}" '
                        f'y="{f((off + y0 + v * cell) * mm)}" '
                        f'width="{f(cell * mm)}" height="{f(cell * mm)}"/>'
                    )
    body = "\n".join(rects)
    text = ""
    if label:
        words = board_label(spec)
        size = min(3.0, 0.95 * w_m * mm / (0.55 * len(words)))
        y = spec.outer_size_m[1] * mm + (LABEL_M * mm + 0.7 * size) / 2
        text = (
            f'<text x="{f(w_m * mm / 2)}" y="{f(y)}" font-family="sans-serif" '
            f'font-size="{f(size)}" text-anchor="middle" fill="black">{words}</text>\n'
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{f(w_m * mm)}mm" '
        f'height="{f(h_m * mm)}mm" viewBox="0 0 {f(w_m * mm)} {f(h_m * mm)}" '
        'shape-rendering="crispEdges">\n'
        f"<desc>FlopShot ChArUco board: {board_text_line(spec)}</desc>\n"
        f'<rect x="0" y="0" width="{f(w_m * mm)}" height="{f(h_m * mm)}" fill="white"/>\n'
        f'<g fill="black" stroke="none">\n{body}\n</g>\n{text}</svg>\n'
    )


def board_text_line(spec: BoardSpec) -> str:
    w, h = spec.outer_size_m
    return (
        f"{spec.cols} x {spec.rows} squares of {spec.square_m * 1000:g} mm, markers of "
        f"{spec.marker_m * 1000:g} mm ({spec.dictionary}), legacy pattern "
        f"{'yes' if spec.legacy else 'no'}, border {spec.margin_m * 1000:g} mm, "
        f"{w * 1000:g} mm x {h * 1000:g} mm"
    )


def png_with_resolution(data: bytes, px_per_mm: float) -> bytes:
    """The PNG file ``data`` with a ``pHYs`` chunk: the resolution in pixels for each metre.
    A program that reads the chunk prints the image at its size."""
    import struct
    import zlib

    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError("not a PNG file")
    end = 8 + 8 + struct.unpack(">I", data[8:12])[0] + 4
    ppm = round(px_per_mm * 1000.0)
    body = b"pHYs" + struct.pack(">IIB", ppm, ppm, 1)
    chunk = struct.pack(">I", 9) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    return data[:end] + chunk + data[end:]


def write_board(
    spec: BoardSpec,
    folder: Path,
    *,
    px_per_mm: float = 10.0,
    grip_mm: float = 0.0,
    label: bool = True,
) -> dict[str, Path]:
    """Write ``board.png``, ``board.svg`` and ``board.json`` into ``folder``. Returns the paths.

    The files are the sheet of ``sheet_size_m``: the board with its border, a white grip area
    of ``grip_mm`` at the left and at the right, and (``label``) a strip under the board with
    the board numbers. The SVG has the exact size in millimetres. The PNG has ``px_per_mm``
    pixels for each millimetre and the same value in its resolution chunk (``pHYs``); a
    program that ignores the chunk prints it at another size. Raises ``ValueError`` for a
    board that the tool cannot use (``board_problems``).
    """
    from flopshot.storage.fileio import json_text, write_bytes_durable, write_text_durable

    grip_m = grip_mm / 1000.0
    if not (math.isfinite(grip_m) and grip_m >= 0):
        raise ValueError("the grip width must be 0 mm or more")
    errors, _ = board_problems(spec, grip_m=grip_m, label=label, bed_mm=None, px_per_mm=px_per_mm)
    if errors:
        raise ValueError("; ".join(errors))
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    png = folder / "board.png"
    ok, data = cv2.imencode(".png", sheet_image(spec, px_per_mm, grip_m=grip_m, label=label))
    if not ok:
        raise OSError("the board image could not be encoded")
    write_bytes_durable(png, png_with_resolution(data.tobytes(), px_per_mm))
    svg = folder / "board.svg"
    write_text_durable(svg, board_svg(spec, grip_m=grip_m, label=label))
    text = folder / "board.json"
    w, h = spec.outer_size_m
    sw, sh = sheet_size_m(spec, grip_m=grip_m, label=label)
    write_text_durable(
        text,
        json_text(
            {
                "format": "flopshot-charuco-board",
                "format_version": 1,
                "board": spec.json(),
                "corners": spec.corners_count,
                "markers": (spec.cols * spec.rows) // 2,
                "marker_cell_mm": round(marker_cell_m(spec) * 1000, 4),
                "outer_size_mm": [round(w * 1000, 4), round(h * 1000, 4)],
                "grip_mm": grip_mm,
                "label": label,
                "sheet_size_mm": [round(sw * 1000, 4), round(sh * 1000, 4)],
                "png_px_per_mm": px_per_mm,
                "png_dpi": round(px_per_mm * 25.4, 3),
                "description": board_text_line(spec),
                "note": (
                    "The board frame of OpenCV: origin at the outer corner of the squares at "
                    "the top left (inside the border), x to the right, y down. Only the SVG "
                    "has an exact scale; the PNG has its resolution in a pHYs chunk. Measure the "
                    "printed board and give the measured square size and marker size to the "
                    "calibration (the scale of the calibration comes only from these numbers)."
                ),
            }
        ),
    )
    return {"png": png, "svg": svg, "json": text}


def read_board(path: Path) -> BoardSpec:
    """A board from ``board.json`` (``write_board``) or from a file with only the numbers.
    Raises ``ValueError`` for a file that is not valid."""
    import json

    try:
        data = json.loads(Path(path).read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path} cannot be read as a board file: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a board file")
    try:
        return BoardSpec.from_json(data.get("board", data))
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc
