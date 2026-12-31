"""Issue #614: which files of the app can use ``ArmForCalibration``. SAFETY: this command arms the
strobe while a person is possibly at the unit. Only a click on a button whose text tells that it
arms can send it: no window that opens, no timer and no script of the app.

Each part of issue #542 with such a button adds its file to ``BUTTONS``, on purpose. Part 8 (issue
#630) added ``ui/focus_step.py``: the button "Start the focus step: this arms the strobe". The parts
9 and 11 add theirs. Add nothing else.

``ArmAndStartBoardCapture`` (issue #638) arms in the same way, for the pictures of the board. Only
the core has it now: the part with its button adds the file and the scan of its one click."""

from __future__ import annotations

import ast
from functools import cache
from pathlib import Path

import pytest

import flopshot

SOURCES = Path(flopshot.__file__).parent
NAME = "ArmForCalibration"
START = "ArmAndStartBoardCapture"
#: The definition of the command, and the core that handles it.
CORE = {"core/commands.py", "core/core.py"}
#: The files with a button that arms, and the function that the click calls. None of ``runner/``.
BUTTONS = {"ui/focus_step.py": "start"}
PLACES = CORE | set(BUTTONS)


def uses(text: str, name: str = NAME) -> bool:
    """The code has the name: as a name, an attribute, an import, a class or a text constant (for
    ``getattr``). Comments and the texts of the documentation do not count."""
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Constant):
            found = node.value == name
        else:
            names = [getattr(node, field, None) for field in ("id", "attr", "name")]
            found = name in names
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


def test_only_the_core_has_the_command_that_starts_the_pictures() -> None:
    files = sorted(SOURCES.rglob("*.py"))
    found = {
        path.relative_to(SOURCES).as_posix()
        for path in files
        if uses(path.read_text(encoding="utf-8"), START)
    }
    assert found == CORE, "a button that arms: read the text of this file before you add it"


@pytest.mark.parametrize("name", [NAME, START])
def test_the_core_does_not_make_the_command(name: str) -> None:
    """``core.py`` handles the command; it never makes one. ``commands.py`` has its class."""
    for path in CORE:
        tree = ast.parse((SOURCES / path).read_text(encoding="utf-8"))
        calls = [n.func for n in ast.walk(tree) if isinstance(n, ast.Call)]
        assert not [f for f in calls if name in (getattr(f, "attr", ""), getattr(f, "id", ""))]


# ---------------------------------------------------------------- the one click
#
# The path of the arm, in the syntax tree: the click on ``start_button`` -> the slot
# ``FocusStepPage._start`` -> ``self.step.start(...)`` -> ``FocusStep.start`` -> the command. Each
# other use of a part of this path in ``ui/`` is a problem, also without a call: a method that goes
# to a timer or to a signal is called later.

UI = SOURCES / "ui"
FOCUS = "ui/focus_step.py"
#: Other classes with their own ``self.start_button`` (it opens the window for a new session) and
#: with their own ``self._start`` (it reads the settings of the tee watcher).
OWN = {
    ("ui/connection_step.py", "self.start_button"),
    ("ui/session_end.py", "self.start_button"),
    ("ui/tee_step.py", "self._start"),
}
#: What the page itself can do with the button. "clicked": only the one ``connect``.
BUTTON_USES = {"setText", "setVisible", "setEnabled", "setToolTip", "width_for"}
#: What the main window can do with the step and with its page.
STEP_USES = {"changed", "done", "release", "session_gone", "connect"}
PAGE_USES = {"show_state", "inputs"}
#: No code gets a part of the path by its name.
WORDS = {"_start", "start_button", "animateClick", "focus_page", "FocusStep"}


def sources() -> dict[str, str]:
    return {
        path.relative_to(SOURCES).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(UI.rglob("*.py"))
    }


class Tree:
    """A file, with the parents of each node."""

    def __init__(self, text: str) -> None:
        self.tree = ast.parse(text)
        self.up = {c: n for n in ast.walk(self.tree) for c in ast.iter_child_nodes(n)}

    def attributes(self, *names: str) -> list[ast.Attribute]:
        found = [n for n in ast.walk(self.tree) if isinstance(n, ast.Attribute)]
        return [n for n in found if n.attr in names]

    def place(self, node: ast.AST) -> str:
        """The classes and the functions around the node: "FocusStep.start"."""
        names: list[str] = []
        while (up := self.up.get(node)) is not None:
            if isinstance(up, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                names.insert(0, up.name)
            elif isinstance(up, ast.Lambda):
                names.insert(0, "lambda")
            node = up
        return ".".join(names)

    def around(self, node: ast.AST) -> str:
        """The expression with this node as its function or its object."""
        up = self.up.get(node)
        while isinstance(up, ast.Attribute | ast.Call) and node in (
            getattr(up, "value", None),
            getattr(up, "func", None),
        ):
            node, up = up, self.up.get(up)
        return ast.unparse(node)


@cache
def tree(text: str) -> Tree:
    return Tree(text)


def other_ways(files: dict[str, str]) -> list[str]:
    """Each use of a part of the path that is not the one click."""
    found: list[str] = []
    commands, calls, slots = [], [], []
    for path, text in files.items():
        t = tree(text)
        focus = path == FOCUS

        def bad(node: ast.AST, t: Tree = t, path: str = path) -> None:
            found.append(f"{path}:{getattr(node, 'lineno', 0)} {t.place(node)}: {t.around(node)}")

        for node in t.attributes(NAME):
            commands.append((path, t.place(node)))
            if not (isinstance(up := t.up[node], ast.Call) and up.func is node):
                bad(node)
        for node in t.attributes("start"):
            owner = ast.unparse(node.value)
            if t.around(node) == "self.step.start(self.kept.board)":
                calls.append((path, t.place(node)))
            elif owner.split(".")[-1] in ("step", "focus_step") or (
                focus and owner not in ("self._timer", "view")
            ):
                bad(node)
        for node in t.attributes("_start"):
            if (path, ast.unparse(node)) in OWN:
                continue
            if ast.unparse(t.up[node]) == "self.start_button.clicked.connect(self._start)":
                slots.append((path, t.place(node)))
            else:
                bad(node)
        for node in t.attributes("start_button"):
            up = t.up[node]
            use = up.attr if isinstance(up, ast.Attribute) else ""
            mine = ast.unparse(node) == "self.start_button"
            if (path, ast.unparse(node)) in OWN:
                continue
            connect = t.around(node) == "self.start_button.clicked.connect(self._start)"
            made = isinstance(up, ast.Assign) and node in up.targets
            in_card = isinstance(up, ast.Tuple) and isinstance(t.up[up], ast.For)
            if not (focus and mine and (use in BUTTON_USES or connect or made or in_card)):
                bad(node)
        # A widget can push itself (``self.click()``), but not in this file.
        for node in t.attributes("click", "animateClick", "toggle"):
            if focus or ast.unparse(node.value) != "self":
                bad(node)
        for node in t.attributes("emit"):
            if ast.unparse(node.value).endswith("button.clicked"):
                bad(node)
        for name, uses_ in (("focus_step", STEP_USES), ("focus_page", PAGE_USES)):
            for node in t.attributes(name):
                up = t.up[node]
                if isinstance(node.ctx, ast.Store) or path == "ui/calibration_window.py":
                    continue  # there it is the function that shows the page
                shows = isinstance(up, ast.Dict)  # ``step_pages``
                gives = isinstance(up, ast.Call) and ast.unparse(up.func) == "FocusStepPage"
                if not (shows or gives or (isinstance(up, ast.Attribute) and up.attr in uses_)):
                    bad(node)
        for node in ast.walk(t.tree):
            if isinstance(node, ast.Constant) and node.value in WORDS:
                bad(node)
    for name, got, one in (
        ("the command", commands, (FOCUS, "FocusStep.start")),
        ("the call of FocusStep.start", calls, (FOCUS, "FocusStepPage._start")),
        ("the slot of the button", slots, (FOCUS, "FocusStepPage.__init__")),
    ):
        if got != [one]:
            found.append(f"{name}: {got}")
    return found


def test_only_the_function_of_the_click_makes_the_command() -> None:
    """The command has one place, its function has one caller, and that one is the slot of one
    button. Nothing else in ``ui/`` uses them, and nothing pushes the button."""
    assert BUTTONS == {FOCUS: "start"}, "a new button that arms: this scan must examine it too"
    assert other_ways(sources()) == []


TIMER = "        QTimer.singleShot(1500, {})\n"
IN_STEP = "        self.phase = event.phase\n"
IN_PAGE = "        self.kept = KeptBoard(store)\n"
IN_WINDOW = "        self.show_step(StepKey.FOCUS)\n        self.activateWindow()\n"


@pytest.mark.parametrize(
    ("path", "after", "line"),
    [
        # The three changes on purpose of the review of #631.
        (FOCUS, IN_STEP, TIMER.format("lambda: self.start(None)")),
        ("ui/main_window.py", IN_WINDOW, TIMER.format("self.focus_page.start_button.click")),
        ("ui/main_window.py", IN_WINDOW, "        self.focus_page._start()\n"),
        # Other forms.
        (FOCUS, IN_STEP, "        self._timer.timeout.connect(self.start)\n"),
        (FOCUS, IN_STEP, "        self.proxy.command(cmd.ArmForCalibration(STEP))\n"),
        (FOCUS, IN_STEP, "        make = cmd.ArmForCalibration\n"),
        (FOCUS, IN_PAGE, TIMER.format("self._start")),
        (FOCUS, IN_PAGE, TIMER.format("lambda: self.step.start(self.kept.board)")),
        (FOCUS, IN_PAGE, "        step.changed.connect(self._start)\n"),
        (FOCUS, IN_PAGE, "        self.back_button.clicked.connect(self._start)\n"),
        (FOCUS, IN_PAGE, "        button = self.start_button\n"),
        (FOCUS, IN_PAGE, "        self.start_button.animateClick()\n"),
        (FOCUS, IN_PAGE, "        self.start_button.setShortcut('R')\n"),
        (FOCUS, IN_PAGE, "        self.start_button.clicked.emit()\n"),
        ("ui/main_window.py", IN_WINDOW, "        self.focus_step.start(None)\n"),
        ("ui/main_window.py", IN_WINDOW, "        step = self.focus_step\n"),
        ("ui/main_window.py", IN_WINDOW, "        getattr(self.focus_page, '_start')()\n"),
        ("ui/main_window.py", IN_WINDOW, "        self.step_pages[0].start_button.click()\n"),
    ],
)
def test_the_scan_finds_each_other_way_to_arm(path: str, after: str, line: str) -> None:
    files = sources()
    assert files[path].count(after) == 1
    files[path] = files[path].replace(after, after + line)
    assert other_ways(files)


def test_the_scan_finds_each_form() -> None:
    for text in (
        "from flopshot.core import commands as cmd\napp.command(cmd.ArmForCalibration('x'))",
        "from flopshot.core.commands import ArmForCalibration as Later",
        "make = getattr(cmd, 'ArmForCalibration')",
        "make = cmd.ArmForCalibration",
    ):
        assert uses(text), text
    assert not uses('"""The text tells ``ArmForCalibration``."""\n# ArmForCalibration\n')
