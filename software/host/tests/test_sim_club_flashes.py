"""The club flashes of the simulated controller (issue #504, protocol 8, controller link section
13): a shot that the radar started gives single club flashes, and the microphone edge starts the
ball flashes.

The tests set the clock of the simulator and run its steps themselves: no thread, no sleep. The
simulator is not the firmware: the decisions of the firmware have their own tests
(``software/firmware/test/test_host.c``, ``test_club_plan`` and ``test_club_model``).
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from test_sim_calframes import Rig

from flopshot.core.settings_rules import plan_settings
from flopshot.link.protocol import Shot, dumps_record, parse_line
from flopshot.sim import console, records
from flopshot.sim import settings as cfg
from flopshot.sim.controller import CLUB_MIC_DELAY_US
from flopshot.sim.play import shift_shot_record

STREAM = ("camera_sync delay", "mic_wait_ms 150", "radar_post_ms 200")
CLUB = (*STREAM, "club_flash_count 16")
WIDTH = 12


def shot(
    rig: Rig,
    trigger: str = "radar",
    halt: tuple[int, str] | None = None,
    edge_us: int | None = CLUB_MIC_DELAY_US,
) -> dict[str, Any]:
    """The ``shot`` record of one shot. ``halt``: a command at this time after the trigger.
    ``edge_us``: the microphone edge after the radar detection with club flashes, None: no edge."""
    rig.ctl.club_mic_delay_us = edge_us
    if trigger == "manual":
        assert rig.ask("trig")["ok"]
    else:
        assert rig.ctl.inject_shot(trigger)
    if halt is not None:
        rig.run(halt[0])
        if halt[1] == "fault":
            rig.ctl.inject_fault()
        else:
            rig.ctl.handle_line(f"@99 {halt[1]}")  # in the ball flashes, the ack comes later
    rig.run(1_200_000)
    return [r for r in rig.out.records() if r["t"] == "shot"][-1]


def after_radar(record: dict[str, Any], key: str) -> list[int]:
    return [t - record["radar_us"] for t in record[key]]


def test_the_club_flashes_then_the_ball_flashes() -> None:
    r = shot(Rig(*CLUB, gate=False))
    assert r["mic_us"] - r["radar_us"] == CLUB_MIC_DELAY_US == 60_000
    # 30 ms after the radar detection, then each 5 ms, and none at or after the edge.
    assert after_radar(r, "club_flash_us") == [30_000 + 5000 * k for k in range(6)]
    assert after_radar(r, "flash_us") == [60_000 + 1750 * k for k in range(8)]
    assert r["frame_flash_us"] == [r["flash_us"]]  # the ball flashes only
    assert r["club_flash_error"] is None and r["flash_error"] is None
    assert r["flags"]["mic_seen"] and r["flags"]["flashes_in_exposure"] is None
    parsed = parse_line(dumps_record(r))
    assert isinstance(parsed, Shot)
    assert parsed.club_flash_us == r["club_flash_us"] and parsed.club_flash_error is None
    assert parsed.ball_start == r["ball_start"] == "mic"


def test_rule_r3_after_the_last_club_flash() -> None:
    # The last club flash comes 100 us before the edge.
    r = shot(Rig(*CLUB, "club_delay_us 59900", gate=False))
    assert after_radar(r, "club_flash_us") == [59_900]
    assert after_radar(r, "flash_us")[0] == 59_900 + WIDTH + 420


def test_no_edge_in_mic_wait_ms_gives_no_ball_flashes() -> None:
    rig = Rig("camera_sync delay", "club_flash_count 3", gate=False)  # mic_wait_ms 50, the default
    r = shot(rig)
    assert after_radar(r, "club_flash_us") == [30_000, 35_000, 40_000]
    assert r["flash_us"] == [] and r["frame_flash_us"] == [[]]
    assert r["flash_error"] == records.CLUB_NO_EDGE and r["ball_start"] is None
    assert r["mic_us"] is None and not r["flags"]["mic_seen"]
    r = shot(Rig(*CLUB, "mic_enable 0", "ball_predict_us 0", gate=False))
    assert len(r["club_flash_us"]) == 16 and r["flash_us"] == []
    assert r["flash_error"] == records.CLUB_MIC_OFF


def test_no_edge_gives_the_predicted_ball_flashes() -> None:
    rig = Rig(*CLUB, gate=False)
    r = shot(rig, edge_us=None)
    assert after_radar(r, "club_flash_us") == [30_000 + 5000 * k for k in range(7)]
    assert after_radar(r, "flash_us") == [62_000 + 1750 * k for k in range(8)]
    assert r["ball_start"] == "predicted" and r["flash_error"] is None
    assert r["mic_us"] is None and not r["flags"]["mic_seen"]
    assert "Flashes started by   predicted" in console.shot_lines("READY", 0, r)
    parsed = parse_line(dumps_record(r))
    assert isinstance(parsed, Shot) and parsed.ball_start == "predicted"
    # With mic_enable 0 no edge can come: the same flashes.
    off = shot(Rig(*CLUB, "mic_enable 0", gate=False))
    assert after_radar(off, "flash_us") == after_radar(r, "flash_us")
    assert off["ball_start"] == "predicted"


@pytest.mark.parametrize(
    ("edge_us", "start", "first_us", "in_record"),
    [
        (61_999, "mic", 61_999, True),
        (62_000, "mic", 62_000, True),
        (62_001, "predicted", 62_000, True),  # ignored, but the record has its time
        (150_000, "predicted", 62_000, True),
        (150_001, "predicted", 62_000, False),  # after mic_wait_ms
    ],
)
def test_the_edge_near_the_predicted_time(
    edge_us: int, start: str, first_us: int, in_record: bool
) -> None:
    r = shot(Rig(*CLUB, gate=False), edge_us=edge_us)
    assert (r["ball_start"], after_radar(r, "flash_us")[0]) == (start, first_us)
    assert r["mic_us"] == (r["radar_us"] + edge_us if in_record else None)
    assert r["flags"]["mic_seen"] is in_record


@pytest.mark.parametrize(
    ("settings", "club", "first_us"),
    [
        (("ball_predict_us 1000",), [], 1000),  # before the first club flash
        (("club_delay_us 62000",), [], 62_000),  # no club flash at the predicted time
        (("club_delay_us 61990",), [61_990], 61_990 + WIDTH + 420),  # rule R3
        (("mic_wait_ms 62", "club_flash_count 1"), [30_000], 62_000),
        (("ball_predict_us 0", "club_flash_count 1"), [30_000], None),  # off
        (("mic_wait_ms 61", "club_flash_count 1"), [30_000], None),  # later than mic_wait_ms
    ],
)
def test_the_predicted_time(
    settings: tuple[str, ...], club: list[int], first_us: int | None
) -> None:
    r = shot(Rig(*CLUB, *settings, gate=False), edge_us=None)
    assert after_radar(r, "club_flash_us") == club
    if first_us is None:
        assert r["flash_us"] == [] and r["ball_start"] is None
        assert r["flash_error"] == records.CLUB_NO_EDGE
    else:
        assert after_radar(r, "flash_us")[0] == first_us and len(r["flash_us"]) == 8
        assert r["ball_start"] == "predicted" and r["flash_error"] is None


def test_the_predicted_ball_flashes_obey_rule_r15() -> None:
    rig = Rig(*CLUB, "flash_count 16", "ball_predict_us 110000", gate=False)
    for _ in range(2):  # the second shot comes after the lock-out
        r = shot(rig, edge_us=None)
        assert len(r["club_flash_us"]) == len(r["flash_us"]) == 16
        assert r["ball_start"] == "predicted" and r["club_flash_error"] is None
    rig.ctl._shot_starts.extend([rig.clock.us] * 28)
    r = shot(rig, edge_us=None)
    assert r["flash_us"] == [] and r["ball_start"] is None
    assert r["flash_error"] == records.SHOT_BUDGET


@pytest.mark.parametrize(
    ("at_ms", "command", "ball", "error"),
    [
        (42, "stop", 0, None),
        (42, "disarm", 0, records.NOT_ARMED),
        (65, "stop", 8, None),
    ],
)
def test_a_halt_with_the_predicted_ball_flashes(
    at_ms: int, command: str, ball: int, error: str | None
) -> None:
    r = shot(Rig(*CLUB, gate=False), halt=(at_ms * 1000, command), edge_us=None)
    assert (len(r["flash_us"]), r["flash_error"]) == (ball, error)
    assert r["ball_start"] == ("predicted" if ball else None)


def test_the_warning_for_a_short_microphone_wait() -> None:
    rig = Rig(gate=False, arm=None)
    assert "Warning" not in rig.ask("set mic_wait_ms 20")["text"]  # no club flashes
    ack = rig.ask("set club_flash_count 16")
    assert ack["ok"] and ack["text"].endswith(cfg.CLUB_SHORT_WAIT)
    assert rig.ask("set mic_wait_ms 61")["text"].endswith(cfg.CLUB_SHORT_WAIT)
    assert "Warning" not in rig.ask("set mic_wait_ms 62")["text"]  # the predicted ball flashes
    assert rig.ask("set ball_predict_us 0")["ok"]
    assert rig.ask("set mic_wait_ms 105")["text"].endswith(cfg.CLUB_SHORT_WAIT)
    assert "Warning" not in rig.ask("set mic_wait_ms 106")["text"]


@pytest.mark.parametrize("trigger", ["mic", "manual"])
@pytest.mark.parametrize("sync", ["delay", "strobe"])
def test_the_other_shots_do_not_change(trigger: str, sync: str) -> None:
    def record(count: int) -> dict[str, Any]:
        rig = Rig(*STREAM, f"camera_sync {sync}", f"club_flash_count {count}", gate=False)
        r = shot(rig, trigger)
        r["settings"].pop("club_flash_count")
        return r

    r = record(16)
    assert r == record(0)
    assert len(r["flash_us"]) == 8 and r["club_flash_us"] == [] and r["club_flash_error"] is None
    assert r["ball_start"] is None


def test_the_default_gives_the_shot_of_protocol_7() -> None:
    new, old = shot(Rig(gate=False)), shot(Rig(gate=False, proto=7))
    assert new.pop("club_flash_us") == [] and new.pop("club_flash_error") is None
    assert new.pop("ball_start") is None
    for name in cfg.CLUB_NAMES:
        del new["settings"][name]
    assert new == old


def test_camera_sync_strobe_waits_for_the_shutters() -> None:
    settings = (*CLUB, "camera_sync strobe", "club_delay_us 0")
    r = shot(Rig(*settings, gate=False))
    assert r["club_flash_us"][0] > max(r[f"shutter_{c}"]["open_us"] for c in "ab")
    assert isinstance(r["flags"]["flashes_in_exposure"], bool)
    r = shot(Rig(*settings, gate=False, cameras=False))  # the time-out: no flash, as before
    assert r["club_flash_us"] == r["flash_us"] == []
    assert r["flash_error"] == records.SHUTTER_TIMEOUT_TEXT


def test_rule_r15() -> None:
    """16 club flashes and 16 ball flashes obey it. With earlier flashes, the record has the
    reason of each refusal."""
    rig = Rig(*CLUB, "flash_count 16", "club_flash_period_us 1000", gate=False)
    r = shot(rig)
    assert len(r["club_flash_us"]) == len(r["flash_us"]) == 16
    assert r["club_flash_error"] is None and r["flash_error"] is None
    r = shot(rig)  # after the lock-out
    assert len(r["club_flash_us"]) == len(r["flash_us"]) == 16
    rig.ctl._shot_starts.extend([rig.clock.us] * 28)
    r = shot(rig)
    assert len(r["club_flash_us"]) == 4 and r["flash_us"] == []
    assert r["club_flash_error"] == r["flash_error"] == records.SHOT_BUDGET


@pytest.mark.parametrize(
    ("at_ms", "command", "club", "ball", "club_error", "error"),
    [
        (42, "stop", 3, 0, None, None),
        (42, "disarm", 3, 0, records.NOT_ARMED, records.NOT_ARMED),
        (42, "fault", 3, 0, records.FAULT_LATCHED, records.FAULT_LATCHED),
        (65, "stop", 6, 8, None, None),  # in the ball flashes: they are one sequence
    ],
)
def test_a_halt_in_the_shot(
    at_ms: int, command: str, club: int, ball: int, club_error: str | None, error: str | None
) -> None:
    r = shot(Rig(*CLUB, gate=False), halt=(at_ms * 1000, command))
    assert (len(r["club_flash_us"]), len(r["flash_us"])) == (club, ball)
    assert (r["club_flash_error"], r["flash_error"]) == (club_error, error)
    assert r["flags"]["aborted"] is (command == "stop")


def test_the_settings_change_only_in_idle() -> None:
    rig = Rig(gate=False)
    for name in cfg.CLUB_NAMES:
        ack = rig.ask(f"set {name} 10")
        assert not ack["ok"] and ack["text"] == cfg.CLUB_IDLE_ONLY
    assert not Rig(gate=False, arm=None, proto=7).ask("set club_flash_count 1")["ok"]


def test_the_period_obeys_the_rules_with_the_width_of_the_ball_flashes() -> None:
    rig = Rig(gate=False, arm=None)
    assert rig.ask("set club_flash_period_us 431")["text"] == f"Refused: {cfg.BAD_CLUB_GAP}"
    assert rig.ask("set club_flash_period_us 432")["ok"]
    assert not rig.ask("set flash_width_us 13")["ok"]
    assert rig.ask("set club_flash_period_us 40000")["ok"]
    assert rig.ask("set club_flash_count 14")["text"] == f"Refused: {cfg.BAD_LENGTH}"
    # The app has the same rule (core/settings_rules.py).
    ranges = {
        n: {"min": lo, "max": hi} for n, (lo, hi) in cfg.ranges().items() if n in cfg.CLUB_NAMES
    }
    plan = plan_settings(cfg.default_settings(), ranges, {"club_flash_period_us": 431})
    assert not plan.send and cfg.BAD_CLUB_GAP in plan.problems["club_flash_period_us"]


def test_the_console_shows_the_club_flashes() -> None:
    rig = Rig(*CLUB, gate=False)
    r = shot(rig)
    lines = console.shot_lines("READY", 0, r)
    assert "Club flashes         6 of 16, period 5000 us, delay 30000 us" in lines
    assert sum(line.startswith("  club flash") for line in lines) == 6
    assert "Flashes in exposure  not known" in lines
    old = shot(Rig(gate=False, proto=7))
    assert not any("lub" in line for line in console.shot_lines("READY", 0, old))


def test_the_state_in_the_shot() -> None:
    r = shot(Rig("camera_sync delay", "club_flash_count 3", gate=False))
    end = r["radar_us"] + 50_000
    assert console.shot_state(r, None, end - 1) == "FLASH"
    assert console.shot_state(r, None, end) == "COLLECT"


def test_the_player_moves_the_club_flashes() -> None:
    r = shot(Rig(*CLUB, gate=False))
    moved = shift_shot_record(copy.deepcopy(r), 5000)
    assert moved["club_flash_us"] == [t + 5000 for t in r["club_flash_us"]]
