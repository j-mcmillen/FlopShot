"""The core and the health of the controller (issue #429, protocol 7): the messages for a start
failure and for a bad reset reason, one time for each start-up."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from core_rig import BOOT, Rig, relation

from flopshot.core import health
from flopshot.core import outputs as out
from flopshot.link.client import ControllerRestart, LinkDisconnected, LinkReady
from flopshot.link.protocol import CONTROLLER_PARTS, RESET_REASONS, Hello, dumps_record, parse_line


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


def hello(boot: int = BOOT, proto: int = 7, **health_fields: Any) -> Hello:
    raw = {"t": "hello", "fw": "0.9.0", "proto": proto, "now_us": 1000, "boot": boot, "ring_s": 16}
    item = parse_line(dumps_record(raw | health_fields))
    assert isinstance(item, Hello)
    return item


def ready(rig: Rig, record: Hello) -> None:
    now = rig.clock.now_ns()
    assert record.boot is not None
    rig.core.handle(LinkReady(now, record, relation(record.boot, 0, now)))
    rig.run_jobs()


def restart(rig: Rig, old: int, record: Hello) -> None:
    assert record.boot is not None
    rig.core.handle(ControllerRestart(rig.clock.now_ns(), old, record.boot, record, 1))
    rig.run_jobs()


def health_messages(rig: Rig) -> list[tuple[str, str]]:
    return [
        (m.level, m.text)
        for m in rig.of(out.Message)
        if "start failure" in m.text or "last restart" in m.text
    ]


def error_lines(rig: Rig) -> list[str]:
    return [x["text"] for x in rig.jsonl() if x["type"] == "error"]


def test_a_start_failure_gives_one_error_and_a_line_in_events_jsonl(rig: Rig) -> None:
    ready(rig, hello(reset="power_on", failed=["mic", "radar"]))
    [(level, text)] = health_messages(rig)
    assert level == "error"
    assert text.startswith("The controller reports a start failure: mic, radar. ")
    assert "Shots have no radar data" in text and "microphone does not start a shot" in text
    assert "connect it again" in text  # what to do
    assert error_lines(rig) == [text]


@pytest.mark.parametrize("reset", ["brownout", "panic", "int_wdt", "task_wdt", "wdt"])
def test_a_bad_reset_reason_gives_one_warning(rig: Rig, reset: str) -> None:
    ready(rig, hello(reset=reset, failed=[]))
    [(level, text)] = health_messages(rig)
    assert level == "warning" and text == health.reset_text(reset)
    assert error_lines(rig) == []


@pytest.mark.parametrize("reset", sorted(set(RESET_REASONS) - set(health.RESET_TEXTS)))
def test_a_usual_reset_reason_gives_no_message(rig: Rig, reset: str) -> None:
    ready(rig, hello(reset=reset, failed=[]))
    assert health_messages(rig) == []


def test_one_time_for_each_start_up(rig: Rig) -> None:
    bad = {"reset": "brownout", "failed": ["radar"]}
    ready(rig, hello(BOOT, **bad))
    # The error is the newer one: the large message line shows the newest message.
    assert [level for level, _ in health_messages(rig)] == ["warning", "error"]
    # A new connection to the same start-up: no new message.
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "tcp:test", "the port closed"))
    ready(rig, hello(BOOT, **bad))
    assert len(health_messages(rig)) == 2
    # A restart: the health of the new start-up, also when it did not change.
    restart(rig, BOOT, hello(BOOT + 1, **bad))
    assert len(health_messages(rig)) == 4
    # The LinkReady after the restart does not tell it again.
    ready(rig, hello(BOOT + 1, **bad))
    assert len(health_messages(rig)) == 4
    # A new start-up that the app finds only at the new connection.
    ready(rig, hello(BOOT + 2, **bad))
    assert len(health_messages(rig)) == 6
    assert len(error_lines(rig)) == 3


def test_a_restart_gives_the_status_of_the_new_start_up(rig: Rig) -> None:
    ready(rig, hello(reset="power_on", failed=[]))
    restart(rig, BOOT, hello(BOOT + 1, reset="panic", failed=[]))
    last = rig.of(out.LinkStatus)[-1]
    assert last.ready and last.hello["reset"] == "panic" and last.hello["boot"] == BOOT + 1


def test_the_status_has_the_failed_parts_until_a_good_start_up(rig: Rig) -> None:
    """The status row of the window shows ``LinkStatus.failed`` (finding 1 of the review)."""

    def failed() -> tuple[str, ...]:
        return rig.of(out.LinkStatus)[-1].failed

    ready(rig, hello(reset="power_on", failed=["mic", "radar"]))
    assert failed() == ("mic", "radar")
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "tcp:test", "the port closed"))
    assert failed() == ()  # the link is lost
    ready(rig, hello(reset="power_on", failed=["mic", "radar"]))
    assert failed() == ("mic", "radar")  # the same start-up: no new message, but the status
    assert len(health_messages(rig)) == 1
    restart(rig, BOOT, hello(BOOT + 1, reset="power_on", failed=["radar"]))
    assert failed() == ("radar",)
    restart(rig, BOOT + 1, hello(BOOT + 2, reset="power_on", failed=[]))
    assert rig.of(out.LinkStatus)[-1].ready and failed() == ()
    ready(rig, hello(BOOT + 3, proto=6))  # not known
    assert failed() == ()


def test_a_restart_without_a_ready_link_gives_no_ready_status(rig: Rig) -> None:
    ready(rig, hello(reset="power_on", failed=[]))
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "tcp:test", "the port closed"))
    count = len(rig.of(out.LinkStatus))
    restart(rig, BOOT, hello(BOOT + 1, reset="power_on", failed=["radar"]))
    assert len(rig.of(out.LinkStatus)) == count
    assert not rig.of(out.LinkStatus)[-1].ready
    assert len(health_messages(rig)) == 1  # the message comes also then


def test_protocol_6_gives_no_message(rig: Rig) -> None:
    ready(rig, hello(proto=6))
    restart(rig, BOOT, hello(BOOT + 1, proto=6))
    assert health_messages(rig) == [] and error_lines(rig) == []


def test_a_start_failure_does_not_refuse_the_arm(rig: Rig) -> None:
    """The arm rules do not change: the arm state is the same with and without a failure."""
    ready(rig, hello(reset="brownout", failed=list(CONTROLLER_PARTS)))
    bad = rig.of(out.ArmState)[-1]
    ready(rig, hello(BOOT + 1, reset="power_on", failed=[]))
    good = rig.of(out.ArmState)[-1]
    assert bad.can_arm and good.can_arm and bad.reason == good.reason


def test_the_texts() -> None:
    assert set(health.PART_TEXTS) == set(CONTROLLER_PARTS)
    assert set(health.RESET_TEXTS) <= set(RESET_REASONS)
    # Without the ring buffer of the radar the controller refuses ``dump`` (finding 5).
    assert "missed shot" in health.PART_TEXTS["radar"]
    # The firmware cannot send ``link``: no text about records that get lost (finding 3).
    assert "lost" not in health.PART_TEXTS["link"]
    text = health.failed_text(["new_part"])  # a later firmware
    assert text is not None and "start failure: new_part." in text
    assert health.failed_text(()) is None and health.failed_text(None) is None
    assert health.reset_text(None) is None and health.reset_text("new_word") is None
    assert health.summary(hello(proto=6).raw) == ""
