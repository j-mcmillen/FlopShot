"""The safety rule of the link: only the arm manager (core/arm.py) arms the strobe.

Layers: the allowed list of SafeLink (no arm command), the arm-only list of ArmLink, a scan of
the source code of the package for an arm command text (only core/arm.py may have it), and
every command and state of the core without Ready against a recording link. The integration
tests also check each line that the simulated controller received (the ``sim_setup``
fixture; the arm tests use ``arm_sim_setup``).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

import pytest
from core_rig import BOOT, Rig, make_hello

from flopshot.core import commands as cmd
from flopshot.core.safety import (
    ALLOWED_COMMANDS,
    ArmLink,
    SafeLink,
    SafetyError,
    check_arm_command,
    check_command,
)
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
    """The text constants of a module that could be sent. Not: the operands of comparisons
    (for example ``rec.state == "ready"`` reads a state record), the docstrings, and the
    values of a ``Literal[...]`` type (for example the arm state name "bench")."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skipped: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            skipped.update(id(sub) for sub in ast.walk(node))
        elif isinstance(node, ast.Subscript) and _name(node.value) == "Literal":
            skipped.update(id(sub) for sub in ast.walk(node.slice))
        elif isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        ) and (body := node.body):
            first = body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                skipped.add(id(first.value))
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in skipped
    ]


def _name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


#: The only module that may have the text of an arm command. The simulator is the controller
#: side: it reads the commands, it does not send them.
ARM_MODULE = SRC / "core" / "arm.py"
NOT_SCANNED = (SRC / "sim",)


def _scanned_files() -> list[Path]:
    return [
        p
        for p in sorted(SRC.rglob("*.py"))
        if p != ARM_MODULE and not any(p.is_relative_to(d) for d in NOT_SCANNED)
    ]


def test_only_the_arm_manager_has_arm_command_text() -> None:
    """core/, runner/, ui/ (milestone 4), link/, storage/, cameras/: no arm command text."""
    files = _scanned_files()
    assert any(p.is_relative_to(SRC / "runner") for p in files)
    assert any(p.is_relative_to(SRC / "core") for p in files)
    found = [
        f"{p.relative_to(SRC)}:{line}: {text!r}"
        for p in files
        for line, text in _string_constants(p)
        if is_arm_command(text)
    ]
    assert found == []


def test_the_arm_manager_has_the_three_arm_commands() -> None:
    texts = [t for _, t in _string_constants(ARM_MODULE)]
    for prefix in ("ready ", "ready auto ", "ready bench "):
        assert prefix in texts
    # The manager sends them only through its ArmLink: no other module makes one.
    makers = []
    for p in sorted(SRC.rglob("*.py")):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _name(node.func) == "ArmLink":
                makers.append(p.relative_to(SRC).as_posix())
    assert makers == ["core/arm.py"]


@pytest.mark.parametrize(
    ("command", "ok"),
    [
        ("ready 300", True),
        ("ready auto 300", True),
        ("ready bench 60", True),
        ("  ready  600 ", True),
        ("ready 1", True),
        ("ready 0", False),
        ("ready 601", False),
        ("ready", False),
        ("ready auto", False),
        ("ready normal 30", False),
        ("ready 30 30", False),
        ("ready -5", False),
        ("ready 3e2", False),
        ("READY 30", False),
        ("@4 ready 30", False),
        ("stop", False),
        ("set flash_count 4", False),
        ("ready bench 60\nready 300", False),
        ("ready \u0663\u0660", False),  # Arabic-Indic digits are digits for str.isdigit
    ],
)
def test_arm_link_allows_only_the_arm_commands(command: str, ok: bool) -> None:
    if ok:
        assert check_arm_command(command) == " ".join(command.split())
    else:
        with pytest.raises(SafetyError):
            check_arm_command(command)


def test_arm_link_close_refuses_and_waits() -> None:
    import threading
    import time

    started, release = threading.Event(), threading.Event()
    sent: list[str] = []

    class Slow:
        def request(self, command: str, timeout: float | None = None) -> Any:
            sent.append(command)
            started.set()
            release.wait(2.0)
            return "reply"

    link = ArmLink(Slow())
    worker = threading.Thread(target=lambda: link.request("ready 300"))
    worker.start()
    assert started.wait(2.0)
    closed_at: list[float] = []
    closer = threading.Thread(target=lambda: (link.close(), closed_at.append(time.monotonic())))
    closer.start()
    time.sleep(0.1)
    assert closed_at == []  # close() waits for the arm command on its way
    release.set()
    closer.join(2.0)
    worker.join(2.0)
    assert closed_at and link.closed
    with pytest.raises(SafetyError):
        link.request("ready 300")
    assert sent == ["ready 300"]
    with pytest.raises(SafetyError):
        ArmLink(Slow()).request("stop")  # stop goes through SafeLink


#: The UI (flopshot.ui) talks to the core only through ``CaptureApp.command`` and the
#: read-only accessors (contract sections 1 and 4). These names give a way around the arm
#: manager: the UI must not use them.
UI_FORBIDDEN_NAMES = frozenset(
    {"ArmLink", "SafeLink", "LinkClient", "ArmManager", "Requester", "Core", "Jobs"}
)
#: Calls and attributes that reach the link, the transport or the core object of CaptureApp.
UI_FORBIDDEN_CALLS = frozenset({"request", "write_line", "check_arm_command", "check_command"})
UI_FORBIDDEN_ATTRIBUTES = frozenset({"core", "transport", "link_log", "services", "writer"})
#: Modules of the core and the link that the UI must not import. ui/app.py makes the
#: transport of the session (contract section 6): only it imports flopshot.link.transport.
UI_FORBIDDEN_MODULES = ("flopshot.core.safety", "flopshot.core.arm", "flopshot.core.core")
UI_LINK_IMPORTS = {"app.py": {"flopshot.link.transport"}}


def _ui_violations(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    allowed_link = UI_LINK_IMPORTS.get(path.name, set())
    for node in ast.walk(tree):
        where = f"{path.name}:{getattr(node, 'lineno', 0)}"
        if isinstance(node, ast.ImportFrom | ast.Import):
            modules = (
                [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else [a.name for a in node.names]
            )
            names = [a.name for a in node.names]
            for module in modules:
                full = [module] + [f"{module}.{n}" for n in names]
                if any(m.startswith(UI_FORBIDDEN_MODULES) for m in full):
                    found.append(f"{where}: import {module}")
                if module.startswith("flopshot.link") and module not in allowed_link:
                    found.append(f"{where}: import {module}")
            found += [f"{where}: import {n}" for n in names if n in UI_FORBIDDEN_NAMES]
        elif isinstance(node, ast.Name) and node.id in UI_FORBIDDEN_NAMES:
            found.append(f"{where}: {node.id}")
        elif isinstance(node, ast.Call) and _name(node.func) in UI_FORBIDDEN_CALLS:
            found.append(f"{where}: call {_name(node.func)}()")
        elif isinstance(node, ast.Attribute) and node.attr in UI_FORBIDDEN_ATTRIBUTES:
            found.append(f"{where}: .{node.attr}")
    return found


def test_the_ui_is_in_the_scan_and_never_reaches_the_link() -> None:
    """flopshot.ui (milestone 4): no arm command text (the scan above covers it), no request
    to the link, no ArmLink or SafeLink, no way around the arm manager."""
    ui = sorted((SRC / "ui").rglob("*.py"))
    assert len(ui) > 15
    assert set(ui) <= set(_scanned_files())
    arm_text = [
        f"{p.name}:{n}: {t!r}" for p in ui for n, t in _string_constants(p) if is_arm_command(t)
    ]
    assert arm_text == []
    assert [v for p in ui for v in _ui_violations(p)] == []


def test_the_ui_scan_finds_a_way_around_the_arm_manager(tmp_path: Path) -> None:
    module = tmp_path / "w.py"
    module.write_text(
        "from flopshot.core.safety import ArmLink\n"
        "from flopshot.link.client import LinkClient\n"
        "import flopshot.core.arm\n"
        "proxy.app.core.handle(x)\n"
        "proxy.app.link.request('stop')\n"
        "ArmLink(link)\n",
        "utf-8",
    )
    found = _ui_violations(module)
    assert any("flopshot.core.safety" in v for v in found)
    assert any("flopshot.link.client" in v for v in found)
    assert any("flopshot.core.arm" in v for v in found)
    assert any(".core" in v for v in found)
    assert any("call request()" in v for v in found)
    assert any(v.endswith(": ArmLink") for v in found)


def test_scan_finds_an_arm_command(tmp_path: Path) -> None:
    module = tmp_path / "m.py"
    module.write_text('link.request("ready 300")\nif state == "ready":\n    pass\n', "utf-8")
    assert [t for _, t in _string_constants(module) if is_arm_command(t)] == ["ready 300"]
    assert is_arm_command("ready 300") and is_arm_command("@12 ready auto 300")
    assert is_arm_command("ready bench 60") and is_arm_command("bench")
    assert not is_arm_command("Push Ready again.") and not is_arm_command("stop")


def test_no_core_path_sends_an_arm_command(tmp_path: Any) -> None:
    """Every user command except Ready and BenchArm, a restart, a fault, a disk below 2 GB
    while armed (by somebody else), the end: no arm command."""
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
        cmd.UserActivity(),  # the arm is not the app's arm: no extension
        cmd.Stop(),
        cmd.SetArmTime(120),
        cmd.BenchArm(60, confirmed=False),
        cmd.AcknowledgeFault(),
        cmd.SetPreview(True),
        cmd.SetPreview(False),
        cmd.ReadSettings(),
        cmd.ChangeSetting("flash_count", 4),
        cmd.SetCameraControls("a", {"exposure": -7.0}),
        cmd.Reconnect("controller"),
        cmd.Reconnect("a"),
    ):
        rig.core.handle(command)
        rig.run_jobs()
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    rig.at(7.0)
    rig.feed([dumps_record({"t": "fault", "text": "FAULT"})])
    rig.free_gb = 1.0
    rig.state_ready()  # the controller is armed
    rig.core.check_disk()
    rig.run_jobs()
    rig.link.settings["flash_count"] = 3  # the defaults after the restart: the core sets 5
    rig.core.handle(ControllerRestart(rig.clock.now_ns(), BOOT, 9, make_hello(9), 1))
    rig.run_jobs()
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "tcp", "x"))
    rig.core.handle(cmd.EndSession())
    rig.run_jobs()
    sent = rig.link.commands
    assert {"get", "dump", "trig", "stop", "set"} <= {c.split()[0] for c in sent}
    assert not [c for c in sent if is_arm_command(c)]
    assert {c.split()[0] for c in sent} <= ALLOWED_COMMANDS
