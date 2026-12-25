"""The state objects of the OpenGolfSim bridge (issue #425): the send state of each record, the
send events, "send again", the device status and the hold of a played session.

Most tests use a fake output: no thread, no socket, and the test gives each outcome. The tests
with a real output connect to a fake server on a free port."""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

import pytest
from test_opengolfsim_integration import (
    _analysis,
    _shot_record,
    _SilentServer,
    _StubServer,
    _wait,
    free_port,
)

from flopshot.output.integration import (
    PLAYED_WARNING,
    OpenGolfSimBridge,
    OpenGolfSimConfig,
    OpenGolfSimSnapshot,
)
from flopshot.output.opengolfsim import OpenGolfSimShot, SendKind, SendResult
from flopshot.output.sendstate import (
    MAX_RECORD_SENDS,
    REASON_PLAYED,
    DeviceDecision,
    LinkState,
    RecordSendState,
    SendAgain,
    SendEvent,
)
from flopshot.output.shotvalues import ShotResult
from flopshot.storage.model import Labels

ECHOED = SendResult(SendKind.SENT, "sent: shot echoed", "shot echoed")
NO_ACK = SendResult(SendKind.SENT, "sent (no acknowledgement)", "no acknowledgement")
REFUSED = SendResult(SendKind.REFUSED, "send failed: bad shot.")
FAILED = SendResult(SendKind.FAILED, "send failed: OpenGolfSim returned invalid JSON")
NO_CONNECTION = SendResult(SendKind.NOT_SENT, "send failed (not sent): no answer from h:1")
CLOSED = SendResult(SendKind.CLOSED, "send failed (not sent): output closed")
DROPPED = SendResult(SendKind.DROPPED, "send warning: queue full, dropped oldest queued shot")

NO, FREE, CONFIRM = SendAgain.NO, SendAgain.FREE, SendAgain.CONFIRM
PENDING, SENT, NOT_SENT = RecordSendState.PENDING, RecordSendState.SENT, RecordSendState.NOT_SENT

READY = DeviceDecision("ready", "armed", 10)
BUSY = DeviceDecision("busy", "not armed", 5)
TEST_SHOT = OpenGolfSimShot(150.0, 12.5, 0.0, 2500.0, 0.0)


class FakeOutput:
    """An output that sends nothing: the test gives each outcome (``deliver``)."""

    def __init__(self, host: str, port: int, **kwargs: Any) -> None:
        self.address = (host, port)
        self.initial = kwargs["initial_device_status"]
        self.persistent = kwargs["persistent"]
        self.report = kwargs["on_status"]
        self.on_shot_status = kwargs["on_shot_status"]
        self.queue: list[tuple[object, OpenGolfSimShot]] = []
        self.statuses: list[str] = []
        self.submit_error: Exception | None = None
        self.at_submit: Any = None

    def start(self) -> None:
        pass

    def submit(self, shot: OpenGolfSimShot, *, token: object = None) -> object:
        if self.at_submit is not None:
            self.at_submit()
        if self.submit_error is not None:
            raise self.submit_error
        self.queue.append((token, shot))
        return token

    def set_device_status(self, status: str) -> None:
        assert status in ("ready", "busy")
        self.statuses.append(status)

    def flush(self, timeout_s: float = 2.0) -> bool:
        return True

    def close(self, timeout_s: float | None = None) -> bool:
        return True

    def deliver(self, result: SendResult = ECHOED) -> object:
        """The outcome of the oldest shot, as the worker gives it."""
        token, _shot = self.queue.pop(0)
        self.on_shot_status(token, result)
        return token


class BridgeRig:
    """A bridge on fake outputs, and all that it gave to its listeners."""

    def __init__(self, folder: Path, **config: Any) -> None:
        self.folder = folder
        self.outputs: list[FakeOutput] = []
        self.snaps: list[OpenGolfSimSnapshot] = []
        self.msgs: list[tuple[str, str]] = []
        self.events: list[SendEvent] = []
        self.values = {"enabled": True, "port": 4111, **config}
        analyzer = self.values.pop("analyzer", None)
        self.bridge = OpenGolfSimBridge(
            OpenGolfSimConfig(**self.values),
            analyzer=analyzer,
            output_factory=self._make,  # type: ignore[arg-type]
            on_status=self.snaps.append,
            on_message=lambda level, text: self.msgs.append((level, text)),
            on_send=self.events.append,
        )

    def _make(self, *args: Any, **kwargs: Any) -> FakeOutput:
        self.outputs.append(FakeOutput(*args, **kwargs))
        return self.outputs[-1]

    @property
    def output(self) -> FakeOutput:
        return self.outputs[-1]

    @property
    def snap(self) -> OpenGolfSimSnapshot:
        return self.bridge.snapshot()

    def configure(self, **changes: Any) -> None:
        self.values.update(changes)
        self.bridge.configure(OpenGolfSimConfig(**self.values))

    def analysis(self, number: int, **values: Any) -> Path:
        folder = self.folder / f"{number:04d}_shot"
        folder.mkdir(exist_ok=True)
        (folder / "analysis.json").write_text(json.dumps(_analysis(**values)), encoding="utf-8")
        return folder

    def shot(self, number: int, result: SendResult | None = None, **values: Any) -> bool:
        """The live analysis of record ``number`` is written; ``result``: its outcome."""
        ok = self.bridge.on_analysis_written(_shot_record(number), self.analysis(number, **values))
        if result is not None:
            self.output.deliver(result)
        return ok

    def again(self, number: int, *, confirmed: bool = False, **record: Any) -> bool:
        folder = self.folder / f"{number:04d}_shot"
        return self.bridge.send_again(_shot_record(number, **record), folder, confirmed=confirmed)

    def send(self, number: int) -> Any:
        """The send state; the last status that the listener got has the same one."""
        send = self.bridge.record_send(number)
        if send is not None:
            assert send in self.snap.sends
            assert send in self.snaps[-1].sends
        return send


@pytest.fixture
def rig(tmp_path: Path) -> BridgeRig:
    return BridgeRig(tmp_path)


# ------------------------------------------------------------------ the send state and the event


def test_a_shot_is_pending_and_then_sent_with_its_event(rig: BridgeRig) -> None:
    assert rig.bridge.record_send(1) is None and rig.snap.sends == ()
    assert rig.shot(1) is True
    send = rig.send(1)
    assert (send.state, send.attempt, send.kind, send.again) == (PENDING, 1, None, NO)
    assert send.text == "sending..." and send.shot is not None and send.notes
    assert rig.events == []
    rig.output.deliver(ECHOED)
    send = rig.send(1)
    assert (send.state, send.kind, send.reason, send.answer) == (
        SENT,
        SendKind.SENT,
        "",
        "shot echoed",
    )
    assert send.acknowledged and send.text == "sent" and send.again is CONFIRM
    (event,) = rig.events
    shot = send.shot
    assert event.fields() == {
        "record": 1,
        "outcome": "sent",
        "kind": "sent",
        "attempt": 1,
        "again": False,
        "reason": "",
        "answer": "shot echoed",
        "notes": list(send.notes),
        "values": {
            "ballSpeed": shot.ball_speed_mph,
            "verticalLaunchAngle": 14.0,
            "horizontalLaunchAngle": 2.0,
            "spinSpeed": 6500.0,
            "spinAxis": 0.0,
        },
        "unit": "imperial",
        "file": "analysis.json",
        "origin": "live",
        "host": "127.0.0.1",
        "port": 4111,
        "played": False,
    }


def test_the_pending_status_comes_before_an_outcome_that_comes_at_once(rig: BridgeRig) -> None:
    states: list[RecordSendState] = []
    output = rig.output
    output.at_submit = lambda: states.append(rig.snaps[-1].sends[-1].state)
    rig.shot(1)
    assert states == [PENDING]


@pytest.mark.parametrize(
    ("result", "reason", "again"),
    [
        (REFUSED, "bad shot", FREE),
        (FAILED, "OpenGolfSim returned invalid JSON", CONFIRM),
        (NO_CONNECTION, "no answer from h:1", FREE),
        (CLOSED, "output closed", FREE),
        (DROPPED, "queue full, dropped oldest queued shot", FREE),
    ],
    ids=lambda v: v.kind.value if isinstance(v, SendResult) else None,
)
def test_a_shot_that_did_not_go_has_its_kind_and_its_reason(
    rig: BridgeRig, result: SendResult, reason: str, again: SendAgain
) -> None:
    rig.shot(1, result)
    send = rig.send(1)
    assert (send.state, send.kind, send.reason, send.again) == (
        NOT_SENT,
        result.kind,
        reason,
        again,
    )
    assert send.answer == "" and send.text == f"not sent: {reason}"
    (event,) = rig.events
    assert (event.outcome, event.kind, event.reason) == ("not_sent", result.kind.value, reason)
    assert event.values == send.shot and event.file == "analysis.json"


def test_no_acknowledgement_gives_an_empty_answer(rig: BridgeRig) -> None:
    rig.shot(1, NO_ACK)
    send = rig.send(1)
    assert send.sent and send.answer == "" and not send.acknowledged
    assert send.text == "sent (no acknowledgement)" and send.again is CONFIRM
    assert rig.events[0].outcome == "sent" and rig.events[0].answer == ""
    # The message for the user and the outcome object of the tab do not change.
    assert rig.msgs[-1][1].startswith("OpenGolfSim record 1: sent (no acknowledgement)")
    assert rig.snap.last_sent_shot is not None
    assert rig.snap.last_sent_shot.result.answer == "no acknowledgement"
    # An answer of OpenGolfSim with the same words is an answer.
    rig.shot(2, SendResult(SendKind.SENT, "sent: no acknowledgement", "no acknowledgement"))
    assert rig.send(2).acknowledged


def test_a_refusal_by_the_rule_of_the_values_and_by_the_gate(rig: BridgeRig) -> None:
    folder = rig.analysis(1, spin_rate_rpm=(None, "none"))
    assert rig.bridge.on_analysis_written(_shot_record(1, ball_a=False), folder) is False
    send = rig.send(1)
    note = "capture check failed: ball_seen_a"
    assert (send.state, send.kind, send.again, send.shot) == (NOT_SENT, None, FREE, None)
    assert send.reason == "the spin rate is none: no spin: select a club"
    assert send.notes == (note,)
    assert rig.msgs == [("warning", f"OpenGolfSim record 1 not sent: {send.reason}; {note}.")]
    fields = rig.events[0].fields()
    assert (fields["kind"], fields["outcome"]) == ("refused_by_rule", "not_sent")
    assert (fields["reason"], fields["notes"]) == (send.reason, [note])
    assert (fields["values"], fields["file"]) == (None, "analysis.json")

    # No analysis.json: no file gave values.
    assert rig.bridge.on_analysis_written(_shot_record(2), rig.folder / "none") is False
    assert rig.send(2).reason == "no live analysis result (analysis.json)"
    assert rig.send(2).again is FREE and rig.events[1].file is None

    # An incomplete record has a visible reason and can never be sent.
    rig.bridge(_shot_record(3, lost_controller=True))
    assert rig.send(3).reason == "incomplete controller record" and rig.send(3).again is NO
    assert rig.events[2].kind == "refused_by_rule"


@pytest.mark.parametrize(
    "record", [{"false_trigger": True}, {"bad_capture": True}, {"trigger": "manual"}]
)
def test_a_quiet_reason_gives_no_state_and_no_event(rig: BridgeRig, record: dict[str, Any]) -> None:
    before = len(rig.snaps)
    rig.bridge(_shot_record(1, **record))
    rig.bridge.on_analysis_written(_shot_record(1, **record), rig.analysis(1))
    assert rig.bridge.record_send(1) is None and rig.snap.sends == ()
    assert (rig.events, rig.msgs, len(rig.snaps)) == ([], [], before)


def test_an_analyzer_result_has_no_file(tmp_path: Path) -> None:
    rig = BridgeRig(tmp_path, analyzer=lambda _rec: ShotResult(60.0, 12.0))
    rig.bridge(_shot_record(1))
    rig.output.deliver()
    assert rig.send(1).sent and rig.events[0].file is None


def test_the_test_shot_gives_an_event_and_no_record_state(rig: BridgeRig) -> None:
    for result in (ECHOED, NO_CONNECTION):
        assert rig.bridge.send_test_shot(TEST_SHOT) is True
        rig.output.deliver(result)
    rig.output.submit_error = RuntimeError("no queue")
    assert rig.bridge.send_test_shot(TEST_SHOT) is False
    assert [(e.record, e.kind, e.reason) for e in rig.events] == [
        (None, "sent", ""),
        (None, "not_sent", "no answer from h:1"),
        (None, "not_sent", "not queued: no queue"),
    ]
    assert all(e.values == TEST_SHOT and e.file is None and e.attempt == 1 for e in rig.events)
    assert rig.snap.sends == ()
    # With the output off there is no attempt.
    rig.configure(enabled=False)
    assert rig.bridge.send_test_shot(TEST_SHOT) is False
    assert len(rig.events) == 3


def test_a_shot_that_the_output_does_not_take_gets_its_outcome(rig: BridgeRig) -> None:
    rig.output.submit_error = RuntimeError("no queue")
    assert rig.shot(1) is False
    send = rig.send(1)
    assert (send.state, send.kind, send.again) == (NOT_SENT, SendKind.NOT_SENT, FREE)
    assert send.reason == "not queued: no queue"
    assert len(rig.events) == 1
    assert ("warning", "OpenGolfSim send failed for record 1: no queue") in rig.msgs


def test_the_snapshot_has_the_newest_records_the_oldest_first(rig: BridgeRig) -> None:
    count = MAX_RECORD_SENDS + 3
    for number in [2, 1, *range(3, count + 1)]:
        rig.shot(number, NO_CONNECTION)
    sends = rig.snap.sends
    assert [s.record for s in sends] == list(range(4, count + 1))
    assert len(sends) == MAX_RECORD_SENDS
    old = rig.bridge.record_send(1)
    assert old is not None and old.attempt == 1  # the bridge keeps each record
    # A second attempt keeps the place of its record.
    assert rig.again(10) is True
    assert [s.record for s in rig.snap.sends] == [s.record for s in sends]


def test_a_failing_send_listener_does_not_stop_the_bridge(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(_event: SendEvent) -> None:
        raise RuntimeError("listener")

    rig = BridgeRig(tmp_path)
    rig.bridge._on_send = fail
    with caplog.at_level(logging.ERROR):
        rig.shot(1, ECHOED)
    assert "send listener failed" in caplog.text
    assert rig.send(1).sent and rig.msgs[-1][0] == "info"


def test_the_listeners_can_call_the_bridge(rig: BridgeRig) -> None:
    """The listeners are called without the lock."""
    seen: list[Any] = []
    rig.bridge._on_send = lambda e: seen.append(rig.bridge.record_send(e.record))
    thread = threading.Thread(target=rig.shot, args=(1, ECHOED), daemon=True)
    thread.start()
    thread.join(10.0)
    assert not thread.is_alive() and seen[0].sent


# ------------------------------------------------------------------ the end and a retired output


def test_each_record_gets_its_final_state_at_the_close(rig: BridgeRig) -> None:
    rig.shot(1)
    rig.shot(2)
    rig.bridge.send_test_shot(TEST_SHOT)
    output = rig.output
    output.close = lambda timeout_s=None: bool(output.deliver(CLOSED))  # type: ignore[method-assign]
    rig.bridge.close()
    one, two = rig.send(1), rig.send(2)
    assert (one.state, one.kind, one.reason) == (NOT_SENT, SendKind.CLOSED, "output closed")
    assert (two.state, two.kind) == (NOT_SENT, SendKind.FAILED)
    assert two.reason == "no outcome: the send did not end before the output closed (0.5 s)"
    assert two.again is CONFIRM
    assert [(e.record, e.kind) for e in rig.events] == [
        (1, "closed"),
        (2, "failed"),
        (None, "failed"),
    ]
    assert rig.snaps[-1].link is LinkState.OFF and rig.snaps[-1].state == "closed"
    # A late outcome after the close changes nothing.
    count = len(rig.snaps)
    output.deliver(ECHOED)
    assert rig.send(2) == two and len(rig.events) == 3 and len(rig.snaps) == count


def test_a_late_outcome_of_a_retired_output(rig: BridgeRig) -> None:
    rig.shot(1)
    old = rig.output
    rig.configure(port=4222)
    assert rig.output is not old
    text, link = rig.snap.text, rig.snap.link
    old.deliver(NO_ACK)
    send = rig.send(1)  # also: the listener got a status with it
    assert send.sent and send.again is CONFIRM
    assert (rig.snap.text, rig.snap.link) == (text, link)
    assert (rig.events[0].port, rig.events[0].outcome) == (4111, "sent")  # its own address


# ------------------------------------------------------------------ send again


def test_send_again_after_no_connection_goes_as_attempt_2(rig: BridgeRig) -> None:
    rig.shot(1, NO_CONNECTION)
    before = len(rig.snaps)
    assert rig.again(1) is True
    send = rig.send(1)
    assert (send.state, send.attempt, send.again) == (PENDING, 2, NO)
    assert send.text == "sending... (attempt 2)"
    assert len(rig.snaps) == before + 1  # at once
    rig.output.deliver(ECHOED)
    assert rig.send(1).text == "sent (attempt 2)"
    assert [(e.attempt, e.again, e.outcome) for e in rig.events] == [
        (1, False, "not_sent"),
        (2, True, "sent"),
    ]
    assert rig.msgs[-1][1].startswith("OpenGolfSim record 1 (attempt 2): sent: shot echoed")
    # The live analysis of the record gives no attempt by itself after it.
    assert rig.bridge.on_analysis_written(_shot_record(1), rig.folder / "0001_shot") is False
    assert rig.output.queue == []


@pytest.mark.parametrize("first", [ECHOED, NO_ACK, FAILED], ids=["echo", "no answer", "fault"])
def test_a_shot_that_is_possibly_there_goes_again_only_with_a_confirmation(
    rig: BridgeRig, first: SendResult
) -> None:
    rig.shot(1, first)
    state, count = rig.send(1), len(rig.events)
    assert rig.again(1) is False
    level, text = rig.msgs[-1]
    assert level == "warning"
    assert text.startswith("OpenGolfSim record 1 not sent again: OpenGolfSim has the shot or")
    assert rig.send(1) == state and len(rig.events) == count and rig.output.queue == []

    assert rig.again(1, confirmed=True) is True
    rig.output.deliver(NO_CONNECTION)
    # Attempt 2 did not go, but the shot of attempt 1 is there: the question stays.
    send = rig.send(1)
    assert (send.attempt, send.kind, send.again) == (2, SendKind.NOT_SENT, CONFIRM)
    assert rig.again(1) is False
    # Also after a refusal by the rule of the values.
    rig.analysis(1, spin_rate_rpm=(None, "none"))
    assert rig.again(1, confirmed=True) is False
    send = rig.send(1)
    assert (send.attempt, send.kind, send.again) == (3, None, CONFIRM)
    rig.analysis(1)
    assert rig.again(1, confirmed=True) is True
    assert rig.send(1).again is NO  # pending
    rig.output.deliver(REFUSED)
    assert rig.send(1).again is CONFIRM and rig.send(1).attempt == 4
    assert [e.attempt for e in rig.events] == [1, 2, 3, 4]


def test_the_spin_rule_of_now_applies_to_send_again(rig: BridgeRig) -> None:
    rig.shot(1, spin_rate_rpm=(None, "none"))
    assert rig.again(1) is False  # the settings did not change: a new refusal
    assert rig.send(1).text.endswith("select a club (attempt 2)")
    assert rig.msgs[-1][1].startswith("OpenGolfSim record 1 (attempt 2) not sent: the spin rate")
    rig.configure(spin_if_none="default", spin_default_rpm=3200.0)
    assert len(rig.outputs) == 1 and rig.output.queue == []  # a change sends nothing by itself
    assert rig.again(1) is True
    rig.output.deliver()
    send = rig.send(1)
    assert send.sent and send.attempt == 3 and send.shot.spin_speed_rpm == 3200.0
    assert "no spin rate: sent the default 3200 rpm" in send.notes


def test_send_again_names_the_failed_capture_checks(rig: BridgeRig) -> None:
    rig.shot(1, NO_CONNECTION)
    assert rig.again(1, radar=False) is True
    assert rig.send(1).notes[-1] == "capture check failed: radar_data"


def test_send_again_of_a_pending_shot_is_refused(rig: BridgeRig) -> None:
    rig.shot(1)
    for confirmed in (False, True):
        assert rig.again(1, confirmed=confirmed) is False
        assert rig.msgs[-1] == (
            "warning",
            "OpenGolfSim record 1 not sent again: the last send has no outcome yet.",
        )
    assert rig.send(1).state is PENDING and len(rig.output.queue) == 1 and rig.events == []


@pytest.mark.parametrize(
    ("record", "reason"),
    [
        ({"false_trigger": True}, "false trigger"),
        ({"bad_capture": True}, "bad capture"),
        ({"trigger": "manual"}, "manual trigger"),
        ({"lost_controller": True}, "incomplete controller record"),
    ],
)
def test_send_again_tells_why_a_record_can_never_be_sent(
    rig: BridgeRig, record: dict[str, Any], reason: str
) -> None:
    rig.analysis(1)
    assert rig.again(1, confirmed=True, **record) is False
    assert rig.msgs == [("warning", f"OpenGolfSim record 1 not sent again: {reason}.")]
    assert rig.bridge.record_send(1) is None and rig.events == []


def test_send_again_with_the_output_off_or_closed_is_refused(rig: BridgeRig) -> None:
    rig.shot(1, NO_CONNECTION)
    rig.configure(enabled=False)
    state = rig.send(1)
    assert rig.again(1) is False
    assert rig.msgs[-1] == ("warning", "OpenGolfSim record 1 not sent again: the output is off.")
    rig.bridge.close()
    assert rig.again(1) is False
    assert rig.msgs[-1] == ("warning", "OpenGolfSim record 1 not sent again: the output is closed.")
    assert rig.bridge.record_send(1) == state and len(rig.events) == 1


def test_a_record_that_had_no_attempt_gets_attempt_1(tmp_path: Path) -> None:
    rig = BridgeRig(tmp_path, enabled=False)
    assert rig.shot(1) is False and rig.bridge.record_send(1) is None  # the output was off
    rig.configure(enabled=True)
    assert rig.again(1) is True
    assert rig.send(1).attempt == 1
    # A manual trigger, after the user permits manual triggers.
    rig.configure(send_manual=True)
    rig.analysis(2)
    assert rig.again(2, trigger="manual") is True
    assert rig.send(2).attempt == 1


def test_send_again_before_the_live_analysis_does_not_take_its_attempt(rig: BridgeRig) -> None:
    assert rig.again(1) is False
    assert rig.msgs == [
        (
            "warning",
            "OpenGolfSim record 1 not sent again: no live analysis result (analysis.json).",
        )
    ]
    assert rig.bridge.record_send(1) is None and rig.events == []
    assert rig.shot(1) is True  # the live analysis ends: its shot goes


def test_a_late_outcome_of_an_older_attempt_does_not_change_the_newer_one(rig: BridgeRig) -> None:
    rig.shot(1)
    # The bridge does not permit a second attempt before the outcome of the first one. Take the
    # old token out and put it back, to show that the attempt of the token decides.
    (token, entry), *_ = rig.bridge._pending_records.items()
    rig.output.deliver(NO_CONNECTION)
    assert rig.again(1) is True
    rig.output.deliver(REFUSED)
    newer = rig.send(1)
    assert newer.attempt == 2 and newer.again is FREE
    rig.bridge._pending_records[token] = entry
    rig.output.on_shot_status(token, NO_ACK)
    after = rig.send(1)
    assert (after.attempt, after.kind, after.reason) == (2, SendKind.REFUSED, "bad shot")
    assert after.again is CONFIRM  # but OpenGolfSim possibly has the shot of attempt 1
    assert after.earlier == "sent"


@pytest.mark.parametrize("label", ["false_trigger", "bad_capture"])
def test_a_later_label_stops_send_again_until_it_goes(rig: BridgeRig, label: str) -> None:
    rig.shot(1, NO_CONNECTION)
    rig.shot(2, ECHOED)
    reported = Labels(**{label: True})
    for number, before in ((1, FREE), (2, CONFIRM)):
        assert rig.send(number).again is before
        count = len(rig.snaps)
        rig.bridge.set_labels(number, reported)
        assert rig.send(number).again is NO and len(rig.snaps) == count + 1
        rig.bridge.set_labels(number, reported)  # no change: no status
        assert len(rig.snaps) == count + 1
        rig.bridge.set_labels(number, Labels())
        assert rig.send(number).again is before and len(rig.snaps) == count + 2
    # A label during the send: the outcome does not bring the action back.
    rig.shot(3)
    rig.bridge.set_labels(3, reported)
    rig.output.deliver(ECHOED)
    assert rig.send(3).sent and rig.send(3).again is NO
    # The question stays necessary, also when the bridge does not know that the label went.
    assert rig.again(3) is False and "did not confirm" in rig.msgs[-1][1]


@pytest.mark.parametrize(("first", "earlier"), [(ECHOED, "sent"), (FAILED, "possibly sent")])
def test_a_later_attempt_that_did_not_go_tells_the_earlier_one(
    rig: BridgeRig, first: SendResult, earlier: str
) -> None:
    rig.shot(1, first)
    assert rig.send(1).earlier == ""
    rig.again(1, confirmed=True)
    rig.output.deliver(REFUSED)
    send = rig.send(1)
    assert send.earlier == earlier
    assert send.text == f"not sent: bad shot (attempt 2); an earlier attempt was {earlier}"
    assert rig.events[-1].reason == "bad shot"
    rig.again(1, confirmed=True)
    rig.output.deliver(ECHOED)
    assert rig.send(1).text == "sent (attempt 3)"


@pytest.mark.parametrize("digits", [400, 5000])
def test_a_very_large_integer_in_the_file_is_a_file_that_cannot_be_read(
    rig: BridgeRig, digits: int
) -> None:
    folder = rig.analysis(1, ball_speed_mps=("@", "measured"))
    path = folder / "analysis.json"
    text = path.read_text(encoding="utf-8")
    assert '"@"' in text
    path.write_text(text.replace('"@"', "1" + "0" * digits), encoding="utf-8")
    assert rig.bridge.on_analysis_written(_shot_record(1), folder) is False
    send = rig.send(1)
    assert send.reason.startswith("analysis.json cannot be read (")
    (event,) = rig.events
    assert (event.kind, event.file) == ("refused_by_rule", "analysis.json")
    assert rig.again(1) is False and rig.send(1).attempt == 2


# ------------------------------------------------------------------ the connection


def test_the_link_state_of_a_persistent_output(rig: BridgeRig) -> None:
    link = LinkState
    assert rig.snap.link is link.CONNECTING
    rig.output.report("not connected")
    assert rig.snap.link is link.CONNECTING
    rig.output.report("connected")
    assert rig.snaps[-1].link is link.CONNECTED
    for number, result in enumerate((ECHOED, REFUSED, FAILED, DROPPED), 1):
        rig.shot(number, result)
        assert rig.snap.link is link.CONNECTED
    rig.output.report("disconnected: timed out")
    assert rig.snaps[-1].link is link.DISCONNECTED
    rig.output.report("connected")
    rig.shot(9, NO_CONNECTION)
    assert rig.snap.link is link.DISCONNECTED and not rig.snap.connected
    rig.configure(port=4222)
    assert rig.snap.link is link.CONNECTING
    rig.configure(enabled=False)
    assert rig.snaps[-1].link is link.OFF
    rig.configure(enabled=True)
    rig.output.report("connected")
    rig.bridge.close()
    assert rig.snaps[-1].link is link.OFF


def test_the_link_state_of_a_per_shot_output(tmp_path: Path) -> None:
    rig = BridgeRig(tmp_path, persistent=False)
    rig.output.report("not connected")
    assert rig.snap.link is LinkState.CONNECTING
    rig.shot(1, DROPPED)
    assert rig.snap.link is LinkState.CONNECTING  # no send had a connection attempt
    rig.shot(2, NO_CONNECTION)
    assert rig.snap.link is LinkState.DISCONNECTED
    for number, result in enumerate((ECHOED, REFUSED, FAILED, NO_ACK), 3):
        rig.shot(number, result)
        assert rig.snap.link is LinkState.CONNECTED
        rig.bridge.send_test_shot(TEST_SHOT)
        rig.output.deliver(NO_CONNECTION)
        assert rig.snap.link is LinkState.DISCONNECTED


# ------------------------------------------------------------------ the device status


def test_the_device_status_goes_to_a_persistent_output(rig: BridgeRig) -> None:
    assert rig.output.initial == "busy"
    assert rig.snap.device_status == "busy" and rig.snap.device_reason == ""
    rig.bridge.set_device_status(READY)
    assert rig.output.statuses == ["ready"]
    assert (rig.snaps[-1].device_status, rig.snaps[-1].device_reason) == ("ready", "armed")
    count = len(rig.snaps)
    rig.bridge.set_device_status(DeviceDecision("ready", "armed", 10))  # equal
    assert len(rig.snaps) == count and rig.output.statuses == ["ready"]
    # Only the reason changes: a new status of the bridge.
    rig.bridge.set_device_status(DeviceDecision("ready", "armed, ball gate open", 9))
    assert len(rig.snaps) == count + 1
    assert rig.snaps[-1].device_reason == "armed, ball gate open"
    # A new output starts with the status of now.
    rig.configure(port=4222)
    assert rig.output.initial == "ready" and rig.output.statuses == []
    rig.bridge.set_device_status(BUSY)
    rig.bridge.set_device_status(DeviceDecision(None, "output off", 1))
    assert rig.output.statuses == ["busy"]  # None never goes to the output
    rig.bridge.close()
    count = len(rig.snaps)
    assert rig.snaps[-1].device_status is None and rig.snaps[-1].device_reason == ""
    rig.bridge.set_device_status(READY)
    assert len(rig.snaps) == count and rig.snap.device_status is None


def test_the_bridge_keeps_the_device_status_while_the_output_is_off(tmp_path: Path) -> None:
    rig = BridgeRig(tmp_path, enabled=False)
    rig.bridge.set_device_status(READY)
    assert rig.snap.device_status is None  # no device message
    assert rig.snap.device_reason == "armed"
    rig.configure(enabled=True)
    assert rig.output.initial == "ready" and rig.snap.device_status == "ready"


def test_a_per_shot_output_gets_no_device_status(tmp_path: Path) -> None:
    rig = BridgeRig(tmp_path, persistent=False)
    rig.bridge.set_device_status(READY)
    assert rig.output.initial is None and rig.output.statuses == []
    assert rig.snap.device_status is None


def test_a_change_during_the_start_of_an_output_is_not_lost(tmp_path: Path) -> None:
    rig = BridgeRig(tmp_path, enabled=False)
    make = rig._make

    def slow_factory(*args: Any, **kwargs: Any) -> FakeOutput:
        output = make(*args, **kwargs)
        rig.bridge.set_device_status(READY)  # as from another thread
        return output

    rig.bridge._output_factory = slow_factory  # type: ignore[assignment]
    rig.configure(enabled=True)
    assert rig.output.initial == "busy" and rig.output.statuses == ["ready"]


def test_the_device_status_on_the_wire_starts_with_busy() -> None:
    server = _StubServer().start()
    bridge = OpenGolfSimBridge(
        OpenGolfSimConfig(enabled=True, host="127.0.0.1", port=server.port, timeout_s=2.0)
    )
    try:
        assert _wait(lambda: len(server.device_messages()) == 1, 10.0)
        bridge.set_device_status(READY)
        assert _wait(lambda: len(server.device_messages()) == 2, 10.0)
        assert [m["status"] for m in server.device_messages()] == ["busy", "ready"]
    finally:
        bridge.close()
        server.close()


# ------------------------------------------------------------------ a played session


def test_a_played_session_is_held_until_the_user_permits_it(rig: BridgeRig) -> None:
    rig.bridge.set_played(True)
    assert rig.snaps[-1].played_held is True  # before the first record
    assert rig.msgs == [("warning", PLAYED_WARNING)]
    assert rig.shot(1) is False and rig.shot(2) is False
    assert rig.output.queue == []
    send = rig.send(2)
    assert (send.state, send.kind, send.reason, send.again) == (NOT_SENT, None, REASON_PLAYED, FREE)
    assert send.shot is not None
    assert len(rig.msgs) == 1  # one warning, not one for each record
    fields = rig.events[-1].fields()
    assert (fields["kind"], fields["played"]) == ("refused_by_rule", True)
    assert fields["reason"] == REASON_PLAYED and fields["values"] is not None
    # A record that the rule of the values refuses keeps its own reason.
    rig.shot(3, spin_rate_rpm=(None, "none"))
    assert rig.send(3).reason == "the spin rate is none: no spin: select a club"
    # The user action does not go round the hold, and it gets an answer.
    assert rig.again(2) is False
    assert rig.send(2).attempt == 2 and rig.send(2).again is FREE
    assert rig.msgs[-1][1] == f"OpenGolfSim record 2 (attempt 2) not sent: {REASON_PLAYED}."

    count = len(rig.snaps)
    rig.configure(send_played=True)
    assert len(rig.outputs) == 1  # the same output
    assert len(rig.snaps) == count + 1 and rig.snaps[-1].played_held is False
    assert rig.output.queue == []  # a held record does not go by itself
    assert rig.again(2) is True
    rig.output.deliver()
    assert rig.send(2).text == "sent (attempt 3)" and rig.events[-1].played is True
    assert rig.shot(4) is True
    # The permission goes away: held again, with no second warning.
    warnings = rig.msgs.count(("warning", PLAYED_WARNING))
    rig.configure(send_played=False)
    assert rig.snaps[-1].played_held is True
    assert rig.msgs.count(("warning", PLAYED_WARNING)) == warnings == 1
    # A shot that went stays at the question.
    assert rig.again(2, confirmed=True) is False
    assert (rig.send(2).reason, rig.send(2).again) == (REASON_PLAYED, CONFIRM)


def test_the_hold_starts_when_the_output_goes_on(tmp_path: Path) -> None:
    rig = BridgeRig(tmp_path, enabled=False)
    rig.bridge.set_played(True)
    assert rig.snap.played_held is False and rig.msgs == []
    rig.configure(enabled=True)
    assert rig.snaps[-1].played_held is True and rig.msgs == [("warning", PLAYED_WARNING)]
    rig.configure(port=4222)  # the played state stays
    assert rig.snap.played_held is True and len(rig.msgs) == 1
    rig.bridge.close()
    assert rig.snaps[-1].played_held is False


def test_the_permission_before_the_start_gives_no_warning(tmp_path: Path) -> None:
    rig = BridgeRig(tmp_path, send_played=True)
    rig.bridge.set_played(True)
    assert rig.snap.played_held is False and rig.msgs == []
    assert rig.shot(1) is True


def test_the_test_shot_of_a_played_session_is_not_held(rig: BridgeRig) -> None:
    rig.bridge.set_played(True)
    assert rig.bridge.send_test_shot(TEST_SHOT) is True
    rig.output.deliver()
    assert rig.events[-1].record is None and rig.events[-1].played is True


# ------------------------------------------------------------------ with a real output


def test_no_connection_and_then_send_again_with_a_connection(tmp_path: Path) -> None:
    rig = BridgeRig(tmp_path, enabled=False)
    rig.bridge._output_factory = OpenGolfSimBridge()._output_factory  # real outputs
    rig.configure(enabled=True, port=free_port(), timeout_s=1.0)
    server = None
    try:
        assert rig.shot(1) is True
        assert _wait(lambda: len(rig.events) == 1, 10.0)
        assert rig.events[0].kind == "not_sent"
        assert rig.send(1).again is FREE and rig.snap.link is LinkState.DISCONNECTED
        server = _StubServer().start()
        rig.configure(port=server.port)
        assert rig.again(1) is True
        assert _wait(lambda: len(rig.events) == 2, 10.0)
        send = rig.bridge.record_send(1)
        assert send is not None and send.acknowledged and send.attempt == 2
        assert len(server.shots()) == 1
        assert rig.snap.link is LinkState.CONNECTED
    finally:
        rig.bridge.close()
        if server is not None:
            server.close()


def test_the_calls_of_the_core_do_not_wait_for_the_worker(tmp_path: Path) -> None:
    """The worker waits for an answer (up to 10 s): no call waits for it. The calls run in a
    thread with a limit far below the time-out."""
    server = _SilentServer()
    rig = BridgeRig(tmp_path, enabled=False)
    rig.bridge._output_factory = OpenGolfSimBridge()._output_factory
    rig.configure(enabled=True, port=server.port, timeout_s=10.0)

    def calls() -> None:
        rig.again(1)
        rig.shot(2)
        rig.bridge.set_device_status(READY)
        rig.bridge.set_played(True)
        rig.shot(3)
        rig.bridge.record_send(1)

    try:
        assert rig.shot(1) is True
        assert _wait(lambda: server.shot_lines == 1, 10.0)
        thread = threading.Thread(target=calls, daemon=True)
        thread.start()
        thread.join(5.0)
        assert not thread.is_alive()
        send = rig.bridge.record_send(1)
        assert send is not None and send.state is PENDING  # the worker still waits
        # The close gives the outcome of the bytes that went: sent, without an answer.
        rig.bridge.close()
        send = rig.bridge.record_send(1)
        assert send is not None and send.text == "sent (no acknowledgement)"
        two = rig.bridge.record_send(2)
        assert two is not None and two.kind is SendKind.CLOSED
    finally:
        rig.bridge.close()
        server.close()
