"""A ``stop`` or a ``disarm`` during a shot of the simulated controller (issue #167).

The simulator copies firmware 0.6.0 (``flopshot.sim.records``, module text; shot.c
``run_shot`` and the task loop, strobe.c ``strobe_disarm`` and ``strobe_flash``):

- (a) before the first flash: no flash fires; (b) between two flashes, (c) during a flash:
  all flashes fire (the sequence holds the strobe mutex); (d) after the last flash: all
  flashes fired.
- ``stop``: the record ends at the stop (``aborted``), at the end of the sequence if the stop
  came during it; then ``state`` idle. ``disarm``: the record is complete and comes at its
  time, then ``state`` idle without a lock-out.

The tests set the clock of the simulator (``FakeClock``) and call ``_tick`` themselves: no
thread of the controller, no sleep. Each case is for a normal simulated shot and for a played
shot of a synthetic session.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from flopshot.link.protocol import decode_s24le_b64
from flopshot.sim.controller import (
    REASON_DISARM,
    REASON_STOP,
    REASON_STOP_SHOT,
    SimController,
)
from flopshot.sim.output import SimFaults
from flopshot.sim.play import PlayedImages, SessionPlayer, load_source
from flopshot.sim.radar import BLOCK, sample_index
from flopshot.sim.records import NOT_ARMED, SPIN_US, TAIL_US, plan_flashes
from flopshot.synth.cli import main as synth_main


class FakeClock:
    """The ``SimClock`` interface with a time that the test sets."""

    def __init__(self, us: int = 2_000_000) -> None:
        self.us = us

    def now_us(self) -> int:
        return self.us

    def restart(self) -> None:
        self.us = 250_000

    def to_perf_ns(self, controller_us: int) -> int:
        return controller_us * 1000

    def from_perf_ns(self, perf_ns: int) -> int:
        return perf_ns // 1000


class Lines:
    """The ``SimOutput`` interface: keeps the lines."""

    def __init__(self) -> None:
        self.faults = SimFaults()
        self.lines: list[str] = []

    def send(self, line: str, kind: str) -> None:
        self.lines.append(line)

    def send_dump(self, line: str, kind: str, cancel: Callable[[], bool]) -> bool:
        self.lines.append(line)
        return True

    def clear(self) -> None:
        self.lines.clear()

    def records(self) -> list[dict[str, Any]]:
        return [json.loads(ln[1:]) for ln in self.lines if ln.startswith("@")]

    def take(self) -> list[dict[str, Any]]:
        got = self.records()
        self.lines.clear()
        return got


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The ``ci`` session of the set full-driver at 0.6 m (two shots)."""
    out_dir = tmp_path_factory.mktemp("sets")
    args = ["sets", str(out_dir), "--size", "ci", "--set", "full-driver", "--distance", "0.6"]
    assert synth_main(args) == 0
    (folder,) = (out_dir / "default" / "full-driver" / "0.60m").iterdir()
    return folder


class Rig:
    """A simulated controller with a test clock, armed, without its thread."""

    def __init__(self, player: SessionPlayer | None = None) -> None:
        self.out = Lines()
        self.clock = FakeClock()
        self.ctl = SimController(self.out, seed=5, player=player)  # type: ignore[arg-type]
        self.ctl.clock = self.clock  # type: ignore[assignment]
        if player is not None:
            player.attach(self.clock)
        self.player = player
        self.ctl.test_ready()
        self.out.take()

    def at(self, us: int) -> None:
        """Move the clock to ``us`` and run the sequencer."""
        assert us >= self.clock.us
        self.clock.us = us
        self.ctl._tick()

    def run_to(self, us: int, step: int = 1000) -> None:
        t = self.clock.us
        while t < us:
            t = min(us, t + step)
            self.at(t)

    def shot(self) -> tuple[int, list[int], int]:
        """``trig`` now: the trigger time, the planned flash times and the width."""
        self.ctl.handle_line("trig")
        run = self.ctl._shot
        assert run is not None and self.ctl.seq == "shot"
        self.out.take()  # the ack
        if run.played is not None:
            head = run.played.records[0]
            return run.played.trigger_us, list(head["flash_us"]), int(head["flash"]["width_us"])
        plan = plan_flashes(run, cameras=True)
        return run.trigger_us, list(plan.flash_us), int(run.settings["flash_width_us"])

    def send_at(self) -> int:
        run = self.ctl._shot
        assert run is not None
        return run.send_at_us


def _shot_lines(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in records if r["t"] in ("shot", "radar", "shot_det", "shot_end")]


def _check_lines(lines: list[dict[str, Any]]) -> dict[str, Any]:
    """The lines of one shot agree with each other (controller link 4 and 7.7)."""
    head, end = lines[0], lines[-1]
    assert head["t"] == "shot" and end["t"] == "shot_end"
    radar = [r for r in lines if r["t"] == "radar"]
    det = [r for r in lines if r["t"] == "shot_det"]
    assert end["chunks"] == head["radar"]["chunks"] == len(radar)
    assert end["det_chunks"] == head["radar"]["det_chunks"] == len(det)
    assert [r["seq"] for r in det] == list(range(len(det)))
    assert all(r["of"] == len(det) for r in det)
    assert sum(r["n"] for r in radar) == head["radar"]["n"]
    zeros = 0
    for r in radar:
        q, i = decode_s24le_b64(r["q"]), decode_s24le_b64(r["i"])
        zeros += int(np.count_nonzero((q == 0) & (i == 0)))
    assert zeros >= head["radar"]["missing"]
    assert head["frame_flash_us"] == [head["flash_us"]]
    return head


def _det_count(lines: list[dict[str, Any]]) -> int:
    return sum(len(r["v"]) for r in lines if r["t"] == "shot_det")


# ---------------------------------------------------------------- the cases (a) to (d)

#: name: (time of the halt relative to the planned flashes, all flashes fire)
CASES: dict[str, tuple[Callable[[list[int], int], int], bool]] = {
    "a_before_the_busy_wait": (lambda f, w: f[0] - SPIN_US - 1, False),
    "a_in_the_busy_wait": (lambda f, w: f[0] - 1, False),
    "start_of_the_first_flash": (lambda f, w: f[0], True),
    "b_between_two_flashes": (lambda f, w: f[0] + w + 700, True),
    "c_during_a_flash": (lambda f, w: f[1] + w // 2, True),
    "d_after_the_last_flash": (lambda f, w: f[-1] + w + 2000, True),
}


def _reference(make: Callable[[], Rig]) -> list[dict[str, Any]]:
    """The lines of the same shot without a halt."""
    rig = make()
    rig.shot()
    rig.run_to(rig.send_at() + 1000)
    return _shot_lines(rig.out.take())


def _stop_case(make: Callable[[], Rig], case: str) -> None:
    when, fired = CASES[case]
    ref = _reference(make)
    rig = make()
    trigger, flashes, width = rig.shot()
    assert ref[0]["flash_us"] == flashes and len(flashes) >= 2
    t_stop = when(flashes, width)
    assert t_stop > trigger
    rig.run_to(t_stop)
    rig.ctl.handle_line("stop")
    ack = rig.out.take()
    assert ack == []  # a plain line: the ack is console text, no record yet
    assert rig.out.lines == []
    seq_end = flashes[-1] + width + TAIL_US
    cut = max(t_stop, seq_end) if fired else t_stop
    # The records come after the stop (some ms), never before the end of the sequence.
    if cut > t_stop:
        rig.at(cut - 1)
        assert _shot_lines(rig.out.take()) == []
    rig.run_to(cut + 20_000)
    records = rig.out.take()
    lines = _shot_lines(records)
    head = _check_lines(lines)
    assert head["flags"]["aborted"] is True
    assert head["flash_us"] == (flashes if fired else [])
    if fired:
        assert head["flash_error"] is None
    elif t_stop >= flashes[0] - SPIN_US:
        assert head["flash_error"] == NOT_ARMED  # the busy wait does not see the stop
    else:
        assert head["flash_error"] is None
    assert head["flash"] == ref[0]["flash"]
    # The record ends at the cut: no edge, microphone edge or radar block after it.
    for name in ("shutter_a", "shutter_b"):
        sh = head[name]
        assert all(t <= cut for t in sh["edge_us"]) and sh["edges"] == len(sh["edge_us"])
        full = ref[0][name]
        assert sh["edge_us"] == [t for t in full["edge_us"] if t <= cut]
        assert sh["close_us"] == (full["close_us"] if full["close_us"] <= cut else None)
    closed = all(head[n]["close_us"] is not None for n in ("shutter_a", "shutter_b"))
    assert head["flags"]["flashes_in_exposure"] is (fired and closed)
    ref_mic = ref[0]["mic_us"]
    assert head["mic_us"] == (ref_mic if ref_mic is not None and ref_mic <= cut else None)
    assert head["flags"]["mic_seen"] is (head["mic_us"] is not None)
    avail = sample_index(cut) // BLOCK * BLOCK
    first = sample_index(head["radar"]["first_us"])
    assert head["radar"]["n"] == ref[0]["radar"]["n"]  # the window keeps its length
    assert head["radar"]["missing"] == max(0, first + head["radar"]["n"] - avail)
    assert head["radar"]["missing"] > 0
    assert _det_count(lines) < _det_count(ref)
    # Then state idle, and the sequencer is IDLE.
    state = [r for r in records if r["t"] == "state"]
    assert state[-1]["state"] == "idle" and state[-1]["reason"] == REASON_STOP_SHOT
    assert records.index(state[-1]) > records.index(lines[-1])
    assert rig.ctl.seq == "idle" and not rig.ctl.armed


def _disarm_case(make: Callable[[], Rig], case: str) -> None:
    when, fired = CASES[case]
    ref = _reference(make)
    rig = make()
    trigger, flashes, width = rig.shot()
    t = when(flashes, width)
    rig.run_to(t)
    rig.ctl.handle_line("disarm")
    rig.out.take()
    # The shot continues: a 'ready' now is an extension of a disarmed strobe: refused.
    rig.ctl.handle_line("@1 ready 30")
    (ack,) = rig.out.take()
    assert ack["ok"] is False and ack["text"] == f"Refused: {NOT_ARMED}"
    send_at = rig.send_at()
    rig.at(send_at - 1)
    assert _shot_lines(rig.out.take()) == []  # the record comes at its usual time
    rig.at(send_at)
    records = rig.out.take()
    lines = _shot_lines(records)
    head = _check_lines(lines)
    assert head["flags"]["aborted"] is False
    if fired:
        assert lines == ref  # the same record as without the disarm
    else:
        assert head["flash_us"] == [] and head["flash_error"] == NOT_ARMED
        assert head["flags"]["flashes_in_exposure"] is False
        rest = {k: v for k, v in head.items() if k not in ("flash_us", "frame_flash_us", "flags")}
        want = {k: v for k, v in ref[0].items() if k not in ("flash_us", "frame_flash_us", "flags")}
        assert {**rest, "flash_error": None} == {**want, "flash_error": None}
        assert head["radar"]["missing"] == 0 and lines[1:] == ref[1:]
    state = [r for r in records if r["t"] == "state"]
    assert state[-1]["state"] == "idle" and state[-1]["reason"] == REASON_DISARM
    assert rig.ctl.seq == "idle" and not rig.ctl.armed  # no lock-out


@pytest.mark.parametrize("case", list(CASES))
def test_stop_during_a_normal_simulated_shot(case: str) -> None:
    _stop_case(Rig, case)


@pytest.mark.parametrize("case", list(CASES))
def test_disarm_during_a_normal_simulated_shot(case: str) -> None:
    _disarm_case(Rig, case)


@pytest.mark.parametrize("case", list(CASES))
def test_stop_during_a_played_shot(source: Path, case: str) -> None:
    src = load_source(source)
    _stop_case(lambda: Rig(SessionPlayer(src, every_s=1.0, watch=False)), case)


@pytest.mark.parametrize("case", list(CASES))
def test_disarm_during_a_played_shot(source: Path, case: str) -> None:
    src = load_source(source)
    _disarm_case(lambda: Rig(SessionPlayer(src, every_s=1.0, watch=False)), case)


def test_a_stop_after_a_disarm_ends_the_shot_and_keeps_the_disarm_time() -> None:
    """Firmware: the disarm before the first flash gives no flash; the stop then ends the
    wait before strobe_flash(): flash_error stays null."""
    rig = Rig()
    trigger, flashes, _ = rig.shot()
    assert flashes[0] - SPIN_US > trigger + 60
    rig.at(trigger + 20)
    rig.ctl.handle_line("disarm")
    rig.at(trigger + 60)  # before the busy wait of the last SPIN_US
    rig.ctl.handle_line("stop")
    rig.run_to(flashes[0] + 20_000)
    records = rig.out.take()
    head = _check_lines(_shot_lines(records))
    assert head["flash_us"] == [] and head["flash_error"] is None
    assert head["flags"]["aborted"] is True
    assert [r for r in records if r["t"] == "state"][-1]["reason"] == REASON_STOP_SHOT


def test_a_stop_in_the_lockout_is_not_during_a_shot() -> None:
    rig = Rig()
    rig.shot()
    rig.run_to(rig.send_at() + 1000)
    head = _check_lines(_shot_lines(rig.out.take()))
    assert head["flags"]["aborted"] is False and rig.ctl.seq == "lockout"
    rig.ctl.handle_line("stop")
    rig.run_to(rig.clock.us + 20_000)
    records = rig.out.take()
    assert _shot_lines(records) == []
    assert [r for r in records if r["t"] == "state"][-1]["reason"] == REASON_STOP


# ---------------------------------------------------------------- the played session


def test_the_frame_and_the_truth_of_a_played_shot_after_a_stop(source: Path) -> None:
    src = load_source(source)
    player = SessionPlayer(src, every_s=1.0, watch=False)
    rig = Rig(player)
    cams = {c: PlayedImages(player, c) for c in ("a", "b")}
    # Shot 1: a stop before the first flash. No flash: a dark frame and no truth.
    _, flashes, _ = rig.shot()
    rig.at(flashes[0] - SPIN_US - 100)
    rig.ctl.handle_line("stop")
    for c, cam in cams.items():
        img, enc, w, h = cam.image_for(0, 0, "shot")
        stored = src.records[0].images[c]
        assert (w, h) == (stored[2], stored[3]) and enc == "png-gray8"
        assert isinstance(img, np.ndarray) and img.shape == (h, w) and not img.any()
    rig.run_to(flashes[0] + 20_000)
    shot1 = player.played_shot(1)
    assert shot1 is not None and shot1.halt is not None and not shot1.flashes_fired
    assert shot1.truth_for(1, "new", src.session_id) is None
    assert player.sent == 1 and player.history[0] is shot1
    # A new arm: the player continues with the next record (the ball was hit).
    rig.ctl.test_ready()
    rig.out.take()
    _, flashes, width = rig.shot()
    assert rig.ctl._shot is not None and rig.ctl._shot.played.source.number == 2
    rig.at(flashes[1] + 1)  # (c): during the second flash
    rig.ctl.handle_line("stop")
    for c, cam in cams.items():
        assert cam.image_for(1, 0, "shot") == src.records[1].images[c]  # the stored image
    rig.run_to(flashes[-1] + 30_000)
    lines = _shot_lines(rig.out.take())
    assert _check_lines(lines)["flash_us"] == flashes
    shot2 = player.played_shot(2)
    assert shot2 is not None and shot2.flashes_fired
    truth = shot2.truth_for(2, "new", src.session_id)
    assert truth is not None
    assert truth["played"]["halt"] == {"disarm_us": flashes[1] + 1, "stop_us": flashes[1] + 1}
    assert truth["times"]["flash_us"] == flashes
    assert player.sent == 2 and player.done.is_set() and player.finished


def test_the_truth_of_a_played_shot_after_a_disarm(source: Path) -> None:
    src = load_source(source)
    player = SessionPlayer(src, every_s=1.0, watch=False)
    rig = Rig(player)
    _, flashes, _ = rig.shot()
    rig.at(flashes[-1] + 100)
    rig.ctl.handle_line("disarm")
    rig.at(rig.send_at())
    shot = player.played_shot(1)
    assert shot is not None
    truth = shot.truth_for(1, "new", src.session_id)
    assert truth is not None
    assert truth["played"]["halt"] == {"disarm_us": flashes[-1] + 100, "stop_us": None}
    assert truth["played"]["offset_us"] == shot.offset_us


# ---------------------------------------------------------------- the app records what it gets


def test_the_app_records_a_played_shot_without_flashes_and_plays_the_next_record(
    source: Path, tmp_path: Path
) -> None:
    """A ``stop`` at the camera trigger of the first played shot (case a): the app records
    the shot with the verdict that the checks give (capture app design section 13: no flash,
    no complete radar window), the record has a dark frame and no ``truth.json``. After a new
    arm the player plays record 2, with its truth."""
    import time

    from integration_rig import Events, session_folder

    from flopshot.core import outputs as out
    from flopshot.core.app import CaptureApp, SessionParams
    from flopshot.link.transport import TcpTransport
    from flopshot.runner import simulate
    from flopshot.runner.play import TruthWriter, played_params
    from flopshot.storage.reader import load_frame_image, read_session, read_shot
    from flopshot.synth.truth import read_truth

    player = SessionPlayer(load_source(source), every_s=0.5, watch=False)
    s = simulate.make_sim_setup(seed=3, player=player)
    ctl = s.server.controller
    hook = ctl.on_camera_trigger
    assert hook is not None
    stops: list[int] = []

    def trigger_then_stop(camera_us: int) -> None:
        hook(camera_us)
        if not stops:  # the first shot only: a stop at its camera trigger
            stops.append(camera_us)
            ctl.handle_line("stop")

    ctl.on_camera_trigger = trigger_then_stop
    events = Events()
    writer = TruthWriter(player)
    params = SessionParams("stop", tmp_path, players=["Synth"], club="DR")
    app = CaptureApp(
        played_params(params, player),
        TcpTransport("127.0.0.1", s.server.port),
        s.cameras,  # type: ignore[arg-type]
        listeners=[events, writer],
        link_options={"reconnect_s": 0.2},
    )
    writer.bind(app)
    try:
        app.start()
        events.wait(out.LinkStatus, pred=lambda e: e.ready)
        events.wait(out.ArmState, pred=lambda e: e.state != "stopped" and not e.unconfirmed)
        events.wait(out.CameraStatus, 2, pred=lambda e: e.connected)
        ctl.test_ready()
        (rec1,) = events.wait(out.RecordCompleted, 1, timeout=15.0)
        assert rec1.kind == "shot" and rec1.verdict == "fail"
        assert {"flash_count", "flashes_in_exposure", "radar_data"} <= set(rec1.failed)
        assert "frame_a" not in rec1.failed and "frame_b" not in rec1.failed
        deadline = time.monotonic() + 10
        while ctl.seq != "idle" and time.monotonic() < deadline:
            time.sleep(0.02)
        assert ctl.seq == "idle" and player.sent == 1
        ctl.test_ready()  # a new arm (simulator only: no arm command of the app)
        recs = events.wait(out.RecordCompleted, 2, timeout=15.0)
        assert recs[1].verdict == "pass", recs[1].failed
    finally:
        app.end()
        s.close()
    assert writer.no_truth == [1] and writer.queued == [2]
    data = read_session(session_folder(tmp_path))
    r1, r2 = data.records
    assert not (r1.path / "truth.json").exists()
    head = json.loads((r1.path / "link.txt").read_text(encoding="utf-8").splitlines()[0][1:])
    assert head["flags"]["aborted"] is True and head["flash_us"] == []
    shot1 = read_shot(r1.path)
    for c in ("a", "b"):
        img = load_frame_image(r1.path, shot1.cameras[c].frames[0])
        assert isinstance(img, np.ndarray) and not img.any()  # no flash: dark
    truth2 = read_truth(r2.path)
    assert truth2["played"]["record"] == 2 and "halt" not in truth2["played"]
