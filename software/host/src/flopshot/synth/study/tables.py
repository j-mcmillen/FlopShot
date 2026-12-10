"""Result tables of the study: one CSV file for each table, and one markdown file with all the
tables (study only)."""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def _fmt(value: Any, spec: str | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        if math.isnan(value):
            return "-"
        if math.isinf(value):
            return "inf" if value > 0 else "-inf"
        return format(value, spec or ".4g")
    return str(value)


@dataclass(slots=True)
class Table:
    """A table with a name (the CSV file name), a title, a note, columns and rows.

    ``formats``: a format spec for each column in the markdown file (the CSV file keeps 6
    significant digits)."""

    name: str
    title: str
    columns: list[str]
    note: str = ""
    formats: dict[str, str] = field(default_factory=dict)
    rows: list[dict[str, Any]] = field(default_factory=list)
    markdown: bool = True

    def add(self, **row: Any) -> None:
        missing = set(self.columns) - set(row)
        if missing:
            raise KeyError(f"table {self.name}: missing columns {sorted(missing)}")
        self.rows.append(row)

    def write_csv(self, folder: Path) -> Path:
        path = folder / f"{self.name}.csv"
        with path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, lineterminator="\n")
            w.writerow(self.columns)
            for r in self.rows:
                w.writerow([_fmt(r[c], ".6g") for c in self.columns])
        return path

    def to_markdown(self) -> str:
        lines = [f"## {self.title}", "", f"File: `{self.name}.csv`.", ""]
        if self.note:
            lines += [self.note, ""]
        if not self.markdown:
            lines += [f"{len(self.rows)} rows (CSV file only).", ""]
            return "\n".join(lines)
        lines.append("| " + " | ".join(self.columns) + " |")
        lines.append("| " + " | ".join("---" for _ in self.columns) + " |")
        for r in self.rows:
            lines.append(
                "| " + " | ".join(_fmt(r[c], self.formats.get(c)) for c in self.columns) + " |"
            )
        lines.append("")
        return "\n".join(lines)


def write_all(tables: list[Table], folder: Path, header: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for t in tables:
        t.write_csv(folder)
    text = header.rstrip() + "\n\n" + "\n".join(t.to_markdown() for t in tables)
    (folder / "results.md").write_text(text, encoding="utf-8", newline="\n")
