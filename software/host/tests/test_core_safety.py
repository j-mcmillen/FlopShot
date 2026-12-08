"""Milestone 3 safety rule: no code path of the core or of the runner arms the strobe.

Three layers: the allowed list of SafeLink, a scan of the source code of core/ and runner/
for an arm command text, and every command and state of the core against a recording link.
The integration tests also check each line that the simulated controller received.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

import pytest
from core_rig import BOOT, Rig, make_hello

from flopshot.core import commands as cmd
from flopshot.core.safety import ALLOWED_COMMANDS, SafeLink, SafetyError, check_command
from flopshot.link.client import ControllerRestart, LinkDisconnected
from flopshot.link.protocol import dumps_record

SRC = Path(__file__).resolve().parents[1] / "src" / "flopshot"
ARM_TEXT = re.compile(r"^\s*(@\d+\s+)?(ready|bench)\b|\bready\s+(auto|bench)\b", re.IGNORECASE)


def is_arm_command(line: str) -> bool:
    """True for a line that would arm or extend the arm: ``ready ...`` or ``bench``."""
    return ARM_TEXT.search(line) is not None


@pytest.mark.parametrize(
    "command",
    [
        "ready",
        "ready 300",
        "READY 30",
        " ready bench 60",
        "ready auto 300",
        "bench",
        "@5 ready",
        "flash 3 12 1000",
        "flashtest",
        "hold",
        "selftest",
        "arm",
        "",
    ],
)
def test_arm_and_flash_commands_are_refused(command: str) -> None:
    with pytest.raises(SafetyError):
        check_command(command)


def test_allowed_commands() -> None:
    assert {"ready", "bench", "arm", "flash", "flashtest", "hold"}.isdisjoint(ALLOWED_COMMANDS)
    for command in ("stop", "dump 10", "get", "set flash_count 4", "trig", "clock"):
        assert check_command(command) == command

    class Recorder:
        def __init__(self) -> None:
            self.sent: list[str] = []

        def request(self, command: str, timeout: float | None = None) -> Any:
            self.sent.append(command)

    rec = Recorder()
    link = SafeLink(rec)
    link.request("stop")
    with pytest.raises(SafetyError):
        link.request("ready 300")
    assert rec.sent == ["stop"]


def _string_constants(path: Path) -> list[tuple[int, str]]:
    """The text constants of a module, without the operands of comparisons (for example
    ``rec.state == "ready"`` reads a state record; it sends nothing)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    compared = {
        id(sub)
        for node in ast.walk(tree)
        if isinstance(node, ast.Compare)
        for sub in ast.walk(node)
    }
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in compared
    ]


def test_no_arm_command_text_in_core_or_runner() -> None:
    files = sorted((SRC / "core").rglob("*.py")) + sorted((SRC / "runner").rglob("*.py"))
    assert len(files) > 5
    found = [
        f"{p.relative_to(SRC)}:{line}: {text!r}"
        for p in files
        for line, text in _string_constants(p)
        if is_arm_command(text)
    ]
    assert found == []


def test_scan_finds_an_arm_command(tmp_path: Path) -> None:
    module = tmp_path / "m.py"
    module.write_text('link.request("ready 300")\nif state == "ready":\n    pass\n', "utf-8")
    assert [t for _, t in _string_constants(module) if is_arm_command(t)] == ["ready 300"]
    assert is_arm_command("ready 300") and is_arm_command("@12 ready auto 300")
    assert is_arm_command("ready bench 60") and is_arm_command("bench")
    assert not is_arm_command("Push Ready again.") and not is_arm_command("stop")


def test_no_core_path_sends_an_arm_command(tmp_path: Any) -> None:
    """Every user command, a restart, a fault, a disk below 2 GB while armed, the end."""
    rig = Rig(tmp_path)
    rig.link.settings["flash_count"] = 5
    rig.ready()
    rig.feed([dumps_record({"t": "state", "state": "ready", "mode": "normal", "seconds": 300})])
    for command in (
        cmd.MissedShot(),
        cmd.ToggleReport("false_trigger"),
        cmd.ToggleReport("bad_capture"),
        cmd.UndoLabel(),
        cmd.SetCurrent("club", "DR"),
        cmd.ApplyCurrent(),
        cmd.SetNote("x"),
        cmd.ManualTrigger(),
        cmd.StopController(),
    ):
        rig.core.handle(command)
        rig.run_jobs()
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    rig.at(7.0)
    rig.feed([dumps_record({"t": "fault", "text": "FAULT"})])
    rig.free_gb = 1.0
    rig.core.armed = True
    rig.core.check_disk()
    rig.run_jobs()
    rig.link.settings["flash_count"] = 3  # the defaults after the restart: the core sets 5
    rig.core.handle(ControllerRestart(rig.clock.now_ns(), BOOT, 9, make_hello(9), 1))
    rig.run_jobs()
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "tcp", "x"))
    rig.core.handle(cmd.EndSession())
    sent = rig.link.commands
    assert {"get", "dump", "trig", "stop", "set"} <= {c.split()[0] for c in sent}
    assert not [c for c in sent if is_arm_command(c)]
    assert {c.split()[0] for c in sent} <= ALLOWED_COMMANDS
