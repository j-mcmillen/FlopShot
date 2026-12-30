"""The tee watcher flow with the simulated controller (protocol 3), the test cameras with the
tee scene, the core with its threads and the real storage writer (issues #53 and #54).

The detector is a fake (tests/tee_fake.py): the real one is written by another agent.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from integration_rig import Events, session_folder, start_app
from tee_fake import FakeTeeWatcher

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp
from flopshot.link.linklog import SENT, read_link_log
from flopshot.runner.simulate import TEE_BALL, SimSetup, make_sim_setup
from flopshot.sim.controller import SimController
from flopshot.storage.labels import AUTO
from flopshot.storage.model import tee_of
from flopshot.storage.reader import read_session, read_shot
from flopshot.teewatch.types import TeeWatchConfig, TeeZone

ZONES = {c: TeeZone(x, y, 60.0) for c, (x, y) in TEE_BALL.items()}
#: The five tee watcher settings of the session (trigger mode, watch flashes) in the order of
#: the contract (capture-app-design.md, section 7.3, rule 3).
TEE_ON_SETS = [
    "set watch_flash_div 2",
    "set watch_hz 19",
    "set watch_flash_width_us 12",
    "set ball_gate 1",
    "set ball_hold_s 120",
]


def _config() -> TeeWatchConfig:
    return TeeWatchConfig(zones=dict(ZONES))  # type: ignore[arg-type]


def _start(tmp_path: Path, s: SimSetup) -> tuple[CaptureApp, Events, list[FakeTeeWatcher]]:
    watchers: list[FakeTeeWatcher] = []

    def factory() -> FakeTeeWatcher:
        w = FakeTeeWatcher()
        watchers.append(w)
        return w

    app, events = start_app(tmp_path, s, tee_factory=factory)
    app.command(cmd.SetTeeWatch(True, _config()))
    events.wait(out.TeeEvent, pred=lambda e: e.enabled)
    return app, events, watchers


def _gate(state: str | None) -> Any:
    return lambda e: e.gate == state


def _sent(app: CaptureApp) -> list[str]:
    folder = app.session.folder if app.session is not None else None
    assert folder is not None
    return [
        ln.line.split(" ", 1)[1]
        for ln in read_link_log(folder / "link.log")
        if ln.direction == SENT and ln.line.startswith("@")
    ]


def _sent_without_clock(app: CaptureApp) -> list[str]:
    """The sent lines without "clock": the link client sends it from its own thread at any
    time."""
    return [c for c in _sent(app) if c != "clock" and not c.startswith("clock ")]


def _wait(cond: Any, timeout: float = 10.0, what: str = "condition") -> None:
    deadline = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < deadline, f"timed out: {what}"
        time.sleep(0.02)


def _watch_frames_never_late(monkeypatch: pytest.MonkeyPatch) -> None:
    """The simulated controller makes each watch frame of its schedule, also when its thread
    runs late.

    The simulator skips a watch frame that it makes more than a quarter period late, as the
    firmware does (``SimController._watch_step``). The lateness of the firmware comes from the
    firmware; the lateness of the simulator comes from a busy test computer. On a busy
    computer the simulator thread can be late for several periods (issue #293: 0.26 s, 5
    periods). If it is late in the first 0.5 s of watch frames after a shot
    (``GONE_FRAMES_S``), the gone check gets no lit frame and its correct result is
    "unknown" ("No usable frame"), not "gone" or "still_there". With this patch each frame of
    the schedule comes, with its schedule time: the result depends only on the scene."""
    step = SimController._watch_step

    def each_frame(self: SimController, now: int) -> None:
        w = self._watch
        while True:
            i = w["i"]
            due = w["start_us"] + i * w["period_us"]
            if due >= now:
                break
            step(self, due)  # the frame at its own time: not late
            if w["i"] == i:
                # The step made no frame (for example a frame that ``watch_late_us`` makes
                # late by less than a quarter period): the step at ``now`` below makes it.
                break
        step(self, now)

    monkeypatch.setattr(SimController, "_watch_step", each_frame)


def test_watch_gate_shot_gone_and_auto_false_trigger(
    tmp_path: Path, tee_sim_setup: SimSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = tee_sim_setup
    sim = s.server.controller
    assert s.scenes is not None
    _watch_frames_never_late(monkeypatch)
    app, events, watchers = _start(tmp_path, s)
    try:
        app.command(cmd.Ready())
        _wait(lambda: sim.armed, what="armed")
        # The link.log writer has its own thread (flopshot.link.linklog): the simulator can
        # get a line before the line is in the file. Wait for the line in the file.
        _wait(lambda: any(c.startswith("ready") for c in _sent(app)), what="ready in link.log")
        sent = _sent_without_clock(app)
        first_arm = next(i for i, c in enumerate(sent) if c.startswith("ready"))
        # The arm job sends the five settings in the order of the contract directly before
        # its arm command (capture-app-design.md, section 7.3, rule 3): they are the last
        # five lines before the first "ready". The settings in IDLE can send the same five
        # lines before the arm job: the check below (no "set" after the arm command) is also
        # necessary to find an arm job that sends its settings after its arm command.
        assert sent[first_arm - 5 : first_arm] == TEE_ON_SETS, sent[: first_arm + 1]
        # Watch frames, the ball still for 1 s: ball present, the gate opens.
        events.wait(out.TeeEvent, pred=lambda e: e.watch)
        events.wait(out.TeeEvent, pred=_gate("open"), timeout=10)
        assert sim.gate_open and not sim.watch_on
        _wait(lambda: "ball present" in _sent(app), what="ball present in link.log")
        # No setting while the strobe is armed (the firmware changes them only in IDLE): no
        # "set" between the arm command and "ball present".
        sent = _sent_without_clock(app)
        armed = sent[first_arm : sent.index("ball present")]
        assert not [c for c in armed if c.startswith("set ")], armed
        w = watchers[0]
        assert w.count("reset") >= 1
        lit = [c[3] for c in w.feeds("a")]
        assert True in lit and False in lit  # lit and unlit watch frames
        # Shot 1: the ball leaves the tee.
        assert sim.inject_shot("radar")
        time.sleep(0.06)
        s.scenes["a"].remove()
        s.scenes["b"].remove()
        events.wait(out.RecordCompleted, pred=lambda e: e.kind == "shot")
        # The watch frames again after the lock-out; the check finds no ball.
        events.wait(
            out.LabelsChanged,
            pred=lambda e: e.labels.tee is not None and e.labels.tee.gone == "gone",
            timeout=10,
        )
        assert sim.watch_on
        # Shot 2: the ball comes back and stays on the tee (a practice swing).
        # Count the gate events before the ball comes back: on a busy computer the gate can
        # open before this thread counts them.
        n_open = len(events.of(out.TeeEvent, _gate("open")))
        s.scenes["a"].place(*TEE_BALL["a"])
        s.scenes["b"].place(*TEE_BALL["b"])
        events.wait(out.TeeEvent, n_open + 1, pred=_gate("open"), timeout=10)
        assert sim.inject_shot("radar")
        events.wait(out.RecordCompleted, 2, pred=lambda e: e.kind == "shot")
        changed = events.wait(
            out.LabelsChanged,
            pred=lambda e: e.labels.tee is not None and e.labels.tee.gone == "still_there",
            timeout=10,
        )[0]
        assert changed.labels.false_trigger
        assert changed.labels.history[-1].source == AUTO
        # Ctrl+Z undoes the automatic report.
        app.command(cmd.UndoLabel())
        events.wait(
            out.LabelsChanged,
            pred=lambda e: e.number == changed.number and not e.labels.false_trigger,
        )
    finally:
        app.command(cmd.Stop())
        time.sleep(0.3)
        app.end()
    data = read_session(session_folder(tmp_path))
    assert data.orphans == []  # watch frames never become orphan frames
    records = [read_shot(r.path) for r in data.records if r.kind == "shot"]
    assert len(records) == 2
    for rec in records:
        assert rec.tee is not None and rec.tee.gate == "open" and rec.tee.lit is True
        assert rec.tee.gone is None  # shot.json: written before the check
        assert rec.tee.still_s is not None and rec.tee.still_s >= 1.0
        assert len(rec.cameras["a"].frames) == 1  # no watch frame in the shot record
    assert tee_of(records[0]).gone == "gone"  # type: ignore[union-attr]
    second = tee_of(records[1])
    assert second is not None and second.gone == "still_there"
    assert not records[1].labels.false_trigger  # undone
    assert [h.source for h in records[1].labels.history][-2:] == [AUTO, "key"]
    reports = [e for e in data.events if e["type"] == "report"]
    assert reports and reports[0].get("source") == AUTO


def test_gated_trigger_while_watching(tmp_path: Path, tee_sim_setup: SimSetup) -> None:
    s = tee_sim_setup
    sim = s.server.controller
    assert s.scenes is not None
    for scene in s.scenes.values():
        scene.remove()  # no ball: the gate stays closed
    app, events, _ = _start(tmp_path, s)
    try:
        app.command(cmd.Ready())
        events.wait(out.TeeEvent, pred=lambda e: e.watch and e.gate == "closed")
        assert not sim.inject_shot("radar")  # gated: no shot
        assert sim.gated_triggers == 1
        time.sleep(1.2)
        assert not events.of(out.RecordCompleted)
        assert not events.of(out.ShotStarted)
        assert sim.watch_on and not sim.gate_open
        assert "ball present" not in _sent(app)
    finally:
        app.command(cmd.Stop())
        time.sleep(0.3)
        app.end()
    data = read_session(session_folder(tmp_path))
    assert data.records == [] and data.orphans == []


def test_protocol_2_firmware_tee_watcher_off(tmp_path: Path) -> None:
    s = make_sim_setup(seed=19, tee_scene=True, proto=2)
    try:
        app, events = start_app(tmp_path, s, tee_factory=FakeTeeWatcher)
        try:
            app.command(cmd.SetTeeWatch(True, _config()))
            event = events.wait(out.TeeEvent, pred=lambda e: "older than 0.5.0" in e.reason)[-1]
            assert not event.enabled
            assert event.reason == "The controller firmware is older than 0.5.0"
            app.command(cmd.Ready())
            _wait(lambda: s.server.controller.armed, what="armed")
            time.sleep(0.5)
            sent = _sent(app)
            assert not [c for c in sent if c.startswith("set ") or c.startswith("ball")]
        finally:
            app.command(cmd.Stop())
            time.sleep(0.3)
            app.end()
    finally:
        s.close()


def test_health_check_problem_when_the_flash_does_not_light(
    tmp_path: Path, tee_sim_setup: SimSetup
) -> None:
    s = tee_sim_setup
    assert s.scenes is not None
    for scene in s.scenes.values():
        scene.flash_lights = False  # the watch flashes do not light the scene
    app, events, _ = _start(tmp_path, s)
    try:
        # Each session sends one stop at its start, before Ready. Count the stops when that
        # stop is in link.log (the writer thread writes the file a short time after the send).
        _wait(lambda: "stop" in _sent(app), what="the stop of the session start in link.log")
        stops = _sent(app).count("stop")
        app.command(cmd.Ready())
        problem = events.wait(out.TeeWatchProblem, timeout=10)[0]
        assert "Watch flash not seen" in problem.text and problem.kind == "flash_not_seen"
        events.wait(out.TeeEvent, pred=lambda e: e.flash_ok is False)
        # The problem sends one more stop.
        _wait(lambda: _sent(app).count("stop") > stops, what="the stop of the problem in link.log")
        _wait(lambda: not s.server.controller.armed, what="disarmed")
        events.wait(out.ArmState, pred=lambda e: e.state == "stopped")
        events.wait(out.ArmState, pred=lambda e: e.state == "idle" and e.can_arm)
        assert "ball present" not in _sent(app)
        assert _sent(app).count("stop") == stops + 1
        assert not events.of(out.FaultRaised)  # no fault window (issue #560)
        assert "Watch flash not seen" in events.of(out.TeeEvent)[-1].reason
        # R arms again, with no acknowledgement. The strobe is still dark: stopped again.
        app.command(cmd.Ready())
        _wait(lambda: s.server.controller.armed, what="armed again")
        _wait(lambda: len(events.of(out.TeeWatchProblem)) == 2, what="the second problem")
        _wait(lambda: not s.server.controller.armed, what="disarmed again")
        assert _sent(app).count("stop") == stops + 2 and not events.of(out.FaultRaised)
    finally:
        app.end()


def test_stop_during_the_ball_present_wait(tmp_path: Path, tee_sim_setup: SimSetup) -> None:
    s = tee_sim_setup
    sim = s.server.controller
    s.server.faults.ack_delay_s["ball"] = 1.0  # the firmware waits before the ack
    app, events, _ = _start(tmp_path, s)
    try:
        app.command(cmd.Ready())
        _wait(lambda: "ball present" in _sent(app), what="ball present sent")
        app.command(cmd.Stop())
        # The stop goes at once: it does not wait for the ack of ball present.
        _wait(lambda: "stop" in _sent(app)[_sent(app).index("ball present") :], timeout=0.8)
        events.wait(out.ArmState, pred=lambda e: e.state == "idle" and not e.unconfirmed)
        _wait(lambda: not sim.armed and not sim.gate_open, what="disarmed")
        time.sleep(0.5)
        last = events.of(out.TeeEvent)[-1]
        assert last.gate is None and not last.watch
    finally:
        app.end()
