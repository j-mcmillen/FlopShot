"""The text of the CSV files of the reports and of the data set export (dataset-export.md, section
6.9). ``flopshot-compare``, ``flopshot-compare-reference`` and the export use it.

- An empty cell is a value that is not known. A boolean is ``yes`` or ``no``.
- A number has 6 significant digits, except a controller time (``TIME_COLUMNS``).
- A text that a spreadsheet program can read as a formula gets a ``'`` (``stats.csv_cell``).

This module does not import a report module: ``flopshot.dataset`` imports it through ``export``, and
``python -m`` gives a warning for a module that its package imported.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Sequence
from typing import Any

from flopshot.dataset.stats import csv_cell


def fmt(v: float | None) -> str:
    """A number for a file: 6 significant digits, empty for None."""
    if v is None:
        return ""
    text = f"{v:.6g}"
    return "0" if text == "-0" else text


TIME_COLUMNS = frozenset(
    ("launch_us", "impact_us", "mic_us", "mic_impact_us", "radar_us", "first_flash_us")
)
"""The columns of a controller time. A controller time is large (the us since the start of
the controller: 3.6e9 after one hour), thus 6 significant digits are not sufficient. These
columns have the full value, with 0.1 us at most (``fmt_time``)."""


def fmt_time(v: float | None) -> str:
    """A controller time for a file: the value with one decimal, without a ``.0``."""
    if v is None:
        return ""
    text = f"{v:.1f}".removesuffix(".0")
    return "0" if text == "-0" else text


def _cell(name: str, v: Any) -> str:
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float) or v is None:
        return fmt_time(v) if name in TIME_COLUMNS else fmt(v)
    return str(csv_cell(v))


def csv_text(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    """The text of a CSV file with the rules of the module text."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    for row in rows:
        w.writerow([_cell(name, v) for name, v in zip(header, row, strict=True)])
    return buf.getvalue()
