"""The club flashes of the simulated controller (issue #504, protocol 8, controller link section
13, and ``club_auto``, issue #286, protocol 9, section 14): a
shot that the radar started gives single club flashes, and the microphone edge starts the
ball flashes.

The tests set the clock of the simulator and run its steps themselves: no thread, no sleep. The
simulator is not the firmware: the decisions of the firmware have their own tests
(``software/firmware/test/test_host.c``, ``test_club_plan`` and ``test_club_model``).
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from test_sim_calframes import Rig as SimRig

from flopshot.core.settings_rules import plan_settings
from flopshot.link.protocol import Shot, dumps_record, parse_line
from flopshot.sim import console, records
from flopshot.sim import settings as cfg
from flopshot.sim.controller import CLUB_MIC_DELAY_US
from flopshot.sim.play import shift_shot_record

STREAM = ("camera_sync delay", "mic_wait_ms 150", "radar_post_ms 200")
CLUB = (*STREAM, "club_flash_count 16")
WIDTH = 12
#: The defaults that firmware 0.15.0 changed (issue #625). The tests start from the old values.
OLD = (
    "club_auto 0",
    "impact_margin_us 0",
    "mic_wait_ms 50",
    "radar_min_hz 1500",
    "club_flash_count 0",
)


class Rig(SimRig):
    def __init__(self, *settings: str, **kw: Any) -> None:
        super().__init__(*(OLD if kw.get("proto", cfg.LATEST) >= 11 else ()), *settings, **kw)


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


def test_the_old_defaults_give_the_shot_of_protocol_7() -> None:
    new, old = shot(Rig(gate=False)), shot(Rig(gate=False, proto=7))
    assert new.pop("club_flash_us") == [] and new.pop("club_flash_error") is None
    assert new.pop("ball_start") is None
    assert new.pop("club_speed_mps") is None and new.pop("impact_pred_us") is None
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
    for name in cfg.CLUB_NAMES - {cfg.OFFSET_NAME}:
        ack = rig.ask(f"set {name} 10")
        assert not ack["ok"] and ack["text"] == cfg.CLUB_IDLE_ONLY
    ack = Rig(gate=False, proto=10).ask("set impact_offset_mm 10")  # firmware 0.14.0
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


# ----- club_auto (protocol 9, controller link section 14) ------------------------------------

AUTO = (*STREAM, "club_flash_count 4", "club_auto 1")
KNOWN = records.SPEED_KNOWN_US
IMPACT = 60_228  # 7 ms + 676 / 12.7 m/s


def auto_shot(
    *settings: str,
    mps: float | None = 12.7,
    edge_us: int | None = None,
    halt: tuple[int, str] | None = None,
    **kw: Any,
) -> dict[str, Any]:
    rig = Rig(*AUTO, *settings, gate=False, **kw)
    rig.ctl.club_speed_mps = mps
    return shot(rig, halt=halt, edge_us=edge_us)


def flash(record: dict[str, Any]) -> tuple[int, int]:
    return record["flash"]["count"], record["flash"]["period_us"]


def test_the_club_speed_gives_the_times() -> None:
    r = auto_shot()
    assert r["club_speed_mps"] == 12.7 and r["impact_pred_us"] == r["radar_us"] + IMPACT
    assert after_radar(r, "club_flash_us") == [IMPACT - 3500 * k for k in (4, 3, 2, 1)]
    assert after_radar(r, "flash_us") == [IMPACT + 3500 * k for k in range(8)]
    assert flash(r) == (8, 3500) and r["ball_start"] == "predicted"
    assert (r["settings"]["flash_count"], r["settings"]["flash_period_us"]) == (8, 1750)
    parsed = parse_line(dumps_record(r))
    assert isinstance(parsed, Shot)
    assert (parsed.club_speed_mps, parsed.impact_pred_us) == (12.7, r["impact_pred_us"])
    lines = console.shot_lines("READY", 0, r)
    assert "Club speed (radar)   12.70 m/s" in lines
    assert any(line.startswith("Predicted impact") for line in lines)
    assert any("period 3500 us, delay" in line for line in lines)
    moved = shift_shot_record(copy.deepcopy(r), 5000)
    assert moved["impact_pred_us"] == r["impact_pred_us"] + 5000


@pytest.mark.parametrize(
    ("edge_us", "start", "first_us", "pattern", "club"),
    [
        (KNOWN - 1000, "mic", KNOWN - 1000, (8, 1750), 0),  # before the speed is known
        (55_000, "mic", 55_000, (8, 3500), 3),
        (IMPACT, "mic", IMPACT, (8, 3500), 4),
        (IMPACT + 1, "predicted", IMPACT, (8, 3500), 4),
    ],
)
def test_the_edge_has_priority(
    edge_us: int, start: str, first_us: int, pattern: tuple[int, int], club: int
) -> None:
    r = auto_shot(edge_us=edge_us)
    assert (r["ball_start"], after_radar(r, "flash_us")[0], flash(r)) == (start, first_us, pattern)
    assert len(r["club_flash_us"]) == club
    assert (r["club_speed_mps"] is None) is (r["impact_pred_us"] is None) is (club == 0)


@pytest.mark.parametrize("mps", [None, 39.3])
def test_with_no_value_the_settings_give_the_times(mps: float | None) -> None:
    r = auto_shot("club_delay_us 40000", mps=mps)
    assert after_radar(r, "club_flash_us") == [40_000 + 5000 * k for k in range(4)]
    assert after_radar(r, "flash_us") == [62_000 + 1750 * k for k in range(8)]
    assert r["club_speed_mps"] == mps and r["impact_pred_us"] is None and flash(r) == (8, 1750)
    # The default club_delay_us is before the time at which the speed is known.
    assert after_radar(auto_shot(mps=mps), "club_flash_us")[0] == KNOWN


@pytest.mark.parametrize(
    ("mps", "pattern", "club_us"),
    [  # 1.53 x the radar speed: 8.42, 9.95, 10.1, 15.3, 24.9, 25.1, 29.99, 30.01 m/s (issue #690)
        (5.5, (7, 4400), 5000),
        (6.5, (7, 4400), 5000),
        (6.6, (8, 3500), 3500),
        (10.0, (8, 3500), 3500),
        (16.3, (8, 3500), 3500),
        (16.4, (8, 2000), 1750),
        (19.6, (8, 2000), 1750),
        (19.62, (8, 1500), 1500),
    ],
)
def test_the_rows_of_the_table(mps: float, pattern: tuple[int, int], club_us: int) -> None:
    r = auto_shot(mps=mps)
    assert flash(r) == pattern
    assert r["club_flash_us"][1] - r["club_flash_us"][0] == club_us
    assert r["impact_pred_us"] - r["club_flash_us"][-1] == club_us


def test_flash_count_is_the_largest_number_of_ball_flashes() -> None:
    assert flash(auto_shot("flash_count 3")) == (3, 3500)
    assert flash(auto_shot("flash_count 16")) == (8, 3500)
    assert flash(auto_shot("flash_count 8", mps=5.5)) == (7, 4400)


def test_no_club_flashes_with_club_auto() -> None:
    r = auto_shot("club_flash_count 0")
    assert r["club_flash_us"] == [] and after_radar(r, "flash_us")[0] == IMPACT


def test_ball_predict_us_0_gives_no_predicted_start() -> None:
    r = auto_shot("ball_predict_us 0")
    assert r["flash_us"] == [] and r["flash_error"] == records.CLUB_NO_EDGE
    assert r["impact_pred_us"] == r["radar_us"] + IMPACT
    r = auto_shot("ball_predict_us 0", edge_us=90_000)
    assert after_radar(r, "flash_us")[0] == 90_000 and flash(r) == (8, 3500)


@pytest.mark.parametrize("wait_ms", [20, 60])
def test_a_mic_wait_ms_before_the_impact(wait_ms: int) -> None:
    r = auto_shot(f"mic_wait_ms {wait_ms}")
    assert r["flash_us"] == [] and r["flash_error"] == records.CLUB_NO_EDGE
    assert (r["club_speed_mps"] is None) is (wait_ms == 20)


def test_the_margin_moves_only_the_predicted_start() -> None:
    base, r = auto_shot(), auto_shot("impact_margin_us 11000")
    assert r["impact_pred_us"] == r["radar_us"] + IMPACT  # without the margin
    assert after_radar(r, "club_flash_us") == after_radar(base, "club_flash_us")
    assert after_radar(r, "flash_us") == [t + 11_000 for t in after_radar(base, "flash_us")]
    assert r["ball_start"] == "predicted" and flash(r) == (8, 3500)
    # 16 club flashes start late: no club flash comes in the margin.
    r = auto_shot("impact_margin_us 11000", "club_flash_count 16")
    assert after_radar(r, "club_flash_us") == [KNOWN + 3500 * k for k in range(9)]
    # With no predicted impact, the settings apply without the margin.
    assert after_radar(auto_shot("impact_margin_us 11000", mps=None), "flash_us")[0] == 62_000


@pytest.mark.parametrize(
    ("edge_us", "start", "first_us"),
    [
        (IMPACT + 5000, "mic", IMPACT + 5000),
        (IMPACT + 11_000, "mic", IMPACT + 11_000),
        (IMPACT + 11_001, "predicted", IMPACT + 11_000),
    ],
)
def test_an_edge_in_the_margin(edge_us: int, start: str, first_us: int) -> None:
    r = auto_shot("impact_margin_us 11000", edge_us=edge_us)
    assert (r["ball_start"], after_radar(r, "flash_us")[0]) == (start, first_us)
    assert flash(r) == (8, 3500) and len(r["club_flash_us"]) == 4


def test_a_start_with_the_margin_after_mic_wait_ms() -> None:
    margin = ("impact_margin_us 11000", "club_flash_count 16")
    r = auto_shot(*margin, "mic_wait_ms 72")
    assert after_radar(r, "flash_us")[0] == IMPACT + 11_000
    r = auto_shot(*margin, "mic_wait_ms 71")
    assert r["flash_us"] == [] and r["flash_error"] == records.CLUB_NO_EDGE
    assert after_radar(r, "club_flash_us")[-1] < IMPACT
    r = auto_shot(*margin, "mic_wait_ms 71", edge_us=IMPACT + 5000)
    assert r["ball_start"] == "mic"


#: The 19 hits of radar-detector-bench.md, section 10.2: the predicted time and the time of the
#: microphone edge after the detection, in 0.1 ms.
HITS = (
    (758, 865), (600, 574), (795, 752), (604, 656), (598, 640), (589, 646), (800, 869),
    (648, 638), (580, 591), (602, 580), (547, 549), (591, 605), (581, 572), (596, 635),
    (580, 559), (595, 529), (954, 1013), (540, 589), (601, 619),
)  # fmt: skip


@pytest.mark.parametrize(("margin_us", "early"), [(0, 12), (5000, 5), (11_000, 0)])
def test_the_predicted_starts_before_the_edge_of_the_19_hits(margin_us: int, early: int) -> None:
    starts = [
        auto_shot(
            f"impact_margin_us {margin_us}", mps=676 / (predicted / 10 - 7), edge_us=100 * edge
        )["ball_start"]
        for predicted, edge in HITS
    ]
    assert (starts.count("predicted"), starts.count("mic")) == (early, 19 - early)


def test_detector_v0_gives_the_shot_of_club_auto_0() -> None:
    def record(*settings: str) -> dict[str, Any]:
        r = auto_shot("radar_detector 0", *settings, edge_us=55_000)
        r["settings"].pop("club_auto")
        return r

    r = record()
    assert r == record("club_auto 0")
    assert r["club_speed_mps"] is None and after_radar(r, "club_flash_us")[0] == 30_000


@pytest.mark.parametrize(
    ("at_ms", "known", "club", "ball"), [(20, False, 0, 0), (50, True, 2, 0), (70, True, 4, 8)]
)
def test_a_stop_with_club_auto(at_ms: int, known: bool, club: int, ball: int) -> None:
    r = auto_shot(halt=(at_ms * 1000, "stop"))
    assert (len(r["club_flash_us"]), len(r["flash_us"])) == (club, ball)
    assert (r["club_speed_mps"] is not None) is known
    assert flash(r) == ((8, 3500) if known else (8, 1750))
    assert r["flash_error"] is None


def test_the_warning_of_club_auto() -> None:
    rig = Rig(gate=False, arm=None)
    assert rig.ask("set club_auto 1")["text"].endswith(cfg.CLUB_AUTO_WAIT)
    assert "Warning" not in rig.ask("set mic_wait_ms 140")["text"]
    assert rig.ask("set impact_margin_us 1")["text"].endswith(cfg.CLUB_AUTO_WAIT)
    assert "Warning" not in rig.ask("set mic_wait_ms 141")["text"]
    assert "Warning" not in rig.ask("set radar_detector 0")["text"]
    assert "Warning" not in rig.ask("set mic_wait_ms 50")["text"]
    assert rig.ask("set radar_detector 1")["text"].endswith(cfg.CLUB_AUTO_WAIT)
    assert not rig.ask("set club_auto 3")["ok"]
    assert not Rig(gate=False, arm=None, proto=9).ask("set club_auto 2")["ok"]
    assert not rig.ask("set impact_margin_us 50001")["ok"]
    assert not Rig(gate=False, arm=None, proto=8).ask("set club_auto 1")["ok"]
    # Firmware 0.12.0 has no warning after 'set radar_detector'.
    old = Rig("club_flash_count 16", gate=False, arm=None, proto=8)
    assert "Warning" not in old.ask("set radar_detector 1")["text"]


def test_protocol_8_has_no_club_auto() -> None:
    new, old = shot(Rig(*CLUB, gate=False)), shot(Rig(*CLUB, gate=False, proto=8))
    assert new.pop("club_speed_mps") is None and new.pop("impact_pred_us") is None
    assert new["settings"].pop("club_auto") == new["settings"].pop("impact_margin_us") == 0
    assert (new["settings"].pop("impact_offset_mm"), new["settings"].pop("mic_early_us")) == (
        50,
        7000,
    )
    assert new == old


# ----- club_auto 2, the radar curve (protocol 10, radar-impact-prediction.md) -----------------

PASS = 56_000  # after the radar detection
CURVE_IMPACT = PASS + 3937  # 50 mm at 12.7 m/s


def curve_shot(
    *settings: str,
    mps: float | None = 12.7,
    passed: int | None = PASS,
    edge_us: int | None = None,
    early: tuple[int, ...] = (),
    halt: tuple[int, str] | None = None,
    estimates: tuple[records.Estimate, ...] | None = None,
) -> dict[str, Any]:
    rig = Rig(*AUTO, "club_auto 2", *settings, gate=False)
    rig.ctl.club_estimates = estimates
    rig.ctl.club_speed_mps, rig.ctl.club_pass_after_us = mps, passed
    rig.ctl.club_early_edges_us = early
    return shot(rig, halt=halt, edge_us=edge_us)


def test_the_curve_gives_the_times() -> None:
    r = curve_shot()
    at = r["radar_us"]
    assert (r["club_speed_mps"], r["club_pass_us"] - at) == (12.7, PASS)
    assert r["impact_pred_us"] - at == CURVE_IMPACT and r["mic_early_ignored"] == 0
    assert after_radar(r, "club_flash_us") == [CURVE_IMPACT - 3500 * k for k in (4, 3, 2, 1)]
    assert after_radar(r, "flash_us")[0] == CURVE_IMPACT and flash(r) == (8, 3500)
    parsed = parse_line(dumps_record(r))
    assert isinstance(parsed, Shot)
    assert (parsed.club_pass_us, parsed.mic_early_ignored) == (r["club_pass_us"], 0)
    moved = shift_shot_record(copy.deepcopy(r), 5000)
    assert moved["club_pass_us"] == r["club_pass_us"] + 5000
    assert any(line.startswith("Club pass at radar") for line in console.shot_lines("READY", 0, r))


@pytest.mark.parametrize(
    ("mps", "pattern"), [(3.7, (8, 8500)), (5.2, (8, 8500)), (5.3, (7, 4400)), (5.5, (7, 4400))]
)
def test_a_slow_shot_gets_the_first_row(mps: float, pattern: tuple[int, int]) -> None:
    """The first row (issue #643): only ``club_auto`` 2 gives a speed below 5.24 m/s. The limit
    of 8 m/s at the impact is 5.23 m/s on the radar."""
    r = curve_shot(mps=mps)
    assert flash(r) == pattern and r["impact_pred_us"] is not None
    club = r["club_flash_us"]
    assert club[-1] - club[-2] == r["impact_pred_us"] - club[-1] == 5000


def test_the_offset_distance_changes_between_two_shots_of_an_arm() -> None:
    """Protocol 11 (issue #625). A shot uses the value that it had at its start."""
    rig = Rig(*AUTO, "club_auto 2", "impact_offset_mm 50", gate=False)
    rig.ctl.club_pass_after_us = PASS
    first = shot(rig, halt=(30_000, "set impact_offset_mm 90"))
    answer = next(r for r in rig.out.records() if r["t"] == "ack" and r["req"] == 99)
    assert not answer["ok"] and answer["text"] == cfg.OFFSET_IN_SHOT
    assert first["settings"]["impact_offset_mm"] == 50
    assert first["impact_pred_us"] - first["club_pass_us"] == 3937
    assert rig.ctl.armed
    ack = rig.ask("set impact_offset_mm 120")  # ready or in the lock-out
    assert ack["ok"] and ack["text"].splitlines()[1] == "The value applies from the next shot."
    second = shot(rig)
    assert second["settings"]["impact_offset_mm"] == 120
    assert second["impact_pred_us"] - second["club_pass_us"] == 9449


def test_the_offset_distance_moves_the_prediction() -> None:
    r = curve_shot("impact_offset_mm 120")
    assert r["impact_pred_us"] - r["club_pass_us"] == 9449  # 120 mm at 12.7 m/s
    assert curve_shot("impact_offset_mm 0")["impact_pred_us"] - r["radar_us"] == PASS


def test_with_too_little_time_fewer_club_flashes_come() -> None:
    r = curve_shot("club_flash_count 16")
    times = after_radar(r, "club_flash_us")
    assert times[-1] == CURVE_IMPACT - 3500 and times[0] >= KNOWN and len(times) == 8
    late = curve_shot(passed=KNOWN - 3000)  # the impact is 937 us after the estimate
    assert late["club_flash_us"] == [] and after_radar(late, "flash_us")[0] == KNOWN + 937


def test_an_early_edge_starts_nothing_and_the_next_one_can() -> None:
    early = CURVE_IMPACT - 10_000
    r = curve_shot(early=(early,), edge_us=CURVE_IMPACT - 1000)
    assert (r["ball_start"], r["mic_early_ignored"]) == ("mic", 1)
    assert after_radar(r, "flash_us")[0] == r["mic_us"] - r["radar_us"] == CURVE_IMPACT - 1000
    r = curve_shot(edge_us=early)  # no other edge: the predicted start, and the edge stays
    assert (r["ball_start"], r["mic_early_ignored"]) == ("predicted", 1)
    assert r["mic_us"] - r["radar_us"] == early
    assert after_radar(r, "flash_us")[0] == CURVE_IMPACT and len(r["club_flash_us"]) == 4
    r = curve_shot("mic_early_us 10000", edge_us=early)
    assert (r["ball_start"], r["mic_early_ignored"]) == ("mic", 0)
    r = curve_shot(edge_us=KNOWN - 1000)  # no prediction yet: the edge starts
    assert r["ball_start"] == "mic" and "mic_early_ignored" not in r


@pytest.mark.parametrize("kw", [{"passed": None}, {"mps": None}])
def test_with_no_curve_the_settings_give_the_times(kw: dict[str, Any]) -> None:
    r = curve_shot(**kw)
    assert "club_pass_us" not in r and "mic_early_ignored" not in r
    assert r["club_speed_mps"] is None and r["impact_pred_us"] is None
    # The controller waits 140 ms for an estimate, then the settings give the times.
    assert after_radar(r, "flash_us") == [140_000 + 1750 * k for k in range(8)]
    r = curve_shot(**kw, edge_us=70_000)
    assert r["ball_start"] == "mic" and after_radar(r, "flash_us")[0] == 70_000
    assert r["club_flash_us"] == []


def moving(*passes: int) -> tuple[records.Estimate, ...]:
    """One estimate each 5 ms from 31 ms, all with 10 m/s: the impact is 5 ms after the pass."""
    return tuple(records.Estimate(KNOWN + 5000 * k, p, 10.0) for k, p in enumerate(passes))


def values(r: dict[str, Any]) -> tuple[int | None, ...]:
    """The pass time, the predicted impact and the first ball flash, after the detection."""
    times = r.get("club_pass_us"), r["impact_pred_us"], next(iter(r["flash_us"]), None)
    return tuple(None if t is None else t - r["radar_us"] for t in times)


def test_the_start_of_the_ball_flashes_freezes_the_estimate() -> None:
    late = moving(50_000, 45_000, 44_000, 45_000, 60_000, 70_000)  # known until 56 ms
    # The estimate at 46 ms has its impact at 50 ms, and the next one comes at 51 ms.
    r = curve_shot(estimates=late)
    assert values(r) == (45_000, 50_000, 50_000) and r["ball_start"] == "predicted"
    r = curve_shot(estimates=late, edge_us=48_000)
    assert values(r) == (45_000, 50_000, 48_000) and r["ball_start"] == "mic"
    # An edge before the first estimate: the record has no estimate.
    r = curve_shot(estimates=late, edge_us=KNOWN - 1000)
    assert values(r) == (None, None, KNOWN - 1000) and r["club_speed_mps"] is None
    # No ball flashes: the last estimate stays.
    r = curve_shot("ball_predict_us 0", estimates=late)
    assert values(r) == (70_000, 75_000, None)


@pytest.mark.parametrize("mic", [0, 1])
def test_a_temporary_estimate_does_not_end_the_shot(mic: int) -> None:
    """Its predicted start is after ``mic_wait_ms`` (150 ms). The next one is good."""
    r = curve_shot(f"mic_enable {mic}", estimates=moving(148_000, 60_000))
    assert values(r) == (60_000, 65_000, 65_000)
    r = curve_shot(f"mic_enable {mic}", estimates=moving(148_000))
    assert values(r) == (148_000, 153_000, None)
    assert r["flash_error"] == (records.CLUB_NO_EDGE if mic else records.CLUB_MIC_OFF)
    assert records.club_end_us(r) - r["radar_us"] == 150_000


def test_no_predicted_start_can_save_a_shot_without_microphone() -> None:
    r = curve_shot("mic_enable 0", "ball_predict_us 0", estimates=moving(60_000, 61_000))
    assert values(r)[2] is None and r["flash_error"] == records.CLUB_MIC_OFF
    assert records.club_end_us(r) < r["radar_us"] + 150_000


def test_an_estimate_that_comes_after_its_own_impact_starts_the_flashes_at_once() -> None:
    r = curve_shot("club_flash_count 0", estimates=moving(50_000, 28_000))
    assert values(r) == (28_000, 33_000, KNOWN + 5000)
    assert records.predicted_us(r) == r["flash_us"][0]


def test_a_stop_keeps_the_last_estimate_before_it() -> None:
    r = curve_shot(halt=(38_000, "stop"), estimates=moving(60_000, 65_000, 70_000))
    assert values(r) == (65_000, 70_000, None) and r["flags"]["aborted"]


def test_the_edge_that_was_early_for_an_earlier_estimate_stays_ignored() -> None:
    # 44 ms is 11 ms before the impact of the first estimate, and 2 ms before that of the second.
    first = [records.Estimate(t, 50_000, 10.0) for t in (KNOWN, KNOWN + 5000, KNOWN + 10_000)]
    estimates = (*first, records.Estimate(45_000, 41_000, 10.0))
    r = curve_shot(estimates=estimates, edge_us=44_000)
    assert (r["ball_start"], r["mic_early_ignored"]) == ("predicted", 1)
    assert r["mic_us"] - r["radar_us"] == 44_000 and values(r)[2] == 46_000
    assert records.start_edge_us(r) is None and records.predicted_us(r) == r["flash_us"][0]


@pytest.mark.parametrize(("age", "start"), [(8000, "predicted"), (8001, "mic")])
def test_a_prediction_that_the_fit_does_not_confirm_refuses_no_edge(age: int, start: str) -> None:
    """Firmware 0.16.0 (issue #690): a fast swing whose first estimate was that of a slow one."""
    r = curve_shot(estimates=(records.Estimate(KNOWN, 90_000, 10.0),), edge_us=KNOWN + age)
    assert r["ball_start"] == start


@pytest.mark.parametrize(
    ("edge_us", "pattern"), [(20_000, (8, 1500)), (26_000, (8, 1500)), (60_000, (8, 2000))]
)
def test_the_time_to_an_early_start_gives_the_row(edge_us: int, pattern: tuple[int, int]) -> None:
    """Firmware 0.16.0 (issue #690): also if the time gives a speed above the table (20 ms)."""
    r = curve_shot(estimates=(records.Estimate(11_000, 120_000, 3.7),), edge_us=edge_us)
    assert r["ball_start"] == "mic" and r["club_fast"] is True and flash(r) == pattern


@pytest.mark.parametrize("mps", [31.26, 31.28])
def test_an_estimate_at_the_end_of_the_table_refuses_no_edge(mps: float) -> None:
    """Firmware 0.16.0 (issue #690): the swing is possibly faster, and the prediction late."""
    r = curve_shot(mps=mps, edge_us=CURVE_IMPACT - 15_000)
    fast = mps > 31.27
    assert r["ball_start"] == ("mic" if fast else "predicted") and flash(r) == (8, 1500)
    assert r.get("club_fast") is (True if fast else None)
    parsed = parse_line(dumps_record(r))
    assert isinstance(parsed, Shot) and parsed.club_fast is fast
    lines = console.shot_lines("READY", 0, r)
    assert any("too low" in line for line in lines) is fast


def test_the_impact_before_the_pass() -> None:
    """Firmware 0.16.0 (issue #690): a negative distance. The edge of the impact starts."""
    values = ("impact_offset_mm -110", "impact_margin_us 5000")
    r = curve_shot(*values, mps=11.0, edge_us=PASS - 10_000 + 1400)
    assert r["ball_start"] == "mic" and r["impact_pred_us"] == r["club_pass_us"] - 10_000
    r = curve_shot("impact_offset_mm -110", mps=11.0)
    assert after_radar(r, "flash_us")[0] == PASS - 10_000


def test_the_microphone_listens_again_2_ms_after_an_early_edge() -> None:
    early = CURVE_IMPACT - 8000
    r = curve_shot(early=(early, early + 1500), edge_us=CURVE_IMPACT)
    assert (r["mic_early_ignored"], r["ball_start"]) == (1, "mic")  # 1500 us later: not seen
    assert r["mic_us"] - r["radar_us"] == CURVE_IMPACT


def test_the_warning_of_the_curve_has_its_own_limit() -> None:
    rig = Rig("mic_wait_ms 173", gate=False, arm=None)
    assert rig.ask("set club_auto 2")["text"].endswith(cfg.CLUB_CURVE_WAIT)  # 173.587 ms
    assert "Warning" not in rig.ask("set mic_wait_ms 174")["text"]
    assert rig.ask("set impact_offset_mm 100")["text"].endswith(cfg.CLUB_CURVE_WAIT)


@pytest.mark.parametrize(("at_ms", "known"), [(20, False), (50, True)])
def test_a_stop_with_the_curve(at_ms: int, known: bool) -> None:
    r = curve_shot(halt=(at_ms * 1000, "stop"))
    assert ("club_pass_us" in r) is known and r["flash_us"] == []


@pytest.mark.parametrize("value", ["club_auto 0", "club_auto 1"])
def test_the_other_choices_do_not_change(value: str) -> None:
    """The same shot as firmware 0.13.0, also with an early edge and other new settings."""

    def one(proto: int) -> dict[str, Any]:
        rig = Rig(*AUTO, value, gate=False, proto=proto)
        rig.ctl.club_early_edges_us = (40_000,)
        r = shot(rig)
        for name in ("impact_offset_mm", "mic_early_us"):
            r["settings"].pop(name, None)
        return r

    assert one(10) == one(9)


def test_the_defaults_of_firmware_0_15_0_give_a_predicted_shot() -> None:
    """No setting is necessary (issue #625): the edge until 5 ms after the predicted impact starts
    the ball flashes, else the prediction plus 5 ms. 4 club flashes come before the impact. The
    microphone and ``trig`` start a shot as before, with no club flash."""
    for edge_us, start, first_us in (
        (CURVE_IMPACT + 4999, "mic", CURVE_IMPACT + 4999),
        # A club flash started 1 us before this edge: its 12 us and the gap (R3) come first.
        (CURVE_IMPACT - 6999, "mic", CURVE_IMPACT - 7000 + 12 + 420),
        (None, "predicted", CURVE_IMPACT + 5000),
    ):
        rig = SimRig(gate=False)
        rig.ctl.club_speed_mps, rig.ctl.club_pass_after_us = 12.7, PASS
        r = shot(rig, edge_us=edge_us)
        shutter = max(r[f"shutter_{c}"]["open_us"] for c in "ab") - r["radar_us"]
        assert shutter < first_us  # camera_sync strobe, the default
        assert (r["ball_start"], after_radar(r, "flash_us")[0]) == (start, first_us)
        assert r["impact_pred_us"] == r["radar_us"] + CURVE_IMPACT
        # The last one is one period (3500 us) before the predicted impact.
        club = [CURVE_IMPACT - k * 3500 for k in (4, 3, 2, 1)]
        assert after_radar(r, "club_flash_us") == [t for t in club if t < first_us]
    for trigger in ("mic", "manual"):
        r = shot(SimRig(gate=False), trigger)
        assert r["ball_start"] is None and len(r["flash_us"]) == 8 and r["club_flash_us"] == []
