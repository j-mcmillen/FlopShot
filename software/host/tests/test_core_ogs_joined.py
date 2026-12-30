"""The OpenGolfSim output in the core, all parts together (issue #425,
docs/opengolfsim-output.md, sections 10, 12 and 13): the device status, the event of each send,
"send the last shot again" and the hold of a played session.

The tests use the real bridge, the real storage writer and a simulated OpenGolfSim
(``ogs_server``) on a free port. The live analysis gives an example result. The test thread is
the core thread: ``Joined.pump`` handles the inbox until a condition is true. The controller is
a fake: no serial port.
"""

from __future__ import annotations

import dataclasses
import queue
import time
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import core_rig
import pytest
from core_rig import Rig, ball_image
from ogs_server import SILENT, Answer, SimOpenGolfSim
from test_core_arm import Controller
from test_core_ogs_session_end import _end, _rig

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.core import OGS_AGAIN_LIMIT, OGS_LOST_TEXT, OGS_OPEN_TEXT, _OgsSend, _OgsStatus
from flopshot.core.referencing import OUTPUT_OFF_TEXT
from flopshot.output import OpenGolfSimConfig, session_send
from flopshot.output.integration import OpenGolfSimBridge
from flopshot.output.opengolfsim import OpenGolfSimShot
from flopshot.output.sendlog import read_send_events, sent_records
from flopshot.output.sendstate import (
    MAX_RECORD_SENDS,
    REASON_PLAYED,
    LinkState,
    RecordSend,
    RecordSendState,
    SendAgain,
    SendEvent,
)
from flopshot.storage import labels as lab
from flopshot.storage import names
from flopshot.storage.model import Labels
from flopshot.storage.reader import read_events

WAIT_S = 20.0


def config(ogs: SimOpenGolfSim, **values: Any) -> OpenGolfSimConfig:
    return OpenGolfSimConfig(
        **{"enabled": True, "host": ogs.host, "port": ogs.port, "timeout_s": 2.0, **values}
    )


class Joined:
    """A core rig with the output, and the steps of a test."""

    def __init__(self, rig: Rig) -> None:
        self.rig = rig
        self.core = rig.core
        self.controller = Controller(rig)
        self.ended = False
        self.count = 0

    # ----- steps

    def pump(self, until: Callable[[], object], what: str) -> None:
        """The core thread: handle the inbox until the condition is true."""
        deadline = time.monotonic() + WAIT_S
        while not until():
            assert time.monotonic() < deadline, f"no {what}: {self.messages()}"
            try:
                item = self.core.inbox.get(timeout=0.02)
            except queue.Empty:
                continue
            self.core.handle(item)

    def command(self, command: Any) -> None:
        self.core.handle(command)
        self.rig.run_jobs()

    def shot(self, *, lose_radar: bool = False) -> int:
        """One shot, until its analysis ended. ``lose_radar``: the last radar record does not
        arrive. Gives the record number."""
        self.count += 1
        n, t = self.count, 4.0 + 2 * self.count
        for camera in ("a", "b"):
            self.rig.frame(camera, t + 0.035, image=ball_image())  # type: ignore[arg-type]
        lines = self.rig.lines(n, t)
        if lose_radar:
            lines.remove([x for x in lines if '"t":"radar"' in x][-1])
        self.rig.feed(lines, at_s=t + 0.2)
        self.rig.at(t + 2.0)
        self.pump(lambda: any(e.number == n for e in self.rig.of(out.AnalysisWritten)), "analysis")
        return n

    def finished(self, number: int = 1, attempt: int = 1) -> RecordSend:
        """Wait for the outcome of an attempt of a record."""

        def done() -> bool:
            send = self.send(number)
            return (
                send is not None
                and send.attempt == attempt
                and send.state is not RecordSendState.PENDING
            )

        self.pump(done, f"outcome of record {number}, attempt {attempt}")
        send = self.send(number)
        assert send is not None
        return send

    def events(self, count: int) -> list[dict[str, Any]]:
        """Wait for ``count`` send events in events.jsonl; no more than these."""
        folder = self.rig.session.folder
        self.pump(lambda: len(read_send_events(folder)) >= count, f"{count} send events")
        found = read_send_events(folder)
        assert len(found) == count
        return found

    def end(self) -> None:
        if not self.ended:
            self.ended = True
            _end(self.rig)

    # ----- what came

    @property
    def status(self) -> out.OpenGolfSimStatus:
        return self.rig.of(out.OpenGolfSimStatus)[-1]

    def send(self, number: int) -> RecordSend | None:
        return next((s for s in self.status.sends if s.record == number), None)

    def messages(self, level: str | None = None) -> list[str]:
        return [
            m.text
            for m in self.rig.of(out.Message)
            if m.source == "opengolfsim" and level in (None, m.level)
        ]


@pytest.fixture
def ogs() -> Iterator[SimOpenGolfSim]:
    with SimOpenGolfSim() as server:
        yield server


Make = Callable[..., Joined]


@pytest.fixture
def make(tmp_path: Path) -> Iterator[Make]:
    made: list[Joined] = []

    def build(ogs_config: OpenGolfSimConfig) -> Joined:
        joined = Joined(_rig(tmp_path, ogs_config))
        made.append(joined)
        joined.rig.ready()
        return joined

    yield build
    for joined in made:
        joined.end()


# ---------------------------------------------------------------- the result of a shot


def test_the_result_of_a_shot_names_its_record(ogs: SimOpenGolfSim, make: Make) -> None:
    """Issue #577: the status of the core has the record only when the result proves it."""
    app = make(config(ogs))
    app.shot()
    app.finished()
    ogs.push_result(carry=100.0)  # no values of a shot
    app.pump(lambda: app.status.last_result is not None, "result")
    assert app.status.last_result_record is None and app.status.sends[0].carry_m is None
    ogs.push_result(ogs.shots[0], carry=196.0)
    app.pump(lambda: app.status.last_result_record == 1, "result of record 1")
    assert app.status.sends[0].carry_m == 196.0


# ---------------------------------------------------------------- the device status


def test_the_device_status_follows_the_arm(ogs: SimOpenGolfSim, make: Make) -> None:
    app = make(config(ogs))
    ogs.wait_device("busy")
    app.command(cmd.Ready())
    assert app.controller.armed
    ogs.wait_device("ready")
    app.pump(lambda: app.status.device_status == "ready", "status ready")
    assert app.status.device_reason == "armed"
    app.command(cmd.Stop())
    ogs.wait_device("busy")
    # Between the two: "stop not confirmed", until the controller answered.
    app.pump(lambda: app.status.device_reason == "not armed", "status not armed")
    assert app.status.device_status == "busy"
    assert ogs.device_statuses() == ["busy", "ready", "busy"]


@pytest.mark.parametrize("before", ["no bridge", "output off", "per-shot"])
def test_a_new_output_starts_with_the_device_status_of_now(
    ogs: SimOpenGolfSim, make: Make, before: str
) -> None:
    app = make(config(ogs, persistent=False) if before == "per-shot" else OpenGolfSimConfig())
    if before == "no bridge":
        app.core.opengolfsim = None
    app.command(cmd.Ready())
    app.command(cmd.SetOpenGolfSim(config(ogs)))
    ogs.wait_messages(1)
    app.pump(lambda: app.status.device_status == "ready", "status ready")
    app.command(cmd.Stop())
    ogs.wait_device("busy")
    assert ogs.device_statuses() == ["ready", "busy"]
    app.command(cmd.SetOpenGolfSim(OpenGolfSimConfig()))
    app.pump(lambda: app.status.device_reason == "output off", "status off")
    assert app.status.device_status is None and app.status.link is LinkState.OFF


def test_an_error_of_the_output_does_not_stop_an_event(tmp_path: Path) -> None:
    rig = Rig(tmp_path)

    class Broken:
        def set_device_status(self, _decision: Any) -> None:
            raise RuntimeError("the test")

    rig.core._ogs_device.set_output(True, True)
    rig.core.opengolfsim = Broken()  # type: ignore[assignment]
    event = out.LinkStatus(1, True, True, "ready", None, "x")
    rig.core.emit(event)
    assert rig.events[-1] is event
    rig.core.opengolfsim = None


def test_a_given_bridge_gets_the_state_of_the_core(tmp_path: Path, ogs: SimOpenGolfSim) -> None:
    rig = Rig(tmp_path)
    bridge = OpenGolfSimBridge(config(ogs))
    try:
        core = core_rig.Core(
            session=rig.session,
            clock=rig.clock,
            link=None,
            frames=rig.frames,
            writer=rig.writer,
            opengolfsim_bridge=bridge,
        )
        assert core.opengolfsim is bridge
        assert bridge.snapshot().device_status == "busy"
        assert bridge.snapshot().device_reason == "controller link not ready"
    finally:
        bridge.close()


# ---------------------------------------------------------------- the event of a send


def test_a_sent_record_gives_one_event_and_the_command_skips_it(
    ogs: SimOpenGolfSim, make: Make
) -> None:
    app = make(config(ogs))
    app.shot()
    send = app.finished()
    assert send.sent and send.again is SendAgain.CONFIRM and send.shot is not None
    (event,) = app.events(1)
    (message,) = ogs.wait_shots(1)
    assert message.data is not None
    assert (event["record"], event["outcome"], event["kind"]) == (1, "sent", "sent")
    assert (event["attempt"], event["again"], event["played"]) == (1, False, False)
    assert (event["host"], event["port"]) == ogs.address
    assert (event["file"], event["origin"]) == ("analysis.json", "live")
    assert event["notes"] == list(send.notes)
    assert event["values"] == {
        k: pytest.approx(v) for k, v in message.data["shot"].items() if k != "unit"
    }
    app.end()
    folder = app.rig.session.folder
    events, bad = read_events(folder / names.EVENTS_JSONL)
    assert not bad
    assert list(sent_records(events)) == [1]
    # The command flopshot-opengolfsim-send skips this record.
    summary = session_send.run_send(
        folder,
        host=ogs.host,
        port=ogs.port,
        gap_s=0.0,
        rules=session_send.SendRules(allow_estimated=True, missing_hla_as_zero=True),
    )
    assert [line.outcome for line in summary.lines] == [session_send.SKIPPED]
    assert len(ogs.shots) == 1


def test_the_session_end_writes_the_events_of_the_last_shots(
    ogs: SimOpenGolfSim, make: Make
) -> None:
    ogs.on_shot(SILENT)
    app = make(config(ogs, timeout_s=5.0))
    app.shot()
    app.shot()
    app.end()
    # Shot 1 waited for its answer, and shot 2 waited in the queue. The outcomes have no order.
    found = read_send_events(app.rig.session.folder)
    first, second = sorted(found, key=lambda e: e["record"])
    assert (first["record"], first["outcome"], first["answer"]) == (1, "sent", "")
    assert (second["record"], second["outcome"], second["kind"]) == (2, "not_sent", "closed")
    types = [e["type"] for e in read_events(app.rig.session.events_path)[0]]
    assert types.count("opengolfsim_send") == 2


def test_an_event_after_the_close_of_the_writer_or_of_the_core_does_nothing(
    ogs: SimOpenGolfSim, make: Make
) -> None:
    app = make(config(ogs))
    late = _OgsSend(SendEvent(1, "sent", "sent"))
    app.rig.real_writer.close(5.0)  # type: ignore[attr-defined]
    app.core._dispatch(late)  # no exception: one message of the storage
    (text,) = [m.text for m in app.rig.of(out.Message) if m.source == "storage"]
    assert text.startswith("events.jsonl opengolfsim_send: ")
    app.end()
    count = len(app.rig.events)
    app.core.put(late)
    app.core._dispatch(late)
    assert len(app.rig.events) == count
    assert read_send_events(app.rig.session.folder) == []


def test_a_failed_capture_check_gives_a_note_and_the_shot_goes(
    ogs: SimOpenGolfSim, make: Make
) -> None:
    """Issue #432: the capture checks are not a gate of the output."""
    app = make(config(ogs))
    app.shot(lose_radar=True)
    (record,) = app.rig.of(out.RecordCompleted)
    assert record.checks is not None and record.checks["verdict"] == "fail"
    send = app.finished()
    assert send.sent
    (event,) = app.events(1)
    assert event["outcome"] == "sent"
    # The synthetic radar of the rig also fails two checks that are not required.
    (note,) = [n for n in event["notes"] if n.startswith("capture check failed: ")]
    assert note.startswith("capture check failed: radar_data")


@pytest.mark.parametrize("code", [200, 400])
def test_an_answer_that_utf_8_cannot_write_gives_its_event(
    ogs: SimOpenGolfSim, make: Make, code: int
) -> None:
    ogs.on_shot(Answer(f'{{"Code":{code},"Message":"text \\ud800"}}\n'.encode()))
    app = make(config(ogs))
    app.shot()
    send = app.finished()
    (event,) = app.events(1)
    assert event["answer" if code == 200 else "reason"] == "text ?"
    assert send.sent is (code == 200)
    assert not [m for m in app.rig.of(out.Message) if m.source == "storage"]


@pytest.mark.parametrize("who", ["key", "tee watcher"])
@pytest.mark.parametrize("report", ["false_trigger", "bad_capture"])
def test_a_label_before_the_end_of_the_analysis_stops_the_automatic_send(
    ogs: SimOpenGolfSim, make: Make, who: str, report: str
) -> None:
    """The record is complete and its analysis runs (review of #452, finding 2)."""
    app = make(config(ogs))
    core = app.core
    on_analysis_written = core._on_analysis_written

    def label_first(result: Any) -> None:
        if who == "key":
            core.handle(cmd.ToggleReport(report))  # type: ignore[arg-type]
        else:

            def update(labels: Labels) -> Labels:
                return lab.set_field(labels, f"reports.{report}", True, lab.AUTO, core.utc_text())

            core.tee_label_change(1, update, "tee watcher", lambda: report == "false_trigger")
        on_analysis_written(result)

    core._on_analysis_written = label_first  # type: ignore[method-assign]
    app.shot()
    why = report.replace("_", " ")
    app.pump(lambda: app.status.last_record_refusal == why, "status of the label")
    assert app.status.last_record == 1
    assert app.send(1) is None and core.opengolfsim is not None
    core.opengolfsim.flush(2.0)
    assert ogs.shots == [] and app.messages("warning") == []
    core._on_analysis_written = on_analysis_written  # type: ignore[method-assign]
    app.shot()  # the next shot goes
    assert app.finished(2).sent and len(ogs.shots) == 1


# ---------------------------------------------------------------- the status


def test_a_status_that_comes_late_gives_the_state_of_now(ogs: SimOpenGolfSim, make: Make) -> None:
    """The core thread and the worker give their snapshots without an order."""
    app = make(config(ogs))
    app.shot()
    app.pump(lambda: app.send(1), "send state")
    assert app.core.opengolfsim is not None
    old = app.core.opengolfsim.snapshot()
    app.finished()
    stale = dataclasses.replace(old, sends=(), device_status="ready", link=LinkState.OFF)
    app.core.handle(_OgsStatus(stale))
    assert app.send(1) == app.core.opengolfsim.record_send(1)
    assert app.status.device_status == "busy" and app.status.link is LinkState.CONNECTED


@pytest.mark.parametrize("bridge", [True, False])
def test_the_status_names_the_last_shot_record_also_with_the_output_off(
    ogs: SimOpenGolfSim, make: Make, bridge: bool
) -> None:
    app = make(OpenGolfSimConfig())
    if not bridge:
        app.core.opengolfsim = None  # no SetOpenGolfSim in this session yet
    app.shot()
    app.command(cmd.SetOpenGolfSim(config(ogs)))
    app.pump(lambda: app.rig.of(out.OpenGolfSimStatus) and app.status.enabled, "status on")
    app.pump(lambda: app.status.link is LinkState.CONNECTED, "connection")
    assert (app.status.last_record, app.status.last_record_refusal) == (1, "")
    assert app.status.sends == ()
    # The next shot is the last one also before the end of its analysis, not record 1.
    count = len(app.rig.events)
    app.shot()
    app.finished(2)
    first = next(e for e in app.rig.events[count:] if isinstance(e, out.OpenGolfSimStatus))
    assert (first.last_record, first.last_record_refusal) == (2, OGS_OPEN_TEXT)
    assert first.sends == ()
    assert (app.status.last_record, app.status.last_record_refusal) == (2, "")


def test_a_record_that_was_not_written_stays_the_last_one(ogs: SimOpenGolfSim, make: Make) -> None:
    app = make(config(ogs))
    app.shot()
    app.finished()
    app.core._ogs_pending[2] = app.core._ogs_records[1][0]
    app.core._to_output(2, None)
    app.pump(lambda: app.status.last_record == 2, "status of record 2")
    assert app.status.last_record_refusal == OGS_LOST_TEXT


def test_a_label_of_the_last_record_changes_the_status(ogs: SimOpenGolfSim, make: Make) -> None:
    app = make(config(ogs))
    app.shot()
    app.finished()
    for refusal, again in (("false trigger", SendAgain.NO), ("", SendAgain.CONFIRM)):
        app.command(cmd.ToggleReport("false_trigger"))

        def told(refusal: str = refusal, again: SendAgain = again) -> bool:
            send = app.send(1)
            assert send is not None
            return app.status.last_record_refusal == refusal and send.again is again

        app.pump(told, "status of the label")


# ---------------------------------------------------------------- send again


def test_a_record_that_did_not_go_goes_again_when_the_server_is_there(make: Make) -> None:
    with SimOpenGolfSim(listen=False) as ogs:
        app = make(config(ogs))
        app.shot()
        first = app.finished()
        assert first.state is RecordSendState.NOT_SENT and first.again is SendAgain.FREE
        (event,) = app.events(1)
        assert (event["outcome"], event["attempt"], event["again"]) == ("not_sent", 1, False)
        assert event["reason"] == first.reason != ""
        ogs.start()
        app.command(cmd.SendOpenGolfSimAgain(1))
        send = app.finished(attempt=2)
        assert send.sent and len(ogs.wait_shots(1)) == 1
        _, event = app.events(2)
        assert (event["outcome"], event["attempt"], event["again"]) == ("sent", 2, True)
        assert app.send(1) == send and app.status.last_sent_record == 1


def test_a_sent_record_goes_again_only_with_a_confirmation(ogs: SimOpenGolfSim, make: Make) -> None:
    app = make(config(ogs))
    app.shot()
    app.finished()
    before = app.messages("warning")
    app.command(cmd.SendOpenGolfSimAgain())
    app.pump(lambda: len(app.messages("warning")) > len(before), "warning")
    assert "did not confirm" in app.messages("warning")[-1]
    assert len(ogs.shots) == 1
    app.command(cmd.SendOpenGolfSimAgain(confirmed=True))  # None: the last shot record
    assert app.finished(attempt=2).sent
    assert len(ogs.wait_shots(2)) == 2
    assert [e["attempt"] for e in app.events(2)] == [1, 2]


def test_a_shot_before_the_output_was_on_can_go(ogs: SimOpenGolfSim, make: Make) -> None:
    app = make(OpenGolfSimConfig())
    app.core.opengolfsim = None  # no SetOpenGolfSim in this session yet
    app.shot()
    app.command(cmd.SendOpenGolfSimAgain())
    assert app.messages("warning") == ["Not sent again: the OpenGolfSim output is off."]
    app.command(cmd.SetOpenGolfSim(config(ogs)))
    app.command(cmd.SendOpenGolfSimAgain())
    assert app.finished(attempt=1).sent


@pytest.mark.parametrize("when", ["after the analysis", "during the analysis"])
def test_a_later_false_trigger_label_stops_a_second_send(
    ogs: SimOpenGolfSim, make: Make, when: str
) -> None:
    app = make(OpenGolfSimConfig())
    if when == "during the analysis":
        keep = app.core._ogs_keep

        def label_first(*args: Any) -> None:
            app.command(cmd.ToggleReport("false_trigger"))
            keep(*args)

        app.core._ogs_keep = label_first  # type: ignore[method-assign]
    app.shot()
    app.command(cmd.SetOpenGolfSim(config(ogs)))
    if when == "after the analysis":
        app.command(cmd.ToggleReport("false_trigger"))
    app.command(cmd.SendOpenGolfSimAgain(1))
    app.pump(lambda: app.messages("warning"), "warning")
    assert app.messages("warning") == ["OpenGolfSim record 1 not sent again: false trigger."]
    app.command(cmd.ToggleReport("false_trigger"))  # the user takes the label back
    app.command(cmd.SendOpenGolfSimAgain(1))
    assert app.finished().sent and len(ogs.shots) == 1


def test_a_record_that_the_core_does_not_have_gives_a_warning(
    ogs: SimOpenGolfSim, make: Make
) -> None:
    app = make(config(ogs))
    app.command(cmd.SendOpenGolfSimAgain())
    app.command(cmd.SendOpenGolfSimAgain(7))
    app.core._ogs_pending[8] = object()  # type: ignore[assignment]  # its analysis runs
    app.command(cmd.SendOpenGolfSimAgain(8))
    none, unknown, open_ = app.messages("warning")
    assert "there is no finished shot record" in none
    assert unknown.startswith("Record 7 not sent again: the app does not know")
    assert open_ == "Record 8 not sent again: its write or its analysis did not end yet."
    assert ogs.shots == []


def test_the_core_keeps_the_newest_records(ogs: SimOpenGolfSim, make: Make) -> None:
    app = make(OpenGolfSimConfig())
    app.shot()
    record, folder = app.core._ogs_records[1]
    assert record.cameras == {} and record.link_lines == []  # no image stays in the memory
    for number in range(2, OGS_AGAIN_LIMIT + 3):
        app.core._ogs_keep(dataclasses.replace(record, number=number), folder)
    assert sorted(app.core._ogs_records) == list(range(3, OGS_AGAIN_LIMIT + 3))
    assert OGS_AGAIN_LIMIT > MAX_RECORD_SENDS


# ---------------------------------------------------------------- a played session


def test_a_played_session_is_held_until_the_user_permits_it(
    ogs: SimOpenGolfSim, make: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    create = partial(core_rig.Session.create, extra={"synthetic": {"played": True}})
    monkeypatch.setattr(core_rig, "Session", SimpleNamespace(create=create))
    app = make(config(ogs))
    app.shot()
    held = app.finished()
    assert held.state is RecordSendState.NOT_SENT and held.reason == REASON_PLAYED
    # Each status of the output has the hold, also the first one.
    assert all(s.played_held for s in app.rig.of(out.OpenGolfSimStatus))
    (event,) = app.events(1)
    assert (event["outcome"], event["reason"], event["played"]) == ("not_sent", REASON_PLAYED, True)
    assert ogs.shots == []
    app.command(cmd.SetOpenGolfSim(config(ogs, send_played=True)))
    app.command(cmd.SendOpenGolfSimAgain(1))
    assert app.finished(attempt=2).sent
    assert len(ogs.wait_shots(1)) == 1 and not app.status.played_held
    assert app.events(2)[1]["played"] is True


# ---------------------------------------------------------------- capture mode (issue #140)


def test_a_change_to_capture_mode_stops_the_output_and_keeps_the_send_states(
    ogs: SimOpenGolfSim, make: Make
) -> None:
    """Shot 2 is sent again and waits for its answer, and shot 3 waits in the queue."""
    app = make(config(ogs, timeout_s=5.0))
    app.shot()
    app.finished()
    app.shot()
    app.finished(2)
    ogs.on_shot(SILENT)
    app.command(cmd.SendOpenGolfSimAgain(2, confirmed=True))
    ogs.wait_shots(3)
    app.shot()
    app.command(cmd.Ready())
    app.pump(lambda: app.status.device_status == "ready", "status ready")
    app.command(cmd.SetMode("capture"))
    app.finished(2, attempt=2)
    third = app.finished(3)
    assert third.state is RecordSendState.NOT_SENT and third.kind is not None
    ogs.wait_open(0)
    lines, connections = len(ogs.lines), ogs.connections
    # The states of the earlier sends stay. The output is off, without a device status.
    assert app.send(1) is not None and app.send(1).sent  # type: ignore[union-attr]
    assert not app.status.enabled and app.status.link is LinkState.OFF
    assert (app.status.device_status, app.status.device_reason) == (None, "output off")
    # No command, no arm and no shot starts the output or sends in capture mode.
    app.command(cmd.SetOpenGolfSim(config(ogs, send_played=True)))
    app.command(cmd.SendOpenGolfSimAgain(3))
    app.command(cmd.SendOpenGolfSimAgain(confirmed=True))
    app.command(cmd.TestOpenGolfSim(session_shot()))
    app.command(cmd.Stop())
    app.command(cmd.Ready())
    app.shot()
    assert app.messages("warning")[-4:] == [
        OUTPUT_OFF_TEXT,
        f"Not sent again. {OUTPUT_OFF_TEXT}",
        f"Not sent again. {OUTPUT_OFF_TEXT}",
        "OpenGolfSim output is off.",
    ]
    assert app.core.opengolfsim is not None
    app.core.opengolfsim.flush(1.0)
    assert (len(ogs.lines), ogs.connections) == (lines, connections)
    assert app.status.device_status is None and app.send(4) is None
    # OpenGolfSim mode alone does not start it. After Connect the user can send the last shot.
    ogs.on_shot(Answer())
    app.command(cmd.SetMode("opengolfsim"))
    assert not app.core.opengolfsim.config.enabled and ogs.connections == connections
    app.command(cmd.SetOpenGolfSim(config(ogs)))
    app.command(cmd.SendOpenGolfSimAgain())
    assert app.finished(4).sent


def session_shot() -> OpenGolfSimShot:
    return OpenGolfSimShot(150.0, 12.5, 0.0, 2500.0, 0.0)


def test_a_record_of_the_mode_before_goes_only_with_send_again(
    ogs: SimOpenGolfSim, make: Make
) -> None:
    """The mode changes and the user pushes Connect while the analysis of the shot runs. The
    record stays the last shot record, but it does not go by itself."""
    app = make(config(ogs))
    app.shot()
    app.finished()
    app.command(cmd.SetMode("capture"))
    on_analysis_written = app.core._on_analysis_written

    def change_first(result: Any) -> None:
        app.core.handle(cmd.SetMode("opengolfsim"))
        app.core.handle(cmd.SetOpenGolfSim(config(ogs)))
        assert app.core._ogs_last_record() == (2, OGS_OPEN_TEXT)  # not the older record 1
        on_analysis_written(result)

    app.core._on_analysis_written = change_first  # type: ignore[method-assign]
    app.shot()
    app.core._on_analysis_written = on_analysis_written  # type: ignore[method-assign]
    app.pump(lambda: app.status.link is LinkState.CONNECTED, "connection")
    app.pump(lambda: app.status.last_record_refusal == "", "status of the last record")
    assert app.status.last_record == 2 and app.send(2) is None
    assert len(ogs.shots) == 1 and not app.core._ogs_mode_before
    app.command(cmd.SendOpenGolfSimAgain(2))
    assert app.finished(2).sent
    app.shot()  # the next shot goes by itself
    assert app.finished(3).sent


def test_capture_mode_ends_the_permission_of_a_played_session(
    ogs: SimOpenGolfSim, make: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    create = partial(core_rig.Session.create, extra={"synthetic": {"played": True}})
    monkeypatch.setattr(core_rig, "Session", SimpleNamespace(create=create))
    app = make(config(ogs, send_played=True))
    app.command(cmd.SetMode("capture"))
    app.pump(lambda: not app.status.enabled, "status off")
    assert app.core.opengolfsim is not None
    assert not app.core.opengolfsim.config.send_played and not app.status.played_held
