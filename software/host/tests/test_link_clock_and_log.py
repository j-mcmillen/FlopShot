"""App clock, clock relation, and the link.log writer and reader."""

from __future__ import annotations

from pathlib import Path

import pytest
from helpers import EXAMPLE

from flopshot.link.clock import (
    AppClock,
    ClockRelation,
    ClockSample,
    format_utc_us,
    parse_utc,
)
from flopshot.link.linklog import LinkLog, read_link_log

# 2026-12-20T19:30:05.123456Z in us since 1970
T0_US = 1_797_795_005_123_456


def test_utc_text_round_trip() -> None:
    assert format_utc_us(T0_US) == "2026-12-20T19:30:05.123456Z"
    assert parse_utc("2026-12-20T19:30:05.123456Z") == T0_US
    assert format_utc_us(0) == "1970-01-01T00:00:00.000000Z"


def test_app_clock_anchor() -> None:
    clock = AppClock(perf_ns=5_000_000_000, utc_ns=T0_US * 1000)
    assert clock.utc_us(5_000_000_000) == T0_US
    assert clock.utc_text(5_000_000_000 + 1_500_000) == "2026-12-20T19:30:05.124956Z"
    real = AppClock()
    assert real.now_ns() >= real.anchor_perf_ns


def test_clock_relation_keeps_the_shortest_round_trip() -> None:
    samples = [
        ClockSample(t1_ns=1_000_000, t2_ns=3_000_000, now_us=900),  # rtt 2 ms
        ClockSample(t1_ns=10_000_000, t2_ns=10_400_000, now_us=9_150),  # rtt 0.4 ms: best
        ClockSample(t1_ns=20_000_000, t2_ns=21_000_000, now_us=19_000),
    ]
    rel = ClockRelation.from_samples(samples, tries=8, boot=7, generation=0)
    assert rel.rtt_ns == 400_000 and rel.good == 3 and rel.tries == 8
    assert rel.offset_ns == 10_200_000 - 9_150_000
    assert rel.to_app_ns(9_150) == 10_200_000
    clock = AppClock(perf_ns=0, utc_ns=T0_US * 1000)
    assert rel.to_utc_us(9_150, clock) == T0_US + 10_200
    record = rel.to_record(clock)
    # shot record format 5.3: computer UTC (us) = controller time + offset_us
    assert 9_150 + record["offset_us"] == T0_US + 10_200
    assert record["rtt_us"] == 400
    assert record["measured_utc"] == format_utc_us(T0_US + 10_200)
    assert rel.age_s(10_200_000 + 2_000_000_000) == pytest.approx(2.0)
    with pytest.raises(ValueError):
        ClockRelation.from_samples([], 8, None, 0)


def test_link_log_format_and_flush(tmp_path: Path) -> None:
    clock = AppClock(perf_ns=0, utc_ns=T0_US * 1000)
    path = tmp_path / "link.log"
    log = LinkLog(path, clock)
    log.write(0, "<", '@{"t":"hello"}')
    log.write(1_000, ">", "@1 clock")
    log.write(2_000, "<", "console\ttext with a tab")
    with pytest.raises(ValueError):
        log.write(0, "?", "x")
    log.close()
    log.write(3_000, "<", "after the close: ignored")
    text = path.read_text(encoding="utf-8")
    assert text == (
        '2026-12-20T19:30:05.123456Z\t<\t@{"t":"hello"}\n'
        "2026-12-20T19:30:05.123457Z\t>\t@1 clock\n"
        "2026-12-20T19:30:05.123458Z\t<\tconsole\ttext with a tab\n"
    )
    rows = list(read_link_log(path))
    assert [(r.direction, r.line) for r in rows][2] == ("<", "console\ttext with a tab")
    assert rows[1].utc_us == T0_US + 1


def test_link_log_flushes_each_line(tmp_path: Path) -> None:
    path = tmp_path / "link.log"
    with LinkLog(path, AppClock()) as log:
        log.write(log._clock.now_ns(), "<", "one")
        deadline = log._clock.now_ns() + 2_000_000_000
        while path.stat().st_size == 0 and log._clock.now_ns() < deadline:
            pass  # the writer thread flushes without a close
        assert path.read_text(encoding="utf-8").endswith("\t<\tone\n")


def test_link_log_after_a_line_that_was_cut(tmp_path: Path) -> None:
    """A continued session appends to the file: the cut line stays a line of its own."""
    path = tmp_path / "link.log"
    good = "2026-12-20T19:30:05.123456Z\t<\t"
    path.write_text(f"{good}one\n{good}cut li", encoding="utf-8", newline="\n")
    for line in ("two", "three"):
        with LinkLog(path, AppClock()) as log:
            log.write(log._clock.now_ns(), ">", line)
    assert [r.line for r in read_link_log(path)] == ["one", "cut li", "two", "three"]
    assert path.read_text(encoding="utf-8").count("\n") == 4  # no empty line


def test_read_example_link_log_and_skip_bad_lines(tmp_path: Path) -> None:
    rows = list(read_link_log(EXAMPLE / "link.log"))
    assert len(rows) == 25 and rows[0].direction == "<"
    bad = tmp_path / "bad.log"
    bad.write_text("no tabs\nx\t<\tline\n2026-12-20T19:30:05.123456Z\t<\tok\n", encoding="utf-8")
    assert [r.line for r in read_link_log(bad)] == ["ok"]
