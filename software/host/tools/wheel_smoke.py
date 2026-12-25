"""Install the wheel of the capture app in an empty environment and test that it starts.

    python tools/wheel_smoke.py dist/flopshot-<version>-py3-none-any.whl \\
        --requirements requirements.txt --work <new folder out of the checkout>

``requirements.txt`` is the file of the locked dependencies with their hashes::

    uv export --locked --no-dev --no-emit-project --format requirements-txt -o requirements.txt

The script does the same steps as a user of a release: a new environment (the Python that runs
the script), ``pip install --require-hashes`` for the locked dependencies, then the wheel with
``--no-deps``. ``pip check`` then tells if the wheel needs something that is not in the lock. All
commands run in the work folder, thus a file that is only in the checkout cannot help them:

1. each command of the distribution with ``--help`` (the list comes from its entry points);
2. ``flopshot --version`` (compared with the version of the distribution) and ``flopshot --env``;
3. the load of the window code (``flopshot.ui.app``) and a ``QApplication`` with no screen;
4. a short session of ``flopshot-record --sim``: it must write ``session.json`` and at least one
   record with ``shot.json``;
5. the commit of the build, if ``--expect-commit`` is given.

THE SCRIPT USES ONLY THE SIMULATED CONTROLLER: no serial port, no camera, no OpenGolfSim. The
commands get a home folder in the work folder. None of them reads the settings of the app
(``flopshot-record`` reads the store only for real cameras). Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import venv
from collections.abc import Sequence
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[3]
WINDOWS = sys.platform == "win32"
INSTALL_LIMIT_S = 900
COMMAND_LIMIT_S = 120
#: The time from one trigger of the simulated controller to the next, and the time after the last.
SHOT_EVERY_S = 3.0
SESSION_EXTRA_S = 2.0
#: The file that the build hook puts in the wheel (flopshot.buildinfo reads it).
COMMIT_FILE = "_build_commit.txt"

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


class SmokeError(Exception):
    """A check that failed."""


def say(text: str) -> None:
    print(text, flush=True)


def notice(text: str) -> None:
    """A check that was not possible. On GitHub it is shown on the page of the run."""
    say(f"::notice::{text}" if os.environ.get("GITHUB_ACTIONS") == "true" else f"NOTICE  {text}")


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
    name = " ".join([Path(command[0]).stem, *command[1:]]) if len(command) < 12 else command[0]
    try:
        done = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            timeout=limit_s,
        )
    except subprocess.TimeoutExpired as exc:
        output = exc.output or b""
        text = output.decode("utf-8", "replace") if isinstance(output, bytes) else output
        raise SmokeError(f"no end after {limit_s:.0f} s: {name}\n{text}") from exc
    except OSError as exc:
        raise SmokeError(f"does not start: {name}: {exc}") from exc
    if done.returncode != 0:
        raise SmokeError(f"exit code {done.returncode}: {name}\n{done.stdout}")
    if show:
        say(done.stdout.rstrip())
    return done.stdout


def prepare_work(work: Path) -> Path:
    """The work folder: new or empty, and out of the checkout."""
    work = work.resolve()
    if work.is_relative_to(CHECKOUT):
        raise SmokeError(f"the work folder must be out of the checkout: {work}")
    if work.exists() and (not work.is_dir() or any(work.iterdir())):
        raise SmokeError(f"the work folder is not empty: {work}")
    work.mkdir(parents=True, exist_ok=True)
    return work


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
    app(flopshot, "--env", show=True)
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
    p.add_argument("--shots", type=int, default=3, help="triggers of the short session (default 3)")
    p.add_argument("--expect-commit", help="the commit that the wheel and its records must have")
    p.add_argument(
        "--require-commit",
        action="store_true",
        help="--expect-commit: a wheel or a record without a commit is an error, not a notice",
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
