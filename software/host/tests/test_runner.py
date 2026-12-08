"""The headless runner flopshot-record in --sim mode, as a separate process."""

from __future__ import annotations

import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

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
        wait_line("does not arm the strobe")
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
