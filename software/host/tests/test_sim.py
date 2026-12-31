"""The simulated controller: arm rules (section 7.4), shots, settings, dump, faults, replay.

The simulator is not the firmware. These tests check that it follows the document.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
from conftest import ClientFactory
from helpers import EXAMPLE, drain, record_of, wait_item

from flopshot.link.client import LineReceived, LinkClient
from flopshot.link.linklog import read_link_log
from flopshot.link.protocol import (
    Dump,
    DumpDet,
    DumpEnd,
    DumpRadar,
    Fault,
    Radar,
    Shot,
    ShotDet,
    ShotEnd,
    State,
)
from flopshot.sim import ReplayServer, SimFaults, SimServer
from flopshot.sim import settings as cfg
from flopshot.sim.cli import build_parser
from flopshot.sim.radar import RADAR_START_US, SyntheticRadar, sample_index, sample_us


def _state(client: LinkClient) -> State:
    return wait_item(client.items, record_of(State)).item


def _wait_until(cond: Callable[[], bool], timeout: float = 5.0, what: str = "condition") -> None:
    """Poll ``cond`` until it is true. Fails after ``timeout``."""
    deadline = time.monotonic() + timeout
    while not cond():
        if time.monotonic() > deadline:
            pytest.fail(f"timed out: {what}")
        time.sleep(0.005)


def test_ready_rules_of_section_7_4(sim: SimServer, make_client: ClientFactory) -> None:
    c = make_client(sim)
    drain(c.items)
    r = c.request("ready auto 60")
    assert not r.ok and "cannot start an arm" in r.text
    r = c.request("ready 300")
    assert r.ok and r.text.startswith("ARMED (normal arm) for 300 s. ")
    s = _state(c)
    assert (s.state, s.mode, s.seconds) == ("ready", "normal", 300)
    r = c.request("ready 120")  # user extension
    assert r.ok and "User extension: the strobe stays armed for 120 s from now." in r.text
    assert _state(c).seconds == 120
    r = c.request("ready auto 90")  # automatic extension, in the limit (default 3600 s)
    assert r.ok and "Automatic extension: the strobe stays armed for 90 s from now." in r.text
    assert _state(c).seconds == 90
    r = c.request("ready bench 60")
    assert not r.ok and "arm mode cannot change" in r.text
    assert not c.request("ready 601").ok
    assert not c.request("ready x").ok
    assert c.request("stop").ok
    s = _state(c)
    assert (s.state, s.reason, s.fault) == ("idle", "The command 'stop' was given.", False)
    assert c.request("ready bench 60").ok
    assert _state(c).mode == "bench"
    for cmd in ("ready 60", "ready auto 60", "ready bench 60"):
        r = c.request(cmd)
        assert not r.ok and "bench arm cannot be extended" in r.text
    assert c.request("disarm").ok
    assert _state(c).state == "idle"


def test_ready_auto_limit(sim: SimServer, make_client: ClientFactory) -> None:
    c = make_client(sim)
    ctl = sim.controller
    assert c.request("set auto_limit_s 0").ok
    assert c.request("ready 60").ok
    r = c.request("ready auto 60")
    assert not r.ok and "auto_limit_s is 0" in r.text
    assert c.request("set auto_limit_s 1").ok
    # More than auto_limit_s after the last user extension (here: the start of the arm).
    _wait_until(lambda: ctl.clock.now_us() - ctl._last_user_us > 1_000_000, what="1 s")
    r = c.request("ready auto 60")
    assert not r.ok and "more than auto_limit_s" in r.text
    assert ctl.armed  # the refusal does not change the arm
    # With auto_limit_s 1, even straight after a key less than 1 s remains: refused (firmware F6).
    assert c.request("ready 60").ok  # a user key
    r = c.request("ready auto 60")
    assert not r.ok and "less than 1 s" in r.text
    assert c.request("set auto_limit_s 5").ok
    assert c.request("ready 60").ok  # a user key
    assert c.request("ready auto 60").ok


def test_automatic_extension_ends_at_auto_limit_after_the_last_user_extension(
    sim: SimServer, make_client: ClientFactory
) -> None:
    """Firmware PR #45: strobe_extend_deadline_us caps the end of an automatic extension at
    the last user extension + auto_limit_s. The state record and the ack give the granted
    seconds, rounded down."""
    c = make_client(sim)
    ctl = sim.controller
    assert c.request("set auto_limit_s 5").ok
    assert c.request("ready 60").ok
    drain(c.items)
    r = c.request("ready auto 60")
    assert r.ok
    assert ctl._arm_end_us == ctl._last_user_us + 5_000_000  # the cap, not now + 60 s
    granted = _state(c).seconds
    assert granted is not None and 4 <= granted <= 5  # 5 s minus the time since, rounded up
    assert r.text.splitlines()[:2] == [
        f"Automatic extension: the strobe stays armed for {granted} s from now.",
        "The automatic extension ends at auto_limit_s after the last user extension.",
    ]
    # An automatic extension shorter than the cap is not changed.
    r = c.request("ready auto 2")
    assert r.ok and _state(c).seconds == 2
    assert r.text.startswith("Automatic extension: the strobe stays armed for 2 s from now.")
    # A user extension is never capped, and moves the reference time.
    r = c.request("ready 30")
    assert r.ok and _state(c).seconds == 30
    assert ctl._last_user_us == ctl._arm_end_us - 30_000_000
    r = c.request("ready auto 60")
    assert r.ok and ctl._arm_end_us == ctl._last_user_us + 5_000_000


def test_extension_refused_after_the_arm_time_ended_during_a_shot(
    sim: SimServer, make_client: ClientFactory
) -> None:
    """Firmware 0.4.0 (strobe.c): armed = ST_ARMED and now < deadline. An extension after the
    end of the arm time is refused, also while the shot of that arm runs. The sequencer
    then goes to IDLE after the shot."""
    c = make_client(sim)
    ctl = sim.controller
    assert c.request("set radar_post_ms 1000").ok  # a long shot: 1 s after the trigger
    assert c.request("ready 1").ok
    _wait_until(lambda: ctl.clock.now_us() >= ctl._arm_end_us - 400_000, what="arm end - 0.4 s")
    assert c.request("trig").ok
    _wait_until(lambda: ctl.clock.now_us() >= ctl._arm_end_us, what="the end of the arm time")
    assert ctl.seq == "shot"  # the shot continues after the end of the arm time
    drain(c.items)
    for cmd in ("ready 60", "ready auto 60"):
        r = c.request(cmd)
        assert not r.ok and r.text == "Refused: The strobe is not armed.", cmd
    s = wait_item(c.items, record_of(State), timeout=5).item
    assert s.state == "idle" and "arm time ended" in s.reason
    assert ctl.seq == "idle" and not ctl.armed


def test_arm_time_ends(sim: SimServer, make_client: ClientFactory) -> None:
    c = make_client(sim)
    drain(c.items)
    assert c.request("ready 1").ok
    assert _state(c).state == "ready"
    s = wait_item(c.items, record_of(State), timeout=3).item
    assert s.state == "idle" and "arm time ended" in s.reason and s.fault is False
    assert sim.controller.seq == "idle"


def test_normal_arm_needs_bank_voltage(make_client: ClientFactory) -> None:
    server = SimServer(port=0, seed=1, bank_mv=12)
    server.start()
    try:
        c = make_client(server)
        r = c.request("ready 60")
        assert not r.ok and "13.0 V" in r.text
        assert c.request("ready bench 60").ok
    finally:
        server.close()


def _collect_shot(c: LinkClient) -> tuple[Shot, list[Radar], list[ShotDet], ShotEnd]:
    shot = wait_item(c.items, record_of(Shot)).item
    radar: list[Radar] = []
    det: list[ShotDet] = []
    while True:
        item = wait_item(c.items, lambda i: isinstance(i, LineReceived)).item
        if isinstance(item, Radar):
            radar.append(item)
        elif isinstance(item, ShotDet):
            det.append(item)
        elif isinstance(item, ShotEnd):
            return shot, radar, det, item


def test_manual_shot_record(sim: SimServer, make_client: ClientFactory) -> None:
    c = make_client(sim)
    assert c.request("set flash_count 4").ok
    assert c.request("ready 60").ok
    drain(c.items)
    assert c.request("trig").ok
    shot, radar, det, end = _collect_shot(c)
    assert shot.id == 1 and shot.trigger == "manual"
    assert shot.radar_us is None and shot.mic_us is None
    assert shot.settings is not None and shot.settings["flash_count"] == 4
    flash = shot.raw["flash"]
    # The default period of firmware 0.6.1 (controller link 9.5): 1750 us.
    assert flash == {"count": 4, "width_us": 12, "period_us": 1750, "delay_us": 200}
    fl = shot.flash_us
    assert len(fl) == 4 and all(b - a == 1750 for a, b in zip(fl, fl[1:], strict=False))
    open_b = shot.raw["shutter_b"]["open_us"]
    assert fl[0] >= max(shot.raw["shutter_a"]["open_us"], open_b) + 200
    assert shot.flags["flashes_in_exposure"] is True and shot.flags["aborted"] is False
    assert shot.camera_trigger_us == [shot.camera_us] and shot.frame_flash_us == [fl]
    # Protocol 4 (controller link 9): the simulator blanks no microphone edge.
    assert shot.raw["mic_blank_us"] is None and shot.raw["mic_blanked"] == 0
    assert shot.mic_blank_us is None and shot.mic_blanked == 0
    w = shot.radar
    assert (w["fs"], w["n"], w["missing"], w["chunks"], w["det_chunks"]) == (48000, 7200, 0, 16, 1)
    assert w["first_us"] == sample_us(sample_index(shot.trigger_us) - 2400)
    assert [r.seq for r in radar] == list(range(16)) and end.chunks == 16 and end.det_chunks == 1
    data = np.concatenate([r.samples() for r in radar])
    assert data.shape == (7200, 2)
    assert 29 <= len(det[0].v) <= 30 and det[0].first_us >= w["first_us"]
    assert max(det[0].v) < 3  # noise only: no swing for a manual trigger
    assert sim.controller.seq in ("lockout", "ready")


def test_radar_shot_with_swing_and_ignored_trigger(
    sim: SimServer, make_client: ClientFactory
) -> None:
    c = make_client(sim)
    assert c.request("set club_flash_count 0").ok
    assert c.request("set camera_sync delay").ok
    assert c.request("set club_auto 0").ok  # the flashes start at the trigger
    assert c.request("ready 60").ok
    drain(c.items)
    assert sim.controller.inject_shot("radar")
    assert not sim.controller.inject_shot("mic")  # during the shot: ignored
    shot, radar, det, _ = _collect_shot(c)
    assert shot.trigger == "radar" and shot.radar_us == shot.trigger_us
    assert shot.mic_us == shot.trigger_us + 6420
    assert shot.flash_us[0] == shot.camera_us + 2000  # camera_delay_us
    assert shot.raw["ignored_triggers"] == 1
    assert max(det[0].v) > 100  # the Doppler tones of the swing
    trig = (shot.trigger_us - shot.radar["first_us"]) * 48 // 1000
    data = np.concatenate([r.samples() for r in radar])
    assert np.abs(data[trig - 300 : trig]).max() > 20_000  # the club before the trigger
    # Lock-out, then READY again
    _wait_until(lambda: sim.controller.seq == "ready", what="READY after the lock-out")
    assert c.request("trig").ok


def test_stop_during_shot_gives_aborted(sim: SimServer, make_client: ClientFactory) -> None:
    c = make_client(sim)
    assert c.request("ready 60").ok
    drain(c.items)
    assert c.request("trig").ok
    assert c.request("stop").ok
    shot, radar, _, end = _collect_shot(c)
    assert shot.flags["aborted"] is True
    # Firmware (radar_ring.c): the window keeps its length; the samples that did not arrive
    # are missing (issue #167).
    assert shot.radar["n"] == 7200 and 0 < shot.radar["missing"] < 7200
    assert end.chunks == len(radar) == math.ceil(shot.radar["n"] / 450)
    assert _state(c).reason == "The command 'stop' was given during a shot."


def test_settings_get_set(sim: SimServer, make_client: ClientFactory) -> None:
    c = make_client(sim)
    g = c.request("get")
    assert g.ok and g.text == ""
    assert g.ack.settings == cfg.default_settings()
    assert g.ack.ranges is not None and g.ack.ranges["flash_count"] == [1, 16]
    assert g.ack.ranges["camera_sync"] == ["strobe", "delay"]
    assert g.ack.ranges["auto_limit_s"] == [0, 3600]
    assert c.request("set flash_count 5").text.splitlines() == [
        cfg.SPEC_BY_NAME["flash_count"].table_line(5),
        "The value applies from the next shot.",
    ]
    assert c.request("set radar_threshold 7.5").ok
    for bad in (
        "set flash_count 17",
        "set flash_period_us 405",  # less than width + 400
        "set camera_sync never",
        "set no_such 1",
        "set flash_count",
    ):
        assert not c.request(bad).ok, bad
    assert c.request("set flash_count 16").ok
    assert not c.request("set flash_period_us 40000").ok  # 15 x 40000 > 500 ms
    s = c.request("get").ack.settings
    assert s is not None and s["flash_count"] == 16 and s["radar_threshold"] == 7.5
    one = c.request("get lockout_ms")  # the values are in the fields, as for 'get'
    assert one.text == "" and one.ack.settings == s
    assert not c.request("get nothing").ok
    assert not c.request("flash 1").ok and not c.request("nonsense").ok


def _collect_dump(c: LinkClient, timeout: float = 10) -> tuple[Dump, list, list, DumpEnd]:
    head = wait_item(c.items, record_of(Dump), timeout).item
    radar, det = [], []
    while True:
        item = wait_item(c.items, lambda i: isinstance(i, LineReceived), timeout).item
        if isinstance(item, DumpRadar) and item.dump == head.dump:
            radar.append(item)
        elif isinstance(item, DumpDet) and item.dump == head.dump:
            det.append(item)
        elif isinstance(item, DumpEnd) and item.dump == head.dump:
            return head, radar, det, item


def test_dump_records(sim: SimServer, make_client: ClientFactory) -> None:
    c = make_client(sim)
    time.sleep(1.1)  # 1 s of radar history for the dump
    assert c.request("set lockout_ms 3000").ok  # a long lock-out: a wide window for the test
    assert c.request("ready 60").ok
    assert c.request("trig").ok
    _wait_until(lambda: sim.controller.seq == "lockout", what="the lock-out")
    assert not sim.controller.inject_shot("mic", swing=False)  # ignored: lock-out
    drain(c.items)
    r = c.request("dump 1")
    assert r.ok
    assert not c.request("dump 1").ok  # one dump at a time
    head, radar, det, end = _collect_dump(c)
    assert head.req == r.ack.req and head.dump == 1 and head.state in ("lockout", "ready")
    assert head.to_us - head.from_us == pytest.approx(1_000_000, abs=1)
    assert head.radar == {
        "fs": 48000,
        "first_us": head.from_us,
        "n": 48000,
        "missing": 0,
        "chunks": 107,
    }
    # Only the 5 ms blocks that are fully in the window: 199 or 200, by the alignment
    assert head.det["n"] in (199, 200) and head.det["chunks"] == 1 and head.det["block_us"] == 5000
    assert head.shots == [1] and len(head.ignored) == 1 and head.ignored[0]["src"] == "mic"
    assert "mic_blank_us" in head.raw and head.mic_blank_us == []  # protocol 4
    assert head.settings == {**cfg.default_settings(), "lockout_ms": 3000}
    assert [x.seq for x in radar] == list(range(107))
    assert sum(x.n for x in radar) == 48000 and radar[-1].n == 48000 - 106 * 450
    assert [x.first_us for x in radar[:2]] == [head.from_us, head.from_us + 9375]
    assert len(det) == 1 and len(det[0].v) == head.det["n"]
    assert end.complete is True and end.reason is None
    assert (end.radar_chunks, end.det_chunks) == (107, 1) and end.send_ms is not None
    assert c.request("dump 11").ok is False and c.request("dump 0").ok is False
    assert c.request("dump 1").ok  # the first dump is complete


def test_dump_of_the_same_samples_as_the_shot(sim: SimServer, make_client: ClientFactory) -> None:
    c = make_client(sim)
    assert c.request("ready 60").ok
    drain(c.items)
    sim.controller.inject_shot("radar")
    shot, radar, _, _ = _collect_shot(c)
    shot_data = np.concatenate([r.samples() for r in radar])
    assert c.request("dump 2").ok
    head, dradar, _, _ = _collect_dump(c)
    dump_data = np.concatenate([r.samples() for r in dradar])
    offset = sample_index(shot.radar["first_us"]) - sample_index(head.from_us)
    np.testing.assert_array_equal(dump_data[offset : offset + 7200], shot_data)


def test_fault_stops_dump_and_disarms(make_client: ClientFactory) -> None:
    server = SimServer(port=0, seed=2, faults=SimFaults(rate_bytes_per_s=200_000))
    server.start()
    try:
        c = make_client(server)
        time.sleep(1.0)
        assert c.request("ready 60").ok
        drain(c.items)
        assert c.request("dump 1").ok
        wait_item(c.items, record_of(DumpRadar))
        server.controller.inject_fault()
        fault = wait_item(c.items, record_of(Fault)).item
        assert fault.text.startswith("FAULT:")
        state = wait_item(c.items, record_of(State)).item
        assert state.state == "idle" and state.fault is True and state.reason == fault.text
        end = wait_item(c.items, record_of(DumpEnd), timeout=10).item
        assert end.complete is False and "fault" in end.reason
        assert end.radar_chunks < 107
    finally:
        server.close()


def test_dump_stops_when_ring_data_is_overwritten(make_client: ClientFactory) -> None:
    faults = SimFaults(rate_bytes_per_s=150_000)
    server = SimServer(port=0, seed=2, faults=faults, ring_s=2)
    server.start()
    try:
        c = make_client(server)
        time.sleep(2.2)
        assert c.request("dump 2").ok  # 2 s of data, about 0.8 MB at 150 kB/s: too slow
        end = wait_item(c.items, record_of(DumpEnd), timeout=15).item
        assert end.complete is False and "overwrote" in end.reason
    finally:
        server.close()


def test_restart_resets_the_controller(sim: SimServer, make_client: ClientFactory) -> None:
    c = make_client(sim)
    assert c.request("set flash_count 5").ok
    assert c.request("ready 60").ok
    boot = sim.controller.boot
    sim.restart()
    assert sim.controller.boot != boot and sim.controller.seq == "idle"
    assert sim.controller.clock.now_us() < 1_000_000
    assert sim.controller.settings["flash_count"] == 8  # the default of firmware 0.6.1


def test_console_commands_without_number(sim: SimServer, make_client: ClientFactory) -> None:
    c = make_client(sim)
    drain(c.items)
    c.send_console("get lockout_ms")
    item = wait_item(c.items, lambda i: isinstance(i, LineReceived)).item
    assert item.text == cfg.SPEC_BY_NAME["lockout_ms"].table_line(500)
    c.send_console("@x broken")
    item = wait_item(c.items, lambda i: isinstance(i, LineReceived)).item
    assert "A request must be" in item.text


def test_synthetic_radar_is_repeatable() -> None:
    a, b = SyntheticRadar(5), SyntheticRadar(5)
    np.testing.assert_array_equal(a.samples(1000, 9000), b.samples(1000, 9000))
    np.testing.assert_array_equal(a.samples(5000, 100), b.samples(1000, 9000)[4000:4100])
    assert a.detector(10, 4) == b.detector(10, 4)
    assert all(v < 2 for v in a.detector(0, 20))
    assert sample_us(0) == RADAR_START_US
    assert all(sample_index(sample_us(i)) == i for i in range(0, 200_000, 7))


def test_settings_table() -> None:
    assert set(cfg.ranges()) == set(cfg.default_settings())
    # Protocol 4 adds mic_blank_after_us (controller link 9.1) and, with firmware 0.6.1,
    # mic_blank (9.5); protocol 3 does not have them. The defaults: no blank of the microphone.
    assert cfg.default_settings()["mic_blank_after_us"] == 0
    assert cfg.ranges()["mic_blank_after_us"] == [0, 20_000]
    assert cfg.default_settings()["mic_blank"] == 0 and cfg.ranges()["mic_blank"] == [0, 1]
    assert "mic_blank_after_us" not in cfg.default_settings(3)
    assert set(cfg.default_settings(4)) - set(cfg.default_settings(3)) == {
        "mic_blank_after_us",
        "mic_blank",
    }
    # The defaults of the flash pattern: 8 flashes, 1750 us apart (12 December 2026).
    assert cfg.default_settings()["flash_count"] == 8
    assert cfg.default_settings()["flash_period_us"] == 1750
    s = cfg.default_settings()
    assert cfg.apply_setting(s, "mic_blank", "1") == 1
    with pytest.raises(ValueError):
        cfg.apply_setting(s, "mic_blank", "2")
    s = cfg.default_settings(3)
    with pytest.raises(ValueError):
        cfg.apply_setting(s, "mic_blank_after_us", "300")
    s = cfg.default_settings()
    assert cfg.apply_setting(s, "mic_blank_after_us", "0") == 0
    with pytest.raises(ValueError):
        cfg.apply_setting(s, "mic_blank_after_us", "20001")
    with pytest.raises(ValueError):
        cfg.check_flash_pattern(17, 12, 1000)


def test_replay_sends_the_received_lines_with_timing(make_client: ClientFactory) -> None:
    log = EXAMPLE / "link.log"
    replay = ReplayServer(log, port=0, speed=20.0)
    replay.start()
    assert replay.lines[-1][0] - replay.lines[0][0] == 30_523_311  # us between the lines
    try:
        t0 = time.monotonic()
        c = make_client(replay, ready=False)  # type: ignore[arg-type]
        assert replay.done.wait(20)
        elapsed = time.monotonic() - t0
        expected = [r.line for r in read_link_log(log) if r.direction == "<"]
        got: list[str] = []
        deadline = time.monotonic() + 5.0
        while len(got) < len(expected) and time.monotonic() < deadline:
            got += [i.line for i in drain(c.items) if isinstance(i, LineReceived)]
            time.sleep(0.01)
        assert got == expected
        # 30.5 s of log at speed 20: 1.53 s. The lower limit is 95 % of it. The upper limit is
        # 4.9 times it (the same ratio as with speed 10 and 15 s), for a busy computer.
        assert 1.45 < elapsed < 7.5
    finally:
        replay.close()


def test_cli_parser() -> None:
    args = build_parser().parse_args(
        ["--port", "0", "--drop", "radar:2,3", "--ack-delay", "get:300", "--rate", "250000"]
    )
    assert args.drop == [("radar", {2, 3})] and args.ack_delay == [("get", 0.3)]
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--drop", "radar"])


def test_replay_needs_positive_speed(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        ReplayServer(EXAMPLE / "link.log", port=0, speed=0)


def test_automatic_extension_refused_with_less_than_1_s_left(
    sim: SimServer, make_client: ClientFactory
) -> None:
    """Firmware 0.4.0: an automatic extension that would give less than 1 s is refused."""
    c = make_client(sim)
    assert c.request("set auto_limit_s 1").ok
    assert c.request("ready 60").ok
    _wait_until(lambda: sim.controller.seq == "ready", 3.0)
    time.sleep(0.2)
    r = c.request("ready auto 30")  # about 0.8 s remain to the cap
    assert not r.ok and "less than 1 s" in r.text
    assert c.request("stop").ok
