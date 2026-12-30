"""Install the wheel of the capture app in an empty environment and test that it starts.

    python tools/wheel_smoke.py dist/flopshot-<version>-py3-none-any.whl \\
        --requirements requirements.txt --source src/flopshot \\
        --work <new folder out of the checkout>

``requirements.txt`` is the file of the locked dependencies with their hashes::

    uv export --locked --no-dev --no-emit-project --format requirements-txt -o requirements.txt

The script does the same steps as a user of a release: a new environment (the Python that runs
the script), ``pip install --require-hashes`` for the locked dependencies, then the wheel with
``--no-deps``. ``pip check`` then tells if the wheel needs something that is not in the lock. All
commands run in the work folder, thus a file that is only in the checkout cannot help them:

1. before the installation: the files of the package in the wheel are the files that git tracks in
   the source folder (``--source``, a folder of a checkout). A missing file and an extra file are
   errors. Without ``--source``, the script tells that it skipped this step;
2. each command of the distribution with ``--help`` (the list comes from its entry points);
3. ``flopshot --version`` (compared with the version of the distribution) and ``flopshot --env``;
4. the import of each module of the installed package, in one process;
5. the load of the window code (``flopshot.ui.app``) and a ``QApplication`` with no screen;
6. a short session of ``flopshot-record --sim``: it must write ``session.json`` and at least one
   record with ``shot.json``;
7. the commit of the build, if ``--expect-commit`` is given.

``--kernels compiled`` or ``--kernels numpy``: ``flopshot --env`` must tell that the app uses the
compiled kernels, or that it uses NumPy (the wheel ``py3-none-any``). With ``compiled``, a short
calculation with each kernel (``undistort``, and the light of a sphere with its derivatives) must
also give the bits of the NumPy code of the installed app.

``--reader compiled`` or ``--reader none``: ``flopshot --env`` must tell that the app has the
compiled reader of the stream cameras, or that it has not. With ``compiled``, the open of a camera
that cannot exist must also give the error of Windows.

THE SCRIPT USES ONLY THE SIMULATED CONTROLLER: no serial port, no camera, no OpenGolfSim. The
commands get a home folder in the work folder. None of them reads the settings of the app
(``flopshot-record`` reads the store only for real cameras). Standard library only.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import signal
import subprocess
import sys
import time
import venv
import zipfile
from collections.abc import Sequence
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[3]
WINDOWS = sys.platform == "win32"
INSTALL_LIMIT_S = 900
COMMAND_LIMIT_S = 120
#: The time for the end of the output of a command after the script stopped its processes.
STOP_LIMIT_S = 10
#: The time from one trigger of the simulated controller to the next, and the time after the last.
SHOT_EVERY_S = 3.0
SESSION_EXTRA_S = 2.0
#: The file that the build hook puts in the wheel (flopshot.buildinfo reads it).
COMMIT_FILE = "_build_commit.txt"
#: The compiled libraries that the build hook puts in the wheel of one system (flopshot.native and
#: flopshot.cameras.capture_lib).
LIBRARY_FILES = (
    *("_flopshot_native.dll", "_flopshot_native.elf", "_flopshot_native.dylib"),
    "_flopshot_capture.dll",
)
#: ``--kernels``: the start of the text in the line of ``flopshot --env``.
KERNELS_LINE = "Kernels of the analysis: "
KERNELS = {"compiled": "compiled library", "numpy": "NumPy"}
#: ``--reader``: as ``--kernels``. Without the library, the text is the reason.
READER_LINE = "Reader of the stream cameras: "
READER_COMPILED = "compiled library"

#: Runs in the new environment: the data of the installed distribution, as JSON.
INSPECT = """
import importlib.metadata, json, pathlib, flopshot
dist = importlib.metadata.distribution("flopshot")
print(json.dumps({
    "version": dist.version,
    "folder": str(pathlib.Path(flopshot.__file__).resolve().parent),
    "commands": sorted(e.name for e in dist.entry_points if e.group == "console_scripts"),
}))
"""

#: Runs in the new environment with the Qt platform "offscreen": imports the module of each ``.py``
#: file of the package. An import starts no window, no thread and no hardware access: the modules
#: do their work in functions, and each ``__main__`` module has the ``__name__`` guard. Thus no
#: module is left out. A module must not need the packages of an optional extra for its import (the
#: app runs without them: ``flopshot.vlm`` imports the SDKs in functions), so there is no exception
#: for them. The names come from the files: a folder without ``__init__.py`` hides no module.
IMPORT_ALL = """
import importlib, pathlib, sys
from flopshot.cameras import prepare_environment
prepare_environment()
import flopshot
root = pathlib.Path(flopshot.__file__).resolve().parent
names = []
for file in sorted(root.rglob("*.py")):
    parts = file.relative_to(root.parent).with_suffix("").parts
    names.append(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
failed = 0
for name in names:
    try:
        importlib.import_module(name)
    except (Exception, SystemExit) as exc:
        failed += 1
        print(f"the import of {name} fails: {type(exc).__name__}: {exc}")
print(f"import  {len(names) - failed} of {len(names)} modules")
sys.exit(1 if failed else 0)
"""

#: Runs in the new environment with the Qt platform "offscreen". It makes no main window: the
#: window reads the settings of the user.
LOAD_WINDOW = """
from flopshot.cameras import prepare_environment
prepare_environment()
import flopshot.ui.app
from PySide6.QtWidgets import QApplication
app = QApplication(["wheel-smoke"])
print("Qt platform:", app.platformName())
"""


#: Runs in the new environment (``--kernels compiled``): calculates the lens distortion and the
#: light of some spheres with the library and with NumPy. It fails if a bit is different, or if the
#: app uses NumPy for one of the calls.
COMPARE_KERNELS = """
import sys
import numpy as np
from flopshot import native
from flopshot.analysis import geometry
from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.detect import clublight, dimfit, shading

LIBRARY = native.load()
if LIBRARY.library is None:
    sys.exit(f"the app has no compiled kernels: {LIBRARY.text}")
calls = {"undistort": [], "shade_pixels": [], "dim_minimise": [], "dim_circle": []}

def watched(name):
    kernel = getattr(native, name)
    def call(*args, **options):
        done = kernel(*args, **options)
        calls[name].append(done is not None)
        return done
    return call

for name in calls:
    setattr(native, name, watched(name))

def results():
    model = CameraModel(
        fx_px=1400.0, fy_px=1405.0, cx_px=635.0, cy_px=405.0, width_px=1280, height_px=800,
        dist=(-0.31, 0.12, 0.0008, -0.0011, -0.02),
    )
    y, x = np.mgrid[-0.28:0.28:60j, -0.45:0.45:90j]
    out = {"undistort": list(geometry.undistort(model, x.ravel(), y.ravel()))}
    lens = shading.Lens.of(model, (800, 1280))
    light = out["shade_pixels"] = []
    for k, r in enumerate((6.0, 21.0, 57.0)):
        p = np.array([300.0 + 250 * k, 250.0 + 120 * k, r, -0.2, 0.1 * k, -0.1, 180.0, 12.0, 0, 0])
        half = int(r) + 5
        py, px = np.mgrid[-half : half + 1, -half : half + 1].astype(np.float64)
        s = shading.make_samples(lens, (px + p[0]).ravel(), (py + p[1]).ravel(), p)
        value, jl, jg = shading._shade_pixels(lens, s, p, light_jac=True, geom_jac=True)
        light += [value, *jl, *jg]
    # Step 14: a dim ball with a noise that needs no random numbers, and the edge of a circle.
    y, x = (v.ravel() for v in np.mgrid[352.0:449.0:3, 592.0:689.0:3])
    noise = 1.5 * np.sin(np.arange(x.size) ** 2 * 0.7)
    dark = np.full(x.size, 2.0)
    lens_values = (model.fx_px, model.fy_px, model.cx_px, model.cy_px)
    pixels = dimfit.FitPixels(*lens.rays(x, y), 0 * x, dark, dark / 3, lens_values)
    ball = dimfit.sphere_part(pixels, (640.0, 400.0, 44.0, 0.2, -0.1, 30.0)).part
    grey = np.rint(np.maximum(ball + dark - dimfit.BLACK_DN + noise, 0.0))
    pixels = dimfit.FitPixels(*lens.rays(x, y), grey, dark, dark / 3, lens_values)
    start = np.array([[644.0, 397.0, 47.0, 0.0, 0.0, 25.0]])
    out["dim_minimise"] = list(dimfit.minimise(pixels, start, grey < 60.0))
    turn = np.linspace(0.0, 5.0, 300)
    dx, dy = np.cos(turn), np.sin(turn)
    far = 46.0 + 0.5 * np.sin(np.arange(300.0) ** 2)
    edges = clublight.EdgePixels(640.0 + far * dx, 400.0 + far * dy, -dx, -dy)
    out["dim_circle"] = [np.array(dimfit.edge_circle(edges, 641.0, 399.0, 45.0))]
    return out

def with_status(status):
    native._STATE.status = status
    for used in calls.values():
        used.clear()
    return results()

want = with_status(native.Status(None, "NumPy"))
got = with_status(LIBRARY)
for name, used in calls.items():
    if not used or not all(used):
        sys.exit(f"the app uses NumPy and not the compiled kernel {name}")
    for i, (a, b) in enumerate(zip(want[name], got[name], strict=True)):
        if not np.isfinite(a).all() or not a.any():
            sys.exit(f"the reference of {name}, array {i}, is not a good test")
        if a.shape != b.shape or a.dtype != b.dtype or a.tobytes() != b.tobytes():
            sys.exit(f"the compiled kernel {name} does not give the bits of NumPy (array {i})")
values = sum(a.size for arrays in want.values() for a in arrays)
print(f"kernels {values} values of {LIBRARY.text}: the bits of NumPy")
"""


#: Runs in the new environment (``--reader compiled``): no camera can have this link.
OPEN_NO_CAMERA = r"""
import sys
from flopshot.cameras import capture_lib
from flopshot.cameras.capture_source import CaptureSourceError

category = "{e5323777-f976-4f5b-9b55-b94699c46e44}"
link = r"\\?\usb#vid_0000&pid_0000&mi_00#flopshot-test-no-camera#" + category + r"\global"
try:
    capture_lib.open_source(link, 1280, 800, 120.0)
except CaptureSourceError as exc:
    if exc.code is None:
        sys.exit(f"the reader does not reach Windows: {exc}")
    print(f"reader  {capture_lib.library_state().text}: {exc}")
else:
    sys.exit("the reader opened a camera that does not exist")
"""


class SmokeError(Exception):
    """A check that failed."""


def say(text: str) -> None:
    print(text, flush=True)


def notice(text: str) -> None:
    """A check that was not possible. On GitHub it is shown on the page of the run."""
    say(f"::notice::{text}" if os.environ.get("GITHUB_ACTIONS") == "true" else f"NOTICE  {text}")


def stop_tree(process: subprocess.Popen[str]) -> None:
    """Stop a command and the processes that it started. A program of the environment on Windows
    is a small ``.exe`` that starts Python: that child holds the pipe of the output open."""
    if WINDOWS:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(process.pid)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=STOP_LIMIT_S,
            )
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)  # run() gives the command its own group
    with contextlib.suppress(OSError):
        process.kill()  # if the command above did not stop it


def run(
    args: Sequence[str | Path],
    *,
    cwd: Path,
    env: dict[str, str],
    limit_s: float,
    show: bool = False,
) -> str:
    """The output (stdout and stderr) of a command that must end with the exit code 0."""
    command = [str(a) for a in args]
    words = [Path(command[0]).stem, *("<code>" if "\n" in word else word for word in command[1:])]
    name = " ".join(words) if len(command) < 12 else command[0]
    try:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            start_new_session=not WINDOWS,
        )
    except OSError as exc:
        raise SmokeError(f"does not start: {name}: {exc}") from exc
    try:
        text, _ = process.communicate(timeout=limit_s)
    except subprocess.TimeoutExpired as exc:
        stop_tree(process)
        try:
            text, _ = process.communicate(timeout=STOP_LIMIT_S)
        except subprocess.TimeoutExpired:  # a process that is not in the tree holds the pipe
            text = "(the output is not available)"
        raise SmokeError(f"no end after {limit_s:.0f} s: {name}\n{text}") from exc
    except BaseException:  # for example Ctrl+C: the command is not in the group of the terminal
        stop_tree(process)
        raise
    if process.returncode != 0:
        raise SmokeError(f"exit code {process.returncode}: {name}\n{text}")
    if show:
        say(text.rstrip())
    return text


def prepare_work(work: Path) -> Path:
    """The work folder: new or empty, and out of the checkout."""
    work = work.resolve()
    if work.is_relative_to(CHECKOUT):
        raise SmokeError(f"the work folder must be out of the checkout: {work}")
    if work.exists() and (not work.is_dir() or any(work.iterdir())):
        raise SmokeError(f"the work folder is not empty: {work}")
    work.mkdir(parents=True, exist_ok=True)
    return work


def tracked_files(source: Path) -> set[str]:
    """The files that git tracks in the source folder of the package, relative to its parent."""
    command = ["git", "ls-files", "-z"]
    try:
        done = subprocess.run(command, cwd=source, capture_output=True, encoding="utf-8")
    except OSError as exc:
        raise SmokeError(f"git ls-files does not run in {source}: {exc}") from exc
    files = {f"{source.name}/{name}" for name in done.stdout.split("\0") if name}
    if done.returncode != 0 or not files:
        raise SmokeError(f"git gives no files of {source}: {done.stderr.strip()}")
    return files


def check_files(wheel: Path, source: Path) -> int:
    """The files of the package in the wheel must be the files that git tracks in ``source``. The
    file of the commit and the compiled libraries are the permitted extra files. Returns the number
    of the files."""
    source = source.resolve()
    tracked = tracked_files(source)
    with zipfile.ZipFile(wheel) as archive:
        names = {n for n in archive.namelist() if not n.endswith("/")}
    packed = {n for n in names if n.startswith(f"{source.name}/")}
    missing = sorted(tracked - packed)
    permitted = {f"{source.name}/{name}" for name in (COMMIT_FILE, *LIBRARY_FILES)}
    extra = sorted(packed - tracked - permitted)
    parts = []
    if missing:
        parts.append("files of git that are not in the wheel: " + ", ".join(missing))
    if extra:
        parts.append("files in the wheel that git does not track: " + ", ".join(extra))
    if parts:
        raise SmokeError("; ".join(parts))
    return len(tracked)


def outside_environment() -> dict[str, str]:
    """The environment variables without those of Python and of an active environment."""
    drop = {"VIRTUAL_ENV", "VIRTUAL_ENV_PROMPT", "__PYVENV_LAUNCHER__"}
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() not in drop and not k.upper().startswith(("PYTHON", "FLOPSHOT_"))
    }
    env["PYTHONUTF8"] = "1"  # the output of the commands is read as UTF-8, also on Windows
    return env


def app_environment(env: dict[str, str], home: Path) -> dict[str, str]:
    """The environment of the commands of the app: a home folder in the work folder, no screen."""
    home.mkdir()
    out = dict(env)
    out.update(HOME=str(home), USERPROFILE=str(home), QT_QPA_PLATFORM="offscreen")
    out.update(XDG_CONFIG_HOME=str(home / ".config"), XDG_DATA_HOME=str(home / ".local" / "share"))
    return out


def program(folder: Path, name: str) -> Path:
    """A command of the environment ``folder``."""
    return folder / "Scripts" / f"{name}.exe" if WINDOWS else folder / "bin" / name


def install(work: Path, wheel: Path, requirements: Path, env: dict[str, str]) -> Path:
    """Make the environment and install the wheel. Returns the folder of the environment."""
    folder = work / "venv"
    venv.create(folder, with_pip=True)
    pip = [program(folder, "python"), "-m", "pip", "--disable-pip-version-check", "--no-input"]
    install_quiet = [*pip, "install", "--quiet"]
    run(
        [*install_quiet, "--require-hashes", "-r", requirements],
        cwd=work,
        env=env,
        limit_s=INSTALL_LIMIT_S,
    )
    run([*install_quiet, "--no-deps", wheel], cwd=work, env=env, limit_s=INSTALL_LIMIT_S)
    run([*pip, "check"], cwd=work, env=env, limit_s=COMMAND_LIMIT_S, show=True)
    return folder


def check_session(root: Path) -> tuple[int, list[object]]:
    """The number of the shot records in the data root and the ``app.commit`` of each."""
    sessions = sorted(root.rglob("session.json"))
    if len(sessions) != 1:
        raise SmokeError(f"{len(sessions)} files session.json in {root}, 1 is correct")
    json.loads(sessions[0].read_text(encoding="utf-8"))
    shots = sorted(sessions[0].parent.rglob("shot.json"))
    if not shots:
        raise SmokeError(f"no record with shot.json in {sessions[0].parent}")
    commits = []
    for shot in shots:
        data = json.loads(shot.read_text(encoding="utf-8"))
        commits.append((data.get("app") or {}).get("commit"))
    return len(shots), commits


def check_kernels(env_text: str, expected: str) -> None:
    """The line of ``flopshot --env`` with the kernels must tell the expected code."""
    lines = [x for x in env_text.splitlines() if x.startswith(KERNELS_LINE)]
    if len(lines) != 1 or not lines[0].startswith(KERNELS_LINE + KERNELS[expected]):
        raise SmokeError(f"flopshot --env does not tell {KERNELS[expected]!r}: {lines}")


def check_reader(env_text: str, expected: str) -> None:
    """The line of ``flopshot --env`` with the reader of the stream cameras."""
    lines = [x for x in env_text.splitlines() if x.startswith(READER_LINE)]
    compiled = [x.startswith(READER_LINE + READER_COMPILED) for x in lines]
    if compiled != [expected == "compiled"]:
        raise SmokeError(f"flopshot --env: the reader must be {expected!r}: {lines}")


def check_commit(package: Path, commits: list[object], expected: str, required: bool) -> None:
    """The commit in the wheel and in the records must be the commit of the build. A commit that
    is not there is an error only with ``--require-commit``."""
    path = package / COMMIT_FILE
    in_wheel = path.read_text(encoding="utf-8").strip() if path.is_file() else None
    found = [(f"the file {COMMIT_FILE} of the wheel", in_wheel)]
    found += [("app.commit of the records", c) for c in dict.fromkeys(commits)]
    for where, value in found:
        if value is None:
            text = f"{where}: no commit"
            if required:
                raise SmokeError(text)
            notice(f"{text}. The check of the commit is skipped.")
        elif value != expected:
            raise SmokeError(f"{where}: {value!r}, the commit of the build is {expected!r}")
        else:
            say(f"commit  {where}: {value}")


def smoke(args: argparse.Namespace) -> None:
    start = time.monotonic()
    wheel, requirements = args.wheel.resolve(), args.requirements.resolve()
    for path in (wheel, requirements):
        if not path.is_file():
            raise SmokeError(f"no file {path}")
    work = prepare_work(args.work)
    env = outside_environment()
    say(f"wheel   {wheel.name}, Python {sys.version.split()[0]}, {sys.platform}")
    if args.source is None:
        notice("The comparison of the wheel with the files of git is skipped (no --source).")
    else:
        say(f"files   {check_files(wheel, args.source)} files of git are in the wheel")
    environment = install(work, wheel, requirements, env)
    say(f"install {time.monotonic() - start:.1f} s")

    python = program(environment, "python")
    app_env = app_environment(env, work / "home")
    outside = work / "run"
    outside.mkdir()

    def app(*command: str | Path, show: bool = False, limit_s: float = COMMAND_LIMIT_S) -> str:
        return run(command, cwd=outside, env=app_env, limit_s=limit_s, show=show)

    info = json.loads(app(python, "-c", INSPECT))
    package = Path(info["folder"])
    if not package.is_relative_to(environment.resolve()):
        raise SmokeError(f"flopshot does not come from the new environment: {package}")

    commands = info["commands"]
    if "flopshot" not in commands or "flopshot-record" not in commands:
        raise SmokeError(f"the wheel does not have the commands of the app: {commands}")
    for name in commands:
        t0 = time.monotonic()
        text = app(program(environment, name), "--help")
        if "usage:" not in text:
            raise SmokeError(f"{name} --help shows no help:\n{text}")
        say(f"help    {name} ({time.monotonic() - t0:.1f} s)")

    flopshot = program(environment, "flopshot")
    version = app(flopshot, "--version").strip()
    if version != f"flopshot {info['version']}":
        raise SmokeError(f"flopshot --version gives {version!r}, the wheel has {info['version']}")
    say(f"version {version}")
    env_text = app(flopshot, "--env", show=True)
    if args.kernels is not None:
        check_kernels(env_text, args.kernels)
    if args.kernels == "compiled":
        app(python, "-c", COMPARE_KERNELS, show=True)
    if args.reader is not None:
        check_reader(env_text, args.reader)
    if args.reader == "compiled":
        app(python, "-c", OPEN_NO_CAMERA, show=True)
    app(python, "-c", IMPORT_ALL, show=True)
    app(python, "-c", LOAD_WINDOW, show=True)

    seconds = SHOT_EVERY_S * args.shots + SESSION_EXTRA_S
    data = work / "data"
    options = ["--sim", "--seed", "1", "--every", str(SHOT_EVERY_S), "--seconds", str(seconds)]
    app(
        *(
            program(environment, "flopshot-record"),
            *options,
            "--name",
            "wheel-smoke",
            "--data-root",
            data,
        ),
        show=True,
        limit_s=seconds + COMMAND_LIMIT_S,
    )
    count, commits = check_session(data)
    if args.expect_commit:
        check_commit(package, commits, args.expect_commit, args.require_commit)
    say(
        f"OK      {len(commands)} commands with --help, {count} shot records, "
        f"{time.monotonic() - start:.1f} s"
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description="Install the wheel in an empty environment and test it."
    )
    p.add_argument("wheel", type=Path, help="the wheel of the capture app")
    p.add_argument(
        "--requirements", type=Path, required=True, help="the locked dependencies with their hashes"
    )
    p.add_argument("--work", type=Path, required=True, help="a new folder out of the checkout")
    p.add_argument(
        "--source",
        type=Path,
        help="the folder src/flopshot of a checkout: the wheel must have the files that git tracks",
    )
    p.add_argument("--shots", type=int, default=3, help="triggers of the short session (default 3)")
    p.add_argument("--expect-commit", help="the commit that the wheel and its records must have")
    p.add_argument(
        "--require-commit",
        action="store_true",
        help="--expect-commit: a wheel or a record without a commit is an error, not a notice",
    )
    p.add_argument(
        "--kernels",
        choices=sorted(KERNELS),
        help="the kernels of the analysis that the installed app must use",
    )
    p.add_argument(
        "--reader",
        choices=("compiled", "none"),
        help="the installed app must have the compiled reader of the stream cameras, or not",
    )
    args = p.parse_args(argv)
    if args.shots < 1:
        p.error("--shots must be 1 or more")
    if args.require_commit and not args.expect_commit:
        p.error("--require-commit needs --expect-commit")
    try:
        smoke(args)
    except SmokeError as exc:
        say(f"ERROR   {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
