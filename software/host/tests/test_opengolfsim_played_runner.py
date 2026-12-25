"""``flopshot-record --play`` with the OpenGolfSim output (issue #425, part 5): the option
``--opengolfsim-send-played``, the configuration and the warning at the start.

``CaptureApp`` is replaced: no output starts and no socket opens to OpenGolfSim.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from flopshot.core import app as core_app
from flopshot.runner import cli, play, simulate


def _config(*args: str) -> Any:
    return cli.opengolfsim_config(cli.build_parser().parse_args(["--sim", *args]))


def test_the_option_needs_the_output(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["--sim", "--play", "x", "--opengolfsim-send-played"])
    assert exc.value.code == 2
    assert cli.SEND_PLAYED_ALONE_TEXT in capsys.readouterr().err


def test_only_the_option_gives_the_permission() -> None:
    assert _config() is None
    off = _config("--play", "x", "--opengolfsim", "--opengolfsim-port", "4000")
    assert off.enabled and (off.host, off.port) == ("127.0.0.1", 4000)
    assert off.send_played is False
    on = _config("--play", "x", "--opengolfsim", "--opengolfsim-send-played")
    assert on.enabled and on.send_played is True


class StopHere(Exception):
    """The fake ``CaptureApp`` ends the test before a session starts."""


@pytest.mark.parametrize(
    ("options", "send_played", "words"),
    [
        (["--opengolfsim"], False, ("WARNING", "NOT SENT", "--opengolfsim-send-played")),
        (
            ["--opengolfsim", "--opengolfsim-send-played", "--opengolfsim-port", "4000"],
            True,
            ("WARNING", "goes to 127.0.0.1:4000 as a real shot"),
        ),
        ([], None, ()),
    ],
)
def test_the_start_of_a_played_session_tells_if_the_shots_are_sent(
    options: list[str],
    send_played: bool | None,
    words: tuple[str, ...],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    from types import SimpleNamespace

    player = SimpleNamespace(count=2, source=SimpleNamespace(name="synthetic"))
    sim = SimpleNamespace(server=SimpleNamespace(port=1), cameras={})
    configs: list[Any] = []

    def fake_app(*_args: Any, **kwargs: Any) -> Any:
        configs.append(kwargs["opengolfsim"])
        raise StopHere

    monkeypatch.setattr(play, "load_player", lambda *_a, **_k: player)
    monkeypatch.setattr(play, "TruthWriter", lambda _player: object())
    monkeypatch.setattr(play, "played_params", lambda params, _player: params)
    monkeypatch.setattr(simulate, "make_sim_setup", lambda **_k: sim)
    monkeypatch.setattr(core_app, "CaptureApp", fake_app)
    with pytest.raises(StopHere):
        cli.main(["--sim", "--play", "x", "--data-root", str(tmp_path), *options])
    lines = [ln for ln in capsys.readouterr().out.splitlines() if "OpenGolfSim" in ln]
    assert len(lines) == (1 if words else 0)
    assert all(word in lines[0] for word in words)
    (config,) = configs
    assert (config.send_played if config is not None else None) is send_played
