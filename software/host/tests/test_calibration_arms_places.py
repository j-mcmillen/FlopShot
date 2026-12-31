"""Issue #614: which files of the app can use ``ArmForCalibration``. SAFETY: this command arms the
strobe while a person is possibly at the unit. Only a click on a button whose text tells that it
arms can send it: no window that opens, no timer and no script of the app.

Each part of issue #542 with such a button adds its file to ``BUTTONS``, on purpose. Part 8 (issue
#630) added ``ui/focus_step.py``: the button "Start the focus step: this arms the strobe". The parts
9 and 11 add theirs. Add nothing else."""

from __future__ import annotations

import ast
from pathlib import Path

import flopshot

SOURCES = Path(flopshot.__file__).parent
NAME = "ArmForCalibration"
#: The definition of the command, and the core that handles it.
CORE = {"core/commands.py", "core/core.py"}
#: The files with a button that arms, and the function that the click calls. None of ``runner/``.
BUTTONS = {"ui/focus_step.py": "start"}
PLACES = CORE | set(BUTTONS)


def uses(text: str) -> bool:
    """The code has the name: as a name, an attribute, an import, a class or a text constant (for
    ``getattr``). Comments and the texts of the documentation do not count."""
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Constant):
            found = node.value == NAME
        else:
            names = [getattr(node, field, None) for field in ("id", "attr", "name")]
            found = NAME in names
        if found:
            return True
    return False


def test_only_the_permitted_files_use_the_command() -> None:
    files = sorted(SOURCES.rglob("*.py"))
    assert len(files) > 100
    found = {
        str(path.relative_to(SOURCES).as_posix())
        for path in files
        if uses(path.read_text(encoding="utf-8"))
    }
    assert found == PLACES, (
        f"{sorted(found ^ PLACES)}: only a button whose text tells that it arms the strobe can "
        "send ArmForCalibration. Read the text of this file before you change the list."
    )


def test_the_core_does_not_make_the_command() -> None:
    """``core.py`` handles the command; it never makes one. ``commands.py`` has its class."""
    for path in CORE:
        tree = ast.parse((SOURCES / path).read_text(encoding="utf-8"))
        calls = [n.func for n in ast.walk(tree) if isinstance(n, ast.Call)]
        assert not [f for f in calls if NAME in (getattr(f, "attr", ""), getattr(f, "id", ""))]


def test_only_the_function_of_the_click_makes_the_command() -> None:
    """One call in the file, in the function of the click. One place calls that function: the slot
    ``_start`` of the button, and nothing else has this slot."""
    for path, function in BUTTONS.items():
        text = (SOURCES / path).read_text(encoding="utf-8")
        tree = ast.parse(text)
        makes = [
            f.name
            for f in ast.walk(tree)
            if isinstance(f, ast.FunctionDef)
            for n in ast.walk(f)
            if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == NAME
        ]
        assert makes == [function], path
        assert text.count(NAME + "(") == 1
        assert text.count("step.start(") == 1
        assert text.count("self._start") == 1
        assert "self.start_button.clicked.connect(self._start)" in text


def test_the_scan_finds_each_form() -> None:
    for text in (
        "from flopshot.core import commands as cmd\napp.command(cmd.ArmForCalibration('x'))",
        "from flopshot.core.commands import ArmForCalibration as Later",
        "make = getattr(cmd, 'ArmForCalibration')",
        "make = cmd.ArmForCalibration",
    ):
        assert uses(text), text
    assert not uses('"""The text tells ``ArmForCalibration``."""\n# ArmForCalibration\n')
