"""Run a command line tool of a model service for one frame (shared by the CLI backends).

The tool runs in a new temporary folder that contains only the image. Thus the tool sees no
project files and no project configuration of the user. The folder is removed after the run.
The prompt goes to the standard input, so that the command line has only simple words. The
child gets a copy of the environment (``env``); it never gets a key from this app.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from flopshot.vlm.interface import LabellerError, LabellerUnavailable, LabelRequest, scrub

IMAGE_STEM = "frame"
#: The API key variables of each model service. A command line tool of one service does not get
#: the keys of the other services (and ``claude`` by default not its own key either).
ANTHROPIC_KEY_VARIABLES = ("ANTHROPIC_API_KEY",)
GEMINI_KEY_VARIABLES = ("GEMINI_API_KEY", "GOOGLE_API_KEY")
MAX_OUTPUT_TEXT = 300


def child_environment(remove: Sequence[str]) -> dict[str, str]:
    """A copy of the environment of the app without the variables ``remove``."""
    env = dict(os.environ)
    for name in remove:
        env.pop(name, None)
    return env


@dataclass(frozen=True)
class Output:
    returncode: int
    stdout: str
    stderr: str


def find_tool(name: str, executable: Sequence[str] | None, install: str) -> list[str]:
    """The command of the tool: ``executable`` if given (the tests give a fake script), else
    the tool on the PATH (``shutil.which``). ``LabellerUnavailable`` if it is not found."""
    if executable:
        return list(executable)
    path = shutil.which(name)
    if path is None:
        raise LabellerUnavailable(f"the command line tool '{name}' is not on the PATH. {install}")
    return [path]


def is_batch_file(command: Sequence[str]) -> bool:
    """True for a Windows .cmd or .bat file (an npm install). Windows runs it through cmd.exe,
    which does not keep the quotes of an argument: give it only simple words."""
    return os.name == "nt" and Path(command[0]).suffix.lower() in (".cmd", ".bat")


def image_bytes_and_suffix(request: LabelRequest) -> tuple[bytes, str]:
    """Read the image bytes of ``request`` and pick its file suffix (``.png`` or ``.jpg``)."""
    data = request.image_bytes()
    suffix = ".png" if request.media_type(data) == "image/png" else ".jpg"
    return data, suffix


def run_tool(
    command: Sequence[str],
    args: Callable[[str], Sequence[str]],
    image: bytes,
    suffix: str,
    prompt: str,
    timeout_s: float,
    env: Mapping[str, str],
    service: str,
) -> Output:
    """Write the image into a new temporary folder, run ``command + args(image_name)`` there
    with ``prompt`` on the standard input, and give the output. ``LabellerError`` on a time
    out or if the tool cannot start."""
    with tempfile.TemporaryDirectory(prefix="flopshot-vlm-") as folder:
        name = f"{IMAGE_STEM}{suffix}"
        (Path(folder) / name).write_bytes(image)
        try:
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            done = subprocess.run(
                [*command, *args(name)],
                input=prompt,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=folder,
                env=dict(env),
                timeout=timeout_s,
                check=False,
                creationflags=creationflags,
            )
        except subprocess.TimeoutExpired:
            raise LabellerError(f"{service}: no answer in {timeout_s:g} s") from None
        except OSError as exc:
            raise LabellerError(scrub(f"{service}: cannot start the tool: {exc}")) from None
    return Output(done.returncode, done.stdout or "", done.stderr or "")


def short(text: str) -> str:
    """A short text of the tool output for an error message, without a key."""
    text = scrub(" ".join(text.split()))
    return text if len(text) <= MAX_OUTPUT_TEXT else text[:MAX_OUTPUT_TEXT] + "..."
