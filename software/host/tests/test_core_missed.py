"""The missed-shot key in the core (design 8.1, 7.2; format section 8), no threads."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pytest
from core_rig import BOOT, Rig, make_hello, reply

from flopshot.analysis.calibration import MovementStatus
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.config import CoreConfig
from flopshot.core.dumping import WAIT_TEXT
from flopshot.link.client import (
    ControllerRestart,
    LinkDisconnected,
    LinkNotConnected,
    RequestTimeout,
)
from flopshot.link.protocol import dumps_record
from flopshot.sim.radar import SyntheticRadar, sample_us
from flopshot.sim.records import det_record, radar_record
from flopshot.storage.model import MissedRecord, ShotRecord
from flopshot.storage.reader import read_missed
from flopshot.synth.arrangement import Arrangement, place
from flopshot.synth.calibration import synthetic_session_calibration

FIRST = 48_000  # radar sample index of the first row of the dump (a multiple of 240)
N = 1000  # rows: 3 chunks (450, 450, 100)
DET = [1.5, 2.0, 7.25, 3.0]


def dump_lines(dump_no: int = 1, *, complete: bool = True) -> list[str]:
    data = SyntheticRadar(3).samples(FIRST, N)
    head = {
        "t": "dump",
        "dump": dump_no,
        "req": 7,
        "cmd_us": sample_us(FIRST + N),
        "from_us": sample_us(FIRST),
        "to_us": sample_us(FIRST + N),
        "state": "ready",
        "radar": {"fs": 48_000, "first_us": sample_us(FIRST), "n": N, "missing": 0, "chunks": 3},
        "det": {"block_us": 5000, "first_us": sample_us(FIRST), "n": 4, "chunks": 1},
        "mic_us": [],
        "ignored": [],
        "shots": [],
        "settings": {"flash_count": 3},
    }
    lines = [dumps_record(head)]
    for k in range(3):
        a = k * 450
        lines.append(
            dumps_record(
                radar_record("dump_radar", "dump", dump_no, k, 3, FIRST + a, data[a : a + 450])
            )
        )
    lines.append(dumps_record(det_record("dump_det", "dump", dump_no, 0, 1, FIRST // 240, DET)))
    end = {
        "t": "dump_end",
        "dump": dump_no,
        "complete": complete,
        "reason": None if complete else "The strobe monitor found a fault.",
        "radar_chunks": 3,
        "det_chunks": 1,
        "send_ms": 12,
    }
    lines.append(dumps_record(end))
    return lines


def ack_line() -> str:
    return dumps_record({"t": "ack", "req": 7, "cmd": "dump", "ok": True, "text": "Dump 1: 10 s."})


def missed(rig: Rig) -> list[MissedRecord]:
    return [r for r in rig.writer.records if isinstance(r, MissedRecord)]


def press(rig: Rig, at_s: float = 3.0) -> None:
    rig.clock.set_ns(round(at_s * 1e9))
    rig.core.handle(cmd.MissedShot())


def test_missed_shot_ok(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    press(rig, 3.0)
    assert (rig.session.records_dir / "0001_missed.partial").is_dir()
    assert rig.of(out.DumpProgress)[0].text == "Missed shot: receiving data"
    rig.run_jobs()
    assert rig.link.commands == ["get", "stop", "dump 10"]  # stop: the session start
    lines = [ack_line(), *dump_lines()]
    rig.feed(lines, at_s=3.5)
    (rec,) = missed(rig)
    assert rec.status == "ok" and rec.number == 1
    assert rec.press_utc == rig.clock.utc_text(3_000_000_000)
    assert rec.radar.status == "ok" and rec.radar.samples.shape == (N, 2)
    assert np.array_equal(rec.radar.samples, SyntheticRadar(3).samples(FIRST, N))
    assert rec.detector.n == 4 and rec.detector.values.tolist() == DET
    assert rec.dump_record["dump"] == 1 and rec.dump_end["complete"] is True
    assert rec.link_lines == lines
    assert rec.controller.shot_id is None and rec.controller.boot_id == BOOT
    assert rec.labels.club == "7i"
    done = rig.of(out.RecordCompleted)[-1]
    assert done.kind == "missed" and done.status == "ok" and done.verdict is None
    assert not rig.messages("error")
    rig.written()
    back = read_missed(rig.session.records_dir / "0001_missed")
    assert back.status == "ok" and back.radar.samples.shape == (N, 2)


@pytest.mark.parametrize("before", ["not_run", "moved"])
def test_missed_shot_with_a_session_calibration_in_use(tmp_path: Any, before: str) -> None:
    """Issue #543: a missed record has no cameras. The movement check of the session calibration
    must accept it, and the record must get each step after that check (the event, the counts,
    the reference data) and ``movement.json`` (shot-record-format.md section 6.5)."""
    rig = Rig(tmp_path)
    rig.ready()
    p = place(Arrangement(0.25, "toed"), 0.60)
    mgr = rig.core.calibration
    sc_id = "sc-2026-12-29-1"
    mgr.session_calibration = synthetic_session_calibration(
        p.geometry, p.rig, session_calibration_id=sc_id
    )
    mgr.reference_images = {c: np.zeros((8, 16), np.uint8) for c in ("a", "b")}
    if before == "moved":  # an earlier check found a movement: the latched state
        mgr.movement_status = MovementStatus("moved", session_calibration_id=sc_id)
    press(rig, 3.0)
    rig.run_jobs()
    rig.feed([ack_line(), *dump_lines()], at_s=3.5)
    assert not rig.messages("error")
    done = rig.of(out.RecordCompleted)[-1]
    assert (done.number, done.kind, done.status) == (1, "missed", "ok")
    assert rig.of(out.SessionCountsEvent)[-1].missed == 1
    rig.written()  # the record
    rig.run_jobs()  # the movement check
    rig.written()  # movement.json
    movement = json.loads((rig.session.records_dir / "0001_missed" / "movement.json").read_text())
    # No picture of the record can show a movement: only an earlier check gives "moved".
    assert movement["movement"] == ("moved" if before == "moved" else "not_known")
    assert movement["session_calibration_id"] == sc_id
    assert not mgr.movement_pending(1)
    assert mgr.movement_status.movement == before
    assert not rig.messages("error")


def test_second_press_during_a_dump_gives_wait(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    press(rig)
    press(rig, 3.1)
    assert WAIT_TEXT in rig.messages("info")
    assert rig.session.last_record_number == 1
    rig.run_jobs()
    assert rig.link.commands.count("dump 10") == 1


def test_refused_dump_gives_a_failed_record(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.link.replies["dump"] = reply("dump", ok=False, text="Refused: a dump is in progress.")
    press(rig)
    rig.run_jobs()
    (rec,) = missed(rig)
    assert rec.status == "failed" and rec.radar.status == "none" and rec.radar.samples is None
    assert any("refused" in m for m in rig.messages("error"))
    rig.written()  # never only an empty .partial folder
    assert (rig.session.records_dir / "0001_missed" / "missed.json").is_file()
    assert not (rig.session.records_dir / "0001_missed.partial").exists()
    assert not rig.core.dumps.active


def test_link_not_connected_gives_a_failed_record(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.link.replies["dump"] = LinkNotConnected("the link is not connected")
    press(rig)
    rig.run_jobs()
    assert missed(rig)[0].status == "failed"


def test_link_lost_during_the_dump_gives_an_incomplete_record(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    press(rig)
    rig.run_jobs()
    rig.feed(dump_lines()[:3], at_s=3.3)
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "tcp", "connection reset"))
    (rec,) = missed(rig)
    assert rec.status == "incomplete" and rec.radar.status == "incomplete"
    assert rec.radar.chunks_received == 2 and rec.radar.samples.shape == (N, 2)
    assert not rec.radar.samples[900:].any()
    assert any("link was lost" in e["text"] for e in rig.jsonl() if e["type"] == "error")


def test_no_dump_end_in_30_s(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    press(rig, 3.0)
    rig.run_jobs()
    rig.feed(dump_lines()[:-1], at_s=4.0)  # dump_end is lost
    rig.at(32.99)
    assert not missed(rig)
    rig.at(33.0)
    (rec,) = missed(rig)
    assert rec.status == "incomplete" and rec.dump_end is None
    assert rec.radar.status == "ok"
    assert any(
        "no dump_end record in 30 s" in e["text"] for e in rig.jsonl() if e["type"] == "error"
    )


def test_ack_time_out_waits_for_the_dump(tmp_path: Any) -> None:
    rig = Rig(tmp_path, CoreConfig(dump_timeout_s=5.0))
    rig.ready()
    rig.link.replies["dump"] = RequestTimeout("no ack")
    press(rig, 3.0)
    rig.run_jobs()
    assert rig.core.dumps.active
    rig.feed(dump_lines(), at_s=3.5)
    (rec,) = missed(rig)
    assert rec.status == "ok"
    press(rig, 10.0)
    rig.run_jobs()
    rig.at(15.0)
    assert missed(rig)[1].status == "failed"


def test_dump_stopped_by_the_controller(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    press(rig)
    rig.run_jobs()
    rig.feed(dump_lines(complete=False), at_s=3.5)
    rec = missed(rig)[0]
    assert rec.status == "incomplete" and rec.dump_end["complete"] is False


def test_restart_during_the_dump(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    press(rig)
    rig.run_jobs()
    rig.feed(dump_lines()[:2], at_s=3.3)
    rig.core.handle(ControllerRestart(rig.clock.now_ns(), BOOT, 77, make_hello(77), 1))
    assert missed(rig)[0].status == "incomplete"
    rig.feed(dump_lines()[2:], at_s=3.4)  # lines of the old dump number after the restart
    assert len(missed(rig)) == 1


def test_a_shot_during_the_dump_is_a_normal_shot(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    press(rig, 4.9)
    rig.run_jobs()
    dump = dump_lines()
    shot = rig.lines(1, 5.0)
    rig.frame("a", 5.03)
    rig.frame("b", 5.03)
    mixed: list[str] = []
    for k in range(max(len(dump), len(shot))):  # the lines of the two come mixed
        mixed += dump[k : k + 1] + shot[k : k + 1]
    rig.feed(mixed, at_s=5.2)
    shots = [r for r in rig.writer.records if isinstance(r, ShotRecord)]
    assert len(shots) == 1 and shots[0].number == 2 and shots[0].checks["verdict"] == "pass"
    assert missed(rig)[0].status == "ok" and missed(rig)[0].number == 1
    assert all(line in dump for line in missed(rig)[0].link_lines)


def test_session_end_during_a_dump(tmp_path: Any) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    press(rig)
    rig.run_jobs()
    rig.core.handle(cmd.EndSession())
    assert missed(rig)[0].status == "failed"
