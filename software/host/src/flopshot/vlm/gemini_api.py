"""Backend "gemini_api": the Gemini API (Google Gen AI Python SDK ``google-genai``).

The key comes only from the environment: ``GEMINI_API_KEY``, else ``GOOGLE_API_KEY``. The
request has the image (``types.Part.from_bytes``) and the text of ``prompt.build_prompt``. The
answer format is JSON with the schema ``prompt.ANSWER_SCHEMA`` (``response_mime_type``
``application/json`` and ``response_json_schema``). ``source_version`` is the field
``model_version`` of the response, else the model name of the request.

Install the SDK with ``uv sync --extra vlm``.
"""

from __future__ import annotations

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

NAME = "gemini_api"
KEY_VARIABLES = ("GEMINI_API_KEY", "GOOGLE_API_KEY")
DEFAULT_MODEL = "gemini-3.8-flash"


class GeminiApiLabeller:
    """``client``: an object with ``models.generate_content``; ``types``: the module
    ``google.genai.types`` (the tests give fakes). None: the labeller imports the SDK and makes
    a ``google.genai.Client`` at the first call."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        timeout_s: float = 120.0,
        client: Any = None,
        types: Any = None,
    ) -> None:
        self.name = NAME
        self.model = model
        self.timeout_s = timeout_s
        self._client = client
        self._types = types

    def _sdk(self) -> tuple[Any, Any]:
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise LabellerUnavailable(
                "Gemini API: the package 'google-genai' is not installed. "
                "Install the VLM extras: uv sync --extra vlm"
            ) from exc
        return genai, types

    def client(self) -> Any:
        if self._client is None:
            key = next((os.environ[k].strip() for k in KEY_VARIABLES if os.environ.get(k)), "")
            if not key:
                raise LabellerUnavailable(
                    "Gemini API: set the environment variable GEMINI_API_KEY (or "
                    "GOOGLE_API_KEY) to an API key"
                )
            genai, types = self._sdk()
            options = types.HttpOptions(timeout=int(self.timeout_s * 1000))
            self._client = genai.Client(api_key=key, http_options=options)
        return self._client

    def label(self, request: LabelRequest) -> LabelResult:
        client = self.client()
        types = self._types if self._types is not None else self._sdk()[1]
        data = request.image_bytes()
        try:
            response = client.models.generate_content(
                model=self.model,
                contents=[
                    types.Part.from_bytes(data=data, mime_type=request.media_type(data)),
                    build_prompt(request),
                ],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_json_schema=ANSWER_SCHEMA,
                ),
            )
        except Exception as exc:  # the SDK errors: connection, status, timeout
            raise LabellerError(error_text("Gemini API", exc)) from None
        text = getattr(response, "text", None)
        if not text:
            raise LabellerError("Gemini API: the answer has no text (blocked or empty)")
        try:
            items, rejected = parse_answer(text, request)
        except ValueError as exc:
            raise LabellerError(f"Gemini API: the answer is not usable: {exc}") from None
        model = getattr(response, "model_version", None) or self.model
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
