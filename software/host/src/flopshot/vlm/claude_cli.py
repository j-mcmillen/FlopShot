"""Backend "claude_cli": the Claude Code command line tool ``claude`` in print mode.

It uses the subscription that the user logged in to with ``claude`` (``/login``). The app
gives no key. By default the child does not get ``ANTHROPIC_API_KEY`` of the environment, so
that the tool uses the subscription and not an API key (``keep_api_key`` changes this). The
child never gets the API keys of the other services (``GEMINI_API_KEY``, ``GOOGLE_API_KEY``).

The command (Claude Code documentation, "Run Claude Code programmatically" and "CLI
reference"):

    claude -p --output-format json --json-schema <ANSWER_SCHEMA> --model <model>
        --tools Read --allowedTools Read --disallowedTools mcp__* --strict-mcp-config
        --permission-mode dontAsk --no-session-persistence --max-turns <n>

- The prompt goes to the standard input. It names the image file ``frame.png`` (or
  ``frame.jpg``) in the working folder; the tool reads it with its Read tool.
- ``--tools Read``: the only built-in tool. ``--disallowedTools mcp__*`` and
  ``--strict-mcp-config``: no MCP tool. ``--permission-mode dontAsk``: each call that needs an
  approval is refused. The working folder is a new temporary folder with only the image.
- The answer: one JSON object on the standard output. The labels are in ``structured_output``
  (``--json-schema``). ``is_error`` true is an error. The model name comes from the keys of
  ``modelUsage``.
- On Windows a ``claude.cmd`` (npm install) cannot get the schema as an argument (cmd.exe
  changes the quotes). Then the tool runs without ``--json-schema`` and the parser reads the
  JSON from the text ``result``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from flopshot.vlm import _process
from flopshot.vlm.interface import LabellerError, LabelRequest, LabelResult
from flopshot.vlm.prompt import ANSWER_SCHEMA, PROMPT_VERSION, build_prompt, parse_answer

NAME = "claude_cli"
TOOL = "claude"
DEFAULT_MODEL = "sonnet"
MAX_TURNS = 4
SERVICE = "Claude Code"
INSTALL = "Install Claude Code and log in (run 'claude' one time), then try again."


class ClaudeCliLabeller:
    """``executable``: the command of the tool (the tests give a fake script). None: ``claude``
    on the PATH."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        timeout_s: float = 180.0,
        executable: Sequence[str] | None = None,
        keep_api_key: bool = False,
    ) -> None:
        self.name = NAME
        self.model = model
        self.timeout_s = timeout_s
        self.executable = list(executable) if executable else None
        self.keep_api_key = keep_api_key

    def command(self) -> list[str]:
        return _process.find_tool(TOOL, self.executable, INSTALL)

    def arguments(self, command: Sequence[str]) -> list[str]:
        args = ["-p", "--output-format", "json"]
        if not _process.is_batch_file(command):
            args += ["--json-schema", json.dumps(ANSWER_SCHEMA, separators=(",", ":"))]
        args += [
            "--model",
            self.model,
            "--tools",
            "Read",
            "--allowedTools",
            "Read",
            "--disallowedTools",
            "mcp__*",
            "--strict-mcp-config",
            "--permission-mode",
            "dontAsk",
            "--no-session-persistence",
            "--max-turns",
            str(MAX_TURNS),
        ]
        return args

    def environment(self) -> dict[str, str]:
        """The environment of the child: without the API keys of the other services, and
        without ``ANTHROPIC_API_KEY`` unless ``keep_api_key``."""
        remove = list(_process.GEMINI_KEY_VARIABLES)
        if not self.keep_api_key:
            remove += _process.ANTHROPIC_KEY_VARIABLES
        return _process.child_environment(remove)

    def label(self, request: LabelRequest) -> LabelResult:
        command = self.command()
        data = request.image_bytes()
        suffix = ".png" if request.media_type(data) == "image/png" else ".jpg"
        name = f"{_process.IMAGE_STEM}{suffix}"
        prompt = (
            f"Read the image file {name} in the current folder with the Read tool. Do not use "
            "another tool and do not read other files.\n\n" + build_prompt(request)
        )
        args = self.arguments(command)
        out = _process.run_tool(
            command,
            lambda _: args,
            data,
            suffix,
            prompt,
            self.timeout_s,
            self.environment(),
            SERVICE,
        )
        report = _read_report(out)
        answer: Any = report.get("structured_output")
        if answer is None:
            answer = report.get("result")
        if answer is None:
            raise LabellerError(f"{SERVICE}: the answer has no labels")
        try:
            items, rejected = parse_answer(answer, request)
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
    try:
        report = json.loads(out.stdout)
    except ValueError:
        report = None
    if not isinstance(report, dict):
        text = _process.short(out.stderr or out.stdout)
        raise LabellerError(f"{SERVICE}: exit code {out.returncode}: {text or 'no output'}")
    if report.get("is_error") or out.returncode != 0:
        text = _process.short(str(report.get("result") or report.get("subtype") or out.stderr))
        raise LabellerError(f"{SERVICE}: exit code {out.returncode}: {text}")
    return report


def _model_name(report: Mapping[str, Any], configured: str) -> str:
    """The full model name: the key of ``modelUsage`` that contains the configured name (an
    alias such as ``sonnet``), else the key with the most output tokens."""
    usage = report.get("modelUsage")
    if not isinstance(usage, dict) or not usage:
        return configured
    names = [str(k) for k in usage]
    for name in names:
        if configured in name:
            return name

    def output_tokens(name: str) -> float:
        value = usage.get(name)
        tokens = value.get("outputTokens") if isinstance(value, dict) else None
        return float(tokens) if isinstance(tokens, int | float) else 0.0

    return max(names, key=output_tokens)
