"""The headless runner flopshot-record in --sim mode, as a separate process."""

from __future__ import annotations

import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from integration_rig import session_folder

from flopshot.storage.reader import read_session

HOST_DIR = Path(__file__).resolve().parents[1]


def test_runner_in_sim_mode_quits_cleanly(tmp_path: Path) -> None:
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "flopshot.runner.cli",
            "--sim",
            "--every",
            "0.6",
            "--data-root",
            str(tmp_path),
        ],
        cwd=HOST_DIR,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
    )
    lines: queue.Queue[str] = queue.Queue()
    assert proc.stdout is not None and proc.stdin is not None

    def read() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            lines.put(line)

    threading.Thread(target=read, daemon=True).start()
    seen: list[str] = []

    def wait_line(text: str, timeout: float = 20.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                line = lines.get(timeout=0.1)
            except queue.Empty:
                continue
            seen.append(line)
            if text in line:
                return
        proc.kill()
        pytest.fail(f"no line with {text!r}; output:\n{''.join(seen)}")

    try:
        # The first line comes after the start of Python and the imports: on a busy computer
        # this took more than 20 s. A longer wait limit only (no time is checked).
        wait_line("does not arm the strobe", timeout=60.0)
        wait_line(" PASS ")
        proc.stdin.write("m\n")
        proc.stdin.flush()
        wait_line("MISSED")
        proc.stdin.write("f\n")
        proc.stdin.flush()
        wait_line("labels: false trigger")
        proc.stdin.write("q\n")
        proc.stdin.flush()
        wait_line("Counts:")
        assert proc.wait(timeout=20) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
    data = read_session(session_folder(tmp_path))
    assert data.info.end_utc is not None and data.partial == []
    assert data.info.counts.missed == 1 and data.info.counts.shots >= 1


class NoKeys:
    def get(self, timeout: float) -> str | None:
        time.sleep(timeout)
        return None


def test_runner_prints_in_the_main_thread_and_ends_after_seconds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review core-runtime 2: the core only puts its events in a queue; the main thread
    prints them. A console that waits cannot stop the core."""
    from flopshot.runner import cli

    threads: set[str] = set()
    original = cli.print_event

    def spy(event: object) -> None:
        threads.add(threading.current_thread().name)
        original(event)

    monkeypatch.setattr(cli, "print_event", spy)
    code = cli.main(
        ["--sim", "--every", "0.4", "--seconds", "2.5", "--data-root", str(tmp_path)],
        keys=NoKeys(),
    )
    assert code == 0
    assert threads == {threading.main_thread().name}
    text = capsys.readouterr().out
    assert " PASS " in text and "Counts:" in text and "session ended" in text
    assert read_session(session_folder(tmp_path)).info.end_utc is not None


def test_a_text_of_the_opengolfsim_output_is_printed_one_time(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Many changes of the status do not change the text. The same line again looks as if the
    shot went two times (review of #461)."""
    from flopshot.core import outputs as out
    from flopshot.runner import cli

    def status(text: str, device: str = "ready") -> out.OpenGolfSimStatus:
        return out.OpenGolfSimStatus(
            1, True, True, "127.0.0.1", 4000, "sent", text, device_status=device
        )

    events = cli.EventQueue()
    for event in (status("1 sent"), status("1 sent", "busy"), out.Message(1, "info", "a", "b")):
        events.put(event)
    cli.print_queued(events)
    for event in (status("1 sent"), status("2 sent"), status("1 sent")):
        events.put(event)
    cli.print_queued(events)
    lines = [line.split(" ", 1)[1] for line in capsys.readouterr().out.splitlines()]
    assert lines == ["ogs     1 sent", "INFO    a: b", "ogs     2 sent", "ogs     1 sent"]


def test_runner_exits_with_1_after_an_end_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review core-runtime 7."""
    from flopshot.core import app as app_mod
    from flopshot.runner import cli

    real = app_mod.finish_session

    def failing(*args: object, **kwargs: object) -> object:
        info, _ = real(*args, **kwargs)  # type: ignore[arg-type]
        return info, "the storage writer did not stop in 60 s"

    monkeypatch.setattr(app_mod, "finish_session", failing)
    code = cli.main(["--sim", "--seconds", "0.3", "--data-root", str(tmp_path)], keys=NoKeys())
    assert code == 1
    assert "ERROR   the storage writer did not stop" in capsys.readouterr().out


def test_runner_session_in_use_gives_a_clear_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from flopshot.core.app import CaptureApp
    from flopshot.runner import cli
    from flopshot.storage.session import SessionInUseError

    def in_use(self: object) -> None:
        raise SessionInUseError("session.lock is held")

    monkeypatch.setattr(CaptureApp, "start", in_use)
    code = cli.main(["--sim", "--seconds", "0.3", "--data-root", str(tmp_path)], keys=NoKeys())
    assert code == 1
    assert cli.IN_USE_TEXT in capsys.readouterr().out


def test_runner_continues_a_session_with_no_end(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Issue #428: ``--continue`` uses the folder of the session and makes no new session."""
    from flopshot.runner import cli
    from flopshot.storage.session import Session

    session = Session.create(tmp_path / "data", "crashed")
    session.close()
    args = ["--sim", "--seconds", "0.3", "--continue", str(session.folder)]
    assert cli.main(args, keys=NoKeys()) == 0
    assert "The session continues: it has 0 records." in capsys.readouterr().out
    data = read_session(session_folder(tmp_path / "data"))
    assert data.info.end_utc is not None and data.info.name == "crashed"
    with pytest.raises(SystemExit):
        cli.main([*args, "--play", str(session.folder)], keys=NoKeys())
    # The session has an end now: refused, and no file changes.
    before = {p: p.read_bytes() for p in session.folder.rglob("*") if p.is_file()}
    assert cli.main(args, keys=NoKeys()) == 1
    assert "cannot continue: it has an end" in capsys.readouterr().out
    assert {p: p.read_bytes() for p in session.folder.rglob("*") if p.is_file()} == before


@pytest.mark.skipif(sys.platform == "win32", reason="SIGINT to a child process: POSIX only")
def test_runner_ctrl_c_twice_still_ends_the_session(tmp_path: Path) -> None:
    """Review core-runtime 4 (reviewer script sigint.py): the second Ctrl+C came during
    app.end() and left the session without its end."""
    import signal

    proc = subprocess.Popen(
        [sys.executable, "-m", "flopshot.runner.cli", "--sim", "--every", "0.5"]
        + ["--data-root", str(tmp_path)],
        cwd=HOST_DIR,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
    )
    try:
        time.sleep(3.0)
        proc.send_signal(signal.SIGINT)
        time.sleep(0.15)
        proc.send_signal(signal.SIGINT)
        out, _ = proc.communicate(timeout=60)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == 0, out
    assert "Traceback" not in out
    data = read_session(session_folder(tmp_path))
    assert data.info.end_utc is not None and data.partial == []


def test_blocked_console_does_not_stop_the_core(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review core-runtime 2 (reviewer script stream_load.py block): a console that waits
    (QuickEdit) blocked the listener and so the core thread. Now the main thread prints:
    while it waits, the core still completes and writes records."""
    from flopshot.core import app as app_mod
    from flopshot.core import commands as cmd
    from flopshot.runner import cli, simulate

    made: dict[str, Any] = {}
    real_app, real_sim = app_mod.CaptureApp, simulate.make_sim_setup

    class SpyApp(real_app):  # type: ignore[misc, valid-type]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            made["app"] = self

    def spy_sim(*args: Any, **kwargs: Any) -> Any:
        made["sim"] = real_sim(*args, **kwargs)
        made["sim"].server.controller.settings["lockout_ms"] = 100
        return made["sim"]

    monkeypatch.setattr(app_mod, "CaptureApp", SpyApp)
    monkeypatch.setattr(simulate, "make_sim_setup", spy_sim)
    original = cli.print_event
    written_while_blocked: list[int] = []

    def finished() -> int:
        return len([p for p in tmp_path.glob("*/records/*") if not p.name.endswith(".partial")])

    def blocking(event: object) -> None:
        if not written_while_blocked and " PASS " in (cli.describe(event) or ""):
            # The console waits until 3 more records are written (at most 10 s); shots
            # continue (the simulator and the trigger here). Before: a fixed wait of 4 s.
            before = finished()
            end = time.monotonic() + 10.0
            while time.monotonic() < end and finished() - before < 3:
                made["sim"].server.controller.test_ready()
                made["app"].command(cmd.ManualTrigger())
                time.sleep(0.5)
            written_while_blocked.append(finished() - before)
        original(event)

    monkeypatch.setattr(cli, "print_event", blocking)
    code = cli.main(
        ["--sim", "--every", "0.5", "--seconds", "2", "--data-root", str(tmp_path)],
        keys=NoKeys(),
    )
    assert code == 0
    assert written_while_blocked and written_while_blocked[0] >= 3


def test_the_runner_does_not_learn_the_distance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue #546: this tool has no switch for it and does not show the learned value."""
    from flopshot.core import app as app_mod
    from flopshot.runner import cli

    made: list[Any] = []

    class SpyApp(app_mod.CaptureApp):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            made.append(self)

    monkeypatch.setattr(app_mod, "CaptureApp", SpyApp)
    args = ["--sim", "--every", "5", "--seconds", "0.5", "--data-root", str(tmp_path)]
    assert cli.main(args, keys=NoKeys()) == 0
    assert [a.core.offset.enabled for a in made] == [False]
