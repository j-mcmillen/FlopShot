"""Issues #614 and #638: which files of the app can use ``ArmForCalibration`` and
``ArmAndStartBoardCapture``. SAFETY: these commands arm the strobe while a person is possibly at the
unit. Only a click on a button whose text tells that it arms can send them: no window that opens, no
timer and no script of the app.

Each part of issue #542 with such a button adds its file to ``BUTTONS``, on purpose. Part 8 (issue
#630) added ``ui/focus_step.py``: the button "Start the focus step: this arms the strobe", with the
first command. Part 9 (issue #637) added ``ui/calibration_step.py``: the button "Start the pictures:
this arms the strobe", with the second one (issue #638). Part 11 (issue #655) added
``ui/session_step.py``: the button "Start the calibration: this arms the strobe", with the first
command: the core has no single command yet that also starts the calibration frames (issue #660).
Add nothing else."""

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
#: The files with a button that arms, and the command of its click. None of ``runner/``.
BUTTONS = {
    "ui/focus_step.py": NAME,
    "ui/calibration_step.py": START,
    "ui/session_step.py": NAME,
}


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


@pytest.mark.parametrize("name", [NAME, START])
def test_only_the_permitted_files_use_the_command(name: str) -> None:
    files = sorted(SOURCES.rglob("*.py"))
    assert len(files) > 100
    found = {
        str(path.relative_to(SOURCES).as_posix())
        for path in files
        if uses(path.read_text(encoding="utf-8"), name)
    }
    places = CORE | {path for path, command in BUTTONS.items() if command == name}
    assert found == places, (
        f"{sorted(found ^ places)}: only a button whose text tells that it arms the strobe can "
        f"send {name}. Read the text of this file before you change the list."
    )


@pytest.mark.parametrize("name", ["StartBoardCapture", "RunSessionCalibration"])
def test_only_the_permitted_files_start_the_pictures(name: str) -> None:
    """These commands start the calibration flashes. The page "Camera calibration" has the first one
    only as the values of the command that arms. For the page "Session calibration", the second one
    is the second half of the click (``other_ways``)."""
    found = {
        path.relative_to(SOURCES).as_posix()
        for path in sorted(SOURCES.rglob("*.py"))
        if uses(path.read_text(encoding="utf-8"), name)
    }
    assert found == PICTURE_PLACES[name], sorted(found ^ PICTURE_PLACES[name])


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
    """A page with a button that arms, with ``command``. ``call``: the one call of
    ``<step>.start``. The other two: the names of its two objects in the main window."""

    path: str
    command: str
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
        NAME,
        "FocusStep",
        "FocusStepPage",
        "self.step.start(self.kept.board)",
        "focus_step",
        "focus_page",
    ),
    Arming(
        BOARD,
        START,
        "BoardStep",
        "CalibrationStepPage",
        "self.step.start(values)",
        "board_step",
        "calibration_page",
    ),
    Arming(
        SESSION,
        NAME,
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
    "asked",
    "phase",
    "busy",
    "active",
    # A signal out of the focus step (issue #676): its light is on, thus the mark "Focus locked" of
    # the page "Camera calibration" is not proved any more. It starts nothing and sends no command.
    "lenses_open",
}
#: "unlock_focus" (issue #676) removes the mark "Focus locked" of the page "Camera calibration". It
#: changes a value of the page only.
PAGE_USES = {"show_state", "inputs", "folder", "unlock_focus"}
#: What the page "Camera calibration" can do with the focus step of the other page (``self.focus``
#: and ``focus``): it ends that step, and it never starts it.
OTHER_USES = {"busy", "loose", "end"}
#: What the page "Session calibration" can do with the steps of the two other pages: it looks if
#: they are in work (``SessionStep.others``).
LOOKS = {"_focus_page": {"busy"}, "_board_page": {"state", "phase"}}
#: The old second start of the page "Camera calibration". It must not come back (issue #638).
GONE = "_pictures"
#: No code gets a part of the path by its name.
WORDS = {"_start", "start_button", "animateClick", GONE, "_run_frames", "_on_light"} | {
    word for p in PAGES for word in (p.page_name, p.step, p.page)
}
WORDS |= {"board_step", "session_step", *LOOKS}  # "focus_step" is also the name of a module
#: The start of the pictures. In ``ui/`` it is only the argument of the command that arms: the core
#: starts the pictures when the light is on, and no page does it (issue #638).
PICTURES = "StartBoardCapture"
#: The start of the calibration frames. It arms nothing, but it is the second half of the click of
#: the page "Session calibration": one place makes it, and only the event of the light calls it.
FRAMES = "RunSessionCalibration"
PICTURE_PLACES = {
    PICTURES: CORE | {"core/board_capture.py", BOARD},
    FRAMES: CORE | {"core/calibration.py", SESSION},
}
#: The function that makes ``FRAMES``: its file and its class. Its only caller is the slot of the
#: light.
SECOND = {"_run_frames": (SESSION, "SessionStep")}
#: The slot of the event of the light. The event comes only from the queue of the core
#: (``ui/bridge.py``).
LIGHT_SLOT = "events.watch_light.connect(self._on_light)"
#: Each use of that event in ``ui/``. The second one is of the setup light, which never arms.
LIGHT_READERS = (LIGHT_SLOT, "proxy.events.watch_light.connect(self._on_event)")
#: All that the page "Camera calibration" does with an event of the light: it shows it.
LIGHT_BODY = ["self.light = event", "self.changed.emit()"]
#: The functions of that page that give a command to the core, one item for each place. "start" is
#: the click, and the others never arm. No slot of an event is here, and only these call
#: ``release``: a way out, the Stop of the user, a fault, and a camera lost during the pictures.
SENDERS = [
    "calculate",
    "calculate",
    "end",
    "release",
    "release",
    "set_pose_time",
    "start",
    "start",
]
#: ``SetBoardPoseTime`` (issue #665) never arms. Its path has the same form as that of the arm: the
#: two buttons of ``PoseTimeRow`` -> the slot ``<page>._pose_time`` -> ``<step>.set_pose_time`` ->
#: the command. All uses of each name in ``ui/``: (file, place, expression).
POSE_TIME = "SetBoardPoseTime"
MODE = "ui/board_mode.py"
POSE_PATH = {
    POSE_TIME: [(BOARD, "BoardStep.set_pose_time", "cmd.SetBoardPoseTime(seconds)")],
    "set_pose_time": [
        (BOARD, "CalibrationStepPage._pose_time", "self.step.set_pose_time(seconds)")
    ],
    "_pose_time": [(BOARD, "CalibrationStepPage.__init__", "self._pose_time")],
    "asked.connect": [
        (BOARD, "CalibrationStepPage.__init__", "self.pose_row.asked.connect(self._pose_time)")
    ],
    "asked.emit": [(MODE, "PoseTimeRow._ask", "self.asked.emit")],
    "_ask": [
        (MODE, "PoseTimeRow.__init__.lambda", "self._ask(-STEP_S)"),
        (MODE, "PoseTimeRow.__init__.lambda", "self._ask(STEP_S)"),
    ],
}
#: The live view (issue #665): its event goes to the display only, and the files of the display and
#: of the mode send nothing.
LIVE_READER = "proxy.events.board_live.connect(self.display.show_live)"
SILENT = ("ui/board_capture.py", "ui/board_live_view.py", MODE)
RELEASERS = ["_on_camera", "end", "fault", "leave", "user_stop"]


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


def light_and_commands(t: Tree) -> list[str]:
    """The page "Camera calibration": its slot of the light only shows it, and each command has its
    place."""
    found: list[str] = []
    for node in ast.walk(t.tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_on_light":
            body = [ast.unparse(n) for n in node.body[ast.get_docstring(node) is not None :]]
            if body != LIGHT_BODY:
                found.append(f"the slot of the light: {body}")
        if isinstance(node, ast.Constant) and node.value in ("command", "release", "send_stop"):
            found.append(f"line {node.lineno}: {node.value!r}")
    sends: list[ast.AST] = [*t.attributes("command")]
    sends += [n for n in ast.walk(t.tree) if isinstance(n, ast.Name) and n.id == "send_stop"]
    for name, nodes, want in (
        ("the commands", sends, SENDERS),
        ("the ends", t.attributes("release"), RELEASERS),
    ):
        got = sorted(t.place(n) for n in nodes)
        if got != [f"BoardStep.{place}" for place in want]:
            found.append(f"{name}: {got}")
    return found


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

        for name in (NAME, START):
            for node in t.attributes(name):
                commands.append((path, t.place(node), name))
                if not (isinstance(up := t.up[node], ast.Call) and up.func is node):
                    bad(node)
        for node in t.attributes(FRAMES):
            takes.append((path, t.place(node)))
            if not (isinstance(up := t.up[node], ast.Call) and up.func is node):
                bad(node)
        for node in t.attributes(PICTURES):
            call = t.up[node]
            arm = t.up[call]
            its = isinstance(call, ast.Call) and call.func is node
            if not (its and isinstance(arm, ast.Call) and arm.args == [call]) or (
                getattr(arm.func, "attr", "") != START
            ):
                bad(node)
        # Each other form of the names: an import, a name, a text for ``getattr``.
        for node in ast.walk(t.tree):
            names = [getattr(node, field, None) for field in ("id", "name", "asname", "value")]
            if any(isinstance(n, str) and n in (NAME, START, PICTURES, FRAMES) for n in names):
                bad(node)
        for node in t.attributes("_on_light"):
            if t.around(t.up[node]) == LIGHT_SLOT:
                events.append((path, t.place(node)))
            else:
                bad(node)
        for node in t.attributes("watch_light"):
            if t.around(node) not in LIGHT_READERS:
                bad(node)
        for node in t.attributes(GONE):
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
            if owner == "event" and isinstance(t.up[node], ast.Compare | ast.IfExp):
                continue  # ``BoardCaptureEvent.start`` is a word, and no function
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
            found.extend(f"{path}: {text}" for text in light_and_commands(t))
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
        ("the commands", commands, [(p.path, f"{p.step}.start", p.command) for p in PAGES]),
        ("the calls of start", calls, [(p.path, f"{p.page}._start") for p in PAGES]),
        ("the slots of the buttons", slots, [(p.path, f"{p.page}.__init__") for p in PAGES]),
        ("the start of the frames", takes, [(f, f"{c}.{n}") for n, (f, c) in SECOND.items()]),
        ("the call for the frames", lights, [(f, f"{c}._on_light") for f, c in SECOND.values()]),
        ("the event of the light", events, [(p.path, f"{p.step}.__init__") for p in PAGES]),
    ):
        if sorted(got) != sorted(want):
            found.append(f"{name}: {got}")
    return found


def pose_time_and_live(files: dict[str, str]) -> list[str]:
    """Each use of the path of ``SetBoardPoseTime`` and of the live view that is not permitted."""
    found: list[str] = []
    got: dict[str, list[tuple[str, str, str]]] = {name: [] for name in POSE_PATH}
    live = []
    for path, text in files.items():
        t = tree(text)
        for node in ast.walk(t.tree):
            if isinstance(node, ast.Constant) and node.value in POSE_PATH:
                found.append(f"{path}:{node.lineno}: {node.value!r}")
            if isinstance(node, ast.Name | ast.alias) and POSE_TIME in (
                getattr(node, "id", None),
                getattr(node, "name", None),
            ):
                found.append(f"{path}: {ast.unparse(node)}")
            if not isinstance(node, ast.Attribute):
                continue
            if path in SILENT and node.attr in ("command", "send_stop", "submit", "events"):
                found.append(f"{path}:{node.lineno}: {t.around(node)}")
            if node.attr == "board_live":
                live.append((path, t.around(node)))
            two = f"{getattr(node.value, 'attr', '')}.{node.attr}"
            mine = path in (BOARD, MODE)  # the main window has another ``_ask``
            for name in {node.attr, two} & set(POSE_PATH):
                if mine or name != "_ask":
                    where = t.around(node) if name != "asked.emit" else ast.unparse(node)
                    got[name].append((path, t.place(node), where))
    if live != [(BOARD, LIVE_READER)]:
        found.append(f"the live view: {live}")
    for name, want in POSE_PATH.items():
        if sorted(got[name]) != sorted(want):
            found.append(f"{name}: {got[name]}")
    return found


def test_the_time_of_a_pose_has_one_way_and_the_live_view_none() -> None:
    assert pose_time_and_live(sources()) == []


def test_only_the_function_of_the_click_makes_the_command() -> None:
    """The command has one place, its function has one caller, and that one is the slot of one
    button. Nothing else in ``ui/`` uses them, and nothing pushes the button."""
    assert {p.path: p.command for p in PAGES} == BUTTONS, "this scan must examine each such button"
    assert other_ways(sources()) == []


TIMER = "        QTimer.singleShot(1500, {})\n"
IN_STEP = "        self.phase = event.phase\n"
IN_PAGE = "        self.kept = KeptBoard(store)\n"
IN_WINDOW = "        self.profiles.show_window()\n"
IN_BOARD = "        self._released = self.calculate_sent = self._keeps = False\n"
IN_BOARD_EVENT = '        self.calculate_sent = False\n        if event.phase != "calculating":\n'
IN_LIGHT = "        self.light = event\n"
FILES, IN_FILES = "ui/calibration_files.py", "        self.list.clear()\n"
COMMANDS = "flopshot.core.commands"
IN_BOARD_PAGE = "        self.values.changed.connect(step.changed)\n"
IN_SESSION = "        self._id_before = None\n"
IN_SESSION_PAGE = "        self.end_button.clicked.connect(lambda: step.end())\n"
IN_SESSION_EVENT = "            self._active_seen = True\n"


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
        (BOARD, IN_BOARD, "        self.proxy.command(cmd.StartBoardCapture())\n"),
        (BOARD, IN_BOARD, "        self._pictures()\n"),
        (BOARD, IN_BOARD, TIMER.format("self._pictures")),
        # The command of this page (issue #638): a second place, another file, each other form.
        (BOARD, IN_BOARD, "        self.proxy.command(cmd.ArmAndStartBoardCapture())\n"),
        (BOARD, IN_BOARD, "        make = cmd.ArmAndStartBoardCapture\n"),
        (BOARD, IN_BOARD, TIMER.format("lambda: self._again(cmd.ArmAndStartBoardCapture())")),
        (BOARD, IN_BOARD, "        make = getattr(cmd, 'ArmAndStartBoardCapture')\n"),
        (BOARD, IN_BOARD, f"        from {COMMANDS} import ArmAndStartBoardCapture\n"),
        (BOARD, IN_BOARD, "        x = cmd.ArmAndStartBoardCapture(cmd.StartBoardCapture())\n"),
        (FILES, IN_FILES, "        self.proxy.command(cmd.ArmAndStartBoardCapture())\n"),
        (FILES, IN_FILES, "        getattr(cmd, 'ArmAndStartBoardCapture')()\n"),
        (FILES, IN_FILES, f"        from {COMMANDS} import ArmAndStartBoardCapture as Later\n"),
        ("ui/main_window.py", IN_WINDOW, "        x = cmd.ArmAndStartBoardCapture()\n"),
        (FOCUS, IN_STEP, "        self.proxy.command(cmd.ArmAndStartBoardCapture())\n"),
        # A command after an event of the light, or of another event.
        (BOARD, IN_LIGHT, "        self.leave()\n"),
        (BOARD, IN_LIGHT, "        self.proxy.command(cmd.UserActivity())\n"),
        (BOARD, IN_LIGHT, "        if event.state == 'on':\n            self._later(event)\n"),
        (BOARD, IN_LIGHT, "        self.light, later = event, self._later()\n"),
        (BOARD, IN_BOARD_EVENT, "        self.release()\n"),
        (BOARD, IN_BOARD_EVENT, "        event.start(None)\n"),
        (BOARD, IN_BOARD_EVENT, "        self.changed.connect(event.start)\n"),
        (BOARD, IN_BOARD_EVENT, "        self.proxy.command(cmd.UserActivity())\n"),
        (BOARD, IN_BOARD_EVENT, "        send_stop(self.proxy)\n"),
        (BOARD, IN_BOARD_EVENT, "        getattr(self.proxy, 'command')(None)\n"),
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
        (SESSION, IN_SESSION_EVENT, "            self._run_frames()\n"),
        # The command of one page on the other page.
        (SESSION, IN_SESSION, "        self.proxy.command(cmd.ArmAndStartBoardCapture())\n"),
        (SESSION, IN_SESSION, "        self.proxy.command(cmd.StartBoardCapture())\n"),
        (BOARD, IN_BOARD, "        self.proxy.command(cmd.RunSessionCalibration())\n"),
        (BOARD, IN_LIGHT, "        self.proxy.command(cmd.RunSessionCalibration())\n"),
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


IN_MODE = "        self._seconds = seconds\n"
IN_DISPLAY = "        self._live = event\n"
SET_TIME = "        self.proxy.command(cmd.SetBoardPoseTime(9.0))\n"


@pytest.mark.parametrize(
    ("path", "after", "line"),
    [
        (BOARD, IN_BOARD, SET_TIME),
        (BOARD, IN_LIGHT, SET_TIME),
        (BOARD, IN_BOARD, "        self.set_pose_time(9.0)\n"),
        (BOARD, IN_BOARD, TIMER.format("lambda: self.set_pose_time(9.0)")),
        (BOARD, IN_BOARD, "        make = cmd.SetBoardPoseTime\n"),
        (BOARD, IN_BOARD, "        make = getattr(cmd, 'SetBoardPoseTime')\n"),
        (BOARD, IN_BOARD, f"        from {COMMANDS} import SetBoardPoseTime\n"),
        (BOARD, IN_BOARD_PAGE, "        step.changed.connect(self._pose_time)\n"),
        (
            BOARD,
            IN_BOARD_PAGE,
            "        self.values.pose_spin.valueChanged.connect(self._pose_time)\n",
        ),
        (BOARD, IN_BOARD_PAGE, "        self.pose_row.asked.connect(self._start)\n"),
        (BOARD, IN_BOARD_PAGE, "        proxy.events.board_live.connect(self._start)\n"),
        (BOARD, IN_BOARD_PAGE, "        proxy.events.board_live.connect(lambda e: step.end())\n"),
        (FILES, IN_FILES, SET_TIME),
        (SESSION, IN_SESSION, SET_TIME),
        (SESSION, IN_SESSION, "        self._board_page.set_pose_time(9.0)\n"),
        (SESSION, IN_SESSION, "        proxy.events.board_live.connect(self._on_light)\n"),
        (MODE, IN_MODE, "        self._ask(1.0)\n"),
        (MODE, IN_MODE, "        self.asked.emit(9.0)\n"),
        (MODE, IN_MODE, TIMER.format("lambda: self._ask(1.0)")),
        ("ui/board_capture.py", IN_DISPLAY, SET_TIME),
        ("ui/board_capture.py", IN_DISPLAY, "        self.proxy.command(None)\n"),
        ("ui/board_capture.py", IN_DISPLAY, "        self.proxy.events.arm_state.emit(1)\n"),
    ],
)
def test_the_scan_finds_each_other_way_for_the_pose_time(path: str, after: str, line: str) -> None:
    files = {n: t for n, t in sources().items() if n in {BOARD, *SILENT, path}}
    assert pose_time_and_live(files) == []
    assert files[path].count(after) == 1
    files[path] = files[path].replace(after, after + line)
    assert pose_time_and_live(files)


def test_the_scan_finds_each_form() -> None:
    for text in (
        "from flopshot.core import commands as cmd\napp.command(cmd.ArmForCalibration('x'))",
        "from flopshot.core.commands import ArmForCalibration as Later",
        "make = getattr(cmd, 'ArmForCalibration')",
        "make = cmd.ArmForCalibration",
    ):
        assert uses(text), text
        for name in (PICTURES, START, FRAMES):
            assert uses(text.replace(NAME, name), name), text
    assert not uses('"""The text tells ``ArmForCalibration``."""\n# ArmForCalibration\n')
