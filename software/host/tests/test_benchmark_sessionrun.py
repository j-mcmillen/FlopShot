"""The loop over the sessions of a benchmark run (``flopshot.benchmark.sessionrun``, issue #344)
and the stop of the commands ``flopshot-benchmark-v4`` and ``flopshot-benchmark-v8``.

The session functions here are small: they make a folder with one file and render nothing. They
are functions of this module, because a worker process (start method ``spawn``) must import them.

- A session that fails stops the command: the sessions that did not start never start, the
  session that runs is stopped, the finished sessions are in the index and in the tables.
- The same command then continues: it uses the finished sessions again.
- Ctrl+C, an error of the tables, and one process (``--jobs 1``).
"""

from __future__ import annotations

import json
import os
import signal
import time
from concurrent.futures import ALL_COMPLETED
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from flopshot.benchmark import sessionrun, vision4_cli, vision8_cli
from flopshot.benchmark.sessionrun import run_sessions
from flopshot.synth.sets.manifest import spec_digest

#: The time that a session of a test waits for another session, and the time of the session
#: that does not end. A test that works needs much less.
WAIT_S = 60.0


def _wait_for(ready: Any) -> None:
    end = time.monotonic() + WAIT_S
    while not ready():
        if time.monotonic() > end:
            raise RuntimeError("the test waited too long")
        time.sleep(0.02)


def _index(work: Path) -> dict[str, Any]:
    path = Path(work) / "sets.json"
    return json.loads(path.read_text(encoding="utf-8"))["sessions"] if path.is_file() else {}


def _started(work: Path) -> list[str]:
    return sorted(p.stem for p in Path(work).glob("*.started"))


# ---------------------------------------------------------------- the function


def _result(work: str, name: str) -> dict[str, Any]:
    return {"key": name, "entry": {"folder": name}, "pid": os.getpid()}


def quick(work: str, name: str) -> dict[str, Any]:
    (Path(work) / f"{name}.started").touch()
    return _result(work, name)


def second_fails(work: str, name: str) -> dict[str, Any]:
    (Path(work) / f"{name}.started").touch()
    if name == "b":
        raise OSError("no space")
    return _result(work, name)


def second_is_not_expected(work: str, name: str) -> dict[str, Any]:
    if name == "b":
        raise KeyError("an error of the code")
    return _result(work, name)


def _run(work: Path, session: Any, jobs: int, done: Any = None) -> tuple[int, list[str]]:
    keys: list[str] = []

    def record(r: dict[str, Any]) -> None:
        keys.append(r["key"])
        if done is not None:
            done(r)

    calls = [(str(work), name) for name in "abcdef"]
    return run_sessions("prog", session, calls, work=work, jobs=jobs, done=record), keys


@pytest.mark.parametrize("jobs", [1, 2])
def test_each_session_is_recorded_one_time(tmp_path: Path, jobs: int) -> None:
    pids = set()
    status, keys = _run(tmp_path, quick, jobs, lambda r: pids.add(r["pid"]))
    assert status == 0
    assert sorted(keys) == list("abcdef") == sorted(_index(tmp_path))
    assert (pids == {os.getpid()}) == (jobs == 1)


def test_one_process_stops_at_the_error(tmp_path: Path, capsys) -> None:
    status, keys = _run(tmp_path, second_fails, 1)
    assert (status, keys) == (1, ["a"])
    assert list(_index(tmp_path)) == ["a"]
    assert _started(tmp_path) == ["a", "b"]
    assert capsys.readouterr().err == "prog: no space\n"


@pytest.mark.parametrize("jobs", [1, 2])
def test_ctrl_c_stops_and_keeps_the_finished_session(tmp_path: Path, capsys, jobs: int) -> None:
    def ctrl_c(_r: dict[str, Any]) -> None:
        signal.raise_signal(signal.SIGINT)

    status, keys = _run(tmp_path, quick, jobs, ctrl_c)
    assert status == 130
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler
    assert "prog: stopped by Ctrl+C" in capsys.readouterr().err
    # ``done`` got no session two times. With 2 processes the second session possibly finished
    # before the stop: its entry is then in the index too.
    assert keys[0] in _index(tmp_path) and len(keys) == len(set(keys))
    assert len(_started(tmp_path)) <= jobs


def test_an_error_of_the_tables_does_not_hide_a_finished_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    def full_disk(_r: dict[str, Any]) -> None:
        raise OSError("tables")

    # The main process gets the results of the first two sessions at the same time.
    monkeypatch.setattr(sessionrun, "FIRST_COMPLETED", ALL_COMPLETED)
    monkeypatch.setattr(sessionrun, "_WAIT_S", WAIT_S)
    status, keys = _run(tmp_path, quick, 2, full_disk)
    assert status == 1
    # The error of the tables occurs for each session; the index has the two sessions.
    assert capsys.readouterr().err == "prog: after the stop: tables\nprog: tables\n"
    assert sorted(_index(tmp_path)) == ["a", "b"] == sorted(keys) == _started(tmp_path)


@pytest.mark.parametrize("jobs", [1, 2])
def test_an_error_that_is_not_expected_goes_to_the_caller(tmp_path: Path, jobs: int) -> None:
    with pytest.raises(KeyError, match="an error of the code"):
        _run(tmp_path, second_is_not_expected, jobs)
    # With 2 processes, the other worker can finish more sessions before the error.
    index = _index(tmp_path)
    assert "b" not in index and (jobs == 2 or list(index) == ["a"])


# ---------------------------------------------------------------- the two commands


def _command_result(work: str, job: Any, old: dict[str, Any] | None) -> dict[str, Any]:
    """The result of ``one_session`` of the two commands, without a shot."""
    entry = None
    if old is None:
        folder = f"folder-{job.distance_m}-{job.profile}"
        (Path(work) / folder).mkdir(exist_ok=True)
        entry = {
            "size": job.size,
            "count": job.count,
            "spec": spec_digest(job),
            "folder": folder,
            "seconds": 1.0,
        }
    return {
        "key": job.key,
        "entry": entry,
        "set": job.set_name,
        "set_seed": 0,
        "session_seed": job.seed,
        "shots": [],
        "images": [],
        "versions": [],
        "analysis_version": "0",
        "render_s": 0.0,
        "made_s": 1.0,
        "analysis_s": 0.0,
        "first_shot": None,
    }


def _fail_or_wait(work: str, job: Any, old: dict[str, Any] | None) -> dict[str, Any]:
    """The sessions in the order of the run (2 processes): the first one finishes; the second
    one fails when the third one runs; the third one does not end; the fourth one must not
    start. The third one gets its worker only after the first one is recorded."""
    name = f"{job.profile}-{job.distance_m}"
    (Path(work) / f"{name}.started").touch()
    if name == "study-0.7":
        _wait_for((Path(work) / "study-7-0.5.started").exists)
        raise OSError("no space")
    if name == "study-7-0.5":
        time.sleep(WAIT_S)
    return _command_result(work, job, old)


def _count_old(work: str, job: Any, old: dict[str, Any] | None) -> dict[str, Any]:
    if old is not None:
        (Path(work) / f"{job.profile}-{job.distance_m}.used").touch()
    return _command_result(work, job, old)


def v4_stop(work: str, s: str, p: str, d: float, n: int, size: str, old: Any) -> dict[str, Any]:
    return _fail_or_wait(work, vision4_cli._job(s, p, d, n, size), old)


def v8_stop(work: str, s: str, p: str, d: float, n: int, old: Any) -> dict[str, Any]:
    return _fail_or_wait(work, vision8_cli._job(s, p, d, n), old)


def v4_continue(work: str, s: str, p: str, d: float, n: int, size: str, old: Any) -> dict[str, Any]:
    return _count_old(work, vision4_cli._job(s, p, d, n, size), old)


def v8_continue(work: str, s: str, p: str, d: float, n: int, old: Any) -> dict[str, Any]:
    return _count_old(work, vision8_cli._job(s, p, d, n), old)


@pytest.mark.parametrize(
    ("cli", "set_name", "stop", "go_on"),
    [
        (vision4_cli, "full-driver", v4_stop, v4_continue),
        (vision8_cli, "spin-placed", v8_stop, v8_continue),
    ],
    ids=["v4", "v8"],
)
def test_a_session_that_fails_stops_the_command_and_the_next_run_continues(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys,
    cli: ModuleType,
    set_name: str,
    stop: Any,
    go_on: Any,
) -> None:
    work, data = tmp_path / "work", tmp_path / "data"
    argv = ["run", "--work", str(work), "--data", str(data), "--set", set_name, "--count", "1"]
    argv += ["--profile", "study,study-7", "--distance", "0.5,0.7", "--jobs", "2"]
    monkeypatch.setattr(cli, "one_session", stop)
    t0 = time.monotonic()
    assert cli.main(argv) == 1
    # The command did not wait for the third session.
    assert time.monotonic() - t0 < WAIT_S / 2
    assert ": no space" in capsys.readouterr().err
    assert _started(work) == ["study-0.5", "study-0.7", "study-7-0.5"]
    assert [e["folder"] for e in _index(work).values()] == ["folder-0.5-study"]
    meta = json.loads((data / "run.json").read_text(encoding="utf-8"))
    assert (meta["complete"], meta["sessions_done"], meta["sessions_total"]) == (False, 1, 4)

    monkeypatch.setattr(cli, "one_session", go_on)
    assert cli.main(argv) == 0
    assert [p.stem for p in work.glob("*.used")] == ["study-0.5"]
    assert len(_index(work)) == 4
    meta = json.loads((data / "run.json").read_text(encoding="utf-8"))
    assert (meta["complete"], meta["sessions_done"], meta["sessions_total"]) == (True, 4, 4)
