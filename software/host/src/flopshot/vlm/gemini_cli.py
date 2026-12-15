"""Backend "gemini_cli": the Gemini CLI ``gemini`` in headless mode.

It uses the account that the user logged in to with ``gemini`` (or the key in the settings of
the tool). The app gives no key. The child does not get the API keys of the other services
(``ANTHROPIC_API_KEY``).

The command (Gemini CLI documentation, "Headless mode reference" and "CLI reference"):

    gemini -p "@frame.png ..." --output-format json --approval-mode plan -m <model>

- The main prompt goes to the standard input. The option ``-p`` has only the file reference
  ``@frame.png`` (or ``@frame.jpg``) and one short sentence: ``-p`` makes the run
  non-interactive, and its text is added to the standard input. The ``@`` reference includes
  the image file of the working folder in the request.
- ``--approval-mode plan``: the read-only mode; the tool does not write or run commands. The
  working folder is a new temporary folder with only the image.
- The answer: one JSON object on the standard output with ``response`` (the text of the model)
  and ``stats``, or ``error``. The parser reads the JSON of the labels from ``response``. The
  model name comes from the keys of ``stats.models`` if the tool gives them, else from the
  setting.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from flopshot.vlm import _process
from flopshot.vlm.interface import LabellerError, LabelRequest, LabelResult
from flopshot.vlm.prompt import PROMPT_VERSION, build_prompt, parse_answer

NAME = "gemini_cli"
TOOL = "gemini"
DEFAULT_MODEL = "gemini-3.8-flash"
SERVICE = "Gemini CLI"
INSTALL = "Install the Gemini CLI and log in (run 'gemini' one time), then try again."


class GeminiCliLabeller:
    """``executable``: the command of the tool (the tests give a fake script). None: ``gemini``
    on the PATH."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        timeout_s: float = 180.0,
        executable: Sequence[str] | None = None,
    ) -> None:
        self.name = NAME
        self.model = model
        self.timeout_s = timeout_s
        self.executable = list(executable) if executable else None

    def command(self) -> list[str]:
        return _process.find_tool(TOOL, self.executable, INSTALL)

    def arguments(self, image_name: str) -> list[str]:
        return [
            "-p",
            f"@{image_name} Label this image as the text above tells.",
            "--output-format",
            "json",
            "--approval-mode",
            "plan",
            "-m",
            self.model,
        ]

    def environment(self) -> dict[str, str]:
        """The environment of the child, without the API keys of the other services
        (``ANTHROPIC_API_KEY``). The Gemini keys stay: the tool can use them."""
        return _process.child_environment(_process.ANTHROPIC_KEY_VARIABLES)

    def label(self, request: LabelRequest) -> LabelResult:
        command = self.command()
        data = request.image_bytes()
        suffix = ".png" if request.media_type(data) == "image/png" else ".jpg"
        out = _process.run_tool(
            command,
            self.arguments,
            data,
            suffix,
            build_prompt(request),
            self.timeout_s,
            self.environment(),
            SERVICE,
        )
        report = _read_report(out)
        try:
            items, rejected = parse_answer(str(report.get("response") or ""), request)
        except ValueError as exc:
            raise LabellerError(f"{SERVICE}: the answer is not usable: {exc}") from None
        return LabelResult(
            NAME,
            _model_name(report, self.model),
            PROMPT_VERSION,
            request.camera,
            request.frame,
            request.kinds,
            items,
            rejected,
        )


def _read_report(out: _process.Output) -> Mapping[str, Any]:
    text = out.stdout.strip()
    report: Any = None
    try:
        report = json.loads(text)
    except ValueError:
        start = text.find("{")  # a line of the tool before the JSON object
        if start >= 0:
            try:
                report = json.loads(text[start:])
            except ValueError:
                report = None
    if not isinstance(report, dict):
        detail = _process.short(out.stderr or out.stdout)
        raise LabellerError(f"{SERVICE}: exit code {out.returncode}: {detail or 'no output'}")
    error = report.get("error")
    if error or out.returncode != 0:
        message = error.get("message") if isinstance(error, dict) else error
        detail = _process.short(str(message or out.stderr or "error"))
        raise LabellerError(f"{SERVICE}: exit code {out.returncode}: {detail}")
    return report


def _model_name(report: Mapping[str, Any], configured: str) -> str:
    stats = report.get("stats")
    models = stats.get("models") if isinstance(stats, dict) else None
    if isinstance(models, dict) and models:
        names = [str(k) for k in models]
        return next((n for n in names if configured in n), names[0])
    return configured
