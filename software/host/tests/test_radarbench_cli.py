"""The command ``flopshot-radar-bench`` (issue #413).

The commands compile ``software/firmware/test/radar_replay.c`` with the detectors of
``software/firmware/main``. With no C compiler these tests are skipped.
"""

from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from helpers import EXAMPLE
from test_radarbench_replay import make_replayer
from test_radarbench_report import made_up_cases

from flopshot.radarbench import cli, replay
from flopshot.radarbench.format import BenchCase, write_set


@pytest.fixture(scope="module")
def cache(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("radar-replay")
    make_replayer(folder)
    return folder


@pytest.fixture(autouse=True)
def use_the_cache(cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(replay.CACHE_VARIABLE, str(cache))


@pytest.fixture(scope="module")
def small_set(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("sets") / "small"
    write_set(folder, {"name": "made-up"}, made_up_cases())
    return folder


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_detectors(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["detectors"]) == 0
    out = capsys.readouterr().out
    assert "v0: threshold 6, blocks 3, state 12 bytes\n  warm-up: 1 blocks" in out
    assert "  warm-up: 20 blocks" in out


def test_replay_of_the_example_record(tmp_path: Path, capsys) -> None:
    args = ["replay", str(EXAMPLE), "--detector", "v0", "--window-ms", "20", "10"]
    assert cli.main([*args, "--out", str(tmp_path / "out")]) == 0
    out = capsys.readouterr().out
    assert "0001_shot: v0 (threshold 6, blocks 3), phase 0: first detection at 41203311 us" in out
    assert "6.42 ms before the reference time (microphone)" in out
    first = _rows(tmp_path / "out" / "detections.csv")[0]
    assert (first["time_us"], first["before_reference_ms"]) == ("41203311.0", "6.42")
    blocks = _rows(tmp_path / "out" / "blocks.csv")
    assert len(blocks) == 6  # 30 ms
    assert [b["detected"] for b in blocks] == ["0", "0", "1", "0", "0", "0"]
    assert [b["blanked"] for b in blocks] == ["0", "0", "0", "1", "1", "0"]
    data = json.loads((tmp_path / "out" / "replay.json").read_text(encoding="utf-8"))
    assert data["inputs"][0]["runs"][0]["detection_us"][0] == 41203311.0


def test_replay_tells_that_a_record_is_too_short_for_a_detector(tmp_path: Path, capsys) -> None:
    """The example record starts 56.4 ms before the microphone time. v1 needs 23 blocks (115 ms)."""
    assert cli.main(["replay", str(EXAMPLE), "--detector", "v0"]) == 0
    assert "cannot detect" not in capsys.readouterr().err
    out = tmp_path / "out"
    assert cli.main(["replay", str(EXAMPLE), "--detector", "v1", "--out", str(out)]) == 0
    text = (
        "0001_shot: v1 cannot detect before the reference time (microphone) in this data: it needs "
        "115.0 ms of data before that time (a warm-up of 20 blocks, then 3 blocks, at block phase "
        "0), and the data has 56.4 ms"
    )
    assert text in capsys.readouterr().err
    data = json.loads((out / "replay.json").read_text(encoding="utf-8"))
    assert data["messages"] == [text]


def test_the_limit_of_the_data_before_the_reference_time(tmp_path: Path, capsys) -> None:
    """v0 with 3 blocks needs 20 ms at block phase 0 and 22.5 ms at block phase 120."""
    samples = np.zeros((2400, 2), np.int32)
    cases = [
        (BenchCase(name, "swing", 2400, impact_us=us), samples)
        for name, us in (("a", 19_999.0), ("b", 20_000.0), ("c", 22_500.0))
    ]
    write_set(tmp_path / "set", {}, cases)
    args = ["replay", str(tmp_path / "set"), "--detector", "v0", "--phases", "2"]
    assert cli.main([*args, "--threshold", "5,6"]) == 0
    a, b = [t for t in capsys.readouterr().err.splitlines() if "cannot detect" in t]
    assert a.startswith("a: v0") and "in this data: it needs 20.0 ms" in a
    assert b.startswith("b: v0") and "at the block phases 120: it needs 22.5 ms" in b


def test_replay_of_a_set_with_parameters(small_set: Path, capsys) -> None:
    args = ["--detector", "v0", "--threshold", "6,1e6", "--blocks", "v0:2", "--phases", "2"]
    assert cli.main(["replay", str(small_set), *args]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 8 * 2 * 2
    assert "in_time: v0 (threshold 6, blocks 2), phase 120: first detection at" in lines[1]
    assert lines[2].endswith("no detection")


def test_report(small_set: Path, tmp_path: Path, capsys) -> None:
    args = ["report", str(small_set), "--detector", "v0", "--phases", "2"]
    assert cli.main([*args, "--defaults-only"]) == 0
    assert capsys.readouterr().out.startswith("# Report of the radar club detector v0\n")
    args += ["--threshold", "6,9", "--lead-min-ms", "3", "--lead-max-ms", "20"]
    args += ["--group-by", "speed", "--bins", "35", "--csv", "--out", str(tmp_path / "r")]
    assert cli.main(args) == 0
    assert capsys.readouterr().out == ""
    data = json.loads((tmp_path / "r" / "report.json").read_text(encoding="utf-8"))
    assert (data["lead_min_ms"], data["lead_max_ms"]) == (3, 20)
    assert len(data["detectors"][0]["points"]) == 2 * 6
    groups = data["detectors"][0]["points"][0]["groups"]
    assert [g["group"] for g in groups] == ["less than 35", "35 or more"]
    names = {p.name for p in (tmp_path / "r").iterdir()}
    assert names == {"report.md", "report.json", "grid.csv", "runs.csv"}


@pytest.mark.parametrize(
    ("args", "status", "text"),
    [
        (["replay", "{none}"], 3, "was not found"),
        (["report", "{none}"], 3, "set.json"),
        (["report", "{set}", "--detector", "v77"], 2, "no detector has the name 'v77'"),
        (["report", "{set}", "--param", "x_y=1"], 2, "has the parameter 'x_y'"),
        (["report", "{set}", "--threshold", "a"], 2, "not a list of numbers"),
        (["report", "{set}", "--blocks", "0"], 2, "blocks must be 1 or more"),
        (["report", "{set}", "--phases", "241"], 2, "block phases"),
        (["report", "{set}", "--group-by", "zz"], 2, "'zz'"),
        (["report", "{set}", "--csv"], 2, "--out"),
        (["report", "{set}", "--lead-min-ms", "9", "--lead-max-ms", "3"], 2, "lead limits"),
    ],
)
def test_errors(small_set: Path, tmp_path: Path, capsys, args, status: int, text: str) -> None:
    folders = {"{set}": str(small_set), "{none}": str(tmp_path / "none")}
    assert cli.main([folders.get(a, a) for a in args]) == status
    err = capsys.readouterr().err
    assert err.startswith("error: ") and text in err


def _cut(path: Path) -> None:
    path.write_bytes(path.read_bytes()[:-100])


@pytest.mark.parametrize("command", ["replay", "report"])
@pytest.mark.parametrize(
    "damage",
    [
        _cut,
        lambda path: path.write_bytes(path.read_bytes()[:20]),
        lambda path: path.write_bytes(b""),
        lambda path: path.write_bytes(b"no array"),
        lambda path: path.write_bytes(b"PK\x03\x04 no archive"),
        lambda path: path.unlink(),
    ],
    ids=["cut", "cut-head", "empty", "damaged", "archive", "none"],
)
def test_a_damaged_sample_file(small_set: Path, tmp_path: Path, capsys, command, damage) -> None:
    folder = tmp_path / "set"
    shutil.copytree(small_set, folder)
    damage(folder / "cases" / "late.npy")
    assert cli.main([command, str(folder), "--detector", "v0"]) == 3
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "late.npy cannot be read" in err
    if damage is _cut:  # also as a file
        assert cli.main(["replay", str(folder / "cases" / "late.npy")]) == 3
        assert capsys.readouterr().err.startswith("error: late.npy cannot be read")


@pytest.mark.parametrize("command", ["replay", "report"])
@pytest.mark.parametrize(
    ("key", "value"),
    [("cases", None), ("cases", {}), ("cases", [1]), ("generator", None), ("generator", "x")],
)
def test_a_damaged_set_json(small_set: Path, tmp_path: Path, capsys, command, key, value) -> None:
    data = json.loads((small_set / "set.json").read_text(encoding="utf-8")) | {key: value}
    (tmp_path / "set.json").write_text(json.dumps(data), encoding="utf-8")
    assert cli.main([command, str(tmp_path)]) == 3
    assert capsys.readouterr().err.startswith("error: ")


@pytest.mark.parametrize("bins", ["10,10,nan", "inf", "a", ""])
def test_bins_that_are_not_numbers(small_set: Path, capsys, bins: str) -> None:
    with pytest.raises(SystemExit) as exit_:
        cli.main(["report", str(small_set), "--group-by", "speed", f"--bins={bins}"])
    assert exit_.value.code == 2
    assert "is not a list of numbers" in capsys.readouterr().err


def test_a_compiler_text_with_an_open_quote(monkeypatch, capsys) -> None:
    monkeypatch.setenv("CC", "'gcc")
    assert cli.main(["detectors"]) == 3
    assert capsys.readouterr().err.startswith("error: the variable CC cannot be read: 'gcc")


def test_no_compiler(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("CC", "no-such-compiler")
    assert cli.main(["detectors"]) == 3
    assert "CC was not found" in capsys.readouterr().err


def test_the_command_loads_no_qt() -> None:
    code = (
        "import sys, flopshot.radarbench.cli; "
        "sys.exit(any(m.split('.')[0] in ('PySide6', 'shiboken6') for m in sys.modules))"
    )
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0
