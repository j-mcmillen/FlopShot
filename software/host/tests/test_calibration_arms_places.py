"""Issue #614: which files of the app can use ``ArmForCalibration``. SAFETY: this command arms the
strobe while a person is possibly at the unit. Only a click on a button whose text tells that it
arms can send it: no window that opens, no timer and no script of the app.

Each part of issue #542 with such a button adds its file to ``BUTTONS``, on purpose. Part 8 (issue
#630) added ``ui/focus_step.py``: the button "Start the focus step: this arms the strobe". Part 9
(issue #637) added ``ui/calibration_step.py``: the button "Start the pictures: this arms the
strobe". Part 11 (issue #655) added ``ui/session_step.py``: the button "Start the calibration: this
arms the strobe". Add nothing else.

``ArmAndStartBoardCapture`` (issue #638) arms in the same way, for the pictures of the board. Only
the core has it now: the part with its button adds the file and the scan of its one click."""

from __future__ import annotations

import ast
from dataclasses import dataclass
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
BUTTONS = {
    "ui/focus_step.py": "start",
    "ui/calibration_step.py": "start",
    "ui/session_step.py": "start",
}
PLACES = CORE | set(BUTTONS)


def uses(text: str, wanted: str = NAME) -> bool:
    """The code has the name ``wanted``: as a name, an attribute, an import, a class or a text
    constant (for ``getattr``). Comments and the texts of the documentation do not count."""
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Constant):
            found = node.value == wanted
        else:
            names = [getattr(node, field, None) for field in ("id", "attr", "name")]
            found = wanted in names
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


@pytest.mark.parametrize("name", ["StartBoardCapture", "RunSessionCalibration"])
def test_only_the_permitted_files_start_the_pictures(name: str) -> None:
    """These commands start the calibration flashes: the second half of the click."""
    found = {
        path.relative_to(SOURCES).as_posix()
        for path in sorted(SOURCES.rglob("*.py"))
        if uses(path.read_text(encoding="utf-8"), name)
    }
    assert found == PICTURE_PLACES[name], sorted(found ^ PICTURE_PLACES[name])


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
# The path of the arm of each page, in the syntax tree: the click on ``start_button`` -> the slot
# ``<page>._start`` -> ``self.step.start(...)`` -> ``<step>.start`` -> the command. Each other use
# of a part of this path in ``ui/`` is a problem, also without a call: a method that goes to a timer
# or to a signal is called later.

UI = SOURCES / "ui"


@dataclass(frozen=True)
class Arming:
    """A page with a button that arms. ``call``: the one call of ``<step>.start``. The other two:
    the names of its two objects in the main window."""

    path: str
    step: str
    page: str
    call: str
    step_name: str
    page_name: str


FOCUS = "ui/focus_step.py"
BOARD = "ui/calibration_step.py"
SESSION = "ui/session_step.py"
PAGES = (
    Arming(
        FOCUS,
        "FocusStep",
        "FocusStepPage",
        "self.step.start(self.kept.board)",
        "focus_step",
        "focus_page",
    ),
    Arming(
        BOARD,
        "BoardStep",
        "CalibrationStepPage",
        "self.step.start(values)",
        "board_step",
        "calibration_page",
    ),
    Arming(
        SESSION,
        "SessionStep",
        "SessionStepPage",
        "self.step.start(level)",
        "session_step",
        "session_page",
    ),
)
#: Other classes with their own ``self.start_button`` (it opens the window for a new session) and
#: with their own ``self._start`` (it reads the settings of the tee watcher).
OWN = {
    ("ui/connection_step.py", "self.start_button"),
    ("ui/session_end.py", "self.start_button"),
    ("ui/tee_step.py", "self._start"),
}
#: What the page itself can do with the button. "clicked": only the one ``connect``.
BUTTON_USES = {"setText", "setVisible", "setEnabled", "setToolTip", "width_for"}
#: What the main window can do with a step and with its page. "leave", "fault" and "user_stop" are
#: ends of a step: they never start one.
STEP_USES = {
    "changed",
    "done",
    "release",
    "leave",
    "fault",
    "user_stop",
    "session_gone",
    "connect",
    "taken",
    "has_focus",
    "phase",
    "busy",
    "active",
}
PAGE_USES = {"show_state", "inputs", "folder"}
#: What the page "Camera calibration" can do with the focus step of the other page (``self.focus``
#: and ``focus``): it ends that step, and it never starts it.
OTHER_USES = {"busy", "loose", "end"}
#: What the page "Session calibration" can do with the steps of the two other pages: it looks if
#: they are in work (``SessionStep.others``).
LOOKS = {"_focus_page": {"busy"}, "_board_page": {"state", "phase"}}
#: No code gets a part of the path by its name.
WORDS = {"_start", "start_button", "animateClick", "_pictures", "_run_frames", "_on_light"} | {
    word for p in PAGES for word in (p.page_name, p.step, p.page)
}
WORDS |= {"board_step", "session_step", *LOOKS}  # "focus_step" is also the name of a module
#: The start of the pictures. It arms nothing, but it is the second half of the click: one place
#: makes the command, and only the event of the light calls it.
PICTURES = "StartBoardCapture"
FRAMES = "RunSessionCalibration"
PICTURE_PLACES = {
    PICTURES: CORE | {"core/board_capture.py", BOARD},
    FRAMES: CORE | {"core/calibration.py", SESSION},
}
#: The function that makes each of the two commands: its file and its class.
SECOND = {"_pictures": (BOARD, "BoardStep"), "_run_frames": (SESSION, "SessionStep")}
#: The slot of the event of the light: the only caller of the function that makes the command. The
#: event comes only from the queue of the core (``ui/bridge.py``).
LIGHT_SLOT = "events.watch_light.connect(self._on_light)"
#: Each use of that event in ``ui/``. The second one is of the setup light, which never arms.
LIGHT_READERS = (LIGHT_SLOT, "proxy.events.watch_light.connect(self._on_event)")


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
    commands, calls, slots, takes, lights, events = [], [], [], [], [], []
    here = {p.path: p for p in PAGES}
    steps = {p.step_name for p in PAGES}
    for path, text in files.items():
        t = tree(text)
        mine = here.get(path)

        def bad(node: ast.AST, t: Tree = t, path: str = path) -> None:
            found.append(f"{path}:{getattr(node, 'lineno', 0)} {t.place(node)}: {t.around(node)}")

        for name, places in ((NAME, commands), (PICTURES, takes), (FRAMES, takes)):
            for node in t.attributes(name):
                places.append((path, t.place(node)))
                if not (isinstance(up := t.up[node], ast.Call) and up.func is node):
                    bad(node)
        # Each other form of the three names: an import, a name, a text for ``getattr``.
        for node in ast.walk(t.tree):
            names = [getattr(node, field, None) for field in ("id", "name", "asname", "value")]
            if any(isinstance(n, str) and n in (NAME, PICTURES, FRAMES) for n in names):
                bad(node)
        for node in t.attributes("_on_light"):
            if t.around(t.up[node]) == LIGHT_SLOT:
                events.append((path, t.place(node)))
            else:
                bad(node)
        for node in t.attributes("watch_light"):
            if t.around(node) not in LIGHT_READERS:
                bad(node)
        for node in t.attributes(*SECOND):
            if t.around(node) == f"self.{node.attr}()":
                lights.append((path, t.place(node)))
            else:
                bad(node)
        for node in t.attributes(*LOOKS):
            up = t.up[node]
            set_ = isinstance(node.ctx, ast.Store) and t.place(node) == "SessionStep.__init__"
            if not (set_ or (isinstance(up, ast.Attribute) and up.attr in LOOKS[node.attr])):
                bad(node)
        for node in t.attributes("start"):
            owner = ast.unparse(node.value)
            if mine and t.around(node) == mine.call:
                calls.append((path, t.place(node)))
            elif owner.split(".")[-1] in steps | {"step", "focus", *LOOKS} or (
                mine and owner not in ("self._timer", "view")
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
            own = ast.unparse(node) == "self.start_button"
            if (path, ast.unparse(node)) in OWN:
                continue
            connect = t.around(node) == "self.start_button.clicked.connect(self._start)"
            made = isinstance(up, ast.Assign) and node in up.targets
            in_card = isinstance(up, ast.Tuple) and isinstance(t.up[up], ast.For)
            if not (mine and own and (use in BUTTON_USES or connect or made or in_card)):
                bad(node)
        # A widget can push itself (``self.click()``), but not in these files.
        for node in t.attributes("click", "animateClick", "toggle"):
            if mine or ast.unparse(node.value) != "self":
                bad(node)
        for node in t.attributes("emit"):
            if ast.unparse(node.value).endswith("button.clicked"):
                bad(node)
        for p in PAGES:
            for name, uses_ in ((p.step_name, STEP_USES), (p.page_name, PAGE_USES)):
                for node in t.attributes(name):
                    up = t.up[node]
                    if isinstance(node.ctx, ast.Store):
                        continue
                    shows = isinstance(up, ast.Dict)  # ``step_pages``
                    reports = isinstance(up, ast.Tuple) and ast.unparse(up) == (
                        "(self.focus_page, self.calibration_page, self.session_page)"
                    )
                    gives = isinstance(up, ast.Call) and ast.unparse(up.func) in (
                        p.page,
                        "BoardStep",
                        "SessionStep",
                    )
                    used = isinstance(up, ast.Attribute) and up.attr in uses_
                    if not (shows or reports or gives or used):
                        bad(node)
        if path == BOARD:
            for node in ast.walk(t.tree):
                name = getattr(node, "attr", None) or getattr(node, "id", None)
                if name != "focus" or isinstance(getattr(node, "ctx", None), ast.Store):
                    continue
                up = t.up[node]
                made = isinstance(up, ast.Assign) and t.place(node) in (
                    "BoardStep.__init__",
                    "CalibrationStepPage.inputs",
                )
                of_inputs = ast.unparse(node) == "i.focus"  # a text (``BoardInputs``)
                used = isinstance(up, ast.Attribute) and up.attr in OTHER_USES
                if not (used or made or of_inputs):
                    bad(node)
        for node in ast.walk(t.tree):
            if isinstance(node, ast.Constant) and node.value in WORDS:
                bad(node)
    for name, got, want in (
        ("the commands", commands, [(p.path, f"{p.step}.start") for p in PAGES]),
        ("the calls of start", calls, [(p.path, f"{p.page}._start") for p in PAGES]),
        ("the slots of the buttons", slots, [(p.path, f"{p.page}.__init__") for p in PAGES]),
        ("the start of the pictures", takes, [(f, f"{c}.{n}") for n, (f, c) in SECOND.items()]),
        ("the call for the pictures", lights, [(f, f"{c}._on_light") for f, c in SECOND.values()]),
        ("the event of the light", events, [(p.path, f"{p.step}.__init__") for p in PAGES]),
    ):
        if sorted(got) != sorted(want):
            found.append(f"{name}: {got}")
    return found


def test_only_the_function_of_the_click_makes_the_command() -> None:
    """The command has one place, its function has one caller, and that one is the slot of one
    button. Nothing else in ``ui/`` uses them, and nothing pushes the button."""
    assert {p.path: "start" for p in PAGES} == BUTTONS, "this scan must examine each such button"
    assert other_ways(sources()) == []


TIMER = "        QTimer.singleShot(1500, {})\n"
IN_STEP = "        self.phase = event.phase\n"
IN_PAGE = "        self.kept = KeptBoard(store)\n"
IN_WINDOW = "        self.profiles.show_window()\n"
IN_BOARD = "        self._released = self.calculate_sent = self._keeps = False\n"
IN_BOARD_EVENT = '        self.calculate_sent = False\n        if event.phase != "calculating":\n'
FILES, IN_FILES = "ui/calibration_files.py", "        self.list.clear()\n"
COMMANDS = "flopshot.core.commands"
IN_BOARD_PAGE = "        self.values.changed.connect(step.changed)\n"
IN_SESSION = "        self._id_before = None\n"
IN_SESSION_PAGE = "        self.end_button.clicked.connect(lambda: step.end())\n"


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
        # The same for the page "Camera calibration".
        (BOARD, IN_BOARD, TIMER.format("lambda: self.start(None)")),
        (BOARD, IN_BOARD, "        self._timer.timeout.connect(self.start)\n"),
        (BOARD, IN_BOARD, "        self.proxy.command(cmd.ArmForCalibration(STEP))\n"),
        (BOARD, IN_BOARD, "        make = cmd.ArmForCalibration\n"),
        (BOARD, IN_BOARD, "        self.focus.start(None)\n"),
        (BOARD, IN_BOARD, "        other = self.focus.start\n"),
        (BOARD, IN_BOARD, "        go(self.focus)\n"),
        (BOARD, IN_BOARD, "        self._pictures()\n"),
        (BOARD, IN_BOARD, TIMER.format("self._pictures")),
        (BOARD, IN_BOARD, "        self.proxy.command(cmd.StartBoardCapture())\n"),
        # A second start of the pictures. The first five: the review of #640.
        (BOARD, IN_BOARD_EVENT, "        self._on_light(self.light)\n"),
        (BOARD, IN_BOARD_EVENT, TIMER.format("lambda: self._on_light(self.light)")),
        (
            BOARD,
            IN_BOARD_PAGE,
            "        self.values.changed.connect(lambda: step._on_light(step.light))\n",
        ),
        (FILES, IN_FILES, f"        from {COMMANDS} import StartBoardCapture\n"),
        (FILES, IN_FILES, "        self.proxy.command(getattr(cmd, 'StartBoardCapture')())\n"),
        (FILES, IN_FILES, "        self.proxy.command(cmd.StartBoardCapture())\n"),
        (FILES, IN_FILES, f"        from {COMMANDS} import StartBoardCapture as Later\n"),
        (FILES, IN_FILES, "        make = cmd.StartBoardCapture\n"),
        (BOARD, IN_BOARD_EVENT, TIMER.format("self._on_light")),
        (BOARD, IN_BOARD_EVENT, "        later = self._on_light\n"),
        (BOARD, IN_BOARD_EVENT, "        BoardStep._on_light(self, event)\n"),
        (BOARD, IN_BOARD_EVENT, "        getattr(self, '_on_light')(event)\n"),
        (BOARD, IN_BOARD_PAGE, "        self.values.changed.connect(step._on_light)\n"),
        (BOARD, IN_BOARD_PAGE, "        proxy.events.watch_light.emit(step.light)\n"),
        ("ui/main_window.py", IN_WINDOW, "        self.board_step._on_light(None)\n"),
        (FOCUS, IN_STEP, f"        from {COMMANDS} import ArmForCalibration\n"),
        (BOARD, IN_BOARD_PAGE, TIMER.format("self._start")),
        (BOARD, IN_BOARD_PAGE, TIMER.format("lambda: self.step.start(values)")),
        (BOARD, IN_BOARD_PAGE, "        step.changed.connect(self._start)\n"),
        (BOARD, IN_BOARD_PAGE, "        self.folder.kept.connect(self._start)\n"),
        (BOARD, IN_BOARD_PAGE, "        self.focus_button.clicked.connect(self._start)\n"),
        (BOARD, IN_BOARD_PAGE, "        button = self.start_button\n"),
        (BOARD, IN_BOARD_PAGE, "        self.start_button.animateClick()\n"),
        (BOARD, IN_BOARD_PAGE, "        self.start_button.setShortcut('R')\n"),
        (BOARD, IN_BOARD_PAGE, "        self.start_button.clicked.emit()\n"),
        ("ui/main_window.py", IN_WINDOW, "        self.board_step.start(None)\n"),
        ("ui/main_window.py", IN_WINDOW, "        step = self.board_step\n"),
        ("ui/main_window.py", IN_WINDOW, "        self.calibration_page._start()\n"),
        ("ui/main_window.py", IN_WINDOW, "        getattr(self.calibration_page, '_start')()\n"),
        (
            "ui/main_window.py",
            IN_WINDOW,
            TIMER.format("self.calibration_page.start_button.click"),
        ),
        ("ui/calibration_files.py", "        self.list.clear()\n", "        self.step.start(1)\n"),
        # The same for the page "Session calibration".
        (SESSION, IN_SESSION, TIMER.format("lambda: self.start('mat')")),
        (SESSION, IN_SESSION, "        self._timer.timeout.connect(self.start)\n"),
        (SESSION, IN_SESSION, "        self.proxy.command(cmd.ArmForCalibration(STEP))\n"),
        (SESSION, IN_SESSION, "        make = cmd.ArmForCalibration\n"),
        (SESSION, IN_SESSION, f"        from {COMMANDS} import ArmForCalibration\n"),
        (SESSION, IN_SESSION, "        self._focus_page.start(None)\n"),
        (SESSION, IN_SESSION, "        self._board_page.start(None)\n"),
        (SESSION, IN_SESSION, "        other = self._board_page\n"),
        (SESSION, IN_SESSION, "        getattr(self, '_focus_page')\n"),
        (SESSION, IN_SESSION, "        self._run_frames()\n"),
        (SESSION, IN_SESSION, TIMER.format("self._run_frames")),
        (SESSION, IN_SESSION, "        getattr(self, '_run_frames')()\n"),
        (SESSION, IN_SESSION, "        self.proxy.command(cmd.RunSessionCalibration())\n"),
        (SESSION, IN_SESSION, "        self._on_light(self.light)\n"),
        (SESSION, IN_SESSION, TIMER.format("lambda: self._on_light(self.light)")),
        (SESSION, IN_SESSION, "        SessionStep._on_light(self, self.light)\n"),
        (SESSION, IN_SESSION_PAGE, TIMER.format("self._start")),
        (SESSION, IN_SESSION_PAGE, TIMER.format("lambda: self.step.start(level)")),
        (SESSION, IN_SESSION_PAGE, "        step.changed.connect(self._start)\n"),
        (SESSION, IN_SESSION_PAGE, "        self.end_button.clicked.connect(self._start)\n"),
        (SESSION, IN_SESSION_PAGE, "        button = self.start_button\n"),
        (SESSION, IN_SESSION_PAGE, "        self.start_button.animateClick()\n"),
        (SESSION, IN_SESSION_PAGE, "        self.start_button.setShortcut('R')\n"),
        (SESSION, IN_SESSION_PAGE, "        self.start_button.clicked.emit()\n"),
        (SESSION, IN_SESSION_PAGE, "        proxy.events.watch_light.emit(step.light)\n"),
        (FILES, IN_FILES, "        self.proxy.command(cmd.RunSessionCalibration())\n"),
        (FILES, IN_FILES, f"        from {COMMANDS} import RunSessionCalibration as Later\n"),
        (FILES, IN_FILES, "        getattr(cmd, 'RunSessionCalibration')\n"),
        ("ui/main_window.py", IN_WINDOW, "        self.session_step.start('mat')\n"),
        ("ui/main_window.py", IN_WINDOW, "        step = self.session_step\n"),
        ("ui/main_window.py", IN_WINDOW, "        self.session_step._run_frames()\n"),
        ("ui/main_window.py", IN_WINDOW, "        self.session_step._on_light(None)\n"),
        ("ui/main_window.py", IN_WINDOW, "        self.session_page._start()\n"),
        ("ui/main_window.py", IN_WINDOW, "        getattr(self, 'session_step')\n"),
        ("ui/main_window.py", IN_WINDOW, TIMER.format("self.session_page.start_button.click")),
    ],
)
def test_the_scan_finds_each_other_way_to_arm(path: str, after: str, line: str) -> None:
    # The other files are clean (the test above), and they are many.
    files = {
        name: text for name, text in sources().items() if name in {FOCUS, BOARD, SESSION, path}
    }
    assert other_ways(files) == []
    assert files[path].count(after) == 1
    before = after == IN_BOARD_EVENT  # its last line starts a block
    files[path] = files[path].replace(after, line + after if before else after + line)
    assert other_ways(files)


def test_the_scan_finds_each_form() -> None:
    for text in (
        "from flopshot.core import commands as cmd\napp.command(cmd.ArmForCalibration('x'))",
        "from flopshot.core.commands import ArmForCalibration as Later",
        "make = getattr(cmd, 'ArmForCalibration')",
        "make = cmd.ArmForCalibration",
    ):
        assert uses(text), text
        assert uses(text.replace(NAME, PICTURES), PICTURES), text
    assert not uses('"""The text tells ``ArmForCalibration``."""\n# ArmForCalibration\n')
