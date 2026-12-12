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
        if data.get("kind", "charuco") != "charuco":
            raise ValueError(f"not a ChArUco board: {data.get('kind')!r}")
        return cls(
            cols=int(data["cols"]),
            rows=int(data["rows"]),
            square_m=float(data["square_m"]),
            marker_m=float(data["marker_m"]),
            dictionary=str(data["dictionary"]),
            legacy=bool(data.get("legacy", False)),
            margin_m=float(data.get("margin_m", 0.0)),
        )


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


def board_svg(spec: BoardSpec) -> str:
    """The board as an SVG document at the exact scale: 1 user unit = 1 mm (``width`` and
    ``height`` in mm). The black areas are rectangles: the black squares and the black cells of
    each marker."""
    pattern = board_pattern(spec)
    w_m, h_m = spec.outer_size_m
    mm = 1000.0

    def f(v: float) -> str:
        return f"{v:.4f}".rstrip("0").rstrip(".")

    rects: list[str] = []
    off = spec.margin_m
    for row in range(spec.rows):
        for col in range(spec.cols):
            if pattern.square_marker[row, col] < 0:
                rects.append(
                    f'<rect x="{f((off + col * spec.square_m) * mm)}" '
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
                        f'<rect x="{f((off + x0 + u * cell) * mm)}" '
                        f'y="{f((off + y0 + v * cell) * mm)}" '
                        f'width="{f(cell * mm)}" height="{f(cell * mm)}"/>'
                    )
    body = "\n".join(rects)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{f(w_m * mm)}mm" '
        f'height="{f(h_m * mm)}mm" viewBox="0 0 {f(w_m * mm)} {f(h_m * mm)}" '
        'shape-rendering="crispEdges">\n'
        f"<desc>FlopShot ChArUco board: {board_text_line(spec)}</desc>\n"
        f'<rect x="0" y="0" width="{f(w_m * mm)}" height="{f(h_m * mm)}" fill="white"/>\n'
        f'<g fill="black" stroke="none">\n{body}\n</g>\n</svg>\n'
    )


def board_text_line(spec: BoardSpec) -> str:
    w, h = spec.outer_size_m
    return (
        f"{spec.cols} x {spec.rows} squares of {spec.square_m * 1000:g} mm, markers of "
        f"{spec.marker_m * 1000:g} mm ({spec.dictionary}), legacy pattern "
        f"{'yes' if spec.legacy else 'no'}, border {spec.margin_m * 1000:g} mm, "
        f"{w * 1000:g} mm x {h * 1000:g} mm"
    )


def write_board(spec: BoardSpec, folder: Path, *, px_per_mm: float = 10.0) -> dict[str, Path]:
    """Write ``board.png``, ``board.svg`` and ``board.json`` into ``folder``. Returns the paths.

    The PNG has ``px_per_mm`` pixels for each millimetre and the same value as its resolution
    (``dpi`` in the text of ``board.json``). The SVG has the exact size in millimetres.
    """
    from flopshot.storage.fileio import json_text, write_text_durable

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    png = folder / "board.png"
    ok, data = cv2.imencode(".png", board_image(spec, px_per_mm))
    if not ok:
        raise OSError("the board image could not be encoded")
    png.write_bytes(data.tobytes())
    svg = folder / "board.svg"
    write_text_durable(svg, board_svg(spec))
    text = folder / "board.json"
    w, h = spec.outer_size_m
    write_text_durable(
        text,
        json_text(
            {
                "format": "flopshot-charuco-board",
                "format_version": 1,
                "board": spec.json(),
                "corners": spec.corners_count,
                "markers": (spec.cols * spec.rows) // 2,
                "outer_size_mm": [round(w * 1000, 4), round(h * 1000, 4)],
                "png_px_per_mm": px_per_mm,
                "png_dpi": round(px_per_mm * 25.4, 3),
                "description": board_text_line(spec),
                "note": (
                    "The board frame of OpenCV: origin at the outer corner of the squares at "
                    "the top left (inside the border), x to the right, y down. Measure the "
                    "printed board and give the measured square size and marker size to the "
                    "calibration (the scale of the calibration comes only from these numbers)."
                ),
            }
        ),
    )
    return {"png": png, "svg": svg, "json": text}


def read_board(path: Path) -> BoardSpec:
    """A board from ``board.json`` (``write_board``) or from a file with only the numbers."""
    import json

    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return BoardSpec.from_json(data.get("board", data))
