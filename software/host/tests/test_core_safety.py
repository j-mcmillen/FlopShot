"""The safety rule of the link: only the arm manager (core/arm.py) arms the strobe.

Layers: the allowed list of SafeLink (no arm command), the arm-only list of ArmLink, a scan of
the source code of the package for an arm command text (only core/arm.py may have it), and
every command and state of the core without Ready against a recording link. The integration
tests also check each line that the simulated controller received (the ``sim_setup``
fixture; the arm tests use ``arm_sim_setup``).
"""

from __future__ import annotations

import ast
import functools
import re
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import Future
from pathlib import Path
from typing import Any

import core_rig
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
from flopshot.link.client import ControllerRestart, LinkDisconnected, LinkReleased
from flopshot.link.protocol import dumps_record
from flopshot.storage.reference import ReferenceSettings

SRC = Path(__file__).resolve().parents[1] / "src" / "flopshot"
ARM_TEXT = re.compile(
    r"^\s*(@\d+\s+)?(ready|bench)\b|\bready\s+(auto|bench|extend)\b", re.IGNORECASE
)
#: The firmware console commands that arm the strobe or fire the emitters (firmware main.c:
#: ``arm``, ``arm bench``, ``flash``, ``flashtest``, ``hold``, ``selftest``). The firmware
#: compares the command word with strcmp: lower case only.
CONSOLE_ARM_TEXT = re.compile(r"^\s*(@\d+\s+)?(arm|flash|flashtest|hold|selftest)\b")
#: Protocol 3 (issues #53 and #54): the command that opens the ball gate, so that a trigger
#: can fire the strobe. Only the arm manager sends it (through its ArmLink).
GATE_TEXT = re.compile(r"^\s*(@\d+\s+)?ball\s+present\b", re.IGNORECASE)
#: Protocol 6 (issue #132): the calibration frames make the strobe flash. The same rule: only
#: the arm manager has the text (anywhere in a text) and sends it.
CAL_FRAMES_TEXT = re.compile(r"\bcalframes\b", re.IGNORECASE)
#: Word constants that are not commands. Exact text, file by file: "flash 1" is still found.
#: The data key ``flash`` of the records (controller-link.md section 4.3, shot record format
#: sections 5.9.3 and 13) has its text in ONE module, storage/fields.py (owner decision of
#: 10 December 2026): the other modules import ``FLASH_KEY``. That module has only constants
#: (test_the_data_key_module_has_only_constants). Other words: the user text "1 flash of 3"
#: of the checks, the marker name "flash" of the radar plot of the UI, and the word lists of
#: the link client (the ack time-outs and the arm guard). The two guard modules check the
#: gate command, so they have its exact text (review finding A9: the text is a literal, not
#: built from words to pass this scan): link/client.py (the runtime guard and the ack
#: time-out) and core/safety.py (the ArmLink). They are the guard; no other module may have
#: the text.
ARM_WORD_ALLOWED: dict[str, frozenset[str]] = {
    "storage/fields.py": frozenset({"flash"}),
    "core/checks.py": frozenset({"flash"}),
    "ui/radar_plot.py": frozenset({"flash"}),
    "link/client.py": frozenset(
        {
            "flash",
            "flashtest",
            "hold",
            "selftest",
            "ready",
            "bench",
            "arm",
            "ball present",
            "calframes",
        }
    ),
    "core/safety.py": frozenset({"ball present"}),
    "output/opengolfsim.py": frozenset({"ready"}),
}
#: The module that holds the data key constants: the only exemption for the data key.
DATA_KEY_MODULE = SRC / "storage" / "fields.py"
#: The names of the data key constants of DATA_KEY_MODULE and their text.
DATA_KEYS = {"FLASH_KEY": "flash"}
FIELDS_MODULE = "flopshot.storage.fields"


def is_arm_command(line: str) -> bool:
    """True for a line that would arm, extend the arm or fire the emitters: ``ready ...``,
    ``bench``, or a firmware console command (``arm``, ``flash``, ``hold``, ...)."""
    return (
        ARM_TEXT.search(line) is not None
        or CONSOLE_ARM_TEXT.search(line) is not None
        or GATE_TEXT.search(line) is not None
        or CAL_FRAMES_TEXT.search(line) is not None
    )


@pytest.mark.parametrize(
    "command",
    [
        "ready",
        "ready 300",
        "READY 30",
        " ready bench 60",
        "ready auto 300",
        "ready extend",
        "ready extend 300",
        "bench",
        "@5 ready",
        "flash 3 12 1000",
        "flashtest",
        "hold",
        "selftest",
        "arm",
        "ball present",
        "calframes",
        "calframes 8",
        "@5 calframes 8",
        "",
    ],
)
def test_arm_and_flash_commands_are_refused(command: str) -> None:
    with pytest.raises(SafetyError):
        check_command(command)


def test_allowed_commands() -> None:
    assert {"ready", "bench", "arm", "flash", "flashtest", "hold", "calframes"}.isdisjoint(
        ALLOWED_COMMANDS
    )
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
    for refused in ("ready 300", "ready extend 300", "calframes 8"):
        with pytest.raises(SafetyError):
            link.request(refused)
    assert rec.sent == ["stop"]


#: The trees of the module texts, see ``_parsed``.
_TREES: dict[str, ast.Module] = {}


def _parsed(text: str) -> ast.Module:
    """The tree of a module text. The scans of this file read each module of the package
    more than one time (also at the collection, for the parameters): one parse for each
    text. No scan changes a tree. The key is the text, not the path: a test that writes a
    file again gets the tree of the new text."""
    if text not in _TREES:
        _TREES[text] = ast.parse(text)
    return _TREES[text]


def _forget_trees() -> None:
    """Let the trees go. They have more than 1.5 million objects. While they exist, each full
    garbage collection in the process examines them and stops all its threads for
    approximately 1 s, also in the tests of other files with cameras in real time (issue #540).
    The list of ``_walk`` contains its tree: without the list, a tree goes at once."""
    for tree in _TREES.values():
        vars(tree).pop("_walked", None)
    _TREES.clear()


@pytest.fixture(scope="module", autouse=True)
def _no_trees_after_the_module() -> Iterator[None]:
    yield
    _forget_trees()


def _tree(path: Path) -> ast.Module:
    return _parsed(path.read_text(encoding="utf-8"))


def _walk(tree: ast.AST) -> list[ast.AST]:
    """The nodes of a tree in the order of ``ast.walk``. The list is kept on the tree: the
    scans walk each tree more than one time, and ``ast.walk`` is the largest cost."""
    nodes: list[ast.AST] | None = getattr(tree, "_walked", None)
    if nodes is None:
        nodes = list(ast.walk(tree))
        tree._walked = nodes  # type: ignore[attr-defined]
    return nodes


@functools.cache
def _key_names_of(text: str) -> dict[str, str]:
    """``_data_key_names`` of a module text, made one time. The callers do not change it."""
    return _data_key_names(_parsed(text))


def _string_constants(path: Path) -> list[tuple[int, str]]:
    """The text constants of a module that could be sent. Not: the direct operands of
    comparisons (for example ``rec.state == "ready"`` reads a state record), the docstrings,
    and the values of a ``Literal[...]`` type (for example the arm state name "bench"). A
    constant deeper in a comparison (``link.request("ready 300").ok == True``) is scanned.

    Also the texts that the code can build from constants (review findings A9 and N18): a
    tuple or a list of two or more text constants (joined with a space, as
    ``" ".join(words)``), a ``+`` of text constants (``"ball " + "present"``), ``str.format``
    and ``%`` of constants, an f-string of constants, and bytes constants
    (``b"ball present"``). A name that the module gives one text constant counts as that
    constant in these forms (``W = "present"; f"ball {W}"``)."""
    return list(_string_constants_of(path.read_text(encoding="utf-8")))


@functools.cache
def _string_constants_of(text: str) -> tuple[tuple[int, str], ...]:
    """``_string_constants`` of a module text, made one time for each text."""
    tree = _parsed(text)
    # A data key constant counts as its text (``FLASH_KEY`` is "flash"), through each import
    # path and each local name (review F2 item 1): thus f"{FLASH_KEY} 1" is found as
    # "flash 1" in each module. Where a name can have both, the data key wins (strict).
    names = {**_constant_names(tree), **_key_names_of(text)}
    skipped: set[int] = set()
    for node in _walk(tree):
        if isinstance(node, ast.Compare):
            for operand in (node.left, *node.comparators):
                if isinstance(operand, ast.Constant):
                    skipped.add(id(operand))
                elif isinstance(operand, ast.Tuple | ast.List | ast.Set):
                    skipped.update(_literal_parts(operand))
        elif isinstance(node, ast.Subscript) and _name(node.value) == "Literal":
            skipped.update(id(sub) for sub in ast.walk(node.slice))
        elif isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        ) and (body := node.body):
            first = body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                skipped.add(id(first.value))
    found = [
        (node.lineno, node.value)
        for node in _walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in skipped
    ]
    # Bytes constants (review N18): a line written to the port without the client.
    found += [
        (node.lineno, node.value.decode("utf-8", errors="replace").strip())
        for node in _walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, bytes)
    ]
    for node in _walk(tree):
        if isinstance(node, ast.Tuple | ast.List) and id(node) not in skipped:
            words = [_text(e, names) for e in node.elts]
            if len(words) >= 2 and all(w is not None for w in words):
                found.append((node.lineno, " ".join(w for w in words if w is not None)))
        elif isinstance(node, ast.BinOp | ast.JoinedStr | ast.Call) and id(node) not in skipped:
            text = _text(node, names)
            if text is not None:
                found.append((node.lineno, text))
                skipped.update(id(n) for n in ast.walk(node))  # not its parts again
    return tuple(found)


def _data_key_names(tree: ast.AST) -> dict[str, str]:
    """The names that can hold a data key constant of storage/fields.py, with its text.
    Strict (review F2 item 1): each import of the name ``FLASH_KEY`` from ANY module, at any
    level (``from .fields import FLASH_KEY``, ``from flopshot.synth.truth import FLASH_KEY``,
    ``... as K``), and each local name that the module assigns from a data key
    (``KEY = FLASH_KEY``, ``KEY = fields.FLASH_KEY``, also in a function and through more
    than one step). ``x.FLASH_KEY`` of any ``x`` counts as the text in ``_text``."""
    found: dict[str, str] = {}
    for node in _walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in DATA_KEYS:
                    found[alias.asname or alias.name] = DATA_KEYS[alias.name]
    changed = True
    while changed:
        changed = False
        for node in _walk(tree):
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign | ast.NamedExpr) and node.value is not None:
                targets, value = [node.target], node.value
            else:
                continue
            text = _data_key_text(value, found)
            for target in targets:
                if text is not None and isinstance(target, ast.Name) and target.id not in found:
                    found[target.id] = text
                    changed = True
    return found


def _data_key_text(node: ast.AST, keys: dict[str, str]) -> str | None:
    """The text of a data key constant: a name of ``keys`` or ``<x>.FLASH_KEY``, else None."""
    if isinstance(node, ast.Name) and node.id in keys:
        return keys[node.id]
    if isinstance(node, ast.Attribute) and node.attr in DATA_KEYS:
        return DATA_KEYS[node.attr]
    return None


def _absolute_module(node: ast.ImportFrom, where: str) -> str:
    """The absolute module name of ``from <module> import ...`` in the package module
    ``where`` (for example "storage/session.py"), also for a relative import."""
    if node.level == 0:
        return node.module or ""
    package = ["flopshot", *where.split("/")[:-1]]
    base = package[: len(package) - (node.level - 1)]
    return ".".join([*base, *([node.module] if node.module else [])])


def _data_key_import_problems(path: Path, where: str) -> list[str]:
    """The imports of a data key constant that are not from flopshot.storage.fields (review
    F2 item 1): ``from <other module> import FLASH_KEY``, a star import of the fields module,
    and ``<x>.FLASH_KEY`` where ``<x>`` is not a name of the fields module."""
    tree = _tree(path)
    problems: list[str] = []
    fields_names: set[str] = set()
    for node in _walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = _absolute_module(node, where)
            for alias in node.names:
                if alias.name in DATA_KEYS and module != FIELDS_MODULE:
                    problems.append(f"{where}:{node.lineno}: {alias.name} from {module}")
                if alias.name == "*" and module == FIELDS_MODULE:
                    problems.append(f"{where}:{node.lineno}: import * from {module}")
                if f"{module}.{alias.name}" == FIELDS_MODULE:
                    fields_names.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == FIELDS_MODULE and alias.asname:
                    fields_names.add(alias.asname)
    for node in _walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in DATA_KEYS:
            value = node.value
            dotted = ast.unparse(value)
            if not (
                (isinstance(value, ast.Name) and value.id in fields_names)
                or dotted == FIELDS_MODULE
            ):
                problems.append(f"{where}:{node.lineno}: {dotted}.{node.attr}")
    return problems


def _constant_names(tree: ast.AST) -> dict[str, str]:
    """The names that the module gives exactly one text constant (``W = "present"``)."""
    values: dict[str, list[str | None]] = {}
    for node in _walk(tree):
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                text = value.value if isinstance(value, ast.Constant) else None
                values.setdefault(target.id, []).append(text if isinstance(text, str) else None)
    return {k: v[0] for k, v in values.items() if len(v) == 1 and v[0] is not None}


def _literal_parts(node: ast.AST) -> set[int]:
    """A tuple, list or set literal of a comparison and the literals and constants in it."""
    parts = {id(node)}
    if isinstance(node, ast.Tuple | ast.List | ast.Set):
        for e in node.elts:
            if isinstance(e, ast.Constant):
                parts.add(id(e))
            elif isinstance(e, ast.Tuple | ast.List | ast.Set):
                parts |= _literal_parts(e)
    return parts


def _value(node: ast.AST, names: dict[str, str]) -> object:
    """A constant value for ``format`` and ``%``: a number, or a text (also built), else a
    marker that is not a constant."""
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        return node.value
    text = _text(node, names)
    return _NOT_CONSTANT if text is None else text


_NOT_CONSTANT = object()


def _text(node: ast.AST, names: dict[str, str] | None = None) -> str | None:
    """The text of a constant, of a ``+`` of constants, of ``str.format`` or ``%`` of
    constants, or of an f-string of constants (review N18), else None."""
    names = names or {}
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and node.id in names:
        return names[node.id]
    if isinstance(node, ast.Attribute) and node.attr in DATA_KEYS:
        return DATA_KEYS[node.attr]  # fields.FLASH_KEY
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _text(node.left, names), _text(node.right, names)
        if left is not None and right is not None:
            return left + right
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        fmt = _text(node.left, names)
        parts = node.right.elts if isinstance(node.right, ast.Tuple) else [node.right]
        args = [_value(e, names) for e in parts]
        if fmt is not None and all(a is not _NOT_CONSTANT for a in args):
            try:
                return fmt % tuple(args)
            except (TypeError, ValueError):
                return None
    if isinstance(node, ast.JoinedStr):
        out: list[str] = []
        for part in node.values:
            inner = part.value if isinstance(part, ast.FormattedValue) else part
            value = _value(inner, names)
            if value is _NOT_CONSTANT:
                return None
            out.append(str(value))
        return "".join(out)
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "format"
    ):
        fmt = _text(node.func.value, names)
        args = [_value(e, names) for e in node.args]
        kwargs = {k.arg: _value(k.value, names) for k in node.keywords if k.arg is not None}
        if (
            fmt is not None
            and len(kwargs) == len(node.keywords)
            and all(a is not _NOT_CONSTANT for a in [*args, *kwargs.values()])
        ):
            try:
                return fmt.format(*args, **kwargs)
            except (IndexError, KeyError, ValueError):
                return None
    return None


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


def _arm_text_found(path: Path, where: str | None = None) -> list[str]:
    """The arm command texts of a module that its entry of ARM_WORD_ALLOWED does not permit.
    ``where``: the name of the module in the package (default: from ``path``); a copy of a
    module in a temporary folder is scanned with the name of the module."""
    where = where or path.relative_to(SRC).as_posix()
    allowed = ARM_WORD_ALLOWED.get(where, frozenset())
    return [
        f"{where}:{line}: {text!r}"
        for line, text in _string_constants(path)
        if is_arm_command(text) and text not in allowed
    ]


def test_only_the_arm_manager_has_arm_command_text() -> None:
    """core/, runner/, ui/ (milestone 4), link/, storage/, cameras/: no arm command text."""
    files = _scanned_files()
    assert any(p.is_relative_to(SRC / "runner") for p in files)
    assert any(p.is_relative_to(SRC / "core") for p in files)
    assert [f for p in files for f in _arm_text_found(p)] == []


#: The allow list as the owner decided it (10 December 2026). Do NOT add an entry or a word
#: here only to make a test pass: each entry is a module that the arm text scan does not
#: examine for that word. A new entry needs the decision of the owner (docs/safety.md, the
#: arm rules). Change ARM_WORD_ALLOWED and this set in the same change, with the decision.
DECIDED_ARM_WORD_ALLOWED: dict[str, frozenset[str]] = {
    "storage/fields.py": frozenset({"flash"}),  # the data key constant (owner, 10 Dec 2026)
    "core/checks.py": frozenset({"flash"}),  # the user text "1 flash of 3"
    "ui/radar_plot.py": frozenset({"flash"}),  # the marker name of the radar plot
    "link/client.py": frozenset(
        {
            "flash",
            "flashtest",
            "hold",
            "selftest",
            "ready",
            "bench",
            "arm",
            "ball present",
            "calframes",
        }
    ),  # the runtime guard and the ack time-outs; "calframes" (issue #132): a word of the guard
    "core/safety.py": frozenset({"ball present"}),  # the ArmLink guard
    "output/opengolfsim.py": frozenset(
        {"ready"}
    ),  # OpenGolfSim Developer API {"type":"device","status":"ready"}
}
#: The calls that send a line to the controller or write to a port (the link client, the
#: SafeLink and ArmLink, a transport, a serial port or a socket). The data key constant must
#: never be in their arguments. This is a SECOND check (review F2 item 2), not the guard: the
#: guard is the text scan above (test_only_the_arm_manager_has_arm_command_text) and the arm
#: guard of the link client at run time. test_send_calls_has_each_send_method_of_the_link
#: takes the send methods from the link classes: a new one without an entry here fails it.
SEND_CALLS = frozenset(
    {
        "request",
        "send_console",
        "write_line",
        "_send_line",
        "_write_bytes",
        "_send",  # the send method of a test transport (test_core_stop_path.FakeController)
        "write",
        "writelines",
        "send",
        "sendall",
    }
)
#: A method name of the link classes that sends or writes (for the test above).
SEND_METHOD_NAME = re.compile(r"request|send|write", re.IGNORECASE)


def test_the_allow_list_is_the_decided_list() -> None:
    """The allow list does not grow without a visible decision, and each entry is still in
    use: a word that its module no longer has is removed from the list."""
    assert ARM_WORD_ALLOWED == DECIDED_ARM_WORD_ALLOWED, (
        "ARM_WORD_ALLOWED changed: get the decision of the owner first, then change "
        "DECIDED_ARM_WORD_ALLOWED in the same change."
    )
    for where, words in ARM_WORD_ALLOWED.items():
        texts = {t for _, t in _string_constants(SRC / where) if is_arm_command(t)}
        assert words == texts, f"{where}: allowed {sorted(words)}, has {sorted(texts)}"


def test_the_data_key_module_has_only_constants() -> None:
    """storage/fields.py, the only exemption for the data key, cannot send a line: no import
    (only ``__future__``), so no import of the link, the arm manager or the serial code; no
    function, class or call. Each statement is a text constant or its docstring."""
    tree = ast.parse(DATA_KEY_MODULE.read_text(encoding="utf-8"))
    imports = [
        (node.module if isinstance(node, ast.ImportFrom) else a.name)
        for node in _walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for a in node.names
    ]
    assert set(imports) <= {"__future__"}
    for forbidden in ("flopshot.link", "flopshot.core.arm", "flopshot.core.safety", "serial"):
        assert not any(str(m).startswith(forbidden) for m in imports)
    assert not any(
        isinstance(node, ast.Call | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
        for node in _walk(tree)
    )
    constants: dict[str, str] = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.ImportFrom) and stmt.module == "__future__":
            continue
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
            assert isinstance(stmt.value.value, str)  # a docstring
            continue
        assert isinstance(stmt, ast.Assign), ast.dump(stmt)
        assert len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name)
        assert isinstance(stmt.value, ast.Constant) and isinstance(stmt.value.value, str)
        constants[stmt.targets[0].id] = stmt.value.value
    assert constants == DATA_KEYS
    from flopshot.storage import fields

    assert {k: getattr(fields, k) for k in DATA_KEYS} == DATA_KEYS
    assert DATA_KEY_MODULE in _scanned_files()  # "flash 1" in it is still found


def _data_key_users() -> list[Path]:
    return [p for p in _scanned_files() if _key_names_of(p.read_text(encoding="utf-8"))]


def _data_key_sent(path: Path) -> list[str]:
    """The calls of SEND_CALLS with a data key constant in their arguments."""
    text = path.read_text(encoding="utf-8")
    tree = _parsed(text)
    keys = _key_names_of(text)
    found = []
    for node in _walk(tree):
        if isinstance(node, ast.Call) and _name(node.func) in SEND_CALLS:
            for arg in [*node.args, *(k.value for k in node.keywords)]:
                for sub in ast.walk(arg):
                    if _data_key_text(sub, keys) is not None:
                        found.append(f"{path.name}:{node.lineno}: {_name(node.func)}()")
    return found


def test_the_data_key_is_never_sent() -> None:
    """No module sends the data key constant. Each module imports it only from
    flopshot.storage.fields (no other module, no star import: the scan must see each name).
    The modules of the old allow list use it."""
    files = _scanned_files()
    assert [f for p in files for f in _data_key_sent(p)] == []
    assert [
        f for p in files for f in _data_key_import_problems(p, p.relative_to(SRC).as_posix())
    ] == []
    users = _data_key_users()
    names = {p.relative_to(SRC).as_posix() for p in users}
    assert {
        "synth/session.py",
        "synth/truth.py",
        "synth/objects/club.py",
        "synth/objects/marked.py",
        "benchmark/compare.py",
        "benchmark/interface.py",
        "benchmark/report.py",
        "benchmark/resultfile.py",
        "core/checks.py",
        "ui/fake.py",
    } <= names


def _send_methods() -> set[str]:
    """The methods that send or write a line, with a parameter for it, from the SOURCE TEXT
    (the AST): each class of the link package (the client, the transports, the check tool,
    the link log) and of core/safety.py (SafeLink, ArmLink), and each class of the package
    with a transport class as a base. All classes and all branches of the source count, on
    each platform. Not a run-time list: ``__subclasses__`` also gives the test doubles that
    other tests loaded, so the result would depend on the test order."""
    trees = {p: _tree(p) for p in sorted(SRC.rglob("*.py"))}
    link_modules = {p for p in trees if p.is_relative_to(SRC / "link")}
    link_modules.add(SRC / "core" / "safety.py")
    classes: dict[str, ast.ClassDef] = {}
    found_ids: set[int] = set()  # id() of each class of ``classes``
    transports = {"Transport"}
    changed = True
    while changed:
        changed = False
        for p, tree in trees.items():
            for node in _walk(tree):
                if not isinstance(node, ast.ClassDef) or id(node) in found_ids:
                    continue
                bases = {_name(b) for b in node.bases}
                if p in link_modules or bases & transports:
                    classes[f"{p.relative_to(SRC).as_posix()}:{node.name}"] = node
                    found_ids.add(id(node))
                    if bases & transports or node.name == "Transport":
                        transports.add(node.name)
                    changed = True
    assert {"Transport", "SerialTransport", "TcpTransport", "SafeTransport"} <= transports
    assert {"LinkClient", "SafeLink", "ArmLink"} <= {c.name for c in classes.values()}
    found: set[str] = set()
    for cls in classes.values():
        for item in cls.body:
            if not isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            if not SEND_METHOD_NAME.search(item.name):
                continue
            a = item.args
            params = [*a.posonlyargs, *a.args][1:] + a.kwonlyargs
            if params or a.vararg or a.kwarg:
                found.add(item.name)
    return found


def test_send_calls_has_each_send_method_of_the_link() -> None:
    """SEND_CALLS (the second check) has each send method of the link classes: a new send
    method without an entry fails this test (review F2 item 2)."""
    methods = _send_methods()
    assert {"request", "send_console", "_send_line", "write_line", "_write_bytes"} <= methods
    assert methods <= SEND_CALLS, f"add to SEND_CALLS: {sorted(methods - SEND_CALLS)}"


_KEY_IMPORT = re.compile(r"^[ \t]*from flopshot\.storage\.fields import FLASH_KEY\n", re.M)


@pytest.mark.parametrize(
    "where",
    sorted({p.relative_to(SRC).as_posix() for p in _data_key_users()} - set(ARM_WORD_ALLOWED)),
)
def test_a_module_with_the_flash_literal_again_fails_the_scan(tmp_path: Path, where: str) -> None:
    """Mutation check: a copy of the module (in a temporary folder, not in the source tree)
    with the literal "flash" in place of FLASH_KEY. The scan, with the name of the module and
    thus its entry of the allow list, finds it: the module has no exemption."""
    source = (SRC / where).read_text(encoding="utf-8")
    assert _arm_text_found(SRC / where) == []
    copy = tmp_path / Path(where).name
    copy.write_text(_KEY_IMPORT.sub("", source).replace("FLASH_KEY", '"flash"'), "utf-8")
    found = _arm_text_found(copy, where)
    assert found and all(f.endswith(": 'flash'") for f in found)


def test_the_scan_finds_a_command_built_from_the_data_key(tmp_path: Path) -> None:
    """The constant cannot hide a command: the scan resolves its name through each import
    path (also an alias, a relative import, an import from another module, the module) and
    each local name, and a send of the constant is found (review F2 item 1)."""
    module = tmp_path / "k.py"
    module.write_text(
        "from flopshot.storage import fields\n"
        "from flopshot.storage.fields import FLASH_KEY\n"
        "from flopshot.storage.fields import FLASH_KEY as K\n"
        'link.request(f"{FLASH_KEY} 3 12 1000")\n'
        'link.request(K + " 1")\n'
        'link.request("{} 2".format(fields.FLASH_KEY))\n'
        "x = (FLASH_KEY, 1)\n"
        "link.request(FLASH_KEY)\n"
        "link.send_console(K)\n"
        "record[FLASH_KEY] = 3\n",
        "utf-8",
    )
    found = sorted(t for _, t in _string_constants(module) if is_arm_command(t))
    assert found == ["flash 1", "flash 2", "flash 3 12 1000"]
    assert _arm_text_found(module, "synth/truth.py") == [
        "synth/truth.py:4: 'flash 3 12 1000'",
        "synth/truth.py:5: 'flash 1'",
        "synth/truth.py:6: 'flash 2'",
    ]
    sent = _data_key_sent(module)
    assert [s.split(":")[1] for s in sent] == ["4", "5", "6", "8", "9"]
    assert _data_key_import_problems(module, "synth/truth.py") == []

    # Other import paths and local names: each is resolved (strict).
    other = tmp_path / "o.py"
    other.write_text(
        "from .fields import FLASH_KEY as A\n"  # 1: relative, in the storage package
        "from . import fields as f\n"  # 2
        "from flopshot.synth.truth import FLASH_KEY as B\n"  # 3: through another module
        "import flopshot.synth.truth as t\n"  # 4
        "KEY = A\n"  # 5: a local name
        "KEY2: str = KEY\n"  # 6: a local name of a local name
        "def g():\n"  # 7
        "    k = f.FLASH_KEY\n"  # 8: a local name in a function
        '    link.request(f"{k} 4")\n'  # 9
        'link.request(B + " 5")\n'  # 10
        'link.request(f"{KEY2} 6")\n'  # 11
        'link.request(t.FLASH_KEY + " 7")\n'  # 12
        "link.write_line(KEY2)\n",  # 13
        "utf-8",
    )
    found = sorted(t for _, t in _string_constants(other) if is_arm_command(t))
    assert found == ["flash 4", "flash 5", "flash 6", "flash 7"]
    assert sorted(int(s.split(":")[1]) for s in _data_key_sent(other)) == [9, 10, 11, 12, 13]
    # The import rule: only from flopshot.storage.fields.
    assert _data_key_import_problems(other, "storage/x.py") == [
        "storage/x.py:3: FLASH_KEY from flopshot.synth.truth",
        "storage/x.py:12: t.FLASH_KEY",
    ]
    problems = _data_key_import_problems(other, "synth/x.py")  # .fields is synth.fields here
    assert "synth/x.py:1: FLASH_KEY from flopshot.synth.fields" in problems
    assert "synth/x.py:8: f.FLASH_KEY" in problems
    star = tmp_path / "s.py"
    star.write_text("from flopshot.storage.fields import *\n", "utf-8")
    assert _data_key_import_problems(star, "ui/x.py") == [
        "ui/x.py:1: import * from flopshot.storage.fields"
    ]


def test_the_arm_manager_has_the_four_arm_commands() -> None:
    texts = [t for _, t in _string_constants(ARM_MODULE)]
    for prefix in ("ready ", "ready extend ", "ready auto ", "ready bench "):
        assert prefix in texts
    assert "calframes " in texts
    assert "ball present" in texts  # the gate command: only the arm manager has its text
    # The manager sends them only through its ArmLink: no other module makes one.
    makers = []
    key_users: set[str] = set()
    for p in sorted(SRC.rglob("*.py")):
        tree = _tree(p)
        where = p.relative_to(SRC).as_posix()
        for node in _walk(tree):
            if isinstance(node, ast.Call) and _name(node.func) == "ArmLink":
                makers.append(where)
            if (
                isinstance(node, ast.Name)
                and node.id == "ArmLink"
                and where not in ("core/safety.py", "core/arm.py")
            ):
                makers.append(f"{where}: name ArmLink")  # an alias or a second maker
            if isinstance(node, ast.Attribute) and node.attr in ("arm_key", "_arm_key"):
                key_users.add(where)
            if isinstance(node, ast.Constant) and node.value == "arm_key":
                key_users.add(where)
            if isinstance(node, ast.keyword) and node.arg == "arm_key":
                key_users.add(where)
    assert makers == ["core/arm.py"]
    # The arm key of the link client: only the client and the ArmLink know it.
    assert key_users == {"core/safety.py", "link/client.py"}


@pytest.mark.parametrize(
    ("command", "ok"),
    [
        ("ready 300", True),
        ("ready auto 300", True),
        ("ready bench 60", True),
        ("ready extend 1", True),
        ("ready extend 600", True),
        ("ready extend 0", False),
        ("ready extend 601", False),
        ("ready extend", False),
        ("ready extend 30 30", False),
        ("ready extend bench 5", False),
        ("ready extend auto", False),
        ("ready Extend 30", False),
        ("  ready  600 ", True),
        ("ready 1", True),
        ("ready 0", False),
        ("ready 601", False),
        ("ready", False),
        ("calframes 1", True),
        ("calframes 8", True),
        (" calframes  8 ", True),
        ("calframes", False),
        ("calframes 0", False),
        ("calframes 9", False),
        ("calframes 08", False),
        ("calframes 8 x", False),
        ("calframes -1", False),
        ("calframes 1.0", False),
        ("calframes auto 8", False),
        ("Calframes 8", False),
        ("ready calframes 8", False),
        ("ready 8 calframes", False),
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
UI_FORBIDDEN_CALLS = frozenset(
    {"request", "write_line", "check_arm_command", "check_command", "send_console", "_send_line"}
)
UI_FORBIDDEN_ATTRIBUTES = frozenset(
    {"core", "transport", "link_log", "services", "writer", "app", "_app"}
)
#: ui/bridge.py holds the CaptureApp (contract section 1): only it may use ``self._app``.
UI_ATTRIBUTE_EXEMPT = {"bridge.py": frozenset({"_app"})}
#: ``.link`` of the UI's own objects is permitted (``self.link`` of the status row is a
#: ``LinkStatus``). ``.link`` of anything else (``app.link``, ``self._app.link``) is not.
UI_LINK_HOLDERS = frozenset({"app", "_app", "core", "capture"})


def _foreign_link(node: ast.Attribute) -> bool:
    """``<x>.link`` where ``<x>`` is not ``self`` or a plain attribute of ``self``."""
    value = node.value
    if isinstance(value, ast.Name) and value.id == "self":
        return False
    return not (
        isinstance(value, ast.Attribute)
        and isinstance(value.value, ast.Name)
        and value.value.id == "self"
        and value.attr not in UI_LINK_HOLDERS
    )


#: Modules of the core and the link that the UI must not import. ui/app.py makes the
#: transport of the session (contract section 6): only it imports flopshot.link.transport.
UI_FORBIDDEN_MODULES = ("flopshot.core.safety", "flopshot.core.arm", "flopshot.core.core")
UI_LINK_IMPORTS = {"app.py": {"flopshot.link.transport"}}


def _ui_violations(path: Path) -> list[str]:
    tree = _tree(path)
    found: list[str] = []
    allowed_link = UI_LINK_IMPORTS.get(path.name, set())
    exempt = UI_ATTRIBUTE_EXEMPT.get(path.name, frozenset())
    for node in _walk(tree):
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
        elif isinstance(node, ast.Attribute) and (
            node.attr in UI_FORBIDDEN_NAMES
            or (node.attr in UI_FORBIDDEN_ATTRIBUTES and node.attr not in exempt)
            or (node.attr == "link" and _foreign_link(node))
        ):
            found.append(f"{where}: .{node.attr}")
    return found


def test_the_ui_is_in_the_scan_and_never_reaches_the_link() -> None:
    """flopshot.ui (milestone 4): no arm command text (the scan above covers it), no request
    to the link, no ArmLink or SafeLink, no way around the arm manager."""
    ui = sorted((SRC / "ui").rglob("*.py"))
    assert len(ui) > 15
    assert set(ui) <= set(_scanned_files())
    assert [f for p in ui for f in _arm_text_found(p)] == []
    assert [v for p in ui for v in _ui_violations(p)] == []


def test_the_ui_scan_finds_a_way_around_the_arm_manager(tmp_path: Path) -> None:
    module = tmp_path / "w.py"
    module.write_text(
        "from flopshot.core.safety import ArmLink\n"
        "from flopshot.link.client import LinkClient\n"
        "import flopshot.core.arm\n"
        "proxy.app.core.handle(x)\n"
        "proxy.app.link.request('stop')\n"
        "ArmLink(link)\n"
        "proxy._app.link.send_console('arm 30')\n"
        "x._send_line('hold')\n"
        "flopshot.core.safety.ArmLink(y)\n"
        "self._app.link.request('stop')\n"
        "capture.link\n"
        "self.link\n"
        "self.status_row.link\n",
        "utf-8",
    )
    found = _ui_violations(module)
    assert any(v.endswith(": .app") for v in found)
    assert any(v.endswith(": ._app") for v in found)
    links = [v for v in found if v.endswith(": .link")]
    assert sorted(int(v.split(":")[1]) for v in links) == [5, 7, 10, 11]  # not 12, 13
    assert any("call send_console()" in v for v in found)
    assert any("call _send_line()" in v for v in found)
    assert any(v.endswith(": .ArmLink") for v in found)
    assert any("flopshot.core.safety" in v for v in found)
    assert any("flopshot.link.client" in v for v in found)
    assert any("flopshot.core.arm" in v for v in found)
    assert any(".core" in v for v in found)
    assert any("call request()" in v for v in found)
    assert any(v.endswith(": ArmLink") for v in found)


def test_scan_finds_an_arm_command(tmp_path: Path) -> None:
    module = tmp_path / "m.py"
    module.write_text(
        'link.request("ready 300")\n'
        'if state == "ready":\n    pass\n'
        'if link.request("ready auto 300").ok == True:\n    pass\n'
        'if word in ("arm", "hold"):\n    pass\n'
        'link.send_console("arm 30")\n'
        'link.request("flash 3 12 1000")\n'
        'x = "hold"\n',
        "utf-8",
    )
    found = sorted(t for _, t in _string_constants(module) if is_arm_command(t))
    assert found == ["arm 30", "flash 3 12 1000", "hold", "ready 300", "ready auto 300"]
    # A text built from constants (review finding A9).
    built = tmp_path / "b.py"
    built.write_text(
        'WORDS = ("ball", "present")\n'
        'link.request(" ".join(WORDS))\n'
        'link.request("ball " + "present")\n'
        'x = ["ready", "300"]\n'
        'y = "rea" + "dy " + "auto 30"\n'
        'if words in (("ball", "present"), ("x",)):\n    pass\n'
        'GATE_FREE = frozenset({("ball",), ("ball", "absent")})\n',
        "utf-8",
    )
    found = sorted(t for _, t in _string_constants(built) if is_arm_command(t))
    assert found == ["ball present", "ball present", "ready", "ready 300", "ready auto 30"]


@pytest.mark.parametrize(
    ("source", "text"),
    [
        ('link.request("{} {}".format("ball", "present"))\n', "ball present"),
        ('link.request("{} {}".format("ready", 300))\n', "ready 300"),
        ('link.request("{w} {s}".format(w="ready", s=30))\n', "ready 30"),
        ('link.request("%s %s" % ("ball", "present"))\n', "ball present"),
        ('link.request("ready %d" % 300)\n', "ready 300"),
        ('W = "present"\nlink.request(f"ball {W}")\n', "ball present"),
        ('link.request(f"ready {300}")\n', "ready 300"),
        ('A = "ball"\nlink.request(A + " present")\n', "ball present"),
        ('transport.write(b"ball present\\n")\n', "ball present"),
        ('transport.write(b"ready 300\\n")\n', "ready 300"),
    ],
)
def test_scan_finds_built_and_bytes_arm_texts(tmp_path: Path, source: str, text: str) -> None:
    """Review N18: str.format and % of constants, f-strings of constants (also through a
    name with one text constant), and bytes constants."""
    module = tmp_path / "m.py"
    module.write_text(source, "utf-8")
    found = [t for _, t in _string_constants(module) if is_arm_command(t)]
    assert text in found


def test_scan_does_not_build_texts_with_unknown_values(tmp_path: Path) -> None:
    module = tmp_path / "m.py"
    module.write_text(
        'link.request("{} {}".format(word, "present"))\n'
        'W = "present"\nW = "absent"\nlink.request(f"ball {W}")\n',
        "utf-8",
    )
    found = [t for _, t in _string_constants(module) if is_arm_command(t)]
    assert found == []
    # The constant part of an f-string is a constant of its own (found as before).
    module.write_text('link.request(f"ready {seconds}")\n', "utf-8")
    assert [t for _, t in _string_constants(module) if is_arm_command(t)] == ["ready "]
    assert is_arm_command("ready 300") and is_arm_command("@12 ready auto 300")
    assert is_arm_command("ready bench 60") and is_arm_command("bench")
    for line in ("arm", "arm 30", "arm bench 60", "flash 1", "flashtest", "hold", "selftest"):
        assert is_arm_command(line), line
    assert not is_arm_command("Push Ready again.") and not is_arm_command("stop")
    assert not is_arm_command("Arm time (s)") and not is_arm_command("flash_count")


# ====================================================================== the runtime guard


class _NoTransport:
    """A transport that is never opened: the guard acts before the send."""

    def open(self) -> None:
        raise OSError("not used")

    def close(self) -> None:
        pass


def _client(guard: bool) -> Any:
    from flopshot.link.client import LinkClient

    return LinkClient(_NoTransport(), arm_guard=guard, clock_interval_s=None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "command",
    [
        "ready 300",
        "ready auto 300",
        "READY 30",
        "bench",
        "arm 30",
        "arm bench 60",
        "flash 1",
        "flashtest",
        "hold",
        "selftest",
        "@4 ready 30",
        "calframes 8",
        "CALFRAMES 8",
        "@4 calframes",
    ],
)
def test_the_link_guard_refuses_arm_words_without_the_key(command: str) -> None:
    from flopshot.link.client import CommandRefused

    client = _client(True)
    with pytest.raises(CommandRefused):
        client.request(command)
    with pytest.raises(CommandRefused):
        client.send_console(command)
    with pytest.raises(CommandRefused):
        client.request(command, arm_key=object())  # not the key of this client


def test_the_link_guard_lets_the_arm_link_send_ready_only() -> None:
    from flopshot.link.client import CommandRefused, LinkNotConnected

    client = _client(True)
    arm = ArmLink(client)  # the ArmLink takes the only key
    with pytest.raises(CommandRefused):
        client.arm_key()  # nobody else gets it
    with pytest.raises(LinkNotConnected):
        arm.request("ready 300")  # the guard let it through: the port is not open
    with pytest.raises(LinkNotConnected):
        arm.request("calframes 8")
    with pytest.raises(SafetyError):
        SafeLink(client).request("calframes 8")  # refused before the client
    key = arm._key
    for command in ("flash 1", "hold", "arm 30"):
        with pytest.raises(CommandRefused):
            client.request(command, arm_key=key)  # only 'ready' and 'calframes'
    with pytest.raises(LinkNotConnected):
        client.request("stop")  # other words: no key needed
    with pytest.raises(LinkNotConnected):
        client.send_console("info")


def test_the_capture_app_turns_the_link_guard_on(tmp_path: Path) -> None:
    from flopshot.core.app import CaptureApp, SessionParams
    from flopshot.link.client import CommandRefused

    app = CaptureApp(SessionParams("guard", tmp_path), _NoTransport())  # type: ignore[arg-type]
    app.start()
    try:
        assert app.link is not None and app.link._arm_guard
        with pytest.raises(CommandRefused):
            app.link.request("ready 300")
        with pytest.raises(CommandRefused):
            app.link.arm_key()  # the arm manager has it
    finally:
        app.end(10.0)


def test_without_the_guard_the_client_sends_arm_words() -> None:
    """The guard is a switch: the link tests and the link check tool use the client without
    it (the check tool has its own transport check)."""
    from flopshot.link.client import LinkNotConnected

    with pytest.raises(LinkNotConnected):
        _client(False).request("ready 300")


class _ReleasableLink(core_rig.FakeLink):
    """The fake link with the port methods of the link client (``ReleaseController``)."""

    def __init__(self) -> None:
        super().__init__()
        self.port_calls: list[str] = []

    def release_port(self) -> None:
        self.port_calls.append("release")

    def resume_port(self) -> None:
        self.port_calls.append("resume")

    def reconnect_now(self) -> None:
        self.port_calls.append("reconnect")


def _release_and_take_back(rig: Rig) -> None:
    """The firmware update of the core side (design 10.2) on a strobe that is not armed:
    release, the link client closes the port, Ready and a confirmed bench arm while the port
    is released (both refused), then the take-back."""
    assert not rig.core.arm.armed
    rig.core.handle(cmd.ReleaseController(True))
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "tcp", "released"))
    rig.core.handle(LinkReleased(rig.clock.now_ns(), "tcp"))
    assert rig.core.link_released
    for command in (cmd.Ready(), cmd.BenchArm(60, confirmed=True), cmd.ChangeSetting("x", 1)):
        rig.core.handle(command)
        rig.run_jobs()
    rig.core.handle(cmd.ReleaseController(False))
    rig.run_jobs()
    assert not rig.core.link_released


def test_no_core_path_sends_an_arm_command(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every user command except Ready and BenchArm, a restart, a fault, a disk below 2 GB
    while armed (by somebody else), the release of the port for the firmware update and its
    take-back (while armed: refused; while not armed: with Ready and a bench arm while the
    port is released), the end: no arm command."""
    monkeypatch.setattr(core_rig, "FakeLink", _ReleasableLink)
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
        cmd.ReleaseController(True),  # armed (by somebody else): refused
        cmd.ReleaseController(False),
        cmd.SetMode("opengolfsim"),
        cmd.SetMode("capture"),
        cmd.SetReferenceSettings(ReferenceSettings()),
        cmd.EnterReference(None),
        cmd.UndoReference(),
        cmd.EditRecordReference(1, "missed", None, Future(), None),
    ):
        rig.core.handle(command)
        rig.run_jobs()
    assert not rig.core.link_released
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
    rig.feed([dumps_record({"t": "state", "state": "idle", "reason": "x", "fault": False})])
    rig.run_jobs()
    _release_and_take_back(rig)  # not armed
    link: Any = rig.link
    assert link.port_calls[-3:] == ["release", "reconnect", "resume"]
    assert link.port_calls.count("release") == 1  # the release while armed was refused
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "tcp", "x"))
    rig.core.handle(cmd.EndSession())
    rig.run_jobs()
    sent = rig.link.commands
    assert {"get", "dump", "trig", "stop", "set"} <= {c.split()[0] for c in sent}
    assert not [c for c in sent if is_arm_command(c)]
    assert {c.split()[0] for c in sent} <= ALLOWED_COMMANDS


def test_no_core_path_sends_an_arm_command_protocol_3(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Protocol 3 (issues #53 and #54): the tee watcher on and off, the watch and state
    records with the gate, the frames of a ball that is still on the tee, and the paths of
    the other test (also the release of the port while armed and while not armed). Without
    Ready (an arm that the app did not start): no arm command and no ``ball present``."""
    import numpy as np
    from tee_fake import FakeTeeWatcher

    from flopshot.teewatch.types import TeeWatchConfig, TeeZone

    monkeypatch.setattr(core_rig, "FakeLink", _ReleasableLink)
    watcher = FakeTeeWatcher()
    rig = Rig(tmp_path, tee_factory=lambda: watcher)
    rig.ready(proto=3)
    zones = {"a": TeeZone(8, 4, 3), "b": TeeZone(8, 4, 3)}
    rig.core.handle(cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones, still_s=0.2)))  # type: ignore[arg-type]
    rig.run_jobs()
    rig.at(2.0)
    rig.run_jobs()
    state = {"t": "state", "state": "ready", "mode": "normal", "seconds": 300}
    rig.feed([dumps_record({**state, "gate": "closed", "watch": True})])
    start = {"t": "watch", "ev": "start", "start_us": 2_100_000, "period_us": 52631}
    rig.feed([dumps_record({**start, "flash_div": 2, "width_us": 12})])
    ball = np.full((8, 16), 10, dtype=np.uint8)
    ball[3:6, 7:10] = 250
    for i in range(60):
        t = 2.1 + i * 0.052631 + 0.03
        rig.clock.set_ns(round(t * 1e9))
        for camera in ("a", "b"):
            rig.frame(camera, t, image=ball)
        rig.run_jobs()
        rig.at(t)
        rig.run_jobs()
    rig.feed([dumps_record({**state, "gate": "open", "watch": False})])
    rig.core.handle(cmd.SetTeeWatch(False, TeeWatchConfig(zones=zones)))  # type: ignore[arg-type]
    rig.core.handle(cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones)))  # type: ignore[arg-type]
    rig.run_jobs()
    for command in (
        cmd.ManualTrigger(),
        cmd.UserActivity(),
        cmd.Stop(),
        cmd.BenchArm(60, confirmed=False),
        cmd.SetPreview(True),
        cmd.SetPreview(False),
        cmd.ReadSettings(),
        cmd.ChangeSetting("watch_hz", 19),
        cmd.Reconnect("controller"),
        cmd.ReleaseController(True),  # armed (by somebody else): refused
        cmd.ReleaseController(False),
    ):
        rig.core.handle(command)
        rig.run_jobs()
    assert not rig.core.link_released
    rig.feed([dumps_record({"t": "state", "state": "idle", "reason": "x", "fault": False})])
    rig.run_jobs()
    _release_and_take_back(rig)  # not armed
    rig.core.handle(ControllerRestart(rig.clock.now_ns(), BOOT, 9, make_hello(9, "0.5.0", 3), 1))
    rig.run_jobs()
    rig.core.handle(cmd.EndSession())
    rig.run_jobs()
    sent = rig.link.commands
    assert watcher.count("feed") > 0  # the detector saw the ball
    assert "ball present" not in sent
    assert not [c for c in sent if is_arm_command(c)]
    assert {c.split()[0] for c in sent} <= ALLOWED_COMMANDS


# The parameters of the tests above made trees at the import. Keep this call at the end of the file.
_forget_trees()


def test_the_import_of_this_file_keeps_no_trees() -> None:
    """Issue #540: other tests import this file, and the collection of all tests also does."""
    code = (
        "import ast, gc, test_core_safety\n"
        "print(sum(isinstance(o, ast.AST) for o in gc.get_objects()))"
    )
    run = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).parent,
        capture_output=True,
        text=True,
        check=True,
    )
    assert int(run.stdout) < 1000
