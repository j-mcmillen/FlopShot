"""The record of a ``result`` of OpenGolfSim (issue #577, docs/opengolfsim-output.md, section 2.1).

The real bridge and the real output send to the simulated OpenGolfSim (``ogs_server``) on a free
port. The app gives a result a record only when ``data.shot`` of the result has the five values of
the shots of exactly one record. Each other result has no record: the app does not guess."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from ogs_server import SILENT, Message, SimOpenGolfSim, refusal
from test_opengolfsim_integration import _analysis, _shot_record, _wait

from flopshot.output.integration import (
    OpenGolfSimBridge,
    OpenGolfSimConfig,
    OpenGolfSimSnapshot,
    _Attempt,
    _carry_m,
    _shot_key,
)
from flopshot.output.opengolfsim import OpenGolfSimShot, SendKind, SendResult
from flopshot.output.sendstate import RecordSendState

TEST_SHOT = OpenGolfSimShot(150.0, 12.5, 0.0, 2500.0, 0.0)


class ResultRig:
    """A bridge with the real output, connected to the simulated OpenGolfSim."""

    def __init__(self, ogs: SimOpenGolfSim, folder: Path) -> None:
        self.ogs = ogs
        self.folder = folder
        self.snaps: list[OpenGolfSimSnapshot] = []
        self.results = 0
        self.bridge = OpenGolfSimBridge(self.config(), on_status=self.snaps.append)
        self.connected(1)

    def config(self, **values: Any) -> OpenGolfSimConfig:
        base = {"enabled": True, "host": self.ogs.host, "port": self.ogs.port, "timeout_s": 2.0}
        return OpenGolfSimConfig(**{**base, **values})

    def connected(self, count: int) -> None:
        self.ogs.wait_connections(count)
        assert _wait(lambda: self.bridge.snapshot().connected, 5.0)

    def shot(
        self, number: int, speed_mps: float = 60.0, *, wait: bool = True, **values: Any
    ) -> Message:
        """Send record ``number``. Gives the shot line that the simulator got."""
        count = len(self.ogs.shots) + 1
        folder = self.folder / f"{number:04d}_shot"
        folder.mkdir(exist_ok=True)
        data = _analysis(ball_speed_mps=(speed_mps, "measured"), **values)
        (folder / "analysis.json").write_text(json.dumps(data), encoding="utf-8")
        assert self.bridge.on_analysis_written(_shot_record(number), folder)
        line = self.ogs.wait_shots(count)[count - 1]
        if wait:
            self.outcome(number)
        return line

    def again(self, number: int) -> Message:
        count = len(self.ogs.shots) + 1
        folder = self.folder / f"{number:04d}_shot"
        assert self.bridge.send_again(_shot_record(number), folder, confirmed=True)
        line = self.ogs.wait_shots(count)[count - 1]
        self.outcome(number)
        return line

    def outcome(self, number: int) -> None:
        def done() -> bool:
            send = self.bridge.record_send(number)
            return send is not None and send.state is not RecordSendState.PENDING

        assert _wait(done, 5.0)

    def result(self, shot: Any = None, **values: Any) -> int | None:
        """OpenGolfSim sends a result. Gives the record that the app reports for it. The total is
        different in each result: it tells when the app has this one."""
        self.results += 1
        total = 300.0 + self.results
        assert self.ogs.push_result(shot, total=total, **values) == 1
        assert _wait(lambda: (self.bridge.snapshot().last_result or {}).get("total") == total, 5.0)
        return self.bridge.snapshot().last_result_record

    def carries(self) -> dict[int, float | None]:
        return {send.record: send.carry_m for send in self.bridge.snapshot().sends}


@pytest.fixture
def ogs() -> Iterator[SimOpenGolfSim]:
    with SimOpenGolfSim() as server:
        yield server


@pytest.fixture
def rig(ogs: SimOpenGolfSim, tmp_path: Path) -> Iterator[ResultRig]:
    made = ResultRig(ogs, tmp_path)
    yield made
    made.bridge.close()


# ------------------------------------------------------------------ a proved result


def test_a_result_with_the_values_of_a_shot_names_its_record(rig: ResultRig) -> None:
    line = rig.shot(1)
    assert rig.carries() == {1: None} and rig.bridge.snapshot().last_result_record is None
    assert rig.result(line, carry=196.07) == 1
    assert rig.carries() == {1: 196.07}
    assert rig.snaps[-1].last_result_record == 1 and rig.snaps[-1].sends[0].carry_m == 196.07


def test_two_shots_and_their_results_in_each_sequence(rig: ResultRig) -> None:
    """The results come after the two shots, the last one first: the sequence is not used."""
    one, two = rig.shot(1, 60.0), rig.shot(2, 60.01)
    assert rig.result(two, carry=202.0) == 2
    assert rig.carries() == {1: None, 2: 202.0}
    assert rig.result(one, carry=201.0) == 1
    assert rig.carries() == {1: 201.0, 2: 202.0}


def test_a_late_result_of_an_older_shot_does_not_go_to_the_newer_shot(rig: ResultRig) -> None:
    one = rig.shot(1, 60.0)
    rig.shot(2, 61.0)
    assert rig.result(one, carry=150.0) == 1
    assert rig.carries() == {1: 150.0, 2: None}


def test_a_result_that_comes_before_the_answer_to_the_shot(rig: ResultRig) -> None:
    rig.ogs.on_shot(SILENT)
    line = rig.shot(1, wait=False)
    assert rig.result(line, carry=150.0) == 1  # the output waits for the answer now
    rig.outcome(1)
    assert rig.carries() == {1: 150.0}  # the outcome keeps the carry


def test_a_result_after_a_reconnect(rig: ResultRig) -> None:
    one = rig.shot(1, 60.0)
    rig.ogs.close_connections()
    rig.ogs.wait_connections(2, timeout=10.0)
    rig.ogs.wait_open(1)
    assert rig.result(one, carry=150.0) == 1


def test_a_result_after_the_output_was_off(rig: ResultRig) -> None:
    """While the output is off no result comes to the app. After it is on again, a result still
    names its record by its values."""
    one, two = rig.shot(1, 60.0), rig.shot(2, 61.0)
    rig.bridge.configure(rig.config(enabled=False))
    rig.ogs.wait_open(0)
    assert rig.ogs.push_result(one, carry=150.0) == 0
    assert rig.bridge.snapshot().last_result is None and rig.carries() == {1: None, 2: None}
    rig.bridge.configure(rig.config())
    rig.connected(2)
    assert rig.result(two, carry=160.0) == 2
    assert rig.carries() == {1: None, 2: 160.0}


def test_a_late_event_of_a_retired_output_is_not_used(rig: ResultRig) -> None:
    line = rig.shot(1)
    assert line.data is not None
    old = rig.bridge._generation
    rig.bridge.configure(rig.config(enabled=False))
    event = {"type": "result", "data": {"result": {"carry": 1.0}, "shot": line.data["shot"]}}
    rig.bridge._handle_output_event(event, old)
    assert rig.bridge.snapshot().last_result is None and rig.carries() == {1: None}


def test_a_shot_that_was_sent_two_times_has_one_record(rig: ResultRig) -> None:
    """The two attempts have the same values: the record is sure for each of the two results."""
    one = rig.shot(1)
    two = rig.again(1)
    assert rig.result(one, carry=150.0) == 1
    assert rig.result(two, carry=151.0) == 1
    assert rig.carries() == {1: 151.0}
    assert rig.result(two, carry=99.0) is None  # two shots take two results
    assert rig.carries() == {1: 151.0}


def test_the_late_result_of_the_first_attempt_does_not_replace_the_second(rig: ResultRig) -> None:
    spin = {"spin_rate_rpm": (None, "none")}
    rig.bridge.configure(rig.config(spin_if_none="default", spin_default_rpm=3000.0))
    one = rig.shot(1, **spin)
    rig.bridge.configure(rig.config(spin_if_none="zero"))
    two = rig.again(1)
    assert one.data is not None and two.data is not None
    assert one.data["shot"] != two.data["shot"]
    assert rig.result(two, carry=151.0) == 1
    assert rig.result(one, carry=150.0) == 1  # the record is right, but the attempt is older
    assert rig.carries() == {1: 151.0}


def spin_of(rig: ResultRig, rpm: float) -> None:
    """The next shots without a spin go with ``rpm``."""
    rig.bridge.configure(rig.config(spin_if_none="default", spin_default_rpm=rpm))


def test_the_carry_belongs_to_the_newest_attempt_with_the_same_values(rig: ResultRig) -> None:
    """Attempts 1 and 3 have the values A, attempt 2 has the values B. The result of attempt 1
    was lost."""
    spin_of(rig, 3000.0)
    rig.shot(1, spin_rate_rpm=(None, "none"))
    spin_of(rig, 2000.0)
    two = rig.again(1)
    assert rig.result(two, carry=151.0) == 1
    spin_of(rig, 3000.0)
    three = rig.again(1)
    assert rig.carries() == {1: 151.0}
    assert rig.result(three, carry=170.0) == 1
    assert rig.carries() == {1: 170.0}


def test_an_attempt_that_opengolfsim_refused_does_not_keep_a_carry(rig: ResultRig) -> None:
    """The late result of attempt 1 comes while attempt 3 (the same values) has no answer. Then
    OpenGolfSim refuses attempt 3: attempt 2 is the newest attempt that it has."""
    spin_of(rig, 3000.0)
    one = rig.shot(1, spin_rate_rpm=(None, "none"))
    spin_of(rig, 2000.0)
    assert rig.result(rig.again(1), carry=151.0) == 1
    spin_of(rig, 3000.0)
    key = _shot_key(one.data["shot"] if one.data else None)
    with rig.bridge._lock:
        token = rig.bridge._add_pending_locked(
            rig.bridge._pending_locked(rig.bridge._sends[1].shot, 1, (), _Attempt(3))
        )
        rig.bridge._played_shots[token].key = key
    assert rig.result(one, carry=150.0) == 1
    rig.bridge._handle_shot_status(
        token, SendResult(SendKind.REFUSED, "refused"), rig.bridge._generation
    )
    assert rig.carries() == {1: 151.0}


# ------------------------------------------------------------------ no proof: no record


def test_a_result_without_the_values_of_the_shot_has_no_record(rig: ResultRig) -> None:
    """Also when only one shot was sent, immediately before the result."""
    rig.shot(1)
    assert rig.result() is None
    assert rig.bridge.snapshot().last_result is not None  # the tab still shows it
    assert rig.carries() == {1: None}


def test_a_result_of_a_shot_that_the_app_did_not_send(rig: ResultRig) -> None:
    line = rig.shot(1)
    assert line.data is not None
    for name, value in line.data["shot"].items():  # each of the five values counts
        assert rig.result({**line.data["shot"], name: value + 0.01}) is None, name
    assert rig.carries() == {1: None}
    # The program played the shot one more time: the second result is not of a sent shot.
    assert rig.result(line, carry=150.0) == 1
    assert rig.result(line, carry=99.0) is None
    assert rig.carries() == {1: 150.0}


def test_the_next_32_bit_float_of_a_value_is_not_the_value(rig: ResultRig) -> None:
    """There is no tolerance, not even the smallest one."""
    line = rig.shot(1, spin_axis_deg=(1.3, "measured"))
    assert line.data is not None
    shot = line.data["shot"]
    assert len(shot) == 5 and all(shot.values())
    for name, value in shot.items():
        for end in (-np.inf, np.inf):
            near = float(np.nextafter(np.float32(value), np.float32(end)))
            assert near != float(np.float32(value))
            assert rig.result({**shot, name: near}) is None, (name, near)
    assert rig.carries() == {1: None}
    assert rig.result(line, carry=150.0) == 1  # the shot still waits for its result


def test_two_records_that_are_equal_only_as_32_bit_floats_give_no_record(rig: ResultRig) -> None:
    """The result has 32-bit floats: it cannot tell which of the two records it belongs to, also
    when it has exactly the value of record 1."""
    one = rig.shot(1, vla_deg=(14.0, "measured"))
    two = rig.shot(2, vla_deg=(14.0 + 1e-8, "measured"))
    assert one.data is not None and two.data is not None
    assert one.data["shot"] != two.data["shot"]
    assert rig.result(one) is None and rig.result(two) is None
    assert rig.carries() == {1: None, 2: None}


def test_the_record_goes_with_its_result(rig: ResultRig) -> None:
    """A result without a proof does not keep the record of the result before it."""
    line = rig.shot(1)
    assert rig.result(line, carry=150.0) == 1
    assert rig.result(carry=99.0) is None
    assert rig.carries() == {1: 150.0}


def test_two_records_with_the_same_values_give_no_record(rig: ResultRig) -> None:
    one = rig.shot(1)
    rig.shot(2)
    assert rig.result(one) is None and rig.carries() == {1: None, 2: None}


def test_a_test_shot_has_no_record(rig: ResultRig) -> None:
    assert rig.bridge.send_test_shot(TEST_SHOT)
    (line,) = rig.ogs.wait_shots(1)
    assert _wait(lambda: rig.bridge.snapshot().last_test_shot is not None, 5.0)
    assert rig.result(line) is None
    # A record with the values of the test shot is not proved either.
    values = {"vla_deg": (12.5, "measured"), "hla_deg": (0.0, "measured")}
    line = rig.shot(1, 150.0 * 0.44704, spin_rate_rpm=(2500.0, "measured"), **values)
    assert rig.result(line) is None and rig.carries() == {1: None}


def test_a_shot_that_opengolfsim_does_not_have_gets_no_result(rig: ResultRig) -> None:
    rig.ogs.on_shot(refusal(), count=1)
    refused = rig.shot(1)
    assert rig.result(refused) is None
    rig.ogs.stop()
    assert _wait(lambda: not rig.bridge.snapshot().connected, 5.0)
    folder = rig.folder / "0002_shot"
    folder.mkdir()
    data = _analysis(ball_speed_mps=(62.0, "measured"))
    (folder / "analysis.json").write_text(json.dumps(data), encoding="utf-8")
    rig.bridge.on_analysis_written(_shot_record(2), folder)
    rig.outcome(2)
    send = rig.bridge.record_send(2)
    assert send is not None and not send.sent and send.shot is not None
    connections = rig.ogs.connections
    rig.ogs.start()
    rig.ogs.wait_connections(connections + 1, timeout=20.0)
    rig.ogs.wait_open(1)
    assert rig.result(send.shot.to_payload()["shot"]) is None
    assert rig.carries() == {1: None, 2: None}


def test_the_result_of_an_earlier_session_has_no_record(
    rig: ResultRig, ogs: SimOpenGolfSim, tmp_path: Path
) -> None:
    line = rig.shot(1, 60.0)
    rig.bridge.close()
    ogs.wait_open(0)
    (tmp_path / "next").mkdir()
    after = ResultRig(ogs, tmp_path / "next")
    try:
        ogs.wait_open(1)
        after.shot(1, 61.0)
        assert after.result(line) is None and after.carries() == {1: None}
    finally:
        after.bridge.close()


# ------------------------------------------------------------------ damaged values

GOOD = {
    "ballSpeed": 135,
    "verticalLaunchAngle": 11.100000381469727,
    "horizontalLaunchAngle": 1.2000000476837158,
    "spinAxis": -2.5,
    "spinSpeed": 4800,
}


def test_the_example_of_the_help_pages_has_the_values_of_its_shot() -> None:
    """The code example of the help pages sends 11.1 and 1.2. The result has 32-bit floats."""
    sent = OpenGolfSimShot(135.0, 11.1, 1.2, 4800.0, -2.5)
    assert _shot_key(GOOD) == _shot_key(sent.to_payload()["shot"]) is not None


@pytest.mark.parametrize("bad", [None, "135", True, float("nan"), float("inf"), 1e300, 10**400])
def test_a_damaged_value_is_no_proof_and_no_carry(bad: Any) -> None:
    assert _shot_key({**GOOD, "ballSpeed": bad}) is None
    if bad != 1e300:
        assert _carry_m({"carry": bad}) is None


def test_no_values_and_no_carry() -> None:
    assert _shot_key(None) is None and _shot_key([135.0]) is None and _shot_key({}) is None
    assert _carry_m({}) is None and _carry_m({"carry": -1.0}) is None
    assert _carry_m({"carry": 0}) == 0.0
    assert _carry_m({"carry": 1000}) == 1000.0 and _carry_m({"carry": 1000.1}) is None
    assert _carry_m({"carry": 1e300}) is None and _carry_m({"carry": -0.1}) is None
    assert str(_carry_m({"carry": -0.0})) == "0.0"  # not "-0.0"


@pytest.mark.parametrize("carry", [None, -1.0, 1000.1, 1e300, float("nan"), float("inf")])
def test_a_proved_result_without_a_usable_carry_keeps_the_record(
    rig: ResultRig, carry: Any
) -> None:
    """The five values prove the record; the carry does not change the proof."""
    assert rig.result(rig.shot(1), carry=carry) == 1
    assert rig.carries() == {1: None}
