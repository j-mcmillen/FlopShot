"""The OpenGolfSim output at the session end (issue #243).

Each shot of a session, also the last shots before the end, gives its message and its status
of the OpenGolfSim output. The session end stays bounded in time.

The tests use the real bridge and the real storage writer. The receiver is a local server of
the test on a port that the system selects (never the port of a running OpenGolfSim). No test
depends on the speed of the computer: nothing reads the inbox of the core before
``end_session`` (the test thread is the core thread), so the write results, the live analysis
and the outcomes of the output all come during the session end.
"""

from __future__ import annotations

import errno
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from core_rig import Rig, ball_image
from test_live_analysis import APP, _build_from_example
from test_opengolfsim_integration import _SilentServer, _StubServer

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.analysis import LiveAnalysis
from flopshot.core.config import CoreConfig
from flopshot.core.core import OGS_END_FLUSH_S
from flopshot.output import OpenGolfSimConfig
from flopshot.output import integration as ogs_integration
from flopshot.output import opengolfsim as ogs
from flopshot.output.integration import CLOSE_WAIT_S
from flopshot.output.opengolfsim import DEFAULT_PORT
from flopshot.storage.writer import StorageWriter


def _good(_s: Any, d: Path, _r: Any) -> Any:
    """A live analysis that gives the example result (a shot that the output sends)."""
    return _build_from_example(int(d.name[:4]))


@pytest.fixture
def no_receiver() -> Iterator[int]:
    """A local port without a receiver. The socket is bound and does not listen: each connect
    is refused, and no other program can take the port during the test."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])
        assert port != DEFAULT_PORT
        yield port


@pytest.fixture
def refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each connect of the output is refused at once, on each operating system. (A connect to
    a real local port without a receiver is refused at once on Linux, but on Windows the
    system tries again for some seconds.) The output opens no connection."""

    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise ConnectionRefusedError(errno.ECONNREFUSED, "connection refused")

    monkeypatch.setattr(ogs.OpenGolfSimOutput, "_connect", refuse)  # persistent mode
    monkeypatch.setattr(ogs.socket, "create_connection", refuse)  # per-shot mode


def _config(port: int, *, persistent: bool, timeout_s: float = 1.0) -> OpenGolfSimConfig:
    assert port != DEFAULT_PORT
    return OpenGolfSimConfig(
        enabled=True, host="127.0.0.1", port=port, timeout_s=timeout_s, persistent=persistent
    )


def _rig(
    tmp_path: Path, config: OpenGolfSimConfig, analyse: Any = _good, *, limit_s: float = 10.0
) -> Rig:
    """A core rig with the real storage writer, the real OpenGolfSim bridge and, if ``analyse``
    is given, the live analysis. No link: the session end has no grace time."""
    rig = Rig(tmp_path, config=CoreConfig(live_analysis_close_s=limit_s))
    writer = StorageWriter(rig.session.folder, rig.session.events, on_result=rig.core.put)
    writer.start()
    rig.core._writer = writer
    rig.real_writer = writer  # type: ignore[attr-defined]
    if analyse is not None:
        rig.core.analysis = LiveAnalysis(
            rig.session.folder,
            app=APP,
            session_id=rig.session.session_id,
            submit_write=writer.submit_task,
            put=rig.core.put,
            detector_factory=lambda: None,
            analyse=analyse,
        )
    rig.core.handle(cmd.SetOpenGolfSim(config))
    return rig


def _shots(rig: Rig, count: int) -> None:
    """``count`` shots. Their write results stay in the inbox until the session end."""
    rig.ready()
    for n in range(1, count + 1):
        t = 4.0 + n
        rig.frame("a", t + 0.035, image=ball_image())
        rig.frame("b", t + 0.035, image=ball_image())
        rig.feed(rig.lines(n, t), at_s=t + 0.2)


def _end(rig: Rig) -> float:
    """End the session. Gives the time of the end."""
    rig.core._link = None  # no grace time at the end
    start = time.perf_counter()
    try:
        rig.core.end_session()
        return time.perf_counter() - start
    finally:
        rig.real_writer.close(10.0)  # type: ignore[attr-defined]


#: The margin above the two waits of the output part of the session end (``OGS_END_FLUSH_S``
#: for the flush and ``CLOSE_WAIT_S`` for the close). The part also reads the inbox three
#: times and handles the lines and the statuses of the output, and on a loaded computer a
#: thread can start late. The margin is much less than ``SEND_S``: a wait for the send fails.
OGS_END_MARGIN_S = 2.5
#: The limit of the output part of the session end (``_finish_opengolfsim``).
OGS_END_LIMIT_S = OGS_END_FLUSH_S + CLOSE_WAIT_S + OGS_END_MARGIN_S


def _time_the_output_end(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Measure the output part of the session end (``_finish_opengolfsim``) by itself. The
    full end also has the wait for the live analysis (at most ``live_analysis_close_s``,
    10 s), whose time depends on the speed of the computer: it is not in this time (issue
    #293). Gives the list that gets the time of each call."""
    finish = rig.core._finish_opengolfsim
    seconds: list[float] = []

    def timed_finish() -> None:
        start = time.perf_counter()
        try:
            finish()
        finally:
            seconds.append(time.perf_counter() - start)

    monkeypatch.setattr(rig.core, "_finish_opengolfsim", timed_finish)
    return seconds


def _assert_the_output_end_is_bounded(
    rig: Rig, seconds: list[float], end_s: float, end_limit_s: float | None = None
) -> None:
    """The session end called the output part one time, and that part waited at most its
    two limits (about 1.5 s on an idle computer). The full end (``end_s``) is less than
    ``end_limit_s``, by default a wide limit: the longest wait for the live analysis
    (``live_analysis_close_s``) and the limit of the output part."""
    assert len(seconds) == 1, "the session end did not call _finish_opengolfsim"
    assert seconds[0] < OGS_END_LIMIT_S
    if end_limit_s is None:
        end_limit_s = rig.core.config.live_analysis_close_s + OGS_END_LIMIT_S
    assert end_s < end_limit_s


def _wait(predicate: Any, timeout_s: float) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return bool(predicate())


def _ogs_texts(rig: Rig) -> list[str]:
    return [e.text for e in rig.of(out.Message) if e.source == "opengolfsim"]


def _lines_of(rig: Rig, number: int) -> list[str]:
    return [t for t in _ogs_texts(rig) if t.startswith(f"OpenGolfSim record {number}")]


@pytest.mark.parametrize("persistent", [True, False])
def test_the_last_shots_of_a_session_give_their_sent_line_and_their_status(
    tmp_path: Path, persistent: bool
) -> None:
    server = _StubServer().start()
    try:
        rig = _rig(tmp_path, _config(server.port, persistent=persistent))
        _shots(rig, 2)
        _end(rig)
        assert len(server.shots()) == 2
    finally:
        server.close()
    results = rig.of(out.AnalysisWritten)
    assert [(e.number, e.ok) for e in results] == [(1, True), (2, True)]
    for number in (1, 2):
        (line,) = _lines_of(rig, number)
        assert line.startswith(f"OpenGolfSim record {number}: sent")
    statuses = rig.of(out.OpenGolfSimStatus)
    sent = [s for s in statuses if s.state == "sent"]
    # In its sequence (a status can come again, with the result that the receiver gave).
    assert list(dict.fromkeys(s.last_sent_record for s in sent)) == [1, 2]
    assert sent[-1].text.startswith("OpenGolfSim record 2: sent")
    # The last status of the session: the output is closed, and it names the last sent shot.
    last = statuses[-1]
    assert last.state == "closed"
    assert last.last_sent_record == 2
    assert last.last_sent_shot is not None and last.last_sent_shot.record == 2
    assert last.last_sent_shot.sent


@pytest.mark.parametrize("persistent", [True, False])
def test_the_last_shots_of_a_session_give_their_not_sent_line_and_their_status(
    tmp_path: Path,
    no_receiver: int,
    refused: None,
    persistent: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The outcome "not sent" comes at once (``refused``): each of the last records gets the
    line of its true outcome, and the status agrees. The output part of the session end is
    bounded (``_assert_the_output_end_is_bounded``)."""
    rig = _rig(tmp_path, _config(no_receiver, persistent=persistent))
    bridge = rig.core.opengolfsim
    assert bridge is not None
    if persistent:
        # The first connect of the worker failed before the shots: the sequence is fixed.
        assert _wait(lambda: bridge.snapshot().state == "disconnected", 10.0)
    ogs_seconds = _time_the_output_end(rig, monkeypatch)
    _shots(rig, 2)
    seconds = _end(rig)
    _assert_the_output_end_is_bounded(rig, ogs_seconds, seconds)
    assert [(e.number, e.ok) for e in rig.of(out.AnalysisWritten)] == [(1, True), (2, True)]
    for number in (1, 2):
        (line,) = _lines_of(rig, number)
        assert line.startswith(f"OpenGolfSim record {number}: send failed (not sent): no answer")
    statuses = rig.of(out.OpenGolfSimStatus)
    failed = [s for s in statuses if s.text.startswith("OpenGolfSim record 2: send failed")]
    assert failed and failed[-1].state == "error"
    last = statuses[-1]
    assert last.state == "closed"
    assert last.last_sent_record is None and last.last_sent_shot is None
    assert last.last_error == _lines_of(rig, 2)[0]


@pytest.mark.parametrize("persistent", [True, False])
def test_each_last_record_gets_exactly_one_line_with_a_real_port_without_a_receiver(
    tmp_path: Path, no_receiver: int, persistent: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real connect to a local port without a receiver. The time of the refusal depends on
    the operating system (at once, or after some seconds). In each case the session end is
    bounded and each of the last records gets exactly one line: its outcome (not sent), or
    the text that it has no outcome because the send did not end before the output closed.
    The status agrees with each line. The output part of the session end does not wait for
    the 10 s of a connect (``_assert_the_output_end_is_bounded``)."""
    rig = _rig(tmp_path, _config(no_receiver, persistent=persistent, timeout_s=10.0))
    ogs_seconds = _time_the_output_end(rig, monkeypatch)
    _shots(rig, 2)
    seconds = _end(rig)
    _assert_the_output_end_is_bounded(rig, ogs_seconds, seconds)
    statuses = rig.of(out.OpenGolfSimStatus)
    for number in (1, 2):
        (line,) = _lines_of(rig, number)
        prefix = f"OpenGolfSim record {number}: "
        assert line.startswith((prefix + "send failed (not sent)", prefix + "no outcome: "))
        # The status that the user sees had this line: as its text or as its last error.
        assert any(line in (s.text, s.last_error) for s in statuses)
    last = statuses[-1]
    assert last.state == "closed"
    assert last.last_sent_record is None and last.last_sent_shot is None
    assert last.last_error is not None


def test_a_last_shot_without_a_live_result_gives_its_not_sent_line_and_its_status(
    tmp_path: Path, no_receiver: int
) -> None:
    def bad(_s: Any, _d: Path, _r: Any) -> Any:
        def build(run: int) -> dict[str, Any]:
            obj = _build_from_example(1)(run)
            obj["shot"]["ball_speed_mps"]["status"] = "great"  # the check refuses it
            return obj

        return build

    rig = _rig(tmp_path, _config(no_receiver, persistent=True), bad)
    _shots(rig, 1)
    _end(rig)
    (event,) = rig.of(out.AnalysisWritten)
    assert not event.ok
    (line,) = _lines_of(rig, 1)
    assert line.startswith("OpenGolfSim record 1 not sent: no live analysis result")
    last = rig.of(out.OpenGolfSimStatus)[-1]
    assert last.state == "closed"
    assert last.last_refusal == line


#: The time of one send in the test below (connect, write, wait for the answer). It is more
#: than the limit of the app (``MAX_TIMEOUT_S``, 10 s): the session end with the live analysis
#: can take more than 10 s on a slow computer (``live_analysis_close_s``), and the send must
#: not end by its time-out before the output closes.
SEND_S = 60.0


@pytest.mark.parametrize("persistent", [True, False])
def test_the_session_end_is_bounded_when_the_output_cannot_end_its_send(
    tmp_path: Path, persistent: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The receiver takes the shot and never answers: the worker waits for the answer
    (``SEND_S``). The session end waits at most ``OGS_END_FLUSH_S`` (the flush) and
    ``CLOSE_WAIT_S`` (the close) for the output, and each record still gets exactly one line.

    What each assertion proves:

    - The time of the output part (``_finish_opengolfsim``) is less than ``OGS_END_FLUSH_S +
      CLOSE_WAIT_S + OGS_END_MARGIN_S``: the end does not wait more than its two limits for
      the output. This part is measured by itself because the full end also has the wait for
      the live analysis (at most ``live_analysis_close_s``, 10 s), whose time depends on the
      speed of the computer.
    - The time of the full end is less than ``SEND_S / 2``: a wide limit that finds only a
      wait for the send.
    - In per-shot mode, ``still_open == 1`` and the line "no outcome" of record 1: the send
      had not ended when the end returned, thus the end did not wait for the worker. This
      does not depend on the speed of the computer: the send cannot end before ``SEND_S``.
    """
    monkeypatch.setattr(ogs_integration, "MAX_TIMEOUT_S", SEND_S)
    server = _SilentServer()
    try:
        rig = _rig(tmp_path, _config(server.port, persistent=persistent, timeout_s=SEND_S))
        ogs_seconds = _time_the_output_end(rig, monkeypatch)
        _shots(rig, 2)
        seconds = _end(rig)
        still_open = server.open_connections()
        got = server.shot_lines
    finally:
        server.close()
    assert got >= 1  # the receiver got the shot of record 1
    # The output part waited at most its two limits. The full end also waits for the live
    # analysis; a wait for the send is SEND_S or more.
    _assert_the_output_end_is_bounded(rig, ogs_seconds, seconds, SEND_S / 2)
    if not persistent:
        assert still_open == 1  # the send of record 1 had not ended when the end returned
    (first,) = _lines_of(rig, 1)
    (second,) = _lines_of(rig, 2)
    if persistent:
        # The worker ends at close(): the shot on its way has its true outcome.
        assert first.startswith("OpenGolfSim record 1: sent (no acknowledgement)")
    else:
        # The worker does not end in time: the record gets the text that it has no outcome.
        # The line tells that the outcome is not known.
        assert first == (
            "OpenGolfSim record 1: no outcome: the send did not end before the output closed "
            "(0.5 s). FlopShot does not know if OpenGolfSim got this shot."
        )
    assert second == "OpenGolfSim record 2: send failed (not sent): output closed."
    last = rig.of(out.OpenGolfSimStatus)[-1]
    assert last.state == "closed"
    assert last.last_error is not None and "record" in last.last_error


def test_the_session_end_is_bounded_when_the_live_analysis_does_not_end(
    tmp_path: Path, no_receiver: int
) -> None:
    """A live analysis that does not end gives no shot to the output: the end does not wait
    for the output, and the status tells that the output is closed."""
    gate = threading.Event()

    def blocked(_s: Any, d: Path, _r: Any) -> Any:
        gate.wait(30.0)
        return _build_from_example(int(d.name[:4]))

    rig = _rig(tmp_path, _config(no_receiver, persistent=True), blocked, limit_s=0.3)
    try:
        _shots(rig, 1)
        rig.core._link = None
        start = time.perf_counter()
        rig.core.end_session()
        seconds = time.perf_counter() - start
    finally:
        gate.set()
        rig.real_writer.close(10.0)  # type: ignore[attr-defined]
    assert seconds < 6.0
    assert _lines_of(rig, 1) == []  # no result: the record was not given to the output
    assert rig.of(out.OpenGolfSimStatus)[-1].state == "closed"


def test_without_the_live_analysis_a_line_in_the_inbox_shows_at_the_session_end(
    tmp_path: Path, no_receiver: int
) -> None:
    """Without the live analysis, the line of a record whose write result the core handled
    is in the inbox at the session end. It is not dropped."""
    rig = Rig(tmp_path)
    assert rig.core.analysis is None
    rig.core.handle(cmd.SetOpenGolfSim(_config(no_receiver, persistent=True)))
    rig.ready()
    rig.frame("a", 5.0 + 0.035, image=ball_image())
    rig.frame("b", 5.0 + 0.035, image=ball_image())
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    (result,) = [r for r in rig.writer.flush() if r.kind == "shot"]
    rig.core.handle(result)  # the bridge puts its line and its status into the inbox
    assert _lines_of(rig, 1) == []
    rig.core._link = None  # no grace time at the end: the end reads the inbox one time
    rig.core.end_session()
    (line,) = _lines_of(rig, 1)
    assert line.startswith("OpenGolfSim record 1 not sent: no live analysis result")
    last = rig.of(out.OpenGolfSimStatus)[-1]
    assert last.state == "closed"
    assert last.last_refusal == line


def _ogs_warnings(rig: Rig) -> list[str]:
    return [
        e.text for e in rig.of(out.Message) if e.source == "opengolfsim" and e.level == "warning"
    ]


def test_a_flush_that_raises_gives_one_warning_and_the_output_still_closes(
    tmp_path: Path, no_receiver: int, refused: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review of #257 (R6.3): a fault of ``flush`` does not stop the session end."""
    rig = Rig(tmp_path)
    rig.core.handle(cmd.SetOpenGolfSim(_config(no_receiver, persistent=False)))
    bridge = rig.core.opengolfsim
    assert bridge is not None
    real_close = bridge.close
    closes: list[bool] = []

    def flush(_timeout_s: float = 2.0) -> bool:
        raise RuntimeError("the flush failed")

    def close() -> bool:
        closes.append(True)
        return real_close()

    monkeypatch.setattr(bridge, "flush", flush)
    monkeypatch.setattr(bridge, "close", close)
    rig.core._link = None  # no grace time at the end
    rig.core.end_session()  # it does not raise
    assert _ogs_warnings(rig) == ["OpenGolfSim output failed at the session end: the flush failed"]
    assert closes == [True]
    assert rig.of(out.OpenGolfSimStatus)[-1].state == "closed"


def test_a_close_that_raises_gives_one_warning_and_the_session_ends(
    tmp_path: Path, no_receiver: int, refused: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review of #257 (R6.3): a fault of ``close`` does not stop the session end."""
    rig = Rig(tmp_path)
    rig.core.handle(cmd.SetOpenGolfSim(_config(no_receiver, persistent=False)))
    bridge = rig.core.opengolfsim
    assert bridge is not None
    real_close = bridge.close
    flushes: list[float] = []

    def flush(timeout_s: float = 2.0) -> bool:
        flushes.append(timeout_s)
        return True

    def close() -> bool:
        raise RuntimeError("the close failed")

    monkeypatch.setattr(bridge, "flush", flush)
    monkeypatch.setattr(bridge, "close", close)
    rig.core._link = None  # no grace time at the end
    try:
        rig.core.end_session()  # it does not raise
    finally:
        real_close()
    assert flushes == [1.0]  # OGS_END_FLUSH_S
    assert _ogs_warnings(rig) == ["OpenGolfSim output did not close: the close failed"]
