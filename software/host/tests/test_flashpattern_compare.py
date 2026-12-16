"""Tests of the comparison tables of the flash pattern study (join step)."""

from __future__ import annotations

from pathlib import Path

import pytest

from flopshot.synth.study.flashpattern import compare


def _write(folder: Path, name: str, text: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")


@pytest.mark.light
def test_the_tables_copy_the_numbers_of_the_options(tmp_path: Path) -> None:
    head = (
        "variant,timing,radar_case,set,distance_m,shots,strict_pass,loose_pass,"
        "lowest_speed_95_mps,slowest_pass_mps,band_5_9,band_9_13,band_13_17,band_17_21,"
        "band_21_25,band_25_29,band_29_33,step_d_min,step_d_max,half_turn_share_min,"
        "half_turn_share_any\n"
    )
    rows = (
        "v1,radar,none,chips,0.50,100,38,76,32.88,17.51,0.0000,,1.0000,0.4286,0,0,0,0.2,1.3,0,0\n"
        "v1,radar,none,chips,0.70,100,23,55,,25.59,0,0,0,0,0,0,0,0.2,1.3,0,0\n"
        "v1,radar,none,full-driver,0.50,10,8,10,,40.75,,,,,,,,1.6,3.0,0,0\n"
    )
    _write(tmp_path / "reference", "summary.csv", head + rows)
    _write(
        tmp_path / "reference",
        "variants.csv",
        "variant,frames,flash_count_max,gap_min_us,span_us,exposure_us,exposure_log2,"
        "ambient_factor,in_safety_2_4\nv1,2,8,4000,28000,12212|12212,-6|-6,2.0000,yes\n",
    )
    text = compare.build(tmp_path)
    assert "| v1 | radar | none | 38 / 23 | 76 / 55 | 17.51 / 25.59 | 32.88 / - |" in text
    # The shares are whole percents; a band without a shot stays empty.
    assert "| v1 | radar | none | 0.50 | 0 |  | 100 | 43 | 0 | 0 | 0 |" in text
    # A row that is absent at one distance gives "-".
    assert "| v1 | none | full-driver | 10 / - | 8 / - | 10 / - | 0 / - |" in text
    # A "|" in a cell is escaped.
    assert "12212\\|12212" in text
    # Without the folder heldout there is no table 6.
    assert "## 6." not in text
    _write(tmp_path / "heldout", "summary.csv", head + rows)
    text = compare.build(tmp_path)
    # Table 6: the chips of the folder heldout only, with the bands of 5-9 and 9-13 m/s.
    assert "| v1 | radar | none | 38 / 23 | 76 / 55 | 17.51 / 25.59 | 0 / 0 |  / 0 |" in text
    assert text.count("| v1 | radar | none | 38 / 23 |") == 2


@pytest.mark.light
def test_the_command_writes_the_file(tmp_path: Path) -> None:
    assert compare.main(["--folder", str(tmp_path)]) == 0
    assert (tmp_path / "comparison.md").read_text(encoding="utf-8").startswith("# Flash pattern")
