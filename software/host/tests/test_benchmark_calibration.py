"""``flopshot-benchmark --calibration-cases`` (review of pull request #202, finding F11): the
benchmark report gets the rows of the session calibration and the movement check (task V3-T8,
issue #82). The cases themselves are replaced by two fixed rows here (they take minutes; their
tests are in test_calibration_fixture.py and test_calibration_charuco_fixture.py)."""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest

from flopshot.benchmark import cli as bench_cli
from flopshot.benchmark.report import CALIBRATION_CSV, REPORT_HTML
from flopshot.calibration import benchmark as cal_bench
from flopshot.synth.cli import full_swing_session
from flopshot.synth.session import write_session

ROWS = [
    cal_bench.CalibrationBenchmarkRow(
        case="fixture_charuco_d0.5",
        kind="fixture",
        passed=True,
        aim_err_deg=0.0031,
        level_err_deg=0.0042,
        distance_err_mm=0.34,
        scale_err_pct=0.008,
        camera_calibration="charuco",
        y_axis_err_deg=0.005,
        position_err_mm=0.4,
        ball_position_err_max_mm=0.6,
        aim_sigma_deg=0.032,
        level_sigma_deg=0.027,
        distance_sigma_mm=0.08,
        scale_sigma_pct=0.028,
        detail="status=ok balls=4",
    ),
    cal_bench.CalibrationBenchmarkRow(
        case="movement_turn_0.5deg_background",
        kind="movement",
        passed=False,
        movement_got="not_known",
        movement_expected="moved",
    ),
]


@pytest.fixture(scope="module")
def session(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("bench-cal")
    made = write_session(
        full_swing_session(seed=5, shots=1, scale=0.25, distance_m=0.6, name="bc"), root
    )
    return made.folder


def test_the_option_adds_the_calibration_rows_to_the_report(
    session: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    calls: list[int] = []

    def fake(**kwargs: object) -> list[cal_bench.CalibrationBenchmarkRow]:
        calls.append(1)
        return list(ROWS)

    monkeypatch.setattr(cal_bench, "run_calibration_benchmark", fake)
    out = tmp_path / "report"
    args = [str(session), "--out", str(out), "--analysis", "empty", "--no-write-results"]
    assert bench_cli.main([*args, "--calibration-cases"]) == 0
    assert calls == [1]
    text = (out / CALIBRATION_CSV).read_text(encoding="utf-8")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert [r["case"] for r in rows] == [r.case for r in ROWS]
    assert list(rows[0]) == list(cal_bench.CALIBRATION_HEADER)
    assert rows[0]["camera_calibration"] == "charuco"
    assert rows[0]["aim_sigma_deg"] == "0.0320"
    assert rows[0]["ball_position_err_max_mm"] == "0.600"
    html = (out / REPORT_HTML).read_text(encoding="utf-8")
    assert "Vision 3: session calibration and movement check" in html
    assert "fixture_charuco_d0.5" in html
    assert f"<li>{CALIBRATION_CSV}</li>" in html
    printed = capsys.readouterr().out
    assert "calibration fixture_charuco_d0.5: aim 0.003 deg" in printed
    assert "calibration movement_turn_0.5deg_background: movement not_known" in printed
    assert "movement not_known (expected moved): fail" in printed

    # Without the option: no calibration rows and no file.
    out2 = tmp_path / "report2"
    assert bench_cli.main([str(session), "--out", str(out2), "--analysis", "empty"]) == 0
    assert calls == [1]
    assert not (out2 / CALIBRATION_CSV).exists()
    assert "Vision 3: session calibration" not in (out2 / REPORT_HTML).read_text("utf-8")


def test_an_unknown_camera_calibration_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown camera calibration"):
        cal_bench.run_calibration_benchmark(camera_calibrations=("perfect",))
