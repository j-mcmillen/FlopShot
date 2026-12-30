"""Tests of tools/compare_detector.py (issue #587)."""

from __future__ import annotations

import copy
import importlib.util
import json
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pytest
from stream_split import split_record

from flopshot import native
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
        "unread": [],
        "without_image": 0,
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
        (_side([[100.06, 100.0, 40.0, 0.5, 0.8], BALLS[1]]), "the centre changed by 0.0600 px"),
        (_side([[100.0, 100.0, 39.9, 0.5, 0.8], BALLS[1]]), "the radius changed by 0.1000 px"),
        (_side([[100.0, 100.0, 40.0, 0.6, 0.8], BALLS[1]]), "the uncertainty changed by 20.0 %"),
        (_side(BALLS, speed=30.1), "ball_speed_mps: 30.0000 is now 30.1000"),
        (_side(BALLS, error="ValueError: x"), "new ValueError: x"),
        (_side(BALLS, frames=[]), "frame a4: 2 ball image(s) lost"),
    ],
)
def test_the_verdict(new: dict[str, Any], text: str | None) -> None:
    out, status = tool.report(_side(copy.deepcopy(BALLS)), new)
    assert status == (0 if text is None else 1)
    assert out.splitlines()[-1] == ("SAME BALLS" if text is None else "DIFFERENT")
    assert text is None or text in out


def _trigger(shot: str = "s/2") -> dict[str, Any]:
    frames = [{"frame": "a0", "stream": False, "balls": BALLS}]
    return {**_side(BALLS)["shots"][0], "shot": shot, "frames": frames}


def test_a_comparison_without_the_finder_is_no_result() -> None:
    """Review finding C1: only the frames of a stream window use the finder."""
    side = _side(BALLS)
    side["shots"] = [_trigger()]
    out, status = tool.report(side, copy.deepcopy(side))
    assert status == 2 and "SAME" not in out
    assert out.splitlines()[-1].startswith("NO RESULT: ")
    assert "stream mode" in out.splitlines()[-1]
    # Shots in trigger mode together with a shot in stream mode are good.
    side = _side(BALLS)
    side["shots"].append(_trigger())
    out, status = tool.report(side, copy.deepcopy(side))
    assert status == 0 and out.splitlines()[-1] == "SAME BALLS"
    # Ball images only in the frames without the finder.
    side["shots"][0]["frames"][0]["balls"] = []
    out, status = tool.report(side, copy.deepcopy(side))
    assert status == 2 and "found no ball image" in out.splitlines()[-1]


@pytest.mark.parametrize("which", [0, 1])
def test_frames_that_cannot_be_read_are_in_a_list_and_are_no_result(which: int) -> None:
    sides = [_side(BALLS), _side(BALLS)]
    sides[which]["shots"][0]["unread"] = ["a5", "b2"]
    out, status = tool.report(*sides)
    assert status == 2 and "s/1: a5, b2" in out
    assert out.splitlines()[-1].startswith("NO RESULT: 2 frames cannot be read")
    # A difference is a result.
    sides[1]["shots"][0]["frames"][0]["balls"] = BALLS[:1]
    out, status = tool.report(*sides)
    assert status == 1 and "s/1: a5, b2" in out and out.splitlines()[-1] == "DIFFERENT"


def test_the_times_are_a_comparison_only_with_the_kernels_of_the_two_versions() -> None:
    old, new = _side(BALLS), _side(BALLS)
    new["shots"][0]["time_s"] = 0.5
    old["kernels"] = new["kernels"] = "compiled library x"
    out, _ = tool.report(old, new, "HOW TO BUILD")
    assert "2.00 s -> 0.50 s (4.0 times faster)" in out and "HOW TO BUILD" not in out
    new["shots"][0]["time_s"] = 4.0
    assert "2.00 s -> 4.00 s (2.0 times slower)" in tool.report(old, new)[0]
    old["kernels"] = "NumPy (no library)"
    out, status = tool.report(old, new, "HOW TO BUILD")
    assert status == 0 and "faster" not in out and "slower" not in out and "2.00" not in out
    assert "the old code ran without its compiled kernels" in out and "HOW TO BUILD" in out
    old["kernels"], new["kernels"] = new["kernels"], old["kernels"]
    out, _ = tool.report(old, new, "HOW TO BUILD")
    assert "the new code ran without its compiled kernels" in out and "HOW TO BUILD" not in out
    assert "times faster" not in out and native.BUILD_COMMAND in out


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


def test_the_command_on_a_session_without_its_images(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    session = stream_session(tmp_path / "sets")
    monkeypatch.setattr(tool, "take_old", lambda revision, folder: HOST / "src")
    images = sorted(session.rglob("*.png"))
    images[0].write_bytes(b"not an image")
    assert tool.main([str(session), "--old", "this"]) == 2
    out = capsys.readouterr().out
    assert "NO RESULT: 1 frame cannot be read" in out.splitlines()[-1]
    for path in images:
        path.unlink()
    assert tool.main([str(session), "--old", "this"]) == 2
    last = capsys.readouterr().out.splitlines()[-1]
    assert f"NO RESULT: {len(images)} frames cannot be read" in last and "stream mode" in last


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A small repository in place of this one. The first commit has no kernels, the second one has
    them. ``origin/main`` is the second one."""
    top = tmp_path / "repository"
    package = top / "software" / "host" / "src" / "flopshot"
    crate = top / "software" / "host" / "native"
    package.mkdir(parents=True)

    def git(*args: str) -> None:
        who = ["-c", "user.name=test", "-c", "user.email=test", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", *who, *args], cwd=top, check=True, capture_output=True)

    git("init", "-q")
    (package / "detect.py").write_text("A = 1\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "1")
    git("tag", "before-the-kernels")
    crate.mkdir()
    (package / "native.py").write_text("", encoding="utf-8")
    (crate / "Cargo.toml").write_text("", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "2")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    monkeypatch.setattr(tool, "HOST", top / "software" / "host")
    return top


def test_the_same_code_is_an_error(
    repository: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review finding C2: on ``main`` after the merge, the default is the present code."""
    for more in ([], ["--old", "HEAD"], ["--old", "origin/main"]):
        assert tool.main([str(tmp_path), *more]) == 2
        err = capsys.readouterr().err
        assert "the same as the code in this folder" in err and "--old HEAD~1" in err
    package = repository / "software" / "host" / "src" / "flopshot"
    # Other files are not the code of the detector.
    (repository / "notes.txt").write_text("", encoding="utf-8")
    with pytest.raises(tool.CompareError, match="the same as"):
        tool.take_old("HEAD", tmp_path / "none")
    # An edit that is not committed, and a new file that git does not know.
    (package / "new.py").write_text("", encoding="utf-8")
    assert (tool.take_old("HEAD", tmp_path / "old1") / "flopshot" / "detect.py").is_file()
    (package / "new.py").unlink()
    (package / "detect.py").write_text("A = 2\n", encoding="utf-8")
    old = tool.take_old("HEAD", tmp_path / "old2") / "flopshot" / "detect.py"
    assert old.read_text(encoding="utf-8").strip() == "A = 1"


def test_a_revision_that_the_script_cannot_use_is_a_clear_error(
    repository: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review finding C3."""
    assert tool.main([str(tmp_path), "--old", "before-the-kernels"]) == 2
    err = capsys.readouterr().err
    assert "before-the-kernels is from before the compiled kernels (issue #572)" in err
    assert "Give a later revision" in err and "Traceback" not in err
    assert tool.main([str(tmp_path), "--old", "no-such-name"]) == 2
    assert "git does not know the revision no-such-name" in capsys.readouterr().err


def test_the_text_for_a_fair_time(tmp_path: Path) -> None:
    (tmp_path / "flopshot").mkdir()
    assert "cannot use compiled kernels" in tool.how_to_build("abc", tmp_path)
    (tmp_path / "flopshot" / "native_store.py").write_text("", encoding="utf-8")
    text = tool.how_to_build("abc", tmp_path)
    assert "git worktree add" in text and " abc" in text and native.BUILD_COMMAND in text


def test_the_help_tells_what_a_folder_is(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        tool.main(["-h"])
    out = " ".join(capsys.readouterr().out.split())
    for text in ("a session folder, or a folder with", "SAME BALLS", "DIFFERENT", "NO RESULT"):
        assert text in out


def test_the_command_tells_its_errors(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert tool.main([str(tmp_path / "none"), "--old", "x"]) == 2
    assert "no such folder" in capsys.readouterr().err
