"""``flopshot.evaluate`` and the command ``flopshot-evaluate`` (issue #582).

The session: 3 small full swings of ``flopshot.synth``. The tests do not use the store of the
detections of the user: they give ``stored_detections=False`` or a store of their own.
"""

from __future__ import annotations

import json
import multiprocessing
import os
import pickle
import shutil
import signal
import socket
import subprocess
import sys
import time
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import worker_targets as targets

from flopshot import evaluate as module
from flopshot.analysis import analyse_record, record_input
from flopshot.evaluate import EvaluationError, evaluate, find_records, main, usual_values
from flopshot.storage.reader import read_session, read_shot
from flopshot.synth.calibration import SyntheticCalibrationProvider
from flopshot.synth.cli import full_swing_session
from flopshot.synth.session import write_session

SHOTS = 3
LIMIT_S = 60.0


@pytest.fixture(scope="module")
def session(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The tests only read it."""
    spec = full_swing_session(seed=31, shots=SHOTS, scale=0.25, distance_m=0.6, name="evaluate")
    return write_session(spec, tmp_path_factory.mktemp("evaluate-made")).folder


@pytest.fixture(scope="module")
def records(session: Path) -> list[Path]:
    found = find_records([session])
    assert len(found) == SHOTS
    return found


def _files(folder: Path) -> dict[str, tuple[int, int]]:
    return {
        str(p.relative_to(folder)): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in folder.rglob("*")
    }


def _run(records: list[Path], function: Any = None, **options: Any) -> module.Evaluation:
    options.setdefault("stored_detections", False)
    return evaluate(records, function, **options)


def _no_worker_left() -> bool:
    return not multiprocessing.active_children()


# ---------------------------------------------------------------- the function


def test_the_values_are_those_of_the_analysis_for_each_number_of_workers(
    session: Path, records: list[Path]
) -> None:
    before = _files(session)
    one, two = _run(records, jobs=1), _run(records, jobs=2)
    assert _files(session) == before  # also no lock file
    assert [r.value for r in one.results] == [r.value for r in two.results]
    assert (one.jobs, two.jobs) == (1, 2)
    assert [(r.session, r.record, r.folder, r.error) for r in two.results] == [
        (session.name, n + 1, records[n], None) for n in range(SHOTS)
    ]
    data = read_session(session)
    for r in two.results:
        inp = record_input(data, r.folder, read_shot(r.folder), SyntheticCalibrationProvider())
        value = analyse_record(inp).quality.values["ball_speed_mps"]
        # This process and a worker have one BLAS thread (``blas_rig.py``): the same bits.
        assert r.value["shot"]["ball_speed_mps"]["value"] == value.value is not None
        assert r.value["calibration_id"] == "synthetic" and r.cpu_s > 0
    assert not usual_values(inp, None).keys() & {"created_utc", "app", "run"}
    assert "3 shots in" in two.text() and "0 with an error" in two.text()
    assert "store" not in two.text() and _no_worker_left()


def test_a_worker_has_one_thread_and_a_low_priority(records: list[Path]) -> None:
    (r,) = _run(records[:1], targets.process_and_detector, jobs=5).results
    assert r.value["pid"] != os.getpid()
    assert set(r.value["blas"]) <= {1} and r.value["opencv"] == 1 and r.value["ignores_ctrl_c"]
    assert (r.value["detector"], r.value["name"]) == ("SequentialDetector", "classic")
    assert not r.value["qt"]
    if sys.platform != "win32":
        assert r.value["nice"] > os.nice(0)
        (r,) = _run(records[:1], targets.process_and_detector, low_priority=False).results
        assert r.value["nice"] == os.nice(0)


def test_the_sequence_does_not_depend_on_the_workers(
    records: list[Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(targets.FOLDER, str(tmp_path))
    ends: list[int] = []
    run = _run(records, targets.record_number, jobs=2, done=lambda k, _r: ends.append(k))
    assert [r.value for r in run.results] == [1, 2, 3]
    assert sorted(ends) == [0, 1, 2] and ends.index(0) > ends.index(1)


def test_an_error_is_a_result(records: list[Path], tmp_path: Path) -> None:
    lost = tmp_path / "session" / "records" / "0009_shot"  # not there
    run = _run([*records, lost], targets.second_fails, jobs=2)
    assert [r.value for r in run.results] == [1, None, 3, None]
    second, last = run.errors
    assert second.error == "RuntimeError: the second record" and "second_fails" in second.trace
    assert last.record == 9 and last.error


def test_a_worker_that_ends_loses_only_its_record(records: list[Path]) -> None:
    run = _run([*records, *records], targets.second_ends_the_process, jobs=2)
    assert [r.value for r in run.results] == [1, None, 3, 1, None, 3]
    assert {r.error for r in run.errors} == {
        "the worker process ended in this record (exit code 7)"
    }


def test_a_value_that_is_not_plain_is_an_error(records: list[Path]) -> None:
    first, second = _run(records[:2], targets.not_plain, jobs=1).results
    assert first.error and first.value is None  # it cannot leave the worker
    assert second.value == {1, 2}  # good in Python, not in JSON
    line = json.loads(module.result_line(second))
    assert line["value"] is None and "not plain data" in line["error"]


def test_the_bad_arguments(records: list[Path], tmp_path: Path) -> None:
    for call in (
        lambda: _run(records, lambda inp, detector: 0),
        lambda: _run(records, jobs=0),
        lambda: _run(records, calibration="no"),
        lambda: _run([tmp_path]),
    ):
        with pytest.raises(ValueError):
            call()
    with pytest.raises(EvaluationError, match="no session folder"):
        find_records([tmp_path])
    with pytest.raises(EvaluationError, match="has no function no_name"):
        _run(records, "worker_targets:no_name")
    assert _run([]).results == [] and _no_worker_left()


def test_a_script_without_the_main_block_gets_a_message(session: Path, tmp_path: Path) -> None:
    script = tmp_path / "script.py"
    script.write_text(
        "import sys\nfrom flopshot.evaluate import evaluate, find_records\n"
        "evaluate(find_records([sys.argv[1]]), stored_detections=False)\n",
        encoding="utf-8",
    )
    done = subprocess.run(
        [sys.executable, str(script), str(session)], capture_output=True, text=True, timeout=LIMIT_S
    )
    assert done.returncode == 1 and 'needs the block if __name__ == "__main__"' in done.stderr


def test_the_number_of_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "process_cpu_count", lambda: 100)
    monkeypatch.setattr(sys, "platform", "linux")
    assert module.default_jobs() == 100
    monkeypatch.setattr(sys, "platform", "win32")
    assert module.default_jobs() == 61
    monkeypatch.setattr(os, "process_cpu_count", lambda: None)
    assert module.default_jobs() == 1


def test_find_records(session: Path, tmp_path: Path) -> None:
    for place in ("b", "a/deep", "a/x.partial"):
        shutil.copytree(session, tmp_path / place / session.name)
    shutil.move(tmp_path / "b" / session.name, tmp_path / "b" / "other")
    records = tmp_path / "b" / "other" / "records"
    (records / "0002_shot").rename(records / "0002_shot.partial")
    (records / "0003_shot").rename(records / "0003_missed")
    deep = tmp_path / "a" / "deep" / session.name / "records"
    found = find_records([tmp_path, tmp_path / "b"])
    assert found == [*(deep / f"000{n}_shot" for n in (1, 2, 3)), records / "0001_shot"]
    assert find_records([tmp_path], {2}) == [deep / "0002_shot"]


# ---------------------------------------------------------------- the stored detections


def test_a_worker_uses_the_stored_detections(
    records: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A module with the interface of ``flopshot.analysis.detectstore``."""
    from flopshot.analysis.detect import ClassicDetector

    class StoredDetector(ClassicDetector):
        def __init__(self, folder: Path | None = None, detector: Any = None) -> None:
            super().__init__()
            self.hits = self.misses = 0
            self.kept: dict[Any, Any] = {}

        def detect(self, image: Any, context: Any) -> Any:
            key = (image.tobytes(), repr(context))
            if key in self.kept:
                self.hits += 1
            else:
                self.misses += 1
                self.kept[key] = super().detect(image, context)
            return self.kept[key]

    store = types.ModuleType("flopshot.analysis.detectstore")
    store.StoredDetector = StoredDetector  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, store.__name__, store)
    options = module._Options(pickle.dumps(usual_values), "auto", True, True)
    work = module._Work(options)
    first, second = work.one(records[0]), work.one(records[0])
    assert first.error is None and first.value == second.value
    assert (first.detections_stored, first.detections_made) == (0, 2)
    assert (second.detections_stored, second.detections_made) == (2, 0)
    run = module.Evaluation(
        [module.RecordResult("s", n, records[0]) for n in (1, 2)], jobs=1, wall_s=1.0
    )
    for result, answer in zip(run.results, (first, second), strict=True):
        module._take(run, result, answer)
    assert "Detections of 2 frames from the store, 2 frames detected." in run.text()


# ---------------------------------------------------------------- the end of the processes


@pytest.fixture
def lines(monkeypatch: pytest.MonkeyPatch) -> Iterator[socket.socket]:
    server = socket.create_server(("127.0.0.1", 0))
    server.settimeout(LIMIT_S)
    monkeypatch.setenv(targets.PORT, str(server.getsockname()[1]))
    yield server
    server.close()


def _closed(line: socket.socket) -> bool:
    """True when the process of the other side is at its end."""
    line.settimeout(LIMIT_S)
    try:
        return line.recv(1) == b""
    except ConnectionError:
        return True


def _command(session: Path, *args: str, **options: Any) -> subprocess.Popen[str]:
    function = f"{targets.__file__}:number_then_wait"
    command = [sys.executable, "-m", "flopshot.evaluate", str(session), "--function", function]
    return subprocess.Popen(
        [*command, "--jobs", "2", "--no-stored-detections", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        **options,
    )


def test_ctrl_c_stops_the_workers_at_once(records: list[Path], lines: socket.socket) -> None:
    def ctrl_c(_index: int, _result: module.RecordResult) -> None:
        signal.raise_signal(signal.SIGINT)

    start = time.monotonic()
    with pytest.raises(KeyboardInterrupt):
        _run(records, targets.number_then_wait, jobs=2, done=ctrl_c)
    assert time.monotonic() - start < LIMIT_S and _no_worker_left()
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler


def test_an_error_of_the_caller_stops_the_workers(
    records: list[Path], lines: socket.socket
) -> None:
    def fails(_index: int, _result: module.RecordResult) -> None:
        raise KeyError("the caller")

    with pytest.raises(KeyError):
        _run(records, targets.number_then_wait, jobs=2, done=fails)
    assert _no_worker_left()


@pytest.mark.skipif(sys.platform == "win32", reason="sends SIGINT to a process group")
def test_ctrl_c_of_the_command_keeps_the_finished_records(
    session: Path, tmp_path: Path, lines: socket.socket
) -> None:
    out = tmp_path / "out.jsonl"
    out.write_text("old\n", encoding="utf-8")
    command = _command(session, "--out", str(out), start_new_session=True)
    try:
        workers = [lines.accept()[0] for _ in range(2)]  # the first record is complete
        os.killpg(command.pid, signal.SIGINT)
        stdout, stderr = command.communicate(timeout=LIMIT_S)
    finally:
        command.kill()
    assert (command.returncode, stdout) == (130, "")
    part = tmp_path / "out.jsonl.partial"
    assert stderr == f"flopshot-evaluate: stopped by Ctrl+C. 1 records are complete: {part}\n"
    assert all(_closed(line) for line in workers)
    assert out.read_text(encoding="utf-8") == "old\n"
    assert [json.loads(line)["value"] for line in part.read_text("utf-8").splitlines()] == [1]


def test_no_worker_stays_when_the_main_process_is_killed(
    session: Path, lines: socket.socket
) -> None:
    command = _command(session)
    try:
        workers = [lines.accept()[0] for _ in range(2)]
        command.kill()  # SIGKILL, TerminateProcess: no code of the command runs any more
        assert all(_closed(line) for line in workers)
    finally:
        command.kill()
        command.communicate(timeout=LIMIT_S)


# ---------------------------------------------------------------- the command


def test_the_command_writes_one_line_for_each_record(
    session: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "neighbour.py").write_text("FACTOR = 10\n", encoding="utf-8")
    variant = tmp_path / "variant.py"
    variant.write_text(
        "import numpy as np\nfrom neighbour import FACTOR\n"
        "def values(inp, detector):\n"
        "    if inp.record.number == 3:\n        raise ValueError('three')\n"
        "    return {'n': np.int64(FACTOR * inp.record.number), 'nan': float('nan')}\n",
        encoding="utf-8",
    )
    out = tmp_path / "new" / "out.jsonl"
    args = [str(session), "--no-stored-detections", "--jobs", "2", "--function"]
    args.append(f"{variant}:values")
    assert main([*args, "--records", "2-3", "--out", str(out)]) == 1
    text = capsys.readouterr()
    assert text.out.startswith("2 shots in ") and "1 with an error" in text.out
    assert "record 0003" in text.err and "ValueError: three" in text.err
    second, third = (json.loads(line) for line in out.read_text("utf-8").splitlines())
    folder = session.resolve() / "records"
    head = {"session": session.name, "record": 2, "folder": str(folder / "0002_shot")}
    assert second == {**head, "error": None, "value": {"n": 20, "nan": None}}
    assert (third["record"], third["error"], third["value"]) == (3, "ValueError: three", None)
    # Without --out: only the lines are on the standard output.
    assert main([*args, "--records", "1"]) == 0
    text = capsys.readouterr()
    assert json.loads(text.out)["value"]["n"] == 10 and "1 shots in" in text.err


def test_the_command_refuses(
    session: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(tmp_path / "no")]) == 3
    assert main([str(session), "--records", "99"]) == 3
    assert main([str(session), "--jobs", "0"]) == 2
    assert main([str(session), "--out", str(session / "out.jsonl")]) == 2
    assert not (session / "out.jsonl").exists()
    options = ["--no-stored-detections", "--jobs", "1"]
    assert main([str(session), "--function", f"{tmp_path / 'no.py'}:f", *options]) == 3
    assert "a worker cannot start" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main([str(session), "--records", "3-1"])
