"""Tests of tools/analysis_times.py (issue #418)."""

from __future__ import annotations

import importlib.util
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from flopshot.analysis import pipeline


def _load() -> ModuleType:
    path = Path(__file__).resolve().parents[1] / "tools" / "analysis_times.py"
    spec = importlib.util.spec_from_file_location("analysis_times", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


tool = _load()


@pytest.mark.parametrize("beside", [True, False])
def test_the_flight_fit_in_the_detect_step_counts_one_time(
    beside: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    def detect() -> None:
        time.sleep(0.05)
        if beside:
            pipeline.fit_flight()

    monkeypatch.setattr(pipeline, "fit_flight", lambda: time.sleep(0.1))
    monkeypatch.setattr(pipeline, "detect_frames", detect)
    before = {name: getattr(pipeline, name) for name in tool.STEPS}

    def calculate() -> SimpleNamespace:
        pipeline.detect_frames()
        if not beside:
            pipeline.fit_flight()
        return SimpleNamespace(quality=SimpleNamespace(result="ok"))

    result, times = tool.timed(calculate)
    assert result == "ok"
    assert {name: getattr(pipeline, name) for name in tool.STEPS} == before
    assert times["flight"] >= 0.09 and times["detect"] >= 0.04
    assert sum(times[n] for n in tool.NAMES[:-1]) == pytest.approx(times["all"])
    assert abs(times["rest"]) < 0.02


def test_the_table_has_the_median_the_largest_time_and_the_share() -> None:
    def row(detect: float, flight: float) -> dict[str, float]:
        other = dict.fromkeys(tool.NAMES, 0.0)
        return other | {"detect": detect, "flight": flight, "all": detect + flight}

    median, largest, share, count = tool.table([row(0.1, 0.9), row(0.5, 0.5), row(1.8, 1.2)])
    assert median.split()[2:] == ["0.50", "0.90", "0.00", "0.00", "0.00", "1.00"]
    assert largest.split()[2:] == ["1.80", "1.20", "0.00", "0.00", "0.00", "3.00"]
    assert share.split()[2:] == ["48.00", "52.00", "0.00", "0.00", "0.00", "100.00"]
    assert count == "3 records, 1 need more than 2 s"
