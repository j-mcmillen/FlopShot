"""First tests: the package starts, and the example session agrees with the record format."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import numpy as np
import pytest

from flopshot import __version__
from flopshot.__main__ import environment_report, main

EXAMPLE = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "examples"
    / "shot-record"
    / "2026-12-20_143005_example"
)
RECORD = EXAMPLE / "records" / "0001_shot"


def test_version_and_environment(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--env"]) == 0
    out = capsys.readouterr().out
    assert __version__ in out
    assert "time.time()" in environment_report()


def _s24(text: str) -> np.ndarray:
    raw = np.frombuffer(base64.b64decode(text), dtype=np.uint8).reshape(-1, 3).astype(np.int32)
    value = raw[:, 0] | (raw[:, 1] << 8) | (raw[:, 2] << 16)
    return np.where(value >= 1 << 23, value - (1 << 24), value)


def _records(path: Path) -> list[dict]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line[1:]) for line in lines if line.startswith("@")]


def test_example_radar_agrees_with_link_lines() -> None:
    records = _records(RECORD / "link.txt")
    shot, chunks, end = records[0], [r for r in records if r["t"] == "radar"], records[-1]
    assert shot["t"] == "shot" and end["t"] == "shot_end"
    assert len(chunks) == shot["radar"]["chunks"] == end["chunks"]
    dets = [r for r in records if r["t"] == "shot_det"]
    assert len(dets) == shot["radar"]["det_chunks"] == end["det_chunks"]
    assert all(0 <= v <= 9999.99 for d in dets for v in d["v"])
    assert [c["seq"] for c in chunks] == list(range(len(chunks)))
    q = np.concatenate([_s24(c["q"]) for c in chunks])
    i = np.concatenate([_s24(c["i"]) for c in chunks])
    radar = np.load(RECORD / "radar.npy")
    assert radar.dtype == np.dtype("<i4")
    assert radar.shape == (shot["radar"]["n"], 2)
    np.testing.assert_array_equal(radar[:, 0], q)
    np.testing.assert_array_equal(radar[:, 1], i)


def test_example_record_files() -> None:
    shot = json.loads((RECORD / "shot.json").read_text(encoding="utf-8"))
    labels = json.loads((RECORD / "labels.json").read_text(encoding="utf-8"))
    session = json.loads((EXAMPLE / "session.json").read_text(encoding="utf-8"))
    assert shot["format"] == "flopshot-record" and shot["format_version"] == 1
    assert labels["format"] == "flopshot-labels" and labels["format_version"] == 1
    assert session["format"] == "flopshot-session" and session["format_version"] == 1
    assert shot["session_id"] == session["session_id"]
    for cam in ("a", "b"):
        frames = shot["cameras"][cam]["frames"]
        triggers = shot["controller_record"]["camera_trigger_us"]
        assert [f["frame"] for f in frames] == list(range(len(triggers)))
        for frame, trigger in zip(frames, triggers, strict=True):
            assert frame["trigger_us"] == trigger
            assert (RECORD / frame["file"]).is_file()
    required = [r for r in shot["checks"]["results"] if r["required"]]
    verdict = "pass" if all(r["pass"] for r in required) else "fail"
    assert shot["checks"]["verdict"] == verdict


def test_link_log_lines_and_time_order() -> None:
    rows = [
        line.split("\t") for line in (EXAMPLE / "link.log").read_text(encoding="utf-8").splitlines()
    ]
    assert all(len(row) == 3 and row[1] in ("<", ">") for row in rows)
    times = [row[0] for row in rows]
    assert times == sorted(times)


@pytest.mark.skipif(sys.platform != "win32", reason="the Qt libraries are checked on Windows only")
def test_gui_libraries_import() -> None:
    import pyqtgraph  # noqa: F401
    from PySide6 import QtWidgets  # noqa: F401


def test_link_and_sim_do_not_import_qt() -> None:
    import subprocess

    code = (
        "import sys, flopshot.link, flopshot.link.check, flopshot.sim, flopshot.sim.cli; "
        "qt = ('PySide6', 'pyqtgraph', 'shiboken6'); "
        "bad = [m for m in sys.modules if m.split('.')[0] in qt]; "
        "sys.exit(1 if bad else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
