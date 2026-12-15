"""``make_labeller``: the backend of the settings (task V10-T1).

The VLM labeller is off by default (``VlmSettings.enabled`` False). A backend module is
imported only when it is selected. To remove a backend, remove its module and its line in
``BACKENDS``.
"""

from __future__ import annotations

import importlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, fields
from typing import Any

from flopshot.vlm.interface import Labeller, LabellerUnavailable

#: backend name -> (module, class). The order is the order of a selection list.
BACKENDS: dict[str, tuple[str, str]] = {
    "claude_api": ("flopshot.vlm.claude_api", "ClaudeApiLabeller"),
    "gemini_api": ("flopshot.vlm.gemini_api", "GeminiApiLabeller"),
    "claude_cli": ("flopshot.vlm.claude_cli", "ClaudeCliLabeller"),
    "gemini_cli": ("flopshot.vlm.gemini_cli", "GeminiCliLabeller"),
}
DEFAULT_TIMEOUT_S = 120.0


@dataclass(frozen=True)
class VlmSettings:
    """The settings of the VLM labeller. ``model`` None: the default model of the backend
    (``DEFAULT_MODEL`` of its module). No API key here: the keys come only from the
    environment."""

    enabled: bool = False
    backend: str = "claude_api"
    model: str | None = None
    timeout_s: float = DEFAULT_TIMEOUT_S

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> VlmSettings:
        """Settings from a mapping (for example a part of the settings file). Unknown keys are
        ignored; a key with a name like ``api_key`` is refused."""
        for key in data:
            if "key" in str(key).lower() or "token" in str(key).lower():
                raise ValueError("the VLM settings must not contain a key: use the environment")
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


def backend_names() -> tuple[str, ...]:
    return tuple(BACKENDS)


def default_model(backend: str) -> str:
    module = _module(backend)
    return str(module.DEFAULT_MODEL)


def make_labeller(settings: VlmSettings | Mapping[str, Any], **options: Any) -> Labeller:
    """The labeller of the settings. ``options`` go to the backend class (the tests give a fake
    client or a fake executable). ``LabellerUnavailable`` if the function is off, or the
    backend is not known or cannot be imported."""
    if not isinstance(settings, VlmSettings):
        settings = VlmSettings.from_mapping(settings)
    if not settings.enabled:
        raise LabellerUnavailable("the VLM labeller is off (setting 'enabled')")
    if not settings.timeout_s or settings.timeout_s <= 0:
        raise ValueError("timeout_s must be more than 0")
    module = _module(settings.backend)
    cls = getattr(module, BACKENDS[settings.backend][1])
    model = settings.model or module.DEFAULT_MODEL
    check_model_name(model)
    return cls(model=model, timeout_s=float(settings.timeout_s), **options)


#: A model name: a letter or digit, then letters, digits and ``. _ : / @ -``, 1 to 100
#: characters. The name goes to a command line (CLI backends) and into the request; a name
#: that starts with "-" or has other characters (for example "&" or a space) is refused.
MODEL_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,99}$")


def check_model_name(model: object) -> str:
    """The model name, or ``ValueError`` with a clear text if it is not a good name."""
    if not isinstance(model, str) or not MODEL_NAME_PATTERN.fullmatch(model):
        raise ValueError(
            f"bad VLM model name {model!r}: use letters, digits and . _ : / @ - (start with a "
            "letter or a digit, at most 100 characters)"
        )
    return model


def _module(backend: str) -> Any:
    entry = BACKENDS.get(backend)
    if entry is None:
        raise LabellerUnavailable(
            f"unknown VLM backend {backend!r}; use one of: {', '.join(BACKENDS)}"
        )
    try:
        return importlib.import_module(entry[0])
    except ImportError as exc:
        raise LabellerUnavailable(f"the VLM backend {backend!r} is not available: {exc}") from exc
