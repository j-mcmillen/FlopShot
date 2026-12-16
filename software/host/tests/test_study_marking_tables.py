"""The tables of the marking pattern study (issue #102) from the CSV files."""

from __future__ import annotations

import shutil
from pathlib import Path

from flopshot.synth.study.marking import tables as T

CI = T.default_root() / "ci"


def test_the_tables_of_the_small_run(tmp_path: Path) -> None:
    shutil.copytree(CI, tmp_path / "ci")
    assert T.main(["--root", str(tmp_path)]) == 0
    text = (tmp_path / "tables.md").read_text(encoding="utf-8")
    assert "## Run `ci`" in text
    assert "| `a1` | 24 dots | 3.5 / 5.5 |" in text
    # The order of the candidates.
    assert text.index("| `a1-big` |") < text.index("| `a1-12` |")


def test_the_spin_groups_and_the_target_share() -> None:
    row = {
        "club": "DR",
        "n_images": "3",
        "spin_rate_err_pct": "5.0",
        "spin_axis_err_deg": "-2.0",
        "spin_rate_err_pct_2": "12.0",
        "spin_axis_err_deg_2": "1.0",
    }
    short = dict(row, n_images="1", spin_rate_err_pct="nan", spin_axis_err_deg="nan")
    stats_all = T._spin_stats([row, short], "")
    assert stats_all[0] == "1 / 2"
    assert stats_all[-1] == "50 %"
    assert T._spin_stats([row], "_2")[-1] == "0 %"
    assert T.SPIN_GROUPS["low"]("DR") and not T.SPIN_GROUPS["low"]("SW")
    assert T.SPIN_GROUPS["high"]("SW")


def test_the_dark_share_of_one_great_circle() -> None:
    rows = {r[0]: r for r in T.candidate_rows(n_dirs=200_000, n_views=4000)}
    # A band of 8 mm on a ball of 42.67 mm: sin(4 / 21.335) = 18.6 % of the surface.
    assert rows["`ref-line`"][5] == "18.6 %"
    assert rows["`a1`"][6] == "2"
