"""Backend "claude_api": the Claude API (Anthropic Python SDK ``anthropic``).

The key comes only from the environment variable ``ANTHROPIC_API_KEY``. The request has the
image (base64) and the text of ``prompt.build_prompt``. The answer format is the JSON schema
``prompt.ANSWER_SCHEMA`` (structured outputs: ``output_config.format`` with the type
``json_schema``). ``source_version`` is the field ``model`` of the response.

Install the SDK with ``uv sync --extra vlm``.
"""

from __future__ import annotations

import base64
import os
from typing import Any

from flopshot.vlm.interface import (
    LabellerError,
    LabellerUnavailable,
    LabelRequest,
    LabelResult,
    error_text,
)
from flopshot.vlm.prompt import ANSWER_SCHEMA, PROMPT_VERSION, build_prompt, parse_answer

NAME = "claude_api"
KEY_VARIABLE = "ANTHROPIC_API_KEY"
DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_TOKENS = 4096


class ClaudeApiLabeller:
    """``client``: an object with ``messages.create`` (the tests give a fake). None: the
    labeller makes an ``anthropic.Anthropic`` client at the first call."""

    def __init__(
        self, model: str = DEFAULT_MODEL, timeout_s: float = 120.0, client: Any = None
    ) -> None:
        self.name = NAME
        self.model = model
        self.timeout_s = timeout_s
        self._client = client

    def client(self) -> Any:
        if self._client is None:
            key = os.environ.get(KEY_VARIABLE, "").strip()
            if not key:
                raise LabellerUnavailable(
                    f"Claude API: set the environment variable {KEY_VARIABLE} to an API key"
                )
            try:
                import anthropic
            except ImportError as exc:
                raise LabellerUnavailable(
                    "Claude API: the package 'anthropic' is not installed. "
                    "Install the VLM extras: uv sync --extra vlm"
                ) from exc
            self._client = anthropic.Anthropic(api_key=key, timeout=self.timeout_s)
        return self._client

    def label(self, request: LabelRequest) -> LabelResult:
        client = self.client()
        data = request.image_bytes()
        image = {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": request.media_type(data),
                "data": base64.standard_b64encode(data).decode("ascii"),
            },
        }
        try:
            response = client.messages.create(
                model=self.model,
                max_tokens=MAX_TOKENS,
                messages=[
                    {
                        "role": "user",
                        "content": [image, {"type": "text", "text": build_prompt(request)}],
                    }
                ],
                output_config={"format": {"type": "json_schema", "schema": ANSWER_SCHEMA}},
            )
        except Exception as exc:  # the SDK errors: connection, status, timeout
            raise LabellerError(error_text("Claude API", exc)) from None
        text = "".join(
            getattr(block, "text", "")
            for block in getattr(response, "content", ())
            if getattr(block, "type", None) == "text"
        )
        if getattr(response, "stop_reason", None) == "refusal":
            raise LabellerError("Claude API: the model refused the request")
        try:
            items, rejected = parse_answer(text, request)
        except ValueError as exc:
            raise LabellerError(f"Claude API: the answer is not usable: {exc}") from None
        model = getattr(response, "model", None) or self.model
        return LabelResult(
            NAME,
            str(model),
            PROMPT_VERSION,
            request.camera,
            request.frame,
            request.kinds,
            items,
            rejected,
        )
