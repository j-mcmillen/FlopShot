"""The rule for the names of secrets, and its two users: the log and the problem report (#423)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from flopshot import applog, problemreport
from flopshot.secretnames import has_secret_name, is_secret_name

SECRET = [
    "key",
    "vlm/key",
    "gemini_key",
    "GEMINI_KEY",
    "service.key",
    "api_key",
    "apiKey",
    "api key",
    "access-key-id",
    "private_key",
    "password",
    "passphrase",
    "client_secret",
    "service_token",
    "access_tokens",
    "credentials",
    "proxy_authorization",
    "authorisation",
]
#: Names that are not secrets. The second part: the keys of the settings store of the app and the
#: fields of its JSON texts.
NOT_SECRET = [
    *("keys", "hotkey", "key_bindings", "monkey", "keyboard", "", "pass", "author"),
    *("clubs", "players", "name", "club", "ball", "player", "location", "light", "setup"),
    *("firmware/last_folder", "tee_watch", "opengolfsim", "vlm", "vlm_served_names"),
    *("cameras/a/rotation", "enabled", "backend", "model", "timeout_s", "host", "port"),
]


@pytest.mark.parametrize("name", SECRET)
def test_the_names_of_secrets(name: str) -> None:
    assert is_secret_name(name)


@pytest.mark.parametrize("name", NOT_SECRET)
def test_the_names_that_are_not_secrets(name: str) -> None:
    assert not is_secret_name(name)


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ('{"api_key": "K-1", "bad": ', True),
        ('{\\"api_key\\": \\"K-1\\", ', True),
        ("{'key': 'K-1'}", True),
        ("{key: K-1}", True),
        ('{"api_key" "K-1"}', True),
        ('{"keys": 1, "hotkey": "x", ', False),
        ("[bay 2] the key light is on the left", False),
    ],
)
def test_a_damaged_json_text(text: str, secret: bool) -> None:
    assert has_secret_name(text) is secret


def values(name: str) -> dict[str, object]:
    """The secret in all the places where a setting can have it."""
    return {
        name: "SEKRIT-11",
        "vlm": json.dumps({"backend": "x", name: "SEKRIT-22", "n": [{name: 987654321}]}),
        "nested": {"list": [{name: "SEKRIT-33"}], "text": json.dumps([{name: "SEKRIT-44"}])},
        "damaged": '{"' + name + '": "SEKRIT-55", "bad": ',
        "damaged_in": json.dumps({"inner": ' {"' + name + '": "SEKRIT-66'}),
        "hotkey": "F5",
        "light": "[bay 2] the key light is on the left",
    }


@pytest.mark.parametrize("name", SECRET)
def test_the_log_and_the_report_hide_the_same_secrets(name: str, tmp_path: Path) -> None:
    settings = values(name)
    run = applog.setup(tmp_path, console=False, hooks=False, header={"settings": settings})
    run.close()
    entries = problemreport.plan(
        problemreport.ReportOptions(
            settings=settings, log_files=[run.path], user_names=[], homes=[], computers=[]
        )
    )
    texts = {e.name: problemreport.entry_bytes(e).decode() for e in entries if e.included}
    texts["the log on the disk"] = run.path.read_text("utf-8")
    for where, text in texts.items():
        assert "SEKRIT" not in text and "987654321" not in text, where
    shown = json.loads(texts["settings.json"])
    assert shown[name] == shown["damaged"] == "<set>"
    assert json.loads(shown["vlm"])["backend"] == "x"
    assert (shown["hotkey"], shown["light"]) == ("F5", settings["light"])
    assert "settings: hotkey = 'F5'" in texts["the log on the disk"]


def test_a_secret_without_a_value() -> None:
    assert applog.without_secrets({"key": "", "password": None}) == {
        "key": "<not set>",
        "password": "<not set>",
    }
