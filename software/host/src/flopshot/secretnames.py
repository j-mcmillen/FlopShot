"""The one rule that tells which settings are secrets (issue #423; design document, section 12.2).

The first lines of the app log (``applog``) and the problem report (``problemreport``) use it, so
that the report never has a value that the log hides. The rule looks at the names only:

- a name with an API key, an access key, a private key, a password, a passphrase, a secret, a
  token, a credential or an authorization in it;
- the name ``key``, and a name that ends with ``key`` after a character that is not a letter
  (``gemini_key``, ``vlm/key``). ``keys``, ``hotkey`` and ``key_bindings`` are not secrets.

The settings store keeps some settings as a JSON text, thus ``without_secrets`` also examines the
JSON texts in the values. This module has no Qt and writes no log.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping

SECRET_TEXT = "<set>"

_SECRET_NAME = re.compile(
    r"api.?key|access.?key|private.?key|(^|[^a-z])key$|passw|passphrase|secret|token|credential"
    r"|authori[sz]ation",
    re.IGNORECASE,
)
_NAME = r"[\w./\- ]+"
#: A name in a damaged JSON text: in quotes (also ``\"``), or before ``:`` or ``=``.
_NAME_IN_TEXT = re.compile(rf"[\"']({_NAME})\\*[\"']|({_NAME})(?=[\\\"'\s]*[:=])")


def is_secret_name(name: str) -> bool:
    """The value of a setting or of a field with this name is possibly a secret."""
    return _SECRET_NAME.search(name.strip()) is not None


def looks_like_json(text: str) -> bool:
    """The text starts as a JSON object or a JSON list. The text is possibly damaged."""
    return text.lstrip("\ufeff \t\r\n")[:1] in ("{", "[")


def has_secret_name(text: str) -> bool:
    """A damaged JSON text has the name of a secret in it: no part of it is safe to show."""
    found = _NAME_IN_TEXT.finditer(text)
    return any(is_secret_name(m.group(1) or m.group(2)) for m in found)


def without_secrets(
    value: object, name: str = "", *, empty: str | None = None, found: list[str] | None = None
) -> object:
    """A copy of the value of ``name`` with ``<set>`` in place of each secret. Mappings, lists and
    JSON texts in the value are examined too. A damaged JSON text with the name of a secret in it
    becomes ``<set>``.

    ``empty``: the text for a secret that has no value (None: the value stays). ``found`` gets the
    secrets, so that the caller can also remove them from other texts."""
    if is_secret_name(name):
        if not value:
            return value if empty is None else empty
        if found is not None and value is not True:
            found.append(value if isinstance(value, str) else str(value))
        return SECRET_TEXT
    if isinstance(value, Mapping):
        return {
            str(k): without_secrets(v, str(k), empty=empty, found=found) for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return [without_secrets(v, empty=empty, found=found) for v in value]
    if isinstance(value, str) and looks_like_json(value):
        try:
            inner = json.loads(value)
        except (ValueError, RecursionError):
            if not has_secret_name(value):
                return value
            if found is not None:
                found.append(value)
            return SECRET_TEXT
        clean = without_secrets(inner, empty=empty, found=found)
        return value if clean == inner else json.dumps(clean, ensure_ascii=False)
    return value
