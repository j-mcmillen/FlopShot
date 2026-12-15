"""The VLM labeller (task V10-T1, issue #111). Fakes only: no network call and no real tool.

The SDK clients are fakes. The command line backends run a fake tool: a small Python script
that records its arguments, its standard input and its working folder, and prints a prepared
answer.
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from dataset_rig import add_shot, make_session

from flopshot.storage import annotations as an
from flopshot.vlm import factory, prompt
from flopshot.vlm.claude_api import ClaudeApiLabeller
from flopshot.vlm.claude_cli import ClaudeCliLabeller
from flopshot.vlm.gemini_api import GeminiApiLabeller
from flopshot.vlm.gemini_cli import GeminiCliLabeller
from flopshot.vlm.interface import (
    LabellerError,
    LabellerUnavailable,
    LabelRequest,
    error_text,
    to_command,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
SECRET = "sk-test-0123456789abcdef"
ANSWER = {
    "balls": [
        {"x": 300.2, "y": 560.4, "r": 48.1, "at_rest": "yes", "partial": False, "confidence": 0.9},
        {"x": 533.1, "y": 519.1, "r": 47.1, "at_rest": "no", "partial": True, "confidence": 0.6},
    ],
    "clubs": [
        {
            "box_x_min": 160.5,
            "box_y_min": 520.5,
            "box_x_max": 249.5,
            "box_y_max": 620.5,
            "x": 205.3,
            "y": 571.8,
            "partial": False,
            "confidence": 0.7,
        }
    ],
    "tags": [{"tag": "glare", "note": "", "confidence": 0.5}],
}


def request(**changes: Any) -> LabelRequest:
    values: dict[str, Any] = {
        "image": PNG,
        "camera": "a",
        "frame": 0,
        "width": 1280,
        "height": 800,
        "kinds": ("ball", "club"),
    }
    values.update(changes)
    return LabelRequest(**values)


# ----- prompt and parser --------------------------------------------------------------------


def test_the_prompt_gives_the_frame_and_the_schema() -> None:
    text = prompt.build_prompt(request())
    assert "1280 pixels wide and 800 pixels high" in text
    assert "-0.5 and 1279.5" in text and "-0.5 and 799.5" in text
    assert json.dumps(prompt.ANSWER_SCHEMA, separators=(",", ":")) in text
    for tag in an.STANDARD_TAGS:
        assert f"- {tag}:" in text
    only_ball = prompt.build_prompt(request(kinds=("ball",)))
    assert "Do not give clubs" in only_ball
    assert prompt.PROMPT_VERSION == "1"
    # The schema uses only the words that both services accept (no ranges).
    words = json.dumps(prompt.ANSWER_SCHEMA)
    for word in ("minimum", "maximum", "minItems", "format", "anyOf"):
        assert word not in words


def test_the_parser_accepts_good_items() -> None:
    items, rejected = prompt.parse_answer(ANSWER, request())
    assert rejected == ()
    ball1, ball2, club, tag = items
    assert ball1 == an.NewBall(300.2, 560.4, 48.1, at_rest=True, confidence=0.9)
    assert ball2.at_rest is False and ball2.partial is True
    assert club == an.NewClub(160.5, 520.5, 249.5, 620.5, 205.3, 571.8, confidence=0.7)
    assert tag == an.NewTag("glare", "", confidence=0.5)
    # A text in a code block, as a model can give it.
    fenced = "Here:\n```json\n" + json.dumps(ANSWER) + "\n```"
    assert prompt.parse_answer(fenced, request())[0] == items


@pytest.mark.parametrize(
    ("kind", "item", "reason"),
    [
        ("balls", {"x": float("nan"), "y": 1, "r": 2, "at_rest": "no"}, "x is not a finite"),
        ("balls", {"x": 1, "y": 1, "r": 0, "at_rest": "no"}, "r is not more than 0"),
        ("balls", {"x": 1, "y": True, "r": 2, "at_rest": "no"}, "y is not a number"),
        ("balls", {"x": 1, "y": 1, "r": 2, "at_rest": "maybe"}, "at_rest"),
        ("balls", {"x": 1, "y": 1, "r": 2, "at_rest": "no", "confidence": 1.5}, "confidence"),
        (
            "clubs",
            {"box_x_min": -1, "box_y_min": 0, "box_x_max": 9, "box_y_max": 9, "x": 4, "y": 4},
            "not inside the frame",
        ),
        (
            "clubs",
            {"box_x_min": 0, "box_y_min": 0, "box_x_max": 1280, "box_y_max": 9, "x": 4, "y": 4},
            "not inside the frame",
        ),
        (
            "clubs",
            {"box_x_min": 5, "box_y_min": 0, "box_x_max": 5, "box_y_max": 9, "x": 5, "y": 4},
            "minimum",
        ),
        (
            "clubs",
            {"box_x_min": 0, "box_y_min": 0, "box_x_max": 9, "box_y_max": 9, "x": 40, "y": 4},
            "club point",
        ),
        ("tags", {"tag": "rain", "note": ""}, "unknown tag"),
        ("tags", {"tag": "user_wet", "note": ""}, "unknown tag"),
    ],
)
def test_the_parser_rejects_bad_items_with_a_reason(kind: str, item: Any, reason: str) -> None:
    answer = {"balls": [], "clubs": [], "tags": [], kind: [item]}
    items, rejected = prompt.parse_answer(answer, request())
    assert items == ()
    assert len(rejected) == 1 and reason in rejected[0].reason


def test_the_parser_rejects_a_kind_that_was_not_requested() -> None:
    items, rejected = prompt.parse_answer(ANSWER, request(kinds=("ball",)))
    assert [type(i).__name__ for i in items] == ["NewBall", "NewBall", "NewTag"]
    assert [r.reason for r in rejected] == ["the kind 'club' was not requested"]


@pytest.mark.parametrize("answer", ["no json here", "[1, 2]", '{"balls": {}}'])
def test_a_bad_answer_is_an_error(answer: str) -> None:
    with pytest.raises(ValueError):
        prompt.parse_answer(answer, request())


def test_the_request_checks_its_values(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        request(camera="c")
    with pytest.raises(ValueError):
        request(kinds=("tee",))
    with pytest.raises(ValueError):
        request(width=0)
    assert request(kinds=("ball", "ball")).kinds == ("ball",)
    path = tmp_path / "x.jpg"
    path.write_bytes(b"\xff\xd8\xff\xe0rest")
    assert request(image=path).media_type() == "image/jpeg"
    with pytest.raises(ValueError):
        request(image=b"GIF89a").media_type()


# ----- the command of the image label store -------------------------------------------------


def test_a_result_becomes_a_vlm_examination(tmp_path: Path) -> None:
    record = add_shot(make_session(tmp_path), 1, payload=True)
    labeller = ClaudeApiLabeller(client=FakeAnthropic(json.dumps(ANSWER), "claude-sonnet-5-5"))
    result = labeller.label(request())
    command = to_command(an.Annotations(), result, "2026-12-21T09:05:12.550031Z")
    a = an.write_command(record, command)
    exams = a.current_items(type="examination")
    assert [(e.kind, e.source, e.source_version, e.prompt_version) for e in exams] == [
        ("ball", "vlm", "claude-sonnet-5-5", "1"),
        ("club", "vlm", "claude-sonnet-5-5", "1"),
    ]
    assert [it.confidence for it in a.current_items(type="ball")] == [0.9, 0.6]
    assert an.frame_state(a, "a", 0, "ball") is an.FrameState.SOURCE_ONLY


# ----- Claude API -----------------------------------------------------------------------------


class FakeAnthropic:
    def __init__(self, text: str = "", model: str = "claude-x", error: Exception | None = None):
        self.calls: list[dict[str, Any]] = []
        self.text, self.model, self.error = text, model, error
        self.messages = self

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        block = SimpleNamespace(type="text", text=self.text)
        return SimpleNamespace(content=[block], model=self.model, stop_reason="end_turn")


def test_claude_api_sends_the_image_the_text_and_the_schema() -> None:
    client = FakeAnthropic(json.dumps(ANSWER), "claude-sonnet-5-5")
    result = ClaudeApiLabeller(model="claude-sonnet-5-5", client=client).label(request())
    (call,) = client.calls
    assert call["model"] == "claude-sonnet-5-5"
    image, text = call["messages"][0]["content"]
    assert image["source"]["media_type"] == "image/png"
    assert base64.b64decode(image["source"]["data"]) == PNG
    assert text["text"] == prompt.build_prompt(request())
    assert call["output_config"] == {
        "format": {"type": "json_schema", "schema": prompt.ANSWER_SCHEMA}
    }
    assert (result.backend, result.source_version, result.prompt_version) == (
        "claude_api",
        "claude-sonnet-5-5",
        "1",
    )
    assert len(result.items) == 4


def test_claude_api_key_and_package(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(LabellerUnavailable, match="ANTHROPIC_API_KEY"):
        ClaudeApiLabeller().label(request())
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    monkeypatch.setitem(sys.modules, "anthropic", None)  # the package is not installed
    with pytest.raises(LabellerUnavailable, match="uv sync --extra vlm") as info:
        ClaudeApiLabeller().label(request())
    assert SECRET not in str(info.value)


def test_an_error_text_never_has_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    client = FakeAnthropic(error=RuntimeError(f"401: bad key {SECRET}"))
    with pytest.raises(LabellerError) as info:
        ClaudeApiLabeller(client=client).label(request())
    assert SECRET not in str(info.value) and "[key removed]" in str(info.value)
    assert info.value.__cause__ is None and info.value.__context__ is not None
    monkeypatch.setenv("GEMINI_API_KEY", "gm-" + SECRET)
    assert SECRET not in error_text("x", ValueError("gm-" + SECRET))


def test_claude_api_bad_answer_is_an_error() -> None:
    with pytest.raises(LabellerError, match="not usable"):
        ClaudeApiLabeller(client=FakeAnthropic("sorry")).label(request())


# ----- Gemini API -----------------------------------------------------------------------------


class FakeTypes:
    class Part:
        @staticmethod
        def from_bytes(*, data: bytes, mime_type: str) -> Any:
            return ("part", data, mime_type)

    @staticmethod
    def GenerateContentConfig(**kwargs: Any) -> Any:  # noqa: N802 (SDK name)
        return ("config", kwargs)


class FakeGemini:
    def __init__(self, text: str | None, model_version: str | None = "gemini-x-001") -> None:
        self.calls: list[dict[str, Any]] = []
        self.text, self.model_version = text, model_version
        self.models = self

    def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return SimpleNamespace(text=self.text, model_version=self.model_version)


def test_gemini_api_sends_the_image_the_text_and_the_schema() -> None:
    client = FakeGemini(json.dumps(ANSWER))
    labeller = GeminiApiLabeller(model="gemini-3.8-flash", client=client, types=FakeTypes)
    result = labeller.label(request(kinds=("ball",)))
    (call,) = client.calls
    assert call["model"] == "gemini-3.8-flash"
    part, text = call["contents"]
    assert part == ("part", PNG, "image/png")
    assert text == prompt.build_prompt(request(kinds=("ball",)))
    assert call["config"] == (
        "config",
        {"response_mime_type": "application/json", "response_json_schema": prompt.ANSWER_SCHEMA},
    )
    assert result.source_version == "gemini-x-001" and result.kinds == ("ball",)
    assert len(result.rejected) == 1  # the club: not requested
    no_version = GeminiApiLabeller(client=FakeGemini(json.dumps(ANSWER), None), types=FakeTypes)
    assert no_version.label(request()).source_version == no_version.model
    with pytest.raises(LabellerError, match="no text"):
        GeminiApiLabeller(client=FakeGemini(None), types=FakeTypes).label(request())


def test_gemini_api_key_and_package(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(LabellerUnavailable, match="GEMINI_API_KEY"):
        GeminiApiLabeller().label(request())
    monkeypatch.setenv("GOOGLE_API_KEY", SECRET)
    monkeypatch.setitem(sys.modules, "google.genai", None)
    with pytest.raises(LabellerUnavailable, match="google-genai"):
        GeminiApiLabeller().label(request())


# ----- command line tools ---------------------------------------------------------------------

FAKE_TOOL = r"""
import json, os, sys, time
log = {"args": sys.argv[1:], "stdin": sys.stdin.read(), "cwd": os.getcwd(),
       "files": sorted(os.listdir(".")), "api_key": "ANTHROPIC_API_KEY" in os.environ}
with open(os.environ["FAKE_TOOL_LOG"], "w", encoding="utf-8") as f:
    json.dump(log, f)
time.sleep(float(os.environ.get("FAKE_TOOL_SLEEP", "0")))
sys.stdout.write(open(os.environ["FAKE_TOOL_OUT"], encoding="utf-8").read())
sys.exit(int(os.environ.get("FAKE_TOOL_EXIT", "0")))
"""


@pytest.fixture
def tool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    script = tmp_path / "fake_tool.py"
    script.write_text(FAKE_TOOL, encoding="utf-8")
    out = tmp_path / "out.txt"
    log = tmp_path / "log.json"
    monkeypatch.setenv("FAKE_TOOL_OUT", str(out))
    monkeypatch.setenv("FAKE_TOOL_LOG", str(log))

    def answer(obj: Any) -> None:
        out.write_text(obj if isinstance(obj, str) else json.dumps(obj), encoding="utf-8")

    def seen() -> dict[str, Any]:
        return json.loads(log.read_text("utf-8"))

    return SimpleNamespace(command=[sys.executable, str(script)], answer=answer, seen=seen)


def test_claude_cli_runs_the_tool_with_only_the_read_tool(
    tool: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    tool.answer(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": "",
            "structured_output": ANSWER,
            "modelUsage": {
                "claude-haiku-5-5": {"outputTokens": 10},
                "claude-sonnet-5-5": {"outputTokens": 900},
            },
        }
    )
    labeller = ClaudeCliLabeller(executable=tool.command)
    result = labeller.label(request())
    seen = tool.seen()
    args = seen["args"]
    assert args[:3] == ["-p", "--output-format", "json"]
    assert json.loads(args[args.index("--json-schema") + 1]) == prompt.ANSWER_SCHEMA
    for pair in (
        ("--model", "sonnet"),
        ("--tools", "Read"),
        ("--allowedTools", "Read"),
        ("--disallowedTools", "mcp__*"),
        ("--permission-mode", "dontAsk"),
    ):
        assert args[args.index(pair[0]) + 1] == pair[1]
    assert "--strict-mcp-config" in args and "--no-session-persistence" in args
    assert seen["files"] == ["frame.png"]  # a new folder with only the image
    assert "frame.png" in seen["stdin"] and prompt.build_prompt(request()) in seen["stdin"]
    assert seen["api_key"] is False  # the subscription, not the key
    assert not Path(seen["cwd"]).exists()  # the folder is removed
    assert result.source_version == "claude-sonnet-5-5" and len(result.items) == 4
    ClaudeCliLabeller(executable=tool.command, keep_api_key=True).label(request())
    assert tool.seen()["api_key"] is True


def test_claude_cli_errors(tool: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    labeller = ClaudeCliLabeller(executable=tool.command)
    tool.answer({"type": "result", "subtype": "error", "is_error": True, "result": "Not logged in"})
    with pytest.raises(LabellerError, match="Not logged in"):
        labeller.label(request())
    tool.answer("Error: something")
    with pytest.raises(LabellerError, match="exit code"):
        labeller.label(request())
    tool.answer({"type": "result", "is_error": False, "result": "no labels, sorry"})
    with pytest.raises(LabellerError, match="not usable"):
        labeller.label(request())
    tool.answer({"type": "result", "is_error": False, "result": json.dumps(ANSWER)})
    assert labeller.label(request()).source_version == "sonnet"  # no modelUsage
    monkeypatch.setenv("FAKE_TOOL_SLEEP", "5")
    with pytest.raises(LabellerError, match="no answer in 0.5 s"):
        ClaudeCliLabeller(executable=tool.command, timeout_s=0.5).label(request())


def test_a_missing_tool_is_told(monkeypatch: pytest.MonkeyPatch) -> None:
    import flopshot.vlm._process as process

    monkeypatch.setattr(process.shutil, "which", lambda name: None)
    with pytest.raises(LabellerUnavailable, match="'claude' is not on the PATH"):
        ClaudeCliLabeller().label(request())
    with pytest.raises(LabellerUnavailable, match="'gemini' is not on the PATH"):
        GeminiCliLabeller().label(request())


def test_a_windows_batch_file_gets_no_schema_argument(monkeypatch: pytest.MonkeyPatch) -> None:
    import flopshot.vlm._process as process

    monkeypatch.setattr(process.os, "name", "nt")
    labeller = ClaudeCliLabeller()
    assert "--json-schema" not in labeller.arguments([r"C:\npm\claude.cmd"])
    assert "--json-schema" in labeller.arguments([r"C:\bin\claude.exe"])


def test_gemini_cli_runs_the_tool_in_plan_mode(tool: Any) -> None:
    tool.answer(
        "Loaded cached credentials.\n"
        + json.dumps(
            {
                "response": "```json\n" + json.dumps(ANSWER) + "\n```",
                "stats": {"models": {"gemini-3.8-flash-001": {"tokens": {"total": 9}}}},
            }
        )
    )
    labeller = GeminiCliLabeller(model="gemini-3.8-flash", executable=tool.command)
    result = labeller.label(request(image=b"\xff\xd8\xff\xe0jpeg"))
    seen = tool.seen()
    args = seen["args"]
    assert args[0] == "-p" and args[1].startswith("@frame.jpg ")
    assert args[args.index("--output-format") + 1] == "json"
    assert args[args.index("--approval-mode") + 1] == "plan"
    assert args[args.index("-m") + 1] == "gemini-3.8-flash"
    assert seen["files"] == ["frame.jpg"] and seen["stdin"] == prompt.build_prompt(request())
    assert result.source_version == "gemini-3.8-flash-001" and len(result.items) == 4


def test_gemini_cli_errors(tool: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    labeller = GeminiCliLabeller(executable=tool.command)
    tool.answer({"error": {"type": "auth", "message": "Please log in", "code": 41}})
    monkeypatch.setenv("FAKE_TOOL_EXIT", "1")
    with pytest.raises(LabellerError, match="Please log in"):
        labeller.label(request())
    monkeypatch.setenv("FAKE_TOOL_EXIT", "0")
    tool.answer("")
    with pytest.raises(LabellerError, match="no output"):
        labeller.label(request())
    tool.answer({"response": json.dumps(ANSWER), "stats": {}})
    assert labeller.label(request()).source_version == labeller.model


# ----- factory --------------------------------------------------------------------------------


def test_the_factory_is_off_by_default_and_makes_each_backend(tool: Any) -> None:
    with pytest.raises(LabellerUnavailable, match="off"):
        factory.make_labeller(factory.VlmSettings())
    assert factory.backend_names() == ("claude_api", "gemini_api", "claude_cli", "gemini_cli")
    fake = FakeAnthropic(json.dumps(ANSWER))
    made = factory.make_labeller({"enabled": True, "backend": "claude_api"}, client=fake)
    assert isinstance(made, ClaudeApiLabeller) and made.model == "claude-sonnet-5-5"
    made = factory.make_labeller(
        {"enabled": True, "backend": "gemini_cli", "model": "gemini-x", "timeout_s": 9},
        executable=tool.command,
    )
    assert isinstance(made, GeminiCliLabeller) and (made.model, made.timeout_s) == ("gemini-x", 9.0)
    assert factory.default_model("claude_cli") == "sonnet"
    assert factory.default_model("gemini_api") == "gemini-3.8-flash"
    with pytest.raises(LabellerUnavailable, match="unknown VLM backend"):
        factory.make_labeller({"enabled": True, "backend": "other"})
    with pytest.raises(ValueError, match="must not contain a key"):
        factory.make_labeller({"enabled": True, "api_key": SECRET})


def test_a_removed_backend_module_is_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "flopshot.vlm.gemini_cli", None)
    with pytest.raises(LabellerUnavailable, match="not available"):
        factory.make_labeller({"enabled": True, "backend": "gemini_cli"})
    backends = dict(factory.BACKENDS)
    del backends["gemini_api"]
    monkeypatch.setattr(factory, "BACKENDS", backends)
    with pytest.raises(LabellerUnavailable, match="unknown"):
        factory.make_labeller({"enabled": True, "backend": "gemini_api"})


@pytest.mark.parametrize("model", ["sonnet&calc", "-x", "a b", "x" * 101, "m\n"])
def test_a_bad_model_name_is_refused(model: str) -> None:
    """Fix of finding 6: the model name goes to a command line."""
    with pytest.raises(ValueError, match="bad VLM model name"):
        factory.make_labeller({"enabled": True, "backend": "claude_cli", "model": model})


@pytest.mark.parametrize("model", ["claude-sonnet-4-5", "gemini-2.5-pro", "org/model:v1@2"])
def test_a_good_model_name_is_accepted(model: str) -> None:
    assert factory.check_model_name(model) == model
    made = factory.make_labeller({"enabled": True, "backend": "gemini_cli", "model": model})
    assert made.model == model


def test_each_cli_tool_does_not_get_the_api_keys_of_the_other_services(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fix of finding 8."""
    for name in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.setenv(name, SECRET)
    monkeypatch.setenv("FLOPSHOT_OTHER", "kept")
    env = ClaudeCliLabeller().environment()
    assert not {"ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"} & set(env)
    assert env["FLOPSHOT_OTHER"] == "kept"
    env = ClaudeCliLabeller(keep_api_key=True).environment()
    assert env["ANTHROPIC_API_KEY"] == SECRET
    assert not {"GEMINI_API_KEY", "GOOGLE_API_KEY"} & set(env)
    env = GeminiCliLabeller().environment()
    assert "ANTHROPIC_API_KEY" not in env
    assert env["GEMINI_API_KEY"] == env["GOOGLE_API_KEY"] == SECRET
