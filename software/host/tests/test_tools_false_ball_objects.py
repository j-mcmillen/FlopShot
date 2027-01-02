"""Tests of tools/false_ball_objects.py (issue #694), with a small number of objects."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest

from flopshot.analysis.detect import dimball

HOST = Path(__file__).resolve().parents[1]


def _load() -> ModuleType:
    path = HOST / "tools" / "false_ball_objects.py"
    spec = importlib.util.spec_from_file_location("false_ball_objects", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["false_ball_objects"] = module
    spec.loader.exec_module(module)
    return module


tool = _load()


@pytest.mark.parametrize("kind", tool.KINDS)
def test_the_pictures_of_a_seed_are_the_same(kind: str) -> None:
    one, two = (tool.picture(kind, np.random.default_rng(7)) for _ in range(2))
    assert np.array_equal(one, two)
    assert one.shape == tool.SHAPE and one.dtype == np.uint8
    assert np.count_nonzero(one > 8) > 1000 and one[:20, :20].max() < 5
    assert not np.array_equal(one, tool.picture(kind, np.random.default_rng(8)))


def test_an_unknown_object() -> None:
    with pytest.raises(ValueError, match="unknown object"):
        tool.picture("hat", np.random.default_rng(1))


def test_the_command(capsys: pytest.CaptureFixture[str]) -> None:
    second = dimball.find_hidden
    assert tool.main(["--count", "2", "--jobs", "1"]) == 0
    assert dimball.find_hidden is second
    head, _, *lines = capsys.readouterr().out.splitlines()
    assert "2 objects of each type, seed 99, 2 flashes" in head
    assert [line[:24].strip() for line in lines] == list(tool.KINDS)
    for line in lines:
        without, with_it, new = map(int, line[24:].split())
        assert 0 <= new <= with_it <= 2 and without <= with_it
