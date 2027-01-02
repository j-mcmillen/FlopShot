"""Tests of tools/real_ball_images.py (issue #694), with synthetic pictures only."""

from __future__ import annotations

import importlib.util
import json
import math
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pytest
from test_tools_compare_detector import stream_session

HOST = Path(__file__).resolve().parents[1]


def _load() -> ModuleType:
    path = HOST / "tools" / "real_ball_images.py"
    spec = importlib.util.spec_from_file_location("real_ball_images", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["real_ball_images"] = module
    spec.loader.exec_module(module)
    return module


tool = _load()


def ball(x: float, y: float, r: float = 40.0, level: float = 30.0) -> np.ndarray:
    yy, xx = np.mgrid[:400, :600].astype(float)
    q = ((xx - x) ** 2 + (yy - y) ** 2) / (r * r)
    image = 2.0 + level * np.sqrt(np.maximum(1.0 - q, 0.0))
    image[300:] += 15.0  # an object that does not move
    return np.rint(image).astype(np.uint8)


def test_the_excess_has_the_moving_ball_and_not_the_room() -> None:
    others = [(ball(900.0, 900.0), 1), (ball(450.0, 150.0), 1)]
    for dark in (True, False):
        diff = tool.excess(ball(200.0, 150.0), 1, others, dark=dark)
        share, level, ring = tool.disc_share(diff, 200.0, 150.0, 40.0)
        assert share > 0.95 and level > 15.0 and ring == 0.0
        assert tool.disc_share(diff, 300.0, 350.0, 40.0)[0] == 0.0
    assert tool.disc_share(diff, -300.0, 350.0, 40.0) == (0.0, 0.0, 0.0)
    assert not tool.excess(ball(200.0, 150.0), 1, [], dark=True).any()


def test_the_search_finds_the_disc() -> None:
    diff = tool.excess(ball(200.0, 150.0), 1, [(ball(900.0, 900.0), 1)], dark=False)
    ((x, y, r),) = tool.search_places(diff, 36.0, 62.0, 5)
    assert math.hypot(x - 200.0, y - 150.0) < 6.0 and abs(r - 40.0) < 8.0
    assert tool.search_places(np.zeros((400, 600)), 36.0, 62.0, 5) == []


def _report(radii: list[float], sigmas: tuple[float, ...] = (1.0, 1.0)) -> dict[str, Any]:
    balls = [
        {"x": 100.0, "y": 50.0, "r": r, "centre_sigma_px": 1.0, "r_sigma_px": s}
        for r, s in zip(radii, sigmas, strict=True)
    ]
    place = {"kind": "rest", "visible": True, "found": True}
    frames = [
        {"camera": "a", "frame": k, "flashes": 1, "status": "ok", "places": [place], "extra": []}
        | {"balls": [b]}
        for k, b in enumerate(balls)
    ]
    return {"session": "s", "record": "0001_shot", "frames": frames, "rest": {"a": [100, 50, 40]}}


def test_the_spread_of_the_ball_at_rest() -> None:
    lines = tool.rest_repeat([_report([40.0, 42.0])])
    assert "1 records, 4 values, RMS 0.00 px" in lines[0]
    # Two values 2 px apart have the standard deviation sqrt(2).
    radius = [line for line in lines if "radius:" in line]
    assert "2 values, RMS 1.41 px, RMS / sigma 1.41, above 2 sigma 0.0 %" in radius[0]
    assert "no record" in lines[-1]
    far = tool.rest_repeat([_report([40.0, 46.0])])
    assert all("100.0 %" in line for line in far if "a, radius:" in line)


def test_the_spread_on_each_side_of_the_split() -> None:
    """The deviations are from the mean of all the images of the record, also in the two parts."""
    lines = tool.rest_repeat([_report([40.0, 42.0], (1.29, 1.3))])
    large, small = (next(q for q in lines if "radius:" in q and t in q) for t in ("more", "below"))
    assert "1.3 px or more, 1 values, RMS 1.41 px, RMS / sigma 1.09" in large
    assert "below 1.3 px, 1 values, RMS 1.41 px, RMS / sigma 1.10" in small
    # No line for a side without an image.
    assert not any("px or more" in q for q in tool.rest_repeat([_report([40.0, 42.0])]))


def test_a_session(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = stream_session(tmp_path)
    before = {p: p.stat().st_mtime_ns for p in folder.rglob("*")}
    out = tmp_path / "numbers.json"
    assert tool.main([str(folder), "--jobs", "1", "--json", str(out), "--list", "--rest"]) == 0
    assert {p: p.stat().st_mtime_ns for p in folder.rglob("*")} == before
    text = capsys.readouterr().out
    assert "1 records" in text and "TOTAL" in text
    assert "status of the flight fit: {" in text and " lit frames, largest grey level " in text
    (report,) = json.loads(out.read_text("utf-8"))
    assert {f["camera"] for f in report["frames"]} == {"a", "b"}
    assert report["values"]["shot"]["ball_speed_mps"]
