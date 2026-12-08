"""Bad (but parseable) shot and dump lines never lose a record (review m3-core: fuzz note;
based on the reviewer script core-verify/mine/fuzz_shot.py)."""

from __future__ import annotations

import copy
import json
import logging
import random
from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig

from flopshot.core import assembly as assembly_mod
from flopshot.core import commands as cmd
from flopshot.core import dumping as dumping_mod
from flopshot.link.protocol import dumps_record, parse_line
from flopshot.storage.model import MissedRecord, ShotRecord

CAM = 31e-6
JUNK: list[Any] = [None, -1, 0, 1, 70000, 3, 1.5, "x", [], [1], {}, True, [None], ["a"]]
JUNK += [[[1]], {"a": 1}, -(2**31), 2**40, float("1e300")]


def shots(rig: Rig) -> list[ShotRecord]:
    return [r for r in rig.writer.records if isinstance(r, ShotRecord)]


def mutate(rnd: random.Random, obj: Any, depth: int = 0) -> bool:
    if isinstance(obj, dict) and obj:
        k = rnd.choice(list(obj))
        if k == "t" or (k == "id" and depth == 0):
            return False
        nested = isinstance(obj[k], dict | list) and obj[k] and rnd.random() < 0.6
        if nested and mutate(rnd, obj[k], depth + 1):
            return True
        if rnd.random() < 0.2:
            del obj[k]
        else:
            obj[k] = copy.deepcopy(rnd.choice(JUNK))
        return True
    if isinstance(obj, list) and obj:
        i = rnd.randrange(len(obj))
        nested = isinstance(obj[i], dict | list) and obj[i] and rnd.random() < 0.6
        if nested and mutate(rnd, obj[i], depth + 1):
            return True
        act = rnd.random()
        if act < 0.2:
            del obj[i]
        elif act < 0.3:
            obj.append(copy.deepcopy(rnd.choice(JUNK)))
        else:
            obj[i] = copy.deepcopy(rnd.choice(JUNK))
        return True
    return False


def test_bad_shot_lines_always_give_a_written_record(tmp_path: Path) -> None:
    logging.disable(logging.CRITICAL)
    try:
        rnd = random.Random(1)
        lost: list[str] = []
        for n in range(150):
            rig = Rig(tmp_path / str(n))
            rig.ready()
            recs = [copy.deepcopy(dict(parse_line(ln).raw)) for ln in rig.lines(1, 5.0)]
            which = rnd.choice(
                [i for i, r in enumerate(recs) if r.get("t") != "radar" or rnd.random() < 0.08]
            )
            for _ in range(rnd.choice([1, 1, 2, 3])):
                mutate(rnd, recs[which])
            try:
                lines = [dumps_record(r) for r in recs]
            except Exception:
                continue
            rig.frame("a", 5.0 + CAM + 0.03)
            rig.frame("b", 5.0 + CAM + 0.03)
            rig.feed(lines, at_s=5.2)
            for t in (5.3, 6.0, 8.3, 8.4, 11.5, 12.0):
                rig.at(t)
            written = [r for r in rig.writer.flush() if r.kind == "shot"]
            if not shots(rig) or not written or not written[0].ok:
                lost.append(json.dumps(recs[which])[:200])
        assert lost == []
    finally:
        logging.disable(logging.NOTSET)


def test_det_chunks_2_power_40_gives_a_record(tmp_path: Path) -> None:
    """The fuzz case of the review: MemoryError in the build; the shot was lost."""
    rig = Rig(tmp_path)
    rig.ready()
    recs = [dict(parse_line(ln).raw) for ln in rig.lines(1, 5.0)]
    recs[-1]["det_chunks"] = 2**40
    rig.feed([dumps_record(r) for r in recs], at_s=5.2)
    rig.at(8.0)
    assert len(shots(rig)) == 1


def test_build_failure_gives_a_record_without_the_radar_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = assembly_mod.build_shot_record
    calls: list[int] = []

    def failing_once(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise MemoryError("bad numbers")
        return real(*args, **kwargs)

    monkeypatch.setattr(assembly_mod, "build_shot_record", failing_once)
    rig = Rig(tmp_path)
    rig.ready()
    rig.frame("a", 5.0 + CAM + 0.03)
    rig.frame("b", 5.0 + CAM + 0.03)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    (rec,) = shots(rig)
    assert rec.controller_record is None and rec.cameras["a"].status == "ok"
    assert len(rec.link_lines) == 19  # all lines are kept
    assert any("could not be built (MemoryError" in m for m in rig.messages("error"))
    (result,) = [r for r in rig.writer.flush() if r.kind == "shot"]
    assert result.ok


def test_missed_build_failure_gives_a_failed_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = dumping_mod.build_missed_record
    calls: list[int] = []

    def failing_once(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise MemoryError("bad numbers")
        return real(*args, **kwargs)

    monkeypatch.setattr(dumping_mod, "build_missed_record", failing_once)
    rig = Rig(tmp_path)
    rig.ready()
    rig.core.handle(cmd.MissedShot())
    rig.at(40.0)  # no dump data: the time limit
    (rec,) = [r for r in rig.writer.records if isinstance(r, MissedRecord)]
    assert rec.status == "failed"
    assert any("could not be built (MemoryError" in m for m in rig.messages("error"))
