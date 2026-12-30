"""Tests of tools/compare_detector.py (issue #587)."""

from __future__ import annotations

import copy
import importlib.util
import json
import shutil
import sys
from dataclasses import replace
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pytest
from stream_split import split_record

from flopshot.storage import names
from flopshot.storage.reader import read_session, read_shot
from flopshot.storage.writer import StorageWriter
from flopshot.synth.sets.build import jobs, write_job

HOST = Path(__file__).resolve().parents[1]
#: The flashes of each frame, for each camera.
GROUPS = {"a": [(0, 1, 2, 3), (4, 5, 6, 7)], "b": [(0, 1, 2), (3, 4, 5, 6), (7,)]}


def _load() -> ModuleType:
    path = HOST / "tools" / "compare_detector.py"
    spec = importlib.util.spec_from_file_location("compare_detector", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["compare_detector"] = module
    spec.loader.exec_module(module)
    return module


tool = _load()


def stream_session(root: Path) -> Path:
    """A synthetic session with one shot in stream mode, whose moving ball images are dim."""
    (job,) = jobs(sets=["full-irons"], profiles=["study"], distances=[0.7], size="full", count=1)
    folder = write_job(job, root).folder
    (ref,) = read_session(folder).records
    truth = json.loads((ref.path / "truth.json").read_text("utf-8"))
    record = split_record(read_shot(ref.path, load_images=True), truth, GROUPS)
    cameras: dict[str, Any] = {}
    for name, camera in record.cameras.items():
        frames = []
        for f in camera.frames:
            assert f.image is not None
            dim = np.clip(np.rint(f.image * 0.3 - 7.0), 0, 255).astype(np.uint8)
            frames.append(replace(f, image=dim, level=round(float(dim.mean()), 2)))
        cameras[name] = replace(camera, frames=frames)
    names.record_path(folder, 2, names.SHOT, partial=True).mkdir()
    result = StorageWriter(folder, None).write_now(replace(record, number=2, cameras=cameras))
    assert result.ok and result.path is not None
    shutil.copy(ref.path / "truth.json", result.path / "truth.json")
    shutil.rmtree(ref.path)
    return folder


def _side(balls: list[list[float]], speed: float = 30.0, **more: Any) -> dict[str, Any]:
    shot = {
        "shot": "s/1",
        "error": None,
        "values": {"ball_speed_mps": ["measured", speed, 0.2], "hla_deg": ["none", None, None]},
        "time_s": 2.0,
        "frames": [{"frame": "a4", "stream": True, "balls": balls}],
    }
    return {"version": "1", "kernels": "NumPy", "shots": [{**shot, **more}]}


BALLS = [[100.0, 100.0, 40.0, 0.5, 0.8], [130.0, 100.0, 41.0, 0.5, 0.8]]


@pytest.mark.parametrize(
    ("new", "text"),
    [
        (_side(BALLS), None),
        (_side(BALLS[::-1]), None),  # the sequence is not important
        (_side([[100.03, 100.03, 40.04, 0.501, 0.8], BALLS[1]], speed=30.01), None),
        (_side(BALLS[:1]), "frame a4: 1 ball image(s) lost"),
        (_side([*BALLS, [300.0, 300.0, 40.0, 0.5, 0.8]]), "frame a4: 1 ball image(s) new"),
        (_side([[100.06, 100.0, 40.0, 0.5, 0.8], BALLS[1]]), "the centre changed by 0.0600"),
        (_side([[100.0, 100.0, 39.9, 0.5, 0.8], BALLS[1]]), "the radius changed by 0.1000"),
        (_side([[100.0, 100.0, 40.0, 0.6, 0.8], BALLS[1]]), "the sigma changed by 0.2000"),
        (_side(BALLS, speed=30.1), "ball_speed_mps: 30.0000 is now 30.1000"),
        (_side(BALLS, error="ValueError: x"), "new ValueError: x"),
        (_side(BALLS, frames=[]), "frame a4: 2 ball image(s) lost"),
    ],
)
def test_the_verdict(new: dict[str, Any], text: str | None) -> None:
    out, same = tool.report(_side(copy.deepcopy(BALLS)), new)
    assert same == (text is None)
    assert out.splitlines()[-1] == ("SAME BALLS" if same else "DIFFERENT")
    assert text is None or text in out


def test_a_status_that_changes_is_a_difference() -> None:
    old, new = _side(BALLS), _side(BALLS)
    new["shots"][0]["values"]["hla_deg"] = ["estimated", 1.0, 2.0]
    assert "hla_deg: none None is now estimated 1.0" in tool.report(old, new)[0]
    new["shots"][0]["shot"] = "s/2"
    with pytest.raises(tool.CompareError, match="same shots"):
        tool.report(old, new)


def test_the_command_on_a_shot_in_stream_mode(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The two versions are the code of this checkout: no old revision is necessary."""
    session = stream_session(tmp_path / "sets")
    before = {p: p.read_bytes() for p in session.rglob("*") if p.is_file()}
    monkeypatch.setattr(tool, "take_old", lambda revision, folder: HOST / "src")
    status = tool.main([str(session.parent), "--old", "this"])
    out = capsys.readouterr().out
    assert status == 0 and out.rstrip().endswith("SAME BALLS")
    assert "1 shots" in out and " 0 lost, 0 new" in out
    # The finder for dim ball images had work: it is a frame of a stream window with balls.
    assert "dim ball images): 5" in out
    assert not out.split("1 shots, ")[1].startswith("0 ball")
    assert {p: p.read_bytes() for p in session.rglob("*") if p.is_file()} == before


def test_the_command_tells_its_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert tool.main([str(tmp_path / "none"), "--old", "x"]) == 2
    assert "no such folder" in capsys.readouterr().err
