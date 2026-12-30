"""``flopshot.evaluate`` and the command ``flopshot-evaluate`` (issue #582).

The session: 3 small full swings of ``flopshot.synth``. The tests do not use the store of the
detections of the user: they give ``stored_detections=False`` or a store of their own.
"""

from __future__ import annotations

import contextlib
import io
import json
import multiprocessing
import os
import pickle
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import types
from collections.abc import Callable, Iterator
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


# ---------------------------------------------------------------- the start of the workers


@pytest.fixture
def bad_starts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[str], None]:
    """The workers with these numbers end at their start."""

    def use(numbers: str) -> None:
        folder = tmp_path / "starts"
        folder.mkdir()
        monkeypatch.setenv(targets.FOLDER, str(folder))
        monkeypatch.setenv(targets.BAD_STARTS, numbers)
        monkeypatch.setattr(module, "_worker", targets.ends_at_its_start)

    return use


def test_a_worker_that_ends_at_its_start_is_replaced(
    records: list[Path], bad_starts: Callable[[str], None]
) -> None:
    # 1 and 2 are lost, 3 ends in the second record, 4 and 5 are lost: never 3 one after the other.
    bad_starts("1,2,4,5")
    run = _run(records, targets.second_ends_the_process, jobs=1)
    assert [r.value for r in run.results] == [1, None, 3] and len(run.errors) == 1
    assert _no_worker_left()


def test_too_many_workers_that_end_at_their_start_keep_the_results(
    session: Path,
    records: list[Path],
    tmp_path: Path,
    bad_starts: Callable[[str], None],
    capsys: pytest.CaptureFixture[str],
) -> None:
    bad_starts("2,3,4")
    out = tmp_path / "out.jsonl"
    out.write_text("old\n", encoding="utf-8")
    args = [str(session), "--jobs", "1", "--no-stored-detections", "--out", str(out)]
    args += ["--function", f"{targets.__file__}:second_ends_the_process"]
    assert main(args) == 3
    text = capsys.readouterr()
    part = tmp_path / "out.jsonl.partial"
    assert text.out == "" and f"2 records are complete: {part}" in text.err
    assert "3 worker processes one after the other ended at their start (exit code 9)" in text.err
    assert "__main__" not in text.err  # a worker started: this is not the reason
    lines = [json.loads(line) for line in part.read_text("utf-8").splitlines()]
    assert [line["value"] for line in lines] == [1, None]
    assert out.read_text("utf-8") == "old\n"
    # The function of Python.
    shutil.rmtree(tmp_path / "starts")
    bad_starts("2,3,4")
    with pytest.raises(EvaluationError, match="ended at their start") as error:
        _run(records, targets.second_ends_the_process, jobs=1)
    assert [r.value for r in error.value.finished] == [1, None] and _no_worker_left()


@pytest.mark.parametrize("late", [False, True])
def test_ctrl_c_while_a_worker_starts_is_not_an_error_of_the_start(
    records: list[Path],
    bad_starts: Callable[[str], None],
    monkeypatch: pytest.MonkeyPatch,
    late: bool,
) -> None:
    """As on Windows: Ctrl+C ends the workers that start. ``late``: before the main process gets
    it."""
    bad_starts("1,2,3")
    start, count = module._start_worker, 0

    def pressed(options: Any) -> Any:
        nonlocal count
        count += 1
        worker = start(options)
        if count == module.STARTS_MAX:
            worker.process.join(LIMIT_S)
            if late:
                threading.Timer(0.1, signal.raise_signal, [signal.SIGINT]).start()
            else:
                signal.raise_signal(signal.SIGINT)
        return worker

    monkeypatch.setattr(module, "_start_worker", pressed)
    monkeypatch.setattr(module, "_LATE_CTRL_C_S", 5.0)
    with pytest.raises(KeyboardInterrupt):
        _run(records, targets.second_fails, jobs=1)
    assert count == module.STARTS_MAX and _no_worker_left()


def test_a_start_that_the_system_refuses_is_tried_again(
    records: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    start, count = module._start_worker, 0

    def refused(options: Any) -> Any:
        nonlocal count
        count += 1
        if count < module.STARTS_MAX:
            raise BrokenPipeError("the new process ended")
        return start(options)

    monkeypatch.setattr(module, "_start_worker", refused)
    assert [r.value for r in _run(records, targets.second_fails, jobs=1).results] == [1, None, 3]
    count = -100
    with pytest.raises(EvaluationError, match="BrokenPipeError: the new process ended"):
        _run(records, targets.second_fails, jobs=1)
    assert count == -100 + module.STARTS_MAX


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


def _command(
    session: Path, *args: str, start: tuple[str, str] = ("-m", "flopshot.evaluate"), **options: Any
) -> subprocess.Popen[str]:
    function = f"{targets.__file__}:number_then_wait"
    command = [sys.executable, *start, str(session), "--function", function]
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


#: Windows: the command in a console of its own, where Ctrl+C is not switched off (a process gets
#: that setting from its parent), and the program that presses Ctrl+C in the console of a process.
_WITH_CTRL_C = (
    "import ctypes, sys; ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False); "
    "from flopshot.evaluate import main; raise SystemExit(main(sys.argv[1:]))"
)
_PRESS_CTRL_C = (
    "import ctypes, sys; k = ctypes.windll.kernel32; k.FreeConsole(); "
    "good = k.AttachConsole(int(sys.argv[1])) and k.SetConsoleCtrlHandler(None, True) "
    "and k.GenerateConsoleCtrlEvent(0, 0); raise SystemExit(0 if good else 1)"
)


def _command_with_ctrl_c(session: Path, *args: str) -> subprocess.Popen[str]:
    if sys.platform != "win32":
        return _command(session, *args, start_new_session=True)
    window = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=0)
    return _command(
        session,
        *args,
        start=("-c", _WITH_CTRL_C),
        creationflags=subprocess.CREATE_NEW_CONSOLE,
        startupinfo=window,
    )


def _press_ctrl_c(command: subprocess.Popen[str]) -> None:
    if sys.platform != "win32":
        os.killpg(command.pid, signal.SIGINT)
        return
    press = [sys.executable, "-c", _PRESS_CTRL_C, str(command.pid)]
    subprocess.run(press, check=True, timeout=LIMIT_S)


def test_ctrl_c_of_the_command_keeps_the_finished_records(
    session: Path, tmp_path: Path, lines: socket.socket
) -> None:
    out = tmp_path / "out.jsonl"
    out.write_text("old\n", encoding="utf-8")
    command = _command_with_ctrl_c(session, "--out", str(out))
    try:
        workers = [lines.accept()[0] for _ in range(2)]  # the first record is complete
        _press_ctrl_c(command)
        stdout, stderr = command.communicate(timeout=LIMIT_S)
    finally:
        command.kill()
    part = tmp_path / "out.jsonl.partial"
    assert stderr == f"flopshot-evaluate: stopped by Ctrl+C. 1 records are complete: {part}\n"
    assert (command.returncode, stdout) == (130, "")
    assert all(_closed(line) for line in workers)
    assert out.read_text(encoding="utf-8") == "old\n"
    assert [json.loads(line)["value"] for line in part.read_text("utf-8").splitlines()] == [1]


@pytest.mark.parametrize("place", ["wait", "recv"])
def test_a_wait_that_ctrl_c_interrupts_is_not_a_fault(
    records: list[Path], monkeypatch: pytest.MonkeyPatch, place: str
) -> None:
    """On Windows, Ctrl+C ends a wait of the main thread with an ``InterruptedError``."""
    wait, messages = module.wait, 0

    def interrupted(*args: Any, **kwargs: Any) -> Any:
        nonlocal messages
        ready = wait(*args, **kwargs)
        messages += bool(ready)
        if ready and messages == 2 and place == "wait":  # 1: the start of the worker
            raise InterruptedError(4, "Interrupted function call")
        if ready and messages == 3 - (place == "recv"):
            signal.raise_signal(signal.SIGINT)
            if place == "wait":
                raise InterruptedError(4, "Interrupted function call")
            ready[0].recv()  # the result of the first record is lost, as in such a ``recv``
            ready[0].close()
        return ready

    monkeypatch.setattr(module, "wait", interrupted)
    finished: list[int] = []
    with pytest.raises(KeyboardInterrupt):
        _run(records, targets.second_fails, jobs=1, done=lambda i, _r: finished.append(i))
    assert finished == [] and _no_worker_left()


def test_an_interrupted_wait_without_ctrl_c_loses_no_record(
    records: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    wait, calls = module.wait, 0

    def interrupted(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls % 2:
            raise InterruptedError(4, "Interrupted function call")
        return wait(*args, **kwargs)

    monkeypatch.setattr(module, "wait", interrupted)
    assert [r.value for r in _run(records, targets.second_fails, jobs=2).results] == [1, None, 3]
    assert calls > 2 and _no_worker_left()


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
    folder = session / "records"
    head = {"session": session.name, "record": 2, "folder": str(folder / "0002_shot")}
    assert second == {**head, "error": None, "value": {"n": 20, "nan": None}}
    assert (third["record"], third["error"], third["value"]) == (3, "ValueError: three", None)
    # Without --out: only the lines are on the standard output.
    assert main([*args, "--records", "1"]) == 0
    text = capsys.readouterr()
    assert json.loads(text.out)["value"]["n"] == 10 and "1 shots in" in text.err


def _args(session: Path, function: str, *more: str) -> list[str]:
    name = f"{targets.__file__}:{function}"
    return [str(session), "--no-stored-detections", "--jobs", "2", "--function", name, *more]


def test_a_value_that_json_cannot_show_loses_only_its_record(session: Path, tmp_path: Path) -> None:
    out = tmp_path / "out.jsonl"
    assert main(_args(session, "odd_values", "--out", str(out))) == 1
    first, second, third = (json.loads(line) for line in out.read_bytes().splitlines())
    assert first["value"] is None and "not plain data" in first["error"]
    assert (second["value"], third["value"]) == ("\udc80", [3])


def test_the_standard_output_has_only_the_results_in_utf_8(session: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-m", "flopshot.evaluate", *_args(session, "writes_to_the_output")],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},  # as a file or a pipe on Windows
        timeout=LIMIT_S,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.count(b"\n") == SHOTS and b"\r" not in done.stdout
    lines = [json.loads(line) for line in done.stdout.decode("utf-8").splitlines()]
    assert [(line["record"], line["value"]) for line in lines] == [
        (n + 1, "\u00e9 \u6f22 \udc80") for n in range(SHOTS)
    ]
    for text in (b"from print ", b"from the descriptor", b"from a program"):
        assert done.stderr.count(text) == SHOTS


def test_the_output_of_an_object_without_bytes() -> None:
    with contextlib.redirect_stdout(io.StringIO()) as text:
        module._write_to_standard_output("\u6f22\n")
    assert text.getvalue() == "\u6f22\n"


def test_the_place_of_the_results_is_examined_first(
    session: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def never(*_args: Any, **_options: Any) -> Any:
        raise AssertionError("the evaluation starts")

    monkeypatch.setattr(module, "evaluate", never)
    file = tmp_path / "file"
    file.write_text("old\n", encoding="utf-8")
    before = _files(tmp_path)
    outs = [tmp_path, file / "out.jsonl", file / "new" / "out.jsonl", tmp_path / ("x" * 300)]
    for out in outs:
        assert main([str(session), "--out", str(out)]) == 3
        assert "--out cannot be written: " in capsys.readouterr().err

    def refused(*_args: Any, **_options: Any) -> None:
        raise PermissionError(13, "a different program uses the file")

    monkeypatch.setattr(module, "rename_with_retry", refused)  # as on Windows
    assert main([str(session), "--out", str(file)]) == 3
    monkeypatch.undo()
    assert _files(tmp_path) == before and file.read_text("utf-8") == "old\n"
    for out in (file, tmp_path / "a" / "b" / "out.jsonl"):  # these are good, and nothing stays
        module._examine_out(out)
    assert _files(tmp_path) == before


@pytest.mark.skipif(sys.platform != "win32", reason="Windows does not replace such a file")
def test_a_file_that_a_program_uses_is_refused_on_windows(tmp_path: Path) -> None:
    file = tmp_path / "out.jsonl"
    file.write_text("old\n", encoding="utf-8")
    module._examine_out(file)
    with file.open("rb"), pytest.raises(PermissionError):
        module._examine_out(file)
    file.chmod(0o444)
    with pytest.raises(PermissionError):
        module._examine_out(file)
    file.chmod(0o666)
    assert file.read_text("utf-8") == "old\n" and list(tmp_path.iterdir()) == [file]


def test_the_results_are_not_lost_when_the_file_cannot_be_written_at_the_end(
    session: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv(targets.FOLDER, str(tmp_path))
    out, near = tmp_path / "out.jsonl", tmp_path / "out.jsonl.1"
    near.write_text("of a person\n", encoding="utf-8")
    assert main(_args(session, "out_is_a_folder", "--out", str(out))) == 3
    text = capsys.readouterr()
    near = tmp_path / "out.jsonl.2"
    assert text.out == "" and "3 shots in" in text.err
    assert "--out cannot be written" in text.err and f"in this place: {near}" in text.err
    assert [json.loads(x)["value"] for x in near.read_text("utf-8").splitlines()] == [1, 2, 3]
    # The folder is not there any more: the standard output.
    out = tmp_path / "new" / "out.jsonl"
    assert main(_args(session, "out_has_no_folder", "--out", str(out))) == 3
    text = capsys.readouterr()
    assert [json.loads(line)["value"] for line in text.out.splitlines()] == [1, 2, 3]
    assert "in this place: the standard output" in text.err


def test_an_error_that_nobody_expects_keeps_the_finished_records(
    session: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    take, count = module._take, 0

    def fails(*args: Any) -> None:
        nonlocal count
        count += 1
        if count == 3:
            raise MemoryError
        take(*args)

    monkeypatch.setattr(module, "_take", fails)
    out = tmp_path / "out.jsonl"
    with pytest.raises(MemoryError):
        main(_args(session, "second_fails", "--out", str(out)))
    assert len((tmp_path / "out.jsonl.partial").read_text("utf-8").splitlines()) == 2
    assert not out.exists() and _no_worker_left()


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
