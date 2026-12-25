"""A halt during a shot of the simulated controller (issue #167): ``stop``, ``disarm``, a fault
and the end of the arm time.

Each test gives the result of firmware 0.6.0 with the source line (``software/firmware/main``)
in its comment: the expected values come from the firmware rules and from the times of the
record (shutter edges, flash times), not from the constants of the simulator model.

The tests set the clock of the simulator (``FakeClock``) and run its steps themselves
(``SimController._step``): no thread of the controller, no sleep. The cases are for a normal
simulated shot and for a played shot of a synthetic session.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from flopshot.link.protocol import decode_s24le_b64
from flopshot.sim import controller
from flopshot.sim.controller import REASON_STOP, STOP_RECORDS_DELAY_S, SimController
from flopshot.sim.output import SimFaults
from flopshot.sim.play import PlayedImages, SessionPlayer, load_source
from flopshot.sim.radar import BLOCK, sample_index
from flopshot.sim.records import shot_head
from flopshot.sim.server import SimServer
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
    (folder,) = (out_dir / "study" / "full-driver" / "0.60m").iterdir()
    return folder


# Firmware texts (the source of 0.6.0).
NOT_ARMED = "The strobe is not armed."  # strobe.c 366
FAULT_LATCHED = "A fault is latched, so restart the controller."  # strobe.c 364
ARM_ENDED = "The arm time ended, so the strobe is now disarmed."  # strobe.c 371
STOP_IN_SHOT = "The command 'stop' was given during a shot."  # shot.c 1120
STOP_REASON = "The command 'stop' was given."  # shot.c 1152
DISARM_REASON = "The strobe is disarmed (the arm time ended, or a disarm occurred)."  # 754
FAULT_TEXT = "FAULT: test fault. The strobe is disarmed."


class Rig:
    """A simulated controller with a test clock, armed, without its thread."""

    def __init__(
        self,
        player: SessionPlayer | None = None,
        settings: dict[str, Any] | None = None,
        *,
        stop_shot_before_ack: bool = False,
        stop_records_delay_s: float = STOP_RECORDS_DELAY_S,
        faults: SimFaults | None = None,
    ) -> None:
        self.out = Lines()
        if faults is not None:
            self.out.faults = faults
        self.clock = FakeClock()
        self.ctl = SimController(
            self.out,  # type: ignore[arg-type]
            seed=5,
            player=player,
            stop_shot_before_ack=stop_shot_before_ack,
            stop_records_delay_s=stop_records_delay_s,
        )
        self.ctl.clock = self.clock  # type: ignore[assignment]
        self.ctl.settings.update(settings or {})
        if player is not None:
            player.attach(self.clock)
        self.player = player
        self.ctl.test_ready()
        self.out.take()

    def at(self, us: int) -> None:
        """Move the clock to ``us`` and run one step of the controller."""
        assert us >= self.clock.us
        self.clock.us = us
        self.ctl._step()

    def run_to(self, us: int, step: int = 1000) -> None:
        t = self.clock.us
        while t < us:
            t = min(us, t + step)
            self.at(t)

    def shot(self) -> dict[str, Any]:
        """``trig`` now; the ``shot`` record of the shot without a halt."""
        self.ctl.handle_line("trig")
        run = self.ctl._shot
        assert run is not None and self.ctl.seq == "shot"
        self.out.take()  # the ack
        if run.played is not None:
            return dict(run.played.records[0])
        return shot_head(run, cameras=True)

    def send_at(self) -> int:
        run = self.ctl._shot
        assert run is not None
        return run.send_at_us


def _shot_lines(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in records if r["t"] in ("shot", "radar", "shot_det", "shot_end")]


def _states(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in records if r["t"] == "state"]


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
    # link_fmt.c 225-226: the flags come from the open edges of the record.
    for c in ("a", "b"):
        seen = head[f"shutter_{c}"]["open_us"] is not None
        assert head["flags"][f"shutter_{c}_seen"] is seen
    assert head["flags"]["mic_seen"] is (head["mic_us"] is not None)
    return head


def _det_count(lines: list[dict[str, Any]]) -> int:
    return sum(len(r["v"]) for r in lines if r["t"] == "shot_det")


def _both_open(h: dict[str, Any]) -> int:
    return max(h["shutter_a"]["open_us"], h["shutter_b"]["open_us"])


def _seq_end(h: dict[str, Any]) -> int:
    # strobe.c 675-692: the sequence ends after the last pulse and its tail (0.1 us ticks).
    return h["flash_us"][-1] + h["flash"]["width_us"] + 1


# ---------------------------------------------------------------- the cases

#: name: (time of the stop from the record without a halt, all flashes fire, flash_error).
#: Default settings: camera_sync strobe (the flash waits for the two shutters).
STOP_CASES: dict[str, tuple[Callable[[dict[str, Any]], int], bool, str | None]] = {
    # shot.c 826-834: wait_all() ends at the stop: no flash, flash_error null, no time-out.
    "a_wait_for_the_shutters": (lambda h: _both_open(h) - 200, False, None),
    # shot.c 839-842, 233-249: after the shutters the flash is less than 3000 us away, so
    # wait_until_us() is a busy wait that does not see the stop; strobe_flash() refuses
    # (strobe.c 366: the stop disarmed the strobe first, shot.c 1340).
    "a_busy_wait": (lambda h: _both_open(h) + 5, False, NOT_ARMED),
    # strobe.c 643-653, 655-692: the sequence holds the lock; the disarm waits for it.
    "start_of_the_first_flash": (lambda h: h["flash_us"][0], True, None),
    "b_between_two_flashes": (
        lambda h: h["flash_us"][0] + h["flash"]["width_us"] + 700,
        True,
        None,
    ),
    "c_during_a_flash": (lambda h: h["flash_us"][1] + h["flash"]["width_us"] // 2, True, None),
    "d_after_the_last_flash": (lambda h: h["flash_us"][-1] + 2000, True, None),
}


def _reference(make: Callable[[], Rig]) -> list[dict[str, Any]]:
    """The lines of the same shot without a halt."""
    rig = make()
    rig.shot()
    rig.run_to(rig.send_at() + 1000)
    return _shot_lines(rig.out.take())


def _stop_case(make: Callable[[], Rig], case: str, *, stop_shot_before_ack: bool = False) -> None:
    when, fired, error = STOP_CASES[case]
    ref = _reference(make)
    rig = make()
    h = rig.shot()
    assert h["flash_us"] == ref[0]["flash_us"] and len(h["flash_us"]) >= 2
    t_stop = when(h)
    assert t_stop > h["camera_us"]
    rig.run_to(t_stop)
    rig.ctl.handle_line("@7 stop")
    in_sequence = h["flash_us"][0] <= t_stop < _seq_end(h)
    # A stop in the sequence: the console waits in strobe_disarm() (strobe.c 643-653) and the
    # COLLECT loop sees the stop after the sequence (shot.c 873).
    cut = max(t_stop, _seq_end(h)) if in_sequence else t_stop
    if in_sequence:
        assert rig.out.take() == []  # no ack before the end of the sequence
        rig.at(_seq_end(h) - 1)
        assert rig.out.take() == []
    rig.run_to(cut + 20_000)
    records = rig.out.take()
    acks = [r for r in records if r["t"] == "ack"]
    assert [a["req"] for a in acks] == [7] and acks[0]["ok"]
    lines = _shot_lines(records)
    head = _check_lines(lines)
    assert head["flags"]["aborted"] is True  # shot.c 873-875
    assert head["flash_us"] == (h["flash_us"] if fired else [])
    assert head["flash_error"] == error
    assert head["flags"]["shutter_timeout"] is False
    assert head["flash"] == ref[0]["flash"]
    # shot.c 885-897, 899: the record has only the edges and the microphone edge before the
    # end of COLLECT; flashes_in_exposure needs the close edges (shot_logic.c 13).
    for name in ("shutter_a", "shutter_b"):
        sh, full = head[name], ref[0][name]
        assert sh["edge_us"] == [t for t in full["edge_us"] if t <= cut]
        assert sh["edges"] == len(sh["edge_us"])
        assert sh["close_us"] == (full["close_us"] if full["close_us"] <= cut else None)
    closed = all(head[n]["close_us"] is not None for n in ("shutter_a", "shutter_b"))
    assert head["flags"]["flashes_in_exposure"] is (fired and closed)
    ref_mic = ref[0]["mic_us"]
    assert head["mic_us"] == (ref_mic if ref_mic is not None and ref_mic <= cut else None)
    # radar_ring.c 103-135: the window keeps its length, the samples after the newest whole
    # block are missing, and the detector values are those of whole blocks (94).
    avail = sample_index(cut) // BLOCK * BLOCK
    first = sample_index(head["radar"]["first_us"])
    assert head["radar"]["n"] == ref[0]["radar"]["n"]
    assert head["radar"]["missing"] == first + head["radar"]["n"] - avail > 0
    assert _det_count(lines) < _det_count(ref)
    # shot.c 1119-1121: state idle after the record.
    state = _states(records)[-1]
    assert state["state"] == "idle" and state["reason"] == STOP_IN_SHOT
    assert records.index(state) > records.index(lines[-1])
    if stop_shot_before_ack:
        assert records.index(lines[-1]) < records.index(state) < records.index(acks[0])
    else:
        assert records.index(acks[0]) < records.index(lines[0])
    assert rig.ctl.seq == "idle" and not rig.ctl.armed


@pytest.mark.parametrize("case", list(STOP_CASES))
def test_stop_during_a_normal_simulated_shot(case: str) -> None:
    _stop_case(Rig, case)


@pytest.mark.parametrize("case", list(STOP_CASES))
def test_stop_during_a_played_shot(source: Path, case: str) -> None:
    src = load_source(source)
    _stop_case(lambda: Rig(SessionPlayer(src, every_s=1.0, watch=False)), case)


def _stop_after_the_collection(make: Callable[[], Rig]) -> None:
    """shot.c 874: aborted is set only in the COLLECT loop. The loop ends when the radar block
    after the window end arrived (radar_post_ms 100: approximately trigger + 100 to 105 ms),
    so a stop at trigger + 120 ms (before the record time of the simulator) gives the complete
    record with aborted false. Then state idle "... during a shot." (shot.c 1119-1121)."""
    ref = _reference(make)
    rig = make()
    h = rig.shot()
    t_stop = h["trigger_us"] + 120_000
    assert t_stop < rig.send_at()
    rig.run_to(t_stop)
    rig.ctl.handle_line("stop")
    rig.run_to(t_stop + 20_000)
    records = rig.out.take()
    assert _shot_lines(records) == ref
    assert _states(records)[-1]["reason"] == STOP_IN_SHOT


def test_a_stop_after_the_collection_gives_the_complete_record() -> None:
    _stop_after_the_collection(Rig)


def test_a_stop_after_the_collection_of_a_played_shot(source: Path) -> None:
    src = load_source(source)
    _stop_after_the_collection(lambda: Rig(SessionPlayer(src, every_s=1.0, watch=False)))


@pytest.mark.parametrize(
    ("delay_us", "stop_before_flash_us", "error"),
    [
        # shot.c 821-822, 839-842: with camera_sync delay the wait starts at the camera
        # trigger. 2000 us is less than 3000 us: the whole wait is a busy wait (242).
        (2000, 1500, NOT_ARMED),
        # 10000 us: a blocking wait first (244-245), which ends at the stop: no flash_error.
        (10_000, 6000, None),
        # In the last 2000 us the wait is always a busy wait (SPIN_US, shot.c 64, 246-249).
        (10_000, 1500, NOT_ARMED),
    ],
)
def test_a_stop_before_the_flash_with_camera_sync_delay(
    delay_us: int, stop_before_flash_us: int, error: str | None
) -> None:
    rig = Rig(settings={"camera_sync": "delay", "camera_delay_us": delay_us})
    h = rig.shot()
    assert h["flash_us"][0] == h["camera_us"] + delay_us
    rig.run_to(h["flash_us"][0] - stop_before_flash_us)
    rig.ctl.handle_line("stop")
    rig.run_to(h["flash_us"][0] + 20_000)
    head = _check_lines(_shot_lines(rig.out.take()))
    assert head["flash_us"] == [] and head["flash_error"] == error
    assert head["flags"]["aborted"] is True


def test_a_stop_without_shutter_signals_ends_the_wait_without_a_timeout() -> None:
    """shot.c 826-834: no shutter signal and a stop before shutter_timeout_us: wait_all()
    ends at the stop, so shutter_timeout is false and flash_error is null. Without the stop
    the time-out text of 832 comes."""
    rig = Rig()
    rig.ctl.cameras = False
    rig.ctl.handle_line("trig")
    run = rig.ctl._shot
    assert run is not None
    camera_us = run.trigger_us + 31
    rig.out.take()
    rig.run_to(camera_us + 5000)
    rig.ctl.handle_line("stop")
    rig.run_to(camera_us + 30_000)
    head = _check_lines(_shot_lines(rig.out.take()))
    assert head["flags"]["shutter_timeout"] is False and head["flash_error"] is None
    assert head["flags"]["shutter_a_seen"] is False and head["flags"]["aborted"] is True
    rig2 = Rig()
    rig2.ctl.cameras = False
    rig2.ctl.handle_line("trig")
    rig2.run_to(rig2.send_at() + 1000)
    head2 = _check_lines(_shot_lines(rig2.out.take()))
    assert head2["flags"]["shutter_timeout"] is True
    assert head2["flash_error"] == (
        "The two shutters were not open within shutter_timeout_us. No flash was given."
    )


def test_the_shutter_flags_follow_the_edges_of_the_cut_record() -> None:
    """link_fmt.c 225-226: shutter_a_seen is open_us != null of the record. A stop before the
    open edges: no edge, the flags are false."""
    rig = Rig()
    h = rig.shot()
    rig.run_to(h["camera_us"] + 100)
    rig.ctl.handle_line("stop")
    rig.run_to(h["camera_us"] + 30_000)
    head = _check_lines(_shot_lines(rig.out.take()))
    for c in ("a", "b"):
        assert head[f"shutter_{c}"]["edges"] == 0
        assert head["flags"][f"shutter_{c}_seen"] is False


def test_a_stop_before_the_camera_trigger_of_a_played_shot(source: Path) -> None:
    """The played trigger is 0 to 5 ms after the start of the shot. The firmware gives the
    camera trigger first (shot.c 789-791): the halt is not earlier than it."""
    player = SessionPlayer(load_source(source), every_s=1.0, watch=False)
    rig = Rig(player)
    start = rig.clock.us
    h = rig.shot()
    rig.ctl.handle_line("stop")  # at the start of the shot
    shot = player.played_shot(1)
    assert shot is not None and shot.halt is not None
    assert shot.halt.at_us == max(start, h["camera_us"]) and shot.halt.at_us >= h["trigger_us"]
    rig.run_to(h["camera_us"] + 30_000)
    head = _check_lines(_shot_lines(rig.out.take()))
    assert head["flash_us"] == [] and head["flash_error"] is None  # shot.c 826-834
    assert all(t >= h["trigger_us"] for t in head["shutter_a"]["edge_us"])


# ---------------------------------------------------------------- disarm, fault, arm end

#: name: (time of the halt from the record without a halt, all flashes fire).
HALT_TIMES: dict[str, tuple[Callable[[dict[str, Any]], int], bool]] = {
    "a_wait_for_the_shutters": (lambda h: _both_open(h) - 200, False),
    "a_before_the_flash": (lambda h: h["flash_us"][0] - 5, False),
    "c_during_a_flash": (lambda h: h["flash_us"][1] + 1, True),
    "d_after_the_last_flash": (lambda h: h["flash_us"][-1] + 2000, True),
}


def _halt_case(make: Callable[[], Rig], case: str, cause: str) -> None:
    """``disarm``: run_shot() does not test the disarm bit (shot.c 223-249, 873 test only the
    stop), so the record is complete and comes at its usual time, aborted false; before the
    first flash strobe_flash() refuses (strobe.c 362-375) with the text of the cause. After
    the shot: a disarm goes to IDLE at once (shot.c 1123-1126). A fault or the end of the arm
    time is found at the first poll of the lock-out (shot.c 1131-1158, READY_POLL_MS 50):
    go_idle() with the fault text and fault true, or the disarm reason (722-748)."""
    when, fired = HALT_TIMES[case]
    ref = _reference(make)
    rig = make()
    h = rig.shot()
    t = when(h)
    if cause == "arm_end":
        rig.ctl._arm_end_us = t  # the arm time ends at t
    rig.run_to(t)
    if cause == "disarm":
        rig.ctl.handle_line("disarm")
    elif cause == "fault":
        rig.ctl.inject_fault(FAULT_TEXT)
    in_sequence = h["flash_us"][0] <= t < _seq_end(h)
    early = rig.out.take()
    faults = [r for r in early if r["t"] == "fault"]
    if cause == "fault":
        # strobe.c 456-458: the monitor waits for the lock of a running sequence.
        assert faults == ([] if in_sequence else [{"t": "fault", "text": FAULT_TEXT}])
    # A 'ready' now: the sequencer is not IDLE, so it is an extension, and the strobe is not
    # armed (shot.c 1311, strobe_logic.c 70-72).
    rig.run_to(max(t, _seq_end(h)) + 10)
    rig.out.take()
    rig.ctl.handle_line("@1 ready 30")
    rig.at(rig.clock.us + 1)
    ack = [r for r in rig.out.take() if r["t"] == "ack"]
    assert ack[0]["ok"] is False and ack[0]["text"] == f"Refused: {NOT_ARMED}"
    send_at = rig.send_at()
    rig.run_to(send_at - 1)
    assert _shot_lines(rig.out.take()) == []  # the record comes at its usual time
    rig.at(send_at)
    records = rig.out.take()
    lines = _shot_lines(records)
    head = _check_lines(lines)
    assert head["flags"]["aborted"] is False
    if fired:
        assert lines == ref
    else:
        text = {"disarm": NOT_ARMED, "fault": FAULT_LATCHED, "arm_end": ARM_ENDED}[cause]
        assert head["flash_us"] == [] and head["flash_error"] == text
        assert head["flags"]["flashes_in_exposure"] is False
        keys = ("flash_us", "frame_flash_us", "flags", "flash_error")
        assert {k: v for k, v in head.items() if k not in keys} == {
            k: v for k, v in ref[0].items() if k not in keys
        }
        assert lines[1:] == ref[1:]
    if cause == "disarm":
        state = _states(records)[-1]
        assert state["reason"] == DISARM_REASON and state["fault"] is False
        assert rig.ctl.seq == "idle"
        return
    assert _states(records) == [] and rig.ctl.seq == "lockout"
    rig.run_to(send_at + 50_000 - 1)
    assert _states(rig.out.take()) == []
    rig.at(send_at + 50_000)
    state = _states(rig.out.take())[-1]
    if cause == "fault":
        assert state["reason"] == FAULT_TEXT and state["fault"] is True
        if in_sequence:
            assert faults == []
    else:
        assert state["reason"] == DISARM_REASON and state["fault"] is False
    assert rig.ctl.seq == "idle" and not rig.ctl.armed


@pytest.mark.parametrize("cause", ["disarm", "fault", "arm_end"])
@pytest.mark.parametrize("case", list(HALT_TIMES))
def test_a_disarm_a_fault_or_the_arm_end_during_a_normal_shot(case: str, cause: str) -> None:
    _halt_case(Rig, case, cause)


@pytest.mark.parametrize("cause", ["disarm", "fault", "arm_end"])
@pytest.mark.parametrize("case", list(HALT_TIMES))
def test_a_disarm_a_fault_or_the_arm_end_during_a_played_shot(
    source: Path, case: str, cause: str
) -> None:
    src = load_source(source)
    _halt_case(lambda: Rig(SessionPlayer(src, every_s=1.0, watch=False)), case, cause)


def test_a_fault_in_the_sequence_comes_at_its_end() -> None:
    """strobe.c 456-458: the monitor takes the strobe lock; a fault during the sequence is
    found (and its record sent) only after the last flash."""
    rig = Rig()
    h = rig.shot()
    rig.run_to(h["flash_us"][1] + 1)
    rig.ctl.inject_fault(FAULT_TEXT)
    assert rig.out.take() == []
    rig.at(_seq_end(h) - 1)
    assert rig.out.take() == []
    rig.at(_seq_end(h))
    assert [r for r in rig.out.take() if r["t"] == "fault"] == [{"t": "fault", "text": FAULT_TEXT}]


def test_the_console_waits_for_the_end_of_the_sequence() -> None:
    """strobe.c 643-653: 'stop' calls strobe_disarm(), which waits for the strobe lock of the
    running sequence. The console task runs one line at a time (cmdline.c), so the ack of the
    stop and the lines after it come after the sequence, in their order."""
    rig = Rig()
    h = rig.shot()
    rig.run_to(h["flash_us"][1] + 1)
    rig.ctl.handle_line("@1 stop")
    rig.ctl.handle_line("@2 get lockout_ms")
    rig.ctl.handle_line("@3 ready 30")
    assert rig.out.take() == []
    rig.at(_seq_end(h) - 1)
    assert rig.out.take() == []
    rig.at(_seq_end(h))
    rig.run_to(_seq_end(h) + 20_000)
    records = rig.out.take()
    acks = [r for r in records if r["t"] == "ack"]
    assert [a["req"] for a in acks] == [1, 2, 3]
    assert acks[0]["ok"] and acks[1]["ok"]
    # The 'ready' after the stop: the last records of the stop come first, then the arm.
    assert acks[2]["ok"]
    lines = _shot_lines(records)
    assert records.index(lines[0]) < records.index(acks[2])
    head = _check_lines(lines)
    # The shot ended at the end of the sequence: no data after it.
    assert head["shutter_a"]["close_us"] is None and head["flags"]["aborted"] is True


def test_a_stop_after_a_disarm_ends_the_shot() -> None:
    """A disarm in the wait for the shutters gives no flash; a stop before the busy wait then
    ends the wait (shot.c 227, 831): strobe_flash() is not called, flash_error null."""
    rig = Rig()
    h = rig.shot()
    rig.at(h["camera_us"] + 20)
    rig.ctl.handle_line("disarm")
    rig.at(h["camera_us"] + 60)
    rig.ctl.handle_line("stop")
    rig.run_to(h["flash_us"][0] + 20_000)
    records = rig.out.take()
    head = _check_lines(_shot_lines(records))
    assert head["flash_us"] == [] and head["flash_error"] is None
    assert head["flags"]["aborted"] is True
    assert _states(records)[-1]["reason"] == STOP_IN_SHOT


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
    assert _states(records)[-1]["reason"] == STOP_REASON  # shot.c 1152


# ---------------------------------------------------------------- the played session


def test_the_frame_and_the_truth_of_a_played_shot_after_a_stop(source: Path) -> None:
    src = load_source(source)
    player = SessionPlayer(src, every_s=1.0, watch=False)
    rig = Rig(player)
    cams = {c: PlayedImages(player, c) for c in ("a", "b")}
    # Shot 1: a stop in the wait for the shutters: no flash, a dark frame, no truth.
    h = rig.shot()
    rig.at(_both_open(h) - 100)
    rig.ctl.handle_line("stop")
    for c, cam in cams.items():
        img, enc, w, hh = cam.image_for(0, 0, "shot")
        stored = src.records[0].images[c]
        assert (w, hh) == (stored[2], stored[3]) and enc == "png-gray8"
        assert isinstance(img, np.ndarray) and img.shape == (hh, w) and not img.any()
    rig.run_to(h["flash_us"][0] + 20_000)
    shot1 = player.played_shot(1)
    assert shot1 is not None and shot1.halt is not None and not shot1.flashes_fired
    assert shot1.truth_for(1, "new", src.session_id) is None
    assert player.sent == 1 and player.history[0] is shot1
    # A new arm: the player continues with the next record (the ball was hit).
    rig.ctl.test_ready()
    rig.out.take()
    h = rig.shot()
    assert rig.ctl._shot is not None and rig.ctl._shot.played.source.number == 2
    t = h["flash_us"][1] + 1  # (c): during the second flash
    rig.at(t)
    rig.ctl.handle_line("stop")
    for c, cam in cams.items():
        assert cam.image_for(1, 0, "shot") == src.records[1].images[c]  # the stored image
    rig.run_to(h["flash_us"][-1] + 30_000)
    lines = _shot_lines(rig.out.take())
    assert _check_lines(lines)["flash_us"] == h["flash_us"]
    shot2 = player.played_shot(2)
    assert shot2 is not None and shot2.flashes_fired
    truth = shot2.truth_for(2, "new", src.session_id)
    assert truth is not None
    assert truth["played"]["halt"] == {"cause": "stop", "at_us": t, "stop_us": t, "aborted": True}
    assert truth["times"]["flash_us"] == h["flash_us"]
    assert player.sent == 2 and player.done.is_set() and player.finished


def test_the_truth_of_a_played_shot_after_a_disarm(source: Path) -> None:
    src = load_source(source)
    player = SessionPlayer(src, every_s=1.0, watch=False)
    rig = Rig(player)
    h = rig.shot()
    t = h["flash_us"][-1] + 100
    rig.at(t)
    rig.ctl.handle_line("disarm")
    rig.at(rig.send_at())
    shot = player.played_shot(1)
    assert shot is not None
    truth = shot.truth_for(1, "new", src.session_id)
    assert truth is not None
    halt = {"cause": "disarm", "at_us": t, "stop_us": None, "aborted": False}
    assert truth["played"]["halt"] == halt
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


# ---------------------------------------------------------------- the two orders of stop ack


def _check_wire_order(
    records: list[dict[str, Any]], *, req: int = 7, stop_shot_before_ack: bool
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    acks = [r for r in records if r["t"] == "ack" and r["req"] == req]
    assert len(acks) == 1 and acks[0]["ok"]
    lines = _shot_lines(records)
    head = _check_lines(lines)
    state = _states(records)[-1]
    assert state["state"] == "idle" and state["reason"] == STOP_IN_SHOT
    idx_ack = records.index(acks[0])
    idx_first = records.index(lines[0])
    idx_last = records.index(lines[-1])
    idx_state = records.index(state)
    assert idx_first < idx_last < idx_state
    if stop_shot_before_ack:
        assert idx_state < idx_ack
    else:
        assert idx_ack < idx_first
    return head, lines, state


@pytest.mark.parametrize("case", list(STOP_CASES))
def test_stop_during_a_normal_shot_before_ack(case: str) -> None:
    _stop_case(
        lambda: Rig(stop_shot_before_ack=True),
        case,
        stop_shot_before_ack=True,
    )


@pytest.mark.parametrize("case", list(STOP_CASES))
def test_stop_during_a_played_shot_before_ack(source: Path, case: str) -> None:
    src = load_source(source)
    _stop_case(
        lambda: Rig(SessionPlayer(src, every_s=1.0, watch=False), stop_shot_before_ack=True),
        case,
        stop_shot_before_ack=True,
    )


@pytest.mark.parametrize(
    ("stop_shot_before_ack", "delay_s"),
    [(False, STOP_RECORDS_DELAY_S), (True, STOP_RECORDS_DELAY_S), (True, 0.0)],
)
def test_stop_during_data_collection_wire_order(stop_shot_before_ack: bool, delay_s: float) -> None:
    """Stop after the flash sequence, during data collection, with and without delay."""
    rig = Rig(stop_shot_before_ack=stop_shot_before_ack, stop_records_delay_s=delay_s)
    h = rig.shot()
    t_stop = _seq_end(h) + 20_000
    assert t_stop < rig.send_at()
    rig.run_to(t_stop)
    rig.ctl.handle_line("@7 stop")
    if delay_s > 0:
        if stop_shot_before_ack:
            assert rig.out.take() == []
        else:
            early = rig.out.take()
            assert [r["t"] for r in early] == ["ack"]
    rig.run_to(t_stop + 20_000)
    records = rig.out.take()
    if delay_s > 0 and not stop_shot_before_ack:
        lines = _shot_lines(records)
        head = _check_lines(lines)
        state = _states(records)[-1]
        assert records.index(lines[-1]) < records.index(state)
    else:
        head, _, _ = _check_wire_order(records, stop_shot_before_ack=stop_shot_before_ack)
    assert head["flags"]["aborted"] is True
    assert head["flash_us"] == h["flash_us"]
    assert head["shutter_a"]["close_us"] is not None
    assert head["shutter_b"]["close_us"] is not None
    assert head["flags"]["flashes_in_exposure"] is True
    assert rig.ctl.seq == "idle" and not rig.ctl.armed


@pytest.mark.parametrize("stop_shot_before_ack", [False, True])
def test_stop_during_played_data_collection_wire_order(
    source: Path, stop_shot_before_ack: bool
) -> None:
    src = load_source(source)
    rig = Rig(
        SessionPlayer(src, every_s=1.0, watch=False), stop_shot_before_ack=stop_shot_before_ack
    )
    h = rig.shot()
    t_stop = _seq_end(h) + 20_000
    assert t_stop < rig.send_at()
    rig.run_to(t_stop)
    rig.ctl.handle_line("@7 stop")
    rig.run_to(t_stop + 20_000)
    head, _, _ = _check_wire_order(rig.out.take(), stop_shot_before_ack=stop_shot_before_ack)
    assert head["flags"]["aborted"] is True
    assert head["flash_us"] == h["flash_us"]


@pytest.mark.parametrize("stop_shot_before_ack", [False, True])
@pytest.mark.parametrize("phase", ["flash_sequence", "collection"])
def test_console_order_with_following_commands_two_orders(
    stop_shot_before_ack: bool, phase: str
) -> None:
    rig = Rig(stop_shot_before_ack=stop_shot_before_ack)
    h = rig.shot()
    t_stop = h["flash_us"][1] + 1 if phase == "flash_sequence" else _seq_end(h) + 20_000
    cut = _seq_end(h) if phase == "flash_sequence" else t_stop
    rig.run_to(t_stop)
    rig.ctl.handle_line("@1 stop")
    rig.ctl.handle_line("@2 get lockout_ms")
    rig.ctl.handle_line("@3 ready 30")
    if phase == "flash_sequence":
        assert rig.out.take() == []
        rig.at(_seq_end(h) - 1)
        assert rig.out.take() == []
    rig.run_to(cut + 20_000)
    records = rig.out.take()
    acks = [r for r in records if r["t"] == "ack"]
    assert [a["req"] for a in acks] == [1, 2, 3]
    assert all(a["ok"] for a in acks)
    lines = _shot_lines(records)
    _check_lines(lines)
    idle = next(r for r in records if r["t"] == "state" and r["state"] == "idle")
    ready = next(r for r in records if r["t"] == "state" and r["state"] == "ready")
    assert idle["reason"] == STOP_IN_SHOT
    assert records.index(lines[-1]) < records.index(idle) < records.index(ready)
    if stop_shot_before_ack:
        assert records.index(idle) < records.index(acks[0]) < records.index(acks[1])
        assert records.index(acks[1]) < records.index(ready) < records.index(acks[2])
    else:
        assert records.index(acks[0]) < records.index(lines[0])
        assert records.index(idle) < records.index(ready) < records.index(acks[2])
    assert rig.ctl.seq == "ready" and rig.ctl.armed


def test_stop_shot_before_ack_idle_ready_duplicate_and_restart() -> None:
    # 1. IDLE and READY (not in shot): ack at once, before state idle.
    rig = Rig(stop_shot_before_ack=True, stop_records_delay_s=0.3)
    rig.ctl.handle_line("@1 stop")
    rig.ctl.handle_line("@2 stop")
    acks = rig.out.take()
    assert [a["req"] for a in acks] == [1, 2]
    assert acks[0]["text"] == acks[1]["text"] == controller.STOPPED
    rig.run_to(rig.clock.us + 400_000)
    assert [r["t"] for r in rig.out.take()] == ["state"]
    rig.ctl.handle_line("@3 stop")
    idle_acks = rig.out.take()
    assert [a["req"] for a in idle_acks] == [3] and idle_acks[0]["text"] == controller.STOPPED

    # 2. READY (not in shot) after fresh ready: ack before state idle.
    rig.ctl.handle_line("@13 ready 30")
    rig.out.take()
    rig.ctl.handle_line("@4 stop")
    early = rig.out.take()
    assert [r["t"] for r in early] == ["ack"] and early[0]["req"] == 4
    rig.run_to(rig.clock.us + 400_000)
    later = rig.out.take()
    assert [r["t"] for r in later] == ["state"]
    assert later[0]["state"] == "idle" and later[0]["reason"] == REASON_STOP

    # 3. Duplicate stop during a shot: one shot record, one state idle, then both acks in order.
    rig2 = Rig(stop_shot_before_ack=True)
    h = rig2.shot()
    rig2.run_to(h["flash_us"][1] + 1)
    rig2.ctl.handle_line("@5 stop")
    rig2.ctl.handle_line("@6 stop")
    rig2.run_to(_seq_end(h) + 20_000)
    records = rig2.out.take()
    acks = [r for r in records if r["t"] == "ack"]
    assert [a["req"] for a in acks] == [5, 6]
    assert len([r for r in records if r["t"] == "shot"]) == 1
    assert len(_states(records)) == 1
    assert records.index(_states(records)[0]) < records.index(acks[0]) < records.index(acks[1])
    assert "IDLE" in acks[1]["text"]

    # 4. Controller restart before deferred ack: no stale ack, clean state after restart.
    rig3 = Rig(stop_shot_before_ack=True)
    h3 = rig3.shot()
    rig3.run_to(h3["flash_us"][1] + 1)
    rig3.ctl.handle_line("@7 stop")
    assert rig3.out.take() == []
    rig3.ctl.restart(send_hello=False)
    rig3.run_to(rig3.clock.us + 50_000)
    assert rig3.out.take() == []
    rig3.ctl.handle_line("@8 get lockout_ms")
    after = rig3.out.take()
    assert [a["req"] for a in after if a["t"] == "ack"] == [8]


@pytest.mark.parametrize(
    ("stop_shot_before_ack", "stop_ack_delay_s"),
    [(False, 0.0), (True, 0.0), (True, 0.05)],
)
def test_stop_order_over_tcp_with_delays(
    stop_shot_before_ack: bool, stop_ack_delay_s: float
) -> None:
    """Real SimServer + LinkClient over TCP with stop_records_delay_s and ack_delay_s."""
    import queue
    import time

    from helpers import drain

    from flopshot.link.client import LineReceived, LinkClient
    from flopshot.link.protocol import Ack, Shot, ShotEnd, State
    from flopshot.link.transport import TcpTransport

    faults = SimFaults(ack_delay_s={"stop": stop_ack_delay_s}) if stop_ack_delay_s else SimFaults()
    server = SimServer(
        port=0,
        seed=9,
        faults=faults,
        stop_records_delay_s=0.06,
        stop_shot_before_ack=stop_shot_before_ack,
    )
    server.start()
    c = LinkClient(TcpTransport("127.0.0.1", server.port), reconnect_s=0.2)
    c.start()
    try:
        assert c.wait_ready(5.0)
        assert c.request("set radar_post_ms 500").ok
        assert c.request("ready 60").ok
        drain(c.items)
        assert c.request("trig").ok
        ack = c.request("stop")
        assert ack.ok
        received: list[object] = []

        def collect_until(pred: Callable[[object], bool]) -> None:
            deadline = time.monotonic() + 5.0
            while not any(pred(x) for x in received):
                left = deadline - time.monotonic()
                assert left > 0, f"timed out waiting for record; got {received!r}"
                try:
                    item = c.items.get(timeout=min(left, 0.1))
                except queue.Empty:
                    continue
                if isinstance(item, LineReceived):
                    received.append(item.item)

        collect_until(lambda x: isinstance(x, State) and x.state == "idle")
        g = c.request("get lockout_ms")
        assert g.ok
        collect_until(lambda x: isinstance(x, Ack) and x.cmd == "get")
        shot_idx = next(i for i, x in enumerate(received) if isinstance(x, Shot))
        end_idx = next(i for i, x in enumerate(received) if isinstance(x, ShotEnd))
        idle_idx = next(
            i for i, x in enumerate(received) if isinstance(x, State) and x.state == "idle"
        )
        stop_ack_idx = next(
            i for i, x in enumerate(received) if isinstance(x, Ack) and x.cmd == "stop"
        )
        get_ack_idx = next(
            i for i, x in enumerate(received) if isinstance(x, Ack) and x.cmd == "get"
        )
        assert shot_idx < end_idx < idle_idx < get_ack_idx
        if stop_shot_before_ack:
            assert idle_idx < stop_ack_idx < get_ack_idx
        else:
            assert stop_ack_idx < shot_idx
    finally:
        c.stop()
        server.close()
